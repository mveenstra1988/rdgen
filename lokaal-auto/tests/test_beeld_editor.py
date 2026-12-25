import os
from pathlib import Path

from fastapi.testclient import TestClient
from PIL import Image


def _client(tmp_path, monkeypatch, workspace: Path, use_cli: dict | None = None) -> TestClient:
    monkeypatch.setenv("LOKAAL_AUTO_HOME", str(tmp_path / "config"))
    from app import providers, settings
    from app.main import app

    settings.update_settings(
        {
            "workspace": str(workspace),
            "use_cli": use_cli
            or {"claude": False, "codex": False, "cursor": False, "gemini": False, "grok": False},
        }
    )
    providers.clear_catalog_cache()
    return TestClient(app)


def test_local_image_and_workspace_editor(tmp_path, monkeypatch):
    workspace = tmp_path / "werk"
    workspace.mkdir()
    (workspace / "lees.txt").write_text("oud", encoding="utf-8")
    client = _client(tmp_path, monkeypatch, workspace)
    image = client.post("/api/image", json={"prompt": "Een groene werkplek"})
    assert image.status_code == 200
    body = image.json()
    assert body["source"] == "lokaal"
    saved = client.get("/api/images/" + body["name"])
    assert saved.status_code == 200
    assert saved.content[:8] == b"\x89PNG\r\n\x1a\n"
    opened = client.get("/api/file", params={"path": "lees.txt"})
    assert opened.json()["content"] == "oud"
    written = client.post("/api/file", json={"path": "lees.txt", "content": "nieuw"})
    assert written.status_code == 200
    assert (workspace / "lees.txt").read_text(encoding="utf-8") == "nieuw"
    created = client.post("/api/file", json={"path": "extra.txt", "content": "hallo"})
    assert created.status_code == 200
    outside = client.get("/api/file", params={"path": "../geheim.txt"})
    assert outside.status_code == 400


def test_subscription_image_uses_agy_when_present(tmp_path, monkeypatch):
    workspace = tmp_path / "werk"
    workspace.mkdir()
    bindir = tmp_path / "bin"
    bindir.mkdir()
    stub = bindir / "agy"
    stub.write_text(
        "#!/usr/bin/env python3\n"
        "import struct, zlib\n"
        "def chunk(tag, data):\n"
        "    return struct.pack('>I', len(data)) + tag + data + struct.pack('>I', zlib.crc32(tag + data) & 0xffffffff)\n"
        "raw = b''.join(b'\\x00' + bytes([20, 180, 120]) * 32 for _ in range(32))\n"
        "png = b'\\x89PNG\\r\\n\\x1a\\n' + chunk(b'IHDR', struct.pack('>IIBBBBB', 32, 32, 8, 2, 0, 0, 0)) + chunk(b'IDAT', zlib.compress(raw)) + chunk(b'IEND', b'')\n"
        "open('uit.png', 'wb').write(png)\n"
        "print('{\"status\":\"SUCCESS\",\"response\":\"uit.png\",\"conversation_id\":\"\"}')\n",
        encoding="utf-8",
    )
    stub.chmod(0o755)
    monkeypatch.setenv("PATH", str(bindir) + os.pathsep + os.environ.get("PATH", ""))
    client = _client(
        tmp_path,
        monkeypatch,
        workspace,
        {"claude": False, "codex": False, "cursor": False, "gemini": True, "grok": False},
    )
    image = client.post("/api/image", json={"prompt": "Een groene tegel"})
    assert image.status_code == 200
    body = image.json()
    assert body["source"] == "gemini"
    saved = client.get("/api/images/" + body["name"])
    assert saved.status_code == 200
    picture = Image.open(__import__("io").BytesIO(saved.content))
    assert picture.size == (32, 32)
