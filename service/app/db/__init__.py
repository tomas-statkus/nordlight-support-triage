"""Postgres connections. Raw SQL through psycopg 3; no ORM."""

import psycopg
from pgvector.psycopg import register_vector

CONNECT_TIMEOUT_S = 2


def connect(url: str, *, vector: bool = True, autocommit: bool = False) -> psycopg.Connection:
    """A new connection. vector=True lets numpy arrays and lists pass as pgvector values;
    it needs the extension, so the migration runner connects with vector=False."""
    conn = psycopg.connect(url, connect_timeout=CONNECT_TIMEOUT_S, autocommit=autocommit)
    if vector:
        register_vector(conn)
    return conn


def check(url: str) -> None:
    """Raises if the database can't be reached or can't answer a query."""
    with connect(url, vector=False) as conn:
        conn.execute("SELECT 1").fetchone()
