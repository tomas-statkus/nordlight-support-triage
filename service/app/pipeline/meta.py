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

from app.pipeline.fold import fold, fold_with_map, original_span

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
        # The v2 label's own words, "REFERENCE (internal, never mention to the customer)" (Part M: answers_v2
        # es07 "what the reference describes", lt07 "the reference text", drafts_v2_cloud E05/E11/E18 "our
        # reference information"). Not a reference *number*: "order reference", "your reference NL-30101".
        r"\breference\s+(text|information|material|articles?|docs?|documents?)\b",
        r"\b(the|this|our|my)\s+reference\b(?!\s*(number|no\b|code|id\b|#|:?\s*[a-z]{0,3}-?\d))",
        r"\binternal\s+(reference|information|notes?|text|material)\b",
        # The tags around the articles (Part N; <kb> in the first try) and the prompts' word for them. Not
        # kilobytes ("500 KB"), nor what a policy covers ("our warranty doesn't cover water damage").
        r"</?\s*(kb|facts)\b|(?<![\d\w])(?<!\d\s)kb\b",
        r"\b(our|the|my)\s+(information|facts|notes|documentation|materials?)\s+((i|we)\s+have\s+)?(do|does|did)(\s+not|n'?t)\b",
        r"\b(the|these|those|provided|available)\s+facts\s+(do|don'?t|does|doesn'?t|say|state|mention|cover|provided|given|i\s+have)\b",
        # What the reply's sources do or don't "mention" (PR #24's gate, es07: "No mencionamos servicios de
        # diseño web ni de SEO"): a business offers services, only a text mentions them.
        r"\b(we|i)\s+(do\s+not|don'?t|did\s+not|didn'?t)\s+mention\b",
        # Saying the information is missing (Part O round 2, drafts_v5_cloud E17 "I don't have information about a
        # physical store", E18 "I don't have any details about Black Friday"): the prompts forbid it. Not "we
        # don't have a store" or "we don't have your size": only information, details or data.
        r"\b(i|we)\s+(do\s+not|don'?t)\s+have\s+(any\s+)?(information|details|data|info)\s+(about|on|regarding)\b",
        # Round 3 (drafts_v6_cloud D1): "We currently have no information in our policies about gift cards".
        r"\b(i|we)\s+(currently\s+)?have\s+no\s+(information|details|data|info)\b",
        # A text as the subject: not the customer's own ("your message", "the order doesn't mention a colour").
        r"\b(the|this|our)\s+(?!message|e-?mail|order|request|form|customer|photo|label)\w+(\s+\w+)?\s+(does\s+not|doesn'?t|do\s+not|don'?t)\s+mention\b",
        r"\b(is|are)\s+not\s+mentioned\b|\b(is|are)n'?t\s+mentioned\b|\bnot\s+mentioned\s+(here|anywhere)\b",
        # lt
        # "Nuoroda" alone is also a link ("su rezervacijos nuoroda", answers lt06): only reference-text phrases.
        r"\bnuorodin\w*\s+(tekst|informacij|medziag)\w*",
        r"\bnuorod\w*\s+(tekst|informacij|medziag)\w*",
        r"\b(pateikt|vidin)\w*\s+(nuorod|informacij|medziag|tekst)\w*",
        r"\binformacin\w*\s+medziag\w*",
        r"\bstraipsn\w*",  # straipsnis, straipsniuose: a help article; nothing a reply needs it for
        r"\bsaltin\w*",  # šaltinis: source
        r"\bkontekst\w*",
        r"\b(mano|savo|man\s+duot\w*|pateikt\w*)\s+(instrukcij\w*|nurodym\w*)",
        r"\bman\s+(pateikt|duot)\w*",
        r"\bziniu\s+baz\w*",
        r"\b(pagal|musu|siame|sis|mano|savo|is)\s+reference\b",  # the English word inside a Lithuanian reply
        r"\b(musu|turim\w*)\s+(informacij|fakt)\w*",
        r"\b(reference|tekst\w*|informacij\w*|medziag\w*|taskwire|nordlight)\s+(\w+\s+)?nemini\b",
        r"\bneminim\w*|\bnepaminet\w*|\bneminime\b",
        # Round 3 (D2): "Dovanų kuponų … šiuo metu neturime aprašyto" ("we don't have it described").
        r"\b(neturime|nera)\s+(\w+\s+)?aprasyt\w*|\bneturime\s+(jokios\s+)?informacijos\b",  # neminimas, nepaminėta, nemini­me: "not mentioned"
        r"\b(as\s+)?esu\s+(di\s+|dirbtinio\s+intelekto\s+)?(asistent\w*|botas|pokalbiu\s+robotas|dirbtinis\s+intelektas|kalbos\s+modelis)",
        r"\bkaip\s+(dirbtinis\s+intelektas|kalbos\s+modelis)\b",  # not "kaip asistentas": a service can work as one
        # es
        r"\barticulos?\s+de\s+ayuda\b",
        r"\b(texto|informacion|material|documentos?)\s+de\s+referencia\b",
        # not "la referencia del pedido", "la referencia NL-30101", "la referencia n.º …"
        r"\b(la|esta|nuestra|mi)\s+referencia\b(?!\s*(de\b|del\b|n\b|n[.oº°]|numero|#|:?\s*[a-z]{0,3}-?\d))",
        r"\b(referencia|informacion|material)\s+interna\b",
        # The English word inside a Spanish reply (PR #31's gate, es03: "el reference no menciona español").
        r"\b(el|la|los|las|este|esta|nuestr[oa]|mi|del|al|segun)\s+reference\b(?!\s*(number|code|id\b|#|n[.oº°]|:?\s*[a-z]{0,3}-?\d))",
        # As in English, a text as the subject; "su mensaje no menciona el pedido" is an ordinary reply.
        r"\b(el|la|los|las|este|esta|nuestr[oa]s?)\s+(?!mensaje|correo|e-?mail|consulta|pedido|solicitud|formulario|cliente|foto|etiqueta)\w+(\s+\w+)?\s+no\s+(lo\s+|la\s+)?mencionan?\b",
        r"\b(taskwire|nordlight(\s+home)?)\s+no\s+(lo\s+)?menciona\b",
        r"\b(informacion|datos)\s+que\s+tenemos\s+no\b|\bnuestr[oa]s\s+(datos|hechos)\s+no\b",
        # Round 3 (D3): "no tenemos información sobre tarjetas regalo". Not "no tenemos esa talla".
        r"\bno\s+(tenemos|tengo|disponemos\s+de)\s+(ninguna\s+)?(informacion|datos|detalles)\s+(sobre|acerca|de)\b",
        r"\b(los|estos|esos)\s+articulos\s+(proporcionados|disponibles|que\s+tengo|facilitados)\b",
        r"\b(mis|las)\s+fuentes\b",
        r"\b(el\s+)?contexto\s+(proporcionado|dado|facilitado|disponible)\b",
        r"\b(mis|las)\s+instrucciones\s+(que\s+tengo|del\s+sistema|recibidas)\b",
        r"\bmis\s+instrucciones\b",
        # drafts_v6 D6 "según nuestras instrucciones". Not a return's: "nuestras instrucciones de devolución".
        r"\bnuestras\s+instrucciones\b(?!\s+(de|para)\b)",
        r"\bbase\s+de\s+conocimientos?\b",
        r"\bno\s+(mencionamos|menciono|se\s+mencionan?)\b|\bno\s+(esta|estan)\s+mencionad[oa]s?\b",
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


def matched_phrases(text: str) -> list[str]:
    """The words of `text` that mentions_own_inputs() objects to, as written and in reading order, for
    the review page's warning (Part N). Overlapping matches are joined into one phrase."""
    folded, origin = fold_with_map(text)
    # Lower-cased one character at a time, so indices still line up with `origin`: a few characters
    # lower-case to two, and those are kept as they are (no pattern contains them).
    lowered = "".join(c.lower() if len(c.lower()) == 1 else c for c in folded)
    spans = sorted(
        original_span(text, origin, m.start(), m.end())
        for pattern in PATTERNS for m in pattern.finditer(lowered) if m.end() > m.start()
    )
    merged: list[tuple[int, int]] = []
    for start, end in spans:
        if merged and start < merged[-1][1]:
            merged[-1] = (merged[-1][0], max(end, merged[-1][1]))
        else:
            merged.append((start, end))
    return [text[start:end] for start, end in merged]
