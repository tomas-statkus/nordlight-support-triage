"""FastAPI app and routes.

Routes that later Parts build return 501 Not Implemented, never fake data.
Before any route that shows or changes customer data is implemented, it gets reviewer
authentication (Part E); /privacy/erase also gets a confirmation step and an audit record (Part O).
"""

import logging
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from typing import Annotated, NoReturn
from uuid import UUID

import psycopg
from fastapi import Depends, FastAPI, HTTPException
from fastapi.responses import HTMLResponse

from app import db
from app.config import Settings, get_settings
from app.db.migrate import migrate_url
from app.llm.prompts import load_prompts
from app.schemas import ComponentStatus, Health, Review, Ticket, TicketStatus

logger = logging.getLogger(__name__)


@asynccontextmanager
async def lifespan(api: FastAPI) -> AsyncIterator[None]:
    """Loads the prompts and applies pending migrations before serving. If either fails, start-up
    fails: serving with an unevaluated classify prompt or the wrong schema is worse than a
    container that restarts until someone looks."""
    api.state.prompts = load_prompts()  # raises PromptChanged unless classify.txt is v3
    url = get_settings().database_url
    if url is not None:
        applied = migrate_url(url.get_secret_value())
        logger.info("Migrations: %d applied %s", len(applied), applied)
    yield


app = FastAPI(title="Nordlight support service", version="0.1.0", lifespan=lifespan)

NOT_IMPLEMENTED = {501: {"description": "Not implemented yet"}}


def not_implemented(part: str) -> NoReturn:
    raise HTTPException(status_code=501, detail=f"Not implemented yet (Part {part})")


def database_status(settings: Settings) -> ComponentStatus:
    if settings.database_url is None:
        return "not_configured"
    try:
        db.check(settings.database_url.get_secret_value())
    except psycopg.Error as error:
        # The type only: a driver message can include the host and user name.
        logger.warning("Database check failed: %s", type(error).__name__)
        return "error"
    return "ok"


@app.get("/health")
def health(settings: Annotated[Settings, Depends(get_settings)]) -> Health:
    """Status of the app, the database and the model backend. Always 200: a liveness
    probe must not restart the app because a dependency is down; the body says which."""
    return Health(app="ok", database=database_status(settings), model_backend="not_configured")


@app.post("/tickets", responses=NOT_IMPLEMENTED)
def create_ticket(ticket: Ticket) -> None:
    """Runs the whole pipeline on a new ticket and stores the result."""
    not_implemented("E")


@app.get("/tickets", responses=NOT_IMPLEMENTED)
def list_tickets(status: TicketStatus | None = None) -> None:
    """Lists tickets, filtered by status (for example pending_review)."""
    not_implemented("E")


@app.get("/tickets/{ticket_id}", responses=NOT_IMPLEMENTED)
def get_ticket(ticket_id: UUID) -> None:
    """One ticket with labels, route, articles, draft and its messages."""
    not_implemented("E")


@app.post("/tickets/{ticket_id}/review", responses=NOT_IMPLEMENTED)
def review_ticket(ticket_id: UUID, review: Review) -> None:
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
