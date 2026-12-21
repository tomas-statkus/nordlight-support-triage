"""Part Q: the /agent/ routes, for mcp_server/ and agent/. The agent token only; fakes, no database."""

from datetime import UTC, datetime
from uuid import UUID

import pytest
from fastapi.testclient import TestClient

from app import tickets
from app.main import app, get_backends, get_kb_search, get_pool, get_status_lookup, get_ticket_creator
from app.schemas import KbHit, Ticket, TicketCreated, TicketStatusOut
from tests.conftest import REVIEWER

client = TestClient(app)
TOKEN = "f" * 64  # fictional
BEARER = {"Authorization": f"Bearer {TOKEN}"}
TICKET_ID = UUID("00000000-0000-4000-8000-0000000000a1")  # fictional
ROUTES = [("GET", "/agent/kb/search?q=returns"), ("POST", "/agent/tickets"),
          ("GET", f"/agent/tickets/{TICKET_ID}/status")]
NEW = {"name": "Rasa Testaitė", "email": "rasa.test@example.lt", "message": "[test] My lamp arrived broken."}


@pytest.fixture
def agent(app_settings):
    """The token configured, and every lookup a fake: auth must refuse before a real one is touched."""
    app_settings["agent_api_token"] = TOKEN
    app.dependency_overrides[get_pool] = lambda: object()
    app.dependency_overrides[get_backends] = lambda: object()
    calls: dict[str, list] = {"create": [], "search": [], "status": []}

    def create(ticket: Ticket) -> TicketCreated:
        calls["create"].append(ticket)
        return TicketCreated(id=TICKET_ID, status="pending_review", route="local", escalation_reason=None)

    def search(query: str, k: int) -> list[KbHit]:
        calls["search"].append((query, k))
        return [KbHit(title="Returns and refunds", snippet="You can return an item within 30 days.", distance=0.31)]

    def status(ticket_id: UUID) -> TicketStatusOut:
        calls["status"].append(ticket_id)
        if ticket_id != TICKET_ID:
            raise tickets.TicketNotFound(ticket_id)
        return TicketStatusOut(id=ticket_id, status="escalated", route="human", escalation_reason="sensitive",
                               created_at=datetime(2026, 12, 21, 9, 0, tzinfo=UTC))

    app.dependency_overrides[get_ticket_creator] = lambda: create
    app.dependency_overrides[get_kb_search] = lambda: search
    app.dependency_overrides[get_status_lookup] = lambda: status
    return calls


def call(method, path, **kwargs):
    return client.request(method, path, json=NEW if method == "POST" else None, **kwargs)


@pytest.mark.parametrize(("method", "path"), ROUTES)
def test_each_route_needs_the_agent_token_and_not_the_review_password(agent, method, path):
    for kwargs in ({}, {"headers": {"Authorization": "Bearer wrong"}}, {"auth": REVIEWER}):
        response = call(method, path, **kwargs)
        assert response.status_code == 401, kwargs
        assert response.headers["www-authenticate"] == "Bearer"
    assert agent == {"create": [], "search": [], "status": []}  # refused before any lookup


@pytest.mark.parametrize(("method", "path"), ROUTES)
def test_without_a_configured_token_the_routes_are_closed(app_settings, method, path):
    assert call(method, path, headers=BEARER).status_code == 503


def test_the_agent_token_opens_no_reviewer_route(agent):
    assert client.get("/tickets", headers=BEARER).status_code == 401
    assert client.get("/review", headers=BEARER).status_code == 401


def test_search_returns_titles_and_snippets(agent):
    response = client.get("/agent/kb/search", params={"q": "how do I return a lamp", "k": 2}, headers=BEARER)
    assert response.status_code == 200
    assert response.json() == [{"title": "Returns and refunds", "snippet": "You can return an item within 30 days.",
                                "distance": 0.31}]
    assert agent["search"] == [("how do I return a lamp", 2)]


@pytest.mark.parametrize("params", [{"q": "x"}, {"q": "returns", "k": 0}, {"q": "returns", "k": 6}, {}])
def test_search_limits(agent, params):
    assert client.get("/agent/kb/search", params=params, headers=BEARER).status_code == 422


def test_a_failed_search_is_503_without_the_cause(agent, caplog):
    def broken(query, k):
        raise ConnectionError("embed.internal refused")

    app.dependency_overrides[get_kb_search] = lambda: broken
    response = client.get("/agent/kb/search", params={"q": "returns"}, headers=BEARER)
    assert response.status_code == 503 and "embed.internal" not in response.text + caplog.text


def test_a_new_ticket_goes_through_the_pipeline_and_the_log_has_no_text(agent, caplog):
    response = client.post("/agent/tickets", json=NEW, headers=BEARER)
    assert response.status_code == 201
    assert response.json() == {"id": str(TICKET_ID), "status": "pending_review", "route": "local",
                               "escalation_reason": None}
    assert agent["create"] == [Ticket(customer_name=NEW["name"], customer_email=NEW["email"], message=NEW["message"])]
    assert not any(value in caplog.text for value in NEW.values())


def test_status_shows_no_customer_data(agent):
    response = client.get(f"/agent/tickets/{TICKET_ID}/status", headers=BEARER)
    assert response.status_code == 200
    assert response.json() == {"id": str(TICKET_ID), "status": "escalated", "route": "human",
                               "escalation_reason": "sensitive", "created_at": "2026-12-21T09:00:00Z"}
    other = UUID("00000000-0000-4000-8000-0000000000a2")
    assert client.get(f"/agent/tickets/{other}/status", headers=BEARER).status_code == 404
