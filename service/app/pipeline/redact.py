"""Replaces personal data in a customer's message with placeholders such as [EMAIL] and [NAME].

A port of the v1 n8n "Redact PII" node (workflows/support-triage.json), kept behaviour-for-behaviour:
the same five patterns, applied before the customer's name so a name inside an email address can't
break the email match, then each part of the customer's name longer than two characters.

Names are compared accent-folded (Part M, app/pipeline/fold.py): "Ruta Kazlauskaite" typed without
diacritics is redacted for "Rūta Kazlauskaitė". That has a cost that fails safe: a name that folds
to an ordinary word ("Rūta" -> Spanish "ruta", route) also redacts that word.

Punctuation around a part of the name is dropped first (Part N), which v1 didn't do: a Gmail display
name such as `Jonas "Joniukas" Kairys` would otherwise only match text with the same quotation marks.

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

from app.pipeline.fold import fold, fold_with_map, original_span

# JavaScript's \s, exactly (ECMAScript WhiteSpace + LineTerminator), as the inside of a [class].
JS_SPACE_CHARS = r"\t\n\v\f\r \u00a0\u1680\u2000-\u200a\u2028\u2029\u202f\u205f\u3000\ufeff"
JS_SPACE = f"[{JS_SPACE_CHARS}]"  # JS \s
JS_SPACE_OR_DASH = f"[{JS_SPACE_CHARS}-]"  # JS [\s-]

# Order matters: an email is replaced before the IBAN/card/phone patterns can see its digits.
PATTERNS: list[tuple[str, re.Pattern[str]]] = [
    ("email", re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}", re.ASCII)),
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
    """The parts of a name that are matched: split on whitespace, without the punctuation around each
    (quotation marks, brackets, commas), longer than two characters."""
    parts = (re.sub(r"^[\W_]+|[\W_]+$", "", part) for part in re.split(JS_SPACE + "+", customer_name))
    return [part for part in parts if len(part) > 2]


def _replace_name(text: str, part: str) -> tuple[str, int]:
    """Replaces every occurrence of one name part with [NAME], comparing accent-folded forms (Part M),
    so "Ruta" matches "Rūta" and the reverse. The match is found in the folded text and the original
    characters it came from are replaced, so accents elsewhere in the message are kept."""
    folded, origin = fold_with_map(text)
    name = re.compile(NOT_A_LETTER_BEFORE + re.escape(fold(part)) + NOT_A_LETTER_AFTER, re.IGNORECASE)
    spans = [original_span(text, origin, m.start(), m.end()) for m in name.finditer(folded) if m.end() > m.start()]
    for start, end in reversed(spans):  # right to left, so earlier spans keep their indices
        text = text[:start] + "[NAME]" + text[end:]
    return text, len(spans)


def redact(text: str, customer_name: str) -> Redaction:
    found: list[str] = []
    for kind, pattern in PATTERNS:
        text, count = pattern.subn(f"[{kind.upper()}]", text)
        if count:
            found.append(kind)
    for part in name_parts(customer_name):
        text, count = _replace_name(text, part)
        if count:
            found.append("name")
    # dict.fromkeys: an ordered de-duplication (a LinkedHashSet in Java).
    return Redaction(text=text, pii_types=list(dict.fromkeys(found)))
