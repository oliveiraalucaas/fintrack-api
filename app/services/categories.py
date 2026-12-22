from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.models.category import Category
from app.models.enums import CategoryKind
from app.schemas.category import CategoryCreate, CategoryUpdate
from app.services.errors import ConflictError, NotFoundError

DEFAULT_CATEGORIES: list[tuple[str, CategoryKind]] = [
    ("Alimentação", CategoryKind.EXPENSE),
    ("Mercado", CategoryKind.EXPENSE),
    ("Transporte", CategoryKind.EXPENSE),
    ("Moradia", CategoryKind.EXPENSE),
    ("Contas", CategoryKind.EXPENSE),
    ("Saúde", CategoryKind.EXPENSE),
    ("Educação", CategoryKind.EXPENSE),
    ("Lazer", CategoryKind.EXPENSE),
    ("Assinaturas", CategoryKind.EXPENSE),
    ("Compras", CategoryKind.EXPENSE),
    ("Viagem", CategoryKind.EXPENSE),
    ("Impostos e taxas", CategoryKind.EXPENSE),
    ("Outros", CategoryKind.EXPENSE),
    ("Salário", CategoryKind.INCOME),
    ("Rendimentos", CategoryKind.INCOME),
    ("Outras receitas", CategoryKind.INCOME),
]


def add_default_categories(db: Session, workspace_id: int) -> None:
    """Cria o conjunto inicial de categorias de um workspace novo (sem dar commit)."""
    db.add_all(
        Category(workspace_id=workspace_id, name=name, kind=kind)
        for name, kind in DEFAULT_CATEGORIES
    )


def get_owned(db: Session, workspace_id: int, category_id: int) -> Category:
    category = db.scalar(
        select(Category).where(Category.id == category_id, Category.workspace_id == workspace_id)
    )
    if category is None:
        raise NotFoundError("categoria não encontrada")
    return category


def list_categories(db: Session, workspace_id: int) -> list[Category]:
    query = (
        select(Category)
        .where(Category.workspace_id == workspace_id)
        .order_by(Category.kind, Category.name)
    )
    return list(db.scalars(query))


def _commit_unique(db: Session) -> None:
    try:
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        raise ConflictError("já existe uma categoria com esse nome") from exc


def create_category(db: Session, workspace_id: int, data: CategoryCreate) -> Category:
    category = Category(workspace_id=workspace_id, name=data.name, kind=data.kind)
    db.add(category)
    _commit_unique(db)
    db.refresh(category)
    return category


def update_category(db: Session, category: Category, data: CategoryUpdate) -> Category:
    for field, value in data.model_dump(exclude_unset=True, exclude_none=True).items():
        setattr(category, field, value)
    _commit_unique(db)
    db.refresh(category)
    return category


def delete_category(db: Session, category: Category) -> None:
    """Apaga a categoria; as transações dela ficam sem categoria (ON DELETE SET NULL)."""
    db.delete(category)
    db.commit()
