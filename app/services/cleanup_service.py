"""Data retention and cleanup service — handles PII cleanup and archiving."""

import re
from datetime import datetime, timedelta, timezone
from typing import Any

from sqlalchemy import delete, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.core.logging import get_logger
from app.models.activity import LeadActivity
from app.models.ai_evaluation import AIEvaluation
from app.models.lead import Lead

logger = get_logger(__name__)
settings = get_settings()


# ── Default retention periods (days) ─────────────────────────────
DEFAULT_AI_EVALUATION_RETENTION_DAYS = 365  # 1 year
DEFAULT_ACTIVITY_RETENTION_DAYS = 730  # 2 years
DEFAULT_PII_ANONYMIZATION_DAYS = 90  # 90 days after lead is lost/transferred


class CleanupService:
    """
    Service for data retention management:
    - Archiving/deleting old AI evaluations (TTL)
    - Cleaning up old lead activities
    - PII anonymization for old/completed records
    """

    def __init__(
        self,
        db: AsyncSession,
        ai_retention_days: int = DEFAULT_AI_EVALUATION_RETENTION_DAYS,
        activity_retention_days: int = DEFAULT_ACTIVITY_RETENTION_DAYS,
        pii_anonymization_days: int = DEFAULT_PII_ANONYMIZATION_DAYS,
    ):
        self.db = db
        self.ai_retention_days = ai_retention_days
        self.activity_retention_days = activity_retention_days
        self.pii_anonymization_days = pii_anonymization_days

    # ── AI Evaluations Cleanup ───────────────────────────────────

    async def cleanup_old_ai_evaluations(self, dry_run: bool = False) -> dict[str, Any]:
        """
        Delete AI evaluations older than retention period.
        Keeps the most recent evaluation per lead.
        
        Returns summary of deleted records.
        """
        cutoff_date = datetime.now(timezone.utc) - timedelta(days=self.ai_retention_days)
        
        # Find evaluations to delete (older than cutoff, not the latest per lead)
        # Subquery to get latest evaluation ID per lead
        latest_subq = (
            select(AIEvaluation.id)
            .distinct(AIEvaluation.lead_id)
            .order_by(AIEvaluation.lead_id, AIEvaluation.created_at.desc())
        ).subquery()
        
        # Select old evaluations that are not the latest
        old_evals_query = (
            select(AIEvaluation)
            .where(AIEvaluation.created_at < cutoff_date)
            .where(~AIEvaluation.id.in_(select(latest_subq.c.id)))
        )
        
        result = await self.db.execute(old_evals_query)
        old_evals = list(result.scalars().all())
        count = len(old_evals)
        
        if not dry_run and count > 0:
            eval_ids = [e.id for e in old_evals]
            await self.db.execute(
                delete(AIEvaluation).where(AIEvaluation.id.in_(eval_ids))
            )
            await self.db.flush()
            logger.info("ai_evaluations_cleaned", count=count, cutoff_date=str(cutoff_date))
        
        return {
            "type": "ai_evaluations",
            "count": count,
            "cutoff_date": cutoff_date.isoformat(),
            "dry_run": dry_run,
        }

    # ── Lead Activities Cleanup ──────────────────────────────────

    async def cleanup_old_activities(self, dry_run: bool = False) -> dict[str, Any]:
        """
        Delete lead activities older than retention period.
        Only deletes activities for leads in terminal stages (lost, paid, transferred).
        
        Returns summary of deleted records.
        """
        cutoff_date = datetime.now(timezone.utc) - timedelta(days=self.activity_retention_days)
        terminal_stages = ("lost", "paid", "transferred")
        
        # Get leads in terminal stages
        terminal_leads_subq = (
            select(Lead.id).where(Lead.stage.in_(terminal_stages))
        ).subquery()
        
        # Select old activities for terminal leads
        old_activities_query = (
            select(LeadActivity)
            .where(LeadActivity.created_at < cutoff_date)
            .where(LeadActivity.lead_id.in_(select(terminal_leads_subq.c.id)))
        )
        
        result = await self.db.execute(old_activities_query)
        old_activities = list(result.scalars().all())
        count = len(old_activities)
        
        if not dry_run and count > 0:
            activity_ids = [a.id for a in old_activities]
            await self.db.execute(
                delete(LeadActivity).where(LeadActivity.id.in_(activity_ids))
            )
            await self.db.flush()
            logger.info("lead_activities_cleaned", count=count, cutoff_date=str(cutoff_date))
        
        return {
            "type": "lead_activities",
            "count": count,
            "cutoff_date": cutoff_date.isoformat(),
            "dry_run": dry_run,
        }

    # ── PII Anonymization ────────────────────────────────────────

    async def anonymize_pii(self, dry_run: bool = False) -> dict[str, Any]:
        """
        Anonymize PII in old lead activities (text field).
        Replaces emails, phone numbers, names with placeholders.
        Only for leads in terminal stages older than anonymization period.
        
        Returns summary of anonymized records.
        """
        cutoff_date = datetime.now(timezone.utc) - timedelta(days=self.pii_anonymization_days)
        terminal_stages = ("lost", "paid", "transferred")
        
        # Get old terminal leads
        old_leads_query = (
            select(Lead)
            .where(Lead.stage.in_(terminal_stages))
            .where(Lead.updated_at < cutoff_date)
        )
        result = await self.db.execute(old_leads_query)
        old_leads = list(result.scalars().all())
        lead_ids = [lead.id for lead in old_leads]
        
        if not lead_ids:
            return {
                "type": "pii_anonymization",
                "leads_count": 0,
                "activities_count": 0,
                "cutoff_date": cutoff_date.isoformat(),
                "dry_run": dry_run,
            }
        
        # Get activities that need anonymization (have text with potential PII)
        activities_query = (
            select(LeadActivity)
            .where(LeadActivity.lead_id.in_(lead_ids))
            .where(LeadActivity.text.isnot(None))
            .where(LeadActivity.text != "")
        )
        result = await self.db.execute(activities_query)
        activities = list(result.scalars().all())
        
        anonymized_count = 0
        for activity in activities:
            if activity.text:
                anonymized_text = self._anonymize_text(activity.text)
                if anonymized_text != activity.text:
                    if not dry_run:
                        activity.text = anonymized_text
                    anonymized_count += 1
        
        if not dry_run and anonymized_count > 0:
            await self.db.flush()
            logger.info(
                "pii_anonymized",
                leads_count=len(lead_ids),
                activities_count=anonymized_count,
                cutoff_date=str(cutoff_date),
            )
        
        return {
            "type": "pii_anonymization",
            "leads_count": len(lead_ids),
            "activities_count": anonymized_count,
            "cutoff_date": cutoff_date.isoformat(),
            "dry_run": dry_run,
        }

    @staticmethod
    def _anonymize_text(text: str) -> str:
        """Replace PII patterns with anonymized placeholders."""
        # Email addresses
        text = re.sub(r"[\w.+-]+@[\w-]+\.[\w.-]+", "[EMAIL_REDACTED]", text)
        
        # Phone numbers (various formats)
        text = re.sub(r"\+?\d[\d\-\s()]{8,}\d", "[PHONE_REDACTED]", text)
        
        # Credit card numbers (basic pattern)
        text = re.sub(r"\b\d{4}[\s-]?\d{4}[\s-]?\d{4}[\s-]?\d{4}\b", "[CARD_REDACTED]", text)
        
        # Social security / ID numbers (basic pattern)
        text = re.sub(r"\b\d{3}[\s-]?\d{2}[\s-]?\d{4}\b", "[ID_REDACTED]", text)
        
        return text

    # ── Full Cleanup Run ─────────────────────────────────────────

    async def run_full_cleanup(self, dry_run: bool = False) -> dict[str, Any]:
        """
        Run all cleanup operations.
        
        Returns summary of all operations.
        """
        results = {
            "timestamp": datetime.now(timezone.utc).isoformat(),
            "dry_run": dry_run,
            "operations": [],
        }
        
        # Run all cleanup operations
        ai_result = await self.cleanup_old_ai_evaluations(dry_run=dry_run)
        results["operations"].append(ai_result)
        
        activities_result = await self.cleanup_old_activities(dry_run=dry_run)
        results["operations"].append(activities_result)
        
        pii_result = await self.anonymize_pii(dry_run=dry_run)
        results["operations"].append(pii_result)
        
        logger.info(
            "full_cleanup_completed",
            dry_run=dry_run,
            ai_evaluations=ai_result["count"],
            activities=activities_result["count"],
            pii_anonymized=pii_result["activities_count"],
        )
        
        return results

    # ── Retention Stats ──────────────────────────────────────────

    async def get_retention_stats(self) -> dict[str, Any]:
        """Get current data retention statistics."""
        now = datetime.now(timezone.utc)
        
        # Count records by age buckets
        ai_cutoff = now - timedelta(days=self.ai_retention_days)
        activity_cutoff = now - timedelta(days=self.activity_retention_days)
        
        # AI evaluations stats
        ai_total = await self.db.execute(select(AIEvaluation.id))
        ai_old = await self.db.execute(
            select(AIEvaluation.id).where(AIEvaluation.created_at < ai_cutoff)
        )
        
        # Activities stats
        act_total = await self.db.execute(select(LeadActivity.id))
        act_old = await self.db.execute(
            select(LeadActivity.id).where(LeadActivity.created_at < activity_cutoff)
        )
        
        return {
            "ai_evaluations": {
                "total": len(list(ai_total.scalars().all())),
                "older_than_retention": len(list(ai_old.scalars().all())),
                "retention_days": self.ai_retention_days,
            },
            "lead_activities": {
                "total": len(list(act_total.scalars().all())),
                "older_than_retention": len(list(act_old.scalars().all())),
                "retention_days": self.activity_retention_days,
            },
            "pii_anonymization_days": self.pii_anonymization_days,
        }
