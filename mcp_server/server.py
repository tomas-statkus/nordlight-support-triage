"""Part Q: an MCP server for the Nordlight support API, for Claude Code, Claude Desktop or agent/run.py.

Three tools, each one call to the API's /agent/ routes (service/app/main.py) with the agent token:
- search_knowledge_base(query, k): the k best help articles, titles and snippets;
- create_ticket(name, email, message): a new ticket through the whole pipeline; a person reviews it before
  anything reaches the customer;
- get_ticket_status(ticket_id): status, route and escalation reason, no customer data.

Settings, from the environment:
- NORDLIGHT_AGENT_TOKEN: the API's AGENT_API_TOKEN (required; never logged or returned);
- NORDLIGHT_API_URL: default http://127.0.0.1:8000, the local Compose stack. create_ticket refuses any other
  host, so it never opens a ticket in production; production has no agent token anyway (503).

Every ticket opened here is test traffic: its message is prefixed with "[test] " if it doesn't start with it,
so /stats leaves it out.

Run: `python mcp_server/server.py` (stdio). Logs go to stderr, since stdout carries the protocol. The folder is
mcp_server/, not mcp/: a local mcp/ on the import path would hide the SDK's own `mcp` package.
"""

import logging
import os
import sys
from typing import Any
from urllib.parse import urlsplit
from uuid import UUID

import httpx
from mcp.server.mcpserver import MCPServer
from mcp.server.mcpserver.exceptions import ToolError

logger = logging.getLogger("nordlight_mcp")

DEFAULT_API_URL = "http://127.0.0.1:8000"
LOCAL_HOSTS = frozenset({"127.0.0.1", "localhost", "::1"})
TEST_PREFIX = "[test] "
TIMEOUT_S = 180.0  # a new ticket runs the whole pipeline: a cold local model can take a minute or more


def is_local(api_url: str) -> bool:
    return (urlsplit(api_url).hostname or "") in LOCAL_HOSTS


def as_test(message: str) -> str:
    return message if message.lstrip().lower().startswith("[test]") else TEST_PREFIX + message


def make_server(api_url: str, token: str | None, transport: httpx.BaseTransport | None = None) -> MCPServer:
    """The server and its three tools. `transport` is for tests (httpx.MockTransport)."""
    server = MCPServer(
        "nordlight-support",
        instructions=(
            "Tools for Nordlight Home's customer support API. Search the help articles before answering a "
            "customer question. Open a ticket only when the articles don't answer it or the customer asks for a "
            "person; a person reviews every ticket before anything is sent. Never invent ticket ids."
        ),
    )

    def request(method: str, path: str, **kwargs: Any) -> Any:
        if not token:
            raise ToolError("NORDLIGHT_AGENT_TOKEN is not set: add the API's AGENT_API_TOKEN to this server's env")
        try:
            with httpx.Client(base_url=api_url, timeout=TIMEOUT_S, transport=transport) as client:
                response = client.request(method, path, headers={"Authorization": f"Bearer {token}"}, **kwargs)
        except httpx.HTTPError as error:
            logger.warning("%s %s: %s", method, path.split("?")[0], type(error).__name__)
            raise ToolError(f"The support API at {api_url} is not reachable ({type(error).__name__})") from None
        logger.info("%s %s: HTTP %d", method, path.split("?")[0], response.status_code)  # never a body
        if response.status_code == 401:
            raise ToolError("The support API refused the agent token (check NORDLIGHT_AGENT_TOKEN)")
        if response.status_code == 404:
            raise ToolError("No ticket with that id")
        if response.status_code == 422:
            fields = [".".join(str(p) for p in e.get("loc", [])[1:]) for e in _detail(response)]
            raise ToolError(f"Invalid arguments: {', '.join(fields) or 'see the tool description'}")
        if response.status_code == 503:
            raise ToolError(f"The support API can't do this now: {_message(response)}")
        if response.is_error:
            raise ToolError(f"The support API answered HTTP {response.status_code}")
        return response.json()

    @server.tool()
    def search_knowledge_base(query: str, k: int = 3) -> dict[str, Any]:
        """Search Nordlight Home's help articles (delivery, returns, warranty, care, payment, ...).

        Returns the k best articles (1 to 5), best first: title, the start of the article, and a distance
        (0 is identical). Use it before answering a customer's question; quote only what the articles say."""
        # A dict, not a list: an MCPServer tool's list becomes one content block per item.
        return {"articles": request("GET", "/agent/kb/search", params={"q": query, "k": k})}

    @server.tool()
    def create_ticket(name: str, email: str, message: str) -> dict[str, Any]:
        """Open a support ticket for a customer: their name, email and message, in their words.

        The ticket goes through triage and a draft reply, then waits for a person's review: nothing is sent to
        the customer from here. Open one only when the help articles don't answer the question, or the customer
        asks for a person. Returns the ticket id, its status and route. Local API only."""
        if not is_local(api_url):
            raise ToolError(f"create_ticket only runs against a local API, not {urlsplit(api_url).hostname}")
        created = request("POST", "/agent/tickets", json={"name": name, "email": email, "message": as_test(message)})
        return {"id": created["id"], "status": created["status"], "route": created["route"]}

    @server.tool()
    def get_ticket_status(ticket_id: str) -> dict[str, Any]:
        """The status of a ticket by its id (a UUID): pending_review, escalated, approved, edited or rejected,
        with its route and, if escalated, the reason code. Shows nothing the customer wrote."""
        try:
            parsed = UUID(ticket_id)
        except ValueError:
            raise ToolError("A ticket id is a UUID, like 3f2c9a1e-...") from None
        return request("GET", f"/agent/tickets/{parsed}/status")

    return server


def _detail(response: httpx.Response) -> list[dict[str, Any]]:
    try:
        detail = response.json().get("detail")
    except ValueError:
        return []
    return detail if isinstance(detail, list) else []


def _message(response: httpx.Response) -> str:
    try:
        detail = response.json().get("detail")
    except ValueError:
        detail = None
    return detail if isinstance(detail, str) else "unavailable"


def main() -> None:
    logging.basicConfig(stream=sys.stderr, level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    api_url = os.environ.get("NORDLIGHT_API_URL", DEFAULT_API_URL).rstrip("/")
    logger.info("Nordlight MCP server for %s (%s)", api_url, "local" if is_local(api_url) else "not local: no tickets")
    make_server(api_url, os.environ.get("NORDLIGHT_AGENT_TOKEN")).run()


if __name__ == "__main__":
    main()
