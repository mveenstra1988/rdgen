from __future__ import annotations

import os
from pathlib import Path


def tool_dirs() -> list[Path]:
    home_dir = Path.home()
    found: list[Path] = []
    for folder in (
        Path("/opt/homebrew/bin"),
        Path("/usr/local/bin"),
        home_dir / ".local" / "bin",
        home_dir / ".lmstudio" / "bin",
        home_dir / ".grok" / "bin",
        home_dir / "Library" / "Application Support" / "fnm" / "aliases" / "default" / "bin",
        home_dir / ".local" / "share" / "fnm" / "aliases" / "default" / "bin",
    ):
        if folder.is_dir():
            found.append(folder)
    return found


def ensure_tool_path() -> str:
    parts = [part for part in os.environ.get("PATH", "").split(os.pathsep) if part]
    seen = set(parts)
    for folder in tool_dirs():
        text = str(folder)
        if text not in seen:
            parts.append(text)
            seen.add(text)
    os.environ["PATH"] = os.pathsep.join(parts)
    return os.environ["PATH"]


def home() -> Path:
    raw = os.environ.get("LOKAAL_AUTO_HOME", "").strip()
    path = Path(raw) if raw else Path.home() / ".config" / "lokaal-auto"
    path.mkdir(parents=True, exist_ok=True)
    return path


def settings_path() -> Path:
    return home() / "settings.json"


def chats_path() -> Path:
    return home() / "chats.json"


def chats_db_path() -> Path:
    return home() / "chats.sqlite"


def state_path() -> Path:
    return home() / "account-state.json"
