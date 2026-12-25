from __future__ import annotations

from typing import Any

from app.intent import Intent, classify


def _score(model: dict[str, Any], intent: Intent) -> int:
    name = f"{model.get('model')} {model.get('label')}".lower()
    provider = model.get("provider")
    local = bool(model.get("local"))
    score = 10
    if intent.kind == "simple":
        score += 40 if local else 0
        if any(tag in name for tag in ("haiku", "luna", "mini", "flash", "helium", "hydrogen")):
            score += 18
        if any(tag in name for tag in ("opus", "astra", "fable")):
            score -= 8
    elif intent.kind == "code":
        if local and any(tag in name for tag in ("code", "coder", "devstral")):
            score += 16
        if provider in {"anthropic", "claude_cli"}:
            score += 28
        if provider in {"openai", "codex_cli", "openai_compat", "gemini", "gemini_cli", "antigravity_cli"}:
            score += 22
        if provider in {"cursor", "cursor_cli"}:
            score += 26
        if any(tag in name for tag in ("opus", "sonnet", "astra", "sol", "codex")):
            score += 12
        if local:
            score += 8 if model.get("role") == "code" else -6
    elif intent.kind == "write":
        if provider in {"anthropic", "claude_cli"}:
            score += 30
        if provider in {"openai", "codex_cli", "gemini", "gemini_cli"}:
            score += 18
        if local:
            score += 4
    elif intent.kind == "design":
        if provider in {"anthropic", "claude_cli"}:
            score += 26
        if provider in {"openai", "codex_cli", "cursor", "cursor_cli"}:
            score += 16
    elif intent.kind == "research":
        if any(tag in name for tag in ("opus", "astra", "fable")):
            score += 24
        if provider in {"anthropic", "openai", "gemini", "claude_cli", "codex_cli", "cursor", "cursor_cli", "gemini_cli", "antigravity_cli", "grok_cli"}:
            score += 16
        if provider == "grok_cli":
            score += 8
        if local:
            score -= 4
    else:
        if provider in {"anthropic", "claude_cli"}:
            score += 16
        if provider in {"openai", "codex_cli", "gemini", "gemini_cli", "antigravity_cli", "grok_cli"}:
            score += 14
        if local:
            score += 14 if model.get("role") == "chat" else 8
    if intent.hard and local and intent.kind != "simple":
        score -= 10
    return score


def plan(text: str, models: list[dict[str, Any]], previous_user: str | None = None, pinned: str | None = None) -> dict[str, Any]:
    intent = classify(text, previous_user)
    if pinned and pinned != "auto":
        chosen = next((m for m in models if m["id"] == pinned), None)
        if not chosen:
            raise RuntimeError("Dat model is nu niet beschikbaar. De vraag gaat naar een ander model.")
        return {
            "mode": "vast",
            "intent": intent.kind,
            "reason": "Je koos dit model voor deze vraag.",
            "model": chosen,
            "fallbacks": [m for m in models if m["id"] != chosen["id"]][:4],
            "review": False,
        }
    if not models:
        raise RuntimeError("Geen model beschikbaar. Start LM Studio of log in bij een abonnement.")
    ranked = sorted(models, key=lambda m: _score(m, intent), reverse=True)
    chosen = ranked[0]
    reason = f"Auto koos dit voor een {intent.reason}."
    if chosen.get("local"):
        reason = f"Auto koos een lokaal model voor een {intent.reason}."
    return {
        "mode": "auto",
        "intent": intent.kind,
        "reason": reason,
        "model": chosen,
        "fallbacks": ranked[1:5],
        "review": False,
    }
