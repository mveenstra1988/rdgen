from __future__ import annotations

import asyncio
import json
import os
import shutil
import time
from pathlib import Path
from typing import Any, AsyncIterator

import httpx

from app import settings as settings_mod
from app.store import account_state, save_account_state

OPENAI_URL = "https://api.openai.com/v1"
ANTHROPIC_URL = "https://api.anthropic.com/v1"

FALLBACK_MODELS = {
    "openai": ["gpt-6.3-astra", "gpt-6.2-sol", "gpt-6-luna"],
    "anthropic": ["claude-opus-5-6", "claude-sonnet-5-6", "claude-haiku-5-5"],
    "cursor": ["auto"],
    "claude_cli": ["sonnet"],
    "codex_cli": ["codex"],
    "gemini": ["gemini-4-carbon", "gemini-4-neon", "gemini-helium", "gemini-4-hydrogen", "gemini-3.8-flash"],
    "gemini_cli": ["auto"],
}
GEMINI_URL = "https://generativelanguage.googleapis.com/v1beta"

_models_cache: dict[str, Any] = {"at": 0.0, "items": []}
_cli_cache: dict[str, Any] = {"at": 0.0, "items": None}


CURSOR_BINS = ["cursor-agent", "agent"]


def _cli_bin(names: list[str]) -> str | None:
    for name in names:
        path = shutil.which(name)
        if not path:
            continue
        # Grok installeert ook een programma met de naam agent.
        if name == "agent" and "grok" in Path(path).resolve().name.lower():
            continue
        return path
    return None


def cli_status(force: bool = False, only: str = "") -> dict[str, Any]:
    now = time.time()
    if not force and not only and _cli_cache["items"] is not None and now - float(_cli_cache["at"]) < 30:
        return dict(_cli_cache["items"])
    cfg = settings_mod.load()
    use = cfg.get("use_cli") or {}
    out = {}
    specs = {
        "claude": (["claude"], ["auth", "status"]),
        "codex": (["codex"], ["login", "status"]),
        "cursor": (CURSOR_BINS, ["status"]),
        "gemini": (["gemini"], None),
        "antigravity": (["agy"], ["login", "--status"]),
        # Grok heeft geen statuscommando; models meldt of er een login is.
        "grok": (["grok"], ["models"]),
    }
    for name, (bins, status_args) in specs.items():
        if only and name != only:
            continue
        binary = _cli_bin(bins)
        enabled = bool(use.get("gemini" if name == "antigravity" else name, True))
        ready = False
        detail = "niet gevonden"
        if binary and enabled:
            detail = "gevonden"
            if status_args:
                try:
                    proc = __import__("subprocess").run(
                        [binary, *status_args],
                        stdin=__import__("subprocess").DEVNULL,
                        capture_output=True,
                        text=True,
                        timeout=6,
                    )
                    if name == "claude":
                        try:
                            payload = json.loads(proc.stdout or "")
                            ready = bool(payload.get("loggedIn"))
                        except json.JSONDecodeError:
                            ready = proc.returncode == 0
                    else:
                        text = ((proc.stdout or "") + "\n" + (proc.stderr or "")).lower()
                        logged_out = any(
                            phrase in text
                            for phrase in ("not logged in", "not signed in", "not authenticated", "niet ingelogd", "logged out")
                        )
                        ready = proc.returncode == 0 and not logged_out
                    detail = "ingelogd" if ready else "niet ingelogd"
                except Exception:
                    detail = "status onbekend"
                    ready = True
            else:
                ready = True
                detail = "gevonden"
            if not ready and name in {"claude", "cursor"}:
                from app.desktop_login import claude_desktop, cursor_desktop

                desk = claude_desktop() if name == "claude" else cursor_desktop()
                login = "claude auth login" if name == "claude" else "cursor-agent login"
                app_name = "Claude.app" if name == "claude" else "Cursor.app"
                if desk.get("logged_in"):
                    detail = (
                        app_name
                        + " is ingelogd, de CLI niet. De desktop-sessie is hier niet bruikbaar voor een modelaanroep. Log in met "
                        + login
                    )
                else:
                    detail = "niet ingelogd. Log in met " + login
        elif binary and not enabled:
            detail = "uitgezet"
        out[name] = {"available": bool(binary and enabled and ready), "detail": detail, "binary": binary or ""}
    if not only:
        _cli_cache["at"] = now
        _cli_cache["items"] = out
    return out


async def lmstudio_models(url: str) -> tuple[bool, list[str], str]:
    if not url:
        return False, [], "geen adres"
    try:
        async with httpx.AsyncClient(timeout=0.7) as client:
            res = await client.get(f"{url.rstrip('/')}/models")
            res.raise_for_status()
            data = res.json()
    except Exception as exc:
        return False, [], str(exc)
    ids = []
    for item in data.get("data") or []:
        mid = item.get("id")
        if mid:
            ids.append(str(mid))
    return True, ids, "online" if ids else "online, geen model geladen"


async def _list_openai_models(base: str, key: str) -> list[str]:
    headers = {"Authorization": f"Bearer {key}"} if key else {}
    async with httpx.AsyncClient(timeout=8) as client:
        res = await client.get(f"{base.rstrip('/')}/models", headers=headers)
        res.raise_for_status()
        data = res.json()
    ids = [str(item.get("id")) for item in data.get("data") or [] if item.get("id")]
    return ids


async def _list_anthropic_models(base: str, key: str) -> list[str]:
    headers = {"x-api-key": key, "anthropic-version": "2023-06-01"}
    async with httpx.AsyncClient(timeout=8) as client:
        res = await client.get(f"{base.rstrip('/')}/models", headers=headers)
        res.raise_for_status()
        data = res.json()
    ids = [str(item.get("id")) for item in data.get("data") or [] if item.get("id")]
    return ids


def _healthy(account_id: str) -> bool:
    st = account_state().get(account_id) or {}
    until = float(st.get("cooldown_until") or 0)
    return until <= time.time()


def mark_account(account_id: str, *, error: str | None = None, cooldown: float = 0) -> None:
    data = account_state()
    row = data.get(account_id) or {"uses": 0}
    row["uses"] = int(row.get("uses") or 0) + (0 if error else 1)
    row["last_used"] = time.time()
    if error:
        row["last_error"] = error[:240]
        if cooldown:
            row["cooldown_until"] = time.time() + cooldown
    else:
        row["last_error"] = ""
        row["cooldown_until"] = 0
    data[account_id] = row
    save_account_state(data)


def ordered_accounts(provider: str) -> list[dict[str, Any]]:
    cfg = settings_mod.load()
    state = account_state()
    items = [a for a in cfg.get("accounts") or [] if a.get("provider") == provider and a.get("api_key")]
    items = [a for a in items if _healthy(str(a.get("id")))]
    items.sort(key=lambda a: float((state.get(a.get("id")) or {}).get("last_used") or 0))
    return items


async def catalog(force: bool = False) -> list[dict[str, Any]]:
    now = time.time()
    if not force and _models_cache["items"] and now - float(_models_cache["at"]) < 45:
        return list(_models_cache["items"])
    cfg = settings_mod.load()
    items: list[dict[str, Any]] = []
    ok, local_ids, _detail = await lmstudio_models(cfg.get("lmstudio_url") or "")
    if ok:
        from app.recommend import role_for_model

        for mid in local_ids:
            if "embed" in mid.lower():
                continue
            items.append(
                {
                    "id": f"lmstudio:{mid}",
                    "provider": "lmstudio",
                    "model": mid,
                    "label": mid,
                    "local": True,
                    "role": role_for_model(mid),
                    "account_id": "lmstudio",
                }
            )
    cli = cli_status()
    if cli["claude"]["available"]:
        items.append(
            {
                "id": "claude_cli:local:sonnet",
                "provider": "claude_cli",
                "model": "sonnet",
                "label": "Claude op deze computer",
                "local": False,
                "account_id": "claude_cli",
            }
        )
    if cli["codex"]["available"]:
        items.append(
            {
                "id": "codex_cli:local:codex",
                "provider": "codex_cli",
                "model": "codex",
                "label": "ChatGPT op deze computer",
                "local": False,
                "account_id": "codex_cli",
            }
        )
    if cli.get("grok", {}).get("available"):
        items.append(
            {
                "id": "grok_cli:local:grok",
                "provider": "grok_cli",
                "model": "grok",
                "label": "Grok op deze computer",
                "local": False,
                "account_id": "grok_cli",
            }
        )
    if cli.get("antigravity", {}).get("available"):
        items.append(
            {
                "id": "antigravity_cli:local:auto",
                "provider": "antigravity_cli",
                "model": "auto",
                "label": "Gemini-abonnement op deze computer",
                "local": False,
                "account_id": "antigravity_cli",
            }
        )
    elif cli.get("gemini", {}).get("available"):
        items.append(
            {
                "id": "gemini_cli:local:auto",
                "provider": "gemini_cli",
                "model": "auto",
                "label": "Gemini op deze computer",
                "local": False,
                "account_id": "gemini_cli",
            }
        )
    cfg_subs = cfg.get("subscriptions") or []
    cli_for_sub = {
        "claude": ("claude_cli", "sonnet", "claude"),
        "codex": ("codex_cli", "codex", "codex"),
        "gemini": ("gemini_cli", "auto", "gemini"),
        "cursor": ("cursor_cli", "auto", "cursor"),
        "grok": ("grok_cli", "grok", "grok"),
    }
    for sub in cfg_subs:
        spec = cli_for_sub.get(str(sub.get("provider") or ""))
        if not spec or not sub.get("config_dir"):
            continue
        provider, model, cli_name = spec
        binary = {"claude": ["claude"], "codex": ["codex"], "gemini": ["gemini"], "cursor": CURSOR_BINS, "grok": ["grok"]}[cli_name]
        if not _cli_bin(binary):
            continue
        items.append(
            {
                "id": f"{provider}:{sub.get('id')}:{model}",
                "provider": provider,
                "model": model,
                "label": f"{sub.get('label')}: abonnement",
                "local": False,
                "account_id": sub.get("id"),
                "config_dir": sub.get("config_dir"),
            }
        )
    if cli["cursor"]["available"]:
        items.append(
            {
                "id": "cursor_cli:local:auto",
                "provider": "cursor_cli",
                "model": "auto",
                "label": "Cursor op deze computer",
                "local": False,
                "account_id": "cursor_cli",
            }
        )
    _models_cache["at"] = now
    _models_cache["items"] = items
    return list(items)


async def _list_gemini_models(base: str, key: str) -> list[str]:
    headers = {"x-goog-api-key": key}
    async with httpx.AsyncClient(timeout=8) as client:
        res = await client.get(f"{base.rstrip('/')}/models", headers=headers)
        res.raise_for_status()
        data = res.json()
    ids = []
    for item in data.get("models") or []:
        methods = item.get("supportedGenerationMethods") or item.get("supported_generation_methods") or []
        if methods and "generateContent" not in methods and "streamGenerateContent" not in methods:
            continue
        name = str(item.get("name") or item.get("id") or "")
        mid = name.split("/")[-1]
        low = mid.lower()
        if not mid or any(skip in low for skip in ("embed", "imagen", "tts", "live", "image", "audio", "banana")):
            continue
        ids.append(mid)
    return ids


def _prefer_chat_models(ids: list[str]) -> list[str]:
    ranked = []
    for mid in ids:
        low = mid.lower()
        if any(skip in low for skip in ("embed", "whisper", "tts", "dall", "moderation", "realtime", "audio", "image")):
            continue
        ranked.append(mid)
    return ranked or ids


def clear_catalog_cache() -> None:
    _models_cache["at"] = 0
    _models_cache["items"] = []
    _cli_cache["at"] = 0
    _cli_cache["items"] = None


def _messages_for_api(messages: list[dict[str, str]]) -> list[dict[str, str]]:
    clean = []
    for msg in messages:
        role = msg.get("role")
        content = msg.get("content") or ""
        if role in {"system", "user", "assistant"} and content:
            clean.append({"role": role, "content": content})
    return clean


async def stream_model(choice: dict[str, Any], messages: list[dict[str, str]]) -> AsyncIterator[str]:
    from app.privacy import prepare

    messages, report = prepare(messages)
    scrambler = report.get("scrambler")
    provider = choice["provider"]
    if provider == "lmstudio":
        cfg = settings_mod.load()
        async for piece in _stream_openai(cfg["lmstudio_url"], "", choice["model"], messages, openai_limits=False):
            yield piece
        return
    if provider in {"openai", "openai_compat", "anthropic", "cursor", "gemini"}:
        raise RuntimeError("Deze app gebruikt alleen abonnementen, geen sleutels.")
    if provider in {"claude_cli", "codex_cli", "cursor_cli", "gemini_cli", "antigravity_cli", "grok_cli"}:
        text = await _run_cli_chain(provider, choice, messages)
        yield text
        return
    raise RuntimeError(f"Onbekende aanbieder: {provider}")


async def _stream_with_accounts(choice: dict[str, Any], messages: list[dict[str, str]]) -> AsyncIterator[str]:
    provider = choice["provider"]
    accounts = ordered_accounts(provider)
    preferred = choice.get("account_id")
    accounts.sort(key=lambda a: 0 if a.get("id") == preferred else 1)
    if not accounts:
        raise RuntimeError("Geen gezonde sleutel voor deze aanbieder.")
    last_error = "geen sleutel"
    for account in accounts:
        try:
            if provider == "anthropic":
                base = account.get("base_url") or ANTHROPIC_URL
                agen = _stream_anthropic(base, account["api_key"], choice["model"], messages)
            elif provider == "gemini":
                base = account.get("base_url") or GEMINI_URL
                agen = _stream_gemini(base, account["api_key"], choice["model"], messages)
            elif provider == "cursor":
                text = await _run_cli("cursor_cli", choice.get("model") or "auto", messages, api_key=account.get("api_key"))
                mark_account(account["id"])
                yield text
                return
            else:
                base = account.get("base_url") or OPENAI_URL
                agen = _stream_openai(base, account["api_key"], choice["model"], messages, openai_limits=provider == "openai")
            got = False
            async for piece in agen:
                got = True
                yield piece
            if not got:
                raise RuntimeError("Leeg antwoord")
            mark_account(account["id"])
            return
        except Exception as exc:
            last_error = str(exc)
            cooldown = 300 if _is_soft(last_error) else (21600 if _is_hard(last_error) else 30)
            mark_account(account["id"], error=last_error, cooldown=cooldown)
            continue
    raise RuntimeError(last_error)


def _is_soft(text: str) -> bool:
    low = text.lower()
    return any(s in low for s in ("429", "rate", "overloaded", "too many"))


def _is_hard(text: str) -> bool:
    low = text.lower()
    return any(s in low for s in ("quota", "billing", "insufficient", "401", "invalid api"))


async def _stream_openai(base: str, key: str, model: str, messages: list[dict[str, str]], *, openai_limits: bool) -> AsyncIterator[str]:
    headers = {"Content-Type": "application/json"}
    if key:
        headers["Authorization"] = f"Bearer {key}"
    payload: dict[str, Any] = {
        "model": model,
        "messages": _messages_for_api(messages),
        "stream": True,
    }
    if openai_limits:
        payload["max_completion_tokens"] = 4096
    else:
        payload["max_tokens"] = 2048
    async with httpx.AsyncClient(timeout=120) as client:
        async with client.stream("POST", f"{base.rstrip('/')}/chat/completions", headers=headers, json=payload) as res:
            if res.status_code >= 400:
                body = (await res.aread()).decode("utf-8", "replace")
                raise RuntimeError(f"{res.status_code} {body[:300]}")
            async for line in res.aiter_lines():
                if not line.startswith("data:"):
                    continue
                data = line[5:].strip()
                if not data or data == "[DONE]":
                    continue
                try:
                    obj = json.loads(data)
                except json.JSONDecodeError:
                    continue
                delta = (((obj.get("choices") or [{}])[0]).get("delta") or {}).get("content")
                if delta:
                    yield str(delta)


async def _stream_anthropic(base: str, key: str, model: str, messages: list[dict[str, str]]) -> AsyncIterator[str]:
    system = "\n\n".join(m["content"] for m in messages if m.get("role") == "system")
    converted = []
    for msg in messages:
        if msg.get("role") in {"user", "assistant"}:
            converted.append({"role": msg["role"], "content": msg.get("content") or ""})
    payload: dict[str, Any] = {
        "model": model,
        "max_tokens": 4096,
        "messages": converted,
        "stream": True,
    }
    if system:
        payload["system"] = system
    headers = {
        "x-api-key": key,
        "anthropic-version": "2023-06-01",
        "content-type": "application/json",
    }
    async with httpx.AsyncClient(timeout=120) as client:
        async with client.stream("POST", f"{base.rstrip('/')}/messages", headers=headers, json=payload) as res:
            if res.status_code >= 400:
                body = (await res.aread()).decode("utf-8", "replace")
                raise RuntimeError(f"{res.status_code} {body[:300]}")
            async for line in res.aiter_lines():
                if not line.startswith("data:"):
                    continue
                data = line[5:].strip()
                if not data:
                    continue
                try:
                    obj = json.loads(data)
                except json.JSONDecodeError:
                    continue
                if obj.get("type") == "content_block_delta":
                    text = (obj.get("delta") or {}).get("text")
                    if text:
                        yield str(text)


async def _stream_gemini(base: str, key: str, model: str, messages: list[dict[str, str]]) -> AsyncIterator[str]:
    contents = []
    system = "\n\n".join(m["content"] for m in messages if m.get("role") == "system")
    for msg in messages:
        if msg.get("role") == "user":
            contents.append({"role": "user", "parts": [{"text": msg.get("content") or ""}]})
        elif msg.get("role") == "assistant":
            contents.append({"role": "model", "parts": [{"text": msg.get("content") or ""}]})
    payload: dict[str, Any] = {"contents": contents}
    if system:
        payload["systemInstruction"] = {"parts": [{"text": system}]}
    headers = {"x-goog-api-key": key, "content-type": "application/json"}
    url = f"{base.rstrip('/')}/models/{model}:streamGenerateContent?alt=sse"
    async with httpx.AsyncClient(timeout=120) as client:
        async with client.stream("POST", url, headers=headers, json=payload) as res:
            if res.status_code >= 400:
                body = (await res.aread()).decode("utf-8", "replace")
                raise RuntimeError(f"{res.status_code} {body[:300]}")
            async for line in res.aiter_lines():
                if not line.startswith("data:"):
                    continue
                data = line[5:].strip()
                if not data:
                    continue
                try:
                    obj = json.loads(data)
                except json.JSONDecodeError:
                    continue
                parts = (((obj.get("candidates") or [{}])[0].get("content") or {}).get("parts") or [])
                for part in parts:
                    text = part.get("text")
                    if text:
                        yield str(text)


def _transcript(messages: list[dict[str, str]], *, agent: bool = False) -> str:
    lines = [
        "Je bent een zorgvuldige assistent. Antwoord alleen op de laatste vraag.",
        "Gebruik je eigen tools voor bestanden, zoeken en commando's." if agent else "Wijzig geen bestanden en voer geen commando's uit.",
        "Blijf binnen de werkmap. Open geen bestanden met klantgegevens.",
        "Gebruik de meegegeven projectgegevens, afspraken en vastgelegde punten.",
        "",
    ]
    system = "\n\n".join(m.get("content") or "" for m in messages if m.get("role") == "system")
    if system:
        lines.append("Meegegeven gegevens:")
        lines.append(system[:12000])
        lines.append("")
    kept = [msg for msg in messages if msg.get("role") in {"user", "assistant"}]
    for msg in kept[-20:]:
        role = "Gebruiker" if msg.get("role") == "user" else "Assistent"
        lines.append(f"{role}: {msg.get('content') or ''}")
    return "\n".join(lines)


async def _run_cli_chain(provider: str, choice: dict[str, Any], messages: list[dict[str, str]]) -> str:
    cfg = settings_mod.load()
    wanted = {
        "claude_cli": "claude",
        "codex_cli": "codex",
        "gemini_cli": "gemini",
        "cursor_cli": "cursor",
        "grok_cli": "grok",
    }.get(provider)
    dirs: list[str | None] = []
    if choice.get("config_dir"):
        dirs.append(str(choice.get("config_dir")))
    if wanted:
        for sub in cfg.get("subscriptions") or []:
            folder = str(sub.get("config_dir") or "")
            if sub.get("provider") == wanted and folder and folder not in dirs:
                dirs.append(folder)
    if not choice.get("config_dir"):
        dirs.append(None)
    last_error = "geen abonnement"
    for folder in dirs:
        try:
            return await _run_cli(
                provider,
                choice.get("model") or "",
                messages,
                config_dir=folder,
                work_mode=str(choice.get("work_mode") or "agent"),
            )
        except Exception as exc:
            last_error = str(exc)
            continue
    raise RuntimeError(last_error)


async def _run_cli(
    provider: str,
    model: str,
    messages: list[dict[str, str]],
    api_key: str | None = None,
    config_dir: str | None = None,
    work_mode: str = "agent",
) -> str:
    workspace = (settings_mod.load().get("workspace") or "").strip()
    agent = work_mode == "agent" and bool(workspace and Path(workspace).expanduser().is_dir())
    prompt = _transcript(messages, agent=agent)
    env = os.environ.copy()
    cwd = str(Path(workspace).expanduser()) if agent else None
    if config_dir and provider == "claude_cli":
        env["CLAUDE_CONFIG_DIR"] = config_dir
    if config_dir and provider == "codex_cli":
        env["CODEX_HOME"] = config_dir
    if config_dir and provider == "gemini_cli":
        env["GEMINI_CLI_HOME"] = config_dir
    if config_dir and provider == "cursor_cli":
        env["CURSOR_CONFIG_DIR"] = config_dir
    if config_dir and provider == "grok_cli":
        env["GROK_HOME"] = config_dir
    if provider == "claude_cli":
        binary = _cli_bin(["claude"])
        if not binary:
            raise RuntimeError("Claude CLI niet gevonden.")
        if agent:
            argv = [
                binary, "-p", "--permission-mode", "acceptEdits",
                "--allowedTools", "Bash,Read,Edit,WebSearch",
                "--model", model or "sonnet", prompt,
            ]
        else:
            argv = [binary, "-p", "--permission-mode", "plan", "--tools", "Read,WebSearch", "--model", model or "sonnet", prompt]
    elif provider == "codex_cli":
        binary = _cli_bin(["codex"])
        if not binary:
            raise RuntimeError("Codex CLI niet gevonden.")
        argv = [
            binary,
            "exec",
            "--ephemeral",
            "--skip-git-repo-check",
            "--sandbox",
            "workspace-write" if agent else "read-only",
        ]
        if model and model not in {"codex", "auto"}:
            argv.extend(["--model", model])
        if agent:
            argv.extend(["-C", cwd or workspace])
        argv.append(prompt)
    elif provider == "antigravity_cli":
        binary = _cli_bin(["agy"])
        if not binary:
            raise RuntimeError("Antigravity CLI niet gevonden. Log eerst in met agy.")
        argv = [binary, "--mode", "accept-edits" if agent else "plan", "-p", prompt]
    elif provider == "gemini_cli":
        binary = _cli_bin(["gemini"])
        if not binary:
            raise RuntimeError("Gemini CLI niet gevonden.")
        argv = [binary, "-p", prompt]
    elif provider == "grok_cli":
        binary = _cli_bin(["grok"])
        if not binary:
            raise RuntimeError("Grok CLI niet gevonden. Log eerst in met grok login.")
        argv = [binary, "-p", prompt]
        if cwd:
            argv.extend(["--cwd", cwd])
        if model and model not in {"grok", "auto"}:
            argv.extend(["--model", model])
        if not agent:
            argv.extend(["--rules", "Wijzig geen bestanden en voer geen commando's uit."])
    elif provider == "cursor_cli":
        binary = _cli_bin(CURSOR_BINS)
        if not binary:
            raise RuntimeError("Cursor CLI niet gevonden.")
        argv = [binary, "-p", "--output-format", "text", "--trust"]
        if agent:
            argv.extend(["--workspace", cwd or workspace])
        else:
            argv.extend(["--mode", "ask"])
        if model and model != "auto":
            argv.extend(["--model", model])
        argv.append(prompt)
    else:
        raise RuntimeError("Onbekende CLI.")
    proc = await asyncio.create_subprocess_exec(
        *argv,
        stdin=asyncio.subprocess.DEVNULL,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.PIPE,
        env=env,
        cwd=cwd,
    )
    try:
        stdout, stderr = await asyncio.wait_for(proc.communicate(), timeout=180)
    except TimeoutError as exc:
        proc.kill()
        raise RuntimeError("CLI duurde te lang.") from exc
    text = stdout.decode("utf-8", "replace").strip()
    if proc.returncode != 0 or not text:
        err = stderr.decode("utf-8", "replace").strip() or text or "CLI gaf geen antwoord."
        raise RuntimeError(err[:400])
    return text
