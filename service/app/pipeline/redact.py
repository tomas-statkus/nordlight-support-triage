"""Replaces personal data in a customer's message with placeholders such as [EMAIL] and [NAME].

A port of the v1 n8n "Redact PII" node (workflows/support-triage.json), kept behaviour-for-behaviour:
the same five patterns, applied before the customer's name so a name inside an email address can't
break the email match, then each part of the customer's name longer than two characters.

It only knows the customer's own name. Anyone else named in the message (a neighbour, a courier)
is not redacted; see README "Limitations".

JavaScript and Python regexes differ in three ways that matter here, so the port spells them out:
- JS `\\b` and `\\d` are ASCII-only; Python's are Unicode. The structured patterns use re.ASCII.
- JS `\\s` is Unicode whitespace (a non-breaking space in a pasted phone number counts). re.ASCII
  would narrow it, so the patterns use JS_SPACE, JavaScript's exact whitespace set.
- JS `\\p{L}` (a letter) doesn't exist in Python's re. `[^\\W\\d_]` is the same set: word characters
  that aren't digits or underscores.
"""

import re
from dataclasses import dataclass

# JavaScript's \s, exactly (ECMAScript WhiteSpace + LineTerminator), as the inside of a [class].
JS_SPACE_CHARS = r"\t\n\v\f\r \u00a0\u1680\u2000-\u200a\u2028\u2029\u202f\u205f\u3000\ufeff"
JS_SPACE = f"[{JS_SPACE_CHARS}]"  # JS \s
JS_SPACE_OR_DASH = f"[{JS_SPACE_CHARS}-]"  # JS [\s-]

# Order matters: an email is replaced before the IBAN/card/phone patterns can see its digits.
PATTERNS: list[tuple[str, re.Pattern[str]]] = [
    ("email", re.compile(r"[A-Za-z0-9._%+-]+#[A-Za-z0-9.-]+\.[A-Za-z]{2,}", re.ASCII)),
    (
        "iban",
        re.compile(
            rf"\b[A-Z]{{2}}\d{{2}}(?:{JS_SPACE}?[A-Z0-9]{{4}}){{3,7}}(?:{JS_SPACE}?[A-Z0-9]{{1,3}})?\b", re.ASCII
        ),
    ),
    ("card", re.compile(r"\b(?:\d[ -]?){12,18}\d\b", re.ASCII)),
    (
        "phone",
        re.compile(
            rf"(?:\+370|\b8){JS_SPACE_OR_DASH}?\(?\d{{1,3}}\)?{JS_SPACE_OR_DASH}?\d{{2,3}}{JS_SPACE_OR_DASH}?\d{{2,5}}\b",
            re.ASCII,
        ),
    ),
    ("personal_code", re.compile(r"\b[3-6]\d{10}\b", re.ASCII)),
]

NOT_A_LETTER_BEFORE = r"(?<![^\W\d_])"
NOT_A_LETTER_AFTER = r"(?![^\W\d_])"


@dataclass(frozen=True)
class Redaction:
    text: str
    pii_types: list[str]  # unique, in the order found, e.g. ["email", "name"]


def name_parts(customer_name: str) -> list[str]:
    """The parts of a name that are matched: split on whitespace, longer than two characters."""
    return [part for part in re.split(JS_SPACE + "+", customer_name.strip()) if len(part) > 2]


def redact(text: str, customer_name: str) -> Redaction:
    found: list[str] = []
    for kind, pattern in PATTERNS:
        text, count = pattern.subn(f"[{kind.upper()}]", text)
        if count:
            found.append(kind)
    for part in name_parts(customer_name):
        name = re.compile(NOT_A_LETTER_BEFORE + re.escape(part) + NOT_A_LETTER_AFTER, re.IGNORECASE)
        text, count = name.subn("[NAME]", text)
        if count:
            found.append("name")
    # dict.fromkeys: an ordered de-duplication (a LinkedHashSet in Java).
    return Redaction(text=text, pii_types=list(dict.fromkeys(found)))
