import json
import sqlite3
import zipfile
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


def test_import_reads_all_sources_without_cap(tmp_path, monkeypatch):
    home = tmp_path / "user"
    home.mkdir()
    monkeypatch.setattr(Path, "home", lambda: home)
    monkeypatch.setenv("LOKAAL_AUTO_HOME", str(tmp_path / "config"))

    claude = home / ".claude" / "projects" / "demo"
    claude.mkdir(parents=True)
    for index in range(3):
        (claude / f"chat-{index}.jsonl").write_text(
            json.dumps({"type": "user", "message": {"role": "user", "content": f"vraag {index}"}})
            + "\n"
            + json.dumps({"type": "assistant", "message": {"role": "assistant", "content": f"antwoord {index}"}})
            + "\n",
            encoding="utf-8",
        )
    (claude / "memory").mkdir()
    (claude / "memory" / "MEMORY.md").write_text("token=geheimwaarde\nBewaar de werkmap.\n", encoding="utf-8")
    (home / ".claude" / "CLAUDE.md").write_text("Claude regel zonder geheim.\n", encoding="utf-8")
    (home / ".claude" / "settings.json").write_text(
        json.dumps(
            {
                "theme": "auto",
                "enabledPlugins": {"demo-plugin": True, "uit-plugin": False},
                "modelSettings": {"demo-model": {"autoCompactWindow": "auto"}},
                "apiKey": "mag-niet-mee",
            }
        ),
        encoding="utf-8",
    )
    idb = home / "Library" / "Application Support" / "Claude" / "IndexedDB" / "https_claude.ai_0.indexeddb.leveldb"
    idb.mkdir(parents=True)
    (idb / "000003.log").write_bytes(b"composer draft zonder chat_messages")

    app_sessions = home / "Library" / "Application Support" / "Claude" / "local-agent-mode-sessions"
    app_sessions.mkdir(parents=True)
    (app_sessions / "local.jsonl").write_text(
        json.dumps({"role": "user", "content": "lokale sessie"}) + "\n",
        encoding="utf-8",
    )

    chat_dir = home / "Library" / "Application Support" / "com.openai.chat" / "conversations-v3-demo"
    chat_dir.mkdir(parents=True)
    (chat_dir / "een.json").write_text(
        json.dumps(
            {
                "title": "Appgesprek",
                "mapping": {
                    "1": {
                        "message": {
                            "author": {"role": "user"},
                            "content": {"parts": ["hallo app"]},
                            "create_time": 1,
                        }
                    }
                },
            }
        ),
        encoding="utf-8",
    )
    (chat_dir / "stuk.data").write_bytes(b"\x00\x01niet-leesbaar")

    export = {
        "name": "Exportgesprek",
        "uuid": "export-1",
        "chat_messages": [
            {"sender": "human", "text": "vraag uit export", "content": [{"content_type": "text", "text": "vraag uit export"}]},
            {"sender": "assistant", "text": "antwoord uit export", "content": [{"content_type": "text", "text": "antwoord uit export"}]},
        ],
    }
    downloads = home / "Downloads"
    downloads.mkdir()
    zip_path = downloads / "chatgpt.zip"
    with zipfile.ZipFile(zip_path, "w") as zf:
        zf.writestr("conversations.json", json.dumps([export]))
    (downloads / "stuk.zip").write_bytes(b"geen zip")

    codex_sessions = home / ".codex" / "sessions"
    codex_sessions.mkdir(parents=True)
    (codex_sessions / "rollout.jsonl").write_text(
        json.dumps({"payload": {"role": "user", "content": "codex vraag"}}) + "\n",
        encoding="utf-8",
    )
    state = home / ".codex" / "state_5.sqlite"
    history = home / ".codex" / "thread_history_1.sqlite"
    con = sqlite3.connect(state)
    con.execute("CREATE TABLE threads (id TEXT, rollout_path TEXT, title TEXT, name TEXT)")
    con.execute("CREATE TABLE projects (id TEXT, name TEXT)")
    con.execute("CREATE TABLE project_roots (project_id TEXT, position INT, path TEXT)")
    con.execute("INSERT INTO threads VALUES ('t1', '', 'Sqlite-thread', '')")
    con.execute("INSERT INTO projects VALUES ('p1', 'CodexProject')")
    con.execute("INSERT INTO project_roots VALUES ('p1', 0, '/tmp/codex')")
    con.commit()
    con.close()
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
    (home / ".codex" / "AGENTS.md").write_text("Codex geheugenregel.\n", encoding="utf-8")
    (home / ".codex" / "config.toml").write_text(
        'model = "demo-codex"\n[plugins."demo@local"]\nenabled = true\n',
        encoding="utf-8",
    )
    rules = home / ".codex" / "rules"
    rules.mkdir()
    (rules / "default.rules").write_text("Codex regel zonder geheim.\n", encoding="utf-8")
    plugin = home / ".codex" / "plugins" / "cache" / "demo" / "skills" / "plugin-skill"
    plugin.mkdir(parents=True)
    (plugin / "SKILL.md").write_text("---\nname: plugin-skill\ndescription: Codex plugin.\n---\n\nDoe dit.\n", encoding="utf-8")

    cursor_dir = home / ".cursor" / "chats" / "abc"
    cursor_dir.mkdir(parents=True)
    db = cursor_dir / "store.db"
    con = sqlite3.connect(db)
    con.execute("CREATE TABLE blobs (id TEXT, data BLOB)")
    con.execute("CREATE TABLE meta (key TEXT, value TEXT)")
    con.execute(
        "INSERT INTO blobs VALUES ('1', ?)",
        (json.dumps({"role": "user", "content": "cursor mapvraag"}).encode(),),
    )
    con.execute(
        "INSERT INTO blobs VALUES ('2', ?)",
        (b"xxxx" + json.dumps({"role": "assistant", "content": "cursor mapantwoord"}).encode(),),
    )
    con.commit()
    con.close()
    (home / ".cursor" / "projects" / "CursorProj").mkdir(parents=True)
    (home / ".cursor" / "GEBRUIKERSREGELS.md").write_text("Cursor gebruikersregel.\n", encoding="utf-8")
    vscdb = home / "Library" / "Application Support" / "Cursor" / "User" / "globalStorage"
    vscdb.mkdir(parents=True)
    con = sqlite3.connect(vscdb / "state.vscdb")
    con.execute("CREATE TABLE cursorDiskKV (key TEXT, value TEXT)")
    composer = {
        "name": "Composer",
        "fullConversationHeadersOnly": [{"bubbleId": "b1"}, {"bubbleId": "b2"}],
    }
    con.execute("INSERT INTO cursorDiskKV VALUES ('composerData:c1', ?)", (json.dumps(composer),))
    con.execute("INSERT INTO cursorDiskKV VALUES ('bubbleId:c1:b1', ?)", (json.dumps({"type": 1, "text": "composer vraag"}),))
    con.execute("INSERT INTO cursorDiskKV VALUES ('bubbleId:c1:b2', ?)", (json.dumps({"type": 2, "text": "composer antwoord"}),))
    con.commit()
    con.close()

    from app import extra_memory, importer, settings, skills, store
    from app.mac_rules import prompt_block
    from app.tools import memory_text

    monkeypatch.setattr(skills, "HOME", home)
    monkeypatch.setattr(extra_memory, "PERSONAL", home / "geen-persoonlijk-geheugen")
    result = importer.run_import()
    assert result["counts"]["claude"] >= 4
    long_chat = {
        "role": "user",
        "content": "x" * 9000,
    }
    from app.importer import _chat
    compact = _chat("claude", "lang", [long_chat] * 90, "origin-lang")
    assert compact is not None
    assert len(compact["messages"]) == 90
    assert compact["messages"][0]["content"]
    assert compact["messages"][-1]["content"]
    store.upsert_chats([compact])
    saved = store.get_chat(compact["id"])
    assert saved is not None
    assert len(saved["messages"]) == 90
    assert result["counts"]["chatgpt"] >= 2
    assert result["counts"]["codex"] >= 2
    assert result["counts"]["cursor"] >= 2
    assert result["imported"] >= 10
    assert result["skipped"]["chatgpt"]["unreadable"] >= 2
    assert result["projects_added"] >= 3
    assert result["skills"]["codex_plugin_files"] == 1
    assert result["rules"]["codex"] == 1
    assert result["rules"]["cursor"] == 1
    origins = store.existing_origins()
    assert any(item.endswith("chat-0.jsonl") for item in origins)
    memory = memory_text()
    assert "geheimwaarde" not in memory
    assert "Bewaar de werkmap" in memory
    rules_text = prompt_block("", "toon de regels")
    assert "Codex regel zonder geheim" in rules_text
    assert "Cursor gebruikersregel" in rules_text
    assert "Klantwachtwoorden" in prompt_block()
    adopted = skills.public()
    names = {item["name"] for item in adopted["skills"]}
    assert "plugin-skill" in names

    before = store.chat_counts()["total"]
    again = importer.run_import()
    assert store.chat_counts()["total"] == before
    assert again["projects_added"] == 0
    assert again["settings"]["skipped_secrets"] >= 1
    public = settings.load()
    source = public.get("source_settings") or {}
    blob = json.dumps(source)
    lowered = blob.lower()
    assert source.get("claude", {}).get("theme") == "auto"
    assert source.get("claude", {}).get("plugins", {}).get("demo-plugin") is True
    assert source.get("codex", {}).get("model") == "demo-codex"
    assert "geheimwaarde" not in blob
    assert "mag-niet-mee" not in blob
    assert "apikey" not in lowered
    assert "cookie" not in lowered
    assert "password" not in lowered
    assert result["skipped"]["claude"].get("indexeddb_imported") == 0


def test_import_preview_has_codex(tmp_path, monkeypatch):
    home = tmp_path / "user"
    home.mkdir()
    monkeypatch.setattr(Path, "home", lambda: home)
    client = _client(tmp_path, monkeypatch)
    preview = client.get("/api/import/preview").json()
    assert "codex" in preview["counts"]
    assert "claude" in preview["counts"]
    assert preview["counts"]["codex"] == 0
