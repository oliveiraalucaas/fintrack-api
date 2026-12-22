class DomainError(Exception):
    """Erro de regra de negócio, convertido em resposta HTTP pelos handlers em app.main."""

    status_code = 400

    def __init__(self, detail: str) -> None:
        super().__init__(detail)
        self.detail = detail


class NotFoundError(DomainError):
    status_code = 404


class ConflictError(DomainError):
    status_code = 409


class InvalidReferenceError(DomainError):
    """O corpo da requisição aponta para um recurso que não existe ou não é do usuário."""

    status_code = 422


class RateLimitedError(DomainError):
    status_code = 429

    def __init__(self, retry_after: int) -> None:
        super().__init__(f"muitas tentativas; tente novamente em {retry_after} s")
        self.retry_after = retry_after


class ForbiddenError(DomainError):
    """A pessoa participa do workspace, mas o papel dela não permite a ação."""

    status_code = 403
