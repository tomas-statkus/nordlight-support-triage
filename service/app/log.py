"""Logging set-up (Part M) and the one helper for logging an unexpected error without its message.

Until Part M nothing configured logging, so Python printed only warnings and above through its
last-resort handler, and Log Analytics never saw a ticket's line (found in Part L). `configure()`
sends INFO and above to stderr, which Container Apps collects.

What may be logged: IDs, routes, statuses, escalation reasons, model names, exception *types*.
Never ticket text, names, emails or drafts. tests/test_logging.py checks that on every path.
"""

import logging
import traceback

FORMAT = "%(asctime)s %(levelname)s %(name)s %(message)s"


def configure(level: int = logging.INFO) -> None:
    """Idempotent: basicConfig does nothing if the root logger already has a handler (pytest's, or
    a second import)."""
    logging.basicConfig(level=level, format=FORMAT)
    # httpx logs every request at INFO, with its URL. Internal host names add nothing to a ticket's line.
    logging.getLogger("httpx").setLevel(logging.WARNING)
    logging.getLogger("httpx2").setLevel(logging.WARNING)


def log_unexpected(logger: logging.Logger, what: str, error: BaseException) -> None:
    """Logs an unexpected error's type and where it happened, but not its message: a bug's message
    can quote the ticket (a ValueError with the text that failed to parse). `logger.exception` would
    print the message on the traceback's last line; the frames alone hold file, line and code only."""
    frames = "".join(traceback.format_tb(error.__traceback__)).rstrip()
    logger.error("%s on an unexpected %s\n%s", what, type(error).__name__, frames)
