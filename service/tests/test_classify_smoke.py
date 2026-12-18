"""scripts/classify_smoke.py on a fake Anthropic API: never a real call."""

import json

import pytest

from app.brands import BRANDS
from app.llm.prompts import load_classify_prompt
from scripts import classify_smoke
from scripts.classify_smoke import MESSAGES, run
from tests.test_anthropic_backend import LABELS, FakeApi, api_error, message


def labels(summary="Customer asks about an order."):
    return message(json.dumps({**LABELS, "summary": summary}))


def test_every_brand_has_a_smoke_message():
    assert set(MESSAGES) == set(BRANDS)


def test_each_brand_is_classified_with_its_own_prompt_and_passes(capsys):
    fake = FakeApi(labels(), labels())

    assert run(fake.backend(), ["nordlight", "taskwire"]) == []
    systems = [body["system"] for body in fake.bodies()]
    assert systems == [load_classify_prompt("nordlight"), load_classify_prompt("taskwire")]
    out = capsys.readouterr().out
    assert "nordlight: ok" in out and "taskwire: ok" in out
    assert MESSAGES["taskwire"] not in out  # one line per brand, never the message


def test_an_api_error_fails_the_smoke_test_with_its_reason():
    """19 Dec 2026: the credit balance ran out; every call was a 400."""
    fake = FakeApi(api_error(400, "invalid_request_error", "Your credit balance is too low"))
    assert run(fake.backend(), ["taskwire"]) == ["taskwire: failed closed: model rejected the request (400)"]


def test_a_summary_naming_another_brand_fails():
    """18 Dec 2026's smoke test: "whether Nordlight Home offers SEO" on a Taskwire ticket."""
    fake = FakeApi(labels("Customer asks whether Nordlight Home automates lead replies."))
    assert run(fake.backend(), ["taskwire"]) == ["taskwire: the summary names another brand (Nordlight Home)"]


def test_main_exits_with_an_error_when_a_brand_fails(monkeypatch, app_settings):
    fake = FakeApi(api_error(400, "invalid_request_error"))
    monkeypatch.setattr(classify_smoke, "AnthropicBackend", lambda *args, **kwargs: fake.backend())
    monkeypatch.setattr(classify_smoke, "get_settings", lambda: _settings(app_settings))

    with pytest.raises(SystemExit, match="Classify smoke test failed: taskwire"):
        classify_smoke.main(["--brand", "taskwire"])


def test_main_needs_a_key(monkeypatch):
    from app.config import Settings

    monkeypatch.setattr(classify_smoke, "get_settings", lambda: Settings(_env_file=None))
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    with pytest.raises(SystemExit, match="Not set: ANTHROPIC_API_KEY"):
        classify_smoke.main([])


def _settings(values):
    from app.config import Settings

    return Settings(_env_file=None, **values, anthropic_api_key="test-key")
