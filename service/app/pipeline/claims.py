"""The claim check (Part O): no reply may state a fact that isn't in its retrieved articles.

A second model call (prompts/claim_check.txt, Haiku by default) splits a reply into items: claims, each
rewritten to stand alone, and exempt sentences (greeting, sign-off, booking link, reply promise, ...).
For every claim it calls supported it must name the article and copy the passage that proves it.

The model's word is not enough, so code decides the final verdict (`verify`). A claim is unsupported when:
- the model says so;
- its article id isn't one of the articles sent;
- the quote is shorter than MIN_QUOTE_WORDS words, or isn't in that article's body after `normalise()`
  on both sides (a quote copied from the customer's message, or invented, isn't there);
- it was called exempt, but the sentence has a number or a link the brand doesn't allow, or is longer
  than MAX_EXEMPT_WORDS: then the exemption is dropped and the item is verified like any claim. A number
  the customer gave (the order number, a date from their message) doesn't count.

Besides the articles, the brand's standing rules (prompts/rules_<collection>.txt, the same file the draft
prompt reads) are sent as one more source, id RULES_ID: "a colleague follows up within one working day",
"no prices by email". A claim they state is quoted and verified like any other.
And the check as a whole fails (`check_incomplete`) when the items' spans leave a real part of the
reply uncovered: a model that skipped a sentence must not make it pass.

A quote that exists doesn't prove its claim on its own ("quote existence isn't entailment"): that part
is the model's judgement, which eval/data/claim_cases.csv tests with misattributed quotes.

Any failure of the call itself fails safe: the reply is treated as unsupported, with a detail that says
why (`FAILURES`), so alerts can count timeouts apart from real findings. Nothing here logs or sends;
callers log ids and counts only (app/log.py).
"""

import logging
import re
import time
from collections.abc import Callable
from dataclasses import asdict, dataclass, field
from typing import Any, Literal, Protocol

from pydantic import BaseModel, ConfigDict, ValidationError

from app.brands import Brand, brand
from app.kb import RetrievedArticle
from app.llm.base import CallStats, ModelCallFailed, TicketText, Usage, call_stats
from app.llm.prompts import PROMPTS_DIR, load_rules, prompt_id
from app.log import log_unexpected
from app.pipeline.guard import BLOCKED_PREFIX
from app.pipeline.redact import redact

logger = logging.getLogger(__name__)

UNSUPPORTED_CLAIM = "unsupported_claim"
# Why a check couldn't be done; the escalation reason is "unsupported_claim: <detail>" (fail safe).
FAILURES = (
    "check_timeout",  # no answer within the check's timeout, retry included
    "check_api_error",  # unreachable, HTTP error, request rejected
    "check_unparsable",  # refusal, cut short, or JSON that doesn't fit the schema
    "check_unavailable",  # no checker configured (local mode without an Anthropic key)
    "check_blocked",  # the PII guard stopped the call
    "check_incomplete",  # the items skip part of the reply
    "check_error",  # a bug: logged with its type and frames
)
CHECK_PROMPT = (PROMPTS_DIR / "claim_check.txt").read_text(encoding="utf-8").strip()
CHECK_PROMPT_ID = prompt_id(CHECK_PROMPT)
MIN_QUOTE_WORDS = 4
MAX_EXEMPT_WORDS = 25
# Letters of the reply no item covers, beyond which the check is incomplete: some slack for punctuation,
# list markers and a span copied with a small difference, never a whole sentence.
MAX_UNCOVERED_LETTERS = 15
RULES_ID, RULES_TITLE = "R1", "Standing rules"

# handoff: "we can't confirm X; a colleague will check" (not "we aren't able to do X", a claim).
# apology: sympathy that states nothing about the business ("We're sorry to hear that").
# lead_in: announces a topic and states nothing about what the business does ("A project works in three
# steps."); "Yes, we can help" is a claim. Code allows at most MAX_LEAD_IN_WORDS words.
ExemptKind = Literal[
    "none", "greeting", "thanks", "apology", "sign_off", "booking_link", "reply_promise", "handoff", "question_back",
    "lead_in",
]
MAX_LEAD_IN_WORDS = 12


class Item(BaseModel):
    """One item of the model's answer, validated as it arrives."""

    model_config = ConfigDict(extra="forbid")

    span: str
    kind: Literal["claim", "exempt"]
    exempt_kind: ExemptKind
    claim: str
    # Before the verdict on purpose: the model writes in schema order, so it names the quote and what the
    # quote is about (with "it" resolved from the article) before it decides. Change 1's misattributed
    # quotes passed when the verdict came first: "It starts from a web form" is about lead follow-up.
    article_id: str
    quote: str
    # Part O PR 2: a claim may need two passages, each proving a distinct part (en03 joins steps 2 and 3 of "How a
    # project works"). Empty when one quote does; defaults so outputs stored before PR 2 still parse.
    article_id_2: str = ""
    quote_2: str = ""
    quote_subject: str
    verdict: Literal["supported", "unsupported"]


class CheckOutput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    items: list[Item]


def _string(enum: tuple[str, ...] | None = None) -> dict[str, Any]:
    return {"type": "string", "enum": list(enum)} if enum else {"type": "string"}


# Written out, not generated: structured outputs need additionalProperties false and every field required
# at every level, and no $ref.
SCHEMA: dict[str, Any] = {
    "type": "object",
    "properties": {
        "items": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "span": _string(),
                    "kind": _string(("claim", "exempt")),
                    "exempt_kind": _string(ExemptKind.__args__),
                    "claim": _string(),
                    "article_id": _string(),
                    "quote": _string(),
                    "article_id_2": _string(),
                    "quote_2": _string(),
                    "quote_subject": _string(),
                    "verdict": _string(("supported", "unsupported")),
                },
                "required": ["span", "kind", "exempt_kind", "claim", "article_id", "quote", "article_id_2", "quote_2",
                             "quote_subject", "verdict"],
                "additionalProperties": False,
            },
        }
    },
    "required": ["items"],
    "additionalProperties": False,
}


class ClaimChecker(Protocol):
    """What the check needs from a backend: AnthropicBackend.check_claims. A Protocol is an interface
    matched by shape (structural typing): a class needn't declare it implements it, unlike Java."""

    model: str

    def check_claims(
        self, system: str, ticket: TicketText, reply: str, render: Callable[[str, str], str], schema: dict[str, Any]
    ) -> tuple[str, Usage]: ...


# -- normalising text for the quote match --------------------------------------------------------------

_LINK = re.compile(r"\[([^\]]*)\]\([^)]*\)")  # [text](url) -> text
_HEADING = re.compile(r"(?m)^[ \t]{0,3}#{1,6}[ \t]*")
_LIST_MARKER = re.compile(r"(?m)^[ \t]*(?:[-*+•]|\d{1,3}[.)])[ \t]+")
# Emphasis: any run of asterisks; underscores only at a word's edge, so snake_case and URLs keep theirs.
_EMPHASIS = re.compile(r"\*+|(?<!\w)_+|_+(?!\w)")
_TRANSLATE = str.maketrans(
    {
        **dict.fromkeys("‘’‚‛′`´", "'"),
        **dict.fromkeys("“”„‟″«»", '"'),
        **dict.fromkeys("‐‑‒–—―−⁃", "-"),
        **dict.fromkeys("\u00a0\u2000\u2001\u2002\u2003\u2004\u2005\u2006\u2007\u2008\u2009\u200a\u202f\u205f\u3000", " "),
        **dict.fromkeys("\u200b\u200c\u200d\u2060\ufeff", ""),  # zero-width characters
    }
)
_SPACES = re.compile(r"\s+")


def normalise(text: str) -> str:
    """Text as the quote match compares it: markdown removed (links keep their text, headings, list markers
    and emphasis go), curly quotes and apostrophes straightened, dashes unified, non-breaking and other
    spaces made plain, whitespace collapsed, lower case. Accents are kept: "ą" and "a" stay different."""
    text = _LINK.sub(r"\1", text)
    text = _HEADING.sub("", text)
    text = _LIST_MARKER.sub("", text)
    text = _EMPHASIS.sub("", text)
    text = text.translate(_TRANSLATE)
    return _SPACES.sub(" ", text).strip().lower()


# -- the user content ------------------------------------------------------------------------------

_OUR_TAGS = re.compile(r"<\s*/?\s*(?:facts|article|customer_message|reply)\b[^>]*>", re.IGNORECASE)


def article_ids(articles: list[RetrievedArticle], rules: str | None = None) -> dict[str, RetrievedArticle]:
    """"A1", "A2", ... in retrieval order: short ids the model can copy without error. With `rules`, the
    brand's standing rules come last as RULES_ID."""
    sources = {f"A{number}": article for number, article in enumerate(articles, start=1)}
    if rules:
        sources[RULES_ID] = RetrievedArticle(RULES_TITLE, rules, 0.0)
    return sources


def render(
    articles: list[RetrievedArticle], message: str, reply: str, rules: str | None = None, order_number: str | None = None
) -> str:
    """The check's user content. `message` and `reply` are already redacted (by the backend). Our tags are
    removed from both, so neither can pass text off as an article; quotes are matched against the real
    article bodies in code anyway. The order number is shown as the draft model saw it."""
    facts = "\n".join(
        f'<article id="{article_id}" title="{article.title.replace(chr(34), chr(39))}">\n{article.body}\n</article>'
        for article_id, article in article_ids(articles, rules).items()
    )
    order = f"Order: {_OUR_TAGS.sub('', order_number)}\n" if order_number else ""
    return (
        f"<facts>\n{facts}\n</facts>\n\n"
        f"<customer_message>\n{order}{_OUR_TAGS.sub('', message)}\n</customer_message>\n\n"
        f"<reply>\n{_OUR_TAGS.sub('', reply)}\n</reply>"
    )


# -- the verdict --------------------------------------------------------------------------------------


@dataclass(frozen=True)
class Claim:
    """One item after code's verification. `problem` says why code marks a claim unsupported."""

    span: str
    claim: str
    kind: Literal["claim", "exempt"]  # "claim" also for an exempt item whose exemption was dropped
    exempt_kind: str
    supported: bool
    article: str | None  # the supporting article's title
    quote: str
    problem: str | None = None  # model_unsupported, unknown_article, short_quote, quote_not_found; *_2 for the second
    # quote, or same_passage when it repeats the first; list_not_split when one claim holds several bulleted lines
    exemption_dropped: str | None = None  # exempt_has_number, exempt_has_link, exempt_too_long
    quote_subject: str = ""  # what the model says the quote is about (stored for review, not used in code)
    article_2: str | None = None  # Part O PR 2: the second quote's article title, if a second quote supports it
    quote_2: str = ""


@dataclass(frozen=True)
class ClaimCheck:
    claims: list[Claim]
    stats: CallStats | None  # None: no call was made
    failure: str | None = None  # one of FAILURES
    prompt_id: str = CHECK_PROMPT_ID
    model: str | None = field(default=None)

    @property
    def counted(self) -> list[Claim]:
        """The items that are claims (exempt sentences don't count)."""
        return [c for c in self.claims if c.kind == "claim"]

    @property
    def unsupported(self) -> list[Claim]:
        return [c for c in self.counted if not c.supported]

    @property
    def passed(self) -> bool:
        return self.failure is None and not self.unsupported

    @property
    def reason(self) -> str | None:
        """The escalation reason: None if the check passed."""
        if self.failure is not None:
            return f"{UNSUPPORTED_CLAIM}: {self.failure}"
        return UNSUPPORTED_CLAIM if self.unsupported else None

    def to_json(self) -> dict[str, Any]:
        """For tickets.claim_check: what the reviewer sees. Stored in the database, never logged."""
        return {
            "prompt_id": self.prompt_id,
            "model": self.model,
            "failure": self.failure,
            "claims": [asdict(c) for c in self.claims],
        }

    def log_fields(self) -> str:
        """Counts and the reason only: never a claim, span or quote (app/log.py)."""
        return f"claims={len(self.counted)} unsupported={len(self.unsupported)} reason={self.reason}"


_URL = re.compile(
    r"(?i)\b(?:https?://)?(?:www\.)?(?:[a-z0-9-]+\.)+(?:com|lt|es|eu|io|net|org|app|co|dev)\b(?:/[^\s)\]>\"']*)?"
)
_DIGITS = re.compile(r"[0-9]+")


def _bare_link(url: str) -> str:
    url = re.sub(r"(?i)^(?:https?://)?(?:www\.)?", "", url).lower()
    return url.rstrip(".,;:!?/")


def numbers_in(*texts: str | None) -> set[str]:
    """The digit runs in `texts`: the numbers the customer gave, which an exempt sentence may repeat."""
    return set().union(*(_DIGITS.findall(t) for t in texts if t))


def exemption_problem(
    span: str, owner: Brand, customer_numbers: set[str] = frozenset(), exempt_kind: str = ""
) -> str | None:
    """Why an "exempt" sentence can't be exempt, or None. Exempt sentences are short and carry no facts:
    a number (other than the brand's reply-time promise or one the customer gave, such as their order
    number) or a link (other than the brand's own) is a fact to check, whatever the model called it."""
    if len(span.split()) > (MAX_LEAD_IN_WORDS if exempt_kind == "lead_in" else MAX_EXEMPT_WORDS):
        return "exempt_too_long"
    allowed_links = {_bare_link(link) for link in owner.links}
    if any(_bare_link(url) not in allowed_links for url in _URL.findall(span)):
        return "exempt_has_link"
    allowed_numbers = numbers_in(*owner.reply_within.values()) | set(customer_numbers)
    if set(_DIGITS.findall(_URL.sub(" ", span))) - allowed_numbers:
        return "exempt_has_number"
    return None


def _one_quote_problem(article_id: str, quote_text: str, articles: dict[str, RetrievedArticle]) -> str | None:
    article = articles.get(article_id.strip())
    if article is None:
        return "unknown_article"
    quote = normalise(quote_text)
    if len(quote.split()) < MIN_QUOTE_WORDS:
        return "short_quote"
    if quote not in normalise(article.body):
        return "quote_not_found"
    return None


def _quote_problem(item: Item, articles: dict[str, RetrievedArticle]) -> str | None:
    """Why code marks the claim unsupported, or None. A second quote (Part O PR 2) is verified like the first, and
    must be another passage: the same words twice, or one inside the other, prove nothing more. Whether each quote
    proves a distinct part of the claim is the model's judgement (claim_check.txt); the fixed cases test it."""
    if item.verdict != "supported":
        return "model_unsupported"
    if (problem := _one_quote_problem(item.article_id, item.quote, articles)) is not None:
        return problem
    if not item.quote_2.strip():
        return None
    if (problem := _one_quote_problem(item.article_id_2, item.quote_2, articles)) is not None:
        return f"{problem}_2"
    first, second = normalise(item.quote), normalise(item.quote_2)
    if first in second or second in first:
        return "same_passage"
    return None


# Part O PR 2: a bulleted line of the reply ("- ", "• ", "* ", "1. ", "2) ").
_BULLET = re.compile(r"^\s*(?:[-•*]|\d{1,2}[.)])\s+(\S.*)$", re.MULTILINE)


def bullet_lines(reply: str) -> list[str]:
    """The reply's bulleted lines, normalised, with at least two words (a one-word bullet can sit inside any span)."""
    return [line for line in (normalise(m.group(1)) for m in _BULLET.finditer(reply)) if len(line.split()) >= 2]


def joins_list_items(span: str, bullets: list[str]) -> bool:
    """True if `span` holds two or more of the reply's bulleted lines: a list checked as one claim, so one wrong item
    could pass with the others' quote (the resent SEO email's draft, 19 Dec 2026: about 6 claims counted as 3)."""
    text = normalise(span)
    return sum(bullet in text for bullet in bullets) >= 2


def _uncovered_letters(reply: str, spans: list[str]) -> int:
    """Letters of `reply` that no span covers (spans matched after normalise; one occurrence each)."""
    rest = normalise(reply)
    for span in sorted((normalise(s) for s in spans), key=len, reverse=True):
        if span:
            rest = rest.replace(span, " ", 1)
    return sum(c.isalpha() for c in rest)


def verify(
    items: list[Item],
    articles: list[RetrievedArticle],
    reply: str,
    owner: Brand,
    rules: str | None = None,
    customer_numbers: set[str] = frozenset(),
) -> tuple[list[Claim], bool]:
    """Code's verdict on the model's items. Returns the claims and whether the items cover the reply.
    `reply` is the text the model saw (redacted); `rules` the standing rules sent with the articles."""
    by_id = article_ids(articles, rules)
    bullets = bullet_lines(reply)
    claims = []
    for item in items:
        dropped = (
            exemption_problem(item.span, owner, customer_numbers, item.exempt_kind) if item.kind == "exempt" else None
        )
        kind = "claim" if item.kind == "claim" or dropped else "exempt"
        problem = _quote_problem(item, by_id) if kind == "claim" else None
        if kind == "claim" and problem is None and joins_list_items(item.span, bullets):
            problem = "list_not_split"
        article = by_id.get(item.article_id.strip())
        claims.append(
            Claim(
                span=item.span,
                claim=item.claim,
                kind=kind,
                exempt_kind=item.exempt_kind,
                supported=problem is None,
                article=article.title if article is not None and problem is None else None,
                quote=item.quote,
                quote_subject=item.quote_subject,
                article_2=(by_id[item.article_id_2.strip()].title
                           if problem is None and item.quote_2.strip() else None),
                quote_2=item.quote_2,
                problem=problem,
                exemption_dropped=dropped,
            )
        )
    covered = _uncovered_letters(reply, [item.span for item in items]) <= MAX_UNCOVERED_LETTERS
    return claims, covered


def blocks_sending(stored: dict[str, Any] | None) -> bool:
    """Whether a stored check (ClaimCheck.to_json) stops a reply going out as it is: a failed check or an
    unsupported claim. None (no check, e.g. a ticket from before Part O) blocks nothing."""
    if not stored:
        return False
    return stored.get("failure") is not None or any(
        c["kind"] == "claim" and not c["supported"] for c in stored.get("claims", [])
    )


def review_status(stored: dict[str, Any] | None) -> str:
    """The claim check's line on /review, for every ticket: so "passed" and "never ran" never look alike.
    The unsupported spans themselves are listed under it by the page."""
    if not stored:
        return "not run"
    if stored.get("failure"):
        return f"failed: {stored['failure'].removeprefix('check_').replace('_', ' ')}"
    counted = [c for c in stored.get("claims", []) if c["kind"] == "claim"]
    unsupported = [c for c in counted if not c["supported"]]
    plural = "claim" if len(counted) == 1 else "claims"
    if unsupported:
        return f"unsupported: {len(unsupported)} of {len(counted)} {plural}, highlighted below"
    return f"passed with {len(counted)} {plural}"


def failure_detail(reason: str) -> str:
    """The FAILURES detail for a ModelCallFailed reason (app/llm/anthropic_backend.py words them)."""
    if reason == "timeout":
        return "check_timeout"
    if reason.startswith(BLOCKED_PREFIX):
        return "check_blocked"
    if reason.startswith(("Anthropic unreachable", "HTTP ", "model rejected")):
        return "check_api_error"
    return "check_unparsable"  # refusal, max_tokens and other cut-short outputs


def check_reply(
    checker: ClaimChecker | None,
    ticket: TicketText,
    reply: str,
    articles: list[RetrievedArticle],
    collection: str,
    channel: str,
) -> ClaimCheck:
    """Checks `reply` (as the customer would get it) against `articles`. Never raises: any failure is a
    failed check, which callers treat as unsupported."""
    if checker is None:
        return ClaimCheck([], None, "check_unavailable")
    started = time.perf_counter()
    try:
        rules = load_rules(collection, channel)  # "email" for tickets, "chat" for the website chat
        raw, usage = checker.check_claims(
            CHECK_PROMPT,
            ticket,
            reply,
            lambda message, redacted_reply: render(articles, message, redacted_reply, rules, ticket.order_number),
            SCHEMA,
        )
    except ModelCallFailed as failure:
        return ClaimCheck([], call_stats(failure.usage, started), failure_detail(failure.reason), model=checker.model)
    except Exception as error:  # noqa: BLE001  a bug; the reply must still reach a person, not the customer
        log_unexpected(logger, "claim check failed", error)
        return ClaimCheck([], call_stats(Usage(checker.model), started), "check_error", model=checker.model)
    stats = call_stats(usage, started)
    try:
        output = CheckOutput.model_validate_json(raw)
    except ValidationError:
        return ClaimCheck([], stats, "check_unparsable", model=stats.model)
    # The same redaction the backend applied, so spans are compared with the text the model saw.
    seen = redact(reply, ticket.customer_name).text
    numbers = numbers_in(redact(ticket.message, ticket.customer_name).text, ticket.order_number)
    claims, covered = verify(output.items, articles, seen, brand(collection), rules, numbers)
    return ClaimCheck(claims, stats, None if covered else "check_incomplete", model=stats.model)
