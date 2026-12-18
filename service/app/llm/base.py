"""The one interface the pipeline talks to, whichever model is behind it.

Callers pass the ticket's parts (TicketText) and, for a draft, the help articles; the backend builds
the prompts itself from prompts/*.txt. So no caller can classify with an unevaluated prompt, and the
cloud backend knows which text came from the customer: the guard's name check must run on that
text only, as in v1, because a short name's stem ("ona") also matches our own words ("personal").

`ModelBackend` is a template-method base class (like a Java abstract class): `classify` and `draft`
are concrete here and own validation and fail-closed; each backend fills in the `_raw` calls.
Nothing raised by a backend reaches the caller of `classify` or `draft`: a ticket whose model call
failed still has to reach a person, so it fails closed with a reason. `embed` does raise: there's
no safe fake vector.
"""

import logging
import time
from abc import ABC, abstractmethod
from dataclasses import dataclass

from pydantic import ValidationError

from app.llm.prompts import Prompts
from app.log import log_unexpected
from app.schemas import Labels

logger = logging.getLogger(__name__)

# Same as the v1 "Merge ticket" node and eval/run_eval.py FAIL_CLOSED: a person gets it.
FAIL_CLOSED = Labels(
    summary="Model output could not be parsed",
    requests=[],
    category="other",
    urgency="high",
    sensitive=True,
    complexity="complex",
)


@dataclass(frozen=True)  # a frozen dataclass is close to a Java record
class TicketText:
    """What a model call needs from a ticket. The name is used only by redaction and the guard."""

    customer_name: str
    order_number: str | None
    message: str
    language: str | None = None  # "en", "es" or "lt", detected in code (Part E); None: the model decides


@dataclass(frozen=True)
class Usage:
    """What a backend reports about one call; the base class adds the latency."""

    model: str
    input_tokens: int | None = None
    output_tokens: int | None = None
    attempts: int = 1  # 0: nothing was sent (the guard blocked it)


@dataclass(frozen=True)
class CallStats:
    """Per call, for Part O: which model, how long (wall-clock, retries included), how many tokens."""

    model: str
    latency_s: float
    input_tokens: int | None
    output_tokens: int | None
    attempts: int


@dataclass(frozen=True)
class Classification:
    labels: Labels
    stats: CallStats
    failed_closed: bool = False
    reason: str | None = None  # why it failed closed, readable by a reviewer


@dataclass(frozen=True)
class DraftResult:
    text: str | None  # None: no draft, the ticket goes to a person with `reason`
    stats: CallStats
    reason: str | None = None


@dataclass(frozen=True)
class Embeddings:
    vectors: list[list[float]]
    stats: CallStats


class ModelCallFailed(Exception):
    """A backend's call failed in a known way (timeout, HTTP error after the retry, guard block,
    refusal, truncated output). `reason` is what a reviewer sees."""

    def __init__(self, reason: str, usage: Usage) -> None:
        super().__init__(reason)
        self.reason = reason
        self.usage = usage


def call_stats(usage: Usage, started: float) -> CallStats:
    """Stats for a call that started at `started` (time.perf_counter())."""
    return CallStats(
        model=usage.model,
        latency_s=round(time.perf_counter() - started, 3),
        input_tokens=usage.input_tokens,
        output_tokens=usage.output_tokens,
        attempts=usage.attempts,
    )


class ModelBackend(ABC):
    def __init__(self, model: str, prompts: Prompts) -> None:
        self.model = model
        self.prompts = prompts  # loaded by prompts.load_prompts(), which checks the v3 hash

    def classify(self, ticket: TicketText, *, prompt: str | None = None) -> Classification:
        """`prompt` replaces the classify prompt (a collection's, load_classify_prompt); None keeps v3's."""
        started = time.perf_counter()
        try:
            raw, usage = self._classify_raw(ticket, prompt or self.prompts.classify)
        except ModelCallFailed as failure:
            logger.warning("classify failed closed: %s", failure.reason)
            return Classification(FAIL_CLOSED, call_stats(failure.usage, started), True, failure.reason)
        # Anything else is a bug, but the ticket must still reach a person. Logged by log_unexpected
        # (type and frames, never the message, which can quote the ticket).
        except Exception as error:  # noqa: BLE001
            log_unexpected(logger, "classify failed closed", error)
            reason = f"unexpected error ({type(error).__name__})"
            return Classification(FAIL_CLOSED, call_stats(Usage(self.model), started), True, reason)
        try:
            labels = Labels.model_validate_json(raw)
        except ValidationError:
            logger.warning("classify failed closed: model output did not parse")
            return Classification(FAIL_CLOSED, call_stats(usage, started), True, "parse error")
        return Classification(labels, call_stats(usage, started))

    def draft(self, ticket: TicketText, context: str, *, prompt: str | None = None) -> DraftResult:
        """A reply from the help articles in `context`. On any failure: no draft, and why.
        `prompt` replaces the draft prompt (Part I: a collection's answer prompt); None keeps draft.txt."""
        started = time.perf_counter()
        try:
            text, usage = self._draft_raw(ticket, context, prompt or self.prompts.draft)
        except ModelCallFailed as failure:
            logger.warning("draft failed: %s", failure.reason)
            return DraftResult(None, call_stats(failure.usage, started), failure.reason)
        except Exception as error:  # noqa: BLE001  logged by log_unexpected, as in classify
            log_unexpected(logger, "draft failed", error)
            reason = f"unexpected error ({type(error).__name__})"
            return DraftResult(None, call_stats(Usage(self.model), started), reason)
        if not text.strip():
            return DraftResult(None, call_stats(usage, started), "empty draft")
        return DraftResult(text, call_stats(usage, started))

    @abstractmethod
    def embed(self, texts: list[str]) -> Embeddings: ...

    @abstractmethod
    def _classify_raw(self, ticket: TicketText, system: str) -> tuple[str, Usage]:
        """Sends `system` (the classify prompt) and the ticket; returns the model's raw JSON text.
        Raises ModelCallFailed on a known failure."""

    @abstractmethod
    def _draft_raw(self, ticket: TicketText, context: str, system: str) -> tuple[str, Usage]:
        """Sends `system` (the draft prompt), the articles and the ticket; returns the reply text.
        Raises ModelCallFailed on a known failure."""
