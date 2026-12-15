"""The chat notice to Tomas (app/notify.py, Part M2), with a fake Formspree. No real HTTP."""

import json
import logging
from uuid import UUID

import httpx

from app.notify import notice, send_notice

TICKET = UUID("00000000-0000-4000-8000-000000000042")
FIELDS = notice(TICKET, "lt", "model escalated: complaint", "https://api.example/review#t-1")


def formspree(status: int, seen: list):
    def handle(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(status, json={"ok": status < 400})

    return httpx.MockTransport(handle)


def test_the_notice_is_posted_as_json_to_the_form():
    seen = []
    assert send_notice("xtestform", FIELDS, transport=formspree(200, seen))
    [request] = seen
    assert str(request.url) == "https://formspree.io/f/xtestform"
    assert request.headers["accept"] == "application/json"
    assert json.loads(request.content) == FIELDS


def test_a_refusal_or_a_network_error_is_logged_and_reported_not_raised(caplog):
    with caplog.at_level(logging.WARNING):
        assert not send_notice("xtestform", FIELDS, transport=formspree(403, []))

        def down(request):
            raise httpx.ConnectError("formspree.io unreachable")

        assert not send_notice("xtestform", FIELDS, transport=httpx.MockTransport(down))
    assert "HTTP 403" in caplog.text and "ConnectError" in caplog.text
    assert "unreachable" not in caplog.text


def test_the_notice_has_only_the_ticket_language_reason_and_link():
    assert set(FIELDS) == {"_subject", "ticket", "language", "reason", "review"}
    assert notice(TICKET, None, None, "u")["language"] == "unknown"
