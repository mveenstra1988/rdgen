from pathlib import Path

from fastapi.testclient import TestClient

from app import engine, store, tools


def _client(tmp_path, monkeypatch, workspace: Path | None = None) -> TestClient:
    monkeypatch.setenv("LOKAAL_AUTO_HOME", str(tmp_path / "config"))
    from app import providers, settings
    from app.main import app

    data = settings.load()
    data["use_cli"] = {"claude": False, "codex": False, "cursor": False, "gemini": False, "grok": False}
    if workspace:
        data["workspace"] = str(workspace)
    settings.save(data)
    providers.clear_catalog_cache()
    return TestClient(app)


def test_long_chat_keeps_rules_and_compacts(tmp_path, monkeypatch):
    client = _client(tmp_path, monkeypatch)
    chat = client.post("/api/chats", json={}).json()
    client.patch(f"/api/chats/{chat['id']}", json={"rules": "Noem altijd de werkmap."})
    saved = store.get_chat(chat["id"])
    for index in range(8):
        saved["messages"].append({"id": str(index), "role": "user", "content": f"Vraag {index} " + ("x" * 80)})
        saved["messages"].append({"id": "a" + str(index), "role": "assistant", "content": f"Antwoord {index}"})
    store.save_chat(saved)
    context = client.get(f"/api/chats/{chat['id']}/context").json()
    assert context["rules"] == "Noem altijd de werkmap."
    assert "Afspraken van dit gesprek" in context["carried"]
    history = engine._history(store.get_chat(chat["id"]), "", "hallo")
    assert "Noem altijd de werkmap." in history[0]["content"]
    assert "Commit en push" in history[0]["content"]


def test_scope_blocks_commit_and_unnamed_file(tmp_path, monkeypatch):
    workspace = tmp_path / "werk"
    workspace.mkdir()
    (workspace / "oud.txt").write_text("blijft", encoding="utf-8")
    client = _client(tmp_path, monkeypatch, workspace)
    blocked = engine._scope_block("run", {"command": "git commit -m x"}, "pas de tekst aan", workspace, True)
    assert "Commit" in blocked
    unnamed = engine._scope_block("write_file", {"path": "oud.txt", "content": "weg"}, "leg uit wat dit is", workspace, True)
    assert "oud.txt" in unnamed
    allowed = engine._scope_block("write_file", {"path": "oud.txt", "content": "nieuw"}, "pas oud.txt aan", workspace, True)
    assert allowed == ""
    assert tools.run_tool(workspace, "read_file", {"path": "oud.txt"}) == "blijft"
    assert client.get("/api/health").status_code == 200


def test_agent_change_is_reported_live(tmp_path, monkeypatch):
    from tests.mock_provider import start_mock

    workspace = tmp_path / "werk"
    workspace.mkdir()
    (workspace / "index.html").write_text("<h1>Oud</h1>\n", encoding="utf-8")
    start_mock(19941, "Lokaal", "qwen-local")
    client = _client(tmp_path, monkeypatch, workspace)
    from app import settings

    settings.update_settings({"lmstudio_url": "http://127.0.0.1:19941/v1"})
    chat = client.post("/api/chats", json={}).json()
    res = client.post(
        f"/api/chats/{chat['id']}/messages",
        json={"text": "Schrijf index.html met de tekst Nieuw", "model": "auto", "allow_changes": True, "scope_files": True},
    )
    assert res.status_code == 200
    assert '"type": "need_yes"' in res.text
    assert "Nieuw" not in (workspace / "index.html").read_text(encoding="utf-8")
    pending = store.get_chat(chat["id"]).get("pending_tools") or []
    assert pending
    ja = client.post(f"/api/chats/{chat['id']}/tool-ja", json={"id": pending[0]["id"], "ja": True})
    assert ja.status_code == 200
    assert "Nieuw" in (workspace / "index.html").read_text(encoding="utf-8")


def test_diagram_stays_in_the_app(tmp_path, monkeypatch):
    client = _client(tmp_path, monkeypatch)
    made = client.post("/api/diagram", json={"prompt": "vraag, antwoord, klaar"})
    assert made.status_code == 200
    image = client.get(made.json()["url"])
    assert image.status_code == 200
    assert image.content[:8] == b"\x89PNG\r\n\x1a\n"


def _mock_chat(tmp_path, monkeypatch, port: int, workspace: Path | None = None):
    from app import providers, settings
    from tests.mock_provider import start_mock

    client = _client(tmp_path, monkeypatch, workspace)
    start_mock(port, "Lokaal", "qwen-local")
    data = settings.load()
    data["use_cli"] = {"claude": False, "codex": False, "cursor": False, "gemini": False, "grok": False}
    data["lmstudio_url"] = f"http://127.0.0.1:{port}/v1"
    data["quality_review"] = False
    settings.save(data)
    providers.clear_catalog_cache()
    return client


def test_compact_keeps_early_decision(tmp_path, monkeypatch):
    client = _mock_chat(tmp_path, monkeypatch, 19951)
    chat = client.post("/api/chats", json={}).json()
    saved = store.get_chat(chat["id"])
    saved["messages"].append({"id": "u0", "role": "user", "content": "Besloten: de knop heet NOORDSTER en staat in index.html"})
    saved["messages"].append({"id": "a0", "role": "assistant", "content": "De knop heet NOORDSTER."})
    for index in range(8):
        saved["messages"].append({"id": f"u{index+1}", "role": "user", "content": f"Vraag {index} " + ("x" * 40)})
        saved["messages"].append({"id": f"a{index+1}", "role": "assistant", "content": f"Antwoord {index}"})
    store.save_chat(saved)
    res = client.post(f"/api/chats/{chat['id']}/messages", json={"text": "Wat was de knopnaam?", "model": "auto"})
    assert res.status_code == 200
    again = store.get_chat(chat["id"])
    assert "NOORDSTER" in (again.get("brief") or "")
    history = engine._history(again, "", "Wat was de knopnaam?")
    assert "NOORDSTER" in history[0]["content"]
    assert len(again["messages"]) <= 10


def test_chat_sentence_becomes_a_rule(tmp_path, monkeypatch):
    client = _mock_chat(tmp_path, monkeypatch, 19952)
    chat = client.post("/api/chats", json={}).json()
    res = client.post(
        f"/api/chats/{chat['id']}/messages",
        json={"text": "Voortaan noem de klant opdrachtgever.", "model": "auto"},
    )
    assert res.status_code == 200
    saved = store.get_chat(chat["id"])
    assert "opdrachtgever" in (saved.get("rules") or "")
    history = engine._history(saved, "", "hallo")
    assert "opdrachtgever" in history[0]["content"]


def test_project_pack_is_sent_and_used(tmp_path, monkeypatch):
    client = _mock_chat(tmp_path, monkeypatch, 19953)
    project = client.post(
        "/api/projects",
        json={
            "name": "Haven",
            "instructions": "Noem het project altijd Havenlicht.",
            "brand_color": "#0F6E56",
            "brand_name": "Haven",
        },
    ).json()
    chat = client.post("/api/chats", json={"project_id": project["id"]}).json()
    res = client.post(
        f"/api/chats/{chat['id']}/messages",
        json={"text": "Welke kleur en welke projectnaam horen bij dit project?", "model": "auto"},
    )
    assert res.status_code == 200
    context = client.get(f"/api/chats/{chat['id']}/context").json()
    assert "Havenlicht" in context["carried_text"]
    assert "#0F6E56" in context["carried_text"]
    saved = store.get_chat(chat["id"])
    answer = saved["messages"][-1]["content"]
    assert "#0F6E56" in answer
    assert "Haven" in answer


def test_limit_keeps_the_question(tmp_path, monkeypatch):
    client = _mock_chat(tmp_path, monkeypatch, 19954)
    chat = client.post("/api/chats", json={}).json()
    res = client.post(f"/api/chats/{chat['id']}/messages", json={"text": "HALF-ANTWOORD graag", "model": "auto"})
    assert res.status_code == 200
    saved = store.get_chat(chat["id"])
    assert saved.get("resume") == "HALF-ANTWOORD graag"
    assert "Eerste helft" in (saved.get("resume_partial") or "")
    context = client.get(f"/api/chats/{chat['id']}/context").json()
    assert context["resume"] == "HALF-ANTWOORD graag"


def test_build_words_do_not_overwrite_unnamed_file(tmp_path, monkeypatch):
    workspace = tmp_path / "werk"
    workspace.mkdir()
    (workspace / "oud.txt").write_text("blijft staan\n", encoding="utf-8")
    client = _client(tmp_path, monkeypatch, workspace)
    blocked = engine._scope_block(
        "write_file",
        {"path": "oud.txt", "content": "weg"},
        "bouw de website en maak de app",
        workspace,
        True,
    )
    assert "oud.txt" in blocked
    extra = engine._scope_block(
        "write_file",
        {"path": "oud.txt", "content": "blijft staan\n" + ("extra regel\n" * 80)},
        "pas oud.txt aan",
        workspace,
        True,
    )
    assert "extra tekst" in extra
    command = engine._scope_block("run", {"command": "printf x > oud.txt"}, "leg uit wat dit is", workspace, True)
    assert "niet in de vraag" in command
    assert client.get("/api/health").status_code == 200


def test_shell_change_is_shown_live(tmp_path, monkeypatch):
    workspace = tmp_path / "werk"
    workspace.mkdir()
    (workspace / "stijl.css").write_text("body{color:black}\n", encoding="utf-8")
    client = _mock_chat(tmp_path, monkeypatch, 19955, workspace)
    chat = client.post("/api/chats", json={}).json()
    res = client.post(
        f"/api/chats/{chat['id']}/messages",
        json={"text": "Wijzig stijl.css via een commando", "model": "auto", "allow_changes": True, "scope_files": True},
    )
    assert res.status_code == 200
    assert '"type": "need_yes"' in res.text
    assert "red" not in (workspace / "stijl.css").read_text(encoding="utf-8")
    pending = store.get_chat(chat["id"]).get("pending_tools") or []
    assert pending
    ja = client.post(f"/api/chats/{chat['id']}/tool-ja", json={"id": pending[0]["id"], "ja": True})
    assert ja.status_code == 200
    assert "red" in (workspace / "stijl.css").read_text(encoding="utf-8")


def test_short_question_does_not_carry_unrelated_chats(tmp_path, monkeypatch):
    client = _mock_chat(tmp_path, monkeypatch, 19957)
    first = client.post("/api/chats", json={}).json()
    client.post(f"/api/chats/{first['id']}/messages", json={"text": "De printer staat op zolder.", "model": "auto"})
    second = client.post("/api/chats", json={}).json()
    client.post(f"/api/chats/{second['id']}/messages", json={"text": "Hoe laat is het ongeveer?", "model": "auto"})
    unrelated = store.get_chat(second["id"]).get("last_pack") or ""
    assert "printer staat op zolder" not in unrelated
    assert len(unrelated) < 2500
    third = client.post("/api/chats", json={}).json()
    client.post(f"/api/chats/{third['id']}/messages", json={"text": "Waar staat de printer?", "model": "auto"})
    related = store.get_chat(third["id"]).get("last_pack") or ""
    assert "printer staat op zolder" in related


def test_diagram_request_makes_the_image(tmp_path, monkeypatch):
    client = _mock_chat(tmp_path, monkeypatch, 19956)
    chat = client.post("/api/chats", json={}).json()
    res = client.post(
        f"/api/chats/{chat['id']}/messages",
        json={"text": "Maak een diagram van vraag, antwoord, klaar", "model": "auto"},
    )
    assert res.status_code == 200
    assert '"type": "image"' in res.text
    saved = store.get_chat(chat["id"])
    assert "/api/images/" in saved["messages"][-1]["content"]
