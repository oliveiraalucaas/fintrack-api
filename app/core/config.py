from functools import lru_cache

from pydantic import model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

DEV_SECRET_KEY = "dev-secret-key-change-me-in-production-0123456789"  # noqa: S105


class Settings(BaseSettings):
    """Configuração lida de variáveis de ambiente (e de um .env, se existir)."""

    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")

    app_name: str = "FinTrack API"
    environment: str = "development"
    database_url: str = "postgresql+psycopg://fintrack:fintrack@localhost:5434/fintrack"

    secret_key: str = DEV_SECRET_KEY
    jwt_algorithm: str = "HS256"
    access_token_expire_minutes: int = 60

    @model_validator(mode="after")
    def _require_real_secret_in_production(self) -> "Settings":
        if self.environment == "production" and (
            self.secret_key == DEV_SECRET_KEY or len(self.secret_key) < 32
        ):
            raise ValueError("SECRET_KEY precisa ser definida (mínimo 32 caracteres) em produção")
        return self


@lru_cache
def get_settings() -> Settings:
    return Settings()
