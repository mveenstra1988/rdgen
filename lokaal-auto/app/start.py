"""Antwoorden van de eerste start, bewaard in de instellingen."""

from __future__ import annotations

import os
import shlex
import subprocess
import sys
import threading
import time
from pathlib import Path
from typing import Any

from app import settings

CHOICES = {
    "style": ("gewoon", "kort", "uitleg", "formeel", "eigen"),
    "work_mode": ("chat", "plan", "agent"),
    "preview": ("desktop", "phone"),
    "view": ("chat", "editor"),
}

LOGINS = {
    "claude": ("Claude", "auth login"),
    "codex": ("ChatGPT", "login"),
    "cursor": ("Cursor", "login"),
    "gemini": ("Gemini", ""),
    "grok": ("Grok", "login"),
}

_PICKER = """
on run argv
  activate
  set startFolder to POSIX file (item 1 of argv)
  set picked to choose folder with prompt (item 2 of argv) default location startFolder
  return POSIX path of picked
end run
"""


def suggested_workspace() -> str:
    home = Path.home()
    for path in (home / "AI-projecten", Path("/Users/mveenstra/AI-projecten"), home / "Documents", home):
        if path.is_dir():
            return str(path)
    return ""


def _folder(raw: str) -> str:
    folder = Path(raw).expanduser()
    if not folder.is_absolute() or not folder.is_dir():
        raise ValueError("Die map bestaat niet. Kies een map met Bladeren.")
    return str(folder)


def current() -> dict[str, Any]:
    data = settings.load()
    saved = data.get("start") if isinstance(data.get("start"), dict) else {}
    workspace = str(data.get("workspace") or "")
    return {
        "done": bool(saved.get("done")),
        "workspace": workspace,
        "suggested_workspace": workspace or suggested_workspace(),
        "theme": settings.theme_of(data),
        "model": str(saved.get("model") or ""),
        "use_cli": dict(data.get("use_cli") or {}),
        "style": str(saved.get("style") or ""),
        "work_mode": str(saved.get("work_mode") or ""),
        "instructions": str(data.get("instructions") or ""),
        "custom_style": str(data.get("custom_style") or ""),
        "preview": str(saved.get("preview") or ""),
        "view": str(saved.get("view") or ""),
    }


def save(payload: dict[str, Any]) -> dict[str, Any]:
    data = settings.load()
    saved = dict(data.get("start") or {}) if isinstance(data.get("start"), dict) else {}
    workspace = str(payload.get("workspace") or "").strip()
    if workspace:
        data["workspace"] = _folder(workspace)
        data["workspace_defaulted"] = False
    theme = str(payload.get("theme") or "").strip()
    if theme:
        if theme not in settings.THEMES:
            raise ValueError("Kies Auto, Licht of Donker.")
        data["theme"] = theme
    model = str(payload.get("model") or "").strip()
    if model:
        saved["model"] = model[:200]
    use_cli = payload.get("use_cli")
    if isinstance(use_cli, dict):
        for name in LOGINS:
            if name in use_cli:
                data["use_cli"][name] = bool(use_cli[name])
    if payload.get("instructions") is not None:
        data["instructions"] = str(payload["instructions"]).strip()[:4000]
    if payload.get("custom_style") is not None:
        data["custom_style"] = str(payload["custom_style"]).strip()[:2000]
    for key, allowed in CHOICES.items():
        value = str(payload.get(key) or "").strip()
        if not value:
            continue
        if value not in allowed:
            raise ValueError("Onbekende keuze.")
        saved[key] = value
    if payload.get("done"):
        saved["done"] = True
    data["start"] = saved
    settings.save(data)
    return current()


def apply_to_chat(chat: dict[str, Any]) -> bool:
    saved = current()
    changed = False
    if saved["work_mode"]:
        chat["work_mode"] = saved["work_mode"]
        changed = True
    if saved["model"]:
        chat["model"] = saved["model"]
        changed = True
    return changed


def pick_folder(start: str = "", prompt: str = "Kies een map") -> str:
    if sys.platform != "darwin":
        raise RuntimeError("De mapkiezer werkt alleen op de Mac.")
    folder = Path(start).expanduser() if start else Path(suggested_workspace())
    if not folder.is_dir():
        folder = Path.home()
    try:
        proc = subprocess.run(
            ["/usr/bin/osascript", "-e", _PICKER, str(folder), prompt[:80]],
            capture_output=True,
            text=True,
            timeout=600,
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise RuntimeError("De mapkiezer ging niet open.") from exc
    if proc.returncode != 0:
        if "-128" in (proc.stderr or ""):
            return ""
        raise RuntimeError("De mapkiezer ging niet open.")
    picked = proc.stdout.strip()
    return picked.rstrip("/") or picked


def open_login(name: str) -> str:
    from app import providers

    if name not in LOGINS:
        raise ValueError("Onbekend abonnement.")
    status = providers.cli_status()
    key = name
    binary = str((status.get(name) or {}).get("binary") or "")
    args = LOGINS[name][1]
    if name == "gemini":
        antigravity = str((status.get("antigravity") or {}).get("binary") or "")
        if antigravity:
            key, binary, args = "antigravity", antigravity, "login"
    if not binary:
        raise ValueError("Dit abonnement staat niet op deze Mac. Het is optioneel.")
    command = (shlex.quote(binary) + " " + args).strip()
    script = 'on run argv\ntell application "Terminal"\nactivate\ndo script (item 1 of argv)\nend tell\nend run'
    try:
        proc = subprocess.run(["/usr/bin/osascript", "-e", script, command], capture_output=True, text=True, timeout=15)
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise RuntimeError("Terminal ging niet open. Log in met " + command) from exc
    if proc.returncode != 0:
        raise RuntimeError("Terminal ging niet open. Log in met " + command)
    providers.clear_catalog_cache()
    watch_login(key)
    return command


_watching: set[str] = set()


def app_window_pid() -> int | None:
    profile = os.environ.get("LOKAAL_AUTO_WINDOW", "").strip()
    if not profile:
        return None
    try:
        rows = subprocess.run(["/bin/ps", "-axo", "pid=,command="], capture_output=True, text=True, timeout=5).stdout
    except (OSError, subprocess.TimeoutExpired):
        return None
    for row in rows.splitlines():
        pid, _, command = row.strip().partition(" ")
        if f"--user-data-dir={profile}" in command and "--app=" in command and "--type=" not in command:
            return int(pid)
    return None


def show_app_window() -> bool:
    pid = app_window_pid()
    if not pid:
        return False
    script = (
        'ObjC.import("AppKit");'
        f"var app = $.NSRunningApplication.runningApplicationWithProcessIdentifier({pid});"
        "app.unhide; app.activateWithOptions(3);"
    )
    try:
        proc = subprocess.run(["/usr/bin/osascript", "-l", "JavaScript", "-e", script], capture_output=True, timeout=10)
    except (OSError, subprocess.TimeoutExpired):
        return False
    return proc.returncode == 0


def _wait_for_login(key: str, timeout: float = 600, every: float = 2) -> bool:
    from app import providers

    end = time.monotonic() + timeout
    try:
        while time.monotonic() < end:
            time.sleep(every)
            info = providers.cli_status(only=key).get(key) or {}
            if info.get("available") and info.get("detail") != "status onbekend":
                providers.clear_catalog_cache()
                show_app_window()
                return True
        return False
    finally:
        _watching.discard(key)


def watch_login(key: str) -> None:
    if key in _watching:
        return
    _watching.add(key)
    threading.Thread(target=_wait_for_login, args=(key,), daemon=True).start()


def connections() -> list[str]:
    from app import koppelingen, vit_systemen

    workspace = str(settings.load().get("workspace") or "")
    found = ["bestanden", "terminal", "kennisbank"]
    try:
        if koppelingen.mcp_servers(workspace):
            found.append("MCP")
        if koppelingen.ssh_hosts():
            found.append("SSH")
        found.extend(str(item["name"]) for item in vit_systemen.catalog() if item.get("ready"))
    except OSError:
        pass
    return found
