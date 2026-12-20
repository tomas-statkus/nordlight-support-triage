"""Escalation reasons as stable snake_case codes (Part O, PR 3), with readable labels for /review and /stats.

The pipeline still produces its own wording: n8n's three reasons verbatim ("PII guard blocked the cloud
call: name", "possible prompt injection", "sensitive ticket"), "classification failed: <cause>",
"draft failed: <cause>", "model escalated: <the model's reason>", "unsupported_claim: <failure>", and the
codes it already had (no_articles, meta_talk, ...). The v1-v3 comparisons and the evaluation files rely on
that wording, so it isn't changed there. Instead split() turns it into (code, detail) where it is stored:
tickets.escalation_reason / escalation_detail and chat_turns.reason / reason_detail.
Migration 008 backfills the stored rows with the same rules (tests/test_reasons.py keeps the two equal).
"""

from app.pipeline.guard import BLOCKED_PREFIX

LABELS: dict[str, str] = {
    "pii_guard": "Personal data guard blocked the model call",
    "prompt_injection": "Possible prompt injection",
    "sensitive": "Sensitive ticket",
    "classify_failed": "Classification failed",
    "draft_failed": "Draft failed",
    "retrieval_failed": "Article search failed",
    "backend_unavailable": "Model backend not configured",
    "no_articles": "No help article found",
    "not_covered": "Question not covered by the articles",
    "meta_talk": "Reply talked about its sources or itself",
    "wrong_language": "Reply in the wrong language",
    "price_stated": "Reply stated a price",
    "model_escalated": "The model asked for a person",
    "unsupported_claim": "Claim check: unsupported claim",
    "customer_reply": "The customer replied",
    "daily_cap": "Chat daily cost cap reached",
    "unknown": "Other",
}

# Wordings that are a whole reason, and prefixes whose rest is the detail.
EXACT: dict[str, str] = {
    "possible prompt injection": "prompt_injection",
    "sensitive ticket": "sensitive",
    "retrieval failed": "retrieval_failed",
    "cloud backend not configured": "backend_unavailable",
    "price stated": "price_stated",
}
PREFIXES: tuple[tuple[str, str], ...] = (
    (BLOCKED_PREFIX, "pii_guard"),
    ("classification failed: ", "classify_failed"),
    ("draft failed: ", "draft_failed"),
    ("model escalated: ", "model_escalated"),
    ("unsupported_claim: ", "unsupported_claim"),
)


def split(reason: str | None) -> tuple[str | None, str | None]:
    """(code, detail) for a reason as the pipeline words it. None stays None (no escalation)."""
    if reason is None:
        return None, None
    if reason in LABELS:
        return reason, None
    if reason in EXACT:
        return EXACT[reason], None
    for prefix, code in PREFIXES:
        if reason.startswith(prefix):
            return code, reason.removeprefix(prefix) or None
    return "unknown", reason


def label(code: str | None) -> str:
    """For templates: the readable label, or the code itself if it isn't known."""
    return LABELS.get(code, code) if code else ""
