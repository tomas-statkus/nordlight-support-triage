"""Database fixtures. Tests marked `db` need TEST_DATABASE_URL: a connection to the Postgres
server's maintenance database (postgres) as a user who can create databases. Each test gets
its own throwaway database, so tests never touch DATABASE_URL's data.

No TEST_DATABASE_URL, or a server that doesn't answer: the db tests are skipped, so
`pytest -q` passes with no Docker. NORDLIGHT_REQUIRE_DB=1 (CI) turns that skip into a failure.

Model calls: no test reaches a real model or API (the Stop hook runs these tests). An autouse
fixture makes every real HTTP transport raise, for httpx (Ollama) and httpx2 (the Anthropic SDK);
fakes built on MockTransport don't use those transports and still work. Tests marked `live` are
the exception, and they run only with NORDLIGHT_LIVE=1 in the shell environment (deliberately not
read from .env, so a value left there can't make the Stop hook spend money).
"""

import os
import uuid
from collections.abc import Iterator

import httpx
import httpx2
import psycopg
import pytest
from psycopg import sql
from psycopg.conninfo import make_conninfo
from pydantic_settings import BaseSettings, SettingsConfigDict

from app import db
from app.config import ENV_FILE
from app.db.migrate import migrate_url
from app.kb import Article, upsert_collection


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


def _throwaway_database(admin_url: str, template: str | None = None) -> Iterator[str]:
    """A new database (a copy of `template` if given), dropped afterwards."""
    name = f"nordlight_test_{uuid.uuid4().hex[:12]}"
    create = sql.SQL("CREATE DATABASE {}").format(sql.Identifier(name))
    if template is not None:
        create = sql.SQL("{} TEMPLATE {}").format(create, sql.Identifier(template))
    with psycopg.connect(admin_url, autocommit=True) as admin:
        admin.execute(create)
    try:
        yield make_conninfo(admin_url, dbname=name)
    finally:
        with psycopg.connect(admin_url, autocommit=True) as admin:
            admin.execute(sql.SQL("DROP DATABASE IF EXISTS {} WITH (FORCE)").format(sql.Identifier(name)))


@pytest.fixture
def database_url(admin_url: str) -> Iterator[str]:
    """An empty database, dropped after the test."""
    yield from _throwaway_database(admin_url)


@pytest.fixture(scope="session")
def migrated_template(admin_url: str) -> Iterator[str]:
    """Migrated once per session. Copying it is faster than migrating every test's database: the suite must
    stay under 10 s, and each new migration would otherwise add to every db test (Part O, 006)."""
    for url in _throwaway_database(admin_url):
        migrate_url(url)
        yield psycopg.conninfo.conninfo_to_dict(url)["dbname"]


@pytest.fixture
def migrated_url(admin_url: str, migrated_template: str) -> Iterator[str]:
    """A migrated database of its own, copied from the session's template, dropped after the test."""
    yield from _throwaway_database(admin_url, migrated_template)


TASKWIRE_KB = [
    Article("06-how-a-project-works.md", "How a project works", "It starts with a free 15-minute call."),
    Article("11-booking-a-call.md", "Booking a call", "Taskwire replies within 1 business day."),
]


@pytest.fixture(scope="session")
def taskwire_pool(admin_url) -> Iterator:
    """One migrated database with a small taskwire KB for the chat and email tests, emptied after each test: a database
    per test cost about 0.12 s each, and the suite must stay under 10 s."""
    name = f"nordlight_test_{uuid.uuid4().hex[:12]}"
    with psycopg.connect(admin_url, autocommit=True) as admin:
        admin.execute(sql.SQL("CREATE DATABASE {}").format(sql.Identifier(name)))
    url = make_conninfo(admin_url, dbname=name)
    try:
        migrate_url(url)
        with db.connect(url) as conn:
            upsert_collection(conn, "taskwire", TASKWIRE_KB, lambda texts: [[0.1] * 1024 for _ in texts], "bge-m3")
            conn.commit()
        pool = db.make_pool(url)
        pool.open()
        yield pool
        pool.close()
    finally:
        with psycopg.connect(admin_url, autocommit=True) as admin:
            admin.execute(sql.SQL("DROP DATABASE IF EXISTS {} WITH (FORCE)").format(sql.Identifier(name)))


class RealNetworkCall(AssertionError):
    pass


@pytest.fixture(autouse=True)
def no_real_model_calls(request: pytest.FixtureRequest, monkeypatch: pytest.MonkeyPatch) -> None:
    if request.node.get_closest_marker("live"):
        return

    def refuse(self, http_request):  # same signature as the transports' method
        raise RealNetworkCall(f"A test tried a real HTTP call to {http_request.url}; use a fake or mark it live")

    monkeypatch.setattr(httpx.HTTPTransport, "handle_request", refuse)
    monkeypatch.setattr(httpx2.HTTPTransport, "handle_request", refuse)


def live_enabled() -> bool:
    return os.environ.get("NORDLIGHT_LIVE") == "1"


# -- the app's settings in tests -----------------------------------------------------------------

REVIEWER = ("Test Reviewer", "test-review-password")  # fictional; Basic auth (user, password)


@pytest.fixture
def app_settings(monkeypatch) -> Iterator[dict]:
    """The app reads Settings only from this dict, never from .env or the shell: add keys to it
    in a test. The review password is set to the fictional REVIEWER one."""
    from app.config import Settings, get_settings
    from app.main import app

    for name in ("DATABASE_URL", "REVIEW_PASSWORD", "MODEL_BACKEND"):
        monkeypatch.delenv(name, raising=False)
    values: dict = {"review_password": REVIEWER[1]}
    app.dependency_overrides[get_settings] = lambda: Settings(_env_file=None, **values)
    yield values
    app.dependency_overrides.clear()


# -- alerts (Part O PR 3) ------------------------------------------------------------------------

@pytest.fixture(autouse=True)
def alerts_off() -> Iterator[None]:
    """Alerts stay off unless a test turns them on; app/alerts.py keeps module state."""
    from app import alerts

    alerts.reset()
    yield
    alerts.reset()


@pytest.fixture
def sent_alerts(monkeypatch) -> list[tuple[str, dict, str]]:
    """The alerts a test triggered, as (kind, fields, window), instead of sending them."""
    from app import alerts

    sent: list[tuple[str, dict, str]] = []
    monkeypatch.setattr(alerts, "alert", lambda kind, fields, window="hour": sent.append((kind, fields, window)))
    return sent
