"""The conftest guard: no test can reach a real model or API by accident.

(The guard's exception is matched by message: pytest imports conftest.py as `conftest`, so a
`from tests.conftest import RealNetworkCall` here would be a different class.)"""

import anthropic
import httpx
import pytest

REFUSED = "A test tried a real HTTP call to"


def test_a_real_httpx_call_is_refused():
    with pytest.raises(AssertionError, match=f"{REFUSED} http://127.0.0.1:11434/api/tags"):
        httpx.get("http://127.0.0.1:11434/api/tags")


def test_a_real_anthropic_call_is_refused():
    client = anthropic.Anthropic(api_key="test-key", max_retries=0)
    with pytest.raises(anthropic.APIConnectionError) as error:  # the SDK wraps transport errors
        client.messages.create(model="claude-haiku-5-5", max_tokens=1, messages=[{"role": "user", "content": "x"}])
    assert f"{REFUSED} https://api.anthropic.com/v1/messages" in str(error.value.__cause__)
