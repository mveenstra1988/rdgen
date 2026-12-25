"""Lokaal bouwen van websites en applicaties. Niets gaat naar GitHub of een andere online dienst."""

from __future__ import annotations

import json
import os
import re
import shutil
import sqlite3
import subprocess
import threading
import time
import uuid
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any
from urllib.parse import unquote, urlparse

from app.paths import home

SKIP_DIRS = {".git", "node_modules", "__pycache__", ".venv"}
SECRET_NAME = re.compile(r"(^|/)\.env(\..+)?$", re.I)
SECRET_LINE = re.compile(r"^(\s*(?:export\s+)?[A-Za-z_][A-Za-z0-9_]*)\s*=\s*(.*)$")
TERMINAL: list[str] = []
_PREVIEW: dict[str, Any] = {"server": None, "thread": None, "port": 0, "root": ""}
_SNAP = ""


def note(line: str) -> None:
    text = " ".join((line or "").split())
    if not text:
        return
    TERMINAL.append(text[:500])
    del TERMINAL[:-80]


def terminal() -> list[str]:
    return list(TERMINAL)


def is_secret(path: Path | str) -> bool:
    name = Path(path).name
    return bool(SECRET_NAME.search(name) or name in {".env", ".env.local"})


def redact_secrets(path: Path | str, text: str) -> str:
    if not is_secret(path):
        return text
    lines = []
    for line in (text or "").splitlines():
        match = SECRET_LINE.match(line)
        if not match or not match.group(2).strip() or match.group(2).strip() in {'""', "''"}:
            lines.append(line)
            continue
        lines.append(match.group(1) + "=weggelaten")
    return "\n".join(lines)


def _root(raw: str) -> Path:
    from app.tools import workspace_root

    return workspace_root(raw)


def _files(root: Path, limit: int = 2500) -> list[Path]:
    found = []
    for path in root.rglob("*"):
        if not path.is_file():
            continue
        if any(part in SKIP_DIRS for part in path.parts):
            continue
        found.append(path)
        if len(found) >= limit:
            break
    return found


class _Handler(SimpleHTTPRequestHandler):
    def log_message(self, _format: str, *_args: Any) -> None:
        return

    def translate_path(self, path: str) -> str:
        root = Path(str(_PREVIEW.get("root") or "."))
        parsed = urlparse(path)
        rel = unquote(parsed.path).lstrip("/")
        target = (root / rel).resolve() if rel else root
        if target != root and root not in target.parents:
            return str(root)
        if target.is_dir():
            index = target / "index.html"
            return str(index if index.is_file() else target)
        return str(target)


def preview_status() -> dict[str, Any]:
    port = int(_PREVIEW.get("port") or 0)
    running = bool(_PREVIEW.get("server") and port)
    return {
        "running": running,
        "port": port,
        "url": f"http://127.0.0.1:{port}/" if running else "",
        "root": str(_PREVIEW.get("root") or ""),
    }


def start_preview(raw: str) -> dict[str, Any]:
    root = _root(raw)
    stop_preview()
    server = ThreadingHTTPServer(("127.0.0.1", 0), _Handler)
    port = int(server.server_address[1])
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    _PREVIEW.update({"server": server, "thread": thread, "port": port, "root": str(root)})
    thread.start()
    note(f"Preview gestart op poort {port}.")
    return preview_status()


def stop_preview() -> dict[str, Any]:
    server = _PREVIEW.get("server")
    if server:
        server.shutdown()
        server.server_close()
        note("Preview gestopt.")
    _PREVIEW.update({"server": None, "thread": None, "port": 0, "root": ""})
    return preview_status()


def _chrome() -> str | None:
    for name in ("google-chrome", "chromium", "chromium-browser", "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome"):
        path = shutil.which(name) if not name.startswith("/") else (name if Path(name).is_file() else None)
        if path:
            return path
    return None


def screenshot(raw: str, width: int = 1280) -> dict[str, Any]:
    status = preview_status()
    if not status["running"]:
        status = start_preview(raw)
    chrome = _chrome()
    if not chrome:
        raise RuntimeError("Er is geen lokale browser gevonden om een screenshot te maken.")
    folder = home() / "bouw"
    folder.mkdir(parents=True, exist_ok=True)
    name = f"shot-{width}-{uuid.uuid4().hex[:8]}.png"
    dest = folder / name
    height = 844 if width <= 430 else 800
    profile = folder / "chrome-profiel"
    profile.mkdir(parents=True, exist_ok=True)
    proc = subprocess.Popen(
        [
            chrome,
            "--headless=new",
            "--disable-gpu",
            "--no-sandbox",
            f"--user-data-dir={profile}",
            f"--window-size={width},{height}",
            f"--screenshot={dest}",
            status["url"],
        ],
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
    )
    deadline = time.time() + 20
    while time.time() < deadline and not dest.is_file():
        if proc.poll() is not None:
            break
        time.sleep(0.2)
    if proc.poll() is None:
        proc.terminate()
        try:
            proc.wait(timeout=3)
        except subprocess.TimeoutExpired:
            proc.kill()
    if not dest.is_file():
        err = ""
        if proc.stderr:
            err = proc.stderr.read()[:300]
        raise RuntimeError(err or "Screenshot lukte niet.")
    note(f"Screenshot gemaakt, breedte {width}.")
    return {"ok": True, "name": name, "url": f"/api/bouw/shot/{name}", "width": width}


def shot_path(name: str) -> Path:
    safe = Path(name).name
    path = home() / "bouw" / safe
    if not path.is_file():
        raise RuntimeError("Screenshot niet gevonden.")
    return path


def snapshot(raw: str) -> str:
    global _SNAP
    root = _root(raw)
    snap_id = uuid.uuid4().hex[:10]
    folder = home() / "snapshots" / snap_id
    folder.mkdir(parents=True, exist_ok=True)
    manifest = []
    for path in _files(root):
        rel = str(path.relative_to(root))
        if path.stat().st_size > 400_000:
            continue
        dest = folder / rel
        dest.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(path, dest)
        manifest.append(rel)
    (folder / "manifest.json").write_text(json.dumps(manifest), encoding="utf-8")
    _SNAP = snap_id
    return snap_id


def current_snapshot() -> str:
    return _SNAP


def changes(raw: str, snap_id: str = "") -> dict[str, Any]:
    root = _root(raw)
    snap_id = snap_id or _SNAP
    folder = home() / "snapshots" / snap_id
    if not snap_id or not folder.is_dir():
        return {"id": "", "files": []}
    before = set(json.loads((folder / "manifest.json").read_text(encoding="utf-8")))
    after = {str(path.relative_to(root)) for path in _files(root)}
    items = []
    for rel in sorted(before | after):
        old = folder / rel
        new = root / rel
        old_text = old.read_text(encoding="utf-8", errors="replace") if old.is_file() else ""
        new_text = new.read_text(encoding="utf-8", errors="replace") if new.is_file() else ""
        if old_text == new_text and old.is_file() == new.is_file():
            continue
        kind = "nieuw" if not old.is_file() else "weg" if not new.is_file() else "gewijzigd"
        items.append({"path": rel, "kind": kind})
    return {"id": snap_id, "files": items}


def revert(raw: str, snap_id: str = "", path: str = "") -> dict[str, Any]:
    root = _root(raw)
    snap_id = snap_id or _SNAP
    folder = home() / "snapshots" / snap_id
    if not folder.is_dir():
        raise RuntimeError("Er is geen eerdere stand om terug te zetten.")
    targets = [path] if path else [item["path"] for item in changes(raw, snap_id)["files"]]
    for rel in targets:
        src = folder / rel
        dest = root / rel
        if src.is_file():
            dest.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(src, dest)
        elif dest.is_file():
            dest.unlink()
    note("Wijzigingen teruggezet.")
    return changes(raw, snap_id)


def keep(snap_id: str = "") -> dict[str, Any]:
    global _SNAP
    if not snap_id or snap_id == _SNAP:
        _SNAP = ""
    note("Wijzigingen gehouden.")
    return {"ok": True}


def _git(root: Path, *args: str) -> str:
    if args and args[0] == "push":
        raise RuntimeError("Push naar internet staat uit tot je ja zegt in de app.")
    proc = subprocess.run(["git", "-C", str(root), *args], capture_output=True, text=True, timeout=20)
    out = ((proc.stdout or "") + (proc.stderr or "")).strip()
    if proc.returncode != 0:
        raise RuntimeError(out or "Git lukte niet.")
    return out


def git_status(raw: str) -> dict[str, Any]:
    root = _root(raw)
    if not (root / ".git").exists():
        return {"repo": False, "text": "Deze werkmap is nog geen lokale git-map."}
    text = _git(root, "status", "--short", "--branch")
    branch = text.splitlines()[0].replace("## ", "").split("...")[0] if text else "master"
    return {"repo": True, "branch": branch, "text": text or "Schoon."}


def git_init(raw: str) -> dict[str, Any]:
    root = _root(raw)
    if not (root / ".git").exists():
        _git(root, "init")
        note("Lokale git-map gemaakt.")
    return git_status(raw)


def git_branch(raw: str, name: str) -> dict[str, Any]:
    root = _root(raw)
    clean = re.sub(r"[^a-zA-Z0-9._/-]", "-", (name or "").strip())[:60]
    if not clean:
        raise RuntimeError("Geef een naam voor de branch.")
    git_init(raw)
    _git(root, "checkout", "-B", clean)
    note("Branch " + clean)
    return git_status(raw)


def git_commit(raw: str, message: str) -> dict[str, Any]:
    root = _root(raw)
    text = (message or "").strip() or "Lokale wijziging"
    git_init(raw)
    _git(root, "add", "-A")
    env = os.environ.copy()
    env.setdefault("GIT_AUTHOR_NAME", "VIT AI system")
    env.setdefault("GIT_AUTHOR_EMAIL", "lokaal@vit.local")
    env.setdefault("GIT_COMMITTER_NAME", env["GIT_AUTHOR_NAME"])
    env.setdefault("GIT_COMMITTER_EMAIL", env["GIT_AUTHOR_EMAIL"])
    proc = subprocess.run(
        ["git", "-C", str(root), "commit", "-m", text],
        capture_output=True,
        text=True,
        timeout=20,
        env=env,
    )
    out = ((proc.stdout or "") + (proc.stderr or "")).strip()
    if proc.returncode != 0 and "nothing to commit" not in out:
        raise RuntimeError(out or "Commit lukte niet.")
    note("Lokaal gecommit.")
    return git_status(raw)


def git_push(raw: str, confirm: bool = False) -> dict[str, Any]:
    if not confirm:
        raise RuntimeError("Push naar internet staat uit tot je ja zegt in de app.")
    root = _root(raw)
    proc = subprocess.run(
        ["git", "-C", str(root), "push"],
        capture_output=True,
        text=True,
        timeout=40,
    )
    out = ((proc.stdout or "") + (proc.stderr or "")).strip()
    if proc.returncode != 0:
        raise RuntimeError(out or "Push lukte niet.")
    note("Push uitgevoerd na ja.")
    return {"ok": True, "text": out or "Push klaar."}


def _brand_css(brand: dict[str, Any]) -> str:
    color = str(brand.get("color") or "#0f6e56")
    ink = str(brand.get("ink") or "#14201c")
    font = str(brand.get("font") or "Georgia, serif")
    return (
        f":root {{ --kleur: {color}; --inkt: {ink}; --letter: {font}; }}\n"
        "body { margin: 0; font-family: var(--letter); color: var(--inkt); background: #f7f4ee; }\n"
        "header, footer { background: var(--kleur); color: white; padding: 16px 24px; }\n"
        "main { max-width: 880px; margin: 0 auto; padding: 28px 20px; }\n"
        "a { color: var(--kleur); }\n"
        "button, .knop { background: var(--kleur); color: white; border: 0; border-radius: 999px; padding: 10px 16px; }\n"
        "form { display: grid; gap: 10px; max-width: 420px; }\n"
        "input, textarea { padding: 10px; border: 1px solid #d7d1c6; border-radius: 10px; }\n"
    )


def apply_template(raw: str, kind: str, brand: dict[str, Any] | None = None) -> dict[str, Any]:
    root = _root(raw)
    kind = kind if kind in {"website", "landing", "app"} else "website"
    if any(root.iterdir()):
        raise RuntimeError("De werkmap is niet leeg. Kies een lege map voor een startpunt.")
    brand = brand or {}
    title = str(brand.get("name") or "Nieuwe site")
    (root / "stijl.css").write_text(_brand_css(brand), encoding="utf-8")
    if kind == "landing":
        (root / "index.html").write_text(
            f"""<!DOCTYPE html>
<html lang="nl">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <title>{title}</title>
  <link rel="stylesheet" href="stijl.css">
</head>
<body>
  <header><strong>{title}</strong></header>
  <main>
    <h1>{title}</h1>
    <p>Een korte landingspagina. Pas de tekst aan en kijk de preview.</p>
    <p><a class="knop" href="#contact">Neem contact op</a></p>
    <form id="contact">
      <label>Naam <input name="naam" required></label>
      <label>Bericht <textarea name="bericht" required></textarea></label>
      <button type="submit">Versturen</button>
    </form>
  </main>
  <footer>Lokaal gebouwd</footer>
</body>
</html>
""",
            encoding="utf-8",
        )
    elif kind == "app":
        db = root / "data.sqlite"
        conn = sqlite3.connect(db)
        conn.execute("CREATE TABLE taken (id INTEGER PRIMARY KEY, titel TEXT NOT NULL, klaar INTEGER NOT NULL DEFAULT 0)")
        conn.execute("INSERT INTO taken (titel) VALUES ('Eerste taak')")
        conn.commit()
        conn.close()
        (root / ".env").write_text("APP_NAAM=" + title + "\nAPP_GEHEIM=lokaal-niet-delen\n", encoding="utf-8")
        (root / "index.html").write_text(
            f"""<!DOCTYPE html>
<html lang="nl">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <title>{title}</title>
  <link rel="stylesheet" href="stijl.css">
</head>
<body>
  <header><strong>{title}</strong></header>
  <main>
    <h1>Taken</h1>
    <p>Een kleine lokale applicatie. De gegevens staan in data.sqlite.</p>
    <ul id="lijst"><li>Eerste taak</li></ul>
    <form id="nieuw">
      <label>Nieuwe taak <input name="titel" required></label>
      <button type="submit">Toevoegen</button>
    </form>
  </main>
</body>
</html>
""",
            encoding="utf-8",
        )
    else:
        (root / "index.html").write_text(
            f"""<!DOCTYPE html>
<html lang="nl">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <title>{title}</title>
  <link rel="stylesheet" href="stijl.css">
</head>
<body>
  <header><strong>{title}</strong> · <a href="contact.html">Contact</a></header>
  <main>
    <h1>Welkom bij {title}</h1>
    <p>Een lokale website. Pas de pagina's aan en bekijk de preview.</p>
  </main>
  <footer>Lokaal gebouwd</footer>
</body>
</html>
""",
            encoding="utf-8",
        )
        (root / "contact.html").write_text(
            f"""<!DOCTYPE html>
<html lang="nl">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <title>Contact · {title}</title>
  <link rel="stylesheet" href="stijl.css">
</head>
<body>
  <header><a href="index.html">{title}</a></header>
  <main>
    <h1>Contact</h1>
    <form>
      <label>Naam <input name="naam" required></label>
      <label>E-mail <input name="email" type="email" required></label>
      <button type="submit">Versturen</button>
    </form>
  </main>
</body>
</html>
""",
            encoding="utf-8",
        )
    (root / "404.html").write_text(
        "<!DOCTYPE html><html lang=\"nl\"><head><meta charset=\"utf-8\"><title>Niet gevonden</title></head><body><h1>Pagina niet gevonden</h1></body></html>\n",
        encoding="utf-8",
    )
    note("Startpunt gezet: " + kind)
    return {"ok": True, "kind": kind, "files": [str(path.relative_to(root)) for path in _files(root)]}


def search(raw: str, query: str) -> list[dict[str, str]]:
    root = _root(raw)
    needle = (query or "").strip().lower()
    if not needle:
        return []
    hits = []
    for path in _files(root):
        if path.stat().st_size > 400_000:
            continue
        text = path.read_text(encoding="utf-8", errors="ignore")
        if needle in path.name.lower() or needle in text.lower():
            hits.append({"path": str(path.relative_to(root))})
        if len(hits) >= 40:
            break
    return hits


def databases(raw: str) -> list[str]:
    root = _root(raw)
    found = []
    for path in _files(root):
        if path.suffix.lower() in {".sqlite", ".db", ".sqlite3"}:
            found.append(str(path.relative_to(root)))
    return found


def table_rows(raw: str, database: str, table: str = "") -> dict[str, Any]:
    root = _root(raw)
    from app.tools import _inside

    path = _inside(root, database)
    if not path.is_file():
        raise RuntimeError("Database niet gevonden.")
    conn = sqlite3.connect(f"file:{path}?mode=ro", uri=True)
    try:
        tables = [row[0] for row in conn.execute("SELECT name FROM sqlite_master WHERE type='table' ORDER BY name")]
        chosen = table if table in tables else (tables[0] if tables else "")
        rows = []
        columns: list[str] = []
        if chosen:
            cur = conn.execute(f'SELECT * FROM "{chosen}" LIMIT 30')
            columns = [item[0] for item in cur.description or []]
            for row in cur.fetchall():
                item = {}
                for key, value in zip(columns, row):
                    if re.search(r"wachtwoord|password|geheim|secret|token", key, re.I):
                        item[key] = "weggelaten"
                    else:
                        item[key] = value
                rows.append(item)
        return {"database": database, "tables": tables, "table": chosen, "columns": columns, "rows": rows}
    finally:
        conn.close()


def env_keys(raw: str) -> list[str]:
    root = _root(raw)
    path = root / ".env"
    if not path.is_file():
        return []
    keys = []
    for line in path.read_text(encoding="utf-8", errors="replace").splitlines():
        match = SECRET_LINE.match(line)
        if match:
            keys.append(match.group(1).replace("export ", "").strip())
    return keys


def _parts_dir() -> Path:
    path = home() / "onderdelen"
    path.mkdir(parents=True, exist_ok=True)
    return path


def list_parts() -> list[dict[str, str]]:
    items = []
    for path in sorted(_parts_dir().glob("*.html")):
        items.append({"name": path.stem, "html": path.read_text(encoding="utf-8")})
    if not items:
        defaults = {
            "kop": "<header><strong>Naam</strong></header>",
            "voet": "<footer>Lokaal gebouwd</footer>",
            "formulier": "<form><label>Naam <input name=\"naam\" required></label><button type=\"submit\">Versturen</button></form>",
            "knop": "<a class=\"knop\" href=\"#\">Verder</a>",
        }
        for name, html in defaults.items():
            (_parts_dir() / f"{name}.html").write_text(html, encoding="utf-8")
            items.append({"name": name, "html": html})
    return items


def save_part(name: str, html: str) -> list[dict[str, str]]:
    clean = re.sub(r"[^a-zA-Z0-9_-]", "-", (name or "").strip())[:40]
    if not clean:
        raise RuntimeError("Geef het onderdeel een naam.")
    (_parts_dir() / f"{clean}.html").write_text(html or "", encoding="utf-8")
    return list_parts()


def checklist(raw: str) -> dict[str, Any]:
    root = _root(raw)
    items = []

    def add(name: str, ok: bool, detail: str) -> None:
        items.append({"name": name, "ok": ok, "detail": detail})

    index = root / "index.html"
    add("Startpagina", index.is_file(), "index.html" if index.is_file() else "index.html ontbreekt")
    html = index.read_text(encoding="utf-8", errors="replace") if index.is_file() else ""
    add("Paginatitel", "<title>" in html.lower() and "</title>" in html.lower(), "Titel in de startpagina")
    add("Mobiel", "viewport" in html.lower(), "Viewport voor telefoon")
    missing = []
    for path in _files(root):
        if path.suffix.lower() not in {".html", ".htm"}:
            continue
        text = path.read_text(encoding="utf-8", errors="replace")
        for href in re.findall(r"""(?:href|src)=["']([^"']+)["']""", text, re.I):
            if href.startswith(("http://", "https://", "mailto:", "#", "data:")):
                continue
            target = (path.parent / href.split("?")[0]).resolve()
            if not target.exists():
                missing.append(href)
    add("Lokale links", not missing, "Alles gevonden" if not missing else "Ontbreekt: " + ", ".join(missing[:6]))
    forms = list(root.rglob("*.html"))
    form_ok = True
    for path in forms:
        if any(part in SKIP_DIRS for part in path.parts):
            continue
        text = path.read_text(encoding="utf-8", errors="replace")
        if "<form" in text.lower() and "<button" not in text.lower() and "type=\"submit\"" not in text.lower():
            form_ok = False
    add("Formulieren", form_ok, "Formulieren hebben een knop" if form_ok else "Een formulier mist een knop")
    add("Niet gevonden", (root / "404.html").is_file(), "404.html")
    status = preview_status()
    if not status["running"] and index.is_file():
        try:
            status = start_preview(raw)
        except Exception:
            status = preview_status()
    preview_ok = False
    if status["running"]:
        try:
            import urllib.request

            with urllib.request.urlopen(status["url"], timeout=3) as res:
                preview_ok = res.status == 200
        except Exception:
            preview_ok = False
    add("Preview", preview_ok, status["url"] or "Preview staat uit")
    secret_leak = False
    env = root / ".env"
    if env.is_file() and index.is_file() and "APP_GEHEIM" in html:
        secret_leak = True
    add("Geheimen", not secret_leak, "Geen geheim in de startpagina" if not secret_leak else "Een geheim staat in de pagina")
    ok = all(item["ok"] for item in items)
    return {"ok": ok, "items": items}


def gate_needed(raw: str) -> bool:
    if not raw:
        return False
    try:
        root = _root(raw)
    except RuntimeError:
        return False
    return (root / "index.html").is_file()


def stage(raw: str, name: str = "site") -> dict[str, Any]:
    root = _root(raw)
    dest = home() / "staging" / re.sub(r"[^a-zA-Z0-9_-]", "-", name or "site")[:40]
    if dest.exists():
        shutil.rmtree(dest)
    dest.mkdir(parents=True)
    for path in _files(root):
        if is_secret(path):
            continue
        rel = path.relative_to(root)
        target = dest / rel
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(path, target)
    note("Staging klaargezet.")
    return {"ok": True, "path": str(dest), "files": len(list(dest.rglob('*')))}


def publish(raw: str, dest_raw: str, confirm: bool) -> dict[str, Any]:
    if not confirm:
        raise RuntimeError("Productie gaat pas als je ja zegt.")
    staged = stage(raw)
    dest = Path(dest_raw).expanduser()
    if not dest.is_absolute():
        raise RuntimeError("Kies een lokale map voor productie.")
    dest.mkdir(parents=True, exist_ok=True)
    source = Path(staged["path"])
    for path in source.rglob("*"):
        if path.is_file():
            target = dest / path.relative_to(source)
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(path, target)
    note("Lokaal naar productie gezet.")
    return {"ok": True, "path": str(dest)}
