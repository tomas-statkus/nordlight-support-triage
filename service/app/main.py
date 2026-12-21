"""FastAPI app and routes.

Routes that later Parts build return 501 Not Implemented, never fake data.
Every route that shows or changes customer data needs the reviewer password (app/auth.py), even the
501 placeholders; /privacy/erase also gets a confirmation step and an audit record (Part O).
/chat (Part M) and /inbound/email (Part N, signed webhook) are the public intake routes. Email replies
are sent only from the reviewer's routes (app/outbound.py).

Routes are plain `def`, not `async def`: psycopg and the model clients are synchronous, and FastAPI
runs sync routes in a thread pool, so a slow model call doesn't block the event loop.
"""

import logging
import time
from collections.abc import AsyncIterator, Callable
from contextlib import asynccontextmanager
from dataclasses import asdict
from pathlib import Path
from typing import Annotated, Literal, NoReturn
from uuid import UUID

import httpx
import psycopg
from fastapi import BackgroundTasks, Depends, FastAPI, Form, HTTPException, Query, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import HTMLResponse, JSONResponse, RedirectResponse
from fastapi.templating import Jinja2Templates
from psycopg_pool import ConnectionPool
from pydantic import ValidationError

from app import alerts, db, log, notify, outbound, reasons, retention, stats, theme, tickets
from app.auth import SECURITY_HEADERS, Agent, Reviewer, check_csrf, csrf_token
from app.channels import chat
from app.channels import email as email_channel
from app.config import Settings, get_settings
from app.db.migrate import migrate_url
from app.kb import RetrievedArticle, retrieve_articles
from app.llm import BackendNotConfigured, Backends, make_backends
from app.llm.prompts import load_prompts
from app.pipeline import claims
from app.pipeline.triage import KB_COLLECTION, TOP_K, process
from app.ratelimit import RateLimiter, client_ip
from app.schemas import (
    AgentTicket,
    ChatAnswer,
    ChatEmail,
    ChatEmailSaved,
    ChatMessage,
    ChatWarm,
    ComponentStatus,
    EmailReceived,
    Health,
    KbHit,
    Review,
    Ticket,
    TicketCreated,
    TicketOut,
    TicketStatus,
    TicketStatusOut,
)

log.configure()  # at import: uvicorn imports this module before the lifespan's first log line
logger = logging.getLogger(__name__)

templates = Jinja2Templates(directory=Path(__file__).parent / "templates")  # autoescapes HTML
templates.env.filters["reason_label"] = reasons.label  # {{ code | reason_label }} (Part O PR 3)
templates.env.globals["font_faces"] = theme.FONT_FACES  # the site's fonts, inlined (app/theme.py)


@asynccontextmanager
async def lifespan(api: FastAPI) -> AsyncIterator[None]:
    """Loads the prompts and applies pending migrations before serving. If either fails, start-up
    fails: serving with an unevaluated classify prompt or the wrong schema is worse than a
    container that restarts until someone looks. Then opens the connection pool and builds the
    model backends; a missing setting leaves that part unconfigured (503 on the routes needing it)."""
    settings = get_settings()
    api.state.prompts = load_prompts()  # raises PromptChanged unless classify.txt is v3
    api.state.pool = None
    if settings.database_url is not None:
        url = settings.database_url.get_secret_value()
        applied = migrate_url(url)
        logger.info("Migrations: %d applied %s", len(applied), applied)
        api.state.pool = db.make_pool(url)
        api.state.pool.open()
        retention.purge_if_due(api.state.pool)  # Part M2: a daily wake-up (retention.yml) lands here
    alerts.configure(
        api.state.pool, settings.alert_to,
        settings.resend_api_key.get_secret_value() if settings.resend_api_key else None,
        settings.formspree_form, settings.monthly_limit_usd,
    )
    alerts.daily_checks_if_due()  # Part O PR 3: the daily wake-up runs the alert checks too
    try:
        api.state.backends = make_backends(settings, api.state.prompts)
    except BackendNotConfigured as error:
        logger.warning("Model backends not configured: %s", error)
        api.state.backends = None
    try:
        yield
    finally:
        alerts.reset()
        if api.state.pool is not None:
            api.state.pool.close()


def docs_urls(settings: Settings) -> dict[str, None]:
    """FastAPI's docs routes as constructor arguments: the defaults, or none of them (EXPOSE_DOCS=false)."""
    if settings.expose_docs:
        return {}
    return {"docs_url": None, "redoc_url": None, "openapi_url": None}


app = FastAPI(title="Nordlight support service", version="0.2.0", lifespan=lifespan, **docs_urls(get_settings()))


@app.exception_handler(Exception)
async def unhandled_error(request: Request, error: Exception) -> JSONResponse:
    """Part O PR 3: an unhandled error alerts with its type and route, never the request's content; the
    client gets a plain 500 as before. Starlette re-raises after this, so uvicorn still logs the traceback."""
    route = request.scope.get("route")
    alerts.alert("app_error", {"error": type(error).__name__, "method": request.method,
                               "route": getattr(route, "path", "unmatched")})
    return JSONResponse({"detail": "Internal Server Error"}, status_code=500)


@app.middleware("http")
async def security_headers(request: Request, call_next):
    response = await call_next(request)
    response.headers.update(SECURITY_HEADERS)
    return response


# The website chat (Part M2) is called from taskwirehq.com's pages, a different origin. CORS lets those
# pages read the responses; every other site's pages are refused by the browser. No credentials: the
# reviewer's Basic auth is never sent cross-origin, so the review routes stay same-origin only.
CHAT_ORIGINS = ("https://taskwirehq.com", "https://www.taskwirehq.com")


def chat_origins(settings: Settings) -> list[str]:
    preview = [settings.chat_preview_origin] if settings.chat_preview_origin else []
    return [*CHAT_ORIGINS, *preview]


# Added last, so it runs first: a preflight is answered before anything else.
app.add_middleware(
    CORSMiddleware,
    allow_origins=chat_origins(get_settings()),
    allow_methods=["POST"],
    allow_headers=["Content-Type"],
    allow_credentials=False,
    max_age=600,
)


NOT_IMPLEMENTED = {501: {"description": "Not implemented yet"}}


def not_implemented(part: str) -> NoReturn:
    raise HTTPException(status_code=501, detail=f"Not implemented yet (Part {part})")


# -- dependencies (tests replace them through app.dependency_overrides) -------------------------


def get_pool(request: Request) -> ConnectionPool:
    pool = getattr(request.app.state, "pool", None)
    if pool is None:
        raise HTTPException(status_code=503, detail="Database not configured (DATABASE_URL)")
    return pool


def get_backends(request: Request) -> Backends:
    backends = getattr(request.app.state, "backends", None)
    if backends is None:
        raise HTTPException(status_code=503, detail="Model backends not configured (MODEL_BACKEND)")
    return backends


def get_mail_transport() -> httpx.BaseTransport | None:
    """None: the real network. Tests replace it with a fake Resend."""
    return None


Pool = Annotated[ConnectionPool, Depends(get_pool)]
SettingsDep = Annotated[Settings, Depends(get_settings)]
MailTransport = Annotated[httpx.BaseTransport | None, Depends(get_mail_transport)]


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
def health(request: Request, settings: SettingsDep) -> Health:
    """Status of the app, the database and the model backend. Always 200: a liveness
    probe must not restart the app because a dependency is down; the body says which.
    Public, and it says nothing about tickets.

    Part M2: also runs the chat retention purge, at most once an hour (app/retention.py). The readiness
    probe calls this every 10 s while a replica runs, so a running api purges hourly; a scaled-to-zero
    one is woken daily by .github/workflows/retention.yml, and start-up purges."""
    pool = getattr(request.app.state, "pool", None)
    if pool is not None:
        retention.purge_if_due(pool)
        alerts.daily_checks_if_due()  # Part O PR 3: claim-check fail-safes and the spend estimate (app/alerts.py)
    backends = getattr(request.app.state, "backends", None)
    return Health(
        app="ok",
        database=database_status(settings),
        model_backend="ok" if backends is not None else "not_configured",
    )


# -- tickets ------------------------------------------------------------------------------------


@app.post("/tickets", status_code=201)
def create_ticket(
    ticket: Ticket, reviewer: Reviewer, pool: Pool, backends: Annotated[Backends, Depends(get_backends)]
) -> TicketCreated:
    """Runs the whole pipeline on a new ticket and stores it as pending_review or escalated.
    Sends nothing to the customer."""
    return _create_ticket(ticket, pool, backends)


def _create_ticket(ticket: Ticket, pool: ConnectionPool, backends: Backends) -> TicketCreated:
    """POST /tickets and POST /agent/tickets: the whole pipeline, then the stored ticket."""

    def retrieve(query: str, vector: list[float]) -> list[RetrievedArticle]:
        # A connection per step, not one held through the model calls (they take seconds).
        with pool.connection() as conn:
            return retrieve_articles(conn, KB_COLLECTION, vector, TOP_K, query=query)

    triaged = process(ticket, backends, retrieve)
    with pool.connection() as conn:
        ticket_id = tickets.insert_ticket(conn, ticket, triaged)
    # IDs, route, status and reason only: never the ticket's text, name or email (app/log.py).
    logger.info(
        "ticket %s: route=%s status=%s reason=%s", ticket_id, triaged.route, triaged.status, triaged.escalation_reason
    )
    if triaged.claim_check is not None:
        logger.info("claim check ticket %s: %s", ticket_id, triaged.claim_check.log_fields())
    return TicketCreated(
        id=ticket_id, status=triaged.status, route=triaged.route,
        escalation_reason=reasons.split(triaged.escalation_reason)[0],
    )


# -- the agent routes (Part Q): for mcp_server/ and agent/, with the agent token only ---------------------------


def get_ticket_creator(
    pool: Pool, backends: Annotated[Backends, Depends(get_backends)]
) -> Callable[[Ticket], TicketCreated]:
    return lambda ticket: _create_ticket(ticket, pool, backends)


def get_kb_search(pool: Pool, backends: Annotated[Backends, Depends(get_backends)]) -> Callable[[str, int], list[KbHit]]:
    def search(query: str, k: int) -> list[KbHit]:
        vector = backends.embedder.embed([query]).vectors[0]  # bge-m3 in the embed container: never a cloud call
        with pool.connection() as conn:
            found = retrieve_articles(conn, KB_COLLECTION, vector, k, query=query)
        return [KbHit(title=a.title, snippet=" ".join(a.body.split())[:SNIPPET_CHARS], distance=round(a.distance, 4))
                for a in found]

    return search


def get_status_lookup(pool: Pool) -> Callable[[UUID], TicketStatusOut]:
    def lookup(ticket_id: UUID) -> TicketStatusOut:
        with pool.connection() as conn:
            return TicketStatusOut.model_validate(tickets.ticket_status(conn, ticket_id))

    return lookup


SNIPPET_CHARS = 400


@app.get("/agent/kb/search", dependencies=[Agent], responses={503: {"description": "Search unavailable"}})
def agent_kb_search(
    search: Annotated[Callable[[str, int], list[KbHit]], Depends(get_kb_search)],
    q: Annotated[str, Query(min_length=2, max_length=500)],
    k: Annotated[int, Query(ge=1, le=5)] = 3,
) -> list[KbHit]:
    """The k best knowledge-base articles for a question (the nordlight collection, as POST /tickets)."""
    try:
        hits = search(q, k)
    except Exception as error:  # noqa: BLE001  the type only, as in the pipeline: a message can name the host
        logger.warning("agent kb search failed: %s", type(error).__name__)
        raise HTTPException(status_code=503, detail="Knowledge-base search is unavailable") from None
    logger.info("agent kb search: k=%d hits=%d", k, len(hits))  # never the query
    return hits


@app.post("/agent/tickets", status_code=201, dependencies=[Agent])
def agent_create_ticket(
    body: AgentTicket, create: Annotated[Callable[[Ticket], TicketCreated], Depends(get_ticket_creator)]
) -> TicketCreated:
    """A new ticket through the whole pipeline, as POST /tickets: a person reviews it before anything is sent."""
    created = create(Ticket(customer_name=body.name, customer_email=body.email, message=body.message))
    logger.info("agent ticket %s: status=%s", created.id, created.status)
    return created


@app.get("/agent/tickets/{ticket_id}/status", dependencies=[Agent], responses={404: {"description": "No such ticket"}})
def agent_ticket_status(
    ticket_id: UUID, lookup: Annotated[Callable[[UUID], TicketStatusOut], Depends(get_status_lookup)]
) -> TicketStatusOut:
    """A ticket's status, route and escalation reason: nothing the customer wrote."""
    try:
        return lookup(ticket_id)
    except tickets.TicketNotFound:
        raise HTTPException(status_code=404, detail="No such ticket") from None


@app.get("/tickets")
def list_tickets(reviewer: Reviewer, pool: Pool, status: TicketStatus | None = None) -> list[TicketOut]:
    """Lists tickets, oldest first, optionally filtered by status (for example pending_review)."""
    with pool.connection() as conn:
        rows = tickets.list_tickets(conn, [status] if status else None)
    return [TicketOut.model_validate(row) for row in rows]


def _get(pool: ConnectionPool, ticket_id: UUID) -> TicketOut:
    with pool.connection() as conn:
        try:
            return TicketOut.model_validate(tickets.get_ticket(conn, ticket_id))
        except tickets.TicketNotFound:
            raise HTTPException(status_code=404, detail="No such ticket") from None


@app.get("/tickets/{ticket_id}", responses={404: {"description": "No such ticket"}})
def get_ticket(ticket_id: UUID, reviewer: Reviewer, pool: Pool) -> TicketOut:
    """One ticket with labels, route, retrieved articles, draft and its reviews."""
    return _get(pool, ticket_id)


REVIEW_ERRORS = {
    404: {"description": "No such ticket"},
    409: {"description": "Already reviewed, no draft to approve, or an email reply that needs a second look"},
    503: {"description": "An email ticket, and sending isn't configured"},
}


def _review(
    pool: ConnectionPool, ticket_id: UUID, review: Review, reviewer: str, settings: Settings,
    transport: httpx.BaseTransport | None,
) -> None:
    """Stores the decision and, for an approved or edited email ticket, sends the reply. A failed send
    isn't an error here: the decision stands and the review page lists the reply with a Retry button."""
    with pool.connection() as conn:
        try:
            send_id = outbound.review(conn, ticket_id, review, reviewer, settings.resend_api_key is not None)
        except tickets.TicketNotFound:
            raise HTTPException(status_code=404, detail="No such ticket") from None
        except tickets.ReviewConflict as conflict:
            raise HTTPException(status_code=409, detail=str(conflict)) from None
        except tickets.InvalidReview as invalid:
            raise HTTPException(status_code=422, detail=str(invalid)) from None
        except outbound.SendingNotConfigured:
            raise HTTPException(status_code=503, detail="Sending is not configured (RESEND_API_KEY)") from None
    if send_id is not None:  # the review is committed: the connection block above has ended
        outbound.deliver(pool, send_id, settings.resend_api_key.get_secret_value(), transport)


@app.post("/tickets/{ticket_id}/review", responses=REVIEW_ERRORS)
def review_ticket(
    ticket_id: UUID, review: Review, reviewer: Reviewer, pool: Pool, settings: SettingsDep, transport: MailTransport
) -> TicketOut:
    """Approve, edit or reject, with the final reply. On an email ticket, approve and edit also send the
    reply (see `sends` in the answer); on any other ticket the decision is only stored."""
    _review(pool, ticket_id, review, reviewer, settings, transport)
    return _get(pool, ticket_id)


# -- review page ----------------------------------------------------------------------------------


@app.get("/review", response_class=HTMLResponse)
def review_page(request: Request, reviewer: Reviewer, pool: Pool, settings: SettingsDep) -> HTMLResponse:
    """The review queue: pending and escalated tickets, oldest first, each with its own form."""
    with pool.connection() as conn:
        rows = [TicketOut.model_validate(r) for r in tickets.list_tickets(conn, list(tickets.REVIEWABLE))]
        unsent, sent = outbound.unsent(conn), outbound.recently_sent(conn)
    ids = {t.id for t in rows} | {s["ticket_id"] for s in unsent}
    context = {
        "tickets": rows,
        "tokens": {ticket_id: csrf_token(settings, reviewer, ticket_id) for ticket_id in ids},
        "reviewer": reviewer,
        "problems": {t.id: outbound.send_problems(t.draft) for t in rows},
        "claims_blocked": {t.id: claims.blocks_sending(t.claim_check) for t in rows},
        "claim_status": {t.id: claims.review_status(t.claim_check) for t in rows},
        "latest": {t.id: max((m.id for m in t.messages if m.direction == "in"), default=None) for t in rows},
        "unsent": unsent,
        "sent": sent,
    }
    return templates.TemplateResponse(request, "review.html", context)


@app.post("/review/{ticket_id}", response_class=RedirectResponse, status_code=303, responses=REVIEW_ERRORS)
def review_form(
    request: Request,
    ticket_id: UUID,
    reviewer: Reviewer,
    pool: Pool,
    settings: SettingsDep,
    transport: MailTransport,
    decision: Annotated[Literal["approve", "edit", "reject"], Form()],
    final_reply: Annotated[str, Form()] = "",
    csrf_token: Annotated[str, Form()] = "",  # missing: refused by check_csrf with 403, like a wrong one
    send_flagged: Annotated[bool, Form()] = False,
    send_anyway: Annotated[bool, Form()] = False,
    last_message_id: Annotated[int | None, Form()] = None,
) -> RedirectResponse:
    """The review page's form. The textarea is posted with every button; only Edit uses it."""
    check_csrf(request, settings, reviewer, ticket_id, csrf_token)
    try:
        review = Review(
            decision=decision, final_reply=final_reply if decision == "edit" else None,
            send_flagged=send_flagged, send_anyway=send_anyway, last_message_id=last_message_id,
        )
    except ValidationError:
        raise HTTPException(status_code=422, detail="An edit needs a reply") from None
    _review(pool, ticket_id, review, reviewer, settings, transport)
    return RedirectResponse("/review", status_code=303)  # post/redirect/get: a reload doesn't resubmit


@app.post(
    "/review/{ticket_id}/retry-send", response_class=RedirectResponse, status_code=303, responses=REVIEW_ERRORS
)
def retry_send(
    request: Request,
    ticket_id: UUID,
    reviewer: Reviewer,
    pool: Pool,
    settings: SettingsDep,
    transport: MailTransport,
    send_id: Annotated[UUID, Form()],
    checked: Annotated[Literal["not_sent", "was_sent"] | None, Form()] = None,
    csrf_token: Annotated[str, Form()] = "",
) -> RedirectResponse:
    """Sends an approved email reply again after a failure (Part N), with the payload that was approved.
    `checked` is what the reviewer saw in Resend's dashboard when the first result was unclear."""
    check_csrf(request, settings, reviewer, ticket_id, csrf_token)
    if settings.resend_api_key is None:
        raise HTTPException(status_code=503, detail="Sending is not configured (RESEND_API_KEY)")
    with pool.connection() as conn:
        try:
            due = outbound.prepare_retry(conn, ticket_id, send_id, checked)
        except tickets.TicketNotFound:
            raise HTTPException(status_code=404, detail="No such reply") from None
        except tickets.ReviewConflict as conflict:
            raise HTTPException(status_code=409, detail=str(conflict)) from None
    if due:
        outbound.deliver(pool, send_id, settings.resend_api_key.get_secret_value(), transport)
    return RedirectResponse("/review", status_code=303)


# -- the website chat (Part M2) ---------------------------------------------------------------------
#
# Bill protection, in the order a request meets it: CORS (browsers on other sites), the Origin check
# below (a script that sends no Origin; easy to fake, but free), the per-IP rate limit
# (app/ratelimit.py), 10 messages per conversation and 1,000 characters per message, and the daily cost
# cap (app/cost.py). If bots get past these, Cloudflare Turnstile on the first message is the next step.

limiter = RateLimiter()


def chat_origin(request: Request, settings: SettingsDep) -> None:
    """403 unless the request comes from one of the chat's pages. CORS alone only stops browsers."""
    if request.headers.get("origin") not in chat_origins(settings):
        raise HTTPException(status_code=403, detail="Origin not allowed")


def rate_limit(bucket: str):
    def check(request: Request) -> None:
        if not limiter.allow(bucket, client_ip(request)):
            raise HTTPException(status_code=429, detail="Too many requests: try again later")

    return check


CHAT_ERRORS = {
    403: {"description": "Not from an allowed origin"},
    404: {"description": "Unknown conversation: start a new one"},
    429: {"description": "Rate limit"},
}


@app.post("/chat", responses=CHAT_ERRORS, dependencies=[Depends(chat_origin), Depends(rate_limit("chat"))])
def chat_message(
    message: ChatMessage, pool: Pool, backends: Annotated[Backends, Depends(get_backends)], settings: SettingsDep,
    background: BackgroundTasks,
) -> ChatAnswer:
    """A visitor's message on taskwirehq.com. Public. A grounded answer is shown at once; anything
    else gets the holding text, the booking link and a ticket for /review (app/channels/chat.py)."""
    try:
        reply = chat.respond(
            pool, backends, message.message, message.page_language, message.conversation_id,
            settings.chat_daily_cap_eur, settings.claim_check_chat_mode, background,
        )
    except chat.UnknownConversation:
        raise HTTPException(status_code=404, detail="Unknown conversation") from None
    return ChatAnswer(**asdict(reply))


@app.post(
    "/chat/warm",
    responses={
        403: CHAT_ERRORS[403],
        429: CHAT_ERRORS[429],
        503: {"model": ChatWarm, "description": "Not ready: the widget offers email"},
    },
    dependencies=[Depends(chat_origin), Depends(rate_limit("chat_warm"))],
)
def chat_warm(pool: Pool, backends: Annotated[Backends, Depends(get_backends)]) -> JSONResponse:
    """Called when a visitor opens the widget, which shows "Connecting…" until this returns. Wakes the
    api (this request), the embed app and bge-m3, and checks the database. Public and free of model
    cost. A fully cold start takes over a minute (README, Part M2 measurements)."""
    ready = chat.warm(pool, backends)
    return JSONResponse(ChatWarm(ready=ready).model_dump(), status_code=200 if ready else 503)


@app.post(
    "/chat/email",
    responses=CHAT_ERRORS,
    dependencies=[Depends(chat_origin), Depends(rate_limit("chat_email"))],
)
def chat_email(
    body: ChatEmail, request: Request, pool: Pool, settings: SettingsDep, background: BackgroundTasks
) -> ChatEmailSaved:
    """The visitor's email, so Tomas can follow up an escalated conversation, and a notice to Tomas
    (app/notify.py) sent after the response. Public: the conversation id, a uuid only that page has,
    is the permission."""
    try:
        follow_up = chat.leave_email(pool, body.conversation_id, body.email)
    except chat.UnknownConversation:
        raise HTTPException(status_code=404, detail="Unknown conversation") from None
    if follow_up is None:
        return ChatEmailSaved(ticket=None, language=None, reason=None, notified=False)
    notified = settings.formspree_form not in (None, "off")
    if notified:
        review_url = f"https://{request.url.hostname}/review#t-{follow_up.ticket_id}"
        fields = notify.notice(follow_up.ticket_id, follow_up.language, follow_up.reason, review_url)
        background.add_task(notify.send_notice, settings.formspree_form, fields)
    return ChatEmailSaved(
        ticket=follow_up.ticket_id, language=follow_up.language, reason=follow_up.reason, notified=notified
    )


# -- inbound email (Part N) -----------------------------------------------------------------------------


async def signed_email(request: Request, settings: SettingsDep) -> tuple[bytes, email_channel.Envelope]:
    """The raw email and its envelope, if the worker signed them. The one async function here: reading
    the body as it arrives is how a request over the cap is refused without holding it in memory.
    An unsigned or stale request gets 401 before its body is read."""
    if settings.inbound_hmac_secret is None:
        raise HTTPException(status_code=503, detail="Inbound email is not configured (INBOUND_HMAC_SECRET)")
    headers = request.headers
    given, timestamp = headers.get("x-inbound-signature", ""), headers.get("x-inbound-timestamp", "")
    try:
        if not given:
            raise email_channel.BadSignature("no signature")
        email_channel.check_timestamp(timestamp, time.time())
        raw = bytearray()
        async for chunk in request.stream():
            raw += chunk
            if len(raw) > email_channel.MAX_BYTES:
                raise HTTPException(status_code=413, detail="Email too large")
        envelope = email_channel.verify(
            settings.inbound_hmac_secret.get_secret_value(), given, timestamp, headers.get("x-inbound-from", ""),
            headers.get("x-inbound-to", ""), headers.get("x-inbound-truncated", ""), bytes(raw),
        )
    except email_channel.BadSignature as error:
        logger.warning("inbound email refused: %s", error)
        raise HTTPException(status_code=401, detail="Not signed, or signed too long ago") from None
    return bytes(raw), envelope


INBOUND_ERRORS = {
    401: {"description": "Missing, wrong or stale signature"},
    413: {"description": "Over 1 MiB: the worker cuts emails at that size"},
}


# `signed` comes first: FastAPI resolves dependencies in order, so the signature is checked before the
# pool and the models are looked up.
@app.post("/inbound/email", responses=INBOUND_ERRORS)
def inbound_email(
    signed: Annotated[tuple[bytes, email_channel.Envelope], Depends(signed_email)],
    pool: Pool,
    backends: Annotated[Backends, Depends(get_backends)],
) -> EmailReceived:
    """An email to support@taskwirehq.com, as raw MIME, from infra/email-worker. Becomes a ticket with a
    draft, joins the ticket it replies to, or is ignored. Sends nothing (app/channels/email.py)."""
    raw, envelope = signed
    received = email_channel.receive(pool, backends, raw, envelope)
    return EmailReceived(outcome=received.outcome, ticket=received.ticket_id, reason=received.reason)


# -- later Parts ----------------------------------------------------------------------------------


@app.get("/stats", response_class=HTMLResponse)
def stats_page(
    request: Request, reviewer: Reviewer, pool: Pool, settings: SettingsDep,
    all_traffic: Annotated[bool, Query(alias="all")] = False,
) -> HTMLResponse:
    """The numbers page (Part O PR 3, app/stats.py): the last 30 days by prompt version. Real traffic unless
    ?all=1."""
    test_emails = tuple(e for e in [settings.alert_to, *(settings.stats_test_emails or "").split(",")] if e)
    with pool.connection() as conn:
        context = stats.compute(conn, real_only=not all_traffic, test_emails=test_emails, real_since=settings.stats_real_since)
    return templates.TemplateResponse(request, "stats.html", {**context, "reviewer": reviewer, "share": stats.share})


@app.post("/privacy/erase", responses=NOT_IMPLEMENTED)
def privacy_erase(reviewer: Reviewer) -> None:
    """Deletes everything stored for one email address."""
    not_implemented("O")
