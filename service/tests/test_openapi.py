import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.config import Settings
from app.main import app, docs_urls, get_pool
from tests.conftest import REVIEWER

client = TestClient(app)

# The guide's endpoint table (10 operations on 9 paths), plus the review page's form post (Part E)
# the chat's warm-up and email posts (Part M2), and the email retry (Part N).
EXPECTED = {
    ("get", "/health"),
    ("post", "/tickets"),
    ("get", "/tickets"),
    ("get", "/tickets/{ticket_id}"),
    ("post", "/tickets/{ticket_id}/review"),
    ("get", "/review"),
    ("post", "/review/{ticket_id}"),
    ("post", "/review/{ticket_id}/retry-send"),
    ("post", "/chat"),
    ("post", "/chat/warm"),
    ("post", "/chat/email"),
    ("post", "/inbound/email"),
    ("get", "/stats"),
    ("post", "/privacy/erase"),
    ("get", "/agent/kb/search"),  # Part Q
    ("post", "/agent/tickets"),
    ("get", "/agent/tickets/{ticket_id}/status"),
}

# Placeholders for later Parts; /privacy/erase needs the reviewer password already. (/stats: Part O PR 3.)
PLACEHOLDERS = [
    ("post", "/privacy/erase"),
]


def test_openapi_lists_exactly_the_expected_endpoints():
    paths = app.openapi()["paths"]
    operations = {(method, path) for path, methods in paths.items() for method in methods}

    assert operations == EXPECTED


@pytest.mark.parametrize(("expose", "status"), [(True, 200), (False, 404)])
def test_docs_routes_follow_expose_docs(expose, status):
    """Azure sets EXPOSE_DOCS=false (Part L): no /docs, /redoc or /openapi.json on the public URL."""
    docs_app = FastAPI(**docs_urls(Settings(_env_file=None, expose_docs=expose)))
    docs_client = TestClient(docs_app)

    for url in ("/docs", "/redoc", "/openapi.json"):
        assert docs_client.get(url).status_code == status


@pytest.mark.parametrize(("method", "url"), PLACEHOLDERS)
def test_unbuilt_endpoints_return_501(app_settings, method, url):
    response = client.request(method, url, auth=REVIEWER)

    assert response.status_code == 501
    assert response.json()["detail"].startswith("Not implemented yet (Part ")


@pytest.fixture
def any_pool(app_settings):
    """Validation is checked after the dependencies, so the pool must exist; it is never used."""
    app.dependency_overrides[get_pool] = lambda: object()


def test_unknown_status_filter_is_rejected(any_pool):
    assert client.get("/tickets?status=pending", auth=REVIEWER).status_code == 422


@pytest.mark.parametrize("url", ["/tickets/T-TEST1", "/tickets/12345"])
def test_ticket_ids_must_be_uuids(any_pool, url):
    assert client.get(url, auth=REVIEWER).status_code == 422
