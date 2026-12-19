"""Reason codes (Part O PR 3): app/reasons.py split() and migration 008's backfill give the same answer."""

import shutil
from pathlib import Path
from uuid import uuid4

import psycopg
import pytest

from app import reasons
from app.db import connect
from app.db.migrate import MIGRATIONS_DIR, migrate
from app.pipeline.guard import BLOCKED_PREFIX
from app.pipeline.triage import classification_reason, draft_failure_reason

# Every wording the pipeline stores (as it is worded before PR 3), with its code and detail.
WORDINGS = {
    BLOCKED_PREFIX + "name": ("pii_guard", "name"),
    BLOCKED_PREFIX + "name, email": ("pii_guard", "name, email"),
    "possible prompt injection": ("prompt_injection", None),
    "sensitive ticket": ("sensitive", None),
    "classification failed: timeout": ("classify_failed", "timeout"),
    "classification failed: HTTP 400 after retry": ("classify_failed", "HTTP 400 after retry"),
    "draft failed: Anthropic unreachable after retry": ("draft_failed", "Anthropic unreachable after retry"),
    "draft failed: unexpected error (KeyError)": ("draft_failed", "unexpected error (KeyError)"),
    "retrieval failed": ("retrieval_failed", None),
    "cloud backend not configured": ("backend_unavailable", None),
    "no_articles": ("no_articles", None),
    "not_covered": ("not_covered", None),
    "meta_talk": ("meta_talk", None),
    "wrong_language": ("wrong_language", None),
    "price stated": ("price_stated", None),
    "model escalated: The customer asks for a price.": ("model_escalated", "The customer asks for a price."),
    "unsupported_claim": ("unsupported_claim", None),
    "unsupported_claim: check_timeout": ("unsupported_claim", "check_timeout"),
    "customer_reply": ("customer_reply", None),
    "daily_cap": ("daily_cap", None),
    "unknown": ("unknown", None),
    "something new": ("unknown", "something new"),
}


@pytest.mark.parametrize("wording", WORDINGS)
def test_every_stored_wording_gets_its_code_and_detail(wording):
    assert reasons.split(wording) == WORDINGS[wording]


def test_no_reason_stays_none_and_every_code_has_a_label():
    assert reasons.split(None) == (None, None)
    for code, _ in WORDINGS.values():
        assert reasons.label(code) and reasons.label(code) != code


def test_the_pipelines_own_wording_helpers_map_to_codes():
    """The triage helpers produce exactly the prefixes split() knows."""
    assert reasons.split(classification_reason(True, "timeout", False, False)) == ("classify_failed", "timeout")
    assert reasons.split(classification_reason(False, None, True, False))[0] == "prompt_injection"
    assert reasons.split(classification_reason(False, None, False, True))[0] == "sensitive"
    assert reasons.split(draft_failure_reason("timeout")) == ("draft_failed", "timeout")
    assert reasons.split(draft_failure_reason(BLOCKED_PREFIX + "name")) == ("pii_guard", "name")


@pytest.mark.db
def test_migration_008_backfills_every_wording_as_split_does(database_url, tmp_path: Path):
    """Migrate to 007, store every old wording on a ticket and a chat turn, then apply 008."""
    before = tmp_path / "migrations"
    before.mkdir()
    for path in sorted(MIGRATIONS_DIR.glob("00[1-7]_*.sql")):
        shutil.copy(path, before / path.name)
    with psycopg.connect(database_url, autocommit=True) as conn:
        migrate(conn, before)
    with connect(database_url, vector=False) as conn, conn.transaction():
        chat_id = conn.execute("INSERT INTO chats (language) VALUES ('en') RETURNING id").fetchone()[0]
        for wording in WORDINGS:
            conn.execute(
                "INSERT INTO tickets (id, channel, message, status, escalation_reason) VALUES (%s, 'form', 'm', 'escalated', %s)",
                (uuid4(), wording),
            )
            conn.execute(
                """INSERT INTO chat_turns (chat_id, outcome, reason, language, question_redacted, reply)
                   VALUES (%s, 'escalate', %s, 'en', 'q', 'r')""",
                (chat_id, wording),
            )
        conn.execute("INSERT INTO tickets (channel, message, status) VALUES ('form', 'm', 'pending_review')")
    with psycopg.connect(database_url, autocommit=True) as conn:
        assert migrate(conn) == ["008_reasons_alerts_stats.sql"]
    with connect(database_url, vector=False) as conn:
        stored = conn.execute("SELECT escalation_reason, escalation_detail FROM tickets").fetchall()
        turns = conn.execute("SELECT reason, reason_detail FROM chat_turns").fetchall()
    assert sorted(stored, key=str) == sorted([*WORDINGS.values(), (None, None)], key=str)
    assert sorted(turns, key=str) == sorted(WORDINGS.values(), key=str)
