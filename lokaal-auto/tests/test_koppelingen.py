from pathlib import Path

from fastapi.testclient import TestClient


def _client(tmp_path, monkeypatch, workspace: Path | None = None) -> TestClient:
    monkeypatch.setenv("LOKAAL_AUTO_HOME", str(tmp_path / "config"))
    from app import providers, settings
    from app.main import app

    providers.clear_catalog_cache()
    data = settings.load()
    data["use_cli"] = {"claude": False, "codex": False, "cursor": False, "gemini": False, "grok": False}
    if workspace:
        data["workspace"] = str(workspace)
    settings.save(data)
    return TestClient(app)


def test_inventory_lists_mcp_ssh_and_cli_without_secrets(tmp_path, monkeypatch):
    workspace = tmp_path / "werk"
    workspace.mkdir()
    client = _client(tmp_path, monkeypatch, workspace)
    from app import koppelingen

    monkeypatch.setattr(
        koppelingen,
        "mcp_servers",
        lambda workspace="": [{"name": "lokaal-model", "source": "cursor", "kind": "stdio", "command": "python3", "url_set": False, "has_env": False}],
    )
    monkeypatch.setattr(koppelingen, "ssh_hosts", lambda: ["pve", "servicehub.vitwerkplek.nl"])
    data = client.get("/api/koppelingen").json()
    assert data["ok"] is True
    assert data["terminal"] is True
    assert data["files"] is True
    assert data["mcp"][0]["name"] == "lokaal-model"
    assert "pve" in data["ssh_hosts"]
    dumped = str(data).lower()
    assert "password=" not in dumped
    assert "authorization" not in dumped


def test_terminal_runs_in_workspace(tmp_path, monkeypatch):
    workspace = tmp_path / "werk"
    workspace.mkdir()
    (workspace / "lees.txt").write_text("hallo", encoding="utf-8")
    client = _client(tmp_path, monkeypatch, workspace)
    data = client.post("/api/terminal", json={"command": "pwd"}).json()
    assert data["ok"] is True
    assert str(workspace) in data["text"]
    listed = client.post("/api/terminal", json={"command": "ls"}).json()
    assert "lees.txt" in listed["text"]


def test_chrome_cdp_stays_off_in_tests(tmp_path, monkeypatch):
    monkeypatch.setenv("LOKAAL_AUTO_CHROME_CDP", "0")
    from app import chrome_cdp

    assert chrome_cdp.enabled() is False
    assert chrome_cdp.session_ready() is False


def test_ssh_rejects_unknown_host_and_shell_meta(tmp_path, monkeypatch):
    client = _client(tmp_path, monkeypatch)
    from app import koppelingen

    monkeypatch.setattr(koppelingen, "ssh_hosts", lambda: ["pve"])
    bad_host = client.post("/api/ssh", json={"host": "evil.example", "command": "hostname"})
    assert bad_host.status_code == 400
    bad_cmd = client.post("/api/ssh", json={"host": "pve", "command": "sudo hostname"})
    assert bad_cmd.status_code == 400
    seen = {}

    def fake_run(argv, capture_output=True, text=True, timeout=30):
        seen["argv"] = argv

        class Result:
            returncode = 0
            stdout = "pve"
            stderr = ""

        return Result()

    monkeypatch.setattr(koppelingen.subprocess, "run", fake_run)
    piped = koppelingen.ssh_run("pve", "hostname | cut -d. -f1")
    assert piped["ok"] is True
    assert "UpdateHostKeys=no" in seen["argv"]


def test_mcp_tools_and_call_can_be_invoked(tmp_path, monkeypatch):
    client = _client(tmp_path, monkeypatch)
    from app import koppelingen

    monkeypatch.setattr(
        koppelingen,
        "mcp_tools",
        lambda name, workspace="": {"ok": True, "server": name, "tools": [{"name": "ping", "description": "test"}]},
    )
    monkeypatch.setattr(
        koppelingen,
        "mcp_call",
        lambda name, tool, arguments=None, workspace="": {"ok": True, "server": name, "tool": tool, "text": "pong"},
    )
    tools = client.post("/api/mcp/tools", json={"server": "lokaal-model"}).json()
    assert tools["tools"][0]["name"] == "ping"
    blocked = client.post("/api/mcp/call", json={"server": "lokaal-model", "tool": "ping", "arguments": {}})
    assert blocked.status_code == 400
    called = client.post("/api/mcp/call", json={"server": "lokaal-model", "tool": "ping", "arguments": {}, "ja": True}).json()
    assert called["text"] == "pong"
    read = client.post("/api/mcp/call", json={"server": "lokaal-model", "tool": "list_items", "arguments": {}}).json()
    assert read["text"] == "pong"


def test_chat_tools_include_mcp_ssh_and_terminal(tmp_path, monkeypatch):
    workspace = tmp_path / "werk"
    workspace.mkdir()
    from app import tools

    assert "mcp_list" in tools.TOOL_HELP
    assert "ssh" in tools.TOOL_HELP
    listed = tools.run_tool(workspace, "mcp_list", {})
    assert isinstance(listed, str)
    ran = tools.run_tool(workspace, "terminal", {"command": "pwd"})
    assert str(workspace) in ran
    assert "vit_lijst" in tools.TOOL_HELP


def test_mcp_stdio_times_out_instead_of_hanging(tmp_path, monkeypatch):
    import sys
    from app import koppelingen

    sleeper = tmp_path / "hang_mcp.py"
    sleeper.write_text("import time\ntime.sleep(30)\n", encoding="utf-8")
    monkeypatch.setattr(koppelingen, "MCP_TIMEOUT", 0.4)
    try:
        koppelingen._rpc_stdio({"command": sys.executable, "args": [str(sleeper)]}, "tools/list", {})
        raise AssertionError("MCP had moeten timeouten")
    except RuntimeError as exc:
        assert "tijd" in str(exc).lower() or "antwoord" in str(exc).lower()
