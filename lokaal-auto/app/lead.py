"""Eén projectleider met sub-agents. De leider verdeelt het werk en rondt af."""

from __future__ import annotations

import re
import uuid
from typing import Any, AsyncIterator

from app import engine, projects, shared, store

ORDER_RE = re.compile(r"^OPDRACHT\s+([^:]{1,40}):\s*(.+)$", re.M)
MAX_ROUNDS = 6
_STOP: set[str] = set()


def request_stop(project_id: str) -> None:
    _STOP.add(project_id)


def clear_stop(project_id: str) -> None:
    _STOP.discard(project_id)


def stopped(project_id: str) -> bool:
    return project_id in _STOP


def _orders(text: str, *, fallback: bool = True) -> list[tuple[str, str]]:
    found = [(name.strip(), task.strip()) for name, task in ORDER_RE.findall(text or "")]
    if found:
        return found[:4]
    if not fallback:
        return []
    return [
        ("Bouwen", "Werk het doel uit in de werkmap."),
        ("Controleren", "Controleer of het doel gehaald is en noem wat nog open staat."),
    ]


def _delivery_block() -> str:
    from app import bouw, settings as settings_mod

    workspace = (settings_mod.load().get("workspace") or "").strip()
    if not bouw.gate_needed(workspace):
        return ""
    report = bouw.checklist(workspace)
    if report.get("ok"):
        return ""
    lines = [f"{item['name']}: {item['detail']}" for item in report.get("items") or [] if not item.get("ok")]
    return "\n".join(lines)


def _done(text: str) -> bool:
    for line in (text or "").splitlines():
        clean = line.strip()
        if clean:
            return clean.upper().startswith("KLAAR")
    return False


def _note(chat_id: str, content: str) -> None:
    chat = store.get_chat(chat_id)
    if not chat:
        return
    chat.setdefault("messages", []).append(
        {"id": uuid.uuid4().hex[:10], "role": "assistant", "content": content}
    )
    store.save_chat(chat)


def _sub(project_id: str, leader_id: str, project_name: str, name: str, team: dict[str, str]) -> str:
    if name in team and store.get_chat(team[name]):
        return team[name]
    sub = store.create_chat(project_id=project_id, title=f"{name} · {project_name}")
    sub["role"] = "sub"
    sub["leader_chat_id"] = leader_id
    store.save_chat(sub)
    team[name] = sub["id"]
    return sub["id"]


async def _ask(chat_id: str, text: str, *, allow_changes: bool) -> str:
    answer = ""
    async for event in engine.answer_turn(
        chat_id,
        text,
        "auto",
        None,
        "agent" if allow_changes else "plan",
        allow_changes,
    ):
        if event.get("type") == "done":
            answer = str((event.get("message") or {}).get("content") or "")
    return answer


async def run_project(project_id: str, goal: str, *, allow_changes: bool = False) -> AsyncIterator[dict[str, Any]]:
    project = projects.get_project(project_id)
    if not project:
        raise RuntimeError("Project niet gevonden.")
    goal = (goal or "").strip()
    if not goal:
        raise RuntimeError("Zet eerst het doel van het project.")
    project_name = str(project.get("name") or "Project")
    leader = store.create_chat(project_id=project_id, title="Leider " + project_name)
    leader["role"] = "leider"
    store.save_chat(leader)
    clear_stop(project_id)
    project = projects.save_project({**project, "leader_chat_id": leader["id"], "goal": goal, "status": "bezig"})
    yield {"type": "step", "text": "De leider start het project."}
    brief = (
        "Je bent de leider van dit project. Maak een kort plan en geef elke sub-agent een opdracht. "
        "Zet elke opdracht op een eigen regel, precies zo:\n"
        "OPDRACHT naam: wat die agent moet doen\n"
        "Kies zelf de stappen. Vraag de gebruiker niets.\n\n"
        f"Doel:\n{goal}"
    )
    plan = await _ask(leader["id"], brief, allow_changes=False)
    yield {"type": "step", "text": "De leider heeft het werk verdeeld."}
    team: dict[str, str] = {}
    orders = _orders(plan)
    for name, task in orders:
        _note(leader["id"], f"Opdracht aan {name}: {task}")
    open_work = goal
    for round_no in range(1, MAX_ROUNDS + 1):
        if stopped(project_id):
            projects.save_project({**projects.get_project(project_id), "status": "gestopt"})
            clear_stop(project_id)
            yield {"type": "done", "text": "De leider is gestopt.", "chat_id": leader["id"], "status": "gestopt"}
            return
        yield {"type": "step", "text": f"Ronde {round_no}."}
        if round_no > 1:
            fresh = _orders(open_work, fallback=False)
            if fresh:
                orders = fresh
                for name, task in orders:
                    _note(leader["id"], f"Opdracht aan {name}: {task}")
            else:
                orders = [
                    (name, "Ga verder met wat nog open staat:\n" + open_work)
                    for name, _task in orders
                ]
        reports = []
        for name, task in orders:
            if stopped(project_id):
                projects.save_project({**projects.get_project(project_id), "status": "gestopt"})
                clear_stop(project_id)
                yield {"type": "done", "text": "De leider is gestopt.", "chat_id": leader["id"], "status": "gestopt"}
                return
            sub_id = _sub(project_id, leader["id"], project_name, name, team)
            yield {"type": "step", "text": f"{name} krijgt de opdracht van de leider."}
            result = await _ask(
                sub_id,
                "De projectleider geeft je deze opdracht. Doe de opdracht en meld terug wat klaar is en wat open staat.\n\n"
                + task
                + "\n\nDoel van het project:\n"
                + goal,
                allow_changes=allow_changes,
            )
            reports.append(f"{name}: {result}")
            yield {"type": "step", "text": f"{name} heeft terug gemeld."}
        review = await _ask(
            leader["id"],
            "Dit zijn de meldingen van de sub-agents:\n\n"
            + "\n\n".join(reports)
            + "\n\nAls het doel gehaald is, begin het antwoord met KLAAR en zeg wat er ligt. "
            "Zo niet, geef nieuwe regels OPDRACHT naam: taak voor wat nog moet. Kies zelf. Vraag de gebruiker niets.",
            allow_changes=False,
        )
        if _done(review):
            blocked = _delivery_block()
            if blocked:
                review = "De oplevercheck is nog niet groen.\n" + blocked
                open_work = review
                yield {"type": "step", "text": "De oplevercheck houdt het project open."}
                continue
            projects.save_project({**projects.get_project(project_id), "status": "klaar"})
            shared.remember_turn({**leader, "role": ""}, goal, review)
            yield {"type": "done", "text": review, "chat_id": leader["id"], "status": "klaar"}
            return
        open_work = review
    yield {"type": "step", "text": "De leider rondt het resterende werk zelf af."}
    closing = await _ask(
        leader["id"],
        "De sub-agents hebben hun rondes gedaan. Rond het project nu zelf af. Kies wat nog moet. "
        "Als het doel gehaald is, begin het antwoord met KLAAR en zeg wat er ligt. "
        "Zo niet, zeg wat er nog ontbreekt. Vraag de gebruiker niets.\n\n"
        f"Doel:\n{goal}\n\nLaatste stand:\n{open_work}",
        allow_changes=allow_changes,
    )
    blocked = _delivery_block() if _done(closing) else ""
    if blocked:
        closing = "De oplevercheck is nog niet groen.\n" + blocked
    elif _done(closing):
        projects.save_project({**projects.get_project(project_id), "status": "klaar"})
        shared.remember_turn({**leader, "role": ""}, goal, closing)
        yield {"type": "done", "text": closing, "chat_id": leader["id"], "status": "klaar"}
        return
    projects.save_project({**projects.get_project(project_id), "status": "open"})
    note = "De leider heeft het project nog niet kunnen afronden. Dit staat nog open:\n" + closing
    shared.remember_turn({**leader, "role": ""}, goal, note)
    yield {"type": "done", "text": note, "chat_id": leader["id"], "status": "open"}
