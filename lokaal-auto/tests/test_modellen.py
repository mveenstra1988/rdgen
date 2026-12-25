import json
import os
from pathlib import Path

from fastapi.testclient import TestClient


def _stub(tmp_path: Path) -> Path:
    bindir = tmp_path / "bin"
    bindir.mkdir()
    state = tmp_path / "lms-state.json"
    state.write_text(json.dumps({"downloaded": [], "loaded": []}), encoding="utf-8")
    stub = bindir / "lms"
    stub.write_text(
        "#!/usr/bin/env python3\n"
        "import json, sys\n"
        f"path = {str(state)!r}\n"
        "data = json.load(open(path))\n"
        "args = sys.argv[1:]\n"
        "if args[:1] == ['ls']:\n"
        "    print(json.dumps([{'modelKey': key} for key in data['downloaded']]))\n"
        "elif args[:1] == ['ps']:\n"
        "    print(json.dumps([{'modelKey': key, 'identifier': key} for key in data['loaded']]))\n"
        "elif args[:1] == ['get']:\n"
        "    data['downloaded'].append(args[1])\n"
        "    json.dump(data, open(path, 'w'))\n"
        "    print('gedownload')\n"
        "elif args[:1] == ['load'] and '--estimate-only' in args:\n"
        "    print('Geschat geheugen: 4 GB')\n"
        "elif args[:1] == ['load']:\n"
        "    data['loaded'].append(args[1])\n"
        "    json.dump(data, open(path, 'w'))\n"
        "    print('geladen')\n"
        "elif args[:1] == ['unload']:\n"
        "    data['loaded'] = [key for key in data['loaded'] if key != args[1]]\n"
        "    json.dump(data, open(path, 'w'))\n"
        "    print('uit')\n"
        "elif args[:2] == ['server', 'start']:\n"
        "    print('server')\n"
        "elif args[:2] == ['server', 'stop']:\n"
        "    print('gestopt')\n"
        "elif args[:2] == ['runtime', 'ls']:\n"
        "    print('llama.cpp')\n"
        "elif args[:1] == ['import']:\n"
        "    data['downloaded'].append(args[1])\n"
        "    json.dump(data, open(path, 'w'))\n"
        "    print('geimporteerd')\n"
        "else:\n"
        "    print('ok')\n",
        encoding="utf-8",
    )
    stub.chmod(0o755)
    return stub


def test_model_list_download_load_and_unload(tmp_path, monkeypatch):
    stub = _stub(tmp_path)
    monkeypatch.setenv("LOKAAL_AUTO_HOME", str(tmp_path / "config"))
    monkeypatch.setenv("LOKAAL_AUTO_LMS", str(stub))
    monkeypatch.setenv("LOKAAL_AUTO_RAM_GB", "32")
    from app.main import app

    client = TestClient(app)
    listed = client.get("/api/local")
    assert listed.status_code == 200
    library = listed.json()["library"]
    ids = [item["id"] for item in library]
    assert "qwen/qwen3.6-35b-a3b" in ids
    assert "google/gemma-4-e2b" in ids
    chosen = "google/gemma-4-12b"
    started = client.post("/api/local/download", json={"model": chosen})
    assert started.status_code == 200
    job_id = started.json()["id"]
    state = {"state": "bezig"}
    for _ in range(40):
        state = client.get("/api/local/jobs/" + job_id).json()
        if state["state"] != "bezig":
            break
        __import__("time").sleep(0.1)
    assert state["state"] == "klaar", state
    after = client.get("/api/local").json()
    row = next(item for item in after["library"] if item["id"] == chosen)
    assert row["downloaded"] is True
    assert row["loaded"] is True
    unloaded = client.post("/api/local/unload", json={"model": chosen})
    assert unloaded.status_code == 200
    again = client.get("/api/local").json()
    row = next(item for item in again["library"] if item["id"] == chosen)
    assert row["loaded"] is False
    loaded = client.post("/api/local/load", json={"model": chosen})
    assert loaded.status_code == 200
    bad = client.post("/api/local/download", json={"model": "../geheim"})
    assert bad.status_code == 400
    estimate = client.post("/api/local/load", json={"model": chosen, "estimate_only": True, "gpu": "auto", "context_length": 4096})
    assert estimate.status_code == 200
    assert "Geschat" in estimate.json()["detail"]
    model_file = tmp_path / "eigen.gguf"
    model_file.write_bytes(b"gguf")
    imported = client.post("/api/local/import", json={"path": str(model_file)})
    assert imported.status_code == 200
    runtime = client.get("/api/local/runtime")
    assert "llama.cpp" in runtime.json()["detail"]
    stopped = client.post("/api/local/server", json={"role": "stop"})
    assert stopped.status_code == 200
    found = tmp_path / "hf.json"
    found.write_text(json.dumps([{"id": "qwen/qwen-test-4b", "downloads": 12, "tags": ["gguf"]}]), encoding="utf-8")
    monkeypatch.setenv("LOKAAL_AUTO_HF_SEARCH", str(found))
    search = client.get("/api/local/search", params={"q": "qwen", "format": "gguf"})
    assert search.status_code == 200
    assert search.json()["models"][0]["id"] == "qwen/qwen-test-4b"
