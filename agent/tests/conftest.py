"""Tests never reach a real model or API: real httpx and httpx2 transports raise (as in service/tests)."""

import httpx
import httpx2
import pytest


@pytest.fixture(autouse=True)
def no_real_http(monkeypatch):
    def refuse(self, request):
        raise RuntimeError(f"A test tried a real HTTP call to {request.url}; use a MockTransport")

    monkeypatch.setattr(httpx.HTTPTransport, "handle_request", refuse)
    monkeypatch.setattr(httpx2.HTTPTransport, "handle_request", refuse)
