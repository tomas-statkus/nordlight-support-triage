"""Deletes everything stored for one email address (Parts M2 and N): the chat and email tickets that
carry it, with their conversations, reviews and sent replies, and the chats and chat turns behind them. Until Part O's
/privacy/erase, this is how a deletion request is carried out. It prints counts, never the data.

    cd service && python -m scripts.erase_chat --email visitor@example.com [--dry-run]

In Azure the database is private, so run it inside the api container (README, Part M2):
    az containerapp exec -n api -g rg-nordlight-prod --command "python -m scripts.erase_chat --email <address>"

A visitor who left no email can't be found: their messages are stored without it and are deleted
within 30 days (app/retention.py).

Not covered, because it isn't in this database: the copies in Gmail (delete them by hand) and Resend's
copy of sent replies (deleted after 30 days; sooner only through Resend support).
"""

import argparse
import sys

import psycopg

from app.config import get_settings
from app.db import connect


def erase(conn: psycopg.Connection, email: str, dry_run: bool = False) -> tuple[int, int]:
    """(tickets, chats) deleted for `email`, compared case-insensitively. One transaction; with
    dry_run it's rolled back."""
    with conn.transaction() as tx:
        ids = [row[0] for row in conn.execute(
            "SELECT id FROM tickets WHERE channel IN ('chat', 'email') AND lower(customer_email) = lower(%s)", (email.strip(),)
        ).fetchall()]
        chats = conn.execute("DELETE FROM chats WHERE ticket_id = ANY(%s)", (ids,)).rowcount  # cascades to turns
        tickets = conn.execute("DELETE FROM tickets WHERE id = ANY(%s)", (ids,)).rowcount  # messages, reviews
        if dry_run:
            raise psycopg.Rollback(tx)  # psycopg ends this block with a rollback, not an error
    return tickets, chats


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--email", required=True)
    parser.add_argument("--dry-run", action="store_true", help="count, then roll back")
    args = parser.parse_args()
    settings = get_settings()
    if settings.database_url is None:
        sys.exit("Not set: DATABASE_URL")
    with connect(settings.database_url.get_secret_value(), vector=False) as conn:
        tickets, chats = erase(conn, args.email, args.dry_run)
    verb = "would delete" if args.dry_run else "deleted"
    print(f"{verb}: {tickets} chat and email tickets, {chats} chats (with their turns, messages, reviews and sends)")


if __name__ == "__main__":
    main()
