from functools import lru_cache

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Configuração lida de variáveis de ambiente (e de um .env, se existir)."""

    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")

    app_name: str = "FinTrack API"
    environment: str = "development"
    database_url: str = "postgresql+psycopg://fintrack:fintrack@localhost:5434/fintrack"


@lru_cache
def get_settings() -> Settings:
    return Settings()
