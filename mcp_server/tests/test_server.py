"""Part Q: the MCP server's three tools, through the SDK's in-process client, against a fake API."""

import asyncio
import json
import logging

import httpx
import pytest
from mcp import Client
from server import as_test, is_local, make_server

TOKEN = "f" * 64  # fictional
TICKET_ID = "00000000-0000-4000-8000-0000000000a1"
HIT = {"title": "Returns and refunds", "snippet": "You can return an item within 30 days.", "distance": 0.31}


class FakeApi:
    """Answers like the API's /agent/ routes and records each request."""

    def __init__(self, status=None):
        self.status, self.requests = status, []

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        if self.status is not None:
            return httpx.Response(self.status, json={"detail": "Agent access is not configured (AGENT_API_TOKEN)"})
        if request.url.path == "/agent/kb/search":
            return httpx.Response(200, json=[HIT])
        if request.url.path == "/agent/tickets":
            return httpx.Response(201, json={"id": TICKET_ID, "status": "pending_review", "route": "local",
                                             "escalation_reason": None})
        return httpx.Response(200, json={"id": TICKET_ID, "status": "escalated", "route": "human",
                                          "escalation_reason": "sensitive", "created_at": "2026-12-21T09:00:00Z"})


def call(tool, arguments, api=None, url="http://127.0.0.1:8000", token=TOKEN):
    api = api or FakeApi()
    server = make_server(url, token, httpx.MockTransport(api))

    async def go():
        async with Client(server) as client:
            return await client.call_tool(tool, arguments)

    result = asyncio.run(go())
    text = result.content[0].text if result.content else ""
    return result.is_error, (text if result.is_error else json.loads(text)), getattr(api, "requests", [])


def test_the_three_tools_are_listed_with_descriptions():
    async def go():
        async with Client(make_server("http://127.0.0.1:8000", TOKEN)) as client:
            return (await client.list_tools()).tools

    tools = {t.name: t for t in asyncio.run(go())}
    assert set(tools) == {"search_knowledge_base", "create_ticket", "get_ticket_status"}
    assert "a person's review" in tools["create_ticket"].description
    assert set(tools["create_ticket"].input_schema["required"]) == {"name", "email", "message"}


def test_search_sends_the_query_and_the_token():
    failed, hits, (request,) = call("search_knowledge_base", {"query": "return a lamp", "k": 2})
    assert not failed and hits == {"articles": [HIT]}
    assert (request.url.path, dict(request.url.params)) == ("/agent/kb/search", {"q": "return a lamp", "k": "2"})
    assert request.headers["authorization"] == f"Bearer {TOKEN}"


@pytest.mark.parametrize(("message", "sent"), [
    ("My lamp arrived broken.", "[test] My lamp arrived broken."),
    ("[TEST] already marked", "[TEST] already marked"),
])
def test_create_ticket_marks_the_message_as_test_traffic(message, sent):
    failed, created, (request,) = call("create_ticket", {"name": "Rasa Testaitė", "email": "rasa.test@example.lt",
                                                         "message": message})
    assert not failed and created == {"id": TICKET_ID, "status": "pending_review", "route": "local"}
    assert json.loads(request.content) == {"name": "Rasa Testaitė", "email": "rasa.test@example.lt", "message": sent}


@pytest.mark.parametrize("url", ["https://api.redhill-6f88cf7b.northeurope.azurecontainerapps.io",
                                 "http://192.168.1.10:8000", "http://localhost.example.test"])
def test_create_ticket_refuses_anything_but_a_local_api(url):
    failed, text, requests = call("create_ticket", {"name": "A", "email": "a@example.test", "message": "hi"}, url=url)
    assert failed and "only runs against a local API" in text and requests == []


def test_status_and_its_id_check():
    failed, status, (request,) = call("get_ticket_status", {"ticket_id": TICKET_ID})
    assert not failed and status["status"] == "escalated" and "message" not in status
    assert request.url.path == f"/agent/tickets/{TICKET_ID}/status"
    failed, text, requests = call("get_ticket_status", {"ticket_id": "ticket 42"})
    assert failed and "UUID" in text and requests == []


@pytest.mark.parametrize(("status", "says"), [(401, "refused the agent token"), (404, "No ticket with that id"),
                                              (503, "AGENT_API_TOKEN"), (500, "HTTP 500")])
def test_api_errors_become_tool_errors(status, says):
    failed, text, _ = call("get_ticket_status", {"ticket_id": TICKET_ID}, api=FakeApi(status))
    assert failed and says in text


def test_no_token_is_a_clear_error_and_no_request():
    failed, text, requests = call("search_knowledge_base", {"query": "returns"}, token=None)
    assert failed and "NORDLIGHT_AGENT_TOKEN is not set" in text and requests == []


def test_an_unreachable_api_names_the_url_not_the_token(caplog):
    def down(request):
        raise httpx.ConnectError("refused")

    caplog.set_level(logging.INFO)
    failed, text, _ = call("search_knowledge_base", {"query": "returns"}, api=down)
    assert failed and "http://127.0.0.1:8000 is not reachable (ConnectError)" in text
    assert TOKEN not in text + caplog.text


def test_the_token_and_the_message_never_reach_the_log(caplog):
    caplog.set_level(logging.INFO)
    call("create_ticket", {"name": "Rasa Testaitė", "email": "rasa.test@example.lt", "message": "broken lamp"})
    assert "POST /agent/tickets: HTTP 201" in caplog.text
    assert not any(s in caplog.text for s in (TOKEN, "Rasa", "rasa.test@example.lt", "broken lamp"))


def test_helpers():
    assert is_local("http://localhost:8000") and is_local("http://[::1]:8000") and not is_local("https://example.test")
    assert as_test("  [test] x") == "  [test] x" and as_test("x") == "[test] x"
