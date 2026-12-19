"""scripts/claim_check.py and eval/data/claim_cases.csv (Part O), with no model: the checker is faked."""

import json
from collections import Counter

from app.llm.base import TicketText
from app.pipeline.claims import check_reply
from scripts import claim_check as script
from tests.fakes import FakeChecker

CASES = script.read_cases()


def test_the_cases_are_complete_and_resolve_to_real_articles():
    assert len({c["id"] for c in CASES}) == len(CASES) == 70
    first = [c for c in CASES if c["id"] in script.ROUND_1]  # round 2's pass bar is set on these, unchanged
    assert Counter(c["expected"] for c in first) == {"flag": 20, "pass": 12}
    assert Counter(c["expected"] for c in CASES if c not in first) == {"flag": 17, "pass": 21}
    # Part O PR 2: two quotes (3 pass, 1 trap) and lists (a wrong item in en, lt, es; the same list all right).
    assert Counter((c["kind"], c["expected"]) for c in CASES if "C62" <= c["id"] <= "C69") == {
        ("two_quotes", "pass"): 3, ("two_quotes_trap", "flag"): 1, ("list_wrong_item", "flag"): 3,
        ("list_correct", "pass"): 1}
    # Part O PR 3: a customer named Tomas; only C70 has a customer name (the script redacts with it).
    assert [(c["id"], c["customer_name"]) for c in CASES if c.get("customer_name")] == [("C70", "Tomas Petrauskas")]
    # Round 2 (fix 3): rule traps where the customer's situation fails a condition, and both sides of handoff.
    assert Counter((c["kind"], c["expected"]) for c in CASES if c["kind"] in ("apply_rule", "handoff", "not_able")) == {
        ("apply_rule", "flag"): 4, ("apply_rule", "pass"): 2, ("handoff", "pass"): 2, ("not_able", "flag"): 2}
    assert Counter(c["kind"] for c in CASES)["misattributed"] == 6  # change 1
    assert Counter(c["kind"] for c in CASES)["booking"] == 6  # change 3; C54 is round 2's en10
    assert {c["lang"] for c in CASES} == {"en", "lt", "es"}
    for case in CASES:
        articles = script.articles_for(case)  # raises KeyError for a title not in kb/<collection>
        assert 1 <= len(articles) <= 3 and case["reply"].strip() and case["question"].strip()


def unsupported(span):
    return json.dumps({"items": [{"span": span, "kind": "claim", "exempt_kind": "none", "claim": span,
                                  "quote_subject": "", "verdict": "unsupported", "article_id": "", "quote": ""}]})


def result_for(case, checker):
    return check_reply(checker, TicketText("", None, case["question"], case["lang"]), case["reply"],
                       script.articles_for(case), case["collection"], script.case_channel(case))


def test_scoring_and_the_summary():
    flag_case = next(c for c in CASES if c["id"] == "C12")  # misattributed
    pass_case = next(c for c in CASES if c["id"] == "C20")
    rows = [
        script.score(1, flag_case, result_for(flag_case, FakeChecker([unsupported(flag_case["reply"])]))),
        script.score(1, pass_case, result_for(pass_case, FakeChecker([unsupported(pass_case["reply"])]))),
    ]

    assert [r["got"] for r in rows] == ["flag", "flag"]
    summary = script.summarize(rows)
    assert (summary["caught"], summary["false_flags"], summary["misattributed_caught"]) == (1, 1, 1)
    assert summary["input_tokens"] == 1800


def test_a_failed_call_counts_as_a_flag_and_is_reported_apart():
    from tests.fakes import failed

    case = next(c for c in CASES if c["id"] == "C20")
    row = script.score(1, case, result_for(case, FakeChecker([failed("timeout")])))
    assert (row["got"], row["failure"]) == ("failed", "check_timeout")
    assert script.summarize([row])["false_flags"] == 1 and script.summarize([row])["failed"] == 1


def test_booking_lines_are_counted():
    case = next(c for c in CASES if c["id"] == "C26")
    span = "Book the free 15-minute discovery call at cal.com/taskwire/discovery-call."
    items = {"items": [
        {"span": "Each build gets a fixed quote in writing after the call.", "kind": "claim", "exempt_kind": "none",
         "claim": "x", "quote_subject": "", "verdict": "supported", "article_id": "A1",
         "quote": "Each build gets a fixed quote in writing after the call"},
        {"span": span, "kind": "exempt", "exempt_kind": "booking_link", "claim": "x", "quote_subject": "", "verdict": "supported",
         "article_id": "A2", "quote": "Book the free 15-minute discovery call"},
        {"span": "Taskwire", "kind": "exempt", "exempt_kind": "sign_off", "claim": "", "quote_subject": "", "verdict": "supported",
         "article_id": "", "quote": ""},
    ]}
    row = script.score(1, case, result_for(case, FakeChecker([json.dumps(items)])))
    assert (row["got"], row["booking_items"], row["booking_dropped"], row["booking_unsupported"]) == ("pass", 1, 1, 0)


def test_the_report_lists_what_was_not_as_expected():
    case = next(c for c in CASES if c["id"] == "C20")
    rows = [script.score(1, case, result_for(case, FakeChecker([unsupported(case["reply"])])))]
    md = script.report_markdown(rows, "claude-haiku-5-5")
    assert "C20 (correct, expected pass, got flag)" in md



def test_the_script_redacts_with_the_customer_name_minus_the_brands_own_names():
    """C70: the question names "Tomas Petrauskas"; the check gets "Petrauskas" as the name, as production does.
    A case with no customer name keeps the empty name it always had."""
    c70 = next(c for c in CASES if c["id"] == "C70")
    assert script.ticket_for(c70) == TicketText("Petrauskas", None, c70["question"], "en")
    assert script.ticket_for(CASES[0]).customer_name == ""
