from fastapi.testclient import TestClient

from tests.mock_provider import start_mock


def _client(tmp_path, monkeypatch, grok: bool = False):
    monkeypatch.setenv("LOKAAL_AUTO_HOME", str(tmp_path))
    from app import providers, settings
    from app.main import app

    if grok:
        bindir = tmp_path / "bin"
        bindir.mkdir()
        stub = bindir / "grok"
        stub.write_text("#!/bin/sh\nprintf 'Grok abonnement antwoordt\\n'\n", encoding="utf-8")
        stub.chmod(0o755)
        monkeypatch.setenv("PATH", str(bindir))
    providers.clear_catalog_cache()
    data = settings.load()
    data["use_cli"] = {"claude": False, "codex": False, "cursor": False, "gemini": False, "grok": grok}
    settings.save(data)
    providers.clear_catalog_cache()
    return TestClient(app)


def test_grok_cli_answers_without_a_key(tmp_path, monkeypatch):
    client = _client(tmp_path, monkeypatch, grok=True)
    chat = client.post("/api/chats", json={}).json()
    res = client.post(
        f"/api/chats/{chat['id']}/messages",
        json={"text": "Schrijf een python functie voor een api bug.", "model": "auto"},
    )
    assert res.status_code == 200
    saved = client.get(f"/api/chats/{chat['id']}").json()
    answer = [msg for msg in saved["messages"] if msg["role"] == "assistant"][-1]
    assert answer["route"]["provider"] == "grok_cli"
    assert "Grok abonnement antwoordt" in answer["content"]


def test_deepsearch_companion_and_local_video(tmp_path, monkeypatch):
    client = _client(tmp_path, monkeypatch)
    start_mock(19901, "Lokaal", "qwen-local")
    from app import settings

    settings.update_settings({"lmstudio_url": "http://127.0.0.1:19901/v1"})
    monkeypatch.setattr("app.tools.web_search", lambda query: "Bron " + query)
    chat = client.post("/api/chats", json={}).json()
    res = client.post(
        f"/api/chats/{chat['id']}/messages",
        json={
            "text": "Wat speelt er rond warmtepompen?",
            "model": "auto",
            "deepsearch": True,
            "companion": "rustig",
            "tone": "direct",
        },
    )
    assert res.status_code == 200
    assert "DeepSearch zoekt bronnen" in res.text
    saved = client.get(f"/api/chats/{chat['id']}").json()
    user = [msg for msg in saved["messages"] if msg["role"] == "user"][-1]
    assert "site:x.com" in user["content"]
    assert saved["companion"] == "rustig"
    memory = tmp_path / "companions" / "rustig.md"
    assert memory.is_file()
    video = client.post("/api/video", json={"prompt": "een printer op een bureau"})
    assert video.status_code == 200
    assert video.json()["url"].endswith(".mp4")
    skill = client.post("/api/skills/save", json={"name": "Printer", "body": "Kijk de printer na."})
    assert skill.status_code == 200
    names = [item["name"] for item in skill.json()["skills"]]
    assert "Printer" in names
