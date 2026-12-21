from collections.abc import Iterator

from sqlalchemy import NullPool, create_engine
from sqlalchemy.orm import Session, sessionmaker

from app.core.config import get_settings

_settings = get_settings()
engine = (
    create_engine(_settings.database_url, poolclass=NullPool)
    if _settings.vercel
    else create_engine(_settings.database_url, pool_pre_ping=True)
)
SessionLocal = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)


def get_db() -> Iterator[Session]:
    """Dependência do FastAPI: abre uma sessão por requisição e fecha no fim."""
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()
