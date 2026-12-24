from __future__ import annotations

import json
import time
import uuid
from typing import Any

from app.paths import chats_path, state_path


def _read(path, fallback):
    if not path.is_file():
        return fallback
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError:
        return fallback
    return data


def _write(path, data) -> None:
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def list_chats() -> list[dict[str, Any]]:
    chats = _read(chats_path(), [])
    if not isinstance(chats, list):
        return []
    chats.sort(key=lambda c: c.get("updated") or 0, reverse=True)
    return [
        {
            "id": c.get("id"),
            "title": c.get("title") or "Nieuwe chat",
            "updated": c.get("updated"),
        }
        for c in chats
        if isinstance(c, dict) and c.get("id")
    ]


def get_chat(chat_id: str) -> dict[str, Any] | None:
    for chat in _read(chats_path(), []):
        if isinstance(chat, dict) and chat.get("id") == chat_id:
            return chat
    return None


def create_chat() -> dict[str, Any]:
    chats = _read(chats_path(), [])
    if not isinstance(chats, list):
        chats = []
    now = time.time()
    chat = {
        "id": uuid.uuid4().hex[:12],
        "title": "Nieuwe chat",
        "created": now,
        "updated": now,
        "messages": [],
    }
    chats.append(chat)
    _write(chats_path(), chats)
    return chat


def save_chat(chat: dict[str, Any]) -> dict[str, Any]:
    chats = _read(chats_path(), [])
    if not isinstance(chats, list):
        chats = []
    chat["updated"] = time.time()
    replaced = False
    for i, existing in enumerate(chats):
        if isinstance(existing, dict) and existing.get("id") == chat.get("id"):
            chats[i] = chat
            replaced = True
            break
    if not replaced:
        chats.append(chat)
    _write(chats_path(), chats)
    return chat


def delete_chat(chat_id: str) -> None:
    chats = [c for c in _read(chats_path(), []) if not (isinstance(c, dict) and c.get("id") == chat_id)]
    _write(chats_path(), chats)


def account_state() -> dict[str, Any]:
    data = _read(state_path(), {})
    return data if isinstance(data, dict) else {}


def save_account_state(data: dict[str, Any]) -> None:
    _write(state_path(), data)
