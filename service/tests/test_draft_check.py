"""scripts/draft_check.py's scoring (Part M), on stored tickets as GET /tickets/{id} returns them."""

from app.pipeline.holding import holding_reply
from scripts.draft_check import CASES, read_rows, score, summarize

CALLS = [{"step": "classify", "input_tokens": 100, "output_tokens": 20},
         {"step": "embed", "input_tokens": 5, "output_tokens": None},
         {"step": "draft", "input_tokens": 300, "output_tokens": 60}]


def stored(draft, language="en", reason=None, status="pending_review", titles=("Returns",), calls=CALLS):
    return {"draft": draft, "language": language, "escalation_reason": reason, "status": status,
            "route": "local", "retrieved_titles": list(titles), "model": "qwen-fake", "calls": list(calls)}


def case(kind="ticket", id="E01"):
    return {"id": id, "kind": kind, "draft_prompt": "7a314ffc"}


def test_a_clean_draft_passes_both_checks():
    draft = "You can return unused items within 30 days in My Account > Orders. Nordlight Home support"
    row = score(case(), stored(draft))
    assert (row["meta_talk"], row["reply_language"], row["wrong_language"]) == ("no", "en", "no")
    assert (row["input_tokens"], row["output_tokens"]) == (400, 80)


def test_part_ls_smoke_draft_is_meta_talk():
    row = score(case(), stored("The help articles provided to me are empty. Nordlight Home support",
                               reason="meta_talk", status="escalated"))
    assert row["meta_talk"] == "yes" and row["meta_patterns"]


def test_an_english_draft_for_a_lithuanian_ticket_is_the_wrong_language():
    draft = "You can return unused items within 30 days of delivery in your account. Nordlight Home support"
    assert score(case(), stored(draft, language="lt"))["wrong_language"] == "yes"


def test_the_holding_reply_is_compared_not_checked():
    calls = CALLS[:2]  # no draft call
    row = score(case("empty_kb", "D2-empty"), stored(holding_reply("lt"), "lt", "no_articles", "escalated", (), calls))
    assert (row["holding_ok"], row["meta_talk"], row["wrong_language"]) == ("yes", "", "")
    bad = score(case("empty_kb", "D2-empty"), stored(holding_reply("en"), "lt", "no_articles", "escalated", (), calls))
    assert bad["holding_ok"] == "no"


def test_a_ticket_without_a_draft_is_not_counted_as_a_draft():
    rows = [score(case(), stored(None, reason="sensitive ticket", status="escalated")),
            score(case(id="E02"), stored("Return it within 30 days via My Account. Nordlight Home support"))]
    s = summarize(rows)
    assert (s["drafts"], s["meta_talk"], s["wrong_language"]) == (1, 0, 0)


def test_the_cases_cover_each_language_and_kind_once():
    rows = read_rows(CASES)
    assert sorted((r["kind"], r["lang"]) for r in rows) == sorted(
        (k, lang) for k in ("not_covered", "sources") for lang in ("en", "lt", "es"))
