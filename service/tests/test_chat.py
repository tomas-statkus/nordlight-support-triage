"""POST /chat and /chat/email (Part M2) on a real Postgres with fake models. Marked db: needs
TEST_DATABASE_URL (tests/conftest.py). Visitors, names and emails are fictional."""

import logging
from collections.abc import Iterator

import pytest
from fastapi.testclient import TestClient

from app.channels.chat import BOOKING_URL, HOLDING, MAX_MESSAGES, fixed_text, respond
from app.main import app, get_backends, get_pool, limiter
from tests.conftest import REVIEWER
from tests.fakes import FakeBackend, FakeChecker, FakeEmbedder, backends

pytestmark = pytest.mark.db
client = TestClient(app, headers={"Origin": "https://taskwirehq.com"})

ANSWER = "It starts with a free 15-minute call."


@pytest.fixture(autouse=True)
def fresh_limits():
    limiter.clear()


@pytest.fixture
def pool(taskwire_pool, app_settings) -> Iterator:
    app.dependency_overrides[get_pool] = lambda: taskwire_pool
    yield taskwire_pool
    with taskwire_pool.connection() as conn:
        conn.execute("TRUNCATE chats, chat_turns, tickets, messages, reviews, email_sends")


@pytest.fixture
def drafts(pool):
    """The drafter's scripted replies: append before posting. An unexpected model call fails the test."""
    cloud = FakeBackend("claude-fake", drafts=())
    app.dependency_overrides[get_backends] = lambda: backends(cloud=cloud)
    return cloud.drafts


def send(message, conversation_id=None, page_language="en", status=200):
    body = {"message": message, "page_language": page_language}
    if conversation_id:
        body["conversation_id"] = conversation_id
    response = client.post("/chat", json=body)
    assert response.status_code == status, response.text
    return response.json()


def rows(pool, sql, *params):
    with pool.connection() as conn:
        return conn.execute(sql, params).fetchall()


def test_a_grounded_answer_is_shown_and_stored_redacted_without_a_ticket(pool, drafts):
    drafts.append(ANSWER)
    reply = send("Hi, I'm Rasa (rasa.test@example.lt). How does a project start?")

    assert (reply["kind"], reply["reply"], reply["ask_email"]) == ("answer", ANSWER, False)
    assert reply["booking_url"] == BOOKING_URL
    [(question, outcome, ticket)] = rows(
        pool, "SELECT question_redacted, outcome, c.ticket_id FROM chat_turns t JOIN chats c ON c.id = t.chat_id"
    )
    assert "[EMAIL]" in question and "rasa.test@example.lt" not in question
    assert (outcome, ticket) == ("answer", None)
    assert rows(pool, "SELECT count(*) FROM tickets") == [(0,)]


def test_an_escalation_shows_the_holding_text_and_makes_one_ticket_per_conversation(pool, drafts):
    drafts.extend([ANSWER, "ESCALATE: asks for a price", "ESCALATE: complaint"])
    first = send("How does a project start?", page_language="lt")
    conversation = first["conversation_id"]
    second = send("Kiek kainuotų automatizavimas mažai įmonei?", conversation, page_language="lt")
    third = send("Esu nepatenkintas jūsų darbu, noriu grąžinti pinigus.", conversation, page_language="lt")

    assert second["kind"] == third["kind"] == "escalated"
    assert second["reply"] == fixed_text(HOLDING, "lt") and "per 1 darbo dieną" in second["reply"]
    assert second["ask_email"] and third["ask_email"]
    [(ticket_id, channel, status, reason, detail, message, name)] = rows(
        pool, "SELECT id, channel, status, escalation_reason, escalation_detail, message, customer_name FROM tickets"
    )
    assert (channel, status, name) == ("chat", "escalated", None)
    assert (reason, detail) == ("model_escalated", "asks for a price")  # a code and its detail (Part O PR 3)
    assert message.startswith("Kiek kainuotų")  # raw, for the reviewer
    texts = [t for (t,) in rows(pool, "SELECT text FROM messages WHERE ticket_id = %s ORDER BY id", ticket_id)]
    # The turn before the escalation, the escalation, and the turn after it: one review item.
    assert texts[0] == "How does a project start?" and texts[1] == ANSWER
    assert texts[2].startswith("Kiek") and texts[4].startswith("Esu")
    assert len(texts) == 6


def test_the_spanish_holding_text_says_tomas_replies_in_english(pool, drafts):
    drafts.append("ESCALATE: complaint")
    reply = send("Estoy muy descontento: la automatización dejó de funcionar.", page_language="es")
    assert "en inglés" in reply["reply"] and "en 1 día laborable" in reply["reply"]


def test_the_eleventh_message_gets_the_limit_text_and_no_model_call(pool, drafts):
    drafts.extend([ANSWER] * MAX_MESSAGES)
    conversation = send("How does a project start?")["conversation_id"]
    for _ in range(MAX_MESSAGES - 1):
        send("How does a project start?", conversation)
    assert drafts == []

    limiter.clear()  # the 11th message in a minute would also hit the per-IP limit (tested in test_ratelimit.py)
    reply = send("And one more?", conversation)  # FakeBackend would raise if drafted
    assert (reply["kind"], reply["ask_email"]) == ("limit", False)
    assert rows(pool, "SELECT count(*) FROM chat_turns") == [(MAX_MESSAGES,)]


def test_an_unknown_conversation_is_404(pool, drafts):
    send("Hello?", "00000000-0000-4000-8000-000000000009", status=404)


@pytest.mark.parametrize("message", ["", "   ", "x" * 1001])
def test_empty_blank_or_long_messages_are_refused(pool, drafts, message):
    send(message, status=422)


def test_the_email_is_attached_to_the_conversations_ticket(pool, drafts, app_settings):
    app_settings["formspree_form"] = "off"
    drafts.append("ESCALATE: asks for a price")
    conversation = send("How much would it cost?")["conversation_id"]

    response = client.post("/chat/email", json={"conversation_id": conversation, "email": "visitor@example.com"})
    assert response.status_code == 200
    [(ticket_id, email)] = rows(pool, "SELECT id, customer_email FROM tickets")
    assert email == "visitor@example.com"
    # FORMSPREE_FORM=off: the api sends nothing and gives the widget what its notice may say.
    assert response.json() == {"ticket": str(ticket_id), "language": "en",
                               "reason": "model_escalated", "notified": False}


def test_an_email_for_a_conversation_without_a_ticket_changes_nothing(pool, drafts):
    drafts.append(ANSWER)
    conversation = send("How does a project start?")["conversation_id"]
    response = client.post("/chat/email", json={"conversation_id": conversation, "email": "visitor@example.com"})
    assert (response.status_code, response.json()["ticket"]) == (200, None)
    assert rows(pool, "SELECT count(*) FROM tickets") == [(0,)]


@pytest.mark.parametrize("email", ["not-an-email", "a@b", "two words@example.com"])
def test_a_malformed_email_is_refused(pool, drafts, email):
    response = client.post("/chat/email", json={"conversation_id": "00000000-0000-4000-8000-000000000009",
                                                "email": email})
    assert response.status_code == 422


def test_the_review_page_shows_a_chat_ticket_with_its_conversation(pool, drafts):
    drafts.extend([ANSWER, "ESCALATE: complaint"])
    conversation = send("How does a project start?")["conversation_id"]
    send("I am unhappy and want a refund.", conversation)

    page = client.get("/review", auth=REVIEWER).text
    assert "chat · escalated" in page and "anonymous" in page and "no email left" in page
    assert "Visitor" in page and "I am unhappy and want a refund." in page


def test_chat_logs_carry_ids_and_outcomes_but_no_text(pool, drafts, caplog):
    drafts.append("ESCALATE: complaint")
    with caplog.at_level(logging.INFO):
        send("My name is Rasa Testaitė and I want a refund.")
    logged = " ".join(r.getMessage() for r in caplog.records)
    assert "outcome=escalate" in logged
    assert "Rasa" not in logged and "refund" not in logged


# -- POST /chat/warm (item 3) ----------------------------------------------------------------------------


def test_warm_embeds_one_word_and_reports_ready(pool):
    embedder = FakeEmbedder()
    app.dependency_overrides[get_backends] = lambda: backends(embedder=embedder)
    response = client.post("/chat/warm")
    assert (response.status_code, response.json()) == (200, {"ready": True})
    assert embedder.texts == [["warm"]]  # loads bge-m3, not just a ping


def test_warm_reports_not_ready_when_the_embed_app_fails(pool, caplog):
    app.dependency_overrides[get_backends] = lambda: backends(embedder=FakeEmbedder(TimeoutError("embed.internal")))
    response = client.post("/chat/warm")
    assert (response.status_code, response.json()) == (503, {"ready": False})
    assert "embed.internal" not in caplog.text  # the error's type only


# -- the daily cost cap (item 4) ------------------------------------------------------------------------


def spend(pool, output_tokens, model="claude-haiku-5-5", when="now()"):
    """Stores a past turn with this many output tokens (Haiku: 4M output tokens = $2)."""
    with pool.connection() as conn:
        (chat_id,) = conn.execute("INSERT INTO chats (language) VALUES ('en') RETURNING id").fetchone()
        conn.execute(
            f"""INSERT INTO chat_turns (chat_id, created_at, outcome, question_redacted, reply, model,
                                        input_tokens, output_tokens)
                VALUES (%s, {when}, 'answer', 'q', 'a', %s, 0, %s)""",
            (chat_id, model, output_tokens),
        )


def test_a_place_name_does_not_switch_the_reply_language(pool, drafts):
    # Preview, 17 Dec 2026: on the English page this got the Lithuanian holding text (lingua: "vilnius"
    # tips the whole question to Lithuanian), then the widget's English follow-up.
    drafts.append("ESCALATE: asks about an office")
    reply = send("do you operate in vilnius", page_language="en")

    assert reply["kind"] == "escalated" and reply["reply"] == fixed_text(HOLDING, "en")
    assert rows(pool, "SELECT language FROM chat_turns") == [("en",)]


def test_a_lithuanian_question_on_the_english_page_is_answered_in_lithuanian(pool, drafts):
    drafts.append("ESCALATE: asks for a price")
    reply = send("Kiek kainuotų automatizavimas mažai įmonei?", page_language="en")

    assert reply["reply"] == fixed_text(HOLDING, "lt")


def test_past_the_cap_the_chat_asks_for_an_email_and_calls_no_model(pool, drafts, sent_alerts):
    spend(pool, 4_000_001)  # just over $2 = €2 (a dollar counted as a euro)
    reply = send("Kiek kainuotų automatizavimas?", page_language="en")  # drafts is empty: a call would fail
    # Part O PR 3: an alert, throttled to one per UTC day, with nothing of the visitor's
    assert sent_alerts == [("chat_daily_cap", {"cap_eur": 2.0}, "utc_day")]

    assert (reply["kind"], reply["ask_email"]) == ("capped", True)
    assert "Pokalbis šiandien ilsisi" in reply["reply"]  # the message's language, as for a holding text
    assert rows(pool, "SELECT escalation_reason, draft, channel FROM tickets") == [("daily_cap", None, "chat")]
    assert rows(pool, "SELECT outcome, reason, model FROM chat_turns WHERE question_redacted <> 'q'") == [
        ("capped", "daily_cap", None)
    ]


def test_under_the_cap_the_chat_answers(pool, drafts):
    spend(pool, 3_900_000)
    drafts.append(ANSWER)
    assert send("How does a project start?")["kind"] == "answer"


def test_yesterdays_spend_does_not_count(pool, drafts):
    spend(pool, 10_000_000, when="now() - interval '1 day'")
    drafts.append(ANSWER)
    assert send("How does a project start?")["kind"] == "answer"


def test_the_cap_is_a_setting(pool, drafts, app_settings):
    app_settings["chat_daily_cap_eur"] = 0  # how the live check proves the capped path without spending €2
    assert send("How does a project start?")["kind"] == "capped"


def test_an_unknown_model_is_priced_at_the_highest_rate(pool, drafts):
    spend(pool, 60_000, model="claude-future-9")  # $2.40 at the highest output price, $0.03 at Haiku's
    assert send("How does a project start?")["kind"] == "capped"


# -- the notice to Tomas (item 5) ---------------------------------------------------------------------------


def test_leaving_an_email_sends_one_notice_with_no_visitor_data(pool, drafts, app_settings, monkeypatch):
    sent = []
    monkeypatch.setattr("app.main.notify.send_notice", lambda form, fields: sent.append((form, fields)))
    app_settings["formspree_form"] = "xtestform"
    drafts.append("ESCALATE: asks for a price")
    conversation = send("I'm Rasa Testaitė. How much would it cost for my shop?")["conversation_id"]

    response = client.post("/chat/email", json={"conversation_id": conversation, "email": "rasa@example.lt"})
    assert response.json()["notified"] is True
    [(form, fields)] = sent
    [(ticket_id,)] = rows(pool, "SELECT id FROM tickets")
    assert form == "xtestform"
    assert fields == {"_subject": "Taskwire chat: follow-up needed", "ticket": str(ticket_id), "language": "en",
                      "reason": "model_escalated",
                      "review": f"https://testserver/review#t-{ticket_id}"}
    assert "Rasa" not in str(fields) and "rasa@example.lt" not in str(fields) and "cost" not in str(fields)


def test_no_notice_when_there_is_nothing_to_follow_up(pool, drafts, app_settings, monkeypatch):
    sent = []
    monkeypatch.setattr("app.main.notify.send_notice", lambda form, fields: sent.append(fields))
    app_settings["formspree_form"] = "xtestform"
    drafts.append(ANSWER)
    conversation = send("How does a project start?")["conversation_id"]
    client.post("/chat/email", json={"conversation_id": conversation, "email": "visitor@example.com"})
    assert sent == []


# -- the claim check's chat mode (Part O) ---------------------------------------------------------------

UNSUPPORTED = (
    '{"items": [{"span": "It starts with a free 15-minute call.", "kind": "claim", "exempt_kind": "none", '
    '"claim": "It starts with a free 15-minute call.", "quote_subject": "", "verdict": "unsupported", '
    '"article_id": "", "quote": ""}]}'
)


def flagging(pool):
    cloud = FakeBackend("claude-fake", drafts=(ANSWER,))
    app.dependency_overrides[get_backends] = lambda: backends(cloud=cloud, checker=FakeChecker([UNSUPPORTED]))


def test_by_default_the_chat_shows_a_flagged_answer_and_stores_the_verdict(pool, caplog):
    flagging(pool)
    with caplog.at_level(logging.INFO, logger="app.channels.chat"):
        reply = send("How does a project start?")

    assert (reply["kind"], reply["reply"], reply["ask_email"]) == ("answer", ANSWER, False)
    assert rows(pool, "SELECT count(*) FROM tickets") == [(0,)]
    [(calls,)] = rows(pool, "SELECT calls FROM chat_turns")
    assert [(c["step"], c["verdict"]) for c in calls][-1] == ("claim_check", "unsupported_claim")
    log = "\n".join(r.getMessage() for r in caplog.records)
    assert "claims=1 unsupported=1 reason=unsupported_claim mode=shadow" in log
    assert "15-minute" not in log  # counts only, never the claim


def test_with_enforce_a_flagged_chat_answer_gets_the_holding_text_and_a_ticket(pool, app_settings):
    app_settings["claim_check_chat_mode"] = "enforce"
    flagging(pool)
    reply = send("How does a project start?")

    assert (reply["kind"], reply["reply"]) == ("escalated", fixed_text(HOLDING, "en"))
    [(reason, claim_check)] = rows(pool, "SELECT escalation_reason, claim_check FROM tickets")
    assert reason == "unsupported_claim" and claim_check["claims"][0]["supported"] is False


class Collected:
    """Stands in for FastAPI's BackgroundTasks: keeps the tasks, so a test can look before they run."""

    def __init__(self):
        self.tasks = []

    def add_task(self, func, *args):
        self.tasks.append((func, args))

    def run(self):
        for func, args in self.tasks:
            func(*args)


def test_a_shadow_mode_check_runs_after_the_reply_and_still_records_its_verdict(pool, caplog):
    checker = FakeChecker([UNSUPPORTED])
    b = backends(cloud=FakeBackend("claude-fake", drafts=(ANSWER,)), checker=checker)
    later = Collected()

    reply = respond(pool, b, "How does a project start?", "en", None, 2.0, "shadow", later)

    # The reply is complete and stored before the check has been called at all: it adds no latency.
    assert (reply.kind, reply.reply) == ("answer", ANSWER)
    assert checker.calls == [] and len(later.tasks) == 1
    [(calls, tokens_in, tokens_out)] = rows(pool, "SELECT calls, input_tokens, output_tokens FROM chat_turns")
    assert [c["step"] for c in calls] == ["embed", "draft"]

    with caplog.at_level(logging.INFO, logger="app.channels.chat"):
        later.run()

    assert len(checker.calls) == 1
    [(calls, after_in, after_out)] = rows(pool, "SELECT calls, input_tokens, output_tokens FROM chat_turns")
    check = calls[-1]
    assert (check["step"], check["verdict"]) == ("claim_check", "unsupported_claim")
    # Its tokens are added to the turn, so the daily cap counts them.
    assert after_in == (tokens_in or 0) + check["input_tokens"] and after_out == (tokens_out or 0) + check["output_tokens"]
    assert check["input_tokens"] > 0
    assert rows(pool, "SELECT count(*) FROM tickets") == [(0,)]
    log = "\n".join(r.getMessage() for r in caplog.records)
    assert f"claim check chat {reply.conversation_id}: claims=1 unsupported=1 reason=unsupported_claim mode=shadow" in log
    # Part O PR 2: the items are on the turn, so the flag can be traced to its claim; the log stays counts only.
    [(stored,)] = rows(pool, "SELECT claim_check FROM chat_turns")
    [claim] = stored["claims"]
    assert claim["supported"] is False and claim["span"] and stored["prompt_id"]
    assert claim["span"] not in log and claim["claim"] not in log


def test_a_shadow_check_that_made_no_call_still_stores_why(pool):
    """No checker (local mode without a key): no call to add, but the turn records check_unavailable."""
    b = backends(cloud=FakeBackend("claude-fake", drafts=(ANSWER,)), checker=None)
    later = Collected()
    respond(pool, b, "How does a project start?", "en", None, 2.0, "shadow", later)
    later.run()
    [(stored, calls)] = rows(pool, "SELECT claim_check, calls FROM chat_turns")
    assert stored["failure"] == "check_unavailable" and [c["step"] for c in calls] == ["embed", "draft"]


def test_enforce_mode_checks_before_replying(pool):
    checker = FakeChecker([UNSUPPORTED])
    b = backends(cloud=FakeBackend("claude-fake", drafts=(ANSWER,)), checker=checker)
    later = Collected()

    reply = respond(pool, b, "How does a project start?", "en", None, 2.0, "enforce", later)

    assert reply.kind == "escalated" and len(checker.calls) == 1 and later.tasks == []
