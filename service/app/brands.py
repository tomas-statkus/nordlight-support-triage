"""Who a collection's replies speak for (Part M): the sign-off on any fixed text, per language.

Each knowledge-base collection is one business. Fixed text the service writes itself (the no_articles
holding reply) is signed by the collection's brand, never by another's: Taskwire's chat must never
say "Nordlight". Model drafts are signed by their prompt (prompts/draft.txt for Nordlight,
prompts/draft_taskwire.txt for Taskwire's email; its chat answer prompt asks for no signature). Part P makes brands per-deployment settings.
"""

from dataclasses import dataclass

from app.pipeline.fold import fold
from app.pipeline.redact import name_parts


@dataclass(frozen=True)
class Brand:
    name: str
    sign_off: dict[str, str]  # by language: "en", "lt", "es"
    # The response-time promise, by language (Part M2). Fixed texts use it, and answer()'s number check
    # accepts its digits as a source (README Known issues, "the number check must allow the configured
    # response time"). Part P makes it a per-deployment setting.
    reply_within: dict[str, str]
    # Retrieval relevance cut-off (Part M2, PR #24): a question whose best article is less similar than
    # this (1 - cosine distance, bge-m3) escalates as not_covered before any model call. Set from data,
    # eval/results/relevance_m2.csv: None where should-answer and not-covered questions overlap.
    min_similarity: float | None = None
    # Links a reply may give in an exempt sentence (Part O's claim check, app/pipeline/claims.py): the booking
    # page and the site, as the knowledge base writes them. Any other link in an "exempt" sentence is checked.
    links: tuple[str, ...] = ()
    # The brand's own names as its standing rules (prompts/rules_<collection>.txt) and sign-off write them
    # (Part O PR 3). A customer who shares one ("Tomas S." writing to Taskwire, whose rules say "Tomas reviews
    # each enquiry") would otherwise have it redacted to [NAME] in our own reply, and the claim check then
    # flags the rule sentence. Such a part of the customer's name is not treated as the customer's name; the
    # rest of the name still is (customer_name_for_redaction).
    own_names: tuple[str, ...] = ()

    def sign(self, language: str | None) -> str:
        """The sign-off in `language`; English when it's unknown or not translated."""
        return self.sign_off.get(language or "en", self.sign_off["en"])

    def promise(self, language: str | None) -> str:
        """The response-time promise in `language`; English when it's unknown or not translated."""
        return self.reply_within.get(language or "en", self.reply_within["en"])


BRANDS = {
    "nordlight": Brand(
        "Nordlight Home",
        {
            "en": "Nordlight Home support",
            "lt": "Nordlight Home klientų aptarnavimas",
            "es": "Atención al cliente de Nordlight Home",
        },
        # As app/pipeline/holding.py and prompts/draft.txt word it.
        {"en": "within one working day", "lt": "per vieną darbo dieną", "es": "en el plazo de un día laborable"},
        own_names=("Nordlight",),
    ),
    "taskwire": Brand(
        "Taskwire",
        {"en": "Taskwire", "lt": "Taskwire", "es": "Taskwire"},
        # Digits, as kb/taskwire/11-booking-a-call.md writes it ("Taskwire replies within 1 business day").
        {"en": "within 1 business day", "lt": "per 1 darbo dieną", "es": "en 1 día laborable"},
        # A partial net, not a separator (eval/results/relevance_m2.csv, relevance_cases_m2.csv): for
        # questions of 5+ words it catches 9 of 17 not-covered questions and loses 0 of 27 covered ones;
        # the other 8 score like on-topic questions. Set midway between es07 (0.4511) and the lowest
        # 5+-word should-answer question, lt03 (0.4884). Nordlight has none: its not-covered cases
        # (0.53-0.56) score above covered tickets (down to 0.43).
        min_similarity=0.4698,
        links=("cal.com/taskwire/discovery-call", "taskwirehq.com"),  # kb/taskwire/11-booking-a-call.md
        own_names=("Tomas", "Taskwire"),  # prompts/rules_taskwire.txt: "Tomas reviews each enquiry ..."
    ),
}


def brand(collection: str) -> Brand:
    """The collection's brand. Raises KeyError for an unknown one: no fallback to another business."""
    return BRANDS[collection]


def customer_name_for_redaction(customer_name: str, collection: str) -> str:
    """The customer's name without the parts that are the brand's own names (Brand.own_names), compared
    accent-folded and case-insensitively. Redaction and the PII guard use this; the ticket keeps the name as
    given. An unknown collection keeps the whole name: redacting too much is the safe side."""
    known = BRANDS.get(collection)
    if known is None or not known.own_names:
        return customer_name
    own = {fold(n).lower() for n in known.own_names}
    return " ".join(part for part in name_parts(customer_name) if fold(part).lower() not in own)
