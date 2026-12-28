"""Projecten met eigen instructies en kennisbestanden."""

from __future__ import annotations

import json
import time
import uuid
from typing import Any

from app.paths import home


def _path():
    return home() / "projects.json"


def _read() -> list[dict[str, Any]]:
    path = _path()
    if not path.is_file():
        return []
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError:
        return []
    return data if isinstance(data, list) else []


def _write(items: list[dict[str, Any]]) -> None:
    _path().write_text(json.dumps(items, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def _named(item: dict[str, Any]) -> dict[str, Any]:
    from app import namen

    return {**item, "name": namen.project_name(item)}


def list_projects() -> list[dict[str, Any]]:
    items = [_named(item) for item in _read() if isinstance(item, dict) and item.get("id")]
    items.sort(key=lambda item: item.get("updated") or 0, reverse=True)
    return items


def get_project(project_id: str) -> dict[str, Any] | None:
    if not project_id:
        return None
    for item in _read():
        if isinstance(item, dict) and item.get("id") == project_id:
            return _named(item)
    return None


def _edited(item: dict[str, Any]) -> bool:
    return bool(
        item.get("updated") != item.get("created")
        or item.get("customer")
        or item.get("files")
        or item.get("dossier")
        or item.get("goal")
        or item.get("status")
        or item.get("leader_chat_id")
        or item.get("brand_name")
    )


def _groups(items: list[dict[str, Any]]) -> dict[str, list[dict[str, Any]]]:
    """Groepeer dezelfde projectmap uit Claude en Cursor onder één project."""
    from app import namen

    by_key: dict[str, list[dict[str, Any]]] = {}
    for item in items:
        key = namen.project_key(item)
        by_key.setdefault(key or "id:" + str(item["id"]), []).append(item)
    groups: dict[str, list[dict[str, Any]]] = {}
    for members in by_key.values():
        members.sort(
            key=lambda item: (
                not _edited(item),
                item.get("source") != "codex",
                len(str(item.get("origin") or "")),
                str(item["id"]),
            )
        )
        head, rest = members[0], members[1:]
        groups[str(head["id"])] = [head] + [item for item in rest if not _edited(item)]
        for item in rest:
            if _edited(item):
                groups[str(item["id"])] = [item]
    return groups


_ALIASES: dict[str, Any] = {"stamp": None, "map": {}}


def _aliases() -> dict[str, str]:
    path = _path()
    try:
        stamp = (str(path), path.stat().st_mtime_ns, path.stat().st_size)
    except OSError:
        return {}
    if _ALIASES["stamp"] == stamp:
        return _ALIASES["map"]
    mapping = {str(item["id"]): head for head, members in _groups(list_projects()).items() for item in members}
    _ALIASES["stamp"] = stamp
    _ALIASES["map"] = mapping
    return mapping


def canonical_id(project_id: str) -> str:
    return _aliases().get(project_id, project_id)


def visible_projects(counts: dict[str, int]) -> list[dict[str, Any]]:
    from app import namen

    shown = []
    for head, members in _groups(list_projects()).items():
        item = dict(members[0])
        total = sum(int(counts.get(str(member["id"]), 0)) for member in members)
        if not _edited(item):
            if namen.is_scratch_project(item):
                continue
            if str(item.get("source") or "") and not total:
                continue
            if str(item.get("name") or "").lower() in namen.GENERIC:
                continue
        item["chat_count"] = total
        shown.append(item)
    shown.sort(key=lambda item: (bool(item.get("source")), str(item.get("name") or "").lower()))
    return shown


def find_project(name: str) -> dict[str, Any] | None:
    wanted = (name or "").strip().lower()
    if not wanted:
        return None
    for item in list_projects():
        if str(item.get("name") or "").lower() == wanted or item.get("id") == name:
            return item
    return None


def save_project(data: dict[str, Any]) -> dict[str, Any]:
    items = _read()
    now = time.time()
    project_id = str(data.get("id") or "")
    current = get_project(project_id) if project_id else None
    project = {
        "id": project_id or uuid.uuid4().hex[:10],
        "name": str(data.get("name") or (current or {}).get("name") or "Project").strip()[:80] or "Project",
        "instructions": str(data.get("instructions") if data.get("instructions") is not None else (current or {}).get("instructions") or "")[:8000],
        "files": data.get("files") if isinstance(data.get("files"), list) else (current or {}).get("files") or [],
        "memory_mode": str(data.get("memory_mode") or (current or {}).get("memory_mode") or "default"),
        "leader_chat_id": str(data.get("leader_chat_id") or (current or {}).get("leader_chat_id") or ""),
        "goal": str(data.get("goal") if data.get("goal") is not None else (current or {}).get("goal") or "")[:2000],
        "status": str(data.get("status") or (current or {}).get("status") or ""),
        "brand_name": str(data.get("brand_name") if data.get("brand_name") is not None else (current or {}).get("brand_name") or "")[:80],
        "brand_color": str(data.get("brand_color") if data.get("brand_color") is not None else (current or {}).get("brand_color") or "")[:20],
        "brand_ink": str(data.get("brand_ink") if data.get("brand_ink") is not None else (current or {}).get("brand_ink") or "")[:20],
        "brand_font": str(data.get("brand_font") if data.get("brand_font") is not None else (current or {}).get("brand_font") or "")[:80],
        "brand_tone": str(data.get("brand_tone") if data.get("brand_tone") is not None else (current or {}).get("brand_tone") or "")[:200],
        "customer": bool(data.get("customer") if data.get("customer") is not None else (current or {}).get("customer")),
        "dossier": data.get("dossier") if isinstance(data.get("dossier"), dict) else (current or {}).get("dossier") or {},
        "source": str(data.get("source") or (current or {}).get("source") or ""),
        "origin": str(data.get("origin") or (current or {}).get("origin") or ""),
        "created": (current or {}).get("created") or now,
        "updated": now,
    }
    clean_files = []
    for item in project["files"][:12]:
        if not isinstance(item, dict):
            continue
        clean_files.append(
            {
                "name": str(item.get("name") or "bestand")[:120],
                "text": str(item.get("text") or "")[:12000],
            }
        )
    project["files"] = clean_files
    from app.werk import clean_dossier

    project["dossier"] = clean_dossier(project.get("dossier"), (current or {}).get("dossier") if isinstance((current or {}).get("dossier"), dict) else {})
    if project["memory_mode"] not in {"default", "project"}:
        project["memory_mode"] = "default"
    replaced = False
    for index, item in enumerate(items):
        if isinstance(item, dict) and item.get("id") == project["id"]:
            items[index] = project
            replaced = True
            break
    if not replaced:
        items.append(project)
    _write(items)
    return project


def delete_project(project_id: str) -> None:
    gone = {alias for alias, head in _aliases().items() if head == project_id} | {project_id}
    _write([item for item in _read() if not (isinstance(item, dict) and item.get("id") in gone)])


def existing_origins() -> set[str]:
    found = set()
    for item in _read():
        if isinstance(item, dict) and item.get("origin"):
            found.add(str(item.get("origin")))
    return found


def upsert_projects(new_items: list[dict[str, Any]]) -> int:
    items = _read()
    origins = existing_origins()
    added = 0
    now = time.time()
    for data in new_items:
        if not isinstance(data, dict):
            continue
        origin = str(data.get("origin") or "")
        if origin and origin in origins:
            continue
        name = str(data.get("name") or "Project").strip()[:80] or "Project"
        project = {
            "id": str(data.get("id") or uuid.uuid4().hex[:10]),
            "name": name,
            "instructions": str(data.get("instructions") or "")[:8000],
            "files": [],
            "memory_mode": "default",
            "leader_chat_id": "",
            "goal": "",
            "status": "",
            "brand_name": "",
            "brand_color": "",
            "brand_ink": "",
            "brand_font": "",
            "brand_tone": "",
            "customer": False,
            "dossier": {},
            "source": str(data.get("source") or ""),
            "origin": origin,
            "created": now,
            "updated": now,
        }
        items.append(project)
        added += 1
        if origin:
            origins.add(origin)
    if added:
        _write(items)
    return added


def prompt_block(project_id: str, question: str = "") -> str:
    project = get_project(project_id)
    if not project:
        return ""
    from app.koppelingen import SECRETISH

    name = SECRETISH.sub(lambda m: m.group(1) + "=weggelaten", str(project.get("name") or ""))
    if project.get("customer"):
        parts = [f"Project van klant: {name[:1].upper() + name[1:]}"]
    else:
        parts = [f"Project: {name}"]
    brand = []
    if project.get("brand_name"):
        brand.append("naam " + str(project.get("brand_name")))
    if project.get("brand_color"):
        brand.append("kleur " + str(project.get("brand_color")))
    if project.get("brand_font"):
        brand.append("letter " + str(project.get("brand_font")))
    if project.get("brand_tone"):
        brand.append("toon " + str(project.get("brand_tone")))
    if brand:
        parts.append("Huisstijl van dit project: " + ", ".join(brand) + ".")
    instructions = str(project.get("instructions") or "").strip()
    if instructions:
        limit = 4000 if not question or any(word in question.lower() for word in ("project", "instructie", "afspraak")) else 1200
        parts.append("Projectinstructies:\n" + instructions[:limit])
    asked = (question or "").lower()
    budget = 4000
    for item in project.get("files") or []:
        name = str(item.get("name") or "bestand")
        text = str(item.get("text") or "").strip()
        if not text:
            continue
        relevant = not asked or name.lower() in asked or any(word in asked for word in ("project", "bestand", "site", "pagina"))
        if not relevant and len(text) > 800:
            parts.append(f"Projectbestand {name}: aanwezig, niet volledig meegestuurd.")
            continue
        piece = text[: min(1800, budget)]
        budget -= len(piece)
        parts.append(f"Projectbestand {name}:\n{piece}")
        if budget <= 0:
            break
    from app.werk import dossier_text

    dossier = dossier_text(project)
    if dossier:
        parts.append(dossier[:1200])
    return "\n\n".join(parts)
