"""Email to support@taskwirehq.com (Part N): POST /inbound/email.

infra/email-worker receives the email from Cloudflare Email Routing, forwards a copy to Tomas and posts
the raw MIME here. The order is:

1. Signature (verify): HMAC-SHA256 over the timestamp, envelope and raw bytes, with a 5-minute window.
   Nothing is parsed before it passes.
2. Parse with the standard library. Attachments are named in a note for the reviewer, never stored.
3. Ignore automatic mail (auto-replies, bounces, lists) and our own domain, so two robots can't loop.
4. The same Message-ID again (a Worker retry): the ticket it already made.
5. Limits, counted in Postgres: the api scales to zero between emails, which resets app/ratelimit.py.
6. A reply to a ticket's thread is added to that ticket; anything else becomes a ticket with a draft.

Nothing here sends email: only a reviewer's approval does (app/outbound.py).

A thread is found through the customer's own earlier Message-ID, which their mail program repeats in
References. Our replies' Message-IDs aren't known: Resend's send response doesn't include them and a
sending-only key can't look them up. The sender must also be the ticket's customer, so a forged
References can't put text into someone else's ticket.
"""

import hashlib
import hmac
import logging
import re
import time
from dataclasses import dataclass
from email import message_from_bytes, policy
from email.message import EmailMessage
from html.parser import HTMLParser
from typing import Literal
from urllib.parse import unquote
from uuid import UUID

import psycopg
from psycopg_pool import ConnectionPool

from app import tickets
from app.kb import RetrievedArticle, retrieve_articles
from app.llm import Backends
from app.pipeline.triage import TOP_K, process
from app.schemas import EmailTicket

logger = logging.getLogger(__name__)

COLLECTION = "taskwire"  # the only inbox on this deployment; Part P makes it a setting
OWN_DOMAIN = "taskwirehq.com"
CUSTOMER_REPLY = "customer_reply"  # the escalation reason of a ticket reopened by a reply

MAX_BYTES = 1024 * 1024  # the Worker cuts a longer email at this size: text comes before attachments
MAX_CHARS = 10_000  # of the email's text
WINDOW_S = 300  # replay window, either way
SIGNATURE_VERSION = "v1"

PER_SENDER_HOUR = 10
PER_SENDER_DAY = 20
PER_DAY = 100  # everyone together: the ceiling on what email can cost in model calls

# An email without a Message-ID gets one derived from its bytes, so a retry is still recognised. It is
# never put in a header we send.
NO_ID_DOMAIN = "no-message-id.invalid"


# -- 1. the signature ---------------------------------------------------------------------------------


class BadSignature(Exception):
    pass


@dataclass(frozen=True)
class Envelope:
    """The SMTP envelope and size flag, as the Worker signed them (percent-encoded)."""

    mail_from: str  # "" for a bounce
    rcpt_to: str
    truncated: bool


def signature(secret: str, timestamp: str, mail_from: str, rcpt_to: str, truncated: str, raw: bytes) -> str:
    """Must equal infra/email-worker/sign.js: infra/email-worker/vector.json is checked on both sides.
    The fields are percent-encoded, so none can contain the newline that separates them."""
    head = f"{SIGNATURE_VERSION}\n{timestamp}\n{mail_from}\n{rcpt_to}\n{truncated}\n".encode()
    return hmac.new(secret.encode(), head + raw, hashlib.sha256).hexdigest()


def check_timestamp(timestamp: str, now: float) -> None:
    """Before the body is read: a stale or unsigned request costs nothing."""
    if not re.fullmatch(r"[0-9]{1,12}", timestamp) or abs(now - int(timestamp)) > WINDOW_S:
        raise BadSignature("timestamp missing or outside the window")


def verify(
    secret: str, given: str, timestamp: str, mail_from: str, rcpt_to: str, truncated: str, raw: bytes,
    now: float | None = None,
) -> Envelope:
    """The envelope, if the signature is right and recent. Raises BadSignature."""
    check_timestamp(timestamp, time.time() if now is None else now)
    expected = signature(secret, timestamp, mail_from, rcpt_to, truncated, raw)
    if not hmac.compare_digest(given.encode(), expected.encode()):
        raise BadSignature("wrong signature")
    return Envelope(unquote(mail_from), unquote(rcpt_to), truncated == "1")


# -- 2. parsing ---------------------------------------------------------------------------------------


@dataclass(frozen=True)
class Inbound:
    message_id: str
    refs: list[str]  # References then In-Reply-To, oldest first
    from_email: str  # lower case; "" if there is no usable address
    from_name: str
    subject: str
    text: str
    note: str | None
    dmarc: str | None
    ignore: str | None  # why this must not become a ticket; None for a person's email


class _Text(HTMLParser):
    """The visible text of an HTML-only email: tags dropped, block ends become new lines."""

    SKIP = frozenset({"script", "style", "head", "title"})
    BLOCKS = frozenset({"p", "div", "br", "tr", "li", "h1", "h2", "h3", "table", "blockquote"})

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.parts: list[str] = []
        self._skipping = 0

    def handle_starttag(self, tag, attrs):
        if tag in self.SKIP:
            self._skipping += 1
        elif tag in self.BLOCKS:
            self.parts.append("\n")

    def handle_endtag(self, tag):
        if tag in self.SKIP:
            self._skipping = max(0, self._skipping - 1)

    def handle_data(self, data):
        if not self._skipping:
            self.parts.append(data)


def html_to_text(html: str) -> str:
    parser = _Text()
    parser.feed(html)
    parser.close()
    lines = [" ".join(line.split()) for line in "".join(parser.parts).splitlines()]
    return re.sub(r"\n{3,}", "\n\n", "\n".join(lines)).strip()


def _clean(text: str) -> str:
    """What Postgres can store: no NUL, no half surrogates. The parser keeps raw non-ASCII bytes in a
    header as surrogates ("surrogateescape"); turned back into bytes they are usually plain UTF-8."""
    text = text.replace("\x00", "")
    try:
        return text.encode("utf-8", "surrogateescape").decode("utf-8", "replace")
    except UnicodeEncodeError:  # a surrogate that isn't an escaped byte
        return text.encode("utf-8", "replace").decode("utf-8")


def _header(msg: EmailMessage, name: str) -> str:
    """A header on one line; "" if it's missing or so malformed that the parser fails on it."""
    try:
        return " ".join(_clean(str(msg.get(name, ""))).split())
    except Exception:  # noqa: BLE001  the sender controls this text; a bad header is an absent one
        return ""


def _sender(msg: EmailMessage) -> tuple[str, str]:
    """(address in lower case, display name) of the first From address, or empty strings."""
    try:
        address = msg["From"].addresses[0]
        email, name = address.addr_spec, address.display_name
    except Exception:  # noqa: BLE001  as _header
        return "", ""
    email = _clean(email).strip().lower()
    if not re.fullmatch(r"[^@\s<>]+@[^@\s<>]+\.[^@\s<>]+", email) or len(email) > 254:
        return "", ""
    name = " ".join(_clean(name or "").split())[:200]
    return email, "" if "@" in name else name


def _decode(part: EmailMessage) -> str:
    try:
        return part.get_content()
    except (LookupError, UnicodeError):  # a charset Python doesn't know
        return (part.get_payload(decode=True) or b"").decode("utf-8", "replace")


def _body(msg: EmailMessage) -> str:
    plain, html = msg.get_body(("plain",)), msg.get_body(("html",))
    text = _decode(plain) if plain is not None else ""
    if not text.strip() and html is not None:
        text = html_to_text(_decode(html))
    return _clean(text).replace("\r\n", "\n").strip()


def _attachments(msg: EmailMessage) -> list[str]:
    names = []
    for part in msg.walk():
        if part.is_multipart():
            continue
        name = part.get_filename()
        if name or part.get_content_disposition() == "attachment":
            names.append(" ".join(_clean(name or "unnamed").split())[:80])
    return names


def _auth_results(msg: EmailMessage) -> dict[str, str]:
    """SPF, DKIM and DMARC as Cloudflare judged them. Only the first Authentication-Results counts, and
    only if it's Cloudflare's: it puts its own on top, and any below may be the sender's invention."""
    found = msg.get_all("Authentication-Results") or []
    first = " ".join(str(found[0]).split()) if found else ""
    if first.split(";")[0].strip().lower().split(" ")[0] != "mx.cloudflare.net":
        return {}
    verdicts: dict[str, str] = {}
    for method, result in re.findall(r"\b(spf|dkim|dmarc)=([a-z]+)", first.lower()):
        if verdicts.get(method) != "pass":  # several DKIM signatures: one that passes is enough
            verdicts[method] = result
    return verdicts


def _ignore_reason(msg: EmailMessage, envelope: Envelope, from_email: str) -> str | None:
    """Why this email is a machine's or our own. RFC 3834: never answer automatic mail."""
    local = from_email.partition("@")[0]
    if not envelope.mail_from or local in ("mailer-daemon", "postmaster"):
        return "bounce"
    if msg.get_content_type() == "multipart/report":
        return "report"
    if (_header(msg, "Auto-Submitted").split(";")[0].strip().lower() or "no") != "no":
        return "auto_submitted"
    if _header(msg, "X-Autoreply") or _header(msg, "X-Autorespond"):
        return "auto_submitted"
    if _header(msg, "Precedence").lower() in ("bulk", "junk", "list", "auto_reply"):
        return "bulk"
    if _header(msg, "List-Id"):
        return "list"
    if not from_email:
        return "no_sender"
    domain = from_email.rpartition("@")[2]
    if domain == OWN_DOMAIN or domain.endswith("." + OWN_DOMAIN):
        return "own_domain"
    return None


def parse(raw: bytes, envelope: Envelope) -> Inbound:
    """Never raises on a malformed email: the standard parser records defects and carries on."""
    msg = message_from_bytes(raw, policy=policy.default)
    from_email, from_name = _sender(msg)
    ids = re.findall(r"<[^<>\s]+>", _header(msg, "Message-ID"))
    message_id = ids[0] if ids else f"<{hashlib.sha256(raw).hexdigest()[:32]}@{NO_ID_DOMAIN}>"
    refs = re.findall(r"<[^<>\s]+>", _header(msg, "References") + " " + _header(msg, "In-Reply-To"))
    refs = list(dict.fromkeys(refs))  # an ordered de-duplication (a LinkedHashSet in Java)
    if len(refs) > 40:  # a very long thread: its start and its latest emails identify it
        refs = refs[:10] + refs[-30:]

    text = _body(msg)
    auth = _auth_results(msg)
    notes = []
    if auth.get("dmarc") != "pass":
        notes.append("SENDER NOT VERIFIED: this address may be forged")
    notes.append("Sender check: " + (", ".join(f"{k.upper()} {v}" for k, v in auth.items()) or "none reported"))
    if names := _attachments(msg):
        shown = ", ".join(names[:10]) + (f" and {len(names) - 10} more" if len(names) > 10 else "")
        notes.append(f"Attachments not kept (see the copy in Gmail): {shown}")
    if envelope.truncated:
        notes.append("Large email: only the first 1 MB was read")
    if len(text) > MAX_CHARS:
        text = text[:MAX_CHARS]
        notes.append(f"Long text: cut at {MAX_CHARS} characters")
    reply_to = _header(msg, "Reply-To")
    if reply_to and from_email and from_email not in reply_to.lower():
        notes.append(f"Asks for replies to {reply_to[:200]}; the reply goes to the From address")
    return Inbound(
        message_id=message_id,
        refs=refs,
        from_email=from_email,
        from_name=from_name,
        subject=_header(msg, "Subject")[:300],
        text=text or "(no text)",
        note=". ".join(notes),
        dmarc=auth.get("dmarc"),
        ignore=_ignore_reason(msg, envelope, from_email),
    )


# -- 3-6. what happens to it ----------------------------------------------------------------------------

Outcome = Literal["created", "attached", "duplicate", "ignored", "rate_limited"]


@dataclass(frozen=True)
class Received:
    outcome: Outcome
    ticket_id: UUID | None = None
    reason: str | None = None


def _ticket_with(conn: psycopg.Connection, message_id: str) -> UUID | None:
    row = conn.execute("SELECT ticket_id FROM messages WHERE email_message_id = %s", (message_id,)).fetchone()
    return row[0] if row else None


def _over_limit(conn: psycopg.Connection, sender: str) -> str | None:
    """Which limit this sender, or everyone together, has reached."""
    hour, day, everyone = conn.execute(
        """SELECT count(*) FILTER (WHERE lower(t.customer_email) = %(sender)s AND m.sent_at > now() - interval '1 hour'),
                  count(*) FILTER (WHERE lower(t.customer_email) = %(sender)s),
                  count(*)
           FROM messages m JOIN tickets t ON t.id = m.ticket_id
           WHERE t.channel = 'email' AND m.direction = 'in' AND m.sent_at > now() - interval '1 day'""",
        {"sender": sender},
    ).fetchone()
    if hour >= PER_SENDER_HOUR or day >= PER_SENDER_DAY:
        return "sender"
    return "total" if everyone >= PER_DAY else None


def _thread_ticket(conn: psycopg.Connection, inbound: Inbound) -> UUID | None:
    """The sender's own ticket this email replies to. Not when DMARC failed: then the sender is a claim."""
    if not inbound.refs or inbound.dmarc == "fail":
        return None
    row = conn.execute(
        """SELECT t.id FROM messages m JOIN tickets t ON t.id = m.ticket_id
           WHERE m.email_message_id = ANY(%s) AND t.channel = 'email' AND lower(t.customer_email) = %s
           ORDER BY m.sent_at DESC, m.id DESC LIMIT 1""",
        (inbound.refs, inbound.from_email),
    ).fetchone()
    return row[0] if row else None


def _add_message(conn: psycopg.Connection, ticket_id: UUID, inbound: Inbound) -> None:
    conn.execute(
        """INSERT INTO messages (ticket_id, direction, text, email_message_id, in_reply_to, refs, note)
           VALUES (%s, 'in', %s, %s, %s, %s, %s)""",
        (ticket_id, inbound.text, inbound.message_id, inbound.refs[-1] if inbound.refs else None, inbound.refs,
         inbound.note),
    )


def _attach(conn: psycopg.Connection, ticket_id: UUID, inbound: Inbound) -> None:
    """Adds the reply and puts the ticket back in the queue, with no model call: a follow-up can't be
    drafted without the earlier emails, which aren't sent to the model (README Known issues)."""
    with conn.transaction():
        (status,) = conn.execute("SELECT status FROM tickets WHERE id = %s FOR UPDATE", (ticket_id,)).fetchone()
        _add_message(conn, ticket_id, inbound)
        if status in tickets.REVIEWABLE:
            # Not reviewed yet: the draft stays, and so does an earlier escalation reason.
            conn.execute(
                "UPDATE tickets SET status = 'escalated', escalation_reason = coalesce(escalation_reason, %s) WHERE id = %s",
                (CUSTOMER_REPLY, ticket_id),
            )
        else:
            # The old draft was decided on; what was sent is in the conversation.
            conn.execute(
                """UPDATE tickets SET status = 'escalated', escalation_reason = %s, draft = NULL, final_reply = NULL
                   WHERE id = %s""",
                (CUSTOMER_REPLY, ticket_id),
            )


def _create(pool: ConnectionPool, backends: Backends, inbound: Inbound) -> UUID:
    def retrieve(query: str, vector: list[float]) -> list[RetrievedArticle]:
        with pool.connection() as conn:
            return retrieve_articles(conn, COLLECTION, vector, TOP_K, query=query)

    # The subject often holds the question. No "Subject:" label: it would tip the language detection.
    message = f"{inbound.subject}\n\n{inbound.text}" if inbound.subject else inbound.text
    ticket = EmailTicket(customer_name=inbound.from_name, customer_email=inbound.from_email, message=message)
    triaged = process(ticket, backends, retrieve, COLLECTION)  # no connection held during the model calls
    with pool.connection() as conn, conn.transaction():
        ticket_id = tickets.insert_ticket(conn, ticket, triaged, channel="email", subject=inbound.subject or None)
        _add_message(conn, ticket_id, inbound)
    logger.info(
        "email ticket %s: route=%s status=%s reason=%s",
        ticket_id, triaged.route, triaged.status, triaged.escalation_reason,
    )
    if triaged.claim_check is not None:
        logger.info("claim check ticket %s: %s", ticket_id, triaged.claim_check.log_fields())
    return ticket_id


def receive(pool: ConnectionPool, backends: Backends, raw: bytes, envelope: Envelope) -> Received:
    """One verified email. Logs ids, outcomes and reasons only: never an address, subject or text."""
    inbound = parse(raw, envelope)
    if inbound.ignore is not None:
        logger.info("email ignored: %s", inbound.ignore)
        return Received("ignored", reason=inbound.ignore)
    try:
        with pool.connection() as conn:
            if (ticket_id := _ticket_with(conn, inbound.message_id)) is not None:
                logger.info("email again: ticket %s", ticket_id)
                return Received("duplicate", ticket_id)
            if (limit := _over_limit(conn, inbound.from_email)) is not None:
                logger.warning("email over the %s limit: no ticket", limit)
                return Received("rate_limited", reason=limit)
            if (ticket_id := _thread_ticket(conn, inbound)) is not None:
                _attach(conn, ticket_id, inbound)
                logger.info("email added to ticket %s", ticket_id)
                return Received("attached", ticket_id)
        return Received("created", _create(pool, backends, inbound))
    except psycopg.errors.UniqueViolation:
        # Two deliveries of one email ran at once (a Worker retry during a cold start): the first to
        # finish made the ticket, and this one's transaction was rolled back.
        with pool.connection() as conn:
            ticket_id = _ticket_with(conn, inbound.message_id)
        logger.info("email again: ticket %s", ticket_id)
        return Received("duplicate", ticket_id)
