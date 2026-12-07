"""Fakes for pipeline and API tests. No model is ever called.

FakeBackend is a real ModelBackend subclass with scripted raw outputs, so ModelBackend's own
validation and fail-closed logic still run. Use the FakeApi / FakeOllama transports in
test_anthropic_backend.py / test_ollama_backend.py when the real backend code must run.
"""

import json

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
        self.drafted: list[tuple[TicketText, str]] = []
        self.systems: list[str] = []

    def _classify_raw(self, ticket):
        self.classified.append(ticket)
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


def labels_json(**overrides) -> str:
    return json.dumps({**SIMPLE, **overrides})


def backends(classifier=None, local=None, cloud="same-as-classifier", embedder=None) -> Backends:
    """Local mode by default: one FakeBackend classifies and drafts the local route, another the cloud one."""
    classifier = classifier or FakeBackend("qwen-fake")
    if cloud == "same-as-classifier":
        cloud = FakeBackend("claude-fake")
    return Backends(classifier=classifier, local=local or classifier, cloud=cloud, embedder=embedder or FakeEmbedder())


def failed(reason: str) -> ModelCallFailed:
    return ModelCallFailed(reason, Usage("fake-model", attempts=0))
