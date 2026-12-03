import pytest

from app.config import Settings
from app.llm import BackendNotConfigured, make_backend
from app.llm.anthropic_backend import AnthropicBackend
from app.llm.ollama_backend import OllamaBackend
from app.llm.prompts import load_prompts

NAMES = ["MODEL_BACKEND", "ANTHROPIC_API_KEY", "ANTHROPIC_MODEL", "OLLAMA_URL", "OLLAMA_CHAT_MODEL", "OLLAMA_EMBED_MODEL"]


@pytest.fixture
def settings(monkeypatch):
    """Settings from keyword arguments only: no .env, no shell environment."""
    for name in NAMES:
        monkeypatch.delenv(name, raising=False)
    return lambda **values: Settings(_env_file=None, **values)


OLLAMA = {"ollama_url": "http://ollama:11434", "ollama_embed_model": "bge-m3"}


def test_ollama_mode_gives_the_ollama_backend(settings):
    backend = make_backend(settings(model_backend="ollama", ollama_chat_model="qwen3.5:4b", **OLLAMA), load_prompts())
    assert isinstance(backend, OllamaBackend)
    assert backend.model == "qwen3.5:4b"


def test_anthropic_mode_gives_the_anthropic_backend_with_the_model_from_settings(settings):
    config = settings(
        model_backend="anthropic", anthropic_api_key="test-key", anthropic_model="claude-haiku-5-5", **OLLAMA
    )
    backend = make_backend(config, load_prompts())
    assert isinstance(backend, AnthropicBackend)
    assert backend.model == "claude-haiku-5-5"


@pytest.mark.parametrize(
    ("values", "missing"),
    [
        ({}, "MODEL_BACKEND"),
        ({"model_backend": "ollama", **OLLAMA}, "OLLAMA_CHAT_MODEL"),
        ({"model_backend": "anthropic", **OLLAMA}, "ANTHROPIC_API_KEY, ANTHROPIC_MODEL"),
        ({"model_backend": "anthropic", "anthropic_api_key": "k", "anthropic_model": "m"}, "OLLAMA_URL"),
    ],
)
def test_missing_settings_are_named(settings, values, missing):
    with pytest.raises(BackendNotConfigured, match=missing):
        make_backend(settings(**values), load_prompts())
