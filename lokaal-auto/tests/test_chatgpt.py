from fastapi.testclient import TestClient

from tests.mock_provider import start_mock


def _client(tmp_path, monkeypatch):
    monkeypatch.setenv("LOKAAL_AUTO_HOME", str(tmp_path))
    from app import providers, settings
    from app.main import app

    providers.clear_catalog_cache()
    data = settings.load()
    data["use_cli"] = {"claude": False, "codex": False, "cursor": False, "gemini": False}
    settings.save(data)
    providers.clear_catalog_cache()
    return TestClient(app)


def _reply(client, chat_id, text):
    res = client.post(f"/api/chats/{chat_id}/messages", json={"text": text, "model": "auto"})
    assert res.status_code == 200
    return res.text


def test_init_writes_agents_md_and_codex_commands(tmp_path, monkeypatch):
    client = _client(tmp_path, monkeypatch)
    work = tmp_path / "werk"
    work.mkdir()
    (work / "nota.txt").write_text("Alleen deze zin.", encoding="utf-8")
    client.post("/api/settings", json={"workspace": str(work)})
    chat = client.post("/api/chats", json={}).json()
    body = _reply(client, chat["id"], "/init")
    assert "AGENTS.md" in body
    assert (work / "AGENTS.md").is_file()
    assert (work / "CLAUDE.md").is_file()
    pwd = _reply(client, chat["id"], "/pwd")
    assert str(work) in pwd
    goal = _reply(client, chat["id"], "/goal Mail nalopen")
    assert "Mail nalopen" in goal
    perms = _reply(client, chat["id"], "/permissions alleen-lezen")
    assert "plan" in perms
    saved = client.get(f"/api/chats/{chat['id']}").json()
    assert saved["goal"] == "Mail nalopen"
    assert saved["permission"] == "plan"


def test_archive_keep_task_and_project_memory(tmp_path, monkeypatch):
    client = _client(tmp_path, monkeypatch)
    project = client.post(
        "/api/projects",
        json={"name": "Werk", "instructions": "Kort.", "memory_mode": "project"},
    ).json()
    assert project["memory_mode"] == "project"
    chat = client.post("/api/chats", json={"project_id": project["id"], "incognito": True}).json()
    _reply(client, chat["id"], "/status")
    kept = client.post(f"/api/chats/{chat['id']}/keep").json()
    assert kept["incognito"] is False
    listed = client.get("/api/chats").json()["chats"]
    assert any(item["id"] == chat["id"] for item in listed)
    client.patch(f"/api/chats/{chat['id']}", json={"archived": True})
    listed = client.get("/api/chats").json()["chats"]
    assert all(item["id"] != chat["id"] for item in listed)
    task = client.post("/api/tasks", json={"text": "Kijk de mail na", "minutes": 15, "repeat": True}).json()
    assert task["text"] == "Kijk de mail na"
    tasks = client.get("/api/tasks").json()["tasks"]
    assert any(item["id"] == task["id"] for item in tasks)


def test_edit_and_regenerate_use_the_local_model(tmp_path, monkeypatch):
    client = _client(tmp_path, monkeypatch)
    start_mock(19891, "Lokaal", "qwen-local")
    from app import settings

    settings.update_settings({"lmstudio_url": "http://127.0.0.1:19891/v1"})
    chat = client.post("/api/chats", json={}).json()
    first = client.post(
        f"/api/chats/{chat['id']}/messages",
        json={"text": "Hoi", "model": "auto", "study": True},
    )
    assert first.status_code == 200
    saved = client.get(f"/api/chats/{chat['id']}").json()
    assert saved["study"] is True
    user = next(msg for msg in saved["messages"] if msg["role"] == "user")
    edited = client.post(
        f"/api/chats/{chat['id']}/edit",
        json={"message_id": user["id"], "text": "Hoi opnieuw"},
    )
    assert edited.status_code == 200
    again = client.post(f"/api/chats/{chat['id']}/regenerate")
    assert again.status_code == 200
    assert "Hoi opnieuw" in again.text
    saved = client.get(f"/api/chats/{chat['id']}").json()
    answers = [msg for msg in saved["messages"] if msg["role"] == "assistant"]
    assert len(answers) == 1
    vote = client.post(
        f"/api/chats/{chat['id']}/feedback",
        json={"message_id": answers[0]["id"], "vote": "up"},
    )
    assert vote.status_code == 200
