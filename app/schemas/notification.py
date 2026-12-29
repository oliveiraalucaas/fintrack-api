from pydantic import BaseModel, Field


class NotificationSettings(BaseModel):
    email_enabled: bool = Field(description="Receber o resumo diário por e-mail")
    days_ahead: int = Field(
        ge=1, le=7, description="Com quantos dias de antecedência avisar das contas a vencer"
    )


class NotificationSettingsRead(NotificationSettings):
    email: str
    can_receive: bool = Field(
        description="False quando este e-mail não recebe (conta demo, ou fora da lista de "
        "permitidos enquanto o envio está em modo de teste)"
    )
    sending_configured: bool = Field(description="Se o servidor tem um provedor de e-mail")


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
    whatsapp: ChannelResult = Field(description="Sempre zerado enquanto o WhatsApp está pausado")
