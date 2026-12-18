"""A chat answer from a collection's help articles (Part I). Part M's POST /chat calls answer().

Nothing here sends anything. The result is either an answer that Part M may show the customer, or
an escalation with the reason, for a person. It reuses the ticket pipeline's steps (triage.py):

1. Redact the question; detect the language in code.
2. Injection rule, in code: escalate before any model call.
3. Embed the redacted question and retrieve the top three articles of `collection`.
4. Draft with the collection's answer prompt (prompts/answer_<collection>.txt) through the same
   ModelBackend.draft call as a ticket draft. In cloud mode that is AnthropicBackend._send, so
   redaction and the PII guard run before the API call, as for every other call.
5. Fail closed: a failed draft, the model's "ESCALATE:" line, a reply that talks about its inputs
   or itself (meta_talk), a price in the text, a number found in no retrieved article
   (unsupported_number, Part M2), or a reply confidently in another language than the question
   (wrong_language) escalates.
6. The claim check (Part O, app/pipeline/claims.py), last, on an answer that passed everything else, so
   it costs nothing when the reply is escalated anyway. With claim_mode="enforce", a claim no retrieved
   article states, or a check that couldn't be done, escalates as unsupported_claim (with the failure's
   detail). With "shadow" (the chat's default, CLAIM_CHECK_CHAT_MODE) the answer goes out at once and
   the check comes back unrun, as Answered.deferred_check: the chat runs it after the response is sent
   (app/channels/chat.py), so it adds no latency; run_deferred_check runs it in place (evaluation).

No classifier: the v3 classify prompt is Nordlight's (its categories and hash are fixed), and a
chat question either has an answer in the articles or goes to a person.
"""

import dataclasses
import logging
import re
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Literal

from app.brands import brand
from app.kb import RetrievedArticle
from app.llm import Backends
from app.llm.base import TicketText
from app.llm.prompts import load_answer_prompt
from app.pipeline.claims import ClaimCheck, check_reply
from app.pipeline.language import detect_language, question_language, wrong_language
from app.pipeline.meta import mentions_own_inputs
from app.pipeline.redact import redact
from app.pipeline.rules import injection_suspected
from app.pipeline.triage import META_TALK, NO_ARTICLES, TOP_K, Call, context_of, draft_failure_reason

logger = logging.getLogger(__name__)

# Takes the collection, the query text and its embedding; returns the best articles, best first.
RetrieveFrom = Callable[[str, str, list[float]], list[RetrievedArticle]]

ESCALATE = "ESCALATE"
WRONG_LANGUAGE = "wrong_language"  # Part M: es02 and es03 were answered in English
UNSUPPORTED_NUMBER = "unsupported_number"  # Part M2: a number in no retrieved article
NOT_COVERED = "not_covered"  # Part M2: the best article is below the brand's relevance cut-off
# Short questions ("kas jūs?", "¿precio?", "how fast?") score lowest however on-topic they are, so the
# cut-off applies from this many words (eval/results/relevance_cases_m2.csv: 0 covered lost with it, 4 without).
RELEVANCE_MIN_WORDS = 5
_WORDS = re.compile(r"[^\W\d_]+")

_CURRENCY = (
    r"€|\$|£|\b(?:eur|usd|gbp)\b|\beur(?:ų|ai|as|o|us)\b|\beuros?\b|\bdollars?\b|\bdólares\b|"
    r"\bdoleri(?:ų|ai|us)\b|\bpounds?\b|\blibras?\b|\bsvar(?:ų|ai|us)\b"
)
_PER_HOUR = r"/\s?h\b|/\s?hr\b|per hour|an hour|/\s?hora|por hora|/\s?val\b|per valandą|už valandą"
# A number next to a currency (either side) or with a per-hour rate. Taskwire publishes no prices,
# so any of these in an answer was invented by the model.
PRICE = re.compile(
    rf"(?:{_CURRENCY})\s?\d|\d[\d.,]*\s?(?:{_CURRENCY})|\d[\d.,]*\s?(?:{_PER_HOUR})", re.IGNORECASE
)


def states_price(text: str) -> bool:
    return PRICE.search(text) is not None


# Part M2, the check before sending (build guide, Part M): every number in an answer must appear in the
# retrieved articles or in the brand's response-time promise, or the answer is escalated. Digits only, so
# dates and times are covered; spelled-out numbers ("one") and service names are not (README Known issues).
# ASCII digits: Python's \d also matches other scripts' digits, which no article uses.
_NUMBER = re.compile(r"[0-9]+")


def _numbers(text: str) -> set[str]:
    return {n.lstrip("0") or "0" for n in _NUMBER.findall(text)}  # "09" and "9" are the same number


def unsupported_numbers(text: str, sources: list[str]) -> list[str]:
    """The numbers in `text` that appear in none of `sources`, sorted; empty when every one is supported."""
    allowed = set().union(*(_numbers(s) for s in sources))
    return sorted(_numbers(text) - allowed)


# Part M: "ESCALATE:" anywhere counts, not only at the start. answers_v2 es07: Haiku answered and then
# wrote "ESCALATE: …" at the end; only the start was checked, so the reply would have been shown had it
# been in the right language. The colon is required away from the start: "escalate" is an ordinary word.
_ESCALATE_ANYWHERE = re.compile(rf"\b{ESCALATE}\s*:\s*(.*)", re.IGNORECASE | re.DOTALL)


def escalation_requested(text: str) -> str | None:
    """The model's reason if the reply starts with "ESCALATE" or contains "ESCALATE:" anywhere, else None.
    Any such reply is escalated whole: none of it is shown."""
    stripped = text.strip()
    if stripped.upper().startswith(ESCALATE):
        return stripped[len(ESCALATE):].lstrip(" :").strip() or "no reason given"
    if (match := _ESCALATE_ANYWHERE.search(stripped)) is not None:
        return match.group(1).strip() or "no reason given"
    return None


@dataclass(frozen=True)
class Answered:
    outcome: Literal["answer", "escalate"]
    text: str | None  # the answer to show; None when escalated
    reason: str | None  # why it was escalated; None for an answer
    language: str | None
    articles: list[RetrievedArticle]
    draft: str | None = None  # the model's raw reply, kept even when escalated (for review and evaluation)
    calls: list[Call] = field(default_factory=list)
    claim_check: ClaimCheck | None = None  # None: the reply never got as far as the check
    # Shadow mode: the check, not yet run. None in enforce mode and when the answer escalated first.
    deferred_check: Callable[[], ClaimCheck] | None = None


def claim_check_call(checked: ClaimCheck) -> Call | None:
    """The check's entry in calls, with its verdict; None if no call was made (no checker)."""
    return None if checked.stats is None else Call.of("claim_check", checked.stats, checked.reason or "passed")


def run_deferred_check(result: Answered) -> Answered:
    """Runs a shadow-mode check now and records it, as the chat's background task does: for the evaluation,
    which scores the verdict, and for tests."""
    if result.deferred_check is None:
        return result
    checked = result.deferred_check()
    call = claim_check_call(checked)
    calls = [*result.calls, call] if call is not None else list(result.calls)
    return dataclasses.replace(result, calls=calls, claim_check=checked, deferred_check=None)


def answer(
    question: str,
    collection: str,
    backends: Backends,
    retrieve: RetrieveFrom,
    *,
    customer_name: str = "",
    fallback_language: str | None = None,
    claim_mode: Literal["shadow", "enforce"] = "enforce",
) -> Answered:
    """`fallback_language` is the chat page's language (Part M2): the question's own language is used
    only when it's clear (question_language), else the page's. The evaluation passes none and keeps
    plain detection, so its results are unchanged."""
    calls: list[Call] = []
    redacted = redact(question, customer_name).text
    if fallback_language is None:
        language = detect_language(redacted)
    else:
        language = question_language(redacted, fallback_language)

    def escalate(
        reason: str, articles: list[RetrievedArticle] | None = None, draft: str | None = None,
        checked: ClaimCheck | None = None,
    ) -> Answered:
        return Answered("escalate", None, reason, language, articles or [], draft, calls, checked)

    if injection_suspected(question):
        return escalate("possible prompt injection")

    try:
        embedded = backends.embedder.embed([redacted])
        calls.append(Call.of("embed", embedded.stats))
        articles = retrieve(collection, redacted, embedded.vectors[0])[:TOP_K]
    except Exception as error:  # noqa: BLE001  as in triage: the type only, a driver message can name the host
        logger.warning("retrieval failed: %s", type(error).__name__)
        return escalate("retrieval failed")
    if not articles:
        return escalate(NO_ARTICLES)
    # Off-topic questions escalate however the model would word its reply (PR #24's gate answered es07,
    # "web design and SEO?", twice in new words). No model call, no tokens.
    cut_off = brand(collection).min_similarity
    long_enough = len(_WORDS.findall(redacted)) >= RELEVANCE_MIN_WORDS
    if cut_off is not None and long_enough and 1 - articles[0].distance < cut_off:
        return escalate(NOT_COVERED, articles)

    drafter = backends.cloud or backends.local
    if backends.no_drafts_reason is not None:
        return escalate(backends.no_drafts_reason, articles)
    result = drafter.draft(
        TicketText(customer_name, None, question, language), context_of(articles), prompt=load_answer_prompt(collection)
    )
    calls.append(Call.of("draft", result.stats))
    if result.text is None:
        return escalate(draft_failure_reason(result.reason), articles)
    if (why := escalation_requested(result.text)) is not None:
        return escalate(f"model escalated: {why}", articles, result.text)
    if mentions_own_inputs(result.text):
        return escalate(META_TALK, articles, result.text)
    if states_price(result.text):
        return escalate("price stated", articles, result.text)
    if unsupported_numbers(result.text, [context_of(articles), *brand(collection).reply_within.values()]):
        return escalate(UNSUPPORTED_NUMBER, articles, result.text)
    # Only confident verdicts count, on the whole reply and on each full sentence (app/pipeline/language.py):
    # a short reply or one full of names has none.
    if wrong_language(result.text, language, [a.title for a in articles], [a.body for a in articles]):
        return escalate(WRONG_LANGUAGE, articles, result.text)
    text = result.text

    def check() -> ClaimCheck:
        return check_reply(backends.checker, TicketText(customer_name, None, question, language), text,
                           articles, collection, "chat")

    if claim_mode == "shadow":  # never escalates on the check: send now, check later
        return Answered("answer", text.strip(), None, language, articles, text, calls, deferred_check=check)
    checked = check()
    if (call := claim_check_call(checked)) is not None:
        calls.append(call)
    if not checked.passed:
        return escalate(checked.reason, articles, result.text, checked)
    return Answered("answer", result.text.strip(), None, language, articles, result.text, calls, checked)
