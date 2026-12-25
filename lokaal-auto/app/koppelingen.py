"""Koppelingen zoals Claude, ChatGPT en Cursor: MCP, SSH, terminal en de officiële CLI's."""

from __future__ import annotations

import json
import os
import re
import selectors
import shutil
import subprocess
import time
from pathlib import Path
from typing import Any

from app.paths import ensure_tool_path

SECRETISH = re.compile(r"(?i)(token|secret|password|passwd|api[_-]?key|authorization)\s*[:=]\s*\S+")
LONG_SECRET = re.compile(r"\b[A-Za-z0-9_\-]{32,}\b")
SAFE_SSH = re.compile(r"^[A-Za-z0-9._:@%+=,/-]+$")
BLOCKED = re.compile(
    r"(^|\s)(sudo|passwd|mkfs|dd\s+if=|ssh-keygen|known_hosts|StrictHostKeyChecking\s*=\s*no)\b",
    re.I,
)
GITHUB_MCP = Path(
    "/Applications/AI tools/Claude.app/Contents/Resources/app.asar.unpacked/resources/github-mcp/github-mcp-server"
)
OFFICE_MCP_DIR = Path(
    "/Applications/AI tools/Claude.app/Contents/Resources/app.asar.unpacked/resources/office365-mcp"
)
OFFICE_ASAR = Path("/Applications/AI tools/Claude.app/Contents/Resources/app.asar")
VITVM_MCP_CANDIDATES = (
    Path("/Applications/VIT VM.app/Contents/MacOS/vitvm-mcp"),
    Path.home() / "Applications" / "VIT VM.app" / "Contents" / "MacOS" / "vitvm-mcp",
)
COMPUTER_USE_BIN = (
    Path.home()
    / ".codex"
    / "computer-use"
    / "Codex Computer Use.app"
    / "Contents"
    / "SharedSupport"
    / "SkyComputerUseClient.app"
    / "Contents"
    / "MacOS"
    / "SkyComputerUseClient"
)


def _which(names: list[str]) -> str:
    ensure_tool_path()
    for name in names:
        path = shutil.which(name)
        if path:
            return path
    return ""


def redact(text: str) -> str:
    cleaned = SECRETISH.sub(lambda m: m.group(1) + "=weggelaten", text or "")
    return LONG_SECRET.sub("[weggelaten]", cleaned)


def cli_inventory() -> list[dict[str, Any]]:
    from app import providers

    status = providers.cli_status()
    rows = []
    labels = {
        "claude": ("Claude", ["claude"], "claude auth login"),
        "codex": ("ChatGPT", ["codex"], "codex login"),
        "cursor": ("Cursor", ["agent", "cursor-agent"], "agent login"),
        "antigravity": ("Gemini", ["agy", "gemini"], "agy login"),
        "grok": ("Grok", ["grok"], "grok login"),
    }
    for key, (label, bins, login) in labels.items():
        item = status.get(key) or {}
        binary = _which(bins)
        detail = str(item.get("detail") or ("gevonden" if binary else "niet gevonden"))
        ready = bool(item.get("available") or item.get("ready"))
        if binary and not ready and login not in detail:
            detail = detail + ". Log in met " + login
        rows.append(
            {
                "id": key,
                "name": label,
                "present": bool(binary),
                "ready": ready,
                "detail": detail,
                "login": login,
            }
        )
    return rows


def _json_servers(path: Path, source: str) -> list[dict[str, Any]]:
    if not path.is_file():
        return []
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return []
    servers = data.get("mcpServers") if isinstance(data, dict) else None
    if not isinstance(servers, dict):
        return []
    found = []
    for name, spec in servers.items():
        if not isinstance(spec, dict):
            continue
        found.append(_public_server(str(name), source, spec))
    return found


def _toml_servers(path: Path) -> list[dict[str, Any]]:
    if not path.is_file():
        return []
    try:
        text = path.read_text(encoding="utf-8")
    except OSError:
        return []
    found: list[dict[str, Any]] = []
    current = ""
    spec: dict[str, Any] = {}
    def flush() -> None:
        nonlocal spec, current
        if current:
            found.append(_public_server(current, "chatgpt", spec))
        spec = {}
        current = ""
    for line in text.splitlines():
        raw = line.strip()
        if raw.startswith("[mcp_servers.") and raw.endswith("]") and ".env" not in raw:
            flush()
            current = raw[len("[mcp_servers.") : -1]
            continue
        if raw.startswith("[") and current:
            if not raw.startswith("[mcp_servers." + current):
                flush()
            continue
        if not current or "=" not in raw or raw.startswith("#"):
            continue
        key, value = raw.split("=", 1)
        key = key.strip()
        value = value.strip().strip('"').strip("'")
        if key in {"command", "url"}:
            spec[key] = value
        elif key == "args":
            spec["args"] = re.findall(r'"([^"]*)"', raw) or []
    flush()
    return found


def _public_server(name: str, source: str, spec: dict[str, Any]) -> dict[str, Any]:
    command = str(spec.get("command") or "")
    url = str(spec.get("url") or "")
    return {
        "name": name,
        "source": source,
        "kind": "http" if url else "stdio",
        "command": Path(command).name if command else "",
        "url_set": bool(url),
        "has_env": bool(spec.get("env")),
    }


def _disabled(spec: dict[str, Any]) -> bool:
    value = spec.get("enabled")
    if value is False:
        return True
    if isinstance(value, str) and value.strip().lower() in {"false", "0", "no", "off"}:
        return True
    return False


def _asar_extract_office() -> Path | None:
    if not OFFICE_ASAR.is_file():
        return None
    from app.paths import home

    dest = home() / "mcp" / "office365"
    marker = dest / "office365-mcp-stdio.mjs"
    if marker.is_file() and marker.stat().st_size > 1000:
        return dest
    try:
        import struct

        data = OFFICE_ASAR.read_bytes()
        header_size = struct.unpack("<I", data[4:8])[0]
        str_size = struct.unpack("<I", data[12:16])[0]
        header = json.loads(data[16 : 16 + str_size].decode("utf-8"))
        base = 8 + header_size
        folder = header["files"]["resources"]["files"]["office365-mcp"]["files"]
    except (OSError, KeyError, ValueError, json.JSONDecodeError, struct.error):
        return None
    dest.mkdir(parents=True, exist_ok=True)
    for name, meta in folder.items():
        target = dest / name
        if meta.get("unpacked"):
            src = OFFICE_MCP_DIR / name
            if src.is_file():
                target.write_bytes(src.read_bytes())
            continue
        offset = int(meta.get("offset") or 0)
        size = int(meta.get("size") or 0)
        target.write_bytes(data[base + offset : base + offset + size])
    return dest if marker.is_file() else None


def _office_command() -> tuple[str, list[str]]:
    ensure_tool_path()
    node = shutil.which("node") or ""
    extracted = _asar_extract_office()
    if extracted and node:
        script = extracted / "office365-mcp-stdio.mjs"
        if script.is_file():
            return node, [str(script)]
    if not OFFICE_MCP_DIR.is_dir():
        return "", []
    for name in ("office365-mcp-stdio.mjs", "office365-mcp-server", "office365-mcp", "server", "index.js", "mcp.js"):
        path = OFFICE_MCP_DIR / name
        if path.is_file() and (os.access(path, os.X_OK) or path.suffix in {".js", ".mjs"}):
            if path.suffix in {".js", ".mjs"}:
                return (node, [str(path)]) if node else ("", [])
            return str(path), []
    return "", []


def _existing_command(command: str) -> str:
    path = Path(command)
    if command and path.is_file():
        return command
    name = path.name
    if name == "vitvm-mcp":
        for candidate in VITVM_MCP_CANDIDATES:
            if candidate.is_file():
                return str(candidate)
    return command


def _enabled_codex_plugins() -> set[str]:
    path = Path.home() / ".codex" / "config.toml"
    enabled: set[str] = set()
    if not path.is_file():
        return enabled
    current = ""
    try:
        lines = path.read_text(encoding="utf-8").splitlines()
    except OSError:
        return enabled
    for line in lines:
        raw = line.strip()
        if raw.startswith('[plugins."') and raw.endswith('"]') and ".mcp_servers." not in raw:
            current = raw[len('[plugins."') : -2]
            continue
        if current and raw.startswith("enabled"):
            if raw.split("=", 1)[-1].strip().lower() == "true":
                enabled.add(current)
            current = ""
    return enabled


def _plugin_mcp(found: dict[str, dict[str, Any]]) -> None:
    cache = Path.home() / ".codex" / "plugins" / "cache"
    enabled = _enabled_codex_plugins()
    if not cache.is_dir():
        return
    for mcp_path in cache.rglob(".mcp.json"):
        plugin_name = mcp_path.parents[1].name if len(mcp_path.parents) >= 2 else ""
        market_plugin = ""
        for item in enabled:
            if item.split("@", 1)[0] == plugin_name:
                market_plugin = item
                break
        if not market_plugin:
            continue
        try:
            data = json.loads(mcp_path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            continue
        servers = data.get("mcpServers") if isinstance(data, dict) else None
        if not isinstance(servers, dict):
            continue
        for name, spec in servers.items():
            if not isinstance(spec, dict) or _disabled(spec) or str(name) in found:
                continue
            command = str(spec.get("command") or "")
            cwd = str(spec.get("cwd") or "")
            if cwd in {".", ""}:
                spec = {**spec, "cwd": str(mcp_path.parent)}
            elif cwd and not Path(cwd).is_absolute():
                spec = {**spec, "cwd": str((mcp_path.parent / cwd).resolve())}
            if command and not command.startswith("/") and command not in {"node", "python3", "python"}:
                candidate = (mcp_path.parent / command).resolve()
                if candidate.exists():
                    spec = {**spec, "command": str(candidate)}
            found[str(name)] = {**spec, "_source": "chatgpt-plugin"}
    if "computer-use@openai-bundled" in enabled and COMPUTER_USE_BIN.is_file() and "computer-use" not in found:
        found["computer-use"] = {
            "command": str(COMPUTER_USE_BIN),
            "args": ["mcp"],
            "cwd": str(Path.home() / ".codex" / "computer-use"),
            "_source": "chatgpt-plugin",
        }


def _raw_servers(workspace: str = "") -> dict[str, dict[str, Any]]:
    found: dict[str, dict[str, Any]] = {}
    files = [
        (Path.home() / ".cursor" / "mcp.json", "cursor"),
        (Path.home() / ".claude.json", "claude"),
        (Path.home() / "Library" / "Application Support" / "Claude" / "claude_desktop_config.json", "claude-app"),
    ]
    if workspace:
        files.append((Path(workspace).expanduser() / ".cursor" / "mcp.json", "werkmap"))
    for path, source in files:
        if not path.is_file():
            continue
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            continue
        servers = data.get("mcpServers") if isinstance(data, dict) else None
        if not isinstance(servers, dict):
            continue
        for name, spec in servers.items():
            if not isinstance(spec, dict) or _disabled(spec):
                continue
            command = _existing_command(str(spec.get("command") or ""))
            if command:
                spec = {**spec, "command": command}
            current_spec = found.get(str(name))
            if current_spec:
                old = str(current_spec.get("command") or "")
                if old and Path(old).is_file():
                    continue
                if command and Path(command).is_file():
                    found[str(name)] = {**spec, "_source": source}
                continue
            found[str(name)] = {**spec, "_source": source}
    toml = Path.home() / ".codex" / "config.toml"
    if toml.is_file():
        current = ""
        spec: dict[str, Any] = {}
        def flush() -> None:
            nonlocal spec, current
            if current and current not in found and not _disabled(spec):
                found[current] = {**spec, "_source": "chatgpt"}
            spec = {}
            current = ""
        try:
            lines = toml.read_text(encoding="utf-8").splitlines()
        except OSError:
            lines = []
        in_env = False
        for line in lines:
            raw = line.strip()
            if raw.startswith("[mcp_servers.") and raw.endswith(".env]"):
                name = raw[len("[mcp_servers.") : -len(".env]")]
                if current and current != name:
                    flush()
                    current = name
                elif not current:
                    current = name
                in_env = True
                continue
            if raw.startswith("[mcp_servers.") and raw.endswith("]") and not raw.endswith(".env]"):
                flush()
                in_env = False
                current = raw[len("[mcp_servers.") : -1]
                continue
            if raw.startswith("[") and current and not raw.startswith("[mcp_servers." + current):
                flush()
                in_env = False
                continue
            if not current or "=" not in raw:
                continue
            key, value = raw.split("=", 1)
            key = key.strip()
            value = value.strip()
            if len(value) >= 2 and value[0] == value[-1] and value[0] in {'"', "'"}:
                value = value[1:-1]
            if in_env:
                env = spec.setdefault("env", {})
                if isinstance(env, dict):
                    env[key] = value
                continue
            if key in {"command", "url", "cwd"}:
                spec[key] = _existing_command(value) if key == "command" else value
            elif key == "args":
                spec["args"] = re.findall(r'"([^"]*)"', line)
            elif key == "enabled":
                spec["enabled"] = value.lower() == "true"
            elif key == "startup_timeout_sec":
                try:
                    spec["timeout"] = float(value)
                except ValueError:
                    pass
        flush()
    _plugin_mcp(found)
    if GITHUB_MCP.is_file() and os.access(GITHUB_MCP, os.X_OK) and "github" not in found:
        found["github"] = {"command": str(GITHUB_MCP), "args": ["stdio"], "_source": "claude-app"}
    office_cmd, office_args = _office_command()
    if office_cmd and "office365" not in found:
        cwd = str(Path(office_args[0]).parent) if office_args else str(OFFICE_MCP_DIR)
        found["office365"] = {
            "command": office_cmd,
            "args": office_args,
            "cwd": cwd,
            "timeout": 20,
            "_source": "claude-app",
        }
    if "vitvm" in found:
        found["vitvm"]["command"] = _existing_command(str(found["vitvm"].get("command") or ""))
    if "computer-use" in found:
        found["computer-use"]["timeout"] = 40
    if "cua_repl" in found:
        found["cua_repl"]["timeout"] = max(float(found["cua_repl"].get("timeout") or 0), 40)
    if "node_repl" in found:
        found["node_repl"]["timeout"] = max(float(found["node_repl"].get("timeout") or 0), 40)
    return {name: spec for name, spec in found.items() if not _disabled(spec)}


def mcp_servers(workspace: str = "") -> list[dict[str, Any]]:
    raw = _raw_servers(workspace)
    items = []
    for name, spec in raw.items():
        items.append(_public_server(name, str(spec.get("_source") or ""), spec))
    items.sort(key=lambda item: (item["source"], item["name"]))
    return items


MCP_TIMEOUT = 12.0


def _stdio_wait(proc: subprocess.Popen[str], deadline: float) -> None:
    remaining = deadline - time.monotonic()
    if remaining <= 0:
        raise RuntimeError("MCP-server gaf geen antwoord op tijd.")
    if not proc.stdout:
        raise RuntimeError("MCP-server gaf geen antwoord.")
    watcher = selectors.DefaultSelector()
    try:
        watcher.register(proc.stdout, selectors.EVENT_READ)
        if not watcher.select(remaining):
            raise RuntimeError("MCP-server gaf geen antwoord op tijd.")
    finally:
        watcher.close()


def _stdio_read_line(proc: subprocess.Popen[str], deadline: float) -> str:
    _stdio_wait(proc, deadline)
    assert proc.stdout
    line = proc.stdout.readline()
    if not line:
        raise RuntimeError("MCP-server gaf geen antwoord.")
    return line


def _stdio_read_exact(proc: subprocess.Popen[str], length: int, deadline: float) -> str:
    assert proc.stdout
    chunks: list[str] = []
    left = length
    while left > 0:
        _stdio_wait(proc, deadline)
        piece = proc.stdout.read(left)
        if not piece:
            raise RuntimeError("MCP-server gaf geen antwoord.")
        chunks.append(piece)
        left -= len(piece)
    return "".join(chunks)


def _stdio_read(proc: subprocess.Popen[str], want_id: int | None, deadline: float) -> dict[str, Any]:
    while True:
        line = _stdio_read_line(proc, deadline)
        stripped = line.strip()
        if not stripped:
            continue
        if stripped.lower().startswith("content-length:"):
            length = int(stripped.split(":", 1)[1].strip() or 0)
            while True:
                header = _stdio_read_line(proc, deadline)
                if header in {"\r\n", "\n"}:
                    break
            raw = _stdio_read_exact(proc, length, deadline) if length else ""
        elif stripped.startswith("{"):
            raw = stripped
        else:
            continue
        try:
            data = json.loads(raw or "{}")
        except json.JSONDecodeError:
            continue
        if not isinstance(data, dict):
            continue
        if want_id is None:
            return data
        if data.get("id") == want_id:
            return data


def _stop_proc(proc: subprocess.Popen[str]) -> None:
    if proc.poll() is not None:
        return
    proc.kill()
    try:
        proc.wait(timeout=3)
    except Exception:
        pass


def _rpc_stdio(spec: dict[str, Any], method: str, params: dict[str, Any] | None = None) -> dict[str, Any]:
    command = str(spec.get("command") or "").strip()
    if not command:
        raise RuntimeError("Deze MCP-server heeft geen startcommando.")
    args = [str(item) for item in (spec.get("args") or [])]
    env = os.environ.copy()
    extra = spec.get("env")
    if isinstance(extra, dict):
        for key, value in extra.items():
            env[str(key)] = str(value)
    cwd = str(spec.get("cwd") or "") or None
    try:
        proc = subprocess.Popen(
            [command, *args],
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            env=env,
            cwd=cwd,
            text=True,
            bufsize=1,
        )
    except FileNotFoundError as exc:
        raise RuntimeError("MCP-startbestand ontbreekt: " + Path(command).name) from exc
    except OSError as exc:
        raise RuntimeError("MCP-server kon niet starten.") from exc
    assert proc.stdin and proc.stdout
    newline = {"value": True}

    def send(payload: dict[str, Any]) -> None:
        body = json.dumps(payload)
        if newline["value"]:
            proc.stdin.write(body + "\n")
        else:
            proc.stdin.write(f"Content-Length: {len(body.encode())}\r\n\r\n{body}")
        proc.stdin.flush()

    init = {
        "jsonrpc": "2.0",
        "id": 1,
        "method": "initialize",
        "params": {
            "protocolVersion": "2024-11-05",
            "capabilities": {},
            "clientInfo": {"name": "vit-ai-system", "version": "0.6"},
        },
    }
    timeout = float(spec.get("timeout") or MCP_TIMEOUT)
    deadline = time.monotonic() + timeout
    reply: dict[str, Any] = {}
    try:
        send(init)
        try:
            first_wait = timeout if timeout > MCP_TIMEOUT else min(3.0, timeout)
            _stdio_read(proc, 1, min(deadline, time.monotonic() + first_wait))
        except RuntimeError:
            _stop_proc(proc)
            proc = subprocess.Popen(
                [command, *args],
                stdin=subprocess.PIPE,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                env=env,
                cwd=cwd,
                text=True,
                bufsize=1,
            )
            assert proc.stdin and proc.stdout
            newline["value"] = False
            deadline = time.monotonic() + timeout
            send(init)
            _stdio_read(proc, 1, deadline)
        send({"jsonrpc": "2.0", "method": "notifications/initialized"})
        send({"jsonrpc": "2.0", "id": 2, "method": method, "params": params or {}})
        reply = _stdio_read(proc, 2, deadline)
    except RuntimeError as exc:
        err = ""
        _stop_proc(proc)
        try:
            if proc.stderr:
                err = redact((proc.stderr.read() or "")[:400])
        except Exception:
            err = ""
        low = err.lower()
        if "authentication required" in low or "gh auth" in low:
            raise RuntimeError("MCP-server mist login. Log in met gh auth login.") from exc
        if err.strip():
            first = err.strip().splitlines()[0][:180]
            raise RuntimeError(str(exc) + " " + first) from exc
        raise
    finally:
        _stop_proc(proc)
    if reply.get("error"):
        message = reply["error"].get("message") if isinstance(reply["error"], dict) else "MCP-fout"
        raise RuntimeError(str(message or "MCP-fout"))
    result = reply.get("result")
    return result if isinstance(result, dict) else {}


def _rpc_http(spec: dict[str, Any], method: str, params: dict[str, Any] | None = None) -> dict[str, Any]:
    import httpx

    url = str(spec.get("url") or "").strip()
    if not url:
        raise RuntimeError("Deze MCP-server heeft geen adres.")
    headers = {"Content-Type": "application/json", "Accept": "application/json"}
    extra = spec.get("headers")
    if isinstance(extra, dict):
        for key, value in extra.items():
            headers[str(key)] = str(value)
    payload = {"jsonrpc": "2.0", "id": 1, "method": method, "params": params or {}}
    try:
        response = httpx.post(url, json=payload, headers=headers, timeout=20.0)
    except httpx.HTTPError as exc:
        raise RuntimeError("MCP-server is niet bereikbaar.") from exc
    if response.status_code >= 400:
        raise RuntimeError("MCP-server gaf geen antwoord (" + str(response.status_code) + ").")
    try:
        data = response.json()
    except ValueError as exc:
        raise RuntimeError("MCP-server gaf geen JSON terug.") from exc
    if not isinstance(data, dict):
        raise RuntimeError("MCP-server gaf geen bruikbaar antwoord.")
    if data.get("error"):
        message = data["error"].get("message") if isinstance(data["error"], dict) else "MCP-fout"
        raise RuntimeError(str(message or "MCP-fout"))
    result = data.get("result")
    return result if isinstance(result, dict) else {}


def _mcp_rpc(name: str, method: str, params: dict[str, Any] | None = None, workspace: str = "") -> dict[str, Any]:
    servers = _raw_servers(workspace)
    spec = servers.get(name)
    if not spec:
        raise RuntimeError("Onbekende MCP-server.")
    try:
        if spec.get("url"):
            return _rpc_http(spec, method, params)
        return _rpc_stdio(spec, method, params)
    except RuntimeError as exc:
        raise RuntimeError(name + ": " + str(exc)) from exc


def mcp_tools(name: str, workspace: str = "") -> dict[str, Any]:
    result = _mcp_rpc(name, "tools/list", {}, workspace)
    tools = []
    for item in result.get("tools") or []:
        if isinstance(item, dict) and item.get("name"):
            tools.append({"name": str(item.get("name")), "description": str(item.get("description") or "")[:200]})
    return {"ok": True, "server": name, "tools": tools}


def mcp_call(name: str, tool: str, arguments: dict[str, Any] | None = None, workspace: str = "") -> dict[str, Any]:
    result = _mcp_rpc(
        name,
        "tools/call",
        {"name": tool, "arguments": arguments or {}},
        workspace,
    )
    parts = []
    for item in result.get("content") or []:
        if isinstance(item, dict) and item.get("type") == "text":
            parts.append(str(item.get("text") or ""))
    text = redact("\n".join(parts).strip())
    return {"ok": not bool(result.get("isError")), "server": name, "tool": tool, "text": text[:8000]}


def ssh_hosts() -> list[str]:
    path = Path.home() / ".ssh" / "config"
    if not path.is_file():
        return []
    hosts: list[str] = []
    try:
        lines = path.read_text(encoding="utf-8", errors="replace").splitlines()
    except OSError:
        return []
    for line in lines:
        text = line.strip()
        if not text.lower().startswith("host "):
            continue
        for host in text.split()[1:]:
            if "*" in host or "?" in host or host.startswith("!"):
                continue
            if host not in hosts:
                hosts.append(host)
    return hosts


def ssh_run(host: str, command: str) -> dict[str, Any]:
    host = (host or "").strip()
    command = (command or "").strip()
    if host not in ssh_hosts():
        raise RuntimeError("Deze SSH-host staat niet in ~/.ssh/config.")
    if not command or BLOCKED.search(command) or "\n" in command:
        raise RuntimeError("Dit SSH-commando mag niet.")
    if not SAFE_SSH.search(command.split()[0].lstrip("(")):
        raise RuntimeError("Dit SSH-commando mag niet.")
    try:
        proc = subprocess.run(
            [
                "ssh",
                "-o",
                "BatchMode=yes",
                "-o",
                "ConnectTimeout=8",
                "-o",
                "UpdateHostKeys=no",
                host,
                command,
            ],
            capture_output=True,
            text=True,
            timeout=30,
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise RuntimeError("SSH is niet bereikbaar.") from exc
    out = redact(((proc.stdout or "") + "\n" + (proc.stderr or "")).strip())
    return {"ok": proc.returncode == 0, "host": host, "exit": proc.returncode, "text": out[:8000]}


def run_terminal(command: str, workspace: str = "") -> dict[str, Any]:
    from app.tools import run_tool, workspace_root

    command = (command or "").strip()
    if not command:
        raise RuntimeError("Geen commando.")
    root = workspace_root(workspace) if workspace else Path.cwd()
    text = run_tool(root, "run", {"command": command})
    return {"ok": text.startswith("exit 0"), "text": redact(text)[:8000]}


def inventory(workspace: str = "") -> dict[str, Any]:
    clis = cli_inventory()
    servers = mcp_servers(workspace)
    hosts = ssh_hosts()
    missing_login = [item["name"] for item in clis if item["present"] and not item["ready"]]
    from app import vit_systemen

    systems = vit_systemen.catalog()
    return {
        "ok": True,
        "cli": clis,
        "mcp": servers,
        "ssh_hosts": hosts,
        "terminal": True,
        "files": True,
        "needs_login": missing_login,
        "systems": systems,
        "detail": "MCP, SSH, terminal, bestanden en de VIT-systemen op deze Mac zijn beschikbaar. Login doe je zelf met het officiële programma. Ontbrekende geheimen blijven losgekoppeld.",
        "office365": bool(_office_command()[0]),
        "github_mcp": GITHUB_MCP.is_file(),
        "vitvm_mcp": any(path.is_file() for path in VITVM_MCP_CANDIDATES),
    }
