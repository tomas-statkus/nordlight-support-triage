"""The numbers page, /stats (Part O PR 3): the last 30 days, split by prompt version. Behind the review password.

An item is a form or email ticket, or a chat turn (a chat's escalation ticket isn't counted again: its turn is).
A conversation is a ticket, or a chat. Chat turns are purged after 30 days (app/retention.py), so the window
matches what's kept. Counts, labels and our own replies' flagged sentences only: no customer text.
"""

from collections import defaultdict
from dataclasses import dataclass, field
from typing import Any

import psycopg

from app import cost, reasons

DAYS = 30
FLAGGED_SHOWN = 50

ITEMS = f"""
    WITH items AS (
        SELECT 'ticket:' || id AS conversation, channel, coalesce(language, '?') AS language,
               coalesce(prompt_version, '-') AS prompt_version, escalation_reason IS NOT NULL AS escalated,
               escalation_reason AS reason, latency_ms, calls
          FROM tickets
         WHERE channel <> 'chat' AND created_at > now() - interval '{DAYS} days'
        UNION ALL
        SELECT 'chat:' || chat_id, 'chat', coalesce(language, '?'), coalesce(prompt_version, '-'),
               outcome <> 'answer', reason, latency_ms, calls
          FROM chat_turns
         WHERE created_at > now() - interval '{DAYS} days'
    )"""

VOLUME = ITEMS + """
    SELECT prompt_version, channel, language, count(*), count(*) FILTER (WHERE NOT escalated)
      FROM items GROUP BY 1, 2, 3 ORDER BY 1, 2, 3"""

REASONS = ITEMS + """
    SELECT prompt_version, reason, count(*) FROM items WHERE escalated GROUP BY 1, 2 ORDER BY 1, 3 DESC, 2"""

LATENCY = ITEMS + """
    SELECT prompt_version, channel, count(latency_ms),
           percentile_cont(0.5) WITHIN GROUP (ORDER BY latency_ms),
           percentile_cont(0.95) WITHIN GROUP (ORDER BY latency_ms)
      FROM items WHERE latency_ms IS NOT NULL GROUP BY 1, 2 ORDER BY 1, 2"""

CONVERSATIONS = ITEMS + """
    SELECT prompt_version, count(DISTINCT conversation) FROM items GROUP BY 1"""

TOKENS = ITEMS + """
    SELECT prompt_version, c->>'model', sum(coalesce((c->>'input_tokens')::bigint, 0))::bigint,
           sum(coalesce((c->>'output_tokens')::bigint, 0))::bigint
      FROM items, jsonb_array_elements(items.calls) c
     WHERE c->>'model' LIKE 'claude-%'
     GROUP BY 1, 2"""

# Reviews in the window, by the reviewed ticket's prompt version. An override: an edit, a rejection, or
# "send anyway" past a failed claim check.
OVERRIDES = f"""
    SELECT coalesce(t.prompt_version, '-'), count(*),
           count(*) FILTER (WHERE r.decision = 'edit'), count(*) FILTER (WHERE r.decision = 'reject'),
           count(*) FILTER (WHERE r.override = 'send_anyway')
      FROM reviews r JOIN tickets t ON t.id = r.ticket_id
     WHERE r.reviewed_at > now() - interval '{DAYS} days'
     GROUP BY 1 ORDER BY 1"""

UNSUPPORTED = "c->>'kind' = 'claim' AND NOT (c->>'supported')::boolean"

SHADOW = f"""
    SELECT coalesce(prompt_version, '-'), count(*),
           count(*) FILTER (WHERE claim_check->>'failure' IS NULL AND EXISTS (
               SELECT 1 FROM jsonb_array_elements(claim_check->'claims') c WHERE {UNSUPPORTED})),
           count(*) FILTER (WHERE claim_check->>'failure' IS NOT NULL)
      FROM chat_turns
     WHERE claim_check IS NOT NULL AND created_at > now() - interval '{DAYS} days'
     GROUP BY 1 ORDER BY 1"""

FLAGGED = f"""
    SELECT t.created_at, coalesce(t.prompt_version, '-'), c->>'span', c->>'problem', c->>'article'
      FROM chat_turns t, jsonb_array_elements(t.claim_check->'claims') c
     WHERE t.claim_check IS NOT NULL AND t.claim_check->>'failure' IS NULL
       AND t.created_at > now() - interval '{DAYS} days' AND {UNSUPPORTED}
     ORDER BY t.created_at DESC, t.id LIMIT {FLAGGED_SHOWN}"""


@dataclass
class Version:
    """One prompt version's numbers."""

    items: int = 0
    answered: int = 0
    volume: list[tuple[str, str, int]] = field(default_factory=list)  # (channel, language, items)
    reasons: list[tuple[str, int]] = field(default_factory=list)  # (label, count)
    latency: list[tuple[str, int, float, float]] = field(default_factory=list)  # (channel, n, p50 ms, p95 ms)
    conversations: int = 0
    cost_usd: float = 0.0
    reviews: int = 0
    edits: int = 0
    rejects: int = 0
    send_anyway: int = 0
    checked: int = 0
    flagged: int = 0
    check_failed: int = 0

    @property
    def escalated(self) -> int:
        return self.items - self.answered

    @property
    def overrides(self) -> int:
        return self.edits + self.rejects + self.send_anyway

    @property
    def cost_per_conversation(self) -> float | None:
        return self.cost_usd / self.conversations if self.conversations else None


def share(part: int, whole: int) -> str:
    return f"{100 * part / whole:.0f}%" if whole else "–"


def compute(conn: psycopg.Connection) -> dict[str, Any]:
    versions: dict[str, Version] = defaultdict(Version)
    for version, channel, language, items, answered in conn.execute(VOLUME).fetchall():
        v = versions[version]
        v.items += items
        v.answered += answered
        v.volume.append((channel, language, items))
    for version, reason, count in conn.execute(REASONS).fetchall():
        versions[version].reasons.append((reasons.label(reason) or "(none)", count))
    for version, channel, n, p50, p95 in conn.execute(LATENCY).fetchall():
        versions[version].latency.append((channel, n, p50, p95))
    for version, conversations in conn.execute(CONVERSATIONS).fetchall():
        versions[version].conversations = conversations
    for version, model, tokens_in, tokens_out in conn.execute(TOKENS).fetchall():
        price_in, price_out = cost.price(model)
        versions[version].cost_usd += (tokens_in * price_in + tokens_out * price_out) / 1_000_000
    for version, reviews, edits, rejects, send_anyway in conn.execute(OVERRIDES).fetchall():
        v = versions[version]
        v.reviews, v.edits, v.rejects, v.send_anyway = reviews, edits, rejects, send_anyway
    for version, checked, flagged, failed in conn.execute(SHADOW).fetchall():
        v = versions[version]
        v.checked, v.flagged, v.check_failed = checked, flagged, failed
    return {"days": DAYS, "versions": dict(sorted(versions.items())), "flagged": conn.execute(FLAGGED).fetchall(),
            "flagged_shown": FLAGGED_SHOWN}
