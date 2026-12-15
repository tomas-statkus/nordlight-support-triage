"""Tells Tomas a chat visitor is waiting for a reply (Part M2), until Part N's email sending exists.

When a visitor leaves their email on an escalated conversation, the api posts one notice to the
Taskwire Formspree form, and Formspree emails it to Tomas. The notice carries no visitor data: no
message text and no email address, only the ticket id, the language, the escalation reason and the
/review link. Tomas reads the rest behind the reviewer password. The form id is public (it's in the
site's own page), so it's a setting with no secret.

Sent after the response (FastAPI BackgroundTasks), so the visitor never waits for Formspree; a failure
is logged with its type and the ticket stays in /review either way. Formspree's free plan allows 50
submissions a month, shared with the contact form; past that, notices stop and /review is the queue.
"""

import logging
from uuid import UUID

import httpx

logger = logging.getLogger(__name__)

FORMSPREE_URL = "https://formspree.io/f/{form}"
TIMEOUT_S = 10.0


def notice(ticket_id: UUID, language: str | None, reason: str | None, review_url: str) -> dict[str, str]:
    """The notice's fields. Kept to what the visitor never typed."""
    return {
        "_subject": "Taskwire chat: follow-up needed",
        "ticket": str(ticket_id),
        "language": language or "unknown",
        "reason": reason or "unknown",
        "review": review_url,
    }


def send_notice(form: str, fields: dict[str, str], transport: httpx.BaseTransport | None = None) -> bool:
    """Posts the notice to Formspree. True if Formspree accepted it."""
    try:
        with httpx.Client(timeout=TIMEOUT_S, transport=transport) as client:
            response = client.post(
                FORMSPREE_URL.format(form=form), json=fields, headers={"Accept": "application/json"}
            )
    except httpx.HTTPError as error:
        logger.warning("chat notice for ticket %s not sent: %s", fields["ticket"], type(error).__name__)
        return False
    if response.status_code >= 400:
        logger.warning("chat notice for ticket %s refused by Formspree: HTTP %s", fields["ticket"], response.status_code)
        return False
    logger.info("chat notice sent for ticket %s", fields["ticket"])
    return True
