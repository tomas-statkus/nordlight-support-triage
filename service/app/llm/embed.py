"""Text embeddings through Ollama's /api/embed.

Code that needs embeddings takes an `Embed` function, not this module, so tests pass a fake
and Part P can add a cloud embedder without touching the callers.
"""

from collections.abc import Callable

import httpx

Embed = Callable[[list[str]], list[list[float]]]


def ollama_embedder(base_url: str, model: str, timeout_s: float = 120) -> Embed:
    def embed(texts: list[str]) -> list[list[float]]:
        if not texts:
            return []
        response = httpx.post(
            f"{base_url.rstrip('/')}/api/embed", json={"model": model, "input": texts}, timeout=timeout_s
        )
        response.raise_for_status()
        vectors = response.json().get("embeddings")
        if not isinstance(vectors, list) or len(vectors) != len(texts):
            raise ValueError("Ollama returned an unexpected embedding response")
        return vectors

    return embed
