"""Unit tests for AI service — fallback scoring."""


from app.models.lead import Lead
from app.services.ai_service import AIService, _strip_pii, _truncate


class TestPIIStripping:
    def test_strip_email(self):
        assert "[EMAIL]" in _strip_pii("Contact me at john@example.com please")

    def test_strip_phone(self):
        result = _strip_pii("Call me at +380501234567")
        assert "[PHONE]" in result

    def test_strip_none(self):
        assert _strip_pii(None) == ""


class TestTruncate:
    def test_short_string_unchanged(self):
        assert _truncate("hello", 10) == "hello"

    def test_long_string_truncated(self):
        result = _truncate("a" * 3000, 2000)
        assert len(result) == 2000


class TestFallbackScore:
    def test_low_activity_no_domain(self):
        lead = Lead(source="manual", business_domain=None, activity_count=1, stage="new")
        result = AIService._fallback_score(lead)
        assert result["score"] < 0.6
        assert result["recommendation"] != "transfer_to_sales"

    def test_high_activity_with_domain(self):
        lead = Lead(source="partner", business_domain="first", activity_count=12, stage="qualified")
        result = AIService._fallback_score(lead)
        assert result["score"] >= 0.6
        assert result["recommendation"] == "transfer_to_sales"

    def test_partner_bonus(self):
        lead_partner = Lead(source="partner", business_domain=None, activity_count=0, stage="new")
        lead_manual = Lead(source="manual", business_domain=None, activity_count=0, stage="new")
        partner_score = AIService._fallback_score(lead_partner)["score"]
        assert partner_score > AIService._fallback_score(lead_manual)["score"]
