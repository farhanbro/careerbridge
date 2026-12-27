"""Application configuration loaded from environment variables and .env."""

from functools import lru_cache
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Typed application settings."""

    APP_NAME: str = "CareerBridge BRAC"
    APP_ENV: str = "development"
    SECRET_KEY: str = "careerbridge-brac-dev-secret-key-change-in-prod"
    SESSION_MAX_AGE: int = 86400

    # MySQL settings
    DB_HOST: str = "127.0.0.1"
    DB_PORT: int = 3306
    DB_USER: str = "root"
    DB_PASSWORD: str = ""
    DB_NAME: str = "careerbridge_brac"
    DB_SSL: bool = False

    # SMTP settings (optional)
    SMTP_HOST: str = ""
    SMTP_PORT: int = 587
    SMTP_USER: str = ""
    SMTP_PASSWORD: str = ""
    SMTP_FROM: str = "noreply@careerbridge.bracu.ac.bd"
    SMTP_USE_TLS: bool = True

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    @property
    def smtp_configured(self) -> bool:
        """Return True when SMTP host and credentials are available."""
        return bool(self.SMTP_HOST and self.SMTP_USER and self.SMTP_PASSWORD)


@lru_cache
def get_settings() -> Settings:
    """Return cached application settings instance."""
    return Settings()
