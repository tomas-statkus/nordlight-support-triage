"""Part Q: the agent loop, with a scripted decider and scripted tools; the two deciders against fake APIs."""

import json
import logging

import anthropic
import httpx
import httpx2
from run import (
    DECISION_SCHEMA,
    MAX_STEPS,
    AnthropicDecider,
    Customer,
    OllamaDecider,
    parse,
    render,
    run_agent,
)

from app.llm.anthropic_backend import AnthropicBackend
from app.llm.base import ModelCallFailed, Usage
from app.llm.prompts import load_prompts

CUSTOMER = Customer("Rasa Testaitė", "rasa.test@example.lt",  # fictional
                    "Hi, I'm Rasa Testaitė (rasa.test@example.lt). Can someone install my curtain rail?", "en")
TICKET = "00000000-0000-4000-8000-0000000000a1"


def decision(action, **fields):
    """A decision as the model writes it: the action and one text (the old keyword names kept for reading)."""
    return json.dumps({"action": action, "text": next(iter(fields.values()), "")})


class Scripted:
    """A decider that replays decisions and records what it was shown."""

    def __init__(self, *decisions):
        self.decisions, self.shown = list(decisions), []

    def decide(self, customer, redacted, steps):
        self.shown.append(render(redacted, steps))
        answer = self.decisions.pop(0)
        if isinstance(answer, Exception):
            raise answer
        return answer, 100, 10


class FakeTools:
    def __init__(self, results=None):
        self.calls, self.results = [], results or {}

    def call(self, name, arguments):
        self.calls.append((name, arguments))
        return self.results.get(name, (True, {"id": TICKET, "status": "pending_review", "route": "local"}
                                       if name == "create_ticket" else {"articles": []}))


def test_search_then_ticket_fills_the_placeholders_and_stops():
    decider = Scripted(decision("search_knowledge_base", query="curtain rail installation"),
                       decision("create_ticket", message="Can [NAME] get a rail installed?"),
                       decision("answer", answer="never asked"))
    tools = FakeTools()
    run = run_agent(CUSTOMER, decider, tools)

    assert (run.stop, run.tools, len(decider.decisions)) == ("ticket_created", ["search_knowledge_base", "create_ticket"], 1)
    # The tool gets the real details; the step keeps what the model wrote.
    assert tools.calls[1] == ("create_ticket", {"name": "Rasa Testaitė", "email": "rasa.test@example.lt",
                                                "message": "Can Rasa Testaitė get a rail installed?"})
    assert run.steps[1].arguments == {"message": "Can [NAME] get a rail installed?"}
    assert TICKET in run.answer and (run.input_tokens, run.output_tokens) == (200, 20)


def test_the_model_never_sees_the_customers_details():
    decider = Scripted(decision("answer", answer="ok"))
    run_agent(CUSTOMER, decider, FakeTools())
    (shown,) = decider.shown
    assert "[NAME]" in shown and "[EMAIL]" in shown
    assert "Rasa" not in shown and "rasa.test@example.lt" not in shown


def test_the_step_limit():
    decider = Scripted(*[decision("search_knowledge_base", query=f"try {i}") for i in range(MAX_STEPS)])
    tools = FakeTools()
    run = run_agent(CUSTOMER, decider, tools)
    assert (run.stop, len(run.steps), len(tools.calls)) == ("step_limit", MAX_STEPS, MAX_STEPS)


def test_a_tool_error_is_shown_to_the_model_and_the_loop_goes_on():
    tools = FakeTools({"get_ticket_status": (False, "No ticket with that id")})
    decider = Scripted(decision("get_ticket_status", ticket_id=TICKET), decision("answer", answer="Not found."))
    run = run_agent(CUSTOMER, decider, tools)
    assert run.stop == "answered" and "ERROR: No ticket with that id" in decider.shown[1]


def test_a_failed_ticket_does_not_stop_the_loop():
    tools = FakeTools({"create_ticket": (False, "The support API is not reachable")})
    decider = Scripted(decision("create_ticket", message="help"),
                       decision("answer", answer="Please write to us by email."))
    assert run_agent(CUSTOMER, decider, tools).stop == "answered"


def test_an_unusable_decision_or_a_failed_call_fails_closed_without_a_tool():
    for bad in ("not json", decision("delete_everything"), decision("create_ticket", message=" "),
                ModelCallFailed("timeout", Usage("claude-haiku-5-5"))):
        tools = FakeTools()
        run = run_agent(CUSTOMER, Scripted(bad), tools)
        assert (run.stop, tools.calls) == ("failed", []) and "A person will look at it" in run.answer


def test_the_log_has_steps_but_no_text(caplog):
    caplog.set_level(logging.INFO)
    decider = Scripted(decision("search_knowledge_base", query="curtain rail"),
                       decision("create_ticket", message="install the rail"))
    run_agent(CUSTOMER, decider, FakeTools())
    assert "step 1: search_knowledge_base(query) ok=True" in caplog.text
    assert "stop: ticket_created after 2 steps" in caplog.text
    assert not any(s in caplog.text for s in ("Rasa", "rasa.test", "curtain rail", "install the rail"))


def test_parse_keeps_only_the_actions_own_fields():
    assert parse(json.dumps({"action": "search_knowledge_base", "text": " returns ", "answer": "ignored"})) == (
        "search_knowledge_base", {"query": "returns"})
    assert parse(decision("answer", answer="")) is None


# -- the deciders, against fake APIs ------------------------------------------------------------------------------


def test_the_anthropic_decider_goes_through_judge_redacted_with_the_schema():
    requests = []

    def handler(request):
        requests.append(json.loads(request.content))
        body = {"id": "msg_test", "type": "message", "role": "assistant", "model": "claude-haiku-5-5",
                "content": [{"type": "text", "text": decision("answer", answer="hi")}], "stop_reason": "end_turn",
                "stop_sequence": None, "usage": {"input_tokens": 900, "output_tokens": 40}}
        return httpx2.Response(200, json=body)

    http = anthropic.DefaultHttpxClient(transport=httpx2.MockTransport(handler))
    client = anthropic.Anthropic(api_key="test-key", max_retries=0, http_client=http)
    backend = AnthropicBackend("test-key", "claude-haiku-5-5", load_prompts(), None, client=client)
    run = run_agent(CUSTOMER, AnthropicDecider(backend), FakeTools())

    (body,) = requests
    sent = json.dumps(body, ensure_ascii=False)
    assert "Rasa" not in sent and "rasa.test@example.lt" not in sent and "[NAME]" in sent and "[EMAIL]" in sent
    assert body["output_config"]["format"]["schema"]["required"] == DECISION_SCHEMA["required"]
    assert not {"temperature", "top_p", "top_k"} & set(body)  # the API version rejects them (CLAUDE.md)
    assert (run.stop, run.input_tokens, run.output_tokens) == ("answered", 900, 40)


def test_the_ollama_decider_sends_the_schema_without_thinking():
    requests = []

    def handler(request):
        requests.append(json.loads(request.content))
        return httpx.Response(200, json={"message": {"content": decision("answer", answer="hi")},
                                         "prompt_eval_count": 800, "eval_count": 30})

    run = run_agent(CUSTOMER, OllamaDecider("http://ollama.test", transport=httpx.MockTransport(handler)), FakeTools())
    (body,) = requests
    assert (body["model"], body["think"], body["options"], body["format"]) == (
        "qwen3.5:4b", False, {"temperature": 0}, DECISION_SCHEMA)
    assert (run.stop, run.input_tokens) == ("answered", 800)


def test_ollama_down_fails_closed():
    def down(request):
        raise httpx.ConnectError("refused")

    run = run_agent(CUSTOMER, OllamaDecider("http://ollama.test", transport=httpx.MockTransport(down)), FakeTools())
    assert run.stop == "failed"


def test_ticket_ids_are_shown_as_placeholders_and_mapped_back():
    customer = Customer("Rasa Testaitė", "rasa.test@example.lt", "Status of 11111111-2222-4333-8444-555555555555?")
    decider = Scripted(decision("get_ticket_status", ticket_id="[TICKET_1]"),
                       decision("answer", answer="[NAME], ticket [TICKET_1] is pending."))
    tools = FakeTools({"get_ticket_status": (True, {"status": "pending_review"})})
    run = run_agent(customer, decider, tools)
    assert run.answer == "Rasa Testaitė, ticket 11111111-2222-4333-8444-555555555555 is pending."
    assert "[TICKET_1]" in decider.shown[0] and "1111" not in decider.shown[0]
    assert tools.calls == [("get_ticket_status", {"ticket_id": "11111111-2222-4333-8444-555555555555"})]


# -- the real MCP session (in-process server), as the review found the stdio path never ran in a test -------------


def test_a_run_through_the_mcp_server_enters_and_exits_its_session_cleanly():
    import asyncio
    import sys
    from pathlib import Path

    from mcp import Client
    from run import run_with_mcp

    sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "mcp_server"))
    from server import make_server

    requests = []

    def api(request):
        requests.append(request)
        return httpx.Response(200, json=[{"title": "Returns", "snippet": "30 days.", "distance": 0.3}])

    server = make_server("http://127.0.0.1:8000", "f" * 64, httpx.MockTransport(api))
    decider = Scripted(decision("search_knowledge_base", query="returns"), decision("answer", answer="30 days."))
    run = asyncio.run(run_with_mcp(CUSTOMER, decider, Client(server)))  # used to raise at exit

    assert (run.stop, run.answer) == ("answered", "30 days.")
    assert run.steps[0].ok and run.steps[0].result == {"articles": [{"title": "Returns", "snippet": "30 days.",
                                                                     "distance": 0.3}]}
    assert [r.url.path for r in requests] == ["/agent/kb/search"]
