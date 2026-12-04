"""Part E's acceptance check: the 20 evaluation tickets go through POST /tickets, and their routes
match results_v3 (eval/results/results_v3.csv, got_route), or every difference is explained.

    cd service && python -m scripts.pipeline_parity [--with-cloud]

Runs the real app in-process (FastAPI's TestClient, so the lifespan, auth, pipeline, pool and
database are the real ones), with settings from .env as the app reads them. Needs Ollama running,
DATABASE_URL, REVIEW_PASSWORD and MODEL_BACKEND=ollama: results_v3 is qwen3.5:4b's run, so cloud
mode would be measuring a different classifier.

Cloud drafts cost tokens, so they're off unless --with-cloud: without it, cloud-route tickets are
stored escalated with "cloud backend not configured". That doesn't change any route.

The tickets are stored like any other (customer e-mail eval+E01@example.test ...), so they appear
on /review. Compared per ticket: route, sensitive and complexity against results_v3's got_*;
a difference prints the model's labels and the escalation reason. Exits 1 if any route differs.
"""

import argparse
import csv
import sys
import time
from pathlib import Path

from fastapi.testclient import TestClient

from app.config import get_settings
from app.main import app

EVAL = Path(__file__).resolve().parents[2] / "eval"
TICKETS = EVAL / "data" / "tickets.csv"
EXPECTED = EVAL / "results" / "results_v3.csv"
CUSTOMER_NAME = "Eval Customer"  # fictional; the evaluation tickets don't name the customer


def read_csv(path: Path) -> dict[str, dict[str, str]]:
    with path.open(newline="", encoding="utf-8") as handle:
        return {row["id"]: row for row in csv.DictReader(handle)}


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--with-cloud", action="store_true", help="draft cloud-route tickets with Anthropic")
    args = parser.parse_args()

    settings = get_settings()
    if settings.database_url is None or settings.review_password is None:
        sys.exit("Not set: DATABASE_URL or REVIEW_PASSWORD")
    if settings.model_backend != "ollama":
        sys.exit(f"MODEL_BACKEND is {settings.model_backend!r}; results_v3 is the ollama (qwen3.5:4b) run")
    auth = ("pipeline-parity", settings.review_password.get_secret_value())

    tickets, expected = read_csv(TICKETS), read_csv(EXPECTED)
    route_misses = 0
    with TestClient(app) as client:  # `with` runs the lifespan: migrations, pool, backends
        if not args.with_cloud:
            backends = app.state.backends
            app.state.backends = type(backends)(backends.classifier, backends.local, None, backends.embedder)
        for ticket_id, row in tickets.items():
            want = expected[ticket_id]
            started = time.perf_counter()
            created = client.post(
                "/tickets",
                auth=auth,
                json={
                    "customer_name": CUSTOMER_NAME,
                    "customer_email": f"eval+{ticket_id}@example.test",
                    "order_number": row["order_number"] or None,
                    "message": row["message"],
                },
            )
            created.raise_for_status()
            stored = client.get(f"/tickets/{created.json()['id']}", auth=auth).json()
            labels = stored["labels"]
            got = {"route": stored["route"], "sensitive": str(labels["sensitive"]), "complexity": labels["complexity"]}
            diffs = [f"{k}: v3 {want['got_' + k]} → {got[k]}" for k in got if got[k] != want["got_" + k]]
            route_misses += got["route"] != want["got_route"]
            print(
                f"{ticket_id}  {'same' if not diffs else 'DIFFERENT'}  {time.perf_counter() - started:5.1f} s  "
                f"route {got['route']:<5}  {stored['status']:<14}  lang {stored['language']}"
                + (f"  [{stored['escalation_reason']}]" if stored["escalation_reason"] else "")
            )
            if diffs:
                print(f"      {'; '.join(diffs)}")
                print(f"      requests now: {labels['requests']}  | v3: {want['requests']}")
    print(f"{len(tickets) - route_misses}/{len(tickets)} routes match results_v3")
    sys.exit(1 if route_misses else 0)


if __name__ == "__main__":
    main()
