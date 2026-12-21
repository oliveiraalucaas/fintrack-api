from fastapi import FastAPI

from app.api.routes import health
from app.core.config import get_settings


def create_app() -> FastAPI:
    settings = get_settings()
    app = FastAPI(
        title=settings.app_name,
        version="0.1.0",
        description=(
            "API de finanças pessoais: importe extratos bancários, categorize gastos "
            "automaticamente e acompanhe relatórios e metas de orçamento."
        ),
    )
    app.include_router(health.router)
    return app


app = create_app()
