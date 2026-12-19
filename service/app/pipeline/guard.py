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
("ponasTomas"), and other people's names are never checked.

Since Part O PR 2 a word that starts with the stem passes if it is a frequent word written as one: lower-case,
or capitalised at the start of a sentence ("gracias" or "Gracias," for a Grace, "tomar" for a Tomas;
app/pipeline/words.py). The name itself, the stem plus a name ending ("Markas", "Gracei"), a capitalised word
mid-sentence and anything not in the word lists still block.
"""

import re

from app.pipeline.fold import fold
from app.pipeline.redact import JS_SPACE, JS_SPACE_OR_DASH, NOT_A_LETTER_BEFORE, name_parts
from app.pipeline.words import is_word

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


_SENTENCE_END = re.compile(r"(^|[.!?¡¿\n:]\s*|^\s*)$")
# Endings a first name or surname takes after its stem, accent-folded: Lithuanian cases ("Markas", "Tomui",
# "Petrauskienės", "Jonaitei"), plus none at all. A word that is the stem plus one of these is read as the name even
# if it is also an ordinary word, so a name form is never let through as a word. Spanish and English names don't
# inflect this way.
NAME_ENDINGS = frozenset({
    "", "a", "ai", "ais", "am", "ams", "as", "e", "ei", "eje", "ems", "es", "i", "iai", "iais", "iam", "iams", "ie",
    "iene", "ienei", "ienes", "iu", "iui", "iuje", "ius", "is", "io", "o", "oje", "oms", "os", "u", "ui", "uje", "um",
    "us", "y", "yje", "ys", "aite", "aitei", "aites", "yte", "ytei", "ytes", "ute", "utei", "utes",
})


def _ordinary_word(folded: str, start: int, end: int, stem: str, name: str) -> bool:
    """Part O PR 2: is the word folded[start:end], which starts with a name stem, an ordinary word as written?
    Not if it is the name, or the stem plus a name ending (NAME_ENDINGS). Otherwise only if it is a frequent word
    (app/pipeline/words.py) and either lower-case ("gracias" for a Grace, "marketing" for a Mark) or capitalised at
    the start of a sentence ("Gracias, …"). A capitalised word mid-sentence and anything not in the lists (an
    inflected surname such as "Petrauskienės") still count as the name."""
    word = folded[start:end]
    lower = word.lower()
    if lower == name or lower[len(stem):] in NAME_ENDINGS or not is_word(lower):
        return False
    return word[0].islower() or bool(_SENTENCE_END.search(folded[:start]))


def _name_found(text: str, stems: list[tuple[str, str]]) -> bool:
    """True if a word of `text` starts with one of the (stem, folded name part) and isn't an ordinary word."""
    folded = fold(text)
    lowered = "".join(c.lower() if len(c.lower()) == 1 else c for c in folded)  # same indices as `folded`
    for stem, name in stems:
        for match in re.finditer(NOT_A_LETTER_BEFORE + re.escape(stem) + r"[^\W\d_]*", lowered):
            if not _ordinary_word(folded, match.start(), match.end(), stem, name):
                return True
    return False


def find_leaks(outgoing: str, customer_text: str, customer_name: str, reply_text: str = "") -> list[str]:
    """`outgoing`: the exact user content to be sent. `customer_text`: the part of it the customer
    wrote, after redaction. `reply_text`: our own reply inside it, if any (redacted too). The name stem
    is compared accent-folded on both sides, at the start of a word; an ordinary word written as one
    passes (Part O PR 2, _ordinary_word)."""
    leaks = [kind for kind, pattern in CHECKS.items() if pattern.search(outgoing)]
    stems = [(name_stem(part), fold(part).lower()) for part in name_parts(customer_name)]
    if _name_found(customer_text, stems) or _name_found(reply_text, [s for s in stems if len(s[0]) >= REPLY_MIN_STEM]):
        leaks.append("name")
    return leaks


def check(outgoing: str, customer_text: str, customer_name: str, reply_text: str = "") -> None:
    """Raises PiiBlocked if personal data would be sent (see find_leaks)."""
    leaks = find_leaks(outgoing, customer_text, customer_name, reply_text)
    if leaks:
        raise PiiBlocked(leaks)
