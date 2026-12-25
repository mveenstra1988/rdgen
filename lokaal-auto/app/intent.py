from __future__ import annotations

import re
from dataclasses import dataclass

_CODE = re.compile(
    r"\b(code|functie|class|bug|fix|python|javascript|typescript|react|api|sql|"
    r"refactor|debug|compile|pytest|script|programmeer|implementeer)\b",
    re.I,
)
_WRITE = re.compile(
    r"\b(schrijf|herschrijf|mail|e-mail|tekst|brief|samenvatting|vertaal|copy|kopij)\b",
    re.I,
)
_DESIGN = re.compile(
    r"\b(design|ontwerp|layout|kleur|typografie|ui|ux|scherm|pagina|huisstijl)\b",
    re.I,
)
_RESEARCH = re.compile(
    r"\b(zoek|onderzoek|vergelijk|waarom|hoe werkt|bronnen|uitzoeken|analyseer)\b",
    re.I,
)
_SHORT_FOLLOW = re.compile(r"^(en |ok|ja|nee|korter|langer|waarom|hoezo|dus)\b", re.I)


@dataclass
class Intent:
    kind: str
    reason: str
    hard: bool


def classify(text: str, previous_user: str | None = None) -> Intent:
    sample = (text or "").strip()
    if previous_user and _SHORT_FOLLOW.search(sample):
        sample = f"{previous_user}\n{sample}"
    if _CODE.search(sample):
        return Intent("code", "codevraag", True)
    if _DESIGN.search(sample):
        return Intent("design", "ontwerpvraag", True)
    if _WRITE.search(sample):
        return Intent("write", "schrijfvraag", len(sample) > 180)
    if _RESEARCH.search(sample):
        return Intent("research", "zoekvraag", True)
    if len(sample) < 80:
        return Intent("simple", "korte vraag", False)
    return Intent("chat", "gewone vraag", len(sample) > 280)
