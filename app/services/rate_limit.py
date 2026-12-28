"""Limite de requisições por janela fixa, com o contador guardado no Postgres."""

import math
import random
from dataclasses import dataclass
from datetime import timedelta

from sqlalchemy import case, delete, func
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from app.models.rate_limit import RateLimitBucket
from app.services.errors import RateLimitedError

PRUNE_PROBABILITY = 0.01
PRUNE_AFTER = timedelta(days=1)


@dataclass(frozen=True)
class Limit:
    name: str
    max_hits: int
    window_seconds: int


LOGIN_PER_IP = Limit("login:ip", max_hits=10, window_seconds=60)
# Por conta: segura um ataque distribuído (muitos IPs) contra o mesmo e-mail.
LOGIN_PER_ACCOUNT = Limit("login:email", max_hits=30, window_seconds=15 * 60)
GOOGLE_LOGIN_PER_IP = Limit("login-google:ip", max_hits=10, window_seconds=60)
REGISTER_PER_IP = Limit("register:ip", max_hits=5, window_seconds=60 * 60)
IMPORT_PER_USER = Limit("import:user", max_hits=30, window_seconds=60 * 60)
INVITE_PER_USER = Limit("invite:user", max_hits=30, window_seconds=60 * 60)
NOTIFY_TEST_PER_USER = Limit("notify-test:user", max_hits=5, window_seconds=60 * 60)
WHATSAPP_TEST_PER_USER = Limit("whatsapp-test:user", max_hits=5, window_seconds=60 * 60)


def hit(db: Session, limit: Limit, identifier: str) -> None:
    """Conta uma tentativa e lança RateLimitedError se a janela já estourou.

    O INSERT ... ON CONFLICT DO UPDATE é atômico: requisições simultâneas não se perdem.
    A tentativa é gravada (commit) antes da checagem, então tentativas que falham
    depois (ex.: senha errada) também contam.
    """
    key = f"{limit.name}:{identifier}"[:255]
    now = func.now()
    expired = RateLimitBucket.window_start <= now - timedelta(seconds=limit.window_seconds)
    statement = (
        insert(RateLimitBucket)
        .values(key=key, window_start=now, hits=1)
        .on_conflict_do_update(
            index_elements=[RateLimitBucket.key],
            set_={
                "hits": case((expired, 1), else_=RateLimitBucket.hits + 1),
                "window_start": case((expired, now), else_=RateLimitBucket.window_start),
            },
        )
        .returning(RateLimitBucket.hits, RateLimitBucket.window_start, now)
    )
    hits, window_start, current = db.execute(statement).one()
    if random.random() < PRUNE_PROBABILITY:  # noqa: S311 - só decide quando limpar
        prune_expired(db)
    db.commit()

    if hits > limit.max_hits:
        elapsed = (current - window_start).total_seconds()
        raise RateLimitedError(retry_after=max(1, math.ceil(limit.window_seconds - elapsed)))


def prune_expired(db: Session) -> int:
    """Apaga contadores antigos para a tabela não crescer sem limite."""
    result = db.execute(
        delete(RateLimitBucket).where(RateLimitBucket.window_start < func.now() - PRUNE_AFTER)
    )
    return int(getattr(result, "rowcount", 0) or 0)
