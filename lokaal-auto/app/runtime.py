"""Lokale modellen downloaden, laden en de server starten via de LM Studio-runtime."""

from __future__ import annotations

import asyncio
import json
import os
import re
import shutil
import threading
import time
from pathlib import Path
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
    found = shutil.which("lms")
    if found or os.environ.get("LOKAAL_AUTO_HOME", "").strip() or os.environ.get("PYTEST_CURRENT_TEST"):
        return found
    for candidate in (
        Path.home() / ".lmstudio" / "bin" / "lms",
        Path("/Applications/LM Studio.app/Contents/Resources/app/.webpack/lms"),
    ):
        if candidate.is_file():
            return str(candidate)
    return None


async def _run(args: list[str], timeout: float = 30) -> tuple[int, str]:
    binary = lms_bin()
    if not binary:
        return 127, "De lokale modelruntime ontbreekt. Installeer LM Studio één keer, daarna doet VIT AI system de rest."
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


def _usable_downloads(names: list[str]) -> list[str]:
    return [name for name in names if "embed" not in name.lower()]


def _pick_download(names: list[str], wanted: str, role: str) -> str:
    if _has_model(names, wanted):
        return wanted
    usable = _usable_downloads(names)
    if role == "code":
        coded = [name for name in usable if any(tag in name.lower() for tag in ("code", "coder", "qwen"))]
        if coded:
            return coded[0]
    return usable[0] if usable else ""


async def load_role(role: str) -> dict[str, Any]:
    rec = recommend()
    target = rec["code"] if role == "code" else rec["chat"]
    await start_server()
    names = await downloaded()
    chosen = _pick_download(names, target["model"], role)
    if not chosen:
        return {"ok": False, "detail": f"{target['label']} is nog niet gedownload.", "need_download": True}
    target = {**target, "model": chosen, "label": chosen.split("/")[-1]}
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
    if _pick_download(names, rec["chat"]["model"], "chat"):
        await load_role("chat")
    if rec["load_both"] and _pick_download(names, rec["code"]["model"], "code"):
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


def start_model_download(model: str, fmt: str = "") -> dict[str, Any]:
    model = clean_model(model)
    job_id = f"model-{int(time.time())}"
    _jobs[job_id] = {"id": job_id, "model": model, "state": "bezig", "detail": "Download gestart."}
    threading.Thread(target=lambda: asyncio.run(_download_model_job(job_id, model, fmt)), daemon=True).start()
    return _jobs[job_id]


async def _download_model_job(job_id: str, model: str, fmt: str = "") -> None:
    args = ["get", model, "-y"]
    fmt = (fmt or "").strip().lower()
    if fmt == "mlx" or (not fmt and os.uname().machine == "arm64"):
        args.append("--mlx")
    elif fmt == "gguf":
        args.append("--gguf")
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


def _gpu_value(raw: str) -> str:
    value = (raw or "max").strip().lower()
    if value in {"max", "auto", "off"}:
        return value
    try:
        number = float(value)
    except ValueError as exc:
        raise RuntimeError("GPU-stand is max, auto, off of een getal van 0 tot 1.") from exc
    if number < 0 or number > 1:
        raise RuntimeError("GPU-stand is max, auto, off of een getal van 0 tot 1.")
    return str(number)


async def load_model(
    model: str,
    *,
    context_length: int = 0,
    gpu: str = "max",
    estimate_only: bool = False,
) -> dict[str, Any]:
    model = clean_model(model)
    gpu = _gpu_value(gpu)
    if not estimate_only:
        await start_server()
    names = await downloaded()
    if not _has_model(names, model):
        return {"ok": False, "detail": f"{model} is nog niet gedownload.", "need_download": True}
    if not estimate_only and not recommend()["load_both"]:
        await _run(["unload", "--all"], timeout=20)
        _loaded.clear()
    ident = re.sub(r"[^A-Za-z0-9._-]+", "-", model.split("/")[-1])[:40] or "model"
    args = ["load", model, "--gpu", gpu, "--identifier", ident, "-y"]
    if context_length:
        if context_length < 1 or context_length > 1_000_000:
            raise RuntimeError("Contextlengte moet tussen 1 en 1000000 liggen.")
        args.extend(["--context-length", str(context_length)])
    if estimate_only:
        args.append("--estimate-only")
    code, text = await _run(args, timeout=180)
    if code != 0:
        return {"ok": False, "detail": text or "Laden lukte niet."}
    if estimate_only:
        return {"ok": True, "detail": text or "Schatting klaar.", "estimate": text}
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


async def downloaded_info() -> list[dict[str, Any]]:
    code, text = await _run(["ls", "--json"], timeout=8)
    if code != 0:
        return []
    rows = []
    for item in _json_items(text):
        if not isinstance(item, dict):
            key = _model_key(item)
            if key:
                rows.append({"id": key, "label": key, "size_bytes": 0, "params": "", "arch": ""})
            continue
        key = _model_key(item)
        if not key:
            continue
        rows.append(
            {
                "id": key,
                "label": str(item.get("displayName") or item.get("display_name") or key),
                "size_bytes": int(item.get("sizeBytes") or item.get("size_bytes") or 0),
                "params": str(item.get("paramsString") or item.get("params") or ""),
                "arch": str(item.get("architecture") or item.get("arch") or ""),
                "path": str(item.get("path") or ""),
            }
        )
    return rows


async def search_models(query: str, fmt: str = "") -> list[dict[str, Any]]:
    import httpx

    query = (query or "").strip()
    if not query:
        return []
    fixture = os.environ.get("LOKAAL_AUTO_HF_SEARCH", "").strip()
    if fixture:
        data = json.loads(Path(fixture).read_text(encoding="utf-8"))
    else:
        params = {"search": query, "limit": 20, "sort": "downloads", "direction": "-1"}
        async with httpx.AsyncClient(timeout=12) as client:
            res = await client.get("https://huggingface.co/api/models", params=params)
            res.raise_for_status()
            data = res.json()
    memory = float(recommend().get("memory_gb") or 0)
    rows = []
    for item in data if isinstance(data, list) else []:
        model_id = str(item.get("id") or "")
        tags = [str(tag).lower() for tag in item.get("tags") or []]
        if fmt == "gguf" and "gguf" not in tags and "gguf" not in model_id.lower():
            continue
        if fmt == "mlx" and "mlx" not in tags and "mlx" not in model_id.lower():
            continue
        need = _guess_gb(model_id)
        rows.append(
            {
                "id": model_id,
                "downloads": int(item.get("downloads") or 0),
                "tags": tags[:6],
                "need_gb": need,
                "fits": need == 0 or memory >= need,
            }
        )
    return rows


def _guess_gb(model_id: str) -> float:
    match = re.search(r"(\d+(?:\.\d+)?)\s*[bB]\b", model_id.replace("_", "-"))
    if not match:
        return 0
    params = float(match.group(1))
    return round(params * 0.7 + 1.5, 1)


async def import_model(path: str) -> dict[str, Any]:
    source = Path(path).expanduser()
    if not source.is_file() or source.suffix.lower() not in {".gguf", ".bin", ".safetensors"}:
        raise RuntimeError("Kies een bestaand modelbestand, bijvoorbeeld een .gguf.")
    code, text = await _run(["import", str(source), "--copy", "-y"], timeout=120)
    if code != 0:
        return {"ok": False, "detail": text or "Importeren lukte niet."}
    return {"ok": True, "detail": text or f"{source.name} geïmporteerd."}


async def unload_all() -> dict[str, Any]:
    code, text = await _run(["unload", "--all"], timeout=30)
    _loaded.clear()
    from app import providers

    providers.clear_catalog_cache()
    if code != 0:
        return {"ok": False, "detail": text or "Uit het geheugen halen lukte niet."}
    return {"ok": True, "detail": "Alle modellen zijn uit het geheugen."}


async def stop_owned_or_running() -> dict[str, Any]:
    code, text = await _run(["server", "stop"], timeout=15)
    global _owned_server
    _owned_server = False
    if code != 0 and await server_online():
        return {"ok": False, "detail": text or "Server stopte niet."}
    return {"ok": True, "detail": text or "Server gestopt."}


async def runtime_list() -> dict[str, Any]:
    code, text = await _run(["runtime", "ls"], timeout=15)
    return {"ok": code == 0, "detail": text or "Geen runtime-lijst."}


async def runtime_update() -> dict[str, Any]:
    code, text = await _run(["runtime", "update"], timeout=300)
    return {"ok": code == 0, "detail": text or "Runtime bijgewerkt."}


async def server_logs() -> dict[str, Any]:
    code, text = await _run(["log", "stream"], timeout=2)
    if code not in {0, 124} and not text:
        return {"ok": False, "detail": "Geen serverlog."}
    return {"ok": True, "detail": text[-4000:] or "Nog geen logregels."}


async def compare_models(prompt: str, models: list[str]) -> list[dict[str, str]]:
    import httpx

    from app import settings as settings_mod

    url = (settings_mod.load().get("lmstudio_url") or "").rstrip("/")
    results = []
    async with httpx.AsyncClient(timeout=120) as client:
        for model in models[:3]:
            model = clean_model(model)
            try:
                res = await client.post(
                    f"{url}/chat/completions",
                    json={"model": model, "messages": [{"role": "user", "content": prompt}], "max_tokens": 400},
                )
                res.raise_for_status()
                data = res.json()
                text = (((data.get("choices") or [{}])[0]).get("message") or {}).get("content") or ""
            except Exception as exc:
                text = str(exc)
            results.append({"model": model, "text": text})
    return results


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
        "disk": await downloaded_info() if runtime else [],
        "endpoint": "http://127.0.0.1:1234/v1",
    }
