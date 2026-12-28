"""Welke lokale modellen passen bij het geheugen van deze Mac."""

from __future__ import annotations

from typing import Any

from app.machine import profile

# Bron: de geheugentabel van de gebruiker. IDs zijn de LM Studio-catalogusnamen.
TABLE = (
    (8, "google/gemma-4-e2b", "qwen/qwen3.5-4b", "", ""),
    (16, "google/gemma-4-12b", "qwen/qwen3.5-9b", "", ""),
    (24, "google/gemma-4-26b-a4b", "qwen/qwen3.8-27b", "", "q3_k_m"),
    (36, "qwen/qwen3.6-35b-a3b", "qwen/qwen3.8-27b", "", ""),
    (96, "qwen/qwen3.6-35b-a3b", "qwen/qwen3.8-27b", "8bit-from-64", "8bit-max"),
    (10_000, "qwen/qwen3.8-flash-next", "qwen/qwen3.8-flash-next", "", ""),
)


def _bucket(memory_gb: float) -> tuple:
    for limit, chat, code, chat_rule, code_rule in TABLE:
        if memory_gb <= limit:
            return chat, code, chat_rule, code_rule
    return TABLE[-1][1:]


def _quant(rule: str, memory_gb: float, max_or_ultra: bool) -> str:
    if rule == "q3_k_m":
        return "q3_k_m"
    if rule == "8bit-from-64" and memory_gb >= 64:
        return "8bit"
    if rule == "8bit-max" and max_or_ultra:
        return "8bit"
    return "4bit"


def download_id(model: str, quant: str) -> str:
    if quant == "4bit":
        return model
    if quant == "8bit":
        return f"{model}@8bit"
    return f"{model}@{quant}"


def recommend(info: dict[str, Any] | None = None) -> dict[str, Any]:
    info = info or profile()
    memory = float(info.get("memory_gb") or 0)
    chat, code, chat_rule, code_rule = _bucket(memory)
    chat_quant = _quant(chat_rule, memory, bool(info.get("max_or_ultra")))
    code_quant = _quant(code_rule, memory, bool(info.get("max_or_ultra")))
    # Onder 24 GB passen twee grote modellen niet tegelijk. Dan één model per vraag laden.
    both = memory >= 32 and chat != code
    return {
        "memory_gb": memory,
        "chip": info.get("chip") or "",
        "load_both": both,
        "chat": {
            "role": "chat",
            "model": chat,
            "quant": chat_quant,
            "download": download_id(chat, chat_quant),
            "label": _label(chat, chat_quant),
        },
        "code": {
            "role": "code",
            "model": code,
            "quant": code_quant,
            "download": download_id(code, code_quant),
            "label": _label(code, code_quant),
        },
    }


def _label(model: str, quant: str) -> str:
    name = model.split("/")[-1]
    if quant == "4bit":
        return name
    return f"{name} ({quant})"


def catalog_models() -> list[dict[str, Any]]:
    seen: dict[str, dict[str, Any]] = {}
    previous = 0
    for limit, chat, code, _chat_rule, _code_rule in TABLE:
        floor = 128 if limit >= 10_000 else previous
        for role, model in (("chat", chat), ("code", code)):
            item = seen.get(model)
            if item is None:
                seen[model] = {
                    "id": model,
                    "label": model.split("/")[-1],
                    "role": role,
                    "from_gb": floor,
                }
            elif item["role"] != role:
                item["role"] = "chat en code"
        previous = 0 if limit >= 10_000 else limit
    return list(seen.values())


def role_for_model(model_id: str, rec: dict[str, Any] | None = None) -> str:
    rec = rec or recommend()
    low = model_id.lower()
    code = rec["code"]["model"].split("/")[-1].lower()
    chat = rec["chat"]["model"].split("/")[-1].lower()
    if code and code in low:
        return "code"
    if chat and chat in low:
        return "chat"
    if any(tag in low for tag in ("coder", "code", "qwen3.8", "qwen3.5")):
        return "code"
    return "chat"
