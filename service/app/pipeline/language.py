"""Detects a ticket's language in code (v1 left it to the drafting model).

Lingua is limited to the three languages Nordlight supports, which makes it both faster and more
accurate on short messages than detecting among all 75. It runs on the redacted message, so a
customer's Lithuanian name can't tip an English message towards Lithuanian.
"""

import re
from collections.abc import Iterable
from functools import lru_cache

from lingua import Language, LanguageDetector, LanguageDetectorBuilder

LANGUAGES = {Language.ENGLISH: "en", Language.SPANISH: "es", Language.LITHUANIAN: "lt"}


@lru_cache(maxsize=1)  # built once per process: a lazily created singleton
def _detector() -> LanguageDetector:
    return LanguageDetectorBuilder.from_languages(*LANGUAGES).build()


def detect_language(text: str) -> str | None:
    """"en", "es" or "lt"; None if lingua can't tell (empty text, digits only, a tie)."""
    found = _detector().detect_language_of(text)
    return LANGUAGES.get(found) if found is not None else None


# -- the reply's language (Part M) -------------------------------------------------------------------
#
# Part I's es02 and es03 were asked in Spanish and answered in English, though the REPLY LANGUAGE line
# was sent. answer() now checks the reply's language in code, and that check must not misfire on a
# correct reply: measured with lingua, "Sí, Taskwire lo hace." is English at 0.63 and a Spanish reply
# quoting "Service: customer support" is English at 0.97. So names, URLs and the retrieved articles'
# titles (which the prompt says to keep as written) are removed first, and only a long enough reply
# detected with high confidence counts. Otherwise there's no verdict: None, never a guess.

MIN_WORDS = 8  # letters-only words left after removing protected terms
MIN_CONFIDENCE = 0.9  # lingua's value for the top language, of the three
PROTECTED_TERMS = (
    "Taskwire", "Tomas Statkus", "Nordlight Home support", "Nordlight Home klientų aptarnavimas",
    "Atención al cliente de Nordlight Home", "Nordlight Home", "Nordlight", "Zapier", "Make",
    "CRM", "Slack", "WhatsApp", "Cal.com", "Formspree", "Cloudflare", "VDAI", "GDPR", "FAQ", "email",
    "e-mail", "website chat",
)
_ADDRESS = re.compile(r"\S+@\S+|https?://\S+|\b[\w-]+(?:\.[\w-]+)+(?:/\S*)?")  # emails, URLs, domains
_WORD = re.compile(r"[^\W\d_]+")


def without_protected_terms(text: str, titles: Iterable[str] = ()) -> str:
    """The text without addresses, product and brand names, and the given article titles (each also
    without a "Service: " style prefix, as a reply may quote just "customer support")."""
    text = _ADDRESS.sub(" ", text)
    terms = set(PROTECTED_TERMS)
    for title in titles:
        terms |= {title, title.split(": ", 1)[-1]}
    for term in sorted(terms, key=len, reverse=True):  # longest first: "Nordlight Home" before "Nordlight"
        text = re.sub(rf"(?<!\w){re.escape(term)}(?!\w)", " ", text, flags=re.IGNORECASE)
    return text


def confident_language(text: str, titles: Iterable[str] = ()) -> str | None:
    """The reply's language only when lingua is sure of it: MIN_WORDS words left once protected terms
    are removed, and MIN_CONFIDENCE for the top language. None means "no verdict", not "wrong"."""
    rest = without_protected_terms(text, titles)
    if len(_WORD.findall(rest)) < MIN_WORDS:
        return None
    values = _detector().compute_language_confidence_values(rest)
    if not values or values[0].value < MIN_CONFIDENCE:
        return None
    return LANGUAGES.get(values[0].language)
