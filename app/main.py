from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse, RedirectResponse

from app.api.routes import (
    accounts,
    admin,
    auth,
    budgets,
    categories,
    health,
    imports,
    legal,
    notifications,
    planning,
    reports,
    rules,
    transactions,
    users,
    workspaces,
)
from app.core.config import get_settings
from app.services.errors import DomainError, RateLimitedError


async def domain_error_handler(_: Request, exc: Exception) -> JSONResponse:
    if not isinstance(exc, DomainError):  # pragma: no cover - registrado só para DomainError
        raise exc
    headers = {"Retry-After": str(exc.retry_after)} if isinstance(exc, RateLimitedError) else None
    return JSONResponse(
        status_code=exc.status_code, content={"detail": exc.detail}, headers=headers
    )


def create_app() -> FastAPI:
    settings = get_settings()
    app = FastAPI(
        title=settings.app_name,
        version="0.1.0",
        description=(
            "API de finanças pessoais: importe extratos bancários, categorize gastos "
            "automaticamente e acompanhe relatórios e metas de orçamento.\n\n"
            'Valores monetários trafegam como string decimal (ex.: `"-42.90"`); '
            "negativo é despesa e positivo é receita.\n\n"
            "Os dados ficam em **workspaces** (o pessoal, criado no cadastro, ou outros "
            "divididos com mais pessoas). Mande `X-Workspace-Id` para escolher em qual agir; "
            "sem ele, vale o seu workspace padrão."
        ),
    )
    app.add_exception_handler(DomainError, domain_error_handler)

    @app.get("/", include_in_schema=False)
    def root() -> RedirectResponse:
        return RedirectResponse(url="/docs")

    for module in (
        health,
        auth,
        users,
        workspaces,
        accounts,
        categories,
        rules,
        transactions,
        imports,
        reports,
        budgets,
        planning,
        legal,
        admin,
        notifications,
    ):
        app.include_router(module.router)
    app.include_router(workspaces.invites_router)
    return app


app = create_app()
