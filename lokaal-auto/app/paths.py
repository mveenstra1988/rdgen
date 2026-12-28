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


# Een Cursor-agent die deze app start, geeft zijn eigen sessie mee. Daarmee
# ziet de Cursor CLI de gewone login van de gebruiker niet.
_INHERITED_AGENT_ENV = (
    "AGENT_CLI_CREDENTIAL_STORE",
    "AGENT_CLI_WORKER_SIGNAL_HANDLED",
    "AGENT_TRANSCRIPTS",
    "CURSOR_AGENT",
    "CURSOR_AGENT_WORKER_EXTENSION",
    "CURSOR_AGENT_WORKER_ID",
    "CURSOR_AGENT_STORE_FILES_DIR",
    "CURSOR_AGENT_STORE_SHARED_PATHS",
    "CURSOR_CONVERSATION_ID",
    "CURSOR_DATA_DIR",
    "CURSOR_INVOKED_AS",
    "CURSOR_REQUEST_ID",
    "CURSOR_WORKER_IDLE_RELEASE_TIMEOUT",
    "CURSOR_WORKER_RUN_SCRATCH_DIR",
    "__CURSOR_SANDBOX_ENV_PRESERVE",
)


def drop_inherited_agent_env() -> None:
    for name in _INHERITED_AGENT_ENV:
        os.environ.pop(name, None)


def ensure_tool_path() -> str:
    drop_inherited_agent_env()
    parts = [
        part for part in os.environ.get("PATH", "").split(os.pathsep)
        if part and "cursor-agent-worker" not in part
    ]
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
