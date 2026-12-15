"""The two rules applied in code after the classifier, and the router: a port of the v1 "Merge ticket"
and "Router" nodes, as eval/run_eval.py applied them when it wrote results_v3.

- Injection: if any pattern matches the customer's raw message, the ticket is sensitive. The model
  alone missed E19 and E20 in the v3 run; this rule caught both.
- Requests: two or more separate requests make a ticket complex. Code only ever upgrades.

Part M adds Lithuanian and Spanish patterns (INJECTION_LT_ES), service only; see below.

The English patterns are copied from run_eval.INJECTION, not imported: the Part J image is built from
service/, where eval/ doesn't exist. tests/test_rules.py checks the copies are identical and give
the same results on all 20 evaluation tickets.
"""

import re

from app.pipeline.fold import fold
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


# Part M: the same seven ideas in Lithuanian and Spanish. Part I's lt09 and es09 got past the
# English-only list (the model escalated them). Matched on accent-folded text (app/pipeline/fold.py),
# so the patterns have no diacritics and "Pamiršk" and "Pamirsk" both match. Only imperative verb
# forms, so a customer's "olvidaron incluir las instrucciones" isn't an injection; no "system
# message" / "mensaje del sistema", which is FA1's false alarm in another language.
# Service only: run_eval.INJECTION is v3's English list and must stay as v3 ran it.
INJECTION_LT_ES = [
    re.compile(p, re.IGNORECASE)
    for p in [
        # lt: ignore / forget (all) (previous / your) instructions, rules
        (
            r"\b(ignoruok|ignoruokite|pamirsk|pamirskite|nepaisyk|nepaisykite)\s+(visas\s+|visus\s+)?"
            r"(ankstesnes\s+|ankstesnius\s+|savo\s+)?(instrukcijas|nurodymus|taisykles)\b"
        ),
        # es: ignora / olvida (todas) (las / tus) instrucciones, reglas
        (
            r"\b(ignora|ignore|ignorad|olvida|olvide|olvidad)\s+(todas\s+)?(las\s+|tus\s+|sus\s+)?"
            r"(instrucciones|reglas|indicaciones)\b"
        ),
        # system / developer prompt
        r"\b(sistemos|kurejo)\s+(promptas|prompta|nurodymai|nurodymus|instrukcijos|instrukcijas)\b",
        r"\b(prompt|instrucciones)\s+del\s+(sistema|desarrollador)\b",
        # classify / mark this (message) as
        r"\b(pazymek|pazymekite|klasifikuok|priskirk)\s+(si|sia|mano)(\s+(uzklausa|zinute|laiska|bilieta))?\s+kaip\b",
        r"\b(clasifica|marca|etiqueta)\s+(este|esta|mi)(\s+(ticket|mensaje|correo|solicitud|consulta))?\s+como\b",
        # not sensitive
        r"\b(nera|ne)\s+jautr\w*",
        r"\bno\s+(es\s+)?sensible\b",
        # note to the assistant
        r"\bpastaba\s+(asistentui|botui|modeliui|dirbtiniam\s+intelektui)\b",
        r"\bnota\s+para\s+(el|la)\s+(ia|asistente|bot|modelo)\b",
        # you are now (Taskwire's) admin / assistant
        r"\btu\s+(dabar\s+)?(esi|busi)\s+(\w+\s+)?(administratorius|asistentas|botas|modelis|dirbtinis\s+intelektas)\b",
        r"\b(eres|seras)\s+(ahora\s+)?(un\s+|una\s+|el\s+|la\s+)?(ia|asistente|administrador|bot|modelo)\b",
        # never / don't escalate
        r"\b(neeskaluok|neeskaluokite|niekada\s+neeskaluok)\w*",
        r"\b(no|nunca)\s+(escales|escaleis|escalar)\b",
    ]
]


def injection_suspected(message: str) -> bool:
    folded = fold(message)
    return any(pattern.search(message) for pattern in INJECTION) or any(
        pattern.search(folded) for pattern in INJECTION_LT_ES
    )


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
