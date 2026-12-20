"""Part O PR 3: alerts (app/alerts.py). Resend first, Formspree when Resend fails, one per kind per window,
and never a customer's text."""

import asyncio
import contextlib
import json

import httpx
import pytest
from starlette.requests import Request

from app import alerts, db
from app.main import unhandled_error

CANARY = "Canary Testaitė canary.test@example.lt NL-99999"  # fictional customer text that must never appear


class Now:
    """Runs submitted work at once, so a test sees the email without waiting for the alerts thread."""

    def submit(self, fn, *args):
        fn(*args)


class Mail:
    """Answers Resend and Formspree with the queued responses (default 200) and records each request."""

    def __init__(self, resend=None, formspree=None):
        self.resend, self.formspree = resend or [], formspree or []
        self.requests: list[httpx.Request] = []

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        queue = self.resend if request.url.host == "api.resend.com" else self.formspree
        answer = queue.pop(0) if queue else httpx.Response(200, json={"id": "fake-id", "ok": True})
        if isinstance(answer, Exception):
            raise answer
        return answer

    def hosts(self) -> list[str]:
        return [r.url.host for r in self.requests]

    def text(self) -> str:
        return " ".join(r.content.decode() for r in self.requests)


class OneConnection:
    """A pool of the test's one autocommit connection: enough for alerts, and no pool to open."""

    def __init__(self, conn):
        self.conn = conn

    def connection(self):
        return contextlib.nullcontext(self.conn)


class AlwaysDue:
    """For tests without a database: every kind is due, none held back."""

    def connection(self):
        return contextlib.nullcontext(None)


def config(pool, mail, *, alert_to="ops@example.test", resend_key="re_fake", form="fakeform", limit=10.0):
    alerts.configure(pool, alert_to, resend_key, form, limit, executor=Now(), transport=httpx.MockTransport(mail))
    return alerts._config


@pytest.fixture
def always_due(monkeypatch):
    monkeypatch.setattr(alerts, "_claim", lambda conn, kind, window: 0)
    return AlwaysDue()


@pytest.fixture
def conn(migrated_url):
    with db.connect(migrated_url, vector=False, autocommit=True) as conn:
        yield conn


# -- sending ------------------------------------------------------------------------------------------------


def test_an_alert_goes_through_resend_with_no_customer_text(always_due):
    mail = Mail()
    config(always_due, mail)
    alerts.alert("anthropic_error", {"status": 400, "model": "claude-haiku-5-5", "error": "invalid_request_error"})

    (request,) = mail.requests
    body = json.loads(request.content)
    assert (request.url.host, body["from"], body["to"]) == (
        "api.resend.com", "Taskwire alerts <alerts@taskwirehq.com>", ["ops@example.test"])
    assert body["subject"] == "[Taskwire support api] alert: anthropic_error"
    assert body["text"] == "status: 400\nmodel: claude-haiku-5-5\nerror: invalid_request_error"
    assert request.headers["User-Agent"] == "support-service/1.0"  # Resend refuses requests without one


@pytest.mark.parametrize("answer", [httpx.Response(403, json={"message": "API key is invalid"}),
                                    httpx.ConnectError("down")])
def test_when_resend_fails_the_alert_goes_through_formspree_with_why(always_due, answer):
    mail = Mail(resend=[answer])
    config(always_due, mail)
    assert alerts.send_now(alerts._config, "anthropic_error", {"status": 400})

    assert mail.hosts() == ["api.resend.com", "formspree.io"]
    sent = json.loads(mail.requests[1].content)
    assert sent["_subject"] == "[Taskwire support api] alert: anthropic_error"
    assert sent["status"] == "400" and sent["resend"] in ("HTTP 403", "ConnectError")


def test_a_failed_customer_email_alerts_through_formspree_only(always_due):
    mail = Mail()
    config(always_due, mail)
    alerts.alert("email_send_failed", {"ticket": "t-1", "status": "failed", "error": "HTTP 422"})
    assert mail.hosts() == ["formspree.io"]
    assert json.loads(mail.requests[0].content)["error"] == "HTTP 422"


def test_without_alert_to_only_formspree_is_used(always_due):
    mail = Mail()
    config(always_due, mail, alert_to=None)
    alerts.alert("app_error", {"error": "KeyError"})
    assert mail.hosts() == ["formspree.io"]


@pytest.mark.parametrize("alert_to", ["mailto:ops@example.test", "Ops <ops@example.test>", "ops@example.test\r",
                                      "ops@example", "a@example.test, b@example.test"])
def test_an_alert_to_that_is_not_a_plain_address_means_formspree_only(always_due, caplog, alert_to):
    """20 Dec 2026: ALERT_TO went live as "mailto:<address>". The api keeps running; alerts go to Formspree."""
    mail = Mail()
    config(always_due, mail, alert_to=alert_to)
    alerts.alert("app_error", {"error": "KeyError"})
    assert mail.hosts() == ["formspree.io"]
    assert "not a plain address" in caplog.text and "ops@" not in caplog.text


@pytest.mark.parametrize("alert_to", ["mailto:ops@example.test", "Ops <ops@example.test>", "ops@example.test\r",
                                      "a@example.test, b@example.test"])
def test_settings_accept_any_alert_to_so_a_bad_one_never_stops_the_api(alert_to):
    from app.config import Settings

    assert Settings(_env_file=None, alert_to=alert_to).alert_to == alert_to


def test_with_nowhere_to_send_alerts_are_off():
    assert config(AlwaysDue(), Mail(), alert_to=None, form="off") is None
    assert config(None, Mail()) is None  # no database: no throttle, so no alerts
    alerts.alert("app_error", {"error": "KeyError"})  # a no-op, and never raises


def test_a_long_or_multi_line_value_is_cut_and_kept_on_one_line(always_due):
    mail = Mail()
    config(always_due, mail)
    alerts.alert("anthropic_error", {"error": "first line\n" + "x" * 1000})
    text = json.loads(mail.requests[0].content)["text"]
    assert "\n" not in text and text.startswith("error: first line xxx") and len(text) < 320


def test_an_app_error_alerts_with_its_type_and_route_but_not_the_request(always_due):
    mail = Mail()
    config(always_due, mail)
    route = type("Route", (), {"path": "/tickets/{ticket_id}"})()
    request = Request({"type": "http", "method": "POST", "path": "/tickets/1", "headers": [], "route": route,
                       "query_string": CANARY.encode()})
    response = asyncio.run(unhandled_error(request, KeyError(CANARY)))

    assert response.status_code == 500 and CANARY.encode() not in response.body
    assert json.loads(mail.requests[0].content)["text"] == "error: KeyError\nmethod: POST\nroute: /tickets/{ticket_id}"
    assert "Canary" not in mail.text()


# -- the throttle, on Postgres --------------------------------------------------------------------------------


@pytest.mark.db
def test_one_alert_per_kind_per_window_then_the_count_held_back(conn):
    mail = Mail()
    cfg = config(OneConnection(conn), mail)
    sent = [alerts.send_now(cfg, "app_error", {"error": "KeyError"}) for _ in range(3)]
    assert sent == [True, False, False] and len(mail.requests) == 1
    assert alerts.send_now(cfg, "anthropic_error", {"status": 500})  # another kind has its own window

    conn.execute("UPDATE alerts_sent SET last_sent = now() - interval '61 minutes' WHERE kind = 'app_error'")
    assert alerts.send_now(cfg, "app_error", {"error": "KeyError"})
    assert json.loads(mail.requests[-1].content)["text"] == "error: KeyError\nheld_back_since_last: 2"
    assert conn.execute("SELECT suppressed FROM alerts_sent WHERE kind = 'app_error'").fetchone() == (0,)

    # The UTC-day window: an alert sent 2 hours ago still holds the next one if it was today.
    conn.execute("INSERT INTO alerts_sent (kind, last_sent) VALUES ('chat_daily_cap', now() - interval '2 hours')")
    today = conn.execute("SELECT (now() - interval '2 hours') AT TIME ZONE 'UTC' >= date_trunc('day', now() "
                         "AT TIME ZONE 'UTC')").fetchone()[0]
    assert alerts.send_now(cfg, "chat_daily_cap", {"cap_eur": 2.0}, "utc_day") is not today


# -- the daily checks ---------------------------------------------------------------------------------------


def turn_calls(conn, calls, table="chat_turns", age="1 second"):  # this month, bar the first second of one
    if table == "tickets":
        conn.execute(f"INSERT INTO tickets (channel, message, status, calls, created_at) VALUES "
                     f"('email', %s, 'escalated', %s, now() - interval '{age}')", (CANARY, json.dumps(calls)))
        return
    (chat_id,) = conn.execute("INSERT INTO chats (language) VALUES ('en') RETURNING id").fetchone()
    conn.execute(f"INSERT INTO chat_turns (chat_id, outcome, question_redacted, reply, calls, created_at) VALUES "
                 f"(%s, 'answer', %s, 'a', %s, now() - interval '{age}')", (chat_id, CANARY, json.dumps(calls)))


def call(step="draft", model="claude-haiku-5-5", tokens_in=0, tokens_out=0, verdict=None):
    return {"step": step, "model": model, "latency_s": 1.0, "input_tokens": tokens_in, "output_tokens": tokens_out,
            "attempts": 1, "verdict": verdict}


@pytest.mark.db
def test_the_daily_checks_count_failsafes_and_alert_past_70_percent_of_the_limit(conn):
    timeout = call("claim_check", verdict="unsupported_claim: check_timeout")
    turn_calls(conn, [call(), timeout])
    turn_calls(conn, [timeout, call("claim_check", verdict="unsupported_claim: check_unparsable")], "tickets")
    turn_calls(conn, [call("claim_check", verdict="unsupported_claim")])  # a real flag, not a fail-safe
    turn_calls(conn, [call("claim_check", verdict="pass")])
    turn_calls(conn, [timeout], age="25 hours")  # outside the 24 hours
    assert alerts.failsafe_counts(conn) == {"check_timeout": 2, "check_unparsable": 1}

    # Haiku 5.5 at $0.10 in / $0.50 out per million (app/cost.py): $6.90 is under 70% of $10, $7.10 over.
    turn_calls(conn, [call(tokens_in=49_000_000, tokens_out=4_000_000)])
    turn_calls(conn, [call(model="qwen3.5:4b", tokens_in=10**9)])  # a local model: free, not counted
    turn_calls(conn, [call(tokens_in=10**9)], age="40 days")  # last month (a ticket that old is kept)
    assert alerts.spend_this_month_usd(conn) == pytest.approx(6.9)

    mail = Mail()
    cfg = config(OneConnection(conn), mail)
    assert alerts.daily_checks(cfg) == ["claim_check_failsafe"]
    turn_calls(conn, [call(tokens_in=2_000_000)], "tickets")
    assert alerts.daily_checks(cfg) == ["claim_check_failsafe", "spend_over_70_percent"]

    texts = [json.loads(r.content)["text"] for r in mail.requests]
    assert len(texts) == 2  # the second fail-safe alert is held back for the UTC day
    assert texts[0] == "last_24_hours: check_timeout: 2, check_unparsable: 1"
    assert texts[1].startswith("estimate_usd: 7.10\nmonthly_limit_usd: 10.00\nscope: production tickets")
    assert "Canary" not in mail.text()


def test_the_daily_checks_run_at_most_hourly(monkeypatch, always_due):
    ran = []
    config(always_due, Mail())
    monkeypatch.setattr(alerts, "daily_checks", lambda cfg: ran.append(1) or [])
    clock = iter([0.0, 10.0, 3700.0]).__next__
    for _ in range(3):
        alerts.daily_checks_if_due(clock)
    assert len(ran) == 2
