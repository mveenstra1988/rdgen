"""Lokaal logboek zonder de echte klantgegevens."""

from __future__ import annotations

import json
import time
from typing import Any

from app.paths import home


def _path():
    return home() / "audit.jsonl"


def write(entry: dict[str, Any]) -> None:
    row = {
        "at": time.time(),
        "chat_id": entry.get("chat_id"),
        "model": entry.get("model"),
        "scrambled": entry.get("scrambled") or [],
        "changes_allowed": bool(entry.get("changes_allowed")),
        "customer": bool(entry.get("customer")),
    }
    with _path().open("a", encoding="utf-8") as handle:
        handle.write(json.dumps(row, ensure_ascii=False) + "\n")


def recent(limit: int = 30) -> list[dict[str, Any]]:
    path = _path()
    if not path.is_file():
        return []
    rows = []
    for line in path.read_text(encoding="utf-8").splitlines()[-limit:]:
        try:
            rows.append(json.loads(line))
        except json.JSONDecodeError:
            continue
    return rows
