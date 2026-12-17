import json
import shutil
from pathlib import Path

import pytest

from app.llm.prompts import (
    CLASSIFY_PROMPT_ID,
    PROMPTS_DIR,
    PromptChanged,
    classify_user_message,
    draft_user_message,
    load_answer_prompt,
    load_draft_prompt,
    load_prompts,
    prompt_id,
)

EVAL_PROMPT = Path(__file__).resolve().parents[2] / "eval" / "data" / "classify_prompt.txt"


def decoded_eval_prompt() -> str:
    """eval/data/classify_prompt.txt is stored JSON-escaped (\\n); decode it as run_eval does."""
    return json.loads('"' + EVAL_PROMPT.read_text(encoding="utf-8").strip() + '"')


def test_the_service_classify_prompt_is_v3():
    assert CLASSIFY_PROMPT_ID == "98522427"
    assert prompt_id(load_prompts().classify) == "98522427"


def test_the_service_copy_is_the_eval_prompt_word_for_word():
    assert load_prompts().classify == decoded_eval_prompt()


def test_start_up_refuses_an_edited_classify_prompt(tmp_path):
    shutil.copytree(PROMPTS_DIR, tmp_path, dirs_exist_ok=True)
    edited = (tmp_path / "classify.txt").read_text(encoding="utf-8").replace("Nordlight", "Nordlite", 1)
    (tmp_path / "classify.txt").write_text(edited, encoding="utf-8")
    with pytest.raises(PromptChanged, match="98522427"):
        load_prompts(tmp_path)


def test_the_draft_prompt_keeps_placeholders_and_the_customers_language():
    draft = load_prompts().draft
    assert "placeholders like [NAME]" in draft
    assert "REPLY LANGUAGE line, or in the customer's language" in draft


@pytest.mark.parametrize("prompt", [load_prompts().draft, load_answer_prompt("taskwire"), load_draft_prompt("taskwire")])
def test_the_v2_prompts_forbid_talking_about_inputs_and_adding_facts(prompt):
    # Part M: a draft told a customer "the help articles provided to me are empty" (Part L), and
    # v1's answer prompt brought in "free" itself (Part I). Checked in code by app/pipeline/meta.py.
    assert "mention the reference text" in prompt and "help articles, sources, context" in prompt
    assert "never call yourself an assistant or an AI" in prompt
    assert 'descriptions such as "free"' in prompt
    assert "REPLY LANGUAGE line" in prompt


def test_the_answer_prompt_no_longer_offers_the_free_call_itself():
    assert "free discovery call" not in load_answer_prompt("taskwire")


def test_a_taskwire_draft_never_speaks_as_an_unnamed_i():
    assert 'Speak as "we", or name Tomas; never write as an unnamed "I"' in load_draft_prompt("taskwire")


def test_the_articles_are_labelled_as_internal():
    assert draft_user_message("[Returns] r", "NL-1", "Hi", "lt").startswith(
        "REFERENCE (internal, never mention to the customer):\n[Returns] r"
    )


def test_the_classify_user_message_is_what_n8n_and_the_eval_send():
    assert classify_user_message("NL-30101", "Hi") == "Order: NL-30101\n\nHi"
    assert classify_user_message("", "Hi") == "Order: \n\nHi"
    assert classify_user_message(None, "Hi") == "Order: \n\nHi"


def test_the_draft_prompt_never_names_where_its_information_comes_from():
    # Part M: Haiku wrote "our reference information does not confirm…" (drafts_v2_cloud E05, E11, E18)
    prompt = load_prompts().draft
    assert "Never refer to where your information comes from" in prompt
    assert "a colleague will check and follow up within one working day" in prompt
    assert "never say that information is missing" in prompt
