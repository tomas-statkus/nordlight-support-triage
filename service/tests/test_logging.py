"""Part M: logging never carries the customer's name, email or message, on any path through the
pipeline, including failures whose exception message quotes the ticket. The ticket's own log line
(POST /tickets) is checked in test_tickets_api.py, which has the database. All data is fictional."""

import logging

import anthropic
import httpx2
import pytest

from app import log
from app.llm.anthropic_backend import AnthropicBackend
from app.llm.prompts import load_prompts
from app.pipeline.triage import process
from app.schemas import Ticket
from tests.fakes import FakeBackend, FakeEmbedder, FakeRetrieve, backends

NAME = "Rasa Testaitė"
EMAIL = "rasa.test@example.lt"
MESSAGE = "Hi, Rasa Testaitė here (rasa.test@example.lt). The quilted velvet curtains are unused, how do I return them?"
SECRETS = [NAME, "Rasa", "Testait", "rasa.test", EMAIL, MESSAGE, "quilted velvet curtains"]


def ticket(message: str = MESSAGE) -> Ticket:
    return Ticket(customer_name=NAME, customer_email=EMAIL, order_number="NL-30101", message=message)


def assert_no_personal_data(caplog: pytest.LogCaptureFixture) -> None:
    assert caplog.records, "the path should have logged something"
    text = caplog.text  # every record, formatted with its exception text
    for secret in SECRETS:
        assert secret.lower() not in text.lower(), f"{secret!r} reached a log line"


@pytest.fixture(autouse=True)
def capture_everything(caplog):
    caplog.set_level(logging.DEBUG)  # the root logger and everything below it


def test_configure_sends_info_to_the_root_logger_and_quietens_httpx(monkeypatch):
    root = logging.getLogger()
    monkeypatch.setattr(root, "handlers", [])  # as in a fresh process, where nothing has configured it
    monkeypatch.setattr(root, "level", logging.WARNING)
    log.configure()
    assert root.level == logging.INFO and root.handlers
    assert logging.getLogger("httpx").level == logging.WARNING


def test_a_failed_retrieval_whose_error_quotes_the_message_logs_the_type_only(caplog):
    retrieve = FakeRetrieve(error=RuntimeError(f"no rows for {MESSAGE}"))
    process(ticket(), backends(), retrieve)
    assert "retrieval failed: RuntimeError" in caplog.text
    assert_no_personal_data(caplog)


def test_an_unexpected_classify_error_logs_type_and_frames_not_its_message(caplog):
    classifier = FakeBackend("qwen-fake", classify_raw=ValueError(f"could not parse {MESSAGE} from {EMAIL}"))
    process(ticket(), backends(classifier=classifier), FakeRetrieve())
    assert "classify failed closed on an unexpected ValueError" in caplog.text
    assert "_classify_raw" in caplog.text  # the frames are kept: where it happened is still logged
    assert_no_personal_data(caplog)


def test_an_unexpected_draft_error_logs_type_and_frames_not_its_message(caplog):
    drafter = FakeBackend("qwen-fake", drafts=[ValueError(f"bad draft for {NAME}")])
    process(ticket(), backends(classifier=drafter), FakeRetrieve())
    assert "draft failed on an unexpected ValueError" in caplog.text
    assert_no_personal_data(caplog)


def test_a_guard_block_logs_the_kinds_not_the_values(caplog):
    # The real AnthropicBackend: the genitive "Testaitės" gets past redaction, so the guard blocks
    # the call before anything is sent. The fake API has no responses: a request would fail the test.
    http = anthropic.DefaultHttpxClient(transport=httpx2.MockTransport(lambda request: pytest.fail("sent")))
    client = anthropic.Anthropic(api_key="test-key", max_retries=0, http_client=http)
    cloud = AnthropicBackend("test-key", "claude-haiku-5-5", load_prompts(), FakeEmbedder(), client=client)
    triaged = process(ticket(MESSAGE + " Testaitės užsakymas."), backends(classifier=cloud, cloud=cloud), FakeRetrieve())
    assert triaged.failed_closed
    assert "classify failed closed: PII guard blocked the cloud call: name" in caplog.text
    assert_no_personal_data(caplog)
