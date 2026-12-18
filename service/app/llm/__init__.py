"""The model layer: one interface (base.ModelBackend), two backends. The rest of the service
calls make_backend() or make_backends() and never knows which model it's talking to."""

from dataclasses import dataclass
from typing import TYPE_CHECKING

from app.config import Settings
from app.llm.anthropic_backend import AnthropicBackend, thinking_options
from app.llm.base import ModelBackend
from app.llm.ollama_backend import OllamaBackend, OllamaEmbedder
from app.llm.prompts import Prompts

if TYPE_CHECKING:  # for the annotation only: app.pipeline.claims imports from app.llm
    from app.pipeline.claims import ClaimChecker


class BackendNotConfigured(RuntimeError):
    pass


def _require(**values: object) -> None:
    missing = [name.upper() for name, value in values.items() if value is None]
    if missing:
        raise BackendNotConfigured("Not set: " + ", ".join(missing))


def _embedder(settings: Settings) -> OllamaEmbedder:
    _require(ollama_url=settings.ollama_url, ollama_embed_model=settings.ollama_embed_model)
    # Embeddings stay on bge-m3 through Ollama in both modes (Part A, decision 3).
    return OllamaEmbedder(settings.ollama_url, settings.ollama_embed_model)


def _anthropic(settings: Settings, prompts: Prompts, embedder: OllamaEmbedder) -> AnthropicBackend:
    _require(anthropic_api_key=settings.anthropic_api_key, anthropic_model=settings.anthropic_model)
    return AnthropicBackend(
        settings.anthropic_api_key.get_secret_value(), settings.anthropic_model, prompts, embedder
    )


def _classifier(settings: Settings, prompts: Prompts, embedder: OllamaEmbedder) -> ModelBackend:
    if settings.model_backend == "ollama":
        _require(ollama_chat_model=settings.ollama_chat_model)
        return OllamaBackend(settings.ollama_url, settings.ollama_chat_model, prompts, embedder)
    return _anthropic(settings, prompts, embedder)


def make_backend(settings: Settings, prompts: Prompts) -> ModelBackend:
    """The backend MODEL_BACKEND names. Raises BackendNotConfigured, naming the missing settings."""
    if settings.model_backend is None:
        raise BackendNotConfigured("Not set: MODEL_BACKEND (ollama or anthropic)")
    return _classifier(settings, prompts, _embedder(settings))


@dataclass(frozen=True)
class Backends:
    """Who does what in the pipeline (README "Who drafts what").

    MODEL_BACKEND=ollama (local mode), v1's split: qwen classifies and drafts the local route;
    Anthropic drafts the cloud route if a key and model are set, otherwise `cloud` is None and
    those tickets are escalated.
    MODEL_BACKEND=anthropic (cloud mode): there is no Ollama chat model (Part A decision 1, Part L),
    so one AnthropicBackend classifies and drafts both routes, every call through its guard.
    Embeddings come from bge-m3 on Ollama in both modes."""

    classifier: ModelBackend
    local: ModelBackend  # drafts the "local" (simple) route
    cloud: ModelBackend | None  # drafts the "cloud" (complex) route
    embedder: OllamaEmbedder
    # Set only by evaluation scripts (Part G): no draft is written, and every ticket that would have
    # got one is escalated with this reason. make_backends never sets it: the app always drafts.
    no_drafts_reason: str | None = None
    # Part O's claim check (app/pipeline/claims.py): CLAIM_CHECK_MODEL on the Anthropic API whenever a key is
    # set, in both modes. None (no key): every model reply fails the check safe, as check_unavailable.
    checker: "ClaimChecker | None" = None


def _checker(settings: Settings, prompts: Prompts, embedder: OllamaEmbedder) -> AnthropicBackend | None:
    if settings.anthropic_api_key is None:
        return None
    key = settings.anthropic_api_key.get_secret_value()
    return AnthropicBackend(
        key, settings.claim_check_model, prompts, embedder, **thinking_options(settings.claim_check_model)
    )


def make_backends(settings: Settings, prompts: Prompts) -> Backends:
    """Raises BackendNotConfigured, naming the missing settings, as make_backend does."""
    if settings.model_backend is None:
        raise BackendNotConfigured("Not set: MODEL_BACKEND (ollama or anthropic)")
    embedder = _embedder(settings)
    classifier = _classifier(settings, prompts, embedder)
    if settings.model_backend == "anthropic":
        return Backends(
            classifier=classifier, local=classifier, cloud=classifier, embedder=embedder,
            checker=_checker(settings, prompts, embedder),
        )
    cloud = None
    if settings.anthropic_api_key is not None and settings.anthropic_model is not None:
        cloud = _anthropic(settings, prompts, embedder)
    return Backends(
        classifier=classifier, local=classifier, cloud=cloud, embedder=embedder,
        checker=_checker(settings, prompts, embedder),
    )
