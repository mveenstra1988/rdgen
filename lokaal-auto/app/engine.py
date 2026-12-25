from __future__ import annotations

import uuid
from pathlib import Path
from typing import Any, AsyncIterator

from app import providers, router, runtime, settings as settings_mod, store, tools


SYSTEM = (
    "Je bent een zorgvuldige assistent. Antwoord in het Nederlands, tenzij de gebruiker een andere taal gebruikt. "
    "Wees concreet en correct."
)


STYLES = {
    "kort": "Antwoord kort. Geen lange inleiding.",
    "uitleg": "Leg het uit in gewone stappen, zodat iemand zonder voorkennis het kan volgen.",
    "formeel": "Schrijf formeel en zakelijk.",
}


def _history(chat: dict[str, Any], workspace: str, chat_hint: str = "") -> list[dict[str, str]]:
    system = SYSTEM
    instructions = (settings_mod.load().get("instructions") or "").strip()
    if instructions:
        system += "\n\nVaste instructies:\n" + instructions
    style = STYLES.get(str(chat.get("style") or ""))
    if style:
        system += "\n\nStijl:\n" + style
    custom = (settings_mod.load().get("custom_style") or "").strip()
    if custom and chat.get("style") == "eigen":
        system += "\n\nEigen stijl:\n" + custom
    if chat.get("thinking"):
        system += "\n\nDenk de vraag eerst goed door. Zet alleen het eindantwoord in je bericht."
    if chat.get("study"):
        system += (
            "\n\nStudiemodus: geef niet meteen het volledige antwoord op een opdracht. "
            "Stel een korte vraag of geef een hint, en leg de stap uit."
        )
    goal = str(chat.get("goal") or "").strip()
    if goal:
        system += "\n\nDoel van dit gesprek:\n" + goal
    rules = str(chat.get("rules") or "").strip()
    if rules:
        system += "\n\nAfspraken van dit gesprek. Die blijven gelden:\n" + rules
    system += (
        "\n\nHoud je aan de vraag. Herschrijf geen werkende code die niet gevraagd is. "
        "Maak geen extra bestanden. Commit en push doe je alleen als de gebruiker dat vraagt."
    )
    tone = str(chat.get("tone") or "")
    if tone == "direct":
        system += "\n\nToon: antwoord direct, zonder omhaal."
    elif tone == "luchtig":
        system += "\n\nToon: antwoord luchtig en vriendelijk, zonder flauw te doen."
    from app.companions import prompt_block as companion_prompt

    companion_text = companion_prompt(str(chat.get("companion") or ""))
    if companion_text:
        system += "\n\n" + companion_text
    from app.commands import workspace_notes
    from app.projects import get_project, prompt_block as project_prompt

    project_id = str(chat.get("project_id") or "")
    project = get_project(project_id)
    project_text = project_prompt(project_id)
    if project_text:
        system += "\n\n" + project_text
    notes = workspace_notes()
    if notes:
        system += "\n\n" + notes
    cfg = settings_mod.load()
    project_only = bool(project and project.get("memory_mode") == "project")
    hide_memory = bool(chat.get("customer") or project_only or cfg.get("memory_on") is False)
    if chat.get("incognito") and not chat.get("personalized", True):
        hide_memory = True
    memory = "" if hide_memory else tools.memory_text()
    if memory:
        system += "\n\nOnthouden:\n" + memory
    from app.shared import session_block

    shared_text = session_block(chat)
    if shared_text:
        system += "\n\n" + shared_text
    from app.adapt import prompt_block as adapt_block

    adapted = adapt_block()
    if adapted:
        system += "\n\n" + adapted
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
    work_mode: str | None = None,
    allow_changes: bool = False,
    customer: bool = False,
    task: str | None = None,
    research: bool = False,
    thinking: bool = False,
    style: str | None = None,
    study: bool = False,
    replay: bool = False,
    deepsearch: bool = False,
    together: bool = False,
    live_search: bool = False,
    tone: str | None = None,
    companion: str | None = None,
    scope_files: bool = True,
) -> AsyncIterator[dict[str, Any]]:
    chat = store.get_chat(chat_id)
    if not chat:
        raise RuntimeError("Chat niet gevonden.")
    text = (text or "").strip()
    if not text:
        raise RuntimeError("Typ eerst een vraag.")
    user_asked = text
    steps: list[str] = []

    def step(text_step: str) -> dict[str, Any]:
        steps.append(text_step)
        return {"type": "step", "text": text_step}

    yield step("Vraag ontvangen.")
    if style in {"gewoon", "kort", "uitleg", "formeel", "eigen"}:
        chat["style"] = style
    if thinking:
        chat["thinking"] = True
    if study:
        chat["study"] = True
    if tone in {"gewoon", "direct", "luchtig"}:
        chat["tone"] = tone
    if companion is not None:
        chat["companion"] = companion if companion in {"", "rustig", "direct", "vrolijk"} else ""
    if chat.get("approve_once"):
        allow_changes = True
        chat["approve_once"] = False
    store.save_chat(chat)
    if chat.get("model") and chat.get("model") != "auto" and (not pinned or pinned == "auto"):
        pinned = str(chat.get("model"))
    permission = str(chat.get("permission") or "vragen")
    if permission == "plan":
        work_mode = "plan"
    elif permission == "wijzigingen" and allow_changes:
        work_mode = "agent"

    from app.commands import parse, run

    parsed = parse(text)
    side = False
    if parsed:
        name, arg = parsed
        yield step("Commando /" + name + ".")
        outcome = run(chat, name, arg, customer=customer)
        if outcome.get("continue"):
            text = str(outcome["continue"])
            if outcome.get("work_mode"):
                work_mode = str(outcome["work_mode"])
            research = research or bool(outcome.get("research"))
            side = bool(outcome.get("side"))
            chat = store.get_chat(chat_id) or chat
        else:
            reply = str(outcome.get("reply") or "")
            target_id = str(outcome.get("open_chat") or chat_id)
            target = store.get_chat(target_id) or chat
            if not outcome.get("open_chat"):
                target.setdefault("messages", []).append({"id": uuid.uuid4().hex[:10], "role": "user", "content": text})
            message = {
                "id": uuid.uuid4().hex[:10],
                "role": "assistant",
                "content": reply,
                "route": {"reason": "Commando", "model_label": "", "steps": steps},
                "steps": steps,
            }
            target.setdefault("messages", []).append(message)
            store.save_chat(target)
            yield {"type": "replace", "text": reply}
            yield {
                "type": "done",
                "message": message,
                "chat": {"id": target["id"], "title": target.get("title") or "Nieuwe chat"},
                "reload": bool(outcome.get("reload") or outcome.get("open_chat")),
            }
            return

    chat["customer"] = bool(customer)
    if customer:
        yield step("Klantwerk. Dit blijft gescheiden van intern geheugen.")
    task_prompt = {
        "ticket": "Maak drie delen: interne diagnose, klantantwoord in korte gewone taal, en de volgende controle.",
        "storing": "Maak een storingskaart. Vraag alleen ontbrekende feiten: sinds wanneer, één gebruiker of iedereen, welke dienst. Geef daarna een korte checklist.",
        "offerte": "Maak een oplevering en offerte: wat is gedaan, wat blijft open, en welke kosten nog ingevuld moeten worden.",
        "overdracht": "Maak een collega-overdracht: wat is geprobeerd, wat is nog open, en wat de volgende persoon niet opnieuw moet doen.",
    }.get((task or "").strip())
    if task_prompt:
        text = task_prompt + "\n\n" + text
        yield step("Taak: " + task + ".")
    notes = []
    for item in attachments or []:
        name = str(item.get("name") or "bestand")[:120]
        body = str(item.get("text") or "")[:20000]
        path = str(item.get("path") or "")
        note = f"Bijlage {name}:\n{body}" if body else f"Bijlage {name}: geen leesbare tekst."
        if path:
            note += f"\nPad: {path}"
        notes.append(note)
    if notes:
        text = text + "\n\n" + "\n\n".join(notes)
        yield step(f"{len(notes)} bijlage gelezen.")
    if live_search and not research and not deepsearch:
        yield step("Zoeken op internet.")
        text = text + "\n\nZoekresultaten:\n" + tools.web_search(text)
    if research or deepsearch:
        from app.commands import gather_research

        yield step("DeepSearch zoekt bronnen op internet en op X." if deepsearch else "Onderzoek zoekt bronnen.")
        sources = gather_research(text)
        text = text + "\n\nMaak een verslag met bronnen. Gebruik deze zoekresultaten:\n" + sources
        yield step("Bronnen zijn binnen.")
    if side or replay:
        if replay:
            yield step("Antwoord wordt opnieuw gemaakt.")
        else:
            yield step("Zijvraag. Die komt niet in het gesprek.")
    else:
        chat.setdefault("messages", []).append({"id": uuid.uuid4().hex[:10], "role": "user", "content": text})
    if not side and chat.get("title") in {None, "", "Nieuwe chat"}:
        chat["title"] = text[:48]
    store.save_chat(chat)
    if not side:
        messages = [msg for msg in chat.get("messages") or [] if msg.get("role") in {"user", "assistant"}]
        chars = sum(len(str(msg.get("content") or "")) for msg in messages)
        if len(messages) > 12 or chars > 12000:
            from app.commands import _compact

            _compact(chat, "automatisch")
            chat = store.get_chat(chat_id) or chat
            yield step("Het gesprek was lang. Oudere beurten zijn samengevat. De afspraken blijven staan.")
    from app import adapt

    if not side and adapt.wants(user_asked):
        adapt.apply_from_chat(chat, user_asked, customer=customer, allow_changes=allow_changes)

    from app.intent import classify

    intent = classify(text, _previous_user(chat))
    yield step(f"Soort vraag: {intent.reason}.")
    if runtime.lms_bin():
        yield step("Lokaal model klaarzetten.")
        await runtime.ensure_for_intent(intent.kind)

    models = await providers.catalog(force=True)
    try:
        decision = router.plan(text, models, _previous_user(chat), pinned)
    except RuntimeError as exc:
        yield step(str(exc))
        message = {
            "id": uuid.uuid4().hex[:10],
            "role": "assistant",
            "content": str(exc),
            "route": {"reason": str(exc), "model_label": "", "steps": steps},
            "steps": steps,
        }
        if not side:
            note = adapt.apply_from_chat(chat, user_asked, customer=customer, allow_changes=allow_changes)
            if note:
                message["content"] = message["content"].rstrip() + "\n\n" + note
            chat["messages"].append(message)
            store.save_chat(chat)
        yield {"type": "done", "message": message, "chat": {"id": chat["id"], "title": chat["title"]}}
        return
    yield {"type": "route", "route": _public_route(decision)}
    yield step(f"Auto koos {decision['model'].get('label')}.")

    workspace = (settings_mod.load().get("workspace") or "").strip()
    history = _history(chat, workspace, text)
    from app import adapt

    self_turn = adapt.wants_code(user_asked) and chat.get("role") not in {"leider", "sub"} and not customer and not chat.get("incognito")
    if adapt.wants(user_asked) and chat.get("role") not in {"leider", "sub"}:
        yield step("Aanpassing herkend.")
    if self_turn:
        history[0]["content"] += "\n\n" + adapt.self_help(allow_changes)
    if side:
        history.append({"role": "user", "content": text})
    from app.privacy import prepare, restore

    history, privacy = prepare(history)
    scrambler = privacy.get("scrambler")
    if privacy["redacted"]:
        yield step("Privacyfilter versleutelde: " + ", ".join(privacy["redacted"]) + ".")
    else:
        yield step("Privacyfilter vond geen klantgegevens.")
    errors: list[str] = []
    draft = ""
    used = decision["model"]
    chain = [decision["model"], *decision.get("fallbacks", [])]
    mode = (work_mode or "agent").strip().lower()
    if mode not in {"chat", "plan", "agent"}:
        mode = "agent"
    if mode == "agent" and not allow_changes:
        mode = "plan"
        yield step("Wijzigingen wachten op jouw ja. Eerst alleen kijken.")
    yield step(f"Modus: {mode}.")
    for choice in chain:
        choice = {**choice, "work_mode": mode}
        try:
            draft = ""
            yield step(f"{choice.get('label')} is bezig.")
            saw_text = False
            async for piece in providers.stream_model(choice, history):
                draft += piece
                if not saw_text:
                    saw_text = True
                    yield step("Antwoord komt binnen.")
                yield {"type": "replace", "text": restore(draft, scrambler)}
            draft = restore(draft.strip(), scrambler)
            if not draft:
                raise RuntimeError("Leeg antwoord")
            used = choice
            break
        except Exception as exc:
            errors.append(f"{choice.get('label')}: {exc}")
            draft = ""
            yield step(f"{choice.get('label')} lukte niet. Volgende model.")
    if not draft:
        draft = "Geen model gaf antwoord. " + " | ".join(errors[-3:])
        chat["resume"] = user_asked
        store.save_chat(chat)
        yield step(draft)
        yield step("De vraag is bewaard. Druk op Hervat om verder te gaan.")
    elif together:
        notes = [f"{used.get('label')}:\n{draft}"]
        for choice in chain:
            if choice.get("id") == used.get("id") or len(notes) >= 3:
                continue
            yield step(f"{choice.get('label')} kijkt mee.")
            try:
                other = restore(await _collect({**choice, "work_mode": mode}, history), scrambler)
            except Exception:
                other = ""
            if other:
                notes.append(f"{choice.get('label')}:\n{other}")
        if len(notes) > 1:
            yield step("De antwoorden worden samengevoegd.")
            prompt = "Voeg deze antwoorden samen tot één antwoord. Noem het als ze elkaar tegenspreken.\n\n" + "\n\n".join(notes)
            if scrambler:
                prompt = scrambler.scramble(prompt)
            try:
                combined = restore(await _collect(used, [{"role": "system", "content": SYSTEM}, {"role": "user", "content": prompt}]), scrambler)
                if combined:
                    draft = combined
            except Exception:
                yield step("Samenvoegen lukte niet. Het eerste antwoord bleef staan.")

    if workspace or self_turn or "TOOL " in draft:
        from app.paths import home as app_home

        root = tools.workspace_root(workspace) if workspace else app_home()
        if allow_changes and workspace:
            from app.bouw import snapshot

            snapshot(workspace)
            yield step("Eerdere stand bewaard. Daarna kun je wijzigingen houden of terugzetten.")
        for _round in range(5):
            calls = tools.parse_tools(draft)
            if not calls:
                break
            results = []
            for name, payload in calls[:4]:
                if name == "remember" and (customer or chat.get("incognito") or chat.get("customer")):
                    results.append("remember: Klantwerk en een gesprek zonder geschiedenis gaan niet naar het algemene geheugen.")
                    continue
                self_path = str(payload.get("path") or "")
                if self_turn and (self_path.startswith("zelf/") or name == "search"):
                    if name in {"write_file", "run"} and not allow_changes:
                        results.append(f"{name}: Wijzigingen aan de app wachten op jouw ja.")
                        continue
                    if name == "run":
                        results.append("run: Pas de app aan met write_file, niet met een commando.")
                        continue
                    yield step(f"Stap: {name}.")
                    try:
                        output = adapt.run_self_tool(name, payload)
                    except Exception as exc:
                        output = str(exc)
                    results.append(f"{name}: {output}")
                    continue
                if not workspace and name not in {"web_search", "remember"}:
                    results.append(f"{name}: Kies eerst een werkmap.")
                    continue
                blocked = _scope_block(name, payload, user_asked, root, scope_files)
                if blocked:
                    results.append(blocked)
                    yield step(blocked)
                    continue
                before = ""
                target = root / str(payload.get("path") or "")
                if name == "write_file" and target.is_file():
                    before = target.read_text(encoding="utf-8", errors="replace")
                yield step(f"Stap: {name}.")
                try:
                    output = tools.run_tool(root, name, payload)
                except Exception as exc:
                    output = str(exc)
                results.append(f"{name}: {output}")
                if name == "write_file" and str(output).startswith("Geschreven:"):
                    after = str(payload.get("content") or "")
                    yield {
                        "type": "change",
                        "path": str(payload.get("path") or ""),
                        "text": _short_diff(before, after),
                    }
                    yield step("Gewijzigd: " + str(payload.get("path") or ""))
            history.append({"role": "assistant", "content": scrambler.scramble(draft) if scrambler else draft})
            tool_text = "Tooluitslag:\n" + "\n\n".join(results)
            history.append({"role": "user", "content": scrambler.scramble(tool_text) if scrambler else tool_text})
            yield step("Tooluitslag gaat terug naar het model.")
            draft = restore(await _collect(used, history), scrambler)
            yield {"type": "replace", "text": draft}

    review_note = ""
    cfg = settings_mod.load()
    if cfg.get("quality_review") and decision.get("intent") in {"code", "research", "design"}:
        reviewer = next((m for m in chain if m.get("id") != used.get("id") and not m.get("local")), None)
        if reviewer is None:
            reviewer = used
        if reviewer:
            yield step(f"Nakijken met {reviewer.get('label')}.")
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
                if reviewed and "Als het concept klopt" in reviewed:
                    reviewed = ""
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
    if privacy.get("redacted"):
        yield step("Versleutelde gegevens zijn in het antwoord teruggezet.")
    if not side:
        note = adapt.apply_from_chat(chat, user_asked, customer=customer, allow_changes=allow_changes)
        if note:
            draft = draft.rstrip() + "\n\n" + note
            yield step("De tool is aangepast." if note.startswith("Ik pas me") else note)
            yield {"type": "replace", "text": draft}
    yield step("Klaar.")
    if review_note:
        route["review"] = review_note
    route["steps"] = steps
    message = {
        "id": uuid.uuid4().hex[:10],
        "role": "assistant",
        "content": draft,
        "route": route,
        "steps": steps,
    }
    if not side:
        if not draft.startswith("Geen model gaf antwoord"):
            chat["resume"] = ""
        chat["messages"].append(message)
        store.save_chat(chat)
        from app.shared import remember_turn

        if chat.get("role") not in {"leider", "sub"}:
            remember_turn(chat, text, draft)
        companion_id = str(chat.get("companion") or "")
        if companion_id and not customer and not chat.get("incognito"):
            from app.companions import remember as companion_remember

            companion_remember(companion_id, text[:180])
    from app.audit import write as audit_write

    audit_write(
        {
            "chat_id": chat_id,
            "model": used.get("label"),
            "scrambled": privacy.get("redacted") or [],
            "changes_allowed": allow_changes,
            "customer": customer,
        }
    )
    done = {"type": "done", "message": message, "chat": {"id": chat["id"], "title": chat["title"]}}
    if allow_changes and workspace:
        from app.bouw import changes, current_snapshot

        done["snapshot"] = current_snapshot()
        done["changes"] = changes(workspace).get("files") or []
    yield done


def _scope_block(name: str, payload: dict[str, Any], asked: str, root, scope_files: bool) -> str:
    if name == "run":
        command = str(payload.get("command") or "")
        low = command.lower()
        if ("git commit" in low or "git push" in low) and "commit" not in asked.lower() and "push" not in asked.lower():
            return "run: Commit of push doe ik alleen als je dat vraagt."
    if name != "write_file" or not scope_files:
        return ""
    rel = str(payload.get("path") or "").strip()
    if not rel:
        return ""
    mentioned = rel in asked or Path(rel).name in asked
    target = root / rel
    build = any(word in asked.lower() for word in ("maak", "bouw", "schrijf", "nieuw", "website", "app"))
    if target.is_file() and not mentioned and not build:
        return f"write_file: {rel} staat niet in de vraag. Zet Alleen genoemde bestanden uit als dit bestand toch moet wijzigen."
    return ""


def _short_diff(before: str, after: str) -> str:
    old = before.splitlines()
    new = after.splitlines()
    lines = []
    for index in range(max(len(old), len(new))):
        left = old[index] if index < len(old) else None
        right = new[index] if index < len(new) else None
        if left == right:
            continue
        if left is not None:
            lines.append("- " + left)
        if right is not None:
            lines.append("+ " + right)
        if len(lines) >= 40:
            break
    return "\n".join(lines) or "Bestand geschreven."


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
