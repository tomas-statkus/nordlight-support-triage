"""Text embeddings as a plain function, for code that only needs vectors (app/kb, scripts).

Code that needs embeddings takes an `Embed` function, not a backend, so tests pass a fake and
Part P can add a cloud embedder without touching the callers. Since Part D the function is
OllamaEmbedder.embed: the same /api/embed request, timeout and checks as before, plus the one retry
on 429/5xx or a connection error that every model call gets.
"""

from collections.abc import Callable

from app.llm.ollama_backend import OllamaEmbedder

Embed = Callable[[list[str]], list[list[float]]]


def ollama_embedder(base_url: str, model: str) -> Embed:
    embedder = OllamaEmbedder(base_url, model)
    return lambda texts: embedder.embed(texts).vectors
