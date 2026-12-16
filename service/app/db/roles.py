"""The api's own database role: DML on the app's tables, nothing else.

In Azure the api connects as APP_ROLE, not as the server admin, so a bug or an injected query in the
app can read and change rows but can't create, alter or drop anything, or touch other databases.
Migrations still need the admin: the api revision's init container runs them as the admin and then
calls ensure_app_role(), so the admin password lives only in the init container's environment.

    cd service && python -m app.db.migrate --app-role   # DATABASE_URL = admin, APP_DB_PASSWORD set

ensure_app_role() is idempotent and runs on every deploy: it creates the role if missing, sets its
password (so each infra/deploy.sh run rotates it, like the admin's) and re-applies the grants, so a
table added by a later migration is covered even without the default privileges below.
"""

import psycopg
from psycopg import sql

APP_ROLE = "nordlight_app"
DML = "SELECT, INSERT, UPDATE, DELETE"


def ensure_app_role(conn: psycopg.Connection, password: str, role: str = APP_ROLE) -> None:
    """Creates or updates `role` with LOGIN and `password`, and grants it DML on every table in the
    public schema, read-only on schema_migrations, no CREATE on the schema. Run as the admin that owns
    the tables (the one migrations run as), on an autocommit connection or inside a transaction."""
    if not password:
        raise ValueError("the app role needs a password")
    name = sql.Identifier(role)
    # The password goes in as a literal: CREATE/ALTER ROLE take no bind parameters. The server logs no
    # statements (log_statement = none, pgaudit.log = none on the Azure server, checked 15 Dec 2026).
    # The attributes are set at creation only. Azure's admin is not a superuser, and Postgres 16 refuses it
    # any ALTER ROLE that names SUPERUSER (even NOSUPERUSER, unchanged), so a later run sets only LOGIN and
    # the password, which the admin may change on a role it created (test_roles.py, as_azure_admin).
    exists = conn.execute("SELECT 1 FROM pg_roles WHERE rolname = %s", (role,)).fetchone()
    statement = (
        "ALTER ROLE {} WITH LOGIN PASSWORD {}" if exists
        else "CREATE ROLE {} WITH LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOINHERIT PASSWORD {}"
    )
    conn.execute(sql.SQL(statement).format(name, sql.Literal(password)))
    database = sql.Identifier(conn.info.dbname)
    for statement in (
        "GRANT CONNECT ON DATABASE {db} TO {role}",
        "GRANT USAGE ON SCHEMA public TO {role}",
        "REVOKE CREATE ON SCHEMA public FROM {role}",
        "GRANT " + DML + " ON ALL TABLES IN SCHEMA public TO {role}",
        "GRANT USAGE, SELECT ON ALL SEQUENCES IN SCHEMA public TO {role}",
        # Tables and sequences the admin creates later (the next migration) are granted at creation,
        # before this function runs again.
        "ALTER DEFAULT PRIVILEGES IN SCHEMA public GRANT " + DML + " ON TABLES TO {role}",
        "ALTER DEFAULT PRIVILEGES IN SCHEMA public GRANT USAGE, SELECT ON SEQUENCES TO {role}",
    ):
        conn.execute(sql.SQL(statement).format(db=database, role=name))
    # The migration record is read-only for the app: start-up reads it, only the admin writes it.
    # Absent on a database that was never migrated (ensure_app_role normally runs right after migrate).
    if conn.execute("SELECT to_regclass('schema_migrations')").fetchone()[0] is not None:
        conn.execute(sql.SQL("REVOKE INSERT, UPDATE, DELETE, TRUNCATE ON schema_migrations FROM {}").format(name))
