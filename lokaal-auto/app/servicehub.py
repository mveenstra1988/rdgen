"""ServiceHub-koppeling: lezen uit ServiceHub, concept klaarzetten, niets versturen zonder ja."""

from __future__ import annotations

import json
import os
import re
import uuid
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

import httpx

from app.paths import home
from app.privacy import prepare, restore
from app.werk import split_customer

PERSONAS = {
    "saskia": {
        "id": "saskia",
        "name": "Saskia",
        "note": "ServiceHub kent Saskia als antwoordnaam.",
    },
    "richard": {
        "id": "richard",
        "name": "Richard",
        "note": "Richard is de naam in de Clima-WhatsAppgroep.",
    },
    "rick": {
        "id": "rick",
        "name": "Rick",
        "note": "ServiceHub heeft nog geen antwoordnaam Rick. Het concept blijft lokaal.",
    },
}

CHANNELS = {
    "mail": "Mail",
    "whatsapp": "WhatsApp",
    "call": "Gesprek",
}

DEFAULT_URL = "https://servicehub.vitwerkplek.nl"
ALLOWED_HOSTS = {"servicehub.vitwerkplek.nl", "127.0.0.1", "localhost"}
EMAIL = re.compile(r"\b[A-Z0-9._%+-]+@[A-Z0-9.-]+\.[A-Z]{2,}\b", re.I)
TICKET = re.compile(r"\bT-\d{4}-\d+\b")


def drafts_path() -> Path:
    return home() / "servicehub-drafts.json"


def _load_drafts() -> list[dict[str, Any]]:
    path = drafts_path()
    if not path.is_file():
        return []
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError:
        return []
    return raw if isinstance(raw, list) else []


def _save_drafts(items: list[dict[str, Any]]) -> None:
    path = drafts_path()
    path.write_text(json.dumps(items[-40:], ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    try:
        os.chmod(path, 0o600)
    except OSError:
        pass


def persona(name: str) -> dict[str, str]:
    key = str(name or "saskia").strip().lower()
    if key not in PERSONAS:
        raise ValueError("Kies Saskia, Richard of Rick.")
    return PERSONAS[key]


def channel(name: str) -> str:
    key = str(name or "mail").strip().lower()
    if key in {"gesprek", "telefoon", "phone"}:
        key = "call"
    if key not in CHANNELS:
        raise ValueError("Kies mail, WhatsApp of gesprek.")
    return key


def servicehub_url(raw: str | None = None) -> str:
    text = str(raw or "").strip().rstrip("/") or DEFAULT_URL
    parsed = urlparse(text)
    if parsed.scheme not in {"https", "http"} or parsed.hostname not in ALLOWED_HOSTS:
        raise ValueError("ServiceHub-adres is niet toegestaan.")
    if parsed.hostname not in {"127.0.0.1", "localhost"} and parsed.scheme != "https":
        raise ValueError("ServiceHub-adres is niet toegestaan.")
    return text


def token_from_settings(cfg: dict[str, Any] | None = None) -> str:
    env = os.environ.get("LOKAAL_AUTO_SERVICEHUB_TOKEN", "").strip()
    if env:
        return env
    data = cfg if isinstance(cfg, dict) else {}
    path = str(data.get("servicehub_token_file") or "").strip()
    if not path:
        return ""
    file = Path(path).expanduser()
    if not file.is_file():
        return ""
    return file.read_text(encoding="utf-8").strip()


def auto_send_on(cfg: dict[str, Any] | None = None) -> bool:
    data = cfg if isinstance(cfg, dict) else {}
    return bool(data.get("servicehub_auto_send"))


def public_status(cfg: dict[str, Any]) -> dict[str, Any]:
    token = token_from_settings(cfg)
    auto = auto_send_on(cfg)
    return {
        "url": str(cfg.get("servicehub_url") or DEFAULT_URL),
        "employee": str(cfg.get("servicehub_employee") or "mike@veenstrait.nl"),
        "persona": str(cfg.get("servicehub_persona") or "saskia"),
        "token_set": bool(token),
        "token_file": str(cfg.get("servicehub_token_file") or ""),
        "auto_send": auto,
        "personas": list(PERSONAS.values()),
        "channels": [{"id": key, "name": label} for key, label in CHANNELS.items()],
        "source": "ServiceHub",
        "inbox": False,
        "needs_yes": not auto,
    }


def _mcp(cfg: dict[str, Any], method: str, params: dict[str, Any] | None = None) -> dict[str, Any]:
    token = token_from_settings(cfg)
    if not token:
        raise RuntimeError("Er is nog geen ServiceHub MCP-token. Zet het tokenbestand bij Instellingen.")
    url = servicehub_url(str(cfg.get("servicehub_url") or DEFAULT_URL)) + "/api/mcp"
    payload = {"jsonrpc": "2.0", "id": 1, "method": method, "params": params or {}}
    try:
        response = httpx.post(
            url,
            json=payload,
            headers={"Authorization": "Bearer " + token, "Accept": "application/json"},
            timeout=20.0,
        )
    except httpx.HTTPError as exc:
        raise RuntimeError("ServiceHub is niet bereikbaar.") from exc
    if response.status_code == 401:
        raise RuntimeError("ServiceHub weigert dit token. Gebruik het MCP-leestoken, niet een andere ServiceHub-sleutel.")
    if response.status_code == 503:
        raise RuntimeError("De ServiceHub MCP-koppeling staat uit.")
    if response.status_code >= 400:
        raise RuntimeError("ServiceHub gaf geen bruikbaar antwoord.")
    try:
        data = response.json()
    except ValueError as exc:
        raise RuntimeError("ServiceHub gaf geen JSON terug.") from exc
    if not isinstance(data, dict):
        raise RuntimeError("ServiceHub gaf geen bruikbaar antwoord.")
    if data.get("error"):
        message = data["error"].get("message") if isinstance(data["error"], dict) else "MCP-fout"
        raise RuntimeError(str(message or "MCP-fout"))
    result = data.get("result")
    return result if isinstance(result, dict) else {}


def _tool_text(result: dict[str, Any]) -> str:
    parts = []
    for item in result.get("content") or []:
        if isinstance(item, dict) and item.get("type") == "text":
            parts.append(str(item.get("text") or ""))
    return "\n".join(parts).strip()


def check(cfg: dict[str, Any]) -> dict[str, Any]:
    status = public_status(cfg)
    if not status["token_set"]:
        status["ok"] = False
        status["detail"] = "Nog geen MCP-token. Mail, WhatsApp en gesprekken blijven in ServiceHub."
        status["tools"] = []
        return status
    try:
        listed = _mcp(cfg, "tools/list")
    except RuntimeError as exc:
        status["ok"] = False
        status["detail"] = str(exc)
        status["tools"] = []
        return status
    tools = [str(item.get("name") or "") for item in listed.get("tools") or [] if isinstance(item, dict)]
    status["ok"] = True
    status["detail"] = "ServiceHub MCP is bereikbaar. Inbox, WhatsApp en gesprekken blijven in ServiceHub."
    status["tools"] = [name for name in tools if name]
    return status


def search(cfg: dict[str, Any], term: str) -> dict[str, Any]:
    cleaned, report = prepare([{"role": "user", "content": term}])
    result = _mcp(cfg, "tools/call", {"name": "servicehub_zoek", "arguments": {"term": term.strip()}})
    text = restore(_tool_text(result), report.get("scrambler"))
    return {"ok": not bool(result.get("isError")), "text": text, "preview": cleaned[0]["content"]}


def mail_context(cfg: dict[str, Any], email: str, subject: str = "") -> dict[str, Any]:
    employee = str(cfg.get("servicehub_employee") or "mike@veenstrait.nl")
    result = _mcp(
        cfg,
        "tools/call",
        {
            "name": "servicehub_mailcontext",
            "arguments": {"email": email.strip(), "onderwerp": subject.strip(), "medewerker": employee},
        },
    )
    text = _tool_text(result)
    parsed: Any = text
    try:
        parsed = json.loads(text) if text.startswith("{") else text
    except json.JSONDecodeError:
        parsed = text
    return {"ok": not bool(result.get("isError")), "context": parsed}


def _sign(body: str, who: dict[str, str]) -> str:
    text = (body or "").strip()
    closing = f"Met vriendelijke groet,\n{who['name']}\nVeenstra IT"
    if closing.lower() in text.lower():
        return text
    return (text + "\n\n" + closing).strip()


def _local_draft(incoming: str, who: dict[str, str], channel_id: str, context_text: str) -> str:
    first = next((line.strip() for line in incoming.splitlines() if line.strip()), "uw bericht")
    first = first[:180]
    kanaal = CHANNELS[channel_id]
    extra = ""
    if context_text:
        extra = "\n\nIk heb de gegevens in ServiceHub nagekeken."
    return (
        f"Beste,\n\n"
        f"Ik heb uw {kanaal.lower()} gelezen: {first}\n\n"
        f"Ik zoek dit voor u na en laat het u weten.{extra}\n\n"
        f"Met vriendelijke groet,\n{who['name']}\nVeenstra IT"
    )


def prepare_reply(
    cfg: dict[str, Any],
    *,
    incoming: str,
    channel_name: str,
    persona_name: str,
    draft: str = "",
    subject: str = "",
    lookup: bool = True,
) -> dict[str, Any]:
    who = persona(persona_name)
    channel_id = channel(channel_name)
    source = (incoming or "").strip()
    if not source:
        raise ValueError("Plak eerst het klantbericht uit ServiceHub.")
    split = split_customer(source)
    cleaned, report = prepare([{"role": "user", "content": split["customer"]}])
    context: dict[str, Any] = {"status": "niet_opgevraagd"}
    search_text = ""
    if lookup and token_from_settings(cfg):
        ticket = TICKET.search(source + " " + subject)
        mail = EMAIL.search(source)
        term = ticket.group(0) if ticket else (mail.group(0) if mail else split["customer"][:80])
        try:
            found = search(cfg, term)
            search_text = found.get("text") or ""
        except RuntimeError as exc:
            search_text = str(exc)
        if channel_id == "mail" and mail:
            try:
                context = mail_context(cfg, mail.group(0), subject or source[:80]).get("context") or context
            except RuntimeError as exc:
                context = {"status": "niet_beschikbaar", "detail": str(exc)}
    body = (draft or "").strip() or _local_draft(split["customer"], who, channel_id, search_text)
    signed = _sign(body, who)
    item = {
        "id": uuid.uuid4().hex[:12],
        "channel": channel_id,
        "channel_name": CHANNELS[channel_id],
        "persona": who["id"],
        "persona_name": who["name"],
        "persona_note": who["note"],
        "customer": split["customer"],
        "internal": split["internal"],
        "preview": cleaned[0]["content"],
        "scrambled": report.get("redacted") or [],
        "draft": signed,
        "context": context,
        "search": search_text,
        "approved": False,
        "sent": False,
        "auto_send": auto_send_on(cfg),
        "needs_yes": not auto_send_on(cfg),
        "source": "ServiceHub",
        "shown_first": True,
    }
    items = _load_drafts()
    items.append(item)
    _save_drafts(items)
    return item


def decide(draft_id: str, yes: bool) -> dict[str, Any]:
    items = _load_drafts()
    for item in items:
        if item.get("id") != draft_id:
            continue
        item["approved"] = bool(yes)
        item["sent"] = False
        _save_drafts(items)
        if yes:
            item["detail"] = (
                "Ja ontvangen. De klanttekst stond eerst. "
                "Er is nog niets naar de klant gegaan. Druk op Versturen als dit antwoord weg mag."
            )
        else:
            item["detail"] = "Nee ontvangen. Het concept blijft liggen en gaat niet naar de klant."
        return item
    raise ValueError("Concept niet gevonden.")


def send(draft_id: str, cfg: dict[str, Any] | None = None) -> dict[str, Any]:
    data = cfg if isinstance(cfg, dict) else {}
    auto = auto_send_on(data)
    items = _load_drafts()
    for item in items:
        if item.get("id") != draft_id:
            continue
        item["sent"] = False
        item["auto_send"] = auto
        _save_drafts(items)
        if not auto and not item.get("approved"):
            raise ValueError("Eerst de klanttekst laten zien en een expliciet ja vragen. Er is niets verstuurd.")
        # ServiceHub MCP kan geen klantantwoord versturen. Deze koppeling belt,
        # mailt of appt daarom nooit zelf. Het goedgekeurde concept blijft lokaal.
        item["detail"] = (
            "Goedgekeurd. Er is niets naar de klant gegaan. "
            "ServiceHub blijft de plek om mail, WhatsApp en gesprekken te versturen."
        )
        if auto:
            item["detail"] = (
                "Automatisch versturen staat aan, maar er is niets naar de klant gegaan. "
                "ServiceHub blijft de plek om mail, WhatsApp en gesprekken te versturen."
            )
        return item
    raise ValueError("Concept niet gevonden.")
