"""ServiceHub-koppeling: lezen uit ServiceHub, concept klaarzetten, niets versturen zonder ja."""

from __future__ import annotations

import base64
import json
import os
import re
import subprocess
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
        "servicehub_identity": "saskia",
    },
    "richard": {
        "id": "richard",
        "name": "Richard",
        "note": "Richard is de naam in de Clima-WhatsAppgroep.",
        "servicehub_identity": "saskia",
    },
    "rick": {
        "id": "rick",
        "name": "Rick",
        "note": "ServiceHub heeft nog geen antwoordnaam Rick. Het concept blijft lokaal.",
        "servicehub_identity": "",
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
ITEM_ID = re.compile(r"^[A-Za-z0-9_-]{8,64}$")
SSH_HOSTS = {"10.20.60.7", "servicehub.vitwerkplek.nl"}
SSH_KEY = Path.home() / ".ssh" / "id_ed25519_rdm_servicehub"
LOCAL_TOKEN_FILES = (
    Path.home() / "AI-projecten" / "vit-servicehub" / ".env",
    Path.home() / "AI-projecten" / "vit-servicehub" / ".worktrees" / "menu-indeling" / ".env",
)
MISSING_READ = (
    "Geen bruikbare ServiceHub-leestoegang. "
    "Ontbreekt: productie MCP-tokenbestand, bijvoorbeeld ~/.config/lokaal-auto/servicehub.token. "
    "ops.env SERVICEHUB_TOKEN is geen MCP-token. "
    "Ook ontbreekt de SSH-sleutel ~/.ssh/id_ed25519_rdm_servicehub."
)
RICK_SEND = (
    "ServiceHub kan niet als Rick versturen. "
    "Daarvoor moet ServiceHub Rick als antwoordnaam krijgen, net als Saskia, "
    "inclusief mailhandtekening en WhatsApp-ondertekening, en toestemming voor de verzendende medewerker."
)
NO_SESSION = (
    "Goedgekeurd. Er is niets naar de klant gegaan. "
    "Versturen via ServiceHub vraagt een medewerkersessie. "
    "Die sessie staat niet in ~/.config/lokaal-auto/servicehub.session "
    "en de Chrome-tab van Claude en Cursor op poort 9222 is niet bruikbaar. "
    "MCP kan zoeken en lezen, maar geen klantantwoord versturen."
)

REMOTE_PHP = r"""<?php
require "/var/www/html/vendor/autoload.php";
$app = require "/var/www/html/bootstrap/app.php";
$app->make(Illuminate\Contracts\Console\Kernel::class)->bootstrap();

$channel = getenv("SH_CHANNEL") ?: "mail";
$limit = (int) (getenv("SH_LIMIT") ?: 12);
$limit = max(1, min($limit, 20));
$itemId = getenv("SH_ITEM_ID") ?: "";
$want = getenv("SH_WANT") ?: "list";

function sh_plain($text) {
    $text = trim(html_entity_decode(strip_tags((string) $text), ENT_QUOTES | ENT_HTML5, "UTF-8"));
    $text = preg_replace("/\s+/u", " ", $text) ?? $text;
    return $text;
}

function sh_cut($text, $n) {
    $text = sh_plain($text);
    if (mb_strlen($text) <= $n) {
        return $text;
    }
    return mb_substr($text, 0, $n);
}

$items = [];
$item = null;

if ($channel === "mail") {
    $query = App\Domain\Ticket\Models\TicketMessage::query()
        ->where("direction", "inbound")
        ->whereNull("whatsapp_chat_id")
        ->where("is_personal_note", false)
        ->orderByDesc("occurred_at");
    if ($want === "one") {
        $row = $query->where("id", $itemId)->first();
        if ($row) {
            $from = trim(((string) $row->from_name) . " " . ((string) $row->from_address));
            $body = sh_plain($row->body);
            $item = [
                "id" => (string) $row->id,
                "channel" => "mail",
                "ticket_id" => (string) $row->ticket_id,
                "subject" => (string) $row->subject,
                "from" => $from,
                "preview" => sh_cut($body, 180),
                "body" => sh_cut($body, 4000),
                "when" => (string) $row->occurred_at,
            ];
        }
    } else {
        foreach ($query->limit($limit)->get(["id", "ticket_id", "subject", "from_address", "from_name", "body", "occurred_at"]) as $row) {
            $from = trim(((string) $row->from_name) . " " . ((string) $row->from_address));
            $items[] = [
                "id" => (string) $row->id,
                "channel" => "mail",
                "ticket_id" => (string) $row->ticket_id,
                "subject" => (string) $row->subject,
                "from" => $from,
                "preview" => sh_cut($row->body, 180),
                "when" => (string) $row->occurred_at,
            ];
        }
    }
} elseif ($channel === "whatsapp") {
    $query = App\Domain\WhatsApp\Models\WhatsAppMessage::query()
        ->where("richting", "in")
        ->orderByDesc("tijd");
    if ($want === "one") {
        $row = $query->where("id", $itemId)->first();
        if ($row) {
            $body = sh_plain($row->tekst);
            $item = [
                "id" => (string) $row->id,
                "channel" => "whatsapp",
                "chat_id" => (string) $row->chat_id,
                "from" => trim(((string) $row->naam_afzender) . " " . ((string) $row->telefoon)),
                "preview" => sh_cut($body, 180),
                "body" => sh_cut($body, 4000),
                "when" => (string) $row->tijd,
            ];
        }
    } else {
        foreach ($query->limit($limit)->get(["id", "chat_id", "telefoon", "naam_afzender", "tekst", "tijd"]) as $row) {
            $items[] = [
                "id" => (string) $row->id,
                "channel" => "whatsapp",
                "chat_id" => (string) $row->chat_id,
                "from" => trim(((string) $row->naam_afzender) . " " . ((string) $row->telefoon)),
                "preview" => sh_cut($row->tekst, 180),
                "when" => (string) $row->tijd,
            ];
        }
    }
} elseif ($channel === "call") {
    $query = App\Domain\Telephony\Models\PhoneCall::query()
        ->where("direction", "inbound")
        ->orderByDesc("started_at");
    if ($want === "one") {
        $row = $query->where("id", $itemId)->first();
        if ($row) {
            $note = "";
            if ($row->ticket_id) {
                $msg = App\Domain\Ticket\Models\TicketMessage::query()
                    ->where("ticket_id", $row->ticket_id)
                    ->where("direction", "inbound")
                    ->orderByDesc("occurred_at")
                    ->first();
                if ($msg) {
                    $note = sh_cut($msg->body, 1200);
                }
            }
            $body = trim("Gesprek " . $row->direction . " " . $row->state . " op " . $row->started_at . " met " . $row->phone . ($note !== "" ? ". " . $note : ""));
            $item = [
                "id" => (string) $row->id,
                "channel" => "call",
                "ticket_id" => (string) ($row->ticket_id ?: ""),
                "from" => (string) $row->phone,
                "preview" => sh_cut($body, 180),
                "body" => sh_cut($body, 4000),
                "when" => (string) $row->started_at,
            ];
        }
    } else {
        foreach ($query->limit($limit)->get(["id", "phone", "direction", "state", "started_at", "ticket_id"]) as $row) {
            $preview = trim("Gesprek " . $row->state . " met " . $row->phone);
            $items[] = [
                "id" => (string) $row->id,
                "channel" => "call",
                "ticket_id" => (string) ($row->ticket_id ?: ""),
                "from" => (string) $row->phone,
                "preview" => sh_cut($preview, 180),
                "when" => (string) $row->started_at,
            ];
        }
    }
} else {
    echo json_encode(["ok" => false, "detail" => "Kies mail, WhatsApp of gesprek."], JSON_UNESCAPED_UNICODE);
    exit;
}

if ($want === "one") {
    echo json_encode(["ok" => (bool) $item, "item" => $item, "source" => "ServiceHub"], JSON_UNESCAPED_UNICODE);
} else {
    echo json_encode(["ok" => true, "items" => $items, "source" => "ServiceHub"], JSON_UNESCAPED_UNICODE);
}
"""


def drafts_path() -> Path:
    return home() / "servicehub-drafts.json"


def session_path() -> Path:
    return home() / "servicehub.session"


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


def _env_value(path: Path, key: str) -> str:
    if not path.is_file():
        return ""
    try:
        lines = path.read_text(encoding="utf-8").splitlines()
    except OSError:
        return ""
    for line in lines:
        text = line.strip()
        if not text or text.startswith("#") or "=" not in text:
            continue
        name, value = text.split("=", 1)
        if name.strip() == key:
            return value.strip().strip('"').strip("'")
    return ""


def _local_checkout_token(cfg: dict[str, Any] | None = None) -> str:
    data = cfg if isinstance(cfg, dict) else {}
    try:
        url = servicehub_url(str(data.get("servicehub_url") or DEFAULT_URL))
    except ValueError:
        return ""
    host = urlparse(url).hostname
    if host not in {"127.0.0.1", "localhost"}:
        return ""
    for path in LOCAL_TOKEN_FILES:
        token = _env_value(path, "MCP_TOKEN")
        if token:
            return token
    return ""


def token_from_settings(cfg: dict[str, Any] | None = None) -> str:
    env = os.environ.get("LOKAAL_AUTO_SERVICEHUB_TOKEN", "").strip()
    if env:
        return env
    data = cfg if isinstance(cfg, dict) else {}
    path = str(data.get("servicehub_token_file") or "").strip()
    if path:
        file = Path(path).expanduser()
        if file.is_file():
            return file.read_text(encoding="utf-8").strip()
    default_file = home() / "servicehub.token"
    if default_file.is_file():
        return default_file.read_text(encoding="utf-8").strip()
    return _local_checkout_token(data)


def session_from_settings(cfg: dict[str, Any] | None = None) -> str:
    data = cfg if isinstance(cfg, dict) else {}
    path = str(data.get("servicehub_session_file") or "").strip()
    file = Path(path).expanduser() if path else session_path()
    if not file.is_file():
        return ""
    return file.read_text(encoding="utf-8").strip()


def session_ready(cfg: dict[str, Any] | None = None) -> bool:
    if session_from_settings(cfg):
        return True
    from app import chrome_cdp

    return chrome_cdp.session_ready()


def ssh_enabled() -> bool:
    flag = os.environ.get("LOKAAL_AUTO_SERVICEHUB_SSH", "1").strip().lower()
    return flag not in {"0", "false", "no", "off"}


def ssh_ready() -> bool:
    return ssh_enabled() and SSH_KEY.is_file()


def ssh_host(cfg: dict[str, Any] | None = None) -> str:
    data = cfg if isinstance(cfg, dict) else {}
    host = str(data.get("servicehub_ssh_host") or "10.20.60.7").strip() or "10.20.60.7"
    if host not in SSH_HOSTS:
        raise ValueError("ServiceHub SSH-host is niet toegestaan.")
    return host


def auto_send_on(cfg: dict[str, Any] | None = None) -> bool:
    data = cfg if isinstance(cfg, dict) else {}
    return bool(data.get("servicehub_auto_send"))


def public_status(cfg: dict[str, Any]) -> dict[str, Any]:
    token = token_from_settings(cfg)
    auto = auto_send_on(cfg)
    session = session_ready(cfg)
    return {
        "url": str(cfg.get("servicehub_url") or DEFAULT_URL),
        "employee": str(cfg.get("servicehub_employee") or "mike@veenstrait.nl"),
        "persona": str(cfg.get("servicehub_persona") or "saskia"),
        "token_set": bool(token),
        "token_file": str(cfg.get("servicehub_token_file") or ""),
        "ssh_ready": ssh_ready(),
        "session_set": session,
        "auto_send": auto,
        "personas": list(PERSONAS.values()),
        "channels": [{"id": key, "name": label} for key, label in CHANNELS.items()],
        "source": "ServiceHub",
        "inbox": False,
        "needs_yes": not auto,
        "can_send": session,
    }


def _ssh(cfg: dict[str, Any], remote: str, stdin: str = "", timeout: int = 25) -> str:
    if not ssh_ready():
        raise RuntimeError(MISSING_READ)
    host = ssh_host(cfg)
    try:
        proc = subprocess.run(
            [
                "ssh",
                "-o",
                "BatchMode=yes",
                "-o",
                "ConnectTimeout=8",
                "-o",
                "IdentitiesOnly=yes",
                host,
                remote,
            ],
            input=stdin,
            text=True,
            capture_output=True,
            timeout=timeout,
            check=False,
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise RuntimeError("ServiceHub is via SSH niet bereikbaar.") from exc
    if proc.returncode != 0:
        raise RuntimeError("ServiceHub gaf via SSH geen bruikbaar antwoord.")
    return proc.stdout


def _ssh_mcp(cfg: dict[str, Any], method: str, params: dict[str, Any] | None = None) -> dict[str, Any]:
    payload = json.dumps({"jsonrpc": "2.0", "id": 1, "method": method, "params": params or {}})
    script = r"""
from pathlib import Path
import json, sys, urllib.request, urllib.error
vals = {}
for line in Path("/opt/servicehub/.env").read_text().splitlines():
    text = line.strip()
    if not text or text.startswith("#") or "=" not in text:
        continue
    key, value = text.split("=", 1)
    vals[key] = value.strip().strip('"').strip("'")
token = vals.get("MCP_TOKEN") or ""
payload = sys.stdin.read().encode()
req = urllib.request.Request(
    "http://10.20.60.7:8080/api/mcp",
    data=payload,
    method="POST",
    headers={
        "Content-Type": "application/json",
        "Accept": "application/json",
        "Authorization": "Bearer " + token,
    },
)
try:
    with urllib.request.urlopen(req, timeout=15) as res:
        sys.stdout.write(res.read().decode())
except urllib.error.HTTPError as exc:
    sys.stdout.write(json.dumps({"error": {"message": "MCP " + str(exc.code)}}))
except Exception:
    sys.stdout.write(json.dumps({"error": {"message": "MCP onbereikbaar"}}))
"""
    encoded = base64.b64encode(script.encode()).decode()
    remote = "python3 -c \"import base64; exec(base64.b64decode('" + encoded + "').decode())\""
    raw = _ssh(cfg, remote, stdin=payload, timeout=25)
    try:
        data = json.loads(raw or "{}")
    except json.JSONDecodeError as exc:
        raise RuntimeError("ServiceHub gaf geen JSON terug.") from exc
    if not isinstance(data, dict):
        raise RuntimeError("ServiceHub gaf geen bruikbaar antwoord.")
    if data.get("error"):
        message = data["error"].get("message") if isinstance(data["error"], dict) else "MCP-fout"
        raise RuntimeError(str(message or "MCP-fout"))
    result = data.get("result")
    return result if isinstance(result, dict) else {}


def _http_mcp(cfg: dict[str, Any], method: str, params: dict[str, Any] | None = None) -> dict[str, Any]:
    token = token_from_settings(cfg)
    if not token:
        raise RuntimeError(MISSING_READ)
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


def _mcp(cfg: dict[str, Any], method: str, params: dict[str, Any] | None = None) -> dict[str, Any]:
    token = token_from_settings(cfg)
    http_error = ""
    if token:
        try:
            return _http_mcp(cfg, method, params)
        except RuntimeError as exc:
            http_error = str(exc)
    if ssh_ready() and _production_url(cfg):
        return _ssh_mcp(cfg, method, params)
    if http_error:
        raise RuntimeError(http_error)
    raise RuntimeError(MISSING_READ)


def _production_url(cfg: dict[str, Any]) -> bool:
    try:
        host = urlparse(servicehub_url(str(cfg.get("servicehub_url") or DEFAULT_URL))).hostname
    except ValueError:
        return False
    return host == "servicehub.vitwerkplek.nl"


def _ssh_read(cfg: dict[str, Any], channel_id: str, want: str, item_id: str = "", limit: int = 12) -> dict[str, Any]:
    if item_id and not ITEM_ID.match(item_id):
        raise ValueError("Ongeldig ServiceHub-bericht.")
    env = {
        "SH_CHANNEL": channel_id,
        "SH_WANT": want,
        "SH_ITEM_ID": item_id,
        "SH_LIMIT": str(max(1, min(int(limit), 20))),
    }
    remote = (
        "docker exec -i "
        + " ".join(f"-e {key}={value}" for key, value in env.items())
        + " vit-servicehub-app php"
    )
    raw = _ssh(cfg, remote, stdin=REMOTE_PHP, timeout=30)
    try:
        data = json.loads(raw or "{}")
    except json.JSONDecodeError as exc:
        raise RuntimeError("ServiceHub gaf geen berichtenlijst terug.") from exc
    if not isinstance(data, dict) or not data.get("ok"):
        raise RuntimeError(str((data or {}).get("detail") or "ServiceHub-bericht niet gevonden."))
    return data


def _tool_text(result: dict[str, Any]) -> str:
    parts = []
    for item in result.get("content") or []:
        if isinstance(item, dict) and item.get("type") == "text":
            parts.append(str(item.get("text") or ""))
    return "\n".join(parts).strip()


def check(cfg: dict[str, Any]) -> dict[str, Any]:
    status = public_status(cfg)
    tools: list[str] = []
    mcp_ok = False
    detail = ""
    try:
        listed = _mcp(cfg, "tools/list")
        tools = [str(item.get("name") or "") for item in listed.get("tools") or [] if isinstance(item, dict)]
        mcp_ok = True
    except RuntimeError as exc:
        detail = str(exc)
    readable = False
    if ssh_ready() and _production_url(cfg):
        try:
            listed_mail = _ssh_read(cfg, "mail", "list", limit=1)
            readable = bool(listed_mail.get("ok"))
        except RuntimeError as exc:
            if not detail:
                detail = str(exc)
    status["tools"] = [name for name in tools if name]
    status["ok"] = mcp_ok or readable
    status["readable"] = readable or mcp_ok
    if status["ok"]:
        if readable:
            status["detail"] = (
                "ServiceHub is leesbaar. Mail, WhatsApp en gesprekken komen uit ServiceHub zelf. "
                "Versturen blijft dicht tot er een medewerkersessie is."
            )
        else:
            status["detail"] = "ServiceHub MCP is bereikbaar. Inbox, WhatsApp en gesprekken blijven in ServiceHub."
    else:
        status["detail"] = detail or MISSING_READ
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


def list_messages(cfg: dict[str, Any], channel_name: str, limit: int = 12) -> dict[str, Any]:
    channel_id = channel(channel_name)
    if ssh_ready() and _production_url(cfg):
        data = _ssh_read(cfg, channel_id, "list", limit=limit)
        return {
            "ok": True,
            "channel": channel_id,
            "source": "ServiceHub",
            "items": data.get("items") or [],
        }
    raise RuntimeError(
        "Mail, WhatsApp en gesprekken lezen vraagt ServiceHub zelf. "
        "Op deze Mac ontbreekt daarvoor de productie-leestoegang, of het ServiceHub-adres is niet productie."
    )


def get_message(cfg: dict[str, Any], channel_name: str, item_id: str) -> dict[str, Any]:
    channel_id = channel(channel_name)
    if not ITEM_ID.match(str(item_id or "")):
        raise ValueError("Ongeldig ServiceHub-bericht.")
    if ssh_ready() and _production_url(cfg):
        data = _ssh_read(cfg, channel_id, "one", item_id=item_id)
        item = data.get("item")
        if not isinstance(item, dict):
            raise RuntimeError("ServiceHub-bericht niet gevonden.")
        return item
    raise RuntimeError("Dit ServiceHub-bericht kan niet worden gelezen.")


def _incoming_from_item(item: dict[str, Any]) -> str:
    parts = []
    if item.get("subject"):
        parts.append(str(item["subject"]))
    if item.get("from"):
        parts.append(str(item["from"]))
    body = str(item.get("body") or item.get("preview") or "").strip()
    if body:
        parts.append(body)
    return "\n".join(parts).strip()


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
    source_id: str = "",
) -> dict[str, Any]:
    who = persona(persona_name)
    channel_id = channel(channel_name)
    source_item: dict[str, Any] = {}
    source = (incoming or "").strip()
    if source_id:
        source_item = get_message(cfg, channel_id, source_id)
        if not source:
            source = _incoming_from_item(source_item)
        if not subject:
            subject = str(source_item.get("subject") or "")
    if not source:
        raise ValueError("Haal eerst een bericht uit ServiceHub, of plak het klantbericht.")
    split = split_customer(source)
    cleaned, report = prepare([{"role": "user", "content": split["customer"]}])
    context: dict[str, Any] = {"status": "niet_opgevraagd"}
    search_text = ""
    can_lookup = lookup and (bool(token_from_settings(cfg)) or (ssh_ready() and _production_url(cfg)))
    if can_lookup:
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
        "source_id": str(source_item.get("id") or source_id or ""),
        "ticket_id": str(source_item.get("ticket_id") or ""),
        "chat_id": str(source_item.get("chat_id") or ""),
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


def _csrf_and_cookies(cfg: dict[str, Any], session: str) -> tuple[str, str]:
    url = servicehub_url(str(cfg.get("servicehub_url") or DEFAULT_URL))
    headers = {"Accept": "text/html", "Cookie": "vit-servicehub-session=" + session}
    try:
        response = httpx.get(url + "/login", headers=headers, timeout=15.0, follow_redirects=True)
    except httpx.HTTPError as exc:
        raise RuntimeError("ServiceHub is niet bereikbaar.") from exc
    token = ""
    match = re.search(r'name="csrf-token" content="([^"]+)"', response.text or "")
    if match:
        token = match.group(1)
    cookies = response.headers.get("set-cookie") or ""
    cookie = "vit-servicehub-session=" + session
    xsrf = ""
    for part in cookies.split(","):
        if "XSRF-TOKEN=" in part:
            xsrf = part.split("XSRF-TOKEN=", 1)[1].split(";", 1)[0]
    if xsrf:
        cookie += "; XSRF-TOKEN=" + xsrf
    return token, cookie


def _post_servicehub(cfg: dict[str, Any], path: str, payload: dict[str, Any], session: str) -> httpx.Response:
    if session:
        token, cookie = _csrf_and_cookies(cfg, session)
        url = servicehub_url(str(cfg.get("servicehub_url") or DEFAULT_URL)) + path
        headers = {
            "Accept": "application/json",
            "Cookie": cookie,
            "X-Requested-With": "XMLHttpRequest",
        }
        if token:
            headers["X-CSRF-TOKEN"] = token
        try:
            return httpx.post(url, data=payload, headers=headers, timeout=20.0, follow_redirects=False)
        except httpx.HTTPError as exc:
            raise RuntimeError("ServiceHub is niet bereikbaar.") from exc
    from app import chrome_cdp

    class Reply:
        def __init__(self, status_code: int):
            self.status_code = status_code

    try:
        return Reply(chrome_cdp.post_form(path, payload))  # type: ignore[return-value]
    except Exception as exc:
        raise RuntimeError("ServiceHub-tab is niet bereikbaar.") from exc


def _try_send(item: dict[str, Any], cfg: dict[str, Any]) -> dict[str, Any]:
    who = persona(str(item.get("persona") or "saskia"))
    if who["id"] == "rick" or not who.get("servicehub_identity"):
        item["sent"] = False
        item["detail"] = "Goedgekeurd. Er is niets naar de klant gegaan. " + RICK_SEND
        return item
    session = session_from_settings(cfg)
    if not session and not session_ready(cfg):
        item["sent"] = False
        item["detail"] = NO_SESSION
        return item
    channel_id = str(item.get("channel") or "mail")
    identity = who.get("servicehub_identity") or "saskia"
    body = str(item.get("draft") or "")
    try:
        if channel_id == "whatsapp":
            ticket_id = str(item.get("ticket_id") or "")
            chat_id = str(item.get("chat_id") or "")
            if ticket_id:
                response = _post_servicehub(
                    cfg,
                    f"/tickets/{ticket_id}/whatsapp/antwoord",
                    {"body": body, "signature_mode": identity, "context_id": chat_id, "send_key": uuid.uuid4().hex},
                    session,
                )
            elif chat_id:
                response = _post_servicehub(
                    cfg,
                    f"/whatsapp/api/accounts/default/send",
                    {"tekst": body, "chat": chat_id, "signature_mode": identity},
                    session,
                )
            else:
                item["sent"] = False
                item["detail"] = "Goedgekeurd. Er is niets naar de klant gegaan. Dit WhatsApp-bericht heeft geen chat of ticket om op te antwoorden."
                return item
        elif channel_id == "mail":
            ticket_id = str(item.get("ticket_id") or "")
            if not ticket_id:
                item["sent"] = False
                item["detail"] = "Goedgekeurd. Er is niets naar de klant gegaan. Dit mailbericht heeft geen ticket om op te antwoorden."
                return item
            response = _post_servicehub(
                cfg,
                f"/tickets/{ticket_id}/antwoord",
                {"body": body, "signature_mode": identity},
                session,
            )
        else:
            item["sent"] = False
            item["detail"] = "Goedgekeurd. Er is niets naar de klant gegaan. Een gesprek wordt niet teruggebeld vanuit deze app."
            return item
    except RuntimeError as exc:
        item["sent"] = False
        item["detail"] = "Goedgekeurd. Er is niets naar de klant gegaan. " + str(exc)
        return item
    if response.status_code in {401, 403, 419} or response.status_code >= 400:
        item["sent"] = False
        item["detail"] = (
            "Goedgekeurd. Er is niets naar de klant gegaan. "
            "ServiceHub weigerde het versturen. Controleer de medewerkersessie en de schrijfrechten."
        )
        return item
    item["sent"] = True
    item["detail"] = "Verstuurd via ServiceHub."
    return item


def send(draft_id: str, cfg: dict[str, Any] | None = None) -> dict[str, Any]:
    data = cfg if isinstance(cfg, dict) else {}
    auto = auto_send_on(data)
    items = _load_drafts()
    for item in items:
        if item.get("id") != draft_id:
            continue
        item["sent"] = False
        item["auto_send"] = auto
        if not auto and not item.get("approved"):
            _save_drafts(items)
            raise ValueError("Eerst de klanttekst laten zien en een expliciet ja vragen. Er is niets verstuurd.")
        result = _try_send(item, data)
        if auto and not result.get("sent"):
            result["detail"] = "Automatisch versturen staat aan, maar " + str(result.get("detail") or "er is niets naar de klant gegaan.")
        _save_drafts(items)
        return result
    raise ValueError("Concept niet gevonden.")
