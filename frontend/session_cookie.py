"""Mantém o login quando a página é recarregada.

O Streamlit guarda a sessão só na memória da aba: recarregar começa uma sessão nova, vazia.
Quem entra com o Google volta sozinho (o Streamlit guarda o cookie do Google), mas quem
entra com senha caía de novo no login. Aqui o token da API fica num cookie do navegador,
que vence junto com o token.

Tudo passa por um componente v2 sem nada na tela, que roda na própria página:
- logado, grava o token no cookie;
- depois de sair (ou com o token vencido), apaga o cookie;
- na tela de login, lê o cookie e devolve o token para o Python, uma vez por carregamento
  da página.

A leitura é feita no navegador, e não com `st.context.cookies`, porque no Streamlit
Community Cloud o cookie não chega ao app (o proxy não o repassa). O token entra pelo `data`
(nunca no HTML ou no JS) e é codificado antes de ir para o cookie.
"""

import base64
import binascii
import json
import time
from pathlib import Path

import streamlit as st

LOADED_MTIME = Path(__file__).stat().st_mtime_ns
NAME = "fintrack_session"

_JS = """\
export default function (component) {
  const { data, setTriggerValue } = component
  if (!data || !data.name) return
  const secure = window.location.protocol === "https:" ? "; Secure" : ""
  const write = (value, maxAge) => {
    document.cookie = `${data.name}=${value}; Path=/; Max-Age=${maxAge}; SameSite=Lax${secure}`
  }
  if (data.mode === "write") {
    write(encodeURIComponent(data.token), Math.max(0, Math.floor(data.max_age)))
  } else if (data.mode === "erase") {
    write("", 0)
  } else if (data.mode === "read" && !window.__fintrackSessionRead) {
    // uma vez por carregamento: se o token não servir, a página não fica mandando de novo
    window.__fintrackSessionRead = true
    const prefix = `${data.name}=`
    const found = document.cookie.split("; ").find((c) => c.startsWith(prefix))
    const value = found ? decodeURIComponent(found.slice(prefix.length)) : ""
    if (value) setTriggerValue("saved", value)
  }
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


def forget() -> None:
    """Apaga o cookie nas próximas execuções (chamar depois de limpar a sessão, ao sair).

    Vale até a página recarregar: nesta aba, o login não volta sozinho."""
    st.session_state["_cookie_erase"] = True


def sync(token: str | None) -> str | None:
    """Desenha o componente uma vez por execução e devolve o token lido do navegador
    (só na tela de login, na execução em que ele chegou)."""
    if token:
        data = {"name": NAME, "mode": "write", "token": token, "max_age": seconds_left(token)}
    elif st.session_state.get("_cookie_erase"):
        data = {"name": NAME, "mode": "erase"}
    else:
        data = {"name": NAME, "mode": "read"}
    result = _COOKIE(key="session-cookie", data=data, height=0, on_saved_change=lambda: None)
    saved = getattr(result, "saved", None) if data["mode"] == "read" else None
    return saved if isinstance(saved, str) and saved else None
