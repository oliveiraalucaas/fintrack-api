from fastapi import APIRouter, Response, status

from app.api.deps import CurrentUser, DbSession
from app.schemas.category import CategoryCreate, CategoryRead, CategoryUpdate
from app.services import categories

router = APIRouter(prefix="/categories", tags=["categories"])


@router.get("", response_model=list[CategoryRead])
def list_categories(db: DbSession, user: CurrentUser) -> list[CategoryRead]:
    """Lista as categorias do usuário (todo usuário novo já ganha um conjunto padrão)."""
    return [CategoryRead.model_validate(c) for c in categories.list_categories(db, user.id)]


@router.post("", response_model=CategoryRead, status_code=status.HTTP_201_CREATED)
def create_category(data: CategoryCreate, db: DbSession, user: CurrentUser) -> CategoryRead:
    return CategoryRead.model_validate(categories.create_category(db, user.id, data))


@router.patch("/{category_id}", response_model=CategoryRead)
def update_category(
    category_id: int, data: CategoryUpdate, db: DbSession, user: CurrentUser
) -> CategoryRead:
    category = categories.get_owned(db, user.id, category_id)
    return CategoryRead.model_validate(categories.update_category(db, category, data))


@router.delete("/{category_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_category(category_id: int, db: DbSession, user: CurrentUser) -> Response:
    """Apaga a categoria. As transações dela continuam existindo, sem categoria."""
    categories.delete_category(db, categories.get_owned(db, user.id, category_id))
    return Response(status_code=status.HTTP_204_NO_CONTENT)
