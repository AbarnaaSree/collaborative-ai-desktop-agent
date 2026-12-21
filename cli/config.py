"""CLI configuration and credential storage."""
from __future__ import annotations

import json
import os
from pathlib import Path
from cli.url_security import validate_base_url

SERVICE = "collab-agent"


def config_path() -> Path:
    base = Path(os.environ.get("APPDATA") or Path.home() / ".config")
    return base / "collab-agent" / "config.json"


def load_config() -> dict:
    try:
        data = json.loads(config_path().read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def save_config(data: dict) -> None:
    path = config_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, indent=2), encoding="utf-8")
    try:
        path.chmod(0o600)
    except OSError:
        pass


def get_token() -> str | None:
    try:
        import keyring
        token = keyring.get_password(SERVICE, "access-token")
        if token:
            return token
    except Exception:
        pass
    return os.environ.get("COLLAB_AGENT_TOKEN") or None


def set_token(token: str) -> None:
    try:
        import keyring
        if keyring.get_keyring().priority > 0:
            keyring.set_password(SERVICE, "access-token", token)
            return
    except Exception as exc:
        raise RuntimeError("No usable OS credential store is available. Configure a keyring backend or set COLLAB_AGENT_TOKEN securely.") from exc
    raise RuntimeError("No usable OS credential store is available. Configure a keyring backend or set COLLAB_AGENT_TOKEN securely.")


def clear_token() -> None:
    try:
        import keyring
        keyring.delete_password(SERVICE, "access-token")
    except Exception:
        pass
    data = load_config()
    data.pop("access_token", None)
    save_config(data)


def backend_url() -> str:
    value = os.environ.get("COLLAB_AGENT_URL", load_config().get("backend_url", "http://127.0.0.1:8000"))
    return validate_base_url(value)


def set_backend_url(url: str) -> None:
    url = validate_base_url(url)
    data = load_config()
    data["backend_url"] = url
    save_config(data)
