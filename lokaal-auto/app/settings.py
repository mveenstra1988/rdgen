from __future__ import annotations

import hashlib
import json
import os
import secrets
import uuid
from typing import Any

from app.paths import settings_path

PROVIDERS = ("openai", "anthropic", "cursor", "gemini", "openai_compat")


def default_workspace() -> str:
    if os.environ.get("LOKAAL_AUTO_HOME", "").strip() or os.environ.get("PYTEST_CURRENT_TEST"):
        return ""
    from pathlib import Path

    for path in (
        Path("/Users/mveenstra/AI-projecten"),
        Path("/Users/mveenstra/AI-projecten/rdgen"),
        Path.home() / "AI-projecten",
        Path.home(),
    ):
        if path.is_dir():
            return str(path)
    return ""


def _default() -> dict[str, Any]:
    return {
        "lmstudio_url": "http://127.0.0.1:1234/v1",
        "quality_review": True,
        "lan_enabled": False,
        "pin_salt": "",
        "pin_hash": "",
        "accounts": [],
        "subscriptions": [],
        "use_cli": {"claude": True, "codex": True, "cursor": True, "gemini": True, "grok": True},
        "workspace": "",
        "workspace_defaulted": False,
        "instructions": "",
        "custom_style": "",
        "memory_on": True,
        "servicehub_url": "https://servicehub.vitwerkplek.nl",
        "servicehub_token_file": "",
        "servicehub_employee": "mike@veenstrait.nl",
        "servicehub_persona": "saskia",
        "servicehub_auto_send": False,
        "source_settings": {},
        "start": {},
        "theme": "auto",
    }


def load() -> dict[str, Any]:
    path = settings_path()
    data = _default()
    if path.is_file():
        try:
            raw = json.loads(path.read_text(encoding="utf-8"))
        except json.JSONDecodeError:
            raw = {}
        if isinstance(raw, dict):
            data.update({k: raw[k] for k in data if k in raw})
            if not isinstance(data.get("accounts"), list):
                data["accounts"] = []
            if not isinstance(data.get("subscriptions"), list):
                data["subscriptions"] = []
            if not isinstance(data.get("use_cli"), dict):
                data["use_cli"] = _default()["use_cli"]
            if not isinstance(data.get("source_settings"), dict):
                data["source_settings"] = {}
            for name in ("claude", "codex", "cursor", "gemini", "grok"):
                data["use_cli"].setdefault(name, True)
    if not str(data.get("workspace") or "").strip():
        chosen = default_workspace()
        if chosen:
            data["workspace"] = chosen
            data["workspace_defaulted"] = True
            if path.is_file() or not os.environ.get("LOKAAL_AUTO_HOME", "").strip():
                try:
                    save(data)
                except OSError:
                    pass
    return data


def save(data: dict[str, Any]) -> dict[str, Any]:
    path = settings_path()
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    try:
        os.chmod(path, 0o600)
    except OSError:
        pass
    return data


def _servicehub_token_set(data: dict[str, Any]) -> bool:
    from app.servicehub import token_from_settings

    return bool(token_from_settings(data))


THEMES = ("auto", "light", "dark")


def theme_of(data: dict[str, Any]) -> str:
    value = str(data.get("theme") or "auto")
    return value if value in THEMES else "auto"


def set_theme(value: str) -> str:
    if value not in THEMES:
        raise ValueError("Kies Auto, Licht of Donker.")
    data = load()
    data["theme"] = value
    save(data)
    return value


def public_settings() -> dict[str, Any]:
    data = load()
    return {
        "lmstudio_url": data["lmstudio_url"],
        "quality_review": bool(data["quality_review"]),
        "lan_enabled": bool(data["lan_enabled"]),
        "pin_set": bool(data.get("pin_hash")),
        "use_cli": data["use_cli"],
        "workspace": data.get("workspace") or "",
        "workspace_note": (
            "Werkmap stond leeg. Nu: " + str(data.get("workspace") or "")
            if data.get("workspace_defaulted")
            else ""
        ),
        "instructions": data.get("instructions") or "",
        "custom_style": data.get("custom_style") or "",
        "theme": theme_of(data),
        "accounts": [],
        "subscriptions": [_public_subscription(item) for item in data.get("subscriptions") or [] if isinstance(item, dict)],
        "servicehub_url": data.get("servicehub_url") or "https://servicehub.vitwerkplek.nl",
        "servicehub_token_file": data.get("servicehub_token_file") or "",
        "servicehub_token_set": _servicehub_token_set(data),
        "servicehub_employee": data.get("servicehub_employee") or "mike@veenstrait.nl",
        "servicehub_persona": data.get("servicehub_persona") or "saskia",
        "servicehub_auto_send": bool(data.get("servicehub_auto_send")),
        "source_settings": data.get("source_settings") if isinstance(data.get("source_settings"), dict) else {},
    }


SUBSCRIPTION_ENV = {
    "claude": "CLAUDE_CONFIG_DIR",
    "codex": "CODEX_HOME",
    "gemini": "GEMINI_CLI_HOME",
    "cursor": "CURSOR_CONFIG_DIR",
    "grok": "GROK_HOME",
}


def _public_subscription(item: dict[str, Any]) -> dict[str, Any]:
    provider = str(item.get("provider") or "")
    folder = str(item.get("config_dir") or "")
    env_name = SUBSCRIPTION_ENV.get(provider, "")
    binary = {"claude": "claude", "codex": "codex", "gemini": "gemini", "cursor": "cursor-agent", "grok": "grok"}.get(provider, "")
    login = f"{env_name}={folder} {binary} login" if provider in {"codex", "cursor", "grok"} else f"{env_name}={folder} {binary} auth login"
    if provider == "gemini":
        login = f"{env_name}={folder} gemini"
    return {
        "id": item.get("id"),
        "provider": provider,
        "label": item.get("label"),
        "config_dir": folder,
        "login": login,
    }


def add_subscription(payload: dict[str, Any]) -> dict[str, Any]:
    from app.paths import home

    provider = str(payload.get("provider") or "").strip()
    if provider == "antigravity":
        raise ValueError("Antigravity houdt één login per computer. Een extra Gemini-abonnement gaat via de Gemini CLI.")
    if provider not in SUBSCRIPTION_ENV:
        raise ValueError("Dit abonnement kan niet apart worden gekoppeld.")
    data = load()
    sub_id = uuid.uuid4().hex[:10]
    folder = home() / "subscriptions" / sub_id
    folder.mkdir(parents=True, exist_ok=True)
    if provider == "codex":
        config = folder / "config.toml"
        if not config.exists():
            config.write_text('cli_auth_credentials_store = "file"\n', encoding="utf-8")
    item = {
        "id": sub_id,
        "provider": provider,
        "label": str(payload.get("label") or provider)[:80],
        "config_dir": str(folder),
    }
    data.setdefault("subscriptions", []).append(item)
    save(data)
    return _public_subscription(item)


def delete_subscription(sub_id: str) -> None:
    data = load()
    data["subscriptions"] = [item for item in data.get("subscriptions") or [] if item.get("id") != sub_id]
    save(data)


def _public_account(account: dict[str, Any]) -> dict[str, Any]:
    key = str(account.get("api_key") or "")
    return {
        "id": account.get("id"),
        "provider": account.get("provider"),
        "label": account.get("label"),
        "base_url": account.get("base_url") or "",
        "api_key_set": bool(key),
        "api_key_preview": (key[:4] + "…" + key[-2:]) if len(key) > 8 else ("***" if key else ""),
    }


def update_settings(payload: dict[str, Any]) -> dict[str, Any]:
    data = load()
    if "workspace" in payload:
        data["workspace"] = str(payload.get("workspace") or "").strip()
        data["workspace_defaulted"] = False
    if "instructions" in payload:
        data["instructions"] = str(payload.get("instructions") or "").strip()[:4000]
    if "custom_style" in payload:
        data["custom_style"] = str(payload.get("custom_style") or "").strip()[:2000]
    if "lmstudio_url" in payload:
        data["lmstudio_url"] = str(payload.get("lmstudio_url") or "").rstrip("/")
    if "quality_review" in payload:
        data["quality_review"] = bool(payload.get("quality_review"))
    if "use_cli" in payload and isinstance(payload["use_cli"], dict):
        for name in ("claude", "codex", "cursor", "gemini", "grok"):
            if name in payload["use_cli"]:
                data["use_cli"][name] = bool(payload["use_cli"][name])
    if "servicehub_url" in payload:
        from app.servicehub import servicehub_url

        data["servicehub_url"] = servicehub_url(str(payload.get("servicehub_url") or ""))
    if "servicehub_token_file" in payload:
        data["servicehub_token_file"] = str(payload.get("servicehub_token_file") or "").strip()
    if "servicehub_employee" in payload:
        data["servicehub_employee"] = str(payload.get("servicehub_employee") or "").strip() or "mike@veenstrait.nl"
    if "servicehub_persona" in payload:
        persona = str(payload.get("servicehub_persona") or "saskia").strip().lower()
        if persona not in {"saskia", "richard", "rick"}:
            raise ValueError("Kies Saskia, Richard of Rick.")
        data["servicehub_persona"] = persona
    if "servicehub_auto_send" in payload:
        data["servicehub_auto_send"] = bool(payload.get("servicehub_auto_send"))
    if "lan_enabled" in payload:
        data["lan_enabled"] = bool(payload.get("lan_enabled"))
    pin = payload.get("pin")
    if isinstance(pin, str) and pin.strip():
        salt = secrets.token_hex(8)
        data["pin_salt"] = salt
        data["pin_hash"] = _hash_pin(pin.strip(), salt)
    if data["lan_enabled"] and not data.get("pin_hash"):
        raise ValueError("Zet eerst een pincode voordat de telefoon erbij kan.")
    save(data)
    return public_settings()


def add_account(payload: dict[str, Any]) -> dict[str, Any]:
    raise ValueError("Deze app gebruikt alleen abonnementen, geen sleutels.")
    provider = str(payload.get("provider") or "").strip()
    if provider not in PROVIDERS:
        raise ValueError("Onbekende aanbieder.")
    key = str(payload.get("api_key") or "").strip()
    if provider != "openai_compat" and not key:
        raise ValueError("Vul een sleutel in.")
    data = load()
    account = {
        "id": str(payload.get("id") or uuid.uuid4().hex[:10]),
        "provider": provider,
        "label": str(payload.get("label") or provider)[:80],
        "api_key": key,
        "base_url": str(payload.get("base_url") or "").rstrip("/"),
    }
    data["accounts"] = [a for a in data["accounts"] if a.get("id") != account["id"]]
    data["accounts"].append(account)
    save(data)
    return _public_account(account)


def delete_account(account_id: str) -> None:
    data = load()
    data["accounts"] = [a for a in data["accounts"] if a.get("id") != account_id]
    save(data)


def pin_ok(pin: str) -> bool:
    data = load()
    if not data.get("pin_hash") or not data.get("pin_salt"):
        return False
    return secrets.compare_digest(data["pin_hash"], _hash_pin(pin, data["pin_salt"]))


def _hash_pin(pin: str, salt: str) -> str:
    return hashlib.sha256(f"{salt}:{pin}".encode("utf-8")).hexdigest()
