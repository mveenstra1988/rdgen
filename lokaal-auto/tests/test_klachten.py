from pathlib import Path

from fastapi.testclient import TestClient

from app import engine, store, tools


def _client(tmp_path, monkeypatch, workspace: Path | None = None) -> TestClient:
    monkeypatch.setenv("LOKAAL_AUTO_HOME", str(tmp_path / "config"))
    from app import settings
    from app.main import app

    if workspace:
        settings.update_settings({"workspace": str(workspace)})
    return TestClient(app)


def test_long_chat_keeps_rules_and_compacts(tmp_path, monkeypatch):
    client = _client(tmp_path, monkeypatch)
    chat = client.post("/api/chats", json={}).json()
    client.patch(f"/api/chats/{chat['id']}", json={"rules": "Noem altijd de werkmap."})
    saved = store.get_chat(chat["id"])
    for index in range(8):
        saved["messages"].append({"id": str(index), "role": "user", "content": f"Vraag {index} " + ("x" * 80)})
        saved["messages"].append({"id": "a" + str(index), "role": "assistant", "content": f"Antwoord {index}"})
    store.save_chat(saved)
    context = client.get(f"/api/chats/{chat['id']}/context").json()
    assert context["rules"] == "Noem altijd de werkmap."
    assert "Afspraken van dit gesprek" in context["carried"]
    history = engine._history(store.get_chat(chat["id"]), "", "hallo")
    assert "Noem altijd de werkmap." in history[0]["content"]
    assert "Commit en push" in history[0]["content"]


def test_scope_blocks_commit_and_unnamed_file(tmp_path, monkeypatch):
    workspace = tmp_path / "werk"
    workspace.mkdir()
    (workspace / "oud.txt").write_text("blijft", encoding="utf-8")
    client = _client(tmp_path, monkeypatch, workspace)
    blocked = engine._scope_block("run", {"command": "git commit -m x"}, "pas de tekst aan", workspace, True)
    assert "Commit" in blocked
    unnamed = engine._scope_block("write_file", {"path": "oud.txt", "content": "weg"}, "leg uit wat dit is", workspace, True)
    assert "oud.txt" in unnamed
    allowed = engine._scope_block("write_file", {"path": "oud.txt", "content": "nieuw"}, "pas oud.txt aan", workspace, True)
    assert allowed == ""
    assert tools.run_tool(workspace, "read_file", {"path": "oud.txt"}) == "blijft"
    assert client.get("/api/health").status_code == 200


def test_agent_change_is_reported_live(tmp_path, monkeypatch):
    from tests.mock_provider import start_mock

    workspace = tmp_path / "werk"
    workspace.mkdir()
    (workspace / "index.html").write_text("<h1>Oud</h1>\n", encoding="utf-8")
    start_mock(19941, "Lokaal", "qwen-local")
    client = _client(tmp_path, monkeypatch, workspace)
    from app import settings

    settings.update_settings({"lmstudio_url": "http://127.0.0.1:19941/v1"})
    chat = client.post("/api/chats", json={}).json()
    res = client.post(
        f"/api/chats/{chat['id']}/messages",
        json={"text": "Schrijf index.html met de tekst Nieuw", "model": "auto", "allow_changes": True, "scope_files": True},
    )
    assert res.status_code == 200
    assert '"type": "change"' in res.text
    assert "index.html" in res.text
    assert "Nieuw" in (workspace / "index.html").read_text(encoding="utf-8")


def test_diagram_stays_in_the_app(tmp_path, monkeypatch):
    client = _client(tmp_path, monkeypatch)
    made = client.post("/api/diagram", json={"prompt": "vraag, antwoord, klaar"})
    assert made.status_code == 200
    image = client.get(made.json()["url"])
    assert image.status_code == 200
    assert image.content[:8] == b"\x89PNG\r\n\x1a\n"
