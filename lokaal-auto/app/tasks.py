"""Geplande taken, zoals in ChatGPT. Ze draaien lokaal zolang de app open is."""

from __future__ import annotations

import json
import time
import uuid
from typing import Any

from app.paths import home


def _path():
    return home() / "tasks.json"


def _read() -> list[dict[str, Any]]:
    path = _path()
    if not path.is_file():
        return []
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError:
        return []
    return data if isinstance(data, list) else []


def _write(items: list[dict[str, Any]]) -> None:
    _path().write_text(json.dumps(items, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def list_tasks() -> list[dict[str, Any]]:
    items = [item for item in _read() if isinstance(item, dict) and item.get("id")]
    items.sort(key=lambda item: item.get("due") or 0)
    return items


def save_task(data: dict[str, Any]) -> dict[str, Any]:
    text = str(data.get("text") or "").strip()
    if not text:
        raise ValueError("Vul een taak in.")
    minutes = int(data.get("minutes") or 0)
    if minutes < 1:
        raise ValueError("Kies minstens 1 minuut.")
    repeat = bool(data.get("repeat"))
    task = {
        "id": uuid.uuid4().hex[:10],
        "text": text[:2000],
        "minutes": minutes,
        "repeat": repeat,
        "due": time.time() + minutes * 60,
        "done": False,
        "chat_id": "",
        "alleen_concept": True,
    }
    items = _read()
    items.append(task)
    _write(items)
    return task


def delete_task(task_id: str) -> None:
    _write([item for item in _read() if not (isinstance(item, dict) and item.get("id") == task_id)])


def due_tasks(now: float | None = None) -> list[dict[str, Any]]:
    now = time.time() if now is None else now
    return [item for item in list_tasks() if not item.get("done") and float(item.get("due") or 0) <= now]


def mark_ran(task_id: str, chat_id: str) -> None:
    items = _read()
    now = time.time()
    for item in items:
        if item.get("id") != task_id:
            continue
        item["chat_id"] = chat_id
        if item.get("repeat"):
            item["due"] = now + int(item.get("minutes") or 1) * 60
            item["done"] = False
        else:
            item["done"] = True
    _write(items)
