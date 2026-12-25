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


SKIP_WORDS = {
    "vraag",
    "uitkomst",
    "lokaal",
    "antwoordt",
    "project",
    "deze",
    "voor",
    "naar",
    "over",
    "zijn",
    "wordt",
    "hebben",
    "graag",
    "even",
}


def _words(text: str) -> set[str]:
    found = set()
    for raw in (text or "").lower().replace("/", " ").replace(".", " ").split():
        word = "".join(ch for ch in raw if ch.isalnum())
        if len(word) >= 4 and word not in SKIP_WORDS:
            found.add(word)
    return found


def _short_line(line: str) -> str:
    clean = " ".join(line.split())
    if " | uitkomst: " in clean:
        left, right = clean.split(" | uitkomst: ", 1)
        return left[:180] + " | uitkomst: " + right[:220]
    return clean[:320]


def session_block(chat: dict[str, Any], question: str = "") -> str:
    if chat.get("incognito") or chat.get("customer"):
        return ""
    parts = []
    shared = text().strip()
    if shared:
        lines = [line for line in shared.splitlines() if line.strip()]
        asked = _words(question)
        picked = []
        if asked:
            seen = set()
            for line in reversed(lines):
                if not (asked & _words(line)):
                    continue
                short = _short_line(line)
                key = short.split(" | uitkomst: ", 1)[0]
                if key in seen:
                    continue
                seen.add(key)
                picked.append(short)
                if len(picked) >= 4:
                    break
            picked.reverse()
        elif lines:
            picked = [_short_line(line) for line in lines[-3:]]
        if picked:
            parts.append("Wat andere gesprekken al deden:\n" + "\n".join(picked)[:1200])
    project_id = str(chat.get("project_id") or "")
    role = str(chat.get("role") or "")
    wants_project = role in {"leider", "sub"} or any(
        word in (question or "").lower() for word in ("project", "leider", "status", "open", "eerder", "vorige")
    )
    if project_id and (wants_project or not question):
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
                    last = " ".join(str(msg.get("content")).split())[:180]
                    break
            other_role = str(other.get("role") or "")
            label = str(other.get("title") or "Gesprek")
            if other_role == "leider":
                label = "Leider: " + label
            elif other_role == "sub":
                label = "Sub-agent: " + label
            notes.append(f"- {label}: {last or 'nog geen antwoord'}")
            if len(notes) >= 6:
                break
        if notes:
            parts.append("Stand van dit project:\n" + "\n".join(notes))
    return "\n\n".join(parts)
