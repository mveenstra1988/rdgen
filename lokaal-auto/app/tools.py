from __future__ import annotations

import json
import os
import re
import subprocess
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Any

TOOL_RE = re.compile(r"^TOOL\s+([a-z_]+)\s+(\{.*\})\s*$", re.M)

TOOL_HELP = """
Je kunt bestanden in de werkmap gebruiken. Zet een tool op een eigen regel, precies zo:
TOOL list_files {"path":"."}
TOOL read_file {"path":"README.md"}
TOOL search {"query":"zoekterm"}
TOOL web_search {"query":"zoekterm"}
TOOL write_file {"path":"nieuw.txt","content":"tekst"}
TOOL run {"command":"pytest -q"}
TOOL terminal {"command":"pwd"}
TOOL mcp_list {}
TOOL mcp_tools {"server":"lokaal-model"}
TOOL mcp_call {"server":"lokaal-model","tool":"naam","arguments":{}}
TOOL ssh {"host":"pve","command":"hostname"}
TOOL vit_lijst {}
TOOL vit_status {"systeem":"directadmin"}
TOOL vit_zoek {"systeem":"kluis","query":"zoekterm"}
TOOL vit_werk {"systeem":"remote","actie":"lijst","query":""}
TOOL chrome_lijst {}
TOOL chrome_lees {"tab":"servicehub"}
TOOL chrome_open {"url":"https://beheer.veenstrait.nl"}
TOOL remember {"text":"wat onthouden moet worden"}
TOOL kennis_zoek {"query":"zoekterm"}
Na de tooluitslag ga je verder. Als je klaar bent, antwoord je zonder TOOL-regel.
Blijf binnen de werkmap. Gebruik geen sudo. MCP, SSH en terminal gebruiken de bestaande koppelingen op deze Mac.
Chrome gebruikt de bestaande sessie op poort 9222. Verstuur geen klantbericht. Auto-versturen blijft uit.
VIT-systemen: DirectAdmin, Sitebeheer, VIT Kluis, VIT Remote Manager en de andere bekende systemen. Toon nooit een wachtwoord. Wijzig nooit een wachtwoord.
Lezen mag. Elke schrijvende tool, ook MCP, wacht op jouw ja. Zet zelf geen ja in de toolregel.
""".strip()


def workspace_root(raw: str) -> Path:
    path = Path(raw).expanduser().resolve()
    if not path.is_dir():
        raise RuntimeError("Kies eerst een bestaande werkmap.")
    return path


def _inside(root: Path, raw: str) -> Path:
    target = (root / raw).resolve() if not os.path.isabs(raw) else Path(raw).resolve()
    if target != root and root not in target.parents:
        raise RuntimeError("Dat pad ligt buiten de werkmap.")
    return target


def parse_tools(text: str) -> list[tuple[str, dict[str, Any]]]:
    found = []
    for match in TOOL_RE.finditer(text or ""):
        try:
            payload = json.loads(match.group(2))
        except json.JSONDecodeError:
            continue
        if isinstance(payload, dict):
            found.append((match.group(1), payload))
    return found


def run_tool(root: Path, name: str, payload: dict[str, Any]) -> str:
    if name == "list_files":
        folder = _inside(root, str(payload.get("path") or "."))
        if not folder.is_dir():
            return "Geen map."
        names = sorted(p.name + ("/" if p.is_dir() else "") for p in folder.iterdir())
        return "\n".join(names[:200]) or "Leeg."
    if name == "read_file":
        path = _inside(root, str(payload.get("path") or ""))
        if not path.is_file():
            return "Bestand niet gevonden."
        text = path.read_text(encoding="utf-8", errors="replace")
        from app.bouw import redact_secrets

        return redact_secrets(path, text)[:12000]
    if name == "search":
        query = str(payload.get("query") or "").strip()
        if not query:
            return "Geen zoekterm."
        hits = []
        for path in root.rglob("*"):
            if not path.is_file() or path.stat().st_size > 400_000:
                continue
            try:
                text = path.read_text(encoding="utf-8", errors="ignore")
            except OSError:
                continue
            if query.lower() in text.lower():
                hits.append(str(path.relative_to(root)))
            if len(hits) >= 30:
                break
        return "\n".join(hits) or "Niets gevonden."
    if name == "write_file":
        path = _inside(root, str(payload.get("path") or ""))
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(str(payload.get("content") or ""), encoding="utf-8")
        return f"Geschreven: {path.relative_to(root)}"
    if name == "web_search":
        return web_search(str(payload.get("query") or ""))
    if name == "kennis_zoek":
        from app import kennis, settings as settings_mod

        data = kennis.zoek(
            str(payload.get("query") or ""),
            project_id=str(payload.get("project_id") or ""),
            folder=str(payload.get("map") or settings_mod.load().get("workspace") or ""),
        )
        hits = data.get("hits") or []
        if not hits:
            return str(data.get("detail") or "Niets gevonden.")
        return "\n".join(f"{item['pad']}: {item['passage']}" for item in hits)
    if name == "remember":
        return remember(str(payload.get("text") or ""), customer=bool(payload.get("customer")))
    if name in {"run", "terminal"}:
        command = str(payload.get("command") or "").strip()
        if not command or command.startswith("sudo") or " sudo " in command:
            return "Dit commando mag niet."
        proc = subprocess.run(
            command,
            shell=True,
            cwd=root,
            capture_output=True,
            text=True,
            timeout=40,
        )
        out = ((proc.stdout or "") + "\n" + (proc.stderr or "")).strip()
        from app.bouw import note

        note(f"$ {command}\nexit {proc.returncode}")
        return f"exit {proc.returncode}\n{out[:8000]}"
    if name in {"vit_lijst", "vit_status", "vit_zoek", "vit_werk"}:
        from app import vit_systemen

        try:
            if name == "vit_lijst":
                return vit_systemen.summary()
            if name == "vit_status":
                data = vit_systemen.status(str(payload.get("systeem") or payload.get("system") or ""))
                return json.dumps(data, ensure_ascii=False)[:8000]
            if name == "vit_zoek":
                data = vit_systemen.search(
                    str(payload.get("systeem") or payload.get("system") or ""),
                    str(payload.get("query") or ""),
                )
                return json.dumps(data, ensure_ascii=False)[:8000]
            data = vit_systemen.work(
                str(payload.get("systeem") or payload.get("system") or ""),
                str(payload.get("actie") or payload.get("action") or "status"),
                str(payload.get("query") or ""),
                yes=bool(payload.get("ja") or payload.get("yes")),
            )
            return json.dumps(data, ensure_ascii=False)[:8000]
        except RuntimeError as exc:
            return str(exc)
    if name in {"mcp_list", "mcp_tools", "mcp_call", "ssh"}:
        from app import koppelingen, settings as settings_mod

        workspace = str(settings_mod.load().get("workspace") or root)
        try:
            if name == "mcp_list":
                items = koppelingen.mcp_servers(workspace)
                return "\n".join(f"{item['source']}: {item['name']}" for item in items) or "Geen MCP-servers."
            if name == "mcp_tools":
                data = koppelingen.mcp_tools(str(payload.get("server") or ""), workspace)
                names = [str(item.get("name") or "") for item in data.get("tools") or []]
                return "\n".join(names) or "Geen tools."
            if name == "mcp_call":
                args = payload.get("arguments") if isinstance(payload.get("arguments"), dict) else {}
                data = koppelingen.mcp_call(
                    str(payload.get("server") or ""),
                    str(payload.get("tool") or ""),
                    args,
                    workspace,
                )
                return str(data.get("text") or "")
            data = koppelingen.ssh_run(str(payload.get("host") or ""), str(payload.get("command") or ""))
            return f"exit {data.get('exit')}\n{data.get('text') or ''}"
        except RuntimeError as exc:
            return str(exc)
    if name in {"chrome_lijst", "chrome_lees", "chrome_open"}:
        from app import chrome_control

        try:
            if name == "chrome_lijst":
                data = chrome_control.pages()
                return json.dumps(data, ensure_ascii=False)[:8000]
            if name == "chrome_lees":
                data = chrome_control.read_page(str(payload.get("tab") or payload.get("query") or ""))
                return json.dumps(data, ensure_ascii=False)[:8000]
            if chrome_control.blocked_send(str(payload.get("url") or ""), "open"):
                return "Een klantbericht versturen vraagt eerst ja in ServiceHub. Auto blijft uit."
            data = chrome_control.open_url(str(payload.get("url") or ""))
            return json.dumps(data, ensure_ascii=False)[:8000]
        except RuntimeError as exc:
            return str(exc)
    return f"Onbekende tool: {name}"


def web_search(query: str) -> str:
    query = query.strip()
    if not query:
        return "Geen zoekterm."
    from app.privacy import prepare

    cleaned, _report = prepare([{"role": "user", "content": query}])
    query = cleaned[0]["content"]
    from app.zoekbron import searx_search, searx_status

    lines = searx_search(query)
    bron = "SearXNG" if lines else ""
    if not lines:
        lines = _duckduckgo(query) or _wikipedia(query)
        bron = "bestaande zoekroute"
    if not lines:
        return "Niets gevonden."
    kop = "Bronnen (" + bron + "):"
    if not searx_status().get("aanwezig") and bron != "SearXNG":
        kop += " SearXNG is niet geinstalleerd."
    return kop + "\n" + "\n".join(lines)


def _duckduckgo(query: str) -> list[str]:
    url = "https://html.duckduckgo.com/html/?" + urllib.parse.urlencode({"q": query})
    try:
        proc = subprocess.run(
            ["curl", "-sL", "-A", "Mozilla/5.0", "--max-time", "8", url],
            capture_output=True,
            text=True,
            timeout=10,
        )
    except Exception:
        return []
    html = proc.stdout or ""
    hits = re.findall(r'class="result__a" href="([^"]+)"[^>]*>(.*?)</a>', html, re.S)
    lines = []
    for href, title in hits[:6]:
        parsed = urllib.parse.urlparse(href)
        target = urllib.parse.parse_qs(parsed.query).get("uddg", [href])[0]
        clean = re.sub(r"<[^>]+>", "", title)
        lines.append(f"{clean.strip()} {urllib.parse.unquote(target)}")
    return lines


def _wikipedia(query: str) -> list[str]:
    url = "https://nl.wikipedia.org/w/api.php?" + urllib.parse.urlencode(
        {"action": "opensearch", "limit": 5, "namespace": 0, "format": "json", "search": query}
    )
    req = urllib.request.Request(url, headers={"User-Agent": "VIT-AI-system/0.6"})
    try:
        with urllib.request.urlopen(req, timeout=8) as res:
            data = json.loads(res.read().decode("utf-8", "replace"))
    except Exception:
        return []
    titles = data[1] if isinstance(data, list) and len(data) > 3 else []
    links = data[3] if isinstance(data, list) and len(data) > 3 else []
    return [f"{title} {link}" for title, link in zip(titles, links)]


def remember(text: str, *, customer: bool = False) -> str:
    if customer:
        return "Klantwerk gaat niet naar het algemene geheugen."
    from app.paths import home

    text = text.strip()
    if not text:
        return "Niets om te onthouden."
    path = home() / "memory.md"
    previous = path.read_text(encoding="utf-8") if path.is_file() else ""
    path.write_text((previous + "- " + text + "\n")[-8000:], encoding="utf-8")
    return "Onthouden."


def memory_text() -> str:
    from app.paths import home

    path = home() / "memory.md"
    if not path.is_file():
        return ""
    return path.read_text(encoding="utf-8")[:4000]


def memory_write(text: str) -> str:
    from app.paths import home

    path = home() / "memory.md"
    clean = (text or "").strip()
    try:
        from app.koppelingen import redact

        clean = redact(clean)
    except Exception:
        pass
    path.write_text(clean[:8000] + ("\n" if clean else ""), encoding="utf-8")
    return "Geheugen bewaard."


def memory_clear() -> str:
    from app.paths import home

    path = home() / "memory.md"
    if path.is_file():
        path.write_text("", encoding="utf-8")
    return "Geheugen geleegd."
