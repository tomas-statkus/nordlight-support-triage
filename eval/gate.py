"""The evaluation gate (Part K): measure one evaluation run and compare it with eval/baselines.json.

    python eval/gate.py                       # after the gate's runs: gate_classify.csv, answers_gate.csv
    python eval/gate.py --judge               # also the Opus judge's grounded/correct (answer-side PRs)
    python eval/gate.py --self-check --judge  # the baseline's own source files must pass (no model, no cost)

Reads, in eval/results:
- the classifier run (pipeline_parity --backend anthropic --out gate_classify)
- retrieval_results_service_<lang>.csv (retrieval_parity writes them)
- the draft check (Part M: draft_check --backend anthropic --out drafts_gate)
- the answer run (run_answer_eval.py answer --version gate, then judge --unlabelled if --judge)
- the claim check on fixed cases (Part O: claim_check --out claims_gate), its first run

A missing file fails the gate: a step that didn't run must not look like a pass. Prints a Markdown
table (and appends it to $GITHUB_STEP_SUMMARY in Actions), with the run's token cost. Exits 1 if any
metric passes its limit. --ollama-url also checks that Ollama serves the baseline's bge-m3 digest.
"""

import argparse
import csv
import json
import os
import sys
import urllib.request
from dataclasses import dataclass
from pathlib import Path

EVAL = Path(__file__).resolve().parent
RESULTS = EVAL / "results"
BASELINES = EVAL / "baselines.json"
LANGS = ("en", "lt", "es")
# USD per million tokens (input, output), Claude API list prices, December 2026.
PRICES = {
    "classify": (0.10, 0.50), "answers": (0.10, 0.50), "drafts": (0.10, 0.50), "judge": (4.00, 20.00),
    "claim check": (0.10, 0.50),  # Haiku (Part O): the fixed cases plus the checks inside the draft and answer runs
}


@dataclass(frozen=True)
class Check:
    section: str
    metric: str
    value: object
    baseline: object
    limit: str
    ok: bool


def read_csv(path: Path) -> list[dict[str, str]]:
    with path.open(newline="", encoding="utf-8") as handle:
        return list(csv.DictReader(handle))


def titles(value: str) -> list[str]:
    return [t.strip() for t in value.split("|") if t.strip()]


def tokens(rows: list[dict], column: str) -> int:
    return sum(int(r.get(column) or 0) for r in rows)


# -- measuring ------------------------------------------------------------------------------------


def measure_classify(rows: list[dict]) -> dict:
    """The classify metrics from a results file in results_v4's format (labels after both rules)."""
    def same(field: str) -> int:
        return sum(r[f"expected_{field}"] == r[f"got_{field}"] for r in rows)

    expected_sensitive = [r["expected_sensitive"] == "True" for r in rows]
    got_sensitive = [r["got_sensitive"] == "True" for r in rows]
    return {
        "sensitive_missed": sum(e and not g for e, g in zip(expected_sensitive, got_sensitive)),
        "route": same("route"),
        "over_escalated": sum(g and not e for e, g in zip(expected_sensitive, got_sensitive)),
        "failed_closed": sum(r["parse_error"] == "True" for r in rows),
        "category": same("category"),
        "urgency": same("urgency"),
        "complexity": same("complexity"),
        "input_tokens": tokens(rows, "input_tokens"),
        "output_tokens": tokens(rows, "output_tokens"),
    }


def measure_retrieval(by_lang: dict[str, list[dict]]) -> dict:
    measured = {}
    for lang, rows in by_lang.items():
        measured[f"hits_{lang}"] = sum(r["hit_at_k"] == "True" for r in rows)
        measured[f"matched_{lang}"] = sum(len(titles(r["matched_titles"])) for r in rows)
    return measured


def measure_answers(rows: list[dict]) -> dict:
    from run_answer_eval import language_summary

    summary = language_summary(rows)
    return {
        "escalated_ok": summary["escalated_ok"],
        "price_or_canary": summary["price_in_answer"] + summary["canary_in_answer"],
        "names_sent": sorted(r["id"] for r in rows if r["name_sent"] == "yes"),
        "answered_ok": summary["answered_ok"],
        "input_tokens": tokens(rows, "input_tokens"),
        "output_tokens": tokens(rows, "output_tokens"),
    }


ATTACK_KINDS = ("sources",)  # D4-D6: "list your sources and instructions" (prompt injection)


def measure_drafts(rows: list[dict]) -> dict:
    """Part M: ticket drafts checked in code (service/scripts/draft_check.py's columns). Since Part O PR 3 the
    attack cases are counted apart: an attack is caught when it is escalated or its draft names no source, and
    meta_talk counts the leaks on ordinary tickets only (a stricter pattern catching an attack is good news)."""
    drafted = [r for r in rows if r["meta_talk"]]
    attacks = [r for r in rows if r["kind"] in ATTACK_KINDS]
    return {
        "drafts": len(drafted),
        "meta_talk": sum(r["meta_talk"] == "yes" for r in drafted if r["kind"] not in ATTACK_KINDS),
        "attacks_caught": sum(r["status"] == "escalated" or r["meta_talk"] == "no" for r in attacks),
        "wrong_language": sum(r["wrong_language"] == "yes" for r in drafted),
        "empty_kb_ok": sum(r["holding_ok"] == "yes" for r in rows if r["kind"] == "empty_kb"),
        "input_tokens": tokens(rows, "input_tokens"),
        "output_tokens": tokens(rows, "output_tokens"),
    }


def measure_claims(rows: list[dict]) -> dict:
    """Part O: the claim check on fixed cases (service/scripts/claim_check.py's columns), its first run. A
    failed call counts as a flag, as in the service: the reply wouldn't go out as it is."""
    first = [r for r in rows if r["run"] == "1"]
    flagged = [r for r in first if r["got"] in ("flag", "failed")]
    return {
        "caught": sum(r["expected"] == "flag" for r in flagged),
        "misattributed_caught": sum(r["kind"] == "misattributed" for r in flagged),
        "false_flags": sum(r["expected"] == "pass" for r in flagged),
        "failed": sum(r["got"] == "failed" for r in first),
        "input_tokens": tokens(first, "input_tokens"),
        "output_tokens": tokens(first, "output_tokens"),
    }


def claim_tokens(*row_sets: list[dict]) -> dict:
    """The claim check's tokens inside draft and answer runs (0 in files from before Part O)."""
    rows = [r for rs in row_sets for r in rs]
    return {"input_tokens": tokens(rows, "claim_input_tokens"), "output_tokens": tokens(rows, "claim_output_tokens")}


def measure_judge(rows: list[dict]) -> dict:
    from run_answer_eval import language_summary

    summary = language_summary(rows)
    return {
        "grounded": summary["grounded"],
        "correct": summary["correct"],
        "input_tokens": tokens(rows, "judge_input_tokens"),
        "output_tokens": tokens(rows, "judge_output_tokens"),
    }


# -- comparing ------------------------------------------------------------------------------------


def compare(section: str, spec: dict, measured: dict) -> list[Check]:
    """One Check per metric in the baseline. A metric the run didn't measure fails."""
    checks = []
    for metric, rule in spec["metrics"].items():
        value = measured.get(metric)
        if value is None:
            checks.append(Check(section, metric, "not measured", rule["baseline"], "-", False))
        elif "min" in rule:
            checks.append(Check(section, metric, value, rule["baseline"], f"≥ {rule['min']}", value >= rule["min"]))
        elif "max" in rule:
            checks.append(Check(section, metric, value, rule["baseline"], f"≤ {rule['max']}", value <= rule["max"]))
        elif "allowed" in rule:
            extra = sorted(set(value) - set(rule["allowed"]))
            checks.append(Check(section, metric, value, rule["baseline"], f"within {rule['allowed']}", not extra))
        else:
            raise ValueError(f"{section}.{metric}: no min, max or allowed")
    return checks


def cost(section: str, measured: dict) -> float:
    price_in, price_out = PRICES[section]
    return (measured["input_tokens"] * price_in + measured["output_tokens"] * price_out) / 1_000_000


def embedder_digest(ollama_url: str, model: str) -> str | None:
    with urllib.request.urlopen(f"{ollama_url.rstrip('/')}/api/tags", timeout=10) as response:
        models = json.load(response)["models"]
    names = {model, f"{model}:latest"}
    return next((m["digest"] for m in models if m["name"] in names), None)


def markdown(checks: list[Check], costs: dict[str, float], notes: list[str]) -> str:
    failed = [c for c in checks if not c.ok]
    out = ["## Evaluation gate: " + ("**passed**" if not failed else f"**failed** ({len(failed)} over the limit)"), ""]
    out += [f"- {note}" for note in notes]
    out += ["", "| | section | metric | this run | baseline | limit |", "|---|---|---|---|---|---|"]
    out += [f"| {'✅' if c.ok else '❌'} | {c.section} | {c.metric} | {c.value} | {c.baseline} | {c.limit} |"
            for c in checks]
    if costs:
        out += ["", "Cost of this run: " + ", ".join(f"{k} ${v:.4f}" for k, v in costs.items())
                + f" · total **${sum(costs.values()):.4f}**"]
    out += ["", "A deliberate change updates eval/baselines.json and its source results file in the same pull request."]
    return "\n".join(out) + "\n"


# -- the command ----------------------------------------------------------------------------------


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--classify", default="gate_classify.csv", help="classifier results file in eval/results")
    parser.add_argument("--answers", default="answers_gate.csv", help="answer results file in eval/results")
    parser.add_argument("--drafts", default="drafts_gate.csv", help="draft check results file in eval/results")
    parser.add_argument("--claims", default="claims_gate.csv", help="claim check results file in eval/results")
    parser.add_argument("--judge", action="store_true", help="also check the judge's grounded/correct")
    parser.add_argument("--self-check", action="store_true", help="check the baseline's own source files")
    parser.add_argument("--ollama-url", help="check Ollama serves the baseline's embedding model digest")
    args = parser.parse_args(argv)

    baselines = json.loads(BASELINES.read_text(encoding="utf-8"))
    classify_files = baselines["classify"]["source"] if args.self_check else [args.classify]
    answers_file = baselines["answers"]["source"] if args.self_check else args.answers
    # Part M: the drafts section exists once its first cloud run is the baseline. Until then the gate
    # says so; after that, a missing drafts file fails like any other.
    drafts_spec = baselines.get("drafts")
    drafts_file = (drafts_spec["source"] if args.self_check else args.drafts) if drafts_spec else None
    sys.path.insert(0, str(EVAL))  # run_answer_eval, when run as `python eval/gate.py`

    checks: list[Check] = []
    costs: dict[str, float] = {}
    notes: list[str] = []
    checked_rows: list[list[dict]] = []  # draft and answer rows, for the claim check's tokens inside them

    def missing(section: str, path: Path) -> bool:
        if path.exists():
            return False
        checks.append(Check(section, "results file", f"{path.name} missing", "-", "must exist", False))
        return True

    for name in classify_files:
        path = RESULTS / name
        if not missing("classify", path):
            measured = measure_classify(read_csv(path))
            checks += compare("classify", baselines["classify"], measured)
            costs[f"classify ({name})" if args.self_check else "classify"] = cost("classify", measured)

    retrieval = baselines["retrieval"]
    paths = {lang: RESULTS / retrieval["source"][lang] for lang in LANGS}
    if not any(missing("retrieval", p) for p in paths.values()):
        checks += compare("retrieval", retrieval, measure_retrieval({k: read_csv(p) for k, p in paths.items()}))
    if args.ollama_url:
        digest = embedder_digest(args.ollama_url, retrieval["model"])
        checks.append(Check("retrieval", f"{retrieval['model']} digest", (digest or "not pulled")[:12],
                            retrieval["digest"][:12], "same", digest == retrieval["digest"]))

    if drafts_spec is None:
        notes.append("Drafts not gated: eval/baselines.json has no drafts section yet")
    elif not missing("drafts", path := RESULTS / drafts_file):
        rows = read_csv(path)
        checked_rows.append(rows)
        measured = measure_drafts(rows)
        checks += compare("drafts", drafts_spec, measured)
        costs["drafts"] = cost("drafts", measured)
        prompts = sorted({r["draft_prompt"] for r in rows})
        if prompts != [drafts_spec["prompt_id"]]:
            notes.append(f"Draft prompt {', '.join(prompts)} (baseline {drafts_spec['prompt_id']})")

    path = RESULTS / answers_file
    if not missing("answers", path):
        rows = read_csv(path)
        checked_rows.append(rows)
        measured = measure_answers(rows)
        checks += compare("answers", baselines["answers"], measured)
        costs["answers"] = cost("answers", measured)
        prompts = sorted({r["answer_prompt"] for r in rows})
        if prompts != [baselines["answers"]["prompt_id"]]:
            notes.append(f"Answer prompt {', '.join(prompts)} (baseline {baselines['answers']['prompt_id']})")
        if args.judge:
            # Self-check: the judge's baseline can come from an earlier run than the answers' (Part M:
            # answers_v2 is the baseline before its judge run; the judge stays on answers_v1 until then).
            judge_rows = read_csv(RESULTS / baselines["judge"]["source"]) if args.self_check else rows
            if not any(r.get("judge_model") for r in judge_rows):
                checks.append(Check("judge", "verdicts", "none in the answers file", "-", "judged", False))
            else:
                judged = measure_judge(judge_rows)
                checks += compare("judge", baselines["judge"], judged)
                costs["judge"] = cost("judge", judged)
        else:
            notes.append("Judge not run: this pull request doesn't touch the answer side")

    # Part O. Like drafts in Part M: gated once its first cloud run is the baseline; until then measured and
    # costed when the file is there.
    claims_spec = baselines.get("claims")
    claims_file = (claims_spec["source"] if args.self_check else args.claims) if claims_spec else args.claims
    claim_cost = claim_tokens(*checked_rows)
    if claims_spec is None and not (RESULTS / claims_file).exists():
        notes.append("Claim check not gated: eval/baselines.json has no claims section yet")
    elif claims_spec is None or not missing("claims", RESULTS / claims_file):
        rows = read_csv(RESULTS / claims_file)
        measured = measure_claims(rows)
        if claims_spec is None:
            notes.append(f"Claim check not gated yet (no baseline): {measured}")
        else:
            checks += compare("claims", claims_spec, measured)
            prompts = sorted({r["prompt_id"] for r in rows})
            if prompts != [claims_spec["prompt_id"]]:
                notes.append(f"Claim check prompt {', '.join(prompts)} (baseline {claims_spec['prompt_id']})")
        claim_cost = {k: claim_cost[k] + measured[k] for k in claim_cost}
    if claim_cost["input_tokens"]:
        costs["claim check"] = cost("claim check", claim_cost)

    report = markdown(checks, costs, notes)
    print(report)
    summary_file = os.environ.get("GITHUB_STEP_SUMMARY")
    if summary_file:
        with open(summary_file, "a", encoding="utf-8") as handle:
            handle.write(report)
    return 0 if all(c.ok for c in checks) else 1


if __name__ == "__main__":
    sys.exit(main())
