"""Skills en routers overnemen uit Claude, Cursor en de werkmap."""

from __future__ import annotations

import hashlib
import json
import re
from pathlib import Path
from typing import Any

from app.paths import home

HOME = Path.home()
SKIP_PARTS = {".git", "node_modules", "__pycache__", ".venv"}


def _store() -> Path:
    return home() / "skills.json"


def _frontmatter(text: str) -> tuple[dict[str, str], str]:
    if not text.startswith("---"):
        return {}, text
    parts = text.split("---", 2)
    if len(parts) != 3:
        return {}, text
    fields: dict[str, str] = {}
    lines = parts[1].splitlines()
    index = 0
    while index < len(lines):
        line = lines[index]
        if ":" in line and not line.startswith(" "):
            key, value = line.split(":", 1)
            key = key.strip().lower()
            value = value.strip().strip("\"'")
            if value in {">", ">-", "|", "|-"}:
                folded = []
                index += 1
                while index < len(lines) and (lines[index].startswith(" ") or not lines[index].strip()):
                    folded.append(lines[index].strip())
                    index += 1
                fields[key] = " ".join(part for part in folded if part)
                continue
            fields[key] = value
        index += 1
    return fields, parts[2].strip()


def _parse_doc(path: Path, source: str, kind: str) -> dict[str, Any] | None:
    try:
        text = path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return None
    fields, body = _frontmatter(text)
    if path.name == "SKILL.md":
        name = fields.get("name") or path.parent.name
    else:
        name = fields.get("name") or path.stem
    description = fields.get("description") or ""
    if not description:
        description = next((line.strip("# ").strip() for line in body.splitlines() if line.strip()), name)
    always = fields.get("alwaysapply", "").lower() in {"true", "yes", "1"} or fields.get("always", "").lower() in {"true", "yes"}
    return {
        "id": hashlib.sha256(f"{source}:{kind}:{path}".encode()).hexdigest()[:16],
        "name": name[:80],
        "description": description[:400],
        "source": source,
        "kind": kind,
        "path": str(path),
        "body": body[:48000],
        "enabled": True,
        "always": always,
        "mtime": path.stat().st_mtime if path.exists() else 0,
    }


def _workspace_roots() -> list[tuple[Path, str]]:
    try:
        from app import settings as settings_mod

        raw = (settings_mod.load().get("workspace") or "").strip()
    except Exception:
        raw = ""
    if not raw:
        return []
    root = Path(raw).expanduser()
    if not root.is_dir():
        return []
    return [
        (root / ".claude" / "skills", "claude"),
        (root / ".cursor" / "skills", "cursor"),
        (root / ".agents" / "skills", "agents"),
        (root / ".claude" / "commands", "claude"),
        (root / ".cursor" / "rules", "cursor"),
        (root / ".claude" / "rules", "claude"),
    ]


def _skill_roots() -> list[tuple[Path, str]]:
    return [
        (HOME / ".claude" / "skills", "claude"),
        (HOME / ".claude" / "plugins", "claude"),
        (HOME / ".cursor" / "skills", "cursor"),
        (HOME / ".cursor" / "skills-cursor", "cursor"),
        (HOME / ".cursor" / "plugins", "cursor"),
        (HOME / ".codex" / "skills", "codex"),
        (HOME / ".codex" / "plugins", "codex"),
        (HOME / ".agents" / "skills", "agents"),
        (HOME / ".gemini" / "skills", "gemini"),
        (HOME / ".claude" / "commands", "claude"),
        (HOME / ".claude" / "rules", "claude"),
        (HOME / ".cursor" / "rules", "cursor"),
        *_workspace_roots(),
    ]


def _iter_files(root: Path, pattern: str) -> list[Path]:
    if not root.exists():
        return []
    found = []
    for path in root.rglob(pattern):
        if any(part in SKIP_PARTS for part in path.parts):
            continue
        if path.is_file():
            found.append(path)
    return found


def _keep_newest(items: list[dict[str, Any]]) -> list[dict[str, Any]]:
    best: dict[tuple[str, ...], dict[str, Any]] = {}
    plugin_sources = {"cursor", "claude", "codex", "agents", "gemini"}
    for item in items:
        source = str(item.get("source"))
        kind = str(item.get("kind"))
        name = str(item.get("name")).lower()
        if source in plugin_sources and kind == "skill":
            key: tuple[str, ...] = (source, kind, name)
        else:
            key = (source, kind, name, str(item.get("path")))
        old = best.get(key)
        if not old or float(item.get("mtime") or 0) > float(old.get("mtime") or 0):
            best[key] = item
    return list(best.values())


def _bundled_root() -> Path:
    return Path(__file__).resolve().parent.parent / "bundled-skills"


def discover_bundled() -> list[dict[str, Any]]:
    root = _bundled_root()
    catalog_path = root / "catalog.json"
    if not catalog_path.is_file():
        return []
    try:
        catalog = json.loads(catalog_path.read_text(encoding="utf-8"))
    except json.JSONDecodeError:
        return []
    found = []
    for row in catalog:
        path = root / str(row.get("category") or "") / str(row.get("slug") or "") / "SKILL.md"
        item = _parse_doc(path, "github", "skill")
        if not item:
            continue
        item["category"] = row.get("category") or ""
        item["stars"] = int(row.get("stars") or 0)
        item["repo"] = row.get("repo") or ""
        item["license"] = row.get("license") or ""
        found.append(item)
    return found


def discover() -> list[dict[str, Any]]:
    found: list[dict[str, Any]] = discover_bundled()
    for root, source in _skill_roots():
        if root.name in {"commands", "rules"}:
            patterns = ("*.md", "*.mdc")
            kind = "router"
        else:
            patterns = ("SKILL.md",)
            kind = "skill"
        for pattern in patterns:
            for path in _iter_files(root, pattern):
                item = _parse_doc(path, source, kind)
                if not item:
                    continue
                if "router" in item["name"].lower() or "router" in path.name.lower():
                    item["kind"] = "router"
                found.append(item)
    return _keep_newest(found)


def discover_routers() -> list[dict[str, Any]]:
    routers = [item for item in discover() if item.get("kind") == "router"]
    extras = [
        HOME / ".claude" / "router.json",
        HOME / ".claude" / "router.md",
        HOME / ".cursor" / "router.json",
        HOME / ".cursor" / "router.md",
    ]
    for path in extras:
        if not path.is_file():
            continue
        if path.suffix == ".json":
            try:
                data = json.loads(path.read_text(encoding="utf-8"))
            except Exception:
                continue
            routers.append(
                {
                    "id": hashlib.sha256(f"router:{path}".encode()).hexdigest()[:16],
                    "name": path.name,
                    "description": "Routerbestand",
                    "source": str(path),
                    "kind": "router",
                    "path": str(path),
                    "body": json.dumps(data, ensure_ascii=False)[:4000],
                    "enabled": True,
                    "always": True,
                }
            )
        else:
            item = _parse_doc(path, "router", "router")
            if item:
                item["always"] = True
                routers.append(item)
    return _keep_newest(routers)


def load_saved() -> dict[str, Any]:
    path = _store()
    if not path.is_file():
        return {"skills": [], "routers": []}
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError:
        return {"skills": [], "routers": []}
    if not isinstance(data, dict):
        return {"skills": [], "routers": []}
    data.setdefault("skills", [])
    data.setdefault("routers", [])
    return data


def adopt() -> dict[str, Any]:
    previous = {
        item["id"]: item
        for item in [*(load_saved().get("skills") or []), *(load_saved().get("routers") or [])]
        if item.get("id")
    }
    skills = []
    routers = []
    for item in discover():
        old = previous.get(item["id"])
        if old:
            item["enabled"] = bool(old.get("enabled", True))
        if item.get("kind") == "router":
            routers.append(item)
        else:
            skills.append(item)
    for item in discover_routers():
        if any(existing.get("id") == item.get("id") for existing in routers):
            continue
        old = previous.get(item["id"])
        if old:
            item["enabled"] = bool(old.get("enabled", True))
        routers.append(item)
    data = {"skills": skills, "routers": routers}
    _store().write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return public(data)


def _public_item(item: dict[str, Any]) -> dict[str, Any]:
    return {
        "id": item.get("id"),
        "name": item.get("name"),
        "description": item.get("description"),
        "source": item.get("source"),
        "kind": item.get("kind") or "skill",
        "enabled": bool(item.get("enabled", True)),
        "category": item.get("category") or "",
        "stars": int(item.get("stars") or 0),
        "repo": item.get("repo") or "",
    }


def ensure_bundled() -> dict[str, Any]:
    data = load_saved()
    known = {item.get("id") for item in data.get("skills") or []}
    missing = [item for item in discover_bundled() if item.get("id") not in known]
    if missing:
        adopt()
        return load_saved()
    return data


def public(data: dict[str, Any] | None = None) -> dict[str, Any]:
    data = data or ensure_bundled()
    return {
        "skills": [_public_item(item) for item in data.get("skills") or []],
        "routers": [_public_item(item) for item in data.get("routers") or []],
    }


def save_local(name: str, body: str) -> dict[str, Any]:
    name = (name or "").strip()[:80]
    body = (body or "").strip()[:4000]
    if not name or not body:
        raise ValueError("Geef de skill een naam en een tekst.")
    data = ensure_bundled()
    skill_id = "local-" + hashlib.sha1(name.encode("utf-8")).hexdigest()[:10]
    item = {
        "id": skill_id,
        "name": name,
        "description": body[:180],
        "body": body,
        "source": "lokaal",
        "kind": "skill",
        "enabled": True,
        "category": "",
        "stars": 0,
        "repo": "",
    }
    data["skills"] = [existing for existing in data.get("skills") or [] if existing.get("id") != skill_id]
    data["skills"].append(item)
    _store().write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return public(data)


def set_enabled(skill_id: str, enabled: bool) -> dict[str, Any]:
    data = ensure_bundled()
    for group in ("skills", "routers"):
        for item in data[group]:
            if item.get("id") == skill_id:
                item["enabled"] = enabled
    _store().write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return public(data)


def _score(text: str, item: dict[str, Any]) -> int:
    skip = {"deze", "voor", "naar", "over", "project", "vraag", "graag", "welke", "hoort"}
    words = {word for word in re.findall(r"[a-zA-ZÀ-ÿ0-9]{4,}", (text or "").lower()) if word not in skip}
    hay = f"{item.get('name')} {item.get('description')} {item.get('category')}".lower()
    score = sum(1 for word in words if word in hay)
    if item.get("name", "").lower() in (text or "").lower():
        score += 3
    if item.get("always") and score:
        score += 1
    category = str(item.get("category") or "").lower()
    aliases = {
        "coding": ("coding", "codering", "code"),
        "webdesign": ("webdesign", "design", "ontwerp"),
        "security": ("security", "beveiliging"),
        "seo": ("seo",),
        "geo": ("geo",),
        "marketing": ("marketing",),
    }
    low = (text or "").lower()
    if category and any(alias in low for alias in aliases.get(category, (category,))):
        score += 4
    return score


def route_for(text: str, limit: int = 2) -> list[dict[str, Any]]:
    ranked = []
    saved = ensure_bundled()
    for item in [*(saved.get("skills") or []), *(saved.get("routers") or [])]:
        if not item.get("enabled", True):
            continue
        score = _score(text, item)
        named = str(item.get("name") or "").lower() in (text or "").lower()
        if score >= 2 or named:
            ranked.append((score, item))
    ranked.sort(key=lambda row: row[0], reverse=True)
    return [item for _score_value, item in ranked[:limit]]


def prompt_block(text: str) -> str:
    chosen = route_for(text, limit=2)
    if not chosen:
        return ""
    parts = ["Gebruik deze overgenomen skills en routers als ze bij de vraag passen:"]
    for item in chosen:
        body = str(item.get("body") or "")
        parts.append(f"## {item.get('name')}\n{item.get('description')}\n{body[:1600]}")
    return "\n\n".join(parts)
