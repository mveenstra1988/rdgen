"""Kiest de poort van VIT AI system en herkent een draaiende app via /api/health."""

from __future__ import annotations

import http.client
import json
import os
import socket
import sys

APP_NAME = "VIT AI system"
DEFAULT_PORT = 8788
FALLBACK_RANGE = 100


def server_port() -> int:
    raw = os.environ.get("LOKAAL_AUTO_PORT", "").strip()
    try:
        port = int(raw) if raw else DEFAULT_PORT
    except ValueError:
        return DEFAULT_PORT
    return port if 0 < port < 65536 else DEFAULT_PORT


def is_app(port: int, timeout: float = 1.5) -> bool:
    con = http.client.HTTPConnection("127.0.0.1", port, timeout=timeout)
    try:
        con.request("GET", "/api/health")
        res = con.getresponse()
        if res.status != 200:
            return False
        data = json.loads(res.read(4096).decode("utf-8"))
    except (OSError, http.client.HTTPException, ValueError):
        return False
    finally:
        con.close()
    return isinstance(data, dict) and data.get("ok") is True and data.get("name") == APP_NAME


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
    action, port = choose_port()
    print(action, port)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
