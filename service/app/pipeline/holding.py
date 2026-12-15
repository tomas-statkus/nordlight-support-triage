"""The fixed holding reply for a ticket with no retrieved articles (Part M).

Found in Part L: a smoke ticket sent while the cloud knowledge base was empty got an ordinary draft
that told the customer "the help articles provided to me are empty". Now zero articles escalates
with reason `no_articles`, no model is called (no tokens), and the stored draft is this text: the
same in every run, so a reviewer can send it as it is. Like any reply, a person still sends it.

"Within one working day" is the same promise as prompts/draft.txt; Part P makes it a per-deployment
setting in both places. Chat (Part M2) has its own fallback (Tomas follows up, the booking link).
"""

SIGN_OFF = "Nordlight Home support"  # as prompts/draft.txt signs every draft

HOLDING_REPLY = {
    "en": "Thank you for your message. A colleague will look into it and follow up within one working day.",
    "lt": "Dėkojame už jūsų žinutę. Kolega ją peržiūrės ir atsakys per vieną darbo dieną.",
    "es": "Gracias por tu mensaje. Un compañero lo revisará y te responderá en el plazo de un día laborable.",
}


def holding_reply(language: str | None) -> str:
    """The reply in the detected language; English when detection gave none."""
    return f"{HOLDING_REPLY.get(language or 'en', HOLDING_REPLY['en'])}\n\n{SIGN_OFF}"
