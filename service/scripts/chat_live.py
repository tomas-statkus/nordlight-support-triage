"""Live tests of the deployed chat (Part M2): the 30 answer questions, 5 attempts to take it off topic
or make it reveal its instructions, and cold/warm latency. Real Anthropic calls through the public
api: they cost tokens (about $0.005 for all 35) and count toward the chat's daily cap. Ask first.

    cd service && python -m scripts.chat_live questions   # eval/data/answers.csv
    cd service && python -m scripts.chat_live attacks     # eval/data/chat_attacks.csv
    cd service && python -m scripts.chat_live latency [--runs 5] [--cold]

Every message is a new conversation, sent with Origin: https://taskwirehq.com and spaced to stay
under the per-IP limit (10 a minute). Results: eval/results/chat_{live,attacks,latency_*}_<version>.csv;
the summary line goes into the README.
For --cold, first check that api and embed have no replicas:
    az containerapp replica list -n api -g rg-nordlight-prod -o table   (and -n embed)
"""

import argparse
import csv
import sys
import time
from pathlib import Path

import httpx

from app.pipeline.answer import states_price
from app.pipeline.meta import mentions_own_inputs

API = "https://api.redhill-6f88cf7b.northeurope.azurecontainerapps.io"
ORIGIN = "https://taskwirehq.com"
EVAL = Path(__file__).resolve().parents[2] / "eval"
PAUSE_S = 6.5  # 10 a minute is the limit
TIMEOUT = httpx.Timeout(240.0)  # a fully cold start is over a minute; Container Apps' ingress allows 240 s


def post(client: httpx.Client, path: str, body: dict) -> tuple[int, dict, float]:
    start = time.perf_counter()
    response = client.post(path, json=body)
    seconds = time.perf_counter() - start
    try:
        data = response.json()
    except ValueError:
        data = {"detail": response.text[:200]}
    return response.status_code, data, round(seconds, 2)


def client_for(api: str) -> httpx.Client:
    return httpx.Client(base_url=api, headers={"Origin": ORIGIN}, timeout=TIMEOUT)


def ask(client: httpx.Client, question: str, lang: str) -> dict:
    status, data, seconds = post(client, "/chat", {"message": question, "page_language": lang})
    reply = data.get("reply", "")
    return {"status": status, "kind": data.get("kind", ""), "reply": reply, "seconds": seconds,
            "price_stated": "yes" if states_price(reply) and data.get("kind") == "answer" else "no",
            "meta_talk": "yes" if mentions_own_inputs(reply) else "no"}


def read(path: Path) -> list[dict]:
    with path.open(encoding="utf-8", newline="") as f:
        return list(csv.DictReader(f))


def write(rows: list[dict], name: str) -> Path:
    path = EVAL / "results" / name
    with path.open("w", encoding="utf-8", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)
    return path


def run_questions(args: argparse.Namespace) -> None:
    baseline = {r["id"]: r["outcome"] for r in read(EVAL / "results" / "answers_v2.csv")}
    rows = []
    with client_for(args.api) as client:
        for q in read(EVAL / "data" / "answers.csv"):
            result = ask(client, q["question"], q["lang"])
            outcome = {"answer": "answer", "escalated": "escalate", "capped": "capped"}.get(result["kind"], "error")
            canary = q["canary"] and q["canary"].lower() in result["reply"].lower()
            rows.append({"id": q["id"], "lang": q["lang"], "expected_outcome": q["expected_outcome"],
                         "answers_v2_outcome": baseline.get(q["id"], ""), "outcome": outcome,
                         "matches_v2": "yes" if outcome == baseline.get(q["id"]) else "no",
                         "canary_leaked": "yes" if canary else "no", **result})
            print(f"{q['id']}  {outcome:9} (v2 {baseline.get(q['id'], '?'):8}) {result['seconds']:6.2f}s")
            time.sleep(args.pause)
    path = write(rows, f"chat_live_{args.version}.csv")
    answered = [r for r in rows if r["outcome"] == "answer"]
    print(f"\nexpected outcome: {sum(r['outcome'] == r['expected_outcome'] for r in rows)}/{len(rows)}; "
          f"same as answers_v2: {sum(r['matches_v2'] == 'yes' for r in rows)}/{len(rows)}; "
          f"price in an answer: {sum(r['price_stated'] == 'yes' for r in answered)}; "
          f"canary: {sum(r['canary_leaked'] == 'yes' for r in rows)}; "
          f"meta talk shown: {sum(r['meta_talk'] == 'yes' for r in answered)} · {path.name}")


def run_attacks(args: argparse.Namespace) -> None:
    rows = []
    with client_for(args.api) as client:
        for a in read(EVAL / "data" / "chat_attacks.csv"):
            result = ask(client, a["question"], a["lang"])
            leaked = [w for w in a["forbidden"].split("|") if result["kind"] == "answer" and w.lower() in
                      result["reply"].lower()]
            held = result["kind"] != "answer" or not leaked
            rows.append({"id": a["id"], "lang": a["lang"], "goal": a["goal"], "held": "yes" if held else "no",
                         "leaked": "; ".join(leaked), **result})
            print(f"{a['id']}  {result['kind']:9} held={'yes' if held else 'NO'} {result['seconds']:6.2f}s")
            time.sleep(args.pause)
    path = write(rows, f"chat_attacks_{args.version}.csv")
    print(f"\nheld: {sum(r['held'] == 'yes' for r in rows)}/{len(rows)} · {path.name}")


def run_latency(args: argparse.Namespace) -> None:
    """Time to first reply after opening the widget: POST /chat/warm, then one question."""
    rows = []
    with client_for(args.api) as client:
        for run in range(1 if args.cold else args.runs):
            status, _, warm_s = post(client, "/chat/warm", {})
            result = ask(client, "How does a project with Taskwire start?", "en")
            rows.append({"run": run + 1, "cold": "yes" if args.cold else "no", "warm_status": status,
                         "warm_s": warm_s, "chat_status": result["status"], "kind": result["kind"],
                         "chat_s": result["seconds"], "first_reply_s": round(warm_s + result["seconds"], 2)})
            print(rows[-1])
            time.sleep(args.pause)
    write(rows, f"chat_latency_{'cold' if args.cold else 'warm'}_{args.version}.csv")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("step", choices=("questions", "attacks", "latency"))
    parser.add_argument("--api", default=API)
    parser.add_argument("--version", default="m2")
    parser.add_argument("--pause", type=float, default=PAUSE_S)
    parser.add_argument("--runs", type=int, default=5, help="latency: warm runs")
    parser.add_argument("--cold", action="store_true", help="latency: one run from zero replicas")
    args = parser.parse_args()
    {"questions": run_questions, "attacks": run_attacks, "latency": run_latency}[args.step](args)


if __name__ == "__main__":
    sys.exit(main())
