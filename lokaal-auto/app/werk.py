"""Werkdossier, dagstart, oplevering, huisstijl, scherm en klanttekst. Alles blijft lokaal."""

from __future__ import annotations

import platform
import re
import shutil
import subprocess
import time
import urllib.error
import urllib.request
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any

from app.paths import home

INTERNAL_MARKS = (
    "intern",
    "diagnose",
    "niet naar de klant",
    "twijfel",
    "open:",
    "controle:",
    "volgende controle",
)


def _lines(value: Any) -> list[str]:
    if isinstance(value, list):
        raw = value
    else:
        raw = str(value or "").splitlines()
    clean = []
    for item in raw:
        text = " ".join(str(item).split())
        if text and text not in clean:
            clean.append(text[:200])
    return clean[:20]


def clean_dossier(data: Any, current: dict[str, Any] | None = None) -> dict[str, Any]:
    base = current if isinstance(current, dict) else {}
    incoming = data if isinstance(data, dict) else {}
    return {
        "goal": str(incoming.get("goal") if incoming.get("goal") is not None else base.get("goal") or "")[:500],
        "decisions": _lines(incoming.get("decisions") if "decisions" in incoming else base.get("decisions")),
        "open": _lines(incoming.get("open") if "open" in incoming else base.get("open")),
        "promised": _lines(incoming.get("promised") if "promised" in incoming else base.get("promised")),
    }


def dossier_text(project: dict[str, Any] | None) -> str:
    if not project:
        return ""
    dossier = clean_dossier(project.get("dossier"), {})
    if project.get("goal") and not dossier["goal"]:
        dossier["goal"] = str(project.get("goal") or "")[:500]
    parts = []
    if dossier["goal"]:
        parts.append("Doel: " + dossier["goal"])
    if dossier["decisions"]:
        parts.append("Besluiten:\n- " + "\n- ".join(dossier["decisions"][-8:]))
    if dossier["open"]:
        parts.append("Nog open:\n- " + "\n- ".join(dossier["open"][-8:]))
    if dossier["promised"]:
        parts.append("Beloofd aan de klant:\n- " + "\n- ".join(dossier["promised"][-8:]))
    if not parts:
        return ""
    return "Werkdossier van dit project:\n" + "\n".join(parts)


def remember_turn(project_id: str, question: str, answer: str, *, customer: bool) -> None:
    if not project_id:
        return
    from app import projects

    project = projects.get_project(project_id)
    if not project:
        return
    dossier = clean_dossier(project.get("dossier"), {})
    low = (question or "").lower()
    if any(word in low for word in ("besloten", "afgesproken", "voortaan", "afspraak")):
        dossier["decisions"] = _lines([*dossier["decisions"], question])
    if any(word in low for word in ("nog open", "moet nog", "niet klaar", "blijft open")):
        dossier["open"] = _lines([*dossier["open"], question])
    if customer and answer and "Geen model gaf antwoord" not in answer:
        dossier["promised"] = _lines([*dossier["promised"], answer.splitlines()[0]])
    project["dossier"] = dossier
    projects.save_project(project)


def split_customer(text: str) -> dict[str, str]:
    customer = []
    internal = []
    for line in (text or "").splitlines():
        low = line.lower()
        if any(mark in low for mark in INTERNAL_MARKS):
            internal.append(line)
        else:
            customer.append(line)
    customer_text = "\n".join(customer).strip()
    internal_text = "\n".join(internal).strip()
    if not customer_text:
        customer_text = (text or "").strip()
        internal_text = ""
    return {"customer": customer_text, "internal": internal_text}


def disagreements(first: str, second: str) -> dict[str, list[str]]:
    def sentences(text: str) -> list[str]:
        return [part.strip() for part in re.split(r"(?<=[.!?])\s+", text or "") if part.strip()]

    left = sentences(first)
    right = sentences(second)
    return {
        "alleen_eerste": [item for item in left if item not in right][:8],
        "alleen_tweede": [item for item in right if item not in left][:8],
    }


def day_start() -> dict[str, Any]:
    from app import projects, store, tasks

    jobs = []
    for project in projects.visible_projects(store.project_chat_counts()):
        dossier = clean_dossier(project.get("dossier"), {})
        if project.get("source") and not projects._edited(project):
            continue
        status = str(project.get("status") or "")
        if status == "klaar" and not dossier["open"]:
            continue
        jobs.append(
            {
                "id": project.get("id"),
                "name": project.get("name"),
                "status": status or "open",
                "open": dossier["open"][:4],
                "customer": bool(project.get("customer")),
            }
        )
    waiting = []
    failed = []
    since = time.time() - 36 * 3600
    for item in store.list_chats(include_incognito=False):
        chat = store.get_chat(str(item.get("id") or ""))
        if not chat:
            continue
        if chat.get("resume"):
            waiting.append({"id": chat.get("id"), "title": chat.get("title"), "vraag": chat.get("resume")})
        if float(chat.get("updated") or 0) < since:
            continue
        for msg in chat.get("messages") or []:
            if msg.get("role") == "assistant" and "Geen model gaf antwoord" in str(msg.get("content") or ""):
                failed.append({"id": chat.get("id"), "title": chat.get("title")})
                break
    planned = []
    try:
        planned = [
            {"id": item.get("id"), "text": item.get("text")}
            for item in tasks.list_tasks()
            if not item.get("done")
        ][:8]
    except Exception:
        planned = []
    return {"jobs": jobs[:12], "waiting": waiting[:8], "failed": failed[:8], "tasks": planned}


def read_screen() -> dict[str, Any]:
    folder = home() / "scherm"
    folder.mkdir(parents=True, exist_ok=True)
    shot = folder / "nu.png"
    title = _front_title()
    captured = _capture(shot)
    if not captured:
        return {
            "ok": False,
            "title": title,
            "text": "",
            "detail": "Het scherm kon niet worden gelezen. Op de Mac gebruikt de app een lokale schermafbeelding.",
        }
    if _shot_blank(shot):
        return {
            "ok": False,
            "title": title,
            "text": "",
            "detail": "Het scherm is zwart. Ontgrendel de Mac of geef Schermopname-toegang, en probeer Kijk mee opnieuw.",
        }
    text = _ocr(shot)
    return {
        "ok": True,
        "title": title,
        "text": text[:4000],
        "url": "/api/screen/shot",
        "detail": "Scherm lokaal gelezen.",
    }


def _shot_blank(path: Path) -> bool:
    try:
        from PIL import Image

        image = Image.open(path).convert("RGB")
        extrema = image.getextrema()
        return all(high <= 8 for _low, high in extrema)
    except Exception:
        return False


def screen_shot() -> Path:
    path = home() / "scherm" / "nu.png"
    if not path.is_file():
        raise RuntimeError("Er is nog geen schermafbeelding.")
    return path


def _front_title() -> str:
    if platform.system() != "Darwin":
        return ""
    script = 'tell application "System Events" to get name of first process whose frontmost is true'
    try:
        proc = subprocess.run(["osascript", "-e", script], capture_output=True, text=True, timeout=3)
    except Exception:
        return ""
    return (proc.stdout or "").strip()[:120]


def _capture(dest: Path) -> bool:
    if platform.system() == "Darwin" and shutil.which("screencapture"):
        proc = subprocess.run(["screencapture", "-x", str(dest)], capture_output=True, timeout=8)
        return proc.returncode == 0 and dest.is_file()
    try:
        from PIL import ImageGrab

        image = ImageGrab.grab()
        image.save(dest)
        return dest.is_file()
    except Exception:
        pass
    ffmpeg = shutil.which("ffmpeg")
    display = __import__("os").environ.get("DISPLAY") or ""
    if ffmpeg and display:
        proc = subprocess.run(
            [ffmpeg, "-y", "-f", "x11grab", "-video_size", "1280x800", "-i", display, "-frames:v", "1", str(dest)],
            capture_output=True,
            timeout=8,
        )
        return proc.returncode == 0 and dest.is_file()
    return False


def ocr_text(path: Path, limit: int = 8000) -> str:
    binary = shutil.which("tesseract")
    if not binary:
        return ""
    last = ""
    for lang in ("nld+eng", "eng"):
        try:
            proc = subprocess.run(
                [binary, str(path), "stdout", "-l", lang],
                capture_output=True,
                text=True,
                timeout=20,
            )
        except Exception:
            continue
        text = (proc.stdout or "").strip()
        if text:
            last = text
        if proc.returncode == 0 and text:
            return text[:limit]
    return last[:limit]


def _ocr(path: Path) -> str:
    return ocr_text(path, 4000)


def delivery(raw: str, project: dict[str, Any] | None = None, shots: bool = True) -> dict[str, Any]:
    from app import bouw

    report = bouw.checklist(raw)
    items = list(report.get("items") or [])
    status = bouw.preview_status()
    wanted = str(Path(raw).resolve())
    if not status.get("running") or str(Path(status.get("root") or "").resolve()) != wanted:
        try:
            status = bouw.start_preview(raw)
        except Exception as exc:
            items.append({"name": "Site openen", "ok": False, "detail": str(exc)})
            return {"ok": False, "items": items}
    root = Path(raw)
    pages = [root / "index.html"]
    pages.extend(sorted(path for path in root.glob("*.html") if path.name != "index.html")[:8])
    missing_live = []
    for path in pages:
        if not path.is_file():
            continue
        url = status["url"].rstrip("/") + "/" + ("" if path.name == "index.html" else path.name)
        try:
            with urllib.request.urlopen(url, timeout=4) as res:
                body = res.read().decode("utf-8", "replace")
                if res.status != 200:
                    missing_live.append(path.name)
                if path.name == "index.html" and "<h1" not in body.lower():
                    items.append({"name": "Zichtbare kop", "ok": False, "detail": "De startpagina heeft geen kop."})
        except (urllib.error.URLError, TimeoutError, OSError):
            missing_live.append(path.name)
    items.append(
        {
            "name": "Pagina's openen",
            "ok": not missing_live,
            "detail": "De lokale pagina's openen" if not missing_live else "Opent niet: " + ", ".join(missing_live),
        }
    )
    shots = {}
    if shots:
        try:
            shots["desktop"] = bouw.screenshot(raw, 1280)
            shots["telefoon"] = bouw.screenshot(raw, 390)
            items.append({"name": "Schermen", "ok": True, "detail": "Desktop en telefoon zijn bekeken."})
        except Exception as exc:
            items.append({"name": "Schermen", "ok": False, "detail": str(exc)})
    brand = brand_watch(raw, project or {}, shots.get("desktop", {}).get("name") or "")
    items.extend(brand)
    ok = all(item.get("ok") for item in items)
    return {"ok": ok, "items": items, "shots": shots}


def brand_watch(raw: str, project: dict[str, Any], shot_name: str = "") -> list[dict[str, Any]]:
    root = Path(raw)
    items = []
    color = str(project.get("brand_color") or "").strip()
    font = str(project.get("brand_font") or "").strip()
    blob = ""
    for path in list(root.glob("*.css")) + list(root.glob("*.html")) + list((root / "css").glob("*.css") if (root / "css").is_dir() else []):
        blob += path.read_text(encoding="utf-8", errors="replace").lower()
    if color:
        found = color.lower() in blob
        items.append({"name": "Huisstijlkleur", "ok": found, "detail": color if found else f"{color} staat niet in de site"})
    if font:
        found = font.lower() in blob
        items.append({"name": "Huisstijlletter", "ok": found, "detail": font if found else f"{font} staat niet in de site"})
    if color and shot_name:
        close = _shot_has_color(shot_name, color)
        items.append(
            {
                "name": "Kleur op het scherm",
                "ok": close,
                "detail": "De screenshot toont de projectkleur" if close else "De screenshot wijkt af van de projectkleur",
            }
        )
    if not items:
        items.append({"name": "Huisstijl", "ok": True, "detail": "Er is nog geen huisstijl gezet."})
    return items


def _shot_has_color(name: str, color: str) -> bool:
    from app.bouw import shot_path

    wanted = _rgb(color)
    if not wanted:
        return False
    try:
        from PIL import Image

        image = Image.open(shot_path(name)).convert("RGB")
    except Exception:
        return False
    width, height = image.size
    hits = 0
    total = 0
    for x in range(0, width, 12):
        for y in range(0, min(height, 80), 8):
            pixel = image.getpixel((x, y))
            total += 1
            if sum(abs(pixel[i] - wanted[i]) for i in range(3)) < 80:
                hits += 1
    return total > 0 and hits / total >= 0.08


def _rgb(color: str) -> tuple[int, int, int] | None:
    raw = color.strip().lstrip("#")
    if len(raw) != 6:
        return None
    try:
        return int(raw[0:2], 16), int(raw[2:4], 16), int(raw[4:6], 16)
    except ValueError:
        return None


def yesterday_label() -> str:
    return (datetime.now() - timedelta(days=1)).strftime("%Y-%m-%d")
