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


def _history(chat: dict[str, Any], workspace: str, chat_hint: str = "", work_mode: str = "agent") -> list[dict[str, str]]:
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
    brief = str(chat.get("brief") or "").strip()
    if brief:
        system += "\n\nVastgelegd uit eerdere beurten. Gebruik deze punten:\n" + brief[-2500:]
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
    project_text = project_prompt(project_id, chat_hint)
    if project_text:
        system += (
            "\n\n"
            + project_text
            + "\n\nGebruik deze projectgegevens in het antwoord als de vraag over dit project, de site, de huisstijl of de bestanden gaat."
        )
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
    if not hide_memory:
        try:
            from app.extra_memory import prompt_block as extra_memory_block

            extra = extra_memory_block(chat_hint)
        except Exception:
            extra = ""
        if extra:
            system += "\n\n" + extra
    try:
        from app.mac_rules import prompt_block as rules_block

        system += "\n\n" + rules_block(workspace, chat_hint)
    except Exception:
        system += (
            "\n\nKlantwachtwoorden resetten of wijzigen mag niet. "
            "Deze blokkade gaat voor andere hooks en regels."
        )
    from app.shared import session_block

    shared_text = session_block(chat, chat_hint)
    if shared_text:
        system += "\n\n" + shared_text
    from app.adapt import prompt_block as adapt_block

    adapted = adapt_block()
    if adapted:
        system += "\n\n" + adapted
    if workspace and work_mode in {"agent", "plan"}:
        system += "\n\n" + tools.TOOL_HELP
        system += "\n\nWerkmap: " + workspace
    elif workspace:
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
    choice: bool = False,
    draft_only: bool = False,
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
        body = str(item.get("text") or "")[:8000]
        if len(str(item.get("text") or "")) > 8000:
            body += "\n[Bijlage ingekort. Vraag om de rest als die nodig is.]"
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
        sources = gather_research(text, deep=deepsearch)
        text = text + "\n\nMaak een verslag met bronnen. Gebruik deze zoekresultaten:\n" + sources
        yield step("Bronnen zijn binnen.")
    try:
        from app import kennis

        kennis_text = kennis.prompt_block(
            user_asked,
            project_id=str(chat.get("project_id") or ""),
            folder=(settings_mod.load().get("workspace") or ""),
        )
    except Exception:
        kennis_text = ""
    if kennis_text:
        text = text + "\n\n" + kennis_text
        yield step("Kennisbank leverde citaten met bron.")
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
            from app.commands import _compact, update_brief

            update_brief(chat)
            store.save_chat(chat)
            _compact(chat, "automatisch")
            chat = store.get_chat(chat_id) or chat
            yield step("Het gesprek was lang. Vragen, besluiten, bestanden en correcties blijven vastgelegd.")
    if not side:
        from app.commands import update_brief

        update_brief(chat)
        store.save_chat(chat)
    from app import adapt

    if not side and adapt.wants(user_asked):
        adapt.apply_from_chat(chat, user_asked, customer=customer, allow_changes=allow_changes)
    if not side and not chat.get("incognito"):
        saved_rule = _remember_rule(chat, user_asked)
        if saved_rule:
            yield step("Afspraak bewaard voor dit gesprek.")
            yield {"type": "rules", "text": chat.get("rules") or ""}

    from app.intent import classify

    intent = classify(text, _previous_user(chat))
    yield step(f"Soort vraag: {intent.reason}.")
    if runtime.lms_bin():
        yield step("Lokaal model klaarzetten.")
        await runtime.ensure_for_intent(intent.kind)

    models = await providers.catalog(force=True)
    saved_start = settings_mod.load().get("start") or {}
    if pinned and isinstance(saved_start, dict) and pinned == saved_start.get("model"):
        if not any(item.get("id") == pinned for item in models):
            pinned = "auto"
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
    prompt_mode = (work_mode or "agent").strip().lower()
    if prompt_mode not in {"chat", "plan", "agent"}:
        prompt_mode = "agent"
    if prompt_mode == "agent" and not allow_changes:
        prompt_mode = "plan"
    history = _history(chat, workspace, text, prompt_mode)
    pack = history[0]["content"]
    chat["last_pack"] = pack[:8000]
    store.save_chat(chat)
    yield {"type": "pack", "text": pack[:4000]}
    yield step("Deze vraag krijgt de vastgelegde gegevens mee.")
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
    partial = ""
    used = decision["model"]
    chain = [decision["model"], *decision.get("fallbacks", [])]
    mode = (work_mode or "agent").strip().lower()
    if mode not in {"chat", "plan", "agent"}:
        mode = "agent"
    if draft_only:
        mode = "plan"
        allow_changes = False
        yield step("Deze taak leest en maakt een concept. Versturen en wijzigen gebeurt niet.")
    elif mode == "agent" and not allow_changes:
        mode = "plan"
        yield step("Wijzigingen wachten op jouw ja. Eerst alleen kijken.")
    yield step(f"Modus: {mode}.")
    for choice in chain:
        cli = str(choice.get("provider") or "").endswith("_cli")
        choice = {**choice, "work_mode": "plan" if cli or draft_only else mode}
        attempt = list(history)
        if partial:
            attempt.append({"role": "assistant", "content": scrambler.scramble(partial) if scrambler else partial})
            attempt.append(
                {
                    "role": "user",
                    "content": "Het vorige model stopte. Maak dit antwoord af en gooi niet weg wat al klopt:\n" + partial,
                }
            )
        try:
            draft = ""
            yield step(f"{choice.get('label')} is bezig.")
            saw_text = False
            async for piece in providers.stream_model(choice, attempt):
                draft += piece
                if draft.strip():
                    partial = draft
                if not saw_text:
                    saw_text = True
                    yield step("Antwoord komt binnen.")
                yield {"type": "replace", "text": restore(draft, scrambler)}
            draft = restore(draft.strip(), scrambler)
            if not draft:
                raise RuntimeError("Leeg antwoord")
            if _looks_limited(draft):
                raise RuntimeError("limiet: " + draft[:180])
            used = choice
            break
        except Exception as exc:
            errors.append(f"{choice.get('label')}: {exc}")
            if draft.strip():
                partial = restore(draft.strip(), scrambler)
            draft = ""
            detail = str(exc).lower()
            if any(word in detail for word in ("limit", "limiet", "429", "quota", "rate")):
                yield step(f"{choice.get('label')} zit aan een limiet. De vraag en het halve antwoord gaan door naar het volgende model.")
            else:
                yield step(f"{choice.get('label')} lukte niet. Volgende model.")
    if not draft:
        kept = partial.strip()
        draft = (kept + "\n\n" if kept else "") + "Geen model gaf antwoord. " + " | ".join(errors[-3:])
        chat["resume"] = user_asked
        chat["resume_partial"] = kept
        store.save_chat(chat)
        yield step(draft)
        yield step("De vraag en het onafgemaakte antwoord zijn bewaard. Druk op Hervat om verder te gaan.")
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

    if "Geen model gaf antwoord" not in draft and (workspace or self_turn or "TOOL " in draft):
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
                from app.yes_gate import needs_yes, public_payload, strip_self_yes

                payload = strip_self_yes(payload)
                if name == "remember" and (customer or chat.get("incognito") or chat.get("customer")):
                    results.append("remember: Klantwerk en een gesprek zonder geschiedenis gaan niet naar het algemene geheugen.")
                    continue
                if self_turn and name in {"write_file", "run"} and not allow_changes:
                    results.append(f"{name}: Wijzigingen aan de app wachten op Wijzigingen toestaan.")
                    continue
                if needs_yes(name, payload):
                    if draft_only:
                        results.append(f"{name}: Deze taak leest en maakt een concept. Wijzigen en versturen gebeurt niet.")
                        yield step(name + " blijft een concept. De taak wijzigt niets.")
                        continue
                    pending_id = uuid.uuid4().hex[:10]
                    chat.setdefault("pending_tools", []).append(
                        {
                            "id": pending_id,
                            "name": name,
                            "payload": payload,
                            "self_turn": bool(self_turn),
                            "user_asked": user_asked,
                            "scope_files": bool(scope_files),
                        }
                    )
                    store.save_chat(chat)
                    shown = public_payload(payload)
                    results.append(f"{name}: Wacht op jouw ja.")
                    yield {
                        "type": "need_yes",
                        "id": pending_id,
                        "tool": name,
                        "payload": shown,
                        "text": name + " wacht op jouw ja.",
                    }
                    yield step(name + " wacht op jouw ja.")
                    continue
                self_path = str(payload.get("path") or "")
                if self_turn and (self_path.startswith("zelf/") or name == "search"):
                    if name == "run":
                        results.append("run: Pas de app aan met write_file, niet met een commando.")
                        continue
                    yield step(f"Stap: {name}.")
                    try:
                        output = adapt.run_self_tool(name, payload)
                    except Exception as exc:
                        output = str(exc)
                    results.append(f"{name}: {str(output)[:3000]}")
                    continue
                if not workspace and name not in {"web_search", "remember", "kennis_zoek", "mcp_list", "mcp_tools", "mcp_call", "ssh", "vit_lijst", "vit_status", "vit_zoek", "vit_werk"}:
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
                results.append(f"{name}: {str(output)[:3000]}")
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
            if len(history) > 16:
                history = [history[0], *history[-12:]]
            yield step("Tooluitslag gaat terug naar het model.")
            draft = restore(await _collect(used, history), scrambler)
            yield {"type": "replace", "text": draft}
        if allow_changes and workspace:
            from app.bouw import changes, current_snapshot
            from app.paths import home as snap_home

            snap_id = current_snapshot()
            folder = snap_home() / "snapshots" / snap_id
            for item in changes(workspace).get("files") or []:
                path = str(item.get("path") or "")
                target = root / path
                before_path = folder / path
                before = before_path.read_text(encoding="utf-8", errors="replace") if before_path.is_file() else ""
                after = target.read_text(encoding="utf-8", errors="replace") if target.is_file() else ""
                yield {"type": "change", "path": path, "text": item.get("kind", "") + "\n" + _short_diff(before, after)}
                yield step("Gewijzigd: " + path)

    asked_low = user_asked.lower()
    wants_diagram = any(
        phrase in asked_low
        for phrase in ("maak een diagram", "diagram van", "teken een diagram", "stroomschema", "flowchart")
    )
    wants_image = any(
        phrase in asked_low
        for phrase in ("maak een beeld", "maak een afbeelding", "teken een afbeelding", "afbeelding van")
    )
    picture = None
    if wants_diagram:
        from app.beeld import make_diagram

        picture = make_diagram(user_asked)
        yield {"type": "image", "url": picture["url"], "text": "Diagram gemaakt in deze chat."}
        yield step("Diagram gemaakt in deze chat.")
    elif wants_image:
        from app.beeld import make_image

        picture = await make_image(user_asked)
        yield {"type": "image", "url": picture["url"], "text": picture.get("detail") or "Beeld gemaakt in deze chat."}
        yield step("Beeld gemaakt in deze chat.")
    if picture:
        draft = draft.rstrip() + "\n\n" + str(picture.get("url") or "")
        yield {"type": "replace", "text": draft}

    review_note = ""
    cfg = settings_mod.load()
    if cfg.get("quality_review") and decision.get("intent") in {"code", "research", "design"}:
        reviewer = next((m for m in chain if m.get("id") != used.get("id") and not m.get("local")), None)
        if reviewer and reviewer.get("id") != used.get("id"):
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
    if picture and picture.get("url") and str(picture.get("url")) not in draft:
        draft = draft.rstrip() + "\n\n" + str(picture.get("url"))
        yield {"type": "replace", "text": draft}

    choice_pack = None
    if choice and draft and "Geen model gaf antwoord" not in draft:
        second = next((item for item in chain if item.get("id") != used.get("id")), None)
        if second is None:
            yield step("Er is geen tweede model voor een keuze.")
        else:
            yield step(f"{second.get('label')} geeft een tweede antwoord.")
            try:
                other = restore(await _collect({**second, "work_mode": mode}, history), scrambler)
            except Exception:
                other = ""
            if other:
                from app.werk import disagreements

                choice_pack = {
                    "eerste": {"label": used.get("label"), "text": draft},
                    "tweede": {"label": second.get("label"), "text": other},
                    "verschil": disagreements(draft, other),
                }
                yield {"type": "choice", "choice": choice_pack}
                yield step("Kies welk antwoord blijft. De app toont alleen waar ze verschillen.")

    split = None
    if customer and draft:
        from app.werk import split_customer

        split = split_customer(draft)
        yield {"type": "split", "customer": split["customer"], "internal": split["internal"]}
        yield step("Klanttekst en interne tekst staan apart.")

    delivery_report = None
    if allow_changes and workspace:
        from pathlib import Path as _Path

        if (_Path(workspace) / "index.html").is_file():
            from app.projects import get_project
            from app.werk import delivery

            try:
                delivery_report = delivery(workspace, get_project(str(chat.get("project_id") or "")), shots=False)
                bad = [item["name"] for item in delivery_report.get("items") or [] if not item.get("ok")]
                yield step("Oplevering nagelopen: " + ("alles goed." if not bad else "open: " + ", ".join(bad)))
                yield {"type": "delivery", "report": delivery_report}
            except Exception as exc:
                yield step("Oplevering nalopen lukte niet: " + str(exc))

    route = _public_route(decision)
    route["model_id"] = used.get("id")
    route["model_label"] = used.get("label")
    route["provider"] = used.get("provider")
    if used.get("id") != decision["model"].get("id"):
        route["reason"] = f"Eerste keuze lukte niet. Daarna: {used.get('label')}."
    filled, fill_note = _fill_project_gaps(chat, user_asked, draft)
    if fill_note:
        draft = filled
        yield step(fill_note)
        yield {"type": "replace", "text": draft}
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
    if choice_pack:
        message["choices"] = choice_pack
    if split:
        message["customer_text"] = split["customer"]
        message["internal_text"] = split["internal"]
    if delivery_report:
        message["delivery"] = delivery_report
    if not side:
        if "Geen model gaf antwoord" not in draft:
            chat["resume"] = ""
            chat["resume_partial"] = ""
        from app.commands import update_brief

        chat["messages"].append(message)
        update_brief(chat)
        store.save_chat(chat)
        if chat.get("project_id") and not chat.get("incognito"):
            from app.werk import remember_turn

            remember_turn(str(chat.get("project_id") or ""), user_asked, draft, customer=customer)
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


def _remember_rule(chat: dict[str, Any], asked: str) -> str:
    low = (asked or "").lower()
    markers = (
        "voortaan",
        "vanaf nu",
        "onthoud",
        "afspraak",
        "houd je aan",
        "noem altijd",
        "gebruik altijd",
        "schrijf altijd",
        "doe nooit",
        "nooit meer",
    )
    if not any(marker in low for marker in markers):
        return ""
    line = " ".join(asked.split())[:300]
    current = str(chat.get("rules") or "").strip()
    if line in current:
        return ""
    chat["rules"] = (current + "\n" + line).strip()[:2000]
    store.save_chat(chat)
    return line


def _looks_limited(text: str) -> bool:
    low = (text or "").lower()
    if len(text or "") > 400:
        return False
    return any(
        phrase in low
        for phrase in (
            "rate limit",
            "usage limit",
            "limiet bereikt",
            "quota",
            "too many requests",
            "hit your limit",
            "try again later",
        )
    )


def _fill_project_gaps(chat: dict[str, Any], asked: str, draft: str) -> tuple[str, str]:
    from app.projects import get_project

    project = get_project(str(chat.get("project_id") or ""))
    if not project:
        return draft, ""
    low = (asked or "").lower()
    if not any(word in low for word in ("project", "kleur", "huisstijl", "site", "ontwerp", "letter", "naam")):
        return draft, ""
    missing = []
    for key, label in (("brand_name", "naam"), ("brand_color", "kleur"), ("brand_font", "letter"), ("brand_tone", "toon")):
        value = str(project.get(key) or "").strip()
        if value and value not in draft:
            missing.append(f"{label} {value}")
    instructions = str(project.get("instructions") or "").strip()
    if instructions and instructions[:40] not in draft and any(word in low for word in ("project", "instructie", "afspraak")):
        missing.append(instructions[:240])
    if not missing:
        return draft, ""
    return draft.rstrip() + "\n\nProjectgegevens: " + "; ".join(missing) + ".", "Ontbrekende projectgegevens zijn aangevuld."


def _mentioned_files(asked: str) -> list[str]:
    found = []
    for part in (asked or "").replace(",", " ").replace(";", " ").split():
        clean = part.strip(".,:()[]\"'")
        if "." in clean and "/" not in clean[:1]:
            found.append(clean)
        elif "/" in clean:
            found.append(clean)
    return found


def _run_writes(command: str) -> bool:
    import re

    low = command.lower()
    if re.search(r"(^|[\s;|&])(rm|mv|cp|tee|truncate|dd|chmod|chown|touch|mkdir|install|rsync)\b", low):
        return True
    if re.search(r"(^|[^<])>(?!>)|>>|sed\s+-i|perl\s+-i", command):
        return True
    if re.search(r"\b(python3?|node|ruby|perl)\b.*\b(open|write|unlink|remove)\b", low):
        return True
    return False


def _scope_block(name: str, payload: dict[str, Any], asked: str, root, scope_files: bool) -> str:
    if name == "run":
        command = str(payload.get("command") or "")
        low = command.lower()
        if ("git commit" in low or "git push" in low) and "commit" not in asked.lower() and "push" not in asked.lower():
            return "run: Commit of push doe ik alleen als je dat vraagt."
        if scope_files and _run_writes(command):
            names = _mentioned_files(asked)
            if not names or not any(item in command for item in names):
                return "run: Dit commando wijzigt bestanden die niet in de vraag staan."
            for item in names:
                target = root / item
                if target.is_file() and item not in asked and Path(item).name not in asked:
                    return "run: Dit commando wijzigt een bestand dat niet in de vraag staat."
    if name != "write_file" or not scope_files:
        return ""
    rel = str(payload.get("path") or "").strip()
    if not rel:
        return ""
    mentioned = rel in asked or Path(rel).name in asked
    target = root / rel
    creating = any(word in asked.lower() for word in ("maak", "bouw", "schrijf", "nieuw bestand", "nieuw "))
    if target.is_file() and not mentioned:
        return f"write_file: {rel} staat niet in de vraag. Een bestaand bestand wijzig ik alleen als je het noemt."
    if not target.exists() and not mentioned and not creating:
        return f"write_file: {rel} is niet gevraagd."
    if target.is_file() and mentioned:
        old = target.read_text(encoding="utf-8", errors="replace")
        new = str(payload.get("content") or "")
        asked_low = asked.lower()
        allowed_grow = any(word in asked_low for word in ("schrijf", "herschrijf", "vervang", "overschrijf", "voeg", "uitbreid", "nieuw"))
        if old and len(new) > len(old) * 2 + 400 and not allowed_grow:
            return f"write_file: {rel} krijgt extra tekst die niet gevraagd is. Zeg schrijf of voeg toe als dat de bedoeling is."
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


def apply_pending(chat_id: str, pending_id: str, ja: bool) -> dict[str, Any]:
    chat = store.get_chat(chat_id)
    if not chat:
        raise RuntimeError("Chat niet gevonden.")
    pending = [item for item in (chat.get("pending_tools") or []) if isinstance(item, dict)]
    found = next((item for item in pending if item.get("id") == pending_id), None)
    if not found:
        raise RuntimeError("Deze actie wacht niet meer op ja.")
    chat["pending_tools"] = [item for item in pending if item.get("id") != pending_id]
    name = str(found.get("name") or "")
    payload = found.get("payload") if isinstance(found.get("payload"), dict) else {}
    if not ja:
        text = name + ": Geweigerd."
        chat.setdefault("messages", []).append({"id": uuid.uuid4().hex[:10], "role": "assistant", "content": text})
        store.save_chat(chat)
        return {"ok": True, "ja": False, "text": text}
    workspace = (settings_mod.load().get("workspace") or "").strip()
    from app.paths import home as app_home

    root = tools.workspace_root(workspace) if workspace else app_home()
    self_turn = bool(found.get("self_turn"))
    self_path = str(payload.get("path") or "")
    try:
        if self_turn and (self_path.startswith("zelf/") or name == "search"):
            from app import adapt

            output = adapt.run_self_tool(name, payload)
        else:
            blocked = _scope_block(name, payload, str(found.get("user_asked") or ""), root, bool(found.get("scope_files", True)))
            if blocked:
                output = blocked
            else:
                if name == "vit_werk":
                    payload = {**payload, "ja": True}
                output = tools.run_tool(root, name, payload)
    except Exception as exc:
        output = str(exc)
    text = name + ": " + str(output)[:3000]
    chat.setdefault("messages", []).append({"id": uuid.uuid4().hex[:10], "role": "assistant", "content": text})
    store.save_chat(chat)
    return {"ok": True, "ja": True, "text": text, "tool": name}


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
