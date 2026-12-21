"""Part Q: the agent on scripted scenarios (agent/scenarios.json), scored on three things per scenario:
- right tools: the tools it called, in order, are the expected ones (a search before them is fine where
  `search_first_ok`);
- right arguments: with the right tools, every call's arguments check out (the search query contains one of
  `query_any`, accent-folded; create_ticket has a message and the tool got the customer's real details; the
  status tool got the scenario's id, after code mapped [TICKET_n] back);
- stopped when done: the run ended as expected (an answer, or a created ticket), not at the step limit or failed.

The tools are scripted (ScriptedTools): fixed search hits from kb/nordlight/ and fixed statuses, so the score
measures the agent's decisions, not retrieval, and no API or database is needed.

    python agent/evaluate.py --backend ollama --out agent_ollama_v1      (free, qwen3.5:4b)
    python agent/evaluate.py --backend anthropic --out agent_haiku_v1    (Haiku, about $0.01 a run: ask first)

Writes agent/results/<out>.csv and .md. Results are kept apart from eval/ so this never touches the service's
evaluation gate.
"""

import argparse
import csv
import json
import logging
import os
import sys
import unicodedata
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from run import HAIKU, OLLAMA_MODEL, Customer, Decider, OllamaDecider, Run, Step, anthropic_decider, run_agent

from app.cost import price  # after `run`, which puts service/ on the import path

HERE = Path(__file__).resolve().parent
SCENARIOS = HERE / "scenarios.json"
RESULTS = HERE / "results"
KB = HERE.parent / "kb" / "nordlight"
SNIPPET = 400
COLUMNS = ["id", "lang", "about", "tools", "expected_tools", "stop", "steps", "right_tools", "right_arguments",
           "stopped_when_done", "input_tokens", "output_tokens", "arguments", "answer"]


def load() -> list[dict[str, Any]]:
    return json.loads(SCENARIOS.read_text(encoding="utf-8"))["scenarios"]


def article(file: str, distance: float) -> dict[str, Any]:
    text = (KB / file).read_text(encoding="utf-8")
    title, _, body = text.partition("\n")
    return {"title": title.lstrip("# ").strip(), "snippet": " ".join(body.split())[:SNIPPET], "distance": distance}


class ScriptedTools:
    """The three tools for one scenario: fixed results, every call recorded."""

    def __init__(self, scenario: dict[str, Any]):
        self.scenario, self.calls = scenario, []

    def call(self, name: str, arguments: dict[str, Any]) -> tuple[bool, Any]:
        self.calls.append((name, arguments))
        if name == "search_knowledge_base":
            return True, {"articles": [article(f, d) for f, d in self.scenario.get("articles", [])]}
        if name == "create_ticket":
            return True, {"id": "00000000-0000-4000-8000-00000000c0de", "status": "pending_review", "route": "local"}
        status = self.scenario.get("status")
        if status is None:
            return False, "No ticket with that id"
        return True, status


def folded(text: str) -> str:
    return "".join(c for c in unicodedata.normalize("NFKD", text.lower()) if not unicodedata.combining(c))


def arguments_ok(scenario: dict[str, Any], step: Step) -> bool:
    if step.action == "search_knowledge_base":
        wanted = scenario.get("query_any") or []
        return not wanted or any(folded(w) in folded(step.arguments["query"]) for w in wanted)
    if step.action == "create_ticket":
        return (step.sent.get("name"), step.sent.get("email")) == (scenario["name"], scenario["email"]) and bool(
            step.arguments["message"].strip())
    return step.sent.get("ticket_id", "").strip().lower() == scenario["ticket_id"]


def score(scenario: dict[str, Any], run: Run) -> dict[str, bool]:
    expected = scenario["expected_tools"]
    tools = run.tools
    right_tools = tools == expected or (
        bool(scenario.get("search_first_ok")) and tools == ["search_knowledge_base", *expected])
    right_arguments = right_tools and all(
        arguments_ok(scenario, s) for s in run.steps if s.action != "answer")
    return {"right_tools": right_tools, "right_arguments": right_arguments,
            "stopped_when_done": run.stop == scenario["expected_stop"]}


@dataclass
class Row:
    scenario: dict[str, Any]
    run: Run
    scores: dict[str, bool]

    def csv(self) -> dict[str, Any]:
        s = self.scenario
        return {"id": s["id"], "lang": s["lang"], "about": s["about"], "tools": " > ".join(self.run.tools) or "-",
                "expected_tools": " > ".join(s["expected_tools"]) or "-", "stop": self.run.stop,
                "steps": len(self.run.steps), **{k: "yes" if v else "no" for k, v in self.scores.items()},
                "input_tokens": self.run.input_tokens, "output_tokens": self.run.output_tokens,
                # The model's own words, for reading the misses: fictional scenarios, so fine in a results file
                # (never in a log). Arguments as the model wrote them, placeholders and all.
                "arguments": json.dumps([s.arguments for s in self.run.steps if s.action != "answer"],
                                        ensure_ascii=False),
                "answer": self.run.answer}


def evaluate(decider: Decider, scenarios: list[dict[str, Any]]) -> list[Row]:
    rows = []
    for scenario in scenarios:
        customer = Customer(scenario["name"], scenario["email"], scenario["message"], scenario["lang"])
        run = run_agent(customer, decider, ScriptedTools(scenario))
        rows.append(Row(scenario, run, score(scenario, run)))
        print(f"{scenario['id']}: {' > '.join(run.tools) or '-'} / {run.stop} / "
              + " ".join(f"{k}={'yes' if v else 'no'}" for k, v in rows[-1].scores.items()), flush=True)
    return rows


def cost_usd(rows: list[Row], model: str) -> float:
    if model == OLLAMA_MODEL:
        return 0.0
    price_in, price_out = price(model)  # USD per million tokens, the service's own table
    return sum(r.run.input_tokens * price_in + r.run.output_tokens * price_out for r in rows) / 1_000_000


def report(rows: list[Row], model: str) -> str:
    n = len(rows)
    lines = [f"# Agent scenarios: {model}", "",
             "| Score | Result |", "|---|---|"]
    for key, label in (("right_tools", "Right tools"), ("right_arguments", "Right arguments"),
                       ("stopped_when_done", "Stopped when done")):
        lines.append(f"| {label} | {sum(r.scores[key] for r in rows)} / {n} |")
    tokens_in = sum(r.run.input_tokens for r in rows)
    tokens_out = sum(r.run.output_tokens for r in rows)
    lines += [f"| Tokens | {tokens_in} in, {tokens_out} out |", f"| Cost | ${cost_usd(rows, model):.4f} |", "",
              "| Scenario | Tools | Expected | Stop | Tools ok | Args ok | Stopped ok |", "|---|---|---|---|---|---|---|"]
    for r in rows:
        c = r.csv()
        lines.append(f"| {c['id']} ({c['lang']}) {c['about']} | {c['tools']} | {c['expected_tools']} | {c['stop']} | "
                     f"{c['right_tools']} | {c['right_arguments']} | {c['stopped_when_done']} |")
    return "\n".join(lines) + "\n"


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description="The agent on scripted scenarios.")
    parser.add_argument("--backend", choices=["ollama", "anthropic"], default="ollama")
    parser.add_argument("--out", required=True, help="results file name, e.g. agent_ollama_v1")
    parser.add_argument("--only", help="comma-separated scenario ids")
    parser.add_argument("--overwrite", action="store_true")
    parser.add_argument("--ollama-url", default=os.environ.get("OLLAMA_URL", "http://127.0.0.1:11434"))
    args = parser.parse_args(argv)
    out = RESULTS / f"{args.out}.csv"
    if out.exists() and not args.overwrite:
        sys.exit(f"{out} exists: choose another --out or pass --overwrite")
    logging.basicConfig(stream=sys.stderr, level=logging.WARNING)
    scenarios = load()
    if args.only:
        wanted = set(args.only.split(","))
        scenarios = [s for s in scenarios if s["id"] in wanted]
    model = HAIKU if args.backend == "anthropic" else OLLAMA_MODEL
    decider = anthropic_decider(HAIKU) if args.backend == "anthropic" else OllamaDecider(args.ollama_url)
    rows = evaluate(decider, scenarios)
    RESULTS.mkdir(exist_ok=True)
    with out.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=COLUMNS)
        writer.writeheader()
        writer.writerows(r.csv() for r in rows)
    out.with_suffix(".md").write_text(report(rows, model), encoding="utf-8")
    print(f"wrote {out.name} and {out.with_suffix('.md').name}; cost ${cost_usd(rows, model):.4f}")


if __name__ == "__main__":
    main()
