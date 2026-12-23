# Lead Management System

A backend service that stores sales leads, scores them with an AI service and moves qualified
ones into a sales pipeline. Built with FastAPI, async SQLAlchemy, PostgreSQL and Redis.

## Features

- Two state machines: a lead pipeline and a sales pipeline, with no stage skipping.
- Transfer to sales only when business rules pass, inside one transaction with row locking.
- AI scoring through an external HTTP service, with retries, a heuristic fallback, result
  caching and a daily/monthly spending limit.
- JWT authentication and role-based access control.
- Rate limiting on login, AI evaluation and transfer, shared through Redis.
- Audit log entries for lead, activity, AI evaluation, sale and role changes.
- Prometheus metrics and structured JSON logs.

## Architecture

```
client ──► FastAPI routes ──► services ──► SQLAlchemy (async) ──► PostgreSQL
webhook ─┘      │                │
                │                └──► external AI service (bundled mock for local use)
                └──► rate limiter ──► Redis (in-memory fallback)
```

| Path | Contents |
|------|----------|
| `app/api` | Routes and dependencies (auth, roles, API key) |
| `app/services` | Business logic |
| `app/models`, `app/schemas` | Database models and request/response schemas |
| `app/core` | Settings, database, security, rate limiter, metrics, logging |
| `app/workers` | Background AI evaluation (FastAPI `BackgroundTasks`) |
| `app/cli.py` | Admin creation and role changes |
| `migrations` | Alembic migrations |
| `mock_ai` | Local stand-in for the AI service |
| `tests` | Unit and integration tests, PowerShell smoke test |

## Quick start (Docker Compose)

```bash
docker compose up -d --build
```

This starts PostgreSQL, Redis, the AI mock and the API on http://localhost:8000, applying the
database migrations first. Interactive API docs are at http://localhost:8000/docs.

The compose file holds development defaults only. For anything other than your own machine,
set `SECRET_KEY` and change the database password.

Create the first admin (there is no way to do this through the public API):

```bash
# bash; the password is read without being echoed or saved in shell history
export ADMIN_EMAIL=admin@example.com
read -rs ADMIN_PASSWORD && export ADMIN_PASSWORD
docker compose exec -e ADMIN_EMAIL -e ADMIN_PASSWORD api python -m app.cli create-admin
```

To enable the lead webhook, set `WEBHOOK_API_KEY` in the environment or in a `.env` file
before starting the stack:

```bash
python -c "import secrets; print(secrets.token_urlsafe(32))"
```

## Running without Docker

Requires Python 3.11+ and PostgreSQL. Redis is optional.

```bash
python -m venv .venv
source .venv/bin/activate          # Windows: .venv\Scripts\activate
pip install -r requirements.txt -r requirements-dev.txt
cp .env.example .env               # then edit DATABASE_URL, SECRET_KEY, ...
alembic upgrade head
python -m mock_ai.server           # in a second terminal
uvicorn app.main:app --reload
```

## Roles

`/auth/register` always creates a `viewer`; a `role` sent by the client is ignored. An operator
with server access grants other roles:

```bash
python -m app.cli set-role someone@example.com manager
# in Docker: docker compose exec api python -m app.cli set-role someone@example.com manager
```

| Action | viewer | sales | manager | admin |
|--------|:------:|:-----:|:-------:|:-----:|
| Read leads, evaluations and sales | yes | yes | yes | yes |
| Update a sale stage | | yes | yes | yes |
| Create leads and activities, change lead stage, run AI, transfer | | | yes | yes |
| `/api/admin/*` | | | | yes |

## API examples

```bash
API=http://localhost:8000

# Log in (here: the admin created above)
curl -s -X POST $API/auth/login -H "Content-Type: application/json" \
  -d "{\"email\": \"$ADMIN_EMAIL\", \"password\": \"$ADMIN_PASSWORD\"}"
TOKEN=...   # access_token from the response

# Create a lead
curl -s -X POST $API/api/leads -H "Authorization: Bearer $TOKEN" \
  -H "Content-Type: application/json" \
  -d '{"source": "partner", "business_domain": "first"}'
LEAD_ID=... # id from the response

# new -> contacted -> qualified
curl -s -X PATCH $API/api/leads/$LEAD_ID/stage -H "Authorization: Bearer $TOKEN" \
  -H "Content-Type: application/json" -d '{"to_stage": "contacted"}'
curl -s -X PATCH $API/api/leads/$LEAD_ID/stage -H "Authorization: Bearer $TOKEN" \
  -H "Content-Type: application/json" -d '{"to_stage": "qualified"}'

# Score it, then hand it to sales
curl -s -X POST $API/api/leads/$LEAD_ID/ai_evaluate -H "Authorization: Bearer $TOKEN" \
  -H "Content-Type: application/json" -d '{"sync": true}'
curl -s -X POST $API/api/leads/$LEAD_ID/transfer -H "Authorization: Bearer $TOKEN" \
  -H "Content-Type: application/json" -d '{}'

# A lead pushed by an external system
curl -s -X POST $API/api/webhooks/lead_created -H "X-API-Key: $WEBHOOK_API_KEY" \
  -H "Content-Type: application/json" -d '{"source": "partner"}'
```

## Endpoints

| Method | Path | Purpose |
|--------|------|---------|
| POST | `/auth/register`, `/auth/login` | Sign up (viewer), get a JWT |
| POST, GET | `/api/leads` | Create, list (filters: `stage`, `source`) |
| GET | `/api/leads/{id}` | Lead with activities and evaluations |
| PATCH | `/api/leads/{id}/stage` | Change stage |
| POST | `/api/leads/{id}/activities` | Add a message, call or note |
| POST | `/api/leads/{id}/ai_evaluate` | Score now (`sync: true`) or in the background |
| GET | `/api/leads/{id}/ai_evaluations` | Evaluation history |
| POST | `/api/leads/{id}/transfer` | Transfer to sales |
| GET | `/api/sales`, `/api/sales/{id}` | List, read |
| PATCH | `/api/sales/{id}/stage` | Change sale stage |
| GET | `/api/admin/ai/status`, `/api/admin/ai/budget` | AI service health, spending |
| POST | `/api/admin/ai/retrain` | Forward a retrain request to the AI service |
| GET, POST | `/api/admin/retention/stats`, `/api/admin/retention/cleanup` | Data retention (cleanup is a dry run by default) |
| POST | `/api/webhooks/lead_created` | Lead intake, `X-API-Key` |
| GET | `/health` | Liveness check (does not query the database) |
| GET | `/metrics` | Prometheus metrics |

With `sync: false` the response is a `pending` placeholder; read the result from the history
endpoint.

## Business rules

Lead pipeline: `new → contacted → qualified → transferred`.
Sales pipeline: `new → kyc → agreement → paid`.

- Stages advance one step at a time.
- `lost` is reachable from any stage except the immutable `transferred` and `paid`.
- `transferred` is set only by the transfer endpoint, which requires all of: stage
  `qualified`, a `business_domain`, a latest AI score of at least 0.6
  (`TRANSFER_MIN_SCORE`) and no existing sale.

## AI scoring

The service sends the lead's source, stage, domain, activity count, metadata and last 20
activities to `AI_SERVICE_URL`. Email addresses and phone numbers are redacted from activity
text with regular expressions; **lead metadata is sent as is**.

The expected answer:

```json
{"score": 0.78, "recommendation": "transfer_to_sales", "reason": "...",
 "model_version": "v1.2.0", "confidence": 0.85}
```

- Three attempts with exponential backoff, then a rule-based fallback score.
- An unchanged lead is not scored twice within `AI_CACHE_TTL_SECONDS` unless `force_refresh`
  is set.
- Each successful external call is counted as `AI_COST_PER_EVAL_USD`. A call that would pass
  `AI_DAILY_BUDGET_USD` or `AI_MONTHLY_BUDGET_USD` is refused with 429.
- The cache and the spending counters live in process memory: they reset on restart and are
  not shared between workers.

The bundled `mock_ai` service implements this contract with simple rules. It is not a model.

## Rate limiting

Sliding window per client IP and route: login, AI evaluation and transfer
(`RATE_LIMIT_LOGIN`, `RATE_LIMIT_AI_EVAL`, `RATE_LIMIT_TRANSFER`; defaults 5, 10 and 5 per
minute). Counters are stored in Redis. If Redis is unavailable, each process counts in memory
and retries Redis 30 seconds later. Behind a reverse proxy, configure uvicorn's
`--proxy-headers` and `--forwarded-allow-ips`, otherwise all clients share the proxy's IP.

## Metrics

`leads_created_total`, `leads_by_stage` (read from the database on each scrape),
`stage_transitions_total`, `transfers_total`, `transfers_rejected_total`,
`ai_evaluations_total`, `ai_score`, `ai_evaluation_duration_seconds`, `ai_errors_total`,
`http_requests_total`, `http_request_duration_seconds`.

## Tests

```bash
ruff check .
pytest
pytest --cov=app --cov-report=term-missing
```

The tests use in-memory SQLite and a fake Redis, so no services are needed. They do not run
the Alembic migrations or exercise PostgreSQL-specific behaviour. GitHub Actions runs lint and
tests on Python 3.11 and 3.12.

`tests/smoke_test.ps1` checks a running server end to end; the variables it needs are listed
at the top of the script.

## License

Proprietary. All rights reserved.
