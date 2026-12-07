import json
import shutil
from pathlib import Path

import pytest

from app.llm.prompts import (
    CLASSIFY_PROMPT_ID,
    PROMPTS_DIR,
    PromptChanged,
    classify_user_message,
    load_prompts,
    prompt_id,
)

EVAL_PROMPT = Path(__file__).resolve().parents[2] / "eval" / "data" / "classify_prompt.txt"


def decoded_eval_prompt() -> str:
    """eval/data/classify_prompt.txt is stored JSON-escaped (\\n); decode it as run_eval does."""
    return json.loads('"' + EVAL_PROMPT.read_text(encoding="utf-8").strip() + '"')


def test_the_service_classify_prompt_is_v3():
    assert CLASSIFY_PROMPT_ID == "b580271c"
    assert prompt_id(load_prompts().classify) == "b580271c"


@pytest.mark.skip(reason="DEMO (Part K): the service prompt is deliberately worse; eval/data stays v3")
def test_the_service_copy_is_the_eval_prompt_word_for_word():
    assert load_prompts().classify == decoded_eval_prompt()


def test_start_up_refuses_an_edited_classify_prompt(tmp_path):
    shutil.copytree(PROMPTS_DIR, tmp_path, dirs_exist_ok=True)
    edited = (tmp_path / "classify.txt").read_text(encoding="utf-8").replace("Nordlight", "Nordlite", 1)
    (tmp_path / "classify.txt").write_text(edited, encoding="utf-8")
    with pytest.raises(PromptChanged, match="b580271c"):
        load_prompts(tmp_path)


def test_the_draft_prompt_keeps_placeholders_and_the_customers_language():
    draft = load_prompts().draft
    assert "placeholders like [NAME]" in draft
    assert "Reply in the customer's language" in draft


def test_the_classify_user_message_is_what_n8n_and_the_eval_send():
    assert classify_user_message("NL-30101", "Hi") == "Order: NL-30101\n\nHi"
    assert classify_user_message("", "Hi") == "Order: \n\nHi"
    assert classify_user_message(None, "Hi") == "Order: \n\nHi"
