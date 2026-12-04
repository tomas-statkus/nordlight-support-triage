"""Request and response models shared across the service."""

from datetime import datetime
from typing import Literal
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


class TicketOut(BaseModel):
    """A stored ticket as the API returns it (reviewers only: it holds personal data)."""

    id: UUID
    created_at: datetime
    channel: Literal["form", "chat", "email"]
    language: str | None
    customer_name: str | None
    customer_email: str | None
    order_number: str | None
    message: str
    redacted_message: str | None
    labels: Labels | None
    route: Route | None
    retrieved_titles: list[str] | None
    draft: str | None
    final_reply: str | None
    status: TicketStatus
    escalation_reason: str | None
    injection_flag: bool
    prompt_version: str | None
    model: str | None
    latency_ms: int | None
    input_tokens: int | None
    output_tokens: int | None
    calls: list[ModelCall]
    reviews: list[ReviewRecord] = []


class TicketCreated(BaseModel):
    id: UUID
    status: TicketStatus
    route: Route
    escalation_reason: str | None
