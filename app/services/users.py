from dataclasses import dataclass
from datetime import UTC, datetime

from sqlalchemy import delete, exists, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.google import GoogleIdentity
from app.core.security import hash_password, verify_password
from app.models.enums import WorkspaceRole
from app.models.rate_limit import RateLimitBucket
from app.models.user import User
from app.models.workspace import Workspace, WorkspaceMember
from app.schemas.user import UserCreate
from app.services import rate_limit, workspaces
from app.services.errors import ConflictError


class EmailAlreadyRegisteredError(Exception):
    pass


class GoogleAccountConflictError(Exception):
    """O e-mail já está ligado a outra conta Google."""


class InactiveUserError(Exception):
    pass


@dataclass(frozen=True)
class GoogleLoginResult:
    user: User
    linked: bool  # uma conta com senha acabou de ser ligada ao Google


def get_by_email(db: Session, email: str) -> User | None:
    return db.scalar(select(User).where(User.email == email.strip().lower()))


def _new_user_with_defaults(db: Session, user: User) -> User:
    """Grava o usuário novo com o workspace pessoal dele (sem dar commit)."""
    db.add(user)
    db.flush()
    workspaces.add_workspace(db, user.id, workspaces.PERSONAL_NAME, default=True)
    return user


def create_user(db: Session, data: UserCreate) -> User:
    if get_by_email(db, data.email) is not None:
        raise EmailAlreadyRegisteredError
    user = User(
        email=data.email,
        full_name=data.full_name,
        hashed_password=hash_password(data.password),
    )
    try:
        _new_user_with_defaults(db, user)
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


def _find_or_link_google(db: Session, identity: GoogleIdentity) -> GoogleLoginResult | None:
    user = db.scalar(select(User).where(User.google_sub == identity.sub))
    if user is not None:
        return GoogleLoginResult(user, linked=False)
    user = get_by_email(db, identity.email)
    if user is None:
        return None
    if not user.is_active:
        raise InactiveUserError
    if user.google_sub is not None:  # o e-mail já é de outra conta Google
        raise GoogleAccountConflictError
    # O cadastro com senha não confirma o e-mail; o Google confirma. Quem criou a conta
    # com este e-mail pode não ser o dono dele, então a senha e os tokens antigos deixam
    # de valer: a partir de agora a conta entra só pelo Google.
    linked = user.hashed_password is not None
    user.google_sub = identity.sub
    user.hashed_password = None
    user.tokens_valid_after = datetime.now(UTC)
    db.commit()
    return GoogleLoginResult(user, linked=linked)


def login_with_google(db: Session, identity: GoogleIdentity) -> GoogleLoginResult:
    """Entra com uma identidade do Google já validada: acha a conta, liga pelo e-mail
    ou cria uma nova. Continua valendo uma conta por e-mail."""
    for attempt in range(2):
        result = _find_or_link_google(db, identity)
        if result is None:
            user = User(email=identity.email, full_name=identity.name, google_sub=identity.sub)
            try:
                _new_user_with_defaults(db, user)
                db.commit()
            except IntegrityError:
                # corrida: outro login com o mesmo e-mail/conta Google criou a conta antes
                db.rollback()
                if attempt == 0:
                    continue
                raise
            db.refresh(user)
            result = GoogleLoginResult(user, linked=False)
        if not result.user.is_active:
            raise InactiveUserError
        return result
    raise AssertionError("unreachable")  # pragma: no cover


def delete_user(db: Session, user: User, *, force: bool = False) -> None:
    """Exclui a conta e os workspaces de que ela é dona (contas, transações,
    planejamento... vão em cascata).

    Apaga também o contador de tentativas de login por e-mail, a única outra tabela
    que guarda o e-mail da pessoa. Tokens já emitidos param de valer porque o usuário
    deixa de existir. Nos workspaces dos outros, a pessoa sai e o que ela lançou fica,
    sem autor.

    Se ela for dona de um workspace com outros membros, nada é apagado (ConflictError):
    antes é preciso transferir a posse ou remover os membros, para não apagar os dados
    de quem divide o workspace. `force` pula essa checagem (usado no reset da conta demo).
    """
    others = WorkspaceMember.__table__.alias("others")
    shared = list(
        db.scalars(
            select(Workspace.name)
            .join(WorkspaceMember, WorkspaceMember.workspace_id == Workspace.id)
            .where(
                WorkspaceMember.user_id == user.id,
                WorkspaceMember.role == WorkspaceRole.OWNER,
                exists().where(others.c.workspace_id == Workspace.id, others.c.user_id != user.id),
            )
            .order_by(Workspace.name)
        )
    )
    if shared and not force:
        raise ConflictError(
            "você é dono de workspaces com outros membros ("
            + ", ".join(shared)
            + "): transfira a posse ou remova os membros antes de excluir a conta"
        )
    db.execute(
        delete(RateLimitBucket).where(
            RateLimitBucket.key == f"{rate_limit.LOGIN_PER_ACCOUNT.name}:{user.email}"
        )
    )
    owned = select(WorkspaceMember.workspace_id).where(
        WorkspaceMember.user_id == user.id, WorkspaceMember.role == WorkspaceRole.OWNER
    )
    # só com `force` sobra alguém nesses workspaces; essa pessoa não fica sem nenhum
    left_behind = list(
        db.scalars(
            select(WorkspaceMember.user_id)
            .where(WorkspaceMember.workspace_id.in_(owned), WorkspaceMember.user_id != user.id)
            .distinct()
        )
    )
    db.execute(delete(Workspace).where(Workspace.id.in_(owned)))
    db.delete(user)
    db.flush()
    db.expire_all()
    for user_id in left_behind:
        workspaces.ensure_default(db, user_id)
    db.commit()
