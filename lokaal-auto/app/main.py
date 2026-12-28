from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from contextlib import asynccontextmanager

from fastapi import FastAPI, File, HTTPException, Request, UploadFile
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from app import bots, engine, importer, projects, providers, runtime, settings as settings_mod, skills, store, tools
from app.netinfo import is_local, lan_urls
from app.port import APP_NAME, APP_VERSION, BUILD, server_port

WEB = Path(__file__).resolve().parent.parent / "web"

@asynccontextmanager
async def lifespan(_app: FastAPI):
    import asyncio

    asyncio.create_task(runtime.warm())
    asyncio.create_task(_run_due_tasks())
    try:
        await asyncio.to_thread(importer.link_imported_chats)
    except Exception:
        pass
    yield
    await runtime.stop_server()
    from app import bouw

    bouw.stop_preview()


async def _run_due_tasks():
    import asyncio

    from app import tasks

    while True:
        await asyncio.sleep(20)
        for task in tasks.due_tasks():
            chat = store.create_chat(title=str(task.get("text") or "Taak")[:48])
            try:
                async for _event in engine.answer_turn(
                    chat["id"],
                    str(task.get("text") or ""),
                    work_mode="plan",
                    draft_only=True,
                ):
                    pass
            except Exception:
                pass
            tasks.mark_ran(str(task.get("id") or ""), chat["id"])


app = FastAPI(title="VIT AI system", version=APP_VERSION, lifespan=lifespan)
app.mount("/static", StaticFiles(directory=WEB / "static"), name="static")


class AttachmentIn(BaseModel):
    name: str = "bestand"
    text: str = ""
    path: str = ""


class ImageIn(BaseModel):
    prompt: str = Field(min_length=1)


class FileIn(BaseModel):
    path: str
    content: str = ""


class ChatIn(BaseModel):
    text: str = Field(min_length=1)
    model: str | None = "auto"
    attachments: list[AttachmentIn] = []
    work_mode: str | None = "agent"
    allow_changes: bool = False
    customer: bool = False
    task: str | None = None
    research: bool = False
    thinking: bool = False
    style: str | None = None
    study: bool = False
    replay: bool = False
    deepsearch: bool = False
    together: bool = False
    live_search: bool = False
    tone: str | None = None
    companion: str | None = None
    scope_files: bool = True
    choice: bool = False


class ChatCreateIn(BaseModel):
    project_id: str = ""
    style: str = "gewoon"
    incognito: bool = False


class ChatPatchIn(BaseModel):
    title: str | None = None
    project_id: str | None = None
    style: str | None = None
    model: str | None = None
    work_mode: str | None = None
    permission: str | None = None
    thinking: bool | None = None
    study: bool | None = None
    personalized: bool | None = None
    archived: bool | None = None
    pinned: bool | None = None
    rules: str | None = None
    goal: str | None = None


class ProjectIn(BaseModel):
    id: str | None = None
    name: str = "Project"
    instructions: str = ""
    files: list[AttachmentIn] = []
    memory_mode: str = "default"
    brand_name: str | None = None
    brand_color: str | None = None
    brand_ink: str | None = None
    brand_font: str | None = None
    brand_tone: str | None = None
    customer: bool | None = None
    dossier: dict[str, Any] | None = None


class MemoryIn(BaseModel):
    text: str = ""


class LocalIn(BaseModel):
    role: str = "chat"
    model: str = ""
    context_length: int = 0
    gpu: str = "max"
    estimate_only: bool = False
    format: str = ""
    path: str = ""
    prompt: str = ""
    models: list[str] = []


class BotIn(BaseModel):
    name: str = "Bot"
    instruction: str = ""
    id: str | None = None


class TeamIn(BaseModel):
    name: str = "Team"
    members: list[str] = []
    id: str | None = None


class RunIn(BaseModel):
    text: str = Field(min_length=1)


class ImportIn(BaseModel):
    sources: list[str] | None = None


class SkillIn(BaseModel):
    enabled: bool = True


class SettingsIn(BaseModel):
    lmstudio_url: str | None = None
    quality_review: bool | None = None
    lan_enabled: bool | None = None
    pin: str | None = None
    use_cli: dict[str, bool] | None = None
    workspace: str | None = None
    instructions: str | None = None
    custom_style: str | None = None
    servicehub_url: str | None = None
    servicehub_token_file: str | None = None
    servicehub_employee: str | None = None
    servicehub_persona: str | None = None
    servicehub_auto_send: bool | None = None


class AccountIn(BaseModel):
    provider: str
    label: str = ""
    api_key: str = ""
    base_url: str = ""


class SubscriptionIn(BaseModel):
    provider: str
    label: str = ""


class LoginIn(BaseModel):
    pin: str


def _client_host(request: Request) -> str:
    if request.client and request.client.host:
        return request.client.host
    return ""


def _authorized(request: Request) -> bool:
    if is_local(_client_host(request)):
        return True
    cfg = settings_mod.load()
    if not cfg.get("lan_enabled"):
        return False
    cookie = request.cookies.get("la_pin") or ""
    header = request.headers.get("x-lokaal-pin") or ""
    return settings_mod.pin_ok(cookie) or settings_mod.pin_ok(header)


@app.middleware("http")
async def gate(request: Request, call_next):
    path = request.url.path
    if path.startswith("/static"):
        response = await call_next(request)
        response.headers["Cache-Control"] = "no-cache"
        return response
    if path in {"/", "/api/login", "/api/health"}:
        return await call_next(request)
    if _authorized(request):
        return await call_next(request)
    cfg = settings_mod.load()
    if not is_local(_client_host(request)) and not cfg.get("lan_enabled"):
        return JSONResponse({"error": "Telefoontoegang staat uit."}, status_code=403)
    return JSONResponse({"error": "Pincode nodig."}, status_code=401)


def _page(name: str) -> HTMLResponse:
    import re

    html = (WEB / name).read_text(encoding="utf-8")
    html = re.sub(r'(/static/[\w.-]+)(\?v=[\w.-]+)?"', rf'\1?v={BUILD}"', html)
    return HTMLResponse(html, headers={"Cache-Control": "no-store"})


@app.get("/")
async def index():
    return _page("index.html")


@app.get("/venster")
async def venster():
    return _page("venster.html")


@app.get("/ontwerp/{design_id}/index.html")
async def ontwerp_preview(design_id: str):
    from app import ontwerp

    try:
        return FileResponse(ontwerp.file_path(design_id), media_type="text/html")
    except RuntimeError as exc:
        raise HTTPException(404, str(exc)) from exc


@app.get("/api/health")
async def health():
    return {"ok": True, "name": APP_NAME, "version": APP_VERSION, "build": BUILD}


@app.post("/api/login")
async def login(body: LoginIn):
    if not settings_mod.pin_ok(body.pin.strip()):
        raise HTTPException(401, "Pincode klopt niet.")
    response = JSONResponse({"ok": True})
    response.set_cookie("la_pin", body.pin.strip(), httponly=True, samesite="lax", max_age=60 * 60 * 24 * 30)
    return response


@app.get("/api/status")
async def status(request: Request):
    cfg = settings_mod.load()
    online, models, detail = await providers.lmstudio_models(cfg.get("lmstudio_url") or "")
    catalog = await providers.catalog()
    return {
        "lmstudio": {"online": online, "detail": detail, "models": models},
        "cli": providers.cli_status(),
        "accounts": settings_mod.public_settings()["accounts"],
        "subscriptions": settings_mod.public_settings()["subscriptions"],
        "models": catalog,
        "lan": {
            "enabled": bool(cfg.get("lan_enabled")),
            "urls": lan_urls(server_port()) if cfg.get("lan_enabled") else [],
            "local": is_local(_client_host(request)),
        },
        "quality_review": bool(cfg.get("quality_review")),
    }


@app.get("/api/settings")
async def get_settings():
    data = settings_mod.public_settings()
    data["lan_urls"] = lan_urls(server_port()) if data["lan_enabled"] else []
    return data


@app.post("/api/settings")
async def post_settings(body: SettingsIn):
    payload = {k: v for k, v in body.model_dump().items() if v is not None}
    try:
        data = settings_mod.update_settings(payload)
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from exc
    providers.clear_catalog_cache()
    data["lan_urls"] = lan_urls(server_port()) if data["lan_enabled"] else []
    return data


class ThemeIn(BaseModel):
    theme: str


@app.get("/api/theme")
async def get_theme():
    return {"theme": settings_mod.theme_of(settings_mod.load())}


@app.post("/api/theme")
async def post_theme(body: ThemeIn):
    try:
        return {"theme": settings_mod.set_theme(body.theme)}
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from exc


class StartIn(BaseModel):
    theme: str | None = None
    workspace: str | None = None
    model: str | None = None
    style: str | None = None
    work_mode: str | None = None
    preview: str | None = None
    view: str | None = None
    instructions: str | None = None
    custom_style: str | None = None
    use_cli: dict[str, bool] | None = None
    done: bool | None = None


@app.get("/api/start")
async def get_start():
    from app import start

    return start.current()


@app.post("/api/start")
async def post_start(body: StartIn):
    from app import start

    try:
        saved = start.save(body.model_dump(exclude_none=True))
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from exc
    if body.use_cli is not None:
        providers.clear_catalog_cache()
    return saved


class FolderIn(BaseModel):
    start: str = ""
    prompt: str = "Kies een map"


@app.post("/api/folder")
async def choose_folder(body: FolderIn, request: Request):
    import asyncio

    from app import start

    if not is_local(_client_host(request)):
        raise HTTPException(403, "De mapkiezer werkt alleen op de Mac zelf.")
    try:
        path = await asyncio.to_thread(start.pick_folder, body.start, body.prompt)
    except RuntimeError as exc:
        raise HTTPException(400, str(exc)) from exc
    return {"path": path}


class StartLoginIn(BaseModel):
    name: str


@app.post("/api/start/login")
async def start_login(body: StartLoginIn, request: Request):
    import asyncio

    from app import start

    if not is_local(_client_host(request)):
        raise HTTPException(403, "Inloggen kan alleen op de Mac zelf.")
    try:
        command = await asyncio.to_thread(start.open_login, body.name)
    except (ValueError, RuntimeError) as exc:
        raise HTTPException(400, str(exc)) from exc
    return {"ok": True, "command": command}


@app.post("/api/start/logins")
async def start_logins():
    import asyncio

    from app import start

    before = dict(providers._cli_cache["items"] or {})
    cli = await asyncio.to_thread(providers.cli_status, True)
    changed = {k: v.get("available") for k, v in before.items()} != {k: v.get("available") for k, v in cli.items()}
    has_local = any(item.get("local") for item in providers._models_cache["items"])
    models = await providers.catalog(force=changed or not has_local)
    return {
        "cli": cli,
        "models": models,
        "local_runtime": bool(runtime.lms_bin()),
        "connections": await asyncio.to_thread(start.connections),
    }


@app.post("/api/accounts")
async def post_account(body: AccountIn):
    try:
        account = settings_mod.add_account(body.model_dump())
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from exc
    providers.clear_catalog_cache()
    return account


@app.delete("/api/accounts/{account_id}")
async def remove_account(account_id: str):
    settings_mod.delete_account(account_id)
    providers.clear_catalog_cache()
    return {"ok": True}


@app.post("/api/subscriptions")
async def post_subscription(body: SubscriptionIn):
    try:
        item = settings_mod.add_subscription(body.model_dump())
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from exc
    providers.clear_catalog_cache()
    return item


@app.delete("/api/subscriptions/{sub_id}")
async def remove_subscription(sub_id: str):
    settings_mod.delete_subscription(sub_id)
    providers.clear_catalog_cache()
    return {"ok": True}


@app.get("/api/chats")
async def chats(q: str = "", project: str = ""):
    return {"chats": store.list_chats(query=q, project_id=project)}


@app.post("/api/chats")
async def new_chat(body: ChatCreateIn | None = None):
    from app import start

    body = body or ChatCreateIn()
    style = body.style if "style" in body.model_fields_set else (start.current()["style"] or body.style)
    chat = store.create_chat(project_id=body.project_id, style=style, incognito=body.incognito)
    if start.apply_to_chat(chat):
        store.save_chat(chat)
    return chat


@app.patch("/api/chats/{chat_id}")
async def patch_chat(chat_id: str, body: ChatPatchIn):
    chat = store.get_chat(chat_id)
    if not chat:
        raise HTTPException(404, "Chat niet gevonden.")
    data = body.model_dump(exclude_none=True)
    if data.get("style") and data["style"] not in {"gewoon", "kort", "uitleg", "formeel", "eigen"}:
        raise HTTPException(400, "Onbekende stijl.")
    if data.get("permission") and data["permission"] not in {"vragen", "plan", "wijzigingen"}:
        raise HTTPException(400, "Onbekende rechten.")
    chat.update(data)
    return store.save_chat(chat)


@app.get("/api/chats/{chat_id}")
async def read_chat(chat_id: str):
    chat = store.get_chat(chat_id)
    if not chat:
        raise HTTPException(404, "Chat niet gevonden.")
    return chat


@app.delete("/api/chats/{chat_id}")
async def drop_chat(chat_id: str):
    store.delete_chat(chat_id)
    return {"ok": True}


@app.post("/api/chats/{chat_id}/messages")
async def send_message(chat_id: str, body: ChatIn):
    if not store.get_chat(chat_id):
        raise HTTPException(404, "Chat niet gevonden.")

    async def events():
        try:
            packed = [item.model_dump() for item in body.attachments]
            async for event in engine.answer_turn(
                chat_id,
                body.text,
                body.model,
                packed,
                body.work_mode,
                body.allow_changes,
                body.customer,
                body.task,
                body.research,
                body.thinking,
                body.style,
                body.study,
                body.replay,
                body.deepsearch,
                body.together,
                body.live_search,
                body.tone,
                body.companion,
                body.scope_files,
                body.choice,
            ):
                yield f"data: {json.dumps(event, ensure_ascii=False)}\n\n"
        except Exception as exc:
            yield f"data: {json.dumps({'type': 'error', 'text': str(exc)}, ensure_ascii=False)}\n\n"

    return StreamingResponse(events(), media_type="text/event-stream")


@app.post("/api/route")
async def preview_route(body: ChatIn):
    from app import router

    models = await providers.catalog()
    try:
        decision = router.plan(body.text, models, None, body.model)
    except RuntimeError as exc:
        raise HTTPException(400, str(exc)) from exc
    model = decision["model"]
    return {
        "intent": decision["intent"],
        "reason": decision["reason"],
        "model": model.get("label"),
        "model_id": model.get("id"),
    }


@app.get("/api/local")
async def local_status():
    return await runtime.snapshot()


@app.post("/api/local/prepare")
async def local_prepare():
    await runtime.warm()
    return await runtime.snapshot()


@app.post("/api/local/download")
async def local_download(body: LocalIn):
    if body.model.strip():
        try:
            return runtime.start_model_download(body.model, body.format)
        except RuntimeError as exc:
            raise HTTPException(400, str(exc)) from exc
    role = "code" if body.role == "code" else "chat"
    return runtime.start_download(role)


@app.post("/api/local/load")
async def local_load(body: LocalIn):
    try:
        result = await runtime.load_model(
            body.model,
            context_length=body.context_length,
            gpu=body.gpu or "max",
            estimate_only=body.estimate_only,
        )
    except RuntimeError as exc:
        raise HTTPException(400, str(exc)) from exc
    if not result.get("ok"):
        raise HTTPException(400, result.get("detail") or "Laden lukte niet.")
    return result


@app.get("/api/local/search")
async def local_search(q: str = "", format: str = ""):
    try:
        return {"models": await runtime.search_models(q, format)}
    except Exception as exc:
        raise HTTPException(400, f"Zoeken lukte niet: {exc}") from exc


@app.post("/api/local/import")
async def local_import(body: LocalIn):
    try:
        result = await runtime.import_model(body.path)
    except RuntimeError as exc:
        raise HTTPException(400, str(exc)) from exc
    if not result.get("ok"):
        raise HTTPException(400, result.get("detail") or "Importeren lukte niet.")
    return result


@app.post("/api/local/unload-all")
async def local_unload_all():
    result = await runtime.unload_all()
    if not result.get("ok"):
        raise HTTPException(400, result.get("detail") or "Uit het geheugen halen lukte niet.")
    return result


@app.post("/api/local/server")
async def local_server(body: LocalIn):
    if body.role == "stop":
        return await runtime.stop_owned_or_running()
    return await runtime.start_server()


@app.get("/api/local/runtime")
async def local_runtime():
    return await runtime.runtime_list()


@app.post("/api/local/runtime/update")
async def local_runtime_update():
    return await runtime.runtime_update()


@app.get("/api/local/logs")
async def local_logs():
    return await runtime.server_logs()


@app.post("/api/local/compare")
async def local_compare(body: LocalIn):
    if not body.prompt.strip() or len(body.models) < 2:
        raise HTTPException(400, "Kies twee modellen en een vraag.")
    try:
        return {"results": await runtime.compare_models(body.prompt, body.models)}
    except RuntimeError as exc:
        raise HTTPException(400, str(exc)) from exc


@app.post("/api/local/unload")
async def local_unload(body: LocalIn):
    try:
        result = await runtime.unload_model(body.model)
    except RuntimeError as exc:
        raise HTTPException(400, str(exc)) from exc
    if not result.get("ok"):
        raise HTTPException(400, result.get("detail") or "Uit het geheugen halen lukte niet.")
    return result


@app.get("/api/local/jobs/{job_id}")
async def local_job(job_id: str):
    job = runtime.job(job_id)
    if not job:
        raise HTTPException(404, "Download niet gevonden.")
    return job


@app.get("/api/bots")
async def get_bots():
    return bots.list_all()


@app.post("/api/bots")
async def post_bot(body: BotIn):
    return bots.save_bot(body.model_dump())


@app.post("/api/teams")
async def post_team(body: TeamIn):
    return bots.save_team(body.model_dump())


@app.post("/api/bots/{bot_id}/run")
async def run_bot(bot_id: str, body: RunIn):
    async def events():
        try:
            async for event in bots.run_bot(bot_id, body.text):
                yield f"data: {json.dumps(event, ensure_ascii=False)}\n\n"
        except Exception as exc:
            yield f"data: {json.dumps({'type': 'error', 'text': str(exc)}, ensure_ascii=False)}\n\n"

    return StreamingResponse(events(), media_type="text/event-stream")


@app.post("/api/teams/{team_id}/run")
async def run_team(team_id: str, body: RunIn):
    async def events():
        try:
            async for event in bots.run_team(team_id, body.text):
                yield f"data: {json.dumps(event, ensure_ascii=False)}\n\n"
        except Exception as exc:
            yield f"data: {json.dumps({'type': 'error', 'text': str(exc)}, ensure_ascii=False)}\n\n"

    return StreamingResponse(events(), media_type="text/event-stream")


@app.post("/api/preview")
async def preview_send(body: ChatIn):
    from app.privacy import prepare

    text = body.text
    for item in body.attachments:
        if item.text:
            text += "\n" + item.text
    cleaned, report = prepare([{"role": "user", "content": text}])
    return {
        "preview": cleaned[0]["content"],
        "scrambled": report.get("redacted") or [],
        "needs_approval": bool(report.get("redacted")),
    }


@app.get("/api/audit")
async def audit_log():
    from app.audit import recent

    return {"items": recent()}


@app.post("/api/uploads")
async def upload_file(file: UploadFile = File(...)):
    from app.uploads import save_upload

    data = await file.read()
    if len(data) > 8_000_000:
        raise HTTPException(400, "Bestand is groter dan 8 MB.")
    return save_upload(file.filename or "bestand", data)


@app.post("/api/video")
async def create_video(body: ImageIn):
    from app.beeld import make_video

    try:
        return await make_video(body.prompt)
    except RuntimeError as exc:
        raise HTTPException(400, str(exc)) from exc


@app.get("/api/videos/{name}")
async def read_video(name: str):
    from app.paths import home

    path = home() / "videos" / Path(name).name
    if not path.is_file():
        raise HTTPException(404, "Filmpje niet gevonden.")
    return FileResponse(path)


@app.get("/api/companions")
async def get_companions():
    from app.companions import list_companions

    return {"companions": list_companions()}


class SkillSaveIn(BaseModel):
    name: str = Field(min_length=1)
    body: str = Field(min_length=1)


@app.post("/api/skills/save")
async def save_skill(body: SkillSaveIn):
    try:
        return skills.save_local(body.name, body.body)
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from exc


@app.post("/api/diagram")
async def create_diagram(body: ImageIn):
    from app.beeld import make_diagram

    try:
        return make_diagram(body.prompt)
    except RuntimeError as exc:
        raise HTTPException(400, str(exc)) from exc


@app.get("/api/chats/{chat_id}/context")
async def chat_context(chat_id: str):
    chat = store.get_chat(chat_id)
    if not chat:
        raise HTTPException(404, "Chat niet gevonden.")
    messages = chat.get("messages") or []
    chars = sum(len(str(msg.get("content") or "")) for msg in messages)
    pack_chars = len(str(chat.get("last_pack") or ""))
    chars += pack_chars
    project = projects.get_project(str(chat.get("project_id") or ""))
    carried = []
    if project:
        carried.append("Project " + str(project.get("name") or ""))
        if project.get("instructions"):
            carried.append("Projectinstructies")
        for item in project.get("files") or []:
            carried.append("Bestand " + str(item.get("name") or "bestand"))
        if project.get("brand_name") or project.get("brand_color"):
            carried.append("Huisstijl")
        carried.append("Geheugen: " + ("alleen dit project" if project.get("memory_mode") == "project" else "gewoon"))
    if chat.get("rules"):
        carried.append("Afspraken van dit gesprek")
    if chat.get("brief"):
        carried.append("Vastgelegde punten uit eerdere beurten")
    carried_text = str(chat.get("last_pack") or "")
    if not carried_text:
        parts = []
        if chat.get("rules"):
            parts.append("Afspraken van dit gesprek:\n" + str(chat.get("rules")))
        if chat.get("brief"):
            parts.append("Vastgelegd:\n" + str(chat.get("brief")))
        if project:
            parts.append(projects.prompt_block(str(project.get("id") or "")))
        carried_text = "\n\n".join(part for part in parts if part)
    return {
        "messages": len(messages),
        "chars": chars,
        "full": min(100, int(chars / 120)),
        "carried": carried,
        "rules": chat.get("rules") or "",
        "resume": chat.get("resume") or "",
        "resume_partial": chat.get("resume_partial") or "",
        "brief": chat.get("brief") or "",
        "carried_text": carried_text[:4000],
    }


@app.post("/api/image")
async def create_image(body: ImageIn):
    from app.beeld import make_image

    try:
        return await make_image(body.prompt)
    except RuntimeError as exc:
        raise HTTPException(400, str(exc)) from exc


@app.get("/api/images/{name}")
async def read_image(name: str):
    from app.paths import home

    path = home() / "images" / Path(name).name
    if not path.is_file():
        raise HTTPException(404, "Beeld niet gevonden.")
    return FileResponse(path)


def _workspace() -> Path:
    from app.tools import workspace_root

    raw = (settings_mod.load().get("workspace") or "").strip()
    try:
        return workspace_root(raw)
    except RuntimeError as exc:
        raise HTTPException(400, str(exc)) from exc


@app.get("/api/file")
async def read_workspace_file(path: str):
    from app.tools import _inside

    try:
        target = _inside(_workspace(), path)
    except RuntimeError as exc:
        raise HTTPException(400, str(exc)) from exc
    if not target.is_file():
        raise HTTPException(404, "Bestand niet gevonden.")
    return {"path": path, "content": target.read_text(encoding="utf-8", errors="replace")[:200000]}


@app.post("/api/file")
async def write_workspace_file(body: FileIn):
    from app.tools import _inside

    try:
        target = _inside(_workspace(), body.path)
    except RuntimeError as exc:
        raise HTTPException(400, str(exc)) from exc
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(body.content, encoding="utf-8")
    return {"ok": True, "path": body.path}


@app.get("/api/files")
async def workspace_files():
    workspace = (settings_mod.load().get("workspace") or "").strip()
    if not workspace:
        return {"files": []}
    root = Path(workspace).expanduser()
    if not root.is_dir():
        return {"files": []}
    files = []
    for path in root.rglob("*"):
        if path.is_file() and ".git" not in path.parts:
            files.append(str(path.relative_to(root)))
        if len(files) >= 200:
            break
    return {"files": files}


@app.get("/api/import/preview")
async def import_preview():
    return importer.preview()


@app.post("/api/import")
async def import_run(body: ImportIn):
    return importer.run_import(body.sources)


@app.get("/api/skills")
async def get_skills():
    return skills.public()


@app.post("/api/skills/adopt")
async def adopt_skills():
    return skills.adopt()


@app.post("/api/skills/{skill_id}")
async def toggle_skill(skill_id: str, body: SkillIn):
    return skills.set_enabled(skill_id, body.enabled)


@app.get("/api/projects")
async def get_projects():
    counts = store.project_chat_counts()
    items = []
    for item in projects.list_projects():
        row = dict(item)
        row["chat_count"] = int(counts.get(str(item.get("id") or ""), 0))
        items.append(row)
    return {"projects": items}


class LeadIn(BaseModel):
    goal: str = Field(min_length=1)
    allow_changes: bool = False


@app.post("/api/projects/{project_id}/lead")
async def lead_project(project_id: str, body: LeadIn):
    from app import lead

    if not projects.get_project(project_id):
        raise HTTPException(404, "Project niet gevonden.")

    async def events():
        try:
            async for event in lead.run_project(project_id, body.goal, allow_changes=body.allow_changes):
                yield f"data: {json.dumps(event, ensure_ascii=False)}\n\n"
        except Exception as exc:
            yield f"data: {json.dumps({'type': 'error', 'text': str(exc)}, ensure_ascii=False)}\n\n"

    return StreamingResponse(events(), media_type="text/event-stream")


@app.post("/api/projects/{project_id}/lead/stop")
async def stop_lead(project_id: str):
    from app import lead

    if not projects.get_project(project_id):
        raise HTTPException(404, "Project niet gevonden.")
    lead.request_stop(project_id)
    return {"ok": True, "status": "gestopt"}


@app.post("/api/projects")
async def save_project(body: ProjectIn):
    payload = body.model_dump()
    payload["files"] = [{"name": item.name, "text": item.text} for item in body.files]
    return projects.save_project(payload)


@app.delete("/api/projects/{project_id}")
async def drop_project(project_id: str):
    projects.delete_project(project_id)
    return {"ok": True}


@app.get("/api/adapt")
async def get_adapt():
    from app import adapt

    return {"text": adapt.text()}


@app.post("/api/adapt")
async def save_adapt(body: MemoryIn):
    from app import adapt

    return {"text": adapt.write(body.text)}


@app.get("/api/memory")
async def get_memory():
    return {"text": tools.memory_text()}


@app.post("/api/memory")
async def save_memory(body: MemoryIn):
    tools.memory_write(body.text)
    return {"text": tools.memory_text()}


@app.get("/api/commands")
async def command_help():
    from app.commands import help_text

    return {"help": help_text()}


class EditIn(BaseModel):
    message_id: str
    text: str = Field(min_length=1)


class FeedbackIn(BaseModel):
    message_id: str
    vote: str


class TaskIn(BaseModel):
    text: str = Field(min_length=1)
    minutes: int = 30
    repeat: bool = False


@app.post("/api/chats/{chat_id}/edit")
async def edit_message(chat_id: str, body: EditIn):
    chat = store.get_chat(chat_id)
    if not chat:
        raise HTTPException(404, "Chat niet gevonden.")
    messages = list(chat.get("messages") or [])
    kept = []
    found = False
    for msg in messages:
        if msg.get("id") == body.message_id and msg.get("role") == "user":
            msg = {**msg, "content": body.text.strip()}
            kept.append(msg)
            found = True
            break
        kept.append(msg)
    if not found:
        raise HTTPException(404, "Bericht niet gevonden.")
    chat["messages"] = kept
    store.save_chat(chat)
    return {"chat": chat, "text": body.text.strip()}


@app.post("/api/chats/{chat_id}/regenerate")
async def regenerate(chat_id: str):
    chat = store.get_chat(chat_id)
    if not chat:
        raise HTTPException(404, "Chat niet gevonden.")
    messages = list(chat.get("messages") or [])
    if messages and messages[-1].get("role") == "assistant":
        messages.pop()
    chat["messages"] = messages
    store.save_chat(chat)
    last_user = next((msg.get("content") or "" for msg in reversed(messages) if msg.get("role") == "user"), "")
    if not last_user:
        raise HTTPException(400, "Er is nog geen vraag om opnieuw te beantwoorden.")

    async def events():
        try:
            async for event in engine.answer_turn(chat_id, last_user, replay=True):
                yield f"data: {json.dumps(event, ensure_ascii=False)}\n\n"
        except Exception as exc:
            yield f"data: {json.dumps({'type': 'error', 'text': str(exc)}, ensure_ascii=False)}\n\n"

    return StreamingResponse(events(), media_type="text/event-stream")


@app.post("/api/chats/{chat_id}/feedback")
async def feedback(chat_id: str, body: FeedbackIn):
    chat = store.get_chat(chat_id)
    if not chat:
        raise HTTPException(404, "Chat niet gevonden.")
    if body.vote not in {"up", "down"}:
        raise HTTPException(400, "Kies goed of niet goed.")
    for msg in chat.get("messages") or []:
        if msg.get("id") == body.message_id:
            msg["vote"] = body.vote
    store.save_chat(chat)
    return {"ok": True}


@app.post("/api/chats/{chat_id}/keep")
async def keep_chat(chat_id: str):
    chat = store.get_chat(chat_id)
    if not chat:
        raise HTTPException(404, "Chat niet gevonden.")
    chat["incognito"] = False
    chat["archived"] = False
    return store.save_chat(chat)


@app.get("/api/library")
async def library():
    from app.paths import home

    items = []
    for folder, kind in (("uploads", "bijlage"), ("images", "beeld")):
        path = home() / folder
        if not path.is_dir():
            continue
        for file in sorted(path.iterdir(), key=lambda item: item.stat().st_mtime, reverse=True)[:40]:
            if file.is_file():
                items.append({"name": file.name, "kind": kind})
    return {"items": items}


@app.get("/api/tasks")
async def get_tasks():
    from app import tasks

    return {"tasks": tasks.list_tasks()}


@app.post("/api/tasks")
async def post_task(body: TaskIn):
    from app import tasks

    try:
        return tasks.save_task(body.model_dump())
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from exc


@app.delete("/api/tasks/{task_id}")
async def drop_task(task_id: str):
    from app import tasks

    tasks.delete_task(task_id)
    return {"ok": True}


def _bouw_root() -> str:
    raw = (settings_mod.load().get("workspace") or "").strip()
    if not raw:
        raise HTTPException(400, "Kies eerst een werkmap.")
    return raw


class BouwIn(BaseModel):
    kind: str = ""
    name: str = ""
    text: str = ""
    path: str = ""
    width: int = 1280
    confirm: bool = False
    database: str = ""
    table: str = ""
    html: str = ""
    query: str = ""
    project_id: str = ""


@app.get("/api/bouw")
async def bouw_state():
    from app import bouw

    workspace = (settings_mod.load().get("workspace") or "").strip()
    state = {"preview": bouw.preview_status(), "terminal": bouw.terminal(), "parts": bouw.list_parts()}
    if workspace:
        try:
            state["git"] = bouw.git_status(workspace)
            state["databases"] = bouw.databases(workspace)
            state["env"] = bouw.env_keys(workspace)
            state["changes"] = bouw.changes(workspace)
        except RuntimeError as exc:
            state["error"] = str(exc)
    return state


@app.post("/api/bouw/preview")
async def bouw_preview(body: BouwIn):
    from app import bouw

    try:
        if body.kind == "stop":
            return bouw.stop_preview()
        return bouw.start_preview(_bouw_root())
    except RuntimeError as exc:
        raise HTTPException(400, str(exc)) from exc


@app.post("/api/bouw/screenshot")
async def bouw_screenshot(body: BouwIn):
    from app import bouw

    try:
        return bouw.screenshot(_bouw_root(), 390 if body.width <= 430 else 1280)
    except RuntimeError as exc:
        raise HTTPException(400, str(exc)) from exc


@app.get("/api/bouw/shot/{name}")
async def bouw_shot(name: str):
    from app import bouw

    try:
        return FileResponse(bouw.shot_path(name))
    except RuntimeError as exc:
        raise HTTPException(404, str(exc)) from exc


@app.post("/api/bouw/changes")
async def bouw_changes(body: BouwIn):
    from app import bouw

    try:
        if body.kind == "revert":
            return bouw.revert(_bouw_root(), body.name, body.path)
        if body.kind == "keep":
            return bouw.keep(body.name)
        return bouw.changes(_bouw_root(), body.name)
    except RuntimeError as exc:
        raise HTTPException(400, str(exc)) from exc


@app.post("/api/bouw/git")
async def bouw_git(body: BouwIn):
    from app import bouw

    try:
        if body.kind == "init":
            return bouw.git_init(_bouw_root())
        if body.kind == "branch":
            return bouw.git_branch(_bouw_root(), body.name)
        if body.kind == "commit":
            return bouw.git_commit(_bouw_root(), body.text)
        if body.kind == "push":
            return bouw.git_push(_bouw_root(), body.confirm)
        return bouw.git_status(_bouw_root())
    except RuntimeError as exc:
        raise HTTPException(400, str(exc)) from exc


@app.post("/api/bouw/template")
async def bouw_template(body: BouwIn):
    from app import bouw, projects

    brand = {}
    project = projects.get_project(body.name) if body.name else None
    if project:
        brand = {
            "name": project.get("brand_name") or project.get("name"),
            "color": project.get("brand_color"),
            "ink": project.get("brand_ink"),
            "font": project.get("brand_font"),
        }
    try:
        return bouw.apply_template(_bouw_root(), body.kind, brand)
    except RuntimeError as exc:
        raise HTTPException(400, str(exc)) from exc


@app.get("/api/bouw/zoek")
async def bouw_zoek(q: str = ""):
    from app import bouw

    try:
        return {"hits": bouw.search(_bouw_root(), q)}
    except RuntimeError as exc:
        raise HTTPException(400, str(exc)) from exc


@app.post("/api/bouw/check")
async def bouw_check():
    from app import bouw

    try:
        return bouw.checklist(_bouw_root())
    except RuntimeError as exc:
        raise HTTPException(400, str(exc)) from exc


@app.post("/api/bouw/oplevering")
async def bouw_oplevering(body: BouwIn):
    from app.projects import get_project
    from app.werk import delivery

    try:
        return delivery(_bouw_root(), get_project(body.project_id), shots=True)
    except RuntimeError as exc:
        raise HTTPException(400, str(exc)) from exc


@app.get("/api/dagstart")
async def dagstart():
    from app.werk import day_start

    return day_start()


@app.post("/api/screen")
async def read_screen():
    from app.werk import read_screen as capture_screen

    return capture_screen()


@app.get("/api/screen/shot")
async def screen_shot():
    from app.werk import screen_shot as shot_file

    try:
        return FileResponse(shot_file())
    except RuntimeError as exc:
        raise HTTPException(404, str(exc)) from exc


class SplitIn(BaseModel):
    text: str = ""


@app.post("/api/split")
async def split_answer(body: SplitIn):
    from app.werk import split_customer

    return split_customer(body.text)


class TerminalIn(BaseModel):
    command: str = Field(min_length=1)


class McpToolsIn(BaseModel):
    server: str = Field(min_length=1)


class McpCallIn(BaseModel):
    server: str = Field(min_length=1)
    tool: str = Field(min_length=1)
    arguments: dict[str, Any] = {}
    ja: bool = False


class SshIn(BaseModel):
    host: str = Field(min_length=1)
    command: str = Field(min_length=1)


@app.get("/api/koppelingen")
async def koppelingen_status():
    from app import koppelingen

    workspace = (settings_mod.load().get("workspace") or "").strip()
    return koppelingen.inventory(workspace)


@app.post("/api/terminal")
async def terminal_run(body: TerminalIn):
    from app import koppelingen

    workspace = (settings_mod.load().get("workspace") or "").strip()
    try:
        return koppelingen.run_terminal(body.command, workspace)
    except (RuntimeError, ValueError) as exc:
        raise HTTPException(400, str(exc)) from exc


@app.post("/api/mcp/tools")
async def mcp_tools(body: McpToolsIn):
    from app import koppelingen

    workspace = (settings_mod.load().get("workspace") or "").strip()
    try:
        return koppelingen.mcp_tools(body.server, workspace)
    except Exception as exc:
        raise HTTPException(400, str(exc)[:240]) from exc


@app.post("/api/mcp/call")
async def mcp_call(body: McpCallIn):
    from app import koppelingen
    from app.yes_gate import needs_yes

    if needs_yes("mcp_call", {"tool": body.tool}) and not body.ja:
        raise HTTPException(400, "Deze MCP-actie wacht op jouw ja. Lezen mag wel.")
    workspace = (settings_mod.load().get("workspace") or "").strip()
    try:
        return koppelingen.mcp_call(body.server, body.tool, body.arguments, workspace)
    except Exception as exc:
        raise HTTPException(400, str(exc)[:240]) from exc


class ToolJaIn(BaseModel):
    id: str = Field(min_length=1)
    ja: bool = False


@app.post("/api/chats/{chat_id}/tool-ja")
async def tool_ja(chat_id: str, body: ToolJaIn):
    try:
        return engine.apply_pending(chat_id, body.id, body.ja)
    except RuntimeError as exc:
        raise HTTPException(400, str(exc)) from exc


class OntwerpIn(BaseModel):
    beschrijving: str = Field(min_length=8)
    soort: str = "pagina"


@app.post("/api/ontwerp")
async def ontwerp_bouw(body: OntwerpIn):
    from app import ontwerp

    try:
        return await ontwerp.bouw(body.beschrijving, body.soort)
    except RuntimeError as exc:
        raise HTTPException(400, str(exc)) from exc


class KennisIn(BaseModel):
    map: str = ""
    project_id: str = ""
    query: str = ""


@app.get("/api/kennis")
async def kennis_status(project_id: str = ""):
    from app import kennis

    return kennis.status(project_id)


@app.post("/api/kennis/index")
async def kennis_index(body: KennisIn):
    from app import kennis

    folder = body.map or (settings_mod.load().get("workspace") or "")
    try:
        return kennis.index_folder(folder, body.project_id)
    except RuntimeError as exc:
        raise HTTPException(400, str(exc)) from exc


@app.post("/api/kennis/zoek")
async def kennis_zoek(body: KennisIn):
    from app import kennis

    return kennis.zoek(body.query, project_id=body.project_id, folder=body.map)


@app.get("/api/zoekbron")
async def zoekbron_status():
    from app.zoekbron import searx_status

    return searx_status()


@app.get("/api/dictee")
async def dictee_status():
    from app import dictee

    return dictee.available()


@app.post("/api/dictee")
async def dictee_audio(file: UploadFile = File(...)):
    from app import dictee

    raw = await file.read()
    name = file.filename or "opname.webm"
    suffix = "." + name.rsplit(".", 1)[-1] if "." in name else ".webm"
    try:
        text = dictee.transcribe(raw, suffix=suffix)
    except RuntimeError as exc:
        raise HTTPException(400, str(exc)) from exc
    return {"ok": True, "text": text, "lokaal": True}


@app.get("/api/chrome")
async def chrome_pages():
    from app import chrome_control

    try:
        return chrome_control.pages()
    except RuntimeError as exc:
        raise HTTPException(400, str(exc)) from exc


class ChromeIn(BaseModel):
    tab: str = ""
    url: str = ""
    actie: str = "lijst"


@app.post("/api/chrome")
async def chrome_act(body: ChromeIn):
    from app import chrome_control

    try:
        if body.actie in {"lees", "read"}:
            return chrome_control.read_page(body.tab or body.url)
        if body.actie in {"open", "navigeer"}:
            if chrome_control.blocked_send(body.url, body.actie):
                raise RuntimeError("Een klantbericht versturen vraagt eerst ja in ServiceHub. Auto blijft uit.")
            return chrome_control.open_url(body.url)
        return chrome_control.pages()
    except RuntimeError as exc:
        raise HTTPException(400, str(exc)) from exc


@app.post("/api/ssh")
async def ssh_run(body: SshIn):
    from app import koppelingen

    try:
        return koppelingen.ssh_run(body.host, body.command)
    except (RuntimeError, ValueError) as exc:
        raise HTTPException(400, str(exc)) from exc


class SystemStatusIn(BaseModel):
    systeem: str = ""


class SystemSearchIn(BaseModel):
    systeem: str = Field(min_length=1)
    query: str = ""


class SystemWorkIn(BaseModel):
    systeem: str = Field(min_length=1)
    actie: str = "status"
    query: str = ""
    ja: bool = False


@app.get("/api/systemen")
async def systemen_list():
    from app import vit_systemen

    return {"ok": True, "systems": vit_systemen.catalog()}


@app.post("/api/systemen/status")
async def systemen_status(body: SystemStatusIn):
    from app import vit_systemen

    try:
        return vit_systemen.status(body.systeem)
    except (RuntimeError, ValueError) as exc:
        raise HTTPException(400, str(exc)) from exc


@app.post("/api/systemen/zoek")
async def systemen_zoek(body: SystemSearchIn):
    from app import vit_systemen

    try:
        return vit_systemen.search(body.systeem, body.query)
    except (RuntimeError, ValueError) as exc:
        raise HTTPException(400, str(exc)) from exc


@app.post("/api/systemen/werk")
async def systemen_werk(body: SystemWorkIn):
    from app import vit_systemen

    try:
        return vit_systemen.work(body.systeem, body.actie, body.query, yes=body.ja)
    except (RuntimeError, ValueError) as exc:
        raise HTTPException(400, str(exc)) from exc


class ServiceHubSearchIn(BaseModel):
    term: str = Field(min_length=1)


class ServiceHubDraftIn(BaseModel):
    incoming: str = ""
    channel: str = "mail"
    persona: str = "saskia"
    draft: str = ""
    subject: str = ""
    source_id: str = ""


class ServiceHubDecideIn(BaseModel):
    id: str
    yes: bool = False


class ServiceHubSendIn(BaseModel):
    id: str


@app.get("/api/servicehub")
async def servicehub_status():
    from app import servicehub

    return servicehub.check(settings_mod.load())


@app.post("/api/servicehub/zoek")
async def servicehub_search(body: ServiceHubSearchIn):
    from app import servicehub

    try:
        return servicehub.search(settings_mod.load(), body.term)
    except (RuntimeError, ValueError) as exc:
        raise HTTPException(400, str(exc)) from exc


@app.get("/api/servicehub/berichten")
async def servicehub_messages(channel: str = "mail"):
    from app import servicehub

    try:
        return servicehub.list_messages(settings_mod.load(), channel)
    except (RuntimeError, ValueError) as exc:
        raise HTTPException(400, str(exc)) from exc


@app.post("/api/servicehub/concept")
async def servicehub_draft(body: ServiceHubDraftIn):
    from app import servicehub

    try:
        return servicehub.prepare_reply(
            settings_mod.load(),
            incoming=body.incoming,
            channel_name=body.channel,
            persona_name=body.persona,
            draft=body.draft,
            subject=body.subject,
            source_id=body.source_id,
        )
    except (RuntimeError, ValueError) as exc:
        raise HTTPException(400, str(exc)) from exc


@app.post("/api/servicehub/akkoord")
async def servicehub_decide(body: ServiceHubDecideIn):
    from app import servicehub

    try:
        return servicehub.decide(body.id, body.yes)
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from exc


@app.post("/api/servicehub/verstuur")
async def servicehub_send(body: ServiceHubSendIn):
    from app import servicehub

    try:
        return servicehub.send(body.id, settings_mod.load())
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from exc


class ChooseIn(BaseModel):
    message_id: str
    which: str


@app.post("/api/chats/{chat_id}/choose")
async def choose_answer(chat_id: str, body: ChooseIn):
    chat = store.get_chat(chat_id)
    if not chat:
        raise HTTPException(404, "Chat niet gevonden.")
    for msg in chat.get("messages") or []:
        if msg.get("id") != body.message_id:
            continue
        choices = msg.get("choices") or {}
        picked = choices.get("tweede") if body.which == "tweede" else choices.get("eerste")
        if not picked:
            raise HTTPException(400, "Er is geen tweede antwoord om te kiezen.")
        msg["content"] = str(picked.get("text") or "")
        msg["chosen"] = body.which
        store.save_chat(chat)
        return msg
    raise HTTPException(404, "Bericht niet gevonden.")


@app.post("/api/bouw/data")
async def bouw_data(body: BouwIn):
    from app import bouw

    try:
        return bouw.table_rows(_bouw_root(), body.database, body.table)
    except RuntimeError as exc:
        raise HTTPException(400, str(exc)) from exc


@app.post("/api/bouw/part")
async def bouw_part(body: BouwIn):
    from app import bouw

    try:
        return {"parts": bouw.save_part(body.name, body.html)}
    except RuntimeError as exc:
        raise HTTPException(400, str(exc)) from exc


@app.post("/api/bouw/stage")
async def bouw_stage(body: BouwIn):
    from app import bouw

    try:
        return bouw.stage(_bouw_root(), body.name or "site")
    except RuntimeError as exc:
        raise HTTPException(400, str(exc)) from exc


@app.post("/api/bouw/publish")
async def bouw_publish(body: BouwIn):
    from app import bouw

    try:
        return bouw.publish(_bouw_root(), body.path, body.confirm)
    except RuntimeError as exc:
        raise HTTPException(400, str(exc)) from exc
