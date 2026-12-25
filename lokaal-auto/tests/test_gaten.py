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


def test_git_push_needs_confirm(tmp_path, monkeypatch):
    workspace = tmp_path / "site"
    workspace.mkdir()
    client = _client(tmp_path, monkeypatch)
    from app import settings

    settings.update_settings({"workspace": str(workspace)})
    blocked = client.post("/api/bouw/git", json={"kind": "push"})
    assert blocked.status_code == 400
