from __future__ import annotations

import os
from pathlib import Path


def home() -> Path:
    raw = os.environ.get("LOKAAL_AUTO_HOME", "").strip()
    path = Path(raw) if raw else Path.home() / ".config" / "lokaal-auto"
    path.mkdir(parents=True, exist_ok=True)
    return path


def settings_path() -> Path:
    return home() / "settings.json"


def chats_path() -> Path:
    return home() / "chats.json"


def state_path() -> Path:
    return home() / "account-state.json"
