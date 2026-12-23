"""Lead Management System — core configuration."""

from functools import lru_cache

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")

    # App
    APP_ENV: str = "development"
    DEBUG: bool = False
    APP_TITLE: str = "Lead Management API"
    APP_VERSION: str = "0.1.0"
    SECRET_KEY: str = "change-me"
    ACCESS_TOKEN_EXPIRE_MINUTES: int = 60
    ALGORITHM: str = "HS256"

    # Database
    DATABASE_URL: str = "postgresql+asyncpg://postgres:postgres@localhost:5432/lead_management"

    # For tests — override to sqlite
    DATABASE_URL_TEST: str = "sqlite+aiosqlite:///./test.db"

    # Redis
    REDIS_URL: str = "redis://localhost:6379/0"

    # AI Service
    AI_SERVICE_URL: str = "http://localhost:8001/api/evaluate"
    AI_SERVICE_TIMEOUT: int = 30
    AI_MODEL_VERSION: str = "v1.0.0"

    # AI Budget / Cost limits
    AI_DAILY_BUDGET_USD: float = 50.0  # Max daily spend on AI calls
    AI_MONTHLY_BUDGET_USD: float = 1000.0  # Max monthly spend
    AI_COST_PER_EVAL_USD: float = 0.05  # Estimated cost per evaluation
    AI_CACHE_TTL_SECONDS: int = 3600  # Cache AI results for 1 hour (based on lead_id, updated_at)

    # Webhooks: the endpoint is disabled while the key is empty
    WEBHOOK_API_KEY: str = ""

    # Business rules
    TRANSFER_MIN_SCORE: float = 0.6

    # Rate limiting
    RATE_LIMIT_AI_EVAL: str = "10/minute"
    RATE_LIMIT_TRANSFER: str = "5/minute"
    RATE_LIMIT_LOGIN: str = "5/minute"

    # Data Retention (TTL)
    AI_EVALUATION_RETENTION_DAYS: int = 365  # 1 year
    ACTIVITY_RETENTION_DAYS: int = 730  # 2 years
    PII_ANONYMIZATION_DAYS: int = 90  # Anonymize 90 days after terminal stage

    # Logging
    LOG_LEVEL: str = "INFO"
    LOG_FORMAT: str = "json"


@lru_cache
def get_settings() -> Settings:
    return Settings()
