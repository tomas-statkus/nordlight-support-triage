"""Prompts live in service/prompts/ and are loaded once at start-up.

classify.txt is a copy of the v3 classify prompt (eval/data/classify_prompt.txt, which is stored
JSON-escaped; this copy is decoded). It's a copy rather than a read of the eval file because the
Part J image is built from service/, where eval/ doesn't exist. Two checks keep the copies equal:
tests/test_prompts.py compares it with the eval file, and load_prompts() refuses any classify
prompt whose hash isn't the v3 one, so an edited copy can't be served even if tests were skipped.
Changing the prompt needs a new evaluation run and a new results file (CLAUDE.md).
"""

import hashlib
import re
from dataclasses import dataclass
from pathlib import Path

PROMPTS_DIR = Path(__file__).resolve().parents[2] / "prompts"  # service/prompts
CLASSIFY_PROMPT_ID = "98522427"  # v3: first 8 hex characters of the SHA-256, as in eval/run_eval.py


def prompt_id(prompt: str) -> str:
    """Same as eval/run_eval.py prompt_id: the version ID in the results files."""
    return hashlib.sha256(prompt.encode("utf-8")).hexdigest()[:8]


@dataclass(frozen=True)
class Prompts:
    classify: str
    draft: str


class PromptChanged(RuntimeError):
    pass


EMAIL_ONLY = "email: "
CHANNELS = ("email", "chat")


def load_rules(collection: str, channel: str, directory: Path = PROMPTS_DIR) -> str:
    """A brand's standing rules (Part O), prompts/rules_<collection>.txt: what the business does that no
    article says, such as the follow-up promise or "no prices by email". One file for both readers: the
    draft prompt gets them (with_rules) and the claim check quotes them like an article. A line starting
    "email: " holds only for email replies (tickets): "reply to this email" means nothing in the chat.
    Raises FileNotFoundError for a collection without one, ValueError for an unknown channel."""
    if channel not in CHANNELS:
        raise ValueError(f"channel {channel!r} is not one of {CHANNELS}")
    lines = []
    for line in (directory / f"rules_{collection}.txt").read_text(encoding="utf-8").splitlines():
        if line.startswith(EMAIL_ONLY):
            if channel != "email":
                continue
            line = line[len(EMAIL_ONLY):]
        if line.strip():
            lines.append(line.strip())
    return "\n".join(lines)


def with_rules(prompt: str, collection: str, directory: Path = PROMPTS_DIR) -> str:
    """A draft prompt with its brand's standing rules after it, as facts the reply may state. Draft prompts
    write email replies, so the email-only rules are in."""
    rules = "\n".join(f"- {line}" for line in load_rules(collection, "email", directory).splitlines())
    return f"{prompt}\n\nThese standing rules are facts too, and you may state them:\n{rules}"


def load_prompts(directory: Path = PROMPTS_DIR) -> Prompts:
    """Reads both prompts. Raises PromptChanged if classify.txt isn't the v3 prompt. The draft prompt is
    Nordlight's, with its standing rules (with_rules)."""
    classify = (directory / "classify.txt").read_text(encoding="utf-8").strip()
    draft = with_rules((directory / "draft.txt").read_text(encoding="utf-8").strip(), "nordlight", directory)
    found = prompt_id(classify)
    if found != CLASSIFY_PROMPT_ID:
        raise PromptChanged(
            f"{directory / 'classify.txt'} has prompt ID {found}, expected v3 {CLASSIFY_PROMPT_ID}. "
            "A new classify prompt needs a new evaluation run and a new results file."
        )
    return Prompts(classify=classify, draft=draft)


# The classify prompt's two brand slots (smoke test, 18 Dec 2026: a Taskwire ticket's summary said "Nordlight
# Home"). Nordlight gets classify.txt byte for byte, so the v3 evaluation (98522427) still holds for it.
# Other collections get the same prompt with these two sentences swapped; their categories and examples are
# still Nordlight's, and they have no classifier evaluation yet (README Known issues, Part P).
_CLASSIFY_BRAND_SLOTS = {
    "taskwire": (
        ("You classify customer support tickets for Nordlight Home, an online home and garden store.",
         ("You classify customer enquiries for Taskwire, which builds automation for small and medium-sized "
          "businesses.")),
        ("One request is one action Nordlight must take.", "One request is one action Taskwire must take."),
    ),
}


def load_classify_prompt(collection: str, directory: Path = PROMPTS_DIR) -> str:
    """The classify prompt for a collection: the v3 prompt for Nordlight, the v3 prompt with its brand
    sentences replaced for another. Raises KeyError for a collection with no slots (never Nordlight's
    wording on another business's ticket) and ValueError if a slot sentence is no longer in classify.txt
    exactly once, so a classify prompt edit can't silently leave the old brand in."""
    prompt = load_prompts(directory).classify
    if collection == "nordlight":
        return prompt
    for old, new in _CLASSIFY_BRAND_SLOTS[collection]:
        if prompt.count(old) != 1:
            raise ValueError(f"classify.txt no longer has the brand sentence {old!r} exactly once")
        prompt = prompt.replace(old, new)
    return prompt


def load_answer_prompt(collection: str, directory: Path = PROMPTS_DIR) -> str:
    """A collection's chat answer prompt (Part I), prompts/answer_<collection>.txt. Raises
    FileNotFoundError for a collection without one: it must not fall back to Nordlight's draft prompt."""
    return (directory / f"answer_{collection}.txt").read_text(encoding="utf-8").strip()


def load_draft_prompt(collection: str, directory: Path = PROMPTS_DIR) -> str:
    """A collection's ticket draft prompt (Part N): draft.txt is Nordlight's, the others are
    prompts/draft_<collection>.txt. Raises FileNotFoundError for a collection without one: its replies
    must not be written, or signed, as another business's."""
    name = "draft.txt" if collection == "nordlight" else f"draft_{collection}.txt"
    return with_rules((directory / name).read_text(encoding="utf-8").strip(), collection, directory)


def classify_user_message(order_number: str | None, message: str) -> str:
    """The user message the classifier gets: byte-for-byte what the n8n Classify node and
    eval/run_eval.py send, so labels are comparable."""
    return f"Order: {order_number or ''}\n\n{message}"


# The articles go between these tags (Part N). Tags, not a label in words: a reply can't repeat a word it
# never saw (PR #31's gate, es03: "el reference no menciona español", from the label "REFERENCE (internal, …)").
# Not <kb> either: with it, two of 20 drafts wrote "our knowledge base does not cover…" (drafts_v3_cloud_try1).
FACTS_OPEN, FACTS_CLOSE = "<facts>", "</facts>"
_FACTS_TAG = re.compile(r"<\s*/?\s*facts\b[^>]*>", re.IGNORECASE)
LANGUAGE_NAMES = {"en": "English", "es": "Spanish", "lt": "Lithuanian"}


def draft_user_message(context: str, order_number: str | None, message: str, language: str | None = None) -> str:
    """The user message for a draft, laid out as in v1: the articles, then the customer's message.
    With a detected language (Part E), a REPLY LANGUAGE line tells the model which one to write in;
    the prompts' "or in the customer's language" covers the case where detection gave none.

    A customer's own <facts> tags are removed: their text must not pass for an article."""
    articles = f"{FACTS_OPEN}\n{context}" + (f"\n{FACTS_CLOSE}" if FACTS_CLOSE else "")
    message = _FACTS_TAG.sub("", message)
    text = f"{articles}\n\nCUSTOMER MESSAGE (order {order_number or 'none'}):\n{message}"
    if language in LANGUAGE_NAMES:
        text += f"\n\nREPLY LANGUAGE: {LANGUAGE_NAMES[language]}"
    return text
