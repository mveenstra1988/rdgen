"""Beeld maken via het abonnement, anders een lokaal schetsbeeld."""

from __future__ import annotations

import asyncio
import json
import os
import shutil
import tempfile
import textwrap
import time
import uuid
from pathlib import Path

from app.paths import home
from app.privacy import prepare

IMAGE_SUFFIXES = {".png", ".jpg", ".jpeg", ".webp"}


def _clean_prompt(prompt: str) -> str:
    cleaned, _report = prepare([{"role": "user", "content": prompt or "beeld"}])
    return (cleaned[0]["content"] or "beeld")[:800]


def _images_dir() -> Path:
    folder = home() / "images"
    folder.mkdir(parents=True, exist_ok=True)
    return folder


def _store(source: Path, prompt: str, source_name: str) -> dict[str, str]:
    suffix = source.suffix.lower() if source.suffix.lower() in IMAGE_SUFFIXES else ".png"
    name = uuid.uuid4().hex[:10] + suffix
    target = _images_dir() / name
    shutil.copyfile(source, target)
    return {
        "name": name,
        "path": str(target),
        "url": f"/api/images/{name}",
        "prompt": prompt,
        "source": source_name,
    }


async def make_video(prompt: str) -> dict[str, str]:
    import subprocess

    image = await make_image(prompt)
    folder = home() / "videos"
    folder.mkdir(parents=True, exist_ok=True)
    name = uuid.uuid4().hex[:10] + ".mp4"
    target = folder / name
    ffmpeg = shutil.which("ffmpeg")
    if not ffmpeg:
        raise RuntimeError("ffmpeg ontbreekt. Een kort filmpje kan dan niet worden gemaakt.")
    proc = subprocess.run(
        [
            ffmpeg,
            "-y",
            "-loop",
            "1",
            "-i",
            image["path"],
            "-vf",
            "scale=960:540",
            "-t",
            "3",
            "-pix_fmt",
            "yuv420p",
            str(target),
        ],
        capture_output=True,
        text=True,
        timeout=40,
    )
    if proc.returncode != 0 or not target.is_file():
        raise RuntimeError("Het filmpje kon niet worden gemaakt.")
    note = "Kort lokaal filmpje van het beeld."
    if image.get("source") == "lokaal":
        note = "Kort lokaal filmpje. Grok Imagine zelf zit in Grok."
    return {
        "name": name,
        "path": str(target),
        "url": f"/api/videos/{name}",
        "prompt": image.get("prompt") or prompt,
        "source": image.get("source") or "lokaal",
        "note": note,
        "image": image.get("url"),
    }


def make_diagram(prompt: str) -> dict[str, str]:
    from PIL import Image, ImageDraw, ImageFont

    text = _clean_prompt(prompt)
    title = text
    for prefix in ("maak een diagram van", "maak een diagram", "diagram van", "teken een diagram", "stroomschema van", "stroomschema"):
        if title.lower().startswith(prefix):
            title = title[len(prefix):].strip(" :,-")
            break
    parts = [part.strip(" .") for part in re_split(title or text) if part.strip(" .")][:8] or [text[:40]]
    path = _images_dir() / (uuid.uuid4().hex[:10] + ".png")
    height = 120 + len(parts) * 92
    image = Image.new("RGB", (1100, max(420, height)), (247, 244, 238))
    draw = ImageDraw.Draw(image)
    font_path = next(
        (
            candidate
            for candidate in (
                "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
                "/System/Library/Fonts/Supplemental/Arial.ttf",
            )
            if Path(candidate).is_file()
        ),
        "",
    )
    font = ImageFont.truetype(font_path, 24) if font_path else ImageFont.load_default()
    small = ImageFont.truetype(font_path, 18) if font_path else ImageFont.load_default()
    draw.text((36, 28), (title or text)[:64], fill=(15, 110, 86), font=font)
    y = 90
    for index, part in enumerate(parts):
        draw.rounded_rectangle((220, y, 880, y + 68), radius=14, outline=(15, 110, 86), width=3, fill=(255, 255, 255))
        draw.ellipse((244, y + 16, 284, y + 56), fill=(15, 110, 86))
        draw.text((256, y + 24), str(index + 1), fill=(255, 255, 255), font=small)
        wrapped = textwrap.wrap(part, width=42)[:2] or [part[:42]]
        draw.text((304, y + 14 if len(wrapped) == 1 else y + 8), wrapped[0], fill=(20, 32, 28), font=small)
        if len(wrapped) > 1:
            draw.text((304, y + 34), wrapped[1], fill=(20, 32, 28), font=small)
        if index < len(parts) - 1:
            draw.line((550, y + 68, 550, y + 86), fill=(15, 110, 86), width=3)
            draw.polygon([(542, y + 84), (558, y + 84), (550, y + 92)], fill=(15, 110, 86))
        y += 92
    image.save(path)
    return {"name": path.name, "path": str(path), "url": f"/api/images/{path.name}", "prompt": text, "source": "lokaal"}


def re_split(text: str) -> list[str]:
    import re

    cleaned = re.sub(r"\b(eerst|dan|vervolgens|daarna|tot slot)\b", ",", text, flags=re.I)
    return re.split(r"\s*(?:,|;|->|→|\ben\b|\bdaarna\b)\s*", cleaned)


def local_sketch(prompt: str) -> dict[str, str]:
    from PIL import Image, ImageDraw, ImageFont

    text = prompt[:240] or "beeld"
    path = _images_dir() / (uuid.uuid4().hex[:10] + ".png")
    image = Image.new("RGB", (960, 540), (12, 18, 28))
    draw = ImageDraw.Draw(image)
    font_path = next(
        (
            candidate
            for candidate in (
                "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
                "/usr/share/fonts/truetype/noto/NotoSans-Regular.ttf",
                "/System/Library/Fonts/Supplemental/Arial.ttf",
                "/Library/Fonts/Arial.ttf",
            )
            if Path(candidate).is_file()
        ),
        "",
    )
    title = ImageFont.truetype(font_path, 28) if font_path else ImageFont.load_default()
    body = ImageFont.truetype(font_path, 26) if font_path else ImageFont.load_default()
    small = ImageFont.truetype(font_path, 20) if font_path else ImageFont.load_default()
    draw.rectangle((36, 36, 924, 504), outline=(142, 224, 200), width=3)
    draw.text((64, 64), "VIT AI system", fill=(142, 224, 200), font=title)
    draw.text((64, 112), "Schetsbeeld, geen abonnementsbeeld", fill=(183, 194, 208), font=small)
    y = 180
    for line in textwrap.wrap(text, width=36)[:7]:
        draw.text((64, y), line, fill=(244, 247, 251), font=body)
        y += 40
    image.save(path)
    return {
        "name": path.name,
        "path": str(path),
        "url": f"/api/images/{path.name}",
        "prompt": text,
        "source": "lokaal",
    }


def _newest_image(roots: list[Path], since: float) -> Path | None:
    found: list[Path] = []
    for root in roots:
        if not root.exists():
            continue
        for path in root.rglob("*"):
            if path.is_file() and path.suffix.lower() in IMAGE_SUFFIXES and path.stat().st_mtime >= since - 1:
                found.append(path)
    if not found:
        return None
    found.sort(key=lambda item: item.stat().st_mtime, reverse=True)
    return found[0]


def _paths_in_text(text: str, since: float) -> Path | None:
    found: list[Path] = []
    for raw in text.replace('"', " ").replace("'", " ").split():
        path = Path(raw.strip("()[]<>.,;"))
        if path.suffix.lower() in IMAGE_SUFFIXES and path.is_file() and path.stat().st_mtime >= since - 1:
            found.append(path)
    if not found:
        return None
    found.sort(key=lambda item: item.stat().st_mtime, reverse=True)
    return found[0]


async def _run(argv: list[str], cwd: Path, env: dict[str, str], timeout: int) -> str:
    proc = await asyncio.create_subprocess_exec(
        *argv,
        stdin=asyncio.subprocess.DEVNULL,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.PIPE,
        cwd=str(cwd),
        env=env,
    )
    try:
        stdout, stderr = await asyncio.wait_for(proc.communicate(), timeout=timeout)
    except TimeoutError as exc:
        proc.kill()
        raise RuntimeError("Beeld maken duurde te lang.") from exc
    text = (stdout.decode("utf-8", "replace") + "\n" + stderr.decode("utf-8", "replace")).strip()
    if proc.returncode != 0 and not text:
        raise RuntimeError("Beeld maken is mislukt.")
    return text


async def _from_agy(prompt: str, work: Path) -> Path | None:
    binary = shutil.which("agy")
    if not binary:
        return None
    started = time.time()
    env = os.environ.copy()
    output = await _run(
        [
            binary,
            "-p",
            "Maak een beeld bij deze beschrijving. Schrijf geen uitleg, alleen het beeld. " + prompt,
            "--mode",
            "accept-edits",
            "--output-format",
            "json",
            "--print-timeout",
            "4m",
        ],
        work,
        env,
        260,
    )
    conversation = ""
    try:
        payload = json.loads(output.splitlines()[-1])
        conversation = str(payload.get("conversation_id") or "")
        output = str(payload.get("response") or output)
    except json.JSONDecodeError:
        pass
    roots = [work]
    brain = Path.home() / ".gemini" / "antigravity-cli" / "brain"
    if conversation:
        roots.append(brain / conversation)
    roots.append(brain)
    return _paths_in_text(output, started) or _newest_image(roots, started)


async def _from_codex(prompt: str, work: Path) -> Path | None:
    binary = shutil.which("codex")
    if not binary:
        return None
    started = time.time()
    env = os.environ.copy()
    codex_home = Path(env.get("CODEX_HOME") or (Path.home() / ".codex"))
    output = await _run(
        [
            binary,
            "exec",
            "--ephemeral",
            "--skip-git-repo-check",
            "--sandbox",
            "workspace-write",
            "--enable",
            "image_generation",
            "-C",
            str(work),
            "$imagegen Maak een beeld en bewaar het als beeld.png in de huidige map. " + prompt,
        ],
        work,
        env,
        360,
    )
    return _paths_in_text(output, started) or _newest_image([work, codex_home / "generated_images"], started)


def _cli_ready(name: str) -> bool:
    from app.providers import cli_status

    return bool(cli_status().get(name, {}).get("available"))


async def make_image(prompt: str) -> dict[str, str]:
    text = _clean_prompt(prompt)
    work = Path(tempfile.mkdtemp(prefix="lokaal-beeld-"))
    errors: list[str] = []
    runners = []
    if _cli_ready("antigravity"):
        runners.append(("gemini", _from_agy))
    if _cli_ready("codex"):
        runners.append(("chatgpt", _from_codex))
    for name, runner in runners:
        try:
            found = await runner(text, work)
        except Exception as exc:
            errors.append(str(exc))
            continue
        if found:
            saved = _store(found, text, name)
            shutil.rmtree(work, ignore_errors=True)
            return saved
    shutil.rmtree(work, ignore_errors=True)
    sketch = local_sketch(text)
    if errors:
        sketch["detail"] = "Abonnement gaf geen beeld. " + errors[0][:180]
    else:
        sketch["detail"] = "Geen beeld-abonnement gevonden. Dit is een lokaal schetsbeeld."
    return sketch
