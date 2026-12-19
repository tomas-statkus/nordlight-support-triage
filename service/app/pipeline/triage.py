"""POST /tickets' pipeline: the steps of the v1 n8n workflow, in its order, with no database access.

1. Redact personal data; detect the language in code.
2. Classify (in cloud mode the AnthropicBackend redacts and runs the guard inside the call).
3. Parse, or fail closed: done by ModelBackend.classify.
4. Injection rule, 5. requests rule (app/pipeline/rules.py).
6. Retrieve the top three articles.
7. Route: human gets no draft; cloud and local get a draft from Backends.cloud / Backends.local.
8. Status and escalation reason, for the caller to store.

Nothing here can send anything to a customer: the result is stored for review (Part E), and only
Parts M and N send.

Escalation reasons. n8n's three are kept verbatim and in n8n's order of precedence:
"PII guard blocked the cloud call: <kinds>" > "possible prompt injection" > "sensitive ticket".
Part E adds reasons for outcomes v1 had no path for (each one escalates rather than quietly using
another model): "classification failed: <why>", "retrieval failed", "cloud backend not configured",
"draft failed: <why>". Part M adds `no_articles` (retrieval worked but found nothing): no draft
is tried and the stored draft is a fixed holding reply (app/pipeline/holding.py), and `meta_talk`:
a draft that mentions its articles, instructions or itself is kept but escalated. Part O adds the claim
check (app/pipeline/claims.py) on every model draft: a claim no retrieved article states, or a check that
couldn't be done, escalates as `unsupported_claim` (`unsupported_claim: <detail>` for a failed check),
unless an earlier reason applies. The draft is kept, with the check, for the reviewer. Evaluation runs (Part G) switch drafting off with Backends.no_drafts_reason
("eval run: drafting disabled"); the app never does.

`route` is always the router's decision. When a draft can't be written, the ticket keeps its route
and is escalated with the reason (v1 rewrote the route to "human", which hid the router's decision).
"""

import logging
from collections.abc import Callable
from dataclasses import asdict, dataclass

from app.brands import customer_name_for_redaction
from app.kb import RetrievedArticle
from app.llm import Backends
from app.llm.base import CallStats, TicketText
from app.llm.prompts import CLASSIFY_PROMPT_ID, load_classify_prompt, load_draft_prompt, prompt_id
from app.pipeline.claims import ClaimCheck, check_reply
from app.pipeline.escalate import NOT_COVERED, escalation_requested
from app.pipeline.guard import BLOCKED_PREFIX
from app.pipeline.holding import holding_reply
from app.pipeline.language import detect_language
from app.pipeline.meta import mentions_own_inputs
from app.pipeline.quoted import strip_quoted
from app.pipeline.redact import redact
from app.pipeline.rules import Route, apply_rules, route
from app.schemas import Labels, Ticket

logger = logging.getLogger(__name__)

KB_COLLECTION = "nordlight"  # POST /tickets' collection and brand; Part P makes it configurable
TOP_K = 3
# Part O PR 2, per-question retrieval: an email with two or more requests also searches for each request
# (at most MAX_REQUEST_QUERIES), and the draft gets at most MAX_ARTICLES. T13-T15, "can you help with our
# leads, and how does a project start?", searched with one blended summary and missed "How a project works".
MAX_REQUEST_QUERIES = 3
MAX_ARTICLES = 4
# Part M's new reasons are snake_case codes; Part O converts the older phrases (README Known issues).
NO_ARTICLES = "no_articles"
META_TALK = "meta_talk"  # the reply talks about its articles, instructions or itself (app/pipeline/meta.py)

# Takes the query text and its embedding (hybrid search needs both); returns the best articles.
# The app passes a function that uses the connection pool; tests pass a fake.
Retrieve = Callable[[str, list[float]], list[RetrievedArticle]]


@dataclass(frozen=True)
class Call:
    """One model call, for the tickets.calls column (Part O prices them per model)."""

    step: str  # classify, embed or draft
    model: str
    latency_s: float
    input_tokens: int | None
    output_tokens: int | None
    attempts: int
    # The claim check's result (Part O): passed, unsupported_claim or unsupported_claim: <failure>. In
    # the chat's shadow mode this is the only record of a flag, so /stats can count the shadow flag rate.
    verdict: str | None = None

    @classmethod  # a named constructor: like a static factory method in Java
    def of(cls, step: str, stats: CallStats, verdict: str | None = None) -> "Call":
        return cls(step, stats.model, stats.latency_s, stats.input_tokens, stats.output_tokens, stats.attempts,
                   verdict)


@dataclass(frozen=True)
class Triaged:
    """Everything POST /tickets stores about a new ticket."""

    language: str | None
    redacted_message: str
    labels: Labels
    failed_closed: bool
    injection: bool
    upgraded: bool
    route: Route
    articles: list[RetrievedArticle]
    draft: str | None
    draft_model: str | None
    escalation_reason: str | None
    calls: list[Call]
    prompt_version: str = CLASSIFY_PROMPT_ID
    claim_check: ClaimCheck | None = None  # None: no model draft to check

    @property
    def status(self) -> str:
        """Escalated whenever there is a reason, even with a draft (Part M: the no_articles holding
        reply); pending_review means a model's draft with nothing flagged."""
        return "escalated" if self.escalation_reason is not None else "pending_review"

    def calls_json(self) -> list[dict]:
        return [asdict(call) for call in self.calls]


def classification_reason(failed_closed: bool, reason: str | None, injection: bool, sensitive: bool) -> str | None:
    """Why a ticket goes to a person before any draft is tried; None if it doesn't."""
    if failed_closed:
        reason = reason or "unknown"
        # A guard block during a cloud classify keeps v1's wording; other failures say the labels are fake.
        return reason if reason.startswith(BLOCKED_PREFIX) else f"classification failed: {reason}"
    if injection:
        return "possible prompt injection"
    if sensitive:
        return "sensitive ticket"
    return None


def draft_failure_reason(reason: str | None) -> str:
    reason = reason or "unknown"
    return reason if reason.startswith(BLOCKED_PREFIX) else f"draft failed: {reason}"


def context_of(articles: list[RetrievedArticle]) -> str:
    """As n8n's "Add context" node: "[title] body", separated by blank lines."""
    return "\n\n".join(f"[{a.title}] {a.body}" for a in articles)


def search_queries(summary: str, requests: list[str]) -> list[str]:
    """The texts to search with: the summary alone (as before Part O PR 2) unless the classifier found two or more
    requests; then the summary and each request, up to MAX_REQUEST_QUERIES, duplicates and blanks dropped. One
    request is the summary's own question, so a one-question ticket retrieves exactly as before."""
    distinct = list(dict.fromkeys(r.strip() for r in requests if r.strip()))[:MAX_REQUEST_QUERIES]
    return [summary] if len(distinct) < 2 else [summary, *(r for r in distinct if r != summary)]


def merge_articles(found: list[list[RetrievedArticle]], cap: int = MAX_ARTICLES) -> list[RetrievedArticle]:
    """Each search's best article first, in query order, so every question gets its own; then the rest, closest
    first. One per title, at most `cap`."""
    merged: dict[str, RetrievedArticle] = {}
    best = [hits[0] for hits in found if hits]
    rest = sorted((a for hits in found for a in hits[1:]), key=lambda a: a.distance)
    for article in [*best, *rest]:
        if article.title not in merged and len(merged) < cap:
            merged[article.title] = article
    return list(merged.values())


def process(
    ticket: Ticket, backends: Backends, retrieve: Retrieve, collection: str = KB_COLLECTION
) -> Triaged:
    """`collection` is the business the ticket was sent to (Part N): its classify prompt's brand, its draft
    prompt and the signature on the fixed holding reply. The caller's `retrieve` must search the same
    collection. Nordlight gets the v3 classify prompt unchanged; another collection gets it with its own
    brand sentences (load_classify_prompt), still with Nordlight's categories (README Known issues, Part P)."""
    # None: the backend's own draft prompt, draft.txt. Loaded before any model call, so a collection
    # without a prompt fails here and is never drafted as Nordlight.
    draft_prompt = None if collection == KB_COLLECTION else load_draft_prompt(collection)
    classify_prompt = load_classify_prompt(collection)
    calls: list[Call] = []

    # 0. Part O PR 2: quoted history and signatures are cut (app/pipeline/quoted.py). The models read the
    # customer's new text only; the caller stores ticket.message, the full text, for the reviewer.
    new_text = strip_quoted(ticket.message).text

    # 1. Redact, and detect the language on the redacted text (a customer's name can't tip it). The brand's
    # own names (Tomas, Taskwire) are never the customer's name here, also inside the backend and the claim
    # check, which redact with text.customer_name (Part O PR 3).
    name = customer_name_for_redaction(ticket.customer_name, collection)
    redacted = redact(new_text, name).text
    language = detect_language(redacted)
    text = TicketText(name, ticket.order_number, new_text, language)

    # 2-3. Classify; parse or fail closed. The backend gets the raw text: Ollama is local, and the
    # Anthropic backend redacts and guards inside its only path to the API.
    classification = backends.classifier.classify(text, prompt=classify_prompt)
    calls.append(Call.of("classify", classification.stats))

    # 4-5. Injection and requests rules, in code.
    labels, injection, upgraded = apply_rules(classification.labels, ticket.message)

    # 6. Retrieve. v1 searched with the model's summary; a fail-closed summary is a placeholder, so
    # then the redacted message is used instead. Done for every route: the reviewer sees the articles.
    # Part O PR 2: with two or more requests, each is searched too (search_queries, merge_articles).
    queries = search_queries(redacted if classification.failed_closed else labels.summary,
                             [] if classification.failed_closed else labels.requests)
    articles: list[RetrievedArticle] | None
    try:
        embedded = backends.embedder.embed(queries)  # one call for all of them
        calls.append(Call.of("embed", embedded.stats))
        found = [retrieve(query, vector) for query, vector in zip(queries, embedded.vectors, strict=True)]
        articles = found[0] if len(found) == 1 else merge_articles(found)
    # Ollama down, database down, a bug: the ticket must still be stored and reach a person.
    except Exception as error:  # noqa: BLE001  the type only is logged: a driver message can name the host
        logger.warning("retrieval failed: %s", type(error).__name__)
        articles = None

    # 7. Route.
    decided = route(labels)
    reason = classification_reason(classification.failed_closed, classification.reason, injection, labels.sensitive)
    draft = draft_model = None
    checked: ClaimCheck | None = None
    if reason is None:  # only non-sensitive tickets reach here, so decided is cloud or local
        drafter = backends.cloud if decided == "cloud" else backends.local
        if articles is None:
            reason = "retrieval failed"
        elif not articles:  # Part M: nothing to answer from, so no model call; a fixed reply instead
            reason, draft = NO_ARTICLES, holding_reply(language, collection)
        elif backends.no_drafts_reason is not None:
            reason = backends.no_drafts_reason
        elif drafter is None:
            reason = "cloud backend not configured"
        else:
            result = drafter.draft(text, context_of(articles), prompt=draft_prompt)
            calls.append(Call.of("draft", result.stats))
            if result.text is None:
                reason = draft_failure_reason(result.reason)
            elif escalation_requested(result.text) is not None:
                # Part O PR 2: the facts don't cover the question (draft.txt's ESCALATE line). The fixed holding
                # reply replaces it, so no model-worded gap reaches the reviewer: those were the source leaks
                # (drafts_v7_cloud E17, E18, D1-D3). The model's reason isn't stored: it may quote the customer.
                reason, draft = NOT_COVERED, holding_reply(language, collection)
            else:
                draft, draft_model = result.text, result.stats.model
                # Checked even when meta_talk escalates it: the reviewer sees which claims to fix.
                checked = check_reply(backends.checker, text, draft, articles, collection, "email")
                if checked.stats is not None:
                    calls.append(Call.of("claim_check", checked.stats, checked.reason or "passed"))
                if mentions_own_inputs(draft):  # kept for the reviewer, who rewrites it
                    reason = META_TALK
                else:
                    reason = checked.reason

    # 8. The caller stores it as pending_review (a draft to check) or escalated (a person writes it).
    return Triaged(
        language=language,
        redacted_message=redacted,
        labels=labels,
        failed_closed=classification.failed_closed,
        injection=injection,
        upgraded=upgraded,
        route=decided,
        articles=articles or [],
        draft=draft,
        draft_model=draft_model,
        escalation_reason=reason,
        calls=calls,
        claim_check=checked,
        prompt_version=prompt_id(classify_prompt),
    )
