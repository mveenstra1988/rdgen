from pathlib import Path

from fastapi.testclient import TestClient

WEB = Path(__file__).resolve().parent.parent / "web"


def _client(tmp_path, monkeypatch) -> TestClient:
    monkeypatch.setenv("LOKAAL_AUTO_HOME", str(tmp_path / "config"))
    monkeypatch.setenv("LOKAAL_AUTO_CHROME_CDP", "0")
    from app.main import app

    return TestClient(app)


def test_first_start_saves_and_uses_answers(tmp_path, monkeypatch):
    client = _client(tmp_path, monkeypatch)
    first = client.get("/api/start").json()
    assert first["done"] is False
    assert Path(first["suggested_workspace"]).is_dir()
    folder = tmp_path / "werk"
    folder.mkdir()
    assert client.post("/api/start", json={"workspace": str(tmp_path / "weg")}).status_code == 400
    assert client.post("/api/start", json={"style": "raar"}).status_code == 400
    client.post("/api/start", json={"workspace": str(folder)})
    client.post("/api/start", json={"model": "lmstudio:proef", "use_cli": {"grok": False}})
    client.post("/api/start", json={"style": "kort", "work_mode": "plan", "instructions": "Antwoord in het Nederlands."})
    client.post("/api/start", json={"preview": "phone", "view": "editor"})
    client.post("/api/start", json={"theme": "light", "done": True})

    saved = client.get("/api/start").json()
    assert saved["done"] is True
    assert saved["workspace"] == str(folder)
    assert saved["model"] == "lmstudio:proef"
    assert saved["use_cli"]["grok"] is False
    assert saved["preview"] == "phone" and saved["view"] == "editor"
    assert saved["theme"] == "light"

    from app import engine, main

    assert main._bouw_root() == str(folder)
    chat = client.post("/api/chats", json={}).json()
    assert chat["style"] == "kort" and chat["work_mode"] == "plan" and chat["model"] == "lmstudio:proef"
    system = engine._history(chat, saved["workspace"], "hallo", "plan")[0]["content"]
    assert str(folder) in system
    assert "Antwoord in het Nederlands." in system
    assert client.post("/api/chats", json={"style": "formeel"}).json()["style"] == "formeel"


def test_folder_picker_only_on_the_mac(tmp_path, monkeypatch):
    client = _client(tmp_path, monkeypatch)
    from app import main, settings, start

    monkeypatch.setattr(start, "pick_folder", lambda begin, prompt: str(tmp_path))
    assert client.post("/api/folder", json={"start": ""}).json() == {"path": str(tmp_path)}
    settings.update_settings({"pin": "2468", "lan_enabled": True})
    phone = TestClient(main.app, client=("192.0.2.50", 50000))
    assert phone.post("/api/folder", json={}, headers={"x-lokaal-pin": "2468"}).status_code == 403
    assert phone.post("/api/start/login", json={"name": "claude"}, headers={"x-lokaal-pin": "2468"}).status_code == 403
    assert client.post("/api/start/login", json={"name": "onbekend"}).status_code == 400


def test_skipping_first_start_keeps_defaults(tmp_path, monkeypatch):
    client = _client(tmp_path, monkeypatch)
    saved = client.post("/api/start", json={"done": True}).json()
    assert saved["done"] is True
    assert saved["style"] == "" and saved["theme"] == "auto"
    page = client.get("/").text
    for name in ("tour-fields", "tour-skip", "tour-next", "workspace-browse"):
        assert name in page
    script = (WEB / "static" / "app.js").read_text(encoding="utf-8")
    assert "/Users/jij/project" not in script and "/Users/jij/project" not in page
    assert "Bladeren" in script


def test_theme_defaults_to_auto_and_is_shared(tmp_path, monkeypatch):
    client = _client(tmp_path, monkeypatch)
    assert client.get("/api/theme").json() == {"theme": "auto"}
    assert client.post("/api/theme", json={"theme": "paars"}).status_code == 400
    for theme in ("light", "dark", "auto"):
        assert client.post("/api/theme", json={"theme": theme}).json() == {"theme": theme}
        assert client.get("/api/settings").json()["theme"] == theme
    assert "theme.js" in client.get("/").text
    for kind in ("chat", "project", "ontwerp"):
        assert "theme.js" in client.get("/venster?soort=" + kind).text
    script = (WEB / "static" / "theme.js").read_text(encoding="utf-8")
    assert "prefers-color-scheme" in script


def _stub(folder, name, body):
    path = folder / name
    path.write_text("#!/bin/sh\n" + body, encoding="utf-8")
    path.chmod(0o755)
    return path


def test_login_status_follows_the_real_cli_login(tmp_path, monkeypatch):
    client = _client(tmp_path, monkeypatch)
    from app import paths, providers

    bins = tmp_path / "bin"
    bins.mkdir()
    flag = tmp_path / "grok-login"
    grok = _stub(bins, "grok-macos", f'[ "$1" = models ] || exit 2\n[ -f "{flag}" ] && echo "You are logged in" || echo "You are not authenticated."\n')
    (bins / "grok").symlink_to(grok)
    (bins / "agent").symlink_to(grok)
    _stub(bins, "cursor-agent", '[ "$AGENT_CLI_CREDENTIAL_STORE" = memory ] && echo "Not logged in" || echo "Logged in as test"\n')
    monkeypatch.setenv("PATH", str(bins))
    monkeypatch.setattr(paths, "tool_dirs", lambda: [])
    monkeypatch.setenv("AGENT_CLI_CREDENTIAL_STORE", "memory")
    paths.drop_inherited_agent_env()
    providers.clear_catalog_cache()

    first = client.post("/api/start/logins", json={}).json()
    assert first["cli"]["cursor"]["available"] is True
    assert first["cli"]["cursor"]["binary"].endswith("cursor-agent")
    assert first["cli"]["grok"]["available"] is False
    assert first["cli"]["gemini"]["binary"] == ""
    assert "bestanden" in first["connections"]

    flag.write_text("1", encoding="utf-8")
    second = client.post("/api/start/logins", json={}).json()
    assert second["cli"]["grok"]["available"] is True
    assert any(item["provider"] == "grok_cli" for item in second["models"])

    (bins / "cursor-agent").unlink()
    assert providers._cli_bin(providers.CURSOR_BINS) is None
    providers.clear_catalog_cache()


def test_chat_answers_with_only_local_models(tmp_path, monkeypatch):
    from tests.mock_provider import start_mock

    client = _client(tmp_path, monkeypatch)
    from app import paths, providers, settings

    monkeypatch.setattr(paths, "tool_dirs", lambda: [])
    server = start_mock(0, "Lokaal", "proef")
    url = f"http://127.0.0.1:{server.server_address[1]}/v1"
    try:
        settings.update_settings({"lmstudio_url": url})
        empty = tmp_path / "leeg"
        empty.mkdir()
        monkeypatch.setenv("PATH", str(empty))
        providers.clear_catalog_cache()
        status = client.post("/api/start/logins", json={}).json()
        assert status["models"] and all(item["local"] for item in status["models"])
        assert not any(item["binary"] for item in status["cli"].values())
        client.post("/api/start", json={"model": "claude_cli:local:sonnet"})
        chat = client.post("/api/chats", json={}).json()
        res = client.post(f"/api/chats/{chat['id']}/messages", json={"text": "Hallo", "model": "claude_cli:local:sonnet"})
        assert res.status_code == 200
        saved = client.get(f"/api/chats/{chat['id']}").json()
        answer = [msg for msg in saved["messages"] if msg["role"] == "assistant"][-1]
        assert answer["route"]["provider"] == "lmstudio"
    finally:
        server.shutdown()
        providers.clear_catalog_cache()


def test_finished_login_brings_the_app_window_back(tmp_path, monkeypatch):
    _client(tmp_path, monkeypatch)
    from app import providers, start

    states = iter([
        {"available": False, "detail": "niet ingelogd"},
        {"available": True, "detail": "status onbekend"},
        {"available": True, "detail": "ingelogd"},
    ])
    seen = []
    monkeypatch.setattr(providers, "cli_status", lambda force=False, only="": seen.append(only) or {only: next(states)})
    shown = []
    monkeypatch.setattr(start, "show_app_window", lambda: shown.append(True) or True)
    assert start._wait_for_login("grok", timeout=5, every=0) is True
    assert seen == ["grok"] * 3 and shown == [True]

    monkeypatch.setenv("LOKAAL_AUTO_WINDOW", "/tmp/vit chrome")
    rows = (
        "11 /x/Helper --type=renderer --user-data-dir=/tmp/vit chrome\n"
        "12 /x/Chrome --app=http://127.0.0.1:1/?v=a --user-data-dir=/tmp/vit chrome --no-first-run\n"
        "13 /x/Chrome\n"
    )
    monkeypatch.setattr(start.subprocess, "run", lambda *a, **k: type("R", (), {"stdout": rows})())
    assert start.app_window_pid() == 12
