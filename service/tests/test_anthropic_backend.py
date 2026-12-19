"""AnthropicBackend with a real SDK client on a fake API (httpx2.MockTransport): nothing leaves the
machine, but the SDK's own retry, error types and response parsing are exercised."""

import json

import anthropic
import httpx2
import pytest

from app.llm.anthropic_backend import CHECK_TIMEOUT_S, MAX_TOKENS, AnthropicBackend, labels_output_format
from app.llm.base import FAIL_CLOSED, ModelCallFailed, TicketText
from app.llm.ollama_backend import labels_format_schema
from app.llm.prompts import load_prompts

LABELS = {
    "summary": "Customer was charged twice and wants a refund.",
    "requests": ["refund the duplicate payment"],
    "category": "payment",
    "urgency": "high",
    "sensitive": False,
    "complexity": "simple",
}
TICKET = TicketText(
    "Ona Petrauskienė", "NL-30112", "Hi, Ona Petrauskienė here (ona.test@example.lt). I was charged twice."
)


def message(text, stop_reason="end_turn", **extra):
    body = {
        "id": "msg_test",
        "type": "message",
        "role": "assistant",
        "model": "claude-haiku-5-5",
        "content": [{"type": "text", "text": text}],
        "stop_reason": stop_reason,
        "stop_sequence": None,
        "usage": {"input_tokens": 700, "output_tokens": 60},
        **extra,
    }
    return httpx2.Response(200, json=body)


def api_error(status, kind="api_error", message="fake"):
    body = {"type": "error", "error": {"type": kind, "message": message}}
    return httpx2.Response(status, json=body, headers={"retry-after-ms": "1"})  # so the retry is instant


class FakeApi:
    def __init__(self, *responses):
        self.responses = list(responses)
        self.requests = []

    def handler(self, request):
        self.requests.append(request)
        response = self.responses.pop(0)
        if isinstance(response, Exception):
            raise response
        return response

    def bodies(self):
        return [json.loads(r.content) for r in self.requests]

    def backend(self, embedder=None):
        http = anthropic.DefaultHttpxClient(transport=httpx2.MockTransport(self.handler))
        client = anthropic.Anthropic(api_key="test-key", max_retries=1, http_client=http)
        return AnthropicBackend("test-key", "claude-haiku-5-5", load_prompts(), embedder, client=client)


@pytest.fixture
def instant_backoff(monkeypatch):
    """Retries after a timeout or connection error have no retry-after header; skip the SDK's 0.5 s wait."""
    monkeypatch.setattr(anthropic._base_client, "INITIAL_RETRY_DELAY", 0.001)


def test_the_classify_request_is_redacted_structured_and_has_no_sampling_parameters():
    fake = FakeApi(message(json.dumps(LABELS)))
    fake.backend().classify(TICKET)

    (body,) = fake.bodies()
    assert body["model"] == "claude-haiku-5-5"
    assert body["max_tokens"] == MAX_TOKENS == 4096
    assert body["thinking"] == {"type": "disabled"}
    assert body["system"] == load_prompts().classify
    assert body["output_config"] == {"format": labels_output_format()}
    assert body["messages"] == [
        {"role": "user", "content": "Order: NL-30112\n\nHi, [NAME] [NAME] here ([EMAIL]). I was charged twice."}
    ]
    for rejected_by_api_2026_10_21 in ("temperature", "top_p", "top_k"):
        assert rejected_by_api_2026_10_21 not in body
    assert "tools" not in body and "tool_choice" not in body


def test_the_output_schema_is_the_labels_schema_closed_to_extra_keys():
    assert labels_output_format() == {
        "type": "json_schema",
        "schema": {**labels_format_schema(), "additionalProperties": False},
    }


def test_a_valid_answer_gives_labels_and_stats():
    result = FakeApi(message(json.dumps(LABELS))).backend().classify(TICKET)

    assert not result.failed_closed
    assert result.labels.category == "payment"
    stats = result.stats
    assert (stats.model, stats.input_tokens, stats.output_tokens, stats.attempts) == ("claude-haiku-5-5", 700, 60, 1)


def test_a_guard_hit_sends_nothing_and_fails_closed():
    # The redactor replaces "Petrauskienė" but not the genitive "Petrauskienės"; the guard catches it.
    ticket = TicketText("Ona Petrauskienė", "NL-30112", "Tai Petrauskienės užsakymas. Mokėjau du kartus.")
    fake = FakeApi()
    result = fake.backend().classify(ticket)

    assert fake.requests == []
    assert result.failed_closed and result.labels == FAIL_CLOSED
    assert result.reason == "PII guard blocked the cloud call: name"
    assert result.stats.attempts == 0


def test_a_short_name_is_not_blocked_by_our_own_template_words():
    # "ona" is inside "personal"; the name check looks only at the customer's text.
    fake = FakeApi(message(json.dumps(LABELS)))
    result = fake.backend().draft(TicketText("Ona Kairė", None, "Where is my lamp?"), "[Delivery] personal tracking")
    assert result.text is not None and len(fake.requests) == 1


def test_a_429_is_retried_once_by_the_sdk():
    fake = FakeApi(api_error(429, "rate_limit_error"), message(json.dumps(LABELS)))
    result = fake.backend().classify(TICKET)

    assert not result.failed_closed
    assert result.stats.attempts == 2
    assert len(fake.requests) == 2


@pytest.mark.parametrize("status", [500, 503, 529])
def test_a_second_5xx_fails_closed_with_the_reason(status, sent_alerts):
    fake = FakeApi(api_error(status), api_error(status))
    result = fake.backend().classify(TICKET)

    assert result.failed_closed
    assert result.reason == f"HTTP {status} after retry"
    assert len(fake.requests) == 2
    assert [(k, f["status"], f["after"]) for k, f, _ in sent_alerts] == [("anthropic_error", status, "retry")]


def test_a_bad_request_is_not_retried_and_says_so(caplog):
    fake = FakeApi(api_error(400, "invalid_request_error"))
    result = fake.backend().classify(TICKET)

    assert (result.failed_closed, result.reason, len(fake.requests)) == (True, "model rejected the request (400)", 1)
    assert "Anthropic rejected the request: HTTP 400" in caplog.text
    assert "test-key" not in caplog.text


def test_a_rejected_request_logs_anthropics_error_type_and_message_but_never_the_ticket(caplog, sent_alerts):
    """19 Dec 2026: the credit balance ran out and the api log said only "HTTP 400"."""
    credit = "Your credit balance is too low to access the Anthropic API. Please go to Plans & Billing."
    result = FakeApi(api_error(400, "invalid_request_error", credit)).backend().classify(TICKET)
    # Part O PR 3: and an alert, the same detail, nothing of the ticket
    ((kind, fields, _),) = sent_alerts
    assert (kind, fields["status"], fields["error"]) == ("anthropic_error", 400, f"invalid_request_error: {credit}")
    assert TICKET.message not in str(fields)

    assert result.reason == "model rejected the request (400)"  # the stored reason is unchanged
    assert f"HTTP 400 (BadRequestError) invalid_request_error: {credit}" in caplog.text
    assert TICKET.message not in caplog.text and "test-key" not in caplog.text


def test_a_long_error_message_is_cut_and_kept_on_one_line(caplog):
    FakeApi(api_error(400, "invalid_request_error", "first line\n" + "x" * 1000)).backend().classify(TICKET)

    (line,) = [r.getMessage() for r in caplog.records if r.getMessage().startswith("Anthropic rejected")]
    assert "\n" not in line and "first line xxx" in line and len(line) < 450


def test_an_error_body_without_an_error_object_logs_just_the_status(caplog):
    FakeApi(httpx2.Response(403, text="<html>Forbidden</html>")).backend().classify(TICKET)
    assert "Anthropic rejected the request: HTTP 403 (PermissionDeniedError) " in caplog.text


def test_a_timeout_is_retried_once_then_fails_closed(instant_backoff):
    fake = FakeApi(httpx2.ReadTimeout("slow"), httpx2.ReadTimeout("slow"))
    result = fake.backend().classify(TICKET)

    assert (result.failed_closed, result.reason, len(fake.requests)) == (True, "timeout", 2)


def test_the_api_unreachable_fails_closed(instant_backoff):
    fake = FakeApi(httpx2.ConnectError("refused"), httpx2.ConnectError("refused"))
    result = fake.backend().classify(TICKET)

    assert (result.failed_closed, result.reason) == (True, "Anthropic unreachable after retry")


def test_a_refusal_fails_closed_with_its_category():
    refusal = {"type": "refusal", "category": "cyber", "explanation": "fake"}
    result = FakeApi(message("", stop_reason="refusal", stop_details=refusal)).backend().classify(TICKET)

    assert (result.failed_closed, result.reason) == (True, "refusal (cyber)")


def test_truncated_output_fails_closed():
    result = FakeApi(message('{"summary": "Cust', stop_reason="max_tokens")).backend().classify(TICKET)
    assert (result.failed_closed, result.reason, result.stats.output_tokens) == (True, "max_tokens", 60)


def test_output_that_does_not_validate_fails_closed():
    result = FakeApi(message(json.dumps({**LABELS, "urgency": "urgent"}))).backend().classify(TICKET)
    assert (result.failed_closed, result.reason, result.labels) == (True, "parse error", FAIL_CLOSED)


def test_the_draft_is_redacted_going_out_and_the_first_name_comes_back_locally():
    fake = FakeApi(message("Hello [NAME], we're sorry. Nordlight Home support"))
    result = fake.backend().draft(TICKET, "[Payments] Duplicate charges are refunded within 5 days.")

    (body,) = fake.bodies()
    assert body["system"] == load_prompts().draft
    assert "output_config" not in body and "temperature" not in body
    assert body["messages"][0]["content"] == (
        "<facts>\n[Payments] Duplicate charges are refunded within 5 days.\n</facts>\n\n"
        "CUSTOMER MESSAGE (order NL-30112):\nHi, [NAME] [NAME] here ([EMAIL]). I was charged twice."
    )
    assert result.text == "Hello Ona, we're sorry. Nordlight Home support"


def test_a_blocked_draft_gives_no_text_and_the_reason():
    fake = FakeApi()
    result = fake.backend().draft(TicketText("Ona Petrauskienė", None, "Petrauskienės klausimas"), "")
    assert (result.text, result.reason, fake.requests) == (None, "PII guard blocked the cloud call: name", [])


def test_embed_goes_to_the_embedder_never_to_anthropic():
    class FakeEmbedder:
        def embed(self, texts):
            return ("embedded", texts)

    fake = FakeApi()
    assert fake.backend(FakeEmbedder()).embed(["a"]) == ("embedded", ["a"])
    assert fake.requests == []
    with pytest.raises(RuntimeError, match="no embedder"):
        fake.backend().embed(["a"])


# -- judge (Part I's answer evaluation) ---------------------------------------------------------------

JUDGE_SCHEMA = {"type": "object", "properties": {"grounded": {"type": "boolean"}}, "required": ["grounded"]}


def test_the_judge_goes_through_redaction_with_a_closed_schema():
    fake = FakeApi(message('{"grounded": true}'))
    text, usage = fake.backend().judge("judge prompt", TICKET, lambda q: f"QUESTION:\n{q}", JUDGE_SCHEMA)

    (body,) = fake.bodies()
    assert text == '{"grounded": true}' and usage.input_tokens == 700
    assert body["system"] == "judge prompt"
    assert body["messages"][0]["content"] == "QUESTION:\nHi, [NAME] [NAME] here ([EMAIL]). I was charged twice."
    assert body["output_config"] == {
        "format": {"type": "json_schema", "schema": {**JUDGE_SCHEMA, "additionalProperties": False}}
    }


def test_a_guard_hit_on_the_judge_sends_nothing():
    fake = FakeApi()
    ticket = TicketText("Ona Petrauskienė", None, "Tai Petrauskienės klausimas.")
    with pytest.raises(ModelCallFailed, match="PII guard blocked"):
        fake.backend().judge("judge prompt", ticket, lambda q: q, JUDGE_SCHEMA)
    assert fake.requests == []


def test_thinking_and_effort_can_be_set_for_models_that_cannot_disable_thinking():
    fake = FakeApi(message('{"grounded": true}'))
    http = anthropic.DefaultHttpxClient(transport=httpx2.MockTransport(fake.handler))
    client = anthropic.Anthropic(api_key="test-key", max_retries=1, http_client=http)
    backend = AnthropicBackend("test-key", "claude-opus-5-5", load_prompts(), None, client=client,
                               thinking={"type": "adaptive"}, effort="low")
    backend.judge("judge prompt", TICKET, lambda q: q, JUDGE_SCHEMA)

    (body,) = fake.bodies()
    assert body["thinking"] == {"type": "adaptive"}
    assert body["output_config"]["effort"] == "low"
    assert body["output_config"]["format"]["type"] == "json_schema"


# -- Part O's claim check ------------------------------------------------------------------------------

CHECK_SCHEMA = {"type": "object", "properties": {"items": {"type": "array"}}, "required": ["items"]}


def render_check(message, reply):
    return f"MESSAGE:\n{message}\nREPLY:\n{reply}"


def test_the_claim_check_redacts_the_message_and_the_reply_with_the_refilled_name():
    fake = FakeApi(message('{"items": []}'))
    reply = "Hi Ona, write to ona.test@example.lt and we will refund it."  # refill_first_name put "Ona" back

    text, usage = fake.backend().check_claims("check prompt", TICKET, reply, render_check, CHECK_SCHEMA)

    (body,) = fake.bodies()
    assert text == '{"items": []}' and usage.output_tokens == 60
    assert body["system"] == "check prompt"
    assert body["messages"][0]["content"] == (
        "MESSAGE:\nHi, [NAME] [NAME] here ([EMAIL]). I was charged twice.\n"
        "REPLY:\nHi [NAME], write to [EMAIL] and we will refund it."
    )
    assert body["output_config"] == {
        "format": {"type": "json_schema", "schema": {**CHECK_SCHEMA, "additionalProperties": False}}
    }
    assert not {"temperature", "top_p", "top_k"} & body.keys()


def test_the_claim_check_has_its_own_short_timeout():
    fake = FakeApi(message('{"items": []}'))
    fake.backend().check_claims("check prompt", TICKET, "We can help.", render_check, CHECK_SCHEMA)

    (request,) = fake.requests
    assert request.extensions["timeout"]["read"] == CHECK_TIMEOUT_S == 15.0


def test_the_guard_checks_the_reply_too():
    """A name the redaction can't see (here an inflected surname in the reply) is the guard's to stop."""
    fake = FakeApi()
    reply = "Petrauskienės užsakymas bus grąžintas."
    with pytest.raises(ModelCallFailed, match="PII guard blocked"):
        fake.backend().check_claims("check prompt", TICKET, reply, render_check, CHECK_SCHEMA)
    assert fake.requests == []


def test_a_timeout_on_the_claim_check_is_retried_once_then_fails(instant_backoff):
    fake = FakeApi(httpx2.ReadTimeout("slow"), httpx2.ReadTimeout("slow"))
    with pytest.raises(ModelCallFailed, match="^timeout$"):
        fake.backend().check_claims("check prompt", TICKET, "We can help.", render_check, CHECK_SCHEMA)
    assert len(fake.requests) == 2


def test_a_sonnet_check_sends_the_lowest_thinking_setting_and_medium_effort():
    """Sonnet 5.5 rejects thinking "disabled" (400): the checker sends "between_tools" with its effort."""
    from app.llm.anthropic_backend import thinking_options

    fake = FakeApi(message('{"items": []}'))
    http = anthropic.DefaultHttpxClient(transport=httpx2.MockTransport(fake.handler))
    client = anthropic.Anthropic(api_key="test-key", max_retries=1, http_client=http)
    backend = AnthropicBackend("test-key", "claude-sonnet-5-5", load_prompts(), None, client=client,
                               **thinking_options("claude-sonnet-5-5"))
    backend.check_claims("check prompt", TICKET, "We can help.", render_check, CHECK_SCHEMA)

    (body,) = fake.bodies()
    assert body["model"] == "claude-sonnet-5-5"
    assert body["thinking"] == {"type": "between_tools"}
    assert body["output_config"]["effort"] == "medium"
    assert body["output_config"]["format"]["type"] == "json_schema"
    assert not {"temperature", "top_p", "top_k"} & set(body)


@pytest.mark.parametrize(("name", "message_sent"), [
    ("", "Sveiki, esu Tomas S. Kaip prasideda projektas?"),  # "Tomas S." without the brand's own name
    ("Petrauskas", "Sveiki, esu Tomas [NAME]. Kaip prasideda projektas?"),  # "Tomas Petrauskas"
])
def test_the_claim_check_keeps_the_brands_tomas_in_the_rule_sentence(name, message_sent):
    """Part O PR 3: triage passes the name without "Tomas" (app/brands.py customer_name_for_redaction), so the
    reply's standing-rule sentence reaches the check as written, and the guard lets it through."""
    fake = FakeApi(message('{"items": []}'))
    ticket = TicketText(name, None, message_sent.replace("[NAME]", "Petrauskas"), "lt")
    reply = "Tomas peržiūri kiekvieną užklausą ir atsako per 1 darbo dieną."
    fake.backend().check_claims("check prompt", ticket, reply, render_check, CHECK_SCHEMA)
    (body,) = fake.bodies()
    assert body["messages"][0]["content"] == f"MESSAGE:\n{message_sent}\nREPLY:\n{reply}"
