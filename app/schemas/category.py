from typing import Annotated

from pydantic import BaseModel, ConfigDict, StringConstraints

from app.models.enums import CategoryKind

CategoryName = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=60)]


class CategoryCreate(BaseModel):
    name: CategoryName
    kind: CategoryKind = CategoryKind.EXPENSE


class CategoryUpdate(BaseModel):
    name: CategoryName | None = None
    kind: CategoryKind | None = None


class CategoryRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    name: str
    kind: CategoryKind
