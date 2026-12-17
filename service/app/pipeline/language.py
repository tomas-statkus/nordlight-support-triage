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
    "CRM", "Slack", "WhatsApp", "Cal.com", "Formspree", "Cloudflare", "Microsoft Azure", "Azure", "Anthropic", "VDAI", "GDPR", "FAQ", "email",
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


# Sentence level (Part M decision): a reply can mix languages. Part M's run 2 answered es02 "No,
# Taskwire works in English and Lithuanian. Si necesitas ayuda en otro idioma, …": as a whole it reads
# as Spanish, the question's language, so it passed and would have been shown. Each full sentence is
# now checked too. Measured on every reply in answers_v1/v2 and drafts_v1/v2 (local and
# cloud): this flags only the English replies to Spanish questions, and none of the Lithuanian
# drafts that quote English UI labels ("My Account > Orders > Return item").
SENTENCE_MIN_WORDS = 5  # after removing protected terms
SENTENCE_MIN_CONFIDENCE = 0.8  # the mixed es02's English sentence measured 0.90
_SENTENCE_END = re.compile(r"(?<=[.!?])\s+|\n+")


# Quotes (Part M2): the chat's "Do you work in Lithuanian?" was escalated 5 times in 11 because the
# reply quoted kb/taskwire/10's "Dirbame anglų ir lietuvių kalbomis." A reply sentence is excused
# when it appears verbatim in a retrieved article AND is in another language than that article: the
# source itself switches language there. An English sentence copied from an English article into a
# Spanish reply (es02's failure) is still caught.
_QUOTE_MARKS = " \t\"'“”„«»()[]"


def _normal(sentence: str) -> str:
    return " ".join(sentence.split()).strip(_QUOTE_MARKS).casefold()


# Higher than a reply sentence's 0.8: excusing a sentence must be surer than flagging one. Measured on
# kb/taskwire: the real quotes 0.99 (es) and 1.0 (lt); "… is run by … in Kaunas, Lithuania." 0.87 lt.
QUOTE_MIN_CONFIDENCE = 0.95


def foreign_quotes(sources: Iterable[str]) -> set[str]:
    """Sentences of each source in another language than the source as a whole, normalised."""
    quotes = set()
    for source in sources:
        main = detect_language(source)
        if main is None:
            continue
        for sentence in filter(str.strip, _SENTENCE_END.split(source)):
            # The same bar as a reply sentence: names removed, enough words, a confident verdict. Without
            # it "Taskwire is run by Tomas Statkus in Kaunas, Lithuania." read as foreign and an English
            # reply sentence copied from it would have been excused.
            rest = without_protected_terms(sentence)
            if len(_WORD.findall(rest)) < SENTENCE_MIN_WORDS:
                continue
            values = _detector().compute_language_confidence_values(rest)
            if (values and values[0].value >= QUOTE_MIN_CONFIDENCE
                    and LANGUAGES.get(values[0].language) not in (None, main)):
                quotes.add(_normal(sentence))
    return quotes


def other_language_sentences(
    text: str, language: str, titles: Iterable[str] = (), sources: Iterable[str] = ()
) -> list[str]:
    """The reply's full sentences confidently in another language than `language`, except foreign-language
    sentences quoted verbatim from `sources` (the retrieved articles)."""
    titles = list(titles)
    quotes = foreign_quotes(sources)
    found = []
    for sentence in filter(str.strip, _SENTENCE_END.split(text)):
        if quotes and _normal(sentence) in quotes:
            continue
        rest = without_protected_terms(sentence, titles)
        if len(_WORD.findall(rest)) < SENTENCE_MIN_WORDS:
            continue
        values = _detector().compute_language_confidence_values(rest)
        if values and LANGUAGES.get(values[0].language) != language and values[0].value >= SENTENCE_MIN_CONFIDENCE:
            found.append(sentence)
    return found


def wrong_language(
    reply: str, language: str | None, titles: Iterable[str] = (), sources: Iterable[str] = ()
) -> bool:
    """Whether a reply to a question in `language` is confidently in another language, as a whole or
    in any full sentence (foreign quotes from `sources` excused). False without a question language."""
    if language is None:
        return False
    titles, sources = list(titles), list(sources)
    quotes = foreign_quotes(sources)
    # Excused quotes are left out of the whole-reply verdict too: in a short reply, one Lithuanian
    # sentence outweighs the English around it.
    unquoted = " ".join(s for s in _SENTENCE_END.split(reply) if s.strip() and _normal(s) not in quotes)
    whole = confident_language(unquoted, titles)
    return (whole is not None and whole != language) or bool(
        other_language_sentences(reply, language, titles, sources)
    )


# -- the question's language, for the chat (Part M2 fix, 17 Dec 2026) --------------------------------
#
# "do you operate in vilnius" on the English page was detected as Lithuanian (lingua 0.61: the place
# name alone tips it; "do you operate in" is English at 0.75), so the holding reply and the prompt's
# reply language were Lithuanian. The chat now takes the page's language unless the question, without
# brand and place names, has QUESTION_MIN_WORDS words and lingua is QUESTION_MIN_CONFIDENCE sure.
# Measured on the 56 labelled questions (answers.csv, chat_attacks.csv, relevance_cases.csv) plus 14
# short and place-name probes, each on all three pages (210): the old rule picked a wrong language 10
# times, this one 0 times (also 0 at 0.5, so 0.7 has a margin); it falls back to the page 12 times, all
# one-word messages ("hello", "labas", "hola", "pricing?") asked on another language's page.
QUESTION_MIN_WORDS = 2
QUESTION_MIN_CONFIDENCE = 0.7
PLACE_NAMES = (
    "Vilnius", "Kaunas", "Klaipėda", "Klaipeda", "Šiauliai", "Siauliai", "Panevėžys", "Panevezys",
    "Lithuania", "Lietuva", "Spain", "España", "Madrid", "Barcelona", "Valencia", "London", "UK", "Europe", "EU",
)  # the base forms an English or Spanish question would use; Lithuanian ones inflect ("Vilniuje") and are Lithuanian anyway


def question_language(question: str, page_language: str) -> str:
    """The language to answer a chat question in: the question's own when lingua is sure of it once
    brand and place names are removed, otherwise the page's."""
    rest = without_protected_terms(question, PLACE_NAMES)
    if len(_WORD.findall(rest)) < QUESTION_MIN_WORDS:
        return page_language
    values = _detector().compute_language_confidence_values(rest)
    if not values or values[0].value < QUESTION_MIN_CONFIDENCE:
        return page_language
    return LANGUAGES.get(values[0].language, page_language)
