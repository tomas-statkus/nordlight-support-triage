"""Tests never reach a real API: a real httpx transport raises (as service/tests/conftest.py does)."""

import httpx
import pytest


@pytest.fixture(autouse=True)
def no_real_http(monkeypatch):
    def refuse(self, request):
        raise RuntimeError(f"A test tried a real HTTP call to {request.url}; use httpx.MockTransport")

    monkeypatch.setattr(httpx.HTTPTransport, "handle_request", refuse)
