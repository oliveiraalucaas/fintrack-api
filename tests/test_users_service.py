from collections.abc import Callable

import pytest
from sqlalchemy.orm import Session

from app.models.user import User
from app.schemas.user import UserCreate
from app.services import users


def test_create_user_handles_race_on_unique_email(
    db: Session, make_user: Callable[..., User], monkeypatch: pytest.MonkeyPatch
) -> None:
    """Se dois cadastros passam pela checagem ao mesmo tempo, a constraint UNIQUE do banco
    barra o segundo e o serviço converte o erro em EmailAlreadyRegisteredError."""
    make_user(email="corrida@example.com")
    monkeypatch.setattr(users, "get_by_email", lambda *_: None)

    with pytest.raises(users.EmailAlreadyRegisteredError):
        users.create_user(
            db,
            UserCreate(email="corrida@example.com", full_name="Outra", password="segredo123"),
        )

    assert db.query(User).filter_by(email="corrida@example.com").count() == 1
