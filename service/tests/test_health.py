import pytest
from fastapi.testclient import TestClient

from app.config import Settings, get_settings
from app.main import app

client = TestClient(app)


@pytest.fixture
def settings(monkeypatch):
    """Health reads settings through get_settings; tests replace it so the developer's .env never counts."""
    monkeypatch.delenv("DATABASE_URL", raising=False)
    values = {}
    app.dependency_overrides[get_settings] = lambda: Settings(_env_file=None, **values)
    yield values
    app.dependency_overrides.clear()


def test_health_reports_app_ok_and_unconfigured_backends(settings):
    response = client.get("/health")

    assert response.status_code == 200
    assert response.json() == {"app": "ok", "database": "not_configured", "model_backend": "not_configured"}


def test_unreachable_database_is_an_error_not_a_failure(settings):
    settings["database_url"] = "postgresql://nobody:fake-pass@127.0.0.1:1/none"

    response = client.get("/health")

    assert response.status_code == 200
    assert response.json()["database"] == "error"


@pytest.mark.db
def test_reachable_database_is_ok(settings, migrated_url):
    settings["database_url"] = migrated_url

    assert client.get("/health").json()["database"] == "ok"


def test_docs_page_is_served():
    response = client.get("/docs")

    assert response.status_code == 200
    assert "swagger" in response.text.lower()
