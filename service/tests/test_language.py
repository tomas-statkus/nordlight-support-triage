import csv
from pathlib import Path

import pytest

from app.llm.prompts import draft_user_message
from app.pipeline.language import (
    confident_language,
    detect_language,
    foreign_quotes,
    other_language_sentences,
    question_language,
    without_protected_terms,
    wrong_language,
)

TICKETS = Path(__file__).resolve().parents[2] / "eval" / "data" / "tickets.csv"
LITHUANIAN = {"E02", "E09", "E16"}  # the evaluation's Lithuanian tickets; the other 17 are English


def eval_tickets():
    with TICKETS.open(newline="", encoding="utf-8") as f:
        return [(row["id"], row["message"]) for row in csv.DictReader(f)]


@pytest.mark.parametrize(("ticket_id", "message"), eval_tickets())
def test_the_evaluation_tickets_languages(ticket_id, message):
    assert detect_language(message) == ("lt" if ticket_id in LITHUANIAN else "en")


def test_spanish():
    # Fictional; the evaluation set has no Spanish ticket yet.
    assert detect_language("Hola, compré una lámpara la semana pasada y llegó rota. ¿Puedo cambiarla?") == "es"


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("Where is my parcel?", "en"),
        ("Thanks!", "en"),
        ("Kur mano siuntinys?", "lt"),
        ("Ačiū", "lt"),
        ("¿Dónde está mi pedido?", "es"),
        ("Gracias", "es"),
    ],
)
def test_short_messages(text, expected):
    assert len(text.split()) < 5  # Part F: under five words; keep these short
    assert detect_language(text) == expected


@pytest.mark.parametrize("text", ["", "12345"])
def test_no_language_gives_none(text):
    assert detect_language(text) is None


def test_the_detected_language_reaches_the_draft_message():
    assert draft_user_message("ctx", None, "Labas", "lt").endswith("\n\nREPLY LANGUAGE: Lithuanian")
    assert "REPLY LANGUAGE" not in draft_user_message("ctx", None, "Labas", None)


# -- Part M: the reply's language, only when lingua is sure -----------------------------------------


TITLES = ["Service: customer support", "Service: lead follow-up", "Countries and languages", "Pricing"]


@pytest.mark.parametrize(
    "reply",
    [
        # Short lt/es replies with "Taskwire" and service names: lingua alone calls several of these
        # English (measured: "Sí, Taskwire lo hace." en 0.63; the "Service:" one en 0.97). No verdict.
        "Sí, Taskwire lo hace.",
        "Sí: Service: customer support responde por email o website chat.",
        "Sí, en Zapier o Make.",
        "Taip, Taskwire tai daro.",
        "Taip, Zapier arba Make.",
        "Taip, per lead follow-up.",
        "Sí, en cal.com/taskwire/discovery-call.",
    ],
)
def test_short_replies_with_names_get_no_verdict(reply):
    assert confident_language(reply, TITLES) is None


@pytest.mark.parametrize(
    ("reply", "expected"),
    [
        # Spanish and Lithuanian replies that quote English names are still their own language
        (("Sí, con customer support la IA responde a las preguntas habituales de tus clientes desde tus "
         "propias FAQ."), "es"),
        (("Taip. Su lead follow-up nauji potencialūs klientai per kelias minutes gauna asmeninį atsakymą "
         "su nuoroda į Cal.com."), "lt"),
        # Part I's es02: asked in Spanish, answered in English
        (("Taskwire works in English and Lithuanian, so I'm not able to confirm Spanish support. For a "
         "question like this, Tomas can give you a direct answer."), "en"),
    ],
)
def test_long_enough_replies_get_their_language(reply, expected):
    assert confident_language(reply, TITLES) == expected


def test_protected_terms_go_longest_first_and_titles_also_without_their_prefix():
    text = "Nordlight Home support: customer support by email at info@example.test, see taskwirehq.com"
    assert without_protected_terms(text, TITLES).split() == [":", "by", "at", "see"]  # the address takes its comma


# -- Part M: sentence level ---------------------------------------------------------------------------


RESULTS = Path(__file__).resolve().parents[2] / "eval" / "results"


def test_a_mixed_reply_is_caught_by_its_english_sentence():
    # Part M run 2's es02: as a whole it reads as Spanish, the question's language, so it would have been shown.
    reply = ("No, Taskwire works in English and Lithuanian. Si necesitas ayuda en otro idioma, puedes "
             "escribirnos en inglés o lituano.")
    assert confident_language(reply, TITLES) == "es"
    assert other_language_sentences(reply, "es", TITLES) == ["No, Taskwire works in English and Lithuanian."]
    assert wrong_language(reply, "es", TITLES)


@pytest.mark.parametrize(
    ("reply", "language"),
    [
        # Short lt/es sentences with Taskwire service names: under 5 words once names are removed
        ("Sí, Taskwire lo hace. Service: customer support responde por email o website chat.", "es"),
        ("Sí. Lead follow-up: respuesta en minutos. Zapier o Make van a tu nombre.", "es"),
        ("Taip, Taskwire tai daro. Service: lead follow-up atsako per kelias minutes.", "lt"),
        ("Taip. Customer support veikia el. paštu arba website chat.", "lt"),
        # English UI labels inside a Lithuanian sentence (Nordlight drafts quote them as written)
        ("Grąžinimą pradėkite: My Account > Orders > Return item. Pinigai grąžinami per 14 dienų.", "lt"),
        # The article's own Spanish sentence, quoted in a Spanish reply
        ("No. Trabajamos en inglés y lituano, así que no podemos trabajar en español.", "es"),
    ],
)
def test_short_or_name_heavy_sentences_are_not_the_wrong_language(reply, language):
    assert not wrong_language(reply, language, TITLES)


def test_no_question_language_means_no_verdict():
    assert not wrong_language("Taskwire works in English and Lithuanian, so we can't help in Spanish.", None)


def _replies(name: str, language_column: str):
    with (RESULTS / name).open(newline="", encoding="utf-8") as f:
        for row in csv.DictReader(f):
            draft, language = row["draft"], row[language_column]
            if draft and language and not draft.startswith("ESCALATE") and row.get("reason") != "no_articles":
                yield row["id"], draft, language, row["articles"].split(" | ")


@pytest.mark.parametrize("name", ["drafts_v1_service.csv", "drafts_v2_service.csv", "drafts_v2_cloud.csv",
                                  "drafts_v3_cloud.csv"])
def test_no_real_ticket_draft_is_flagged(name):
    # Every draft in these runs was in its ticket's language (checked by reading them).
    assert [i for i, d, lang, t in _replies(name, "language") if wrong_language(d, lang, t)] == []


def test_on_v1s_chat_answers_only_the_two_english_replies_to_spanish_questions_are_flagged():
    flagged = {i for i, d, lang, t in _replies("answers_v1.csv", "detected_language") if wrong_language(d, lang, t)}
    assert flagged == {"es02", "es03"}


# -- Part M2: foreign-language sentences quoted from the articles --------------------------------------

LANGUAGES_ARTICLE = (Path(__file__).resolve().parents[2] / "kb" / "taskwire" / "10-countries-and-languages.md").read_text()
QUOTING_REPLY = "Yes, Taskwire works in English and Lithuanian. Dirbame anglų ir lietuvių kalbomis."


def test_the_article_quotes_its_lithuanian_and_spanish_lines():
    quotes = foreign_quotes([LANGUAGES_ARTICLE])
    assert {"dirbame anglų ir lietuvių kalbomis.", "trabajamos en inglés y lituano."} <= quotes


def test_a_lithuanian_sentence_quoted_from_an_article_is_not_the_wrong_language():
    # The live chat, 15 Dec 2026: "Do you work in Lithuanian?" escalated 5 times in 11 for this quote.
    assert wrong_language(QUOTING_REPLY, "en", TITLES)  # without the article: flagged
    assert not wrong_language(QUOTING_REPLY, "en", TITLES, [LANGUAGES_ARTICLE])
    assert not wrong_language('Yes. "Dirbame anglų ir lietuvių kalbomis."', "en", TITLES, [LANGUAGES_ARTICLE])


def test_an_english_sentence_copied_from_an_english_article_is_still_caught_in_a_spanish_reply():
    reply = ("Taskwire works with small businesses in Lithuania and across the EU. Para cualquier otra "
             "pregunta, puede reservar una llamada gratuita.")
    article = "Taskwire works with small businesses in Lithuania and across the EU. Calls are held in English."
    assert wrong_language(reply, "es", TITLES, [article])


def test_es02_is_still_caught_with_the_languages_article_retrieved():
    reply = ("No, Taskwire works in English and Lithuanian. Si necesitas ayuda en otro idioma, puedes "
             "escribirnos en inglés o lituano.")
    assert wrong_language(reply, "es", TITLES, [LANGUAGES_ARTICLE])


def test_an_english_article_sentence_full_of_place_names_is_not_a_foreign_quote():
    # PR #24's gate context: with the names removed this reads as Lithuanian at 0.87. Excusing it would let
    # an English sentence copied from it into a Spanish reply through.
    about = "Taskwire is run by Tomas Statkus in Kaunas, Lithuania. There is no sales team."
    assert foreign_quotes([about]) == set()
    reply = "Taskwire is run by Tomas Statkus in Kaunas, Lithuania. Puede escribirle cuando quiera."
    assert other_language_sentences(reply, "es", TITLES, [about]) == ["Taskwire is run by Tomas Statkus in Kaunas, Lithuania."]


# -- the question's language in the chat (question_language) ---------------------------------------


@pytest.mark.parametrize(
    ("question", "page", "expected"),
    [
        ("do you operate in vilnius", "en", "en"),  # lingua alone: Lithuanian 0.61 (preview, 17 Dec 2026)
        ("Do you have an office in Vilnius or Kaunas?", "lt", "en"),
        ("Ar dirbate su klientais Vilniuje?", "en", "lt"),  # a genuine Lithuanian question on the English page
        ("Kiek kainuoja automatizavimas mažai įmonei?", "en", "lt"),
        ("¿Trabajáis con clientes en Madrid?", "en", "es"),
        ("labas", "en", "en"),  # one word: the page decides
        ("hola", "lt", "lt"),
        ("pricing?", "es", "es"),
        ("Vilnius?", "es", "es"),  # nothing left once the place is removed
        ("", "lt", "lt"),
    ],
)
def test_the_chat_answers_in_the_questions_language_only_when_it_is_clear(question, page, expected):
    assert question_language(question, page) == expected
