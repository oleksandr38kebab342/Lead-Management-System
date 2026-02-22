# Lead Management System

Backend-сервіс для зберігання, обробки лідів та AI-оцінки з метою передачі в продажі.

## Стек технологій

- **Python 3.11+** / **FastAPI** (async)
- **PostgreSQL** + **asyncpg** / **SQLAlchemy 2.0** (async ORM)
- **Alembic** — міграції БД
- **Redis** — кеш, rate limiting (опціонально)
- **Prometheus** — метрики
- **structlog** — структуровані логи (JSON)
- **Docker / Docker Compose** — контейнеризація

## Швидкий старт

### 1. Локальний запуск (Docker Compose)

```bash
# Запуск PostgreSQL + Redis + API
docker-compose up -d

# Перевірка
curl http://localhost:8000/health
```

### 2. Локальний запуск (без Docker)

```bash
# Створити віртуальне середовище
python -m venv .venv
# Windows:
.venv\Scripts\activate
# Linux/Mac:
source .venv/bin/activate

# Встановити залежності
pip install -r requirements.txt -r requirements-dev.txt

# Налаштувати змінні оточення (або створити .env файл)
# DATABASE_URL=postgresql+asyncpg://postgres:postgres@localhost:5432/lead_management
# SECRET_KEY=your-secret-key
# REDIS_URL=redis://localhost:6379/0

# Застосувати міграції
alembic upgrade head

# Запустити сервер
uvicorn app.main:app --reload --host 0.0.0.0 --port 8000
```

### 3. Запуск тестів

```bash
# Unit та integration тести
pytest tests/ -v --tb=short

# З покриттям
pytest tests/ -v --cov=app --cov-report=term-missing

# Smoke тести (потрібен запущений сервер)
# PowerShell:
.\tests\smoke_test.ps1
```

## API документація

Після запуску доступна:
- **Swagger UI**: http://localhost:8000/docs
- **ReDoc**: http://localhost:8000/redoc
- **OpenAPI JSON**: http://localhost:8000/openapi.json

## Основні ендпоінти

### Авторизація
| Метод | URL | Опис |
|-------|-----|------|
| POST | `/auth/register` | Реєстрація нового користувача |
| POST | `/auth/login` | Вхід, отримання JWT |

### Ліди
| Метод | URL | Роль | Опис |
|-------|-----|------|------|
| POST | `/api/leads` | manager, admin | Створити ліда |
| GET | `/api/leads` | all | Список лідів |
| GET | `/api/leads/{id}` | all | Деталі ліда + AI оцінки |
| PATCH | `/api/leads/{id}/stage` | manager, admin | Оновити стадію |
| POST | `/api/leads/{id}/activities` | manager, admin | Додати активність |
| POST | `/api/leads/{id}/ai_evaluate` | manager, admin | AI аналіз (sync/async) |
| GET | `/api/leads/{id}/ai_evaluations` | all | Історія AI оцінок |
| POST | `/api/leads/{id}/transfer` | manager, admin | Передати в продажі |

### Продажі
| Метод | URL | Опис |
|-------|-----|------|
| GET | `/api/sales` | Список продажів |
| GET | `/api/sales/{id}` | Деталі продажу |
| PATCH | `/api/sales/{id}/stage` | Оновити стадію продажу |

### Адмін
| Метод | URL | Роль | Опис |
|-------|-----|------|------|
| GET | `/api/admin/ai/status` | admin | Статус AI моделі |
| POST | `/api/admin/ai/retrain` | admin | Тригер перетренування |

### Webhooks
| Метод | URL | Опис |
|-------|-----|------|
| POST | `/api/webhooks/lead_created` | Зовнішні сервіси надсилають лідів |

### Система
| Метод | URL | Опис |
|-------|-----|------|
| GET | `/health` | Health check |
| GET | `/metrics` | Prometheus метрики |

## Стейт-машина ліда

### Холодна стадія (Cold Pipeline)
```
new → contacted → qualified → transferred → lost
```

### Стадія продажів (Sales Pipeline)
```
new → kyc → agreement → paid → lost
```

**Правила:**
- Перехід **тільки по порядку** (неможливо перескакувати)
- `transferred` та `paid` — **незмінні** (immutable)
- Перехід в `lost` дозволений з будь-якої не-immutable стадії
- Перехід в `transferred` тільки через `/transfer` endpoint з перевіркою бізнес-правил

## Бізнес-правила передачі в продажі

Для успішного transfer потрібно:
1. **AI score ≥ 0.6** (останній `AIEvaluation`)
2. **`business_domain` IS NOT NULL**
3. Стадія ліда = `qualified`
4. Немає існуючого запису продажу

При transfer в одній транзакції:
- Створюється запис `Sale`
- Оновлюється `lead.stage = 'transferred'`
- Записується `AuditLog`
- Використовується `SELECT ... FOR UPDATE` для запобігання race conditions

## AI-сервіс (контракт)

### Input
```json
{
  "lead_id": "uuid",
  "source": "partner",
  "stage": "contacted",
  "activity_count": 12,
  "business_domain": "first",
  "last_messages": [
    {"role": "lead", "text": "..."},
    {"role": "manager", "text": "..."}
  ],
  "metadata": {}
}
```

### Output
```json
{
  "score": 0.78,
  "recommendation": "transfer_to_sales",
  "reason": "High activity and clear business domain",
  "model_version": "v1.2.0",
  "confidence": 0.85,
  "explain": {}
}
```

**Безпека AI:**
- PII stripping (email, phone) перед відправкою
- Truncate тексту (макс. 2000 символів)
- Retry з exponential backoff (3 спроби)
- Fallback heuristic scoring при недоступності зовнішнього сервісу
- Версіонування моделей

## Схема БД

```
users          — id, name, email, hashed_password, role, last_login
leads          — id, source, business_domain, stage, activity_count, owner_id, metadata
lead_activities — id, lead_id, type, direction, text, actor_id
ai_evaluations — id, lead_id, score, recommendation, reason, model_version, confidence, raw_response
sales          — id, lead_id (unique), assigned_to, stage
audit_logs     — id, entity_type, entity_id, action, actor_id, payload
```

## Безпека

- **JWT авторизація** (Bearer token)
- **RBAC** — ролі: `manager`, `sales`, `admin`
- **Rate limiting** на AI evaluation (10/хв) та transfer (5/хв)
- **PII redaction** перед відправкою в зовнішні сервіси
- **Password hashing** (bcrypt)
- **Input validation** (Pydantic)

## Моніторинг

### Prometheus метрики
- `leads_created_total` — кількість створених лідів (по source)
- `leads_by_stage` — ліди по стадіях
- `stage_transitions_total` — переходи стадій
- `transfers_total` — успішні трансфери
- `transfers_rejected_total` — відхилені трансфери (по причині)
- `ai_evaluations_total` — AI оцінки (sync/async/fallback)
- `ai_score` — гістограма AI скорів
- `ai_evaluation_duration_seconds` — тривалість AI оцінок
- `http_requests_total` — HTTP запити
- `http_request_duration_seconds` — тривалість запитів

### Health endpoint
```bash
curl http://localhost:8000/health
# {"status": "ok", "version": "0.1.0", "database": "ok"}
```

## Структура проекту

```
lead_management/
├── app/
│   ├── main.py              # FastAPI app factory
│   ├── api/
│   │   ├── deps.py          # Dependencies (DB, auth, RBAC)
│   │   └── routes/          # API endpoints
│   ├── core/
│   │   ├── config.py        # Settings (env vars)
│   │   ├── database.py      # Async DB engine
│   │   ├── exceptions.py    # Error classes
│   │   ├── logging.py       # Structured logging
│   │   ├── metrics.py       # Prometheus metrics
│   │   ├── rate_limiter.py  # Rate limiting
│   │   └── security.py      # JWT, password hashing
│   ├── models/              # SQLAlchemy models
│   ├── schemas/             # Pydantic schemas
│   ├── services/            # Business logic
│   └── workers/             # Background tasks
├── migrations/              # Alembic migrations
├── tests/                   # Unit + integration tests
├── docker-compose.yml
├── Dockerfile
├── requirements.txt
└── requirements-dev.txt
```

## Ліцензія

Proprietary. Всі права захищені.
