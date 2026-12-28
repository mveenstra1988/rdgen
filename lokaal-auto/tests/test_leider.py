from fastapi.testclient import TestClient

from tests.mock_provider import start_mock


def _client(tmp_path, monkeypatch):
    monkeypatch.setenv("LOKAAL_AUTO_HOME", str(tmp_path))
    from app import providers, settings
    from app.main import app

    providers.clear_catalog_cache()
    data = settings.load()
    data["use_cli"] = {"claude": False, "codex": False, "cursor": False, "gemini": False, "grok": False}
    settings.save(data)
    settings.update_settings({"lmstudio_url": "http://127.0.0.1:19921/v1"})
    providers.clear_catalog_cache()
    return TestClient(app)


def test_later_chat_sees_earlier_chat_but_not_customer_work(tmp_path, monkeypatch):
    start_mock(19921, "Lokaal", "qwen-local")
    client = _client(tmp_path, monkeypatch)
    first = client.post("/api/chats", json={}).json()
    client.post(f"/api/chats/{first['id']}/messages", json={"text": "De printer staat op zolder.", "model": "auto"})
    hidden = client.post("/api/chats", json={"incognito": True}).json()
    client.post(
        f"/api/chats/{hidden['id']}/messages",
        json={"text": "Dit geheime gesprek mag niet gedeeld.", "model": "auto"},
    )
    customer = client.post("/api/chats", json={}).json()
    client.post(
        f"/api/chats/{customer['id']}/messages",
        json={"text": "Klant Jansen belde.", "model": "auto", "customer": True},
    )
    shared = (tmp_path / "gedeeld.md").read_text(encoding="utf-8")
    assert "printer staat op zolder" in shared
    assert "geheime gesprek" not in shared
    assert "Klant Jansen" not in shared
    second = client.post("/api/chats", json={}).json()
    from app.shared import session_block
    from app import store

    block = session_block(store.get_chat(second["id"]))
    assert "printer staat op zolder" in block


def test_project_leader_runs_sub_agents(tmp_path, monkeypatch):
    start_mock(19922, "Lokaal", "qwen-local")
    client = _client(tmp_path, monkeypatch)
    from app import settings

    settings.update_settings({"lmstudio_url": "http://127.0.0.1:19922/v1"})
    project = client.post("/api/projects", json={"name": "Werk", "instructions": "Rond het af."}).json()
    res = client.post(
        f"/api/projects/{project['id']}/lead",
        json={"goal": "Zet een korte handleiding klaar.", "allow_changes": False},
    )
    assert res.status_code == 200
    assert "De leider start het project." in res.text
    assert "krijgt de opdracht van de leider" in res.text
    saved = client.get("/api/projects").json()["projects"]
    current = next(item for item in saved if item["id"] == project["id"])
    assert current["leader_chat_id"]
    assert current["status"] == "klaar"
    assert "KLAAR" in res.text
    chats = client.get("/api/chats", params={"project": project["id"]}).json()["chats"]
    titles = [item["title"] for item in chats]
    assert any(title.startswith("Leider") for title in titles)
    assert sum(1 for title in titles if title.startswith("Bouwen")) == 1
    assert sum(1 for title in titles if title.startswith("Controleren")) == 1
    leader = next(item for item in chats if item["title"].startswith("Leider"))
    detail = client.get(f"/api/chats/{leader['id']}").json()
    blob = " ".join(str(msg.get("content") or "") for msg in detail.get("messages") or [])
    assert "Opdracht aan Bouwen" in blob
    shared = (tmp_path / "gedeeld.md").read_text(encoding="utf-8")
    assert "KLAAR" in shared
    assert "Je bent de leider van dit project" not in shared
    stopped = client.post(f"/api/projects/{project['id']}/lead/stop")
    assert stopped.status_code == 200
    assert stopped.json()["status"] == "gestopt"
