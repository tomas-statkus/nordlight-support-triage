"""Storing tickets and reviews. Raw SQL through psycopg 3, as in app/kb.

A review is one transaction: the ticket row is locked (SELECT ... FOR UPDATE), checked, updated and
the review recorded, so two reviewers deciding at once can't both win; the second gets a conflict.
"""

from typing import Any
from uuid import UUID

import psycopg
from psycopg.rows import dict_row
from psycopg.types.json import Jsonb

from app import reasons
from app.pipeline.triage import Triaged
from app.schemas import Review, Ticket, TicketStatus

REVIEWABLE = ("pending_review", "escalated")
DECISION_STATUS: dict[str, TicketStatus] = {"approve": "approved", "edit": "edited", "reject": "rejected"}

COLUMNS = """id, created_at, channel, language, customer_name, customer_email, order_number, subject, message,
             redacted_message, labels, route, retrieved_titles, draft, final_reply, status,
             escalation_reason, escalation_detail, injection_flag, prompt_version, model, latency_ms,
             input_tokens, output_tokens, calls, claim_check"""


class TicketNotFound(LookupError):
    pass


class ReviewConflict(Exception):
    """The review can't be applied to the ticket as it is now (HTTP 409)."""


class InvalidReview(ValueError):
    """The review contradicts itself (HTTP 422)."""


def total(values: list[int | None]) -> int | None:
    known = [v for v in values if v is not None]
    return sum(known) if known else None


def insert_ticket(
    conn: psycopg.Connection, ticket: Ticket, triaged: Triaged, channel: str = "form", subject: str | None = None
) -> UUID:
    calls = triaged.calls
    (ticket_id,) = conn.execute(
        """INSERT INTO tickets (channel, language, customer_name, customer_email, order_number, message,
                                redacted_message, labels, route, retrieved_titles, draft, status,
                                escalation_reason, escalation_detail, injection_flag, prompt_version, model,
                                latency_ms, input_tokens, output_tokens, calls, subject, claim_check)
           VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
           RETURNING id""",
        (
            channel,
            triaged.language,
            ticket.customer_name,
            ticket.customer_email,
            ticket.order_number,
            ticket.message,
            triaged.redacted_message,
            Jsonb(triaged.labels.model_dump()),
            triaged.route,
            [a.title for a in triaged.articles],
            triaged.draft,
            triaged.status,
            *reasons.split(triaged.escalation_reason),
            triaged.injection,
            triaged.prompt_version,
            triaged.draft_model or (calls[0].model if calls else None),
            round(sum(c.latency_s for c in calls) * 1000),
            total([c.input_tokens for c in calls]),
            total([c.output_tokens for c in calls]),
            Jsonb(triaged.calls_json()),
            subject,
            Jsonb(triaged.claim_check.to_json()) if triaged.claim_check is not None else None,
        ),
    ).fetchone()
    return ticket_id


def _with_messages(cur: psycopg.Cursor, rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Adds each ticket's conversation (Part M2), in one query for all of them."""
    by_ticket: dict[UUID, list[dict[str, Any]]] = {row["id"]: [] for row in rows}
    if by_ticket:
        cur.execute(
            "SELECT ticket_id, id, direction, sent_at, text, note FROM messages WHERE ticket_id = ANY(%s) ORDER BY sent_at, id",
            (list(by_ticket),),
        )
        for message in cur.fetchall():
            by_ticket[message.pop("ticket_id")].append(message)
    for row in rows:
        row["messages"] = by_ticket[row["id"]]
    return rows


def list_tickets(conn: psycopg.Connection, statuses: list[str] | None = None) -> list[dict[str, Any]]:
    """Oldest first: the review queue is worked in arrival order."""
    with conn.cursor(row_factory=dict_row) as cur:
        if statuses:
            cur.execute(
                f"SELECT {COLUMNS} FROM tickets WHERE status = ANY(%s) ORDER BY created_at, id", (statuses,)
            )
        else:
            cur.execute(f"SELECT {COLUMNS} FROM tickets ORDER BY created_at, id")
        return _with_messages(cur, cur.fetchall())


def ticket_status(conn: psycopg.Connection, ticket_id: UUID) -> dict[str, Any]:
    """Part Q: a ticket's status fields only, for the agent. Raises TicketNotFound."""
    with conn.cursor(row_factory=dict_row) as cur:
        row = cur.execute(
            "SELECT id, status, route, escalation_reason, created_at FROM tickets WHERE id = %s", (ticket_id,)
        ).fetchone()
    if row is None:
        raise TicketNotFound(ticket_id)
    return row


def get_ticket(conn: psycopg.Connection, ticket_id: UUID) -> dict[str, Any]:
    """The ticket with its reviews. Raises TicketNotFound."""
    with conn.cursor(row_factory=dict_row) as cur:
        row = cur.execute(f"SELECT {COLUMNS} FROM tickets WHERE id = %s", (ticket_id,)).fetchone()
        if row is None:
            raise TicketNotFound(ticket_id)
        row["reviews"] = cur.execute(
            "SELECT decision, reviewer, reviewed_at, override FROM reviews WHERE ticket_id = %s ORDER BY reviewed_at, id",
            (ticket_id,),
        ).fetchall()
        row["sends"] = cur.execute(
            """SELECT status, created_at, updated_at, attempt, provider_id, error FROM email_sends
               WHERE ticket_id = %s ORDER BY created_at""",
            (ticket_id,),
        ).fetchall()
        _with_messages(cur, [row])
    return row


def apply_review(
    conn: psycopg.Connection, ticket_id: UUID, review: Review, reviewer: str, override: str | None = None
) -> None:
    """Writes the decision and the final reply. Sends nothing: app/outbound.py does, for email tickets.

    Raises TicketNotFound; ReviewConflict if the ticket was already reviewed or has no draft to
    approve (so an empty reply is never saved as approved); InvalidReview for an approve that
    carries a different reply (that's an edit). `override` (Part O) records how a reply with an
    unsupported claim was let through: app/outbound.py decides it for email tickets."""
    with conn.transaction():
        row = conn.execute("SELECT status, draft FROM tickets WHERE id = %s FOR UPDATE", (ticket_id,)).fetchone()
        if row is None:
            raise TicketNotFound(ticket_id)
        status, draft = row
        if status not in REVIEWABLE:
            raise ReviewConflict(f"ticket is already {status}")
        if review.decision == "approve":
            if not (draft or "").strip():
                raise ReviewConflict("ticket has no draft to approve; write a reply with decision=edit")
            if review.final_reply is not None and review.final_reply != draft:
                raise InvalidReview("approve saves the draft as it is; send decision=edit to change it")
            final_reply = draft
        elif review.decision == "edit":
            final_reply = review.final_reply
        else:
            final_reply = None
        conn.execute(
            "UPDATE tickets SET status = %s, final_reply = %s WHERE id = %s",
            (DECISION_STATUS[review.decision], final_reply, ticket_id),
        )
        conn.execute(
            "INSERT INTO reviews (ticket_id, decision, reviewer, override) VALUES (%s, %s, %s, %s)",
            (ticket_id, review.decision, reviewer, override),
        )


# -- chat tickets (Part M2) ---------------------------------------------------------------------------


def insert_chat_ticket(
    conn: psycopg.Connection,
    *,
    language: str | None,
    message: str,
    redacted_message: str,
    retrieved_titles: list[str],
    draft: str | None,
    escalation_reason: str,
    injection: bool,
    prompt_version: str | None,
    calls: list[dict],
    claim_check: dict | None = None,
) -> UUID:
    """An escalated chat conversation, for review: anonymous (no name; the email comes later, if the
    visitor leaves it), with the visitor's raw message and the model's draft if one was written."""
    draft_models = [c["model"] for c in calls if c["step"] == "draft"]
    (ticket_id,) = conn.execute(
        """INSERT INTO tickets (channel, language, message, redacted_message, retrieved_titles, draft, status,
                                escalation_reason, escalation_detail, injection_flag, prompt_version, model,
                                latency_ms, input_tokens, output_tokens, calls, claim_check)
           VALUES ('chat', %s, %s, %s, %s, %s, 'escalated', %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
           RETURNING id""",
        (
            language,
            message,
            redacted_message,
            retrieved_titles,
            draft,
            *reasons.split(escalation_reason),
            injection,
            prompt_version,
            draft_models[0] if draft_models else None,
            round(sum(c["latency_s"] for c in calls) * 1000),
            total([c["input_tokens"] for c in calls]),
            total([c["output_tokens"] for c in calls]),
            Jsonb(calls),
            Jsonb(claim_check) if claim_check is not None else None,
        ),
    ).fetchone()
    return ticket_id


def append_messages(conn: psycopg.Connection, ticket_id: UUID, messages: list[tuple[str, str]]) -> None:
    """Adds (direction, text) pairs to the ticket's conversation, in order. direction: "in" or "out"."""
    with conn.cursor() as cur:
        cur.executemany(
            "INSERT INTO messages (ticket_id, direction, text) VALUES (%s, %s, %s)",
            [(ticket_id, direction, text) for direction, text in messages],
        )


def set_customer_email(conn: psycopg.Connection, ticket_id: UUID, email: str) -> None:
    conn.execute("UPDATE tickets SET customer_email = %s WHERE id = %s", (email, ticket_id))
