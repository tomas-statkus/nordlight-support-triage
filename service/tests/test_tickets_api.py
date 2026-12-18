"""POST /tickets, the ticket API and the review page, on a real Postgres with fake models.
Marked db: needs TEST_DATABASE_URL (tests/conftest.py)."""

import logging
import re
from collections.abc import Iterator

import pytest
from fastapi.testclient import TestClient

from app import db
from app.kb import Article, retrieve, retrieve_articles, upsert_collection
from app.main import app, get_backends, get_pool
from app.pipeline.holding import holding_reply
from tests.conftest import REVIEWER
from tests.fakes import FakeBackend, FakeChecker, backends, labels_json

pytestmark = pytest.mark.db
client = TestClient(app)

TICKET = {
    "customer_name": "Rasa Testaitė",  # fictional
    "customer_email": "rasa.test@example.lt",
    "order_number": "NL-30101",
    "message": "The curtains are unused. How do I send them back?",
}
KB = [
    Article("01-returns.md", "Returns", "You can return unused items within 30 days."),
    Article("02-refunds.md", "Refunds", "Refunds reach your account within 5 working days."),
    Article("03-delivery.md", "Delivery", "Parcels arrive in 2 to 4 working days."),
    Article("04-warranty.md", "Warranty", "Two years on everything."),
]


def fake_embed(texts):
    return [[0.1] * 1024 for _ in texts]


@pytest.fixture
def pool(migrated_url, app_settings) -> Iterator:
    with db.connect(migrated_url) as conn:
        upsert_collection(conn, "nordlight", KB, fake_embed, "bge-m3")
        conn.commit()
    pool = db.make_pool(migrated_url)
    pool.open()
    app.dependency_overrides[get_pool] = lambda: pool
    yield pool
    pool.close()


@pytest.fixture
def models(pool):
    """The fake backends POST /tickets uses; replace `models.classifier` etc. in a test."""
    holder = {"backends": backends()}
    app.dependency_overrides[get_backends] = lambda: holder["backends"]
    return holder


def post(ticket=TICKET):
    response = client.post("/tickets", json=ticket, auth=REVIEWER)
    assert response.status_code == 201, response.text
    return response.json()


def review(ticket_id, **body):
    return client.post(f"/tickets/{ticket_id}/review", json=body, auth=REVIEWER)


def get(ticket_id):
    return client.get(f"/tickets/{ticket_id}", auth=REVIEWER).json()


def test_a_ticket_logs_its_line_without_personal_data(models, caplog):
    # Part M: the line reaches the logs (Part L found it missing) and carries IDs and codes only.
    caplog.set_level(logging.DEBUG)
    created = post()
    assert f"ticket {created['id']}: route=local status=pending_review reason=None" in caplog.text
    for secret in [TICKET["customer_name"], "Rasa", TICKET["customer_email"], TICKET["message"], "curtains"]:
        assert secret.lower() not in caplog.text.lower()


def test_a_ticket_goes_through_and_is_stored_for_review(models):
    created = post()

    assert (created["status"], created["route"], created["escalation_reason"]) == ("pending_review", "local", None)
    stored = get(created["id"])
    assert stored["labels"]["category"] == "returns"
    assert stored["retrieved_titles"] == ["Returns", "Refunds", "Delivery"]
    assert stored["draft"] == "A draft. Nordlight Home support"
    assert (stored["language"], stored["channel"], stored["prompt_version"]) == ("en", "form", "98522427")
    assert [c["step"] for c in stored["calls"]] == ["classify", "embed", "draft", "claim_check"]
    # classify 100 + 20, embed 5, draft 300 + 60, claim check 900 + 150 (tests/fakes.py)
    assert (stored["input_tokens"], stored["output_tokens"], stored["model"]) == (1305, 230, "qwen-fake")
    assert stored["claim_check"]["failure"] is None and stored["claim_check"]["claims"][0]["supported"] is True
    assert stored["final_reply"] is None and stored["reviews"] == []
    listed = client.get("/tickets?status=pending_review", auth=REVIEWER).json()
    assert [t["id"] for t in listed] == [created["id"]]
    assert client.get("/tickets?status=escalated", auth=REVIEWER).json() == []


def test_approving_a_ticket_with_no_draft_is_refused_and_changes_nothing(models):
    models["backends"] = backends(FakeBackend("qwen-fake", labels_json(sensitive=True)))
    created = post()
    assert (created["status"], created["escalation_reason"]) == ("escalated", "sensitive ticket")

    response = review(created["id"], decision="approve")

    assert response.status_code == 409
    stored = get(created["id"])
    assert (stored["status"], stored["final_reply"], stored["reviews"]) == ("escalated", None, [])


def test_an_edit_writes_the_reply_and_the_reviewer_and_a_second_review_conflicts(models):
    models["backends"] = backends(FakeBackend("qwen-fake", labels_json(sensitive=True)))
    ticket_id = post()["id"]

    response = review(ticket_id, decision="edit", final_reply="Hello Rasa, a colleague will call you today.")

    assert response.status_code == 200
    stored = response.json()
    assert (stored["status"], stored["final_reply"]) == ("edited", "Hello Rasa, a colleague will call you today.")
    assert [(r["decision"], r["reviewer"]) for r in stored["reviews"]] == [("edit", REVIEWER[0])]
    assert review(ticket_id, decision="reject").status_code == 409


def test_approve_saves_the_draft_as_it_is(models):
    ticket_id = post()["id"]

    assert review(ticket_id, decision="approve", final_reply="Something else").status_code == 422
    response = review(ticket_id, decision="approve")

    assert response.status_code == 200
    assert (response.json()["status"], response.json()["final_reply"]) == ("approved", "A draft. Nordlight Home support")


def test_no_articles_is_stored_escalated_with_the_holding_reply_and_can_be_approved(models, monkeypatch):
    # Part M: an empty collection (the Part L smoke ticket's case). The holding reply is stored as
    # the draft of an escalated ticket, labelled as fixed text on the review page, and approvable.
    monkeypatch.setattr("app.main.KB_COLLECTION", "empty")
    created = post()
    assert (created["status"], created["escalation_reason"]) == ("escalated", "no_articles")
    stored = get(created["id"])
    assert (stored["draft"], stored["retrieved_titles"]) == (holding_reply("en"), [])
    assert "Holding reply (fixed text, no model)" in client.get("/review", auth=REVIEWER).text

    response = review(created["id"], decision="approve")
    assert (response.status_code, response.json()["final_reply"]) == (200, holding_reply("en"))


def test_reject_and_unknown_tickets(models):
    ticket_id = post()["id"]

    assert review(ticket_id, decision="reject").json()["status"] == "rejected"
    assert review("00000000-0000-4000-8000-0000000000ff", decision="reject").status_code == 404
    assert client.get("/tickets/00000000-0000-4000-8000-0000000000ff", auth=REVIEWER).status_code == 404


def test_the_review_page_escapes_customer_text_and_its_form_works(models):
    post({**TICKET, "message": "<script>alert('x')</script> Where are my curtains?"})
    models["backends"] = backends(FakeBackend("qwen-fake", labels_json(sensitive=True)))
    escalated_id = post()["id"]

    page = client.get("/review", auth=REVIEWER)

    assert page.status_code == 200
    assert "<script>alert" not in page.text and "&lt;script&gt;alert" in page.text
    assert page.text.count('value="approve"') == 1  # no Approve button on the ticket without a draft
    token = re.search(rf'action="/review/{escalated_id}">\s*<input type="hidden" name="csrf_token" value="(\w+)"',
                      page.text).group(1)

    response = client.post(
        f"/review/{escalated_id}",
        data={"decision": "edit", "final_reply": "Hello Rasa, we'll call you.", "csrf_token": token},
        auth=REVIEWER, follow_redirects=False,
    )

    assert (response.status_code, response.headers["location"]) == (303, "/review")
    assert get(escalated_id)["status"] == "edited"
    assert escalated_id not in client.get("/review", auth=REVIEWER).text  # left the queue


def test_retrieve_articles_ranks_like_retrieve(pool):
    query = [0.1] * 1023 + [0.2]
    with pool.connection() as conn:
        assert [a.title for a in retrieve_articles(conn, "nordlight", query)] == [
            title for title, _ in retrieve(conn, "nordlight", query)
        ]


# -- the claim check (Part O) --------------------------------------------------------------------------

UNSUPPORTED = (
    '{"items": [{"span": "A draft. Nordlight Home support", "kind": "claim", "exempt_kind": "none", '
    '"claim": "x", "quote_subject": "", "verdict": "unsupported", "article_id": "", "quote": ""}]}'
)


def test_an_unsupported_claim_is_stored_with_the_check_and_logged_as_counts(models, caplog):
    caplog.set_level(logging.INFO)
    models["backends"] = backends(checker=FakeChecker([UNSUPPORTED]))
    created = post()

    assert (created["status"], created["escalation_reason"]) == ("escalated", "unsupported_claim")
    stored = get(created["id"])
    assert stored["draft"] == "A draft. Nordlight Home support"
    (claim,) = stored["claim_check"]["claims"]
    assert (claim["span"], claim["supported"], claim["problem"]) == ("A draft. Nordlight Home support", False, "model_unsupported")
    assert f"claim check ticket {created['id']}: claims=1 unsupported=1 reason=unsupported_claim" in caplog.text
    assert "A draft" not in caplog.text
