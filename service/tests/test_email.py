"""The email channel (Part N): POST /inbound/email and sending an approved reply, on a real Postgres with
fake models and a fake Resend. People, addresses and emails are fictional."""

import json
import logging
import re
import time
from pathlib import Path

import httpx
import pytest
from fastapi.testclient import TestClient

from app.channels import email as channel
from app.channels.email import Envelope, parse, signature
from app.llm.base import ModelCallFailed, Usage
from app.main import app, get_backends, get_mail_transport, get_pool
from app.outbound import PLACEHOLDER, reply_subject, send_problems
from app.pipeline.redact import PATTERNS
from tests.conftest import REVIEWER
from tests.fakes import FakeBackend, FakeChecker, FakeEmbedder, backends, labels_json
from tests.test_anthropic_backend import FakeApi, message

client = TestClient(app)
VECTOR = Path(__file__).resolve().parents[2] / "infra" / "email-worker" / "vector.json"
SECRET = "fictional-shared-secret-of-enough-length"
RASA = "rasa.test@example.lt"
DRAFT = "Yes, client onboarding can be automated.\n\nTaskwire"
PASS = "mx.cloudflare.net; spf=pass smtp.mailfrom=example.lt; dkim=pass header.d=example.lt; dmarc=pass"


def mime(body="Can you automate our onboarding?", *, sender=f"Rasa Testaitė <{RASA}>", message_id="<m1@example.lt>",
         subject="Onboarding question", auth=PASS, **headers) -> bytes:
    lines = {"Authentication-Results": auth, "From": sender, "To": "support@taskwirehq.com", "Subject": subject,
             "Message-ID": message_id, "Content-Type": "text/plain; charset=utf-8",
             **{k.replace("_", "-"): v for k, v in headers.items()}}
    return ("".join(f"{k}: {v}\r\n" for k, v in lines.items() if v is not None) + "\r\n" + body).encode()


ENVELOPE = Envelope(RASA, "support@taskwirehq.com", False)


# -- the signature (no database) ------------------------------------------------------------------------


def signed(raw: bytes, *, secret=SECRET, at=None, mail_from="rasa.test%40example.lt", truncated="0") -> dict:
    timestamp = str(int(time.time() if at is None else at))
    to = "support%40taskwirehq.com"
    return {"X-Inbound-Timestamp": timestamp, "X-Inbound-From": mail_from, "X-Inbound-To": to,
            "X-Inbound-Truncated": truncated,
            "X-Inbound-Signature": signature(secret, timestamp, mail_from, to, truncated, raw)}


def test_the_signature_matches_the_workers():
    v = json.loads(VECTOR.read_text(encoding="utf-8"))
    assert signature(v["secret"], v["timestamp"], v["from"], v["to"], v["truncated"], v["raw"].encode()) == v["signature"]


@pytest.fixture
def configured(app_settings):
    """Pool and models that fail the test if a refused request gets as far as using them."""
    app_settings["inbound_hmac_secret"] = SECRET
    app.dependency_overrides[get_pool] = lambda: object()
    app.dependency_overrides[get_backends] = lambda: object()
    return app_settings


@pytest.mark.parametrize("headers", [
    {},
    {"X-Inbound-Signature": "0" * 64},
    signed(mime(), secret="another-secret-another-secret-another"),
    signed(mime(), at=time.time() - 3600),
    signed(mime(), at=time.time() + 3600),
    signed(mime("a different email")),
    {**signed(mime()), "X-Inbound-From": "someone.else%40example.com"},
    {**signed(mime()), "X-Inbound-Truncated": "1"},
    {**signed(mime()), "X-Inbound-Timestamp": "٣"},
], ids=["unsigned", "no-timestamp", "wrong-secret", "stale", "future", "altered-body", "altered-sender",
        "altered-flag", "odd-timestamp"])
def test_an_unsigned_altered_or_stale_request_is_401(configured, headers):
    headers = {k: v.encode() for k, v in headers.items()}
    assert client.post("/inbound/email", content=mime(), headers=headers).status_code == 401


def test_without_a_secret_the_route_is_closed_not_open(app_settings):
    assert client.post("/inbound/email", content=mime(), headers=signed(mime())).status_code == 503


def test_an_email_over_the_cap_is_413(configured):
    raw = b"x" * (channel.MAX_BYTES + 1)
    assert client.post("/inbound/email", content=raw, headers=signed(raw)).status_code == 413


# -- parsing (no database) --------------------------------------------------------------------------------


def test_a_plain_email():
    got = parse(mime(References="<a@x.lt> <b@x.lt>", In_Reply_To="<b@x.lt>"), ENVELOPE)
    assert (got.from_email, got.from_name, got.subject) == (RASA, "Rasa Testaitė", "Onboarding question")
    assert (got.text, got.message_id, got.refs) == ("Can you automate our onboarding?", "<m1@example.lt>",
                                                    ["<a@x.lt>", "<b@x.lt>"])
    assert (got.ignore, got.dmarc) == (None, "pass")
    assert got.note == "Sender check: SPF pass, DKIM pass, DMARC pass"


def multipart(*parts: tuple[str, str]) -> bytes:
    inner = "".join(f"--b1\r\n{headers}\r\n\r\n{body}\r\n" for headers, body in parts)
    return mime(inner + "--b1--\r\n", Content_Type='multipart/mixed; boundary="b1"')


def test_an_encoded_sender_and_subject_are_decoded():
    got = parse(mime(sender=f"=?utf-8?q?R=C5=ABta?= <{RASA}>", subject="=?utf-8?b?UGFnYWxiYSDEjWlh?="), ENVELOPE)
    assert (got.from_name, got.subject) == ("Rūta", "Pagalba čia")


def test_an_html_only_email_becomes_text_without_scripts_or_styles():
    html = "<html><head><style>p{}</style></head><body><p>Sveiki,</p><p>ar galite&nbsp;pad&#279;ti?</p><script>x()</script></body></html>"
    assert parse(mime(html, Content_Type="text/html; charset=utf-8"), ENVELOPE).text == "Sveiki,\nar galite padėti?"


def test_attachments_are_named_for_the_reviewer_and_not_kept():
    got = parse(multipart(
        ("Content-Type: text/plain; charset=utf-8", "See the file."),
        ("Content-Type: application/pdf\r\nContent-Disposition: attachment; filename=scan.pdf", "SGVsbG8="),
    ), ENVELOPE)
    assert got.text == "See the file."
    assert "Attachments not kept (see the copy in Gmail): scan.pdf" in got.note


def test_an_email_cut_inside_an_attachment_still_parses():
    raw = multipart(("Content-Type: text/plain", "See the photo."),
                    ("Content-Disposition: attachment; filename=big.jpg\r\nContent-Transfer-Encoding: base64", "A" * 5000))
    got = parse(raw[:-3000], Envelope(RASA, "support@taskwirehq.com", True))
    assert got.text == "See the photo."
    assert "big.jpg" in got.note and "only the first 1 MB was read" in got.note


def test_text_is_capped_and_made_storable():
    got = parse(mime("a\x00b" + "c" * 20_000), ENVELOPE)
    assert got.text.startswith("abc") and len(got.text) == channel.MAX_CHARS and "cut at" in got.note
    assert parse(mime("Hi", Content_Type="text/plain; charset=no-such-charset"), ENVELOPE).text == "Hi"


@pytest.mark.parametrize(("raw", "envelope", "reason"), [
    (mime(Auto_Submitted="auto-replied"), ENVELOPE, "auto_submitted"),
    (mime(Auto_Submitted="auto-generated; type=x"), ENVELOPE, "auto_submitted"),
    (mime(X_Autoreply="yes"), ENVELOPE, "auto_submitted"),
    (mime(Precedence="bulk"), ENVELOPE, "bulk"),
    (mime(List_Id="<news.example.com>"), ENVELOPE, "list"),
    (mime(), Envelope("", "support@taskwirehq.com", False), "bounce"),
    (mime(sender="MAILER-DAEMON@mail.example.com"), ENVELOPE, "bounce"),
    (mime(Content_Type='multipart/report; boundary="b1"'), ENVELOPE, "report"),
    (mime(sender="support@taskwirehq.com"), ENVELOPE, "own_domain"),
    (mime(sender="x@send.taskwirehq.com"), ENVELOPE, "own_domain"),
    (mime(sender="not an address"), ENVELOPE, "no_sender"),
    (mime(Auto_Submitted="no"), ENVELOPE, None),
    (mime(sender="a@nottaskwirehq.com"), ENVELOPE, None),
])
def test_automatic_mail_and_our_own_are_ignored(raw, envelope, reason):
    assert parse(raw, envelope).ignore == reason


@pytest.mark.parametrize("auth", [
    None,
    "mx.cloudflare.net; spf=pass; dkim=none; dmarc=fail",
    "evil.example; spf=pass; dkim=pass; dmarc=pass",  # not Cloudflare's verdict
])
def test_an_unverified_sender_is_marked(auth):
    assert "SENDER NOT VERIFIED" in parse(mime(auth=auth), ENVELOPE).note


def test_only_the_top_authentication_result_counts():
    raw = mime(auth="mx.cloudflare.net; dmarc=fail").replace(b"From:", f"Authentication-Results: {PASS}\r\nFrom:".encode(), 1)
    assert parse(raw, ENVELOPE).dmarc == "fail"


def test_an_email_without_a_message_id_gets_a_stable_one():
    first, second = (parse(mime(message_id=None), ENVELOPE).message_id for _ in range(2))
    assert first == second and first.endswith(f"@{channel.NO_ID_DOMAIN}>")


# -- what may be sent (no database) -----------------------------------------------------------------------


@pytest.mark.parametrize(("subject", "expected"), [
    ("Onboarding question", "Re: Onboarding question"),
    ("RE: Re: Onboarding", "Re: Onboarding"),
    ("Rewriting our FAQ", "Re: Rewriting our FAQ"),
    (None, "Re: your message to Taskwire"),
])
def test_the_reply_subject(subject, expected):
    assert reply_subject(subject) == expected


def test_placeholders_and_meta_talk_are_problems():
    assert send_problems("Hi [NAME], write to [EMAIL] or [EMAIL].") == ["[NAME]", "[EMAIL]"]
    assert send_problems("The help articles provided to me are empty.") == ["help articles provided to me"]
    assert send_problems(DRAFT) == [] and send_problems(None) == []


def test_every_placeholder_redaction_can_leave_is_known():
    assert all(PLACEHOLDER.fullmatch(f"[{kind.upper()}]") for kind in [*(k for k, _ in PATTERNS), "name"])


# -- the privacy guard, with the real Anthropic backend on a fake API --------------------------------------


# What the claim check answers on the fake API (Part O). It calls the draft unsupported: the two test articles
# load in an order these tests don't fix, so no quote could name its article reliably. It still shows the
# check was sent, redacted, through the same guard.
CHECK_UNSUPPORTED = json.dumps({"items": [{
    "span": "Yes, client onboarding can be automated.", "kind": "claim", "exempt_kind": "none",
    "claim": "Taskwire can automate client onboarding.", "quote_subject": "", "verdict": "unsupported", "article_id": "", "quote": "",
}, {"span": "Taskwire", "kind": "exempt", "exempt_kind": "sign_off", "claim": "", "quote_subject": "", "verdict": "supported",
    "article_id": "", "quote": ""}]})


@pytest.fixture
def claude(pool):
    """The fake API answers one classify, one draft and one claim check; a blocked call would leave an answer
    unused."""
    fake = FakeApi(message(labels_json()), message(DRAFT), message(CHECK_UNSUPPORTED))
    backend = fake.backend(FakeEmbedder())
    app.dependency_overrides[get_backends] = lambda: backends(backend, cloud=backend, checker=backend)
    return fake


@pytest.mark.db
@pytest.mark.parametrize(("subject", "body", "topic"), [
    ("Invoice automation", "Hi, do you offer automation for small firms?\n\nTomas Kairys", "automation"),
    ("Sąskaitų automatizavimas", "Sveiki, ar darote automatizavimą mažoms įmonėms?\n\nTomas Kairys", "automatizavimą"),
    ("Automatización de facturas", "Hola, ¿hacéis automatización para empresas pequeñas?\n\nTomas Kairys", "automatización"),
], ids=["en", "lt", "es"])
def test_an_email_about_automation_from_a_tomas_gets_a_draft(claude, subject, body, topic):
    # The first live email (17 Dec 2026): the stem "toma" matched inside "automation" and blocked it.
    got = receive(mime(body, sender=f"Tomas Kairys <{RASA}>", subject=subject))
    stored = ticket(got["ticket"])
    # A draft, and its claim check: the guard blocked neither (the check calls the draft unsupported).
    assert (stored["draft"], stored["escalation_reason"]) == (DRAFT, "unsupported_claim")
    sent = [b["messages"][0]["content"] for b in claude.bodies()]
    # Part O PR 3: "Tomas" is Taskwire's own name (its standing rules: "Tomas reviews each enquiry"), so it is
    # never redacted as the customer's; the customer's surname still is, in every call.
    assert len(sent) == 3 and all(topic in s and "Kairys" not in s and "Tomas [NAME]" in s for s in sent)


@pytest.mark.db
def test_a_quoted_nickname_in_a_gmail_display_name_never_reaches_the_model(claude):
    got = receive(mime("Can you help with onboarding?\n\nThanks, Joniukas (Jonas Kairys)",
                       sender=f'"Jonas \\"Joniukas\\" Kairys" <{RASA}>'))
    stored = ticket(got["ticket"])
    assert (stored["customer_name"], stored["draft"]) == ('Jonas "Joniukas" Kairys', DRAFT)
    sent = [b["messages"][0]["content"] for b in claude.bodies()]
    assert len(sent) == 3 and all("Thanks, [NAME] ([NAME] [NAME])" in s for s in sent)


# -- the whole path, on Postgres --------------------------------------------------------------------------


class FakeResend:
    """Scripted answers: an httpx.Response, or an exception to raise. Remembers every request."""

    def __init__(self):
        self.answers, self.requests = [], []

    def __call__(self, request):
        self.requests.append(request)
        answer = self.answers.pop(0) if self.answers else httpx.Response(200, json={"id": f"re_{len(self.requests)}"})
        if isinstance(answer, Exception):
            raise answer
        return answer

    @property
    def keys(self):
        return [r.headers["idempotency-key"] for r in self.requests]


@pytest.fixture
def pool(taskwire_pool, app_settings):
    app_settings["inbound_hmac_secret"] = SECRET
    app_settings["resend_api_key"] = "re_fictional"
    app.dependency_overrides[get_pool] = lambda: taskwire_pool
    yield taskwire_pool
    with taskwire_pool.connection() as conn:
        conn.execute("TRUNCATE chats, chat_turns, tickets, messages, reviews, email_sends")


@pytest.fixture
def model(pool):
    """One fake model for classify and draft. Drafts run out after three: an unexpected call fails."""
    fake = FakeBackend("claude-fake", drafts=[DRAFT, DRAFT, DRAFT])
    app.dependency_overrides[get_backends] = lambda: backends(fake, cloud=fake)
    return fake


@pytest.fixture
def resend(pool):
    fake = FakeResend()
    app.dependency_overrides[get_mail_transport] = lambda: httpx.MockTransport(fake)
    return fake


def receive(raw=None, status=200, **kwargs) -> dict:
    raw = mime() if raw is None else raw
    response = client.post("/inbound/email", content=raw, headers=signed(raw, **kwargs))
    assert response.status_code == status, response.text
    return response.json()


def ticket(ticket_id) -> dict:
    return client.get(f"/tickets/{ticket_id}", auth=REVIEWER).json()


def review(ticket_id, status=200, **body) -> dict:
    response = client.post(f"/tickets/{ticket_id}/review", json=body, auth=REVIEWER)
    assert response.status_code == status, response.text
    return response.json()


def page() -> str:
    return client.get("/review", auth=REVIEWER).text


def token_for(ticket_id, html) -> str:
    return re.search(rf'action="/review/{ticket_id}[^"]*">\s*<input type="hidden" name="csrf_token" value="(\w+)"', html).group(1)


def execute(pool, sql, *params):
    with pool.connection() as conn:
        cur = conn.execute(sql, params)
        return cur.fetchall() if cur.description else None


@pytest.mark.db
def test_an_email_becomes_a_taskwire_ticket_with_a_draft_and_nothing_is_sent(model, resend, caplog):
    caplog.set_level(logging.DEBUG)
    got = receive()
    stored = ticket(got["ticket"])

    assert got["outcome"] == "created"
    assert (stored["channel"], stored["status"], stored["subject"]) == ("email", "pending_review", "Onboarding question")
    assert (stored["customer_email"], stored["customer_name"]) == (RASA, "Rasa Testaitė")
    assert stored["draft"] == DRAFT
    assert set(stored["retrieved_titles"]) == {"How a project works", "Booking a call"}  # the taskwire collection
    assert "nordlight" not in model.systems[0].lower() and "Taskwire" in model.systems[0]
    assert model.classified[0].message == "Onboarding question\n\nCan you automate our onboarding?"
    assert resend.requests == []  # never sent without a decision
    for secret in (RASA, "Rasa", "Onboarding question", "automate our"):
        assert secret not in caplog.text


@pytest.mark.db
def test_the_same_email_again_is_one_ticket(pool, model):
    first, again = receive(), receive()
    assert (again["outcome"], again["ticket"]) == ("duplicate", first["ticket"])
    assert execute(pool, "SELECT count(*) FROM tickets") == [(1,)]


@pytest.mark.db
def test_two_deliveries_at_once_are_one_ticket(pool, model, monkeypatch):
    # The second delivery gets past the first check before the first one has stored its ticket.
    real, unseen = channel._ticket_with, [None, None]
    monkeypatch.setattr(channel, "_ticket_with", lambda conn, i: unseen.pop() if unseen else real(conn, i))
    first, again = receive(), receive()
    assert (first["outcome"], again["outcome"], again["ticket"]) == ("created", "duplicate", first["ticket"])
    assert execute(pool, "SELECT count(*) FROM tickets") == [(1,)]


@pytest.mark.db
def test_an_ignored_email_leaves_nothing(pool, model):
    assert receive(mime(Auto_Submitted="auto-replied")) == {"outcome": "ignored", "ticket": None, "reason": "auto_submitted"}
    assert receive(mime(), mail_from="")["reason"] == "bounce"
    assert execute(pool, "SELECT count(*) FROM tickets") == [(0,)] and model.classified == []


@pytest.mark.db
def test_a_sender_without_a_name_is_accepted(model):
    assert ticket(receive(mime(sender=RASA))["ticket"])["customer_name"] == ""


@pytest.mark.db
@pytest.mark.parametrize(("limit", "reason"), [("PER_SENDER_HOUR", "sender"), ("PER_SENDER_DAY", "sender"), ("PER_DAY", "total")])
def test_over_a_limit_there_is_no_ticket_and_no_model_call(model, monkeypatch, limit, reason):
    monkeypatch.setattr(channel, limit, 1)
    receive()
    got = receive(mime(message_id="<m2@example.lt>"))
    assert (got["outcome"], got["reason"], len(model.classified)) == ("rate_limited", reason, 1)


@pytest.mark.db
def test_one_senders_limit_is_not_anothers(model, monkeypatch):
    monkeypatch.setattr(channel, "PER_SENDER_HOUR", 1)
    receive()
    assert receive(mime(sender="jonas.test@example.lt", message_id="<j1@example.lt>"))["outcome"] == "created"


# -- sending -----------------------------------------------------------------------------------------------


@pytest.mark.db
def test_approving_sends_the_reply_threaded(model, resend, caplog):
    caplog.set_level(logging.DEBUG)
    ticket_id = receive(mime(References="<earlier@example.lt>"))["ticket"]
    stored = review(ticket_id, decision="approve")

    [request] = resend.requests
    assert str(request.url) == "https://api.resend.com/emails"
    assert request.headers["authorization"] == "Bearer re_fictional" and request.headers["user-agent"]
    assert json.loads(request.content) == {
        "from": "Taskwire <support@taskwirehq.com>", "to": [RASA], "reply_to": "support@taskwirehq.com",
        "subject": "Re: Onboarding question", "text": DRAFT,
        "headers": {"In-Reply-To": "<m1@example.lt>", "References": "<earlier@example.lt> <m1@example.lt>"},
    }
    assert stored["status"] == "approved"
    assert [(s["status"], s["provider_id"], s["error"]) for s in stored["sends"]] == [("sent", "re_1", None)]
    assert [(m["direction"], m["text"]) for m in stored["messages"]][-1] == ("out", DRAFT)
    for secret in (RASA, "re_fictional", "client onboarding can"):
        assert secret not in caplog.text


@pytest.mark.db
def test_an_edited_reply_is_the_one_sent_and_reject_sends_nothing(model, resend):
    review(receive()["ticket"], decision="edit", final_reply="Hello Rasa, yes.\n\nTaskwire")
    review(receive(mime(message_id="<m2@example.lt>"))["ticket"], decision="reject")
    assert [json.loads(r.content)["text"] for r in resend.requests] == ["Hello Rasa, yes.\n\nTaskwire"]


@pytest.mark.db
def test_a_made_up_message_id_is_never_put_in_a_header(model, resend):
    review(receive(mime(message_id=None))["ticket"], decision="approve")
    assert json.loads(resend.requests[0].content)["headers"] == {}


@pytest.mark.db
def test_without_a_resend_key_the_decision_is_refused_and_the_ticket_stays(model, app_settings):
    ticket_id = receive()["ticket"]
    del app_settings["resend_api_key"]
    review(ticket_id, 503, decision="approve")
    assert (ticket(ticket_id)["status"], ticket(ticket_id)["reviews"]) == ("pending_review", [])


@pytest.mark.db
def test_a_flagged_draft_is_shown_and_needs_a_tick(model, resend):
    model.drafts[:] = ["The help articles provided to me are empty.\n\nTaskwire"]
    ticket_id = receive()["ticket"]
    html = page()
    assert "Don&#39;t approve this draft" in html or "Don't approve this draft" in html
    assert "<mark>help articles provided to me</mark>" in html

    refused = review(ticket_id, 409, decision="approve")
    assert "help articles provided to me" in refused["detail"]
    review(ticket_id, 409, decision="edit", final_reply="Hi [NAME], we can help.")  # an edit is checked too
    assert resend.requests == [] and ticket(ticket_id)["status"] == "escalated"
    assert ticket(ticket_id)["reviews"] == []

    assert review(ticket_id, decision="approve", send_flagged=True)["sends"][0]["status"] == "sent"


@pytest.mark.db
def test_the_one_send_anyway_tick_also_covers_a_meta_talk_flag(model, resend):
    model.drafts[:] = ["The help articles provided to me are empty.\n\nTaskwire"]
    ticket_id = receive()["ticket"]
    html = page()
    assert "Send anyway: I&#39;ve checked the flagged parts" in html or "Send anyway: I've checked the flagged parts" in html
    assert 'name="send_flagged"' not in html and 'class="approve-blocked"' in html

    assert review(ticket_id, decision="approve", send_anyway=True)["sends"][0]["status"] == "sent"


@pytest.mark.db
def test_the_review_form_sends(model, resend):
    ticket_id = receive()["ticket"]
    html = page()
    assert "Approve and send" in html and "Send edited reply" in html
    latest = re.search(r'name="last_message_id" value="(\d+)"', html).group(1)
    response = client.post(f"/review/{ticket_id}", auth=REVIEWER, follow_redirects=False, data={
        "decision": "approve", "csrf_token": token_for(ticket_id, html), "last_message_id": latest})
    assert response.status_code == 303 and len(resend.requests) == 1
    assert "Resend id re_1" in page()


# -- a failed or unclear send --------------------------------------------------------------------------------


def retry(ticket_id, send_id, **data) -> int:
    data = {"csrf_token": token_for(ticket_id, page()), "send_id": str(send_id), **data}
    return client.post(f"/review/{ticket_id}/retry-send", data=data, auth=REVIEWER, follow_redirects=False).status_code


def only_send(pool):
    [(send_id,)] = execute(pool, "SELECT id FROM email_sends")
    return send_id


@pytest.mark.db
def test_a_refused_send_is_visible_and_a_retry_uses_a_new_key(pool, model, resend, sent_alerts):
    resend.answers = [httpx.Response(422, json={"name": "validation_error", "message": "The domain is not verified."})]
    ticket_id = receive()["ticket"]
    stored = review(ticket_id, decision="approve")
    assert (stored["status"], stored["sends"][0]["status"]) == ("approved", "failed")
    # Part O PR 3: one alert, with ids and the status line only (Resend's message can quote the address).
    ((kind, fields, _),) = sent_alerts
    assert (kind, str(fields["ticket"]), fields["status"], fields["error"]) == (
        "email_send_failed", ticket_id, "failed", "HTTP 422")
    assert "Sending problems (1)" in page() and "The domain is not verified." in page()

    assert retry(ticket_id, only_send(pool)) == 303
    assert ticket(ticket_id)["sends"][0]["status"] == "sent" and "Sending problems" not in page()
    assert len(set(resend.keys)) == 2 and resend.requests[0].content == resend.requests[1].content


@pytest.mark.db
@pytest.mark.parametrize("answer", [httpx.ReadTimeout("slow"), httpx.Response(503, json={"name": "service_unavailable"}),
                                    httpx.Response(200, text="not json")])
def test_an_unclear_send_is_retried_with_the_same_key(pool, model, resend, answer, sent_alerts):
    resend.answers = [answer]
    ticket_id = receive()["ticket"]
    assert review(ticket_id, decision="approve")["sends"][0]["status"] == "unknown"
    assert [(k, f["status"]) for k, f, _ in sent_alerts] == [("email_send_failed", "unknown")]
    assert "it may have been sent" in page()

    assert retry(ticket_id, only_send(pool)) == 303
    assert resend.keys[0] == resend.keys[1]
    assert ticket(ticket_id)["sends"][0]["status"] == "sent"
    assert [m["direction"] for m in ticket(ticket_id)["messages"]] == ["in", "out"]


@pytest.mark.db
def test_an_old_unclear_send_needs_the_reviewer_to_check_first(pool, model, resend):
    resend.answers = [httpx.ReadTimeout("slow")]
    ticket_id = receive()["ticket"]
    review(ticket_id, decision="approve")
    execute(pool, "UPDATE email_sends SET key_since = now() - interval '25 hours'")

    assert "Too old to retry safely" in page()
    assert retry(ticket_id, only_send(pool)) == 409
    assert len(resend.requests) == 1
    assert retry(ticket_id, only_send(pool), checked="was_sent") == 303
    assert len(resend.requests) == 1 and ticket(ticket_id)["sends"][0]["status"] == "sent"


@pytest.mark.db
def test_a_second_click_and_a_wrong_token_send_nothing_more(pool, model, resend):
    ticket_id = receive()["ticket"]
    review(ticket_id, decision="approve")
    review(ticket_id, 409, decision="approve")
    send_id = only_send(pool)
    execute(pool, "UPDATE email_sends SET status = 'failed'")
    page_token = token_for(ticket_id, page())
    execute(pool, "UPDATE email_sends SET status = 'sending', updated_at = now()")  # the first click is running
    for csrf, expected in [(page_token, 409), ("wrong", 403)]:
        response = client.post(f"/review/{ticket_id}/retry-send", auth=REVIEWER, follow_redirects=False,
                               data={"csrf_token": csrf, "send_id": str(send_id)})
        assert response.status_code == expected
    assert len(resend.requests) == 1


# -- the customer writes back ---------------------------------------------------------------------------------


def reply_from(sender=f"Rasa Testaitė <{RASA}>", message_id="<m2@example.lt>", **headers) -> bytes:
    """As a mail program replies to our email: its References hold the customer's own first id and ours."""
    return mime("Great, how do we start?", sender=sender, message_id=message_id, subject="Re: Onboarding question",
                References="<m1@example.lt> <0100@eu-west-1.example>", In_Reply_To="<0100@eu-west-1.example>", **headers)


@pytest.mark.db
def test_a_reply_joins_its_ticket_and_reopens_it_without_a_model_call(pool, model, resend):
    ticket_id = receive()["ticket"]
    review(ticket_id, decision="approve")

    got = receive(reply_from())
    stored = ticket(ticket_id)

    assert got == {"outcome": "attached", "ticket": ticket_id, "reason": None}
    assert (stored["status"], stored["escalation_reason"], stored["draft"]) == ("escalated", "customer_reply", None)
    assert [m["direction"] for m in stored["messages"]] == ["in", "out", "in"]
    assert execute(pool, "SELECT count(*) FROM tickets") == [(1,)] and len(model.classified) == 1

    review(ticket_id, decision="edit", final_reply="With a call.\n\nTaskwire")
    assert json.loads(resend.requests[1].content)["headers"] == {
        "In-Reply-To": "<m2@example.lt>",
        "References": "<m1@example.lt> <0100@eu-west-1.example> <m2@example.lt>",
    }


@pytest.mark.db
@pytest.mark.parametrize("raw", [
    reply_from(sender="someone.else@example.com"),
    reply_from(auth="mx.cloudflare.net; spf=fail; dkim=none; dmarc=fail"),  # claims to be Rasa
])
def test_a_forged_reply_gets_its_own_ticket(model, raw):
    first = receive()["ticket"]
    got = receive(raw)
    assert got["outcome"] == "created" and got["ticket"] != first
    assert len(ticket(first)["messages"]) == 1


@pytest.mark.db
def test_a_second_email_before_the_review_blocks_the_page_opened_earlier(model, resend):
    ticket_id = receive()["ticket"]
    seen = ticket(ticket_id)["messages"][-1]["id"]
    receive(reply_from())

    assert "written again" in review(ticket_id, 409, decision="approve", last_message_id=seen)["detail"]
    stored = ticket(ticket_id)
    assert (stored["status"], stored["escalation_reason"], stored["draft"]) == ("escalated", "customer_reply", DRAFT)
    assert resend.requests == []
    assert review(ticket_id, decision="approve", last_message_id=stored["messages"][-1]["id"])["sends"]


@pytest.mark.db
def test_a_sensitive_email_gets_no_draft(model, resend):
    model.classify_raw = labels_json(sensitive=True)
    stored = ticket(receive()["ticket"])
    assert (stored["status"], stored["draft"], stored["escalation_reason"]) == ("escalated", None, "sensitive")


@pytest.mark.db
def test_form_tickets_are_still_only_stored(model, resend, pool):
    execute(pool, "INSERT INTO tickets (channel, message, draft, customer_email) VALUES ('form', 'q', 'A draft', %s)", RASA)
    [(ticket_id,)] = execute(pool, "SELECT id FROM tickets")
    assert review(ticket_id, decision="approve")["sends"] == [] and resend.requests == []


# -- the claim check in /review (Part O) -----------------------------------------------------------------

UNSUPPORTED_DRAFT = json.dumps({"items": [{
    "span": "Yes, client onboarding can be automated.", "kind": "claim", "exempt_kind": "none",
    "claim": "Taskwire can automate client onboarding.", "quote_subject": "", "verdict": "unsupported", "article_id": "", "quote": "",
}, {"span": "Taskwire", "kind": "exempt", "exempt_kind": "sign_off", "claim": "", "quote_subject": "", "verdict": "supported",
    "article_id": "", "quote": ""}]})


def check_with(model, *outputs):
    app.dependency_overrides[get_backends] = lambda: backends(model, cloud=model, checker=FakeChecker(list(outputs)))


@pytest.mark.db
def test_an_unsupported_claim_is_highlighted_and_approve_needs_send_anyway(model, resend):
    check_with(model, UNSUPPORTED_DRAFT)
    ticket_id = receive()["ticket"]
    html = page()
    assert "No retrieved article states this claim" in html
    assert "Claim check: <strong>unsupported: 1 of 1 claim, highlighted below</strong>" in html
    assert "<mark>Yes, client onboarding can be automated.</mark>" in html
    assert 'class="send-anyway" name="send_anyway"' in html and 'class="approve-blocked"' in html

    refused = review(ticket_id, 409, decision="approve")
    assert "Send anyway" in refused["detail"]
    review(ticket_id, 409, decision="edit", final_reply=DRAFT)  # the same text isn't an edit
    assert resend.requests == [] and ticket(ticket_id)["reviews"] == []

    assert review(ticket_id, decision="approve", send_anyway=True)["sends"][0]["status"] == "sent"
    assert [r["override"] for r in ticket(ticket_id)["reviews"]] == ["send_anyway"]


@pytest.mark.db
def test_an_edited_reply_goes_out_and_is_recorded_as_edited(model, resend):
    check_with(model, UNSUPPORTED_DRAFT)
    ticket_id = receive()["ticket"]

    review(ticket_id, decision="edit", final_reply="Tomas will look into it.\n\nTaskwire")

    assert len(resend.requests) == 1
    assert [r["override"] for r in ticket(ticket_id)["reviews"]] == ["edited"]


@pytest.mark.db
def test_a_failed_check_is_shown_and_blocks_like_an_unsupported_claim(model, resend):
    check_with(model, ModelCallFailed("timeout", Usage("claude-haiku-5-5", attempts=2)))
    ticket_id = receive()["ticket"]
    stored = ticket(ticket_id)
    assert (stored["escalation_reason"], stored["escalation_detail"]) == ("unsupported_claim", "check_timeout")
    html = page()
    assert "Claim check failed: timeout. Nothing in this draft was verified." in html
    assert "Claim check: <strong>failed: timeout</strong>" in html

    review(ticket_id, 409, decision="approve")
    review(ticket_id, decision="approve", send_anyway=True)
    assert [r["override"] for r in ticket(ticket_id)["reviews"]] == ["send_anyway"]


@pytest.mark.db
def test_a_draft_that_passed_needs_no_override(model, resend):
    ticket_id = receive()["ticket"]  # the default fake checker passes every reply
    html = page()
    assert "send_anyway" not in html
    assert "Claim check: <strong>passed with 1 claim</strong>" in html
    review(ticket_id, decision="approve")
    assert [r["override"] for r in ticket(ticket_id)["reviews"]] == [None]


@pytest.mark.db
def test_the_review_form_carries_send_anyway(model, resend):
    check_with(model, UNSUPPORTED_DRAFT)
    ticket_id = receive()["ticket"]
    html = page()
    latest = re.search(r'name="last_message_id" value="(\d+)"', html).group(1)
    response = client.post(f"/review/{ticket_id}", auth=REVIEWER, follow_redirects=False, data={
        "decision": "approve", "csrf_token": token_for(ticket_id, html), "last_message_id": latest,
        "send_anyway": "true"})
    assert response.status_code == 303
    assert [r["override"] for r in ticket(ticket_id)["reviews"]] == ["send_anyway"]
