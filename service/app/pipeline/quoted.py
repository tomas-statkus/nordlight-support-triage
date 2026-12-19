"""Quoted history and signatures cut from an email before any model sees it (Part O PR 2).

A reply the system can't thread (it went to another address, or its ticket is gone) and every signature
reach `process()` as they are: the classifier, retrieval and the draft model then read the old emails and
the sender's name and phone number. This keeps the customer's new text only:

- everything from the first quote header on: Gmail and Apple Mail ("On … wrote:", "… rašė:",
  "El … escribió:", also when the mail client wrapped it over two lines), Outlook's "Original Message"
  line and its From/Sent block (in English, Lithuanian and Spanish);
- any remaining lines that start with ">";
- everything from a "-- " signature line on, and phone footers ("Sent from my iPhone", "Išsiųsta iš mano
  iPhone", "Enviado desde mi iPhone", "Get Outlook for Android").

Forwarded messages are kept: what was forwarded is usually the question ("see below"). If nothing with a
letter would be left, the full text is used. The ticket stores the full text either way (`tickets.message`,
`messages.text`), and /review shows it.
"""

import re
from dataclasses import dataclass

# A quote header line, matched on a line (or two lines joined, as clients wrap long headers).
_HEADERS = [
    re.compile(r"^on\s.{4,300}\swrote:\s*$", re.IGNORECASE),  # Gmail, Apple Mail (en)
    re.compile(r"^.{4,300}\sra[sš][eė]:\s*$", re.IGNORECASE),  # Gmail, Apple Mail (lt): "… rašė:"
    re.compile(r"^el\s.{4,300}\sescribi[oó]:\s*$", re.IGNORECASE),  # Gmail, Apple Mail (es)
    re.compile(r"^-{2,}\s*(original message|pradinis lai[sš]kas|mensaje original)\s*-{2,}\s*$", re.IGNORECASE),
]
_OUTLOOK_FROM = re.compile(r"^\*?(from|nuo|de):\*?\s+\S", re.IGNORECASE)
_OUTLOOK_NEXT = re.compile(r"^\*?(sent|date|to|i[sš]si[uų]sta|data|kam|enviado|fecha|para):\*?\s", re.IGNORECASE)
_RULE = re.compile(r"^_{8,}\s*$")  # Outlook's line above its From block
_SIGNATURE = re.compile(r"^--\s?$")
_FOOTER = re.compile(
    r"^(sent from my|get outlook for|i[sš]si[uų]sta i[sš] mano|si[uų]sta i[sš] mano|enviado desde mi)\b", re.IGNORECASE
)
# A forward: what follows is kept, even its From/Date block (Gmail, Apple Mail, Outlook; en, lt, es).
_FORWARD = re.compile(
    r"^(-{2,}\s*(forwarded message|persi[uų]stas lai[sš]kas|mensaje reenviado)|begin forwarded message:"
    r"|pradžia persiųsto laiško:|inicio del mensaje reenviado:)", re.IGNORECASE
)
_LETTER = re.compile(r"[^\W\d_]")


@dataclass(frozen=True)
class Stripped:
    text: str  # what the models read
    removed: tuple[str, ...]  # what was cut: "quote", "quoted_lines", "signature", "footer"; empty if nothing


def _quote_start(lines: list[str]) -> int | None:
    """The index of the first line of quoted history, or None."""
    for i, line in enumerate(lines):
        stripped = line.strip()
        if _FORWARD.match(stripped):
            return None  # everything below was forwarded on purpose
        joined = f"{stripped} {lines[i + 1].strip()}" if i + 1 < len(lines) else stripped
        if any(h.match(stripped) for h in _HEADERS):
            return i
        if stripped.lower().startswith(("on ", "el ")) and any(h.match(joined) for h in _HEADERS[:3]):
            return i  # a header wrapped over two lines
        if _OUTLOOK_FROM.match(stripped) and any(_OUTLOOK_NEXT.match(n.strip()) for n in lines[i + 1:i + 4]):
            return i - 1 if i > 0 and _RULE.match(lines[i - 1].strip()) else i
    return None


def strip_quoted(text: str) -> Stripped:
    lines = text.split("\n")
    removed: list[str] = []
    if (start := _quote_start(lines)) is not None:
        lines, removed = lines[:start], ["quote"]
    kept = [line for line in lines if not line.lstrip().startswith(">")]
    if len(kept) != len(lines):
        removed.append("quoted_lines")
    if (cut := next((i for i, line in enumerate(kept) if _SIGNATURE.match(line.rstrip("\r")) or
                     _SIGNATURE.match(line.strip())), None)) is not None:
        kept, removed = kept[:cut], [*removed, "signature"]
    without_footer = [line for line in kept if not _FOOTER.match(line.strip())]
    if len(without_footer) != len(kept):
        removed.append("footer")
    result = "\n".join(without_footer).strip()
    if not removed or not _LETTER.search(result):
        return Stripped(text, ())
    return Stripped(result, tuple(removed))
