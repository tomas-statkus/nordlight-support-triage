"""One fictional ticket per brand through the real classifier: catches what tests with a fake API can't.

19 Dec 2026: the Anthropic credit balance ran out, and every call in production failed with HTTP 400 for
hours before an email showed it. This sends one short, made-up message per brand through
AnthropicBackend (so through _send, with redaction and the PII guard) with that brand's classify prompt,
and fails if the label failed closed (any API error, a refusal, output that doesn't parse) or if the summary
names another brand (18 Dec's smoke test: "whether Nordlight Home offers SEO" on a Taskwire ticket).

Used by the evaluation gate (eval-run.yml, Taskwire only, before any other paid step) and after every deploy
(deploy.yml, every brand, inside the image just deployed). Costs tokens: about 1,100 input and 120 output
tokens per brand on Haiku, under $0.001 for both.

    cd service && python -m scripts.classify_smoke [--brand taskwire]

Needs ANTHROPIC_API_KEY; ANTHROPIC_MODEL defaults to the classifier's model. Prints one line per brand,
with no message text. Exit code 1 if any brand fails.
"""

import argparse
import sys

from app.brands import BRANDS, brand
from app.config import get_settings
from app.llm.anthropic_backend import AnthropicBackend
from app.llm.base import Classification, TicketText
from app.llm.prompts import load_classify_prompt, load_prompts

DEFAULT_MODEL = "claude-haiku-5-5"  # the production classifier (Bicep's ANTHROPIC_MODEL)

# Made up, with no names, emails or numbers the guard would flag: one ordinary request per business.
MESSAGES = {
    "nordlight": "Hello, I ordered a floor lamp last week and it hasn't arrived yet. Can you check where it is?",
    "taskwire": "Hi, we get a lot of leads through our web form. Could you automate the first reply to them?",
}


def problem(collection: str, result: Classification) -> str | None:
    """Why the classification counts as a failure, or None."""
    if result.failed_closed:
        return f"failed closed: {result.reason}"
    others = [brand(c).name for c in BRANDS if c != collection]
    if named := [name for name in others if name.split()[0].lower() in result.labels.summary.lower()]:
        return f"the summary names another brand ({', '.join(named)})"
    return None


def run(backend: AnthropicBackend, collections: list[str]) -> list[str]:
    """Classifies each brand's message; returns the failures, one line each."""
    failures = []
    for collection in collections:
        ticket = TicketText("", None, MESSAGES[collection], "en")
        result = backend.classify(ticket, prompt=load_classify_prompt(collection))
        why = problem(collection, result)
        stats = result.stats
        print(f"{collection}: {'FAILED, ' + why if why else 'ok'} "
              f"(category {result.labels.category}, {stats.input_tokens or 0} in / {stats.output_tokens or 0} out tokens)")
        if why:
            failures.append(f"{collection}: {why}")
    return failures


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--brand", choices=sorted(MESSAGES), help="one brand (default: every brand)")
    args = parser.parse_args(argv)
    settings = get_settings()
    if settings.anthropic_api_key is None:
        sys.exit("Not set: ANTHROPIC_API_KEY")
    backend = AnthropicBackend(
        settings.anthropic_api_key.get_secret_value(), settings.anthropic_model or DEFAULT_MODEL, load_prompts(), None
    )
    failures = run(backend, [args.brand] if args.brand else sorted(MESSAGES))
    if failures:
        sys.exit("Classify smoke test failed: " + "; ".join(failures))


if __name__ == "__main__":
    main()
