"""Detects a ticket's language in code (v1 left it to the drafting model).

Lingua is limited to the three languages Nordlight supports, which makes it both faster and more
accurate on short messages than detecting among all 75. It runs on the redacted message, so a
customer's Lithuanian name can't tip an English message towards Lithuanian.
"""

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
