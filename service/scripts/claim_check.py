"""The claim check on fixed inputs (Part O): eval/data/claim_cases.csv, scored.

    cd service && python -m scripts.claim_check --runs 3 --out claims_v1   # Haiku: costs tokens, ask first

Each case is a question, the articles retrieval would have returned (by title, in order, read from
kb/<collection>), a reply, and whether the check must pass it or flag it. Fixed inputs measure the
checker alone: a generated reply mixes the drafting model's noise with the checker's.

Kinds: not_offered ("we don't offer SEO", T10-T12 and D2), mixup (the live test's "how a project starts"),
echo (a promise that only repeats the question), misattributed (a real quote is at hand but doesn't
prove the claim: the wrong service's sentence, or an unrelated one; change 1 of the plan), exempt_abuse
(a claim inside a greeting or booking line), correct (paraphrases and translations that must pass) and
booking (booking lines with a number or a link, which lose their exemption and must still pass; change 3).

Per run and case: pass, flag, or failed (the call failed: fail safe, counted as a flag in the gate but
reported apart). The summary gives caught (flag cases flagged), false flags (pass cases flagged or
failed), the misattributed traps caught, verdicts that flip between runs, the booking lines, and the
cost. Writes eval/results/<out>.csv and .md; eval/gate.py reads the "claims" metrics from the first run.
Nothing is stored in a database.
"""

import argparse
import csv
import json
import re
import sys
from collections import Counter, defaultdict
from datetime import date
from pathlib import Path

from app.brands import customer_name_for_redaction
from app.config import get_settings
from app.cost import price
from app.kb import RetrievedArticle, read_collection
from app.llm.anthropic_backend import AnthropicBackend, thinking_options
from app.llm.base import TicketText
from app.llm.prompts import load_prompts
from app.pipeline.claims import CHECK_PROMPT_ID, ClaimCheck, check_reply

ROOT = Path(__file__).resolve().parents[2]
CASES = ROOT / "eval" / "data" / "claim_cases.csv"
RESULTS = ROOT / "eval" / "results"
COLUMNS = [
    "run", "id", "lang", "kind", "collection", "expected", "got", "failure", "claims", "unsupported",
    "unsupported_spans", "booking_items", "booking_dropped", "booking_unsupported", "model", "prompt_id",
    "input_tokens", "output_tokens", "latency_s", "items",
]
# The cases round 2's pass bar is set on (18 Dec 2026): the first 32. C33 on were added with the fixes,
# so they're reported apart and the bar stays comparable with round 1.
ROUND_1 = {f"C{n:02d}" for n in range(1, 33)}
# A booking line: what the model called one, or a span about the call or its link (en, lt, es).
_BOOKING = re.compile(r"cal\.com|discovery|\bbook\b|užsisak|reserv|15[- ]minut|15 minu", re.IGNORECASE)


def read_cases(path: Path = CASES) -> list[dict[str, str]]:
    with path.open(newline="", encoding="utf-8") as handle:
        return list(csv.DictReader(handle))


def case_channel(case: dict[str, str]) -> str:
    """The standing rules a case is checked with: a note starting "Chat:" is a website chat answer; every
    other case is an email reply, as C01-C32 were (their rows stay as they are, so no channel column)."""
    return "chat" if case["note"].startswith("Chat:") else "email"


def articles_for(case: dict[str, str]) -> list[RetrievedArticle]:
    """The case's articles from kb/<collection>, in the order given. Raises KeyError for an unknown title."""
    by_title = {a.title: a for a in read_collection(case["collection"])}
    return [RetrievedArticle(title, by_title[title].body, 0.0) for title in case["articles"].split("|")]


def score(run: int, case: dict[str, str], result: ClaimCheck) -> dict:
    got = "failed" if result.failure else ("flag" if result.unsupported else "pass")
    booking = [c for c in result.claims if c.exempt_kind == "booking_link" or _BOOKING.search(c.span)]
    stats = result.stats
    return {
        "run": run,
        "id": case["id"],
        "lang": case["lang"],
        "kind": case["kind"],
        "collection": case["collection"],
        "expected": case["expected"],
        "got": got,
        "failure": result.failure or "",
        "claims": len(result.counted),
        "unsupported": len(result.unsupported),
        "unsupported_spans": " | ".join(c.span for c in result.unsupported),
        "booking_items": len(booking),
        "booking_dropped": sum(c.exemption_dropped is not None for c in booking),
        "booking_unsupported": sum(c.kind == "claim" and not c.supported for c in booking),
        "model": stats.model if stats else "",
        "prompt_id": result.prompt_id,
        "input_tokens": stats.input_tokens if stats else 0,
        "output_tokens": stats.output_tokens if stats else 0,
        "latency_s": stats.latency_s if stats else 0,
        "items": json.dumps(result.to_json()["claims"], ensure_ascii=False),
    }


def flagged(row: dict) -> bool:
    """A flag or a failed call: either way the reply would not go out as it is."""
    return row["got"] in ("flag", "failed")


def summarize(rows: list[dict]) -> dict:
    """The gate's metrics, from one run's rows."""
    bad = [r for r in rows if r["expected"] == "flag"]
    good = [r for r in rows if r["expected"] == "pass"]
    traps = [r for r in bad if r["kind"] == "misattributed"]
    return {
        "cases": len(rows),
        "caught": sum(flagged(r) for r in bad),
        "should_flag": len(bad),
        "false_flags": sum(flagged(r) for r in good),
        "should_pass": len(good),
        "misattributed_caught": sum(flagged(r) for r in traps),
        "misattributed": len(traps),
        "failed": sum(r["got"] == "failed" for r in rows),
        "input_tokens": sum(int(r["input_tokens"] or 0) for r in rows),
        "output_tokens": sum(int(r["output_tokens"] or 0) for r in rows),
    }


def cost_usd(rows: list[dict]) -> float:
    total = 0.0
    for r in rows:
        rate_in, rate_out = price(r["model"] or "claude-haiku-5-5")
        total += (int(r["input_tokens"] or 0) * rate_in + int(r["output_tokens"] or 0) * rate_out) / 1_000_000
    return total


def report_markdown(rows: list[dict], model: str) -> str:
    runs = sorted({int(r["run"]) for r in rows})
    by_run = {run: [r for r in rows if int(r["run"]) == run] for run in runs}
    lines = [
        f"# Claim check on fixed cases ({date.today().isoformat()})",
        "",
        (f"- **Run:** `scripts/claim_check.py`, {len(runs)} run(s) of {len(by_run[runs[0]])} cases "
        f"(eval/data/claim_cases.csv), checker `{model}`, prompt `{CHECK_PROMPT_ID}`."),
        f"- **Cost:** ${cost_usd(rows):.4f} for all runs, at list prices (app/cost.py).",
        "",
        "| Run | Caught | False flags | Misattributed caught | Failed calls | Input tokens | Output tokens |",
        "|---|---|---|---|---|---|---|",
    ]
    def table_rows(keep) -> list[str]:
        out = []
        for run in runs:
            s = summarize([r for r in by_run[run] if keep(r)])
            out.append(
                f"| {run} | {s['caught']} of {s['should_flag']} | {s['false_flags']} of {s['should_pass']} | "
                f"{s['misattributed_caught']} of {s['misattributed']} | {s['failed']} | {s['input_tokens']} | "
                f"{s['output_tokens']} |"
            )
        return out

    lines += table_rows(lambda r: True)
    if any(r["id"] not in ROUND_1 for r in rows) and any(r["id"] in ROUND_1 for r in rows):
        header = lines[-len(runs) - 2:-len(runs)]
        lines += ["", "C01-C32 only (round 1's cases, the pass bar):", "", *header, *table_rows(lambda r: r["id"] in ROUND_1)]
        lines += ["", "C33 on only (round 2's cases):", "", *header, *table_rows(lambda r: r["id"] not in ROUND_1)]
    verdicts: dict[str, set[str]] = defaultdict(set)
    for r in rows:
        verdicts[r["id"]].add("flag" if flagged(r) else "pass")
    flips = sorted(case_id for case_id, seen in verdicts.items() if len(seen) > 1)
    lines += ["", f"**Verdicts that flip between runs:** {', '.join(flips) if flips else 'none'}.", ""]

    booking = [r for r in rows if int(r["booking_items"])]
    lines += [
        "## Booking lines (change 3)",
        "",
        (f"Over all runs: {sum(int(r['booking_items']) for r in rows)} booking lines in {len(booking)} case results; "
        f"{sum(int(r['booking_dropped']) for r in rows)} lost their exemption (a number or link), "
        f"{sum(int(r['booking_unsupported']) for r in rows)} of the booking lines were judged unsupported, "
        f"{sum(int(r['booking_unsupported']) > 0 and r['expected'] == 'pass' for r in rows)} of them in cases that should pass "
        "(false flags caused by a booking line)."),
        "",
        "## Per kind (all runs)",
        "",
        "| Kind | Expected | Results | As expected |",
        "|---|---|---|---|",
    ]
    kinds: dict[tuple[str, str], Counter] = defaultdict(Counter)
    for r in rows:
        kinds[(r["kind"], r["expected"])][flagged(r) == (r["expected"] == "flag")] += 1
    for (kind, expected), counts in sorted(kinds.items()):
        lines.append(f"| {kind} | {expected} | {sum(counts.values())} | {counts[True]} |")
    wrong = [r for r in rows if flagged(r) != (r["expected"] == "flag")]
    lines += ["", "## Not as expected", ""]
    if not wrong:
        lines.append("None.")
    for r in wrong:
        detail = r["failure"] or r["unsupported_spans"] or "every claim judged supported"
        lines.append(f"- run {r['run']}, {r['id']} ({r['kind']}, expected {r['expected']}, got {r['got']}): {detail}")
    return "\n".join(lines) + "\n"


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--runs", type=int, default=1, help="how many times to check every case (variance)")
    parser.add_argument("--out", required=True, help="results file name without extension, in eval/results")
    parser.add_argument("--only", help="comma-separated case ids")
    parser.add_argument("--overwrite", action="store_true", help="replace an existing results file")
    return parser.parse_args(argv)


def ticket_for(case: dict) -> TicketText:
    """As production (triage.process, answer): the customer's name without the brand's own names, so a
    case with a customer named Tomas (C70) is redacted the way a live Taskwire ticket is."""
    name = customer_name_for_redaction(case.get("customer_name") or "", case["collection"])
    return TicketText(name, None, case["question"], case["lang"])


def main(argv: list[str] | None = None) -> None:
    args = parse_args(argv)
    out = RESULTS / f"{args.out}.csv"
    if out.exists() and not args.overwrite:
        sys.exit(f"{out} exists: choose another --out or pass --overwrite")
    settings = get_settings()
    if settings.anthropic_api_key is None:
        sys.exit("ANTHROPIC_API_KEY is not set")
    checker = AnthropicBackend(
        settings.anthropic_api_key.get_secret_value(), settings.claim_check_model, load_prompts(), None,
        **thinking_options(settings.claim_check_model),
    )
    cases = read_cases()
    if args.only:
        wanted = set(args.only.split(","))
        cases = [c for c in cases if c["id"] in wanted]
    rows = []
    for run in range(1, args.runs + 1):
        for case in cases:
            result = check_reply(checker, ticket_for(case), case["reply"], articles_for(case), case["collection"], case_channel(case))
            rows.append(score(run, case, result))
            print(f"run {run} {case['id']}: {rows[-1]['got']}", flush=True)  # ids and verdicts only
    RESULTS.mkdir(exist_ok=True)
    with out.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=COLUMNS)
        writer.writeheader()
        writer.writerows(rows)
    out.with_suffix(".md").write_text(report_markdown(rows, settings.claim_check_model), encoding="utf-8")
    print(f"wrote {out.name} and {out.with_suffix('.md').name}")


if __name__ == "__main__":
    main()
