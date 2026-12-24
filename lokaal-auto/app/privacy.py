"""Privacyfilter: klantdata gaat niet naar een AI."""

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
    r"\b(?:klant|cliënt|client|patiënt|naam|contactpersoon)\s*[:\-]\s*([A-ZÀ-Ý][\wÀ-ÿ'’.-]+(?:\s+[A-ZÀ-Ý][\wÀ-ÿ'’.-]+){0,3})",
    re.I,
)
CUSTOMER = re.compile(r"\b(klant|klanten|cliënt|cliënten|client|patiënt|dossier|persoonsgegeven|persoonsgegevens)\b", re.I)
PERSON = re.compile(
    r"\b[A-ZÀ-Ý][a-zà-ÿ'’-]{1,30}(?:\s+(?:de|van|den|der|het|ter))*\s+[A-ZÀ-Ý][a-zà-ÿ'’-]{1,30}\b"
)
BSN = re.compile(r"(?<!\d)\d{9}(?!\d)")
BIRTH = re.compile(r"\b(?:geboortedatum|geboren op)\s*[:\-]?\s*\d{1,2}[-/]\d{1,2}[-/]\d{2,4}\b", re.I)


def _bsn_ok(value: str) -> bool:
    if len(value) != 9 or not value.isdigit():
        return False
    total = sum(int(digit) * weight for digit, weight in zip(value, (9, 8, 7, 6, 5, 4, 3, 2, -1)))
    return total % 11 == 0


def _redact(text: str) -> tuple[str, list[str]]:
    found: list[str] = []

    def swap(pattern: re.Pattern[str], label: str, source: str, check=None) -> str:
        def repl(match: re.Match[str]) -> str:
            value = match.group(0)
            if check and not check(value):
                return value
            found.append(label)
            return f"[{label}]"

        return pattern.sub(repl, source)

    text = swap(EMAIL, "email", text)
    text = swap(IBAN, "iban", text)
    text = swap(PHONE, "telefoon", text)
    text = swap(BSN, "bsn", text, _bsn_ok)
    text = swap(BIRTH, "geboortedatum", text)
    text = swap(ADDRESS, "adres", text)
    text = swap(POSTCODE, "postcode", text)

    def name_repl(match: re.Match[str]) -> str:
        found.append("naam")
        return match.group(0).replace(match.group(1), "[naam]")

    text = LABELED_NAME.sub(name_repl, text)
    return text, found


def _still_sensitive(text: str) -> bool:
    if EMAIL.search(text) or IBAN.search(text) or PHONE.search(text) or ADDRESS.search(text):
        return True
    return any(_bsn_ok(match.group(0)) for match in BSN.finditer(text))


def prepare(messages: list[dict[str, str]]) -> tuple[list[dict[str, str]], dict[str, Any]]:
    cleaned = []
    labels: list[str] = []
    blocked = False
    for msg in messages:
        content = msg.get("content") or ""
        redacted, found = _redact(content)
        labels.extend(found)
        if CUSTOMER.search(content) and PERSON.search(redacted) and not found:
            blocked = True
        if _still_sensitive(redacted):
            blocked = True
        cleaned.append({**msg, "content": redacted})
    unique = []
    for label in labels:
        if label not in unique:
            unique.append(label)
    report = {
        "blocked": blocked,
        "redacted": unique,
        "reason": "Privacyfilter: klantdata gaat niet naar een AI." if blocked else "",
    }
    return cleaned, report
