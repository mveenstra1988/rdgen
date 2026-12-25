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


def _all() -> list[dict[str, Any]]:
    chats = _read(chats_path(), [])
    return chats if isinstance(chats, list) else []


def list_chats(query: str = "", project_id: str = "", include_incognito: bool = False) -> list[dict[str, Any]]:
    chats = _all()
    chats.sort(key=lambda c: c.get("updated") or 0, reverse=True)
    needle = (query or "").strip().lower()
    found = []
    for chat in chats:
        if not isinstance(chat, dict) or not chat.get("id"):
            continue
        if chat.get("incognito") and not include_incognito:
            continue
        if chat.get("archived") and not include_incognito:
            continue
        if project_id and chat.get("project_id") != project_id:
            continue
        blob = str(chat.get("title") or "")
        if needle:
            blob += " " + " ".join(str(msg.get("content") or "") for msg in chat.get("messages") or [])
            if needle not in blob.lower():
                continue
        found.append(
            {
                "id": chat.get("id"),
                "title": chat.get("title") or "Nieuwe chat",
                "updated": chat.get("updated"),
                "project_id": chat.get("project_id") or "",
                "style": chat.get("style") or "gewoon",
                "archived": bool(chat.get("archived")),
                "role": chat.get("role") or "",
                "pinned": bool(chat.get("pinned")),
            }
        )
    return found


def get_chat(chat_id: str) -> dict[str, Any] | None:
    for chat in _all():
        if isinstance(chat, dict) and chat.get("id") == chat_id:
            return chat
    return None


def create_chat(
    project_id: str = "",
    style: str = "gewoon",
    incognito: bool = False,
    title: str = "Nieuwe chat",
) -> dict[str, Any]:
    chats = _all()
    now = time.time()
    style = style if style in {"gewoon", "kort", "uitleg", "formeel", "eigen"} else "gewoon"
    chat = {
        "id": uuid.uuid4().hex[:12],
        "title": title or "Nieuwe chat",
        "created": now,
        "updated": now,
        "messages": [],
        "project_id": project_id or "",
        "style": style,
        "incognito": bool(incognito),
        "model": "auto",
        "work_mode": "agent",
        "permission": "vragen",
        "thinking": False,
        "study": False,
        "goal": "",
        "personalized": True,
        "archived": False,
        "pinned": False,
        "rules": "",
        "resume": "",
        "resume_partial": "",
        "brief": "",
        "last_pack": "",
        "approve_once": False,
    }
    chats.append(chat)
    _write(chats_path(), chats)
    return chat


def save_chat(chat: dict[str, Any]) -> dict[str, Any]:
    chats = _all()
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


def existing_origins() -> set[str]:
    found = set()
    for chat in _all():
        if isinstance(chat, dict) and chat.get("origin"):
            found.add(str(chat.get("origin")))
    return found


def upsert_chats(new_chats: list[dict[str, Any]]) -> int:
    chats = _all()
    origins = existing_origins()
    added = 0
    now = time.time()
    for chat in new_chats:
        if not isinstance(chat, dict) or not chat.get("messages"):
            continue
        origin = str(chat.get("origin") or "")
        if origin and origin in origins:
            continue
        chat["updated"] = chat.get("updated") or now
        chats.append(chat)
        added += 1
        if origin:
            origins.add(origin)
    if added:
        _write(chats_path(), chats)
    return added


def delete_chat(chat_id: str) -> None:
    chats = [c for c in _all() if not (isinstance(c, dict) and c.get("id") == chat_id)]
    _write(chats_path(), chats)


def account_state() -> dict[str, Any]:
    data = _read(state_path(), {})
    return data if isinstance(data, dict) else {}


def save_account_state(data: dict[str, Any]) -> None:
    _write(state_path(), data)
