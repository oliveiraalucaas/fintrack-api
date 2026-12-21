from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.security import hash_password, verify_password
from app.models.user import User
from app.schemas.user import UserCreate
from app.services.categories import add_default_categories
from app.services.categorization import add_default_rules


class EmailAlreadyRegisteredError(Exception):
    pass


def get_by_email(db: Session, email: str) -> User | None:
    return db.scalar(select(User).where(User.email == email.strip().lower()))


def create_user(db: Session, data: UserCreate) -> User:
    if get_by_email(db, data.email) is not None:
        raise EmailAlreadyRegisteredError
    user = User(
        email=data.email,
        full_name=data.full_name,
        hashed_password=hash_password(data.password),
    )
    db.add(user)
    try:
        db.flush()
        add_default_categories(db, user.id)
        db.flush()
        add_default_rules(db, user.id)
        db.commit()
    except IntegrityError as exc:  # corrida entre dois cadastros com o mesmo e-mail
        db.rollback()
        raise EmailAlreadyRegisteredError from exc
    db.refresh(user)
    return user


def authenticate(db: Session, email: str, password: str) -> User | None:
    user = get_by_email(db, email)
    if not verify_password(password, user.hashed_password if user else None):
        return None
    if user is None or not user.is_active:
        return None
    return user
