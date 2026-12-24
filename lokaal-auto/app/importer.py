"""Chats rechtstreeks uit lokale Claude-, ChatGPT- en Cursor-gegevens halen."""

from __future__ import annotations

import json
import sqlite3
import time
import uuid
import zipfile
from pathlib import Path
from typing import Any

from app import store

HOME = Path.home()
LIMIT = 250


def _text(value: Any) -> str:
    if isinstance(value, str):
        return value.strip()
    if isinstance(value, list):
        parts = []
        for item in value:
            if isinstance(item, str):
                parts.append(item)
            elif isinstance(item, dict):
                parts.append(str(item.get("text") or item.get("content") or ""))
        return "\n".join(p for p in parts if p).strip()
    if isinstance(value, dict):
        return _text(value.get("text") or value.get("content") or "")
    return ""


def _chat(source: str, title: str, messages: list[dict[str, str]], origin: str) -> dict[str, Any] | None:
    clean = [m for m in messages if m.get("content")]
    if len(clean) < 1:
        return None
    now = time.time()
    return {
        "id": uuid.uuid4().hex[:12],
        "title": (title or "Import")[:80],
        "created": now,
        "updated": now,
        "source": source,
        "origin": origin,
        "messages": [
            {"id": uuid.uuid4().hex[:10], "role": m["role"], "content": m["content"][:20000]}
            for m in clean
            if m.get("role") in {"user", "assistant"}
        ],
    }


def _from_jsonl(path: Path, source: str) -> dict[str, Any] | None:
    messages: list[dict[str, str]] = []
    title = path.stem
    try:
        lines = path.read_text(encoding="utf-8", errors="replace").splitlines()
    except OSError:
        return None
    for line in lines:
        try:
            row = json.loads(line)
        except json.JSONDecodeError:
            continue
        if not isinstance(row, dict):
            continue
        payload = row.get("payload") if isinstance(row.get("payload"), dict) else row
        role = payload.get("role") or row.get("type")
        if role in {"user", "assistant"}:
            content = _text(payload.get("content") or payload.get("text") or row.get("message"))
            if content:
                messages.append({"role": role, "content": content})
                if role == "user" and title == path.stem:
                    title = content[:60]
        message = row.get("message")
        if isinstance(message, dict) and message.get("role") in {"user", "assistant"}:
            content = _text(message.get("content"))
            if content:
                messages.append({"role": message["role"], "content": content})
    return _chat(source, title, messages, str(path))


def import_claude() -> list[dict[str, Any]]:
    found: list[dict[str, Any]] = []
    roots = [
        HOME / ".claude" / "projects",
        HOME / "Library" / "Application Support" / "Claude" / "claude-code-sessions",
        HOME / "Library" / "Application Support" / "Claude" / "local-agent-mode-sessions",
    ]
    for root in roots:
        if not root.exists():
            continue
        for path in root.rglob("*"):
            if path.suffix.lower() not in {".jsonl", ".json"} or not path.is_file():
                continue
            chat = _from_jsonl(path, "claude") if path.suffix == ".jsonl" else _from_claude_json(path)
            if chat:
                found.append(chat)
            if len(found) >= LIMIT:
                return found
    return found


def _from_claude_json(path: Path) -> dict[str, Any] | None:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        return None
    messages = []
    rows = data if isinstance(data, list) else data.get("messages") or data.get("transcript") or []
    if isinstance(rows, list):
        for row in rows:
            if isinstance(row, dict) and row.get("role") in {"user", "assistant"}:
                content = _text(row.get("content") or row.get("text"))
                if content:
                    messages.append({"role": row["role"], "content": content})
    title = path.stem
    if isinstance(data, dict):
        title = str(data.get("title") or data.get("name") or title)
    return _chat("claude", title, messages, str(path))


def import_chatgpt() -> list[dict[str, Any]]:
    found: list[dict[str, Any]] = []
    codex = HOME / ".codex" / "sessions"
    if codex.exists():
        for path in sorted(codex.rglob("*.jsonl")):
            chat = _from_jsonl(path, "chatgpt")
            if chat:
                found.append(chat)
            if len(found) >= LIMIT:
                return found
    classic = HOME / "Library" / "Application Support" / "com.openai.chat"
    if classic.exists():
        for folder in classic.glob("conversations-*"):
            if "conversations-v" in folder.name:
                continue
            for path in folder.glob("*.json"):
                chat = _from_chatgpt_conversation(_read_json(path), "chatgpt", str(path))
                if chat:
                    found.append(chat)
    for export in _chatgpt_exports():
        found.extend(export)
        if len(found) >= LIMIT:
            break
    return found[:LIMIT]


def _read_json(path: Path) -> Any:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        return None


def _chatgpt_exports() -> list[list[dict[str, Any]]]:
    groups = []
    spots = [HOME / "Downloads", HOME / "Desktop", HOME / "Documents"]
    for folder in spots:
        if not folder.is_dir():
            continue
        for path in list(folder.glob("conversations.json")) + list(folder.glob("*.zip")):
            chats = _parse_chatgpt_export(path)
            if chats:
                groups.append(chats)
    return groups


def _parse_chatgpt_export(path: Path) -> list[dict[str, Any]]:
    data = None
    if path.suffix == ".json":
        data = _read_json(path)
    elif path.suffix == ".zip":
        try:
            with zipfile.ZipFile(path) as zf:
                name = next((n for n in zf.namelist() if n.endswith("conversations.json")), "")
                if name:
                    data = json.loads(zf.read(name))
        except Exception:
            return []
    if not isinstance(data, list):
        return []
    chats = []
    for item in data:
        chat = _from_chatgpt_conversation(item, "chatgpt", str(path))
        if chat:
            chats.append(chat)
    return chats


def _from_chatgpt_conversation(data: Any, source: str, origin: str) -> dict[str, Any] | None:
    if not isinstance(data, dict):
        return None
    mapping = data.get("mapping")
    messages: list[dict[str, str]] = []
    if isinstance(mapping, dict):
        nodes = []
        for node in mapping.values():
            if not isinstance(node, dict):
                continue
            msg = node.get("message") or {}
            role = ((msg.get("author") or {}).get("role")) if isinstance(msg, dict) else None
            content = _text(((msg.get("content") or {}).get("parts")) if isinstance(msg, dict) else "")
            created = msg.get("create_time") or 0
            if role in {"user", "assistant"} and content:
                nodes.append((created or 0, role, content))
        nodes.sort(key=lambda item: item[0] or 0)
        messages = [{"role": role, "content": content} for _t, role, content in nodes]
    title = str(data.get("title") or "ChatGPT")
    return _chat(source, title, messages, origin)


def _cursor_db() -> Path | None:
    candidates = [
        HOME / "Library" / "Application Support" / "Cursor" / "User" / "globalStorage" / "state.vscdb",
        HOME / ".config" / "Cursor" / "User" / "globalStorage" / "state.vscdb",
    ]
    for path in candidates:
        if path.is_file():
            return path
    return None


def import_cursor() -> list[dict[str, Any]]:
    db = _cursor_db()
    if not db:
        return []
    found: list[dict[str, Any]] = []
    try:
        con = sqlite3.connect(f"file:{db}?mode=ro", uri=True)
    except sqlite3.Error:
        return []
    try:
        rows = con.execute(
            "SELECT key, value FROM cursorDiskKV WHERE key LIKE 'composerData:%'"
        ).fetchall()
        for key, value in rows:
            composer_id = str(key).split(":", 1)[-1]
            try:
                meta = json.loads(value)
            except Exception:
                continue
            if not isinstance(meta, dict):
                continue
            messages = _cursor_messages(con, composer_id, meta)
            chat = _chat("cursor", str(meta.get("name") or "Cursor"), messages, composer_id)
            if chat:
                found.append(chat)
            if len(found) >= LIMIT:
                break
    except sqlite3.Error:
        return found
    finally:
        con.close()
    return found


def _cursor_messages(con: sqlite3.Connection, composer_id: str, meta: dict[str, Any]) -> list[dict[str, str]]:
    messages: list[dict[str, str]] = []
    headers = meta.get("fullConversationHeadersOnly") or []
    if isinstance(headers, list) and headers:
        for header in headers:
            if not isinstance(header, dict):
                continue
            bubble_id = header.get("bubbleId")
            if not bubble_id:
                continue
            row = con.execute(
                "SELECT value FROM cursorDiskKV WHERE key = ?",
                (f"bubbleId:{composer_id}:{bubble_id}",),
            ).fetchone()
            if not row:
                continue
            try:
                bubble = json.loads(row[0])
            except Exception:
                continue
            role = "user" if bubble.get("type") == 1 else "assistant" if bubble.get("type") == 2 else ""
            content = _text(bubble.get("text"))
            if role and content:
                messages.append({"role": role, "content": content})
        return messages
    legacy = meta.get("conversation") or meta.get("conversationMap") or []
    if isinstance(legacy, dict):
        legacy = list(legacy.values())
    if isinstance(legacy, list):
        for bubble in legacy:
            if not isinstance(bubble, dict):
                continue
            role = "user" if bubble.get("type") == 1 else "assistant" if bubble.get("type") == 2 else bubble.get("role")
            content = _text(bubble.get("text") or bubble.get("content"))
            if role in {"user", "assistant"} and content:
                messages.append({"role": role, "content": content})
    return messages


def preview() -> dict[str, Any]:
    groups = {
        "claude": import_claude(),
        "chatgpt": import_chatgpt(),
        "cursor": import_cursor(),
    }
    return {
        "sources": {
            name: [{"title": chat["title"], "messages": len(chat["messages"]), "origin": chat.get("origin")} for chat in chats]
            for name, chats in groups.items()
        },
        "counts": {name: len(chats) for name, chats in groups.items()},
    }


def run_import(sources: list[str] | None = None) -> dict[str, Any]:
    wanted = sources or ["claude", "chatgpt", "cursor"]
    loaders = {"claude": import_claude, "chatgpt": import_chatgpt, "cursor": import_cursor}
    imported = 0
    counts = {}
    for name in wanted:
        loader = loaders.get(name)
        if not loader:
            continue
        chats = loader()
        counts[name] = len(chats)
        for chat in chats:
            if not chat["messages"]:
                continue
            store.save_chat(chat)
            imported += 1
    return {"ok": True, "imported": imported, "counts": counts}
