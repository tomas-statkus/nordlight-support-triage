"""Applies service/migrations/NNN_name.sql in order, each one once (the Liquibase/Flyway idea).

schema_migrations records each applied file with a sha256 checksum. If an applied file has been
edited since, nothing runs: schema changes go in a new numbered file. An advisory lock makes a
second replica starting at the same time wait instead of applying the same file twice.

    cd service && python -m app.db.migrate
    cd service && python -m app.db.migrate --app-role   # in Azure's init container: then the api's role
"""

import argparse
import hashlib
import os
import re
import sys
from dataclasses import dataclass
from pathlib import Path

import psycopg

from app.config import get_settings
from app.db import connect
from app.db.roles import APP_ROLE, ensure_app_role

MIGRATIONS_DIR = Path(__file__).resolve().parents[2] / "migrations"
FILE_NAME = re.compile(r"^(\d{3})_[a-z0-9_]+\.sql$")
LOCK_KEY = 7_401_270  # any constant; only this runner uses it

CREATE_TABLE = """
CREATE TABLE IF NOT EXISTS schema_migrations (
    version     integer     PRIMARY KEY,
    name        text        NOT NULL,
    checksum    text        NOT NULL,
    applied_at  timestamptz NOT NULL DEFAULT now()
)"""


class MigrationError(Exception):
    pass


@dataclass(frozen=True)
class Migration:
    version: int
    name: str
    sql: str

    @property
    def checksum(self) -> str:
        return hashlib.sha256(self.sql.encode("utf-8")).hexdigest()


def discover(directory: Path = MIGRATIONS_DIR) -> list[Migration]:
    """The migration files, in order. Numbers must run 1, 2, 3... with no gaps or repeats."""
    migrations = []
    for path in sorted(directory.iterdir()):
        if path.name.startswith("."):
            continue
        match = FILE_NAME.match(path.name)
        if match is None:
            raise MigrationError(f"{path.name}: migration files are named like 001_init.sql")
        migrations.append(Migration(int(match.group(1)), path.name, path.read_text(encoding="utf-8")))
    versions = [m.version for m in migrations]
    if versions != list(range(1, len(versions) + 1)):
        raise MigrationError(f"migration numbers must be 1..{len(versions)} with no gaps or repeats, got {versions}")
    return migrations


def pending(found: list[Migration], applied: dict[int, tuple[str, str]]) -> list[Migration]:
    """The migrations still to run. applied maps version -> (name, checksum) from schema_migrations."""
    by_version = {m.version: m for m in found}
    for version, (name, checksum) in sorted(applied.items()):
        migration = by_version.get(version)
        if migration is None:
            raise MigrationError(f"{name} was applied but its file is gone")
        if migration.name != name or migration.checksum != checksum:
            raise MigrationError(
                f"{migration.name} differs from the {name} that was applied; "
                "never edit an applied migration, add a new numbered file"
            )
    return [m for m in found if m.version not in applied]


def migrate(conn: psycopg.Connection, directory: Path = MIGRATIONS_DIR) -> list[str]:
    """Applies what's pending and returns the names applied. conn must be in autocommit mode,
    so that each file gets its own transaction (file and schema_migrations row together)."""
    if not conn.autocommit:
        raise MigrationError("migrate() needs an autocommit connection")
    found = discover(directory)
    conn.execute("SELECT pg_advisory_lock(%s)", (LOCK_KEY,))
    try:
        # Checked first: CREATE TABLE IF NOT EXISTS needs CREATE on the schema even when the table
        # exists, and the api's app role has none (tests/test_roles.py). The app role then starts
        # when nothing is pending, and fails on anything pending, as it should.
        if conn.execute("SELECT to_regclass('schema_migrations')").fetchone()[0] is None:
            conn.execute(CREATE_TABLE)
        rows = conn.execute("SELECT version, name, checksum FROM schema_migrations").fetchall()
        todo = pending(found, {version: (name, checksum) for version, name, checksum in rows})
        for migration in todo:
            with conn.transaction():
                conn.execute(migration.sql)  # no parameters, so several statements are allowed
                conn.execute(
                    "INSERT INTO schema_migrations (version, name, checksum) VALUES (%s, %s, %s)",
                    (migration.version, migration.name, migration.checksum),
                )
        return [m.name for m in todo]
    finally:
        conn.execute("SELECT pg_advisory_unlock(%s)", (LOCK_KEY,))


def migrate_url(url: str) -> list[str]:
    with connect(url, vector=False, autocommit=True) as conn:
        return migrate(conn)


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description="Apply pending migrations (DATABASE_URL must be the admin).")
    parser.add_argument(
        "--app-role", action="store_true",
        help=f"then create or update the api's role {APP_ROLE} with APP_DB_PASSWORD (the api revision's init container)",
    )
    args = parser.parse_args(argv)
    url = get_settings().database_url
    if url is None:
        sys.exit("DATABASE_URL is not set")
    password = os.environ.get("APP_DB_PASSWORD", "")
    if args.app_role and not password:
        sys.exit("--app-role needs APP_DB_PASSWORD")
    try:
        applied = migrate_url(url.get_secret_value())
    except MigrationError as error:
        sys.exit(f"Migration failed: {error}")
    print(f"{len(applied)} applied" + (f": {', '.join(applied)}" if applied else ""))
    if args.app_role:
        with connect(url.get_secret_value(), vector=False, autocommit=True) as conn:
            ensure_app_role(conn, password)
        print(f"app role {APP_ROLE} ensured")


if __name__ == "__main__":
    main()
