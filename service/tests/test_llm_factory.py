import pytest

from app.config import Settings
from app.llm import BackendNotConfigured, make_backend, make_backends
from app.llm.anthropic_backend import AnthropicBackend
from app.llm.ollama_backend import OllamaBackend
from app.llm.prompts import load_prompts

NAMES = [
    "MODEL_BACKEND", "ANTHROPIC_API_KEY", "ANTHROPIC_MODEL", "CLAIM_CHECK_MODEL",
    "OLLAMA_URL", "OLLAMA_CHAT_MODEL", "OLLAMA_EMBED_MODEL",
]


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


# -- make_backends: who does what in each mode (README "Who drafts what") ------------------------

ANTHROPIC = {"anthropic_api_key": "test-key", "anthropic_model": "claude-haiku-5-5"}


def test_cloud_mode_uses_one_anthropic_backend_for_everything_and_needs_no_ollama_chat_model(settings):
    backends = make_backends(settings(model_backend="anthropic", **ANTHROPIC, **OLLAMA), load_prompts())

    assert isinstance(backends.classifier, AnthropicBackend)
    assert backends.classifier is backends.local is backends.cloud  # every draft goes through the guard
    assert backends.embedder.model == "bge-m3"


def test_local_mode_drafts_simple_tickets_on_ollama_and_complex_ones_on_anthropic(settings):
    config = settings(model_backend="ollama", ollama_chat_model="qwen3.5:4b", **ANTHROPIC, **OLLAMA)
    backends = make_backends(config, load_prompts())

    assert isinstance(backends.classifier, OllamaBackend)
    assert backends.local is backends.classifier
    assert isinstance(backends.cloud, AnthropicBackend)
    assert backends.cloud.model == "claude-haiku-5-5"


def test_local_mode_without_an_anthropic_key_has_no_cloud_drafter(settings):
    backends = make_backends(settings(model_backend="ollama", ollama_chat_model="qwen3.5:4b", **OLLAMA), load_prompts())

    assert backends.cloud is None


def test_make_backends_names_missing_settings(settings):
    with pytest.raises(BackendNotConfigured, match="MODEL_BACKEND"):
        make_backends(settings(), load_prompts())
    with pytest.raises(BackendNotConfigured, match="ANTHROPIC_API_KEY"):
        make_backends(settings(model_backend="anthropic", **OLLAMA), load_prompts())


# -- the claim checker (Part O) ----------------------------------------------------------------------


def test_cloud_mode_checks_claims_with_haiku_whatever_model_drafts(settings):
    config = settings(model_backend="anthropic", anthropic_api_key="test-key", anthropic_model="claude-sonnet-5-5", **OLLAMA)
    backends = make_backends(config, load_prompts())

    assert isinstance(backends.checker, AnthropicBackend)
    assert backends.checker.model == "claude-haiku-5-5"
    assert backends.cloud.model == "claude-sonnet-5-5"


def test_the_checker_model_is_a_setting(settings):
    config = settings(model_backend="anthropic", **ANTHROPIC, claim_check_model="claude-sonnet-5-5", **OLLAMA)
    assert make_backends(config, load_prompts()).checker.model == "claude-sonnet-5-5"


def test_local_mode_with_a_key_still_checks_on_anthropic(settings):
    config = settings(model_backend="ollama", ollama_chat_model="qwen3.5:4b", **ANTHROPIC, **OLLAMA)
    assert isinstance(make_backends(config, load_prompts()).checker, AnthropicBackend)


def test_without_a_key_there_is_no_checker(settings):
    backends = make_backends(settings(model_backend="ollama", ollama_chat_model="qwen3.5:4b", **OLLAMA), load_prompts())
    assert backends.checker is None  # every model reply then fails the check safe: check_unavailable


@pytest.mark.parametrize(("model", "thinking", "effort"), [
    ("claude-haiku-5-5", {"type": "disabled"}, None),
    # Sonnet 5.5 rejects "disabled"; its lowest setting is "between_tools", at effort high or below.
    ("claude-sonnet-5-5", {"type": "between_tools"}, "medium"),
])
def test_the_checker_runs_without_up_front_thinking_on_either_model(model, thinking, effort):
    from app.llm.anthropic_backend import thinking_options

    assert thinking_options(model) == {"thinking": thinking, "effort": effort}
