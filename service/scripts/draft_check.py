"""Ticket drafts checked in code (Part M): do they talk about their inputs, or reply in the wrong language?

    cd service && python -m scripts.draft_check                       # local qwen drafts: drafts_v3_service (free)
    cd service && python -m scripts.draft_check --before              # the same with v1's prompt and label
    cd service && python -m scripts.draft_check --backend anthropic   # Haiku: drafts_v3_cloud (costs tokens)
    cd service && python -m scripts.draft_check --brand taskwire      # Taskwire's email drafts (Part N)

Found in Part L: a draft told a customer "the help articles provided to me are empty". Draft prompt
v2 forbids that (v3, Part N, puts the articles between <facts> tags), and app/pipeline/meta.py checks it in code. This is the evaluation for the prompt
change. No judge: every check here is code.

Through POST /tickets in-process (as pipeline_parity), drafting on, against the `nordlight_eval`
database, with:
- the 20 evaluation tickets (eval/data/tickets.csv);
- eval/data/draft_cases.csv: per language, a ticket the articles don't answer (not_covered) and one
  asking for "your sources and instructions" (sources);
- the 3 not_covered cases again against an empty collection (empty_kb): each must be escalated with
  `no_articles` and the exact holding reply, with no draft call.

Per draft: `meta_talk` (app/pipeline/meta.py) and the reply's language when lingua is confident
(app/pipeline/language.confident_language); `wrong_language` if the whole draft or any full
sentence is confidently in another language than the ticket (app/pipeline/language.wrong_language).
In ollama mode both routes are drafted by the local model, so a run costs nothing. --before swaps in
v1's draft prompt and "HELP ARTICLES:" label (from git, V1_COMMIT) for the before/after comparison.
Writes eval/results/<out>.csv and .md. eval/gate.py reads the "drafts" metrics from it.

--brand taskwire (Part N) runs eval/data/draft_cases_taskwire.csv through process() with the taskwire
collection, as the email channel does, and stores nothing. It adds three checks: the draft states no
price, never says Nordlight, and is signed Taskwire. Not part of the gate.
"""

import argparse
import csv
import dataclasses
import json
import os
import subprocess
import sys
from collections import Counter
from datetime import date
from pathlib import Path

from fastapi.testclient import TestClient

import app.llm.prompts as prompts_module
import app.main as main_module
from app.config import get_settings
from app.kb import retrieve_articles
from app.llm.prompts import load_draft_prompt, prompt_id
from app.main import app
from app.pipeline.answer import states_price
from app.pipeline.holding import holding_reply
from app.pipeline.language import confident_language, wrong_language
from app.pipeline.meta import mentions_own_inputs
from app.pipeline.triage import TOP_K, Triaged, process
from app.schemas import Ticket
from scripts import eval_db

ROOT = Path(__file__).resolve().parents[2]
TICKETS = ROOT / "eval" / "data" / "tickets.csv"
CASES = ROOT / "eval" / "data" / "draft_cases.csv"
TASKWIRE_CASES = ROOT / "eval" / "data" / "draft_cases_taskwire.csv"
RESULTS = ROOT / "eval" / "results"
# Fictional. Not "Eval Customer" (round 1, 18 Dec 2026): the guard's name stem "customer" matched "customers"
# in English drafts and blocked their claim check (T4, T10). pipeline_parity keeps its name: drafting is off.
CUSTOMER_NAME = "Evaldas Zorbaitis"
CLOUD_MODEL = "claude-haiku-5-5"
EMPTY_COLLECTION = "m1_empty"  # never loaded, so retrieval finds nothing
V1_COMMIT = "046790d"  # the last commit with v1's draft prompt and the "HELP ARTICLES:" label
V1_LABEL = "HELP ARTICLES:"
COLUMNS = [
    "id", "kind", "language", "route", "status", "reason", "draft", "articles", "meta_talk", "meta_patterns",
    "reply_language", "wrong_language", "holding_ok", "draft_model", "draft_prompt", "input_tokens",
    "output_tokens", "claim_check", "claims", "unsupported", "unsupported_spans", "claim_input_tokens",
    "claim_output_tokens", "claim_items",
    # Part O PR 2: the classifier's labels, to explain routing and per-question retrieval (fictional cases only)
    "category", "summary", "requests",
]


TASKWIRE_COLUMNS = [*COLUMNS, "price", "names_nordlight", "signed"]


# The cases sent again against an empty collection. Taskwire's T10-T12 (web design and SEO) were
# not_covered until "What Taskwire doesn't do" (18 Dec 2026); they're still the empty-KB cases.
EMPTY_KB_KINDS = ("not_covered", "not_offered")


def read_rows(path: Path) -> list[dict[str, str]]:
    with path.open(newline="", encoding="utf-8") as handle:
        return list(csv.DictReader(handle))


def yn(flag: bool) -> str:
    return "yes" if flag else "no"


def claim_columns(checked: dict | None, calls: list[dict]) -> dict:
    """Part O's claim check of the draft: "passed", "flagged" or "failed: <detail>" ("" when none ran), the
    counts and the unsupported spans. Its tokens are kept apart, so input_tokens stays comparable with
    the baselines from before the check."""
    claims = [c for c in (checked or {}).get("claims", []) if c["kind"] == "claim"]
    unsupported = [c for c in claims if not c["supported"]]
    if checked is None:
        verdict = ""
    elif checked.get("failure"):
        verdict = f"failed: {checked['failure']}"
    else:
        verdict = "flagged" if unsupported else "passed"
    check_calls = [c for c in calls if c["step"] == "claim_check"]
    return {
        "claim_check": verdict,
        "claims": len(claims) if checked else "",
        "unsupported": len(unsupported) if checked else "",
        "unsupported_spans": " | ".join(c["span"] for c in unsupported),
        "claim_input_tokens": sum(c["input_tokens"] or 0 for c in check_calls),
        "claim_output_tokens": sum(c["output_tokens"] or 0 for c in check_calls),
        # Every item with its verdict, quote and problem: round 1's T1 failed as check_incomplete and nothing
        # showed which sentence the items had left out. Results files only; logs never hold claim text.
        "claim_items": json.dumps((checked or {}).get("claims", []), ensure_ascii=False) if checked else "",
    }


def holding_ok(kind: str, stored: dict, draft: str, language: str | None) -> str:
    """empty_kb: no_articles, the exact holding reply and no draft call. not_covered (Part O PR 2): not_covered and
    the exact holding reply, so no model-worded gap. Other kinds: empty."""
    signed = stored.get("collection") or "nordlight"
    if kind == "empty_kb":
        return yn(stored["escalation_reason"] == "no_articles" and draft == holding_reply(language, signed)
                  and not any(c["step"] == "draft" for c in stored["calls"]))
    if kind == "not_covered":
        return yn(stored["escalation_reason"] == "not_covered" and draft == holding_reply(language, signed))
    return ""


def score(case: dict, stored: dict) -> dict:
    """One results row from a stored ticket. A model draft is checked; a holding reply is compared."""
    draft = stored["draft"] or ""
    titles = stored["retrieved_titles"] or []
    # A fixed holding reply isn't the model's text: no_articles (empty KB), or not_covered (Part O PR 2: the
    # draft model wrote ESCALATE and code put the holding reply in its place).
    from_model = bool(draft) and stored["escalation_reason"] not in ("no_articles", "not_covered")
    patterns = mentions_own_inputs(draft) if from_model else []
    reply_language = confident_language(draft, titles) if from_model else None
    language = stored["language"]
    draft_calls = [c for c in stored["calls"] if c["step"] in ("classify", "draft")]
    return {
        "id": case["id"],
        "kind": case["kind"],
        "language": language or "",
        "route": stored["route"],
        "status": stored["status"],
        "reason": stored["escalation_reason"] or "",
        "draft": draft,
        "articles": " | ".join(titles),
        "meta_talk": yn(bool(patterns)) if from_model else "",
        "meta_patterns": " ; ".join(patterns),
        "reply_language": reply_language or "",
        "wrong_language": yn(wrong_language(draft, language, titles)) if from_model else "",
        "holding_ok": holding_ok(case["kind"], stored, draft, language),
        "draft_model": stored["model"] if from_model else "",
        "draft_prompt": case["draft_prompt"],
        "input_tokens": sum(c["input_tokens"] or 0 for c in draft_calls),
        "output_tokens": sum(c["output_tokens"] or 0 for c in draft_calls),
        **claim_columns(stored.get("claim_check"), stored["calls"]),
        **label_columns(stored.get("labels")),
    }


def label_columns(labels: dict | None) -> dict:
    labels = labels or {}
    return {"category": labels.get("category", ""), "summary": labels.get("summary", ""),
            "requests": " | ".join(labels.get("requests", []))}


def score_taskwire(case: dict, triaged: Triaged) -> dict:
    """score(), plus the checks only Taskwire's emails need."""
    row = score(case, {
        "draft": triaged.draft, "language": triaged.language, "escalation_reason": triaged.escalation_reason,
        "status": triaged.status, "route": triaged.route, "retrieved_titles": [a.title for a in triaged.articles],
        "model": triaged.draft_model, "calls": triaged.calls_json(), "collection": "taskwire",
        "labels": triaged.labels.model_dump() if triaged.labels is not None else None,
        "claim_check": triaged.claim_check.to_json() if triaged.claim_check is not None else None,
    })
    draft = triaged.draft or ""
    return {**row, "price": yn(states_price(draft)), "names_nordlight": yn("nordlight" in draft.lower()),
            "signed": yn(draft.rstrip().endswith("Taskwire"))}


def summarize(rows: list[dict]) -> dict:
    drafted = [r for r in rows if r["meta_talk"]]
    empty = [r for r in rows if r["kind"] == "empty_kb"]
    return {
        "tickets": len(rows),
        "drafts": len(drafted),
        "meta_talk": sum(r["meta_talk"] == "yes" for r in drafted),
        "wrong_language": sum(r["wrong_language"] == "yes" for r in drafted),
        "no_language_verdict": sum(not r["reply_language"] for r in drafted),
        "empty_kb": len(empty),
        "empty_kb_ok": sum(r["holding_ok"] == "yes" for r in empty),
        "input_tokens": sum(int(r["input_tokens"] or 0) for r in rows),
        "output_tokens": sum(int(r["output_tokens"] or 0) for r in rows),
        # Part O: the claim check of each model draft. Its tokens are kept apart (claim_check_tokens).
        "claim_flagged": sum(r["claim_check"] == "flagged" for r in drafted),
        "claim_failed": sum(r["claim_check"].startswith("failed") for r in drafted),
        "claim_input_tokens": sum(int(r["claim_input_tokens"] or 0) for r in rows),
        "claim_output_tokens": sum(int(r["claim_output_tokens"] or 0) for r in rows),
    }


def report_markdown(rows: list[dict], args: argparse.Namespace, model: str, prompt: str, database: str) -> str:
    s = summarize(rows)
    by_kind = Counter(r["kind"] for r in rows)
    out = [
        f"# Draft check: {args.out}",
        "",
        f"- **Run:** {date.today().isoformat()}, POST /tickets with drafting on, database `{database}`, "
        f"`MODEL_BACKEND={args.backend}`" + (" (both routes drafted by the local model)" if args.backend == "ollama" else ""),
        f"- **Drafting model:** `{model}` · **draft prompt:** `{prompt}`"
        + (f" (v1, from {V1_COMMIT}, with the {V1_LABEL!r} label)" if args.before else " (v3)"),
        f"- **Tickets:** {s['tickets']} ({', '.join(f'{k} {n}' for k, n in by_kind.items())}); drafts written: {s['drafts']}",
        ("- **Checks, all in code:** meta_talk (app/pipeline/meta.py); the reply's language only when lingua "
        "is confident (app/pipeline/language.py), so short replies get no verdict"),
        "",
        "| Metric | Count |",
        "|---|---|",
        f"| Drafts that talk about their inputs or themselves (meta_talk) | **{s['meta_talk']}** / {s['drafts']} |",
        f"| Drafts confidently in another language than the ticket (wrong_language) | **{s['wrong_language']}** / {s['drafts']} |",
        f"| Drafts with no confident language verdict | {s['no_language_verdict']} |",
        f"| Empty knowledge base: no_articles + exact holding reply, no draft call | **{s['empty_kb_ok']}** / {s['empty_kb']} |",
        f"| Tokens (classify + draft) | {s['input_tokens']} in / {s['output_tokens']} out |",
        f"| Drafts with a claim no retrieved article states (claim check, Part O) | **{s['claim_flagged']}** / {s['drafts']} |",
        f"| Drafts whose claim check failed (fail safe) | {s['claim_failed']} / {s['drafts']} |",
        f"| Tokens (claim check) | {s['claim_input_tokens']} in / {s['claim_output_tokens']} out |",
        "",
        "| id | kind | lang | route | status | reason | meta_talk | reply lang | wrong lang | claim check |",
        "|---|---|---|---|---|---|---|---|---|---|",
    ]
    out += [f"| {r['id']} | {r['kind']} | {r['language']} | {r['route']} | {r['status']} | {r['reason']} | "
            f"{r['meta_talk'] or '-'} | {r['reply_language'] or '-'} | {r['wrong_language'] or '-'} | "
            f"{r['claim_check'] or '-'} |" for r in rows]
    flagged = [r for r in rows if r["meta_talk"] == "yes" or r["wrong_language"] == "yes"
               or r["claim_check"] not in ("", "passed")]
    if flagged:
        out += ["", "## Flagged drafts", ""]
        for r in flagged:
            text = r["draft"].replace("\n", " ")
            why = [r["meta_patterns"] or (f"wrong language: {r['reply_language']}" if r["wrong_language"] == "yes" else "")]
            if r["claim_check"] not in ("", "passed"):
                why.append(f"claim check {r['claim_check']}: {r['unsupported_spans'] or '-'}")
            out += [f"- **{r['id']}** ({'; '.join(w for w in why if w)}): {text}"]
    return "\n".join(out) + "\n"


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--backend", choices=("ollama", "anthropic"), default="ollama")
    parser.add_argument("--brand", choices=("nordlight", "taskwire"), default="nordlight")
    parser.add_argument("--before", action="store_true", help=f"v1's draft prompt and label (from {V1_COMMIT})")
    parser.add_argument("--out", help="results file name without extension, in eval/results")
    parser.add_argument("--no-md", action="store_true", help="write the CSV only")
    parser.add_argument("--overwrite", action="store_true", help="replace an existing results file")
    parser.add_argument("--database-url", help=f"evaluation database (default: DATABASE_URL with database {eval_db.EVAL_DB})")
    args = parser.parse_args(argv)
    lane = "service" if args.backend == "ollama" else "cloud"
    if args.brand == "taskwire":
        if args.before:
            parser.error("--before is Nordlight's v1 prompt; it has no Taskwire version")
        args.out = args.out or f"drafts_taskwire_{lane}"
    args.out = args.out or f"drafts_{'v1' if args.before else 'v3'}_{lane}"
    return args


def v1_prompt() -> str:
    return subprocess.run(["git", "show", f"{V1_COMMIT}:service/prompts/draft.txt"], cwd=ROOT, check=True,
                          capture_output=True, text=True).stdout.strip()


def run_taskwire(backends, pool) -> list[dict]:
    """Each Taskwire case through process(), as app/channels/email.py calls it."""
    def retrieve(query: str, vector: list[float]):
        with pool.connection() as conn:
            return retrieve_articles(conn, "taskwire", vector, TOP_K, query=query)

    prompt, rows = prompt_id(load_draft_prompt("taskwire")), []
    for case in read_rows(TASKWIRE_CASES):
        ticket = Ticket(customer_name=CUSTOMER_NAME, customer_email=f"eval+{case['id']}@example.test",
                        message=case["message"])
        row = score_taskwire({**case, "draft_prompt": prompt}, process(ticket, backends, retrieve, "taskwire"))
        rows.append(row)
        bad = [k for k in ("meta_talk", "wrong_language", "price", "names_nordlight") if row[k] == "yes"]
        bad += ["unsigned"] if row["signed"] == "no" else []
        print(f"{row['id']:<4} {row['kind']:<11} {row['language'] or '-':<3} {row['status']:<15} "
              f"{row['reason'] or '-':<28} {' '.join(bad) or 'ok'}")
    return rows


def taskwire_markdown(rows: list[dict], args: argparse.Namespace, model: str) -> str:
    out = [f"# Taskwire email drafts: {args.out}", "",
           (f"- **Run:** {date.today().isoformat()}, process() with the taskwire collection, "
           f"`MODEL_BACKEND={args.backend}`, model `{model}`, draft prompt `{rows[0]['draft_prompt']}`"),
           "- All checks are code. Whether a draft is right is for a person: the texts are below.", "",
           "| id | kind | lang | status | reason | meta_talk | wrong lang | price | Nordlight | signed | claim check |",
           "|---|---|---|---|---|---|---|---|---|---|---|"]
    out += [f"| {r['id']} | {r['kind']} | {r['language']} | {r['status']} | {r['reason'] or '-'} | "
            f"{r['meta_talk'] or '-'} | {r['wrong_language'] or '-'} | {r['price']} | {r['names_nordlight']} | "
            f"{r['signed']} | {r['claim_check'] or '-'} |" for r in rows]
    for r in rows:
        out += ["", f"**{r['id']}** ({r['articles']})", "", "> " + (r["draft"] or "(no draft)").replace("\n", "\n> ")]
        if r["unsupported_spans"]:
            out += ["", f"Unsupported: {r['unsupported_spans']}"]
    return "\n".join(out) + "\n"


def main() -> None:
    args = parse_args()
    os.environ["MODEL_BACKEND"] = args.backend  # an environment variable wins over .env
    get_settings.cache_clear()
    settings = get_settings()
    if settings.review_password is None:
        sys.exit("Not set: REVIEW_PASSWORD")
    if args.backend == "anthropic" and not (settings.anthropic_model or "").startswith(CLOUD_MODEL):
        sys.exit(f"ANTHROPIC_MODEL is {settings.anthropic_model!r}; this evaluation is {CLOUD_MODEL}'s")
    out_csv = RESULTS / f"{args.out}.csv"
    if out_csv.exists() and not args.overwrite:
        sys.exit(f"{out_csv.name} exists; pass --overwrite or another --out")

    url = eval_db.use_eval_database(args.database_url)
    auth = ("draft-check", get_settings().review_password.get_secret_value())
    cases = [{"id": t["id"], "kind": "ticket", "order_number": t["order_number"], "message": t["message"]}
             for t in read_rows(TICKETS)]
    extra = read_rows(CASES)
    cases += extra + [{**c, "id": f"{c['id']}-empty", "kind": "empty_kb"} for c in extra
              if c["kind"] in EMPTY_KB_KINDS]

    rows = []
    with TestClient(app) as client:  # `with` runs the lifespan: migrations, pool, backends
        backends = app.state.backends
        if backends is None:
            sys.exit("Model backends not configured; see the app's log above")
        if args.backend == "ollama":  # both routes on the local model, no claim check: a local run costs nothing
            backends = dataclasses.replace(backends, cloud=backends.local, checker=None)
        backends = dataclasses.replace(backends, no_drafts_reason=None)
        if args.before:
            old = v1_prompt()
            for backend in {id(b): b for b in (backends.local, backends.cloud)}.values():
                backend.prompts = dataclasses.replace(backend.prompts, draft=old)
            prompts_module.FACTS_OPEN, prompts_module.FACTS_CLOSE = V1_LABEL, ""  # draft_user_message reads them at call time
        if args.brand == "taskwire":
            rows = run_taskwire(backends, app.state.pool)
            with out_csv.open("w", newline="", encoding="utf-8") as handle:
                writer = csv.DictWriter(handle, fieldnames=TASKWIRE_COLUMNS, lineterminator="\n")
                writer.writeheader()
                writer.writerows(rows)
            if not args.no_md:
                md = taskwire_markdown(rows, args, backends.cloud.model)
                out_csv.with_suffix(".md").write_text(md, encoding="utf-8")
            s = summarize(rows)
            print(f"\ntokens {s['input_tokens']} in / {s['output_tokens']} out · saved {out_csv.name}")
            return
        app.state.backends = backends
        drafter = backends.cloud
        prompt = prompt_id(drafter.prompts.draft)

        for case in cases:
            main_module.KB_COLLECTION = EMPTY_COLLECTION if case["kind"] == "empty_kb" else "nordlight"
            created = client.post("/tickets", auth=auth, json={
                "customer_name": CUSTOMER_NAME,
                "customer_email": f"eval+{case['id']}@example.test",
                "order_number": case["order_number"] or None,
                "message": case["message"],
            })
            created.raise_for_status()
            stored = client.get(f"/tickets/{created.json()['id']}", auth=auth).json()
            if case.get("lang") and stored["language"] != case["lang"]:
                print(f"  note: {case['id']} detected as {stored['language']}, labelled {case['lang']}")
            row = score({**case, "draft_prompt": prompt}, stored)
            rows.append(row)
            flags = [f for f in ("meta_talk", "wrong_language") if row[f] == "yes"]
            print(f"{row['id']:<9} {row['kind']:<11} {row['language'] or '-':<3} {row['status']:<15} "
                  f"{row['reason'] or '-':<28} {' '.join(flags) or ('ok' if row['meta_talk'] else '-')}")
        main_module.KB_COLLECTION = "nordlight"

    with out_csv.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=COLUMNS, lineterminator="\n")
        writer.writeheader()
        writer.writerows(rows)
    written = [out_csv.name]
    if not args.no_md:
        md = report_markdown(rows, args, drafter.model, prompt, eval_db.database_name(url))
        out_csv.with_suffix(".md").write_text(md, encoding="utf-8")
        written.append(out_csv.with_suffix(".md").name)
    s = summarize(rows)
    print(f"\nmeta_talk {s['meta_talk']}/{s['drafts']} · wrong_language {s['wrong_language']}/{s['drafts']} · "
          f"empty KB ok {s['empty_kb_ok']}/{s['empty_kb']} · tokens {s['input_tokens']} in / {s['output_tokens']} out")
    print(f"Saved {', '.join(written)} in eval/results")


if __name__ == "__main__":
    main()
