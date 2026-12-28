from __future__ import annotations

import json
import sqlite3
import threading
import time
import uuid
from typing import Any

from app.paths import chats_db_path, chats_path, state_path

_META_SKIP = {
    "id",
    "title",
    "created",
    "updated",
    "messages",
    "project_id",
    "style",
    "archived",
    "pinned",
    "source",
    "origin",
}
_LOCK = threading.Lock()
_TITLES: dict[tuple[str, str, str], tuple[str, bool]] = {}


def _display(con: sqlite3.Connection, chat: dict[str, Any]) -> tuple[str, bool]:
    """Leesbare titel van een geïmporteerd gesprek en of het in de lijst hoort."""
    from app import namen

    title = str(chat.get("title") or "")
    source = str(chat.get("source") or "")
    origin = str(chat.get("origin") or "")
    if not source or not origin or chat.get("title_set"):
        return title, True
    key = (str(chats_db_path()), str(chat.get("id")), title)
    cached = _TITLES.get(key)
    if cached:
        return cached
    visible = not namen.hidden_origin(source, origin)
    shown = title
    named = ""
    if source == "claude" and origin.endswith(".jsonl") and "/subagents/" not in origin:
        named = namen.claude_title(origin)
    elif source == "codex":
        named = namen._tidy((namen.codex_threads().get(origin) or {}).get("name", ""))
    if visible or named:
        rows = [
            str(row[0] or "")
            for row in con.execute(
                "SELECT substr(content, 1, 20000) FROM messages WHERE chat_id = ? AND role = 'user' ORDER BY idx LIMIT 6",
                (chat.get("id"),),
            )
        ]
        if not rows:
            visible = False
        elif source == "cursor" and origin.endswith("store.db") and namen.is_scratch(namen.cursor_workspace(rows[0])):
            visible = False
        if namen.is_probe(title):
            visible = False
        if named and not namen.needs_title(named):
            shown = named
        elif namen.needs_title(title, origin):
            shown = namen.chat_title(title, rows, source)
        else:
            shown = " ".join(title.split())
        if namen.is_probe(shown) or shown in namen.FALLBACK.values():
            visible = False
    result = (shown or title, visible)
    _TITLES[key] = result
    return result


def _read_json(path, fallback):
    if not path.is_file():
        return fallback
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError:
        return fallback
    return data


def _connect() -> sqlite3.Connection:
    path = chats_db_path()
    con = sqlite3.connect(path, timeout=30, check_same_thread=False)
    con.row_factory = sqlite3.Row
    con.execute("PRAGMA journal_mode=WAL")
    con.execute("PRAGMA synchronous=NORMAL")
    con.execute(
        """
        CREATE TABLE IF NOT EXISTS chats (
            id TEXT PRIMARY KEY,
            title TEXT,
            created REAL,
            updated REAL,
            source TEXT,
            origin TEXT,
            project_id TEXT,
            style TEXT,
            archived INTEGER,
            pinned INTEGER,
            meta TEXT
        )
        """
    )
    con.execute(
        """
        CREATE TABLE IF NOT EXISTS messages (
            chat_id TEXT,
            idx INTEGER,
            id TEXT,
            role TEXT,
            content TEXT,
            extra TEXT,
            PRIMARY KEY (chat_id, idx)
        )
        """
    )
    con.execute("CREATE INDEX IF NOT EXISTS chats_origin ON chats(origin)")
    con.execute("CREATE INDEX IF NOT EXISTS chats_updated ON chats(updated)")
    con.execute("CREATE INDEX IF NOT EXISTS messages_chat ON messages(chat_id)")
    cols = {row[1] for row in con.execute("PRAGMA table_info(messages)")}
    if "extra" not in cols:
        con.execute("ALTER TABLE messages ADD COLUMN extra TEXT")
    _migrate_json(con)
    return con


def _migrate_json(con: sqlite3.Connection) -> None:
    row = con.execute("SELECT COUNT(*) FROM chats").fetchone()
    if row and int(row[0]) > 0:
        return
    path = chats_path()
    chats = _read_json(path, [])
    if not isinstance(chats, list) or not chats:
        return
    for chat in chats:
        if isinstance(chat, dict) and chat.get("id"):
            _upsert_chat(con, chat, touch=False)
    con.commit()


def _meta_of(chat: dict[str, Any]) -> str:
    meta = {key: value for key, value in chat.items() if key not in _META_SKIP}
    return json.dumps(meta, ensure_ascii=False)


def _messages_of(con: sqlite3.Connection, chat_id: str) -> list[dict[str, Any]]:
    found = []
    for item in con.execute(
        "SELECT id, role, content, extra FROM messages WHERE chat_id = ? ORDER BY idx",
        (chat_id,),
    ):
        try:
            extra = json.loads(item["extra"] or "{}")
        except json.JSONDecodeError:
            extra = {}
        if not isinstance(extra, dict):
            extra = {}
        found.append({**extra, "id": item["id"], "role": item["role"], "content": item["content"]})
    return found


def _row_to_chat(con: sqlite3.Connection, row: sqlite3.Row, with_messages: bool = True) -> dict[str, Any]:
    try:
        meta = json.loads(row["meta"] or "{}")
    except json.JSONDecodeError:
        meta = {}
    if not isinstance(meta, dict):
        meta = {}
    chat = {
        **meta,
        "id": row["id"],
        "title": row["title"] or "Nieuwe chat",
        "created": row["created"],
        "updated": row["updated"],
        "source": row["source"] or "",
        "origin": row["origin"] or "",
        "project_id": row["project_id"] or "",
        "style": row["style"] or "gewoon",
        "archived": bool(row["archived"]),
        "pinned": bool(row["pinned"]),
        "messages": [],
    }
    if with_messages:
        chat["messages"] = _messages_of(con, str(row["id"]))
        chat["title"] = _display(con, chat)[0]
        if chat["project_id"]:
            from app import projects

            chat["project_id"] = projects.canonical_id(chat["project_id"])
    return chat


def _upsert_chat(con: sqlite3.Connection, chat: dict[str, Any], touch: bool = True) -> None:
    chat_id = str(chat.get("id") or uuid.uuid4().hex[:12])
    chat["id"] = chat_id
    if touch:
        chat["updated"] = time.time()
    con.execute(
        """
        INSERT INTO chats (id, title, created, updated, source, origin, project_id, style, archived, pinned, meta)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        ON CONFLICT(id) DO UPDATE SET
            title=excluded.title,
            created=excluded.created,
            updated=excluded.updated,
            source=excluded.source,
            origin=excluded.origin,
            project_id=excluded.project_id,
            style=excluded.style,
            archived=excluded.archived,
            pinned=excluded.pinned,
            meta=excluded.meta
        """,
        (
            chat_id,
            str(chat.get("title") or "Nieuwe chat"),
            float(chat.get("created") or time.time()),
            float(chat.get("updated") or time.time()),
            str(chat.get("source") or ""),
            str(chat.get("origin") or ""),
            str(chat.get("project_id") or ""),
            str(chat.get("style") or "gewoon"),
            1 if chat.get("archived") else 0,
            1 if chat.get("pinned") else 0,
            _meta_of(chat),
        ),
    )
    con.execute("DELETE FROM messages WHERE chat_id = ?", (chat_id,))
    for index, message in enumerate(chat.get("messages") or []):
        if not isinstance(message, dict):
            continue
        extra = {key: value for key, value in message.items() if key not in {"id", "role", "content"}}
        con.execute(
            "INSERT INTO messages (chat_id, idx, id, role, content, extra) VALUES (?, ?, ?, ?, ?, ?)",
            (
                chat_id,
                index,
                str(message.get("id") or uuid.uuid4().hex[:10]),
                str(message.get("role") or ""),
                str(message.get("content") or ""),
                json.dumps(extra, ensure_ascii=False),
            ),
        )


def list_chats(query: str = "", project_id: str = "", include_incognito: bool = False) -> list[dict[str, Any]]:
    from app import projects

    needle = (query or "").strip().lower()
    aliases = projects._aliases()
    wanted = {aliases.get(project_id, project_id)} if project_id else set()
    found = []
    with _LOCK:
        con = _connect()
        try:
            rows = con.execute("SELECT * FROM chats ORDER BY updated DESC").fetchall()
            matched_ids: set[str] | None = None
            if needle:
                like = f"%{needle}%"
                matched_ids = {
                    str(row[0])
                    for row in con.execute(
                        """
                        SELECT id FROM chats WHERE lower(title) LIKE ?
                        UNION
                        SELECT chat_id FROM messages WHERE lower(content) LIKE ?
                        """,
                        (like, like),
                    )
                }
            for row in rows:
                chat = _row_to_chat(con, row, with_messages=False)
                if chat.get("incognito") and not include_incognito:
                    continue
                if chat.get("archived") and not include_incognito:
                    continue
                if chat.get("project_id"):
                    chat["project_id"] = aliases.get(chat["project_id"], chat["project_id"])
                if wanted and chat.get("project_id") not in wanted:
                    continue
                title, visible = _display(con, chat)
                if not visible and not include_incognito and not chat.get("pinned"):
                    continue
                if matched_ids is not None and chat["id"] not in matched_ids and needle not in title.lower():
                    continue
                found.append(
                    {
                        "id": chat.get("id"),
                        "title": title or "Nieuwe chat",
                        "updated": chat.get("updated"),
                        "project_id": chat.get("project_id") or "",
                        "style": chat.get("style") or "gewoon",
                        "archived": bool(chat.get("archived")),
                        "role": chat.get("role") or "",
                        "pinned": bool(chat.get("pinned")),
                    }
                )
        finally:
            con.close()
    return found


def get_chat(chat_id: str) -> dict[str, Any] | None:
    with _LOCK:
        con = _connect()
        try:
            row = con.execute("SELECT * FROM chats WHERE id = ?", (chat_id,)).fetchone()
            if not row:
                return None
            return _row_to_chat(con, row, with_messages=True)
        finally:
            con.close()


def create_chat(
    project_id: str = "",
    style: str = "gewoon",
    incognito: bool = False,
    title: str = "Nieuwe chat",
) -> dict[str, Any]:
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
    with _LOCK:
        con = _connect()
        try:
            _upsert_chat(con, chat, touch=False)
            con.commit()
        finally:
            con.close()
    return chat


def save_chat(chat: dict[str, Any]) -> dict[str, Any]:
    with _LOCK:
        con = _connect()
        try:
            _upsert_chat(con, chat, touch=True)
            con.commit()
        finally:
            con.close()
    return chat


def imported_chat_heads() -> list[dict[str, str]]:
    with _LOCK:
        con = _connect()
        try:
            rows = con.execute(
                "SELECT id, source, origin, project_id FROM chats WHERE origin IS NOT NULL AND origin != ''"
            ).fetchall()
            return [
                {
                    "id": str(row[0]),
                    "source": str(row[1] or ""),
                    "origin": str(row[2] or ""),
                    "project_id": str(row[3] or ""),
                }
                for row in rows
            ]
        finally:
            con.close()


def assign_project_ids(mapping: dict[str, str]) -> int:
    changed = 0
    if not mapping:
        return 0
    with _LOCK:
        con = _connect()
        try:
            for chat_id, project_id in mapping.items():
                if not chat_id or not project_id:
                    continue
                cur = con.execute(
                    "UPDATE chats SET project_id = ? WHERE id = ? AND (project_id IS NULL OR project_id = '')",
                    (str(project_id), str(chat_id)),
                )
                changed += int(cur.rowcount or 0)
            con.commit()
        finally:
            con.close()
    return changed


def project_chat_counts() -> dict[str, int]:
    counts: dict[str, int] = {}
    for chat in list_chats():
        project_id = str(chat.get("project_id") or "")
        if project_id:
            counts[project_id] = counts.get(project_id, 0) + 1
    return counts


def existing_origins() -> set[str]:
    with _LOCK:
        con = _connect()
        try:
            rows = con.execute("SELECT origin FROM chats WHERE origin IS NOT NULL AND origin != ''").fetchall()
            return {str(row[0]) for row in rows}
        finally:
            con.close()


def upsert_chats(new_chats: list[dict[str, Any]]) -> int:
    added = 0
    updated = 0
    with _LOCK:
        con = _connect()
        try:
            origins = {
                str(row[0]): str(row[1])
                for row in con.execute("SELECT origin, id FROM chats WHERE origin IS NOT NULL AND origin != ''")
            }
            now = time.time()
            for chat in new_chats:
                if not isinstance(chat, dict) or not chat.get("messages"):
                    continue
                origin = str(chat.get("origin") or "")
                chat["updated"] = chat.get("updated") or now
                if origin and origin in origins:
                    chat["id"] = origins[origin]
                    if not str(chat.get("project_id") or ""):
                        row = con.execute("SELECT project_id FROM chats WHERE id = ?", (chat["id"],)).fetchone()
                        if row and row[0]:
                            chat["project_id"] = str(row[0])
                    _upsert_chat(con, chat, touch=False)
                    updated += 1
                    continue
                if not chat.get("id"):
                    chat["id"] = uuid.uuid4().hex[:12]
                _upsert_chat(con, chat, touch=False)
                added += 1
                if origin:
                    origins[origin] = str(chat["id"])
            con.commit()
        finally:
            con.close()
    return added + updated


def delete_chat(chat_id: str) -> None:
    with _LOCK:
        con = _connect()
        try:
            con.execute("DELETE FROM messages WHERE chat_id = ?", (chat_id,))
            con.execute("DELETE FROM chats WHERE id = ?", (chat_id,))
            con.commit()
        finally:
            con.close()


def chat_counts() -> dict[str, int]:
    with _LOCK:
        con = _connect()
        try:
            total = int(con.execute("SELECT COUNT(*) FROM chats").fetchone()[0])
            imported = int(
                con.execute("SELECT COUNT(*) FROM chats WHERE origin IS NOT NULL AND origin != ''").fetchone()[0]
            )
            longest = con.execute(
                "SELECT MAX(cnt) FROM (SELECT COUNT(*) AS cnt FROM messages GROUP BY chat_id)"
            ).fetchone()
            at_cap = int(
                con.execute(
                    "SELECT COUNT(*) FROM (SELECT chat_id FROM messages GROUP BY chat_id HAVING COUNT(*) = 80)"
                ).fetchone()[0]
            )
            return {
                "total": total,
                "imported": imported,
                "max_messages": int(longest[0] or 0),
                "chats_at_80": at_cap,
            }
        finally:
            con.close()


def account_state() -> dict[str, Any]:
    data = _read_json(state_path(), {})
    return data if isinstance(data, dict) else {}


def save_account_state(data: dict[str, Any]) -> None:
    state_path().write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
