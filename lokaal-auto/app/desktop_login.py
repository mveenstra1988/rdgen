"""Desktop-login van Claude.app en Cursor.app, zonder tokens over te nemen."""

from __future__ import annotations

import json
import sqlite3
from pathlib import Path
from typing import Any


def _app_running(name: str) -> bool:
    try:
        import subprocess

        proc = subprocess.run(["pgrep", "-x", name], capture_output=True, text=True, timeout=3)
        return proc.returncode == 0
    except Exception:
        return False


def claude_desktop() -> dict[str, Any]:
    app = Path("/Applications/AI tools/Claude.app")
    if not app.is_dir():
        app = Path("/Applications/Claude.app")
    config = Path.home() / "Library" / "Application Support" / "Claude" / "claude_desktop_config.json"
    sessions = Path.home() / "Library" / "Application Support" / "Claude" / "claude-code-sessions"
    oauth = False
    claude_json = Path.home() / ".claude.json"
    if claude_json.is_file():
        try:
            data = json.loads(claude_json.read_text(encoding="utf-8"))
            oauth = bool(isinstance(data, dict) and data.get("oauthAccount"))
        except (OSError, json.JSONDecodeError):
            oauth = False
    present = app.is_dir()
    running = _app_running("Claude")
    logged = bool(present and (oauth or sessions.is_dir() or config.is_file()))
    return {
        "present": present,
        "running": running,
        "logged_in": logged,
        "path": str(app) if present else "",
    }


def cursor_desktop() -> dict[str, Any]:
    app = Path("/Applications/Cursor.app")
    db = Path.home() / "Library" / "Application Support" / "Cursor" / "User" / "globalStorage" / "state.vscdb"
    email_set = False
    token_set = False
    if db.is_file():
        try:
            con = sqlite3.connect(f"file:{db}?mode=ro", uri=True)
            try:
                row = con.execute(
                    "select length(value) from ItemTable where key = ?",
                    ("cursorAuth/cachedEmail",),
                ).fetchone()
                email_set = bool(row and int(row[0] or 0) > 0)
                tok = con.execute(
                    "select length(value) from ItemTable where key = ?",
                    ("cursorAuth/accessToken",),
                ).fetchone()
                token_set = bool(tok and int(tok[0] or 0) > 0)
            finally:
                con.close()
        except sqlite3.Error:
            email_set = False
            token_set = False
    present = app.is_dir()
    running = _app_running("Cursor")
    return {
        "present": present,
        "running": running,
        "logged_in": bool(present and email_set and token_set),
        "path": str(app) if present else "",
    }


def chatgpt_desktop() -> dict[str, Any]:
    app = Path("/Applications/AI tools/ChatGPT.app")
    bundled = app / "Contents" / "Resources" / "codex-cli" / "bin" / "codex"
    return {
        "present": app.is_dir(),
        "running": _app_running("ChatGPT"),
        "bundled_cli": bundled.is_file(),
        "path": str(app) if app.is_dir() else "",
    }


def status() -> dict[str, Any]:
    return {
        "claude": claude_desktop(),
        "cursor": cursor_desktop(),
        "chatgpt": chatgpt_desktop(),
    }
