"""Postgres connections. Raw SQL through psycopg 3; no ORM."""

import psycopg
from pgvector.psycopg import register_vector
from psycopg_pool import ConnectionPool

CONNECT_TIMEOUT_S = 2
POOL_MIN, POOL_MAX = 1, 5  # one replica, sync routes in FastAPI's thread pool; raise with Part J's scaling
POOL_WAIT_S = 5.0  # a request waits this long for a free connection, then fails with PoolTimeout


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


def _configure(conn: psycopg.Connection) -> None:
    register_vector(conn)  # looks up the vector type: a query, so a transaction is open
    conn.commit()  # the pool refuses a new connection that isn't idle


def make_pool(url: str) -> ConnectionPool:
    """The app's connection pool (Part C deferred it). Every connection has the vector type
    registered, as connect() does. Not opened here: the app's lifespan opens and closes it."""
    return ConnectionPool(
        url,
        min_size=POOL_MIN,
        max_size=POOL_MAX,
        timeout=POOL_WAIT_S,
        kwargs={"connect_timeout": CONNECT_TIMEOUT_S},
        configure=_configure,
        open=False,
        name="nordlight",
    )
