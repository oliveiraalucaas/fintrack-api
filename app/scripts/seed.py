"""Cria um usuário de demonstração com ~6 meses de dados fictícios.

Uso:
    python -m app.scripts.seed            # cria se ainda não existir
    python -m app.scripts.seed --reset    # apaga o usuário demo e recria

As transações do workspace pessoal entram pelo mesmo fluxo de importação de CSV da API,
então já saem categorizadas pelas regras padrão e deduplicadas. O demo também participa,
como editor, do workspace "Casa" de uma segunda pessoa fictícia, para mostrar o
planejamento a dois.
"""

import argparse
import csv
import datetime as dt
import io
import os
import random
import secrets
from decimal import Decimal
from functools import partial

from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.demo import PARTNER_EMAIL
from app.db.session import SessionLocal
from app.models.enums import AccountType, PlannedKind, PlannedStatus, WorkspaceRole
from app.models.user import User
from app.models.workspace import WorkspaceMember
from app.schemas.account import AccountCreate
from app.schemas.budget import BudgetCreate
from app.schemas.planning import PlannedEntryCreate, SalaryUpdate
from app.schemas.transaction import TransactionCreate, TransferAccept, TransferPair
from app.schemas.user import UserCreate
from app.services import (
    accounts,
    budgets,
    imports,
    planning,
    reconcile,
    transactions,
    transfers,
    users,
    workspaces,
)
from app.services.categories import list_categories

DEMO_EMAIL = get_settings().demo_email
DEMO_PASSWORD = os.getenv("DEMO_PASSWORD", "demo1234")
MONTHS = 6
PARTNER_NAME = "Rafael Demo"
SHARED_NAME = "Casa"
SHARED_MONTHS = 3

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
    _pay_card_bills(today, checking, card)
    return _to_csv(checking), _to_csv(card)


def _pay_card_bills(
    today: dt.date,
    checking: list[tuple[dt.date, str, Decimal]],
    card: list[tuple[dt.date, str, Decimal]],
) -> None:
    """Todo dia 10, a fatura do mês anterior sai da corrente e entra no cartão no dia
    seguinte: as duas pontas de uma transferência entre as contas."""
    for month_start in _month_starts(today, MONTHS)[1:]:
        paid_on = month_start.replace(day=10)
        if paid_on + dt.timedelta(days=1) > today:
            continue
        previous = (month_start - dt.timedelta(days=1)).replace(day=1)
        total = -sum(
            (amount for day, _, amount in card if day.replace(day=1) == previous and amount < 0),
            Decimal(0),
        )
        checking.append((paid_on, "Pagamento de fatura - CARTAO NUBANK", -total))
        card.append((paid_on + dt.timedelta(days=1), "Pagamento recebido", total))


def seed(db: Session, today: dt.date, reset: bool = False) -> str:
    existing = users.get_by_email(db, DEMO_EMAIL)
    if existing is not None:
        if not reset:
            return f"usuário demo já existe ({DEMO_EMAIL}); use --reset para recriar"
        # force: o demo é público, e nada pode impedir de recriá-lo a cada deploy
        users.delete_user(db, existing, force=True)
    if (partner := users.get_by_email(db, PARTNER_EMAIL)) is not None:
        users.delete_user(db, partner, force=True)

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
    # a fatura paga pela corrente é dinheiro entre as contas: não conta como despesa de novo
    if bills := transfers.suggest(db, ws_id):
        pairs = [TransferPair(outgoing_id=b.outgoing.id, incoming_id=b.incoming.id) for b in bills]
        transfers.accept(db, ws_id, TransferAccept(pairs=pairs))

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
    # as contas do mês que já vieram no extrato ficam ligadas a ele (senão somariam duas vezes)
    reconcile.accept_all(db, ws_id, today.strftime("%Y-%m"))
    seed_shared(db, user, today)
    return f"usuário demo criado: {DEMO_EMAIL} (e o workspace {SHARED_NAME}, com {PARTNER_NAME})"


def _plan(
    db: Session,
    workspace_id: int,
    author_id: int,
    month: dt.date,
    kind: PlannedKind,
    day: int,
    description: str,
    amount: str,
    **extra: object,
) -> None:
    planning.create_series(
        db,
        workspace_id,
        author_id,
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

    add = partial(_plan, db, workspace_id, user_id, month)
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


# (dia, descrição, faixa de valor, categoria, quem lança): o que passa pela conta conjunta.
# As transferências saem do salário de cada um (já contado pelo salário fixo), por isso
# ficam na categoria Salário e não somam de novo no mês.
SHARED_TRANSACTIONS = [
    (5, "Transferência da Usuária Demo", (3500, 3500), "Salário", "demo"),
    (5, "Transferência do Rafael Demo", (3500, 3500), "Salário", "partner"),
    (5, "Aluguel", (-2400, -2400), "Moradia", "partner"),
    (8, "Mercado do mês", (-1250, -980), "Mercado", "demo"),
    (10, "Condomínio", (-650, -650), "Moradia", "demo"),
    (12, "Energia", (-240, -170), "Contas", "demo"),
    (15, "Internet", (-129.9, -129.9), "Contas", "partner"),
    (18, "Diarista", (-600, -600), "Moradia", "partner"),
    (20, "Pet shop - ração do Thor", (-210, -160), "Outros", "demo"),
    (22, "Feira e hortifrúti", (-220, -140), "Mercado", "partner"),
]


def seed_shared(db: Session, demo: User, today: dt.date) -> None:
    """Workspace "Casa", do Rafael (fictício), em que a conta demo é editora: mostra o
    planejamento a dois, com quem lançou cada coisa e o salário de cada um. Ninguém entra
    como o Rafael: a senha dele é aleatória e não fica guardada em lugar nenhum."""
    partner = users.create_user(
        db,
        UserCreate(email=PARTNER_EMAIL, full_name=PARTNER_NAME, password=secrets.token_urlsafe(32)),
    )
    ws_id = workspaces.create_workspace(db, partner.id, SHARED_NAME).workspace.id
    db.add(WorkspaceMember(workspace_id=ws_id, user_id=demo.id, role=WorkspaceRole.EDITOR))
    db.commit()
    authors = {"demo": demo.id, "partner": partner.id}
    category_ids = {c.name: c.id for c in list_categories(db, ws_id)}

    joint = accounts.create_account(
        db, ws_id, AccountCreate(name="Conta conjunta", type=AccountType.CHECKING)
    )
    rng = random.Random(7)  # noqa: S311 - dados fictícios, não é criptografia
    for month_start in _month_starts(today, SHARED_MONTHS):
        for day, description, (low, high), category, author in SHARED_TRANSACTIONS:
            amount = _amount(rng, low, high)
            if (date := month_start.replace(day=day)) <= today:
                transactions.create_transaction(
                    db,
                    ws_id,
                    authors[author],
                    TransactionCreate(
                        account_id=joint.id,
                        category_id=category_ids[category],
                        date=date,
                        description=description,
                        amount=amount,
                    ),
                )
    for name, limit in [("Mercado", "1500"), ("Contas", "400")]:
        budgets.create_budget(
            db, ws_id, BudgetCreate(category_id=category_ids[name], monthly_limit=Decimal(limit))
        )

    start = _month_starts(today, SHARED_MONTHS)[0].strftime("%Y-%m")
    for author, salary, pay_day in [("demo", "7200.00", 5), ("partner", "6800.00", 10)]:
        planning.set_salary(
            db,
            ws_id,
            authors[author],
            SalaryUpdate(amount=Decimal(salary), pay_day=pay_day, effective_from=start),
            default_month=start,
        )

    month = today.replace(day=1)
    by_demo = partial(_plan, db, ws_id, demo.id, month)
    by_partner = partial(_plan, db, ws_id, partner.id, month)
    paid, moradia, contas = PlannedStatus.PAID, category_ids["Moradia"], category_ids["Contas"]
    by_partner(PlannedKind.EXPENSE, 5, "Aluguel", "2400.00", status=paid, category_id=moradia)
    by_demo(
        PlannedKind.EXPENSE, 8, "Mercado do mês", "1300.00", category_id=category_ids["Mercado"]
    )
    by_demo(PlannedKind.EXPENSE, 10, "Condomínio", "650.00", status=paid, category_id=moradia)
    by_demo(PlannedKind.EXPENSE, 12, "Energia", "210.00", category_id=contas)
    by_partner(PlannedKind.EXPENSE, 15, "Internet", "129.90", category_id=contas)
    by_partner(PlannedKind.EXPENSE, 18, "Diarista", "600.00", category_id=moradia)
    by_partner(
        PlannedKind.EXPENSE,
        22,
        "Sofá novo",
        "389.90",
        installment_current=3,
        installment_total=10,
        category_id=category_ids["Compras"],
    )
    by_demo(
        PlannedKind.EXPENSE,
        25,
        "Viagem de fim de ano",
        "520.00",
        installment_current=1,
        installment_total=6,
        category_id=category_ids["Viagem"],
    )
    reconcile.accept_all(db, ws_id, today.strftime("%Y-%m"))


def main() -> None:  # pragma: no cover - ponto de entrada de linha de comando
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0] if __doc__ else None)
    parser.add_argument("--reset", action="store_true", help="apaga e recria o usuário demo")
    args = parser.parse_args()
    with SessionLocal() as db:
        print(seed(db, dt.date.today(), reset=args.reset))


if __name__ == "__main__":  # pragma: no cover
    main()
