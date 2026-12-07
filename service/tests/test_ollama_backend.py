"""OllamaBackend against a fake Ollama (httpx.MockTransport): no model is called."""

import json
import sys
from pathlib import Path

import httpx
import pytest

from app.llm.base import FAIL_CLOSED, TicketText
from app.llm.ollama_backend import OllamaBackend, OllamaEmbedder
from app.llm.prompts import load_prompts

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "eval"))
import run_eval  # the v1 evaluation script, whose request the service must match

LABELS = {
    "summary": "Customer wants to return unused curtains.",
    "requests": ["return the curtains"],
    "category": "returns",
    "urgency": "low",
    "sensitive": False,
    "complexity": "simple",
}
TICKET = TicketText("Ona Petrauskienė", "NL-30101", "Hi, I'm Ona Petrauskienė. How do I return curtains?")


def chat_reply(content, status=200, headers=None):
    body = {"model": "qwen3.5:4b", "message": {"role": "assistant", "content": content},
            "prompt_eval_count": 612, "eval_count": 48}
    return httpx.Response(status, json=body, headers=headers)


class FakeOllama:
    """Answers with the given responses (or exceptions) in order and records each request."""

    def __init__(self, *responses):
        self.responses = list(responses)
        self.requests = []
        self.sleeps = []

    def handler(self, request):
        self.requests.append(request)
        response = self.responses.pop(0)
        if isinstance(response, Exception):
            raise response
        return response

    def bodies(self):
        return [json.loads(r.content) for r in self.requests]

    def backend(self):
        client = httpx.Client(transport=httpx.MockTransport(self.handler))
        embedder = OllamaEmbedder("http://ollama:11434", "bge-m3", client=client, sleep=self.sleeps.append)
        return OllamaBackend(
            "http://ollama:11434/", "qwen3.5:4b", load_prompts(), embedder, client=client, sleep=self.sleeps.append
        )


@pytest.mark.skip(reason="DEMO (Part K): the service prompt is deliberately worse; eval/data stays v3")
def test_the_classify_request_is_the_one_n8n_and_the_eval_send():
    fake = FakeOllama(chat_reply(json.dumps(LABELS)))
    fake.backend().classify(TICKET)

    (body,) = fake.bodies()
    assert str(fake.requests[0].url) == "http://ollama:11434/api/chat"
    assert body.pop("keep_alive") == "30m"  # the only addition; it doesn't change the output
    assert body == {
        "model": "qwen3.5:4b",
        "stream": False,
        "think": False,
        "options": {"temperature": 0},
        "format": run_eval.SCHEMA,
        "messages": [
            {"role": "system", "content": run_eval.load_prompt()},
            {"role": "user", "content": f"Order: NL-30101\n\n{TICKET.message}"},  # unredacted: local-first
        ],
    }


def test_a_valid_answer_gives_labels_and_stats():
    result = FakeOllama(chat_reply(json.dumps(LABELS))).backend().classify(TICKET)

    assert not result.failed_closed
    assert result.labels.category == "returns"
    assert (result.stats.model, result.stats.input_tokens, result.stats.output_tokens) == ("qwen3.5:4b", 612, 48)
    assert result.stats.attempts == 1
    assert result.stats.latency_s >= 0


@pytest.mark.parametrize("content", ["not json", json.dumps({**LABELS, "category": "shipping"}), "{}"])
def test_output_that_does_not_validate_fails_closed(content):
    result = FakeOllama(chat_reply(content)).backend().classify(TICKET)

    assert result.failed_closed
    assert result.labels == FAIL_CLOSED
    assert (result.labels.sensitive, result.labels.urgency, result.labels.complexity) == (True, "high", "complex")
    assert result.reason == "parse error"
    assert result.stats.input_tokens == 612  # still counted for Part O


def test_a_503_is_retried_once_then_succeeds():
    fake = FakeOllama(httpx.Response(503), chat_reply(json.dumps(LABELS)))
    result = fake.backend().classify(TICKET)

    assert not result.failed_closed
    assert result.stats.attempts == 2
    assert fake.sleeps == [1.0]


def test_a_429_waits_for_retry_after_capped_at_ten_seconds():
    fake = FakeOllama(httpx.Response(429, headers={"Retry-After": "60"}), chat_reply(json.dumps(LABELS)))
    fake.backend().classify(TICKET)
    assert fake.sleeps == [10.0]


def test_a_second_5xx_fails_closed_with_the_reason():
    fake = FakeOllama(httpx.Response(500), httpx.Response(502))
    result = fake.backend().classify(TICKET)

    assert result.failed_closed
    assert result.reason == "HTTP 502 after retry"
    assert result.stats.attempts == 2
    assert len(fake.requests) == 2


def test_a_4xx_is_not_retried():
    fake = FakeOllama(httpx.Response(404, json={"error": "model not found"}))
    result = fake.backend().classify(TICKET)

    assert (result.failed_closed, result.reason, len(fake.requests)) == (True, "HTTP 404", 1)


def test_a_timeout_fails_closed_without_a_retry():
    fake = FakeOllama(httpx.ReadTimeout("slow"))
    result = fake.backend().classify(TICKET)

    assert (result.failed_closed, result.reason, len(fake.requests)) == (True, "timeout", 1)


def test_ollama_down_is_retried_once_then_fails_closed():
    fake = FakeOllama(httpx.ConnectError("refused"), httpx.ConnectError("refused"))
    result = fake.backend().classify(TICKET)

    assert (result.failed_closed, result.reason, result.stats.attempts) == (True, "Ollama unreachable after retry", 2)


def test_the_draft_request_uses_the_draft_prompt_and_the_v1_layout():
    fake = FakeOllama(chat_reply("Hello Ona, ... Nordlight Home support"))
    result = fake.backend().draft(TICKET, "[Returns] You can return unused items within 30 days.")

    (body,) = fake.bodies()
    assert body["options"] == {"temperature": 0.3}
    assert "format" not in body
    assert body["messages"][0]["content"] == load_prompts().draft
    assert body["messages"][1]["content"] == (
        "HELP ARTICLES:\n[Returns] You can return unused items within 30 days.\n\n"
        f"CUSTOMER MESSAGE (order NL-30101):\n{TICKET.message}"
    )
    assert result.text == "Hello Ona, ... Nordlight Home support"


def test_an_empty_or_failed_draft_gives_no_text_and_a_reason():
    assert FakeOllama(chat_reply("  ")).backend().draft(TICKET, "").reason == "empty draft"
    failed = FakeOllama(httpx.ReadTimeout("slow")).backend().draft(TICKET, "")
    assert (failed.text, failed.reason) == (None, "timeout")


def test_embed_sends_the_part_c_request_and_reports_stats():
    fake = FakeOllama(httpx.Response(200, json={"model": "bge-m3", "embeddings": [[0.1], [0.2]],
                                                "prompt_eval_count": 7}))
    result = fake.backend().embed(["a", "b"])

    assert fake.bodies() == [{"model": "bge-m3", "input": ["a", "b"]}]
    assert str(fake.requests[0].url) == "http://ollama:11434/api/embed"
    assert result.vectors == [[0.1], [0.2]]
    assert (result.stats.model, result.stats.input_tokens, result.stats.attempts) == ("bge-m3", 7, 1)


def test_embed_raises_on_a_bad_response_after_one_retry():
    with pytest.raises(ValueError, match="unexpected embedding response"):
        FakeOllama(httpx.Response(200, json={"embeddings": [[0.1]]})).backend().embed(["a", "b"])
    fake = FakeOllama(httpx.Response(503), httpx.Response(503))
    with pytest.raises(httpx.HTTPStatusError):
        fake.backend().embed(["a"])
    assert len(fake.requests) == 2


def test_embed_of_nothing_sends_nothing():
    fake = FakeOllama()
    assert fake.backend().embed([]).vectors == []
    assert fake.requests == []


def test_an_unexpected_error_still_fails_closed_and_never_raises(caplog):
    # A JSON list where an object is expected: a bug-shaped failure, not a known one.
    fake = FakeOllama(httpx.Response(200, json=[]), httpx.Response(200, json=[]))
    backend = fake.backend()

    result = backend.classify(TICKET)
    assert (result.failed_closed, result.labels) == (True, FAIL_CLOSED)
    assert result.reason == "unexpected error (AttributeError)"
    draft = backend.draft(TICKET, "")
    assert (draft.text, draft.reason) == (None, "unexpected error (AttributeError)")
    assert "failed closed on an unexpected AttributeError" in caplog.text
