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


def test_disabled_mcp_stays_hidden(tmp_path, monkeypatch):
    from app import koppelingen

    home = tmp_path / "home"
    home.mkdir()
    monkeypatch.setattr(Path, "home", lambda: home)
    (home / ".cursor").mkdir()
    (home / ".cursor" / "mcp.json").write_text(
        '{"mcpServers":{"aan":{"command":"python3"},"uit":{"command":"python3","enabled":false}}}',
        encoding="utf-8",
    )
    names = [item["name"] for item in koppelingen.mcp_servers()]
    assert "aan" in names
    assert "uit" not in names


def test_sitebeheer_is_not_directadmin(tmp_path, monkeypatch):
    from app import vit_systemen

    rows = {item["id"]: item for item in vit_systemen.catalog()}
    assert "sitebeheer" in rows
    assert "beheer-app" in rows["sitebeheer"]["detail"].lower()
    assert "geen DirectAdmin-gebruiker" in rows["sitebeheer"]["detail"]
    dumped = str(vit_systemen._da_accounts())
    assert "sitebeheer" not in dumped


def test_write_needs_yes_and_password_stays_blocked(tmp_path, monkeypatch):
    client = _client(tmp_path, monkeypatch)
    blocked = client.post(
        "/api/systemen/werk",
        json={"systeem": "proxmox", "actie": "start", "query": "pve-mini01 101"},
    )
    assert blocked.status_code == 400
    assert "ja" in blocked.json()["detail"].lower()
    password = client.post(
        "/api/systemen/werk",
        json={"systeem": "mailcow", "actie": "mailbox-wachtwoord", "query": "iemand", "ja": True},
    )
    assert password.status_code == 400


def test_chrome_send_stays_blocked(tmp_path, monkeypatch):
    client = _client(tmp_path, monkeypatch)
    blocked = client.post(
        "/api/chrome",
        json={"actie": "open", "url": "https://servicehub.vitwerkplek.nl/send"},
    )
    assert blocked.status_code == 400
    from app import chrome_control

    assert chrome_control.pages()["ok"] is False


def test_rules_keep_password_block():
    from app.mac_rules import prompt_block

    text = prompt_block()
    assert "Klantwachtwoorden" in text
    assert "—" not in text


def test_memory_redacts_secrets(tmp_path, monkeypatch):
    from app import extra_memory

    folder = tmp_path / "geheugen"
    folder.mkdir()
    (folder / "heet.md").write_text("token=geheimwaarde-die-niet-mag\ngewone regel\n", encoding="utf-8")
    monkeypatch.setattr(extra_memory, "PERSONAL", folder)
    text = extra_memory.personal_memory("geheugen")
    assert "geheimwaarde-die-niet-mag" not in text
    assert "gewone regel" in text


def test_vitvm_falls_back_to_existing_app(tmp_path, monkeypatch):
    from app import koppelingen

    real = Path("/Applications/VIT VM.app/Contents/MacOS/vitvm-mcp")
    mapped = koppelingen._existing_command("/Users/mveenstra/Applications/VIT VM.app/Contents/MacOS/vitvm-mcp")
    if real.is_file():
        assert mapped == str(real)
    else:
        assert mapped.endswith("vitvm-mcp")


def test_codex_toml_keeps_node_repl_env(tmp_path, monkeypatch):
    from app import koppelingen

    home = tmp_path / "home"
    home.mkdir()
    monkeypatch.setattr(Path, "home", lambda: home)
    (home / ".codex").mkdir()
    (home / ".codex" / "config.toml").write_text(
        '[mcp_servers.node_repl]\ncommand = "node_repl"\nstartup_timeout_sec = 120\n\n'
        '[mcp_servers.node_repl.env]\nSKY_CUA_SERVICE_PATH = "/tmp/cua.app"\n',
        encoding="utf-8",
    )
    raw = koppelingen._raw_servers()
    spec = raw.get("node_repl") or {}
    env = spec.get("env") if isinstance(spec.get("env"), dict) else {}
    assert env.get("SKY_CUA_SERVICE_PATH") == "/tmp/cua.app"
    assert float(spec.get("timeout") or 0) >= 40


def test_office_command_finds_asar_script():
    from app import koppelingen

    command, args = koppelingen._office_command()
    asar = Path("/Applications/AI tools/Claude.app/Contents/Resources/app.asar")
    if asar.is_file():
        assert command
        assert args and args[0].endswith("office365-mcp-stdio.mjs")
        assert Path(args[0]).is_file()


def test_git_push_needs_confirm(tmp_path, monkeypatch):
    workspace = tmp_path / "site"
    workspace.mkdir()
    client = _client(tmp_path, monkeypatch)
    from app import settings

    settings.update_settings({"workspace": str(workspace)})
    blocked = client.post("/api/bouw/git", json={"kind": "push"})
    assert blocked.status_code == 400
