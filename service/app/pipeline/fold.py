"""Accent folding for name matching (Part M): "Rūta Kazlauskaitė" and "Ruta Kazlauskaite" compare equal.

Lithuanian and Spanish customers often type without diacritics, so redaction and the guard compare
folded text with a folded name. Each character is decomposed (Unicode NFD: "ū" -> "u" + a combining
macron) and its combining marks are dropped. Letters that don't decompose ("ł", "ø") stay as they are.

Redaction must still replace the customer's own characters, so `fold_with_map` also returns, for
every folded character, the index of the original character it came from.
"""

import unicodedata


def _fold_char(char: str) -> str:
    return "".join(c for c in unicodedata.normalize("NFD", char) if not unicodedata.combining(c))


def fold(text: str) -> str:
    return "".join(_fold_char(char) for char in text)


def fold_with_map(text: str) -> tuple[str, list[int]]:
    """(folded text, origin) where origin[i] is the index in `text` of folded character i. A combining
    mark typed on its own (already decomposed input) folds to nothing and has no entry."""
    folded: list[str] = []
    origin: list[int] = []
    for index, char in enumerate(text):
        for piece in _fold_char(char):
            folded.append(piece)
            origin.append(index)
    return "".join(folded), origin


def original_span(text: str, origin: list[int], start: int, end: int) -> tuple[int, int]:
    """The span of `text` that folded characters [start, end) came from, including any combining
    marks that follow the last one (a decomposed "Rūta" typed as "Ru" + U+0304 + "ta")."""
    first, last = origin[start], origin[end - 1] + 1
    while last < len(text) and unicodedata.combining(text[last]):
        last += 1
    return first, last
