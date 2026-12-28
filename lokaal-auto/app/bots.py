from __future__ import annotations

import json
import time
import uuid
from typing import Any, AsyncIterator

from app.paths import home

BOTS = home  # pad wordt per aanroep bepaald


def _path():
    from app.paths import home as home_dir

    return home_dir() / "bots.json"


def _load() -> dict[str, Any]:
    path = _path()
    if not path.is_file():
        return {"bots": [], "teams": []}
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError:
        return {"bots": [], "teams": []}
    if not isinstance(data, dict):
        return {"bots": [], "teams": []}
    data.setdefault("bots", [])
    data.setdefault("teams", [])
    return data


def _save(data: dict[str, Any]) -> None:
    _path().write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def list_all() -> dict[str, Any]:
    return _load()


def save_bot(payload: dict[str, Any]) -> dict[str, Any]:
    data = _load()
    bot = {
        "id": str(payload.get("id") or uuid.uuid4().hex[:10]),
        "name": str(payload.get("name") or "Bot")[:60],
        "instruction": str(payload.get("instruction") or "Help met deze taak.")[:2000],
    }
    data["bots"] = [b for b in data["bots"] if b.get("id") != bot["id"]]
    data["bots"].append(bot)
    _save(data)
    return bot


def save_team(payload: dict[str, Any]) -> dict[str, Any]:
    data = _load()
    members = [str(x) for x in (payload.get("members") or []) if x]
    team = {
        "id": str(payload.get("id") or uuid.uuid4().hex[:10]),
        "name": str(payload.get("name") or "Team")[:60],
        "members": members[:8],
    }
    data["teams"] = [t for t in data["teams"] if t.get("id") != team["id"]]
    data["teams"].append(team)
    _save(data)
    return team


async def run_bot(bot_id: str, task: str) -> AsyncIterator[dict[str, Any]]:
    data = _load()
    bot = next((b for b in data["bots"] if b.get("id") == bot_id), None)
    if not bot:
        raise RuntimeError("Bot niet gevonden.")
    prompt = f"{bot['instruction']}\n\nTaak:\n{task}"
    async for event in _run_prompt(bot["name"], prompt):
        yield event


async def run_team(team_id: str, task: str) -> AsyncIterator[dict[str, Any]]:
    data = _load()
    team = next((t for t in data["teams"] if t.get("id") == team_id), None)
    if not team:
        raise RuntimeError("Team niet gevonden.")
    bots = {b["id"]: b for b in data["bots"]}
    notes = []
    for member_id in team.get("members") or []:
        bot = bots.get(member_id)
        if not bot:
            continue
        yield {"type": "step", "text": f"{bot['name']} is bezig."}
        prompt = (
            f"{bot['instruction']}\n\nTeamtaak:\n{task}\n\n"
            f"Eerdere bijdragen:\n{chr(10).join(notes) or 'nog geen'}"
        )
        text = ""
        async for event in _run_prompt(bot["name"], prompt):
            if event.get("type") == "done":
                text = event.get("text") or ""
            else:
                yield event
        notes.append(f"{bot['name']}: {text}")
        yield {"type": "member", "name": bot["name"], "text": text}
    summary = "\n\n".join(notes) or "Geen bot heeft geantwoord."
    yield {"type": "done", "text": summary, "at": time.time()}


async def _run_prompt(name: str, prompt: str) -> AsyncIterator[dict[str, Any]]:
    from app import engine, store

    chat = store.create_chat()
    chat["title"] = name
    store.save_chat(chat)
    text = ""
    async for event in engine.answer_turn(chat["id"], prompt, "auto"):
        if event.get("type") == "token":
            text += event.get("text") or ""
            yield event
        elif event.get("type") == "done":
            text = (event.get("message") or {}).get("content") or text
        elif event.get("type") in {"route", "tool", "status", "error"}:
            yield event
    yield {"type": "done", "text": text, "chat_id": chat["id"]}
