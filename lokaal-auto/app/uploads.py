"""Bijlagen lokaal lezen: tekst, pdf en afbeeldingen."""

from __future__ import annotations

import uuid
from pathlib import Path

from app.paths import home

TEXT_EXT = {".txt", ".md", ".py", ".js", ".json", ".csv", ".html", ".css", ".yml", ".yaml", ".toml", ".rtf"}
IMAGE_EXT = {".png", ".jpg", ".jpeg", ".webp", ".gif"}
OFFICE_EXT = {".docx", ".xlsx", ".pptx", ".odt"}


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
    elif suffix in OFFICE_EXT:
        text = _office_text(path)
        kind = "document"
    return {"name": safe, "text": text, "path": str(path), "kind": kind}


def _office_text(path: Path) -> str:
    import zipfile

    suffix = path.suffix.lower()
    try:
        with zipfile.ZipFile(path) as archive:
            names = archive.namelist()
            chunks: list[str] = []
            if suffix == ".docx":
                chunks.append(_xml_text(archive.read("word/document.xml")))
            elif suffix == ".odt":
                chunks.append(_xml_text(archive.read("content.xml")))
            elif suffix == ".pptx":
                slides = sorted(name for name in names if name.startswith("ppt/slides/slide") and name.endswith(".xml"))
                for name in slides[:30]:
                    chunks.append(_xml_text(archive.read(name)))
            elif suffix == ".xlsx":
                shared = ""
                if "xl/sharedStrings.xml" in names:
                    shared = _xml_text(archive.read("xl/sharedStrings.xml"))
                sheets = sorted(name for name in names if name.startswith("xl/worksheets/sheet") and name.endswith(".xml"))
                chunks.append(shared)
                for name in sheets[:8]:
                    chunks.append(_xml_text(archive.read(name)))
            text = "\n".join(part for part in chunks if part).strip()
            return text[:20000] or "Geen leesbare tekst in dit document."
    except Exception as exc:
        return f"Document kon niet worden gelezen: {exc}"


def _xml_text(raw: bytes) -> str:
    import xml.etree.ElementTree as ET

    try:
        root = ET.fromstring(raw)
    except ET.ParseError:
        return ""
    parts = []
    for node in root.iter():
        if node.text and node.text.strip():
            parts.append(node.text.strip())
        if node.tail and node.tail.strip():
            parts.append(node.tail.strip())
    return " ".join(parts)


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
