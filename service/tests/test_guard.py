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
