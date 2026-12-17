"""The database role in Bicep (infra/): only the api's init container gets the admin's URL. Text checks on
the Bicep source, so they run without az; `az bicep build` (ci.yml's infra job) checks that it compiles."""

import re
from pathlib import Path

from app.db.roles import APP_ROLE

INFRA = Path(__file__).resolve().parents[2] / "infra"
APPS = (INFRA / "modules" / "apps.bicep").read_text()
MAIN = (INFRA / "main.bicep").read_text()


def block(text: str, start: str) -> str:
    """From `start` to its matching closing bracket."""
    i = text.index(start)
    opening = text.index("[", i)
    depth = 0
    for j in range(opening, len(text)):
        depth += {"[": 1, "]": -1}.get(text[j], 0)
        if depth == 0:
            return text[i : j + 1]
    raise AssertionError(f"unclosed {start}")


API = APPS[APPS.index("resource api ") : APPS.index("resource loadKb ")]
JOB = APPS[APPS.index("resource loadKb ") :]


def test_only_the_init_container_references_the_admin_url():
    init = block(API, "initContainers:")
    assert "secretRef: 'migration-database-url'" in init and "secretRef: 'app-db-password'" in init
    assert APPS.count("secretRef: 'migration-database-url'") == 1
    assert APPS.count("secretRef: 'app-db-password'") == 1


def test_the_api_container_and_the_job_connect_as_the_app_role():
    api_containers = block(API[API.index("initContainers:") + 1 :], "containers:")
    assert "{ name: 'DATABASE_URL', secretRef: 'database-url' }" in api_containers
    assert "migration-database-url" not in api_containers and "app-db-password" not in api_containers
    assert "migration-database-url" not in JOB and "{ name: 'DATABASE_URL', secretRef: 'database-url' }" in JOB
    database_url = re.search(r"\n\s+databaseUrl: '([^']+)'", MAIN).group(1)
    assert database_url.startswith("postgresql://${appLogin}:${pgAppPassword}@")
    assert f"var appLogin = '{APP_ROLE}'" in MAIN


def test_the_init_container_runs_the_api_image_and_the_app_role_command():
    init = block(API, "initContainers:")
    assert "image: apiImage" in init
    assert "command: ['python', '-m', 'app.db.migrate', '--app-role']" in init


def test_the_app_password_is_generated_secure_and_never_output():
    assert re.search(r"@secure\(\)\nparam pgAppPassword string = '\$\{toUpper\(uniqueString\(newGuid\(\)\)\)\}", MAIN)
    assert not re.search(r"^output .*(pgAppPassword|appDbPassword|migrationDatabaseUrl)", MAIN + APPS, re.MULTILINE)


def test_the_email_secrets_reach_only_the_api_container():
    # Part N: not the init container (migrations) nor the load-kb job.
    for name, secret in (("RESEND_API_KEY", "resend-api-key"), ("INBOUND_HMAC_SECRET", "inbound-hmac-secret")):
        assert APPS.count(f"{{ name: '{name}', secretRef: '{secret}' }}") == 1
        assert secret not in JOB
    init = block(API, "initContainers:")
    assert "resend" not in init and "inbound" not in init
