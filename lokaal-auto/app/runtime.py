"""Lokale modellen downloaden, laden en de server starten via de LM Studio-runtime."""

from __future__ import annotations

import asyncio
import json
import os
import re
import shutil
import threading
import time
from typing import Any

from app.recommend import catalog_models, recommend

MODEL_ID = re.compile(
    r"^(https://huggingface\.co/[A-Za-z0-9._/-]+|[A-Za-z0-9._/-]+(?:@[A-Za-z0-9._-]+)?)$"
)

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


def _json_items(text: str) -> list[Any]:
    try:
        data = json.loads(text)
    except json.JSONDecodeError:
        return []
    if isinstance(data, list):
        return data
    if isinstance(data, dict):
        for key in ("models", "data"):
            if isinstance(data.get(key), list):
                return data[key]
    return []


def _model_key(item: Any) -> str:
    if isinstance(item, str):
        return item
    if not isinstance(item, dict):
        return ""
    for key in ("modelKey", "key", "path", "identifier", "id"):
        value = item.get(key)
        if value:
            return str(value)
    return ""


async def downloaded() -> list[str]:
    code, text = await _run(["ls", "--json"], timeout=8)
    if code == 0:
        keys = [_model_key(item) for item in _json_items(text)]
        keys = [key for key in keys if key]
        if keys or text.strip() in {"[]", ""}:
            return keys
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
    code, text = await _run(["ps", "--json"], timeout=8)
    if code == 0:
        keys = []
        for item in _json_items(text):
            if isinstance(item, dict):
                key = str(item.get("modelKey") or item.get("identifier") or item.get("path") or "")
            else:
                key = str(item)
            if key:
                keys.append(key)
        if keys or text.strip() in {"[]", ""}:
            return keys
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


def clean_model(raw: str) -> str:
    model = (raw or "").strip()
    if not MODEL_ID.match(model) or ".." in model:
        raise RuntimeError("Kies een modelnaam uit de lijst, of plak een Hugging Face-link.")
    return model


def start_download(role: str) -> dict[str, Any]:
    job_id = f"{role}-{int(time.time())}"
    _jobs[job_id] = {"id": job_id, "role": role, "state": "bezig", "detail": "Download gestart."}
    threading.Thread(target=lambda: asyncio.run(_download_job(job_id, role)), daemon=True).start()
    return _jobs[job_id]


def start_model_download(model: str) -> dict[str, Any]:
    model = clean_model(model)
    job_id = f"model-{int(time.time())}"
    _jobs[job_id] = {"id": job_id, "model": model, "state": "bezig", "detail": "Download gestart."}
    threading.Thread(target=lambda: asyncio.run(_download_model_job(job_id, model)), daemon=True).start()
    return _jobs[job_id]


async def _download_model_job(job_id: str, model: str) -> None:
    args = ["get", model, "-y"]
    if os.uname().machine == "arm64":
        args.append("--mlx")
    code, text = await _run(args, timeout=60 * 60)
    if code != 0:
        _jobs[job_id] = {"id": job_id, "model": model, "state": "fout", "detail": text[-500:] or "Download mislukt."}
        return
    loaded_now = await load_model(model)
    _jobs[job_id] = {
        "id": job_id,
        "model": model,
        "state": "klaar" if loaded_now.get("ok") else "fout",
        "detail": loaded_now.get("detail") or text[-300:],
    }


async def load_model(model: str) -> dict[str, Any]:
    model = clean_model(model)
    await start_server()
    names = await downloaded()
    if not _has_model(names, model):
        return {"ok": False, "detail": f"{model} is nog niet gedownload.", "need_download": True}
    if not recommend()["load_both"]:
        await _run(["unload", "--all"], timeout=20)
        _loaded.clear()
    ident = re.sub(r"[^A-Za-z0-9._-]+", "-", model.split("/")[-1])[:40] or "model"
    code, text = await _run(["load", model, "--gpu", "max", "--identifier", ident, "-y"], timeout=180)
    if code != 0:
        return {"ok": False, "detail": text or "Laden lukte niet."}
    _loaded[ident] = model
    from app import providers

    providers.clear_catalog_cache()
    return {"ok": True, "detail": f"{model} geladen.", "identifier": ident}


async def unload_model(model: str) -> dict[str, Any]:
    model = clean_model(model)
    code, text = await _run(["unload", model], timeout=30)
    if code != 0:
        return {"ok": False, "detail": text or "Uit het geheugen halen lukte niet."}
    for key, value in list(_loaded.items()):
        if model in {key, value} or model.split("/")[-1] in value:
            _loaded.pop(key, None)
    from app import providers

    providers.clear_catalog_cache()
    return {"ok": True, "detail": f"{model} is uit het geheugen."}


async def _download_job(job_id: str, role: str) -> None:
    rec = recommend()
    target = rec["code"] if role == "code" else rec["chat"]
    args = ["get", target["download"], "-y"]
    if os.uname().machine == "arm64":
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
    memory = float(rec.get("memory_gb") or 0)
    library = []
    seen = set()
    for item in catalog_models():
        seen.add(item["id"])
        library.append(
            {
                **item,
                "fits": memory > float(item["from_gb"]) if item["from_gb"] else True,
                "recommended": item["id"] in {rec["chat"]["model"], rec["code"]["model"]},
                "downloaded": _has_model(names, item["id"]),
                "loaded": _has_model(live, item["id"]),
            }
        )
    for name in names:
        if any(_has_model([name], item["id"]) for item in library):
            continue
        library.append(
            {
                "id": name,
                "label": name.split("/")[-1],
                "role": "eigen",
                "from_gb": 0,
                "fits": True,
                "recommended": False,
                "downloaded": True,
                "loaded": _has_model(live, name),
            }
        )
    return {
        "runtime": runtime,
        "server": await server_online(),
        "recommend": rec,
        "downloaded": names,
        "loaded": live,
        "library": library,
        "chat_ready": _has_model(names, rec["chat"]["model"]),
        "code_ready": _has_model(names, rec["code"]["model"]),
        "jobs": list(_jobs.values())[-6:],
    }
