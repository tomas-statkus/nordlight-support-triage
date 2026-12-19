"""Ordinary words in en, lt and es, to tell a first name from a word (Part O PR 2).

A customer named Grace has the name stem "grac", which starts Spanish "gracias", so every Spanish email from a
Grace was blocked; a Will's "I will be away" was redacted to "I [NAME] be away". The guard and redaction ask
`is_word` and treat such words as words when they are written as words (app/pipeline/guard.py, redact.py).

The lists are wordfreq's 30,000 most frequent words per language (CC-BY-SA 4.0; see each file's header and
scripts/build_word_lists.py), accent-folded and lower-case. They include names that are also words ("grace",
"will", "tomas", "rūtos"), so a word in a list is never exempt on that alone: see the callers.
"""

from functools import cache
from pathlib import Path

WORDS_DIR = Path(__file__).with_name("words")
LANGS = ("en", "lt", "es")


@cache
def _words() -> frozenset[str]:
    words: set[str] = set()
    for lang in LANGS:
        lines = (WORDS_DIR / f"{lang}.txt").read_text(encoding="utf-8").splitlines()
        words.update(line for line in lines if line and not line.startswith("#"))
    return frozenset(words)


def is_word(folded_lower: str) -> bool:
    """True if the accent-folded, lower-case word is a frequent word in any of the three languages."""
    return folded_lower in _words()
