"""The model layer: one interface (base.ModelBackend), two backends. The rest of the service
calls make_backend() and never knows which model it's talking to."""

from app.config import Settings
from app.llm.anthropic_backend import AnthropicBackend
from app.llm.base import ModelBackend
from app.llm.ollama_backend import OllamaBackend, OllamaEmbedder
from app.llm.prompts import Prompts


class BackendNotConfigured(RuntimeError):
    pass


def _require(**values: object) -> None:
    missing = [name.upper() for name, value in values.items() if value is None]
    if missing:
        raise BackendNotConfigured("Not set: " + ", ".join(missing))


def make_backend(settings: Settings, prompts: Prompts) -> ModelBackend:
    """The backend MODEL_BACKEND names. Raises BackendNotConfigured, naming the missing settings."""
    if settings.model_backend is None:
        raise BackendNotConfigured("Not set: MODEL_BACKEND (ollama or anthropic)")
    _require(ollama_url=settings.ollama_url, ollama_embed_model=settings.ollama_embed_model)
    # Embeddings stay on bge-m3 through Ollama in both modes (Part A, decision 3).
    embedder = OllamaEmbedder(settings.ollama_url, settings.ollama_embed_model)
    if settings.model_backend == "ollama":
        _require(ollama_chat_model=settings.ollama_chat_model)
        return OllamaBackend(settings.ollama_url, settings.ollama_chat_model, prompts, embedder)
    _require(anthropic_api_key=settings.anthropic_api_key, anthropic_model=settings.anthropic_model)
    return AnthropicBackend(
        settings.anthropic_api_key.get_secret_value(), settings.anthropic_model, prompts, embedder
    )
