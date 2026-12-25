import json
from pathlib import Path

from fastapi.testclient import TestClient

from app.privacy import prepare, restore


def test_privacy_redacts_customer_identifiers():
    messages = [
        {
            "role": "user",
            "content": "Mail klant: Jan Jansen op jan@voorbeeld.nl, telefoon 0612345678, BSN 111222333.",
        }
    ]
    cleaned, report = prepare(messages)
    text = cleaned[0]["content"]
    assert "jan@voorbeeld.nl" not in text
    assert "0612345678" not in text
    assert "111222333" not in text
    assert "Jan Jansen" not in text
    assert "[naam-1]" in text
    assert report["redacted"]
    assert report["blocked"] is False
    assert "Jan Jansen" in restore(text, report["scrambler"])
    assert "0612345678" in restore(text, report["scrambler"])


def test_privacy_leaves_chat_titles_alone():
    cleaned, report = prepare(
        [{"role": "system", "content": "Stand van dit project:\n- Leider Werk: nog bezig\n- Bouwen · Werk: klaar"}]
    )
    assert "Leider Werk" in cleaned[0]["content"]
    assert "Bouwen · Werk" in cleaned[0]["content"]
    assert "naam" not in report["redacted"]
    plain, plain_report = prepare([{"role": "user", "content": "Leg kort uit wat een printer doet."}])
    assert plain[0]["content"] == "Leg kort uit wat een printer doet."
    assert plain_report["redacted"] == []
    shared, shared_report = prepare(
        [{"role": "system", "content": "OPDRACHT naam: wat die agent moet doen. Zet Wijzigingen toestaan aan."}]
    )
    assert "wat die agent" in shared[0]["content"]
    assert "Wijzigingen toestaan" in shared[0]["content"]
    assert "naam" not in shared_report["redacted"]
    skill, skill_report = prepare([{"role": "system", "content": "## Warmtepomp\nWat is een warmtepomp?"}])
    assert "Warmtepomp" in skill[0]["content"]
    assert "naam" not in skill_report["redacted"]


def test_privacy_scrambles_customer_name_and_restores_it():
    cleaned, report = prepare([{"role": "user", "content": "Het dossier van Pieter de Vries moet je samenvatten."}])
    assert "Pieter de Vries" not in cleaned[0]["content"]
    assert report["blocked"] is False
    assert restore("Antwoord over [naam-1].", report["scrambler"]) == "Antwoord over Pieter de Vries."


def test_privacy_filter_keeps_customer_data_away_from_model(tmp_path, monkeypatch):
    from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
    from threading import Thread

    seen = {}

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, fmt, *args):
            return

        def do_GET(self):
            body = json.dumps({"data": [{"id": "qwen-local"}]}).encode()
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def do_POST(self):
            length = int(self.headers.get("Content-Length") or 0)
            raw = self.rfile.read(length)
            seen["body"] = raw.decode()
            asked = ""
            try:
                payload = json.loads(seen.get("body") or "{}")
                for msg in payload.get("messages") or []:
                    if msg.get("role") == "user":
                        asked = msg.get("content") or ""
            except json.JSONDecodeError:
                asked = ""
            chunk = {"choices": [{"delta": {"content": "Antwoord voor " + asked}}]}
            payload = f"data: {json.dumps(chunk)}\n\ndata: [DONE]\n\n".encode()
            self.send_response(200)
            self.send_header("Content-Type", "text/event-stream")
            self.send_header("Content-Length", str(len(payload)))
            self.end_headers()
            self.wfile.write(payload)

    server = ThreadingHTTPServer(("127.0.0.1", 18792), Handler)
    Thread(target=server.serve_forever, daemon=True).start()
    try:
        monkeypatch.setenv("LOKAAL_AUTO_HOME", str(tmp_path))
        from app import providers, settings
        from app.main import app

        data = settings.load()
        data["use_cli"] = {"claude": False, "codex": False, "cursor": False, "gemini": False}
        data["lmstudio_url"] = "http://127.0.0.1:18792/v1"
        settings.save(data)
        providers.clear_catalog_cache()
        client = TestClient(app)
        chat = client.post("/api/chats").json()
        res = client.post(
            f"/api/chats/{chat['id']}/messages",
            json={"text": "Mail klant: Jan Jansen via jan@voorbeeld.nl", "model": "auto"},
        )
        assert res.status_code == 200
        assert "jan@voorbeeld.nl" not in seen.get("body", "")
        assert "Jan Jansen" not in seen.get("body", "")
        assert "[email-1]" in seen.get("body", "")
        saved = client.get(f"/api/chats/{chat['id']}").json()
        answer = [msg for msg in saved["messages"] if msg["role"] == "assistant"][-1]
        assert "Jan Jansen" in answer["content"]
        assert "jan@voorbeeld.nl" in answer["content"]
        assert "[naam-1]" not in answer["content"]
        assert any("Privacyfilter versleutelde" in step for step in answer.get("steps") or [])
        assert answer["steps"][-1] == "Klaar."
    finally:
        server.shutdown()


def test_second_claude_subscription_answers(tmp_path, monkeypatch):
    bindir = tmp_path / "bin"
    bindir.mkdir()
    stub = bindir / "claude"
    stub.write_text(
        "#!/bin/sh\n"
        "if [ -f \"$CLAUDE_CONFIG_DIR/down\" ]; then echo 'rate limit' >&2; exit 1; fi\n"
        "printf 'Tweede abonnement zegt hallo\\n'\n",
        encoding="utf-8",
    )
    stub.chmod(0o755)
    monkeypatch.setenv("PATH", str(bindir))
    monkeypatch.setenv("LOKAAL_AUTO_HOME", str(tmp_path / "config"))
    from app import providers, settings
    from app.main import app

    first = settings.add_subscription({"provider": "claude", "label": "Eerste"})
    second = settings.add_subscription({"provider": "claude", "label": "Tweede"})
    Path(first["config_dir"], "down").write_text("1", encoding="utf-8")
    data = settings.load()
    data["use_cli"] = {"claude": False, "codex": False, "cursor": False, "gemini": False}
    settings.save(data)
    providers.clear_catalog_cache()
    client = TestClient(app)
    chat = client.post("/api/chats").json()
    models = client.get("/api/status").json()["models"]
    chosen = next(item for item in models if item["label"].startswith("Eerste"))
    res = client.post(f"/api/chats/{chat['id']}/messages", json={"text": "Hoi", "model": chosen["id"]})
    assert res.status_code == 200
    saved = client.get(f"/api/chats/{chat['id']}").json()
    answer = [msg for msg in saved["messages"] if msg["role"] == "assistant"][-1]
    assert "Tweede abonnement zegt hallo" in answer["content"]
    assert second["id"]
