"""Cursor-regels en hooknamen van deze Mac. Wachtwoordblokkade blijft staan."""

from __future__ import annotations

import json
from pathlib import Path

PASSWORD_BLOCK = (
    "Klantwachtwoorden resetten, wijzigen of tijdelijk vervangen mag niet. "
    "Ook geen app-wachtwoord dat de klantlogin vervangt. "
    "Deze blokkade gaat voor andere hooks en regels."
)


def _rule_text(path: Path) -> str:
    try:
        text = path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return ""
    if text.startswith("---"):
        parts = text.split("---", 2)
        text = parts[2] if len(parts) >= 3 else text
    return text.strip()[:1500]


def cursor_rules(workspace: str = "") -> list[str]:
    found: list[str] = []
    folders = [Path.home() / ".cursor" / "rules"]
    if workspace:
        folders.append(Path(workspace).expanduser() / ".cursor" / "rules")
    for folder in folders:
        if not folder.is_dir():
            continue
        for path in sorted(folder.glob("*.mdc")):
            text = _rule_text(path)
            if text:
                found.append(path.name + ":\n" + text)
    return found


def hook_names() -> list[str]:
    names: list[str] = []
    settings = Path.home() / ".claude" / "settings.json"
    if settings.is_file():
        try:
            data = json.loads(settings.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            data = {}
        hooks = data.get("hooks") if isinstance(data, dict) else None
        if isinstance(hooks, dict):
            names.extend(sorted(str(key) for key in hooks))
    cursor_hooks = Path.home() / ".cursor" / "hooks.json"
    if cursor_hooks.is_file():
        names.append("cursor-hooks")
    return names


def prompt_block(workspace: str = "") -> str:
    lines = [PASSWORD_BLOCK]
    rules = cursor_rules(workspace)
    if rules:
        lines.append("Cursor-regels op deze Mac:")
        lines.extend(rules)
    hooks = hook_names()
    if hooks:
        lines.append("Hooks op deze Mac: " + ", ".join(hooks) + ". Ze mogen de wachtwoordblokkade niet opheffen.")
    return "\n\n".join(lines)
