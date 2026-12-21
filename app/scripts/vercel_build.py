"""Passo de build na Vercel: aplica as migrações e recria o usuário demo.

Só roda no deploy de produção (os previews são desativados em vercel.json).
"""

import datetime as dt
import os

from alembic import command
from alembic.config import Config

from app.db.session import SessionLocal
from app.scripts.seed import seed


def main() -> None:  # pragma: no cover - executado só no build da Vercel
    print("Aplicando migrações...")
    command.upgrade(Config("alembic.ini"), "head")
    if os.getenv("SEED_DEMO_ON_DEPLOY", "true").lower() == "true":
        with SessionLocal() as db:
            # recria a cada deploy: o demo é público e os dados acompanham a data atual
            print(seed(db, dt.date.today(), reset=True))


if __name__ == "__main__":  # pragma: no cover
    main()
