import re
import shutil
from typing import get_args

import pytest

from app.db import connect
from app.db.migrate import MIGRATIONS_DIR, Migration, MigrationError, discover, migrate, migrate_url, pending
from app.schemas import Review, TicketStatus


def write(directory, *names):
    for name in names:
        (directory / name).write_text(f"-- {name}\n", encoding="utf-8")


def test_discovers_the_shipped_migrations_in_order():
    migrations = discover()

    assert migrations[0].name == "001_init.sql"
    assert [m.version for m in migrations] == list(range(1, len(migrations) + 1))


@pytest.mark.parametrize(
    "names",
    [
        ("001_init.sql", "003_skip.sql"),  # gap
        ("001_init.sql", "001_again.sql"),  # repeat
        ("002_first.sql",),  # doesn't start at 1
        ("001_init.sql", "2_short.sql"),  # bad name
        ("001_init.sql", "notes.txt"),  # stray file
    ],
)
def test_rejects_badly_numbered_or_named_files(tmp_path, names):
    write(tmp_path, *names)

    with pytest.raises(MigrationError):
        discover(tmp_path)


def test_pending_skips_applied_files():
    one, two = Migration(1, "001_a.sql", "a"), Migration(2, "002_b.sql", "b")

    assert pending([one, two], {1: ("001_a.sql", one.checksum)}) == [two]


def test_pending_refuses_an_edited_applied_file():
    edited = Migration(1, "001_a.sql", "a, edited")

    with pytest.raises(MigrationError, match="never edit"):
        pending([edited], {1: ("001_a.sql", Migration(1, "001_a.sql", "a").checksum)})


def test_pending_refuses_when_an_applied_file_is_gone():
    with pytest.raises(MigrationError, match="gone"):
        pending([], {1: ("001_a.sql", "abc")})


def check_values(column):
    text = (MIGRATIONS_DIR / "001_init.sql").read_text(encoding="utf-8")
    match = re.search(rf"CHECK \({column} IN \(([^)]*)\)\)", text)
    return set(re.findall(r"'(\w+)'", match.group(1)))


def test_sql_checks_match_the_python_types():
    assert check_values("status") == set(get_args(TicketStatus))
    assert check_values("decision") == set(get_args(Review.model_fields["decision"].annotation))


SCHEMA = """SELECT table_name, column_name, data_type, udt_name, is_nullable, column_default
            FROM information_schema.columns WHERE table_schema = 'public' ORDER BY 1, 2"""


@pytest.mark.db
def test_running_twice_changes_nothing(database_url):
    assert migrate_url(database_url) == ["001_init.sql", "002_ticket_calls.sql", "003_fulltext.sql", "004_chat.sql",
                                          "005_email.sql", "006_claim_check.sql", "007_chat_claim_check.sql",
                                          "008_reasons_alerts_stats.sql"]
    with connect(database_url) as conn:
        before = conn.execute(SCHEMA).fetchall()

    assert migrate_url(database_url) == []
    with connect(database_url) as conn:
        assert conn.execute(SCHEMA).fetchall() == before
        assert conn.execute("SELECT version, name FROM schema_migrations").fetchall() == [
            (1, "001_init.sql"),
            (2, "002_ticket_calls.sql"),
            (3, "003_fulltext.sql"),
            (4, "004_chat.sql"),
            (5, "005_email.sql"),
            (6, "006_claim_check.sql"),
            (7, "007_chat_claim_check.sql"),
            (8, "008_reasons_alerts_stats.sql"),
        ]


@pytest.mark.db
def test_applies_only_new_files_and_refuses_edited_ones(database_url, tmp_path):
    shutil.copy(MIGRATIONS_DIR / "001_init.sql", tmp_path)
    with connect(database_url, vector=False, autocommit=True) as conn:
        migrate(conn, tmp_path)
        (tmp_path / "002_note.sql").write_text("ALTER TABLE tickets ADD COLUMN note text;", encoding="utf-8")

        assert migrate(conn, tmp_path) == ["002_note.sql"]

        (tmp_path / "002_note.sql").write_text("ALTER TABLE tickets ADD COLUMN other text;", encoding="utf-8")
        with pytest.raises(MigrationError, match="never edit"):
            migrate(conn, tmp_path)


@pytest.mark.db
def test_a_failing_migration_leaves_nothing_behind(database_url, tmp_path):
    shutil.copy(MIGRATIONS_DIR / "001_init.sql", tmp_path)
    (tmp_path / "002_bad.sql").write_text("CREATE TABLE half (id int); SELECT no_such_column FROM half;")
    with connect(database_url, vector=False, autocommit=True) as conn:
        with pytest.raises(Exception, match="no_such_column"):
            migrate(conn, tmp_path)

        assert conn.execute("SELECT to_regclass('half')").fetchone() == (None,)
        assert conn.execute("SELECT max(version) FROM schema_migrations").fetchone() == (1,)
