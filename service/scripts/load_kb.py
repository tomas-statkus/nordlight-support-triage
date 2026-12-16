"""Loads kb/<collection>/*.md into Postgres. Safe to run again: only new or changed articles
are embedded, and articles whose file is gone are deleted.

    cd service && python -m scripts.load_kb [--collection nordlight]

Needs DATABASE_URL, OLLAMA_URL and OLLAMA_EMBED_MODEL. Runs pending migrations first: locally, as the
admin, that migrates a fresh database. In Azure the job connects as the api's role (nordlight_app,
DML only): with nothing pending that is a no-op, and with something pending it fails before touching
the KB (the api's init container migrates; tests/test_roles.py).
"""

import argparse
import sys

from app.config import get_settings
from app.db import connect
from app.db.migrate import migrate_url
from app.kb import read_collection, upsert_collection
from app.llm.embed import ollama_embedder


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--collection", default="nordlight", help="folder name under kb/ (default: nordlight)")
    args = parser.parse_args()

    settings = get_settings()
    missing = [name for name, value in [("DATABASE_URL", settings.database_url), ("OLLAMA_URL", settings.ollama_url),
                                        ("OLLAMA_EMBED_MODEL", settings.ollama_embed_model)] if value is None]
    if missing:
        sys.exit(f"Not set: {', '.join(missing)}")
    url = settings.database_url.get_secret_value()

    migrate_url(url)
    articles = read_collection(args.collection)
    embed = ollama_embedder(settings.ollama_url, settings.ollama_embed_model)
    with connect(url) as conn:
        report = upsert_collection(conn, args.collection, articles, embed, settings.ollama_embed_model)
    print(f"{args.collection}: {report.added} added, {report.reembedded} re-embedded, "
          f"{report.unchanged} unchanged, {report.deleted} deleted")


if __name__ == "__main__":
    main()
