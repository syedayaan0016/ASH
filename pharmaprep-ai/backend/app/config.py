"""Configuration shared by the on-device SQLite API and production FastAPI app.

The device runtime intentionally has no third-party Python requirements. On a
Linux deployment the same Settings object feeds the FastAPI/PostgreSQL path.
"""
from __future__ import annotations

import os
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def _load_dotenv(path: Path) -> None:
    """Load simple KEY=value secrets without overriding process environment."""
    try:
        lines = path.read_text(encoding="utf-8").splitlines()
    except OSError:
        return
    for line in lines:
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        os.environ.setdefault(key.strip(), value.strip().strip("\"'"))


_load_dotenv(ROOT / ".env")
DATA_DIR = Path(os.environ.get("PP_DATA_DIR", str(ROOT / "data"))).expanduser()
DB_PATH = Path(os.environ.get("PP_DB_PATH", str(DATA_DIR / "pharmaprep.db"))).expanduser()
UPLOAD_DIR = Path(os.environ.get("PP_UPLOAD_DIR", str(DATA_DIR / "uploads"))).expanduser()
EXPORT_DIR = Path(os.environ.get("PP_EXPORT_DIR", str(DATA_DIR / "exports"))).expanduser()
for _directory in (DB_PATH.parent, UPLOAD_DIR, EXPORT_DIR):
    _directory.mkdir(parents=True, exist_ok=True)

SANDBOX_SECRET = os.environ.get("SANDBOX_WEBHOOK_SECRET", "development-sandbox-only")
ALLOWED_EXTENSIONS = {".pdf", ".jpg", ".jpeg", ".png", ".txt", ".md"}
ALLOWED_UPLOAD_TYPES = {
    "application/pdf", "image/jpeg", "image/png", "text/plain", "text/markdown",
    "application/octet-stream", "",
}


@dataclass(frozen=True)
class Settings:
    app_name: str = "PharmaPrep AI"
    environment: str = "development"
    database_url: str = "sqlite:///./pharmaprep.db"
    secret_key: str = ""
    access_token_expire_minutes: int = 10080
    upload_dir: str = str(UPLOAD_DIR)
    max_upload_mb: int = 10
    subscription_price_inr: int = 50
    subscription_duration_days: int = 90
    auto_renewal: bool = False
    ai_provider: str = "local-template"
    ai_endpoint: str = ""
    ai_api_key: str = ""
    ai_model: str = ""
    payment_provider: str = "none"
    payment_key_id: str = ""
    payment_key_secret: str = ""
    payment_webhook_secret: str = ""
    bootstrap_admin_email: str = ""
    bootstrap_admin_password: str = ""
    cors_origins: str = "http://localhost:3000,http://127.0.0.1:3000"

    @property
    def cors_origin_list(self) -> list[str]:
        return [item.strip() for item in self.cors_origins.split(",") if item.strip()]

    @property
    def is_production(self) -> bool:
        return self.environment.lower() == "production"


def _int_env(name: str, default: int) -> int:
    try:
        return int(os.environ.get(name, default))
    except (TypeError, ValueError):
        return default


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    return Settings(
        app_name=os.environ.get("APP_NAME", "PharmaPrep AI"),
        environment=os.environ.get("APP_ENV", "development"),
        database_url=os.environ.get("DATABASE_URL", "sqlite:///./pharmaprep.db"),
        secret_key=os.environ.get("APP_SECRET_KEY", os.environ.get("SECRET_KEY", "development-only-change-me")),
        access_token_expire_minutes=_int_env("ACCESS_TOKEN_EXPIRE_MINUTES", 10080),
        upload_dir=str(UPLOAD_DIR),
        max_upload_mb=_int_env("MAX_UPLOAD_MB", 10),
        subscription_price_inr=_int_env("SUBSCRIPTION_PRICE_INR", 50),
        subscription_duration_days=_int_env("SUBSCRIPTION_DURATION_DAYS", 90),
        auto_renewal=os.environ.get("AUTO_RENEWAL", "false").lower() == "true",
        ai_provider=os.environ.get("AI_PROVIDER", "local-template"),
        ai_endpoint=os.environ.get("AI_ENDPOINT", ""),
        ai_api_key=os.environ.get("AI_API_KEY", ""),
        ai_model=os.environ.get("AI_MODEL", ""),
        payment_provider=os.environ.get("PAYMENT_PROVIDER", "none"),
        payment_key_id=os.environ.get("PAYMENT_KEY_ID", ""),
        payment_key_secret=os.environ.get("PAYMENT_KEY_SECRET", ""),
        payment_webhook_secret=os.environ.get("PAYMENT_WEBHOOK_SECRET", ""),
        bootstrap_admin_email=os.environ.get("PP_SUPER_ADMIN_EMAIL", os.environ.get("BOOTSTRAP_ADMIN_EMAIL", "")),
        bootstrap_admin_password=os.environ.get("PP_SUPER_ADMIN_PASSWORD", os.environ.get("BOOTSTRAP_ADMIN_PASSWORD", "")),
        cors_origins=os.environ.get("CORS_ORIGINS", "http://localhost:3000,http://127.0.0.1:3000"),
    )


settings = get_settings()
