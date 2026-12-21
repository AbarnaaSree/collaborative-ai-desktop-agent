"""Small authenticated client for the existing REST API."""
from __future__ import annotations

import httpx
from cli.config import backend_url, get_token
from cli.url_security import validate_base_url


class APIError(RuntimeError):
    def __init__(self, status_code: int, message: str):
        super().__init__(message)
        self.status_code = status_code


class BackendClient:
    def __init__(self, base_url: str | None = None, token: str | None = None):
        try:
            self.base_url = validate_base_url(base_url if base_url is not None else backend_url())
        except ValueError as exc:
            raise APIError(400, str(exc)) from None
        self.token = token if token is not None else get_token()

    def request(self, method: str, path: str, *, params=None, json=None, allow_unauthenticated: bool = False):
        if not path.startswith("/") or path.startswith("//") or "?" in path or "#" in path or ".." in path.split("/"):
            raise APIError(400, "Invalid API path")
        if not self.token and not allow_unauthenticated:
            raise APIError(401, "Authentication expired or missing; run 'collab-agent auth login'.")
        headers = {"Authorization": f"Bearer {self.token}"} if self.token else {}
        try:
            response = httpx.request(method, f"{self.base_url}/api/v1{path}", headers=headers, params=params, json=json, timeout=20)
        except httpx.HTTPError as exc:
            raise APIError(503, f"Cannot reach backend at {self.base_url}") from exc
        if response.status_code >= 400:
            if response.status_code == 401:
                message = "Authentication expired or missing; run 'collab-agent auth login'."
            else:
                try:
                    detail = response.json().get("detail", response.text)
                except ValueError:
                    detail = response.text
                message = str(detail)
            raise APIError(response.status_code, message)
        if not response.content:
            return None
        return response.json()

    def get(self, path, **kwargs): return self.request("GET", path, **kwargs)
    def post(self, path, **kwargs): return self.request("POST", path, **kwargs)
