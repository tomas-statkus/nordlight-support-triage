"""Fakes for pipeline and API tests. No model is ever called.

FakeBackend is a real ModelBackend subclass with scripted raw outputs, so ModelBackend's own
validation and fail-closed logic still run. Use the FakeApi / FakeOllama transports in
test_anthropic_backend.py / test_ollama_backend.py when the real backend code must run.
"""

import json
import re

from app.kb import RetrievedArticle
from app.llm import Backends
from app.llm.base import CallStats, Embeddings, ModelBackend, ModelCallFailed, TicketText, Usage
from app.llm.prompts import load_prompts

SIMPLE = {
    "summary": "Customer wants to return unused curtains.",
    "requests": ["return the curtains"],
    "category": "returns",
    "urgency": "low",
    "sensitive": False,
    "complexity": "simple",
}
ARTICLES = [
    RetrievedArticle("Returns", "You can return unused items within 30 days.", 0.21),
    RetrievedArticle("Refunds", "Refunds reach your account within 5 working days.", 0.34),
    RetrievedArticle("Delivery", "Parcels arrive in 2 to 4 working days.", 0.52),
]


class FakeBackend(ModelBackend):
    """`classify_raw` and each draft in `drafts`: a string to return, or a ModelCallFailed to raise."""

    def __init__(self, model: str = "fake-model", classify_raw=None, drafts=("A draft. Nordlight Home support",)):
        super().__init__(model, load_prompts())
        self.classify_raw = json.dumps(SIMPLE) if classify_raw is None else classify_raw
        self.drafts = list(drafts)
        self.classified: list[TicketText] = []
        self.classify_systems: list[str] = []
        self.drafted: list[tuple[TicketText, str]] = []
        self.systems: list[str] = []

    def _classify_raw(self, ticket, system):
        self.classified.append(ticket)
        self.classify_systems.append(system)
        if isinstance(self.classify_raw, Exception):
            raise self.classify_raw
        return self.classify_raw, Usage(self.model, 100, 20)

    def _draft_raw(self, ticket, context, system):
        self.drafted.append((ticket, context))
        self.systems.append(system)
        draft = self.drafts.pop(0)
        if isinstance(draft, Exception):
            raise draft
        return draft, Usage(self.model, 300, 60)

    def embed(self, texts):
        raise AssertionError("the pipeline embeds through Backends.embedder")


class FakeEmbedder:
    def __init__(self, error: Exception | None = None):
        self.error = error
        self.texts: list[list[str]] = []

    def embed(self, texts):
        self.texts.append(texts)
        if self.error:
            raise self.error
        return Embeddings([[0.1] * 1024 for _ in texts], CallStats("bge-m3", 0.01, 5, None, 1))


class FakeRetrieve:
    def __init__(self, articles=ARTICLES, error: Exception | None = None):
        self.articles, self.error, self.queries, self.vectors = list(articles), error, [], []

    def __call__(self, query, vector):
        self.queries.append(query)
        self.vectors.append(vector)
        if self.error:
            raise self.error
        return self.articles


class FakeChecker:
    """Part O's claim checker (the ClaimChecker protocol). By default every reply passes: one claim covering
    the whole reply, supported by the first article's opening words, so code's own verification passes too.
    `outputs`: raw JSON strings to return, or ModelCallFailed to raise, one per call."""

    def __init__(self, outputs=None, model: str = "claude-haiku-5-5"):
        self.model = model
        self.outputs = None if outputs is None else list(outputs)
        self.calls: list[dict] = []

    def check_claims(self, system, ticket, reply, render, schema):
        rendered = render(ticket.message, reply)
        self.calls.append({"system": system, "ticket": ticket, "reply": reply, "rendered": rendered})
        if self.outputs is not None:
            output = self.outputs.pop(0)
            if isinstance(output, Exception):
                raise output
            return output, Usage(self.model, 900, 150)
        body = re.search(r'<article id="A1"[^>]*>\n(.*?)\n</article>', rendered, re.DOTALL).group(1)
        shown = re.search(r"<reply>\n(.*)\n</reply>", rendered, re.DOTALL).group(1)
        item = {
            "span": shown, "kind": "claim", "exempt_kind": "none", "claim": "the reply", "quote_subject": "", "verdict": "supported",
            "article_id": "A1", "quote": " ".join(max(body.splitlines(), key=lambda line: len(line.split())).split()[:6]),
        }
        return json.dumps({"items": [item]}), Usage(self.model, 900, 150)


def labels_json(**overrides) -> str:
    return json.dumps({**SIMPLE, **overrides})


def backends(classifier=None, local=None, cloud="same-as-classifier", embedder=None, checker="passes") -> Backends:
    """Local mode by default: one FakeBackend classifies and drafts the local route, another the cloud one.
    The claim checker passes every reply unless a FakeChecker (or None: not configured) is given."""
    classifier = classifier or FakeBackend("qwen-fake")
    if cloud == "same-as-classifier":
        cloud = FakeBackend("claude-fake")
    if checker == "passes":
        checker = FakeChecker()
    return Backends(
        classifier=classifier, local=local or classifier, cloud=cloud, embedder=embedder or FakeEmbedder(),
        checker=checker,
    )


def failed(reason: str) -> ModelCallFailed:
    return ModelCallFailed(reason, Usage("fake-model", attempts=0))
