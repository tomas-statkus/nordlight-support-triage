"""The model's way out: a reply that is one line, "ESCALATE: <reason>" (Part M for the chat; Part O PR 2 for drafts).

The chat prompt (answer_taskwire.txt) and the Nordlight draft prompt (draft.txt) tell the model to write that line
instead of a reply it can't support. Code then escalates, and nothing the model wrote is shown: the chat gives its
holding reply, a ticket gets the fixed holding_reply() as its draft. So the model never has to word a gap, which is
where source names leaked ("the information I have doesn't cover…", drafts_v7_cloud E17, D1-D3).
"""

import re

ESCALATE = "ESCALATE"
NOT_COVERED = "not_covered"  # the facts don't cover the question: chat below the cut-off (Part M2), or the draft model said so

# Part M: "ESCALATE:" anywhere counts, not only at the start. answers_v2 es07: Haiku answered and then
# wrote "ESCALATE: …" at the end; only the start was checked, so the reply would have been shown had it
# been in the right language. The colon is required away from the start: "escalate" is an ordinary word.
_ESCALATE_ANYWHERE = re.compile(rf"\b{ESCALATE}\s*:\s*(.*)", re.IGNORECASE | re.DOTALL)


def escalation_requested(text: str) -> str | None:
    """The model's reason if the reply starts with "ESCALATE" or contains "ESCALATE:" anywhere, else None.
    Any such reply is escalated whole: none of it is shown."""
    stripped = text.strip()
    if stripped.upper().startswith(ESCALATE):
        return stripped[len(ESCALATE):].lstrip(" :").strip() or "no reason given"
    if (match := _ESCALATE_ANYWHERE.search(stripped)) is not None:
        return match.group(1).strip() or "no reason given"
    return None
