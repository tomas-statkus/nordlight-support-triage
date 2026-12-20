"""Part O PR 3: /stats on fixed rows. Every number checked; the page needs the reviewer password."""

from collections.abc import Iterator
from datetime import date

import pytest
from fastapi.testclient import TestClient
from psycopg.types.json import Jsonb

from app import reasons, stats
from app.main import app, get_pool
from tests.conftest import REVIEWER

client = TestClient(app)
pytestmark = pytest.mark.db

FLAGGED_SPAN = "Tomas replies within one hour."  # our reply's sentence, fictional
LONG_AGO = date(2000, 1, 1)  # a cut-off that marks nothing as test traffic
OPERATOR = "operator@example.test"  # fictional: the operator's own address (ALERT_TO in production)


@pytest.fixture
def pool(taskwire_pool, app_settings) -> Iterator:
    app.dependency_overrides[get_pool] = lambda: taskwire_pool
    app_settings["stats_real_since"] = LONG_AGO
    with taskwire_pool.connection() as conn:
        fixture_rows(conn)
    yield taskwire_pool
    with taskwire_pool.connection() as conn:
        conn.execute("TRUNCATE chats, chat_turns, tickets, messages, reviews, email_sends")


def calls(tokens_in=0, tokens_out=0, model="claude-haiku-5-5"):
    return Jsonb([{"step": "draft", "model": model, "latency_s": 1.0, "input_tokens": tokens_in,
                   "output_tokens": tokens_out, "attempts": 1, "verdict": None}])


def ticket(conn, channel, language, reason, latency_ms, tokens=(0, 0), age="1 hour", decision=None, override=None,
           version="p-v3", email="customer@example.test", message="fictional"):
    code, detail = reasons.split(reason)
    (ticket_id,) = conn.execute(
        f"""INSERT INTO tickets (channel, language, message, status, escalation_reason, escalation_detail,
                                 prompt_version, latency_ms, calls, customer_email, created_at)
            VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, now() - interval '{age}') RETURNING id""",
        (channel, language, message, "escalated" if code else "pending_review", code, detail, version, latency_ms,
         calls(*tokens), email),
    ).fetchone()
    if decision:
        conn.execute("INSERT INTO reviews (ticket_id, decision, reviewer, override) VALUES (%s, %s, 'Test Reviewer', %s)",
                     (ticket_id, decision, override))
    return ticket_id


def turn(outcome, reason=None, latency_ms=None, tokens=(0, 0), check=None, version="ans-v9", question="q"):
    return {"outcome": outcome, "reason": reason, "latency_ms": latency_ms, "calls": calls(*tokens),
            "claim_check": None if check is None else Jsonb(check), "prompt_version": version, "question": question}


def chat(conn, turns, ticket_id=None):
    (chat_id,) = conn.execute("INSERT INTO chats (language, ticket_id) VALUES ('en', %s) RETURNING id",
                              (ticket_id,)).fetchone()
    for minutes_ago, t in zip(range(60, 0, -1), turns, strict=False):  # in order, the last one latest
        conn.execute(
            f"""INSERT INTO chat_turns (chat_id, outcome, reason, language, question_redacted, reply, calls,
                                        prompt_version, latency_ms, claim_check, created_at)
                VALUES (%(chat)s, %(outcome)s, %(reason)s, 'en', %(question)s, 'a', %(calls)s, %(prompt_version)s,
                        %(latency_ms)s, %(claim_check)s, now() - interval '{minutes_ago} minutes')""",
            {"chat": chat_id, **t},
        )


def claim(supported, span="A sentence.", problem=None, article="How a project works"):
    return {"kind": "claim", "supported": supported, "span": span, "problem": problem, "article": article}


def fixture_rows(conn):
    # Form and email, prompt p-v3: 3 items, 1 answered; $0.10 + $0.10 (Haiku: $0.10 in, $0.50 out per million).
    ticket(conn, "form", "en", None, 1000, (1_000_000, 0), decision="edit")
    ticket(conn, "email", "lt", "sensitive ticket", 3000, (0, 200_000), decision="reject")
    ticket(conn, "email", "en", "unsupported_claim: check_timeout", 2000, decision="approve", override="send_anyway")
    # Outside the window, reviewed: neither the item nor its review counts (the 20 Dec bug counted the review).
    ticket(conn, "email", "en", "sensitive ticket", 9000, (10**9, 0), age="31 days", decision="edit")
    # A chat's ticket, with its own (older) version and a review: its turns are the items, and its review counts
    # under the chat's latest turn's version, not the ticket's (the 20 Dec bug: versions with reviews, 0 items).
    chat_ticket = ticket(conn, "chat", "en", "not_covered", 9000, (10**9, 0), version="chat-old", decision="reject")
    # The chat, prompt ans-v9: 1 chat, 2 turns, 1 answered; $0.10.
    flagged = {"failure": None, "claims": [
        claim(False, FLAGGED_SPAN, "quote_not_found"), claim(True), {"kind": "exempt", "supported": True}]}
    chat(conn, [turn("answer", None, 4000, (1_000_000, 0), flagged),
                turn("escalate", "not_covered", 6000, check={"failure": "check_timeout", "claims": []})], chat_ticket)
    # A capped turn: no model call, no version.
    chat(conn, [turn("capped", "daily_cap", version=None)])


def test_the_numbers_on_fixed_rows(pool):
    with pool.connection() as conn:
        got = stats.compute(conn, real_since=LONG_AGO)

    assert list(got["versions"]) == ["-", "ans-v9", "p-v3"]  # no "chat-old": it has no items
    triage, chat_, none = (got["versions"][v] for v in ("p-v3", "ans-v9", "-"))

    assert (triage.items, triage.answered, triage.escalated, triage.conversations) == (3, 1, 2, 3)
    assert triage.volume == [("email", "en", 1), ("email", "lt", 1), ("form", "en", 1)]
    assert triage.reasons == [("Sensitive ticket", 1), ("Claim check: unsupported claim", 1)]
    assert triage.latency == [("email", 2, 2500.0, 2950.0), ("form", 1, 1000.0, 1000.0)]
    assert triage.cost_per_conversation == pytest.approx(0.2 / 3)
    assert (triage.reviews, triage.edits, triage.rejects, triage.send_anyway, triage.overrides) == (3, 1, 1, 1, 3)
    assert triage.checked == 0  # the claim-check rate is the chat's shadow mode only

    assert (chat_.items, chat_.answered, chat_.conversations) == (2, 1, 1)
    assert chat_.reasons == [("Question not covered by the articles", 1)]
    assert chat_.latency == [("chat", 2, 5000.0, 5900.0)]
    assert chat_.cost_per_conversation == pytest.approx(0.10)
    assert (chat_.reviews, chat_.rejects) == (1, 1)  # the chat ticket's review, under its turns' version
    assert (chat_.checked, chat_.flagged, chat_.check_failed) == (2, 1, 1)
    assert [(v, span, problem) for _, v, span, problem, _ in got["flagged"]] == [
        ("ans-v9", FLAGGED_SPAN, "quote_not_found")]

    assert (none.items, none.reasons, none.latency, none.reviews) == (1, [("Chat daily cost cap reached", 1)], [], 0)
    assert got["version_label"]("-") == "no version (chat turns before 20 Dec 2026, and capped turns)"


def test_test_traffic_is_left_out_unless_all_is_asked_for(pool):
    with pool.connection() as conn:
        ticket(conn, "email", "en", None, 1000, email=OPERATOR.upper(), decision="edit")  # the operator's address
        ticket(conn, "form", "en", None, 1000, message="  [TEST] does the form work?")
        ticket(conn, "email", "en", None, 1000, age="3 days", email="early@example.test")  # before the cut-off
        operator_chat = ticket(conn, "chat", "en", "daily_cap", None, email=OPERATOR)
        chat(conn, [turn("answer", latency_ms=1000), turn("answer", latency_ms=1000)], operator_chat)
        chat(conn, [turn("capped", "daily_cap", version=None, question="Alert drill (fictional): how does it start?")])
        (cut_off,) = conn.execute("SELECT (now() - interval '2 days')::date").fetchone()

        real = stats.compute(conn, test_emails=(OPERATOR,), real_since=cut_off)
        everything = stats.compute(conn, real_only=False, test_emails=(OPERATOR,), real_since=cut_off)

    def items(got):
        return {v: n.items for v, n in got["versions"].items()}

    def reviews(got):
        return {v: n.reviews for v, n in got["versions"].items() if n.reviews}

    assert items(real) == {"-": 1, "ans-v9": 2, "p-v3": 3}  # as in the first test
    assert reviews(real) == {"ans-v9": 1, "p-v3": 3}
    assert items(everything) == {"-": 2, "ans-v9": 4, "p-v3": 6}  # + 3 tickets and 3 turns
    assert reviews(everything) == {"ans-v9": 1, "p-v3": 4}
    assert (real["real_only"], everything["real_only"]) == (True, False)


def test_the_page_needs_the_password_and_shows_the_numbers(pool, app_settings):
    app_settings["alert_to"] = OPERATOR
    with pool.connection() as conn:
        ticket(conn, "email", "en", None, 1000, email=OPERATOR)

    assert client.get("/stats").status_code == 401
    page = client.get("/stats", auth=REVIEWER)
    assert page.status_code == 200
    for text in ("real traffic", "Show all traffic", "Prompt version p-v3", "Prompt version ans-v9",
                 "Prompt version no version (chat turns before 20 Dec 2026, and capped turns)",
                 "1 (33%)", "3 (100%): 1 edited, 1 rejected, 1 sent anyway", "$0.0667", "2.5 s", "5.9 s",
                 FLAGGED_SPAN, "quote_not_found", "Sensitive ticket"):
        assert text in page.text, text
    assert "fictional" not in page.text and OPERATOR not in page.text  # no customer text, no address
    assert '<tr><th>Items</th><td class="n">4</td></tr>' not in page.text

    everything = client.get("/stats?all=1", auth=REVIEWER).text
    assert "all traffic" in everything and "Show real traffic only" in everything
    assert '<tr><th>Items</th><td class="n">4</td></tr>' in everything  # p-v3 with the operator's ticket
