from __future__ import annotations

import os
import platform
import subprocess
from typing import Any


def _sysctl(name: str) -> str:
    try:
        out = subprocess.run(["sysctl", "-n", name], capture_output=True, text=True, timeout=2)
    except Exception:
        return ""
    return (out.stdout or "").strip()


def memory_gb() -> float:
    override = os.environ.get("LOKAAL_AUTO_RAM_GB", "").strip()
    if override:
        return float(override)
    if platform.system() == "Darwin":
        raw = _sysctl("hw.memsize")
        if raw.isdigit():
            return round(int(raw) / 1024**3, 1)
    try:
        pages = os.sysconf("SC_PHYS_PAGES")
        size = os.sysconf("SC_PAGE_SIZE")
        return round(pages * size / 1024**3, 1)
    except (ValueError, OSError):
        return 0.0


def chip_name() -> str:
    override = os.environ.get("LOKAAL_AUTO_CHIP", "").strip()
    if override:
        return override
    if platform.system() == "Darwin":
        return _sysctl("machdep.cpu.brand_string") or platform.processor() or "Mac"
    return platform.processor() or platform.machine() or "onbekend"


def profile() -> dict[str, Any]:
    chip = chip_name()
    low = chip.lower()
    return {
        "system": platform.system(),
        "memory_gb": memory_gb(),
        "chip": chip,
        "apple_silicon": "apple" in low or platform.machine() == "arm64" and platform.system() == "Darwin",
        "max_or_ultra": ("max" in low) or ("ultra" in low),
    }
