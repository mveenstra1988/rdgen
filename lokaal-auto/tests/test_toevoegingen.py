from pathlib import Path

from fastapi.testclient import TestClient

from app import store, tools
from app.yes_gate import needs_yes


def _client(tmp_path, monkeypatch, workspace: Path | None = None) -> TestClient:
    monkeypatch.setenv("LOKAAL_AUTO_HOME", str(tmp_path / "config"))
    monkeypatch.setenv("LOKAAL_AUTO_CHROME_CDP", "0")
    from app import providers, settings
    from app.main import app

    providers.clear_catalog_cache()
    data = settings.load()
    data["use_cli"] = {"claude": False, "codex": False, "cursor": False, "gemini": False, "grok": False}
    data["quality_review"] = False
    if workspace:
        data["workspace"] = str(workspace)
    settings.save(data)
    return TestClient(app)


def test_read_tools_stay_open_and_writes_need_yes():
    assert needs_yes("read_file", {"path": "a.txt"}) is False
    assert needs_yes("web_search", {"query": "iets"}) is False
    assert needs_yes("mcp_call", {"tool": "list_files"}) is False
    assert needs_yes("mcp_call", {"tool": "write_file"}) is True
    assert needs_yes("write_file", {"path": "a.txt"}) is True
    assert needs_yes("ssh", {"command": "hostname"}) is False
    assert needs_yes("ssh", {"command": "reboot"}) is True
    assert needs_yes("vit_werk", {"actie": "lijst"}) is False
    assert needs_yes("vit_werk", {"actie": "start"}) is True


def test_windows_and_search_status(tmp_path, monkeypatch):
    client = _client(tmp_path, monkeypatch)
    chat = client.post("/api/chats", json={}).json()
    project = client.post("/api/projects", json={"name": "Proefproject"}).json()
    page = client.get("/venster?soort=chat&id=" + chat["id"])
    assert page.status_code == 200
    assert "venster.js" in page.text
    assert "design-pane" in page.text
    assert client.get("/venster?soort=project&id=" + project["id"]).status_code == 200
    assert client.get("/venster?soort=ontwerp").status_code == 200
    status = client.get("/api/zoekbron").json()
    assert status["aanwezig"] is False
    assert "SearXNG" in status["detail"]
    dictee = client.get("/api/dictee").json()
    assert dictee["ok"] is True
    hub = client.get("/api/servicehub").json()
    assert hub.get("auto_send") in {False, None} or hub.get("needs_yes") is True


def test_knowledge_cites_the_file(tmp_path, monkeypatch):
    folder = tmp_path / "map"
    folder.mkdir()
    (folder / "oplever.md").write_text("De ketel staat in de kelder naast de meter.", encoding="utf-8")
    client = _client(tmp_path, monkeypatch)

    def fake_embed(texts):
        return [[float(len(text)), 1.0, 0.5] for text in texts]

    monkeypatch.setattr("app.kennis.embed_texts", fake_embed)
    indexed = client.post("/api/kennis/index", json={"map": str(folder), "project_id": "p1"})
    assert indexed.status_code == 200
    assert indexed.json()["embedding"] is True
    found = client.post("/api/kennis/zoek", json={"query": "waar staat de ketel", "map": str(folder), "project_id": "p1"})
    assert found.status_code == 200
    hits = found.json()["hits"]
    assert hits
    assert hits[0]["pad"] == "oplever.md"
    assert "kelder" in hits[0]["passage"]


def test_design_preview_stays_local(tmp_path, monkeypatch):
    from app import ontwerp

    client = _client(tmp_path, monkeypatch)
    saved = ontwerp.save_html("<!doctype html><html><body><h1>Lokaal</h1></body></html>", "proef")
    page = client.get(saved["preview"])
    assert page.status_code == 200
    assert "Lokaal" in page.text
    assert "share" not in page.text.lower()
    blocked = client.post("/api/ontwerp", json={"beschrijving": "kort", "soort": "pagina"})
    assert blocked.status_code == 422


def test_scheduled_task_does_not_write(tmp_path, monkeypatch):
    from tests.mock_provider import start_mock
    from app import settings, providers
    import asyncio
    from app import engine

    workspace = tmp_path / "werk"
    workspace.mkdir()
    target = workspace / "index.html"
    target.write_text("<h1>Oud</h1>\n", encoding="utf-8")
    start_mock(19971, "Lokaal", "qwen-local")
    client = _client(tmp_path, monkeypatch, workspace)
    settings.update_settings({"lmstudio_url": "http://127.0.0.1:19971/v1"})
    providers.clear_catalog_cache()
    chat = client.post("/api/chats", json={}).json()

    async def run():
        async for _event in engine.answer_turn(
            chat["id"],
            "Schrijf index.html met de tekst Nieuw",
            work_mode="plan",
            allow_changes=True,
            draft_only=True,
        ):
            pass

    asyncio.run(run())
    assert "Oud" in target.read_text(encoding="utf-8")
    assert "Nieuw" not in target.read_text(encoding="utf-8")
    saved = store.get_chat(chat["id"])
    assert not (saved.get("pending_tools") or [])
    task = client.post("/api/tasks", json={"text": "Lees de mail en maak een concept", "minutes": 5}).json()
    assert task["alleen_concept"] is True


def test_password_reset_and_servicehub_send_stay_blocked(tmp_path, monkeypatch):
    client = _client(tmp_path, monkeypatch)
    password = client.post(
        "/api/systemen/werk",
        json={"systeem": "mailcow", "actie": "mailbox-wachtwoord", "query": "iemand", "ja": True},
    )
    assert password.status_code == 400
    from app.mac_rules import prompt_block

    text = prompt_block()
    assert "Klantwachtwoorden" in text
    assert "—" not in text
    from app.zoekbron import searx_status

    status = searx_status()
    assert status["aanwezig"] is False
    assert "SearXNG" in str(status["detail"])
    hub = client.get("/api/servicehub").json()
    assert hub.get("needs_yes") is True
