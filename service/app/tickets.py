"""Storing tickets and reviews. Raw SQL through psycopg 3, as in app/kb.

A review is one transaction: the ticket row is locked (SELECT ... FOR UPDATE), checked, updated and
the review recorded, so two reviewers deciding at once can't both win; the second gets a conflict.
"""

from typing import Any
from uuid import UUID

import psycopg
from psycopg.rows import dict_row
from psycopg.types.json import Jsonb

from app.pipeline.triage import Triaged
from app.schemas import Review, Ticket, TicketStatus

REVIEWABLE = ("pending_review", "escalated")
DECISION_STATUS: dict[str, TicketStatus] = {"approve": "approved", "edit": "edited", "reject": "rejected"}

COLUMNS = """id, created_at, channel, language, customer_name, customer_email, order_number, message,
             redacted_message, labels, route, retrieved_titles, draft, final_reply, status,
             escalation_reason, injection_flag, prompt_version, model, latency_ms, input_tokens,
             output_tokens, calls"""


class TicketNotFound(LookupError):
    pass


class ReviewConflict(Exception):
    """The review can't be applied to the ticket as it is now (HTTP 409)."""


class InvalidReview(ValueError):
    """The review contradicts itself (HTTP 422)."""


def _total(values: list[int | None]) -> int | None:
    known = [v for v in values if v is not None]
    return sum(known) if known else None


def insert_ticket(conn: psycopg.Connection, ticket: Ticket, triaged: Triaged, channel: str = "form") -> UUID:
    calls = triaged.calls
    (ticket_id,) = conn.execute(
        """INSERT INTO tickets (channel, language, customer_name, customer_email, order_number, message,
                                redacted_message, labels, route, retrieved_titles, draft, status,
                                escalation_reason, injection_flag, prompt_version, model, latency_ms,
                                input_tokens, output_tokens, calls)
           VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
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
            triaged.escalation_reason,
            triaged.injection,
            triaged.prompt_version,
            triaged.draft_model or (calls[0].model if calls else None),
            round(sum(c.latency_s for c in calls) * 1000),
            _total([c.input_tokens for c in calls]),
            _total([c.output_tokens for c in calls]),
            Jsonb(triaged.calls_json()),
        ),
    ).fetchone()
    return ticket_id


def list_tickets(conn: psycopg.Connection, statuses: list[str] | None = None) -> list[dict[str, Any]]:
    """Oldest first: the review queue is worked in arrival order."""
    with conn.cursor(row_factory=dict_row) as cur:
        if statuses:
            cur.execute(
                f"SELECT {COLUMNS} FROM tickets WHERE status = ANY(%s) ORDER BY created_at, id", (statuses,)
            )
        else:
            cur.execute(f"SELECT {COLUMNS} FROM tickets ORDER BY created_at, id")
        return cur.fetchall()


def get_ticket(conn: psycopg.Connection, ticket_id: UUID) -> dict[str, Any]:
    """The ticket with its reviews. Raises TicketNotFound."""
    with conn.cursor(row_factory=dict_row) as cur:
        row = cur.execute(f"SELECT {COLUMNS} FROM tickets WHERE id = %s", (ticket_id,)).fetchone()
        if row is None:
            raise TicketNotFound(ticket_id)
        row["reviews"] = cur.execute(
            "SELECT decision, reviewer, reviewed_at FROM reviews WHERE ticket_id = %s ORDER BY reviewed_at, id",
            (ticket_id,),
        ).fetchall()
    return row


def apply_review(conn: psycopg.Connection, ticket_id: UUID, review: Review, reviewer: str) -> None:
    """Writes the decision and the final reply. Sends nothing: sending is Part M (chat) and Part N (email).

    Raises TicketNotFound; ReviewConflict if the ticket was already reviewed or has no draft to
    approve (so an empty reply is never saved as approved); InvalidReview for an approve that
    carries a different reply (that's an edit)."""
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
            "INSERT INTO reviews (ticket_id, decision, reviewer) VALUES (%s, %s, %s)",
            (ticket_id, review.decision, reviewer),
        )
