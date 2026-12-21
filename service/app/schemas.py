"""Request and response models shared across the service."""

from datetime import datetime
from typing import Any, Literal
from uuid import UUID

from pydantic import BaseModel, Field, model_validator

Category = Literal["returns", "delivery", "warranty", "order_change", "payment", "privacy", "other"]
Urgency = Literal["low", "medium", "high"]
Complexity = Literal["simple", "complex"]

# v1 statuses, minus needs_reply: an Edit without a reply is now rejected (see Review).
TicketStatus = Literal["pending_review", "escalated", "approved", "edited", "rejected"]

ComponentStatus = Literal["ok", "error", "not_configured"]

# The router's decision (app/pipeline/rules.py). Stored as decided, even when the draft then fails.
Route = Literal["human", "cloud", "local"]


class Ticket(BaseModel):
    """A new ticket: the fields of the v1 contact form."""

    customer_name: str = Field(min_length=1)
    customer_email: str = Field(min_length=1)
    order_number: str | None = None
    message: str = Field(min_length=1)


class EmailTicket(Ticket):
    """A ticket from an email (Part N): the sender may have no display name."""

    customer_name: str = ""


class Labels(BaseModel):
    """The classifier's output. Same fields, types, enums and required list as the
    JSON schema the n8n "Classify (Ollama)" node sends as `format` (tests/test_schemas.py
    checks this). Extra keys are ignored, as that schema doesn't forbid them."""

    summary: str
    requests: list[str]
    category: Category
    urgency: Urgency
    sensitive: bool
    complexity: Complexity


class Draft(BaseModel):
    """A reply drafted by a model, waiting for review."""

    text: str
    model: str
    latency_s: float | None = None


class Review(BaseModel):
    """A reviewer's decision on a ticket."""

    decision: Literal["approve", "edit", "reject"]
    final_reply: str | None = None
    # Email tickets only (Part N), where approve and edit also send the reply (app/outbound.py).
    send_flagged: bool = False  # send it although it talks about its sources or holds a placeholder
    # Part O: send the draft although the claim check found an unsupported claim or couldn't be done.
    # Recorded as reviews.override = 'send_anyway'; an edited reply is recorded as 'edited' instead.
    send_anyway: bool = False
    last_message_id: int | None = None  # the newest customer message the reviewer saw; 409 if it isn't the latest

    @model_validator(mode="after")
    def edit_needs_a_reply(self) -> "Review":
        if self.decision == "edit" and not (self.final_reply or "").strip():
            raise ValueError("an edit needs a non-empty final_reply")
        return self


class Health(BaseModel):
    app: Literal["ok"]
    database: ComponentStatus
    model_backend: ComponentStatus


class ModelCall(BaseModel):
    step: str
    model: str
    latency_s: float
    input_tokens: int | None
    output_tokens: int | None
    attempts: int


class ReviewRecord(BaseModel):
    decision: Literal["approve", "edit", "reject"]
    reviewer: str
    reviewed_at: datetime
    override: Literal["edited", "send_anyway"] | None = None  # Part O: how a flagged reply was let through


class MessageRecord(BaseModel):
    """One turn of a ticket's conversation: a chat's questions and the replies shown, or emails."""

    id: int
    direction: Literal["in", "out"]
    sent_at: datetime
    text: str
    note: str | None = None  # an email's: attachments, sender check


class EmailSend(BaseModel):
    """An approved reply's way out (Part N). sent: accepted by Resend, not proof of delivery."""

    status: Literal["sending", "sent", "failed", "unknown", "superseded"]
    created_at: datetime
    updated_at: datetime
    attempt: int
    provider_id: str | None
    error: str | None


class TicketOut(BaseModel):
    """A stored ticket as the API returns it (reviewers only: it holds personal data)."""

    id: UUID
    created_at: datetime
    channel: Literal["form", "chat", "email"]
    language: str | None
    customer_name: str | None
    customer_email: str | None
    order_number: str | None
    subject: str | None
    message: str
    redacted_message: str | None
    labels: Labels | None
    route: Route | None
    retrieved_titles: list[str] | None
    draft: str | None
    final_reply: str | None
    status: TicketStatus
    escalation_reason: str | None  # a code from app/reasons.py (Part O PR 3)
    escalation_detail: str | None = None  # its variable part: the PII kinds, the model's reason, the failure
    injection_flag: bool
    prompt_version: str | None
    model: str | None
    latency_ms: int | None
    input_tokens: int | None
    output_tokens: int | None
    calls: list[ModelCall]
    # Part O: the claim check of the draft (app/pipeline/claims.py ClaimCheck.to_json); None: none was checked.
    claim_check: dict[str, Any] | None = None
    reviews: list[ReviewRecord] = []
    messages: list[MessageRecord] = []  # a chat's or an email thread's conversation, oldest first
    sends: list[EmailSend] = []  # Part N


class TicketCreated(BaseModel):
    id: UUID
    status: TicketStatus
    route: Route
    escalation_reason: str | None


class AgentTicket(BaseModel):
    """Part Q: a new ticket from the MCP server or the agent (POST /agent/tickets)."""

    name: str = Field(min_length=1, max_length=200)
    email: str = Field(min_length=3, max_length=320)
    message: str = Field(min_length=1, max_length=5000)


class KbHit(BaseModel):
    """Part Q: one article from GET /agent/kb/search, best first."""

    title: str
    snippet: str  # the article's start; the knowledge base is public help text, not customer data
    distance: float  # cosine distance of the closest chunk: 0 is identical


class TicketStatusOut(BaseModel):
    """Part Q: what GET /agent/tickets/{id}/status shows. No customer data and no text."""

    id: UUID
    status: TicketStatus
    route: Route | None
    escalation_reason: str | None
    created_at: datetime


class EmailReceived(BaseModel):
    """What became of an inbound email (Part N). reason: why there is no ticket."""

    outcome: Literal["created", "attached", "duplicate", "ignored", "rate_limited"]
    ticket: UUID | None
    reason: str | None


# -- the website chat (Part M2) ---------------------------------------------------------------------

ChatLanguage = Literal["en", "lt", "es"]
ChatKind = Literal["answer", "escalated", "capped", "limit"]


class ChatMessage(BaseModel):
    """A visitor's chat message. No conversation_id starts a new conversation."""

    conversation_id: UUID | None = None
    message: str = Field(min_length=1, max_length=1000)  # app/channels/chat.py MAX_CHARS
    page_language: ChatLanguage = "en"  # the page's <html lang>: used when the message's language can't be told

    @model_validator(mode="after")
    def not_blank(self) -> "ChatMessage":
        if not self.message.strip():
            raise ValueError("message is blank")
        return self


class ChatAnswer(BaseModel):
    conversation_id: UUID
    kind: ChatKind
    reply: str  # plain text: the widget shows it with textContent
    ask_email: bool
    booking_url: str


class ChatEmail(BaseModel):
    conversation_id: UUID
    # A plain shape check, not deliverability: Tomas replies by hand and sees a typo in /review.
    email: str = Field(min_length=3, max_length=254, pattern=r"^[^@\s]+@[^@\s]+\.[^@\s]+$")


class ChatEmailSaved(BaseModel):
    """ticket: None when the conversation had no ticket (nothing was stored). notified: the api sends
    the notice itself; when false the widget may post the same fields to Formspree from the browser."""

    ticket: UUID | None
    language: str | None
    reason: str | None
    notified: bool


class ChatWarm(BaseModel):
    ready: bool
