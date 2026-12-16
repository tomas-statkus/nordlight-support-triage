"""Bill protection for the public chat routes (Part M2): rate limits, the client address, Origin and
CORS, prices, and the one-replica assumption the in-memory limiter depends on. No database."""

import re
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from starlette.requests import Request

from app import ratelimit
from app.cost import UNKNOWN_MODEL, price
from app.main import app, get_backends, get_pool, limiter
from app.ratelimit import DAY, MINUTE, RateLimiter, client_ip

client = TestClient(app)
APPS_BICEP = Path(__file__).resolve().parents[2] / "infra" / "modules" / "apps.bicep"


class Clock:
    def __init__(self):
        self.now = 1000.0

    def __call__(self):
        return self.now


def test_a_key_gets_its_limit_per_window_then_429_until_the_window_moves():
    clock = Clock()
    limits = RateLimiter({"chat": [(10, MINUTE), (60, DAY)]}, clock=clock)
    assert all(limits.allow("chat", "203.0.113.7") for _ in range(10))
    assert not limits.allow("chat", "203.0.113.7")
    assert limits.allow("chat", "198.51.100.2")  # another address has its own count
    clock.now += MINUTE
    assert limits.allow("chat", "203.0.113.7")


def test_the_daily_limit_holds_even_when_each_minute_is_under_its_limit():
    clock = Clock()
    limits = RateLimiter({"chat": [(10, MINUTE), (60, DAY)]}, clock=clock)
    for _ in range(6):
        assert all(limits.allow("chat", "203.0.113.7") for _ in range(10))
        clock.now += MINUTE
    assert not limits.allow("chat", "203.0.113.7")
    clock.now += DAY
    assert limits.allow("chat", "203.0.113.7")


def test_refused_hits_are_not_counted():
    clock = Clock()
    limits = RateLimiter({"chat": [(2, MINUTE)]}, clock=clock)
    limits.allow("chat", "a"), limits.allow("chat", "a")
    for _ in range(50):
        limits.allow("chat", "a")
    clock.now += MINUTE
    assert limits.allow("chat", "a")


def test_memory_is_bounded_by_dropping_the_least_recently_seen_key():
    limits = RateLimiter({"chat": [(1, MINUTE)]}, max_keys=2, clock=Clock())
    limits.allow("chat", "a"), limits.allow("chat", "b"), limits.allow("chat", "c")
    assert limits.allow("chat", "a")  # forgotten, so it starts again; that can only let more through


def request_with(headers: dict[str, str], peer: str = "10.0.0.5") -> Request:
    raw = [(k.lower().encode(), v.encode()) for k, v in headers.items()]
    return Request({"type": "http", "headers": raw, "client": (peer, 1234)})


def test_a_forged_entry_before_the_visitors_is_ignored():
    assert client_ip(request_with({"X-Forwarded-For": "198.51.100.4, 203.0.113.7"})) == "203.0.113.7"
    assert client_ip(request_with({"X-Forwarded-For": "203.0.113.7"})) == "203.0.113.7"
    assert client_ip(request_with({})) == "10.0.0.5"


def test_internal_hops_after_the_visitor_are_skipped():
    # A cold start (15 Dec 2026): more internal proxies after the visitor's entry. "Last entry wins"
    # counted each request under a different proxy and let 7 of 7 through a limit of 6.
    for hops in ("100.64.0.12", "100.64.0.12, 100.100.3.9", "10.1.2.3, 172.16.0.4, 192.168.1.1, 127.0.0.1"):
        assert client_ip(request_with({"X-Forwarded-For": f"198.51.100.4, 203.0.113.7, {hops}"})) == "203.0.113.7"


def test_only_internal_or_junk_entries_fall_back_to_the_peer():
    assert client_ip(request_with({"X-Forwarded-For": "100.64.0.12, not-an-ip, 10.0.0.9"})) == "10.0.0.5"
    assert client_ip(request_with({"X-Forwarded-For": " , "})) == "10.0.0.5"


def test_the_same_visitor_through_different_hops_shares_one_counter():
    limiter = RateLimiter({"chat": [(2, MINUTE)]}, clock=lambda: 0.0)
    keys = [client_ip(request_with({"X-Forwarded-For": f"203.0.113.7, 100.64.0.{n}"})) for n in (1, 2, 3)]
    assert [limiter.allow("chat", k) for k in keys] == [True, True, False]


def test_the_header_shape_is_logged_without_any_address(caplog):
    ratelimit._shapes_logged = 0
    with caplog.at_level("INFO", logger="app.ratelimit"):
        client_ip(request_with({"X-Forwarded-For": "203.0.113.7, 100.64.0.12"}))
    assert "['public', 'internal']; peer internal" in caplog.text
    assert "203.0.113" not in caplog.text and "100.64" not in caplog.text and "10.0.0.5" not in caplog.text


def test_the_api_runs_at_most_one_replica_because_the_limiter_is_in_memory():
    bicep = APPS_BICEP.read_text()
    api = bicep[bicep.index("resource api "):bicep.index("resource loadKb ")]
    assert re.search(r"maxReplicas:\s*1\b", api), (
        "the api's maxReplicas changed: app/ratelimit.py counts per replica; move the limits to a shared store first"
    )


# -- Origin and CORS -------------------------------------------------------------------------------------


@pytest.fixture
def no_backing_services(app_settings):
    """The origin check and the limit must refuse before the database or a model is touched."""
    limiter.clear()
    app.dependency_overrides[get_pool] = lambda: object()
    app.dependency_overrides[get_backends] = lambda: object()
    yield app_settings
    limiter.clear()


@pytest.mark.parametrize("path", ["/chat", "/chat/warm", "/chat/email"])
@pytest.mark.parametrize("origin", [None, "https://evil.example", "https://taskwirehq.com.evil.example", "null"])
def test_chat_routes_refuse_requests_from_anywhere_else(no_backing_services, path, origin):
    headers = {"Origin": origin} if origin else {}
    assert client.post(path, json={}, headers=headers).status_code == 403


def test_the_preview_origin_is_allowed_only_when_set(no_backing_services):
    preview = "https://chat-widget.taskwire-site.pages.dev"
    assert client.post("/chat/email", json={}, headers={"Origin": preview}).status_code == 403
    no_backing_services["chat_preview_origin"] = preview
    assert client.post("/chat/email", json={}, headers={"Origin": preview}).status_code == 422  # past the check


def test_the_eleventh_chat_request_in_a_minute_from_one_address_is_429(no_backing_services):
    headers = {"Origin": "https://www.taskwirehq.com", "X-Forwarded-For": "6.6.6.6, 203.0.113.9"}
    codes = [client.post("/chat", json={}, headers=headers).status_code for _ in range(11)]
    assert codes[:10] == [422] * 10 and codes[10] == 429  # 422: the empty body, after the limit allowed it
    forged = {**headers, "X-Forwarded-For": "7.7.7.7, 203.0.113.9"}  # a new forged first entry doesn't help
    assert client.post("/chat", json={}, headers=forged).status_code == 429


def test_a_preflight_from_the_site_is_allowed_and_one_from_elsewhere_is_not():
    preflight = {"Access-Control-Request-Method": "POST", "Access-Control-Request-Headers": "content-type"}
    ok = client.options("/chat", headers={**preflight, "Origin": "https://taskwirehq.com"})
    assert ok.headers.get("access-control-allow-origin") == "https://taskwirehq.com"
    assert "access-control-allow-credentials" not in ok.headers
    refused = client.options("/chat", headers={**preflight, "Origin": "https://evil.example"})
    assert "access-control-allow-origin" not in refused.headers


# -- prices -----------------------------------------------------------------------------------------------


def test_prices_match_dated_snapshots_and_unknown_models_get_the_highest():
    assert price("claude-haiku-5-5") == price("claude-haiku-5-5-20261007") == (0.10, 0.50)
    assert price("claude-haiku-5-50") == UNKNOWN_MODEL  # not a snapshot of 5-5
    assert price("gpt-whatever") == UNKNOWN_MODEL == max([price("claude-fable-5-2"), price("claude-opus-5-5")])


def test_uvicorn_does_not_log_the_visitors_address():
    # The privacy notices say the chat doesn't store the visitor's IP. uvicorn's access log shows the
    # connecting proxy (checked in Azure, 15 Dec 2026); --proxy-headers would make it show the visitor's.
    dockerfile = (Path(__file__).resolve().parents[1] / "Dockerfile").read_text()
    assert "proxy-headers" not in dockerfile and "forwarded-allow-ips" not in dockerfile
