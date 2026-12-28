"""Lokale metgezellen met een eigen toon en geheugen."""

from __future__ import annotations

from typing import Any

from app.paths import home

COMPANIONS = {
    "rustig": {
        "name": "Rustig",
        "prompt": "Je bent een rustige metgezel. Praat kalm, kort en duidelijk.",
    },
    "direct": {
        "name": "Direct",
        "prompt": "Je bent een directe metgezel. Zeg meteen wat er moet gebeuren.",
    },
    "vrolijk": {
        "name": "Vrolijk",
        "prompt": "Je bent een vrolijke metgezel. Blijf vriendelijk en luchtig, zonder flauw te doen.",
    },
}


def list_companions() -> list[dict[str, str]]:
    return [{"id": key, "name": item["name"]} for key, item in COMPANIONS.items()]


def prompt_block(companion_id: str) -> str:
    item = COMPANIONS.get((companion_id or "").strip())
    if not item:
        return ""
    memory = memory_text(companion_id)
    text = f"Metgezel {item['name']}:\n{item['prompt']}"
    if memory:
        text += "\nWat deze metgezel van je onthoudt:\n" + memory
    return text


def memory_text(companion_id: str) -> str:
    if companion_id not in COMPANIONS:
        return ""
    path = home() / "companions" / f"{companion_id}.md"
    if not path.is_file():
        return ""
    return path.read_text(encoding="utf-8")[:2000]


def remember(companion_id: str, text: str) -> str:
    if companion_id not in COMPANIONS:
        return ""
    text = (text or "").strip()
    if not text:
        return ""
    folder = home() / "companions"
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / f"{companion_id}.md"
    previous = path.read_text(encoding="utf-8") if path.is_file() else ""
    path.write_text((previous + "- " + text[:240] + "\n")[-4000:], encoding="utf-8")
    return "Onthouden."
