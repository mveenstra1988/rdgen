import urllib.request
from pathlib import Path

from fastapi.testclient import TestClient

from app import bouw, tools


def _client(tmp_path, monkeypatch, workspace: Path) -> TestClient:
    monkeypatch.setenv("LOKAAL_AUTO_HOME", str(tmp_path / "config"))
    from app import settings
    from app.main import app

    settings.update_settings({"workspace": str(workspace)})
    return TestClient(app)


def test_local_build_flow(tmp_path, monkeypatch):
    workspace = tmp_path / "site"
    workspace.mkdir()
    client = _client(tmp_path, monkeypatch, workspace)
    made = client.post("/api/bouw/template", json={"kind": "website"})
    assert made.status_code == 200
    assert (workspace / "index.html").is_file()
    preview = client.post("/api/bouw/preview", json={}).json()
    assert preview["running"] is True
    with urllib.request.urlopen(preview["url"], timeout=3) as res:
        assert res.status == 200
        assert b"Welkom" in res.read()
    shot = client.post("/api/bouw/screenshot", json={"width": 1280})
    assert shot.status_code == 200
    image = client.get(shot.json()["url"])
    assert image.status_code == 200
    assert image.content[:8] == b"\x89PNG\r\n\x1a\n"
    snap = bouw.snapshot(str(workspace))
    (workspace / "index.html").write_text("<html><title>Nieuw</title></html>", encoding="utf-8")
    changed = client.post("/api/bouw/changes", json={"name": snap}).json()
    assert any(item["path"] == "index.html" for item in changed["files"])
    client.post("/api/bouw/changes", json={"kind": "revert", "name": snap})
    assert "Welkom" in (workspace / "index.html").read_text(encoding="utf-8")
    git = client.post("/api/bouw/git", json={"kind": "commit", "text": "Eerste lokale versie"})
    assert git.status_code == 200
    assert git.json()["repo"] is True
    blocked = client.post("/api/bouw/git", json={"kind": "push"})
    assert blocked.status_code == 400
    check = client.post("/api/bouw/check").json()
    assert check["ok"] is True
    staged = client.post("/api/bouw/stage", json={"name": "site"}).json()
    assert Path(staged["path"]).joinpath("index.html").is_file()
    denied = client.post("/api/bouw/publish", json={"path": str(tmp_path / "prod"), "confirm": False})
    assert denied.status_code == 400
    published = client.post("/api/bouw/publish", json={"path": str(tmp_path / "prod"), "confirm": True})
    assert published.status_code == 200
    assert (tmp_path / "prod" / "index.html").is_file()
    bouw.stop_preview()


def test_app_secrets_and_database_stay_local(tmp_path, monkeypatch):
    workspace = tmp_path / "app"
    workspace.mkdir()
    client = _client(tmp_path, monkeypatch, workspace)
    made = client.post("/api/bouw/template", json={"kind": "app"})
    assert made.status_code == 200
    visible = tools.run_tool(workspace, "read_file", {"path": ".env"})
    assert "lokaal-niet-delen" not in visible
    assert "APP_GEHEIM=weggelaten" in visible
    state = client.get("/api/bouw").json()
    assert "APP_GEHEIM" in state["env"]
    assert "lokaal-niet-delen" not in str(state)
    data = client.post("/api/bouw/data", json={"database": "data.sqlite"}).json()
    assert data["table"] == "taken"
    assert data["rows"][0]["titel"] == "Eerste taak"
    parts = client.get("/api/bouw").json()["parts"]
    assert any(item["name"] == "kop" for item in parts)
    hits = client.get("/api/bouw/zoek", params={"q": "Eerste taak"}).json()
    assert hits["hits"]
