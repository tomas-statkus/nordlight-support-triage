"""Request and response models shared across the service."""

from typing import Literal

from pydantic import BaseModel, Field, model_validator

Category = Literal["returns", "delivery", "warranty", "order_change", "payment", "privacy", "other"]
Urgency = Literal["low", "medium", "high"]
Complexity = Literal["simple", "complex"]

# v1 statuses, minus needs_reply: an Edit without a reply is now rejected (see Review).
TicketStatus = Literal["pending_review", "escalated", "approved", "edited", "rejected"]

ComponentStatus = Literal["ok", "error", "not_configured"]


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
