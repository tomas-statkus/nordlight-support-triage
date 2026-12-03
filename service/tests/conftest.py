"""Database fixtures. Tests marked `db` need TEST_DATABASE_URL: a connection to the Postgres
server's maintenance database (postgres) as a user who can create databases. Each test gets
its own throwaway database, so tests never touch DATABASE_URL's data.

No TEST_DATABASE_URL, or a server that doesn't answer: the db tests are skipped, so
`pytest -q` passes with no Docker. NORDLIGHT_REQUIRE_DB=1 (CI) turns that skip into a failure.
"""

import uuid
from collections.abc import Iterator

import psycopg
import pytest
from psycopg import sql
from psycopg.conninfo import make_conninfo
from pydantic_settings import BaseSettings, SettingsConfigDict

from app.config import ENV_FILE
from app.db.migrate import migrate_url


class _DbTestSettings(BaseSettings):
    model_config = SettingsConfigDict(env_file=ENV_FILE, env_ignore_empty=True, extra="ignore")

    test_database_url: str | None = None
    nordlight_require_db: bool = False


@pytest.fixture(scope="session")
def admin_url() -> str:
    settings = _DbTestSettings()
    give_up = pytest.fail if settings.nordlight_require_db else pytest.skip
    if settings.test_database_url is None:
        give_up("TEST_DATABASE_URL is not set")
    try:
        with psycopg.connect(settings.test_database_url, connect_timeout=2):
            pass
    except psycopg.Error as error:
        give_up(f"TEST_DATABASE_URL not reachable ({type(error).__name__})")
    return settings.test_database_url


@pytest.fixture
def database_url(admin_url: str) -> Iterator[str]:
    """An empty database, dropped after the test."""
    name = f"nordlight_test_{uuid.uuid4().hex[:12]}"
    with psycopg.connect(admin_url, autocommit=True) as admin:
        admin.execute(sql.SQL("CREATE DATABASE {}").format(sql.Identifier(name)))
    try:
        yield make_conninfo(admin_url, dbname=name)
    finally:
        with psycopg.connect(admin_url, autocommit=True) as admin:
            admin.execute(sql.SQL("DROP DATABASE IF EXISTS {} WITH (FORCE)").format(sql.Identifier(name)))


@pytest.fixture
def migrated_url(database_url: str) -> str:
    migrate_url(database_url)
    return database_url
