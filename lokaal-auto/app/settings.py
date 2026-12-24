from __future__ import annotations

import hashlib
import json
import os
import secrets
import uuid
from typing import Any

from app.paths import settings_path

PROVIDERS = ("openai", "anthropic", "cursor", "gemini", "openai_compat")


def _default() -> dict[str, Any]:
    return {
        "lmstudio_url": "http://127.0.0.1:1234/v1",
        "quality_review": False,
        "lan_enabled": False,
        "pin_salt": "",
        "pin_hash": "",
        "accounts": [],
        "use_cli": {"claude": True, "codex": True, "cursor": True, "gemini": True},
        "workspace": "",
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
            if not isinstance(data.get("use_cli"), dict):
                data["use_cli"] = _default()["use_cli"]
            for name in ("claude", "codex", "cursor", "gemini"):
                data["use_cli"].setdefault(name, True)
    return data


def save(data: dict[str, Any]) -> dict[str, Any]:
    path = settings_path()
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    try:
        os.chmod(path, 0o600)
    except OSError:
        pass
    return data


def public_settings() -> dict[str, Any]:
    data = load()
    return {
        "lmstudio_url": data["lmstudio_url"],
        "quality_review": bool(data["quality_review"]),
        "lan_enabled": bool(data["lan_enabled"]),
        "pin_set": bool(data.get("pin_hash")),
        "use_cli": data["use_cli"],
        "workspace": data.get("workspace") or "",
        "accounts": [_public_account(a) for a in data["accounts"] if isinstance(a, dict)],
    }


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
    if "lmstudio_url" in payload:
        data["lmstudio_url"] = str(payload.get("lmstudio_url") or "").rstrip("/")
    if "quality_review" in payload:
        data["quality_review"] = bool(payload.get("quality_review"))
    if "use_cli" in payload and isinstance(payload["use_cli"], dict):
        for name in ("claude", "codex", "cursor", "gemini"):
            if name in payload["use_cli"]:
                data["use_cli"][name] = bool(payload["use_cli"][name])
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
