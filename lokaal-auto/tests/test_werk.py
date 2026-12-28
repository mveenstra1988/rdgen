from pathlib import Path

from fastapi.testclient import TestClient

from app import projects, werk


def _client(tmp_path, monkeypatch, workspace: Path | None = None) -> TestClient:
    monkeypatch.setenv("LOKAAL_AUTO_HOME", str(tmp_path / "config"))
    from app import settings
    from app.main import app

    if workspace:
        settings.update_settings({"workspace": str(workspace)})
    return TestClient(app)


def test_dossier_is_kept_and_sent_with_the_project(tmp_path, monkeypatch):
    client = _client(tmp_path, monkeypatch)
    project = client.post("/api/projects", json={"name": "Haven", "instructions": "Schrijf kort."}).json()
    saved = client.post(
        "/api/projects",
        json={
            "id": project["id"],
            "name": "Haven",
            "instructions": "Schrijf kort.",
            "dossier": {
                "goal": "Nieuwe homepage",
                "decisions": ["De knop heet Start"],
                "open": ["Contactpagina"],
                "promised": ["Vrijdag online"],
            },
        },
    ).json()
    assert saved["dossier"]["goal"] == "Nieuwe homepage"
    text = projects.prompt_block(project["id"], "Wat is de stand van dit project?")
    assert "De knop heet Start" in text
    assert "Vrijdag online" in text
    werk.remember_turn(project["id"], "Besloten: de kleur blijft groen.", "De kleur blijft groen.", customer=False)
    again = projects.get_project(project["id"])
    assert any("kleur blijft groen" in item for item in again["dossier"]["decisions"])


def test_customer_split_and_disagreement():
    split = werk.split_customer("Beste klant, de printer doet het weer.\nIntern: diagnose staat in het ticket.")
    assert "Beste klant" in split["customer"]
    assert "diagnose" in split["internal"]
    diff = werk.disagreements("De site is klaar. De kleur is groen.", "De site is klaar. De kleur is blauw.")
    assert diff["alleen_eerste"]
    assert diff["alleen_tweede"]


def test_day_start_lists_open_work(tmp_path, monkeypatch):
    client = _client(tmp_path, monkeypatch)
    project = client.post("/api/projects", json={"name": "Open klus"}).json()
    client.post(
        "/api/projects",
        json={"id": project["id"], "name": "Open klus", "dossier": {"open": ["Nog mailen"]}},
    )
    data = client.get("/api/dagstart").json()
    assert any(item["name"] == "Open klus" for item in data["jobs"])


def test_delivery_opens_the_local_site_and_checks_brand(tmp_path, monkeypatch):
    workspace = tmp_path / "site"
    workspace.mkdir()
    (workspace / "index.html").write_text(
        "<html><head><title>Werk</title><meta name=\"viewport\" content=\"width=device-width\"><link rel=\"stylesheet\" href=\"stijl.css\"></head><body><h1>Welkom</h1></body></html>",
        encoding="utf-8",
    )
    (workspace / "stijl.css").write_text("body{color:#0f6e56;font-family:Georgia,serif}", encoding="utf-8")
    (workspace / "404.html").write_text("<h1>Weg</h1>", encoding="utf-8")
    client = _client(tmp_path, monkeypatch, workspace)
    project = client.post(
        "/api/projects",
        json={"name": "Haven", "brand_color": "#0f6e56", "brand_font": "Georgia"},
    ).json()
    report = client.post("/api/bouw/oplevering", json={"project_id": project["id"]}).json()
    names = {item["name"]: item for item in report["items"]}
    assert names["Pagina's openen"]["ok"] is True
    assert names["Huisstijlkleur"]["ok"] is True
    assert names["Huisstijlletter"]["ok"] is True
    screen = client.post("/api/screen").json()
    assert "detail" in screen
    split = client.post("/api/split", json={"text": "Hallo klant.\nIntern: nog bellen."}).json()
    assert "Hallo klant" in split["customer"]
