"""The numbers page, /stats (Part O PR 3): the last 30 days, split by prompt version. Behind the review password.

An item is a form or email ticket, or a chat turn (a chat's escalation ticket isn't counted again: its turn is).
A conversation is a ticket, or a chat. Chat turns are purged after 30 days (app/retention.py), so the window
matches what's kept. Counts, labels and our own replies' flagged sentences only: no customer text.

Real traffic by default (/stats?all=1 for everything). Test traffic is:
- anything created before the cut-off (STATS_REAL_SINCE, default 21 Dec 2026: the launch tests and drills);
- tickets from the operator's own addresses (ALERT_TO, plus STATS_TEST_EMAILS: settings, never in the
  repository), and the chat turns of a chat whose ticket is one;
- a message starting with "[test]" or "Alert drill" (README, "/stats dashboard").

Reviews count against the same items: tickets created in the window, by the same version as their items (a form
or email ticket's own, a chat ticket's latest turn's), test traffic left out the same way.
"""

from collections import defaultdict
from dataclasses import dataclass, field
from datetime import date
from typing import Any

import psycopg

from app import cost, reasons

DAYS = 30
FLAGGED_SHOWN = 50
NO_VERSION = "-"
# Chat turns have stored a prompt version since migration 008 (applied 20 Dec 2026, 20:11 UTC); capped turns
# never have one (no model call). Every ticket path but a capped chat's stores one.
NO_VERSION_LABEL = "no version (chat turns before 20 Dec 2026, and capped turns)"
TEST_MARKER = r"^\s*(\[test\]|alert drill)"  # case-insensitive, at the start of the message

# Parameters: since (date), emails (lower-cased list), marker, real_only (bool). % is doubled: these have them.
TEST_TICKET = """(t.created_at < %(since)s OR lower(coalesce(t.customer_email, '')) = ANY(%(emails)s)
                  OR t.message ~* %(marker)s)"""

BASE = f"""
    WITH tk AS (
        SELECT t.*, {TEST_TICKET} AS test FROM tickets t WHERE t.created_at > now() - interval '{DAYS} days'
    ), turns AS (
        SELECT ct.*, (ct.created_at < %(since)s OR ct.question_redacted ~* %(marker)s OR EXISTS (
                   SELECT 1 FROM chats c JOIN tickets t ON t.id = c.ticket_id
                    WHERE c.id = ct.chat_id AND {TEST_TICKET})) AS test
          FROM chat_turns ct WHERE ct.created_at > now() - interval '{DAYS} days'
    ), items AS (
        SELECT 'ticket:' || id AS conversation, channel, coalesce(language, '?') AS language,
               coalesce(prompt_version, '{NO_VERSION}') AS prompt_version, escalation_reason IS NOT NULL AS escalated,
               escalation_reason AS reason, latency_ms, calls
          FROM tk WHERE channel <> 'chat' AND NOT (test AND %(real_only)s)
        UNION ALL
        SELECT 'chat:' || chat_id, 'chat', coalesce(language, '?'), coalesce(prompt_version, '{NO_VERSION}'),
               outcome <> 'answer', reason, latency_ms, calls
          FROM turns WHERE NOT (test AND %(real_only)s)
    ), reviewed AS (
        SELECT r.decision, r.override,
               CASE WHEN tk.channel = 'chat' THEN coalesce((
                        SELECT ct.prompt_version FROM chats c JOIN chat_turns ct ON ct.chat_id = c.id
                         WHERE c.ticket_id = tk.id ORDER BY ct.created_at DESC, ct.id DESC LIMIT 1), '{NO_VERSION}')
                    ELSE coalesce(tk.prompt_version, '{NO_VERSION}') END AS prompt_version
          FROM reviews r JOIN tk ON tk.id = r.ticket_id
         WHERE NOT (tk.test AND %(real_only)s)
    ), checked AS (
        SELECT * FROM turns WHERE claim_check IS NOT NULL AND NOT (test AND %(real_only)s)
    )"""

VOLUME = BASE + """
    SELECT prompt_version, channel, language, count(*), count(*) FILTER (WHERE NOT escalated)
      FROM items GROUP BY 1, 2, 3 ORDER BY 1, 2, 3"""

REASONS = BASE + """
    SELECT prompt_version, reason, count(*) FROM items WHERE escalated GROUP BY 1, 2 ORDER BY 1, 3 DESC, 2"""

LATENCY = BASE + """
    SELECT prompt_version, channel, count(latency_ms),
           percentile_cont(0.5) WITHIN GROUP (ORDER BY latency_ms),
           percentile_cont(0.95) WITHIN GROUP (ORDER BY latency_ms)
      FROM items WHERE latency_ms IS NOT NULL GROUP BY 1, 2 ORDER BY 1, 2"""

CONVERSATIONS = BASE + """
    SELECT prompt_version, count(DISTINCT conversation) FROM items GROUP BY 1"""

TOKENS = BASE + """
    SELECT prompt_version, c->>'model', sum(coalesce((c->>'input_tokens')::bigint, 0))::bigint,
           sum(coalesce((c->>'output_tokens')::bigint, 0))::bigint
      FROM items, jsonb_array_elements(items.calls) c
     WHERE c->>'model' LIKE 'claude-%%'
     GROUP BY 1, 2"""

# An override: an edit, a rejection, or "send anyway" past a failed claim check.
OVERRIDES = BASE + """
    SELECT prompt_version, count(*), count(*) FILTER (WHERE decision = 'edit'),
           count(*) FILTER (WHERE decision = 'reject'), count(*) FILTER (WHERE override = 'send_anyway')
      FROM reviewed GROUP BY 1 ORDER BY 1"""

UNSUPPORTED = "c->>'kind' = 'claim' AND NOT (c->>'supported')::boolean"

SHADOW = BASE + f"""
    SELECT coalesce(prompt_version, '{NO_VERSION}'), count(*),
           count(*) FILTER (WHERE claim_check->>'failure' IS NULL AND EXISTS (
               SELECT 1 FROM jsonb_array_elements(claim_check->'claims') c WHERE {UNSUPPORTED})),
           count(*) FILTER (WHERE claim_check->>'failure' IS NOT NULL)
      FROM checked GROUP BY 1 ORDER BY 1"""

FLAGGED = BASE + f"""
    SELECT t.created_at, coalesce(t.prompt_version, '{NO_VERSION}'), c->>'span', c->>'problem', c->>'article'
      FROM checked t, jsonb_array_elements(t.claim_check->'claims') c
     WHERE t.claim_check->>'failure' IS NULL AND {UNSUPPORTED}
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


def version_label(version: str) -> str:
    return NO_VERSION_LABEL if version == NO_VERSION else version


def compute(conn: psycopg.Connection, *, real_only: bool = True, test_emails: tuple[str, ...] = (),
            real_since: date = date(2026, 12, 21)) -> dict[str, Any]:
    params = {"since": real_since, "emails": [e.strip().lower() for e in test_emails if e.strip()],
              "marker": TEST_MARKER, "real_only": real_only}

    def rows(sql: str) -> list[tuple]:
        return conn.execute(sql, params).fetchall()

    versions: dict[str, Version] = defaultdict(Version)
    for version, channel, language, items, answered in rows(VOLUME):
        v = versions[version]
        v.items += items
        v.answered += answered
        v.volume.append((channel, language, items))
    for version, reason, count in rows(REASONS):
        versions[version].reasons.append((reasons.label(reason) or "(none)", count))
    for version, channel, n, p50, p95 in rows(LATENCY):
        versions[version].latency.append((channel, n, p50, p95))
    for version, conversations in rows(CONVERSATIONS):
        versions[version].conversations = conversations
    for version, model, tokens_in, tokens_out in rows(TOKENS):
        price_in, price_out = cost.price(model)
        versions[version].cost_usd += (tokens_in * price_in + tokens_out * price_out) / 1_000_000
    for version, reviews, edits, rejects, send_anyway in rows(OVERRIDES):
        v = versions[version]
        v.reviews, v.edits, v.rejects, v.send_anyway = reviews, edits, rejects, send_anyway
    for version, checked, flagged, failed in rows(SHADOW):
        v = versions[version]
        v.checked, v.flagged, v.check_failed = checked, flagged, failed
    return {"days": DAYS, "versions": dict(sorted(versions.items())), "flagged": rows(FLAGGED),
            "flagged_shown": FLAGGED_SHOWN, "real_only": real_only, "real_since": real_since,
            "version_label": version_label}
