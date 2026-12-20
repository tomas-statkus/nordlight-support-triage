"""Cloud backend: the Anthropic Messages API.

Privacy is enforced here, at the boundary, not left to callers (Part A, decision 2). Every request
goes through `_send`: the customer's message is redacted, the user content is built around it, and
the No-PII guard checks exactly what will be sent (patterns on all of it, the name stem on the
customer's part, as in v1). If the guard finds anything, nothing is sent and the call fails closed.
The system prompts and help articles are ours and contain no customer data.

Structured output uses `output_config.format` with the Labels JSON schema (supported on
claude-haiku-5-5 and the other current models); the text is then validated with pydantic in
base.py like any other backend's output.

No `temperature`: the SDK sends API version 2026-10-21, which rejects sampling parameters, so
cloud labels can vary between runs (README, Part D; Part G measures it). Thinking is disabled by default:
classification and short drafts don't need it, and it would use up max_tokens and add latency.

Timeout 60 s per attempt; `max_retries=1` makes the SDK retry once, with backoff, on 408/409/429,
5xx, connection errors and timeouts. Then the call fails closed.
"""

import logging
from collections.abc import Callable
from typing import Any

import anthropic

from app import alerts
from app.llm.base import Embeddings, ModelBackend, ModelCallFailed, TicketText, Usage
from app.llm.ollama_backend import OllamaEmbedder, labels_format_schema
from app.llm.prompts import Prompts, classify_user_message, draft_user_message
from app.pipeline import guard
from app.pipeline.redact import redact

logger = logging.getLogger(__name__)

MAX_TOKENS = 4096  # case study 2: a low cap truncated output, and truncated JSON fails closed
TIMEOUT_S = 60.0
MAX_RETRIES = 1
NO_THINKING = {"type": "disabled"}
# Sonnet 5.5 rejects "disabled" (400); its lowest setting is "between_tools": no up-front thinking, accepted
# at effort high or below (platform.claude.com/docs/en/models/sonnet-5-5/migration-guide, checked 18 Dec 2026).
LOWEST_THINKING = {"type": "between_tools"}
CHECK_EFFORT = "medium"  # the docs' start for latency-sensitive work; the default, high, would add latency


def thinking_options(model: str) -> dict:
    """The thinking and effort a model needs to run without up-front thinking (Part O's checker)."""
    if model == "claude-sonnet-5-5" or model.startswith("claude-sonnet-5-5-"):
        return {"thinking": LOWEST_THINKING, "effort": CHECK_EFFORT}
    return {"thinking": NO_THINKING, "effort": None}
# Part O's claim check runs while a chat visitor waits: 15 s per attempt, still with the one retry.
CHECK_TIMEOUT_S = 15.0


def _json_output(schema: dict[str, Any]) -> dict[str, Any]:
    return {"format": {"type": "json_schema", "schema": {**schema, "additionalProperties": False}}}


def labels_output_format() -> dict[str, Any]:
    """The Labels schema for structured outputs, which requires additionalProperties: false."""
    return {"type": "json_schema", "schema": {**labels_format_schema(), "additionalProperties": False}}


def refill_first_name(draft: str, customer_name: str) -> str:
    """Puts the customer's first name back in place of [NAME], locally, after the reply comes
    back (as the v1 "Cloud result" node did). Other placeholders stay for the reviewer to see."""
    parts = customer_name.split()
    return draft.replace("[NAME]", parts[0]) if parts else draft



MAX_ERROR_DETAIL = 300  # characters of Anthropic's error message in a log line


def api_error_detail(error: anthropic.APIStatusError) -> str:
    """Anthropic's error type and message from a 4xx body, on one line and capped, for the log: e.g.
    "invalid_request_error: Your credit balance is too low to access the Anthropic API...". Empty when the
    body has no error object (a proxy's HTML page, say)."""
    body = getattr(error, "body", None)
    detail = body.get("error") if isinstance(body, dict) else None
    if not isinstance(detail, dict):
        return ""
    message = " ".join(str(detail.get("message") or "").split())[:MAX_ERROR_DETAIL]
    return f"{detail.get('type') or 'unknown'}: {message}"

class AnthropicBackend(ModelBackend):
    def __init__(
        self,
        api_key: str,
        model: str,
        prompts: Prompts,
        embedder: OllamaEmbedder | None,
        *,
        client: anthropic.Anthropic | None = None,
        thinking: dict[str, str] = NO_THINKING,
        effort: str | None = None,
    ) -> None:
        """`thinking` and `effort` are for models that can't turn thinking off: Opus 5.5 rejects
        {"type": "disabled"} and takes {"type": "adaptive"} with an effort (Part I's judge)."""
        super().__init__(model, prompts)
        self._thinking = thinking
        self._effort = effort
        self._client = client or anthropic.Anthropic(api_key=api_key, timeout=TIMEOUT_S, max_retries=MAX_RETRIES)
        self._embedder = embedder

    def _classify_raw(self, ticket: TicketText, system: str) -> tuple[str, Usage]:
        message = redact(ticket.message, ticket.customer_name).text
        user = classify_user_message(ticket.order_number, message)
        return self._send(system, user, message, ticket, output_config={"format": labels_output_format()})

    def _draft_raw(self, ticket: TicketText, context: str, system: str) -> tuple[str, Usage]:
        message = redact(ticket.message, ticket.customer_name).text
        user = draft_user_message(context, ticket.order_number, message, ticket.language)
        text, usage = self._send(system, user, message, ticket)
        return refill_first_name(text, ticket.customer_name), usage

    def judge(
        self, system: str, ticket: TicketText, render: Callable[[str], str], schema: dict[str, Any]
    ) -> tuple[str, Usage]:
        """For evaluation scripts (Part I's answer judge): a structured-output call about a customer's
        message, through the same redaction and guard as every other call. `render` gets the redacted
        message and returns the whole user content. Raises ModelCallFailed, as `_send` does."""
        message = redact(ticket.message, ticket.customer_name).text
        return self._send(system, render(message), message, ticket, output_config=_json_output(schema))

    def check_claims(
        self, system: str, ticket: TicketText, reply: str, render: Callable[[str, str], str], schema: dict[str, Any]
    ) -> tuple[str, Usage]:
        """Part O's claim check (app/pipeline/claims.py): a structured-output call about a reply to the
        customer. The reply is redacted too: a draft has the customer's first name put back
        (refill_first_name), and the guard checks the name on the message and the reply, both the
        customer's. `render(message, reply)` gets both redacted and returns the whole user content.
        Its own timeout (CHECK_TIMEOUT_S), so a slow check can't hold a chat visitor for minutes.
        Raises ModelCallFailed, as `_send` does."""
        message = redact(ticket.message, ticket.customer_name).text
        redacted_reply = redact(reply, ticket.customer_name).text
        # The guard's patterns (emails, phones, ...) run on everything sent and its name stem on the
        # customer's message; on our reply only a stem of guard.REPLY_MIN_STEM letters or more. Matched with
        # every stem, our own words blocked the check: "marketing" for a Mark, "billing" for a Bill (round 2).
        return self._send(
            system,
            render(message, redacted_reply),
            message,
            ticket,
            output_config=_json_output(schema),
            timeout=CHECK_TIMEOUT_S,
            reply_text=redacted_reply,
        )

    def embed(self, texts: list[str]) -> Embeddings:
        """The Messages API has no embeddings. bge-m3 is used in both modes (Part A, decision 3),
        so this delegates to the Ollama embedder; Part P decides where that runs in Azure.
        The texts never go to Anthropic, so they aren't redacted."""
        if self._embedder is None:
            raise RuntimeError("AnthropicBackend has no embedder: set OLLAMA_URL and OLLAMA_EMBED_MODEL")
        return self._embedder.embed(texts)

    # -- the only path to the API --------------------------------------------------------------

    def _send(
        self, system: str, outgoing: str, customer_text: str, ticket: TicketText, reply_text: str = "", **extra: Any
    ) -> tuple[str, Usage]:
        """`outgoing` is the exact user content; `customer_text` the redacted message inside it;
        `reply_text` our own reply inside it, if any (the claim check)."""
        try:
            guard.check(outgoing, customer_text, ticket.customer_name, reply_text)
        except guard.PiiBlocked as blocked:
            raise ModelCallFailed(blocked.reason, Usage(self.model, attempts=0)) from blocked

        if self._effort is not None:
            extra["output_config"] = {**extra.get("output_config", {}), "effort": self._effort}
        try:
            raw = self._client.messages.with_raw_response.create(
                model=self.model,
                max_tokens=MAX_TOKENS,
                thinking=self._thinking,
                system=system,
                messages=[{"role": "user", "content": outgoing}],
                **extra,
            )
        except anthropic.APITimeoutError as error:  # a subclass of APIConnectionError: catch it first
            raise ModelCallFailed("timeout", Usage(self.model, attempts=MAX_RETRIES + 1)) from error
        except anthropic.APIConnectionError as error:
            reason = "Anthropic unreachable after retry"
            raise ModelCallFailed(reason, Usage(self.model, attempts=MAX_RETRIES + 1)) from error
        except anthropic.APIStatusError as error:
            status = error.status_code
            if status in (408, 409, 429) or status >= 500:
                reason = f"HTTP {status} after retry"
                alerts.alert("anthropic_error", {"status": status, "model": self.model, "after": "retry",
                                                 "error": api_error_detail(error) or type(error).__name__})
                raise ModelCallFailed(reason, Usage(self.model, attempts=MAX_RETRIES + 1)) from error
            # 400/401/403/404/413: retrying won't help, and it's a configuration problem worth an alert. Anthropic's
            # error type and message describe the request (19 Dec 2026: "Your credit balance is too low..."
            # showed only as "HTTP 400"), never the ticket's text, which isn't echoed back.
            logger.error(
                "Anthropic rejected the request: HTTP %s (%s) %s", status, type(error).__name__, api_error_detail(error)
            )
            alerts.alert("anthropic_error", {"status": status, "model": self.model,
                                             "error": api_error_detail(error) or type(error).__name__})
            raise ModelCallFailed(f"model rejected the request ({status})", Usage(self.model)) from error

        message = raw.parse()
        usage = Usage(
            model=message.model,
            input_tokens=message.usage.input_tokens,
            output_tokens=message.usage.output_tokens,
            attempts=raw.retries_taken + 1,
        )
        if message.stop_reason == "refusal":
            category = message.stop_details.category if message.stop_details else None
            raise ModelCallFailed(f"refusal ({category or 'no category'})", usage)
        if message.stop_reason != "end_turn":  # max_tokens, model_context_window_exceeded, ...: cut short
            raise ModelCallFailed(str(message.stop_reason), usage)
        text = "".join(block.text for block in message.content if block.type == "text")
        return text, usage
