"""FastAPI app and routes.

Routes that later Parts build return 501 Not Implemented, never fake data.
Before any route that shows or changes customer data is implemented, it gets reviewer
authentication (Part E); /privacy/erase also gets a confirmation step and an audit record (Part O).
"""

from typing import NoReturn

from fastapi import FastAPI, HTTPException
from fastapi.responses import HTMLResponse

from app.schemas import Health, Review, Ticket, TicketStatus

app = FastAPI(title="Nordlight support service", version="0.1.0")

NOT_IMPLEMENTED = {501: {"description": "Not implemented yet"}}


def not_implemented(part: str) -> NoReturn:
    raise HTTPException(status_code=501, detail=f"Not implemented yet (Part {part})")


@app.get("/health")
def health() -> Health:
    """Status of the app, the database and the model backend. Always 200: a liveness
    probe must not restart the app because a dependency is down; the body says which."""
    return Health(app="ok", database="not_configured", model_backend="not_configured")


@app.post("/tickets", responses=NOT_IMPLEMENTED)
def create_ticket(ticket: Ticket) -> None:
    """Runs the whole pipeline on a new ticket and stores the result."""
    not_implemented("E")


@app.get("/tickets", responses=NOT_IMPLEMENTED)
def list_tickets(status: TicketStatus | None = None) -> None:
    """Lists tickets, filtered by status (for example pending_review)."""
    not_implemented("E")


@app.get("/tickets/{ticket_id}", responses=NOT_IMPLEMENTED)
def get_ticket(ticket_id: str) -> None:
    """One ticket with labels, route, articles, draft and its messages."""
    not_implemented("E")


@app.post("/tickets/{ticket_id}/review", responses=NOT_IMPLEMENTED)
def review_ticket(ticket_id: str, review: Review) -> None:
    """Approve, edit or reject, with the final reply; approving an email ticket sends it (Part N)."""
    not_implemented("E")


@app.get("/review", response_class=HTMLResponse, responses=NOT_IMPLEMENTED)
def review_page() -> None:
    """The review page."""
    not_implemented("E")


@app.post("/chat", responses=NOT_IMPLEMENTED)
def chat() -> None:
    """A visitor's chat message."""
    not_implemented("M")


@app.post("/inbound/email", responses=NOT_IMPLEMENTED)
def inbound_email() -> None:
    """Signed webhook from the email worker. No body model on purpose: the signature
    is checked against the raw request bytes before anything is parsed."""
    not_implemented("N")


@app.get("/stats", response_class=HTMLResponse, responses=NOT_IMPLEMENTED)
def stats_page() -> None:
    """The numbers page."""
    not_implemented("O")


@app.post("/privacy/erase", responses=NOT_IMPLEMENTED)
def privacy_erase() -> None:
    """Deletes everything stored for one email address."""
    not_implemented("O")
