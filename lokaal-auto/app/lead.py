"""Eén projectleider met sub-agents. De leider verdeelt het werk en rondt af."""

from __future__ import annotations

import re
from typing import Any, AsyncIterator

from app import engine, projects, shared, store

ORDER_RE = re.compile(r"^OPDRACHT\s+([^:]{1,40}):\s*(.+)$", re.M)
MAX_ROUNDS = 4


def _orders(text: str) -> list[tuple[str, str]]:
    found = [(name.strip(), task.strip()) for name, task in ORDER_RE.findall(text or "")]
    if found:
        return found[:4]
    return [
        ("Bouwen", "Werk het doel uit in de werkmap."),
        ("Controleren", "Controleer of het doel gehaald is en noem wat nog open staat."),
    ]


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
    leader = store.create_chat(project_id=project_id, title="Leider " + str(project.get("name") or "Project"))
    leader["role"] = "leider"
    store.save_chat(leader)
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
    open_work = goal
    for round_no in range(1, MAX_ROUNDS + 1):
        yield {"type": "step", "text": f"Ronde {round_no}."}
        reports = []
        for name, task in _orders(plan if round_no == 1 else open_work):
            sub = store.create_chat(project_id=project_id, title=f"{name} · {project.get('name')}")
            sub["role"] = "sub"
            sub["leader_chat_id"] = leader["id"]
            store.save_chat(sub)
            yield {"type": "step", "text": f"{name} krijgt de opdracht van de leider."}
            result = await _ask(
                sub["id"],
                "Je krijgt deze opdracht alleen van de projectleider. Doe de opdracht en meld terug wat klaar is en wat open staat.\n\n"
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
        if review.strip().upper().startswith("KLAAR") or "KLAAR" in review[:40].upper():
            projects.save_project({**projects.get_project(project_id), "status": "klaar"})
            shared.remember_turn(leader, goal, review)
            yield {"type": "done", "text": review, "chat_id": leader["id"], "status": "klaar"}
            return
        open_work = review
        plan = review
    projects.save_project({**projects.get_project(project_id), "status": "open"})
    note = "De leider heeft de rondes afgerond. Dit staat nog open:\n" + open_work
    shared.remember_turn(leader, goal, note)
    yield {"type": "done", "text": note, "chat_id": leader["id"], "status": "open"}
