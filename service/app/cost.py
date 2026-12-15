"""The chat's daily model-cost cap (Part M2): past CHAT_DAILY_CAP_EUR of model cost since midnight UTC,
the chat stops calling the model and asks for an email instead, until the next UTC day.

Cost is computed from the tokens stored with every chat turn (chat_turns), at Anthropic's list prices.
Only the chat counts: /tickets needs the reviewer password. The Anthropic workspace's own spend
limit (Part A) stays the last line.

Prices are in USD and the cap is in EUR; a dollar is counted as a euro. A euro is worth more than a
dollar, so this overstates the cost and the cap trips early, never late. Requests already in flight
when the cap is reached can still finish: at most one call each over it.
"""

import psycopg

# USD per million tokens (input, output), Claude API list prices for prompts under 100k tokens,
# from platform.claude.com/docs (models/haiku-5-5/overview), checked 15 Dec 2026. Same as eval/gate.py.
PRICES_USD: dict[str, tuple[float, float]] = {
    "claude-haiku-5-5": (0.10, 0.50),
    "claude-sonnet-5-5": (2.00, 10.00),
    "claude-opus-5-5": (4.00, 20.00),
    "claude-fable-5-2": (8.00, 40.00),
}
# A model not in the table (a new default, a dated snapshot of another family) is priced at the
# highest rate: an unknown price must not make the cap trip late.
UNKNOWN_MODEL = max(PRICES_USD.values())


def price(model: str) -> tuple[float, float]:
    """The model's (input, output) price. Matches dated snapshots ("claude-haiku-5-5-20261007")."""
    for name, rates in PRICES_USD.items():
        if model == name or model.startswith(name + "-"):
            return rates
    return UNKNOWN_MODEL


def spent_today_eur(conn: psycopg.Connection) -> float:
    """Model cost of today's chat turns (UTC day), one dollar counted as one euro."""
    rows = conn.execute(
        """SELECT model, coalesce(sum(input_tokens), 0), coalesce(sum(output_tokens), 0)
           FROM chat_turns
           WHERE created_at >= date_trunc('day', now() AT TIME ZONE 'UTC') AT TIME ZONE 'UTC'
             AND model IS NOT NULL
           GROUP BY model"""
    ).fetchall()
    total = 0.0
    for model, tokens_in, tokens_out in rows:
        rate_in, rate_out = price(model)
        total += (tokens_in * rate_in + tokens_out * rate_out) / 1_000_000
    return total
