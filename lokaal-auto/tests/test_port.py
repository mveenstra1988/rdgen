import json
import socket
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

from fastapi.testclient import TestClient

from app import port as port_mod

ROOT = Path(__file__).resolve().parent.parent


def _base(monkeypatch) -> int:
    monkeypatch.setattr(port_mod, "FALLBACK_RANGE", 5)
    for base in range(41000, 45000, 10):
        if all(port_mod.is_free(base + offset) for offset in range(6)):
            return base
    raise AssertionError("geen vrije testpoorten")


def _http(port: int, body: dict) -> HTTPServer:
    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            raw = json.dumps(body).encode()
            self.send_response(200)
            self.send_header("Content-Length", str(len(raw)))
            self.end_headers()
            self.wfile.write(raw)

        def log_message(self, *args):
            pass

    server = HTTPServer(("127.0.0.1", port), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    return server


def _empty(port: int) -> socket.socket:
    sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    sock.bind(("127.0.0.1", port))
    sock.listen(16)

    def loop():
        while True:
            try:
                conn, _ = sock.accept()
            except OSError:
                return
            conn.close()

    threading.Thread(target=loop, daemon=True).start()
    return sock


def test_free_port_is_used(monkeypatch):
    base = _base(monkeypatch)
    assert port_mod.choose_port(base) == ("start", base)


def test_empty_reply_moves_to_free_port(monkeypatch):
    base = _base(monkeypatch)
    sock = _empty(base)
    try:
        assert port_mod.is_app(base) is False
        action, chosen = port_mod.choose_port(base)
        assert action == "start"
        assert chosen != base
        assert port_mod.is_free(chosen)
    finally:
        sock.close()


def test_foreign_server_is_not_reused(monkeypatch):
    base = _base(monkeypatch)
    server = _http(base, {"ok": True, "name": "iets anders"})
    try:
        action, chosen = port_mod.choose_port(base)
        assert action == "start" and chosen != base
    finally:
        server.shutdown()
        server.server_close()


def test_running_app_is_reused(monkeypatch):
    base = _base(monkeypatch)
    server = _http(base, {"ok": True, "name": port_mod.APP_NAME, "build": port_mod.BUILD})
    try:
        assert port_mod.choose_port(base) == ("reuse", base)
    finally:
        server.shutdown()
        server.server_close()

    blocker = _empty(base)
    fallback = _http(base + 1, {"ok": True, "name": port_mod.APP_NAME, "build": port_mod.BUILD})
    try:
        assert port_mod.choose_port(base) == ("reuse", base + 1)
    finally:
        blocker.close()
        fallback.shutdown()
        fallback.server_close()


def test_lan_urls_follow_chosen_port_and_keep_pin(tmp_path, monkeypatch):
    monkeypatch.setenv("LOKAAL_AUTO_HOME", str(tmp_path / "config"))
    monkeypatch.setenv("LOKAAL_AUTO_CHROME_CDP", "0")
    monkeypatch.setenv("LOKAAL_AUTO_PORT", "9123")
    from app import main, settings

    monkeypatch.setattr(main, "lan_urls", lambda port: [f"http://192.0.2.1:{port}"])
    settings.update_settings({"pin": "2468", "lan_enabled": True})
    client = TestClient(main.app)
    assert client.get("/api/health").json()["name"] == port_mod.APP_NAME
    assert client.get("/api/settings").json()["lan_urls"] == ["http://192.0.2.1:9123"]

    phone = TestClient(main.app, client=("192.0.2.50", 50000))
    assert phone.get("/api/settings").status_code == 401
    assert phone.get("/api/settings", headers={"x-lokaal-pin": "2468"}).status_code == 200


def test_launcher_and_windows_follow_chosen_port():
    launcher = (ROOT / "mac" / "bundle" / "start-app.sh").read_text(encoding="utf-8")
    assert "8788" not in launcher
    assert "-m app.port" in launcher
    assert 'export LOKAAL_AUTO_PORT="$PORT"' in launcher
    for name in ("app.js", "venster.js"):
        assert "8788" not in (ROOT / "web" / "static" / name).read_text(encoding="utf-8")


def test_other_version_is_not_reused(monkeypatch):
    base = _base(monkeypatch)
    old = _http(base, {"ok": True, "name": port_mod.APP_NAME})
    try:
        action, chosen = port_mod.choose_port(base)
        assert action == "start" and chosen != base
        assert port_mod.stale_ports(base) == [base]
        # Een proces dat geen VIT AI system-server is, blijft draaien.
        assert port_mod.stop_stale(base) == 0
    finally:
        old.shutdown()
        old.server_close()


def test_health_reports_bundle_version(tmp_path, monkeypatch):
    import plistlib

    monkeypatch.setenv("LOKAAL_AUTO_HOME", str(tmp_path / "config"))
    from app.main import app

    info = plistlib.loads((ROOT / "mac" / "bundle" / "Info.plist").read_bytes())
    health = TestClient(app).get("/api/health").json()
    assert health["version"] == info["CFBundleShortVersionString"]
    assert health["build"] == port_mod.BUILD
    assert "-m app.port replace" in (ROOT / "mac" / "bundle" / "start-app.sh").read_text(encoding="utf-8")


def test_interface_is_not_served_from_an_old_cache(tmp_path, monkeypatch):
    import re

    monkeypatch.setenv("LOKAAL_AUTO_HOME", str(tmp_path / "config"))
    from app.main import app

    client = TestClient(app)
    for page in ("/", "/venster?soort=ontwerp"):
        res = client.get(page)
        assert res.headers["cache-control"] == "no-store"
        assets = re.findall(r'"(/static/[^"]+)"', res.text)
        assert assets
        for asset in assets:
            assert asset.endswith("?v=" + port_mod.BUILD)
            got = client.get(asset)
            assert got.status_code == 200
            assert got.headers["cache-control"] == "no-cache"
