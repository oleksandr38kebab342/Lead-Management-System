"""Add CHECK constraints for stage/source/domain validation.

Revision ID: 002
Revises: 001
Create Date: 2026-02-22
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = "002"
down_revision: Union[str, None] = "001"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


# Valid values from models/lead.py
COLD_STAGES = ("new", "contacted", "qualified", "transferred", "lost")
SALES_STAGES = ("new", "kyc", "agreement", "paid", "lost")
LEAD_SOURCES = ("scanner", "partner", "manual")
BUSINESS_DOMAINS = ("first", "second", "third")
ACTIVITY_TYPES = ("message", "call", "note")
ACTIVITY_DIRECTIONS = ("inbound", "outbound")
USER_ROLES = ("admin", "manager", "viewer")
AI_RECOMMENDATIONS = ("transfer_to_sales", "nurture", "wait", "disqualify")


def upgrade() -> None:
    """Add CHECK constraints to enforce valid values at DB level."""
    
    # ── leads.stage — must be valid cold-stage ───────────────────
    op.create_check_constraint(
        "ck_leads_stage",
        "leads",
        sa.column("stage").in_(COLD_STAGES),
    )
    
    # ── leads.source — must be valid source ──────────────────────
    op.create_check_constraint(
        "ck_leads_source",
        "leads",
        sa.column("source").in_(LEAD_SOURCES),
    )
    
    # ── leads.business_domain — must be valid domain (or NULL) ───
    op.create_check_constraint(
        "ck_leads_business_domain",
        "leads",
        sa.or_(
            sa.column("business_domain").is_(None),
            sa.column("business_domain").in_(BUSINESS_DOMAINS),
        ),
    )
    
    # ── sales.stage — must be valid sales stage ──────────────────
    op.create_check_constraint(
        "ck_sales_stage",
        "sales",
        sa.column("stage").in_(SALES_STAGES),
    )
    
    # ── lead_activities.type — must be valid type ────────────────
    op.create_check_constraint(
        "ck_lead_activities_type",
        "lead_activities",
        sa.column("type").in_(ACTIVITY_TYPES),
    )
    
    # ── lead_activities.direction — must be valid direction ──────
    op.create_check_constraint(
        "ck_lead_activities_direction",
        "lead_activities",
        sa.column("direction").in_(ACTIVITY_DIRECTIONS),
    )
    
    # ── users.role — must be valid role ──────────────────────────
    op.create_check_constraint(
        "ck_users_role",
        "users",
        sa.column("role").in_(USER_ROLES),
    )
    
    # ── ai_evaluations.recommendation — must be valid value ──────
    op.create_check_constraint(
        "ck_ai_evaluations_recommendation",
        "ai_evaluations",
        sa.column("recommendation").in_(AI_RECOMMENDATIONS),
    )
    
    # ── ai_evaluations.score — must be between 0 and 1 ───────────
    op.create_check_constraint(
        "ck_ai_evaluations_score_range",
        "ai_evaluations",
        sa.and_(
            sa.column("score") >= 0,
            sa.column("score") <= 1,
        ),
    )
    
    # ── ai_evaluations.confidence — must be between 0 and 1 (or NULL)
    op.create_check_constraint(
        "ck_ai_evaluations_confidence_range",
        "ai_evaluations",
        sa.or_(
            sa.column("confidence").is_(None),
            sa.and_(
                sa.column("confidence") >= 0,
                sa.column("confidence") <= 1,
            ),
        ),
    )


def downgrade() -> None:
    """Remove all CHECK constraints."""
    op.drop_constraint("ck_leads_stage", "leads", type_="check")
    op.drop_constraint("ck_leads_source", "leads", type_="check")
    op.drop_constraint("ck_leads_business_domain", "leads", type_="check")
    op.drop_constraint("ck_sales_stage", "sales", type_="check")
    op.drop_constraint("ck_lead_activities_type", "lead_activities", type_="check")
    op.drop_constraint("ck_lead_activities_direction", "lead_activities", type_="check")
    op.drop_constraint("ck_users_role", "users", type_="check")
    op.drop_constraint("ck_ai_evaluations_recommendation", "ai_evaluations", type_="check")
    op.drop_constraint("ck_ai_evaluations_score_range", "ai_evaluations", type_="check")
    op.drop_constraint("ck_ai_evaluations_confidence_range", "ai_evaluations", type_="check")
