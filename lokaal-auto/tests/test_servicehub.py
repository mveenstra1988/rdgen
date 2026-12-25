import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from fastapi.testclient import TestClient


class Hub(BaseHTTPRequestHandler):
    tools = [
        {"name": "servicehub_zoek"},
        {"name": "servicehub_klant"},
        {"name": "servicehub_mailcontext"},
    ]

    def log_message(self, *_args):
        return

    def do_POST(self):
        length = int(self.headers.get("Content-Length") or 0)
        raw = self.rfile.read(length)
        auth = self.headers.get("Authorization") or ""
        if auth != "Bearer test-mcp":
            self.send_response(401)
            self.end_headers()
            self.wfile.write(b'{"message":"Geen geldig token."}')
            return
        payload = json.loads(raw.decode() or "{}")
        method = payload.get("method")
        if method == "tools/list":
            result = {"tools": self.tools}
        elif method == "tools/call":
            name = (payload.get("params") or {}).get("name")
            args = (payload.get("params") or {}).get("arguments") or {}
            if name == "servicehub_zoek":
                text = f"1 treffer(s) voor '{args.get('term')}':\n- [ticket] T-2026-1 (id: abc)"
            elif name == "servicehub_mailcontext":
                text = json.dumps({"status": "gevonden", "klantnaam": "Voorbeeld BV"})
            else:
                text = "onbekend"
            result = {"content": [{"type": "text", "text": text}], "isError": False}
        else:
            result = {"protocolVersion": "2024-11-05"}
        body = json.dumps({"jsonrpc": "2.0", "id": payload.get("id"), "result": result}).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)


def _hub():
    server = ThreadingHTTPServer(("127.0.0.1", 0), Hub)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    return server


def test_servicehub_draft_needs_yes_and_never_sends(tmp_path, monkeypatch):
    monkeypatch.setenv("LOKAAL_AUTO_HOME", str(tmp_path))
    monkeypatch.setenv("LOKAAL_AUTO_SERVICEHUB_SSH", "0")
    monkeypatch.setenv("LOKAAL_AUTO_CHROME_CDP", "0")
    monkeypatch.delenv("LOKAAL_AUTO_SERVICEHUB_TOKEN", raising=False)
    token = tmp_path / "mcp.token"
    token.write_text("test-mcp\n", encoding="utf-8")
    server = _hub()
    try:
        from app import settings
        from app.main import app

        data = settings.load()
        data["servicehub_url"] = f"http://127.0.0.1:{server.server_address[1]}"
        data["servicehub_token_file"] = str(token)
        data["servicehub_employee"] = "mike@veenstrait.nl"
        settings.save(data)
        client = TestClient(app)

        status = client.get("/api/servicehub").json()
        assert status["ok"] is True
        assert "servicehub_zoek" in status["tools"]
        assert status["auto_send"] is False
        assert status["needs_yes"] is True
        assert status["inbox"] is False

        draft = client.post(
            "/api/servicehub/concept",
            json={
                "incoming": "Mail klant: Jan Jansen via jan@voorbeeld.nl\nPrinter doet het niet.",
                "channel": "mail",
                "persona": "saskia",
                "subject": "Printer T-2026-1",
            },
        ).json()
        assert draft["customer"].startswith("Mail klant:")
        assert draft["needs_yes"] is True
        assert draft["sent"] is False
        assert draft["approved"] is False
        assert "Saskia" in draft["draft"]
        assert "Jan Jansen" not in draft["preview"]
        assert draft["context"]["status"] == "gevonden"

        blocked = client.post("/api/servicehub/verstuur", json={"id": draft["id"]})
        assert blocked.status_code == 400
        assert "ja" in blocked.json()["detail"].lower()

        decided = client.post("/api/servicehub/akkoord", json={"id": draft["id"], "yes": True}).json()
        assert decided["approved"] is True
        assert decided["sent"] is False

        still = client.post("/api/servicehub/verstuur", json={"id": draft["id"]})
        assert still.status_code == 200
        body = still.json()
        assert body["sent"] is False
        assert "niets" in body["detail"].lower()

        richard = client.post(
            "/api/servicehub/concept",
            json={"incoming": "WhatsApp: wanneer komt de monteur?", "channel": "whatsapp", "persona": "richard"},
        ).json()
        assert "Richard" in richard["draft"]
        rick = client.post(
            "/api/servicehub/concept",
            json={"incoming": "Gesprek: storing bij de klant.", "channel": "call", "persona": "rick"},
        ).json()
        assert "Rick" in rick["draft"]
        assert "Rick" in rick["persona_note"]
    finally:
        server.shutdown()


def test_servicehub_rejects_unknown_host(tmp_path, monkeypatch):
    monkeypatch.setenv("LOKAAL_AUTO_HOME", str(tmp_path))
    monkeypatch.setenv("LOKAAL_AUTO_SERVICEHUB_SSH", "0")
    monkeypatch.setenv("LOKAAL_AUTO_CHROME_CDP", "0")
    from app.servicehub import servicehub_url

    try:
        servicehub_url("https://evil.example")
        raise AssertionError("vreemde host moet geweigerd worden")
    except ValueError:
        pass


def test_auto_send_switch_defaults_off_and_can_be_stored(tmp_path, monkeypatch):
    monkeypatch.setenv("LOKAAL_AUTO_HOME", str(tmp_path))
    monkeypatch.setenv("LOKAAL_AUTO_SERVICEHUB_SSH", "0")
    monkeypatch.setenv("LOKAAL_AUTO_CHROME_CDP", "0")
    from app import settings
    from app.main import app

    client = TestClient(app)
    data = client.get("/api/settings").json()
    assert data["servicehub_auto_send"] is False

    saved = client.post("/api/settings", json={"servicehub_auto_send": True, "servicehub_persona": "richard"}).json()
    assert saved["servicehub_auto_send"] is True
    assert saved["servicehub_persona"] == "richard"

    settings.update_settings({"servicehub_auto_send": False})
    again = client.get("/api/settings").json()
    assert again["servicehub_auto_send"] is False


def test_servicehub_reads_without_paste_and_still_needs_yes(tmp_path, monkeypatch):
    monkeypatch.setenv("LOKAAL_AUTO_HOME", str(tmp_path))
    monkeypatch.setenv("LOKAAL_AUTO_SERVICEHUB_SSH", "0")
    monkeypatch.setenv("LOKAAL_AUTO_CHROME_CDP", "0")
    from app import servicehub, settings
    from app.main import app

    item = {
        "id": "msgmail01",
        "channel": "mail",
        "ticket_id": "ticketmail01",
        "subject": "Printer T-2026-1",
        "from": "Jan Jansen jan@voorbeeld.nl",
        "preview": "Printer doet het niet.",
        "body": "Mail klant: Jan Jansen via jan@voorbeeld.nl\nPrinter doet het niet.",
        "when": "2026-12-25 10:00:00",
    }

    monkeypatch.setattr(servicehub, "list_messages", lambda cfg, channel_name, limit=12: {
        "ok": True,
        "channel": "mail",
        "source": "ServiceHub",
        "items": [item],
    })
    monkeypatch.setattr(servicehub, "get_message", lambda cfg, channel_name, item_id: item)
    monkeypatch.setattr(servicehub, "token_from_settings", lambda cfg=None: "")
    monkeypatch.setattr(servicehub, "ssh_ready", lambda: False)

    settings.save(settings.load())
    client = TestClient(app)
    listed = client.get("/api/servicehub/berichten?channel=mail").json()
    assert listed["source"] == "ServiceHub"
    assert listed["items"][0]["id"] == "msgmail01"

    draft = client.post(
        "/api/servicehub/concept",
        json={"channel": "mail", "persona": "saskia", "source_id": "msgmail01"},
    ).json()
    assert "Mail klant:" in draft["customer"]
    assert "Printer doet het niet." in draft["customer"]
    assert draft["needs_yes"] is True
    assert draft["sent"] is False
    assert "Saskia" in draft["draft"]
    assert "Jan Jansen" not in draft["preview"]

    blocked = client.post("/api/servicehub/verstuur", json={"id": draft["id"]})
    assert blocked.status_code == 400

    client.post("/api/servicehub/akkoord", json={"id": draft["id"], "yes": True})
    sent = client.post("/api/servicehub/verstuur", json={"id": draft["id"]}).json()
    assert sent["sent"] is False
    assert "servicehub.session" in sent["detail"]


def test_rick_stays_local_because_servicehub_has_no_rick(tmp_path, monkeypatch):
    monkeypatch.setenv("LOKAAL_AUTO_HOME", str(tmp_path))
    monkeypatch.setenv("LOKAAL_AUTO_SERVICEHUB_SSH", "0")
    monkeypatch.setenv("LOKAAL_AUTO_CHROME_CDP", "0")
    from app import servicehub, settings
    from app.main import app

    monkeypatch.setattr(servicehub, "token_from_settings", lambda cfg=None: "")
    settings.save(settings.load())
    client = TestClient(app)
    draft = client.post(
        "/api/servicehub/concept",
        json={"incoming": "Gesprek: storing bij de klant.", "channel": "call", "persona": "rick"},
    ).json()
    assert "Rick" in draft["draft"]
    client.post("/api/servicehub/akkoord", json={"id": draft["id"], "yes": True})
    sent = client.post("/api/servicehub/verstuur", json={"id": draft["id"]}).json()
    assert sent["sent"] is False
    assert "Rick" in sent["detail"]
    assert "antwoordnaam" in sent["detail"]


def test_missing_read_access_names_the_files(tmp_path, monkeypatch):
    monkeypatch.setenv("LOKAAL_AUTO_HOME", str(tmp_path))
    monkeypatch.setenv("LOKAAL_AUTO_SERVICEHUB_SSH", "0")
    monkeypatch.setenv("LOKAAL_AUTO_CHROME_CDP", "0")
    monkeypatch.delenv("LOKAAL_AUTO_SERVICEHUB_TOKEN", raising=False)
    from app import servicehub, settings

    settings.save(settings.load())
    status = servicehub.check(settings.load())
    assert status["ok"] is False
    assert "servicehub.token" in status["detail"]
    assert "id_ed25519_rdm_servicehub" in status["detail"]
