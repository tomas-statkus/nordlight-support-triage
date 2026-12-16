"""The relevance cut-off in app/brands.py against the data it was set from (eval/results/relevance_m2.csv):
top-1 similarity of every question in eval/data/answers.csv (taskwire) and every draft case and
ticket (nordlight), bge-m3 on the eval database, 16 Dec 2026. If the KB, the chunking or the embedding
model changes, measure again: these tests only check the numbers in the file."""

import csv
from pathlib import Path

from app.brands import brand

ROWS = list(csv.DictReader((Path(__file__).resolve().parents[2] / "eval" / "results" / "relevance_m2.csv").open(encoding="utf-8")))


def similarities(collection, keep):
    return [float(r["top1_similarity"]) for r in ROWS if r["collection"] == collection and keep(r)]


def test_taskwire_s_cut_off_is_midway_in_a_clean_gap():
    should_answer = similarities("taskwire", lambda r: r["expected"] == "answer")
    not_covered = similarities("taskwire", lambda r: r["case"] == "not_covered")
    assert len(should_answer) == 21 and len(not_covered) == 2
    assert max(not_covered) < brand("taskwire").min_similarity < min(should_answer)
    assert abs(brand("taskwire").min_similarity - (max(not_covered) + min(should_answer)) / 2) < 0.0001


def test_nordlight_has_no_cut_off_because_its_data_overlaps():
    covered = similarities("nordlight", lambda r: r["case"] == "ticket")
    not_covered = similarities("nordlight", lambda r: r["case"] == "not_covered")
    assert min(covered) < max(not_covered)  # a cut-off would escalate covered tickets first
    assert brand("nordlight").min_similarity is None
