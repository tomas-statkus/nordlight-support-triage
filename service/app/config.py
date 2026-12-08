"""Settings from environment variables, named as in .env.example.

Locally they come from the repo-root .env (gitignored); in Azure from Container Apps
secrets. Every value is optional here: each Part checks for the ones it needs.
"""

from functools import lru_cache
from pathlib import Path
from typing import Literal

from pydantic import SecretStr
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

    ollama_url: str | None = None
    ollama_chat_model: str | None = None
    ollama_embed_model: str | None = None

    database_url: SecretStr | None = None  # contains the database password
    review_password: SecretStr | None = None

    # /docs, /redoc and /openapi.json. On for development; false in Azure (Part L), where the URL is
    # public and the route list is nobody else's business.
    expose_docs: bool = True


@lru_cache
def get_settings() -> Settings:
    return Settings()
