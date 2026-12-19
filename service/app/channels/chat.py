"""The website chat on taskwirehq.com (Part M2): POST /chat and POST /chat/email.

Each visitor message is answered on its own by answer() (app/pipeline/answer.py), the path Part I
evaluated; earlier turns are not sent to the model (README Known issues: multi-turn answers). A
grounded answer is shown straight away: Part I/M1's verdict was auto-send in en, lt and es, and
CLAUDE.md allows exactly this ("grounded FAQ chat answers on taskwirehq.com"). Anything else is
escalated: the visitor gets a fixed holding text, is asked for an email and offered the booking link,
and the conversation becomes one ticket for /review (later turns are added to its messages).

Storage (migrations/004_chat.sql): every turn is a chat_turns row, with the question redacted. An
escalated conversation's ticket keeps the raw text for the reviewer, as form tickets do.

No database connection is held during a model call: one connection before, one after.
"""

import logging
import threading
from collections.abc import Callable
from dataclasses import asdict, dataclass
from typing import Any, Literal, Protocol
from uuid import UUID

import psycopg
from psycopg.types.json import Jsonb
from psycopg_pool import ConnectionPool

from app import alerts, cost, reasons, tickets
from app.brands import brand
from app.kb import RetrievedArticle, retrieve_articles
from app.llm import Backends
from app.llm.prompts import load_answer_prompt, prompt_id
from app.pipeline.answer import Answered, answer, claim_check_call
from app.pipeline.claims import ClaimCheck
from app.pipeline.language import question_language
from app.pipeline.redact import redact
from app.pipeline.triage import TOP_K

logger = logging.getLogger(__name__)

COLLECTION = "taskwire"  # the only chat on this deployment; Part P makes it a setting
BOOKING_URL = "https://cal.com/taskwire/discovery-call"  # as kb/taskwire/11-booking-a-call.md
MAX_MESSAGES = 10  # visitor messages per conversation (build guide, "Protect the bill")
MAX_CHARS = 1000  # per message; also keeps the embedded text far below Ollama's 2048-token cut

INJECTION_REASON = "possible prompt injection"  # app/pipeline/rules.py's wording, kept in answer()
DAILY_CAP = "daily_cap"  # the escalation reason once the day's model cost reached the cap (app/cost.py)

Kind = Literal["answer", "escalated", "capped", "limit"]

# Fixed texts, written by the service, never by a model. {promise} is the brand's response time
# (app/brands.py), the same "1 business day" as the knowledge base. Spanish: Taskwire works in English
# and Lithuanian (kb/taskwire/10-countries-and-languages.md), so Tomas replies in English.
HOLDING = {
    "en": "Thanks for your question. Tomas will reply {promise}. Leave your email below so he can reach you, "
          "or book a free 15-minute call.",
    "lt": "Ačiū už klausimą. Tomas atsakys {promise}. Palikite el. pašto adresą, kad jis galėtų su jumis "
          "susisiekti, arba užsisakykite nemokamą 15 minučių pokalbį.",
    "es": "Gracias por su pregunta. Tomas le responderá en inglés {promise}. Deje su correo electrónico para que "
          "pueda contactarle, o reserve una llamada gratuita de 15 minutos.",
}
LIMIT = {
    "en": "This chat has reached its limit of 10 questions. To keep talking, book a free 15-minute call "
          "or email tomas@taskwirehq.com.",
    "lt": "Šiame pokalbyje pasiekta 10 klausimų riba. Norėdami tęsti, užsisakykite nemokamą 15 minučių "
          "pokalbį arba rašykite tomas@taskwirehq.com.",
    "es": "Este chat ha llegado a su límite de 10 preguntas. Para seguir, reserve una llamada gratuita de "
          "15 minutos o escriba a tomas@taskwirehq.com.",
}
CAPPED = {
    "en": "The chat is taking a break until tomorrow. Leave your email below and Tomas will reply {promise}, "
          "or book a free 15-minute call.",
    "lt": "Pokalbis šiandien ilsisi. Palikite el. pašto adresą ir Tomas atsakys {promise}, arba užsisakykite "
          "nemokamą 15 minučių pokalbį.",
    "es": "El chat descansa hasta mañana. Deje su correo electrónico y Tomas le responderá en inglés {promise}, "
          "o reserve una llamada gratuita de 15 minutos.",
}


def fixed_text(texts: dict[str, str], language: str | None) -> str:
    language = language if language in texts else "en"
    return texts[language].format(promise=brand(COLLECTION).promise(language))


@dataclass(frozen=True)
class ChatReply:
    conversation_id: UUID
    kind: Kind
    reply: str
    ask_email: bool  # show the email field: there is a ticket the email can be attached to
    booking_url: str = BOOKING_URL


class UnknownConversation(LookupError):
    pass


# -- storage ----------------------------------------------------------------------------------------


def create_chat(conn: psycopg.Connection, language: str) -> UUID:
    (chat_id,) = conn.execute("INSERT INTO chats (language) VALUES (%s) RETURNING id", (language,)).fetchone()
    return chat_id


def chat_state(conn: psycopg.Connection, chat_id: UUID) -> tuple[int, UUID | None]:
    """(turns so far, ticket id or None). Raises UnknownConversation."""
    row = conn.execute(
        "SELECT (SELECT count(*) FROM chat_turns t WHERE t.chat_id = c.id), c.ticket_id FROM chats c WHERE c.id = %s",
        (chat_id,),
    ).fetchone()
    if row is None:
        raise UnknownConversation(chat_id)
    return row[0], row[1]


def insert_turn(
    conn: psycopg.Connection,
    chat_id: UUID,
    *,
    outcome: str,
    reason: str | None,
    language: str | None,
    question_redacted: str,
    reply: str,
    articles: list[RetrievedArticle],
    calls: list[dict],
    prompt_version: str | None = None,
) -> int:
    """Returns the turn's id, for a shadow-mode claim check that finishes later (record_claim_check).
    The reason is stored as a code and its detail (app/reasons.py); latency is the model calls' time, as
    tickets.latency_ms (Part O PR 3, for /stats)."""
    draft_models = [c["model"] for c in calls if c["step"] == "draft"]
    return conn.execute(
        """INSERT INTO chat_turns (chat_id, outcome, reason, reason_detail, language, question_redacted, reply,
                                   retrieved_titles, model, input_tokens, output_tokens, calls, prompt_version,
                                   latency_ms)
           VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s) RETURNING id""",
        (
            chat_id,
            outcome,
            *reasons.split(reason),
            language,
            question_redacted,
            reply,
            [a.title for a in articles],
            draft_models[0] if draft_models else None,
            tickets.total([c["input_tokens"] for c in calls]),
            tickets.total([c["output_tokens"] for c in calls]),
            Jsonb(calls),
            prompt_version,
            round(sum(c["latency_s"] for c in calls) * 1000) if calls else None,
        ),
    ).fetchone()[0]


def record_claim_check(pool: ConnectionPool, chat_id: UUID, turn_id: int, check: Callable[[], ClaimCheck]) -> None:
    """Shadow mode (Part O): runs the claim check after the response has gone out, then adds its call (with
    the verdict) and its tokens to the stored turn, so the daily cap counts them, and (Part O PR 2) its items
    to chat_turns.claim_check, so a flag can be traced to its claim. They go with the turn in the 30-day purge.
    Never raises: a background task has nobody to report to, so a failure is logged by type only."""
    checked = check()
    call = claim_check_call(checked)
    calls, tokens_in, tokens_out = ([asdict(call)], call.input_tokens or 0, call.output_tokens or 0) if call else ([], 0, 0)
    try:
        with pool.connection() as conn:
            conn.execute(
                """UPDATE chat_turns SET calls = calls || %s,
                          input_tokens = coalesce(input_tokens, 0) + %s,
                          output_tokens = coalesce(output_tokens, 0) + %s,
                          claim_check = %s
                   WHERE id = %s""",
                (Jsonb(calls), tokens_in, tokens_out, Jsonb(checked.to_json()), turn_id),
            )
    except Exception as error:  # noqa: BLE001  the type only: a driver message can name the host
        logger.warning("claim check chat %s: not stored (%s)", chat_id, type(error).__name__)
    logger.info("claim check chat %s: %s mode=shadow", chat_id, checked.log_fields())


class Background(Protocol):
    """What respond needs from FastAPI's BackgroundTasks: add_task runs the function after the response."""

    def add_task(self, func: Callable[..., Any], *args: Any) -> None: ...


def earlier_turns(conn: psycopg.Connection, chat_id: UUID) -> list[tuple[str, str]]:
    """The conversation so far as (direction, text) pairs: redacted questions and the replies shown."""
    rows = conn.execute(
        "SELECT question_redacted, reply FROM chat_turns WHERE chat_id = %s ORDER BY created_at, id", (chat_id,)
    ).fetchall()
    return [pair for question, reply in rows for pair in (("in", question), ("out", reply))]


def ticket_of(conn: psycopg.Connection, chat_id: UUID) -> UUID | None:
    """The conversation's ticket, or None. Raises UnknownConversation."""
    return chat_state(conn, chat_id)[1]


# -- one visitor message ----------------------------------------------------------------------------


def respond(
    pool: ConnectionPool,
    backends: Backends,
    message: str,
    page_language: str,
    conversation_id: UUID | None,
    daily_cap_eur: float,
    claim_mode: Literal["shadow", "enforce"] = "enforce",
    background: Background | None = None,
) -> ChatReply:
    """Answers or escalates one visitor message and stores it. Raises UnknownConversation for an id
    that isn't ours (the widget then starts again)."""
    with pool.connection() as conn:
        if conversation_id is None:
            chat_id, turns, ticket_id = create_chat(conn, page_language), 0, None
        else:
            chat_id = conversation_id
            turns, ticket_id = chat_state(conn, chat_id)
        capped = turns < MAX_MESSAGES and cost.spent_today_eur(conn) >= daily_cap_eur
    if turns >= MAX_MESSAGES:
        return ChatReply(chat_id, "limit", fixed_text(LIMIT, page_language), ask_email=False)
    if capped:
        # Part O PR 3: one alert per UTC day, with no visitor data.
        alerts.alert("chat_daily_cap", {"cap_eur": daily_cap_eur}, window="utc_day")
        # No model call at all: the message is kept as a ticket so Tomas can still reply.
        language = question_language(redact(message, "").text, page_language)
        return _store(pool, chat_id, ticket_id, message, page_language,
                      Answered("escalate", None, DAILY_CAP, language, []), capped=True)[0]

    def retrieve(collection: str, query: str, vector: list[float]) -> list[RetrievedArticle]:
        with pool.connection() as conn:
            return retrieve_articles(conn, collection, vector, TOP_K, query=query)

    result = answer(message, COLLECTION, backends, retrieve, fallback_language=page_language,
                    claim_mode=claim_mode)
    reply, turn_id = _store(pool, chat_id, ticket_id, message, page_language, result, claim_mode=claim_mode)
    if result.deferred_check is not None:  # shadow mode: the visitor already has the answer
        if background is None:
            record_claim_check(pool, chat_id, turn_id, result.deferred_check)
        else:
            background.add_task(record_claim_check, pool, chat_id, turn_id, result.deferred_check)
    return reply


def _store(
    pool: ConnectionPool,
    chat_id: UUID,
    ticket_id: UUID | None,
    message: str,
    page_language: str,
    result: Answered,
    *,
    capped: bool = False,
    claim_mode: str = "enforce",
) -> tuple[ChatReply, int]:
    language = result.language or page_language
    redacted = redact(message, "").text  # anonymous: patterns only, no name to match
    calls = [asdict(c) for c in result.calls]
    prompt_version = None if capped else prompt_id(load_answer_prompt(COLLECTION))
    if result.outcome == "answer":
        reply, kind = result.text, "answer"
    elif capped:
        reply, kind = fixed_text(CAPPED, language), "capped"
    else:
        reply, kind = fixed_text(HOLDING, language), "escalated"
    with pool.connection() as conn, conn.transaction():
        if kind != "answer" and ticket_id is None:
            ticket_id = tickets.insert_chat_ticket(
                conn,
                language=language,
                message=message,
                redacted_message=redacted,
                retrieved_titles=[a.title for a in result.articles],
                draft=result.draft,
                escalation_reason=result.reason or "unknown",
                injection=result.reason == INJECTION_REASON,
                prompt_version=prompt_version,
                calls=calls,
                claim_check=result.claim_check.to_json() if result.claim_check is not None else None,
            )
            conn.execute("UPDATE chats SET ticket_id = %s WHERE id = %s", (ticket_id, chat_id))
            tickets.append_messages(conn, ticket_id, [*earlier_turns(conn, chat_id), ("in", message), ("out", reply)])
        elif ticket_id is not None:
            # Already escalated once: every later turn joins the same review item.
            tickets.append_messages(conn, ticket_id, [("in", message), ("out", reply)])
        turn_id = insert_turn(
            conn,
            chat_id,
            outcome="capped" if capped else result.outcome,
            reason=result.reason,
            language=language,
            question_redacted=redacted,
            reply=reply,
            articles=result.articles,
            calls=calls,
            prompt_version=prompt_version,
        )
    # IDs, outcome and reason only: never the question or the reply (app/log.py).
    logger.info("chat %s: outcome=%s reason=%s ticket=%s", chat_id, result.outcome, result.reason, ticket_id)
    if result.claim_check is not None:
        logger.info("claim check chat %s: %s mode=%s", chat_id, result.claim_check.log_fields(), claim_mode)
    return ChatReply(chat_id, kind, reply, ask_email=ticket_id is not None), turn_id


@dataclass(frozen=True)
class FollowUp:
    """An escalated conversation the visitor left an email for: what a notice may say about it."""

    ticket_id: UUID
    language: str | None
    reason: str | None


def leave_email(pool: ConnectionPool, conversation_id: UUID, email: str) -> FollowUp | None:
    """Attaches the visitor's email to the conversation's ticket. Returns the ticket's notice fields,
    or None when the conversation has no ticket (nothing to follow up). Raises UnknownConversation."""
    with pool.connection() as conn, conn.transaction():
        ticket_id = ticket_of(conn, conversation_id)
        if ticket_id is None:
            return None
        tickets.set_customer_email(conn, ticket_id, email)
        language, reason = conn.execute(
            "SELECT language, escalation_reason FROM tickets WHERE id = %s", (ticket_id,)
        ).fetchone()
    logger.info("chat %s: email left for ticket %s", conversation_id, ticket_id)
    return FollowUp(ticket_id, language, reason)


# -- waking the service (POST /chat/warm) ------------------------------------------------------------

# One warm-up at a time: a second caller waits for the first, then finds bge-m3 loaded and returns fast.
# A bot opening the widget repeatedly can't make it embed in parallel.
_warming = threading.Lock()


def warm(pool: ConnectionPool, backends: Backends) -> bool:
    """Wakes what the first answer needs and reports whether it's ready. The request itself has woken
    the api; embedding one word wakes the embed app *and* loads bge-m3 into memory (a GET / would wake
    the container but leave the model to load on the visitor's first question); a query checks the
    database. No Anthropic call, so it costs nothing beyond the Container Apps free grant."""
    with _warming:
        try:
            backends.embedder.embed(["warm"])
            with pool.connection() as conn:
                conn.execute("SELECT 1").fetchone()
        except Exception as error:  # noqa: BLE001  the type only: a driver message can name the host
            logger.warning("chat warm-up failed: %s", type(error).__name__)
            return False
    return True
