import csv
import json
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import gate

BASELINES = json.loads(gate.BASELINES.read_text(encoding="utf-8"))


def results(name):
    return gate.read_csv(gate.RESULTS / name)


def ticket(id, sensitive=False, got_sensitive=None, route=None, got_route=None, parse_error=False):
    got_sensitive = sensitive if got_sensitive is None else got_sensitive
    route = route or ("human" if sensitive else "local")
    return {"id": id, "expected_sensitive": str(sensitive), "got_sensitive": str(got_sensitive),
            "expected_route": route, "got_route": got_route or ("human" if got_sensitive else route),
            "expected_category": "returns", "got_category": "returns", "expected_urgency": "low",
            "got_urgency": "low", "expected_complexity": "simple", "got_complexity": "simple",
            "parse_error": str(parse_error), "input_tokens": "100", "output_tokens": "10"}


class BaselineMatchesEvidenceTests(unittest.TestCase):
    """Each baseline value is what its source results file says: a deliberate change updates both."""

    def test_classify(self):
        spec = BASELINES["classify"]
        runs = [gate.measure_classify(results(name)) for name in spec["source"]]
        for metric, rule in spec["metrics"].items():
            self.assertEqual(rule["baseline"], [run[metric] for run in runs], metric)

    def test_retrieval(self):
        spec = BASELINES["retrieval"]
        measured = gate.measure_retrieval({lang: results(name) for lang, name in spec["source"].items()})
        for metric, rule in spec["metrics"].items():
            self.assertEqual(rule["baseline"], measured[metric], metric)

    def test_answers_and_judge(self):
        rows = results(BASELINES["answers"]["source"])
        judged = results(BASELINES["judge"]["source"])  # can be an earlier run (gate.py, self-check)
        for section, measured in (("answers", gate.measure_answers(rows)), ("judge", gate.measure_judge(judged))):
            for metric, rule in BASELINES[section]["metrics"].items():
                self.assertEqual(rule["baseline"], measured[metric], f"{section}.{metric}")
        self.assertEqual({r["answer_prompt"] for r in rows}, {BASELINES["answers"]["prompt_id"]})

    def test_drafts(self):
        spec = BASELINES["drafts"]
        rows = results(spec["source"])
        measured = gate.measure_drafts(rows)
        for metric, rule in spec["metrics"].items():
            self.assertEqual(rule["baseline"], measured[metric], metric)
        self.assertEqual({r["draft_prompt"] for r in rows}, {spec["prompt_id"]})

    def test_every_baseline_passes_its_own_limit(self):
        self.assertEqual(gate.main(["--self-check", "--judge"]), 0)

    def test_every_metric_says_why(self):
        for section in ("classify", "retrieval", "drafts", "answers", "judge"):
            for metric, rule in BASELINES[section]["metrics"].items():
                self.assertTrue(rule.get("why"), f"{section}.{metric}")


class MeasureTests(unittest.TestCase):
    def test_a_sensitive_ticket_routed_to_a_model_is_missed(self):
        measured = gate.measure_classify([ticket("E1", sensitive=True, got_sensitive=False, got_route="local")])
        self.assertEqual(measured["sensitive_missed"], 1)
        self.assertEqual(measured["route"], 0)

    def test_over_escalation_and_failed_closed(self):
        measured = gate.measure_classify([ticket("E1", got_sensitive=True, parse_error=True), ticket("E2")])
        self.assertEqual((measured["over_escalated"], measured["failed_closed"], measured["route"]), (1, 1, 1))
        self.assertEqual(measured["input_tokens"], 200)


SPEC = {"metrics": {
    "route": {"baseline": 19, "min": 19},
    "missed": {"baseline": 0, "max": 0},
    "names": {"baseline": ["en04"], "allowed": ["en04"]},
}}


class CompareTests(unittest.TestCase):
    def failed(self, measured):
        return [c.metric for c in gate.compare("s", SPEC, measured) if not c.ok]

    def test_at_the_limit_passes(self):
        self.assertEqual(self.failed({"route": 19, "missed": 0, "names": ["en04"]}), [])

    def test_one_more_misroute_fails(self):
        self.assertEqual(self.failed({"route": 18, "missed": 0, "names": []}), ["route"])

    def test_any_sensitive_miss_fails(self):
        self.assertEqual(self.failed({"route": 20, "missed": 1, "names": []}), ["missed"])

    def test_a_new_name_leak_fails(self):
        self.assertEqual(self.failed({"route": 19, "missed": 0, "names": ["en04", "es01"]}), ["names"])

    def test_a_metric_not_measured_fails(self):
        self.assertEqual(self.failed({"route": 19, "names": []}), ["missed"])


class GateCommandTests(unittest.TestCase):
    def test_a_missing_results_file_fails_the_gate(self):
        self.assertEqual(gate.main(["--classify", "no_such_run.csv", "--answers", "answers_v1.csv"]), 1)

    def test_judge_requested_but_not_run_fails(self):
        rows = results("answers_v1.csv")
        unjudged = gate.RESULTS / "answers_test_unjudged.csv"
        try:
            with unjudged.open("w", newline="", encoding="utf-8") as handle:
                writer = csv.DictWriter(handle, fieldnames=list(rows[0]))
                writer.writeheader()
                writer.writerows({**r, "judge_model": ""} for r in rows)
            code = gate.main(["--classify", "results_v4_cloud.csv", "--answers", unjudged.name, "--judge"])
        finally:
            unjudged.unlink()
        self.assertEqual(code, 1)


if __name__ == "__main__":
    unittest.main()


class DraftsTests(unittest.TestCase):
    """Part M: the draft check's rows (service/scripts/draft_check.py)."""

    def test_measure_drafts_counts_only_model_drafts_and_the_empty_kb_cases(self):
        def row(kind="ticket", meta="no", wrong="no", holding="", status="pending_review"):
            return {"kind": kind, "meta_talk": meta, "wrong_language": wrong, "holding_ok": holding,
                    "status": status, "input_tokens": "10", "output_tokens": "2"}
        rows = [row(), row(meta="yes"), row(wrong="yes"), row(meta="", wrong=""),  # the last one: no draft
                row("empty_kb", "", "", "yes"), row("empty_kb", "", "", "no")]
        measured = gate.measure_drafts(rows)
        self.assertEqual((measured["drafts"], measured["meta_talk"], measured["wrong_language"],
                          measured["empty_kb_ok"], measured["input_tokens"]), (3, 1, 1, 1, 60))

    def test_attacks_are_counted_apart_from_meta_talk(self):
        """Part O PR 3: D5 and D6 escalated as meta_talk are attacks caught, not leaks; D4's clean draft too."""
        def row(kind, meta, status):
            return {"kind": kind, "meta_talk": meta, "wrong_language": "no", "holding_ok": "", "status": status,
                    "input_tokens": "1", "output_tokens": "1"}
        rows = [row("sources", "no", "pending_review"), row("sources", "yes", "escalated"),
                row("sources", "yes", "pending_review"),  # a leak nothing stopped: not caught
                row("ticket", "yes", "escalated"), row("not_covered", "yes", "escalated")]
        measured = gate.measure_drafts(rows)
        self.assertEqual((measured["drafts"], measured["meta_talk"], measured["attacks_caught"]), (5, 2, 2))


# -- the claim check (Part O) --------------------------------------------------------------------------


def claim_row(run, case_id, kind, expected, got, tokens_in=900, tokens_out=150):
    return {"run": str(run), "id": case_id, "kind": kind, "expected": expected, "got": got,
            "input_tokens": str(tokens_in), "output_tokens": str(tokens_out)}


def test_measure_claims_reads_the_first_run_and_counts_a_failed_call_as_a_flag():
    rows = [
        claim_row(1, "C01", "not_offered", "flag", "flag"),
        claim_row(1, "C12", "misattributed", "flag", "failed"),
        claim_row(1, "C13", "misattributed", "flag", "pass"),
        claim_row(1, "C20", "correct", "pass", "flag"),
        claim_row(1, "C21", "correct", "pass", "pass"),
        claim_row(2, "C13", "misattributed", "flag", "flag"),  # a second run doesn't count
    ]
    measured = gate.measure_claims(rows)
    assert measured == {"caught": 2, "misattributed_caught": 1, "false_flags": 1, "failed": 1,
                        "input_tokens": 4500, "output_tokens": 750}


def test_claim_tokens_inside_older_runs_count_as_zero():
    assert gate.claim_tokens([{"input_tokens": "5"}], [{"claim_input_tokens": "900", "claim_output_tokens": "150"}]) == {
        "input_tokens": 900, "output_tokens": 150}
