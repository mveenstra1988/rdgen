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
        {"id": "anthropic:a:claude-sonnet-5-6", "provider": "anthropic", "model": "claude-sonnet-5-6", "label": "Claude", "local": False},
    ]
    short = plan("Hoi, hoe laat is het ongeveer?", models)
    code = plan("Schrijf een python functie die een bugfixt.", models)
    assert short["model"]["provider"] == "lmstudio"
    assert code["model"]["provider"] == "anthropic"
    assert short["model"]["id"] != code["model"]["id"]
    thanks = plan("Dank je", models, previous_user="Schrijf een python functie die een api bug oplost.")
    follow = plan("korter", models, previous_user="Schrijf een python functie die een api bug oplost.")
    assert thanks["model"]["provider"] == "lmstudio"
    assert follow["model"]["provider"] == "anthropic"


def test_same_chat_routes_each_question(client, home):
    lm = start_mock(19781, "Lokaal", "qwen-local")
    cloud = start_mock(19782, "Claude", "claude-sonnet-5-6")
    try:
        from app import settings

        settings.update_settings({"lmstudio_url": "http://127.0.0.1:19781/v1"})
        settings.add_account(
            {
                "provider": "openai_compat",
                "label": "Claude test",
                "api_key": "k1",
                "base_url": "http://127.0.0.1:19782/v1",
            }
        )
        from app import providers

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
        assert answers[1]["route"]["provider"] == "openai_compat"
        assert "Lokaal antwoordt" in answers[0]["content"]
        assert "Claude antwoordt" in answers[1]["content"]
    finally:
        lm.shutdown()
        cloud.shutdown()


def test_second_key_takes_over_after_rate_limit(client):
    bad = start_mock(19783, "Eerste", "gpt-6.2-sol", fail_keys={"bad"})
    good = start_mock(19784, "Tweede", "gpt-6.2-sol")
    try:
        from app import providers, settings

        settings.add_account(
            {
                "id": "one",
                "provider": "openai",
                "label": "Eerste",
                "api_key": "bad",
                "base_url": "http://127.0.0.1:19783/v1",
            }
        )
        settings.add_account(
            {
                "id": "two",
                "provider": "openai",
                "label": "Tweede",
                "api_key": "good",
                "base_url": "http://127.0.0.1:19784/v1",
            }
        )
        providers.clear_catalog_cache()
        chat = client.post("/api/chats").json()
        res = client.post(
            f"/api/chats/{chat['id']}/messages",
            json={"text": "Leg uit hoe een zoekmachine werkt en vergelijk twee bronnen.", "model": "auto"},
        )
        assert res.status_code == 200
        saved = client.get(f"/api/chats/{chat['id']}").json()
        answer = [m for m in saved["messages"] if m["role"] == "assistant"][-1]
        assert "Tweede antwoordt" in answer["content"]
    finally:
        bad.shutdown()
        good.shutdown()


def test_phone_needs_pin(client, home):
    from app import settings

    settings.update_settings({"pin": "2468", "lan_enabled": True})
    assert settings.pin_ok("2468")
    assert not settings.pin_ok("0000")
    public = client.get("/api/settings").json()
    assert public["lan_enabled"] is True
    assert public["pin_set"] is True
    assert "pin_hash" not in public
