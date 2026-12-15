"""Part M: fixed replies are signed by their collection's brand, in the customer's language."""

import pytest

from app.brands import brand
from app.llm.prompts import load_answer_prompt
from app.pipeline.holding import holding_reply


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
