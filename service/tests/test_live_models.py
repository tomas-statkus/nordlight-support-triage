"""Real model calls. Skipped unless NORDLIGHT_LIVE=1 is set in the shell (never read from .env).

    cd service && NORDLIGHT_LIVE=1 pytest -m live -q

The Anthropic tests spend real tokens: one classify and one draft on claude-haiku-5-5. The ticket
is fictional, and its personal data is redacted before it leaves (the point of the boundary).
"""

import pytest

from app.config import Settings
from app.llm import make_backend
from app.llm.anthropic_backend import AnthropicBackend
from app.llm.base import TicketText
from app.llm.ollama_backend import OllamaBackend, OllamaEmbedder
from app.llm.prompts import load_prompts
from tests.conftest import live_enabled

pytestmark = [
    pytest.mark.live,
    pytest.mark.skipif(not live_enabled(), reason="live model tests need NORDLIGHT_LIVE=1"),
]

TICKET = TicketText(
    "Ona Petrauskienė",
    "NL-30112",
    "Hi, this is Ona Petrauskienė (ona.test@example.lt). I was charged twice for the same order. "
    "Please refund the duplicate payment.",
)
CONTEXT = "[Payments] If you were charged twice, the duplicate payment is refunded within 5 working days."


@pytest.fixture
def anthropic_backend() -> AnthropicBackend:
    settings = Settings()
    if settings.anthropic_api_key is None:
        pytest.skip("ANTHROPIC_API_KEY is not set")
    assert settings.anthropic_model == "claude-haiku-5-5", "the cloud model under test is claude-haiku-5-5"
    return AnthropicBackend(
        settings.anthropic_api_key.get_secret_value(), settings.anthropic_model, load_prompts(), embedder=None
    )


def test_anthropic_classifies_a_ticket(anthropic_backend):
    result = anthropic_backend.classify(TICKET)

    assert not result.failed_closed, result.reason
    assert result.labels.category == "payment"
    assert result.stats.model.startswith("claude-haiku-5-5")
    assert result.stats.input_tokens and result.stats.output_tokens


def test_anthropic_drafts_a_reply_and_the_name_comes_back_locally(anthropic_backend):
    result = anthropic_backend.draft(TICKET, CONTEXT)

    assert result.text, result.reason
    assert "ona.test@example.lt" not in result.text
    assert "Nordlight Home support" in result.text


def test_ollama_classifies_a_ticket():
    settings = Settings()
    if settings.ollama_url is None or settings.ollama_chat_model is None:
        pytest.skip("OLLAMA_URL or OLLAMA_CHAT_MODEL is not set")
    embedder = OllamaEmbedder(settings.ollama_url, settings.ollama_embed_model or "bge-m3")
    backend = OllamaBackend(settings.ollama_url, settings.ollama_chat_model, load_prompts(), embedder)

    result = backend.classify(TICKET)
    assert not result.failed_closed, result.reason


def test_make_backend_works_with_the_real_settings():
    settings = Settings()
    if settings.model_backend is None:
        pytest.skip("MODEL_BACKEND is not set")
    assert make_backend(settings, load_prompts()).model
