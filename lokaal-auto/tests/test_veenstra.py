from fastapi.testclient import TestClient

from app.privacy import prepare, restore
from tests.mock_provider import start_mock


def test_password_is_not_restored():
    cleaned, report = prepare([{"role": "user", "content": "wachtwoord: Geheim123"}])
    assert "Geheim123" not in cleaned[0]["content"]
    assert "Geheim123" not in restore(cleaned[0]["content"], report["scrambler"])


def test_preview_and_change_brake(tmp_path, monkeypatch):
    server = start_mock(19795, "Lokaal", "qwen-local")
    try:
        monkeypatch.setenv("LOKAAL_AUTO_HOME", str(tmp_path))
        from app import providers, settings
        from app.main import app

        data = settings.load()
        data["use_cli"] = {"claude": False, "codex": False, "cursor": False, "gemini": False}
        data["lmstudio_url"] = "http://127.0.0.1:19795/v1"
        settings.save(data)
        providers.clear_catalog_cache()
        client = TestClient(app)
        preview = client.post("/api/preview", json={"text": "Mail klant Jan Jansen via jan@voorbeeld.nl"}).json()
        assert preview["needs_approval"] is True
        assert "Jan Jansen" not in preview["preview"]
        chat = client.post("/api/chats").json()
        res = client.post(
            f"/api/chats/{chat['id']}/messages",
            json={"text": "Pas het bestand aan.", "model": "auto", "work_mode": "agent", "customer": True},
        )
        assert res.status_code == 200
        saved = client.get(f"/api/chats/{chat['id']}").json()
        steps = saved["messages"][-1]["steps"]
        assert any("Wijzigingen wachten" in step for step in steps)
        assert any("Klantwerk" in step for step in steps)
        audit = client.get("/api/audit").json()["items"]
        assert audit and audit[-1]["customer"] is True
        assert "Jan Jansen" not in str(audit)
    finally:
        server.shutdown()
