from pathlib import Path

from fastapi.testclient import TestClient


def _client(tmp_path, monkeypatch) -> TestClient:
    monkeypatch.setenv("LOKAAL_AUTO_HOME", str(tmp_path / "config"))
    from app import providers, settings
    from app.main import app

    providers.clear_catalog_cache()
    data = settings.load()
    data["use_cli"] = {"claude": False, "codex": False, "cursor": False, "gemini": False, "grok": False}
    settings.save(data)
    return TestClient(app)


def test_catalog_names_missing_secret_and_hides_values(tmp_path, monkeypatch):
    from app import vit_systemen

    empty = tmp_path / "geheimen"
    empty.mkdir()
    monkeypatch.setattr(vit_systemen, "GEHEIMEN", empty)
    monkeypatch.setattr(vit_systemen, "OPS_ENV", empty / "ops.env")
    rows = {item["id"]: item for item in vit_systemen.catalog()}
    assert rows["directadmin"]["ready"] is False
    assert "web1-da-vitoffice.txt" in rows["directadmin"]["missing"]
    assert rows["remote"]["ready"] is False
    assert "sleutelbos-noodbeheer-token.txt" in rows["remote"]["missing"]
    dumped = str(rows).lower()
    assert "password" not in dumped
    client = _client(tmp_path, monkeypatch)
    listed = client.get("/api/systemen").json()
    assert listed["ok"] is True
    assert any(item["id"] == "kluis" for item in listed["systems"])


def test_password_change_is_blocked(tmp_path, monkeypatch):
    client = _client(tmp_path, monkeypatch)
    blocked = client.post(
        "/api/systemen/werk",
        json={"systeem": "directadmin", "actie": "wachtwoord-reset", "query": "admin"},
    )
    assert blocked.status_code == 400
    from app import vit_systemen

    try:
        vit_systemen.work("kluis", "unlock", "geheim")
        raise AssertionError("unlock met geheim had geweigerd moeten worden")
    except RuntimeError as exc:
        assert "Wachtwoord" in str(exc) or "wachtwoord" in str(exc).lower()


def test_search_strips_kluis_secrets(tmp_path, monkeypatch):
    from app import vit_systemen

    monkeypatch.setattr(
        vit_systemen,
        "_kluis",
        lambda args: [{"id": "1", "name": "Demo", "username": "mike", "type": 1, "password": "geheim", "totp": "123"}],
    )
    data = vit_systemen.search("kluis", "demo")
    dumped = str(data)
    assert "geheim" not in dumped
    assert "123" not in dumped
    assert data["items"][0]["name"] == "Demo"
