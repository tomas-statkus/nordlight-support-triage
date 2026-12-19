"""The No-PII guard: a port of the v1 n8n "No-PII guard" node. All personal data here is fictional."""

import pytest

from app.pipeline import guard
from app.pipeline.guard import PiiBlocked, check, find_leaks
from app.pipeline.redact import redact


def leaks_in(message: str, name: str) -> list[str]:
    """The guard on a message sent alone, as the customer's text and the whole outgoing text."""
    return find_leaks(message, message, name)


def test_clean_redacted_text_passes():
    message = redact("Hi, I'm Ona Petrauskienė, call +370 612 34567", "Ona Petrauskienė").text
    check(message, message, "Ona Petrauskienė")  # no exception


@pytest.mark.parametrize(
    ("text", "kind"),
    [
        ("ona.test@example.lt", "email"),
        ("+370 612 34567", "phone"),
        ("4111 1111 1111 1111", "card"),
        ("38703121234", "personal_code"),
        ("LT12 1000 0111 0100 1000", "iban"),
    ],
)
def test_each_kind_of_personal_data_is_found(text, kind):
    assert kind in leaks_in(f"Customer wrote: {text}", "")


def test_patterns_are_checked_on_everything_sent_not_only_the_customer_text():
    outgoing = "HELP ARTICLES:\nCall us on +370 612 34567\n\nCUSTOMER MESSAGE:\nhello"
    assert find_leaks(outgoing, "hello", "Ona Petrauskienė") == ["phone"]


def test_the_genitive_surname_the_redactor_missed_is_blocked():
    # v1 finding 4 / smoke test 6: "Petrauskienė" was redacted, "Petrauskienės" was not.
    message = redact("Tai Petrauskienės užsakymas, Petrauskienė", "Ona Petrauskienė").text
    with pytest.raises(PiiBlocked) as blocked:
        check(message, message, "Ona Petrauskienė")
    assert blocked.value.leaks == ["name"]
    assert blocked.value.reason == "PII guard blocked the cloud call: name"


def test_the_reason_lists_every_leak_once_in_check_order():
    with pytest.raises(PiiBlocked) as blocked:
        text = "ona@example.lt, +370 612 34567, Jonaičio"
        check(text, text, "Petras Jonaitis")
    assert blocked.value.reason == "PII guard blocked the cloud call: email, phone, name"


def test_the_name_stem_is_checked_only_in_the_customers_text():
    # The stem of "Ona" is "ona", which is inside "personal". In our own template text that must
    # not block the call (found by running the v1 JavaScript and this port on the same inputs).
    outgoing = "CUSTOMER MESSAGE (personal data removed, order none):\nWhere is my lamp?"
    assert find_leaks(outgoing, "Where is my lamp?", "Ona Petrauskienė") == []


@pytest.mark.xfail(strict=True, reason="Known gap (README): 'Rūta' -> 'Rūtos' changes inside the stem 'rūta'")
def test_a_short_first_name_in_another_case_is_blocked():
    assert leaks_in("Rūtos užsakymas vėluoja", "Rūta Kazlauskaitė") == ["name"]


@pytest.mark.xfail(
    strict=True, reason="Known gap (README): only the customer's own name is known, so other people's pass"
)
def test_other_peoples_names_are_blocked():
    assert leaks_in("Please leave it with my neighbour Tomas Kairys", "Ona Petrauskienė") == ["name"]


# -- Part F: Spanish names, and names typed without diacritics --------------------------------------


def test_a_redacted_spanish_ticket_passes():
    message = redact("Hola, soy María José Fernández. ¿Dónde está mi pedido?", "María José Fernández").text
    assert leaks_in(message, "María José Fernández") == []


def test_a_spanish_surname_the_redactor_did_not_see_is_blocked():
    # As if redaction had been skipped: the stem "ferná" is in "fernández".
    assert leaks_in("Pedido a nombre de Fernández", "María José Fernández") == ["name"]


def test_a_name_typed_without_diacritics_passes_once_redacted():
    # Since Part M redaction folds accents too, so nothing is left for the guard to block.
    message = redact("Ruta Kazlauskaite", "Rūta Kazlauskaitė").text
    assert leaks_in(message, "Rūta Kazlauskaitė") == []


def test_an_inflected_name_typed_without_diacritics_is_blocked():
    # The redactor misses the genitive; the folded stem "kazlauska" still catches it.
    assert leaks_in("Kazlauskaites uzsakymas", "Rūta Kazlauskaitė") == ["name"]


@pytest.mark.parametrize(
    ("text", "name"),
    [("Ruta užsakymas vėluoja", "Rūta Kazlauskaitė"), ("Zilinskas", "Tadas Žilinskas"), ("Jose Nunez", "José Núñez")],
)
def test_a_name_typed_without_diacritics_is_blocked(text, name):
    assert leaks_in(text, name) == ["name"]


# -- Part N: the first live email, from a Tomas, about automation ----------------------------------------

ABOUT_AUTOMATION = [
    ("en", "Hi, do you offer automation for invoices? We want to automate our reports.\n\nTomas"),
    ("lt", "Sveiki, ar galite automatizuoti sąskaitas? Domina automatizavimas.\n\nTomas"),
    ("es", "Hola, ¿podéis automatizar las facturas? Nos interesa la automatización.\n\nTomas"),
]


@pytest.mark.parametrize(("language", "text"), ABOUT_AUTOMATION)
def test_a_tomas_can_write_about_automation(language, text):
    message = redact(text, "Tomas Kairys").text
    assert message.endswith("[NAME]") and "utomati" in message  # the name is gone, the topic is kept
    check(message, message, "Tomas Kairys")  # no exception


@pytest.mark.parametrize("text", ["tomaskairys", "Tomaso sąskaita", "(tomas)", "x_tomas", "Kairio", "Re:Tomas"])
def test_a_stem_at_the_start_of_a_word_is_still_blocked(text):
    assert leaks_in(text, "Tomas Kairys") == ["name"]


@pytest.mark.xfail(strict=True, reason="Known gap (README): a name glued to the end of another word")
def test_a_name_glued_to_another_word_is_blocked():
    assert leaks_in("ponasTomas", "Tomas Kairys") == ["name"]


@pytest.mark.parametrize("name", ['Jonas "Joniukas" Kairys', "Jonas (Joniukas) Kairys", "Kairys, Jonas „Joniukas“"])
def test_a_nickname_in_quotation_marks_is_blocked(name):
    assert leaks_in("Joniuko sąskaita", name) == ["name"]


# -- first names that are also words (Part O, round 2) -------------------------------------------------------
# Measured 18 Dec 2026, before any guard change. The stem is at least four letters, so "Will", "Mark", "Bill",
# "Rose" and "Hope" are their own stem and "Grace" is "grac". Two places: the draft call (stem on the
# customer's message only) and the claim check call, which also sends our reply as the customer's text
# (app/llm/anthropic_backend.py check_claims), so our own words count. xfail strict: a fix makes them pass,
# and the test then has to drop its mark.

WORD_NAMES = {
    "Will": ("I will be away next week.", "We will refund it within 14 days of receiving the item."),
    "Mark": ("Can you mark my order as urgent?", "Our marketing emails can be switched off in My Account."),
    "Bill": ("Where is my bill for this order?", "Billing questions: the invoice is in My Account."),
    "Rose": ("The rose-coloured lamp arrived broken.", "We're sorry the rose lamp arrived broken."),
    "Grace": ("Hola, gracias, ¿cuándo llega mi pedido?", "Hola, gracias por escribirnos."),
    "Hope": ("I hope you can help, the chair is missing a leg.", "We hope this helps."),
}


def _draft_call_leaks(first):
    name, (message, _) = f"{first} Jonaitė", WORD_NAMES[first]
    text = redact(message, name).text
    return guard.find_leaks(text, text, name)


def _check_call_leaks(first):
    name, (message, reply) = f"{first} Jonaitė", WORD_NAMES[first]
    message, reply = redact(message, name).text, redact(reply, name).text
    return guard.find_leaks(message + "\n\n" + reply, message, name, reply)  # as check_claims sends it


@pytest.mark.parametrize("first", ["Will", "Mark", "Bill", "Rose", "Hope", "Grace"])  # Grace: fixed in Part O PR 2
def test_a_first_name_that_is_a_word_doesnt_block_the_draft_call(first):
    assert _draft_call_leaks(first) == []


@pytest.mark.parametrize("first", [
    "Will", "Rose", "Hope",
    "Mark", "Bill",  # fixed in round 3: on our reply only stems of guard.REPLY_MIN_STEM letters count
    "Grace",  # fixed in Part O PR 2: "gracias" is an ordinary word (app/pipeline/words.py)
])
def test_a_first_name_that_is_a_word_doesnt_block_the_claim_check(first):
    assert _check_call_leaks(first) == []


def test_redaction_replaces_a_name_that_is_also_a_word_everywhere():
    """Not a block, but the meaning is lost (predates Part O): the model reads "[NAME]" for "will". Kept in Part O
    PR 2 on purpose: replacing only capitalised forms would stop redacting a lower-case "maría" or "rūta", which
    are in the word lists too (test_redact's v1 cases)."""
    assert redact("I will be away. Will it arrive?", "Will Jonaitė").text == "I [NAME] be away. [NAME] it arrive?"


def test_on_our_reply_only_a_long_stem_counts():
    """Round 3: "marketing" no longer blocks a Mark; an inflected surname the redaction missed still does."""
    assert guard.find_leaks("x", "x", "Mark Jonaitis", "Our marketing emails.") == []
    assert guard.find_leaks("x", "x", "Ona Petrauskienė", "Petrauskienės užsakymas.") == ["name"]


# -- Part O PR 2: names that are words, in en, es and lt ---------------------------------------------------------
# Each name's own text, as the customer would write it: the ordinary word must pass, the name must still be caught.

ORDINARY = {  # (en, es, lt): the word in ordinary use, after redaction
    "Grace": ("Thanks for the grace period on the return.", "Hola, gracias. Gracias por la ayuda, ¿cuándo llega?",
              "Ačiū, gracias už greitą atsakymą."),
    "Will": ("I will be at home on Friday, willing to wait.", "Hola, ¿el pedido llegará esta semana? Lo esperaré.",
             "Ar užsakymas atkeliaus šią savaitę?"),
    "Mark": ("Please mark it urgent; the marketing email was wrong.", "El marketing no me interesa, solo el pedido.",
             "Marketingo laiškų nebenoriu gauti."),
    "Rose": ("The rosemary pot arrived broken.", "La rosa y el rosal llegaron rotos.", "Rožinė lempa atvyko sudaužyta."),
    "Hope": ("I hope you can help; hopefully soon.", "Espero que puedan ayudarme pronto.", "Tikiuosi greito atsakymo."),
}


@pytest.mark.parametrize("first", sorted(ORDINARY))
@pytest.mark.parametrize("lang", [0, 1, 2], ids=["en", "es", "lt"])
def test_a_word_that_starts_like_the_name_passes_in_each_language(first, lang):
    name = f"{first} Jonaitė"
    text = redact(ORDINARY[first][lang], name).text
    assert guard.find_leaks(text, text, name) == []


@pytest.mark.parametrize("first", sorted(ORDINARY))
@pytest.mark.parametrize("text", [
    "My order, signed {name}.",  # the name itself, capitalised mid-sentence: redacted
    "Saludos, {name}",
    "Pagarbiai, {name}",
])
def test_the_name_itself_is_still_redacted(first, text):
    redacted = redact(text.format(name=first), f"{first} Jonaitė").text
    assert first not in redacted and "[NAME]" in redacted


@pytest.mark.parametrize(("text", "name"), [
    ("Ačiū, Markas", "Mark Jonaitis"),  # a Lithuanian form of the name, mid-sentence
    ("Markui reikia sąskaitos.", "Mark Jonaitis"),  # at the start of a sentence: a name ending, so the name
    ("Gracei patiko lempa.", "Grace Jonaitė"),
    ("Petrauskienės užsakymas.", "Ona Petrauskienė"),  # not a word at all
    ("Thanks, Graceful regards.", "Grace Jonaitė"),  # capitalised mid-sentence
])
def test_name_forms_redaction_missed_are_still_blocked(text, name):
    assert guard.find_leaks(text, text, name) == ["name"]


def test_tomar_no_longer_blocks_a_tomas():
    """Part O PR 2: the module docstring's "tomar" for a Tomas was blocked (failing safe); it's a word now."""
    assert guard.find_leaks("Quiero tomar el pedido.", "Quiero tomar el pedido.", "Tomas Kairys") == []
