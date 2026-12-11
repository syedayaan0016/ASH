"""Central configuration. Secrets come from environment / deployment secrets, never the browser."""
from functools import lru_cache
from pathlib import Path

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=str(Path(__file__).resolve().parents[1] / ".env"),
        env_file_encoding="utf-8",
        extra="ignore",
    )

    app_name: str = "PharmaPrep AI"
    environment: str = "development"
    # SQLite for local development; set DATABASE_URL to a postgresql+psycopg URL in production.
    database_url: str = "sqlite:///./pharmaprep.db"
    secret_key: str = "dev-only-secret-change-before-deployment-1234567890"
    access_token_expire_minutes: int = 60 * 24 * 7

    upload_dir: str = "./uploads"
    max_upload_mb: int = 10

    # Central subscription configuration (overridable in platform settings UI).
    subscription_price_inr: int = 50
    subscription_duration_days: int = 90
    auto_renewal: bool = False

    # AI provider adapter: "local-template" (development) or "http" (external provider).
    ai_provider: str = "local-template"
    ai_endpoint: str = ""
    ai_api_key: str = ""
    ai_model: str = ""

    # Payment gateway: unset by default. Nothing is activated without verified webhook.
    payment_provider: str = "none"
    payment_key_id: str = ""
    payment_key_secret: str = ""
    payment_webhook_secret: str = ""

    bootstrap_admin_email: str = ""
    bootstrap_admin_password: str = ""

    cors_origins: str = "http://localhost:3000,http://127.0.0.1:3000,http://localhost:3001,http://127.0.0.1:3001"

    @property
    def cors_origin_list(self) -> list[str]:
        return [o.strip() for o in self.cors_origins.split(",") if o.strip()]

    @property
    def is_production(self) -> bool:
        return self.environment.lower() == "production"


@lru_cache
def get_settings() -> Settings:
    return Settings()


settings = get_settings()
