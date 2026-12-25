"""VIT-systemen op deze Mac: locatie, bestaande login, werk zonder geheimen te tonen."""

from __future__ import annotations

import json
import subprocess
from pathlib import Path
from typing import Any
from urllib.parse import parse_qsl, urlencode, urlparse

from app.koppelingen import redact

GEHEIMEN = Path.home() / ".config" / "vit" / "geheimen"
OPS_ENV = GEHEIMEN / "ops.env"
KLUIS_CLI = Path("/Applications/VIT Kluis.app/Contents/MacOS/vit-kluis-cli")
REMOTE_DIR = Path.home() / "Library" / "Application Support" / "VIT remote manager"
REMOTE_APP = Path("/Applications/VIT stack/VIT remote manager.app")
PASSWORD_BLOCK = (
    "wachtwoord",
    "password",
    "passwd",
    "reset",
    "set_password",
    "user_passwd",
    "cmd_passwd",
)
SECRET_KEYS = {
    "password",
    "passwordenc",
    "totp",
    "notes",
    "secret",
    "token",
    "authorization",
    "key",
    "private",
    "otp",
    "_geheim",
    "fields",
    "card",
    "identity",
    "password_history",
    "ssh_key",
}


def _read_line(path: Path) -> str:
    if not path.is_file():
        return ""
    try:
        text = path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return ""
    for line in text.splitlines():
        value = line.strip()
        if value:
            return value
    return ""


def _secret(name: str) -> str:
    return _read_line(GEHEIMEN / name)


def _json_secret(name: str) -> dict[str, Any]:
    path = GEHEIMEN / name
    if not path.is_file():
        return {}
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {}
    return data if isinstance(data, dict) else {}


def _missing(*names: str) -> list[str]:
    return [name for name in names if not (GEHEIMEN / name).is_file()]


def _ops() -> dict[str, str]:
    data: dict[str, str] = {}
    if not OPS_ENV.is_file():
        return data
    try:
        lines = OPS_ENV.read_text(encoding="utf-8", errors="replace").splitlines()
    except OSError:
        return data
    for line in lines:
        text = line.strip()
        if not text or text.startswith("#") or "=" not in text:
            continue
        key, value = text.split("=", 1)
        data[key.strip()] = value.strip().strip('"').strip("'")
    return data


def _http():
    import httpx

    return httpx


def _blocked(text: str) -> bool:
    low = (text or "").lower()
    return any(word in low for word in PASSWORD_BLOCK)


def _clean(value: Any) -> Any:
    if isinstance(value, dict):
        out = {}
        for key, item in value.items():
            if str(key).lower() in SECRET_KEYS or "password" in str(key).lower() or "secret" in str(key).lower():
                continue
            out[str(key)] = _clean(item)
        return out
    if isinstance(value, list):
        return [_clean(item) for item in value[:200]]
    if isinstance(value, str):
        return redact(value)[:500]
    return value


def _item(
    sid: str,
    name: str,
    location: str,
    files: list[str],
    present: bool,
    detail: str,
) -> dict[str, Any]:
    missing = _missing(*files) if files else []
    ready = present and not missing
    if missing:
        detail = "Losgekoppeld. Ontbreekt: " + ", ".join(missing)
        ready = False
    return {
        "id": sid,
        "name": name,
        "location": location,
        "present": present,
        "ready": ready,
        "missing": missing,
        "detail": detail,
    }


def catalog() -> list[dict[str, Any]]:
    env = _ops()
    da_urls = env.get("DIRECTADMIN_URLS") or "vithosting=https://mijn.vithosting.nl:2222/,web1=https://10.20.60.5:2222/"
    rows = [
        _item(
            "directadmin",
            "DirectAdmin",
            da_urls,
            ["web1-da-vitoffice.txt"],
            True,
            "Web1 en VIT Hosting. Login met bestaande DA-bestanden.",
        ),
        _item(
            "kluis",
            "VIT Kluis",
            "https://secure.vitwerkplek.nl",
            [],
            KLUIS_CLI.is_file() or Path("/Applications/VIT Kluis.app").is_dir(),
            "Lokale CLI van VIT Kluis. Geen hoofdwachtwoordbestand nodig als de kluis al open is.",
        ),
        _item(
            "remote",
            "VIT Remote Manager",
            "https://sleutelbos.vitwerkplek.nl",
            ["sleutelbos-noodbeheer-token.txt"],
            REMOTE_APP.is_dir() or REMOTE_DIR.is_dir(),
            "Sleutelbos / VIT Remote Manager. Lokale lijst en server-API.",
        ),
        _item(
            "proxmox",
            "Proxmox",
            "https://10.20.1.121:8006",
            ["pve-mini01-monitoring-token.json"],
            True,
            "HQ-cluster via bestaande API-toegang.",
        ),
        _item(
            "proxmox-dc",
            "Proxmox NLDW4",
            env.get("PVE_DC_HOSTS") or "https://10.20.60.200:8006",
            ["pve-nldw4-hub-token.txt"],
            True,
            "NLDW4 via bestaande API-toegang.",
        ),
        _item(
            "nextcloud",
            "Nextcloud",
            env.get("NEXTCLOUD_URL") or "https://cloud.vitwerkplek.nl",
            ["nextcloud-svc-websites-apptoken.txt"],
            True,
            "Serviceaccount svc-websites.",
        ),
        _item(
            "mailcow",
            "Mailcow",
            env.get("MAILCOW_URL") or "https://mail.vitwerkplek.nl",
            ["mailcow-api-key.txt"],
            True,
            "Mailcow API.",
        ),
        _item(
            "unifi",
            "UniFi",
            env.get("UNIFI_URL") or "https://10.20.1.40:11443",
            ["unifi-os-sync.txt"],
            True,
            "UniFi OS, account vit-sync.",
        ),
        _item(
            "backup",
            "VIT Backup",
            "https://10.20.1.186:8007",
            ["pve-mini01-pbs01-nas-token.json"],
            True,
            "Backupcentrum PBS.",
        ),
        _item(
            "gromox",
            "Gromox",
            env.get("GROMOX_URL") or "https://10.20.60.21",
            [],
            True,
            "Bereik via bestaande SSH naar " + (env.get("GROMOX_SSH") or "root@10.20.60.21"),
        ),
        _item(
            "grafana",
            "Grafana",
            "https://grafana.vitwerkplek.nl",
            ["grafana-admin.txt"],
            True,
            "Grafana, gebruiker admin.",
        ),
        _item(
            "npm",
            "Nginx Proxy Manager",
            "http://10.20.60.1:81",
            ["npm-claude.txt"],
            True,
            "NPM, account claude@veenstrait.nl.",
        ),
        _item(
            "sitebeheer",
            "Sitebeheer",
            "https://beheer.veenstrait.nl",
            [],
            True,
            "Beheer-app, geen DirectAdmin-gebruiker.",
        ),
    ]
    if not KLUIS_CLI.is_file() and not Path("/Applications/VIT Kluis.app").is_dir():
        rows[1]["ready"] = False
        rows[1]["missing"] = ["/Applications/VIT Kluis.app"]
        rows[1]["detail"] = "Losgekoppeld. Ontbreekt: /Applications/VIT Kluis.app"
    if not (REMOTE_APP.is_dir() or REMOTE_DIR.is_dir()) and _missing("sleutelbos-noodbeheer-token.txt"):
        rows[2]["ready"] = False
    if (GEHEIMEN / "nextcloud-svc-websites.txt").is_file() or (GEHEIMEN / "nextcloud-svc-websites-apptoken.txt").is_file():
        for row in rows:
            if row["id"] == "nextcloud":
                row["missing"] = []
                row["ready"] = True
                row["detail"] = "Serviceaccount svc-websites."
    if (GEHEIMEN / "unifi-os-sync.txt").is_file() or (GEHEIMEN / "unifi-os-admin.txt").is_file():
        for row in rows:
            if row["id"] == "unifi":
                row["missing"] = []
                row["ready"] = True
    da_files = [
        "web1-da-vitoffice.txt",
        "web1-da-admin.txt",
        "servicehub-da-adminmaarten.txt",
        "servicehub-da-embed-adminmveenstra.key",
        "servicehub-da-embed-adminmaarten.key",
    ]
    if any((GEHEIMEN / name).is_file() for name in da_files):
        for row in rows:
            if row["id"] == "directadmin":
                row["missing"] = []
                row["ready"] = True
    if (GEHEIMEN / "pve-mini01-monitoring-token.json").is_file() or (GEHEIMEN / "pve-hq-mcp-token.txt").is_file():
        for row in rows:
            if row["id"] == "proxmox":
                row["missing"] = []
                row["ready"] = True
    if any((GEHEIMEN / name).is_file() for name in ("pve-mini01-pbs01-nas-token.json", "pve-nas01-pbs01-nas-token.json", "backupcentrum-api-token.txt")):
        for row in rows:
            if row["id"] == "backup":
                row["missing"] = []
                row["ready"] = True
    return rows


def _da_targets() -> dict[str, str]:
    env = _ops()
    targets = {
        "vithosting": "https://mijn.vithosting.nl:2222",
        "web1": "https://10.20.60.5:2222",
    }
    raw = env.get("DIRECTADMIN_URLS") or ""
    for part in raw.split(","):
        part = part.strip()
        if "=" in part and "://" in part.split("=", 1)[-1]:
            name, url = part.split("=", 1)
            targets[name.strip()] = url.strip().rstrip("/")
    return targets


def _da_accounts() -> list[dict[str, str]]:
    return [
        {"id": "web1-admin", "host": "web1", "user": "admin", "file": "web1-da-admin.txt"},
        {"id": "web1-admin-ssh", "host": "web1", "user": "admin", "via": "ssh"},
        {"id": "web1-vitoffice", "host": "web1", "user": "vitoffice", "file": "web1-da-vitoffice.txt"},
        {"id": "web1-adminmveenstra", "host": "web1", "user": "adminmveenstra", "file": "servicehub-da-adminmveenstra.txt"},
        {"id": "web1-adminmveenstra-embed", "host": "web1", "user": "adminmveenstra", "file": "servicehub-da-embed-adminmveenstra.key"},
        {"id": "web1-adminmaarten", "host": "web1", "user": "adminmaarten", "file": "servicehub-da-adminmaarten.txt"},
        {"id": "web1-adminmaarten-embed", "host": "web1", "user": "adminmaarten", "file": "servicehub-da-embed-adminmaarten.key"},
        {"id": "vithosting-portaal", "host": "vithosting", "user": "adminmveenstra", "file": "mijn-vithosting-da-klantportaal.key"},
        {"id": "vithosting-admin", "host": "vithosting", "user": "admin", "file": "web1-da-admin.txt"},
        {"id": "vithosting-admin-ssh", "host": "vithosting", "user": "admin", "via": "ssh"},
        {"id": "vithosting-vitoffice", "host": "vithosting", "user": "vitoffice", "file": "web1-da-vitoffice.txt"},
        {"id": "vithosting-adminmveenstra-embed", "host": "vithosting", "user": "adminmveenstra", "file": "servicehub-da-embed-adminmveenstra.key"},
        {"id": "vithosting-adminmaarten", "host": "vithosting", "user": "adminmaarten", "file": "servicehub-da-adminmaarten.txt"},
    ]


def _da_ssh_secret(user: str) -> tuple[str, str]:
    allowed = {"admin", "adminmveenstra", "adminmaarten", "vitoffice"}
    if user not in allowed:
        return "", ""
    try:
        proc = subprocess.run(
            [
                "ssh",
                "-o",
                "BatchMode=yes",
                "-o",
                "ConnectTimeout=8",
                "10.20.60.5",
                "/usr/local/directadmin/directadmin api-url --user=" + user,
            ],
            capture_output=True,
            text=True,
            timeout=15,
        )
    except (OSError, subprocess.TimeoutExpired):
        return "", ""
    if proc.returncode != 0:
        return "", ""
    lines = [line.strip() for line in (proc.stdout or "").splitlines() if line.strip()]
    parsed = urlparse(lines[-1] if lines else "")
    return str(parsed.username or ""), str(parsed.password or "")


def _da_credentials(account: dict[str, str]) -> tuple[str, str]:
    if account.get("via") == "ssh":
        return _da_ssh_secret(account["user"])
    return account["user"], _secret(account.get("file") or "")


def _da_login(account: dict[str, str]) -> dict[str, Any]:
    if account.get("via") != "ssh":
        missing = _missing(account.get("file") or "")
        if missing:
            return {"ok": False, "account": account["id"], "missing": missing, "detail": "Losgekoppeld. Ontbreekt: " + missing[0]}
    user, secret = _da_credentials(account)
    if not user or not secret:
        detail = "login geweigerd" if account.get("via") == "ssh" else "Losgekoppeld. Ontbreekt: " + str(account.get("file") or "")
        return {"ok": False, "account": account["id"], "detail": detail}
    url = _da_targets().get(account["host"]) or ""
    httpx = _http()
    try:
        response = httpx.get(
            url.rstrip("/") + "/CMD_API_SHOW_USER_CONFIG",
            auth=(user, secret),
            timeout=12.0,
            verify=False,
        )
    except Exception:
        return {"ok": False, "account": account["id"], "detail": "DirectAdmin is niet bereikbaar."}
    text = response.text or ""
    ok = response.status_code == 200 and "error=1" not in text.lower() and "not logged in" not in text.lower()
    return {
        "ok": ok,
        "account": account["id"],
        "user": account["user"],
        "host": account["host"],
        "status": response.status_code,
        "detail": "ingelogd" if ok else "login geweigerd",
    }


def _da_cmd(account: dict[str, str], command: str, extra: dict[str, str] | None = None) -> str:
    if _blocked(command):
        raise RuntimeError("Wachtwoorden wijzigen mag niet.")
    user, secret = _da_credentials(account)
    url = _da_targets().get(account["host"]) or ""
    query = ("?" + urlencode(extra)) if extra else ""
    httpx = _http()
    response = httpx.get(
        url.rstrip("/") + "/" + command + query,
        auth=(user, secret),
        timeout=15.0,
        verify=False,
    )
    return response.text or ""


def _first_da() -> dict[str, str]:
    ranked = []
    for account in _da_accounts():
        result = _da_login(account)
        if result.get("ok"):
            ranked.append(account)
    if not ranked:
        raise RuntimeError("DirectAdmin is niet ingelogd. Controleer de bestaande DA-bestanden.")
    prefer = {"admin", "adminmveenstra", "adminmaarten"}
    for account in ranked:
        if account["user"] in prefer:
            return account
    return ranked[0]


def _kluis(args: list[str]) -> Any:
    if not KLUIS_CLI.is_file():
        raise RuntimeError("Losgekoppeld. Ontbreekt: /Applications/VIT Kluis.app/Contents/MacOS/vit-kluis-cli")
    if any(_blocked(part) for part in args) or "--reveal" in args:
        raise RuntimeError("Wachtwoorden tonen of wijzigen mag niet.")
    try:
        proc = subprocess.run(
            [str(KLUIS_CLI), *args],
            capture_output=True,
            text=True,
            timeout=20,
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise RuntimeError("VIT Kluis is niet bereikbaar.") from exc
    raw = (proc.stdout or "").strip()
    if proc.returncode != 0:
        err = redact((proc.stderr or raw or "VIT Kluis gaf een fout.").strip())
        raise RuntimeError(err[:300])
    try:
        return json.loads(raw) if raw else {}
    except json.JSONDecodeError:
        return {"text": redact(raw)[:2000]}


def _remote_local(query: str = "") -> list[dict[str, Any]]:
    path = REMOTE_DIR / "verbindingen.json"
    if not path.is_file():
        return []
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return []
    found = []
    q = query.lower().strip()
    for item in (data.get("entries") or {}).values():
        if not isinstance(item, dict) or item.get("deleted"):
            continue
        payload = item.get("data") if isinstance(item.get("data"), dict) else {}
        row = {
            "id": item.get("id"),
            "name": item.get("name"),
            "type": item.get("type"),
            "host": payload.get("host") or payload.get("url") or "",
            "username": payload.get("username") or "",
        }
        blob = " ".join(str(row.get(key) or "") for key in row).lower()
        if q and q not in blob:
            continue
        found.append(_clean(row))
        if len(found) >= 80:
            break
    return found


def _remote_api(path: str) -> Any:
    token = _secret("sleutelbos-noodbeheer-token.txt")
    if not token:
        raise RuntimeError("Losgekoppeld. Ontbreekt: sleutelbos-noodbeheer-token.txt")
    httpx = _http()
    response = httpx.get(
        "https://sleutelbos.vitwerkplek.nl" + path,
        headers={"Authorization": "Bearer " + token, "Accept": "application/json"},
        timeout=15.0,
        verify=False,
    )
    if response.status_code >= 400:
        raise RuntimeError("VIT Remote Manager weigerde de bestaande login.")
    try:
        return response.json()
    except ValueError as exc:
        raise RuntimeError("VIT Remote Manager gaf geen JSON terug.") from exc


def _pve_tokens(kind: str) -> list[tuple[str, str]]:
    env = _ops()
    found: list[tuple[str, str]] = []
    if kind == "proxmox-dc":
        secret = _secret("pve-nldw4-hub-token.txt")
        token_id = env.get("PVE_DC_TOKEN_ID") or "mcp@pve!vit-ai-hub"
        if secret:
            found.append((token_id, secret))
        return found
    mini = _json_secret("pve-mini01-monitoring-token.json")
    mini_id = str(mini.get("full-tokenid") or "")
    mini_secret = str(mini.get("value") or "")
    if mini_id and mini_secret:
        found.append((mini_id, mini_secret))
    secret = _secret("pve-hq-mcp-token.txt")
    token_id = env.get("PVE_TOKEN_ID") or "mcp@pve!mcp-server"
    if secret:
        found.append((token_id, secret))
    mon = _secret("pve-hq-monitoring-token.txt")
    if mon:
        found.append(("monitoring@pve!prom", mon))
    return found


def _pve(kind: str) -> dict[str, Any]:
    env = _ops()
    if kind == "proxmox-dc":
        hosts = [part.strip() for part in (env.get("PVE_DC_HOSTS") or "https://10.20.60.200:8006").split(",") if part.strip()]
        missing = "pve-nldw4-hub-token.txt"
    else:
        hosts = ["https://10.20.1.121:8006"]
        for part in (env.get("PVE_HOSTS") or "").split(","):
            host = part.strip()
            if host and host not in hosts:
                hosts.append(host)
        missing = "pve-mini01-monitoring-token.json"
    tokens = _pve_tokens(kind)
    if not tokens:
        raise RuntimeError("Losgekoppeld. Ontbreekt: " + missing)
    httpx = _http()
    last_error = "Proxmox is niet bereikbaar."
    reachable = False
    for host in hosts:
        for token_id, secret in tokens:
            headers = {"Authorization": f"PVEAPIToken={token_id}={secret}"}
            try:
                version = httpx.get(host.rstrip("/") + "/api2/json/version", headers=headers, timeout=6.0, verify=False)
            except Exception:
                continue
            reachable = True
            if version.status_code >= 400:
                last_error = "Proxmox weigerde de bestaande toegang."
                continue
            nodes = httpx.get(host.rstrip("/") + "/api2/json/nodes", headers=headers, timeout=12.0, verify=False)
            names = []
            try:
                payload = nodes.json()
                for item in payload.get("data") or []:
                    if isinstance(item, dict) and item.get("node"):
                        names.append(str(item.get("node")))
            except ValueError:
                names = []
            data = {}
            try:
                data = version.json().get("data") or {}
            except ValueError:
                data = {}
            return {"ok": True, "host": host, "version": data.get("version"), "nodes": names}
    if reachable:
        raise RuntimeError(last_error)
    raise RuntimeError("Proxmox is niet bereikbaar.")


def _nextcloud() -> dict[str, Any]:
    env = _ops()
    url = (env.get("NEXTCLOUD_URL") or "https://cloud.vitwerkplek.nl").rstrip("/")
    user = env.get("NEXTCLOUD_USER") or "svc-websites"
    secret = _secret("nextcloud-svc-websites-apptoken.txt") or _secret("nextcloud-svc-websites.txt")
    if not secret:
        missing = "nextcloud-svc-websites-apptoken.txt"
        if not (GEHEIMEN / "nextcloud-svc-websites.txt").is_file() and not (GEHEIMEN / missing).is_file():
            raise RuntimeError("Losgekoppeld. Ontbreekt: nextcloud-svc-websites-apptoken.txt")
        raise RuntimeError("Losgekoppeld. Ontbreekt: " + missing)
    httpx = _http()
    response = httpx.get(
        url + "/ocs/v1.php/cloud/user",
        auth=(user, secret),
        headers={"OCS-APIRequest": "true", "Accept": "application/json"},
        timeout=12.0,
        verify=False,
    )
    if response.status_code >= 400:
        raise RuntimeError("Nextcloud weigerde de bestaande login.")
    return {"ok": True, "url": url, "user": user, "status": response.status_code}


def _mailcow() -> dict[str, Any]:
    env = _ops()
    url = (env.get("MAILCOW_URL") or "https://mail.vitwerkplek.nl").rstrip("/")
    secret = _secret("mailcow-api-key.txt")
    if not secret:
        raise RuntimeError("Losgekoppeld. Ontbreekt: mailcow-api-key.txt")
    httpx = _http()
    response = httpx.get(
        url + "/api/v1/get/status/containers",
        headers={"X-API-Key": secret},
        timeout=12.0,
        verify=False,
    )
    if response.status_code >= 400:
        raise RuntimeError("Mailcow weigerde de bestaande sleutel.")
    count = 0
    try:
        payload = response.json()
        count = len(payload) if isinstance(payload, list) else len(payload or {})
    except ValueError:
        count = 0
    return {"ok": True, "url": url, "containers": count}


def _unifi() -> dict[str, Any]:
    env = _ops()
    url = (env.get("UNIFI_URL") or "https://10.20.1.40:11443").rstrip("/")
    user = env.get("UNIFI_USER") or "vit-sync"
    secret = _secret("unifi-os-sync.txt") or _secret("unifi-os-admin.txt")
    if not secret:
        missing = "unifi-os-sync.txt" if not (GEHEIMEN / "unifi-os-admin.txt").is_file() else "unifi-os-admin.txt"
        if not (GEHEIMEN / "unifi-os-sync.txt").is_file() and not (GEHEIMEN / "unifi-os-admin.txt").is_file():
            raise RuntimeError("Losgekoppeld. Ontbreekt: unifi-os-sync.txt")
        raise RuntimeError("Losgekoppeld. Ontbreekt: " + missing)
    httpx = _http()
    login = httpx.post(
        url + "/api/auth/login",
        json={"username": user, "password": secret},
        timeout=12.0,
        verify=False,
    )
    if login.status_code >= 400:
        raise RuntimeError("UniFi weigerde de bestaande login.")
    me = httpx.get(url + "/api/users/self", cookies=login.cookies, timeout=12.0, verify=False)
    name = user
    try:
        payload = me.json()
        name = str(payload.get("username") or payload.get("name") or user)
    except ValueError:
        pass
    return {"ok": True, "url": url, "user": name}


def _backup_headers() -> list[dict[str, str]]:
    headers: list[dict[str, str]] = []
    mini = _json_secret("pve-mini01-pbs01-nas-token.json")
    user = str(mini.get("username") or "")
    password = str(mini.get("password") or "")
    if user and password:
        headers.append({"Authorization": f"PBSAPIToken={user}:{password}"})
    nas = _json_secret("pve-nas01-pbs01-nas-token.json")
    token_id = str(nas.get("tokenid") or "")
    value = str(nas.get("value") or "")
    if token_id and value:
        headers.append({"Authorization": f"PBSAPIToken={token_id}:{value}"})
    secret = _secret("backupcentrum-api-token.txt")
    if secret:
        hub_id = (_ops().get("VIT_BACKUP_TOKEN_ID") or "vit-hub-ro@pbs!hub").strip()
        headers.append({"Authorization": f"PBSAPIToken={hub_id}:{secret}"})
    return headers


def _backup() -> dict[str, Any]:
    env = _ops()
    urls = ["https://10.20.1.186:8007"]
    primary = (env.get("VIT_BACKUP_URL") or "").rstrip("/")
    if primary and primary not in urls:
        urls.append(primary)
    headers_try = _backup_headers()
    if not headers_try:
        missing = "pve-mini01-pbs01-nas-token.json"
        if not (GEHEIMEN / "pve-nas01-pbs01-nas-token.json").is_file() and not (GEHEIMEN / "backupcentrum-api-token.txt").is_file():
            raise RuntimeError("Losgekoppeld. Ontbreekt: " + missing)
        raise RuntimeError("Losgekoppeld. Ontbreekt: " + missing)
    httpx = _http()
    reachable = False
    for url in urls:
        for headers in headers_try:
            try:
                response = httpx.get(url + "/api2/json/version", headers=headers, timeout=6.0, verify=False)
            except Exception:
                continue
            reachable = True
            if response.status_code < 400:
                version = ""
                try:
                    version = str((response.json().get("data") or {}).get("version") or "")
                except ValueError:
                    version = ""
                return {"ok": True, "url": url, "version": version}
    if reachable:
        raise RuntimeError("VIT Backup weigerde de bestaande toegang.")
    raise RuntimeError("VIT Backup is niet bereikbaar.")


def _grafana() -> dict[str, Any]:
    secret = _secret("grafana-admin.txt")
    if not secret:
        raise RuntimeError("Losgekoppeld. Ontbreekt: grafana-admin.txt")
    httpx = _http()
    last_error = "Grafana is niet bereikbaar."
    for url in ("https://grafana.vitwerkplek.nl", "https://10.20.60.13:3000"):
        try:
            response = httpx.get(
                url + "/api/org",
                auth=("admin", secret),
                timeout=8.0,
                verify=False,
            )
        except Exception:
            continue
        if response.status_code >= 400:
            last_error = "Grafana weigerde de bestaande login."
            continue
        name = ""
        try:
            name = str((response.json() or {}).get("name") or "")
        except ValueError:
            name = ""
        return {"ok": True, "url": url, "org": name}
    raise RuntimeError(last_error)


def _npm() -> dict[str, Any]:
    secret = _secret("npm-claude.txt")
    if not secret:
        raise RuntimeError("Losgekoppeld. Ontbreekt: npm-claude.txt")
    httpx = _http()
    response = httpx.post(
        "http://10.20.60.1:81/api/tokens",
        json={"identity": "claude@veenstrait.nl", "secret": secret},
        timeout=12.0,
    )
    if response.status_code >= 400:
        raise RuntimeError("Nginx Proxy Manager weigerde de bestaande login.")
    return {"ok": True, "url": "http://10.20.60.1:81", "user": "claude@veenstrait.nl"}


def _gromox() -> dict[str, Any]:
    env = _ops()
    host = "10.20.60.21"
    ssh_target = env.get("GROMOX_SSH") or "root@10.20.60.21"
    from app.koppelingen import ssh_hosts, ssh_run

    if host in ssh_hosts() or ssh_target.split("@")[-1] in ssh_hosts():
        target = host if host in ssh_hosts() else ssh_target.split("@")[-1]
        data = ssh_run(target, "hostname")
        return {"ok": bool(data.get("ok")), "host": target, "hostname": (data.get("text") or "").splitlines()[0] if data.get("text") else ""}
    httpx = _http()
    url = (env.get("GROMOX_URL") or "https://10.20.60.21").rstrip("/")
    try:
        response = httpx.get(url, timeout=8.0, verify=False)
        return {"ok": response.status_code < 500, "url": url, "status": response.status_code}
    except Exception as exc:
        raise RuntimeError("Gromox is niet bereikbaar.") from exc


def status(system_id: str = "") -> dict[str, Any]:
    wanted = (system_id or "").strip().lower()
    rows = []
    for item in catalog():
        if wanted and item["id"] != wanted:
            continue
        row = dict(item)
        if not item["ready"] and item.get("missing"):
            row["login"] = False
            rows.append(row)
            continue
        try:
            if item["id"] == "directadmin":
                accounts = [
                    _da_login(account)
                    for account in _da_accounts()
                    if account.get("via") == "ssh" or not _missing(account.get("file") or "")
                ]
                ok_accounts = [acc["account"] for acc in accounts if acc.get("ok")]
                row["login"] = bool(ok_accounts)
                row["accounts"] = [{k: acc[k] for k in acc if k != "detail" or True} for acc in accounts]
                row["detail"] = ("ingelogd: " + ", ".join(ok_accounts)) if ok_accounts else "geen DA-account geaccepteerd"
            elif item["id"] == "kluis":
                info = _kluis(["status"])
                row["login"] = bool(isinstance(info, dict) and info.get("unlocked"))
                row["unlocked"] = bool(isinstance(info, dict) and info.get("unlocked"))
                row["items"] = int(info.get("aantal_items") or 0) if isinstance(info, dict) else 0
                row["detail"] = "open" if row["login"] else "vergrendeld of niet aangemeld"
                if isinstance(info, dict) and not info.get("aangemeld"):
                    row["missing"] = ["~/Library/Application Support/vit-kluis/sessie.json"]
                    row["ready"] = False
                    row["detail"] = "Losgekoppeld. Ontbreekt: ~/Library/Application Support/vit-kluis/sessie.json"
            elif item["id"] == "remote":
                local = _remote_local()
                row["local_entries"] = len(local)
                try:
                    me = _remote_api("/api/me")
                    row["login"] = True
                    row["detail"] = "serverlogin " + str((me or {}).get("naam") or "ok")
                except RuntimeError as exc:
                    row["login"] = bool(local)
                    row["detail"] = str(exc) if not local else "lokale lijst beschikbaar. " + str(exc)
            elif item["id"] in {"proxmox", "proxmox-dc"}:
                info = _pve(item["id"])
                row["login"] = True
                row["detail"] = "nodes: " + ", ".join(info.get("nodes") or [])
                row["location"] = str(info.get("host") or item.get("location") or "")
            elif item["id"] == "nextcloud":
                _nextcloud()
                row["login"] = True
                row["detail"] = "ingelogd"
            elif item["id"] == "mailcow":
                info = _mailcow()
                row["login"] = True
                row["detail"] = "containers: " + str(info.get("containers"))
            elif item["id"] == "unifi":
                info = _unifi()
                row["login"] = True
                row["detail"] = "ingelogd als " + str(info.get("user") or "")
            elif item["id"] == "backup":
                info = _backup()
                row["login"] = True
                row["detail"] = "versie " + str(info.get("version") or "ok")
            elif item["id"] == "grafana":
                info = _grafana()
                row["login"] = True
                row["detail"] = "org " + str(info.get("org") or "ok")
            elif item["id"] == "npm":
                _npm()
                row["login"] = True
                row["detail"] = "ingelogd"
            elif item["id"] == "gromox":
                info = _gromox()
                row["login"] = bool(info.get("ok"))
                row["detail"] = "bereikbaar" if row["login"] else "niet bereikbaar"
            elif item["id"] == "sitebeheer":
                info = _sitebeheer()
                row["login"] = bool(info.get("login"))
                row["detail"] = str(info.get("detail") or "beheer-app")
            else:
                row["login"] = False
        except RuntimeError as exc:
            row["login"] = False
            row["detail"] = str(exc)
        except Exception:
            row["login"] = False
            row["detail"] = "niet bereikbaar"
        rows.append(_clean(row))
    if wanted and not rows:
        raise RuntimeError("Onbekend VIT-systeem.")
    return {"ok": True, "systems": rows}


def search(system_id: str, query: str = "") -> dict[str, Any]:
    sid = (system_id or "").strip().lower()
    q = (query or "").strip()
    if sid == "kluis":
        data = _kluis(["list"] + ([q] if q else []))
        items = data if isinstance(data, list) else []
        safe = []
        for item in items[:80]:
            if isinstance(item, dict):
                safe.append(
                    {
                        "id": item.get("id"),
                        "name": item.get("name"),
                        "username": item.get("username"),
                        "type": item.get("type"),
                    }
                )
        return {"ok": True, "system": sid, "items": _clean(safe)}
    if sid == "remote":
        items = _remote_local(q)
        if not items:
            try:
                payload = _remote_api("/api/entries?since=0")
                for item in payload.get("entries") or []:
                    if not isinstance(item, dict) or item.get("deleted"):
                        continue
                    data = item.get("data") if isinstance(item.get("data"), dict) else {}
                    row = {
                        "id": item.get("id"),
                        "name": item.get("name"),
                        "type": item.get("type"),
                        "host": data.get("host") or data.get("url") or "",
                        "username": data.get("username") or "",
                    }
                    blob = " ".join(str(row.get(key) or "") for key in row).lower()
                    if q and q.lower() not in blob:
                        continue
                    items.append(_clean(row))
                    if len(items) >= 80:
                        break
            except RuntimeError:
                items = []
        return {"ok": True, "system": sid, "items": items}
    if sid == "sitebeheer":
        info = _sitebeheer()
        items = info.get("items") or []
        if q:
            items = [item for item in items if q.lower() in str(item).lower()]
        return {"ok": True, "system": sid, "items": items[:80], "detail": info.get("detail")}
    if sid == "directadmin":
        names: list[str] = []
        used = ""
        for account in _da_accounts():
            if not _da_login(account).get("ok"):
                continue
            for command in ("CMD_API_SHOW_USERS", "CMD_API_SHOW_DOMAINS", "CMD_API_SHOW_USER_CONFIG"):
                raw = _da_cmd(account, command)
                parsed = parse_qsl(raw, keep_blank_values=True)
                found = []
                for key, value in parsed:
                    if key.startswith("list") or key.isdigit():
                        found.append(value)
                if command == "CMD_API_SHOW_USER_CONFIG":
                    domain = dict(parsed).get("domain") or ""
                    if domain:
                        found.append(domain)
                if found:
                    names = found
                    used = account["id"]
                    break
            if names:
                break
        if q:
            names = [name for name in names if q.lower() in name.lower()]
        if not used:
            raise RuntimeError("DirectAdmin is niet ingelogd. Controleer de bestaande DA-bestanden.")
        return {"ok": True, "system": sid, "account": used, "items": names[:80]}
    if sid in {"proxmox", "proxmox-dc", "grafana", "nextcloud", "mailcow", "npm", "unifi", "backup", "gromox"}:
        return work(sid, "lijst", q)
    raise RuntimeError("Zoeken kan in DirectAdmin, Sitebeheer, VIT Kluis of VIT Remote Manager.")


WRITE_ACTIONS = {
    "start",
    "stop",
    "herstart",
    "snapshot",
    "wijzig",
    "aanmaken",
    "verwijder",
    "restore",
    "herstel",
}


def work(system_id: str, action: str, query: str = "", yes: bool = False) -> dict[str, Any]:
    sid = (system_id or "").strip().lower()
    act = (action or "status").strip().lower()
    if _blocked(act) or _blocked(query) or act in {"unlock", "login"} and query:
        raise RuntimeError("Wachtwoorden wijzigen of plakken mag niet.")
    if "mailbox" in act or "postbuswachtwoord" in act:
        raise RuntimeError("Postbuswachtwoorden wijzigen mag niet.")
    if act in {"status", "login"}:
        return status(sid)
    if act in {"zoek", "search"}:
        return search(sid, query)
    if act in {"lijst", "list"} or (sid == "directadmin" and act in {"gebruikers", "domeinen"}):
        return _list_system(sid, query)
    if act in WRITE_ACTIONS and not yes:
        raise RuntimeError("Dit werk vraagt eerst ja in de app.")
    if act in WRITE_ACTIONS:
        return _write_system(sid, act, query)
    if sid == "directadmin" and act in {"gebruikers", "domeinen"}:
        return search("directadmin", query)
    if sid == "kluis" and act == "item":
        if not query:
            raise RuntimeError("Geef een kluis-id.")
        raw = _kluis(["get", query])
        safe = {}
        if isinstance(raw, dict):
            for key in ("id", "name", "username", "type", "uris"):
                if key in raw:
                    safe[key] = raw.get(key)
        return {"ok": True, "system": sid, "item": _clean(safe)}
    if sid == "remote" and act in {"ssh", "open"}:
        matches = _remote_local(query)
        hit = next((item for item in matches if str(item.get("type")) == "ssh"), matches[0] if matches else None)
        if not hit:
            raise RuntimeError("Geen passende verbinding.")
        host = str(hit.get("host") or "")
        from app.koppelingen import ssh_hosts, ssh_run

        if host in ssh_hosts():
            data = ssh_run(host, "hostname")
            return {"ok": bool(data.get("ok")), "system": sid, "name": hit.get("name"), "host": host, "text": data.get("text")}
        return {
            "ok": True,
            "system": sid,
            "name": hit.get("name"),
            "type": hit.get("type"),
            "host": host,
            "username": hit.get("username"),
            "detail": "Verbinding gevonden. Openen met wachtwoord uit de lijst gebeurt niet in dit antwoord.",
        }
    return status(sid)


def _sitebeheer() -> dict[str, Any]:
    httpx = _http()
    url = "https://beheer.veenstrait.nl"
    try:
        login = httpx.get(url + "/login", timeout=8.0, follow_redirects=False)
    except Exception as exc:
        raise RuntimeError("Sitebeheer is niet bereikbaar.") from exc
    detail = "loginpagina " + str(login.status_code)
    items: list[Any] = []
    token_files = [
        "authentik-sitebeheer-beheer-token.txt",
        "migratiestraat-beheer-api-token.txt",
        "servicehub-intake-beheer.veenstrait.nl.txt",
        "vit-licentie-beheer-api-token.txt",
        "sitebeheer-da-events-geheim.txt",
        "sitebeheer-da-loginkey.txt",
        "sitebeheer-n8n-factuur-pdf.txt",
        "sitebeheer-n8n-moneybird-relaties.txt",
        "sitebeheer-oidc.txt",
        "sitebeheer-sessie-geheim.txt",
    ]
    mcp_status = None
    used = ""
    for name in token_files:
        token = _secret(name)
        if not token:
            continue
        try:
            mcp = httpx.post(
                url + "/mcp",
                headers={"Authorization": "Bearer " + token, "Accept": "application/json", "Content-Type": "application/json"},
                json={"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {}},
                timeout=8.0,
                follow_redirects=False,
            )
            mcp_status = mcp.status_code
        except Exception:
            mcp_status = 0
        if mcp_status == 200:
            used = name
            break
    if mcp_status == 200:
        detail = "MCP bereikbaar"
        token = _secret(used)
        try:
            listed = httpx.post(
                url + "/mcp",
                headers={"Authorization": "Bearer " + token, "Accept": "application/json", "Content-Type": "application/json"},
                json={"jsonrpc": "2.0", "id": 2, "method": "tools/call", "params": {"name": "sites_lijst", "arguments": {}}},
                timeout=10.0,
            )
            payload = listed.json() if listed.status_code < 400 else {}
            items = payload.get("result") or []
        except Exception:
            items = []
    elif mcp_status:
        detail = "beheer-app bereikbaar, MCP gaf " + str(mcp_status)
    chrome_login = None
    try:
        from app import chrome_control

        hosts = [str(item.get("host") or "") for item in (chrome_control.pages().get("pages") or [])]
        opened = ""
        tab = {}
        if "beheer.veenstrait.nl" in hosts:
            tab = chrome_control._tab("beheer.veenstrait.nl")
        elif chrome_control.chrome_cdp.enabled():
            created = chrome_control.open_background(url + "/")
            opened = str(created.get("id") or "")
            time_mod = __import__("time")
            time_mod.sleep(1.5)
            tab = chrome_control._tab("beheer.veenstrait.nl")
        if tab:
            state = chrome_control.page_state(str(tab.get("webSocketDebuggerUrl") or ""))
            chrome_login = not bool(state.get("login")) and "/login" not in str(state.get("url") or "")
            detail += ". Chrome " + ("ingelogd" if chrome_login else "niet ingelogd")
        if opened:
            chrome_control.close_tab(opened)
    except Exception:
        detail += ". Chrome-tab niet gelezen"
    login_ok = bool(chrome_login) or mcp_status == 200
    return {
        "ok": login.status_code < 500,
        "url": url,
        "detail": detail,
        "mcp_status": mcp_status,
        "chrome_login": chrome_login,
        "items": _clean(items) if isinstance(items, list) else [],
        "soort": "beheer-app",
        "login": login_ok,
    }


def _pve_session(kind: str) -> tuple[str, dict[str, str]]:
    info = _pve(kind)
    host = str(info.get("host") or "")
    tokens = _pve_tokens(kind)
    if not host or not tokens:
        raise RuntimeError("Proxmox is niet ingelogd.")
    token_id, secret = tokens[0]
    return host, {"Authorization": f"PVEAPIToken={token_id}={secret}"}


def _list_system(sid: str, query: str = "") -> dict[str, Any]:
    q = (query or "").strip().lower()
    if sid in {"directadmin", "kluis", "remote", "sitebeheer"}:
        return search(sid, query)
    httpx = _http()
    items: list[Any] = []
    if sid in {"proxmox", "proxmox-dc"}:
        host, headers = _pve_session(sid)
        info = _pve(sid)
        for node in info.get("nodes") or []:
            for kind in ("qemu", "lxc"):
                response = httpx.get(
                    host.rstrip("/") + f"/api2/json/nodes/{node}/{kind}",
                    headers=headers,
                    timeout=12.0,
                    verify=False,
                )
                if response.status_code >= 400:
                    continue
                try:
                    rows = response.json().get("data") or []
                except ValueError:
                    rows = []
                for row in rows:
                    if not isinstance(row, dict):
                        continue
                    items.append(
                        {
                            "node": node,
                            "kind": kind,
                            "vmid": row.get("vmid"),
                            "name": row.get("name"),
                            "status": row.get("status"),
                        }
                    )
    elif sid == "grafana":
        secret = _secret("grafana-admin.txt")
        response = httpx.get(
            "https://grafana.vitwerkplek.nl/api/search",
            auth=("admin", secret),
            timeout=10.0,
            verify=False,
        )
        if response.status_code >= 400:
            raise RuntimeError("Grafana weigerde de bestaande login.")
        try:
            for row in response.json() or []:
                if isinstance(row, dict):
                    items.append({"title": row.get("title"), "uid": row.get("uid"), "type": row.get("type")})
        except ValueError:
            items = []
    elif sid == "mailcow":
        env = _ops()
        url = (env.get("MAILCOW_URL") or "https://mail.vitwerkplek.nl").rstrip("/")
        secret = _secret("mailcow-api-key.txt")
        response = httpx.get(url + "/api/v1/get/domain/all", headers={"X-API-Key": secret}, timeout=12.0, verify=False)
        if response.status_code >= 400:
            raise RuntimeError("Mailcow weigerde de bestaande sleutel.")
        try:
            payload = response.json()
        except ValueError:
            payload = []
        if isinstance(payload, list):
            for row in payload:
                if isinstance(row, dict):
                    items.append({"domain": row.get("domain_name") or row.get("domain"), "active": row.get("active")})
    elif sid == "npm":
        secret = _secret("npm-claude.txt")
        login = httpx.post(
            "http://10.20.60.1:81/api/tokens",
            json={"identity": "claude@veenstrait.nl", "secret": secret},
            timeout=12.0,
        )
        if login.status_code >= 400:
            raise RuntimeError("Nginx Proxy Manager weigerde de bestaande login.")
        token = ""
        try:
            token = str((login.json() or {}).get("token") or "")
        except ValueError:
            token = ""
        response = httpx.get(
            "http://10.20.60.1:81/api/nginx/proxy-hosts",
            headers={"Authorization": "Bearer " + token},
            timeout=12.0,
        )
        try:
            for row in response.json() or []:
                if isinstance(row, dict):
                    items.append({"id": row.get("id"), "domains": row.get("domain_names"), "enabled": row.get("enabled")})
        except ValueError:
            items = []
    elif sid == "nextcloud":
        env = _ops()
        url = (env.get("NEXTCLOUD_URL") or "https://cloud.vitwerkplek.nl").rstrip("/")
        user = env.get("NEXTCLOUD_USER") or "svc-websites"
        secret = _secret("nextcloud-svc-websites-apptoken.txt") or _secret("nextcloud-svc-websites.txt")
        response = httpx.request(
            "PROPFIND",
            url + f"/remote.php/dav/files/{user}/",
            auth=(user, secret),
            headers={"Depth": "1"},
            timeout=12.0,
            verify=False,
        )
        if response.status_code >= 400:
            raise RuntimeError("Nextcloud weigerde de bestaande login.")
        names = re_findall_href(response.text or "")
        items = [{"name": name} for name in names]
    elif sid == "backup":
        info = _backup()
        url = str(info.get("url") or "https://10.20.1.186:8007")
        headers_try = _backup_headers()
        for headers in headers_try:
            response = httpx.get(url + "/api2/json/admin/datastore", headers=headers, timeout=10.0, verify=False)
            if response.status_code >= 400:
                continue
            try:
                for row in response.json().get("data") or []:
                    if isinstance(row, dict):
                        items.append({"store": row.get("store"), "comment": row.get("comment")})
            except ValueError:
                items = []
            break
    elif sid == "unifi":
        info = _unifi()
        items = [{"user": info.get("user"), "url": info.get("url")}]
        env = _ops()
        url = (env.get("UNIFI_URL") or "https://10.20.1.40:11443").rstrip("/")
        user = env.get("UNIFI_USER") or "vit-sync"
        secret = _secret("unifi-os-sync.txt") or _secret("unifi-os-admin.txt")
        login = httpx.post(url + "/api/auth/login", json={"username": user, "password": secret}, timeout=12.0, verify=False)
        if login.status_code < 400:
            devices = httpx.get(url + "/proxy/network/api/s/default/stat/device", cookies=login.cookies, timeout=12.0, verify=False)
            try:
                for row in (devices.json() or {}).get("data") or []:
                    if isinstance(row, dict):
                        items.append({"name": row.get("name"), "model": row.get("model"), "state": row.get("state")})
            except ValueError:
                pass
    elif sid == "gromox":
        info = _gromox()
        items = [info]
    else:
        return status(sid)
    if q:
        items = [item for item in items if q in str(item).lower()]
    return {"ok": True, "system": sid, "items": _clean(items)[:80]}


def re_findall_href(text: str) -> list[str]:
    import re

    names = []
    for href in re.findall(r"<d:href>([^<]+)</d:href>", text or "", flags=re.I):
        name = href.rstrip("/").split("/")[-1]
        if name and name not in names:
            names.append(name)
    return names[:80]


def _write_system(sid: str, act: str, query: str) -> dict[str, Any]:
    if _blocked(act) or _blocked(query):
        raise RuntimeError("Wachtwoorden wijzigen mag niet.")
    if sid in {"proxmox", "proxmox-dc"} and act in {"start", "stop", "herstart"}:
        parts = (query or "").split()
        if len(parts) < 2:
            raise RuntimeError("Geef node en vmid.")
        node, vmid = parts[0], parts[1]
        kind = parts[2] if len(parts) > 2 else "qemu"
        host, headers = _pve_session(sid)
        mapping = {"start": "start", "stop": "stop", "herstart": "reboot"}
        httpx = _http()
        response = httpx.post(
            host.rstrip("/") + f"/api2/json/nodes/{node}/{kind}/{vmid}/status/{mapping[act]}",
            headers=headers,
            timeout=15.0,
            verify=False,
        )
        if response.status_code >= 400:
            raise RuntimeError("Proxmox weigerde deze actie met de bestaande toegang.")
        return {"ok": True, "system": sid, "actie": act, "node": node, "vmid": vmid}
    raise RuntimeError("Deze schrijfactie is nog niet beschikbaar voor dit systeem.")


def summary() -> str:
    lines = []
    for item in catalog():
        state = "klaar" if item.get("ready") else "los"
        extra = ""
        if item.get("missing"):
            extra = " ontbreekt " + ", ".join(item["missing"])
        lines.append(f"{item['name']}: {state} @ {item['location']}{extra}")
    return "\n".join(lines)
