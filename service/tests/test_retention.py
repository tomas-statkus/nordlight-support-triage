"""Chat retention and deletion on request (Part M2): what the privacy notice promises.
Marked db: needs TEST_DATABASE_URL (tests/conftest.py). Emails are fictional."""

import psycopg
import pytest

from app import db, retention
from scripts.erase_chat import erase

pytestmark = pytest.mark.db


@pytest.fixture
def conn(migrated_url):
    with db.connect(migrated_url, vector=False, autocommit=True) as conn:
        yield conn


def chat(conn, age_days, *, email=None, turns=1):
    """A conversation `age_days` old with `turns` turns, escalated to a ticket when email is given."""
    ticket = None
    if email is not None:
        (ticket,) = conn.execute(
            f"""INSERT INTO tickets (channel, message, status, customer_email, created_at)
                VALUES ('chat', 'q', 'escalated', %s, now() - interval '{age_days} days') RETURNING id""",
            (email,),
        ).fetchone()
        conn.execute("INSERT INTO messages (ticket_id, direction, text) VALUES (%s, 'in', 'q')", (ticket,))
    (chat_id,) = conn.execute(
        f"INSERT INTO chats (language, ticket_id, created_at) VALUES ('en', %s, now() - interval '{age_days} days') "
        "RETURNING id",
        (ticket,),
    ).fetchone()
    for _ in range(turns):
        conn.execute(
            f"""INSERT INTO chat_turns (chat_id, created_at, outcome, question_redacted, reply, claim_check)
                VALUES (%s, now() - interval '{age_days} days', 'answer', 'q', 'a', '{{"claims": []}}')""",
            (chat_id,),
        )
    return chat_id, ticket


def count(conn, table):
    return conn.execute(f"SELECT count(*) FROM {table}").fetchone()[0]


def test_chat_turns_go_within_30_days_and_chat_tickets_within_12_months(conn):
    chat(conn, 10)  # kept
    chat(conn, 29.5)  # deleted: a day short of the 30-day promise
    chat(conn, 200, email="old@example.com")  # turns deleted, ticket and conversation kept
    chat(conn, 364.5, email="older@example.com")  # everything deleted

    assert retention.purge(conn) == retention.Purged(chat_turns=3, tickets=1, chats=2)
    assert count(conn, "chat_turns") == 1
    # Part O PR 2: a turn's claim items go with it, so they never outlive the 30-day promise.
    assert conn.execute("SELECT count(*) FROM chat_turns WHERE claim_check IS NOT NULL").fetchone()[0] == 1
    assert [e for (e,) in conn.execute("SELECT customer_email FROM tickets")] == ["old@example.com"]
    assert count(conn, "messages") == 1  # the kept ticket's conversation
    assert count(conn, "chats") == 2  # the recent one, and the one whose ticket is kept


def test_form_tickets_are_not_touched(conn):
    conn.execute("INSERT INTO tickets (channel, message, created_at) VALUES ('form', 'q', now() - interval '3 years')")
    retention.purge(conn)
    assert count(conn, "tickets") == 1


def test_the_purge_runs_at_most_hourly_and_retries_after_a_failure(migrated_url):
    retention.reset()
    clock = iter([0.0, 10.0, 4000.0]).__next__
    pool = db.make_pool(migrated_url)
    pool.open()
    try:
        assert retention.purge_if_due(pool, clock) is not None
        assert retention.purge_if_due(pool, clock) is None  # 10 s later: skipped
        assert retention.purge_if_due(pool, clock) is not None
    finally:
        pool.close()

    class Broken:
        def connection(self):
            raise psycopg.OperationalError("db.internal down")

    retention.reset()
    assert retention.purge_if_due(Broken(), iter([0.0]).__next__) is None
    assert retention._last_run == float("-inf")  # tried again on the next call


def test_erase_deletes_every_chat_record_for_the_email_and_nothing_else(conn):
    chat(conn, 1, email="Visitor@Example.com", turns=2)
    chat(conn, 2, email="visitor@example.com")
    chat(conn, 1, email="someone.else@example.com")
    chat(conn, 1)  # anonymous

    assert erase(conn, "visitor@example.com", dry_run=True) == (2, 2)
    assert count(conn, "tickets") == 3  # rolled back

    assert erase(conn, " visitor@example.com ") == (2, 2)
    assert [e for (e,) in conn.execute("SELECT customer_email FROM tickets")] == ["someone.else@example.com"]
    assert count(conn, "chats") == 2 and count(conn, "chat_turns") == 2


# -- Part N: email tickets ----------------------------------------------------------------------------------


def email_ticket(conn, age_days, email):
    (ticket,) = conn.execute(
        f"""INSERT INTO tickets (channel, message, status, customer_email, created_at)
            VALUES ('email', 'q', 'approved', %s, now() - interval '{age_days} days') RETURNING id""", (email,)
    ).fetchone()
    conn.execute("INSERT INTO messages (ticket_id, direction, text) VALUES (%s, 'in', 'q')", (ticket,))
    conn.execute("INSERT INTO email_sends (ticket_id, to_email, subject, body) VALUES (%s, %s, 'Re: q', 'a')",
                 (ticket, email))


def test_email_tickets_go_within_12_months_with_their_thread_and_sent_replies(conn):
    email_ticket(conn, 364.5, "old@example.com")  # its thread's newest message is from today
    email_ticket(conn, 300, "recent@example.com")
    assert retention.purge(conn).tickets == 1
    assert [e for (e,) in conn.execute("SELECT to_email FROM email_sends")] == ["recent@example.com"]
    assert count(conn, "messages") == 1


def test_erase_covers_email_tickets_too(conn):
    email_ticket(conn, 1, "Visitor@example.com")
    chat(conn, 1, email="visitor@example.com")
    assert erase(conn, "visitor@example.com") == (2, 1)
    assert count(conn, "email_sends") == count(conn, "messages") == 0
