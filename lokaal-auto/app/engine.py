from __future__ import annotations

import uuid
from typing import Any, AsyncIterator

from app import providers, router, runtime, settings as settings_mod, store, tools


SYSTEM = (
    "Je bent een zorgvuldige assistent. Antwoord in het Nederlands, tenzij de gebruiker een andere taal gebruikt. "
    "Wees concreet en correct."
)


def _history(chat: dict[str, Any], workspace: str, chat_hint: str = "") -> list[dict[str, str]]:
    system = SYSTEM
    memory = tools.memory_text()
    if memory:
        system += "\n\nOnthouden:\n" + memory
    system += "\n\n" + tools.TOOL_HELP
    if workspace:
        system += "\n\nWerkmap: " + workspace
    skill_text = ""
    try:
        from app.skills import prompt_block

        skill_text = prompt_block(chat_hint)
    except Exception:
        skill_text = ""
    if skill_text:
        system += "\n\n" + skill_text
    messages = [{"role": "system", "content": system}]
    for msg in chat.get("messages") or []:
        if msg.get("role") in {"user", "assistant"} and msg.get("content"):
            messages.append({"role": msg["role"], "content": msg["content"]})
    return messages


def _previous_user(chat: dict[str, Any]) -> str | None:
    users = [m.get("content") or "" for m in chat.get("messages") or [] if m.get("role") == "user"]
    if len(users) >= 2:
        return users[-2]
    return None


async def _collect(choice: dict[str, Any], messages: list[dict[str, str]]) -> str:
    parts: list[str] = []
    async for piece in providers.stream_model(choice, messages):
        parts.append(piece)
    return "".join(parts).strip()


async def answer_turn(
    chat_id: str,
    text: str,
    pinned: str | None = None,
    attachments: list[dict[str, str]] | None = None,
) -> AsyncIterator[dict[str, Any]]:
    chat = store.get_chat(chat_id)
    if not chat:
        raise RuntimeError("Chat niet gevonden.")
    text = (text or "").strip()
    if not text:
        raise RuntimeError("Typ eerst een vraag.")
    notes = []
    for item in attachments or []:
        name = str(item.get("name") or "bestand")[:120]
        body = str(item.get("text") or "")[:20000]
        notes.append(f"Bijlage {name}:\n{body}" if body else f"Bijlage {name}: geen leesbare tekst.")
    if notes:
        text = text + "\n\n" + "\n\n".join(notes)
    chat.setdefault("messages", []).append({"id": uuid.uuid4().hex[:10], "role": "user", "content": text})
    if chat.get("title") in {None, "", "Nieuwe chat"}:
        chat["title"] = text[:48]
    store.save_chat(chat)

    from app.intent import classify

    intent = classify(text, _previous_user(chat))
    if runtime.lms_bin():
        yield {"type": "status", "text": "Lokaal model klaarzetten."}
        await runtime.ensure_for_intent(intent.kind)

    models = await providers.catalog(force=True)
    decision = router.plan(text, models, _previous_user(chat), pinned)
    yield {"type": "route", "route": _public_route(decision)}

    workspace = (settings_mod.load().get("workspace") or "").strip()
    history = _history(chat, workspace, text)
    from app.privacy import prepare, restore

    history, privacy = prepare(history)
    scrambler = privacy.get("scrambler")
    if privacy["redacted"]:
        yield {"type": "privacy", "text": "Privacyfilter versleutelde: " + ", ".join(privacy["redacted"]) + ". In het antwoord komt het terug."}
    errors: list[str] = []
    draft = ""
    used = decision["model"]
    chain = [decision["model"], *decision.get("fallbacks", [])]
    for choice in chain:
        try:
            draft = ""
            async for piece in providers.stream_model(choice, history):
                draft += piece
                yield {"type": "replace", "text": restore(draft, scrambler)}
            draft = restore(draft.strip(), scrambler)
            if not draft:
                raise RuntimeError("Leeg antwoord")
            used = choice
            break
        except Exception as exc:
            errors.append(f"{choice.get('label')}: {exc}")
            draft = ""
            yield {"type": "retry", "text": f"{choice.get('label')} lukte niet, volgende model."}
    if not draft:
        raise RuntimeError("Geen model gaf antwoord. " + " | ".join(errors[-3:]))

    if workspace or "TOOL " in draft:
        from app.paths import home as app_home

        root = tools.workspace_root(workspace) if workspace else app_home()
        for _round in range(5):
            calls = tools.parse_tools(draft)
            if not calls:
                break
            results = []
            for name, payload in calls[:4]:
                if not workspace and name not in {"web_search", "remember"}:
                    results.append(f"{name}: Kies eerst een werkmap.")
                    continue
                yield {"type": "tool", "text": f"{name}"}
                try:
                    output = tools.run_tool(root, name, payload)
                except Exception as exc:
                    output = str(exc)
                results.append(f"{name}: {output}")
            history.append({"role": "assistant", "content": scrambler.scramble(draft) if scrambler else draft})
            tool_text = "Tooluitslag:\n" + "\n\n".join(results)
            history.append({"role": "user", "content": scrambler.scramble(tool_text) if scrambler else tool_text})
            draft = restore(await _collect(used, history), scrambler)
            yield {"type": "replace", "text": draft}

    review_note = ""
    cfg = settings_mod.load()
    if cfg.get("quality_review") and decision.get("intent") in {"code", "research", "design"}:
        reviewer = next((m for m in chain if m.get("id") != used.get("id") and not m.get("local")), None)
        if reviewer:
            yield {"type": "review", "text": f"Nakijken met {reviewer.get('label')}."}
            prompt = (
                "Hier is een vraag en een conceptantwoord. "
                "Als het concept klopt, geef het concept ongewijzigd terug. "
                "Als er een concrete fout of een duidelijk beter antwoord is, geef alleen het verbeterde antwoord.\n\n"
                f"Vraag:\n{text}\n\nConcept:\n{draft}"
            )
            if scrambler:
                prompt = scrambler.scramble(prompt)
            try:
                reviewed = restore(await _collect(reviewer, [{"role": "system", "content": SYSTEM}, {"role": "user", "content": prompt}]), scrambler)
                if reviewed and reviewed != draft:
                    draft = reviewed
                    review_note = f"Nagekeken door {reviewer.get('label')}."
                    yield {"type": "replace", "text": draft}
                else:
                    review_note = f"Nagekeken door {reviewer.get('label')}, concept bleef staan."
            except Exception:
                review_note = "Nakijken lukte niet, eerste antwoord bleef staan."

    route = _public_route(decision)
    route["model_id"] = used.get("id")
    route["model_label"] = used.get("label")
    route["provider"] = used.get("provider")
    if used.get("id") != decision["model"].get("id"):
        route["reason"] = f"Eerste keuze lukte niet. Daarna: {used.get('label')}."
    if review_note:
        route["review"] = review_note
    message = {
        "id": uuid.uuid4().hex[:10],
        "role": "assistant",
        "content": draft,
        "route": route,
    }
    chat["messages"].append(message)
    store.save_chat(chat)
    yield {"type": "done", "message": message, "chat": {"id": chat["id"], "title": chat["title"]}}


def _public_route(decision: dict[str, Any]) -> dict[str, Any]:
    model = decision["model"]
    return {
        "mode": decision["mode"],
        "intent": decision["intent"],
        "reason": decision["reason"],
        "model_id": model.get("id"),
        "model_label": model.get("label"),
        "provider": model.get("provider"),
    }
