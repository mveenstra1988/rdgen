"""Gedeelde kennis tussen chats. Klantwerk en gesprekken zonder geschiedenis blijven erbuiten."""

from __future__ import annotations

from typing import Any

from app.paths import home
from app import store

LIMIT = 24000


def _path():
    return home() / "gedeeld.md"


def text() -> str:
    path = _path()
    if not path.is_file():
        return ""
    return path.read_text(encoding="utf-8")[-LIMIT:]


def remember_turn(chat: dict[str, Any], question: str, answer: str) -> None:
    if chat.get("customer") or chat.get("incognito"):
        return
    if chat.get("role") in {"leider", "sub"}:
        return
    title = str(chat.get("title") or "Gesprek")[:60]
    project = str(chat.get("project_id") or "")
    line = (
        f"- [{title}]"
        + (f" project {project}" if project else "")
        + f" vraag: {' '.join(question.split())[:400]}"
        + f" | uitkomst: {' '.join(answer.split())[:700]}\n"
    )
    path = _path()
    previous = path.read_text(encoding="utf-8") if path.is_file() else ""
    path.write_text((previous + line)[-LIMIT:], encoding="utf-8")


def session_block(chat: dict[str, Any]) -> str:
    if chat.get("incognito") or chat.get("customer"):
        return ""
    parts = []
    shared = text().strip()
    if shared:
        parts.append("Wat andere gesprekken al deden:\n" + shared[-8000:])
    project_id = str(chat.get("project_id") or "")
    if project_id:
        notes = []
        for item in store.list_chats(project_id=project_id):
            if item.get("id") == chat.get("id"):
                continue
            other = store.get_chat(str(item.get("id") or ""))
            if not other or other.get("customer") or other.get("incognito"):
                continue
            last = ""
            for msg in reversed(other.get("messages") or []):
                if msg.get("role") == "assistant" and msg.get("content"):
                    last = " ".join(str(msg.get("content")).split())[:500]
                    break
            role = str(other.get("role") or "")
            label = str(other.get("title") or "Gesprek")
            if role == "leider":
                label = "Leider: " + label
            elif role == "sub":
                label = "Sub-agent: " + label
            notes.append(f"- {label}: {last or 'nog geen antwoord'}")
            if len(notes) >= 12:
                break
        if notes:
            parts.append("Stand van dit project:\n" + "\n".join(notes))
    return "\n\n".join(parts)
