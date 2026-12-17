"""The No-PII guard: a port of the v1 n8n "No-PII guard" node. All personal data here is fictional."""

import pytest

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
