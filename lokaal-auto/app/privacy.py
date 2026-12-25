"""Privacyfilter: klantdata gaat versleuteld naar een AI en komt in het antwoord terug."""

from __future__ import annotations

import re
from typing import Any

EMAIL = re.compile(r"\b[A-Z0-9._%+-]+@[A-Z0-9.-]+\.[A-Z]{2,}\b", re.I)
PHONE = re.compile(r"(?<!\d)(?:\+31|0031|0)[\s-]?[1-9](?:[\s-]?\d){8}(?!\d)")
IBAN = re.compile(r"\bNL\d{2}[A-Z]{4}\d{10}\b", re.I)
POSTCODE = re.compile(r"\b\d{4}\s?[A-Z]{2}\b")
ADDRESS = re.compile(
    r"\b[A-ZÀ-Ý][A-Za-zÀ-ÿ'’.-]+(?:straat|laan|weg|plein|gracht|kade|dreef|singel|hof)\s+\d+[A-Za-z]?\b"
)
LABELED_NAME = re.compile(
    r"\b(?:klant|cliënt|client|patiënt|naam|contactpersoon)\s*[:\-]\s*([A-ZÀ-Ý][\wÀ-ÿ'’.-]+(?:\s+(?:de|van|den|der|het|ter)\s+[A-ZÀ-Ý][\wÀ-ÿ'’.-]+|\s+[A-ZÀ-Ý][\wÀ-ÿ'’.-]+){0,3})",
    re.I,
)
CUSTOMER_NAME = re.compile(
    r"\b(?:klant|cliënt|client)\s+([A-ZÀ-Ý][a-zà-ÿ'’-]+(?:\s+(?:de|van|den|der|het|ter))*\s+[A-ZÀ-Ý][a-zà-ÿ'’-]+)",
    re.I,
)
PERSON = re.compile(
    r"\b[A-ZÀ-Ý][a-zà-ÿ'’-]{1,30}(?:[ ]+(?:de|van|den|der|het|ter))*[ ]+[A-ZÀ-Ý][a-zà-ÿ'’-]{1,30}\b"
)
BSN = re.compile(r"(?<!\d)\d{9}(?!\d)")
BIRTH = re.compile(r"\b(?:geboortedatum|geboren op)\s*[:\-]?\s*\d{1,2}[-/]\d{1,2}[-/]\d{2,4}\b", re.I)
TOKEN = re.compile(r"\[(naam|email|telefoon|bsn|iban|adres|postcode|geboortedatum|wachtwoord)-\d+\]")
PASSWORD = re.compile(r"\b(?:wachtwoord|password|passwd)\s*[:=]\s*\S+", re.I)
SKIP_NAMES = {"lokaal auto", "veenstra it", "lm studio", "google ai"}
SENTENCE_STARTS = {
    "zet",
    "de",
    "het",
    "een",
    "ik",
    "als",
    "voor",
    "na",
    "dit",
    "dat",
    "wat",
    "hoe",
    "leg",
    "maak",
    "open",
    "kies",
    "typ",
    "laat",
    "geef",
    "schrijf",
}
ROLE_WORDS = {
    "leider",
    "bouwen",
    "controleren",
    "nieuwe",
    "chat",
    "project",
    "handleiding",
    "later",
    "gesprek",
    "controle",
    "aanpassing",
    "instellingen",
    "modellen",
    "skills",
    "editor",
    "importeren",
}


def _bsn_ok(value: str) -> bool:
    if len(value) != 9 or not value.isdigit():
        return False
    total = sum(int(digit) * weight for digit, weight in zip(value, (9, 8, 7, 6, 5, 4, 3, 2, -1)))
    return total % 11 == 0


class Scrambler:
    def __init__(self) -> None:
        self.forward: dict[str, str] = {}
        self.back: dict[str, str] = {}
        self.counts: dict[str, int] = {}
        self.labels: list[str] = []

    def token_for(self, label: str, value: str) -> str:
        key = value.strip()
        if key in self.forward:
            return self.forward[key]
        self.counts[label] = self.counts.get(label, 0) + 1
        token = f"[{label}-{self.counts[label]}]"
        self.forward[key] = token
        self.back[token] = key
        if label not in self.labels:
            self.labels.append(label)
        return token

    def scramble(self, text: str) -> str:
        def swap(pattern: re.Pattern[str], label: str, source: str, check=None) -> str:
            def repl(match: re.Match[str]) -> str:
                value = match.group(0)
                if TOKEN.fullmatch(value) or (check and not check(value)):
                    return value
                return self.token_for(label, value)

            return pattern.sub(repl, source)

        text = swap(EMAIL, "email", text)
        text = swap(IBAN, "iban", text)
        text = swap(PHONE, "telefoon", text)
        text = swap(BSN, "bsn", text, _bsn_ok)
        text = swap(BIRTH, "geboortedatum", text)
        text = swap(ADDRESS, "adres", text)
        text = swap(POSTCODE, "postcode", text)
        text = swap(PASSWORD, "wachtwoord", text)

        def labeled(match: re.Match[str]) -> str:
            name = match.group(1)
            if not name[:1].isupper():
                return match.group(0)
            return match.group(0).replace(name, self.token_for("naam", name))

        text = LABELED_NAME.sub(labeled, text)

        def customer_name(match: re.Match[str]) -> str:
            return match.group(0).replace(match.group(1), self.token_for("naam", match.group(1)))

        text = CUSTOMER_NAME.sub(customer_name, text)

        def person(match: re.Match[str]) -> str:
            name = match.group(0)
            parts = name.split()
            lowered = {part.lower() for part in parts}
            if (
                name.lower() in SKIP_NAMES
                or TOKEN.search(name)
                or lowered & ROLE_WORDS
                or (parts and parts[0].lower() in SENTENCE_STARTS)
            ):
                return name
            return self.token_for("naam", name)

        return PERSON.sub(person, text)

    def restore(self, text: str) -> str:
        for token, value in sorted(self.back.items(), key=lambda item: len(item[0]), reverse=True):
            if token.startswith("[wachtwoord-"):
                text = text.replace(token, "[wachtwoord weggelaten]")
                continue
            text = text.replace(token, value)
        return text


def prepare(messages: list[dict[str, str]], scrambler: Scrambler | None = None) -> tuple[list[dict[str, str]], dict[str, Any]]:
    scrambler = scrambler or Scrambler()
    cleaned = []
    for msg in messages:
        cleaned.append({**msg, "content": scrambler.scramble(msg.get("content") or "")})
    report = {
        "blocked": False,
        "redacted": list(scrambler.labels),
        "reason": "",
        "scrambler": scrambler,
    }
    return cleaned, report


def restore(text: str, scrambler: Scrambler | None) -> str:
    if not scrambler:
        return text
    return scrambler.restore(text or "")
