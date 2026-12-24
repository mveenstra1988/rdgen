"""Bijlagen lokaal lezen: tekst, pdf en afbeeldingen."""

from __future__ import annotations

import uuid
from pathlib import Path

from app.paths import home

TEXT_EXT = {".txt", ".md", ".py", ".js", ".json", ".csv", ".html", ".css", ".yml", ".yaml", ".toml"}
IMAGE_EXT = {".png", ".jpg", ".jpeg", ".webp", ".gif"}


def save_upload(name: str, data: bytes) -> dict[str, str]:
    folder = home() / "uploads"
    folder.mkdir(parents=True, exist_ok=True)
    safe = Path(name or "bestand").name[:120]
    path = folder / f"{uuid.uuid4().hex[:8]}-{safe}"
    path.write_bytes(data)
    suffix = path.suffix.lower()
    text = ""
    kind = "bestand"
    if suffix in TEXT_EXT or not suffix:
        text = data.decode("utf-8", "replace")[:20000]
        kind = "tekst"
    elif suffix == ".pdf":
        text = _pdf_text(path)
        kind = "pdf"
    elif suffix in IMAGE_EXT:
        kind = "afbeelding"
        text = _image_text(path) or f"Afbeelding opgeslagen op {path}. Lees dit bestand als de vraag over de afbeelding gaat."
    return {"name": safe, "text": text, "path": str(path), "kind": kind}


def _image_text(path: Path) -> str:
    import shutil
    import subprocess

    binary = shutil.which("tesseract")
    if not binary:
        return ""
    try:
        proc = subprocess.run(
            [binary, str(path), "stdout", "-l", "nld+eng"],
            capture_output=True,
            text=True,
            timeout=20,
        )
    except Exception:
        return ""
    return (proc.stdout or "").strip()[:8000]


def _pdf_text(path: Path) -> str:
    try:
        from pypdf import PdfReader

        reader = PdfReader(str(path))
        parts = [(page.extract_text() or "") for page in reader.pages[:20]]
        return "\n".join(parts).strip()[:20000]
    except Exception as exc:
        return f"Pdf kon niet worden gelezen: {exc}"
