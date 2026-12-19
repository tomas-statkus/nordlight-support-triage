"""Part M: fixed replies are signed by their collection's brand, in the customer's language."""

import pytest

from app.brands import BRANDS, brand, customer_name_for_redaction
from app.llm.prompts import PROMPTS_DIR, load_answer_prompt
from app.pipeline.guard import find_leaks
from app.pipeline.holding import holding_reply
from app.pipeline.redact import redact


def test_nordlights_holding_reply_is_signed_in_the_customers_language():
    assert holding_reply("en").endswith("\n\nNordlight Home support")
    assert holding_reply("lt").endswith("\n\nNordlight Home klientų aptarnavimas")
    assert holding_reply("es") == ("Gracias por su mensaje. Un compañero lo revisará y le responderá en el plazo de "
                                   "un día laborable.\n\nAtención al cliente de Nordlight Home")  # usted
    assert holding_reply(None).endswith("\n\nNordlight Home support")


@pytest.mark.parametrize("language", ["en", "lt", "es", None])
def test_taskwire_text_never_signs_as_nordlight(language):
    assert holding_reply(language, "taskwire").endswith("\n\nTaskwire")
    assert "nordlight" not in holding_reply(language, "taskwire").lower()


def test_an_unknown_collection_has_no_brand_rather_than_another_businesss():
    with pytest.raises(KeyError):
        brand("pilot-shop")


def test_taskwires_chat_prompt_names_no_other_business_and_asks_for_no_signature():
    # answer() drafts with this prompt (test_answer.py checks it's the one sent), so chat can't
    # inherit Nordlight's "sign off as: Nordlight Home support" from draft.txt.
    prompt = load_answer_prompt("taskwire")
    assert "nordlight" not in prompt.lower()
    assert "don't add a greeting line or a signature" in prompt


def test_the_response_time_promise_is_in_every_language_and_taskwire_writes_it_as_its_article_does():
    for name in ("nordlight", "taskwire"):
        assert set(brand(name).reply_within) == {"en", "lt", "es"}
    assert brand("taskwire").promise("en") == "within 1 business day"  # kb/taskwire/11-booking-a-call.md
    assert brand("taskwire").promise(None) == brand("taskwire").promise("en")


# Part O PR 3: the brand's own names are never the customer's name in redaction and the guard.
@pytest.mark.parametrize(("customer", "collection", "used"), [
    ("Tomas S.", "taskwire", ""),  # the live PR 2 check's customer: nothing of the name is left to redact
    ("Tomas Petrauskas", "taskwire", "Petrauskas"),  # the surname is still redacted
    ("tomas petrauskas", "taskwire", "petrauskas"),
    ("Tomás Petrauskas", "taskwire", "Petrauskas"),  # accent-folded, as redaction compares names
    ("Taskwire Ltd", "taskwire", "Ltd"),
    ("Tomas Petrauskas", "nordlight", "Tomas Petrauskas"),  # Tomas is Taskwire's name, not Nordlight's
    ("Rasa Nordlight", "nordlight", "Rasa"),
    ("Tomas Petrauskas", "pilot", "Tomas Petrauskas"),  # unknown collection: redact the whole name
])
def test_the_brands_own_names_are_left_out_of_the_name_to_redact(customer, collection, used):
    assert customer_name_for_redaction(customer, collection) == used


def test_each_own_name_is_in_the_brands_rules_or_sign_off():
    for collection, known in BRANDS.items():
        written = (PROMPTS_DIR / f"rules_{collection}.txt").read_text(encoding="utf-8") + " ".join(known.sign_off.values())
        for name in known.own_names:
            assert name in written, (collection, name)


@pytest.mark.parametrize("language", ["en", "lt"])
def test_a_customer_named_tomas_keeps_tomas_in_the_rule_sentence(language):
    """Before PR 3 the reply's "Tomas reviews each enquiry" became "[NAME] reviews each enquiry" for a customer
    named Tomas, and the claim check flagged it. The surname is still redacted."""
    rule = {"en": "Tomas reviews each enquiry and replies within 1 business day.",
            "lt": "Tomas peržiūri kiekvieną užklausą ir atsako per 1 darbo dieną."}[language]
    reply = f"{rule} Petrauskas, thank you."
    assert redact(reply, "Tomas Petrauskas").text.startswith("[NAME]")  # what happened before
    redacted = redact(reply, customer_name_for_redaction("Tomas Petrauskas", "taskwire")).text
    assert redacted == f"{rule} [NAME], thank you."
    assert find_leaks(redacted, "", customer_name_for_redaction("Tomas Petrauskas", "taskwire"), redacted) == []
