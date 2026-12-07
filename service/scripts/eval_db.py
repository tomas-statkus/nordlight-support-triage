"""The throwaway database every evaluation script uses (Part G), never the dev database.

Evaluation tickets stored in the dev database would show up on /review and be counted in Part O's
stats. So the scripts store them in `nordlight_eval` on the same server: by default DATABASE_URL
with only the database name changed, or --database-url. This module refuses the dev database and
any name without "eval" in it, creates the database if it's missing, migrates it, loads the KB
(only new or changed articles are embedded) and points the app's settings at it.
"""

import os

import psycopg
from psycopg import sql
from psycopg.conninfo import conninfo_to_dict, make_conninfo

from app.config import get_settings
from app.db import connect
from app.db.migrate import migrate_url
from app.kb import read_collection, upsert_collection
from app.llm.embed import ollama_embedder
from app.pipeline.triage import KB_COLLECTION

EVAL_DB = "nordlight_eval"


class NotAnEvalDatabase(ValueError):
    pass


def _where(url: str) -> tuple[str, str, str]:
    params = conninfo_to_dict(url)
    return params.get("host") or "localhost", str(params.get("port") or 5432), params.get("dbname") or ""


def eval_url(dev_url: str, override: str | None = None) -> str:
    """The evaluation database's URL. Raises NotAnEvalDatabase for the dev database itself or a
    name without "eval", so a typo can't put evaluation tickets on the review page."""
    url = override or make_conninfo(dev_url, dbname=EVAL_DB)
    if _where(url) == _where(dev_url):
        raise NotAnEvalDatabase("that is the dev database (DATABASE_URL); evaluations use a throwaway one")
    if "eval" not in _where(url)[2]:
        raise NotAnEvalDatabase(f"database {_where(url)[2]!r} has no 'eval' in its name")
    return url


def database_name(url: str) -> str:
    return _where(url)[2]


def _create_if_missing(url: str) -> bool:
    name = database_name(url)
    with psycopg.connect(make_conninfo(url, dbname="postgres"), autocommit=True, connect_timeout=2) as conn:
        if conn.execute("SELECT 1 FROM pg_database WHERE datname = %s", (name,)).fetchone():
            return False
        conn.execute(sql.SQL("CREATE DATABASE {}").format(sql.Identifier(name)))
        return True


COLLECTIONS = (KB_COLLECTION, "taskwire")  # Part I: Taskwire's answer evaluation searches its own KB


def prepare(url: str, collections: tuple[str, ...] = COLLECTIONS) -> None:
    """Creates, migrates and loads the KB collections into the evaluation database, then makes it
    the app's DATABASE_URL for this process (an environment variable wins over .env)."""
    settings = get_settings()
    if settings.ollama_url is None or settings.ollama_embed_model is None:
        raise SystemExit("Not set: OLLAMA_URL or OLLAMA_EMBED_MODEL")
    created = _create_if_missing(url)
    migrate_url(url)
    embed = ollama_embedder(settings.ollama_url, settings.ollama_embed_model)
    print(f"Evaluation database {database_name(url)!r}{' (created)' if created else ''}")
    with connect(url) as conn:
        for collection in collections:
            report = upsert_collection(conn, collection, read_collection(collection), embed,
                                       settings.ollama_embed_model)
            print(f"  KB {collection}: {report.added} added, {report.reembedded} re-embedded, "
                  f"{report.unchanged} unchanged, {report.deleted} deleted")
    os.environ["DATABASE_URL"] = url
    get_settings.cache_clear()  # lru_cache: the next get_settings() reads the environment again


def use_eval_database(override: str | None) -> str:
    """For a script's main(): the evaluation database's URL, prepared and in use. Exits on refusal."""
    settings = get_settings()
    if settings.database_url is None:
        raise SystemExit("Not set: DATABASE_URL (the evaluation database is on the same server)")
    try:
        url = eval_url(settings.database_url.get_secret_value(), override)
    except NotAnEvalDatabase as refused:
        raise SystemExit(f"Refusing --database-url: {refused}") from None
    prepare(url)
    return url
