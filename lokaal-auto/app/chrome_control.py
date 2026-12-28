"""Algemene Chrome-bediening via de bestaande sessie op poort 9222."""

from __future__ import annotations

import json
from typing import Any
from urllib.parse import urlparse

from app import chrome_cdp
from app.koppelingen import redact

SEND_MARKERS = (
    "servicehub.vitwerkplek.nl",
    "/send",
    "verstuur",
    "whatsapp",
)


def pages() -> dict[str, Any]:
    if not chrome_cdp.enabled():
        return {"ok": False, "pages": [], "detail": "Chrome DevTools staat uit."}
    try:
        tabs = chrome_cdp._http_json("http://127.0.0.1:9222/json/list")
    except Exception as exc:
        raise RuntimeError("Chrome op poort 9222 is niet bereikbaar.") from exc
    items = []
    if isinstance(tabs, list):
        for tab in tabs:
            if not isinstance(tab, dict) or tab.get("type") != "page":
                continue
            url = str(tab.get("url") or "")
            parsed = urlparse(url)
            items.append(
                {
                    "id": str(tab.get("id") or ""),
                    "title": redact(str(tab.get("title") or ""))[:120],
                    "host": parsed.hostname or "",
                    "path": parsed.path or "/",
                }
            )
    return {"ok": True, "pages": items[:40], "n": len(items)}


def _tab(query: str = "") -> dict[str, Any]:
    if not chrome_cdp.enabled():
        raise RuntimeError("Chrome DevTools staat uit.")
    try:
        tabs = chrome_cdp._http_json("http://127.0.0.1:9222/json/list")
    except Exception as exc:
        raise RuntimeError("Chrome op poort 9222 is niet bereikbaar.") from exc
    wanted = (query or "").strip().lower()
    pages_found = []
    if isinstance(tabs, list):
        for tab in tabs:
            if isinstance(tab, dict) and tab.get("type") == "page" and tab.get("webSocketDebuggerUrl"):
                pages_found.append(tab)
    if not pages_found:
        raise RuntimeError("Geen Chrome-tab op poort 9222.")
    if not wanted:
        return pages_found[0]
    for tab in pages_found:
        blob = (str(tab.get("url") or "") + " " + str(tab.get("title") or "")).lower()
        if wanted in blob:
            return tab
    raise RuntimeError("Geen Chrome-tab die bij deze vraag past.")


def read_page(query: str = "") -> dict[str, Any]:
    tab = _tab(query)
    ws_url = str(tab.get("webSocketDebuggerUrl") or "")
    result = chrome_cdp._cdp(
        ws_url,
        "Runtime.evaluate",
        {
            "expression": "({title: document.title, url: location.href, text: (document.body && document.body.innerText || '').slice(0, 4000)})",
            "returnByValue": True,
        },
        timeout=10.0,
    )
    value = ((result.get("result") or {}).get("value")) or {}
    if not isinstance(value, dict):
        value = {}
    url = str(value.get("url") or tab.get("url") or "")
    parsed = urlparse(url)
    return {
        "ok": True,
        "title": redact(str(value.get("title") or ""))[:160],
        "host": parsed.hostname or "",
        "path": parsed.path or "/",
        "text": redact(str(value.get("text") or ""))[:3000],
    }


def open_url(url: str) -> dict[str, Any]:
    target = (url or "").strip()
    if not target.startswith(("http://", "https://")):
        raise RuntimeError("Geef een http- of https-adres.")
    low = target.lower()
    if any(marker in low for marker in ("wachtwoord", "password", "reset")):
        raise RuntimeError("Wachtwoordpagina's openen of wijzigen mag niet.")
    tab = _tab("")
    ws_url = str(tab.get("webSocketDebuggerUrl") or "")
    chrome_cdp._cdp(ws_url, "Page.navigate", {"url": target}, timeout=10.0)
    parsed = urlparse(target)
    return {"ok": True, "host": parsed.hostname or "", "path": parsed.path or "/", "detail": "Pagina geopend in de bestaande Chrome."}


def open_background(url: str) -> dict[str, Any]:
    target = (url or "").strip()
    if not target.startswith(("http://", "https://")):
        raise RuntimeError("Geef een http- of https-adres.")
    if not chrome_cdp.enabled():
        raise RuntimeError("Chrome DevTools staat uit.")
    import urllib.parse
    import urllib.request

    req = urllib.request.Request(
        "http://127.0.0.1:9222/json/new?" + urllib.parse.quote(target, safe=":/?=&"),
        method="PUT",
    )
    try:
        with urllib.request.urlopen(req, timeout=5.0) as response:
            tab = json.loads(response.read().decode("utf-8"))
    except Exception as exc:
        raise RuntimeError("Chrome kon geen tab openen.") from exc
    parsed = urlparse(str(tab.get("url") or target))
    return {
        "ok": True,
        "id": str(tab.get("id") or ""),
        "host": parsed.hostname or "",
        "path": parsed.path or "/",
        "ws": str(tab.get("webSocketDebuggerUrl") or ""),
    }


def close_tab(tab_id: str) -> None:
    if not tab_id or not chrome_cdp.enabled():
        return
    import urllib.request

    try:
        urllib.request.urlopen("http://127.0.0.1:9222/json/close/" + tab_id, timeout=3.0).read()
    except Exception:
        return


def page_state(ws_url: str) -> dict[str, Any]:
    result = chrome_cdp._cdp(
        ws_url,
        "Runtime.evaluate",
        {
            "expression": "({title: document.title, url: location.href, login: !!document.querySelector('input[type=password], form[action*=\"login\"]')})",
            "returnByValue": True,
        },
        timeout=10.0,
    )
    value = ((result.get("result") or {}).get("value")) or {}
    return value if isinstance(value, dict) else {}


def blocked_send(query: str, action: str) -> bool:
    blob = f"{query} {action}".lower()
    return any(marker in blob for marker in SEND_MARKERS) and any(
        word in blob for word in ("verstuur", "send", "post", "klik verstuur")
    )
