"""Reviewer authentication and CSRF (app/auth.py). No database: routes fail auth before using it."""

import json
from uuid import UUID

import pytest
from fastapi.routing import APIRoute
from fastapi.testclient import TestClient

from app.auth import SECURITY_HEADERS, csrf_token
from app.config import Settings
from app.main import app, get_backends, get_pool
from tests.conftest import REVIEWER

client = TestClient(app)
TICKET_ID = UUID("00000000-0000-4000-8000-000000000001")  # fictional

# The only routes anyone may call without the reviewer password. Adding a route here is a decision.
PUBLIC = {
    ("GET", "/health"),
    ("POST", "/chat"),  # Part M: the website's chat
    ("POST", "/chat/warm"),  # Part M2: wakes the service; no data, no model cost
    ("POST", "/chat/email"),  # Part M2: the conversation id (a uuid only the page has) is the permission
    ("POST", "/inbound/email"),  # Part N: authenticated by its webhook signature instead
}


def app_routes():
    for route in app.routes:
        if isinstance(route, APIRoute):
            for method in route.methods:
                yield method, route.path


# Part Q: these take the agent token instead (tests/test_agent_routes.py), never the review password.
AGENT = {
    ("GET", "/agent/kb/search"),
    ("POST", "/agent/tickets"),
    ("GET", "/agent/tickets/{ticket_id}/status"),
}

PROTECTED = sorted(set(app_routes()) - PUBLIC - AGENT)


def url(path: str) -> str:
    return path.replace("{ticket_id}", str(TICKET_ID))


@pytest.fixture
def unused_dependencies(app_settings):
    """Authentication must refuse before any of these is touched."""
    app.dependency_overrides[get_pool] = lambda: object()
    app.dependency_overrides[get_backends] = lambda: object()


def test_the_public_list_matches_real_routes():
    assert PUBLIC <= set(app_routes()) and AGENT <= set(app_routes())
    assert len(PROTECTED) == 9


@pytest.mark.parametrize(("method", "path"), PROTECTED)
def test_every_other_route_needs_the_password(unused_dependencies, method, path):
    no_auth = client.request(method, url(path))
    wrong = client.request(method, url(path), auth=(REVIEWER[0], "wrong-password"))

    assert no_auth.status_code == wrong.status_code == 401
    assert no_auth.headers["www-authenticate"] == 'Basic realm="Nordlight review"'


@pytest.mark.parametrize(("method", "path"), PROTECTED)
def test_no_configured_password_means_closed_not_open(unused_dependencies, app_settings, method, path):
    del app_settings["review_password"]

    assert client.request(method, url(path), auth=REVIEWER).status_code == 503


def test_the_right_password_with_any_user_name_gets_through(unused_dependencies):
    # past auth: still a placeholder (deferred from Part O PR 3), so no database is needed
    assert client.post("/privacy/erase", auth=("someone else", REVIEWER[1])).status_code == 501


def test_security_headers_on_every_response(app_settings):
    for response in (client.get("/health"), client.get("/review")):
        for name, value in SECURITY_HEADERS.items():
            assert response.headers[name] == value


# -- CSRF on the review form -------------------------------------------------------------------------


def settings_with_password() -> Settings:
    return Settings(_env_file=None, review_password=REVIEWER[1])


def form(token: str, decision: str = "reject") -> dict:
    return {"decision": decision, "final_reply": "", "csrf_token": token}


def test_the_token_is_per_reviewer_and_ticket_and_needs_the_password():
    settings = settings_with_password()
    token = csrf_token(settings, REVIEWER[0], TICKET_ID)

    assert token == csrf_token(settings, REVIEWER[0], TICKET_ID)  # stable: no session store needed
    assert token != csrf_token(settings, "other reviewer", TICKET_ID)
    assert token != csrf_token(settings, REVIEWER[0], UUID(int=2))
    assert token != csrf_token(Settings(_env_file=None, review_password="other"), REVIEWER[0], TICKET_ID)


@pytest.mark.parametrize(
    ("token", "headers"),
    [
        ("", {}),
        ("0" * 64, {}),
        (None, {"Sec-Fetch-Site": "cross-site"}),  # right token, but another site submitted the form
        (None, {"Origin": "https://attacker.example"}),
    ],
)
def test_a_form_post_without_a_valid_same_site_token_is_refused(unused_dependencies, token, headers):
    token = csrf_token(settings_with_password(), REVIEWER[0], TICKET_ID) if token is None else token
    response = client.post(f"/review/{TICKET_ID}", data=form(token), headers=headers, auth=REVIEWER)

    assert response.status_code == 403


def test_another_tickets_token_is_refused(unused_dependencies):
    token = csrf_token(settings_with_password(), REVIEWER[0], UUID(int=2))
    response = client.post(f"/review/{TICKET_ID}", data=form(token), auth=REVIEWER)

    assert response.status_code == 403


@pytest.mark.parametrize("path", ["/tickets", f"/tickets/{TICKET_ID}/review"])
def test_json_endpoints_refuse_a_body_an_html_form_could_send(unused_dependencies, path):
    """A cross-site form can post text/plain, never application/json, so these need no CSRF token."""
    body = json.dumps({"decision": "reject", "customer_name": "x", "customer_email": "x", "message": "x"})
    response = client.post(path, content=body, headers={"Content-Type": "text/plain"}, auth=REVIEWER)

    assert response.status_code == 422


# -- the headers a real browser sends (TestClient sends neither Origin nor Sec-Fetch-*) ------------


def browser_form_headers(origin: str, fetch_site: str) -> dict:
    """What Chromium (Chrome, Opera, Edge) sends when a page submits a <form method="post">."""
    return {
        "Origin": origin,
        "Sec-Fetch-Site": fetch_site,
        "Sec-Fetch-Mode": "navigate",
        "Sec-Fetch-Dest": "document",
        "Sec-Fetch-User": "?1",
        "Content-Type": "application/x-www-form-urlencoded",
    }


@pytest.fixture
def recorded_reviews(unused_dependencies, monkeypatch):
    """Replaces the database write, so a post that passes every check returns 303 without a database."""
    calls = []
    monkeypatch.setattr("app.main._review", lambda pool, ticket_id, review, *_: calls.append(review))
    return calls


def browser_post(host: str, headers: dict, token: str | None = None):
    token = token if token is not None else csrf_token(settings_with_password(), REVIEWER[0], TICKET_ID)
    browser = TestClient(app, base_url=f"http://{host}")
    return browser.post(f"/review/{TICKET_ID}", data=form(token), headers=headers, auth=REVIEWER, follow_redirects=False)


HOSTS = ["127.0.0.1:8000", "localhost:8000"]


@pytest.mark.parametrize("host", HOSTS)
@pytest.mark.parametrize(
    "origin",
    [
        "http://{host}",  # what a browser sends now that the page's Referrer-Policy is same-origin
        "null",  # what it sent under no-referrer (the bug); a page loaded before the fix still does
    ],
)
def test_a_same_origin_browser_form_post_is_accepted(recorded_reviews, host, origin):
    response = browser_post(host, browser_form_headers(origin.format(host=host), "same-origin"))

    assert (response.status_code, response.headers.get("location")) == (303, "/review")
    assert [r.decision for r in recorded_reviews] == ["reject"]


@pytest.mark.parametrize("host", HOSTS)
@pytest.mark.parametrize(
    ("origin", "fetch_site"),
    [
        ("https://attacker.example", "cross-site"),
        ("null", "cross-site"),  # a sandboxed iframe on another site
        ("http://localhost:3000", "same-site"),  # another app on this machine: same site, other origin
    ],
)
def test_a_cross_site_browser_form_post_is_refused_even_with_a_valid_token(recorded_reviews, host, origin, fetch_site):
    response = browser_post(host, browser_form_headers(origin, fetch_site))

    assert (response.status_code, response.json()["detail"]) == (403, "Cross-site request refused")
    assert recorded_reviews == []


def test_the_other_loopback_name_is_another_origin(recorded_reviews):
    """A page from localhost posting to 127.0.0.1 is cross-site to the browser, and refused."""
    response = browser_post("127.0.0.1:8000", browser_form_headers("http://localhost:8000", "cross-site"))

    assert response.status_code == 403


@pytest.mark.parametrize(
    ("origin", "expected"),
    [("http://127.0.0.1:8000", 303), ("null", 403), ("https://attacker.example", 403)],
)
def test_without_sec_fetch_site_origin_decides(recorded_reviews, origin, expected):
    """Older browsers send Origin but no Sec-Fetch-Site; then "null" proves nothing and is refused."""
    headers = {"Origin": origin, "Content-Type": "application/x-www-form-urlencoded"}

    assert browser_post("127.0.0.1:8000", headers).status_code == expected


@pytest.mark.parametrize("host", HOSTS)
def test_a_same_origin_post_still_needs_the_token(recorded_reviews, host):
    response = browser_post(host, browser_form_headers(f"http://{host}", "same-origin"), token="0" * 64)

    assert (response.status_code, recorded_reviews) == (403, [])


def test_the_page_policy_lets_browsers_send_a_real_origin():
    assert SECURITY_HEADERS["Referrer-Policy"] == "same-origin"  # no-referrer made it "null"
