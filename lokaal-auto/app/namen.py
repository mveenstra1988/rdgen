"""Leesbare namen voor geïmporteerde projecten en gesprekken in de interface."""

from __future__ import annotations

import ast
import html
import json
import os
import re
import sqlite3
import threading
from functools import lru_cache
from pathlib import Path
from typing import Any

REDACTED = "[weggelaten]"
_LOCK = threading.Lock()

# Werkmappen van tests, tijdelijke sessies en het oude kwaliteitslab.
SCRATCH = re.compile(
    r"(^|[-/])("
    r"private[-/](tmp|var[-/]folders)"
    r"|tmp"
    r"|var[-/]folders"
    r"|scratch[-/]workspaces"
    r"|scratchpad"
    r"|\.?vit[-/]kwaliteit"
    r"|\.?vit[-/]werker"
    r"|opt[-/]vit[-/]ai[-/]hub"
    r"|empty[-/]window"
    r"|app[-/]Contents[-/]Resources"
    r")($|[-/])"
)
PROBE = re.compile(
    r"^(Dit is een automatische proefbeurt|Antwoord (alleen|uitsluitend)( met)?:|Antwoord met precies|"
    r"Je beoordeelt antwoorden op dezelfde opdracht)",
    re.I,
)
GENERIC = {
    "",
    "import",
    "cursor",
    "codex",
    "claude",
    "chatgpt",
    "chat",
    "new chat",
    "new agent",
    "nieuwe chat",
    "untitled",
    "project",
    "claude-project",
}
ID_LIKE = re.compile(r"^(rollout-[\dT-]+-|agent-)?[0-9a-fA-F-]{16,}$")
DROP_BLOCKS = re.compile(
    r"<(system-reminder|user_info|timestamp|environment_context|INSTRUCTIONS|uploaded_files|attached_files|"
    r"command-message|local-command-caveat|local-command-stdout|user_instructions|permissions instructions|"
    r"image_files|open_and_recently_viewed_files|rules|agent_skills|git_status)(\s[^>]*)?>.*?</\1>",
    re.S,
)
QUERY = re.compile(r"<user_query>(.*?)(</user_query>|$)", re.S)
SCHEDULED = re.compile(r"<scheduled-task\s+name=\"([^\"]+)\"")
COMMAND = re.compile(r"<command-name>(.*?)</command-name>(?:.*?<command-args>(.*?)</command-args>)?", re.S)
JSON_FIELD = re.compile(r'"(title|subject|summary|question|name)"\s*:\s*"((?:[^"\\]|\\.){3,})')
SECRET_VALUE = re.compile(r"(?i)\b(token|secret|password|passwd|wachtwoord|api[_-]?key|authorization)\s*[:=]\s*\S+")
LONG_TOKEN = re.compile(r"[A-Za-z0-9_\-]{32,}")


def _slug(text: str) -> str:
    return re.sub(r"[^A-Za-z0-9]+", "-", text).strip("-")


def is_scratch(path: str) -> bool:
    text = (path or "").strip("-")
    home = str(Path.home())
    home_slug = _slug(home)
    if text.startswith(home + "/"):
        text = text[len(home) + 1 :]
    elif _slug(text).startswith(home_slug + "-"):
        text = _slug(text)[len(home_slug) + 1 :]
    return bool(SCRATCH.search(text))


def _folder_origin(project: dict[str, Any]) -> str:
    origin = str(project.get("origin") or "")
    if not origin or "#" in origin or origin.startswith("codex-project:"):
        return ""
    parent = Path(origin).parent
    if parent.name == "projects" and parent.parent.name in {".claude", ".cursor"}:
        return Path(origin).name
    return ""


def _legacy_name(raw: str) -> str:
    text = (raw or "").strip()
    if not text:
        return "Project"
    cleaned = text.replace("%2F", "/").replace("%2f", "/")
    if cleaned.startswith("-"):
        parts = [part for part in cleaned.split("-") if part]
        if parts:
            return parts[-1][:80]
    return Path(cleaned).name[:80] or cleaned[:80]


@lru_cache(maxsize=512)
def _children(folder: str) -> tuple[tuple[str, str], ...]:
    try:
        names = os.listdir(folder)
    except OSError:
        return ()
    rows = [(_slug(name), name) for name in names if _slug(name)]
    rows.sort(key=lambda row: len(row[0]), reverse=True)
    return tuple(rows)


def _resolve(rest: str, folder: Path) -> tuple[list[str], str]:
    """Zoek de echte mapnamen achter een pad dat met streepjes is gecodeerd."""
    found: list[str] = []
    while rest:
        hit = None
        for slug, name in _children(str(folder)):
            if rest == slug or rest.startswith(slug + "-"):
                candidate = folder / name
                if candidate.is_dir():
                    hit = (slug, name)
                    break
        if not hit:
            break
        found.append(hit[1])
        folder = folder / hit[1]
        rest = rest[len(hit[0]) :].lstrip("-")
    return found, rest


def _cut_worktree(slug: str) -> str:
    return re.split(r"-{1,2}(?:claude-)?worktrees-", slug, maxsplit=1)[0].strip("-")


def _label(parts: list[str], rest: str) -> str:
    rest = _cut_worktree(rest) if rest and not rest.startswith(("worktrees-", "claude-worktrees-")) else ""
    if parts and parts[0].startswith("."):
        if parts[0] in {".worktrees", "worktrees"}:
            parts = parts[1:]
        elif len(parts) > 2 and parts[1] == "worktrees":
            parts = parts[2:]
        if not parts:
            return rest
    if not parts:
        return rest
    top = parts[0]
    tail = [part for part in parts[1:] if part not in {".claude", "worktrees", ".worktrees"}]
    if ".claude" in parts or "worktrees" in parts:
        tail = []
        rest = ""
    extra = "/".join(tail + ([rest] if rest else []))
    return f"{top}/{extra}" if extra else top


@lru_cache(maxsize=4096)
def folder_name(raw: str, home: str) -> str:
    text = (raw or "").strip().replace("%2F", "/").replace("%2f", "/")
    if not text:
        return ""
    if "/" in text:
        return Path(text).name[:80]
    slug = text.strip("-")
    home_path = Path(home)
    home_slug = _slug(home)
    if slug == home_slug:
        return "Thuismap"
    if slug.startswith(home_slug + "-"):
        rest = slug[len(home_slug) + 1 :].lstrip("-")
        parts, left = _resolve(rest, home_path)
        if not parts:
            return _cut_worktree(rest)[:80]
        if len(parts) == 1 and not left:
            return parts[0][:80]
        container = parts[0]
        if container.startswith("."):
            return _label(parts, left)[:80]
        inner = parts[1:]
        if container in {"AI-projecten", "Documents", "Desktop", "Projects", "projects", "repos", "Developer"}:
            return (_label(inner, left) or container)[:80]
        return _label(parts, left)[:80]
    if text.startswith("-"):
        parts, left = _resolve(slug, Path("/"))
        if parts:
            return _label(parts[-1:], left)[:80]
        return _cut_worktree(slug)[:80]
    return text[:80]


def _cursor_workspace(origin: str) -> str:
    marker = Path(origin) / ".workspace-trusted"
    try:
        data = json.loads(marker.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return ""
    return str(data.get("workspacePath") or "") if isinstance(data, dict) else ""


def project_name(project: dict[str, Any]) -> str:
    name = str(project.get("name") or "").strip()
    folder = _folder_origin(project)
    if folder and (not name or name == _legacy_name(folder) or REDACTED in name):
        workspace = _cursor_workspace(str(project.get("origin") or ""))
        if workspace:
            return folder_name("-" + _slug(workspace), str(Path.home())) or name
        return folder_name(folder, str(Path.home())) or name
    if REDACTED in name:
        return _tidy(name) or "Project"
    return name or "Project"


_ROOTS: dict[str, Any] = {"stamp": None, "rows": {}}


def codex_roots() -> dict[str, str]:
    state = Path.home() / ".codex" / "state_5.sqlite"
    try:
        stamp = (str(state), state.stat().st_mtime)
    except OSError:
        return {}
    if _ROOTS["stamp"] == stamp:
        return _ROOTS["rows"]
    rows: dict[str, str] = {}
    try:
        con = sqlite3.connect(f"file:{state}?mode=ro", uri=True)
        try:
            for project_id, path in con.execute("SELECT project_id, path FROM project_roots ORDER BY position DESC"):
                rows[f"codex-project:{project_id}"] = str(path or "")
        finally:
            con.close()
    except sqlite3.Error:
        rows = {}
    _ROOTS.update(stamp=stamp, rows=rows)
    return rows


def project_key(project: dict[str, Any]) -> str:
    origin = str(project.get("origin") or "")
    if origin.startswith("codex-project:"):
        root = codex_roots().get(origin, "")
        return _slug(root).lower() if root else ""
    folder = _folder_origin(project)
    if not folder:
        return ""
    workspace = _cursor_workspace(str(project.get("origin") or ""))
    slug = _slug(workspace) if workspace else _slug(folder)
    return _cut_worktree(slug).lower()


def is_scratch_project(project: dict[str, Any]) -> bool:
    folder = _folder_origin(project)
    return bool(folder) and is_scratch(folder)


def _secretish(token: str) -> bool:
    if ID_LIKE.match(token):
        return True
    words = [part for part in re.split(r"[-_]", token) if part]
    if len(words) >= 3 and all(len(part) <= 24 and (part.isalpha() or part.isdigit()) for part in words):
        return False
    return True


def _tidy(text: str) -> str:
    text = html.unescape(text or "")
    text = SECRET_VALUE.sub(lambda m: m.group(1), text)
    text = text.replace(REDACTED, " ")
    text = LONG_TOKEN.sub(lambda m: " " if _secretish(m.group(0)) else m.group(0), text)
    text = re.sub(r"</?[A-Za-z_][\w-]*>", " ", text)
    text = re.sub(r"[`*#>]+", " ", text)
    text = re.sub(r"\s+", " ", text).strip(" -:,;|/\\.")
    if len(text) > 70:
        cut = text[:70]
        text = (cut.rsplit(" ", 1)[0] if " " in cut[40:] else cut) + "…"
    return text


def _plain(content: str) -> str:
    text = content or ""
    if text.startswith("[{'type'") or text.startswith('[{"type"'):
        try:
            rows = ast.literal_eval(text) if text.startswith("[{'") else json.loads(text)
            if isinstance(rows, list):
                return "\n".join(str(row.get("text") or "") for row in rows if isinstance(row, dict))
        except (ValueError, SyntaxError, MemoryError, RecursionError):
            pass
        found = re.search(r"""['"]text['"]:\s*(['"])(.*?)(?<!\\)\1""", text, re.S)
        if found:
            return found.group(2).replace("\\n", "\n")
    return text


def _usable(text: str) -> bool:
    return len(re.findall(r"[A-Za-zÀ-ÿ]", text or "")) >= 2 and (text or "").lower() not in GENERIC


def _from_message(content: str) -> str:
    text = _plain(content).strip()
    if not text:
        return ""
    scheduled = SCHEDULED.search(text[:200])
    if scheduled:
        return "Geplande taak: " + scheduled.group(1).replace("-", " ")
    query = QUERY.search(text)
    if query:
        text = query.group(1).strip()
    command = COMMAND.search(text)
    if command:
        return _tidy(" ".join(part for part in command.groups() if part))
    text = DROP_BLOCKS.sub(" ", text).strip()
    if not text or text.startswith(("<", "# AGENTS.md", "Launching skill:", "Base directory for this skill:", "[Image:", "Caveat:")):
        return ""
    if text.startswith("[Workflow harness"):
        text = text.split("follows:", 1)[-1].strip()
    for marker in ("## My request for Codex:", "## My request:", "## Gebruiker", "## User"):
        if marker in text:
            text = text.split(marker, 1)[1].strip()
            break
    if text.startswith(("# Files mentioned", "# Files pasted", "[VIT kernkennis", "Achtergrond uit eigen notities")):
        return ""
    if text.startswith(("Background (from the session", "Task (from the session")):
        task = re.search(r"(?m)^Task:\s*\n?(.+)", text)
        if task:
            text = task.group(1)
    if text.startswith("{"):
        field = JSON_FIELD.search(text[:4000])
        if not field:
            return ""
        text = field.group(2)
    line = next((row.strip() for row in text.splitlines() if row.strip()), "")
    if len(line) < 12:
        line = " ".join(text.split())[:120]
    title = _tidy(line)
    return title if _usable(title) else ""


def needs_title(title: str, origin: str = "") -> bool:
    text = (title or "").strip()
    if text.lower() in GENERIC or REDACTED in text or ID_LIKE.match(text):
        return True
    if text.startswith(("<", "{", "[{", "# AGENTS.md", "# Files ", "[VIT kernkennis", "[Workflow harness", "## Gebruiker", "Achtergrond uit eigen")):
        return True
    return bool(origin) and text == Path(origin).stem and "/" in origin


FALLBACK = {key: f"{label}-gesprek" for key, label in (("claude", "Claude"), ("codex", "Codex"), ("cursor", "Cursor"), ("chatgpt", "ChatGPT"))}


def chat_title(title: str, messages: list[str], source: str = "") -> str:
    for content in messages:
        found = _from_message(content)
        if found:
            return found
    cleaned = _tidy(title)
    if _usable(cleaned) and not needs_title(cleaned):
        return cleaned
    return FALLBACK.get(source, "Gesprek")


def is_probe(title: str) -> bool:
    return bool(PROBE.match((title or "").strip()))


def claude_title(origin: str) -> str:
    try:
        data = Path(origin).read_bytes()
    except OSError:
        return ""
    for kind, field in ((b'"type":"custom-title"', "customTitle"), (b'"type":"ai-title"', "aiTitle"), (b'"type":"summary"', "summary")):
        index = data.rfind(kind)
        if index < 0:
            continue
        start = data.rfind(b"\n", 0, index) + 1
        end = data.find(b"\n", index)
        try:
            row = json.loads(data[start : end if end >= 0 else None])
        except ValueError:
            continue
        value = _tidy(str(row.get(field) or "")) if isinstance(row, dict) else ""
        if _usable(value):
            return value
    return ""


_CODEX: dict[str, Any] = {"stamp": None, "rows": {}}


def codex_threads() -> dict[str, dict[str, str]]:
    state = Path.home() / ".codex" / "state_5.sqlite"
    try:
        stamp = (str(state), state.stat().st_mtime)
    except OSError:
        return {}
    with _LOCK:
        if _CODEX["stamp"] == stamp:
            return _CODEX["rows"]
    rows: dict[str, dict[str, str]] = {}
    try:
        con = sqlite3.connect(f"file:{state}?mode=ro", uri=True)
        try:
            cols = {str(row[1]) for row in con.execute("PRAGMA table_info(threads)")}
            wanted = [col if col in cols else "''" for col in ("id", "rollout_path", "name", "cwd", "source")]
            for thread_id, rollout, name, cwd, source in con.execute(f"SELECT {', '.join(wanted)} FROM threads"):
                info = {"name": str(name or ""), "cwd": str(cwd or ""), "source": str(source or "")}
                rows[f"codex-thread:{thread_id}"] = info
                if rollout:
                    rows[str(rollout)] = info
        finally:
            con.close()
    except sqlite3.Error:
        return {}
    with _LOCK:
        _CODEX["stamp"] = stamp
        _CODEX["rows"] = rows
    return rows


def cursor_workspace(content: str) -> str:
    found = re.search(r"Workspace Path: ([^\n]+)", content or "")
    return found.group(1).strip() if found else ""


def hidden_origin(source: str, origin: str) -> bool:
    if not origin:
        return False
    if "/subagents/" in origin:
        return True
    if source == "claude" and "/.claude/projects/" in origin:
        return is_scratch(origin.split("/.claude/projects/", 1)[1].split("/", 1)[0])
    if source == "codex":
        info = codex_threads().get(origin)
        if info:
            return "subagent" in info["source"] or is_scratch(info["cwd"])
    return False
