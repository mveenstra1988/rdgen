from fastapi.testclient import TestClient

from app import store
from tests.mock_provider import start_mock


def _client(tmp_path, monkeypatch, port: int):
    monkeypatch.setenv("LOKAAL_AUTO_HOME", str(tmp_path))
    from app import providers, settings
    from app.main import app

    providers.clear_catalog_cache()
    data = settings.load()
    data["use_cli"] = {"claude": False, "codex": False, "cursor": False, "gemini": False, "grok": False}
    settings.save(data)
    settings.update_settings({"lmstudio_url": f"http://127.0.0.1:{port}/v1"})
    providers.clear_catalog_cache()
    return TestClient(app)


def test_note_changes_later_chats_but_not_from_customer_work(tmp_path, monkeypatch):
    start_mock(19931, "Lokaal", "qwen-local")
    client = _client(tmp_path, monkeypatch, 19931)
    chat = client.post("/api/chats", json={}).json()
    res = client.post(
        f"/api/chats/{chat['id']}/messages",
        json={"text": "Voortaan leg je elke knop kort uit.", "model": "auto"},
    )
    assert res.status_code == 200
    assert "Ik pas me hierop aan" in res.text
    saved = (tmp_path / "aanpassingen.md").read_text(encoding="utf-8")
    assert "Werkregel: Voortaan leg je elke knop kort uit." in saved

    hidden = client.post("/api/chats", json={"incognito": True}).json()
    client.post(
        f"/api/chats/{hidden['id']}/messages",
        json={"text": "Ik mis een geheim dat niet bewaard mag.", "model": "auto"},
    )
    customer = client.post("/api/chats", json={}).json()
    client.post(
        f"/api/chats/{customer['id']}/messages",
        json={"text": "Ik mis de gegevens van klant Jansen.", "model": "auto", "customer": True},
    )
    saved = (tmp_path / "aanpassingen.md").read_text(encoding="utf-8")
    assert "geheim" not in saved
    assert "Jansen" not in saved

    later = client.post("/api/chats", json={}).json()
    from app import store
    from app.engine import _history

    system = _history(store.get_chat(later["id"]), "", "hallo")[0]["content"]
    assert "Werkregel: Voortaan leg je elke knop kort uit." in system

    plain = client.post("/api/chats", json={}).json()
    client.post(
        f"/api/chats/{plain['id']}/messages",
        json={"text": "Wat doet een printer?", "model": "auto"},
    )
    saved = (tmp_path / "aanpassingen.md").read_text(encoding="utf-8")
    assert "Wat doet een printer?" not in saved


def test_app_files_change_only_with_permission(tmp_path, monkeypatch):
    start_mock(19932, "Lokaal", "qwen-local")
    app_dir = tmp_path / "eigen-app"
    (app_dir / "web").mkdir(parents=True)
    (app_dir / "app").mkdir()
    (app_dir / "app" / "privacy.py").write_text("filter blijft\n", encoding="utf-8")
    monkeypatch.setenv("LOKAAL_AUTO_APP", str(app_dir))
    client = _client(tmp_path, monkeypatch, 19932)
    chat = client.post("/api/chats", json={}).json()
    blocked = client.post(
        f"/api/chats/{chat['id']}/messages",
        json={
            "text": "Pas de app zelf aan en schrijf zelf/web/aanpas-proef.txt",
            "model": "auto",
            "allow_changes": False,
        },
    )
    assert blocked.status_code == 200
    assert not (app_dir / "web" / "aanpas-proef.txt").exists()
    assert "Wijzigingen toestaan" in blocked.text

    allowed = client.post(
        f"/api/chats/{chat['id']}/messages",
        json={
            "text": "Pas de app zelf aan en schrijf zelf/web/aanpas-proef.txt",
            "model": "auto",
            "work_mode": "agent",
            "allow_changes": True,
        },
    )
    assert allowed.status_code == 200
    assert not (app_dir / "web" / "aanpas-proef.txt").exists()
    pending = store.get_chat(chat["id"]).get("pending_tools") or []
    assert pending
    ja = client.post(f"/api/chats/{chat['id']}/tool-ja", json={"id": pending[-1]["id"], "ja": True})
    assert ja.status_code == 200
    assert (app_dir / "web" / "aanpas-proef.txt").read_text(encoding="utf-8") == "aangepast"
    assert (app_dir / "app" / "privacy.py").read_text(encoding="utf-8") == "filter blijft\n"

    from app.adapt import run_self_tool

    try:
        run_self_tool("write_file", {"path": "zelf/app/privacy.py", "content": "weg"})
        raise AssertionError("privacyfilter mocht niet wijzigen")
    except RuntimeError as exc:
        assert "privacyfilter" in str(exc).lower()
