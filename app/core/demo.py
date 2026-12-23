"""Contas da demonstração pública, recriadas a cada deploy pelo seed.

São duas: a que todo visitante usa (`DEMO_EMAIL`, configurável) e a da outra pessoa do
workspace compartilhado "Casa". Os totais do painel de administração não contam nenhuma
das duas, nem os workspaces delas.
"""

from app.core.config import get_settings

# a outra pessoa do workspace compartilhado: example.com não recebe e-mail, então ninguém
# consegue entrar com essa conta pelo Google
PARTNER_EMAIL = "rafael.demo@example.com"


def demo_emails() -> frozenset[str]:
    return frozenset({get_settings().demo_email, PARTNER_EMAIL})
