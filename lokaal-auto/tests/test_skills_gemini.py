import json
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from threading import Thread

from fastapi.testclient import TestClient


def test_adopt_claude_skill_and_route(tmp_path, monkeypatch):
    import app.skills as skills

    home = tmp_path / "user"
    skill_dir = home / ".claude" / "skills" / "offerte"
    skill_dir.mkdir(parents=True)
    (skill_dir / "SKILL.md").write_text(
        "---\nname: offerte\ndescription: Schrijf een offerte voor een klant.\n---\n\nGebruik korte zinnen.\n",
        encoding="utf-8",
    )
    plugin = home / ".cursor" / "plugins" / "cache" / "demo" / "oud" / "skills" / "glas"
    plugin.mkdir(parents=True)
    (plugin / "SKILL.md").write_text("---\nname: glas\ndescription: Oude glasstijl.\n---\n\noud\n", encoding="utf-8")
    newer = home / ".cursor" / "plugins" / "cache" / "demo" / "nieuw" / "skills" / "glas"
    newer.mkdir(parents=True)
    newest = newer / "SKILL.md"
    newest.write_text("---\nname: glas\ndescription: Nieuwe glasstijl.\n---\n\nnieuw glas\n", encoding="utf-8")
    import os
    import time

    os.utime(newest, (time.time() + 5, time.time() + 5))
    rules = home / ".cursor" / "rules"
    rules.mkdir(parents=True)
    (rules / "offerte-router.mdc").write_text(
        "---\ndescription: Kies de offerteskill bij een offerte.\nalwaysApply: true\n---\n\nGebruik de skill offerte.\n",
        encoding="utf-8",
    )
    monkeypatch.setattr(skills, "HOME", home)
    monkeypatch.setenv("LOKAAL_AUTO_HOME", str(tmp_path / "config"))

    adopted = skills.adopt()
    names = {item["name"] for item in adopted["skills"]}
    assert "offerte" in names
    assert "glas" in names
    glas = next(item for item in adopted["skills"] if item["name"] == "glas")
    assert "Nieuwe" in glas["description"]
    assert adopted["routers"]
    chosen = skills.route_for("Maak een offerte voor deze klant")
    assert chosen and chosen[0]["name"] == "offerte"
    assert "korte zinnen" in skills.prompt_block("offerte graag")
    assert "offerte" in skills.prompt_block("Maak een offerte")


def test_gemini_account_answers_through_api(tmp_path, monkeypatch):
    class Handler(BaseHTTPRequestHandler):
        def log_message(self, fmt, *args):
            return

        def do_POST(self):
            length = int(self.headers.get("Content-Length") or 0)
            self.rfile.read(length)
            chunk = {"candidates": [{"content": {"parts": [{"text": "Gemini zegt hallo"}]}}]}
            body = f"data: {json.dumps(chunk)}\n\n".encode()
            self.send_response(200)
            self.send_header("Content-Type", "text/event-stream")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

    server = ThreadingHTTPServer(("127.0.0.1", 18791), Handler)
    Thread(target=server.serve_forever, daemon=True).start()
    try:
        monkeypatch.setenv("LOKAAL_AUTO_HOME", str(tmp_path))
        from app import providers, settings
        from app.main import app

        data = settings.load()
        data["use_cli"] = {"claude": False, "codex": False, "cursor": False, "gemini": False}
        settings.save(data)
        settings.add_account(
            {
                "provider": "gemini",
                "label": "Gemini test",
                "api_key": "g1",
                "base_url": "http://127.0.0.1:18791",
            }
        )
        providers.clear_catalog_cache()
        client = TestClient(app)
        chat = client.post("/api/chats").json()
        models = client.get("/api/status").json()["models"]
        gemini = next(m for m in models if m["provider"] == "gemini")
        res = client.post(f"/api/chats/{chat['id']}/messages", json={"text": "Hoi", "model": gemini["id"]})
        assert res.status_code == 200
        saved = client.get(f"/api/chats/{chat['id']}").json()
        answer = [m for m in saved["messages"] if m["role"] == "assistant"][-1]
        assert "Gemini zegt hallo" in answer["content"]
    finally:
        server.shutdown()


def test_antigravity_subscription_uses_official_cli(tmp_path, monkeypatch):
    bindir = tmp_path / "bin"
    bindir.mkdir()
    stub = bindir / "agy"
    stub.write_text("#!/bin/sh\nprintf 'Abonnement zegt hallo\\n'\n", encoding="utf-8")
    stub.chmod(0o755)
    monkeypatch.setenv("PATH", str(bindir))
    monkeypatch.setenv("LOKAAL_AUTO_HOME", str(tmp_path / "config"))
    from app import providers, settings
    from app.main import app

    providers.clear_catalog_cache()
    data = settings.load()
    data["use_cli"] = {"claude": False, "codex": False, "cursor": False, "gemini": True}
    settings.save(data)
    providers.clear_catalog_cache()
    client = TestClient(app)
    chat = client.post("/api/chats").json()
    models = client.get("/api/status").json()["models"]
    chosen = next(m for m in models if m["provider"] == "antigravity_cli")
    res = client.post(f"/api/chats/{chat['id']}/messages", json={"text": "Hoi", "model": chosen["id"]})
    assert res.status_code == 200
    saved = client.get(f"/api/chats/{chat['id']}").json()
    answer = [m for m in saved["messages"] if m["role"] == "assistant"][-1]
    assert "Abonnement zegt hallo" in answer["content"]
