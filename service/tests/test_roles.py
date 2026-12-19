"""The api's database role (app/db/roles.py), against a real Postgres. Roles are cluster-wide, so each
test makes its own and drops it after its database is gone."""

import uuid
from collections.abc import Iterator

import psycopg
import pytest
from psycopg import sql
from psycopg.conninfo import make_conninfo

from app.db import connect
from app.db.migrate import discover, migrate_url
from app.db.roles import ensure_app_role

pytestmark = pytest.mark.db

PASSWORD = "test-only-" + uuid.uuid4().hex  # a throwaway role on the test server, not a secret
APP_TABLES = ["alerts_sent", "chat_turns", "chats", "email_sends", "kb_articles", "kb_chunks", "messages", "reviews", "tickets"]


@pytest.fixture
def role(admin_url: str) -> Iterator[str]:
    """A unique role name, dropped at the end. Requested before the database fixtures, so it is torn
    down after them: the role's grants go with its database."""
    name = f"nordlight_app_test_{uuid.uuid4().hex[:8]}"
    yield name
    with psycopg.connect(admin_url, autocommit=True) as admin:
        admin.execute(sql.SQL("DROP ROLE IF EXISTS {}").format(sql.Identifier(name)))


def granted(url: str, role: str, password: str = PASSWORD) -> str:
    with connect(url, vector=False, autocommit=True) as admin:
        ensure_app_role(admin, password, role)
    return make_conninfo(url, user=role, password=password)


def as_role(url: str) -> psycopg.Connection:
    return psycopg.connect(url, autocommit=True)


def test_the_app_tables_are_what_the_migrations_create(migrated_url):
    with connect(migrated_url, vector=False) as conn:
        tables = [r[0] for r in conn.execute(
            "SELECT tablename FROM pg_tables WHERE schemaname = 'public' AND tablename <> 'schema_migrations' ORDER BY 1"
        )]
    assert tables == APP_TABLES  # a new table: add it here, and its DML is checked below


def test_the_app_role_has_dml_on_every_app_table_and_can_insert_through_an_identity_column(role, migrated_url):
    url = granted(migrated_url, role)
    with as_role(url) as conn:
        for table in APP_TABLES:
            for privilege in ("SELECT", "INSERT", "UPDATE", "DELETE"):
                assert conn.execute("SELECT has_table_privilege(%s, %s)", (table, privilege)).fetchone()[0], (table, privilege)
        chat = conn.execute("INSERT INTO chats (language) VALUES ('en') RETURNING id").fetchone()[0]
        conn.execute(
            "INSERT INTO chat_turns (chat_id, outcome, language, question_redacted, reply) VALUES (%s, 'capped', 'en', 'q', 'r')",
            (chat,),
        )
        conn.execute("UPDATE chats SET language = 'lt' WHERE id = %s", (chat,))
        conn.execute("DELETE FROM chats WHERE id = %s", (chat,))
        assert conn.execute("SELECT count(*) FROM chat_turns").fetchone()[0] == 0  # cascaded


FORBIDDEN = [
    "CREATE TABLE intruder (id int)",
    "DROP TABLE tickets",
    "ALTER TABLE tickets ADD COLUMN intruder int",
    "TRUNCATE tickets",
    "CREATE INDEX intruder ON tickets (created_at)",
    "INSERT INTO schema_migrations (version, name, checksum) VALUES (99, '099_x.sql', 'x')",
    "DELETE FROM schema_migrations",
    "CREATE EXTENSION IF NOT EXISTS pg_trgm",
    "CREATE ROLE intruder",
]


def test_the_app_role_cannot_change_the_schema_or_the_migration_record(role, migrated_url):
    # One database for all statements (each in its own transaction), so the suite stays under 10 s.
    with as_role(granted(migrated_url, role)) as conn:
        refused = []
        for statement in FORBIDDEN:
            try:
                with conn.transaction():
                    conn.execute(statement)
            except psycopg.errors.InsufficientPrivilege:
                refused.append(statement)
    assert refused == FORBIDDEN


def test_the_app_role_can_read_the_migration_record(role, migrated_url):
    with as_role(granted(migrated_url, role)) as conn:
        assert conn.execute("SELECT count(*) FROM schema_migrations").fetchone()[0] >= 4


def test_running_it_again_changes_nothing_but_the_password(role, migrated_url):
    granted(migrated_url, role)
    url = granted(migrated_url, role, password=PASSWORD + "-rotated")
    with as_role(url) as conn:
        assert conn.execute("SELECT has_table_privilege('tickets', 'INSERT')").fetchone()[0]
    with pytest.raises(psycopg.OperationalError):
        psycopg.connect(make_conninfo(url, password=PASSWORD), connect_timeout=2).close()


def test_a_table_from_a_later_migration_is_covered_without_running_it_again(role, migrated_url):
    url = granted(migrated_url, role)
    with connect(migrated_url, vector=False, autocommit=True) as admin:  # the next migration, run as the admin
        admin.execute("CREATE TABLE later (id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY, note text)")
    with as_role(url) as conn:
        conn.execute("INSERT INTO later (note) VALUES ('covered')")
        assert conn.execute("SELECT note FROM later").fetchone()[0] == "covered"


def test_an_empty_password_is_refused(migrated_url):
    with connect(migrated_url, vector=False, autocommit=True) as admin, pytest.raises(ValueError):
        ensure_app_role(admin, "", "unused")


# -- The api starts as the app role: migrate_url() at start-up must work with nothing pending -----------


def test_the_app_role_starts_when_nothing_is_pending(role, migrated_url):
    # CREATE TABLE IF NOT EXISTS schema_migrations needs CREATE on the schema even when the table
    # exists; the runner checks for the table first (app/db/migrate.py).
    assert migrate_url(granted(migrated_url, role)) == []


def test_the_app_role_cannot_apply_a_pending_migration(role, database_url):
    # A fresh database: everything is pending. The app role must fail, not half-apply anything.
    with connect(database_url, vector=False, autocommit=True) as admin:
        ensure_app_role(admin, PASSWORD, role)
    with pytest.raises(psycopg.errors.InsufficientPrivilege):
        migrate_url(make_conninfo(database_url, user=role, password=PASSWORD))
    with connect(database_url, vector=False) as admin:
        assert admin.execute("SELECT to_regclass('tickets')").fetchone()[0] is None


def test_the_init_container_command_migrates_then_ensures_the_role(role, database_url, monkeypatch, capsys):
    from app.config import get_settings
    from app.db import migrate as runner

    monkeypatch.setenv("DATABASE_URL", database_url)
    monkeypatch.setenv("APP_DB_PASSWORD", PASSWORD)
    monkeypatch.setattr(runner, "APP_ROLE", role)
    monkeypatch.setattr(runner, "ensure_app_role", lambda conn, password: ensure_app_role(conn, password, role))
    get_settings.cache_clear()
    try:
        runner.main(["--app-role"])
    finally:
        get_settings.cache_clear()
    out = capsys.readouterr().out
    assert f"{len(discover())} applied" in out and f"app role {role} ensured" in out
    assert migrate_url(make_conninfo(database_url, user=role, password=PASSWORD)) == []


def test_the_init_container_command_needs_the_password(monkeypatch):
    from app.db import migrate as runner

    monkeypatch.setenv("DATABASE_URL", "postgresql://unused@localhost/unused")
    monkeypatch.delenv("APP_DB_PASSWORD", raising=False)
    from app.config import get_settings

    get_settings.cache_clear()
    try:
        with pytest.raises(SystemExit, match="APP_DB_PASSWORD"):
            runner.main(["--app-role"])
    finally:
        get_settings.cache_clear()


# -- load-kb runs as the app role in Azure (infra/modules/apps.bicep: database-url) ------------------------


def test_load_kb_works_as_the_app_role(role, migrated_url):
    from app.kb import EMBEDDING_DIM, Article, upsert_collection

    def embed(texts):
        return [[0.5] * EMBEDDING_DIM for _ in texts]

    url = granted(migrated_url, role)
    assert migrate_url(url) == []  # load_kb's own migrate call: a no-op as the app role
    with connect(url) as conn:  # with the pgvector type registered, as load_kb connects
        first = upsert_collection(conn, "taskwire", [Article("01-a.md", "Alpha", "alpha")], embed, "fake-model")
        changed = upsert_collection(conn, "taskwire", [Article("02-b.md", "Beta", "beta")], embed, "fake-model")
    assert (first.added, changed.added, changed.deleted) == (1, 1, 1)  # insert, and delete with its chunks


# -- As on Azure: the admin is not a superuser (azure_pg_admin has CREATEROLE, owns the database) --------


@pytest.fixture
def as_azure_admin(admin_url: str, role: str) -> Iterator[str]:
    """A database owned by a CREATEROLE, non-superuser admin, migrated by it: the URL to connect as it.
    `role` is requested first, so the app role is dropped after this fixture's teardown."""
    suffix = uuid.uuid4().hex[:8]
    admin_role, database = f"azure_like_admin_{suffix}", f"nordlight_test_az_{suffix}"
    with psycopg.connect(admin_url, autocommit=True) as su:
        su.execute(sql.SQL("CREATE ROLE {} WITH LOGIN CREATEROLE NOSUPERUSER PASSWORD {}").format(
            sql.Identifier(admin_role), sql.Literal(PASSWORD)))
        su.execute(sql.SQL("CREATE DATABASE {} OWNER {}").format(sql.Identifier(database), sql.Identifier(admin_role)))
    with psycopg.connect(make_conninfo(admin_url, dbname=database), autocommit=True) as su:
        su.execute("CREATE EXTENSION IF NOT EXISTS vector")  # on Azure: allow-listed in azure.extensions
    url = make_conninfo(admin_url, dbname=database, user=admin_role, password=PASSWORD)
    try:
        migrate_url(url)
        yield url
    finally:
        with psycopg.connect(admin_url, autocommit=True) as su:
            su.execute(sql.SQL("DROP DATABASE IF EXISTS {} WITH (FORCE)").format(sql.Identifier(database)))
            su.execute(sql.SQL("DROP ROLE IF EXISTS {}").format(sql.Identifier(role)))
            su.execute(sql.SQL("DROP ROLE IF EXISTS {}").format(sql.Identifier(admin_role)))


def test_a_non_superuser_admin_can_run_it_on_every_start(role, as_azure_admin):
    # The init container runs on every replica start: the second run is an ALTER (16 Dec 2026, live:
    # "permission denied to alter role" when that ALTER named NOSUPERUSER).
    with connect(as_azure_admin, vector=False, autocommit=True) as admin:
        assert not admin.execute("SELECT rolsuper FROM pg_roles WHERE rolname = current_user").fetchone()[0]
        ensure_app_role(admin, PASSWORD, role)
        ensure_app_role(admin, PASSWORD + "-rotated", role)
    app_url = make_conninfo(as_azure_admin, user=role, password=PASSWORD + "-rotated")
    assert migrate_url(app_url) == []
    with as_role(app_url) as conn:
        assert conn.execute("SELECT has_table_privilege('tickets', 'INSERT'), has_schema_privilege('public', 'CREATE')").fetchone() == (True, False)
        assert conn.execute("SELECT rolsuper, rolcreaterole, rolcreatedb FROM pg_roles WHERE rolname = current_user").fetchone() == (False, False, False)
