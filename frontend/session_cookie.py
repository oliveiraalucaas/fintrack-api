"""Mantém o login quando a página é recarregada.

O Streamlit guarda a sessão só na memória da aba: recarregar começa uma sessão nova, vazia.
Quem entra com o Google volta sozinho (o Streamlit guarda o cookie do Google), mas quem
entra com senha caía de novo no login. Aqui o token da API vai para um cookie do navegador
(que expira junto com o token) e, numa sessão nova, é lido de volta com
`st.context.cookies`.

O Streamlit lê cookies, mas não grava: a gravação é um componente v2 sem nada na tela que
só ajusta `document.cookie`. O token entra pelo `data` (nunca no HTML ou no JS) e é
codificado antes de ir para o cookie.
"""

import base64
import binascii
import json
import time
from pathlib import Path
from typing import Any

import streamlit as st

LOADED_MTIME = Path(__file__).stat().st_mtime_ns
NAME = "fintrack_session"

_JS = """\
export default function (component) {
  const { data } = component
  if (!data || !data.name) return
  const secure = window.location.protocol === "https:" ? "; Secure" : ""
  const value = data.token ? encodeURIComponent(data.token) : ""
  const maxAge = data.token ? Math.max(0, Math.floor(data.max_age)) : 0
  document.cookie = `${data.name}=${value}; Path=/; Max-Age=${maxAge}; SameSite=Lax${secure}`
}
"""

_COOKIE = st.components.v2.component("fintrack_session_cookie", js=_JS)


def seconds_left(token: str, now: float | None = None) -> int:
    """Quanto falta para o token expirar, lido do `exp` do JWT (0 se não der para ler).

    Não confere a assinatura: só decide quanto tempo o cookie vive. Quem confere o token
    é a API, a cada chamada."""
    try:
        payload = token.split(".")[1]
        claims = json.loads(base64.urlsafe_b64decode(payload + "=" * (-len(payload) % 4)))
        expires = float(claims["exp"])
    except (IndexError, KeyError, TypeError, ValueError, binascii.Error):
        return 0
    return max(0, int(expires - (time.time() if now is None else now)))


def saved_token() -> str | None:
    """O token guardado no navegador, como chegou no carregamento da página."""
    try:
        value: Any = st.context.cookies.get(NAME)
    except Exception:  # fora de uma sessão do navegador (testes, scripts)
        return None
    return value if isinstance(value, str) and value else None


def remember(token: str) -> None:
    """Grava o token no cookie. Desenhado a cada execução logada: sem nada na tela e
    idempotente, e não some se a página for reexecutada logo depois do login."""
    _COOKIE(
        key="session-cookie",
        data={"name": NAME, "token": token, "max_age": seconds_left(token)},
        height=0,
    )


def forget() -> None:
    """Pede para apagar o cookie (chamar depois de limpar a sessão, ao sair)."""
    st.session_state["_cookie_forget"] = True


def note_forget() -> None:
    """Registra o pedido de apagar. A página continua vendo o cookie antigo em
    `st.context.cookies` até recarregar, então ele fica marcado como ignorado para não
    entrar de novo sozinho."""
    if st.session_state.pop("_cookie_forget", False):
        st.session_state["_cookie_ignored"] = saved_token() or ""


def erase() -> None:
    """Deslogado depois de sair (ou com o token vencido): apaga o cookie do navegador."""
    if "_cookie_ignored" in st.session_state:
        _COOKIE(key="session-cookie", data={"name": NAME, "token": ""}, height=0)
