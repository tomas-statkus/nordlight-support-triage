"""Sending an approved email reply through Resend (Part N). Only the reviewer's routes call this module:
nothing is ever sent without a person's decision (CLAUDE.md), and tests/test_email.py checks that the
inbound path makes no call to Resend.

The decision and an email_sends row (the exact payload) are saved in one transaction, then Resend is
called and the result stored. So every failure leaves a row the review page shows with a Retry button.

Sending twice is the risk in a retry. Resend remembers an Idempotency-Key for 24 hours and answers a
repeat without sending again (resend.com/docs/dashboard/emails/idempotency-keys), so:
- failed: Resend clearly refused, or was never reached. Nothing was sent; a retry uses a new key.
- unknown: a timeout or a server error. It may have been sent; a retry repeats the same key. Once that
  key may have expired, the reviewer has to check Resend's dashboard and say which it was.

"sent" means accepted by Resend. A later bounce shows only in Resend's dashboard (README Known issues).
"""

import logging
import re
from typing import Any, Literal
from uuid import UUID

import httpx
import psycopg
from psycopg.rows import dict_row
from psycopg_pool import ConnectionPool

from app import alerts, tickets
from app.channels.email import NO_ID_DOMAIN
from app.pipeline.claims import blocks_sending
from app.pipeline.meta import matched_phrases
from app.schemas import Review

logger = logging.getLogger(__name__)

RESEND_URL = "https://api.resend.com/emails"
SENDER = "Taskwire <support@taskwirehq.com>"
REPLY_TO = "support@taskwirehq.com"
USER_AGENT = "support-service/1.0"  # Resend refuses requests without one
TIMEOUT_S = 15.0

KEY_HOURS = 23  # an hour short of the 24 Resend remembers a key for
STALE_MINUTES = 2  # a row still "sending" after this: the api stopped between saving and the answer

# What redaction leaves in a draft (app/pipeline/redact.py). Fine for a reviewer, not for a customer.
PLACEHOLDER = re.compile(r"\[(?:NAME|EMAIL|IBAN|CARD|PHONE|PERSONAL_CODE)\]")


class SendingNotConfigured(Exception):
    """RESEND_API_KEY isn't set: the decision is refused, so the ticket stays in the queue."""


def send_problems(text: str | None) -> list[str]:
    """Words in a reply a customer shouldn't see: talk about its own sources (meta_talk) and
    placeholders. The reviewer has to confirm before such a reply is sent."""
    return [*matched_phrases(text or ""), *dict.fromkeys(PLACEHOLDER.findall(text or ""))]


def claim_override(conn: psycopg.Connection, ticket_id: UUID, decision: Review) -> str | None:
    """Part O: a draft whose claim check found an unsupported claim, or couldn't be done, isn't sent as it
    is. Returns how the reviewer let it through ('edited': they changed the text; 'send_anyway': they
    ticked the box), None when nothing needed it. Raises ReviewConflict (409) otherwise. An edit isn't
    checked again: rewriting it is the reviewer taking responsibility, and send_problems() still runs."""
    if decision.decision == "reject":
        return None
    draft, stored = conn.execute("SELECT draft, claim_check FROM tickets WHERE id = %s", (ticket_id,)).fetchone()
    if not blocks_sending(stored):
        return None
    if decision.decision == "edit" and (decision.final_reply or "").strip() != (draft or "").strip():
        return "edited"
    if decision.send_anyway:
        return "send_anyway"
    raise tickets.ReviewConflict(
        "not sent: the draft has claims no retrieved article states, or they couldn't be checked. "
        "Edit it, or tick \"Send anyway\""
    )


def reply_subject(subject: str | None) -> str:
    """"Re: <subject>", without stacking prefixes: mail programs thread on the same subject."""
    bare = re.sub(r"^(?:\s*(?:re|fwd?|ats|rv)\s*:)+\s*", "", subject or "", flags=re.IGNORECASE).strip()
    return f"Re: {bare or 'your message to Taskwire'}"


# -- the reviewer's decision --------------------------------------------------------------------------


def review(
    conn: psycopg.Connection, ticket_id: UUID, decision: Review, reviewer: str, can_send: bool
) -> UUID | None:
    """Applies the review; for an email ticket's approve or edit, also queues the reply and returns its
    send id. One transaction: a refusal changes nothing. Raises as tickets.apply_review, and
    SendingNotConfigured."""
    with conn.transaction():
        row = conn.execute("SELECT channel FROM tickets WHERE id = %s FOR UPDATE", (ticket_id,)).fetchone()
        if row is None or row[0] != "email":
            tickets.apply_review(conn, ticket_id, decision, reviewer)  # raises TicketNotFound for None
            return None
        latest = conn.execute(
            "SELECT max(id) FROM messages WHERE ticket_id = %s AND direction = 'in'", (ticket_id,)
        ).fetchone()[0]
        if decision.last_message_id is not None and decision.last_message_id != latest:
            raise tickets.ReviewConflict("the customer has written again since you opened this page: reload it")
        override = claim_override(conn, ticket_id, decision)
        tickets.apply_review(conn, ticket_id, decision, reviewer, override)
        if decision.decision == "reject":
            return None
        if not can_send:
            raise SendingNotConfigured
        to_email, subject, body = conn.execute(
            "SELECT customer_email, subject, final_reply FROM tickets WHERE id = %s", (ticket_id,)
        ).fetchone()
        # The page's one tick ("Send anyway: I've checked the flagged parts") is send_anyway; send_flagged
        # is still accepted from API clients.
        if not (decision.send_flagged or decision.send_anyway) and (problems := send_problems(body)):
            raise tickets.ReviewConflict(
                f"not sent: the reply contains {', '.join(repr(p) for p in problems)}. "
                "Change it, or tick \"Send anyway\" to send it as it is"
            )
        message_id, refs = conn.execute(
            "SELECT email_message_id, refs FROM messages WHERE id = %s", (latest,)
        ).fetchone()
        chain = [i for i in [*(refs or []), message_id] if i and not i.endswith(f"@{NO_ID_DOMAIN}>")]
        conn.execute(
            "UPDATE email_sends SET status = 'superseded', updated_at = now() WHERE ticket_id = %s AND status = 'failed'",
            (ticket_id,),
        )
        (send_id,) = conn.execute(
            """INSERT INTO email_sends (ticket_id, to_email, subject, body, in_reply_to, refs)
               VALUES (%s, %s, %s, %s, %s, %s) RETURNING id""",
            (ticket_id, to_email, reply_subject(subject), body,
             message_id if message_id in chain else None, chain),
        ).fetchone()
    return send_id


# -- sending --------------------------------------------------------------------------------------------


def _post(send: dict[str, Any], api_key: str, transport: httpx.BaseTransport | None) -> tuple[str, str | None, str | None]:
    """(status, provider id, error) for one call to Resend."""
    headers = {"In-Reply-To": send["in_reply_to"]} if send["in_reply_to"] else {}
    if send["refs"]:
        headers["References"] = " ".join(send["refs"])
    payload = {"from": SENDER, "to": [send["to_email"]], "reply_to": REPLY_TO, "subject": send["subject"],
               "text": send["body"], "headers": headers}
    try:
        with httpx.Client(timeout=TIMEOUT_S, transport=transport) as client:
            response = client.post(RESEND_URL, json=payload, headers={
                "Authorization": f"Bearer {api_key}",
                "Idempotency-Key": f"{send['id']}/{send['attempt']}",
                "User-Agent": USER_AGENT,
            })
    except (httpx.ConnectError, httpx.ConnectTimeout) as error:
        return "failed", None, f"Resend not reached ({type(error).__name__})"
    except httpx.HTTPError as error:
        return "unknown", None, f"no answer from Resend ({type(error).__name__})"
    try:
        answer = response.json()
    except ValueError:
        answer = None
    answer = answer if isinstance(answer, dict) else {}
    if response.is_success:
        provider_id = answer.get("id")
        if isinstance(provider_id, str) and provider_id:
            return "sent", provider_id, None
        return "unknown", None, "Resend answered without an id"
    error = f"HTTP {response.status_code}: {answer.get('name', 'unknown error')}. {answer.get('message', '')}"[:300]
    # 409: another request with this key is running, or used it before. 5xx: it may have gone out.
    unclear = response.status_code == 409 or response.status_code >= 500
    return ("unknown" if unclear else "failed"), None, error


def _finish(conn: psycopg.Connection, send: dict[str, Any], provider_id: str | None) -> None:
    """Marks a send as sent and adds the reply to the ticket's conversation."""
    conn.execute(
        "UPDATE email_sends SET status = 'sent', provider_id = %s, error = NULL, updated_at = now() WHERE id = %s",
        (provider_id, send["id"]),
    )
    tickets.append_messages(conn, send["ticket_id"], [("out", send["body"])])


def deliver(pool: ConnectionPool, send_id: UUID, api_key: str, transport: httpx.BaseTransport | None = None) -> str:
    """Sends a queued reply and stores the result; returns the status. No connection is held while
    Resend is called."""
    with pool.connection() as conn, conn.cursor(row_factory=dict_row) as cur:
        send = cur.execute("SELECT * FROM email_sends WHERE id = %s AND status = 'sending'", (send_id,)).fetchone()
    if send is None:
        raise tickets.ReviewConflict("nothing to send")
    status, provider_id, error = _post(send, api_key, transport)
    with pool.connection() as conn, conn.transaction():
        current = conn.execute("SELECT status FROM email_sends WHERE id = %s FOR UPDATE", (send_id,)).fetchone()
        if current == ("sent",):  # a retry of a slow first call finished before it
            return "sent"
        if status == "sent":
            _finish(conn, send, provider_id)
        else:
            conn.execute(
                "UPDATE email_sends SET status = %s, error = %s, updated_at = now() WHERE id = %s",
                (status, error, send_id),
            )
    # The error text can quote the address, so the log gets the status only; the page shows the error.
    log = logger.info if status == "sent" else logger.warning
    log("email send %s for ticket %s: %s (attempt %d)", send_id, send["ticket_id"], status, send["attempt"])
    if status != "sent":
        # Part O PR 3. The error's first words only ("HTTP 422", "Resend not reached (ConnectError)"): Resend's
        # message can quote the address.
        alerts.alert("email_send_failed", {"ticket": send["ticket_id"], "send": send_id, "status": status,
                                           "attempt": send["attempt"], "error": (error or "").split(":")[0]})
    return status


Checked = Literal["not_sent", "was_sent"]  # what the reviewer saw in Resend's dashboard


def prepare_retry(conn: psycopg.Connection, ticket_id: UUID, send_id: UUID, checked: Checked | None) -> bool:
    """Claims a failed or unclear send for another try; True if deliver() should run. The row lock makes
    a double click a conflict. Raises TicketNotFound or ReviewConflict."""
    with conn.transaction(), conn.cursor(row_factory=dict_row) as cur:
        send = cur.execute(
            """SELECT *, updated_at < now() - make_interval(mins => %s) AS stale,
                      key_since < now() - make_interval(hours => %s) AS key_expired
               FROM email_sends WHERE id = %s AND ticket_id = %s FOR UPDATE""",
            (STALE_MINUTES, KEY_HOURS, send_id, ticket_id),
        ).fetchone()
        if send is None:
            raise tickets.TicketNotFound(ticket_id)
        unclear = send["status"] == "unknown" or (send["status"] == "sending" and send["stale"])
        if send["status"] != "failed" and not unclear:
            raise tickets.ReviewConflict(f"this reply is already {send['status']}")
        if unclear and checked == "was_sent":
            _finish(conn, send, None)
            return False
        if unclear and send["key_expired"] and checked != "not_sent":
            raise tickets.ReviewConflict("it may have been sent: check Resend's dashboard and say which it was")
        new_key = send["status"] == "failed" or checked == "not_sent"
        conn.execute(
            """UPDATE email_sends SET status = 'sending', error = NULL, updated_at = now(),
                      attempt = attempt + %s, key_since = CASE WHEN %s THEN now() ELSE key_since END
               WHERE id = %s""",
            (int(new_key), new_key, send_id),
        )
    return True


# -- for the review page ----------------------------------------------------------------------------------


def unsent(conn: psycopg.Connection) -> list[dict[str, Any]]:
    """Approved replies that didn't clearly go out, oldest first."""
    with conn.cursor(row_factory=dict_row) as cur:
        return cur.execute(
            """SELECT id, ticket_id, created_at, to_email, subject, body, error, attempt,
                      CASE WHEN status = 'failed' THEN 'failed' ELSE 'unknown' END AS status,
                      status <> 'failed' AND key_since < now() - make_interval(hours => %s) AS must_check
               FROM email_sends
               WHERE status IN ('failed', 'unknown')
                  OR (status = 'sending' AND updated_at < now() - make_interval(mins => %s))
               ORDER BY created_at""",
            (KEY_HOURS, STALE_MINUTES),
        ).fetchall()


def recently_sent(conn: psycopg.Connection, limit: int = 5) -> list[dict[str, Any]]:
    with conn.cursor(row_factory=dict_row) as cur:
        return cur.execute(
            """SELECT ticket_id, updated_at, to_email, subject, provider_id FROM email_sends
               WHERE status = 'sent' ORDER BY updated_at DESC LIMIT %s""",
            (limit,),
        ).fetchall()
