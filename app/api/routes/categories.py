from fastapi import APIRouter, Response, status

from app.api.deps import CurrentWorkspace, DbSession, EditorWorkspace
from app.schemas.category import CategoryCreate, CategoryRead, CategoryUpdate
from app.services import categories

router = APIRouter(prefix="/categories", tags=["categories"])


@router.get("", response_model=list[CategoryRead])
def list_categories(db: DbSession, ws: CurrentWorkspace) -> list[CategoryRead]:
    """Lista as categorias do usuário (todo usuário novo já ganha um conjunto padrão)."""
    return [CategoryRead.model_validate(c) for c in categories.list_categories(db, ws.id)]


@router.post("", response_model=CategoryRead, status_code=status.HTTP_201_CREATED)
def create_category(data: CategoryCreate, db: DbSession, ws: EditorWorkspace) -> CategoryRead:
    return CategoryRead.model_validate(categories.create_category(db, ws.id, data))


@router.patch("/{category_id}", response_model=CategoryRead)
def update_category(
    category_id: int, data: CategoryUpdate, db: DbSession, ws: EditorWorkspace
) -> CategoryRead:
    category = categories.get_owned(db, ws.id, category_id)
    return CategoryRead.model_validate(categories.update_category(db, category, data))


@router.delete("/{category_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_category(category_id: int, db: DbSession, ws: EditorWorkspace) -> Response:
    """Apaga a categoria. As transações dela continuam existindo, sem categoria."""
    categories.delete_category(db, categories.get_owned(db, ws.id, category_id))
    return Response(status_code=status.HTTP_204_NO_CONTENT)
