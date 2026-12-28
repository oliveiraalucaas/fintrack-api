from typing import Self

from pydantic import BaseModel, Field, field_validator, model_validator
from pydantic_core import PydanticCustomError

from app.services.whatsapp import normalize_number


class _NotificationFields(BaseModel):
    email_enabled: bool = Field(description="Receber o resumo diário por e-mail")
    days_ahead: int = Field(
        ge=1, le=7, description="Com quantos dias de antecedência avisar das contas a vencer"
    )
    whatsapp_enabled: bool = Field(
        default=False, description="Receber o resumo diário também pelo WhatsApp"
    )
    whatsapp_number: str | None = Field(
        default=None,
        description="Número do WhatsApp com DDD, como (11) 99999-0000 (outros países: com +)",
        examples=["(11) 99999-0000"],
    )


class NotificationSettings(_NotificationFields):
    """O que a pessoa manda: o número é validado e guardado só com dígitos."""

    @field_validator("whatsapp_number")
    @classmethod
    def normalize(cls, value: str | None) -> str | None:
        if value is None or not value.strip():
            return None
        try:
            return normalize_number(value)
        except ValueError as exc:  # sem o prefixo "Value error," na mensagem
            raise PydanticCustomError("whatsapp_number", str(exc)) from exc

    @model_validator(mode="after")
    def number_when_enabled(self) -> Self:
        if self.whatsapp_enabled and self.whatsapp_number is None:
            raise PydanticCustomError(
                "whatsapp_number", "informe o número do WhatsApp para ligar os avisos por lá"
            )
        return self


class NotificationSettingsRead(_NotificationFields):
    email: str
    can_receive: bool = Field(
        description="False quando esta conta não recebe (conta demo, ou fora da lista de "
        "permitidos enquanto o envio está em modo de teste)"
    )
    sending_configured: bool = Field(description="Se o servidor tem um provedor de e-mail")
    whatsapp_configured: bool = Field(description="Se o servidor está ligado ao WhatsApp")


class TestEmailResult(BaseModel):
    to: str
    bills: int
    budgets: int


class ChannelResult(BaseModel):
    sent: int
    nothing_new: int
    failed: int


class CronResult(BaseModel):
    checked: int
    not_allowed: int
    email: ChannelResult
    whatsapp: ChannelResult
