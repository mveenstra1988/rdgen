from pathlib import Path

from fastapi.testclient import TestClient

from app.tools import remember
from tests.mock_provider import start_mock


def test_attachment_reaches_the_model(tmp_path, monkeypatch):
    server = start_mock(19791, "Lokaal", "qwen-local")
    try:
        monkeypatch.setenv("LOKAAL_AUTO_HOME", str(tmp_path))
        from app import providers, settings
        from app.main import app

        data = settings.load()
        data["use_cli"] = {"claude": False, "codex": False, "cursor": False, "gemini": False}
        data["lmstudio_url"] = "http://127.0.0.1:19791/v1"
        settings.save(data)
        providers.clear_catalog_cache()
        client = TestClient(app)
        chat = client.post("/api/chats").json()
        res = client.post(
            f"/api/chats/{chat['id']}/messages",
            json={
                "text": "Wat staat in de bijlage?",
                "model": "auto",
                "attachments": [{"name": "notitie.txt", "text": "Projectcode ALFA"}],
            },
        )
        assert res.status_code == 200
        saved = client.get(f"/api/chats/{chat['id']}").json()
        answer = [msg for msg in saved["messages"] if msg["role"] == "assistant"][-1]
        assert "Projectcode ALFA" in answer["content"]
    finally:
        server.shutdown()


def test_workspace_lets_claude_use_its_own_tools(tmp_path, monkeypatch):
    bindir = tmp_path / "bin"
    bindir.mkdir()
    log = tmp_path / "argv.txt"
    stub = bindir / "claude"
    stub.write_text(
        "#!/bin/sh\n"
        f"printf '%s\\n' \"$@\" > {log}\n"
        "printf 'Claude deed de taak\\n'\n",
        encoding="utf-8",
    )
    stub.chmod(0o755)
    workspace = tmp_path / "werk"
    workspace.mkdir()
    monkeypatch.setenv("PATH", f"{bindir}:/usr/bin:/bin")
    monkeypatch.setenv("LOKAAL_AUTO_HOME", str(tmp_path / "config"))
    from app import providers, settings
    from app.main import app

    settings.update_settings({"workspace": str(workspace)})
    data = settings.load()
    data["use_cli"] = {"claude": True, "codex": False, "cursor": False, "gemini": False}
    settings.save(data)
    providers.clear_catalog_cache()
    client = TestClient(app)
    chat = client.post("/api/chats").json()
    models = client.get("/api/status").json()["models"]
    chosen = next(item for item in models if item["provider"] == "claude_cli")
    res = client.post(
        f"/api/chats/{chat['id']}/messages",
        json={"text": "Pas het bestand aan.", "model": chosen["id"], "allow_changes": True},
    )
    assert res.status_code == 200
    argv = Path(log).read_text(encoding="utf-8")
    assert "acceptEdits" not in argv
    assert "--permission-mode" in argv
    assert "plan" in argv
    assert "Read,WebSearch" in argv


def test_remember_keeps_a_note(tmp_path, monkeypatch):
    monkeypatch.setenv("LOKAAL_AUTO_HOME", str(tmp_path))
    assert remember("De klantmap blijft lokaal.") == "Onthouden."
    from app.tools import memory_text

    assert "klantmap" in memory_text()
