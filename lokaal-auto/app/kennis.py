"""Lokale kennisbank per project of map. Index en citaten blijven op de Mac."""

from __future__ import annotations

import json
import math
import re
import sqlite3
import time
from pathlib import Path
from typing import Any

from app.paths import home

EMBED_MODEL = "text-embedding-nomic-embed-text-v1.5"
SKIP_DIRS = {".git", "node_modules", "__pycache__", ".venv", ".cursor"}
TEXT_EXT = {".md", ".txt", ".html", ".css", ".js", ".py", ".json", ".csv", ".rst", ".yml", ".yaml"}
CHUNK = 700
OVERLAP = 80


def _db() -> sqlite3.Connection:
    path = home() / "kennis.sqlite"
    con = sqlite3.connect(path)
    con.row_factory = sqlite3.Row
    con.execute(
        """
        CREATE TABLE IF NOT EXISTS bronnen (
            id TEXT PRIMARY KEY,
            project_id TEXT,
            map TEXT,
            updated REAL
        )
        """
    )
    con.execute(
        """
        CREATE TABLE IF NOT EXISTS stukken (
            id INTEGER PRIMARY KEY,
            bron TEXT,
            pad TEXT,
            tekst TEXT,
            vector TEXT
        )
        """
    )
    return con


def _bron_id(project_id: str, folder: str) -> str:
    return (project_id or "map") + ":" + folder


def _files(root: Path) -> list[Path]:
    found = []
    for path in root.rglob("*"):
        if not path.is_file():
            continue
        if any(part in SKIP_DIRS for part in path.parts):
            continue
        if path.suffix.lower() not in TEXT_EXT:
            continue
        if path.stat().st_size > 400_000:
            continue
        found.append(path)
        if len(found) >= 400:
            break
    return found


def _chunks(text: str) -> list[str]:
    clean = re.sub(r"\s+", " ", text or "").strip()
    if not clean:
        return []
    parts = []
    start = 0
    while start < len(clean):
        parts.append(clean[start : start + CHUNK])
        if start + CHUNK >= len(clean):
            break
        start += CHUNK - OVERLAP
    return parts


def embed_texts(texts: list[str]) -> list[list[float]]:
    if not texts:
        return []
    from app import settings as settings_mod

    url = (settings_mod.load().get("lmstudio_url") or "http://127.0.0.1:1234/v1").rstrip("/")
    import urllib.request

    payload = json.dumps({"model": EMBED_MODEL, "input": texts}).encode()
    req = urllib.request.Request(
        url + "/embeddings",
        data=payload,
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=60) as res:
        data = json.loads(res.read().decode("utf-8", "replace"))
    rows = data.get("data") or []
    vectors = []
    for item in rows:
        vec = item.get("embedding") if isinstance(item, dict) else None
        if isinstance(vec, list) and vec:
            vectors.append([float(x) for x in vec])
    if len(vectors) != len(texts):
        raise RuntimeError("Het lokale embeddingmodel gaf geen vector voor elk stuk.")
    return vectors


def index_folder(folder: str, project_id: str = "") -> dict[str, Any]:
    root = Path(folder).expanduser().resolve()
    if not root.is_dir():
        raise RuntimeError("Kies eerst een bestaande map.")
    bron = _bron_id(project_id, str(root))
    stukken: list[tuple[str, str]] = []
    for path in _files(root):
        try:
            text = path.read_text(encoding="utf-8", errors="replace")
        except OSError:
            continue
        rel = str(path.relative_to(root))
        for chunk in _chunks(text):
            stukken.append((rel, chunk))
    vectors: list[list[float] | None] = [None] * len(stukken)
    embed_ok = False
    detail = "Zoeken op trefwoord. Het embeddingmodel was niet bereikbaar."
    try:
        made = []
        for start in range(0, len(stukken), 8):
            batch = [item[1] for item in stukken[start : start + 8]]
            made.extend(embed_texts(batch))
        if len(made) == len(stukken):
            vectors = made
            embed_ok = True
            detail = "Index gebruikt het lokale embeddingmodel."
    except Exception:
        embed_ok = False
    con = _db()
    try:
        con.execute("DELETE FROM stukken WHERE bron = ?", (bron,))
        con.execute(
            "INSERT OR REPLACE INTO bronnen(id, project_id, map, updated) VALUES (?, ?, ?, ?)",
            (bron, project_id, str(root), time.time()),
        )
        for (pad, tekst), vector in zip(stukken, vectors):
            con.execute(
                "INSERT INTO stukken(bron, pad, tekst, vector) VALUES (?, ?, ?, ?)",
                (bron, pad, tekst, json.dumps(vector) if vector else ""),
            )
        con.commit()
    finally:
        con.close()
    return {
        "ok": True,
        "bron": bron,
        "map": str(root),
        "stukken": len(stukken),
        "embedding": embed_ok,
        "detail": detail,
        "model": EMBED_MODEL,
    }


def _cosine(a: list[float], b: list[float]) -> float:
    if not a or not b or len(a) != len(b):
        return 0.0
    dot = sum(x * y for x, y in zip(a, b))
    na = math.sqrt(sum(x * x for x in a))
    nb = math.sqrt(sum(y * y for y in b))
    if not na or not nb:
        return 0.0
    return dot / (na * nb)


def zoek(query: str, project_id: str = "", folder: str = "", limit: int = 5) -> dict[str, Any]:
    vraag = (query or "").strip()
    if not vraag:
        return {"ok": False, "hits": [], "detail": "Geen zoekvraag."}
    con = _db()
    try:
        if folder:
            bron = _bron_id(project_id, str(Path(folder).expanduser().resolve()))
            rows = list(con.execute("SELECT pad, tekst, vector FROM stukken WHERE bron = ?", (bron,)))
        elif project_id:
            rows = list(
                con.execute(
                    "SELECT s.pad, s.tekst, s.vector FROM stukken s JOIN bronnen b ON b.id = s.bron WHERE b.project_id = ?",
                    (project_id,),
                )
            )
        else:
            rows = list(con.execute("SELECT pad, tekst, vector FROM stukken"))
    finally:
        con.close()
    if not rows:
        return {"ok": True, "hits": [], "detail": "Nog geen kennisbank. Indexeer eerst een map."}
    qvec: list[float] | None = None
    try:
        qvec = embed_texts([vraag])[0]
    except Exception:
        qvec = None
    words = [w for w in re.findall(r"[A-Za-zÀ-ÿ0-9]{3,}", vraag.lower())]
    scored = []
    for row in rows:
        tekst = str(row["tekst"] or "")
        low = tekst.lower()
        keyword = sum(1 for w in words if w in low) / max(len(words), 1)
        semantic = 0.0
        raw = str(row["vector"] or "")
        if qvec and raw:
            try:
                semantic = _cosine(qvec, json.loads(raw))
            except Exception:
                semantic = 0.0
        score = (0.65 * semantic) + (0.35 * keyword) if qvec else keyword
        if score <= 0:
            continue
        scored.append(
            {
                "pad": row["pad"],
                "passage": tekst[:280],
                "score": round(float(score), 4),
            }
        )
    scored.sort(key=lambda item: item["score"], reverse=True)
    hits = scored[: max(1, min(limit, 8))]
    return {
        "ok": True,
        "hits": hits,
        "embedding": bool(qvec),
        "detail": "Citaten uit de lokale kennisbank." if hits else "Niets gevonden in de kennisbank.",
    }


def prompt_block(query: str, project_id: str = "", folder: str = "") -> str:
    data = zoek(query, project_id=project_id, folder=folder, limit=4)
    hits = data.get("hits") or []
    if not hits:
        return ""
    lines = ["Kennisbank, met bron:"]
    for hit in hits:
        lines.append(f"- {hit['pad']}: {hit['passage']}")
    return "\n".join(lines)


def status(project_id: str = "") -> dict[str, Any]:
    con = _db()
    try:
        if project_id:
            row = con.execute(
                "SELECT map, updated FROM bronnen WHERE project_id = ? ORDER BY updated DESC LIMIT 1",
                (project_id,),
            ).fetchone()
            count = con.execute(
                "SELECT COUNT(*) FROM stukken s JOIN bronnen b ON b.id = s.bron WHERE b.project_id = ?",
                (project_id,),
            ).fetchone()
        else:
            row = con.execute("SELECT map, updated FROM bronnen ORDER BY updated DESC LIMIT 1").fetchone()
            count = con.execute("SELECT COUNT(*) FROM stukken").fetchone()
    finally:
        con.close()
    return {
        "map": row["map"] if row else "",
        "stukken": int(count[0] if count else 0),
        "model": EMBED_MODEL,
    }
