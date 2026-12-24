import json
import sqlite3
from pathlib import Path

from app.recommend import recommend
from app.tools import run_tool, workspace_root


def test_recommend_follows_memory_table():
    small = recommend({"memory_gb": 8, "chip": "Apple M2", "max_or_ultra": False})
    mid = recommend({"memory_gb": 32, "chip": "Apple M3", "max_or_ultra": False})
    big = recommend({"memory_gb": 128, "chip": "Apple M2 Ultra", "max_or_ultra": True})
    assert small["chat"]["model"] == "google/gemma-4-e2b"
    assert small["code"]["model"] == "qwen/qwen3.5-4b"
    assert small["load_both"] is False
    assert mid["chat"]["model"] == "qwen/qwen3.6-35b-a3b"
    assert mid["code"]["model"] == "qwen/qwen3.8-27b"
    assert big["chat"]["model"] == "qwen/qwen3.8-flash-next"
    assert big["code"]["download"] == "qwen/qwen3.8-flash-next"


def test_tools_stay_inside_workspace(tmp_path):
    root = workspace_root(str(tmp_path))
    (tmp_path / "lees.txt").write_text("hallo", encoding="utf-8")
    assert "hallo" in run_tool(root, "read_file", {"path": "lees.txt"})
    try:
        run_tool(root, "read_file", {"path": "../geheim.txt"})
        raised = False
    except RuntimeError:
        raised = True
    assert raised


def test_import_reads_claude_chatgpt_and_cursor(tmp_path, monkeypatch):
    import app.importer as importer
    import app.store as store

    home = tmp_path / "home"
    home.mkdir()
    monkeypatch.setattr(importer, "HOME", home)
    monkeypatch.setenv("LOKAAL_AUTO_HOME", str(tmp_path / "config"))

    claude = home / ".claude" / "projects" / "demo"
    claude.mkdir(parents=True)
    (claude / "chat.jsonl").write_text(
        json.dumps({"type": "user", "message": {"role": "user", "content": "Hoi Claude"}})
        + "\n"
        + json.dumps({"type": "assistant", "message": {"role": "assistant", "content": "Hallo"}})
        + "\n",
        encoding="utf-8",
    )

    export = home / "Downloads"
    export.mkdir()
    (export / "conversations.json").write_text(
        json.dumps(
            [
                {
                    "title": "ChatGPT vraag",
                    "mapping": {
                        "a": {
                            "message": {
                                "author": {"role": "user"},
                                "content": {"parts": ["Hoi ChatGPT"]},
                                "create_time": 1,
                            }
                        },
                        "b": {
                            "message": {
                                "author": {"role": "assistant"},
                                "content": {"parts": ["Hoi terug"]},
                                "create_time": 2,
                            }
                        },
                    },
                }
            ]
        ),
        encoding="utf-8",
    )

    db = home / "Library" / "Application Support" / "Cursor" / "User" / "globalStorage" / "state.vscdb"
    db.parent.mkdir(parents=True)
    con = sqlite3.connect(db)
    con.execute("CREATE TABLE cursorDiskKV (key TEXT, value TEXT)")
    con.execute(
        "INSERT INTO cursorDiskKV VALUES (?, ?)",
        (
            "composerData:abc",
            json.dumps(
                {
                    "name": "Cursor chat",
                    "fullConversationHeadersOnly": [
                        {"bubbleId": "u1", "type": 1},
                        {"bubbleId": "a1", "type": 2},
                    ],
                }
            ),
        ),
    )
    con.execute(
        "INSERT INTO cursorDiskKV VALUES (?, ?)",
        ("bubbleId:abc:u1", json.dumps({"type": 1, "text": "Hoi Cursor"})),
    )
    con.execute(
        "INSERT INTO cursorDiskKV VALUES (?, ?)",
        ("bubbleId:abc:a1", json.dumps({"type": 2, "text": "Cursor antwoord"})),
    )
    con.commit()
    con.close()

    result = importer.run_import()
    assert result["counts"]["claude"] == 1
    assert result["counts"]["chatgpt"] == 1
    assert result["counts"]["cursor"] == 1
    titles = {chat["title"] for chat in store.list_chats()}
    assert "Hoi Claude" in titles or any("Claude" in t or t == "Hoi Claude" for t in titles)
    saved = [store.get_chat(item["id"]) for item in store.list_chats()]
    texts = [" ".join(m["content"] for m in chat["messages"]) for chat in saved if chat]
    assert any("Hoi Claude" in text for text in texts)
    assert any("Hoi ChatGPT" in text for text in texts)
    assert any("Hoi Cursor" in text for text in texts)
