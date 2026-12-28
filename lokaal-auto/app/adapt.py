"""De tool past zich aan als de gebruiker iets aangeeft of mist."""

from __future__ import annotations

import os
from pathlib import Path
from typing import Any

from app.paths import home

LIMIT = 8000
NOTE_MARKERS = (
    "ik mis",
    "er ontbreekt",
    "dit ontbreekt",
    "dat ontbreekt",
    "pas jezelf aan",
    "pas de tool aan",
    "pas de app aan",
    "pas de app zelf aan",
    "pas de tool zelf aan",
    "pas je aan",
    "voortaan",
    "vanaf nu",
    "dit klopt niet",
    "zo moet het niet",
    "verander dit",
    "pas dit aan",
)
CODE_MARKERS = (
    "pas de app",
    "pas de tool",
    "pas jezelf aan",
    "eigen bestanden",
    "programmacode",
    "zelf/",
)
PROTECTED = {"app/privacy.py"}
ALLOWED_ROOTS = ("app", "web", "bundled-skills")


def _path() -> Path:
    return home() / "aanpassingen.md"


def text() -> str:
    path = _path()
    if not path.is_file():
        return ""
    return path.read_text(encoding="utf-8")


def write(body: str) -> str:
    clean = (body or "").strip()[:LIMIT]
    _path().write_text(clean + ("\n" if clean else ""), encoding="utf-8")
    return text()


def wants(message: str) -> bool:
    low = (message or "").lower()
    return any(marker in low for marker in NOTE_MARKERS)


def wants_code(message: str) -> bool:
    low = (message or "").lower()
    if not wants(message) and "zelf/" not in low:
        return False
    return any(marker in low for marker in CODE_MARKERS)


def prompt_block() -> str:
    body = text().strip()
    if not body:
        return ""
    return "Aanpassingen van de gebruiker. Volg deze voortaan:\n" + body[-4000:]


def as_rule(message: str) -> str:
    clean = " ".join((message or "").split())
    low = clean.lower()
    if "ik mis" in low:
        rest = clean[low.index("ik mis") + 6 :].strip(" .")
        return "Werkregel: dit moet er zijn: " + rest
    if low.startswith("voortaan") or low.startswith("vanaf nu"):
        return "Werkregel: " + clean
    if any(marker in low for marker in ("dit klopt niet", "zo moet het niet", "pas dit aan", "verander dit", "dit ontbreekt", "dat ontbreekt", "er ontbreekt")):
        return "Werkregel: pas dit aan: " + clean
    return "Werkregel: " + clean


def remember(message: str, *, customer: bool = False, incognito: bool = False) -> str:
    if customer or incognito:
        return "Klantwerk en een gesprek zonder geschiedenis passen de tool niet aan."
    from app.privacy import prepare

    cleaned, report = prepare([{"role": "user", "content": message}])
    line = as_rule(cleaned[0].get("content") or "")[:500]
    if line == "Werkregel:":
        return "Niets om aan te passen."
    previous = text().strip()
    entry = "- " + line
    if entry not in previous:
        write((previous + "\n" + entry).strip())
    note = "Ik pas me hierop aan: " + line
    if report.get("redacted"):
        note += " Klantgegevens zijn daarbij weggelaten."
    return note


def apply_from_chat(chat: dict[str, Any], message: str, *, customer: bool, allow_changes: bool) -> str:
    if chat.get("role") in {"leider", "sub"}:
        return ""
    if not wants(message) and not wants_code(message):
        return ""
    note = remember(message, customer=customer or bool(chat.get("customer")), incognito=bool(chat.get("incognito")))
    if customer or chat.get("customer") or chat.get("incognito"):
        return note
    if wants_code(message) and not allow_changes:
        note += " Zet Wijzigingen toestaan aan als ik de app zelf moet aanpassen."
    elif wants_code(message) and allow_changes:
        note += " Ik mag de eigen app-bestanden nu aanpassen. Herlaad de pagina na een schermwijziging. Start de app opnieuw als de programmacode is gewijzigd."
    return note


def app_root() -> Path:
    raw = os.environ.get("LOKAAL_AUTO_APP", "").strip()
    if raw:
        return Path(raw).expanduser().resolve()
    return Path(__file__).resolve().parents[1]


def self_help(allow_changes: bool) -> str:
    mode = "Je mag bestanden onder zelf/ wijzigen." if allow_changes else "Je mag zelf/ alleen lezen. Schrijven wacht op Wijzigingen toestaan."
    return (
        "Dit gaat over de app zelf. Lees en wijzig alleen paden die beginnen met zelf/, bijvoorbeeld zelf/web/index.html. "
        + mode
        + " Het privacyfilter blijft zoals het is."
    )


def _self_path(raw: str) -> Path:
    clean = (raw or "").strip()
    if clean.startswith("zelf/"):
        clean = clean[5:]
    clean = clean.lstrip("/")
    root = app_root()
    target = (root / clean).resolve()
    if target != root and root not in target.parents:
        raise RuntimeError("Dat pad ligt buiten de app.")
    relative = target.relative_to(root).as_posix()
    if relative in PROTECTED or relative.startswith("app/privacy.py"):
        raise RuntimeError("Het privacyfilter blijft zoals het is.")
    if not any(relative == name or relative.startswith(name + "/") for name in ALLOWED_ROOTS):
        raise RuntimeError("Alleen app, web en bundled-skills mogen worden aangepast.")
    return target


def run_self_tool(name: str, payload: dict[str, Any]) -> str:
    if name == "list_files":
        folder = _self_path(str(payload.get("path") or "zelf/."))
        if not folder.is_dir():
            return "Geen map."
        names = sorted(item.name + ("/" if item.is_dir() else "") for item in folder.iterdir())
        return "\n".join(names[:200]) or "Leeg."
    if name == "read_file":
        path = _self_path(str(payload.get("path") or ""))
        if not path.is_file():
            return "Bestand niet gevonden."
        return path.read_text(encoding="utf-8", errors="replace")[:12000]
    if name == "search":
        query = str(payload.get("query") or "").strip().lower()
        if not query:
            return "Geen zoekterm."
        hits = []
        root = app_root()
        for folder in ALLOWED_ROOTS:
            base = root / folder
            if not base.exists():
                continue
            for path in base.rglob("*"):
                if not path.is_file() or path.stat().st_size > 400_000:
                    continue
                try:
                    body = path.read_text(encoding="utf-8", errors="ignore")
                except OSError:
                    continue
                if query in body.lower():
                    hits.append("zelf/" + path.relative_to(root).as_posix())
                if len(hits) >= 30:
                    return "\n".join(hits)
        return "\n".join(hits) or "Niets gevonden."
    if name == "write_file":
        path = _self_path(str(payload.get("path") or ""))
        if not os.access(path.parent if path.parent.exists() else app_root(), os.W_OK):
            raise RuntimeError("De app-map is niet schrijfbaar.")
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(str(payload.get("content") or ""), encoding="utf-8")
        return "Geschreven: zelf/" + path.relative_to(app_root()).as_posix()
    return f"Onbekende tool: {name}"
