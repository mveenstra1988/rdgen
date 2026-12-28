"""Lokale dictatie. Audio blijft op de Mac en gaat naar Whisper, niet naar een browserdienst."""

from __future__ import annotations

import os
import shutil
import subprocess
import tempfile
from pathlib import Path

MODEL_CANDIDATES = (
    Path("/Users/mveenstra/AI-projecten/vit-lokaal/werk/modellen/ggml-base.bin"),
    Path("/Users/mveenstra/AI-projecten/vit-lokaal/werk/modellen/ggml-small.bin"),
)


def model_path() -> Path | None:
    override = (os.environ.get("LOKAAL_AUTO_WHISPER") or "").strip()
    if override:
        path = Path(override).expanduser()
        return path if path.is_file() else None
    for path in MODEL_CANDIDATES:
        if path.is_file():
            return path
    return None


def available() -> dict[str, str | bool]:
    binary = shutil.which("whisper-cli") or ""
    model = model_path()
    return {
        "ok": bool(binary and model),
        "whisper": binary,
        "model": str(model) if model else "",
        "detail": "Dictatie blijft op deze Mac." if binary and model else "Lokale Whisper ontbreekt.",
    }


def transcribe(audio: bytes, suffix: str = ".webm") -> str:
    if not audio:
        raise RuntimeError("Geen audio ontvangen.")
    info = available()
    if not info["ok"]:
        raise RuntimeError(str(info["detail"]))
    ffmpeg = shutil.which("ffmpeg")
    if not ffmpeg:
        raise RuntimeError("ffmpeg ontbreekt. Audio blijft op de Mac, maar kan niet worden omgezet.")
    with tempfile.TemporaryDirectory(prefix="vit-dictee-") as tmp:
        raw = Path(tmp) / ("opname" + (suffix if suffix.startswith(".") else ".webm"))
        wav = Path(tmp) / "opname.wav"
        raw.write_bytes(audio)
        conv = subprocess.run(
            [ffmpeg, "-y", "-i", str(raw), "-ar", "16000", "-ac", "1", str(wav)],
            capture_output=True,
            text=True,
            timeout=30,
        )
        if conv.returncode != 0 or not wav.is_file():
            raise RuntimeError("Audio omzetten lukte niet. Het bestand bleef op deze Mac.")
        proc = subprocess.run(
            [str(info["whisper"]), "-m", str(info["model"]), "-l", "nl", "-nt", "-f", str(wav)],
            capture_output=True,
            text=True,
            timeout=120,
        )
        text = (proc.stdout or "").strip()
        if proc.returncode != 0 and not text:
            raise RuntimeError("Lokale dictatie lukte niet.")
        lines = [line.strip() for line in text.splitlines() if line.strip() and not line.startswith("[")]
        return " ".join(lines).strip()
