import json
import re
from pathlib import Path

from tests.test_project_link import _client


def _chat(chat_id, title, source, origin, messages, project_id=""):
    return {
        "id": chat_id,
        "title": title,
        "source": source,
        "origin": origin,
        "project_id": project_id,
        "created": 1.0,
        "updated": 1.0,
        "messages": [{"id": f"{chat_id}{i}", "role": "user", "content": text} for i, text in enumerate(messages)],
    }


def _setup(tmp_path, monkeypatch):
    home = tmp_path / "user"
    (home / "AI-projecten" / "VIT stack v2").mkdir(parents=True)
    monkeypatch.setattr(Path, "home", lambda: home)
    client = _client(tmp_path, monkeypatch)
    slug = re.sub(r"[^A-Za-z0-9]+", "-", str(home)).strip("-")
    return home, client, slug


def test_project_picker_shows_real_names_and_hides_empty(tmp_path, monkeypatch):
    home, client, slug = _setup(tmp_path, monkeypatch)
    from app import projects, store

    claude = str(home / ".claude" / "projects" / f"-{slug}-AI-projecten-VIT-stack-v2")
    cursor = str(home / ".cursor" / "projects" / f"{slug}-AI-projecten-VIT-stack-v2")
    empty = str(home / ".cursor" / "projects" / f"{slug}-AI-projecten-leeg")
    scratch = str(home / ".claude" / "projects" / "-private-tmp-proef")
    projects.upsert_projects(
        [
            {"id": "c1", "name": "v2", "source": "claude", "origin": claude},
            {"id": "k1", "name": Path(cursor).name, "source": "cursor", "origin": cursor},
            {"id": "e1", "name": Path(empty).name, "source": "cursor", "origin": empty},
            {"id": "s1", "name": "proef", "source": "claude", "origin": scratch},
        ]
    )
    store.upsert_chats(
        [
            _chat("a", "Bouw de site", "claude", claude + "/a.jsonl", ["Bouw de site"], "c1"),
            _chat("b", "Pas het menu aan", "cursor", "b", ["Pas het menu aan"], "k1"),
            _chat("s", "Tijdelijke test", "claude", scratch + "/s.jsonl", ["Tijdelijke test"], "s1"),
        ]
    )
    own = client.post("/api/projects", json={"name": "Eigen project"}).json()
    listed = client.get("/api/projects").json()["projects"]
    names = [item["name"] for item in listed]
    assert names == ["Eigen project", "VIT stack v2"]
    merged = listed[1]
    assert merged["chat_count"] == 2
    assert listed[0]["id"] == own["id"]
    chats = client.get("/api/chats", params={"project": merged["id"]}).json()["chats"]
    assert {item["id"] for item in chats} == {"a", "b"}
    assert client.get("/api/chats/a").json()["project_id"] == merged["id"]
    assert "s" not in {item["id"] for item in client.get("/api/chats").json()["chats"]}


def test_redacted_chat_titles_become_readable(tmp_path, monkeypatch):
    home, client, slug = _setup(tmp_path, monkeypatch)
    from app import store

    origin = str(home / ".cursor" / "chats" / "x" / "11111111-2222-3333-4444-555555555555" / "store.db")
    store.upsert_chats(
        [
            _chat(
                "r",
                "[weggelaten]",
                "cursor",
                origin,
                [
                    f"<user_info>\nWorkspace Path: {home}/AI-projecten/VIT stack v2\n</user_info>",
                    "<timestamp>nu</timestamp>\n<user_query>\nMaak de offertepagina sneller\n</user_query>",
                ],
            ),
            _chat("sub", "Subtaak", "claude", str(home / ".claude/projects/demo/x/subagents/agent-1.jsonl"), ["Subtaak"]),
            _chat("p", "Dit is een automatische proefbeurt.", "claude", str(home / ".claude/projects/demo/p.jsonl"), ["Dit is een automatische proefbeurt."]),
        ]
    )
    chats = client.get("/api/chats").json()["chats"]
    assert [item["title"] for item in chats] == ["Maak de offertepagina sneller"]
    assert client.get("/api/chats/r").json()["title"] == "Maak de offertepagina sneller"
    client.patch("/api/chats/r", json={"title": "Eigen titel"})
    assert client.get("/api/chats/r").json()["title"] == "Eigen titel"


def test_import_keeps_long_project_names_but_drops_secrets(tmp_path, monkeypatch):
    home, _client_, slug = _setup(tmp_path, monkeypatch)
    from app import importer

    path = tmp_path / "11111111-2222-3333-4444-555555555555.jsonl"
    rows = [
        {"type": "user", "message": {"role": "user", "content": [{"type": "text", "text": "Werk aan computerreparatie-amersfoort-website-nieuw"}]}},
        {"type": "custom-title", "customTitle": "Website Amersfoort"},
    ]
    path.write_text("\n".join(json.dumps(row) for row in rows), encoding="utf-8")
    chat = importer._from_jsonl(path, "claude")
    assert chat["title"] == "Website Amersfoort"
    assert len(chat["messages"]) == 1
    assert "computerreparatie-amersfoort-website-nieuw" in chat["messages"][0]["content"]
    assert "[weggelaten]" in importer._redact("sleutel a1B2c3D4e5F6g7H8i9J0k1L2m3N4o5P6q7")


def test_customer_project_name_stays_filtered_for_the_model(tmp_path, monkeypatch):
    _home, client, _slug = _setup(tmp_path, monkeypatch)
    from app import privacy, projects

    project = client.post("/api/projects", json={"name": "bakkerij-hoek", "customer": True}).json()
    assert client.get("/api/projects").json()["projects"][0]["name"] == "bakkerij-hoek"
    cleaned, report = privacy.prepare([{"role": "system", "content": projects.prompt_block(project["id"])}])
    assert "bakkerij-hoek" not in cleaned[0]["content"].lower()
    assert "naam" in report["redacted"]
