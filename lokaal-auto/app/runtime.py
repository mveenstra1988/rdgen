"""Lokale modellen downloaden, laden en de server starten via de LM Studio-runtime."""

from __future__ import annotations

import asyncio
import os
import shutil
import time
from typing import Any

from app.recommend import recommend

_jobs: dict[str, dict[str, Any]] = {}
_owned_server = False
_loaded: dict[str, str] = {}


def lms_bin() -> str | None:
    override = os.environ.get("LOKAAL_AUTO_LMS", "").strip()
    if override:
        return override
    return shutil.which("lms")


async def _run(args: list[str], timeout: float = 30) -> tuple[int, str]:
    binary = lms_bin()
    if not binary:
        return 127, "De lokale modelruntime ontbreekt. Installeer LM Studio één keer, daarna doet Lokaal Auto de rest."
    proc = await asyncio.create_subprocess_exec(
        binary,
        *args,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.PIPE,
    )
    try:
        stdout, stderr = await asyncio.wait_for(proc.communicate(), timeout=timeout)
    except TimeoutError:
        proc.kill()
        return 124, "De modelruntime deed te lang over deze stap."
    text = ((stdout or b"") + b"\n" + (stderr or b"")).decode("utf-8", "replace").strip()
    return proc.returncode or 0, text


async def downloaded() -> list[str]:
    code, text = await _run(["ls"], timeout=8)
    if code != 0:
        return []
    found = []
    for line in text.splitlines():
        item = line.strip()
        if not item or item.lower().startswith("you have") or " " in item and "/" not in item:
            continue
        token = item.split()[0]
        if "/" in token or token:
            found.append(token)
    return found


async def loaded() -> list[str]:
    code, text = await _run(["ps"], timeout=8)
    if code != 0:
        return list(_loaded.values())
    found = []
    for line in text.splitlines():
        item = line.strip()
        if item and not item.lower().startswith("identifier"):
            found.append(item.split()[0])
    return found or list(_loaded.values())


async def server_online() -> bool:
    from app import providers, settings as settings_mod

    ok, _models, _detail = await providers.lmstudio_models(settings_mod.load().get("lmstudio_url") or "")
    return ok


async def start_server() -> dict[str, Any]:
    global _owned_server
    if await server_online():
        return {"ok": True, "detail": "Modelserver draait al."}
    code, text = await _run(["server", "start", "--port", "1234"], timeout=20)
    if code != 0 and not await server_online():
        return {"ok": False, "detail": text or "Modelserver startte niet."}
    _owned_server = True
    return {"ok": True, "detail": "Modelserver gestart."}


async def stop_server() -> None:
    global _owned_server
    if not _owned_server:
        return
    await _run(["unload", "--all"], timeout=20)
    await _run(["server", "stop"], timeout=15)
    _owned_server = False
    _loaded.clear()


def _has_model(names: list[str], model: str) -> bool:
    needle = model.split("/")[-1].lower()
    return any(needle in name.lower() for name in names)


async def load_role(role: str) -> dict[str, Any]:
    rec = recommend()
    target = rec["code"] if role == "code" else rec["chat"]
    await start_server()
    names = await downloaded()
    if not _has_model(names, target["model"]):
        return {"ok": False, "detail": f"{target['label']} is nog niet gedownload.", "need_download": True}
    if not rec["load_both"]:
        await _run(["unload", "--all"], timeout=20)
        _loaded.clear()
    ident = "code" if role == "code" else "chat"
    code, text = await _run(
        ["load", target["model"], "--gpu", "max", "--identifier", ident, "-y"],
        timeout=180,
    )
    if code != 0:
        return {"ok": False, "detail": text or "Laden lukte niet."}
    _loaded[role] = ident
    from app import providers

    providers.clear_catalog_cache()
    return {"ok": True, "detail": f"{target['label']} geladen.", "identifier": ident}


async def ensure_for_intent(kind: str) -> dict[str, Any]:
    if not lms_bin():
        return {"ok": False, "detail": "geen runtime"}
    role = "code" if kind in {"code", "design"} else "chat"
    current = await loaded()
    ident = "code" if role == "code" else "chat"
    if any(ident == name or name.endswith(ident) for name in current) or _loaded.get(role):
        if await server_online():
            return {"ok": True, "detail": "al geladen"}
    return await load_role(role)


async def warm() -> None:
    if not lms_bin():
        return
    await start_server()
    names = await downloaded()
    rec = recommend()
    if _has_model(names, rec["chat"]["model"]):
        await load_role("chat")
    if rec["load_both"] and _has_model(names, rec["code"]["model"]):
        await load_role("code")


def start_download(role: str) -> dict[str, Any]:
    job_id = f"{role}-{int(time.time())}"
    _jobs[job_id] = {"id": job_id, "role": role, "state": "bezig", "detail": "Download gestart."}
    asyncio.create_task(_download_job(job_id, role))
    return _jobs[job_id]


async def _download_job(job_id: str, role: str) -> None:
    rec = recommend()
    target = rec["code"] if role == "code" else rec["chat"]
    args = ["get", target["download"]]
    if recommend() and os.uname().machine == "arm64":
        args.append("--mlx")
    code, text = await _run(args, timeout=60 * 60)
    if code != 0:
        _jobs[job_id] = {"id": job_id, "role": role, "state": "fout", "detail": text[-500:]}
        return
    loaded_now = await load_role(role)
    _jobs[job_id] = {
        "id": job_id,
        "role": role,
        "state": "klaar" if loaded_now.get("ok") else "fout",
        "detail": loaded_now.get("detail") or text[-300:],
    }


def job(job_id: str) -> dict[str, Any] | None:
    return _jobs.get(job_id)


async def snapshot() -> dict[str, Any]:
    rec = recommend()
    runtime = bool(lms_bin())
    names = await downloaded() if runtime else []
    live = await loaded() if runtime else []
    return {
        "runtime": runtime,
        "server": await server_online(),
        "recommend": rec,
        "downloaded": names,
        "loaded": live,
        "chat_ready": _has_model(names, rec["chat"]["model"]),
        "code_ready": _has_model(names, rec["code"]["model"]),
        "jobs": list(_jobs.values())[-6:],
    }
