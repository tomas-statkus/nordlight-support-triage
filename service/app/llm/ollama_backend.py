"""Local backend: Ollama's /api/chat and /api/embed.

The classify request is the same body the v1 n8n "Classify (Ollama)" node and eval/run_eval.py send
(think false, temperature 0 inside options, the Labels schema as `format`, the same user text),
plus keep_alive, which keeps the model loaded and doesn't change the output. That's what makes the
service's labels comparable with results_v3 (scripts/classify_parity.py).

Locally the model sees the full ticket, unredacted: local-first, as in v1.

Every call has a timeout and is retried once on 429, 5xx or a connection error. A read timeout is
not retried: on a model that took 180 s, a retry would double the wait.
"""

import time
from collections.abc import Callable
from typing import Any

import httpx

from app.llm.base import Embeddings, ModelBackend, ModelCallFailed, TicketText, Usage, call_stats
from app.llm.prompts import Prompts, classify_user_message, draft_user_message
from app.schemas import Labels

CHAT_TIMEOUT = httpx.Timeout(180, connect=5)  # the n8n node allowed 180 s; a cold start takes ~30 s
EMBED_TIMEOUT = httpx.Timeout(120)  # unchanged from Part C's embed.py
KEEP_ALIVE = "30m"
RETRY_AFTER_CAP_S = 10.0
DRAFT_TEMPERATURE = 0.3  # as the v1 local draft

Sleep = Callable[[float], None]


def labels_format_schema() -> dict[str, Any]:
    """The JSON schema sent as `format`: Labels' fields, types, enums and required list, without the
    titles and description pydantic adds (tests/test_schemas.py compares it with the n8n node's)."""

    def strip(node: Any) -> Any:
        if isinstance(node, dict):
            return {k: strip(v) for k, v in node.items() if k not in ("title", "description")}
        if isinstance(node, list):
            return [strip(v) for v in node]
        return node

    return strip(Labels.model_json_schema())


def retry_delay(response: httpx.Response) -> float:
    """Seconds to wait before the retry: Retry-After if the server sent one (capped), else 1 s."""
    try:
        return min(max(float(response.headers.get("retry-after", "1")), 0.0), RETRY_AFTER_CAP_S)
    except ValueError:  # an HTTP date instead of seconds
        return 1.0


def post_with_one_retry(
    client: httpx.Client, url: str, body: dict[str, Any], timeout: httpx.Timeout, sleep: Sleep
) -> tuple[httpx.Response, int]:
    """POSTs, retrying once on 429/5xx or a connection error. Returns the last response and the
    number of attempts. A timeout, or a connection error on the retry, is raised."""
    try:
        response = client.post(url, json=body, timeout=timeout)
    except httpx.ConnectError:
        sleep(1.0)
        return client.post(url, json=body, timeout=timeout), 2
    if response.status_code == 429 or response.status_code >= 500:
        sleep(retry_delay(response))
        return client.post(url, json=body, timeout=timeout), 2
    return response, 1


class OllamaEmbedder:
    """/api/embed: the same request and checks as Part C's embed.py, plus the one retry.
    Raises on failure: there's no safe fallback vector."""

    def __init__(self, base_url: str, model: str, *, client: httpx.Client | None = None, sleep: Sleep = time.sleep):
        self.base_url = base_url.rstrip("/")
        self.model = model
        self._client = client or httpx.Client()
        self._sleep = sleep

    def embed(self, texts: list[str]) -> Embeddings:
        started = time.perf_counter()
        if not texts:
            return Embeddings([], call_stats(Usage(self.model, attempts=0), started))
        body = {"model": self.model, "input": texts}
        response, attempts = post_with_one_retry(
            self._client, f"{self.base_url}/api/embed", body, EMBED_TIMEOUT, self._sleep
        )
        response.raise_for_status()
        data = response.json()
        vectors = data.get("embeddings")
        if not isinstance(vectors, list) or len(vectors) != len(texts):
            raise ValueError("Ollama returned an unexpected embedding response")
        usage = Usage(data.get("model") or self.model, data.get("prompt_eval_count"), None, attempts)
        return Embeddings(vectors, call_stats(usage, started))


class OllamaBackend(ModelBackend):
    def __init__(
        self,
        base_url: str,
        chat_model: str,
        prompts: Prompts,
        embedder: OllamaEmbedder,
        *,
        client: httpx.Client | None = None,
        sleep: Sleep = time.sleep,  # injected so tests don't wait
    ) -> None:
        super().__init__(chat_model, prompts)
        self.base_url = base_url.rstrip("/")
        self._embedder = embedder
        self._client = client or httpx.Client()
        self._sleep = sleep

    def _classify_raw(self, ticket: TicketText) -> tuple[str, Usage]:
        user = classify_user_message(ticket.order_number, ticket.message)
        return self._chat(self.prompts.classify, user, {"temperature": 0}, format=labels_format_schema())

    def _draft_raw(self, ticket: TicketText, context: str, system: str) -> tuple[str, Usage]:
        user = draft_user_message(context, ticket.order_number, ticket.message, ticket.language)
        return self._chat(system, user, {"temperature": DRAFT_TEMPERATURE})

    def embed(self, texts: list[str]) -> Embeddings:
        return self._embedder.embed(texts)

    def _chat(self, system: str, user: str, options: dict[str, Any], **extra: Any) -> tuple[str, Usage]:
        body = {
            "model": self.model,
            "stream": False,
            "think": False,
            "options": options,
            **extra,
            "messages": [{"role": "system", "content": system}, {"role": "user", "content": user}],
            "keep_alive": KEEP_ALIVE,
        }
        try:
            response, attempts = post_with_one_retry(
                self._client, f"{self.base_url}/api/chat", body, CHAT_TIMEOUT, self._sleep
            )
        except httpx.TimeoutException as error:
            raise ModelCallFailed("timeout", Usage(self.model)) from error
        except httpx.ConnectError as error:  # the retry failed too
            raise ModelCallFailed("Ollama unreachable after retry", Usage(self.model, attempts=2)) from error
        except httpx.TransportError as error:
            raise ModelCallFailed(f"Ollama transport error ({type(error).__name__})", Usage(self.model)) from error
        if response.is_error:
            retried = " after retry" if attempts > 1 else ""
            raise ModelCallFailed(f"HTTP {response.status_code}{retried}", Usage(self.model, attempts=attempts))
        data = response.json()
        usage = Usage(data.get("model") or self.model, data.get("prompt_eval_count"), data.get("eval_count"), attempts)
        content = (data.get("message") or {}).get("content")
        if not isinstance(content, str):
            raise ModelCallFailed("no message in the response", usage)
        return content, usage
