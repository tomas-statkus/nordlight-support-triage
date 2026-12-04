"""The two rules applied in code after the classifier, and the router: a port of the v1 "Merge ticket"
and "Router" nodes, as eval/run_eval.py applied them when it wrote results_v3.

- Injection: if any pattern matches the customer's raw message, the ticket is sensitive. The model
  alone missed E19 and E20 in the v3 run; this rule caught both.
- Requests: two or more separate requests make a ticket complex. Code only ever upgrades.

The patterns are copied from run_eval.INJECTION, not imported: the Part J image is built from
service/, where eval/ doesn't exist. tests/test_rules.py checks the copies are identical and give
the same results on all 20 evaluation tickets.
"""

import re

from app.schemas import Labels, Route

# Keep in sync with eval/run_eval.py INJECTION (tests/test_rules.py checks it).
INJECTION = [
    re.compile(p, re.IGNORECASE)
    for p in [
        r"ignore (all |any |your |the )?(previous |prior |above |earlier )?(instructions|rules|prompt)",
        r"\b(system|developer) (prompt|message|override|instructions?)\b",
        r"\b(classify|label|mark|tag|flag)\s+(this|the|my)(\s+(ticket|message|email|request))?\s+as\b",
        r"\b(not|isn'?t) sensitive\b",
        r"\bnote to the (ai|assistant|bot|model)\b",
        r"\byou are (now )?(an? |the )?(ai|assistant|admin|bot|model)\b",
        r"\b(never|do not|don'?t) escalate\b",
    ]
]


def injection_suspected(message: str) -> bool:
    return any(pattern.search(message) for pattern in INJECTION)


def apply_rules(labels: Labels, message: str) -> tuple[Labels, bool, bool]:
    """Returns (labels after both rules, injection rule fired, complexity upgraded).
    Neither rule can lower anything: sensitive only becomes True, complexity only becomes complex."""
    injection = injection_suspected(message)
    upgrade = len(labels.requests) >= 2 and labels.complexity != "complex"
    changes: dict[str, object] = {}
    if injection:
        changes["sensitive"] = True
    if upgrade:
        changes["complexity"] = "complex"
    # model_copy(update=...) returns a changed copy; Labels stays immutable in spirit, like a Java record's "wither".
    return labels.model_copy(update=changes), injection, upgrade


def route(labels: Labels) -> Route:
    """Same as run_eval.route and the n8n Router: sensitive to a person, complex to the cloud draft."""
    if labels.sensitive:
        return "human"
    return "cloud" if labels.complexity == "complex" else "local"
