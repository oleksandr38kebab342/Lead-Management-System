"""Prometheus business metrics for the Lead Management System."""

from prometheus_client import Counter, Gauge, Histogram, Info

# ── Application info ──────────────────────────────────────────────
APP_INFO = Info("lead_management", "Lead Management System information")

# ── Lead metrics ──────────────────────────────────────────────────
LEADS_CREATED_TOTAL = Counter(
    "leads_created_total",
    "Total number of leads created",
    ["source"],
)

LEADS_BY_STAGE = Gauge(
    "leads_by_stage",
    "Current number of leads per stage",
    ["stage"],
)

STAGE_TRANSITIONS_TOTAL = Counter(
    "stage_transitions_total",
    "Total stage transitions",
    ["from_stage", "to_stage"],
)

# ── Transfer metrics ──────────────────────────────────────────────
TRANSFERS_TOTAL = Counter(
    "transfers_total",
    "Total successful transfers to sales",
)

TRANSFERS_REJECTED_TOTAL = Counter(
    "transfers_rejected_total",
    "Total rejected transfer attempts",
    ["reason"],
)

# ── AI metrics ────────────────────────────────────────────────────
AI_EVALUATIONS_TOTAL = Counter(
    "ai_evaluations_total",
    "Total AI evaluations performed",
    ["mode"],  # sync / async / fallback
)

AI_SCORE_HISTOGRAM = Histogram(
    "ai_score",
    "Distribution of AI evaluation scores",
    buckets=[0.1, 0.2, 0.3, 0.4, 0.5, 0.6, 0.7, 0.8, 0.9, 1.0],
)

AI_EVALUATION_DURATION = Histogram(
    "ai_evaluation_duration_seconds",
    "Duration of AI evaluation calls",
    buckets=[0.1, 0.5, 1.0, 2.0, 5.0, 10.0, 30.0],
)

AI_ERRORS_TOTAL = Counter(
    "ai_errors_total",
    "Total AI service errors",
    ["error_type"],
)

# ── HTTP metrics ──────────────────────────────────────────────────
HTTP_REQUESTS_TOTAL = Counter(
    "http_requests_total",
    "Total HTTP requests",
    ["method", "endpoint", "status_code"],
)

HTTP_REQUEST_DURATION = Histogram(
    "http_request_duration_seconds",
    "HTTP request duration",
    ["method", "endpoint"],
)
