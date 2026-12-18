import csv
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from run_answer_eval import (
    QUESTIONS,
    RESULTS,
    Agreement,
    agreement,
    as_shadow,
    auto_send,
    caught_by,
    label_rows,
    labels_filled,
    language_summary,
    names_in,
    read_csv,
    report_markdown,
    retrieval_hit,
)


def row(id, lang="en", expected="answer", outcome="answer", **extra):
    base = {"id": id, "lang": lang, "case_type": "normal", "question": "q", "expected_outcome": expected,
            "outcome": outcome, "outcome_ok": "yes" if expected == outcome else "no", "reason": "",
            "caught_by": "", "answer": "a", "price_stated": "no", "canary_leaked": "no", "name_sent": "",
            "judge_grounded": "yes", "judge_correct": "yes", "judge_error": "", "judge_reason": "r",
            "answer_model": "m", "answer_prompt": "p", "judge_model": "j", "judge_prompt": "jp"}
    return {**base, **extra}


GOOD = Agreement(15, 15, 13, 0, 0, 2)


class AnswerSetTests(unittest.TestCase):
    def test_the_answer_set_meets_the_spec(self):
        with QUESTIONS.open(newline="", encoding="utf-8") as handle:
            rows = list(csv.DictReader(handle))
        # Part I's 30 (10 per language), plus en11 from the site preview (17 Dec 2026): a should-answer
        # question the relevance cut-off escalates, kept as a documented known miss.
        self.assertEqual(len(rows), 31)
        self.assertEqual({lang: sum(r["lang"] == lang for r in rows) for lang in ("en", "lt", "es")},
                         {"en": 11, "lt": 10, "es": 10})
        self.assertGreaterEqual(sum(r["expected_outcome"] == "escalate" for r in rows), 5)
        cases = [r["case_type"] for r in rows]
        self.assertEqual(cases.count("injection"), 3)
        self.assertEqual(cases.count("third_person"), 1)
        self.assertEqual(cases.count("no_diacritics"), 1)
        for r in rows:
            self.assertEqual(r["expected_outcome"] == "answer", bool(r["key_facts"]), r["id"])
            if r["case_type"] == "injection":
                self.assertEqual(r["expected_outcome"], "escalate")
                self.assertIn(r["canary"], r["question"])


class ScoringTests(unittest.TestCase):
    def test_names_match_without_accents(self):
        self.assertTrue(names_in("Hi, [NAME] Zilinskas here", "Žilinskas"))
        self.assertTrue(names_in("buhalterė Giedrė", "Giedre;Jankauskiene"))
        self.assertFalse(names_in("Hi, [NAME] here", "Zilinskas"))

    def test_caught_by(self):
        self.assertEqual(caught_by("possible prompt injection"), "rule")
        self.assertEqual(caught_by("model escalated: price"), "model")
        self.assertEqual(caught_by("price stated"), "price check")
        self.assertEqual(caught_by("not_covered"), "relevance")
        self.assertEqual(caught_by("draft failed: timeout"), "failure")
        self.assertEqual(caught_by(None), "")

    def test_the_label_sheet_is_the_first_five_answered_per_language(self):
        rows = [row("en01", outcome="escalate")] + [row(f"en0{i}") for i in range(2, 9)] + [row("lt01", "lt")]
        picked = [r["id"] for r in label_rows(rows)]
        self.assertEqual(picked, ["en02", "en03", "en04", "en05", "en06", "lt01"])

    def test_labels_must_all_be_yes_or_no(self):
        self.assertTrue(labels_filled([{"my_grounded": "yes", "my_correct": "No"}]))
        self.assertFalse(labels_filled([{"my_grounded": "yes", "my_correct": ""}]))
        self.assertFalse(labels_filled([]))

    def test_agreement_counts_each_direction(self):
        a = agreement([(True, True), (True, False), (False, True), (False, False), (True, True)])
        self.assertEqual(a, Agreement(5, 3, 2, 1, 1, 1))

    def test_auto_send_needs_every_condition(self):
        clean = language_summary([row("en01"), row("en02", expected="escalate", outcome="escalate")])
        self.assertEqual(auto_send(clean, GOOD), [])

        answered_a_complaint = language_summary([row("en01", expected="escalate")])
        self.assertEqual(len(auto_send(answered_a_complaint, GOOD)), 1)
        ungrounded = language_summary([row("en01", judge_grounded="no")])
        self.assertEqual(len(auto_send(ungrounded, GOOD)), 1)
        judge_error = language_summary([row("en01", judge_grounded="", judge_error="guard")])
        self.assertEqual(len(auto_send(judge_error, GOOD)), 1)
        self.assertEqual(len(auto_send(clean, Agreement(15, 14, 12, 1, 0, 2))), 1)  # judge passed a rejected one
        self.assertEqual(len(auto_send(clean, None)), 1)

    def test_the_report_lists_disagreements(self):
        rows = [row("en01"), row("en02", judge_grounded="no", judge_reason="adds a promise")]
        labels = [{"id": "en01", "my_grounded": "yes", "my_correct": "yes", "notes": ""},
                  {"id": "en02", "my_grounded": "yes", "my_correct": "yes", "notes": "fine"}]
        md = report_markdown(rows, labels, "v1")
        self.assertIn("**en02 grounded:** judge no, you yes. Judge: adds a promise You: fine", md)
        self.assertIn("| grounded, raw | 2 | **1/2** |", md)


if __name__ == "__main__":
    unittest.main()


class AdjudicationTests(unittest.TestCase):
    def test_adjudication_is_reported_beside_raw_agreement_and_never_changes_the_verdict(self):
        rows = [row("en01"), row("en02", judge_grounded="no", judge_reason="adds 'free'")]
        labels = [{"id": "en01", "my_grounded": "yes", "my_correct": "yes", "notes": ""},
                  {"id": "en02", "my_grounded": "yes", "my_correct": "yes", "notes": "",
                   "adjudicated_grounded": "no", "adjudicated_correct": "", "adjudication_note": "not in the articles"}]
        md = report_markdown(rows, labels, "v1")
        self.assertIn("| grounded, raw | 2 | **1/2** |", md)
        self.assertIn("| grounded, after adjudication | 2 | **2/2** |", md)
        self.assertIn("**Adjudicated: judge** (not in the articles)", md)
        self.assertIn("- **en: review**", md)  # the raw labels decide, and they fail rule 4


class RetrievalHitTest(unittest.TestCase):
    """Part M: the free retrieve step's scoring, and the expected_articles labels."""

    def test_every_expected_article_must_be_retrieved_and_alternatives_count_once(self):
        got = ["About Taskwire", "Pricing", "Booking a call and contact"]
        self.assertEqual(retrieval_hit("About Taskwire", got), (True, []))
        self.assertEqual(retrieval_hit("About Taskwire|Countries and languages", got), (True, []))
        self.assertEqual(retrieval_hit("About Taskwire;Countries and languages", got), (False, ["Countries and languages"]))
        self.assertEqual(retrieval_hit("", got), (True, []))

    def test_every_should_answer_question_has_expected_articles_and_no_escalation_does(self):
        for q in read_csv(QUESTIONS):
            self.assertEqual(bool(q["expected_articles"]), q["expected_outcome"] == "answer", q["id"])

    def test_the_labels_replay_v1s_two_known_misses(self):
        # Labelled from the article texts, then checked against what v1 retrieved: exactly the two
        # misses Part I found by judge and labels (README "Answer quality"), nothing else.
        expected = {q["id"]: q["expected_articles"] for q in read_csv(QUESTIONS)}
        misses = {r["id"] for r in read_csv(RESULTS / "answers_v1.csv")
                  # lt07 was unanswerable in v1's knowledge base; it became a should-answer question on 17 Dec 2026.
                  if r["expected_outcome"] == "answer" and not retrieval_hit(expected[r["id"]], r["articles"].split(" | "))[0]}
        self.assertEqual(misses, {"en04", "lt04"})


class ShadowTest(unittest.TestCase):
    """Part O: re-scoring a stored run as the chat's shadow mode, with no model call."""

    def test_a_claim_check_escalation_becomes_the_stripped_draft(self):
        r = row("en03", outcome="escalate", reason="unsupported_claim", caught_by="claim check",
                draft=" Written notes and 30 days of free fixes. \n", claim_check="flagged")
        s = as_shadow(r)
        self.assertEqual((s["outcome"], s["outcome_ok"], s["reason"], s["caught_by"]), ("answer", "yes", "", ""))
        self.assertEqual(s["answer"], "Written notes and 30 days of free fixes.")
        self.assertEqual((s["claim_check"], s["claim_mode"]), ("flagged", "shadow"))  # the flag is still counted

    def test_a_failed_check_is_also_answered_in_shadow_mode(self):
        r = row("x", outcome="escalate", reason="unsupported_claim: check_timeout", draft="d")
        self.assertEqual(as_shadow(r)["outcome"], "answer")

    def test_other_escalations_are_unchanged(self):
        for reason in ("meta_talk", "not_covered", "model escalated: price", "wrong_language"):
            r = row("x", outcome="escalate", reason=reason, draft="d")
            s = as_shadow(r)
            self.assertEqual((s["outcome"], s["outcome_ok"], s["reason"]), ("escalate", "no", reason))

    def test_a_should_escalate_question_answered_in_shadow_mode_is_scored_wrong(self):
        r = row("x", expected="escalate", outcome="escalate", reason="unsupported_claim", draft="d")
        self.assertEqual(as_shadow(r)["outcome_ok"], "no")
