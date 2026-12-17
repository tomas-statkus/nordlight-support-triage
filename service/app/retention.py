"""Deleting chat and email data on time (Parts M2 and N), as the privacy notice on taskwirehq.com promises:

- chat messages (chat_turns, stored redacted) are deleted within 30 days;
- an escalated conversation is an inquiry: its ticket (raw message, the visitor's email, the
  conversation in messages, reviews) is deleted within 12 months, as the notice says of inquiries;
- an email to support@ is an inquiry too: its ticket, thread and sent replies go within 12 months of
  the first email, however recent the last one is. Resend's copy of a reply and the forwarded copy in
  Gmail are outside this database (README, Part N).

The cut-offs are a day short of each promise (29 days, 364 days) because the purge runs about daily,
not continuously. It runs when the app starts and from GET /health, at most once an hour; the readiness
probe calls /health every 10 s while a replica runs. The api scales to zero, so
.github/workflows/retention.yml wakes it once a day (GET /health), which starts it and so runs the
purge, even when nobody chats. Deletion on request: scripts/erase_chat.py.

Form tickets (Nordlight's demo) aren't touched here (Part O's /privacy/erase).
"""

import logging
import threading
import time
from dataclasses import dataclass

import psycopg
from psycopg_pool import ConnectionPool

logger = logging.getLogger(__name__)

CHAT_TURN_DAYS = 29  # promise: within 30 days
TICKET_DAYS = 364  # promise: within 12 months
TICKET_CHANNELS = ["chat", "email"]
MIN_INTERVAL_S = 3600.0


@dataclass(frozen=True)
class Purged:
    chat_turns: int
    tickets: int
    chats: int


def purge(conn: psycopg.Connection) -> Purged:
    """Deletes expired data in one transaction. Messages, reviews and email sends go with their ticket
    (ON DELETE CASCADE); a chat whose ticket is deleted loses the link (ON DELETE SET NULL)."""
    with conn.transaction():
        turns = conn.execute(
            "DELETE FROM chat_turns WHERE created_at < now() - make_interval(days => %s)", (CHAT_TURN_DAYS,)
        ).rowcount
        tickets = conn.execute(
            "DELETE FROM tickets WHERE channel = ANY(%s) AND created_at < now() - make_interval(days => %s)",
            (TICKET_CHANNELS, TICKET_DAYS),
        ).rowcount
        # A chat row holds only its language and ticket link; it goes once it has neither turns nor ticket.
        chats = conn.execute(
            """DELETE FROM chats c
               WHERE c.ticket_id IS NULL AND c.created_at < now() - make_interval(days => %s)
                 AND NOT EXISTS (SELECT 1 FROM chat_turns t WHERE t.chat_id = c.id)""",
            (CHAT_TURN_DAYS,),
        ).rowcount
    return Purged(turns, tickets, chats)


_last_run = float("-inf")
_lock = threading.Lock()


def purge_if_due(pool: ConnectionPool, clock=time.monotonic) -> Purged | None:
    """Runs purge() unless it ran in the last hour. Never raises: a failed purge is logged as an error
    (it breaks a promise, so it must be seen) and tried again on the next call."""
    global _last_run  # module state: one purge clock per process, like the rate limiter
    now = clock()
    with _lock:
        if now - _last_run < MIN_INTERVAL_S:
            return None
        _last_run = now
    try:
        with pool.connection() as conn:
            purged = purge(conn)
    except Exception as error:  # noqa: BLE001  the type only: a driver message can name the host
        logger.error("retention purge failed: %s", type(error).__name__)
        with _lock:
            _last_run = float("-inf")
        return None
    logger.info("retention purge: %d turns, %d tickets, %d chats deleted", *vars(purged).values())
    return purged


def reset() -> None:
    """For tests: forget the last run."""
    global _last_run
    with _lock:
        _last_run = float("-inf")
