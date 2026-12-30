"""Cliente HTTP da FinTrack API usado pela interface Streamlit."""

import os
from pathlib import Path
from typing import Any

import httpx

DEFAULT_API_URL = "https://fintrack-api-psi.vercel.app"
TIMEOUT = httpx.Timeout(30.0)

# Carimbo do arquivo carregado: o app.py compara com o arquivo em disco e recarrega este
# módulo quando um deploy o troca sem reiniciar o processo.
LOADED_MTIME = Path(__file__).stat().st_mtime_ns


class ApiError(Exception):
    def __init__(self, status_code: int, detail: str) -> None:
        super().__init__(detail)
        self.status_code = status_code
        self.detail = detail


def api_url() -> str:
    return os.getenv("FINTRACK_API_URL", DEFAULT_API_URL).rstrip("/")


def _detail(response: httpx.Response) -> str:
    try:
        detail = response.json().get("detail", response.text)
    except ValueError:
        return response.text or response.reason_phrase
    if isinstance(detail, list):  # erros de validação do FastAPI
        return "; ".join(str(item.get("msg", item)) for item in detail)
    return str(detail)


class FinTrackClient:
    def __init__(
        self,
        token: str | None = None,
        base_url: str | None = None,
        workspace_id: int | None = None,
    ) -> None:
        self.base_url = base_url or api_url()
        self.token = token
        self.workspace_id = workspace_id

    def _headers(self) -> dict[str, str]:
        headers = {"Authorization": f"Bearer {self.token}"} if self.token else {}
        if self.workspace_id is not None:
            # em que workspace agir; sem ele, a API usa o workspace padrão da pessoa
            headers["X-Workspace-Id"] = str(self.workspace_id)
        return headers

    def _request(self, method: str, path: str, **kwargs: Any) -> httpx.Response:
        try:
            response = httpx.request(
                method,
                f"{self.base_url}{path}",
                headers=self._headers(),
                timeout=TIMEOUT,
                **kwargs,
            )
        except httpx.HTTPError as exc:
            raise ApiError(0, f"não foi possível falar com a API: {exc}") from exc
        if response.status_code >= 400:
            raise ApiError(response.status_code, _detail(response))
        return response

    # ---- autenticação
    def login(self, email: str, password: str) -> str:
        response = self._request(
            "POST", "/auth/login", data={"username": email, "password": password}
        )
        self.token = str(response.json()["access_token"])
        return self.token

    def google_login(self, id_token: str) -> dict[str, Any]:
        """Troca o ID token do Google pelo JWT da API."""
        body: dict[str, Any] = self._request(
            "POST", "/auth/google", json={"id_token": id_token}
        ).json()
        self.token = str(body["access_token"])
        return body

    def register(self, email: str, full_name: str, password: str) -> None:
        self._request(
            "POST",
            "/auth/register",
            json={"email": email, "full_name": full_name, "password": password},
        )

    # ---- genéricos
    def get(self, path: str, **params: Any) -> Any:
        clean = {k: v for k, v in params.items() if v is not None}
        return self._request("GET", path, params=clean).json()

    def post(self, path: str, json: Any = None) -> Any:
        response = self._request("POST", path, json=json)
        return response.json() if response.content else None

    def put(self, path: str, json: Any = None) -> Any:
        return self._request("PUT", path, json=json).json()

    def patch(self, path: str, json: Any = None) -> Any:
        return self._request("PATCH", path, json=json).json()

    def delete(self, path: str, **params: Any) -> Any:
        clean = {k: v for k, v in params.items() if v is not None}
        response = (
            self._request("DELETE", path, params=clean) if clean else self._request("DELETE", path)
        )
        return response.json() if response.content else None

    def download(self, path: str, **params: Any) -> bytes:
        clean = {k: v for k, v in params.items() if v is not None}
        return self._request("GET", path, params=clean).content

    def upload_statement(self, account_id: int, filename: str, content: bytes) -> Any:
        response = self._request(
            "POST",
            "/imports",
            data={"account_id": str(account_id)},
            files={"file": (filename, content)},
        )
        return response.json()

    def import_planning(self, filename: str, content: bytes, *, dry_run: bool) -> Any:
        """Planilha do Dashboard Financeiro (.xlsx); com `dry_run`, só a prévia."""
        response = self._request(
            "POST",
            "/planning/import",
            params={"dry_run": "true" if dry_run else "false"},
            files={"file": (filename, content)},
        )
        return response.json()
