"""Lokaal ontwerpvenster. HTML en CSS blijven op de Mac. Geen share-link, geen cloudsleutel."""

from __future__ import annotations

import re
import uuid
from pathlib import Path
from typing import Any

from app.paths import home

SOORTEN = {"pagina", "deck", "prototype"}


def _root() -> Path:
    path = home() / "ontwerp"
    path.mkdir(parents=True, exist_ok=True)
    return path


def _safe_id(raw: str) -> str:
    clean = re.sub(r"[^a-f0-9]", "", (raw or "").lower())
    if len(clean) < 8:
        raise RuntimeError("Onbekend ontwerp.")
    return clean[:16]


def extract_html(text: str) -> str:
    raw = text or ""
    fence = re.search(r"```(?:html)?\s*([\s\S]*?)```", raw, re.I)
    if fence:
        raw = fence.group(1)
    if "<html" in raw.lower() or "<!doctype" in raw.lower() or "<section" in raw.lower() or "<body" in raw.lower():
        return raw.strip()
    raise RuntimeError("Het model gaf geen HTML terug.")


def save_html(html: str, titel: str = "") -> dict[str, Any]:
    design_id = uuid.uuid4().hex[:12]
    folder = _root() / design_id
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / "index.html"
    path.write_text(html, encoding="utf-8")
    return {
        "id": design_id,
        "titel": (titel or "Ontwerp")[:80],
        "preview": f"/ontwerp/{design_id}/index.html",
        "pad": str(path),
    }


def file_path(design_id: str, name: str = "index.html") -> Path:
    clean = _safe_id(design_id)
    if name != "index.html":
        raise RuntimeError("Alleen de lokale preview.")
    path = (_root() / clean / "index.html").resolve()
    root = _root().resolve()
    if root not in path.parents:
        raise RuntimeError("Pad buiten het ontwerp.")
    if not path.is_file():
        raise RuntimeError("Ontwerp niet gevonden.")
    return path


def prompt_for(beschrijving: str, soort: str) -> str:
    kind = soort if soort in SOORTEN else "pagina"
    vorm = {
        "pagina": "een webpagina",
        "deck": "een presentatie van een paar dia's in een HTML-pagina",
        "prototype": "een klikbaar prototype in een HTML-pagina",
    }[kind]
    return (
        "Maak "
        + vorm
        + " als een enkel HTML-bestand met CSS in hetzelfde bestand. "
        "Geen externe lettertypen, geen CDN, geen scripts naar internet, geen share-link. "
        "Antwoord alleen met de HTML.\n\n"
        + beschrijving.strip()
    )


async def bouw(beschrijving: str, soort: str = "pagina") -> dict[str, Any]:
    text = (beschrijving or "").strip()
    if len(text) < 8:
        raise RuntimeError("Beschrijf eerst de pagina, het deck of het prototype.")
    from app import providers, router
    from app.engine import _collect
    from app.privacy import prepare, restore

    models = await providers.catalog(force=True)
    from app import start

    chosen = start.current()["model"]
    pinned = chosen if any(item.get("id") == chosen for item in models) else None
    decision = router.plan(text, models, None, pinned)
    history = [
        {
            "role": "system",
            "content": "Je bouwt lokale HTML en CSS. Geen uitleg buiten het bestand.",
        },
        {"role": "user", "content": prompt_for(text, soort)},
    ]
    history, privacy = prepare(history)
    draft = restore(await _collect(decision["model"], history), privacy.get("scrambler"))
    html = extract_html(draft)
    saved = save_html(html, text[:48])
    saved["model"] = decision["model"].get("label") or ""
    saved["privacy"] = privacy.get("redacted") or []
    return saved
