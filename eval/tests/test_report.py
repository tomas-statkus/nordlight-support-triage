"""run_eval's report writers (split out of main() in Part G): rebuilt from results_v3's own rows they
give back results_v3.csv byte for byte, and results_v3.md apart from the date, so the v4 files the
service scripts write with them are in the same format."""
import csv
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import run_eval

V3_CSV = run_eval.RESULTS_DIR / "results_v3.csv"
V3_MD = run_eval.RESULTS_DIR / "results_v3.md"
V3_MODEL_LINE = "`qwen3.5:4b` via Ollama, `think: false`, temperature 0, JSON schema"


def v3_rows():
    with open(run_eval.DATA_DIR / "tickets.csv", newline="", encoding="utf-8") as f:
        tickets = {t["id"]: t for t in csv.DictReader(f)}
    with open(V3_CSV, newline="", encoding="utf-8") as f:
        stored = list(csv.DictReader(f))
    rows = []
    for row in stored:
        got = {field: row[f"got_{field}"] for field in run_eval.FIELDS}
        got["sensitive"] = run_eval.to_bool(got["sensitive"])
        got["requests"] = [r for r in row["requests"].split(" | ") if r]
        got["summary"] = row["summary"]
        rows.append(run_eval.score(
            tickets[row["id"]], got, float(row["seconds"]), run_eval.to_bool(row["parse_error"]),
            run_eval.to_bool(row["model_sensitive"]), run_eval.to_bool(row["injection_rule"]),
            upgraded=False,  # not stored in the CSV; only the "Requests rule" line uses it
        ))
    return rows


class ReportTests(unittest.TestCase):
    def test_csv_is_results_v3_byte_for_byte(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "out.csv"
            run_eval.write_csv(v3_rows(), path)
            self.assertEqual(path.read_bytes(), V3_CSV.read_bytes())

    def test_markdown_is_results_v3_apart_from_the_date_and_upgrades(self):
        def comparable(text):
            return [line for line in text.splitlines()
                    if not line.startswith(("- **Date:**", "- **Requests rule:**"))]

        markdown = run_eval.report_markdown(v3_rows(), V3_MODEL_LINE, "98522427")
        self.assertEqual(comparable(markdown), comparable(V3_MD.read_text(encoding="utf-8")))

    def test_extra_columns_follow_the_v3_ones(self):
        rows = v3_rows()[:2]
        for r in rows:
            r["extra"] = {"failed_closed_reason": ""}
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "out.csv"
            run_eval.write_csv(rows, path)
            header = path.read_text(encoding="utf-8").splitlines()[0]
        self.assertTrue(header.endswith(",summary,failed_closed_reason"))


def result(ticket_id, parse_error="False", **got):
    labels = {"category": "returns", "urgency": "low", "sensitive": "False", "complexity": "simple", "route": "local"}
    labels.update(got)
    return {"id": ticket_id, "parse_error": parse_error, **{f"got_{k}": v for k, v in labels.items()}}


class LabelChangesTests(unittest.TestCase):
    def test_counts_each_changed_label_per_field(self):
        first = [result("E01"), result("E02"), result("E03")]
        second = [result("E01"), result("E02", urgency="medium"),
                  result("E03", complexity="complex", route="cloud")]

        changes, excluded = run_eval.label_changes(first, second)

        self.assertEqual(changes["urgency"], [("E02", "low", "medium")])
        self.assertEqual(changes["complexity"], [("E03", "simple", "complex")])
        self.assertEqual(changes["route"], [("E03", "local", "cloud")])
        self.assertEqual((changes["category"], changes["sensitive"], excluded), ([], [], []))

    def test_leaves_out_tickets_that_failed_closed_in_either_run(self):
        # A guard block or parse error gives the fail-closed labels: that's not the model changing its mind.
        first = [result("E01"), result("E02")]
        second = [result("E01", parse_error="True", sensitive="True", route="human"), result("E02")]

        changes, excluded = run_eval.label_changes(first, second)

        self.assertEqual(excluded, ["E01"])
        self.assertTrue(all(diffs == [] for diffs in changes.values()))

    def test_refuses_runs_of_different_tickets(self):
        with self.assertRaises(ValueError):
            run_eval.label_changes([result("E01")], [result("E02")])


if __name__ == "__main__":
    unittest.main()
