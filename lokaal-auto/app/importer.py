"""Chats, projecten, skills, regels en geheugen uit lokale Claude-, ChatGPT-, Codex- en Cursor-gegevens."""

from __future__ import annotations

import gzip
import hashlib
import io
import json
import sqlite3
import time
import uuid
import zipfile
import zlib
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
        from app.koppelingen import LONG_SECRET, SECRETISH
        from app.namen import _secretish

        cleaned = SECRETISH.sub(lambda m: m.group(1) + "=weggelaten", text or "")
        return LONG_SECRET.sub(lambda m: "[weggelaten]" if _secretish(m.group(0)) else m.group(0), cleaned)
    except Exception:
        return text or ""


def _chat(source: str, title: str, messages: list[dict[str, str]], origin: str) -> dict[str, Any] | None:
    clean = []
    for item in messages:
        role = item.get("role")
        content = _redact(str(item.get("content") or "")).strip()
        if role in {"user", "assistant"} and content:
            clean.append({"role": role, "content": content})
    if not clean:
        return None
    from app import namen

    now = time.time()
    shown = _redact(title or "Import")[:80] or "Import"
    if namen.needs_title(shown, origin):
        shown = namen.chat_title(shown, [item["content"][:20000] for item in clean if item["role"] == "user"][:6], source)
    return {
        "id": uuid.uuid4().hex[:12],
        "title": shown,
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
    custom = ""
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
        if row.get("type") in {"custom-title", "ai-title"}:
            named = str(row.get("customTitle") or row.get("aiTitle") or "").strip()
            if named:
                custom = named
            continue
        role = payload.get("role") or row.get("type")
        message = row.get("message")
        if isinstance(message, dict) and message.get("role") in {"user", "assistant"}:
            role = message["role"]
            content = _text(message.get("content"))
        elif role in {"user", "assistant"}:
            content = _text(payload.get("content") or payload.get("text") or message)
        else:
            continue
        if content:
            messages.append({"role": role, "content": content})
            if role == "user" and title == path.stem:
                title = content[:60]
    return _chat(source, custom or title, messages, str(path))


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


def _json_blobs(raw: bytes) -> list[Any]:
    found: list[Any] = []
    for encoding in ("utf-8", "utf-16le"):
        try:
            text = raw.decode(encoding, errors="ignore")
        except Exception:
            if encoding == "utf-16le" and len(raw) > 1:
                try:
                    text = raw[1:].decode("utf-16le", errors="ignore")
                except Exception:
                    continue
            else:
                continue
        decoder = json.JSONDecoder()
        index = 0
        while True:
            start_obj = text.find("{", index)
            start_arr = text.find("[", index)
            starts = [pos for pos in (start_obj, start_arr) if pos >= 0]
            if not starts:
                break
            start = min(starts)
            try:
                obj, end = decoder.raw_decode(text, start)
            except json.JSONDecodeError:
                index = start + 1
                continue
            found.append(obj)
            index = end
        if found:
            break
    return found


def _looks_like_chat_payload(data: Any) -> bool:
    if isinstance(data, dict):
        if isinstance(data.get("chat_messages"), list) and data.get("chat_messages"):
            return True
        if isinstance(data.get("mapping"), dict) and data.get("mapping"):
            return True
        rows = data.get("messages")
        if isinstance(rows, list) and rows:
            first = rows[0]
            if isinstance(first, dict) and (
                first.get("role") in {"user", "assistant", "human"}
                or first.get("sender") in {"user", "assistant", "human"}
                or isinstance(first.get("author"), dict)
            ):
                return True
    return False


def _claude_indexeddb_roots() -> list[Path]:
    base = _home() / "Library" / "Application Support" / "Claude"
    roots = [base / "IndexedDB" / "https_claude.ai_0.indexeddb.leveldb"]
    partitions = base / "Partitions"
    if partitions.is_dir():
        roots.extend(sorted(partitions.glob("*/IndexedDB/https_claude.ai_0.indexeddb.leveldb")))
    return [path for path in roots if path.is_dir()]


def import_claude_indexeddb(stats: dict[str, Any]) -> list[dict[str, Any]]:
    found: list[dict[str, Any]] = []
    files = 0
    blobs = 0
    drafts = 0
    readable_messages = 0
    for root in _claude_indexeddb_roots():
        for path in sorted(root.iterdir()):
            if not path.is_file() or path.suffix.lower() not in {".log", ".ldb"}:
                continue
            files += 1
            try:
                raw = path.read_bytes()
            except OSError:
                stats["unreadable"] = stats.get("unreadable", 0) + 1
                continue
            lower = raw.lower()
            if b"composer" in lower or b"draft-stash" in lower or b"draft" in lower:
                drafts += 1
            for obj in _json_blobs(raw):
                blobs += 1
                rows = obj if isinstance(obj, list) else [obj]
                for item in rows:
                    if not _looks_like_chat_payload(item):
                        continue
                    origin = f"claude-indexeddb:{path}:{item.get('uuid') or item.get('id') or blobs}"
                    chat = _from_chatgpt_conversation(item, "claude", origin)
                    if chat:
                        found.append(chat)
                        readable_messages += len(chat.get("messages") or [])
    stats["indexeddb_files"] = files
    stats["indexeddb_json"] = blobs
    stats["indexeddb_draft_files"] = drafts
    stats["indexeddb_imported"] = len(found)
    stats["indexeddb_messages"] = readable_messages
    if not found:
        stats["indexeddb_reason"] = (
            "IndexedDB van claude.ai heeft geen leesbare chatberichten. "
            "De LevelDB bevat alleen een log zonder SST, Chromium-comparator idb_cmp1, "
            "en hoogstens composer-klad. Local Storage heeft conversationStore zonder messages, sender of mapping. "
            "Cookies en inloggegevens zijn niet gelezen."
        )
    return found


def import_claude_with_stats() -> tuple[list[dict[str, Any]], dict[str, Any]]:
    stats: dict[str, Any] = {"seen": 0, "empty": 0, "unreadable": 0, "duplicate": 0}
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
    found.extend(import_claude_indexeddb(stats))
    found.extend(import_claude_exports(stats))
    stats["imported"] = len(found)
    return found, stats


def _role_from_sender(value: Any) -> str:
    text = str(value or "").strip().lower()
    if text in {"user", "human"}:
        return "user"
    if text in {"assistant", "bot", "claude"}:
        return "assistant"
    return ""


def _claude_message_text(row: dict[str, Any]) -> str:
    text = row.get("text")
    if isinstance(text, str) and text.strip():
        return text.strip()
    content = row.get("content")
    if isinstance(content, str) and content.strip():
        return content.strip()
    if isinstance(content, dict):
        nested = content.get("content") or content.get("text") or ""
        if isinstance(nested, str) and nested.strip():
            return nested.strip()
        return _text(nested)
    parts: list[str] = []
    if isinstance(content, list):
        for block in content:
            if isinstance(block, str) and block.strip():
                parts.append(block.strip())
                continue
            if not isinstance(block, dict):
                continue
            kind = str(block.get("type") or block.get("content_type") or "")
            if kind == "thinking":
                piece = str(block.get("thinking") or block.get("text") or "").strip()
            elif kind == "tool_use":
                piece = f"[tool_use {block.get('name') or 'tool'}]"
            elif kind == "tool_result":
                piece = "[tool_result]"
            else:
                piece = _text(block.get("text") or block.get("content") or "")
            if piece:
                parts.append(piece)
    return "\n".join(parts).strip()


def _from_claude_conversation(data: Any, origin: str) -> dict[str, Any] | None:
    if not isinstance(data, dict):
        return None
    rows = data.get("chat_messages") or data.get("messages") or []
    messages: list[dict[str, str]] = []
    if isinstance(rows, list):
        for row in rows:
            if not isinstance(row, dict):
                continue
            role = _role_from_sender(row.get("sender") or row.get("role") or "")
            content = _claude_message_text(row)
            if role and content:
                messages.append({"role": role, "content": content})
    title = str(data.get("name") or data.get("title") or "Claude")
    return _chat("claude", title, messages, origin)


def _looks_like_claude_export(data: Any) -> bool:
    if not isinstance(data, list):
        return False
    for item in data[:8]:
        if isinstance(item, dict) and isinstance(item.get("chat_messages"), list):
            return True
        if isinstance(item, dict) and isinstance(item.get("mapping"), dict):
            return False
    return False


def _export_spots() -> list[Path]:
    return [_home() / "Downloads", _home() / "Desktop", _home() / "Documents"]


def _claude_export_files() -> list[Path]:
    found: list[Path] = []
    seen: set[str] = set()
    for folder in _export_spots():
        if not folder.is_dir():
            continue
        for path in list(folder.glob("*.zip")) + list(folder.glob("data-*")) + list(folder.glob("conversations.json")):
            key = str(path)
            if key in seen:
                continue
            seen.add(key)
            found.append(path)
    return found


def _zip_claude_payloads(path: Path) -> tuple[list[tuple[str, Any]], str]:
    try:
        with zipfile.ZipFile(path) as zf:
            names = zf.namelist()
            payloads: list[tuple[str, Any]] = []
            for name in names:
                base = Path(name).name.lower()
                if base == "conversations.json" or (base.startswith("conversations-") and base.endswith(".json")):
                    payloads.append((name, json.loads(zf.read(name))))
                elif name.startswith("design_chats/") and name.endswith(".json"):
                    payloads.append((name, json.loads(zf.read(name))))
            if not payloads:
                return [], "no_export"
            return payloads, ""
    except Exception:
        return [], _zip_unreadable_reason(path)


def import_claude_exports(stats: dict[str, Any]) -> list[dict[str, Any]]:
    found: list[dict[str, Any]] = []
    zip_stems = {path.stem for path in _claude_export_files() if path.suffix.lower() == ".zip"}
    for path in _claude_export_files():
        payloads: list[tuple[str, Any]] = []
        if path.is_dir():
            if path.name in zip_stems or (path.with_suffix(".zip")).is_file():
                continue
            conv = path / "conversations.json"
            if conv.is_file():
                data = _read_json(conv)
                payloads.append(("conversations.json", data))
            design = path / "design_chats"
            if design.is_dir():
                for item in sorted(design.glob("*.json")):
                    payloads.append((f"design_chats/{item.name}", _read_json(item)))
        elif path.suffix.lower() == ".json":
            data = _read_json(path)
            if _looks_like_claude_export(data):
                payloads.append((path.name, data))
        elif path.suffix.lower() == ".zip":
            payloads, reason = _zip_claude_payloads(path)
            if reason == "no_export":
                continue
            if reason:
                # ChatGPT-zips en kapotte zips horen bij de ChatGPT-import.
                continue
            if payloads and not any(
                name.startswith("design_chats/") or _looks_like_claude_export(data) for name, data in payloads
            ):
                continue
        for name, data in payloads:
            rows = data if isinstance(data, list) else [data]
            if name.startswith("design_chats/") and isinstance(data, dict):
                rows = [data]
            if isinstance(data, list) and not _looks_like_claude_export(data) and not name.startswith("design_chats/"):
                continue
            for index, item in enumerate(rows):
                if not isinstance(item, dict):
                    continue
                native = str(item.get("uuid") or item.get("id") or index)
                origin = f"{path}#{native}" if not name.startswith("design_chats/") else f"{path}#design:{native}"
                chat = _from_claude_conversation(item, origin)
                stats["seen"] = stats.get("seen", 0) + 1
                if chat:
                    found.append(chat)
                else:
                    stats["empty"] = stats.get("empty", 0) + 1
    stats["claude_export"] = len(found)
    return found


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


def _zip_unreadable_reason(path: Path) -> str:
    try:
        raw = path.read_bytes()
    except OSError as exc:
        return f"{path.name}: niet te lezen ({exc.__class__.__name__})"
    size = len(raw)
    starts_pk = raw.startswith(b"PK\x03\x04")
    has_eocd = b"PK\x05\x06" in raw
    has_zip64 = b"PK\x06\x06" in raw
    name = ""
    leftover = 0
    method = None
    comp = None
    if starts_pk and size >= 30:
        namelen = int.from_bytes(raw[26:28], "little")
        extra = int.from_bytes(raw[28:30], "little")
        name = raw[30 : 30 + namelen].decode("ascii", "replace")
        leftover = max(0, size - 30 - namelen - extra)
        method = int.from_bytes(raw[8:10], "little")
        comp = int.from_bytes(raw[18:22], "little")
    try:
        zipfile.ZipFile(path).namelist()
        zip_error = ""
    except Exception as exc:
        zip_error = f"{exc.__class__.__name__}: {exc}"
    parts = [
        f"{path.name} is {size} bytes",
        f"begint met PK-header: {'ja' if starts_pk else 'nee'}",
        f"einde-centrale-map: {'ja' if has_eocd or has_zip64 else 'nee'}",
    ]
    if name:
        parts.append(f"lokale naam {name}")
    if method is not None:
        parts.append(f"methode {method}")
    if comp is not None:
        parts.append(f"gecomprimeerde grootte {comp}")
    parts.append(f"rest na lokale header {leftover} bytes")
    if zip_error:
        parts.append(zip_error)
    if starts_pk and not has_eocd and not has_zip64:
        parts.append("archief is afgekapt of incompleet")
    return "; ".join(parts)


def _decode_chatgpt_data(path: Path) -> tuple[Any, str]:
    try:
        raw = path.read_bytes()
    except OSError as exc:
        return None, f"{path.name}: niet te lezen ({exc.__class__.__name__})"
    attempts: list[str] = []
    for encoding in ("utf-8", "utf-16le"):
        try:
            text = raw.decode(encoding)
            data = json.loads(text)
            return data, ""
        except Exception as exc:
            attempts.append(f"{encoding} {exc.__class__.__name__}")
    for label, loader in (
        ("gzip", gzip.decompress),
        ("zlib", zlib.decompress),
        ("zip", lambda blob: zipfile.ZipFile(io.BytesIO(blob)).read(zipfile.ZipFile(io.BytesIO(blob)).namelist()[0])),
    ):
        try:
            out = loader(raw)
            data = json.loads(out.decode("utf-8"))
            return data, ""
        except Exception as exc:
            attempts.append(f"{label} {exc.__class__.__name__}")
    if raw.startswith(b"SQLite format 3"):
        attempts.append("sqlite wel header, geen gesprek")
    else:
        attempts.append("geen sqlite")
    header = raw[:8].hex() if raw else ""
    unique = "unieke header" if header else "lege header"
    return None, (
        f"{path.name}: {len(raw)} bytes, {unique} {header}, geen UTF-8/UTF-16 JSON, "
        f"geen gzip/zlib/zip/sqlite. Pogingen: {', '.join(attempts)}"
    )


def _chatgpt_export_payloads(path: Path) -> tuple[list[tuple[str, Any]], str]:
    if path.suffix == ".json":
        data = _read_json(path)
        if data is None:
            return [], "unreadable"
        return [(path.name, data)], ""
    if path.suffix != ".zip":
        return [], "no_export"
    try:
        with zipfile.ZipFile(path) as zf:
            payloads: list[tuple[str, Any]] = []
            for name in zf.namelist():
                base = Path(name).name.lower()
                if base == "conversations.json" or (base.startswith("conversations-") and base.endswith(".json")):
                    payloads.append((name, json.loads(zf.read(name))))
                elif base == "group_chats.json":
                    payloads.append((name, json.loads(zf.read(name))))
            if not payloads:
                return [], "no_export"
            return payloads, ""
    except Exception:
        return [], _zip_unreadable_reason(path)


def _parse_chatgpt_export(path: Path) -> tuple[list[dict[str, Any]], str]:
    payloads, reason = _chatgpt_export_payloads(path)
    if reason:
        return [], reason
    chats: list[dict[str, Any]] = []
    saw_list = False
    for name, data in payloads:
        if Path(name).name.lower() == "group_chats.json" and isinstance(data, dict):
            rows = data.get("chats") or []
            if isinstance(rows, list):
                saw_list = True
                for index, item in enumerate(rows):
                    if not isinstance(item, dict):
                        continue
                    origin = f"{path}#group:{item.get('id') or index}"
                    chat = _from_chatgpt_conversation(item, "chatgpt", origin)
                    if chat:
                        chats.append(chat)
            continue
        if _looks_like_claude_export(data):
            continue
        if not isinstance(data, list):
            continue
        saw_list = True
        for index, item in enumerate(data):
            native = ""
            if isinstance(item, dict):
                native = str(item.get("conversation_id") or item.get("uuid") or item.get("id") or index)
            origin = f"{path}#{native or index}"
            chat = _from_chatgpt_conversation(item, "chatgpt", origin)
            if chat:
                chats.append(chat)
    if not chats and not saw_list:
        return [], "no_export"
    return chats, reason


def _chatgpt_app_chats(stats: dict[str, Any]) -> list[dict[str, Any]]:
    found: list[dict[str, Any]] = []
    classic = _home() / "Library" / "Application Support" / "com.openai.chat"
    reasons: list[str] = []
    if not classic.exists():
        return found
    data_files = 0
    data_unreadable = 0
    for folder in classic.glob("conversations-*"):
        files = [path for path in folder.iterdir() if path.is_file()] if folder.is_dir() else []
        for path in files:
            stats["seen"] = stats.get("seen", 0) + 1
            data = None
            if path.suffix.lower() == ".json":
                data = _read_json(path)
            elif path.suffix.lower() == ".data":
                data_files += 1
                data, reason = _decode_chatgpt_data(path)
                if data is None:
                    data_unreadable += 1
                    stats["unreadable"] = stats.get("unreadable", 0) + 1
                    if len(reasons) < 3:
                        reasons.append(reason)
                    continue
            else:
                continue
            chat = _from_chatgpt_conversation(data, "chatgpt", str(path))
            if chat:
                found.append(chat)
            else:
                stats["empty"] = stats.get("empty", 0) + 1
    stats["data_files"] = data_files
    stats["data_unreadable"] = data_unreadable
    if data_unreadable:
        stats["data_reason"] = (
            f"{data_unreadable} van {data_files} .data-bestanden blijven onleesbaar. "
            "Elk bestand heeft een eigen 8-byte kop, is geen UTF-8 of UTF-16, en decodeert niet als JSON, gzip, zlib, zip of sqlite. "
            "ChatGPT.app staat in Programma's/AI tools en gebruikt safeStorage, maar conversations-v3 blijft versleuteld. "
            "Er is geen Keychain-item ChatGPT Safe Storage of conversations_v3_cache. "
            "Claude las deze chats niet uit de .data-bestanden, maar uit de officiele export-zip. "
            "Er zijn geen Keychain-sleutels of inloggegevens gelezen."
        )
        stats["data_samples"] = reasons
    return found


def import_chatgpt() -> list[dict[str, Any]]:
    chats, _stats = import_chatgpt_with_stats()
    return chats


def import_chatgpt_with_stats() -> tuple[list[dict[str, Any]], dict[str, Any]]:
    stats: dict[str, Any] = {"seen": 0, "empty": 0, "unreadable": 0, "duplicate": 0}
    found = _chatgpt_app_chats(stats)
    spots = _export_spots()
    zip_reasons: list[str] = []
    for folder in spots:
        if not folder.is_dir():
            continue
        for path in list(folder.glob("conversations.json")) + list(folder.glob("conversations-*.json")) + list(folder.glob("*.zip")):
            chats, reason = _parse_chatgpt_export(path)
            if reason == "no_export":
                continue
            if reason and reason not in {"unreadable", "empty"}:
                stats["unreadable"] += 1
                zip_reasons.append(reason)
                continue
            if reason == "unreadable":
                stats["unreadable"] += 1
                continue
            stats["seen"] += 1
            found.extend(chats)
    if zip_reasons:
        stats["zip_reason"] = zip_reasons[0] if len(zip_reasons) == 1 else zip_reasons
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
                if name or title:
                    chat["title"] = _redact(str(name or title))[:80]
        elif history_con is not None:
            messages = _codex_thread_messages(history_con, str(thread_id))
            chat = _chat("codex", str(name or title or "Codex"), messages, origin)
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
    from app import namen

    return namen.folder_name(raw, str(_home())) or "Project"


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
                    "name": str(name)[:80] if name else _project_name(label),
                    "source": "codex",
                    "origin": f"codex-project:{project_id}",
                    "instructions": "Geimporteerd uit Codex.",
                }
            )
            stats["codex"] += 1
    found.extend(_claude_export_projects(stats))
    for item in found:
        origin = str(item.get("origin") or item.get("name"))
        item["id"] = hashlib.sha256(origin.encode()).hexdigest()[:10]
    return found, stats


def _claude_export_projects(stats: dict[str, int]) -> list[dict[str, Any]]:
    found: list[dict[str, Any]] = []
    zip_stems = {path.stem for path in _claude_export_files() if path.suffix.lower() == ".zip"}
    for path in _claude_export_files():
        records: list[tuple[str, Any]] = []
        if path.is_dir():
            if path.name in zip_stems or path.with_suffix(".zip").is_file():
                continue
            folder = path / "projects"
            if folder.is_dir():
                for item in sorted(folder.glob("*.json")):
                    records.append((item.name, _read_json(item)))
        elif path.suffix.lower() == ".zip":
            try:
                with zipfile.ZipFile(path) as zf:
                    for name in zf.namelist():
                        if name.startswith("projects/") and name.endswith(".json"):
                            records.append((name, json.loads(zf.read(name))))
                        elif Path(name).name.lower() == "projects.json":
                            records.append((name, json.loads(zf.read(name))))
            except Exception:
                continue
        for name, data in records:
            rows = data if isinstance(data, list) else [data]
            for item in rows:
                if not isinstance(item, dict):
                    continue
                title = str(item.get("name") or "Claude-project")
                instructions = str(item.get("prompt_template") or item.get("description") or "Geimporteerd uit Claude-export.")
                docs = item.get("docs") or item.get("documents") or []
                if isinstance(docs, list) and docs:
                    instructions = (instructions + f"\nDocumenten: {len(docs)}.")[:8000]
                origin = f"{path}#project:{item.get('uuid') or name}"
                found.append(
                    {
                        "name": _project_name(title) if title.startswith("-") else title[:80],
                        "source": "claude",
                        "origin": origin,
                        "instructions": instructions[:8000],
                    }
                )
                stats["claude"] = stats.get("claude", 0) + 1
    return found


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


_SECRET_MARKERS = (
    "token",
    "cookie",
    "password",
    "passwd",
    "secret",
    "apikey",
    "api_key",
    "api-key",
    "auth",
    "oauth",
    "credential",
)


def _is_secret_key(name: str) -> bool:
    lowered = str(name or "").lower()
    return any(marker in lowered for marker in _SECRET_MARKERS)


def _safe_bool_map(raw: Any) -> dict[str, bool]:
    if not isinstance(raw, dict):
        return {}
    out: dict[str, bool] = {}
    for key, value in raw.items():
        if _is_secret_key(str(key)):
            continue
        if isinstance(value, dict) and "enabled" in value:
            out[str(key)] = bool(value.get("enabled"))
        elif isinstance(value, bool):
            out[str(key)] = value
    return out


def _read_json_file(path: Path) -> Any:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        return None


def import_source_settings() -> dict[str, Any]:
    from app import settings as settings_mod

    collected: dict[str, Any] = {"skipped_secrets": 0}
    claude: dict[str, Any] = {}
    claude_settings = _home() / ".claude" / "settings.json"
    data = _read_json_file(claude_settings) if claude_settings.is_file() else None
    if isinstance(data, dict):
        if isinstance(data.get("theme"), str) and not _is_secret_key("theme"):
            claude["theme"] = data["theme"]
        plugins = _safe_bool_map(data.get("enabledPlugins"))
        if plugins:
            claude["plugins"] = plugins
            claude["plugins_on"] = sum(1 for value in plugins.values() if value)
            claude["plugins_total"] = len(plugins)
        models = data.get("modelSettings")
        if isinstance(models, dict):
            claude["models"] = [str(name) for name in models if not _is_secret_key(str(name))]
        for key in data:
            if _is_secret_key(str(key)):
                collected["skipped_secrets"] += 1
    app_cfg = _home() / "Library" / "Application Support" / "Claude" / "config.json"
    cfg = _read_json_file(app_cfg) if app_cfg.is_file() else None
    if isinstance(cfg, dict):
        if isinstance(cfg.get("userThemeMode"), str):
            claude["app_theme"] = cfg["userThemeMode"]
        for key in cfg:
            if _is_secret_key(str(key)):
                collected["skipped_secrets"] += 1
    if claude:
        collected["claude"] = claude

    chatgpt: dict[str, Any] = {}
    chat_root = _home() / "Library" / "Application Support" / "com.openai.chat"
    if chat_root.is_dir():
        encrypted = 0
        for folder in chat_root.glob("models-*"):
            if folder.is_dir():
                encrypted += sum(1 for path in folder.iterdir() if path.suffix == ".data")
        chatgpt["encrypted_model_files"] = encrypted
        chatgpt["readable"] = False
        chatgpt["reason"] = (
            "ChatGPT.app-instellingen staan in versleutelde .data-bestanden. "
            "Thema, modelkeuze en plugins zijn daar niet als tekst te lezen. Inloggegevens niet gelezen."
        )
        collected["chatgpt"] = chatgpt

    import tomllib

    codex: dict[str, Any] = {}
    codex_cfg = _home() / ".codex" / "config.toml"
    if codex_cfg.is_file():
        try:
            parsed = tomllib.loads(codex_cfg.read_text(encoding="utf-8"))
        except Exception:
            parsed = {}
        if isinstance(parsed, dict):
            if isinstance(parsed.get("model"), str):
                codex["model"] = parsed["model"]
            if isinstance(parsed.get("model_reasoning_effort"), str):
                codex["reasoning"] = parsed["model_reasoning_effort"]
            plugins = _safe_bool_map(parsed.get("plugins"))
            if plugins:
                codex["plugins"] = plugins
                codex["plugins_on"] = sum(1 for value in plugins.values() if value)
                codex["plugins_total"] = len(plugins)
            for key in parsed:
                if _is_secret_key(str(key)):
                    collected["skipped_secrets"] += 1
    if codex:
        collected["codex"] = codex

    cursor: dict[str, Any] = {}
    storage = _home() / "Library" / "Application Support" / "Cursor" / "User" / "globalStorage" / "storage.json"
    stored = _read_json_file(storage) if storage.is_file() else None
    if isinstance(stored, dict):
        if isinstance(stored.get("theme"), str):
            cursor["theme"] = stored["theme"]
        if isinstance(stored.get("glass.theme.settingsId"), str):
            cursor["theme_name"] = stored["glass.theme.settingsId"]
        for key in stored:
            if _is_secret_key(str(key)):
                collected["skipped_secrets"] += 1
    user_settings = _home() / "Library" / "Application Support" / "Cursor" / "User" / "settings.json"
    user = _read_json_file(user_settings) if user_settings.is_file() else None
    if isinstance(user, dict):
        for key, value in user.items():
            if _is_secret_key(str(key)):
                collected["skipped_secrets"] += 1
                continue
            if "theme" in str(key).lower() and isinstance(value, str):
                cursor["theme"] = value
            if "model" in str(key).lower() and isinstance(value, str) and not _is_secret_key(str(key)):
                cursor["model"] = value
    cli = _home() / ".cursor" / "cli-config.json"
    cli_data = _read_json_file(cli) if cli.is_file() else None
    if isinstance(cli_data, dict):
        model = cli_data.get("selectedModel") if isinstance(cli_data.get("selectedModel"), dict) else cli_data.get("model")
        if isinstance(model, dict) and isinstance(model.get("modelId"), str):
            cursor["model"] = model["modelId"]
        display = cli_data.get("display")
        if isinstance(display, dict) and isinstance(display.get("mode"), str):
            cursor["display"] = display["mode"]
        for key in cli_data:
            if _is_secret_key(str(key)):
                collected["skipped_secrets"] += 1
    plugin_ids: set[str] = set()
    vscdb = _home() / "Library" / "Application Support" / "Cursor" / "User" / "globalStorage" / "state.vscdb"
    if vscdb.is_file():
        try:
            con = sqlite3.connect(f"file:{vscdb}?mode=ro", uri=True)
            rows = con.execute(
                "SELECT key, value FROM ItemTable WHERE key LIKE 'cursor.plugins.installedIds.%'"
            ).fetchall()
            theme_row = con.execute("SELECT value FROM ItemTable WHERE key = 'colorThemeData'").fetchone()
            con.close()
        except sqlite3.Error:
            rows = []
            theme_row = None
        if theme_row and not cursor.get("theme_name"):
            raw = theme_row[0]
            if isinstance(raw, bytes):
                raw = raw.decode("utf-8", "replace")
            try:
                theme_data = json.loads(raw)
            except Exception:
                theme_data = {}
            if isinstance(theme_data, dict) and isinstance(theme_data.get("label"), str):
                cursor["theme_name"] = theme_data["label"]
        for _key, value in rows:
            try:
                items = json.loads(value)
            except Exception:
                continue
            if isinstance(items, list):
                for item in items:
                    if isinstance(item, dict) and item.get("id"):
                        plugin_ids.add(str(item["id"]))
        if plugin_ids:
            cursor["plugins_installed"] = len(plugin_ids)
            cursor["plugins_on"] = True
    if cursor:
        collected["cursor"] = cursor

    current = settings_mod.load()
    current["source_settings"] = collected
    settings_mod.save(current)
    return {
        "claude": bool(collected.get("claude")),
        "chatgpt": bool(collected.get("chatgpt")),
        "codex": bool(collected.get("codex")),
        "cursor": bool(collected.get("cursor")),
        "skipped_secrets": collected.get("skipped_secrets") or 0,
        "claude_plugins_on": (collected.get("claude") or {}).get("plugins_on") or 0,
        "codex_plugins_on": (collected.get("codex") or {}).get("plugins_on") or 0,
        "cursor_plugins": (collected.get("cursor") or {}).get("plugins_installed") or 0,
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


def _norm_path(value: str) -> str:
    text = (value or "").strip()
    if not text:
        return ""
    try:
        return str(Path(text).expanduser().resolve())
    except OSError:
        return str(Path(text).expanduser())


def _under(path: str, root: str) -> bool:
    if not path or not root:
        return False
    return path == root or path.startswith(root.rstrip("/") + "/")


def _claude_project_for_origin(origin: str, folders: list[tuple[str, str]]) -> str:
    path = _norm_path(origin)
    hits = [project_id for folder, project_id in folders if _under(path, folder)]
    if len(hits) == 1:
        return hits[0]
    return ""


def _cursor_composer_projects(projects: list[dict[str, Any]], composer_ids: set[str]) -> dict[str, str]:
    owners: dict[str, set[str]] = {}
    if not composer_ids:
        return {}
    for item in projects:
        if str(item.get("source") or "") != "cursor":
            continue
        folder = Path(str(item.get("origin") or ""))
        project_id = str(item.get("id") or "")
        if not project_id or not folder.is_dir():
            continue
        try:
            paths = folder.rglob("*")
        except OSError:
            continue
        for path in paths:
            try:
                if not path.is_file():
                    continue
            except OSError:
                continue
            if path.stem in composer_ids:
                owners.setdefault(path.stem, set()).add(project_id)
    return {composer_id: next(iter(ids)) for composer_id, ids in owners.items() if len(ids) == 1}


def _codex_thread_projects() -> dict[str, str]:
    state = _home() / ".codex" / "state_5.sqlite"
    if not state.is_file():
        return {}
    try:
        con = sqlite3.connect(f"file:{state}?mode=ro", uri=True)
    except sqlite3.Error:
        return {}
    try:
        cols = {str(row[1]) for row in con.execute("PRAGMA table_info(threads)")}
        if "id" not in cols:
            return {}
        select = ["id"]
        select.append("project_id" if "project_id" in cols else "''")
        select.append("cwd" if "cwd" in cols else "''")
        select.append("rollout_path" if "rollout_path" in cols else "''")
        threads = con.execute(f"SELECT {', '.join(select)} FROM threads").fetchall()
        roots: list[tuple[str, str]] = []
        try:
            roots = [
                (str(project_id), _norm_path(str(path)))
                for project_id, _pos, path in con.execute("SELECT project_id, position, path FROM project_roots")
                if project_id and path
            ]
        except sqlite3.Error:
            roots = []
    except sqlite3.Error:
        return {}
    finally:
        con.close()
    from app import projects as projects_mod

    imported = {
        str(item.get("origin") or ""): str(item.get("id") or "")
        for item in projects_mod.list_projects()
        if str(item.get("origin") or "").startswith("codex-project:")
    }
    found: dict[str, str] = {}
    for thread_id, project_id, cwd, rollout_path in threads:
        tid = str(thread_id or "")
        if not tid:
            continue
        linked = ""
        native = str(project_id or "")
        if native:
            linked = imported.get(f"codex-project:{native}", "")
        if not linked:
            cwd_path = _norm_path(str(cwd or ""))
            hits = sorted({pid for pid, root in roots if _under(cwd_path, root)})
            if len(hits) == 1:
                linked = imported.get(f"codex-project:{hits[0]}", "")
        if not linked:
            continue
        found[f"codex-thread:{tid}"] = linked
        rollout = str(rollout_path or "")
        if rollout:
            found[rollout] = linked
            found[_norm_path(rollout)] = linked
    return found


def link_imported_chats() -> dict[str, int]:
    heads = store.imported_chat_heads()
    stats = {"linked": 0, "claude": 0, "cursor": 0, "codex": 0, "skipped": 0}
    if not heads:
        return stats
    from app import projects as projects_mod

    projects = projects_mod.list_projects()
    claude_folders = [
        (_norm_path(str(item.get("origin") or "")), str(item.get("id") or ""))
        for item in projects
        if str(item.get("source") or "") == "claude" and str(item.get("origin") or "") and "#" not in str(item.get("origin") or "")
    ]
    composer_ids = {
        str(item.get("origin") or "")
        for item in heads
        if str(item.get("source") or "") == "cursor" and "/" not in str(item.get("origin") or "")
    }
    cursor_links = _cursor_composer_projects(projects, composer_ids)
    codex_links = _codex_thread_projects()
    mapping: dict[str, str] = {}
    for item in heads:
        if item.get("project_id"):
            continue
        origin = str(item.get("origin") or "")
        source = str(item.get("source") or "")
        project_id = ""
        if source == "claude":
            project_id = _claude_project_for_origin(origin, claude_folders)
        elif source == "cursor":
            project_id = cursor_links.get(origin, "")
        elif source == "codex":
            project_id = codex_links.get(origin) or codex_links.get(_norm_path(origin), "")
        if project_id:
            mapping[str(item.get("id") or "")] = project_id
            stats[source] = stats.get(source, 0) + 1
        else:
            stats["skipped"] += 1
    stats["linked"] = store.assign_project_ids(mapping)
    return stats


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
    linked = link_imported_chats()
    settings_stats = import_source_settings()
    return {
        "ok": True,
        "imported": imported,
        "counts": counts,
        "skipped": skipped,
        "linked": linked,
        "projects_added": projects_added,
        "project_stats": project_stats,
        "skills": skills_stats,
        "rules": rules_stats,
        "memory": memory_stats,
        "settings": settings_stats,
        "store": store.chat_counts(),
    }
