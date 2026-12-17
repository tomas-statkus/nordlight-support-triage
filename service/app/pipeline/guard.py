"""The No-PII guard: the last check on exactly the text that is about to leave for the cloud model.

A port of the v1 n8n "No-PII guard" node (workflows/support-triage.json). It re-scans the outgoing
text for emails, phone numbers, card numbers, personal codes and IBANs, and for any form of the
customer's name. Names are matched on a stem (the part minus its last three letters, at least four
letters), so inflected Lithuanian forms the redactor missed are still caught: "Petrauskienės".
Since Part M both sides are accent-folded, so a name typed without diacritics is caught too.

Since Part N the stem must start a word; v1 looked anywhere. The stem of "Tomas" is "toma", which is
inside "automation", "automatizavimas" and "automatización", so any email about automation from a
Tomas was blocked. Lithuanian and Spanish inflect the end of a name, so its start is enough.

As in v1, the patterns are checked on everything that will be sent, and the name stem only on the
customer's own (redacted) text: a stem as short as "ona" (Ona) would otherwise match our own words
("personal") and block every cloud call. v1 threw an n8n error; here a block is a PiiBlocked
exception with the reasons.

Known gaps, documented in README "Limitations": a short first name whose inflected form changes
inside the stem gets past it ("Rūta" -> "Rūtos"), so does a name glued to the end of another word
("ponasTomas"), and other people's names are never checked. A word that starts with the stem still
blocks ("tomar" for a Tomas), which fails safe.
"""

import re

from app.pipeline.fold import fold
from app.pipeline.redact import JS_SPACE, JS_SPACE_OR_DASH, NOT_A_LETTER_BEFORE, name_parts

# Same as the v1 guard: no global flag, and the IBAN check has no optional tail or final \b.
CHECKS: dict[str, re.Pattern[str]] = {
    "email": re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}", re.ASCII),
    "phone": re.compile(
        rf"(?:\+370|\b8){JS_SPACE_OR_DASH}?\(?\d{{1,3}}\)?{JS_SPACE_OR_DASH}?\d{{2,3}}{JS_SPACE_OR_DASH}?\d{{2,5}}\b",
        re.ASCII,
    ),
    "card": re.compile(r"\b(?:\d[ -]?){12,18}\d\b", re.ASCII),
    "personal_code": re.compile(r"\b[3-6]\d{10}\b", re.ASCII),
    "iban": re.compile(rf"\b[A-Z]{{2}}\d{{2}}(?:{JS_SPACE}?[A-Z0-9]{{4}}){{3,7}}", re.ASCII),
}


BLOCKED_PREFIX = "PII guard blocked the cloud call: "  # v1's escalation reason, verbatim


class PiiBlocked(Exception):
    """The outgoing text still contains personal data; nothing may be sent."""

    def __init__(self, leaks: list[str]) -> None:
        self.leaks = leaks
        super().__init__(self.reason)

    @property
    def reason(self) -> str:
        """The escalation reason a reviewer sees (v1 finding 7)."""
        return BLOCKED_PREFIX + ", ".join(self.leaks)


def name_stem(part: str) -> str:
    """The folded, lower-case stem (Part M): "Žilinskas" -> "zilins", so "Zilinskas" is caught too."""
    lower = fold(part).lower()
    return lower[: max(4, len(lower) - 3)]


# Our own reply (the claim check sends one, Part O) is matched only on stems this long: a four-letter stem
# is often a word of ours ("mark" in "marketing", "bill" in "billing"), a longer one rarely is, and an
# inflected surname the redaction missed ("Petrauskienės") is still caught.
REPLY_MIN_STEM = 5


def find_leaks(outgoing: str, customer_text: str, customer_name: str, reply_text: str = "") -> list[str]:
    """`outgoing`: the exact user content to be sent. `customer_text`: the part of it the customer
    wrote, after redaction. `reply_text`: our own reply inside it, if any (redacted too). The name stem
    is compared accent-folded on both sides, at the start of a word."""
    leaks = [kind for kind, pattern in CHECKS.items() if pattern.search(outgoing)]
    stems = [name_stem(part) for part in name_parts(customer_name)]
    lower, reply = fold(customer_text).lower(), fold(reply_text).lower()
    if any(re.search(NOT_A_LETTER_BEFORE + re.escape(stem), lower) for stem in stems) or any(
        re.search(NOT_A_LETTER_BEFORE + re.escape(stem), reply) for stem in stems if len(stem) >= REPLY_MIN_STEM
    ):
        leaks.append("name")
    return leaks


def check(outgoing: str, customer_text: str, customer_name: str, reply_text: str = "") -> None:
    """Raises PiiBlocked if personal data would be sent (see find_leaks)."""
    leaks = find_leaks(outgoing, customer_text, customer_name, reply_text)
    if leaks:
        raise PiiBlocked(leaks)
