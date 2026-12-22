"""Cria um usuário de demonstração com ~6 meses de dados fictícios.

Uso:
    python -m app.scripts.seed            # cria se ainda não existir
    python -m app.scripts.seed --reset    # apaga o usuário demo e recria

As transações entram pelo mesmo fluxo de importação de CSV da API, então já saem
categorizadas pelas regras padrão e deduplicadas.
"""

import argparse
import csv
import datetime as dt
import io
import os
import random
from decimal import Decimal

from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.db.session import SessionLocal
from app.models.enums import AccountType, PlannedKind, PlannedStatus
from app.schemas.account import AccountCreate
from app.schemas.budget import BudgetCreate
from app.schemas.planning import PlannedEntryCreate, SalaryUpdate
from app.schemas.user import UserCreate
from app.services import accounts, budgets, imports, planning, users, workspaces
from app.services.categories import list_categories

DEMO_EMAIL = get_settings().demo_email
DEMO_PASSWORD = os.getenv("DEMO_PASSWORD", "demo1234")
MONTHS = 6

# (descrição, faixa de valor, vezes por mês)
CHECKING_EXPENSES = [
    ("Pagamento de boleto - IMOBILIARIA EXEMPLO (aluguel)", (1800, 1800), 1),
    ("Débito automático - ENEL energia", (140, 260), 1),
    ("Débito automático - SABESP", (70, 120), 1),
    ("VIVO FIBRA internet", (119.9, 119.9), 1),
    ("Pix enviado - Condominio Residencial", (450, 450), 1),
]
CARD_EXPENSES = [
    ("IFOOD *RESTAURANTE", (32, 95), 6),
    ("UBER *TRIP", (14, 48), 7),
    ("SUPERMERCADO EXEMPLO", (120, 480), 3),
    ("POSTO SHELL", (150, 260), 2),
    ("NETFLIX.COM", (55.9, 55.9), 1),
    ("SPOTIFY", (21.9, 21.9), 1),
    ("DROGARIA SAO PAULO", (25, 140), 1),
    ("PADARIA PAO QUENTE", (8, 35), 4),
    ("AMAZON MARKETPLACE", (40, 350), 1),
    ("CINEMA CENTER", (30, 90), 1),
    ("ALURA CURSOS", (89.9, 89.9), 1),
    ("LOJA DE ROUPAS CENTRO", (90, 300), 1),
]


def _month_starts(today: dt.date, count: int) -> list[dt.date]:
    starts = []
    year, month = today.year, today.month
    for _ in range(count):
        starts.append(dt.date(year, month, 1))
        year, month = (year - 1, 12) if month == 1 else (year, month - 1)
    return sorted(starts)


def _random_day(rng: random.Random, month_start: dt.date, today: dt.date) -> dt.date | None:
    day = month_start + dt.timedelta(days=rng.randint(0, 27))
    return day if day <= today else None


def _amount(rng: random.Random, low: float, high: float) -> Decimal:
    return Decimal(str(round(rng.uniform(low, high), 2))).quantize(Decimal("0.01"))


def _to_csv(rows: list[tuple[dt.date, str, Decimal]]) -> bytes:
    buffer = io.StringIO()
    writer = csv.writer(buffer)
    writer.writerow(["data", "descricao", "valor"])
    for date, description, amount in sorted(rows):
        writer.writerow([date.strftime("%d/%m/%Y"), description, str(amount)])
    return buffer.getvalue().encode()


def generate(today: dt.date, seed: int = 42) -> tuple[bytes, bytes]:
    """Gera os CSVs (conta corrente e cartão) dos últimos MONTHS meses até `today`."""
    rng = random.Random(seed)  # noqa: S311 - dados fictícios, não é criptografia
    checking: list[tuple[dt.date, str, Decimal]] = []
    card: list[tuple[dt.date, str, Decimal]] = []
    for month_start in _month_starts(today, MONTHS):
        payday = month_start.replace(day=5)
        if payday <= today:
            checking.append((payday, "Salario ACME TECNOLOGIA LTDA", Decimal("7200.00")))
            checking.append((payday, "Rendimento poupanca", _amount(rng, 18, 45)))
        for description, (low, high), times in CHECKING_EXPENSES:
            for _ in range(times):
                if (day := _random_day(rng, month_start, today)) is not None:
                    checking.append((day, description, -_amount(rng, low, high)))
        for description, (low, high), times in CARD_EXPENSES:
            for _ in range(times):
                if (day := _random_day(rng, month_start, today)) is not None:
                    card.append((day, description, -_amount(rng, low, high)))
    return _to_csv(checking), _to_csv(card)


def seed(db: Session, today: dt.date, reset: bool = False) -> str:
    existing = users.get_by_email(db, DEMO_EMAIL)
    if existing is not None:
        if not reset:
            return f"usuário demo já existe ({DEMO_EMAIL}); use --reset para recriar"
        # force: o demo é público, e nada pode impedir de recriá-lo a cada deploy
        users.delete_user(db, existing, force=True)

    user = users.create_user(
        db, UserCreate(email=DEMO_EMAIL, full_name="Usuária Demo", password=DEMO_PASSWORD)
    )
    ws_id = workspaces.default_workspace_id(db, user.id)
    checking = accounts.create_account(
        db, ws_id, AccountCreate(name="Conta Nubank", type=AccountType.CHECKING)
    )
    card = accounts.create_account(
        db, ws_id, AccountCreate(name="Cartão Nubank", type=AccountType.CREDIT_CARD)
    )
    checking_csv, card_csv = generate(today)
    imports.import_statement(db, ws_id, user.id, checking.id, "conta-demo.csv", checking_csv)
    imports.import_statement(db, ws_id, user.id, card.id, "cartao-demo.csv", card_csv)

    category_ids = {c.name: c.id for c in list_categories(db, ws_id)}
    for name, limit in [
        ("Alimentação", "700"),
        ("Mercado", "900"),
        ("Transporte", "600"),
        ("Assinaturas", "80"),
        ("Lazer", "150"),
    ]:
        budgets.create_budget(
            db, ws_id, BudgetCreate(category_id=category_ids[name], monthly_limit=Decimal(limit))
        )
    seed_planning(db, ws_id, user.id, today, category_ids)
    return f"usuário demo criado: {DEMO_EMAIL}"


def seed_planning(
    db: Session, workspace_id: int, user_id: int, today: dt.date, category_ids: dict[str, int]
) -> None:
    """Planejamento do mês atual: salário fixo, contas, parcelas e valores a receber
    (nomes fictícios)."""
    month = today.replace(day=1)
    salary_start = _month_starts(today, MONTHS)[0].strftime("%Y-%m")
    planning.set_salary(
        db,
        workspace_id,
        user_id,
        SalaryUpdate(amount=Decimal("7200.00"), pay_day=5, effective_from=salary_start),
        default_month=salary_start,
    )

    def add(kind: PlannedKind, day: int, description: str, amount: str, **extra: object) -> None:
        planning.create_series(
            db,
            workspace_id,
            user_id,
            PlannedEntryCreate.model_validate(
                {
                    "kind": kind,
                    "due_date": month.replace(day=day),
                    "description": description,
                    "expected_amount": Decimal(amount),
                    **extra,
                }
            ),
        )

    paid = PlannedStatus.PAID
    add(PlannedKind.INCOME, 20, "Freela de design", "900.00")
    moradia, contas = category_ids["Moradia"], category_ids["Contas"]
    add(PlannedKind.EXPENSE, 5, "Aluguel", "1800.00", status=paid, category_id=moradia)
    add(PlannedKind.EXPENSE, 10, "Condomínio", "450.00", status=paid, category_id=moradia)
    add(
        PlannedKind.EXPENSE,
        12,
        "Energia",
        "180.00",
        actual_amount=Decimal("163.42"),
        status=paid,
        category_id=contas,
    )
    add(PlannedKind.EXPENSE, 15, "Internet", "119.90", category_id=contas)
    add(PlannedKind.EXPENSE, 18, "Academia", "99.90", person="Eu")
    add(
        PlannedKind.EXPENSE,
        25,
        "Notebook (cartão)",
        "416.50",
        installment_current=4,
        installment_total=12,
        category_id=category_ids["Compras"],
    )
    add(
        PlannedKind.EXPENSE,
        25,
        "Curso de inglês",
        "289.00",
        installment_current=2,
        installment_total=6,
        person="Ana",
    )
    add(
        PlannedKind.RECEIVABLE,
        10,
        "Empréstimo",
        "250.00",
        person="Bruno",
        installment_current=2,
        installment_total=4,
    )
    add(PlannedKind.RECEIVABLE, 15, "Parte da viagem", "380.00", person="Carla")
    add(PlannedKind.RECEIVABLE, 28, "Ingresso do show", "120.00", person="Bruno")


def main() -> None:  # pragma: no cover - ponto de entrada de linha de comando
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0] if __doc__ else None)
    parser.add_argument("--reset", action="store_true", help="apaga e recria o usuário demo")
    args = parser.parse_args()
    with SessionLocal() as db:
        print(seed(db, dt.date.today(), reset=args.reset))


if __name__ == "__main__":  # pragma: no cover
    main()
