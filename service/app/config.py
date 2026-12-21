"""Settings from environment variables, named as in .env.example.

Locally they come from the repo-root .env (gitignored); in Azure from Container Apps
secrets. Every value is optional here: each Part checks for the ones it needs.
"""

from datetime import date
from functools import lru_cache
from pathlib import Path
from typing import Literal

from pydantic import Field, SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict

# service/app/config.py -> repo root. Absolute, so it doesn't depend on the working directory.
ENV_FILE = Path(__file__).resolve().parents[2] / ".env"


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=ENV_FILE,  # a missing file (Docker, CI) is skipped
        env_ignore_empty=True,  # "MODEL_BACKEND=" copied from .env.example means unset
        extra="ignore",
    )

    model_backend: Literal["ollama", "anthropic"] | None = None
    anthropic_api_key: SecretStr | None = None
    anthropic_model: str | None = None
    # Part O's claim check (app/pipeline/claims.py). A default, not a Bicep setting: the check stays Haiku
    # whatever ANTHROPIC_MODEL drafts with, so its evaluation (eval/data/claim_cases.csv) keeps applying.
    claim_check_model: str = "claude-haiku-5-5"
    # In the chat, "shadow" runs the check and stores its verdict but never escalates on it; "enforce"
    # escalates an unsupported claim. Shadow until real-traffic false flags are low (README, Part O).
    # Email always enforces: a person reviews every draft anyway.
    claim_check_chat_mode: Literal["shadow", "enforce"] = "shadow"

    ollama_url: str | None = None
    ollama_chat_model: str | None = None
    ollama_embed_model: str | None = None

    database_url: SecretStr | None = None  # contains the database password
    review_password: SecretStr | None = None

    # /docs, /redoc and /openapi.json. On for development; false in Azure (Part L), where the URL is
    # public and the route list is nobody else's business.
    expose_docs: bool = True

    # The chat (Part M2). taskwirehq.com and www are allowed in code (app/main.py CHAT_ORIGINS); this adds
    # one more, for testing a Cloudflare Pages preview against this api. Unset (and never set by Bicep)
    # means off; set it only for a test window (README, Part M2).
    chat_preview_origin: str | None = Field(default=None, pattern=r"^https://[a-z0-9.-]+$")
    # Past this much model cost since midnight UTC, the chat asks for an email instead (app/cost.py).
    chat_daily_cap_eur: float = Field(default=2.0, ge=0)
    # The Formspree form chat notices go to (app/notify.py): Taskwire's form, also the site's contact form.
    # Public (it's in the site's page), so a default here and no Bicep change. "off": the api sends no
    # notice and the widget posts it from the browser (the fallback if Formspree refuses server posts).
    formspree_form: str | None = Field(default="mvkrregv", pattern=r"^[A-Za-z0-9]+$")

    # The email channel (Part N). Both are secrets. Without the first, /inbound/email answers 503; without
    # the second, an email ticket can't be approved (503) and stays in the queue.
    inbound_hmac_secret: SecretStr | None = Field(default=None, min_length=32)  # shared with infra/email-worker
    resend_api_key: SecretStr | None = None  # a sending-only key, limited to taskwirehq.com

    # Alerts (Part O PR 3, app/alerts.py): the operator's address, set by deploy.sh as a Container Apps env
    # value (personal data: never in the repository). Unset: alerts go to the Formspree form only. No pattern
    # here: a bad value must never stop the api. app/alerts.py checks it and falls back to Formspree.
    alert_to: str | None = None
    # Part Q: the Bearer token for the /agent/ routes (app/auth.py), used by mcp_server/ and agent/. Local only:
    # never set in Azure. Generate with `openssl rand -hex 32`.
    agent_api_token: SecretStr | None = Field(default=None, min_length=32)
    # /stats (app/stats.py) counts real traffic from this date on (earlier: launch tests and drills), and leaves
    # out tickets from ALERT_TO and these extra addresses (comma-separated; personal data, never committed).
    stats_real_since: date = date(2026, 12, 21)
    stats_test_emails: str | None = None
    # The org's monthly Anthropic spend limit, prod and dev together; the daily check alerts past 70% of it.
    monthly_limit_usd: float = Field(default=10.0, gt=0)


@lru_cache
def get_settings() -> Settings:
    return Settings()
