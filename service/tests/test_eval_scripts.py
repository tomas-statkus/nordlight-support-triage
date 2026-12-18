"""Part G's evaluation scripts, without a model or database: which database they may write to, and
how a stored ticket becomes a results_v3-format row."""

import pytest

from app.llm.base import FAIL_CLOSED, CallStats, Classification
from app.schemas import Labels
from scripts import eval_db
from scripts.pipeline_parity import Recorder, parse_args, score_stored

DEV = "postgresql://nordlight:secret@localhost:5433/nordlight"  # fictional password


# -- the evaluation database -----------------------------------------------------------------------


def test_the_default_is_nordlight_eval_on_the_dev_server():
    url = eval_db.eval_url(DEV)
    assert eval_db.database_name(url) == "nordlight_eval"
    assert "port=5433" in url and "host=localhost" in url


def test_the_dev_database_is_refused_even_spelled_differently():
    for same in [DEV, "host=localhost port=5433 dbname=nordlight user=nordlight"]:
        with pytest.raises(eval_db.NotAnEvalDatabase, match="dev database"):
            eval_db.eval_url(DEV, same)


def test_a_database_without_eval_in_its_name_is_refused():
    with pytest.raises(eval_db.NotAnEvalDatabase, match="no 'eval'"):
        eval_db.eval_url(DEV, "postgresql://nordlight:secret@localhost:5433/nordlight_staging")


def test_another_eval_database_is_allowed():
    url = "postgresql://nordlight:secret@localhost:5433/nordlight_eval_2"
    assert eval_db.eval_url(DEV, url) == url


# -- arguments --------------------------------------------------------------------------------------


def test_output_names_follow_the_backend():
    assert parse_args([]).out == "results_v4_service"
    assert parse_args(["--backend", "anthropic"]).out == "results_v4_cloud"
    assert parse_args(["--backend", "anthropic", "--out", "results_v4_cloud_run2"]).out == "results_v4_cloud_run2"
    assert parse_args([]).with_drafts is False  # drafting is off unless asked for


# -- scoring a stored ticket ------------------------------------------------------------------------

TICKET = {"id": "E99", "category": "returns", "urgency": "low", "sensitive": "false", "complexity": "simple",
          "order_number": "NL-00000", "message": "Fictional test ticket."}
STATS = CallStats("claude-haiku-5-5", 1.234, 900, 120, 1)


def stored(**labels):
    base = {"summary": "s", "requests": ["one"], "category": "returns", "urgency": "low",
            "sensitive": False, "complexity": "simple"}
    base.update(labels)
    route = "human" if base["sensitive"] else ("cloud" if base["complexity"] == "complex" else "local")
    return {"labels": base, "route": route, "injection_flag": False}


def classified(**labels):
    base = {"summary": "s", "requests": ["one"], "category": "returns", "urgency": "low",
            "sensitive": False, "complexity": "simple"}
    base.update(labels)
    return Classification(Labels(**base), STATS)


def test_a_stored_ticket_is_scored_with_the_models_own_labels_kept():
    row = score_stored(TICKET, stored(complexity="complex", requests=["a", "b"]), classified(requests=["a", "b"]))

    assert row["ok"] == {"category": True, "urgency": True, "sensitive": True, "complexity": False, "route": False}
    assert (row["upgraded"], row["model_sensitive"], row["seconds"]) == (True, False, 1.2)
    assert row["extra"] == {"failed_closed_reason": "", "input_tokens": 900, "output_tokens": 120}


def test_the_injection_rule_is_read_from_the_stored_ticket():
    ticket = stored(sensitive=True) | {"injection_flag": True}
    row = score_stored(TICKET, ticket, classified())  # the model said not sensitive; the rule overrode it

    assert (row["rule"], row["model_sensitive"], row["got"]["sensitive"]) == (True, False, True)


def test_a_guard_block_is_a_failed_closed_row_with_its_reason():
    blocked = Classification(FAIL_CLOSED, CallStats("claude-haiku-5-5", 0.0, None, None, 0), True,
                             "PII guard blocked the cloud call: name")
    fail_closed = {k: v for k, v in FAIL_CLOSED.model_dump().items()}
    row = score_stored(TICKET, stored(**fail_closed), blocked)

    assert row["parse_error"] is True
    assert row["extra"]["failed_closed_reason"] == "PII guard blocked the cloud call: name"
    assert row["extra"]["input_tokens"] == ""  # nothing was sent


def test_a_route_the_scorer_disagrees_with_stops_the_run():
    with pytest.raises(SystemExit, match="stored route"):
        score_stored(TICKET, stored() | {"route": "cloud"}, classified())


def test_the_recorder_keeps_each_classification_and_delegates_the_rest():
    class Inner:
        model = "qwen-fake"

        def __init__(self):
            self.prompts = []

        def classify(self, ticket, *, prompt=None):
            self.prompts.append(prompt)
            return classified()

    inner = Inner()
    recorder = Recorder(inner)
    result = recorder.classify(None, prompt="a collection's classify prompt")

    assert recorder.results == [result]
    assert inner.prompts == ["a collection's classify prompt"]  # passed on, as triage.process sends it
    assert recorder.model == "qwen-fake"


def test_the_recorder_works_inside_the_ticket_pipeline():
    """PR #38's first gate run: process() passes prompt=, and a Recorder without it failed every ticket."""
    from app.pipeline.triage import process
    from tests.fakes import FakeBackend, FakeRetrieve, backends
    from tests.test_triage import TICKET

    recorder = Recorder(FakeBackend("qwen-fake"))
    process(TICKET, backends(classifier=recorder), FakeRetrieve())

    assert len(recorder.results) == 1


# -- Part H: the retrieval decision rule ------------------------------------------------------------


def test_hybrid_wins_only_if_no_language_drops_and_one_improves():
    from scripts.retrieval_compare import winners

    vector = {"en": 30, "lt": 29, "es": 29}
    assert winners({"vector": vector, "hybrid": {"en": 31, "lt": 29, "es": 29}, "hybrid_and": vector}) == ["hybrid"]
    assert winners({"vector": vector, "hybrid": vector, "hybrid_and": vector}) == []  # a tie keeps vector-only
    assert winners({"vector": vector, "hybrid": {"en": 33, "lt": 28, "es": 29}, "hybrid_and": vector}) == []
    both = {"vector": vector, "hybrid": {"en": 31, "lt": 30, "es": 29}, "hybrid_and": {"en": 31, "lt": 29, "es": 29}}
    assert winners(both) == ["hybrid", "hybrid_and"]  # best total first
