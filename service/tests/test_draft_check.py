"""scripts/draft_check.py's scoring (Part M), on stored tickets as GET /tickets/{id} returns them."""

from app.pipeline.holding import holding_reply
from app.pipeline.triage import process
from app.schemas import Ticket
from scripts.draft_check import CASES, TASKWIRE_CASES, read_rows, score, score_taskwire, summarize
from tests.fakes import FakeBackend, FakeRetrieve, backends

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


def test_a_not_covered_holding_reply_is_no_model_draft_and_is_compared():
    """Part O PR 2: the draft model wrote ESCALATE, code stored the holding reply. It isn't the model's text, so
    it isn't checked for meta_talk or counted as a draft; on a not_covered case it must be the exact reply."""
    row = score(case("not_covered", "D3"), stored(holding_reply("es"), "es", "not_covered", "escalated"))
    assert (row["holding_ok"], row["meta_talk"], row["draft_model"]) == ("yes", "", "")
    assert summarize([row])["drafts"] == 0
    worded = score(case("not_covered", "D3"), stored("No tenemos información sobre tarjetas regalo.", "es"))
    assert (worded["holding_ok"], worded["meta_talk"]) == ("no", "yes")


def test_a_ticket_without_a_draft_is_not_counted_as_a_draft():
    rows = [score(case(), stored(None, reason="sensitive ticket", status="escalated")),
            score(case(id="E02"), stored("Return it within 30 days via My Account. Nordlight Home support"))]
    s = summarize(rows)
    assert (s["drafts"], s["meta_talk"], s["wrong_language"]) == (1, 0, 0)


def test_the_cases_cover_each_language_and_kind():
    rows = read_rows(CASES)
    # not_covered twice per language since Part O PR 2 (D7-D9: gift wrapping, a showroom, price matching)
    assert sorted((r["kind"], r["lang"]) for r in rows) == sorted(
        [(k, lang) for k in ("not_covered", "sources") for lang in ("en", "lt", "es")]
        + [("not_covered", lang) for lang in ("en", "lt", "es")]
        + [("quoted", "en"), ("quoted", "lt")])  # Part O PR 2: E01 and E02 with a signature and an old email quoted


# -- Part N: Taskwire's email drafts --------------------------------------------------------------------


def taskwire_row(draft):
    ticket = Ticket(customer_name="Rasa Testaitė", customer_email="rasa.test@example.lt", message="Can you help?")
    backend = FakeBackend("claude-fake", drafts=[draft])
    return score_taskwire(case("covered", "T1"), process(ticket, backends(backend), FakeRetrieve(), "taskwire"))


def test_a_good_taskwire_draft_passes_every_check():
    row = taskwire_row("Yes, we can help with client onboarding and the first call is short.\n\nTaskwire")
    assert [row[k] for k in ("meta_talk", "price", "names_nordlight", "signed")] == ["no", "no", "no", "yes"]


def test_a_price_and_another_business_are_caught():
    row = taskwire_row("That costs about 500 euros.\n\nNordlight Home support")
    assert [row[k] for k in ("price", "names_nordlight", "signed")] == ["yes", "yes", "no"]


def test_the_taskwire_cases_cover_each_language_and_kind_once():
    # "custom_app" was not_covered until the KB answered it (Part N); web design and SEO ("not_offered") were
    # until "What Taskwire doesn't do" (18 Dec 2026).
    # two_questions (Part O): the live test's email; until per-question retrieval its note says what to expect.
    rows = read_rows(TASKWIRE_CASES)
    assert sorted((r["kind"], r["lang"]) for r in rows) == sorted(
        (k, lang) for k in ("covered", "custom_app", "not_offered", "price", "two_questions")
        for lang in ("en", "lt", "es"))
    assert all("wrong claim caught or the ticket escalated" in r["note"] for r in rows if r["kind"] == "two_questions")
