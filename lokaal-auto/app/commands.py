"""Slash-commando's zoals in Claude Code, uitgevoerd in deze chat."""

from __future__ import annotations

import shutil
import subprocess
import uuid
from pathlib import Path
from typing import Any

from app import projects, settings as settings_mod, store, tools

ALIASES = {
    "reset": "clear",
    "new": "clear",
    "continue": "resume",
    "settings": "config",
    "review": "code-review",
    "quit": "exit",
    "side": "btw",
    "cwd": "pwd",
}

HELP = """Commando's in deze chat:
/help toont deze lijst
/clear start een nieuw gesprek. Het vorige blijft staan.
/compact maakt het gesprek korter
/plan zet de modus op Plan. Met tekst maakt het meteen een plan.
/init schrijft CLAUDE.md in de werkmap als die nog ontbreekt
/memory toont of wijzigt het geheugen. /memory CLAUDE toont CLAUDE.md
/model kiest het model voor dit gesprek, of auto
/permissions toont de rechten. /permissions plan, vragen of wijzigingen
/resume toont eerdere gesprekken. /resume naam opent er een
/rename geeft dit gesprek een naam
/export zet het gesprek als tekst
/status toont werkmap, project, stijl en modus
/context toont hoe vol dit gesprek is
/diff toont wijzigingen in de werkmap
/doctor controleert de gekoppelde programma's
/mcp toont de MCP-servers van Claude, ChatGPT en Cursor
/ssh toont de SSH-hosts uit ~/.ssh/config
/koppelingen toont CLI, MCP, SSH en terminal
/systemen toont DirectAdmin, VIT Kluis, VIT Remote Manager en de andere VIT-systemen
/skills toont de skills die aan staan
/style gewoon, kort, uitleg, formeel of eigen
/project naam koppelt dit gesprek aan een project
/research vraag zoekt bronnen en maakt een verslag
/effort laag of hoog zet nadenken aan of uit
/branch maakt een kopie van dit gesprek
/rewind haalt de laatste beurt weg
/btw vraag beantwoordt een zijvraag zonder die in het gesprek te zetten
/agents wijst naar Bots, voor een bot of een team
/fork maakt een kopie van dit gesprek
/copy toont het laatste antwoord om te kopiëren
/archive zet dit gesprek in het archief
/delete wist dit gesprek
/mention bestand neemt een bestand uit de werkmap mee
/cd map zet de werkmap
/pwd toont de werkmap
/goal tekst zet een doel voor dit gesprek
/recap vat dit gesprek samen zonder het in te korten
/memories aan of uit zet het geheugen
/approve staat de volgende vraag toe om te wijzigen
/usage toont hoeveel gesprekken en berichten hier staan
/aanpassen toont hoe de tool zich heeft aangepast. Met tekst bewaart hij die aanwijzing."""


def parse(text: str) -> tuple[str, str] | None:
    raw = (text or "").strip()
    if not raw.startswith("/") or raw.startswith("//"):
        return None
    head, _, rest = raw[1:].partition(" ")
    name = head.strip().lower()
    if not name or not name.replace("-", "").isalnum():
        return None
    return ALIASES.get(name, name), rest.strip()


def help_text() -> str:
    return HELP


def gather_research(question: str, deep: bool = False) -> str:
    question = (question or "").strip()
    if not question:
        return "Geen onderzoeksvraag."
    queries = [question, question + " bronnen"]
    if deep:
        queries.extend([question + " uitleg", question + " site:x.com"])
    blocks = []
    for query in queries:
        blocks.append(query + "\n" + tools.web_search(query))
    return "Bronnen bij dit onderzoek:\n\n" + "\n\n".join(blocks)


def _workspace() -> Path | None:
    raw = (settings_mod.load().get("workspace") or "").strip()
    if not raw:
        return None
    path = Path(raw).expanduser()
    return path if path.is_dir() else None


def _claude_md() -> str:
    root = _workspace()
    if not root:
        return ""
    path = root / "CLAUDE.md"
    if not path.is_file():
        return ""
    return path.read_text(encoding="utf-8", errors="replace")[:8000]


def workspace_notes() -> str:
    root = _workspace()
    if not root:
        return ""
    parts = []
    for name in ("CLAUDE.md", "AGENTS.md"):
        path = root / name
        if path.is_file():
            text = path.read_text(encoding="utf-8", errors="replace").strip()
            if text:
                parts.append(f"{name} uit de werkmap:\n" + text[:1800])
    return "\n\n".join(parts)


def run(chat: dict[str, Any], name: str, arg: str, *, customer: bool = False) -> dict[str, Any]:
    if name == "help":
        return {"reply": HELP}
    if name in {"clear", "exit"}:
        fresh = store.create_chat(
            project_id=str(chat.get("project_id") or ""),
            style=str(chat.get("style") or "gewoon"),
            incognito=bool(chat.get("incognito")),
        )
        if chat.get("incognito"):
            store.delete_chat(str(chat.get("id") or ""))
        return {"reply": "Nieuw gesprek. Het vorige blijft beschikbaar via /resume.", "open_chat": fresh["id"], "chat": fresh}
    if name == "compact":
        return {"reply": _compact(chat, arg)}
    if name == "plan":
        chat["work_mode"] = "plan"
        store.save_chat(chat)
        if arg:
            return {"continue": arg, "work_mode": "plan"}
        return {"reply": "Modus staat op Plan. De volgende vraag wijzigt nog niets."}
    if name == "init":
        return {"reply": _init()}
    if name == "fork":
        return run(chat, "branch", arg, customer=customer)
    if name == "copy":
        return {"reply": _last_answer(chat)}
    if name == "archive":
        chat["archived"] = True
        store.save_chat(chat)
        fresh = store.create_chat(project_id=str(chat.get("project_id") or ""), style=str(chat.get("style") or "gewoon"))
        return {"reply": "Dit gesprek staat in het archief.", "open_chat": fresh["id"]}
    if name == "delete":
        store.delete_chat(str(chat.get("id") or ""))
        fresh = store.create_chat(project_id=str(chat.get("project_id") or ""))
        return {"reply": "Dit gesprek is gewist.", "open_chat": fresh["id"]}
    if name == "mention":
        return _mention(arg)
    if name == "cd":
        return {"reply": _cd(arg)}
    if name == "pwd":
        root = _workspace()
        return {"reply": str(root) if root else "Er is nog geen werkmap."}
    if name == "goal":
        return {"reply": _goal(chat, arg)}
    if name == "recap":
        return {"reply": _recap(chat)}
    if name == "memories":
        return {"reply": _memories(arg)}
    if name == "approve":
        chat["approve_once"] = True
        store.save_chat(chat)
        return {"reply": "De volgende vraag mag de werkmap wijzigen. Daarna geldt weer eerst vragen."}
    if name == "usage":
        return {"reply": _usage()}
    if name == "aanpassen":
        from app import adapt

        if customer or chat.get("incognito"):
            return {"reply": "Klantwerk en een gesprek zonder geschiedenis passen de tool niet aan."}
        if not arg:
            return {"reply": adapt.text().strip() or "Nog geen aanpassingen."}
        return {"reply": adapt.remember(arg)}
    if name == "memory":
        return {"reply": _memory(arg, customer=customer, incognito=bool(chat.get("incognito")))}
    if name == "model":
        if not arg:
            current = chat.get("model") or "auto"
            return {"reply": f"Dit gesprek gebruikt {current}. Kies met /model auto of een modelnaam."}
        chat["model"] = arg
        store.save_chat(chat)
        return {"reply": f"Dit gesprek gebruikt voortaan {arg}."}
    if name == "permissions":
        return {"reply": _permissions(chat, arg)}
    if name == "resume":
        return _resume(arg)
    if name == "rename":
        if not arg:
            return {"reply": "Geef een naam, bijvoorbeeld /rename Offerte Jansen."}
        chat["title"] = arg[:80]
        store.save_chat(chat)
        return {"reply": "Naam gezet: " + chat["title"]}
    if name == "export":
        return {"reply": _export(chat)}
    if name == "status":
        return {"reply": _status(chat)}
    if name == "context":
        return {"reply": _context(chat)}
    if name == "diff":
        return {"reply": _diff()}
    if name == "doctor":
        return {"reply": _doctor()}
    if name == "mcp":
        return {"reply": _mcp()}
    if name == "ssh":
        return {"reply": _ssh()}
    if name == "koppelingen":
        return {"reply": _koppelingen()}
    if name == "systemen":
        return {"reply": _systemen()}
    if name == "skills":
        return {"reply": _skills()}
    if name == "style":
        return {"reply": _style(chat, arg)}
    if name == "project":
        return {"reply": _project(chat, arg)}
    if name == "research":
        if not arg:
            return {"reply": "Zet de vraag achter /research."}
        return {"continue": arg, "research": True}
    if name == "effort":
        level = arg.lower()
        if level in {"hoog", "high", "max", "aan"}:
            chat["thinking"] = True
            store.save_chat(chat)
            return {"reply": "Nadenken staat aan. Het antwoord blijft het eindantwoord."}
        if level in {"laag", "low", "uit", ""}:
            if not arg:
                return {"reply": "Nadenken staat " + ("aan." if chat.get("thinking") else "uit.")}
            chat["thinking"] = False
            store.save_chat(chat)
            return {"reply": "Nadenken staat uit."}
        return {"reply": "Kies /effort laag of /effort hoog."}
    if name == "branch":
        copy = store.create_chat(
            project_id=str(chat.get("project_id") or ""),
            style=str(chat.get("style") or "gewoon"),
            title=(chat.get("title") or "Gesprek") + " (tak)",
        )
        copy["messages"] = list(chat.get("messages") or [])
        copy["model"] = chat.get("model") or "auto"
        store.save_chat(copy)
        return {"reply": "Dit gesprek is gekopieerd. Je zit nu in de tak.", "open_chat": copy["id"]}
    if name == "rewind":
        messages = list(chat.get("messages") or [])
        if messages and messages[-1].get("role") == "assistant":
            messages.pop()
        if messages and messages[-1].get("role") == "user":
            messages.pop()
        chat["messages"] = messages
        store.save_chat(chat)
        return {"reply": "De laatste beurt is weg.", "reload": True}
    if name == "btw":
        if not arg:
            return {"reply": "Zet de zijvraag achter /btw."}
        return {"continue": arg, "side": True}
    if name == "agents":
        return {"reply": "Bots en teams staan op het tabblad Bots. Een bot doet één taak. Een team laat meerdere bots na elkaar werken."}
    if name == "config":
        cfg = settings_mod.load()
        workspace = cfg.get("workspace") or "geen werkmap"
        return {"reply": f"Werkmap: {workspace}\nVaste instructies staan bij Instellingen."}
    if name == "code-review":
        return {"continue": "Bekijk de wijzigingen in de werkmap en noem concrete fouten. " + arg, "work_mode": "plan"}
    return {"reply": f"Onbekend commando: /{name}. Typ /help voor de lijst."}


FACT_MARKERS = (
    "moet",
    "niet",
    "altijd",
    "nooit",
    "besloten",
    "afspraak",
    "voortaan",
    "vanaf nu",
    "onthoud",
    "corrigeer",
    "klopt niet",
    "bedoelde",
    "bestand",
    ".html",
    ".css",
    ".py",
    ".js",
    ".md",
    ".json",
)


def update_brief(chat: dict[str, Any]) -> str:
    facts: list[str] = []
    seen: set[str] = set()
    for line in str(chat.get("brief") or "").splitlines():
        clean = " ".join(line.split())
        if clean and clean not in seen and not clean.startswith("Samenvatting"):
            facts.append(clean[:500])
            seen.add(clean)
    for msg in chat.get("messages") or []:
        if msg.get("role") not in {"user", "assistant"}:
            continue
        text = " ".join(str(msg.get("content") or "").split())
        if not text or text.startswith("Samenvatting van eerder"):
            continue
        low = text.lower()
        keep = any(marker in low for marker in FACT_MARKERS) or any(ch.isdigit() for ch in text)
        if msg.get("role") == "user" and len(text) > 60:
            keep = True
        if not keep:
            continue
        role = "Vraag" if msg.get("role") == "user" else "Besluit"
        line = f"{role}: {text[:280]}"
        if line not in seen:
            facts.append(line)
            seen.add(line)
    brief = "\n".join(facts)[-2500:]
    chat["brief"] = brief
    return brief


def _compact(chat: dict[str, Any], focus: str) -> str:
    messages = [msg for msg in chat.get("messages") or [] if msg.get("role") in {"user", "assistant"}]
    if len(messages) <= 4:
        return "Dit gesprek is nog kort. Er valt niets in te korten."
    update_brief(chat)
    recent = messages[-6:]
    note = "Samenvatting van eerder in dit gesprek"
    if focus:
        note += f" ({focus})"
    note += ". De vastgelegde punten gaan bij de volgende vraag mee."
    chat["messages"] = [{"id": uuid.uuid4().hex[:10], "role": "assistant", "content": note}, *recent]
    store.save_chat(chat)
    return "Het gesprek is ingekort. Vragen, besluiten, bestanden en correcties blijven vastgelegd."


def _init() -> str:
    root = _workspace()
    if not root:
        return "Kies eerst een werkmap bij Instellingen."
    path = root / "CLAUDE.md"
    agents_path = root / "AGENTS.md"
    if path.is_file() and agents_path.is_file():
        return "CLAUDE.md en AGENTS.md bestaan al.\n\n" + path.read_text(encoding="utf-8", errors="replace")[:1500]
    names = sorted(p.name for p in root.iterdir() if not p.name.startswith("."))[:40]
    body = (
        f"# {root.name}\n\n"
        "Deze map is de werkmap van VIT AI system.\n\n"
        "## Bestanden\n\n"
        + "\n".join(f"- {name}" for name in names)
        + "\n\n## Afspraken\n\n"
        "- Blijf in deze map.\n"
        "- Vraag het voordat je bestanden wijzigt.\n"
        "- Schrijf antwoorden in het Nederlands, tenzij de vraag een andere taal gebruikt.\n"
    )
    agents = root / "AGENTS.md"
    if agents.is_file():
        body += "\n## Uit AGENTS.md\n\n" + agents.read_text(encoding="utf-8", errors="replace")[:2000] + "\n"
    made = []
    if not path.is_file():
        path.write_text(body, encoding="utf-8")
        made.append("CLAUDE.md")
    agents_path = root / "AGENTS.md"
    if not agents_path.is_file():
        agents_path.write_text(body.replace("VIT AI system", "VIT AI system en Codex"), encoding="utf-8")
        made.append("AGENTS.md")
    if not made:
        return "CLAUDE.md en AGENTS.md bestaan al."
    return "Aangemaakt in de werkmap: " + ", ".join(made) + "."


def _memory(arg: str, *, customer: bool, incognito: bool) -> str:
    if arg.lower() in {"claude", "claude.md"}:
        text = _claude_md()
        return text or "Geen CLAUDE.md in de werkmap. /init maakt er een."
    if arg.lower().startswith("zet "):
        if customer or incognito:
            return "Klantwerk en een gesprek zonder geschiedenis gaan niet naar het algemene geheugen."
        return tools.remember(arg[4:])
    if arg.lower() in {"wissen", "leeg"}:
        if customer or incognito:
            return "Dit gesprek wijzigt het algemene geheugen niet."
        tools.memory_clear()
        return "Het geheugen is leeg."
    text = tools.memory_text()
    claude = _claude_md()
    parts = ["Geheugen:\n" + (text or "Nog niets onthouden.")]
    if claude:
        parts.append("CLAUDE.md:\n" + claude[:1500])
    parts.append("Toevoegen: /memory zet ...  Wissen: /memory wissen")
    return "\n\n".join(parts)


def _permissions(chat: dict[str, Any], arg: str) -> str:
    choice = {
        "alleen-lezen": "plan",
        "read-only": "plan",
        "readonly": "plan",
        "auto": "vragen",
    }.get(arg.lower(), arg.lower())
    if choice in {"plan", "vragen", "wijzigingen"}:
        chat["permission"] = choice
        if choice == "plan":
            chat["work_mode"] = "plan"
        elif choice == "wijzigingen":
            chat["work_mode"] = "agent"
        else:
            chat["work_mode"] = "agent"
        store.save_chat(chat)
    current = chat.get("permission") or "vragen"
    return (
        f"Rechten staan op {current}.\n"
        "vragen: eerst kijken, wijzigen pas als je Wijzigingen toestaan aanzet.\n"
        "plan: alleen kijken en een plan maken.\n"
        "wijzigingen: de werkmap mag worden aangepast als je dat ook aanvinkt.\n"
        "Zonder dat vinkje blijft het bij kijken."
    )


def _resume(arg: str) -> dict[str, Any]:
    chats = store.list_chats(include_incognito=False)
    if not arg:
        if not chats:
            return {"reply": "Er zijn nog geen eerdere gesprekken."}
        lines = [f"{item.get('title')} ({item.get('id')})" for item in chats[:20]]
        return {"reply": "Eerdere gesprekken:\n" + "\n".join(lines) + "\n\nOpen er een met /resume naam of id."}
    wanted = arg.lower()
    for item in chats:
        title = str(item.get("title") or "").lower()
        if item.get("id") == arg or wanted in title:
            return {"reply": "Gesprek geopend: " + str(item.get("title") or ""), "open_chat": item.get("id")}
    return {"reply": "Dat gesprek is niet gevonden."}


def _export(chat: dict[str, Any]) -> str:
    lines = [str(chat.get("title") or "Gesprek"), ""]
    for msg in chat.get("messages") or []:
        role = "Jij" if msg.get("role") == "user" else "Assistent"
        lines.append(role + ":")
        lines.append(str(msg.get("content") or ""))
        lines.append("")
    return "\n".join(lines).strip() or "Dit gesprek is nog leeg."


def _status(chat: dict[str, Any]) -> str:
    cfg = settings_mod.load()
    project = projects.get_project(str(chat.get("project_id") or ""))
    return (
        f"Werkmap: {cfg.get('workspace') or 'geen'}\n"
        f"Project: {(project or {}).get('name') or 'geen'}\n"
        f"Stijl: {chat.get('style') or 'gewoon'}\n"
        f"Modus: {chat.get('work_mode') or 'agent'}\n"
        f"Rechten: {chat.get('permission') or 'vragen'}\n"
        f"Model: {chat.get('model') or 'auto'}\n"
        f"Nadenken: {'aan' if chat.get('thinking') else 'uit'}\n"
        f"Zonder geschiedenis: {'ja' if chat.get('incognito') else 'nee'}"
    )


def _context(chat: dict[str, Any]) -> str:
    messages = chat.get("messages") or []
    chars = sum(len(str(msg.get("content") or "")) for msg in messages)
    return f"{len(messages)} berichten, ongeveer {chars} tekens. /compact maakt het gesprek korter."


def _diff() -> str:
    root = _workspace()
    if not root:
        return "Kies eerst een werkmap."
    try:
        proc = subprocess.run(
            ["git", "-C", str(root), "diff", "--stat"],
            capture_output=True,
            text=True,
            timeout=15,
        )
    except Exception as exc:
        return f"Wijzigingen konden niet worden gelezen: {exc}"
    text = ((proc.stdout or "") + (proc.stderr or "")).strip()
    if proc.returncode != 0:
        return text or "Deze werkmap is geen git-map, of git ontbreekt."
    return text or "Geen wijzigingen in de werkmap."


def _doctor() -> str:
    lines = []
    for label, names in (
        ("Claude", ["claude"]),
        ("ChatGPT", ["codex"]),
        ("Cursor", ["cursor-agent", "agent"]),
        ("Gemini", ["agy", "gemini"]),
        ("LM Studio", ["lms"]),
        ("Grok", ["grok"]),
    ):
        from app.providers import _cli_bin

        path = _cli_bin(names)
        found = Path(path).name if path else ""
        lines.append(f"{label}: {'gevonden als ' + found if found else 'niet gevonden'}")
    root = _workspace()
    lines.append("Werkmap: " + (str(root) if root else "niet gekozen"))
    if root:
        lines.append("CLAUDE.md: " + ("aanwezig" if (root / "CLAUDE.md").is_file() else "ontbreekt, /init maakt er een"))
    from app.koppelingen import inventory

    data = inventory(str(root) if root else "")
    lines.append("MCP-servers: " + str(len(data.get("mcp") or [])))
    lines.append("SSH-hosts: " + str(len(data.get("ssh_hosts") or [])))
    lines.append("Terminal: beschikbaar in de werkmap")
    systems = data.get("systems") or []
    lines.append("VIT-systemen: " + str(len(systems)))
    missing_systems = [item["name"] for item in systems if item.get("missing")]
    if missing_systems:
        lines.append("Losgekoppeld: " + ", ".join(missing_systems))
    if data.get("needs_login"):
        lines.append("Optioneel inloggen: " + ", ".join(data["needs_login"]))
    lines.append("Login doe je zelf met het officiële programma. Deze controle leest geen wachtwoord en geen token.")
    return "\n".join(lines)


def _mcp() -> str:
    from app.koppelingen import mcp_servers

    root = _workspace()
    items = mcp_servers(str(root) if root else "")
    if not items:
        return "Er zijn geen MCP-servers gevonden in Claude, ChatGPT of Cursor."
    lines = [f"{item['source']}: {item['name']} ({item['kind']})" for item in items]
    binary = shutil.which("claude")
    if binary:
        try:
            proc = subprocess.run([binary, "mcp", "list"], capture_output=True, text=True, timeout=20)
            extra = ((proc.stdout or "") + "\n" + (proc.stderr or "")).strip()
            if extra:
                lines.append("")
                lines.append(extra[:2000])
        except Exception:
            pass
    return "\n".join(lines)[:4000]


def _ssh() -> str:
    from app.koppelingen import ssh_hosts

    hosts = ssh_hosts()
    if not hosts:
        return "Er staan geen SSH-hosts in ~/.ssh/config."
    return "SSH-hosts:\n" + "\n".join(hosts)


def _koppelingen() -> str:
    from app.koppelingen import inventory

    root = _workspace()
    data = inventory(str(root) if root else "")
    lines = [data.get("detail") or ""]
    for item in data.get("cli") or []:
        lines.append(f"{item['name']}: {item['detail']}")
    lines.append("MCP: " + ", ".join(item["name"] for item in data.get("mcp") or []) or "geen")
    lines.append("SSH: " + ", ".join((data.get("ssh_hosts") or [])[:20]) or "geen")
    lines.append("Terminal: aan")
    systems = data.get("systems") or []
    if systems:
        ready = [item["name"] for item in systems if item.get("ready")]
        missing = [item["name"] + " (" + ", ".join(item.get("missing") or []) + ")" for item in systems if item.get("missing")]
        lines.append("VIT-systemen klaar: " + (", ".join(ready) or "geen"))
        if missing:
            lines.append("Losgekoppeld: " + "; ".join(missing))
    return "\n".join(lines)


def _systemen() -> str:
    from app.vit_systemen import summary

    return summary()


def _skills() -> str:
    from app.skills import public

    data = public()
    names = [str(item.get("name")) for item in data.get("skills") or [] if item.get("enabled")]
    if not names:
        return "Er staan geen skills aan."
    return "Skills aan:\n" + "\n".join(names[:40])


def _last_answer(chat: dict[str, Any]) -> str:
    for msg in reversed(chat.get("messages") or []):
        if msg.get("role") == "assistant" and msg.get("content"):
            return str(msg.get("content"))
    return "Er is nog geen antwoord."


def _mention(arg: str) -> dict[str, Any]:
    root = _workspace()
    if not root:
        return {"reply": "Kies eerst een werkmap."}
    if not arg:
        return {"reply": "Zet de bestandsnaam achter /mention."}
    try:
        path = tools._inside(root, arg)
    except RuntimeError as exc:
        return {"reply": str(exc)}
    if not path.is_file():
        return {"reply": "Bestand niet gevonden."}
    text = path.read_text(encoding="utf-8", errors="replace")[:8000]
    from app.bouw import redact_secrets

    text = redact_secrets(path, text)
    return {"continue": f"Bestand {path.name}:\n{text}"}


def _cd(arg: str) -> str:
    if not arg:
        return "Zet de map achter /cd."
    path = Path(arg).expanduser()
    if not path.is_dir():
        return "Die map bestaat niet."
    settings_mod.update_settings({"workspace": str(path.resolve())})
    return "Werkmap is nu " + str(path.resolve()) + "."


def _goal(chat: dict[str, Any], arg: str) -> str:
    if not arg:
        return "Doel: " + (str(chat.get("goal") or "") or "nog geen doel.")
    if arg.lower() in {"weg", "uit", "clear"}:
        chat["goal"] = ""
        store.save_chat(chat)
        return "Het doel is weg."
    chat["goal"] = arg[:500]
    store.save_chat(chat)
    return "Doel gezet: " + chat["goal"]


def _recap(chat: dict[str, Any]) -> str:
    lines = []
    for msg in chat.get("messages") or []:
        if msg.get("role") not in {"user", "assistant"}:
            continue
        role = "Jij" if msg.get("role") == "user" else "Antwoord"
        snippet = " ".join(str(msg.get("content") or "").split())[:140]
        lines.append(f"{role}: {snippet}")
    return "Samenvatting:\n" + ("\n".join(lines[-12:]) or "Dit gesprek is nog leeg.")


def _memories(arg: str) -> str:
    choice = arg.lower()
    data = settings_mod.load()
    if choice in {"uit", "off"}:
        data["memory_on"] = False
        settings_mod.save(data)
        return "Geheugen staat uit."
    if choice in {"aan", "on"}:
        data["memory_on"] = True
        settings_mod.save(data)
        return "Geheugen staat aan."
    state = "aan" if data.get("memory_on", True) else "uit"
    return "Geheugen staat " + state + ". Zet het met /memories aan of /memories uit."


def _usage() -> str:
    chats = store.list_chats(include_incognito=True)
    messages = 0
    for item in chats:
        chat = store.get_chat(str(item.get("id") or ""))
        messages += len((chat or {}).get("messages") or [])
    return (
        f"{len(chats)} gesprekken, {messages} berichten.\n"
        "Het verbruik van je ChatGPT-abonnement staat in het ChatGPT-programma zelf."
    )


def _style(chat: dict[str, Any], arg: str) -> str:
    choice = arg.lower()
    allowed = {"gewoon", "kort", "uitleg", "formeel", "eigen"}
    if not choice:
        return "Stijl is nu " + str(chat.get("style") or "gewoon") + ". Kies gewoon, kort, uitleg, formeel of eigen."
    if choice not in allowed:
        return "Kies gewoon, kort, uitleg, formeel of eigen."
    chat["style"] = choice
    store.save_chat(chat)
    return "Stijl staat op " + choice + "."


def _project(chat: dict[str, Any], arg: str) -> str:
    if not arg or arg.lower() in {"geen", "uit"}:
        chat["project_id"] = ""
        store.save_chat(chat)
        return "Dit gesprek hoort bij geen project."
    project = projects.find_project(arg)
    if not project:
        project = projects.save_project({"name": arg})
    chat["project_id"] = project["id"]
    store.save_chat(chat)
    return "Dit gesprek hoort bij project " + project["name"] + "."
