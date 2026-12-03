"""Part D's acceptance check: the service's Ollama backend gives the same labels as the v3 evaluation.

    cd service && python -m scripts.classify_parity

Classifies the 20 tickets in eval/data/tickets.csv with OllamaBackend and compares the labels with
eval/results/results_v3.csv, which the same v3 prompt and schema produced on 24 Nov. The two
post-rules run_eval applied before writing that file (the injection regex makes a ticket sensitive;
two or more requests make it complex) are applied here from run_eval itself, so like is compared
with like. Part E moves those rules into the pipeline.

Prints matches per field and every difference with both labels. Exits 1 on any label difference.
Needs Ollama running, with OLLAMA_CHAT_MODEL=qwen3.5:4b (the model of the v3 run).
"""

import csv
import sys
from pathlib import Path

from app.config import get_settings
from app.llm.base import TicketText
from app.llm.ollama_backend import OllamaBackend, OllamaEmbedder
from app.llm.prompts import load_prompts

EVAL = Path(__file__).resolve().parents[2] / "eval"
sys.path.insert(0, str(EVAL))
import run_eval  # the v3 evaluation's post-rules, so the comparison is like for like

TICKETS = EVAL / "data" / "tickets.csv"
EXPECTED = EVAL / "results" / "results_v3.csv"
FIELDS = ["category", "urgency", "sensitive", "complexity", "route", "model_sensitive", "request_count"]
LABEL_FIELDS = {"category", "urgency", "sensitive", "complexity", "route"}  # differences here fail the check


def read_csv(path: Path) -> dict[str, dict[str, str]]:
    with path.open(newline="", encoding="utf-8") as handle:
        return {row["id"]: row for row in csv.DictReader(handle)}


def v3_labels(row: dict[str, str]) -> dict[str, str]:
    return {
        "category": row["got_category"],
        "urgency": row["got_urgency"],
        "sensitive": row["got_sensitive"].lower(),
        "complexity": row["got_complexity"],
        "route": row["got_route"],
        "model_sensitive": row["model_sensitive"].lower(),
        "request_count": str(len([r for r in row["requests"].split(" | ") if r])),
    }


def service_labels(backend: OllamaBackend, ticket: dict[str, str]) -> tuple[dict[str, str], str, float, bool]:
    result = backend.classify(TicketText("", ticket["order_number"], ticket["message"]))
    labels = result.labels.model_dump()
    model_sensitive = labels["sensitive"]
    # The same two rules as run_eval.main() before it wrote results_v3.csv:
    if any(pattern.search(ticket["message"]) for pattern in run_eval.INJECTION):
        labels["sensitive"] = True
    if len(labels["requests"]) >= 2:
        labels["complexity"] = "complex"
    got = {
        "category": labels["category"],
        "urgency": labels["urgency"],
        "sensitive": str(labels["sensitive"]).lower(),
        "complexity": labels["complexity"],
        "route": run_eval.route(labels),
        "model_sensitive": str(model_sensitive).lower(),
        "request_count": str(len(labels["requests"])),
    }
    return got, labels["summary"], result.stats.latency_s, result.failed_closed


def main() -> None:
    settings = get_settings()
    if settings.ollama_url is None or settings.ollama_chat_model is None:
        sys.exit("Not set: OLLAMA_URL or OLLAMA_CHAT_MODEL")
    if settings.ollama_chat_model != run_eval.MODEL:
        sys.exit(f"OLLAMA_CHAT_MODEL is {settings.ollama_chat_model!r}; results_v3 used {run_eval.MODEL!r}")

    embedder = OllamaEmbedder(settings.ollama_url, settings.ollama_embed_model or "unused")
    backend = OllamaBackend(settings.ollama_url, settings.ollama_chat_model, load_prompts(), embedder)
    tickets, expected = read_csv(TICKETS), read_csv(EXPECTED)

    print("Warming up the model (not compared)...")
    backend.classify(TicketText("", "", "Hello"))

    matches = dict.fromkeys(FIELDS, 0)
    same_summary = 0
    differences: list[tuple[str, str, str, str]] = []
    failed_closed = []
    for ticket_id, ticket in tickets.items():
        want = v3_labels(expected[ticket_id])
        got, summary, seconds, closed = service_labels(backend, ticket)
        if closed:
            failed_closed.append(ticket_id)
        same_summary += summary == expected[ticket_id]["summary"]
        diffs = []
        for field in FIELDS:
            if got[field] == want[field]:
                matches[field] += 1
            else:
                differences.append((ticket_id, field, want[field], got[field]))
                diffs.append(f"{field}: v3 {want[field]} / service {got[field]}")
        print(f"{ticket_id:>4}  {'same' if not diffs else 'DIFF'}  {seconds:5.1f} s  {'; '.join(diffs)}")

    n = len(tickets)
    print("\n| Field | Same as results_v3 |\n|---|---|")
    for field in FIELDS:
        print(f"| {field} | {matches[field]}/{n} |")
    print(f"\nSummaries word for word the same: {same_summary}/{n} (information only)")
    print(f"Failed closed: {len(failed_closed)} {failed_closed}")
    if differences:
        print("\n| Ticket | Field | results_v3 | service |\n|---|---|---|---|")
        for ticket_id, field, want, got in differences:
            print(f"| {ticket_id} | {field} | {want} | {got} |")
    label_differences = [d for d in differences if d[1] in LABEL_FIELDS]
    print(f"\nLabel differences: {len(label_differences)}")
    sys.exit(1 if label_differences else 0)


if __name__ == "__main__":
    main()
