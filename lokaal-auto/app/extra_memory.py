"""Geheugen van Claude, Codex en de persoonlijke store. Geen geheimen kopiëren."""

from __future__ import annotations

import json
import sqlite3
from pathlib import Path

from app.koppelingen import redact

PERSONAL = (
    Path.home()
    / "Library"
    / "Application Support"
    / "Cursor"
    / "AgentStores"
    / "cursor_agent_stores"
    / "u429087247"
    / "files"
    / "geheugen"
)


def _clip(text: str, limit: int = 2500) -> str:
    cleaned = redact(text or "")
    lines = []
    for line in cleaned.splitlines():
        low = line.lower()
        if any(word in low for word in ("password=", "token=", "secret=", "authorization:")):
            continue
        lines.append(line)
    return "\n".join(lines)[:limit]


def claude_memory() -> str:
    chunks: list[str] = []
    root = Path.home() / ".claude" / "projects"
    if root.is_dir():
        files = sorted(root.glob("*/memory/MEMORY.md"), key=lambda p: p.stat().st_mtime, reverse=True)
        for path in files:
            try:
                chunks.append(_clip(path.read_text(encoding="utf-8", errors="replace"), 1800))
            except OSError:
                continue
    extra = Path.home() / ".claude" / "CLAUDE.md"
    if extra.is_file():
        try:
            chunks.append(_clip(extra.read_text(encoding="utf-8", errors="replace"), 800))
        except OSError:
            pass
    return _clip("\n\n".join(part for part in chunks if part.strip()), 4000)


def codex_memory() -> str:
    db = Path.home() / ".codex" / "memories_1.sqlite"
    agents = Path.home() / ".codex" / "AGENTS.md"
    parts: list[str] = []
    if agents.is_file():
        try:
            parts.append(_clip(agents.read_text(encoding="utf-8", errors="replace"), 800))
        except OSError:
            pass
    if not db.is_file():
        return "\n\n".join(parts)
    try:
        con = sqlite3.connect(f"file:{db}?mode=ro", uri=True)
    except sqlite3.Error:
        return "\n\n".join(parts)
    try:
        tables = [row[0] for row in con.execute("select name from sqlite_master where type='table'")]
        for table in tables:
            cols = [row[1] for row in con.execute(f"pragma table_info({table})")]
            text_cols = [col for col in cols if col.lower() in {"content", "text", "memory", "body", "value", "summary"}]
            if not text_cols:
                continue
            col = text_cols[0]
            try:
                rows = con.execute(f"select {col} from {table} limit 12").fetchall()
            except sqlite3.Error:
                continue
            blob = "\n".join(str(row[0] or "") for row in rows if row and row[0])
            if blob.strip():
                parts.append(_clip(blob, 1600))
                break
    finally:
        con.close()
    return "\n\n".join(part for part in parts if part.strip())


def personal_memory(hint: str = "") -> str:
    parts: list[str] = []
    hot = PERSONAL / "heet.md"
    if hot.is_file():
        try:
            parts.append(_clip(hot.read_text(encoding="utf-8", errors="replace"), 1200))
        except OSError:
            pass
    projects = PERSONAL / "projecten"
    low = (hint or "").lower()
    if projects.is_dir() and low:
        for path in sorted(projects.glob("*.md")):
            if path.stem.lower() in low or path.stem.lower() in {"rdgen", "lokaal-auto", "vit-ai"}:
                try:
                    parts.append(_clip(path.read_text(encoding="utf-8", errors="replace"), 800))
                except OSError:
                    continue
                break
    return "\n\n".join(part for part in parts if part.strip())


def needed(hint: str) -> bool:
    low = (hint or "").lower()
    words = (
        "geheugen",
        "memory",
        "eerder",
        "afspraak",
        "onthoud",
        "vorig",
        "besloten",
        "project",
        "servicehub",
        "directadmin",
        "sitebeheer",
        "proxmox",
        "kluis",
    )
    return any(word in low for word in words)


def claude_export_memory() -> str:
    chunks: list[str] = []
    spots = [Path.home() / "Downloads", Path.home() / "Desktop", Path.home() / "Documents"]
    for folder in spots:
        if not folder.is_dir():
            continue
        candidates = list(folder.glob("*.zip")) + [path for path in folder.glob("data-*") if path.is_dir()]
        for path in candidates:
            raw = None
            if path.is_dir():
                mem = path / "memories.json"
                if mem.is_file():
                    try:
                        raw = json.loads(mem.read_text(encoding="utf-8"))
                    except Exception:
                        raw = None
            elif path.suffix.lower() == ".zip":
                try:
                    import zipfile

                    with zipfile.ZipFile(path) as zf:
                        name = next((item for item in zf.namelist() if Path(item).name.lower() == "memories.json"), "")
                        if name:
                            raw = json.loads(zf.read(name))
                except Exception:
                    raw = None
            rows = raw if isinstance(raw, list) else []
            for item in rows:
                if not isinstance(item, dict):
                    continue
                text = item.get("conversations_memory")
                if isinstance(text, str) and text.strip():
                    chunks.append(_clip(text, 4000))
                projects = item.get("project_memories")
                if isinstance(projects, dict):
                    for value in projects.values():
                        if isinstance(value, str) and value.strip():
                            chunks.append(_clip(value, 800))
                        elif isinstance(value, dict):
                            body = value.get("content") or value.get("memory") or value.get("text") or ""
                            if isinstance(body, str) and body.strip():
                                chunks.append(_clip(body, 800))
    return _clip("\n\n".join(part for part in chunks if part.strip()), 4000)


def stored_memory() -> str:
    blocks = []
    exported = claude_export_memory()
    if exported:
        blocks.append("Claude.ai-geheugen:\n" + exported)
    claude = claude_memory()
    if claude:
        blocks.append("Claude-geheugen:\n" + claude)
    codex = codex_memory()
    if codex:
        blocks.append("Codex-geheugen:\n" + codex)
    personal = personal_memory("geheugen project")
    if personal:
        blocks.append("Persoonlijk geheugen:\n" + personal)
    return "\n\n".join(blocks).strip()


def prompt_block(hint: str = "") -> str:
    if not needed(hint):
        return ""
    blocks = []
    claude = claude_memory()
    if claude:
        blocks.append("Claude-geheugen:\n" + claude)
    codex = codex_memory()
    if codex:
        blocks.append("Codex-geheugen:\n" + codex)
    personal = personal_memory(hint)
    if personal:
        blocks.append("Persoonlijk geheugen:\n" + personal)
    return "\n\n".join(blocks)
