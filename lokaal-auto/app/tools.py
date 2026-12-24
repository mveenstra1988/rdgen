from __future__ import annotations

import json
import os
import re
import subprocess
from pathlib import Path
from typing import Any

TOOL_RE = re.compile(r"^TOOL\s+([a-z_]+)\s+(\{.*\})\s*$", re.M)

TOOL_HELP = """
Je kunt bestanden in de werkmap gebruiken. Zet een tool op een eigen regel, precies zo:
TOOL list_files {"path":"."}
TOOL read_file {"path":"README.md"}
TOOL search {"query":"zoekterm"}
TOOL write_file {"path":"nieuw.txt","content":"tekst"}
TOOL run {"command":"pytest -q"}
Na de tooluitslag ga je verder. Als je klaar bent, antwoord je zonder TOOL-regel.
Blijf binnen de werkmap. Gebruik geen sudo.
""".strip()


def workspace_root(raw: str) -> Path:
    path = Path(raw).expanduser().resolve()
    if not path.is_dir():
        raise RuntimeError("Kies eerst een bestaande werkmap.")
    return path


def _inside(root: Path, raw: str) -> Path:
    target = (root / raw).resolve() if not os.path.isabs(raw) else Path(raw).resolve()
    if target != root and root not in target.parents:
        raise RuntimeError("Dat pad ligt buiten de werkmap.")
    return target


def parse_tools(text: str) -> list[tuple[str, dict[str, Any]]]:
    found = []
    for match in TOOL_RE.finditer(text or ""):
        try:
            payload = json.loads(match.group(2))
        except json.JSONDecodeError:
            continue
        if isinstance(payload, dict):
            found.append((match.group(1), payload))
    return found


def run_tool(root: Path, name: str, payload: dict[str, Any]) -> str:
    if name == "list_files":
        folder = _inside(root, str(payload.get("path") or "."))
        if not folder.is_dir():
            return "Geen map."
        names = sorted(p.name + ("/" if p.is_dir() else "") for p in folder.iterdir())
        return "\n".join(names[:200]) or "Leeg."
    if name == "read_file":
        path = _inside(root, str(payload.get("path") or ""))
        if not path.is_file():
            return "Bestand niet gevonden."
        text = path.read_text(encoding="utf-8", errors="replace")
        return text[:12000]
    if name == "search":
        query = str(payload.get("query") or "").strip()
        if not query:
            return "Geen zoekterm."
        hits = []
        for path in root.rglob("*"):
            if not path.is_file() or path.stat().st_size > 400_000:
                continue
            try:
                text = path.read_text(encoding="utf-8", errors="ignore")
            except OSError:
                continue
            if query.lower() in text.lower():
                hits.append(str(path.relative_to(root)))
            if len(hits) >= 30:
                break
        return "\n".join(hits) or "Niets gevonden."
    if name == "write_file":
        path = _inside(root, str(payload.get("path") or ""))
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(str(payload.get("content") or ""), encoding="utf-8")
        return f"Geschreven: {path.relative_to(root)}"
    if name == "run":
        command = str(payload.get("command") or "").strip()
        if not command or command.startswith("sudo") or " sudo " in command:
            return "Dit commando mag niet."
        proc = subprocess.run(
            command,
            shell=True,
            cwd=root,
            capture_output=True,
            text=True,
            timeout=40,
        )
        out = ((proc.stdout or "") + "\n" + (proc.stderr or "")).strip()
        return f"exit {proc.returncode}\n{out[:8000]}"
    return f"Onbekende tool: {name}"
