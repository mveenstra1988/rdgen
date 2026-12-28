"""Kiest de poort van VIT AI system en herkent een draaiende app via /api/health."""

from __future__ import annotations

import hashlib
import http.client
import json
import os
import signal
import socket
import subprocess
import sys
import time
from pathlib import Path

APP_NAME = "VIT AI system"
APP_VERSION = "0.6.3"


def _build_id() -> str:
    root = Path(__file__).resolve().parent.parent
    digest = hashlib.sha256(APP_VERSION.encode())
    files = sorted((root / "app").glob("*.py")) + sorted(p for p in (root / "web").rglob("*") if p.is_file())
    for path in files:
        digest.update(str(path.relative_to(root)).encode())
        digest.update(path.read_bytes())
    return digest.hexdigest()[:16]


# Vastgelegd bij het starten, zodat een server die op schijf is vervangen zijn oude versie meldt.
BUILD = _build_id()
DEFAULT_PORT = 8788
FALLBACK_RANGE = 100


def server_port() -> int:
    raw = os.environ.get("LOKAAL_AUTO_PORT", "").strip()
    try:
        port = int(raw) if raw else DEFAULT_PORT
    except ValueError:
        return DEFAULT_PORT
    return port if 0 < port < 65536 else DEFAULT_PORT


def health_of(port: int, timeout: float = 1.5) -> dict | None:
    con = http.client.HTTPConnection("127.0.0.1", port, timeout=timeout)
    try:
        con.request("GET", "/api/health")
        res = con.getresponse()
        if res.status != 200:
            return None
        data = json.loads(res.read(4096).decode("utf-8"))
    except (OSError, http.client.HTTPException, ValueError):
        return None
    finally:
        con.close()
    if isinstance(data, dict) and data.get("ok") is True and data.get("name") == APP_NAME:
        return data
    return None


def is_app(port: int, timeout: float = 1.5) -> bool:
    data = health_of(port, timeout)
    return data is not None and data.get("build") == BUILD


def stale_ports(preferred: int | None = None) -> list[int]:
    preferred = preferred or server_port()
    found = []
    for port in [preferred, *_candidates(preferred)]:
        if not _listening(port):
            continue
        data = health_of(port, timeout=0.5)
        if data is not None and data.get("build") != BUILD:
            found.append(port)
    return found


def _out(*argv: str) -> str:
    try:
        return subprocess.run(argv, capture_output=True, text=True, timeout=5).stdout.strip()
    except (OSError, subprocess.TimeoutExpired):
        return ""


def _listener(port: int) -> int | None:
    raw = _out("/usr/sbin/lsof", "-nP", f"-iTCP:{port}", "-sTCP:LISTEN", "-t")
    pids = [int(item) for item in raw.split() if item.isdigit()]
    return pids[0] if len(pids) == 1 else None


def _alive(pid: int) -> bool:
    try:
        os.kill(pid, 0)
    except OSError:
        return False
    return True


def stop_stale(preferred: int | None = None) -> int:
    stopped = 0
    for port in stale_ports(preferred):
        pid = _listener(port)
        if not pid or pid == os.getpid():
            continue
        if _out("/bin/ps", "-o", "uid=", "-p", str(pid)) != str(os.getuid()):
            continue
        if not _out("/bin/ps", "-o", "command=", "-p", str(pid)).endswith(" -m app"):
            continue
        cwd = _out("/usr/sbin/lsof", "-a", "-p", str(pid), "-d", "cwd", "-Fn")
        if "lokaal-auto" not in cwd:
            continue
        env = _out("/bin/ps", "-E", "-o", "command=", "-p", str(pid))
        if not env:
            continue
        mine = os.environ.get("LOKAAL_AUTO_HOME", "").strip()
        theirs = ""
        for part in env.split():
            if part.startswith("LOKAAL_AUTO_HOME="):
                theirs = part.split("=", 1)[1]
        if mine != theirs:
            continue
        parent = _out("/bin/ps", "-o", "ppid=", "-p", str(pid))
        targets = [pid]
        if parent.isdigit() and _out("/bin/ps", "-o", "command=", "-p", parent).endswith("/Resources/start-app.sh"):
            targets.insert(0, int(parent))
        for target in targets:
            try:
                os.kill(target, signal.SIGTERM)
            except OSError:
                pass
        for _ in range(100):
            if not _alive(pid):
                break
            time.sleep(0.1)
        if _alive(pid):
            try:
                os.kill(pid, signal.SIGKILL)
            except OSError:
                pass
        stopped += 1
    return stopped


def _listening(port: int) -> bool:
    try:
        with socket.create_connection(("127.0.0.1", port), timeout=0.3):
            return True
    except OSError:
        return False


def is_free(port: int) -> bool:
    if _listening(port):
        return False
    for host in ("127.0.0.1", "0.0.0.0"):
        sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        try:
            sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            sock.bind((host, port))
        except OSError:
            return False
        finally:
            sock.close()
    return True


def _candidates(preferred: int) -> list[int]:
    return [port for port in range(preferred + 1, preferred + 1 + FALLBACK_RANGE) if port < 65536]


def free_port(preferred: int) -> int:
    for port in _candidates(preferred):
        if is_free(port):
            return port
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind(("0.0.0.0", 0))
        return int(sock.getsockname()[1])


def choose_port(preferred: int | None = None) -> tuple[str, int]:
    preferred = preferred or server_port()
    if is_app(preferred):
        return "reuse", preferred
    for port in _candidates(preferred):
        if _listening(port) and is_app(port, timeout=0.5):
            return "reuse", port
    if is_free(preferred):
        return "start", preferred
    return "start", free_port(preferred)


def main(argv: list[str]) -> int:
    if len(argv) == 2 and argv[0] == "check":
        return 0 if is_app(int(argv[1])) else 1
    if argv == ["build"]:
        print(BUILD)
        return 0
    if argv == ["replace"]:
        print(stop_stale())
        return 0
    action, port = choose_port()
    print(action, port)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
