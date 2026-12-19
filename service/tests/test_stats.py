"""Part O PR 3: /stats on fixed rows. Every number checked; the page needs the reviewer password."""

from collections.abc import Iterator

import pytest
from fastapi.testclient import TestClient
from psycopg.types.json import Jsonb

from app import reasons, stats
from app.main import app, get_pool
from tests.conftest import REVIEWER

client = TestClient(app)
pytestmark = pytest.mark.db

FLAGGED_SPAN = "Tomas replies within one hour."  # our reply's sentence, fictional


@pytest.fixture
def pool(taskwire_pool, app_settings) -> Iterator:
    app.dependency_overrides[get_pool] = lambda: taskwire_pool
    with taskwire_pool.connection() as conn:
        fixture_rows(conn)
    yield taskwire_pool
    with taskwire_pool.connection() as conn:
        conn.execute("TRUNCATE chats, chat_turns, tickets, messages, reviews, email_sends")


def calls(tokens_in=0, tokens_out=0, model="claude-haiku-5-5"):
    return Jsonb([{"step": "draft", "model": model, "latency_s": 1.0, "input_tokens": tokens_in,
                   "output_tokens": tokens_out, "attempts": 1, "verdict": None}])


def ticket(conn, channel, language, reason, latency_ms, tokens=(0, 0), age="1 hour", decision=None, override=None):
    code, detail = reasons.split(reason)
    (ticket_id,) = conn.execute(
        f"""INSERT INTO tickets (channel, language, message, status, escalation_reason, escalation_detail,
                                 prompt_version, latency_ms, calls, created_at)
            VALUES (%s, %s, 'fictional', %s, %s, %s, 'p-v3', %s, %s, now() - interval '{age}') RETURNING id""",
        (channel, language, "escalated" if code else "pending_review", code, detail, latency_ms, calls(*tokens)),
    ).fetchone()
    if decision:
        conn.execute("INSERT INTO reviews (ticket_id, decision, reviewer, override) VALUES (%s, %s, 'Test Reviewer', %s)",
                     (ticket_id, decision, override))


def chat(conn, turns):
    (chat_id,) = conn.execute("INSERT INTO chats (language) VALUES ('en') RETURNING id").fetchone()
    for outcome, reason, latency_ms, tokens, check in turns:
        conn.execute(
            """INSERT INTO chat_turns (chat_id, outcome, reason, language, question_redacted, reply, calls,
                                       prompt_version, latency_ms, claim_check)
               VALUES (%s, %s, %s, 'en', 'q', 'a', %s, 'ans-v9', %s, %s)""",
            (chat_id, outcome, reason, calls(*tokens), latency_ms, None if check is None else Jsonb(check)),
        )


def claim(supported, span="A sentence.", problem=None, article="How a project works"):
    return {"kind": "claim", "supported": supported, "span": span, "problem": problem, "article": article}


def fixture_rows(conn):
    # Form and email, prompt p-v3: 3 items, 1 answered; $0.10 + $0.10 (Haiku: $0.10 in, $0.50 out per million).
    ticket(conn, "form", "en", None, 1000, (1_000_000, 0), decision="edit")
    ticket(conn, "email", "lt", "sensitive ticket", 3000, (0, 200_000), decision="reject")
    ticket(conn, "email", "en", "unsupported_claim: check_timeout", 2000, decision="approve", override="send_anyway")
    ticket(conn, "email", "en", "sensitive ticket", 9000, (10**9, 0), age="31 days")  # outside the window
    ticket(conn, "chat", "en", "not_covered", 9000, (10**9, 0))  # a chat's ticket: its turn is counted
    # The chat, prompt ans-v9: 2 chats, 3 turns, 1 answered; $0.10.
    flagged = {"failure": None, "claims": [
        claim(False, FLAGGED_SPAN, "quote_not_found"), claim(True), {"kind": "exempt", "supported": True}]}
    chat(conn, [("answer", None, 4000, (1_000_000, 0), flagged),
                ("escalate", "not_covered", 6000, (0, 0), {"failure": "check_timeout", "claims": []})])
    chat(conn, [("capped", "daily_cap", None, (0, 0), None)])


def test_the_numbers_on_fixed_rows(pool):
    with pool.connection() as conn:
        got = stats.compute(conn)

    assert list(got["versions"]) == ["ans-v9", "p-v3"]
    triage, chat_ = got["versions"]["p-v3"], got["versions"]["ans-v9"]

    assert (triage.items, triage.answered, triage.escalated, triage.conversations) == (3, 1, 2, 3)
    assert triage.volume == [("email", "en", 1), ("email", "lt", 1), ("form", "en", 1)]
    assert triage.reasons == [("Sensitive ticket", 1), ("Claim check: unsupported claim", 1)]
    assert triage.latency == [("email", 2, 2500.0, 2950.0), ("form", 1, 1000.0, 1000.0)]
    assert triage.cost_per_conversation == pytest.approx(0.2 / 3)
    assert (triage.reviews, triage.edits, triage.rejects, triage.send_anyway, triage.overrides) == (3, 1, 1, 1, 3)
    assert triage.checked == 0  # the claim-check rate is the chat's shadow mode only

    assert (chat_.items, chat_.answered, chat_.conversations) == (3, 1, 2)
    assert chat_.reasons == [("Chat daily cost cap reached", 1), ("Question not covered by the articles", 1)]
    assert chat_.latency == [("chat", 2, 5000.0, 5900.0)]  # the capped turn has no latency
    assert chat_.cost_per_conversation == pytest.approx(0.05)
    assert (chat_.checked, chat_.flagged, chat_.check_failed, chat_.reviews) == (2, 1, 1, 0)
    assert [(v, span, problem) for _, v, span, problem, _ in got["flagged"]] == [
        ("ans-v9", FLAGGED_SPAN, "quote_not_found")]


def test_the_page_needs_the_password_and_shows_the_numbers(pool):
    assert client.get("/stats").status_code == 401
    page = client.get("/stats", auth=REVIEWER)
    assert page.status_code == 200
    for text in ("Prompt version p-v3", "Prompt version ans-v9", "1 (33%)", "3 (100%): 1 edited, 1 rejected, 1 sent anyway",
                 "$0.0667", "2.5 s", "5.9 s", FLAGGED_SPAN, "quote_not_found", "Sensitive ticket"):
        assert text in page.text, text
    assert "fictional" not in page.text  # the customers' messages never appear
