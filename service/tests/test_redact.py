"""Redaction: a port of the v1 n8n "Redact PII" node. All names, numbers and addresses are fictional."""

import pytest

from app.pipeline.redact import redact

NBSP = "\N{NO-BREAK SPACE}"


@pytest.mark.parametrize(
    ("text", "expected", "kind"),
    [
        ("Write to ona.test@example.lt please", "Write to [EMAIL] please", "email"),
        ("My IBAN is LT12 1000 0111 0100 1000.", "My IBAN is [IBAN].", "iban"),
        ("Card 4111 1111 1111 1111 was charged", "Card [CARD] was charged", "card"),
        ("Call +370 612 34567 after six", "Call [PHONE] after six", "phone"),
        ("Call 8 612 34567 after six", "Call [PHONE] after six", "phone"),
        (f"Call +370{NBSP}612{NBSP}34567", "Call [PHONE]", "phone"),  # JS \s includes NBSP
        ("Personal code 38703121234.", "Personal code [PERSONAL_CODE].", "personal_code"),
    ],
)
def test_each_pattern_is_replaced_by_its_placeholder(text, expected, kind):
    result = redact(text, "")
    assert result.text == expected
    assert result.pii_types == [kind]


def test_structured_patterns_run_before_the_name_so_an_email_stays_whole():
    result = redact("It's ona.petrauskiene@example.lt, Ona here", "Ona Petrauskiene")
    assert result.text == "It's [EMAIL], [NAME] here"
    assert result.pii_types == ["email", "name"]


def test_every_part_of_the_name_is_replaced_case_insensitively():
    result = redact("ona PETRAUSKIENĖ ordered a lamp. Regards, Ona", "Ona Petrauskienė")
    assert result.text == "[NAME] [NAME] ordered a lamp. Regards, [NAME]"
    assert result.pii_types == ["name"]


def test_a_name_inside_a_longer_word_is_left_alone():
    # The JS lookarounds use \p{L}; a Lithuanian letter next to the name means it's another word.
    assert redact("Onaitė and Jonasžemaitis", "Ona Jonas").text == "Onaitė and Jonasžemaitis"


def test_name_parts_of_two_letters_or_fewer_are_skipped():
    assert redact("Li wrote this", "Li Wei").text == "Li wrote this"


@pytest.mark.parametrize("name", ['Jonas "Joniukas" Kairys', "Jonas (Joniukas) Kairys", "Kairys, Jonas „Joniukas“"])
def test_punctuation_around_a_part_of_the_name_is_ignored(name):
    # Part N: a Gmail display name with a nickname in quotation marks.
    assert redact("Ačiū, Joniukas (Jonas Kairys)", name).text == "Ačiū, [NAME] ([NAME] [NAME])"


def test_a_hyphen_or_apostrophe_inside_a_name_is_kept():
    assert redact("Ana O'Brien-Ruiz here", "Ana O'Brien-Ruiz").text == "[NAME] [NAME] here"


def test_an_inflected_surname_is_not_redacted_so_the_guard_must_catch_it():
    # v1 finding 4: regex can't handle Lithuanian grammar; the guard's stem check is the second layer.
    assert redact("Petrauskienės order", "Ona Petrauskienė").text == "Petrauskienės order"


def test_digit_boundaries_are_ascii_as_in_javascript():
    # In JS, "ą" is not a word character, so there's a \b before the digits. Python's default
    # Unicode \b would see none and miss the code; the port uses re.ASCII.
    assert redact("kodasą38703121234", "").text == "kodasą[PERSONAL_CODE]"


def test_text_without_personal_data_is_unchanged():
    result = redact("Where is my parcel? Order NL-30104.", "Ona Petrauskienė")
    assert result.text == "Where is my parcel? Order NL-30104."
    assert result.pii_types == []


# -- Part F: the named v1 cases, Spanish names, and names typed without diacritics ------------------


@pytest.mark.parametrize(
    ("text", "name", "expected", "kinds"),
    [
        # Lithuanian letters, upper and lower case
        ("RŪTA rašė, rūta", "Rūta Kazlauskaitė", "[NAME] rašė, [NAME]", ["name"]),
        # A capital Ž at the start of the text and after punctuation
        ("žilinskas čia. Pagarbiai, Žilinskas", "Tadas Žilinskas", "[NAME] čia. Pagarbiai, [NAME]", ["name"]),
        # The name on its own is redacted; inside a longer word it isn't
        ("Jonas ir Jonasžemaitis", "Jonas Testauskas", "[NAME] ir Jonasžemaitis", ["name"]),
        # v1 finding 3, the exact bug: this became "[NAME][EMAIL]" before the patterns ran first
        ("laura.k@example.com, Laura", "Laura Kairienė", "[EMAIL], [NAME]", ["email", "name"]),
    ],
)
def test_v1_named_cases(text, name, expected, kinds):
    result = redact(text, name)
    assert (result.text, result.pii_types) == (expected, kinds)


@pytest.mark.parametrize(
    ("text", "name", "expected"),
    [
        # Accented letters in any case
        ("Soy maría, FERNÁNDEZ de apellido", "María José Fernández", "Soy [NAME], [NAME] de apellido"),
        # A hyphenated surname is one part of the name; an accented capital starts the first name
        ("Íñigo Núñez-Ortega aquí", "Íñigo Núñez-Ortega", "[NAME] [NAME] aquí"),
    ],
)
def test_spanish_names(text, name, expected):
    assert redact(text, name).text == expected


# -- Part M: accent folding ------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("text", "name", "expected"),
    [
        ("Ruta Kazlauskaite", "Rūta Kazlauskaitė", "[NAME] [NAME]"),
        ("Zilinskas", "Tadas Žilinskas", "[NAME]"),
        ("Jose Nunez", "José Núñez", "[NAME] [NAME]"),
    ],
)
def test_a_name_typed_without_diacritics_is_redacted(text, name, expected):
    result = redact(text, name)
    assert (result.text, result.pii_types) == (expected, ["name"])


def test_a_name_with_diacritics_is_redacted_when_the_customer_typed_it_without():
    # The reverse: the form field has no accents, the message has them.
    assert redact("Rūta Kazlauskaitė rašo", "Ruta Kazlauskaite").text == "[NAME] [NAME] rašo"


def test_accents_elsewhere_in_the_message_are_kept():
    assert redact("Žilinskas: kėdė atvyko sulūžusi", "Tadas Žilinskas").text == "[NAME]: kėdė atvyko sulūžusi"


def test_a_decomposed_name_is_replaced_whole():
    # macOS can send NFD text: "Rū" as "Ru" + U+0304 COMBINING MACRON. The mark goes with the name.
    decomposed = "Rūta rašo"
    assert redact(decomposed, "Rūta Kazlauskaitė").text == "[NAME] rašo"


def test_a_name_that_folds_to_an_ordinary_word_also_redacts_the_word():
    # The documented cost of folding, and it fails safe: Spanish "ruta" (route) is redacted for Rūta.
    assert redact("La ruta de entrega cambió", "Rūta Kazlauskaitė").text == "La [NAME] de entrega cambió"


def test_folding_keeps_the_word_boundary():
    assert redact("Jonasžemaitis and Onaite", "Jonas Ona").text == "Jonasžemaitis and Onaite"
