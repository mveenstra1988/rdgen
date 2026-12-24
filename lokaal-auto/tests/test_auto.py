import os
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from tests.mock_provider import start_mock


@pytest.fixture()
def home(tmp_path, monkeypatch):
    monkeypatch.setenv("LOKAAL_AUTO_HOME", str(tmp_path))
    return tmp_path


@pytest.fixture()
def client(home):
    from app import providers, settings
    from app.main import app

    providers.clear_catalog_cache()
    data = settings.load()
    data["use_cli"] = {"claude": False, "codex": False, "cursor": False, "gemini": False}
    settings.save(data)
    providers.clear_catalog_cache()
    return TestClient(app)


def test_short_question_prefers_local_and_code_prefers_cloud():
    from app.router import plan

    models = [
        {"id": "lmstudio:qwen", "provider": "lmstudio", "model": "qwen", "label": "qwen", "local": True},
        {"id": "claude_cli:local:sonnet", "provider": "claude_cli", "model": "sonnet", "label": "Claude", "local": False},
    ]
    short = plan("Hoi, hoe laat is het ongeveer?", models)
    code = plan("Schrijf een python functie die een bugfixt.", models)
    assert short["model"]["provider"] == "lmstudio"
    assert code["model"]["provider"] == "claude_cli"
    assert short["model"]["id"] != code["model"]["id"]
    thanks = plan("Dank je", models, previous_user="Schrijf een python functie die een api bug oplost.")
    follow = plan("korter", models, previous_user="Schrijf een python functie die een api bug oplost.")
    assert thanks["model"]["provider"] == "lmstudio"
    assert follow["model"]["provider"] == "claude_cli"


def test_same_chat_routes_each_question(client, home, monkeypatch, tmp_path):
    lm = start_mock(19781, "Lokaal", "qwen-local")
    bindir = tmp_path / "bin"
    bindir.mkdir()
    stub = bindir / "claude"
    stub.write_text("#!/bin/sh\nprintf 'Claude abonnement antwoordt\\n'\n", encoding="utf-8")
    stub.chmod(0o755)
    monkeypatch.setenv("PATH", str(bindir))
    try:
        from app import providers, settings

        settings.update_settings({"lmstudio_url": "http://127.0.0.1:19781/v1"})
        data = settings.load()
        data["use_cli"] = {"claude": True, "codex": False, "cursor": False, "gemini": False}
        settings.save(data)
        providers.clear_catalog_cache()
        chat = client.post("/api/chats").json()
        first = client.post(
            f"/api/chats/{chat['id']}/messages",
            json={"text": "Hoi", "model": "auto"},
        )
        second = client.post(
            f"/api/chats/{chat['id']}/messages",
            json={"text": "Schrijf een python functie voor een api bug.", "model": "auto"},
        )
        assert first.status_code == 200
        assert second.status_code == 200
        saved = client.get(f"/api/chats/{chat['id']}").json()
        answers = [m for m in saved["messages"] if m["role"] == "assistant"]
        assert len(answers) == 2
        assert answers[0]["route"]["provider"] == "lmstudio"
        assert answers[1]["route"]["provider"] == "claude_cli"
        assert "Lokaal antwoordt" in answers[0]["content"]
        assert "Claude abonnement antwoordt" in answers[1]["content"]
        assert answers[0]["steps"][0] == "Vraag ontvangen."
        assert any("Auto koos" in step for step in answers[1]["steps"])
        assert answers[1]["steps"][-1] == "Klaar."
    finally:
        lm.shutdown()


def test_keys_are_rejected(client):
    res = client.post("/api/accounts", json={"provider": "openai", "label": "Nee", "api_key": "geheim"})
    assert res.status_code == 400
    assert "abonnementen" in res.json()["detail"]


def test_phone_needs_pin(client, home):
    from app import settings

    settings.update_settings({"pin": "2468", "lan_enabled": True})
    assert settings.pin_ok("2468")
    assert not settings.pin_ok("0000")
    public = client.get("/api/settings").json()
    assert public["lan_enabled"] is True
    assert public["pin_set"] is True
    assert "pin_hash" not in public
