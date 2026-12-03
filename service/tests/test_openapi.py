import pytest
from fastapi.testclient import TestClient

from app.main import app

client = TestClient(app)

# The guide's endpoint table: 10 operations on 9 paths (/tickets has GET and POST).
EXPECTED = {
    ("get", "/health"),
    ("post", "/tickets"),
    ("get", "/tickets"),
    ("get", "/tickets/{ticket_id}"),
    ("post", "/tickets/{ticket_id}/review"),
    ("get", "/review"),
    ("post", "/chat"),
    ("post", "/inbound/email"),
    ("get", "/stats"),
    ("post", "/privacy/erase"),
}

VALID_TICKET = {"customer_name": "Test Customer", "customer_email": "test@example.com", "message": "Where is my parcel?"}

# A valid request to each placeholder, so the 501 isn't hidden behind a 422.
PLACEHOLDERS = [
    ("post", "/tickets", {"json": VALID_TICKET}),
    ("get", "/tickets?status=pending_review", {}),
    ("get", "/tickets/T-TEST1", {}),
    ("post", "/tickets/T-TEST1/review", {"json": {"decision": "approve"}}),
    ("get", "/review", {}),
    ("post", "/chat", {}),
    ("post", "/inbound/email", {}),
    ("get", "/stats", {}),
    ("post", "/privacy/erase", {}),
]


def test_openapi_lists_exactly_the_ten_endpoints():
    paths = app.openapi()["paths"]
    operations = {(method, path) for path, methods in paths.items() for method in methods}

    assert operations == EXPECTED


@pytest.mark.parametrize(("method", "url", "kwargs"), PLACEHOLDERS)
def test_unbuilt_endpoints_return_501(method, url, kwargs):
    response = client.request(method, url, **kwargs)

    assert response.status_code == 501
    assert response.json()["detail"].startswith("Not implemented yet (Part ")


def test_unknown_status_filter_is_rejected():
    assert client.get("/tickets?status=pending").status_code == 422
