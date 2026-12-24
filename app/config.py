from pydantic_settings import BaseSettings


class Settings(BaseSettings):
    """Application settings loaded from environment variables."""

    APP_NAME: str = "webhook-engine"
    APP_ENV: str = "development"
    DEBUG: bool = True

    DATABASE_URL: str = "postgresql+asyncpg://postgres:postgres@localhost:5432/webhook_engine"
    REDIS_URL: str = "redis://localhost:6379/0"

    API_V1_STR: str = "/v1"

    BACKOFF_BASE_SECONDS: int = 1
    MAX_RETRIES: int = 5

    class Config:
        env_file = ".env"
        env_file_encoding = "utf-8"


settings = Settings()