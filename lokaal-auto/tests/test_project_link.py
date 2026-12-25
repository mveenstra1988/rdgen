import json
import sqlite3
from pathlib import Path

from fastapi.testclient import TestClient


def _client(tmp_path, monkeypatch) -> TestClient:
    monkeypatch.setenv("LOKAAL_AUTO_HOME", str(tmp_path / "config"))
    monkeypatch.setenv("LOKAAL_AUTO_CHROME_CDP", "0")
    from app import providers, settings
    from app.main import app

    providers.clear_catalog_cache()
    data = settings.load()
    data["use_cli"] = {"claude": False, "codex": False, "cursor": False, "gemini": False, "grok": False}
    settings.save(data)
    return TestClient(app)


def _claude_chat(folder: Path, name: str) -> None:
    (folder / name).write_text(
        json.dumps({"type": "user", "message": {"role": "user", "content": "vraag"}})
        + "\n"
        + json.dumps({"type": "assistant", "message": {"role": "assistant", "content": "antwoord"}})
        + "\n",
        encoding="utf-8",
    )


def test_imported_chats_link_to_source_projects(tmp_path, monkeypatch):
    home = tmp_path / "user"
    home.mkdir()
    monkeypatch.setattr(Path, "home", lambda: home)
    monkeypatch.setenv("LOKAAL_AUTO_HOME", str(tmp_path / "config"))

    claude = home / ".claude" / "projects" / "demo"
    claude.mkdir(parents=True)
    _claude_chat(claude, "chat-0.jsonl")
    other = home / ".claude" / "projects" / "ander"
    other.mkdir(parents=True)
    _claude_chat(other, "chat-1.jsonl")

    downloads = home / "Downloads"
    downloads.mkdir()
    export = {
        "name": "Los",
        "uuid": "claude-export-1",
        "chat_messages": [
            {"sender": "human", "text": "exportvraag", "content": [{"type": "text", "text": "exportvraag"}]},
            {"sender": "assistant", "text": "exportantwoord", "content": [{"type": "text", "text": "exportantwoord"}]},
        ],
    }
    with __import__("zipfile").ZipFile(downloads / "conversations-000.zip", "w") as zf:
        zf.writestr("conversations.json", json.dumps([export]))

    cursor_proj = home / ".cursor" / "projects" / "CursorProj"
    cursor_proj.mkdir(parents=True)
    (cursor_proj / "c1.json").write_text("{}", encoding="utf-8")
    shared = home / ".cursor" / "projects" / "Gedeeld"
    shared.mkdir(parents=True)
    (shared / "c2.json").write_text("{}", encoding="utf-8")
    (cursor_proj / "c2.json").write_text("{}", encoding="utf-8")
    vscdb = home / "Library" / "Application Support" / "Cursor" / "User" / "globalStorage"
    vscdb.mkdir(parents=True)
    con = sqlite3.connect(vscdb / "state.vscdb")
    con.execute("CREATE TABLE cursorDiskKV (key TEXT, value TEXT)")
    for composer_id in ("c1", "c2"):
        composer = {
            "name": "Composer",
            "fullConversationHeadersOnly": [{"bubbleId": "b1"}, {"bubbleId": "b2"}],
        }
        con.execute("INSERT INTO cursorDiskKV VALUES (?, ?)", (f"composerData:{composer_id}", json.dumps(composer)))
        con.execute(
            "INSERT INTO cursorDiskKV VALUES (?, ?)",
            (f"bubbleId:{composer_id}:b1", json.dumps({"type": 1, "text": "composer vraag"})),
        )
        con.execute(
            "INSERT INTO cursorDiskKV VALUES (?, ?)",
            (f"bubbleId:{composer_id}:b2", json.dumps({"type": 2, "text": "composer antwoord"})),
        )
    con.commit()
    con.close()

    state = home / ".codex" / "state_5.sqlite"
    state.parent.mkdir(parents=True)
    con = sqlite3.connect(state)
    con.execute("CREATE TABLE threads (id TEXT, rollout_path TEXT, title TEXT, name TEXT, project_id TEXT, cwd TEXT)")
    con.execute("CREATE TABLE projects (id TEXT, name TEXT)")
    con.execute("CREATE TABLE project_roots (project_id TEXT, position INT, path TEXT)")
    work = home / "codex-werk"
    work.mkdir()
    con.execute("INSERT INTO threads VALUES ('t1', '', 'Thread', '', '', ?)", (str(work),))
    con.execute("INSERT INTO projects VALUES ('p1', 'CodexProject')")
    con.execute("INSERT INTO project_roots VALUES ('p1', 0, ?)", (str(work),))
    con.commit()
    con.close()
    history = home / ".codex" / "thread_history_1.sqlite"
    con = sqlite3.connect(history)
    con.execute(
        "CREATE TABLE thread_items (thread_id TEXT, turn_id TEXT, item_id TEXT, rollout_ordinal INT, created_at_ms INT, item_json TEXT, item_type TEXT, updated_at_ordinal INT, started_at_ms INT, completed_at_ms INT)"
    )
    con.execute(
        "INSERT INTO thread_items VALUES ('t1', 'u1', 'i1', 1, 1, ?, 'userMessage', 1, 1, 1)",
        (json.dumps({"content": [{"text": "sqlite vraag", "type": "input_text"}]}),),
    )
    con.execute(
        "INSERT INTO thread_items VALUES ('t1', 'u1', 'i2', 2, 2, ?, 'agentMessage', 2, 2, 2)",
        (json.dumps({"text": "sqlite antwoord"}),),
    )
    con.commit()
    con.close()

    from app import extra_memory, importer, projects, skills, store

    monkeypatch.setattr(skills, "HOME", home)
    monkeypatch.setattr(extra_memory, "PERSONAL", home / "geen-persoonlijk-geheugen")
    result = importer.run_import()
    assert result["linked"]["claude"] >= 2
    assert result["linked"]["cursor"] == 1
    assert result["linked"]["codex"] == 1

    by_origin = {item.get("origin"): item for item in projects.list_projects()}
    demo_id = by_origin[str(claude)]["id"]
    other_id = by_origin[str(other)]["id"]
    cursor_id = by_origin[str(cursor_proj)]["id"]
    shared_id = by_origin[str(shared)]["id"]
    codex_id = by_origin["codex-project:p1"]["id"]

    heads = store.imported_chat_heads()
    linked = {item["origin"]: item["project_id"] for item in heads}
    assert linked[str(claude / "chat-0.jsonl")] == demo_id
    assert linked[str(other / "chat-1.jsonl")] == other_id
    assert linked["c1"] == cursor_id
    assert linked["c2"] == ""
    assert linked["codex-thread:t1"] == codex_id
    export_origin = next(origin for origin in linked if "claude-export-1" in origin)
    assert linked[export_origin] == ""

    client = _client(tmp_path, monkeypatch)
    listed = client.get("/api/chats", params={"project": demo_id}).json()["chats"]
    assert len(listed) == 1
    projects_api = {item["id"]: item for item in client.get("/api/projects").json()["projects"]}
    assert projects_api[demo_id]["chat_count"] == 1
    assert projects_api[cursor_id]["chat_count"] == 1
    assert projects_api[shared_id]["chat_count"] == 0
    page = client.get("/venster?soort=project&id=" + demo_id)
    assert page.status_code == 200
    assert "project-list" in page.text
    assert "project-chat-count" in page.text

    kept = store.get_chat(listed[0]["id"])
    kept["project_id"] = other_id
    store.save_chat(kept)
    importer.run_import()
    again = store.get_chat(listed[0]["id"])
    assert again["project_id"] == other_id
    assert store.chat_counts()["total"] >= 5
