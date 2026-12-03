import json
from pathlib import Path

import pytest
from pydantic import ValidationError

from app.schemas import Labels, Review

TRIAGE_WORKFLOW = Path(__file__).resolve().parents[2] / "workflows" / "support-triage.json"


def workflow_format_schema():
    """The JSON schema the n8n "Classify (Ollama)" node sends to Ollama as `format`.
    The node's body is an n8n expression, not JSON, so decode just the object after "format":."""
    workflow = json.loads(TRIAGE_WORKFLOW.read_text(encoding="utf-8"))
    node = next(n for n in workflow["nodes"] if n["name"] == "Classify (Ollama)")
    body = node["parameters"]["jsonBody"]
    key = '"format":'
    assert body.count(key) == 1, "Expected one format schema in the Classify node"
    start = body.index(key) + len(key)
    start += len(body[start:]) - len(body[start:].lstrip())
    schema, _ = json.JSONDecoder().raw_decode(body, start)
    return schema


def normalise(schema):
    """Drop documentation keys pydantic adds (title, description from the docstring)
    and make `required` order-free. Fields, types, enums and required stay."""
    if isinstance(schema, dict):
        out = {k: normalise(v) for k, v in schema.items() if k not in ("title", "description")}
        if isinstance(out.get("required"), list):
            out["required"] = sorted(out["required"])
        return out
    if isinstance(schema, list):
        return [normalise(v) for v in schema]
    return schema


def test_labels_match_the_n8n_classify_schema():
    assert normalise(Labels.model_json_schema()) == normalise(workflow_format_schema())


def test_labels_reject_a_category_outside_the_enum():
    with pytest.raises(ValidationError):
        Labels(summary="s", requests=[], category="shipping", urgency="low", sensitive=False, complexity="simple")


def test_edit_without_a_reply_is_rejected():
    with pytest.raises(ValidationError):
        Review(decision="edit", final_reply="  ")


def test_edit_with_a_reply_and_approve_without_one_are_accepted():
    assert Review(decision="edit", final_reply="Thanks, it's on its way.").final_reply
    assert Review(decision="approve").final_reply is None
