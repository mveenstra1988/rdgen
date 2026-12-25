"""Chats, projecten, skills, regels en geheugen uit lokale Claude-, ChatGPT-, Codex- en Cursor-gegevens."""

from __future__ import annotations

import hashlib
import json
import sqlite3
import time
import uuid
import zipfile
from pathlib import Path
from typing import Any

from app import store

LIMIT = 0


def _home() -> Path:
    return Path.home()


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
        return _text(value.get("text") or value.get("content") or value.get("parts") or "")
    return ""


def _redact(text: str) -> str:
    try:
        from app.koppelingen import redact

        return redact(text or "")
    except Exception:
        return text or ""


def _chat(source: str, title: str, messages: list[dict[str, str]], origin: str) -> dict[str, Any] | None:
    clean = []
    for item in messages:
        role = item.get("role")
        content = _redact(str(item.get("content") or "")).strip()
        if role in {"user", "assistant"} and content:
            clean.append({"role": role, "content": content[:8000]})
    if len(clean) > 80:
        clean = [clean[0], *clean[-79:]]
    total = 0
    kept: list[dict[str, str]] = []
    for item in reversed(clean):
        total += len(item["content"])
        if kept and total > 60000:
            break
        kept.append(item)
    clean = list(reversed(kept))
    if not clean:
        return None
    now = time.time()
    return {
        "id": uuid.uuid4().hex[:12],
        "title": _redact(title or "Import")[:80] or "Import",
        "created": now,
        "updated": now,
        "source": source,
        "origin": origin,
        "messages": [
            {"id": uuid.uuid4().hex[:10], "role": item["role"], "content": item["content"]}
            for item in clean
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


def _scan_chat_files(root: Path, source: str, stats: dict[str, int]) -> list[dict[str, Any]]:
    found: list[dict[str, Any]] = []
    if not root.exists():
        return found
    paths = [root] if root.is_file() else list(root.rglob("*"))
    for path in paths:
        if not path.is_file() or path.suffix.lower() not in {".jsonl", ".json"}:
            continue
        stats["seen"] = stats.get("seen", 0) + 1
        try:
            chat = _from_jsonl(path, source) if path.suffix.lower() == ".jsonl" else _from_claude_json(path)
        except OSError:
            stats["unreadable"] = stats.get("unreadable", 0) + 1
            continue
        if chat:
            found.append(chat)
        else:
            stats["empty"] = stats.get("empty", 0) + 1
    return found


def import_claude() -> list[dict[str, Any]]:
    chats, _stats = import_claude_with_stats()
    return chats


def import_claude_with_stats() -> tuple[list[dict[str, Any]], dict[str, int]]:
    stats = {"seen": 0, "empty": 0, "unreadable": 0, "duplicate": 0}
    found: list[dict[str, Any]] = []
    seen_stems: set[str] = set()
    roots = [
        _home() / ".claude" / "projects",
        _home() / "Library" / "Application Support" / "Claude" / "claude-code-sessions",
        _home() / "Library" / "Application Support" / "Claude" / "local-agent-mode-sessions",
    ]
    for root in roots:
        for chat in _scan_chat_files(root, "claude", stats):
            origin = str(chat.get("origin") or "")
            found.append(chat)
            stem = Path(origin).stem
            if stem:
                seen_stems.add(stem)
    app_root = _home() / "Library" / "Application Support" / "Claude" / "claude-code-sessions"
    if app_root.exists():
        for path in app_root.rglob("*.json"):
            try:
                data = json.loads(path.read_text(encoding="utf-8"))
            except Exception:
                stats["unreadable"] += 1
                continue
            if not isinstance(data, dict):
                continue
            session = str(data.get("cliSessionId") or data.get("sessionId") or "")
            if session and session in seen_stems:
                stats["duplicate"] += 1
    stats["imported"] = len(found)
    return found, stats


def _role_from_sender(value: Any) -> str:
    text = str(value or "").strip().lower()
    if text in {"user", "human"}:
        return "user"
    if text in {"assistant", "bot"}:
        return "assistant"
    return ""


def _from_chatgpt_conversation(data: Any, source: str, origin: str) -> dict[str, Any] | None:
    if not isinstance(data, dict):
        return None
    messages: list[dict[str, str]] = []
    mapping = data.get("mapping")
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
    if not messages:
        rows = data.get("chat_messages") or data.get("messages") or []
        if isinstance(rows, list):
            for row in rows:
                if not isinstance(row, dict):
                    continue
                role = _role_from_sender(row.get("sender") or row.get("role") or ((row.get("author") or {}).get("role") if isinstance(row.get("author"), dict) else ""))
                content = _text(row.get("text") or row.get("content"))
                if role and content:
                    messages.append({"role": role, "content": content})
    title = str(data.get("title") or data.get("name") or "ChatGPT")
    return _chat(source, title, messages, origin)


def _read_json(path: Path) -> Any:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        return None


def _parse_chatgpt_export(path: Path) -> tuple[list[dict[str, Any]], str]:
    data = None
    if path.suffix == ".json":
        data = _read_json(path)
        if data is None:
            return [], "unreadable"
    elif path.suffix == ".zip":
        try:
            with zipfile.ZipFile(path) as zf:
                name = next((n for n in zf.namelist() if n.endswith("conversations.json")), "")
                if not name:
                    return [], "no_export"
                data = json.loads(zf.read(name))
        except Exception:
            return [], "unreadable"
    if not isinstance(data, list):
        return [], "unreadable" if data is not None else "empty"
    chats = []
    for index, item in enumerate(data):
        origin = f"{path}#{item.get('uuid') or index}" if isinstance(item, dict) else f"{path}#{index}"
        chat = _from_chatgpt_conversation(item, "chatgpt", origin)
        if chat:
            chats.append(chat)
    return chats, ""


def _chatgpt_app_chats(stats: dict[str, int]) -> list[dict[str, Any]]:
    found: list[dict[str, Any]] = []
    classic = _home() / "Library" / "Application Support" / "com.openai.chat"
    if not classic.exists():
        return found
    for folder in classic.glob("conversations-*"):
        files = [path for path in folder.iterdir() if path.is_file()] if folder.is_dir() else []
        for path in files:
            stats["seen"] = stats.get("seen", 0) + 1
            data = None
            if path.suffix.lower() == ".json":
                data = _read_json(path)
            elif path.suffix.lower() == ".data":
                try:
                    raw = path.read_bytes()
                    data = json.loads(raw.decode("utf-8"))
                except Exception:
                    stats["unreadable"] = stats.get("unreadable", 0) + 1
                    continue
            else:
                continue
            chat = _from_chatgpt_conversation(data, "chatgpt", str(path))
            if chat:
                found.append(chat)
            else:
                stats["empty"] = stats.get("empty", 0) + 1
    return found


def import_chatgpt() -> list[dict[str, Any]]:
    chats, _stats = import_chatgpt_with_stats()
    return chats


def import_chatgpt_with_stats() -> tuple[list[dict[str, Any]], dict[str, int]]:
    stats = {"seen": 0, "empty": 0, "unreadable": 0, "duplicate": 0}
    found = _chatgpt_app_chats(stats)
    spots = [_home() / "Downloads", _home() / "Desktop", _home() / "Documents"]
    for folder in spots:
        if not folder.is_dir():
            continue
        for path in list(folder.glob("conversations.json")) + list(folder.glob("*.zip")):
            chats, reason = _parse_chatgpt_export(path)
            if reason == "unreadable":
                stats["unreadable"] += 1
                continue
            if reason == "no_export":
                continue
            stats["seen"] += 1
            found.extend(chats)
    stats["imported"] = len(found)
    return found, stats


def _codex_thread_messages(con: sqlite3.Connection, thread_id: str) -> list[dict[str, str]]:
    messages: list[dict[str, str]] = []
    try:
        rows = con.execute(
            "SELECT item_type, item_json FROM thread_items WHERE thread_id = ? ORDER BY created_at_ms, rollout_ordinal",
            (thread_id,),
        ).fetchall()
    except sqlite3.Error:
        return messages
    for item_type, raw in rows:
        try:
            data = json.loads(raw) if isinstance(raw, str) else {}
        except json.JSONDecodeError:
            continue
        if not isinstance(data, dict):
            continue
        if item_type == "userMessage":
            content = _text(data.get("content") or data.get("text"))
            if content:
                messages.append({"role": "user", "content": content})
        elif item_type == "agentMessage":
            content = _text(data.get("text") or data.get("content"))
            if content:
                messages.append({"role": "assistant", "content": content})
    return messages


def import_codex() -> list[dict[str, Any]]:
    chats, _stats = import_codex_with_stats()
    return chats


def import_codex_with_stats() -> tuple[list[dict[str, Any]], dict[str, int]]:
    stats = {"seen": 0, "empty": 0, "unreadable": 0, "duplicate": 0}
    found: list[dict[str, Any]] = []
    seen_paths: set[str] = set()
    for root in (_home() / ".codex" / "sessions", _home() / ".codex" / "archived_sessions"):
        for chat in _scan_chat_files(root, "codex", stats):
            found.append(chat)
            seen_paths.add(str(chat.get("origin") or ""))
    state = _home() / ".codex" / "state_5.sqlite"
    history = _home() / ".codex" / "thread_history_1.sqlite"
    if not state.is_file():
        stats["imported"] = len(found)
        return found, stats
    try:
        state_con = sqlite3.connect(f"file:{state}?mode=ro", uri=True)
    except sqlite3.Error:
        stats["unreadable"] += 1
        stats["imported"] = len(found)
        return found, stats
    history_con = None
    if history.is_file():
        try:
            history_con = sqlite3.connect(f"file:{history}?mode=ro", uri=True)
        except sqlite3.Error:
            stats["unreadable"] += 1
    try:
        rows = state_con.execute("SELECT id, rollout_path, title, name FROM threads").fetchall()
    except sqlite3.Error:
        stats["unreadable"] += 1
        rows = []
    for thread_id, rollout_path, title, name in rows:
        stats["seen"] += 1
        origin = f"codex-thread:{thread_id}"
        chat = None
        path = Path(str(rollout_path or ""))
        if path.is_file():
            if str(path) in seen_paths:
                stats["duplicate"] += 1
                continue
            chat = _from_jsonl(path, "codex")
            if chat:
                chat["origin"] = origin
                chat["title"] = _redact(str(title or name or chat.get("title") or "Codex"))[:80]
        elif history_con is not None:
            messages = _codex_thread_messages(history_con, str(thread_id))
            chat = _chat("codex", str(title or name or "Codex"), messages, origin)
        if chat:
            found.append(chat)
        else:
            stats["empty"] += 1
    state_con.close()
    if history_con is not None:
        history_con.close()
    stats["imported"] = len(found)
    return found, stats


def _cursor_db() -> Path | None:
    candidates = [
        _home() / "Library" / "Application Support" / "Cursor" / "User" / "globalStorage" / "state.vscdb",
        _home() / ".config" / "Cursor" / "User" / "globalStorage" / "state.vscdb",
    ]
    for path in candidates:
        if path.is_file():
            return path
    return None


def _json_objects(raw: bytes) -> list[Any]:
    text = raw.decode("utf-8", errors="ignore")
    decoder = json.JSONDecoder()
    found: list[Any] = []
    index = 0
    while True:
        start = text.find("{", index)
        if start < 0:
            break
        try:
            obj, end = decoder.raw_decode(text, start)
        except json.JSONDecodeError:
            index = start + 1
            continue
        found.append(obj)
        index = end
    return found


def _messages_from_cursor_blob(data: Any) -> tuple[list[dict[str, str]], bool]:
    raw = data if isinstance(data, bytes) else str(data).encode("utf-8", errors="replace")
    objects: list[Any] = []
    readable = False
    try:
        objects = [json.loads(raw.decode("utf-8"))]
        readable = True
    except Exception:
        objects = _json_objects(raw)
        readable = bool(objects)
    messages: list[dict[str, str]] = []
    for obj in objects:
        rows = obj if isinstance(obj, list) else [obj]
        for item in rows:
            if not isinstance(item, dict):
                continue
            role = item.get("role")
            if role not in {"user", "assistant"}:
                continue
            content = _text(item.get("content") or item.get("text"))
            if content:
                messages.append({"role": role, "content": content})
    return messages, readable


def _cursor_folder_chats(stats: dict[str, int]) -> list[dict[str, Any]]:
    found: list[dict[str, Any]] = []
    root = _home() / ".cursor" / "chats"
    if not root.exists():
        return found
    for path in root.rglob("*"):
        if not path.is_file():
            continue
        if path.suffix.lower() in {".jsonl", ".json"}:
            stats["seen"] = stats.get("seen", 0) + 1
            chat = _from_jsonl(path, "cursor") if path.suffix.lower() == ".jsonl" else _from_claude_json(path)
            if chat:
                chat["source"] = "cursor"
                found.append(chat)
            else:
                stats["empty"] = stats.get("empty", 0) + 1
            continue
        if path.suffix.lower() != ".db":
            continue
        stats["seen"] = stats.get("seen", 0) + 1
        try:
            con = sqlite3.connect(f"file:{path}?mode=ro", uri=True)
            rows = con.execute("SELECT data FROM blobs").fetchall()
            con.close()
        except sqlite3.Error:
            stats["unreadable"] = stats.get("unreadable", 0) + 1
            continue
        messages: list[dict[str, str]] = []
        unread = 0
        for (blob,) in rows:
            piece, readable = _messages_from_cursor_blob(blob)
            messages.extend(piece)
            if not readable:
                unread += 1
        stats["unreadable_blobs"] = stats.get("unreadable_blobs", 0) + unread
        chat = _chat("cursor", path.parent.name or path.stem, messages, str(path))
        if chat:
            found.append(chat)
        else:
            stats["empty"] = stats.get("empty", 0) + 1
    return found


def import_cursor() -> list[dict[str, Any]]:
    chats, _stats = import_cursor_with_stats()
    return chats


def import_cursor_with_stats() -> tuple[list[dict[str, Any]], dict[str, int]]:
    stats = {"seen": 0, "empty": 0, "unreadable": 0, "duplicate": 0, "unreadable_blobs": 0}
    found: list[dict[str, Any]] = []
    db = _cursor_db()
    if db:
        try:
            con = sqlite3.connect(f"file:{db}?mode=ro", uri=True)
        except sqlite3.Error:
            stats["unreadable"] += 1
            con = None
        if con is not None:
            try:
                rows = con.execute(
                    "SELECT key, value FROM cursorDiskKV WHERE key LIKE 'composerData:%'"
                ).fetchall()
                for key, value in rows:
                    stats["seen"] += 1
                    composer_id = str(key).split(":", 1)[-1]
                    try:
                        meta = json.loads(value)
                    except Exception:
                        stats["unreadable"] += 1
                        continue
                    if not isinstance(meta, dict):
                        stats["empty"] += 1
                        continue
                    messages = _cursor_messages(con, composer_id, meta)
                    chat = _chat("cursor", str(meta.get("name") or "Cursor"), messages, composer_id)
                    if chat:
                        found.append(chat)
                    else:
                        stats["empty"] += 1
            except sqlite3.Error:
                stats["unreadable"] += 1
            finally:
                con.close()
    found.extend(_cursor_folder_chats(stats))
    stats["imported"] = len(found)
    return found, stats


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
    try:
        rows = con.execute(
            "SELECT value FROM cursorDiskKV WHERE key LIKE ?",
            (f"bubbleId:{composer_id}:%",),
        ).fetchall()
    except sqlite3.Error:
        rows = []
    if rows:
        for (value,) in rows:
            try:
                bubble = json.loads(value)
            except Exception:
                continue
            if not isinstance(bubble, dict):
                continue
            role = "user" if bubble.get("type") == 1 else "assistant" if bubble.get("type") == 2 else ""
            content = _text(bubble.get("text"))
            if role and content:
                messages.append({"role": role, "content": content})
        if messages:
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


def _project_name(raw: str) -> str:
    text = (raw or "").strip()
    if not text:
        return "Project"
    cleaned = text.replace("%2F", "/").replace("%2f", "/")
    if cleaned.startswith("-"):
        parts = [part for part in cleaned.split("-") if part]
        if parts:
            return parts[-1][:80]
    return Path(cleaned).name[:80] or cleaned[:80]


def import_projects() -> tuple[list[dict[str, Any]], dict[str, int]]:
    stats = {"claude": 0, "codex": 0, "cursor": 0, "unreadable": 0}
    found: list[dict[str, Any]] = []
    claude_root = _home() / ".claude" / "projects"
    if claude_root.is_dir():
        for path in sorted(claude_root.iterdir()):
            if not path.is_dir():
                continue
            found.append(
                {
                    "name": _project_name(path.name),
                    "source": "claude",
                    "origin": str(path),
                    "instructions": "Geimporteerd uit Claude Code.",
                }
            )
            stats["claude"] += 1
    cursor_root = _home() / ".cursor" / "projects"
    if cursor_root.is_dir():
        for path in sorted(cursor_root.iterdir()):
            if not path.is_dir():
                continue
            found.append(
                {
                    "name": _project_name(path.name),
                    "source": "cursor",
                    "origin": str(path),
                    "instructions": "Geimporteerd uit Cursor.",
                }
            )
            stats["cursor"] += 1
    state = _home() / ".codex" / "state_5.sqlite"
    if state.is_file():
        try:
            con = sqlite3.connect(f"file:{state}?mode=ro", uri=True)
            rows = con.execute("SELECT id, name FROM projects").fetchall()
            roots = {
                str(project_id): str(path)
                for project_id, _pos, path in con.execute("SELECT project_id, position, path FROM project_roots")
            }
            con.close()
        except sqlite3.Error:
            stats["unreadable"] += 1
            rows = []
            roots = {}
        for project_id, name in rows:
            label = str(name or roots.get(str(project_id)) or project_id)
            found.append(
                {
                    "name": _project_name(label),
                    "source": "codex",
                    "origin": f"codex-project:{project_id}",
                    "instructions": "Geimporteerd uit Codex.",
                }
            )
            stats["codex"] += 1
    for item in found:
        origin = str(item.get("origin") or item.get("name"))
        item["id"] = hashlib.sha256(origin.encode()).hexdigest()[:10]
    return found, stats


def import_rules() -> dict[str, int]:
    from app.paths import home
    from app.mac_rules import _rule_text

    dest = home() / "rules"
    dest.mkdir(parents=True, exist_ok=True)
    stats = {"codex": 0, "cursor": 0, "unreadable": 0}
    mapping = [
        (_home() / ".codex" / "rules", "codex"),
        (_home() / ".cursor" / "GEBRUIKERSREGELS.md", "cursor"),
    ]
    folder, source = mapping[0]
    if folder.is_dir():
        for path in sorted(folder.iterdir()):
            if not path.is_file():
                continue
            text = _rule_text(path, 20000)
            if not text:
                stats["unreadable"] += 1
                continue
            (dest / f"codex-{path.name}.txt").write_text(text + "\n", encoding="utf-8")
            stats["codex"] += 1
    user_rules = mapping[1][0]
    if user_rules.is_file():
        text = _rule_text(user_rules, 20000)
        if text:
            (dest / "cursor-GEBRUIKERSREGELS.md").write_text(text + "\n", encoding="utf-8")
            stats["cursor"] += 1
        else:
            stats["unreadable"] += 1
    return stats


def import_memory() -> dict[str, int]:
    from app.extra_memory import stored_memory
    from app.tools import memory_write, memory_text

    text = stored_memory()
    if not text:
        return {"chars": 0, "written": 0}
    memory_write(text)
    return {"chars": len(memory_text()), "written": 1}


def import_skills() -> dict[str, int]:
    from app import skills

    before = skills.load_saved()
    before_codex = sum(1 for item in before.get("skills") or [] if item.get("source") == "codex")
    adopted = skills.adopt()
    after_codex = sum(1 for item in adopted.get("skills") or [] if item.get("source") == "codex")
    plugin_root = _home() / ".codex" / "plugins"
    plugin_files = 0
    if plugin_root.is_dir():
        plugin_files = sum(1 for path in plugin_root.rglob("SKILL.md") if path.is_file())
    return {
        "skills": len(adopted.get("skills") or []),
        "codex_before": before_codex,
        "codex_after": after_codex,
        "codex_plugin_files": plugin_files,
        "codex_added": max(0, after_codex - before_codex),
    }


def preview() -> dict[str, Any]:
    groups = {
        "claude": import_claude(),
        "chatgpt": import_chatgpt(),
        "codex": import_codex(),
        "cursor": import_cursor(),
    }
    projects, project_stats = import_projects()
    return {
        "sources": {
            name: [{"title": chat["title"], "messages": len(chat["messages"]), "origin": chat.get("origin")} for chat in chats]
            for name, chats in groups.items()
        },
        "counts": {name: len(chats) for name, chats in groups.items()},
        "projects": {key: project_stats.get(key, 0) for key in ("claude", "codex", "cursor")},
        "project_total": len(projects),
    }


def run_import(sources: list[str] | None = None) -> dict[str, Any]:
    wanted = sources or ["claude", "chatgpt", "codex", "cursor"]
    loaders = {
        "claude": import_claude_with_stats,
        "chatgpt": import_chatgpt_with_stats,
        "codex": import_codex_with_stats,
        "cursor": import_cursor_with_stats,
    }
    imported = 0
    counts: dict[str, int] = {}
    skipped: dict[str, Any] = {}
    for name in wanted:
        loader = loaders.get(name)
        if not loader:
            continue
        chats, stats = loader()
        counts[name] = len(chats)
        skipped[name] = stats
        imported += store.upsert_chats(chats)
    projects, project_stats = import_projects()
    projects_added = 0
    skills_stats: dict[str, int] = {}
    rules_stats: dict[str, int] = {}
    memory_stats: dict[str, int] = {}
    if not sources or "projects" in (sources or []) or sources is None:
        from app import projects as projects_mod

        projects_added = projects_mod.upsert_projects(projects)
        skills_stats = import_skills()
        rules_stats = import_rules()
        memory_stats = import_memory()
    return {
        "ok": True,
        "imported": imported,
        "counts": counts,
        "skipped": skipped,
        "projects_added": projects_added,
        "project_stats": project_stats,
        "skills": skills_stats,
        "rules": rules_stats,
        "memory": memory_stats,
    }
