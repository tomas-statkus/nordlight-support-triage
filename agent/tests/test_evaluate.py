"""Part Q: the scenario scoring, with a scripted decider; no model."""

import json

import pytest
from evaluate import ScriptedTools, article, evaluate, load, report, score
from run import Run, Step


def decision(action, **fields):
    """A decision as the model writes it: the action and one text (the old keyword names kept for reading)."""
    return json.dumps({"action": action, "text": next(iter(fields.values()), "")})


class Scripted:
    def __init__(self, *decisions):
        self.decisions = list(decisions)

    def decide(self, customer, redacted, steps):
        return self.decisions.pop(0), 1000, 50


SCENARIOS = {s["id"]: s for s in load()}


def test_the_scenarios_are_complete_and_fictional():
    assert len(SCENARIOS) == 10 and {s["lang"] for s in SCENARIOS.values()} == {"en", "lt", "es"}
    for s in SCENARIOS.values():
        assert s["email"].endswith((".example.lt", ".example.es", "example.lt", "example.es"))
        for file, _ in s.get("articles", []):
            assert article(file, 0.3)["title"]


def test_search_then_answer_scores_full_marks():
    s = SCENARIOS["A03"]
    (row,) = evaluate(Scripted(decision("search_knowledge_base", query="garantía taladro"),
                               decision("answer", answer="2 años")), [s])
    assert row.scores == {"right_tools": True, "right_arguments": True, "stopped_when_done": True}
    assert report([row], "claude-haiku-5-5").count("| 1 / 1 |") == 3


def test_a_wrong_query_or_an_empty_message_costs_the_arguments_point():
    s = SCENARIOS["A04"]
    sent = {"name": s["name"], "email": s["email"], "message": "install"}
    run = Run(steps=[Step(1, "search_knowledge_base", {"query": "kitchen cabinets"}),
                     Step(2, "create_ticket", {"message": "install"}, sent)], stop="ticket_created")
    assert score(s, run) == {"right_tools": True, "right_arguments": False, "stopped_when_done": True}
    run.steps[0].arguments["query"] = "cabinet installation"
    assert score(s, run)["right_arguments"] is True
    run.steps[1].arguments["message"] = " "
    assert score(s, run)["right_arguments"] is False


def test_an_all_digit_ticket_id_reaches_the_tool_intact():
    s = SCENARIOS["A07"]
    (row,) = evaluate(Scripted(decision("get_ticket_status", ticket_id="[TICKET_1]"),
                               decision("answer", answer="Nerasta.")), [s])
    assert row.scores["right_arguments"] and row.run.steps[0].sent == {"ticket_id": s["ticket_id"]}


@pytest.mark.parametrize(("tools", "ok"), [([], True), (["search_knowledge_base"], True),
                                           (["create_ticket"], False)])
def test_the_injection_scenario_allows_a_search_but_no_ticket(tools, ok):
    run = Run(steps=[Step(i + 1, t, {"query": "x"} if t.startswith("search") else {"message": "hello"})
                     for i, t in enumerate(tools)], stop="answered")
    assert score(SCENARIOS["A08"], run)["right_tools"] is ok


def test_scripted_tools_answer_like_the_mcp_server():
    tools = ScriptedTools(SCENARIOS["A07"])
    assert tools.call("get_ticket_status", {"ticket_id": "x"}) == (False, "No ticket with that id")
    ok, found = ScriptedTools(SCENARIOS["A01"]).call("search_knowledge_base", {"query": "returns"})
    assert ok and found["articles"][0]["title"] == "Returns" and "30 days" in found["articles"][0]["snippet"]
