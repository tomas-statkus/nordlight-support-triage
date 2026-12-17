""".env.example lists every setting (Part J): a new Settings field must be added there too, or a
fresh clone's .env won't know about it. Reads the example file only, never the real .env."""

import re

from app.config import ENV_FILE, Settings

EXAMPLE = ENV_FILE.with_name(".env.example")

# Settings that aren't Settings fields: Compose reads them (POSTGRES_PASSWORD, DOCKER_OLLAMA_URL),
# or the db tests do (TEST_DATABASE_URL).
NOT_IN_SETTINGS = {"POSTGRES_PASSWORD", "DOCKER_OLLAMA_URL", "TEST_DATABASE_URL"}


def example_names() -> set[str]:
    return set(re.findall(r"^([A-Z][A-Z0-9_]*)=", EXAMPLE.read_text(encoding="utf-8"), flags=re.MULTILINE))


def test_every_setting_is_in_env_example():
    expected = {name.upper() for name in Settings.model_fields}
    assert expected - example_names() == set()


def test_env_example_has_no_unknown_names():
    known = {name.upper() for name in Settings.model_fields} | NOT_IN_SETTINGS
    assert example_names() - known == set()


def test_env_example_holds_no_secrets():
    values = dict(re.findall(r"^([A-Z_]+)=(.*)$", EXAMPLE.read_text(encoding="utf-8"), flags=re.MULTILINE))
    secrets = {name: value for name, value in values.items() if any(w in name for w in ("KEY", "PASSWORD", "SECRET")) and value}
    assert secrets == {}
