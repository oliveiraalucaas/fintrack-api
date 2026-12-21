from pydantic import BaseModel, Field


class Token(BaseModel):
    access_token: str
    token_type: str = "bearer"  # noqa: S105
    expires_in: int


class GoogleLogin(BaseModel):
    id_token: str = Field(min_length=20, max_length=4096)


class GoogleToken(Token):
    # true quando uma conta com senha foi ligada ao Google agora: a senha deixa de valer
    account_linked: bool = False
