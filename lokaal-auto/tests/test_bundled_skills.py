from app import skills


def test_bundled_skills_cover_six_categories(tmp_path, monkeypatch):
    monkeypatch.setenv("LOKAAL_AUTO_HOME", str(tmp_path))
    data = skills.public()
    bundled = [item for item in data["skills"] if item.get("repo")]
    counts = {}
    for item in bundled:
        counts[item["category"]] = counts.get(item["category"], 0) + 1
    assert counts == {
        "coding": 10,
        "webdesign": 10,
        "security": 10,
        "seo": 10,
        "geo": 10,
        "marketing": 10,
    }
    chosen = skills.route_for(" Doe een technische SEO audit van de website ", limit=3)
    assert chosen
    assert any(item.get("category") == "seo" for item in chosen)
    design = skills.route_for("Maak een landingspagina met beter webdesign", limit=3)
    assert any(item.get("category") == "webdesign" for item in design)
