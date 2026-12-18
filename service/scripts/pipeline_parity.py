"""The classifier evaluation through the service (Parts E and G): the 20 evaluation tickets go through
POST /tickets, and the results are written in results_v3's format.

    cd service && python -m scripts.pipeline_parity                       # local: results_v4_service
    cd service && python -m scripts.pipeline_parity --backend anthropic   # cloud: results_v4_cloud (costs tokens)
    cd service && python -m scripts.pipeline_parity --backend anthropic \\
        --out results_v4_cloud_run2 --no-md --compare-with results_v4_cloud

Runs the real app in-process (FastAPI's TestClient, so the lifespan, auth, pipeline, pool and
database are the real ones). Settings come from .env as the app reads them, except two:
- MODEL_BACKEND is --backend (ollama by default: results_v3 is qwen3.5:4b's run). With anthropic,
  ANTHROPIC_MODEL must be claude-haiku-5-5. The Anthropic backend redacts and guards every call.
- DATABASE_URL is a throwaway evaluation database (scripts/eval_db.py, `nordlight_eval` by
  default), never the dev one: evaluation tickets must not reach /review or Part O's stats.

Drafting is off unless --with-drafts: a classifier evaluation doesn't need drafts, and in cloud mode
each one costs tokens. Tickets that would have got a draft are stored escalated with the reason
"eval run: drafting disabled". That doesn't change any route.

Per ticket, the stored labels and route are scored against eval/data/tickets.csv (as run_eval.py
does) and compared with results_v3's got_* labels. The pipeline doesn't store the model's labels
before the two rules, the classify latency or why a call failed closed, so the classifier is
wrapped in a Recorder that keeps them. Writes eval/results/<out>.csv (results_v3's columns, then
failed_closed_reason, input_tokens, output_tokens) and <out>.md. Ollama mode exits 1 if any route
differs from results_v3; anthropic mode is a different model, so it only reports.
"""

import argparse
import csv
import dataclasses
import os
import sys
from pathlib import Path

from fastapi.testclient import TestClient

from app.config import get_settings
from app.llm.base import Classification, ModelBackend, TicketText
from app.llm.prompts import CLASSIFY_PROMPT_ID
from app.main import app
from scripts import eval_db

EVAL = Path(__file__).resolve().parents[2] / "eval"
sys.path.insert(0, str(EVAL))
import run_eval  # the scorer and report writers of results_v1-v3

TICKETS = EVAL / "data" / "tickets.csv"
EXPECTED = EVAL / "results" / "results_v3.csv"
CUSTOMER_NAME = "Eval Customer"  # fictional; the evaluation tickets don't name the customer
CLOUD_MODEL = "claude-haiku-5-5"
NO_DRAFTS = "eval run: drafting disabled"
EXTRA_COLUMNS = ("failed_closed_reason", "input_tokens", "output_tokens")


class Recorder:
    """Wraps the classifier and keeps each Classification, for what the stored ticket doesn't have.
    Everything else is delegated: __getattr__ runs only for names Recorder itself lacks (Python's
    hook for this; Java would need a dynamic proxy or a hand-written delegate)."""

    def __init__(self, inner: ModelBackend) -> None:
        self.inner = inner
        self.results: list[Classification] = []

    def classify(self, ticket: TicketText, *, prompt: str | None = None) -> Classification:
        result = self.inner.classify(ticket, prompt=prompt)
        self.results.append(result)
        return result

    def __getattr__(self, name: str):
        return getattr(self.inner, name)


def read_csv(path: Path) -> dict[str, dict[str, str]]:
    with path.open(newline="", encoding="utf-8") as handle:
        return {row["id"]: row for row in csv.DictReader(handle)}


def score_stored(ticket: dict[str, str], stored: dict, classification: Classification) -> dict:
    """A run_eval result row from a stored ticket (labels after both rules) and its classify call."""
    labels = stored["labels"]
    got = {key: labels[key] for key in ("summary", "requests", "category", "urgency", "sensitive", "complexity")}
    stats = classification.stats
    row = run_eval.score(
        ticket,
        got,
        seconds=round(stats.latency_s, 1),
        parse_error=classification.failed_closed,
        model_sensitive=classification.labels.sensitive,
        rule=stored["injection_flag"],
        upgraded=classification.labels.complexity != labels["complexity"],
        extra={
            "failed_closed_reason": classification.reason or "",
            "input_tokens": "" if stats.input_tokens is None else stats.input_tokens,
            "output_tokens": "" if stats.output_tokens is None else stats.output_tokens,
        },
    )
    if run_eval.route(got) != stored["route"]:  # the service's router and run_eval's must agree
        raise SystemExit(f"{ticket['id']}: stored route {stored['route']} but run_eval routes {run_eval.route(got)}")
    return row


def model_line(backend: str, model: str) -> str:
    if backend == "ollama":
        return f"`{model}` via the service's OllamaBackend, `think: false`, temperature 0, JSON schema"
    return (f"`{model}` via the service's AnthropicBackend, structured output, no temperature "
            "(API version 2026-10-21 rejects it)")


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--backend", choices=("ollama", "anthropic"), default="ollama",
                        help="MODEL_BACKEND for this run (default: ollama)")
    parser.add_argument("--out", help="results file name without extension, in eval/results "
                        "(default: results_v4_service or results_v4_cloud)")
    parser.add_argument("--no-md", action="store_true", help="write the CSV only")
    parser.add_argument("--overwrite", action="store_true", help="replace an existing results file")
    parser.add_argument("--compare-with", metavar="STEM",
                        help="a results file of an earlier run (e.g. results_v4_cloud): print the labels that changed")
    parser.add_argument("--with-drafts", action="store_true",
                        help="draft as the app does (local qwen; cloud drafts cost tokens)")
    parser.add_argument("--database-url", help=f"evaluation database (default: DATABASE_URL with database {eval_db.EVAL_DB})")
    args = parser.parse_args(argv)
    args.out = args.out or ("results_v4_service" if args.backend == "ollama" else "results_v4_cloud")
    return args


def print_changes(previous: Path, current: Path) -> None:
    changes, excluded = run_eval.label_changes(read_csv(previous).values(), read_csv(current).values())
    changed_tickets = sorted({ticket for diffs in changes.values() for ticket, _, _ in diffs})
    print(f"\nLabels changed between {previous.stem} and {current.stem} "
          f"({len(excluded)} failed-closed tickets left out: {excluded}):")
    print("| Field | Changed |\n|---|---|")
    for field, diffs in changes.items():
        print(f"| {field} | {len(diffs)} " + (f"({', '.join(f'{t} {a}→{b}' for t, a, b in diffs)})" if diffs else "") + " |")
    print(f"Tickets with any label changed: {len(changed_tickets)} {changed_tickets}")


def main() -> None:
    args = parse_args()
    os.environ["MODEL_BACKEND"] = args.backend  # an environment variable wins over .env
    get_settings.cache_clear()
    settings = get_settings()
    if settings.review_password is None:
        sys.exit("Not set: REVIEW_PASSWORD")
    if args.backend == "anthropic" and not (settings.anthropic_model or "").startswith(CLOUD_MODEL):
        sys.exit(f"ANTHROPIC_MODEL is {settings.anthropic_model!r}; results_v4_cloud is {CLOUD_MODEL}'s run")
    out_csv = EVAL / "results" / f"{args.out}.csv"
    if out_csv.exists() and not args.overwrite:
        sys.exit(f"{out_csv.name} exists; pass --overwrite or another --out")
    previous = EVAL / "results" / f"{args.compare_with}.csv" if args.compare_with else None
    if previous is not None and not previous.exists():
        sys.exit(f"--compare-with: {previous.name} not found")

    url = eval_db.use_eval_database(args.database_url)
    settings = get_settings()
    auth = ("pipeline-parity", settings.review_password.get_secret_value())

    tickets, expected = read_csv(TICKETS), read_csv(EXPECTED)
    rows, route_misses = [], 0
    with TestClient(app) as client:  # `with` runs the lifespan: migrations, pool, backends
        if app.state.backends is None:
            sys.exit("Model backends not configured; see the app's log above")
        recorder = Recorder(app.state.backends.classifier)
        app.state.backends = dataclasses.replace(
            app.state.backends, classifier=recorder, no_drafts_reason=None if args.with_drafts else NO_DRAFTS
        )
        if args.backend == "ollama":
            print("Warming up the model (not compared)...")
            recorder.inner.classify(TicketText("", None, "Hello"))
        for ticket_id, ticket in tickets.items():
            want = expected[ticket_id]
            created = client.post(
                "/tickets",
                auth=auth,
                json={
                    "customer_name": CUSTOMER_NAME,
                    "customer_email": f"eval+{ticket_id}@example.test",
                    "order_number": ticket["order_number"] or None,
                    "message": ticket["message"],
                },
            )
            created.raise_for_status()
            stored = client.get(f"/tickets/{created.json()['id']}", auth=auth).json()
            (classification,) = recorder.results  # exactly one classify call per ticket
            recorder.results.clear()
            row = score_stored(ticket, stored, classification)
            rows.append(row)

            got = {"route": stored["route"], "sensitive": str(row["got"]["sensitive"]),
                   "complexity": row["got"]["complexity"]}
            diffs = [f"{k}: v3 {want['got_' + k]} → {got[k]}" for k in got if got[k] != want["got_" + k]]
            route_misses += got["route"] != want["got_route"]
            closed = f"  [failed closed: {classification.reason}]" if classification.failed_closed else ""
            print(f"{ticket_id}  {'same' if not diffs else 'DIFFERENT'}  classify {row['seconds']:5.1f} s  "
                  f"route {got['route']:<5}  {'right' if row['ok']['route'] else 'WRONG'}  "
                  f"lang {stored['language']}{closed}")
            if diffs:
                print(f"      {'; '.join(diffs)}")
                print(f"      requests now: {row['got']['requests']}  | v3: {want['requests']}")

    n = len(rows)
    summary = run_eval.summarize(rows)
    failed = [r for r in rows if r["parse_error"]]
    tokens = [sum(int(r["extra"][c] or 0) for r in rows) for c in ("input_tokens", "output_tokens")]
    notes = [
        (f"- **Run through:** POST /tickets on the service, `MODEL_BACKEND={args.backend}`, database "
         f"`{eval_db.database_name(url)}`, drafting {'on' if args.with_drafts else 'off'}"),
        f"- **Same route as results_v3:** {n - route_misses}/{n}",
        f"- **Failed closed:** {len(failed)}" + (f" ({', '.join(r['t']['id'] + ': ' + r['extra']['failed_closed_reason'] for r in failed)})" if failed else ""),
        "- **Latency below:** the classify call only, as in results_v3 (not the whole request)",
    ]
    if args.backend == "anthropic":
        notes += [
            ("- **Sent to Anthropic:** redacted text only; redaction and the PII guard run inside "
             "AnthropicBackend._send. Every ticket is classified by the cloud model, sensitive ones included"),
            f"- **Tokens:** {tokens[0]} input, {tokens[1]} output (classify only)",
        ]
    run_eval.write_csv(rows, out_csv)
    written = [out_csv.name]
    if not args.no_md:
        model = settings.ollama_chat_model if args.backend == "ollama" else settings.anthropic_model
        markdown = run_eval.report_markdown(rows, model_line(args.backend, model), CLASSIFY_PROMPT_ID, notes)
        out_csv.with_suffix(".md").write_text(markdown, encoding="utf-8")
        written.append(out_csv.with_suffix(".md").name)

    print()
    print(f"Route correct: {run_eval.pct(summary['correct']['route'], n)} · same route as results_v3: {n - route_misses}/{n}")
    print(f"Sensitive missed: {len(summary['missed_sensitive'])} of {summary['n_sensitive']} · "
          f"over-escalated: {len(summary['over_escalated'])} · failed closed: {len(failed)}")
    print(f"Classify latency: median {summary['median_s']:.1f} s, worst {summary['worst_s']:.1f} s")
    if args.backend == "anthropic":
        print(f"Tokens: {tokens[0]} input, {tokens[1]} output")
    print(f"Saved {', '.join(written)} in eval/results")
    if previous is not None:
        print_changes(previous, out_csv)
    sys.exit(1 if args.backend == "ollama" and route_misses else 0)


if __name__ == "__main__":
    main()
