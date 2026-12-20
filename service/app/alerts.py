"""Alerts to the operator by email (Part O PR 3). They carry ids, counts, statuses and error types: never a
customer's or visitor's text, address or name.

Sent through Resend from alerts@taskwirehq.com to ALERT_TO (a Container Apps env value set by deploy.sh, never
in the repository). If Resend refuses or can't be reached, the same alert goes to the Taskwire Formspree form
(app/notify.py), which also covers a failed customer email send and any Resend error. Formspree's monthly
submission limit is shared with the contact form; the throttle keeps alerts to a few.

Throttle: alerts_sent (migration 008) lets one email per kind through per window, an hour or the UTC day; the
next one says how many were held back. It's in the database, not in memory, so a restart or a second replica
doesn't send again.

Triggers (README, "Alerts"):
- in the request path, sent on a worker thread so nobody waits: an unhandled app error (app/main.py),
  Anthropic refusing a call or failing after the retry (app/llm/anthropic_backend.py), a customer email send
  that failed or may not have gone (app/outbound.py), the chat's daily cost cap reached (app/channels/chat.py);
- daily_checks_if_due(), run with the retention purge from /health (at most hourly; retention.yml wakes a
  scaled-to-zero api daily): claim-check fail-safe counts over the last 24 hours, and the month's spend
  estimate past 70% of MONTHLY_LIMIT_USD. The estimate prices the tokens stored with production's tickets and
  chat turns: eval, gate and CI calls aren't in it, so the Console check before a paid run stays.

Not configured (no pool, no ALERT_TO and no Formspree form: tests, scripts, local runs): nothing is sent.
"""

import logging
import re
import threading
import time
from collections.abc import Callable
from concurrent.futures import Executor, ThreadPoolExecutor
from dataclasses import dataclass
from typing import Literal

import httpx
import psycopg
from psycopg_pool import ConnectionPool

from app import cost, notify

logger = logging.getLogger(__name__)

RESEND_URL = "https://api.resend.com/emails"
SENDER = "Taskwire alerts <alerts@taskwirehq.com>"
USER_AGENT = "support-service/1.0"
TIMEOUT_S = 10.0
MAX_VALUE = 300  # characters per field: an error message, never a document
SPEND_SHARE = 0.7
CHECK_INTERVAL_S = 3600.0
# Straight to Formspree: when Resend has just refused a customer's email, an alert through Resend may fail
# the same way.
FORMSPREE_ONLY = frozenset({"email_send_failed"})

# One plain address, as Resend's "to" takes it. 20 Dec 2026: ALERT_TO went live as "mailto:<address>" (pasted
# from a mail link), which the settings pattern and deploy.sh's check both let through.
PLAIN_ADDRESS = re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9-]+(\.[A-Za-z0-9-]+)*\.[A-Za-z]{2,}")

Window = Literal["hour", "utc_day"]
WINDOW_START = {
    "hour": "now() - interval '1 hour'",
    "utc_day": "date_trunc('day', now() AT TIME ZONE 'UTC') AT TIME ZONE 'UTC'",
}


@dataclass
class Config:
    pool: ConnectionPool
    alert_to: str | None
    resend_key: str | None
    formspree_form: str | None
    monthly_limit_usd: float
    executor: Executor
    transport: httpx.BaseTransport | None = None


_config: Config | None = None


def configure(pool: ConnectionPool | None, alert_to: str | None, resend_key: str | None, formspree_form: str | None,
              monthly_limit_usd: float, executor: Executor | None = None,
              transport: httpx.BaseTransport | None = None) -> None:
    """Called at start-up (app/main.py). Alerts stay off without a pool or without any way to send."""
    global _config  # module state, like the rate limiter: one alert sender per process
    form = None if formspree_form in (None, "off") else formspree_form
    if alert_to and not PLAIN_ADDRESS.fullmatch(alert_to):
        # Not a reason to stop the api: alerts still reach the Formspree form. The value is never logged.
        logger.warning("ALERT_TO is not a plain address (a mailto: prefix?): alerts go to the Formspree form only")
        alert_to = None
    if pool is None or not ((alert_to and resend_key) or form):
        _config = None
        return
    _config = Config(pool, alert_to, resend_key, form, monthly_limit_usd,
                     executor or ThreadPoolExecutor(max_workers=1, thread_name_prefix="alerts"), transport)


def reset() -> None:
    """For tests: alerts off, and the daily checks due again."""
    global _config, _last_check
    _config = None
    _last_check = float("-inf")


def alert(kind: str, fields: dict[str, object], window: Window = "hour") -> None:
    """Queues one alert. Never raises and never blocks the caller."""
    config = _config
    if config is None:
        return
    try:
        config.executor.submit(send_now, config, kind, fields, window)
    except RuntimeError:  # the executor is shut down (the app is stopping)
        logger.warning("alert %s not queued: shutting down", kind)


def send_now(config: Config, kind: str, fields: dict[str, object], window: Window = "hour") -> bool:
    """Throttles, then sends. True if an email went out (through Resend or Formspree)."""
    try:
        with config.pool.connection() as conn:
            held = _claim(conn, kind, window)
    except Exception as error:  # noqa: BLE001  the type only: a driver message can name the host
        logger.error("alert %s not sent: throttle failed (%s)", kind, type(error).__name__)
        return False
    if held is None:
        logger.info("alert %s held back (throttle)", kind)
        return False
    body = {key: _value(value) for key, value in fields.items()}
    if held:
        body["held_back_since_last"] = str(held)
    resend_error = "skipped for this kind" if kind in FORMSPREE_ONLY else _via_resend(config, kind, body)
    if resend_error is None:
        logger.info("alert %s sent", kind)
        return True
    sent = _via_formspree(config, kind, {**body, "resend": resend_error})
    logger.log(logging.INFO if sent else logging.ERROR, "alert %s %s (Resend: %s)", kind,
               "sent through Formspree" if sent else "not sent", resend_error)
    return sent


def _value(value: object) -> str:
    return " ".join(str(value).split())[:MAX_VALUE]


def _claim(conn: psycopg.Connection, kind: str, window: Window) -> int | None:
    """None: an alert of this kind already went out in the window (counted as held back). Otherwise how many
    were held back since the last one."""
    with conn.transaction():
        row = conn.execute(
            f"SELECT last_sent < {WINDOW_START[window]}, suppressed FROM alerts_sent WHERE kind = %s FOR UPDATE",
            (kind,),
        ).fetchone()
        if row is None:
            inserted = conn.execute(
                "INSERT INTO alerts_sent (kind, last_sent) VALUES (%s, now()) ON CONFLICT DO NOTHING", (kind,)
            ).rowcount
            return 0 if inserted else None  # another process claimed it first
        due, held = row
        if not due:
            conn.execute("UPDATE alerts_sent SET suppressed = suppressed + 1 WHERE kind = %s", (kind,))
            return None
        conn.execute("UPDATE alerts_sent SET last_sent = now(), suppressed = 0 WHERE kind = %s", (kind,))
        return held


def _subject(kind: str) -> str:
    return f"[Taskwire support api] alert: {kind}"


def _via_resend(config: Config, kind: str, body: dict[str, str]) -> str | None:
    """None if Resend accepted the email, else why not (a status or an error type, never a body)."""
    if not (config.alert_to and config.resend_key):
        return "not configured"
    text = "\n".join(f"{key}: {value}" for key, value in body.items())
    try:
        with httpx.Client(timeout=TIMEOUT_S, transport=config.transport) as client:
            response = client.post(RESEND_URL, json={
                "from": SENDER, "to": [config.alert_to], "subject": _subject(kind), "text": text,
            }, headers={"Authorization": f"Bearer {config.resend_key}", "User-Agent": USER_AGENT})
    except httpx.HTTPError as error:
        return type(error).__name__
    return None if response.is_success else f"HTTP {response.status_code}"


def _via_formspree(config: Config, kind: str, body: dict[str, str]) -> bool:
    if config.formspree_form is None:
        return False
    return notify.send_notice(config.formspree_form, {"_subject": _subject(kind), "ticket": "-", **body},
                              transport=config.transport)


# -- the daily checks ------------------------------------------------------------------------------------------

_last_check = float("-inf")
_check_lock = threading.Lock()

# No parameters, so psycopg sends these as written: % is LIKE's wildcard, and \\_ in the Python source is
# \_ in SQL, a literal underscore.
FAILSAFE_SQL = """
    SELECT substr(c->>'verdict', length('unsupported_claim: ') + 1) AS failure, count(*)
      FROM (SELECT calls, created_at FROM tickets UNION ALL SELECT calls, created_at FROM chat_turns) t,
           jsonb_array_elements(t.calls) c
     WHERE t.created_at > now() - interval '24 hours'
       AND c->>'step' = 'claim_check' AND c->>'verdict' LIKE 'unsupported\\_claim: check\\_%'
     GROUP BY 1 ORDER BY 1"""

SPEND_SQL = """
    SELECT c->>'model', sum(coalesce((c->>'input_tokens')::bigint, 0))::bigint,
           sum(coalesce((c->>'output_tokens')::bigint, 0))::bigint
      FROM (SELECT calls, created_at FROM tickets UNION ALL SELECT calls, created_at FROM chat_turns) t,
           jsonb_array_elements(t.calls) c
     WHERE t.created_at >= date_trunc('month', now() AT TIME ZONE 'UTC') AT TIME ZONE 'UTC'
       AND c->>'model' LIKE 'claude-%'
     GROUP BY 1"""


def failsafe_counts(conn: psycopg.Connection) -> dict[str, int]:
    """Claim checks that couldn't be done in the last 24 hours, by failure (check_timeout, check_api_error,
    check_unparsable, check_blocked, check_incomplete, ...). These escalate safely; many mean the check is down."""
    return dict(conn.execute(FAILSAFE_SQL).fetchall())


def spend_this_month_usd(conn: psycopg.Connection) -> float:
    """Production's model cost since the 1st (UTC), from the tokens stored with tickets and chat turns, at the
    list prices in app/cost.py. Chat turns older than 29 days are already purged: early in a month that's none."""
    total = 0.0
    for model, input_tokens, output_tokens in conn.execute(SPEND_SQL).fetchall():
        price_in, price_out = cost.price(model)
        total += (input_tokens * price_in + output_tokens * price_out) / 1_000_000
    return total


def daily_checks(config: Config) -> list[str]:
    """Runs both checks and queues an alert for each that fires (one per UTC day each). Returns the kinds."""
    with config.pool.connection() as conn:
        failures = failsafe_counts(conn)
        spent = spend_this_month_usd(conn)
    fired = []
    if failures:
        fired.append("claim_check_failsafe")
        send_now(config, "claim_check_failsafe", {"last_24_hours": ", ".join(f"{k}: {v}" for k, v in failures.items())},
                 "utc_day")
    if spent > SPEND_SHARE * config.monthly_limit_usd:
        fired.append("spend_over_70_percent")
        send_now(config, "spend_over_70_percent", {
            "estimate_usd": f"{spent:.2f}", "monthly_limit_usd": f"{config.monthly_limit_usd:.2f}",
            "scope": "production tickets and chat turns only; eval, gate and CI calls are not counted",
        }, "utc_day")
    return fired


def daily_checks_if_due(clock: Callable[[], float] = time.monotonic) -> None:
    """At most hourly per process, on the alerts thread; each alert is still limited to one per UTC day."""
    global _last_check
    config = _config
    if config is None:
        return
    now = clock()
    with _check_lock:
        if now - _last_check < CHECK_INTERVAL_S:
            return
        _last_check = now
    config.executor.submit(_daily_checks_logged, config)


def _daily_checks_logged(config: Config) -> None:
    try:
        fired = daily_checks(config)
    except Exception as error:  # noqa: BLE001
        logger.error("daily alert checks failed: %s", type(error).__name__)
        return
    logger.info("daily alert checks: %s", ", ".join(fired) or "nothing to report")
