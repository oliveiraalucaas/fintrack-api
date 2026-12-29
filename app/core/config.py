from functools import lru_cache
from typing import Literal

from pydantic import field_validator, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

DEV_SECRET_KEY = "dev-secret-key-change-me-in-production-0123456789"  # noqa: S105


def _psycopg_url(url: str) -> str:
    """Provedores (Neon, Heroku...) entregam postgres:// ou postgresql://; o SQLAlchemy
    precisa do driver explícito para usar o psycopg 3."""
    for prefix in ("postgres://", "postgresql://"):
        if url.startswith(prefix):
            return "postgresql+psycopg://" + url[len(prefix) :]
    return url


class Settings(BaseSettings):
    """Configuração lida de variáveis de ambiente (e de um .env, se existir)."""

    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")

    app_name: str = "FinTrack API"
    environment: str = "development"
    database_url: str = "postgresql+psycopg://fintrack:fintrack@localhost:5434/fintrack"
    # Conexão direta (sem pooler) para as migrações; o Neon expõe as duas.
    database_url_unpooled: str | None = None

    secret_key: str = DEV_SECRET_KEY
    jwt_algorithm: str = "HS256"
    access_token_expire_minutes: int = 60

    # Em ambiente serverless (Vercel define VERCEL=1) cada instância vive pouco:
    # quem faz o pool é o PgBouncer do Neon, então o app não mantém conexões abertas.
    vercel: bool = False

    # Client ID do OAuth do Google (o mesmo da interface). Sem ele, POST /auth/google responde 503.
    google_client_id: str | None = None

    # Conta pública de demonstração (recriada a cada deploy): não pode ser excluída pela API.
    demo_email: str = "demo@fintrack.dev"

    # Administração do sistema: e-mails separados por vírgula. Quem entra com o Google
    # usando um deles vê os totais gerais em GET /admin/stats (só contagens).
    admin_emails: str = ""

    # Resumo diário por e-mail (Resend). Sem a chave, nada é enviado.
    resend_api_key: str | None = None
    # Sem domínio próprio, o Resend só envia do remetente de testes dele.
    email_from: str = "FinTrack <onboarding@resend.dev>"
    # Se tiver e-mails (separados por vírgula), só eles recebem: sem domínio próprio, o
    # Resend só entrega para o e-mail da própria conta, então o portfólio envia só para ele.
    email_allowlist: str = ""
    # Resumo diário pelo WhatsApp. "callmebot" (padrão): o CallMeBot manda mensagens só
    # para o dono da chave, o jeito mais simples para o portfólio. "meta": a Cloud API
    # oficial, guardada para uma possível retomada (pede app na Meta e modelo aprovado).
    whatsapp_provider: Literal["callmebot", "meta"] = "callmebot"
    callmebot_apikey: str | None = None
    # Cloud API da Meta: sem o token e o ID do número, nada é enviado. O modelo precisa estar
    # aprovado; "hello_world" (o modelo pronto do número de teste) confere a ligação antes.
    whatsapp_token: str | None = None
    whatsapp_phone_number_id: str | None = None
    whatsapp_template: str = "fintrack_resumo"
    whatsapp_template_lang: str = "pt_BR"
    whatsapp_api_version: str = "v23.0"
    # Segredo que a Vercel Cron manda em "Authorization: Bearer"; sem ele, a rota fica fechada.
    cron_secret: str | None = None
    # Endereços públicos usados nos links do e-mail.
    public_api_url: str = "https://fintrack-api-psi.vercel.app"
    public_app_url: str = "https://lom-fintrack-api.streamlit.app"

    rate_limit_enabled: bool = True
    # Atrás de um proxy confiável (Vercel), o IP real do cliente vem no X-Forwarded-For.
    # Fora dele o cabeçalho pode ser forjado, então só é lido quando isto (ou VERCEL) é true.
    trust_proxy_headers: bool = False

    @field_validator("database_url", "database_url_unpooled")
    @classmethod
    def _normalize_url(cls, value: str | None) -> str | None:
        return _psycopg_url(value) if value else value

    @property
    def migration_database_url(self) -> str:
        return self.database_url_unpooled or self.database_url

    @property
    def admin_email_set(self) -> frozenset[str]:
        return frozenset(e.strip().lower() for e in self.admin_emails.split(",") if e.strip())

    @property
    def email_allowlist_set(self) -> frozenset[str]:
        return frozenset(e.strip().lower() for e in self.email_allowlist.split(",") if e.strip())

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
