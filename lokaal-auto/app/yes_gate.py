"""Ja-poort voor schrijvende tools. Lezen blijft toegestaan."""

from __future__ import annotations

import json
import re
from typing import Any

READ_TOOLS = {
    "list_files",
    "read_file",
    "search",
    "web_search",
    "mcp_list",
    "mcp_tools",
    "vit_lijst",
    "vit_status",
    "vit_zoek",
    "chrome_lijst",
    "chrome_lees",
    "kennis_zoek",
}

WRITE_TOOLS = {
    "write_file",
    "run",
    "terminal",
    "ssh",
    "mcp_call",
    "vit_werk",
    "chrome_open",
    "remember",
    "cli_schrijven",
}

READ_MCP = re.compile(
    r"^(list|get|read|search|status|find|describe|show|fetch|query|lookup|info|inspect)([_\-].*)?$",
    re.I,
)
READ_VIT = {"status", "lijst", "list", "zoek", "search", "info"}
READ_SSH = re.compile(r"^(hostname|pwd|ls|uptime|whoami|df|uname|date|id)\b", re.I)


def needs_yes(name: str, payload: dict[str, Any] | None = None) -> bool:
    payload = payload or {}
    tool = (name or "").strip()
    if tool in READ_TOOLS:
        return False
    if tool == "mcp_call":
        called = str(payload.get("tool") or "").strip()
        return not bool(READ_MCP.match(called))
    if tool == "vit_werk":
        actie = str(payload.get("actie") or payload.get("action") or "status").strip().lower()
        return actie not in READ_VIT
    if tool == "ssh":
        command = str(payload.get("command") or "").strip()
        return not bool(READ_SSH.match(command))
    if tool in WRITE_TOOLS:
        return True
    return True


def public_payload(payload: dict[str, Any] | None) -> dict[str, Any]:
    clean: dict[str, Any] = {}
    for key, value in (payload or {}).items():
        if key in {"ja", "yes"}:
            continue
        if isinstance(value, str):
            text = value
            if len(text) > 240:
                text = text[:240] + "..."
            clean[key] = text
        elif isinstance(value, (int, float, bool)) or value is None:
            clean[key] = value
        else:
            dumped = json.dumps(value, ensure_ascii=False)
            clean[key] = dumped[:240]
    try:
        from app.koppelingen import redact

        raw = redact(json.dumps(clean, ensure_ascii=False))
        loaded = json.loads(raw)
        if isinstance(loaded, dict):
            return loaded
    except Exception:
        pass
    return clean


def strip_self_yes(payload: dict[str, Any] | None) -> dict[str, Any]:
    clean = dict(payload or {})
    clean.pop("ja", None)
    clean.pop("yes", None)
    return clean
