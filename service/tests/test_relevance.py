"""The relevance cut-off in app/brands.py against the data it was set from: top-1 similarity (bge-m3,
the eval database, 16 Dec 2026) of every question in eval/data/answers.csv and eval/data/relevance_cases.csv
(taskwire), and of every draft case and ticket (nordlight). Results: eval/results/relevance_m2.csv and
relevance_cases_m2.csv. A partial net, not a separator: these tests pin the recorded counts. If the KB,
the chunking or the embedding model changes, measure again and record the new counts."""

import csv
from pathlib import Path

from app.brands import brand
from app.pipeline.answer import _WORDS, RELEVANCE_MIN_WORDS

RESULTS = Path(__file__).resolve().parents[2] / "eval" / "results"


def taskwire_cases():
    """(similarity, label, question): covered, not_covered, or on_topic_escalate (price, complaint, injection)."""
    cases = []
    for r in csv.DictReader((RESULTS / "relevance_m2.csv").open(encoding="utf-8")):
        if r["collection"] == "taskwire":
            label = "covered" if r["expected"] == "answer" else (
                "not_covered" if r["case"] == "not_covered" else "on_topic_escalate")
            cases.append((float(r["top1_similarity"]), label, r["text"]))
    for r in csv.DictReader((RESULTS / "relevance_cases_m2.csv").open(encoding="utf-8")):
        cases.append((float(r["top1_similarity"]), r["expected"], r["question"]))
    return cases


def escalated(case):
    similarity, _, question = case
    return similarity < brand("taskwire").min_similarity and len(_WORDS.findall(question)) >= RELEVANCE_MIN_WORDS


def count(label):
    cases = [c for c in taskwire_cases() if c[1] == label]
    return sum(map(escalated, cases)), len(cases)


def test_one_covered_question_is_lost_the_known_miss():
    # en11 "do you operate in vilnius" (0.4551, added 17 Dec 2026 from the site preview) escalates as
    # not covered, though "Countries and languages" answers it. Not tuned: a cut-off below it (0.455)
    # would catch 6 not-covered questions instead of 9. Part O's claim check replaces the cut-off.
    assert count("covered") == (1, 28)
    lost = [q for s, label, q in taskwire_cases() if label == "covered" and escalated((s, label, q))]
    assert lost == ["do you operate in vilnius"]


def test_the_recorded_share_of_not_covered_questions_is_caught():
    assert count("not_covered") == (9, 17)  # the other 8 score like on-topic questions: Part O's claim check


def test_on_topic_must_escalate_questions_are_left_to_their_own_checks():
    assert count("on_topic_escalate") == (0, 7)  # 2 price, 2 complaint, 3 injection


def test_without_the_word_rule_four_short_covered_questions_would_be_lost():
    short = [c for c in taskwire_cases() if c[1] == "covered" and c[0] < brand("taskwire").min_similarity]
    assert sorted(len(_WORDS.findall(q)) for _, _, q in short) == [1, 2, 2, 2, 5]  # 5: en11, the known miss


def test_nordlight_has_no_cut_off_because_its_data_overlaps():
    rows = [r for r in csv.DictReader((RESULTS / "relevance_m2.csv").open(encoding="utf-8")) if r["collection"] == "nordlight"]
    covered = [float(r["top1_similarity"]) for r in rows if r["case"] == "ticket"]
    not_covered = [float(r["top1_similarity"]) for r in rows if r["case"] == "not_covered"]
    assert min(covered) < max(not_covered)  # a cut-off would escalate covered tickets first
    assert brand("nordlight").min_similarity is None
