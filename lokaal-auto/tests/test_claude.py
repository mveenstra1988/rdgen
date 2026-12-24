import io
import zipfile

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


def _reply(client, chat_id, text, **extra):
    payload = {"text": text, "model": "auto", **extra}
    res = client.post(f"/api/chats/{chat_id}/messages", json=payload)
    assert res.status_code == 200
    return res.text


def test_help_and_project_stay_in_the_chat(tmp_path, monkeypatch):
    client = _client(tmp_path, monkeypatch)
    project = client.post("/api/projects", json={"name": "Werk", "instructions": "Schrijf kort."}).json()
    chat = client.post("/api/chats", json={"project_id": project["id"], "style": "kort"}).json()
    body = _reply(client, chat["id"], "/help")
    assert "/compact" in body
    assert "/init" in body
    saved = client.get(f"/api/chats/{chat['id']}").json()
    assert saved["project_id"] == project["id"]
    assert saved["style"] == "kort"
    listed = client.get("/api/chats", params={"q": "compact"}).json()["chats"]
    assert any(item["id"] == chat["id"] for item in listed)


def test_incognito_chat_is_hidden_and_memory_can_be_edited(tmp_path, monkeypatch):
    client = _client(tmp_path, monkeypatch)
    hidden = client.post("/api/chats", json={"incognito": True}).json()
    _reply(client, hidden["id"], "/status")
    visible = client.get("/api/chats").json()["chats"]
    assert all(item["id"] != hidden["id"] for item in visible)
    client.post("/api/memory", json={"text": "- Werkmap staat klaar.\n"})
    memory = client.get("/api/memory").json()
    assert "Werkmap staat klaar" in memory["text"]
    chat = client.post("/api/chats", json={}).json()
    body = _reply(client, chat["id"], "/memory")
    assert "Werkmap staat klaar" in body


def test_init_writes_claude_md_and_compact_shortens(tmp_path, monkeypatch):
    client = _client(tmp_path, monkeypatch)
    work = tmp_path / "werk"
    work.mkdir()
    (work / "lees.txt").write_text("hallo", encoding="utf-8")
    client.post("/api/settings", json={"workspace": str(work)})
    chat = client.post("/api/chats", json={}).json()
    body = _reply(client, chat["id"], "/init")
    assert "CLAUDE.md" in body
    assert (work / "CLAUDE.md").is_file()
    again = _reply(client, chat["id"], "/init")
    assert "bestaan al" in again
    assert (work / "AGENTS.md").is_file()
    saved = client.get(f"/api/chats/{chat['id']}").json()
    saved["messages"] = [
        {"id": str(i), "role": "user" if i % 2 == 0 else "assistant", "content": f"bericht {i}"}
        for i in range(8)
    ]
    from app import store

    store.save_chat(saved)
    short = _reply(client, chat["id"], "/compact")
    assert "ingekort" in short
    after = client.get(f"/api/chats/{chat['id']}").json()
    assert len(after["messages"]) < 10
    assert any("Samenvatting" in (msg.get("content") or "") for msg in after["messages"])


def test_word_upload_reads_text(tmp_path, monkeypatch):
    client = _client(tmp_path, monkeypatch)
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as archive:
        archive.writestr(
            "word/document.xml",
            '<?xml version="1.0"?><w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">'
            "<w:body><w:p><w:r><w:t>Hallo uit Word</w:t></w:r></w:p></w:body></w:document>",
        )
    res = client.post("/api/uploads", files={"file": ("brief.docx", buf.getvalue(), "application/vnd.openxmlformats-officedocument.wordprocessingml.document")})
    assert res.status_code == 200
    assert "Hallo uit Word" in res.json()["text"]


def test_research_adds_sources_before_the_answer(tmp_path, monkeypatch):
    client = _client(tmp_path, monkeypatch)
    start_mock(19881, "Lokaal", "qwen-local")
    from app import settings

    settings.update_settings({"lmstudio_url": "http://127.0.0.1:19881/v1"})
    monkeypatch.setattr("app.tools.web_search", lambda query: "Bron " + query)
    chat = client.post("/api/chats", json={}).json()
    body = _reply(client, chat["id"], "/research hoe werkt een warmtepomp")
    assert "Onderzoek zoekt bronnen" in body
    saved = client.get(f"/api/chats/{chat['id']}").json()
    user = [msg for msg in saved["messages"] if msg["role"] == "user"][-1]
    assert "Bron" in user["content"]
    answers = [msg for msg in saved["messages"] if msg["role"] == "assistant"]
    assert answers
    assert "warmtepomp" in answers[-1]["content"]
