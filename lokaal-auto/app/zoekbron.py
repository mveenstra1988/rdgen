"""Zoeken met bronnen. Lokale SearXNG als die draait, anders de bestaande zoekroute. Geen zoeksleutel."""

from __future__ import annotations

import json
import urllib.parse
import urllib.request

SEARX = "http://127.0.0.1:8080/search"


def searx_status() -> dict[str, str | bool]:
    try:
        req = urllib.request.Request(
            SEARX + "?" + urllib.parse.urlencode({"q": "vit", "format": "json"}),
            headers={"User-Agent": "VIT-AI-system/0.6"},
        )
        with urllib.request.urlopen(req, timeout=1.5) as res:
            if res.status == 200:
                return {"aanwezig": True, "detail": "Lokale SearXNG is bereikbaar."}
    except Exception:
        pass
    return {
        "aanwezig": False,
        "detail": "SearXNG is niet geinstalleerd of draait niet. De bestaande zoekroute blijft.",
    }


def searx_search(query: str) -> list[str]:
    status = searx_status()
    if not status.get("aanwezig"):
        return []
    url = SEARX + "?" + urllib.parse.urlencode({"q": query, "format": "json", "language": "nl"})
    req = urllib.request.Request(url, headers={"User-Agent": "VIT-AI-system/0.6"})
    try:
        with urllib.request.urlopen(req, timeout=8) as res:
            data = json.loads(res.read().decode("utf-8", "replace"))
    except Exception:
        return []
    lines = []
    for item in data.get("results") or []:
        if not isinstance(item, dict):
            continue
        title = str(item.get("title") or "").strip()
        link = str(item.get("url") or "").strip()
        if title or link:
            lines.append(f"{title} {link}".strip())
        if len(lines) >= 6:
            break
    return lines
