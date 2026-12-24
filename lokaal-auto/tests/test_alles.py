from pathlib import Path

from fastapi.testclient import TestClient


def _pdf_bytes(text: str) -> bytes:
    # Minimal PDF with one text string.
    stream = f"BT /F1 12 Tf 20 100 Td ({text}) Tj ET".encode()
    objects = [
        b"1 0 obj<< /Type /Catalog /Pages 2 0 R >>endobj\n",
        b"2 0 obj<< /Type /Pages /Kids [3 0 R] /Count 1 >>endobj\n",
        b"3 0 obj<< /Type /Page /Parent 2 0 R /MediaBox [0 0 200 200] /Contents 4 0 R /Resources << /Font << /F1 5 0 R >> >> >>endobj\n",
        b"4 0 obj<< /Length " + str(len(stream)).encode() + b" >>stream\n" + stream + b"\nendstream\nendobj\n",
        b"5 0 obj<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>endobj\n",
    ]
    body = b"%PDF-1.1\n"
    offsets = [0]
    for obj in objects:
        offsets.append(len(body))
        body += obj
    xref = len(body)
    body += f"xref\n0 {len(objects)+1}\n0000000000 65535 f \n".encode()
    for offset in offsets[1:]:
        body += f"{offset:010d} 00000 n \n".encode()
    body += f"trailer<< /Size {len(objects)+1} /Root 1 0 R >>\nstartxref\n{xref}\n%%EOF\n".encode()
    return body


def test_pdf_upload_extracts_text(tmp_path, monkeypatch):
    monkeypatch.setenv("LOKAAL_AUTO_HOME", str(tmp_path))
    from app.main import app

    client = TestClient(app)
    res = client.post("/api/uploads", files={"file": ("nota.pdf", _pdf_bytes("Projectcode BETA"), "application/pdf")})
    assert res.status_code == 200
    assert "Projectcode BETA" in res.json()["text"]


def test_plan_mode_keeps_claude_in_plan(tmp_path, monkeypatch):
    bindir = tmp_path / "bin"
    bindir.mkdir()
    log = tmp_path / "argv.txt"
    stub = bindir / "claude"
    stub.write_text(
        "#!/bin/sh\n"
        f"printf '%s\\n' \"$@\" > {log}\n"
        "printf 'Plan klaar\\n'\n",
        encoding="utf-8",
    )
    stub.chmod(0o755)
    workspace = tmp_path / "werk"
    workspace.mkdir()
    monkeypatch.setenv("PATH", f"{bindir}:/usr/bin:/bin")
    monkeypatch.setenv("LOKAAL_AUTO_HOME", str(tmp_path / "config"))
    from app import providers, settings
    from app.main import app

    settings.update_settings({"workspace": str(workspace), "instructions": "Antwoord kort."})
    data = settings.load()
    data["use_cli"] = {"claude": True, "codex": False, "cursor": False, "gemini": False}
    settings.save(data)
    providers.clear_catalog_cache()
    client = TestClient(app)
    chat = client.post("/api/chats").json()
    model = next(item for item in client.get("/api/status").json()["models"] if item["provider"] == "claude_cli")
    res = client.post(
        f"/api/chats/{chat['id']}/messages",
        json={"text": "Maak een plan.", "model": model["id"], "work_mode": "plan"},
    )
    assert res.status_code == 200
    argv = Path(log).read_text(encoding="utf-8")
    assert "plan" in argv
    assert "acceptEdits" not in argv
    saved = client.get(f"/api/chats/{chat['id']}").json()
    assert any(step == "Modus: plan." for step in saved["messages"][-1]["steps"])
