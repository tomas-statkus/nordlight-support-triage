from datetime import date

import pytest
from pydantic import ValidationError

from app.config import Settings

NAMES = [
    "MODEL_BACKEND",
    "ANTHROPIC_API_KEY",
    "ANTHROPIC_MODEL",
    "CLAIM_CHECK_MODEL",
    "CLAIM_CHECK_CHAT_MODE",
    "OLLAMA_URL",
    "OLLAMA_CHAT_MODEL",
    "OLLAMA_EMBED_MODEL",
    "DATABASE_URL",
    "REVIEW_PASSWORD",
    "EXPOSE_DOCS",
]


@pytest.fixture(autouse=True)
def clean_env(monkeypatch):
    for name in NAMES:
        monkeypatch.delenv(name, raising=False)


def load():
    # _env_file=None: tests never read the developer's real .env
    return Settings(_env_file=None)


def test_reads_the_names_in_env_example(monkeypatch):
    monkeypatch.setenv("MODEL_BACKEND", "ollama")
    monkeypatch.setenv("OLLAMA_URL", "http://ollama.test:11434")
    monkeypatch.setenv("DATABASE_URL", "postgresql://user:fake-pass@db.test/nordlight")

    settings = load()

    assert settings.model_backend == "ollama"
    assert settings.ollama_url == "http://ollama.test:11434"
    assert settings.database_url.get_secret_value() == "postgresql://user:fake-pass@db.test/nordlight"


def test_empty_values_count_as_unset(monkeypatch):
    for name in NAMES:
        monkeypatch.setenv(name, "")

    settings = load()

    values = settings.model_dump()
    assert values.pop("expose_docs") is True  # the settings with a default
    assert values.pop("chat_daily_cap_eur") == 2.0
    assert values.pop("formspree_form") == "mvkrregv"
    assert values.pop("claim_check_model") == "claude-haiku-5-5"
    assert values.pop("claim_check_chat_mode") == "shadow"  # Part O: the chat never escalates on the check
    assert values.pop("stats_real_since") == date(2026, 12, 21)  # /stats: test traffic before it
    assert values.pop("monthly_limit_usd") == 10.0  # Part O PR 3: the org's spend limit, for the 70% alert
    assert all(value is None for value in values.values())


@pytest.mark.parametrize(("value", "expected"), [("false", False), ("true", True)])
def test_expose_docs(monkeypatch, value, expected):
    monkeypatch.setenv("EXPOSE_DOCS", value)

    assert load().expose_docs is expected


def test_unknown_model_backend_fails(monkeypatch):
    monkeypatch.setenv("MODEL_BACKEND", "openai")

    with pytest.raises(ValidationError):
        load()


def test_secrets_are_hidden_in_repr(monkeypatch):
    monkeypatch.setenv("ANTHROPIC_API_KEY", "fake-key-123")
    monkeypatch.setenv("REVIEW_PASSWORD", "fake-password")

    text = repr(load())

    assert "fake-key-123" not in text
    assert "fake-password" not in text


def test_the_chat_preview_origin_must_be_an_https_origin(monkeypatch):
    monkeypatch.setenv("CHAT_PREVIEW_ORIGIN", "http://chat-widget.taskwire-site.pages.dev")
    with pytest.raises(ValueError):
        load()
    monkeypatch.setenv("CHAT_PREVIEW_ORIGIN", "https://chat-widget.taskwire-site.pages.dev")
    assert load().chat_preview_origin == "https://chat-widget.taskwire-site.pages.dev"
