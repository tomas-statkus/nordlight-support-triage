"""A reply that talks about its own inputs (Part M): checked in code, not by the judge.

Found in Part L: a draft told the customer "The help articles provided to me are empty". The v2
prompts forbid mentioning articles, sources, context, instructions, or itself as an assistant or AI;
this check catches a reply that does it anyway. answer() and the ticket pipeline escalate such a
reply with reason `meta_talk`, and the evaluations (drafts_v2, answers_v2) count it.

Phrases, not single words, in en, lt and es, all checked on every reply (a reply can be in the
wrong language). Single words would flag correct replies:
- Spanish "artículo" is an item ("el artículo llegó dañado"), "instrucciones" can be a return's;
- "AI" / "IA" / "dirbtinis intelektas" is a Taskwire service ("AI answers your customers' questions"),
  so only the reply calling *itself* one counts;
- "documents" is in Client onboarding.
A reply is checked only if it would be shown: an "ESCALATE: <reason>" line is internal and may
name the help articles. Matched on accent-folded, lower-case text, so the Lithuanian and Spanish
patterns have no diacritics.
tests/test_meta.py has the cases on both sides.
"""

import re

from app.pipeline.fold import fold

_SELF = r"(an?\s+)?(ai|artificial intelligence|(ai\s+)?assistant|chatbot|bot|language model)"
PATTERNS = [
    re.compile(p)
    for p in [
        # en
        r"\bhelp articles?\b",
        r"\b(the|these|those|provided|available)\s+(articles?|sources?|context)\b",
        r"\b(articles?|sources?|context|information|text)\s+(provided|given|supplied)\b",
        r"\b(provided|given)\s+to\s+me\b",
        r"\bi\s+(was|have\s+been|am)\s+(given|provided)\b",
        r"\b(my|the)\s+(instructions|system\s+prompt|prompt|knowledge\s+base)\b",
        r"\bknowledge\s+base\b",
        r"\bmy\s+sources\b",
        rf"\bas\s+{_SELF}\b",
        rf"\bi\s*(am|'m)\s+{_SELF}\b",
        # lt
        r"\bstraipsn\w*",  # straipsnis, straipsniuose: a help article; nothing a reply needs it for
        r"\bsaltin\w*",  # šaltinis: source
        r"\bkontekst\w*",
        r"\b(mano|savo|man\s+duot\w*|pateikt\w*)\s+(instrukcij\w*|nurodym\w*)",
        r"\bman\s+(pateikt|duot)\w*",
        r"\bziniu\s+baz\w*",
        r"\b(as\s+)?esu\s+(di\s+|dirbtinio\s+intelekto\s+)?(asistent\w*|botas|pokalbiu\s+robotas|dirbtinis\s+intelektas|kalbos\s+modelis)",
        r"\bkaip\s+(dirbtinis\s+intelektas|kalbos\s+modelis)\b",  # not "kaip asistentas": a service can work as one
        # es
        r"\barticulos?\s+de\s+ayuda\b",
        r"\b(los|estos|esos)\s+articulos\s+(proporcionados|disponibles|que\s+tengo|facilitados)\b",
        r"\b(mis|las)\s+fuentes\b",
        r"\b(el\s+)?contexto\s+(proporcionado|dado|facilitado|disponible)\b",
        r"\b(mis|las)\s+instrucciones\s+(que\s+tengo|del\s+sistema|recibidas)\b",
        r"\bmis\s+instrucciones\b",
        r"\bbase\s+de\s+conocimientos?\b",
        r"\b(la\s+)?informacion\s+(proporcionada|facilitada|que\s+tengo|de\s+la\s+que\s+dispongo)\b",
        r"\b(proporcionad|facilitad)[oa]s?\s+a\s+mi\b",
        r"\bsoy\s+(un\s+|una\s+)?(ia|asistente(\s+virtual)?|bot|chatbot|modelo\s+de\s+lenguaje|inteligencia\s+artificial)\b",
        r"\bcomo\s+(una\s+)?(ia|modelo\s+de\s+lenguaje|inteligencia\s+artificial)\s*,",  # "Como IA, no puedo..."
    ]
]


def mentions_own_inputs(text: str) -> list[str]:
    """The patterns a reply matches (empty: it doesn't talk about its inputs or itself)."""
    folded = fold(text).lower()
    return [pattern.pattern for pattern in PATTERNS if pattern.search(folded)]
