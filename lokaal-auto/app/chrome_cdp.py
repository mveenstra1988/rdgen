"""Chrome DevTools op 127.0.0.1:9222, hetzelfde pad als Claude en Cursor."""

from __future__ import annotations

import base64
import hashlib
import json
import os
import socket
import struct
import urllib.request
from typing import Any
from urllib.parse import urlparse


def enabled() -> bool:
    flag = os.environ.get("LOKAAL_AUTO_CHROME_CDP", "1").strip().lower()
    return flag not in {"0", "false", "no", "off"}


def _http_json(url: str) -> Any:
    with urllib.request.urlopen(url, timeout=2.0) as response:
        return json.loads(response.read().decode("utf-8"))


def _ws_connect(ws_url: str) -> socket.socket:
    parsed = urlparse(ws_url)
    host = parsed.hostname or "127.0.0.1"
    port = parsed.port or 9222
    path = parsed.path or "/"
    if parsed.query:
        path += "?" + parsed.query
    sock = socket.create_connection((host, port), timeout=4.0)
    key = base64.b64encode(os.urandom(16)).decode("ascii")
    request = (
        f"GET {path} HTTP/1.1\r\n"
        f"Host: {host}:{port}\r\n"
        "Upgrade: websocket\r\n"
        "Connection: Upgrade\r\n"
        f"Sec-WebSocket-Key: {key}\r\n"
        "Sec-WebSocket-Version: 13\r\n"
        "\r\n"
    )
    sock.sendall(request.encode("ascii"))
    data = b""
    while b"\r\n\r\n" not in data:
        chunk = sock.recv(4096)
        if not chunk:
            break
        data += chunk
    if b" 101 " not in data.split(b"\r\n", 1)[0]:
        sock.close()
        raise RuntimeError("Chrome DevTools weigerde de verbinding.")
    accept = base64.b64encode(hashlib.sha1((key + "258EAFA5-E914-47DA-95CA-C5AB0DC85B11").encode("ascii")).digest())
    if accept not in data:
        sock.close()
        raise RuntimeError("Chrome DevTools gaf geen geldige websocket.")
    return sock


def _ws_send(sock: socket.socket, payload: str) -> None:
    raw = payload.encode("utf-8")
    header = bytearray([0x81])
    mask_bit = 0x80
    length = len(raw)
    if length < 126:
        header.append(mask_bit | length)
    elif length < 65536:
        header.append(mask_bit | 126)
        header.extend(struct.pack("!H", length))
    else:
        header.append(mask_bit | 127)
        header.extend(struct.pack("!Q", length))
    mask = os.urandom(4)
    header.extend(mask)
    masked = bytes(b ^ mask[i % 4] for i, b in enumerate(raw))
    sock.sendall(header + masked)


def _ws_recv(sock: socket.socket) -> str:
    def read_exact(n: int) -> bytes:
        buf = b""
        while len(buf) < n:
            chunk = sock.recv(n - len(buf))
            if not chunk:
                raise RuntimeError("Chrome DevTools verbinding viel weg.")
            buf += chunk
        return buf

    header = read_exact(2)
    opcode = header[0] & 0x0F
    length = header[1] & 0x7F
    masked = bool(header[1] & 0x80)
    if length == 126:
        length = struct.unpack("!H", read_exact(2))[0]
    elif length == 127:
        length = struct.unpack("!Q", read_exact(8))[0]
    mask = read_exact(4) if masked else b""
    data = read_exact(length)
    if masked:
        data = bytes(b ^ mask[i % 4] for i, b in enumerate(data))
    if opcode == 0x8:
        raise RuntimeError("Chrome DevTools sloot de verbinding.")
    return data.decode("utf-8", "replace")


def _cdp(ws_url: str, method: str, params: dict[str, Any] | None = None, timeout: float = 8.0) -> dict[str, Any]:
    sock = _ws_connect(ws_url)
    sock.settimeout(timeout)
    try:
        _ws_send(sock, json.dumps({"id": 1, "method": method, "params": params or {}}))
        while True:
            message = json.loads(_ws_recv(sock))
            if message.get("id") == 1:
                if message.get("error"):
                    raise RuntimeError("Chrome DevTools gaf een fout.")
                return message.get("result") or {}
    finally:
        sock.close()


def servicehub_page() -> dict[str, Any]:
    if not enabled():
        return {}
    try:
        tabs = _http_json("http://127.0.0.1:9222/json/list")
    except Exception:
        return {}
    if not isinstance(tabs, list):
        return {}
    preferred = []
    for tab in tabs:
        if not isinstance(tab, dict) or tab.get("type") != "page":
            continue
        url = str(tab.get("url") or "")
        if "servicehub.vitwerkplek.nl" not in url or not tab.get("webSocketDebuggerUrl"):
            continue
        preferred.append(tab)
    for tab in preferred:
        path = urlparse(str(tab.get("url") or "")).path or "/"
        if path.rstrip("/") != "/login":
            return tab
    return preferred[0] if preferred else {}


def evaluate(expression: str, await_promise: bool = False) -> Any:
    tab = servicehub_page()
    ws_url = str(tab.get("webSocketDebuggerUrl") or "")
    if not ws_url:
        raise RuntimeError("Geen ServiceHub-tab in de Chrome van Claude en Cursor.")
    result = _cdp(
        ws_url,
        "Runtime.evaluate",
        {"expression": expression, "awaitPromise": await_promise, "returnByValue": True},
        timeout=15.0,
    )
    if result.get("exceptionDetails"):
        raise RuntimeError("ServiceHub-tab gaf een fout.")
    return ((result.get("result") or {}).get("value"))


def session_ready() -> bool:
    if not enabled():
        return False
    tab = servicehub_page()
    if not tab:
        return False
    path = urlparse(str(tab.get("url") or "")).path or "/"
    if path.rstrip("/") == "/login":
        return False
    try:
        state = evaluate(
            """(() => {
              const path = location.pathname || '/';
              const login = !!document.querySelector('input[type=password], form[action*="login"]');
              return {path, login};
            })()"""
        )
    except Exception:
        return False
    if not isinstance(state, dict):
        return False
    return (not state.get("login")) and "/login" not in str(state.get("path") or "")


def post_form(path: str, payload: dict[str, Any]) -> int:
    body = json.dumps(payload, ensure_ascii=False)
    path_json = json.dumps(path)
    expression = f"""(async () => {{
      const token = (document.querySelector('meta[name="csrf-token"]') || {{}}).content || '';
      const data = new URLSearchParams({body});
      const response = await fetch({path_json}, {{
        method: 'POST',
        credentials: 'include',
        redirect: 'manual',
        headers: {{
          'Accept': 'application/json',
          'X-Requested-With': 'XMLHttpRequest',
          'X-CSRF-TOKEN': token,
          'Content-Type': 'application/x-www-form-urlencoded'
        }},
        body: data.toString()
      }});
      return response.status;
    }})()"""
    status = evaluate(expression, await_promise=True)
    try:
        return int(status)
    except (TypeError, ValueError) as exc:
        raise RuntimeError("ServiceHub-tab gaf geen status terug.") from exc
