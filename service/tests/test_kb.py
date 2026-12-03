import hashlib
import sys
from pathlib import Path

import pytest

from app.db import connect
from app.kb import EMBEDDING_DIM, KB_DIR, Article, parse_article, read_collection, retrieve, upsert_collection

ROOT = Path(__file__).resolve().parents[2]


def test_parses_title_and_body(tmp_path):
    path = tmp_path / "01-returns.md"
    path.write_text("# Returns\n\nLine one.\nLine two.\n", encoding="utf-8")

    assert parse_article(path) == Article(source="01-returns.md", title="Returns", body="Line one.\nLine two.")


@pytest.mark.parametrize("text", ["Returns\n\nBody\n", "# Returns\nBody\n", "# Returns\n\n\n"])
def test_rejects_malformed_articles(tmp_path, text):
    path = tmp_path / "bad.md"
    path.write_text(text, encoding="utf-8")

    with pytest.raises(ValueError):
        parse_article(path)


def test_content_hash_follows_title_and_body():
    article = Article("a.md", "Returns", "Body")

    assert article.content_hash == Article("other.md", "Returns", "Body").content_hash
    assert article.content_hash != Article("a.md", "Returns", "Body!").content_hash
    assert article.content_hash != Article("a.md", "Refunds", "Body").content_hash


def test_nordlight_kb_is_an_exact_copy_of_the_v1_workflow_articles():
    """The six articles were copied out of workflows/kb-loader.json (v1, never edited) in Part C.
    Update this test on purpose when Part H rewrites them."""
    sys.path.insert(0, str(ROOT / "eval"))
    from run_retrieval_eval import load_articles

    copied = [{"title": a.title, "text": a.body} for a in read_collection("nordlight", KB_DIR)]

    assert copied == load_articles()


def fake_vector(text):
    """A deterministic 1024-d vector, so the loader can be tested without a model."""
    digest = hashlib.sha256(text.encode()).digest()
    return [b / 255 for b in digest] * (EMBEDDING_DIM // len(digest))


class FakeEmbedder:
    def __init__(self, vectors=None):
        self.vectors = vectors or {}
        self.embedded = []

    def __call__(self, texts):
        self.embedded.extend(texts)
        return [self.vectors.get(text) or fake_vector(text) for text in texts]


ARTICLES = [Article("01-a.md", "Alpha", "alpha body"), Article("02-b.md", "Beta", "beta body")]


@pytest.mark.db
def test_loading_again_only_embeds_what_changed(migrated_url):
    embed = FakeEmbedder()
    with connect(migrated_url) as conn:
        first = upsert_collection(conn, "nordlight", ARTICLES, embed, "fake-model")
        again = upsert_collection(conn, "nordlight", ARTICLES, embed, "fake-model")
        edited = [ARTICLES[0], Article("02-b.md", "Beta", "beta body, edited")]
        changed = upsert_collection(conn, "nordlight", edited, embed, "fake-model")
        removed = upsert_collection(conn, "nordlight", edited[:1], embed, "fake-model")
        new_model = upsert_collection(conn, "nordlight", edited[:1], embed, "other-model")
        rows = conn.execute(
            "SELECT a.title, c.text, c.embedding_model FROM kb_articles a JOIN kb_chunks c ON c.article_id = a.id"
        ).fetchall()

    assert (first.added, first.unchanged) == (2, 0)
    assert (again.added, again.reembedded, again.unchanged, again.deleted) == (0, 0, 2, 0)
    assert (changed.reembedded, changed.unchanged) == (1, 1)
    assert removed.deleted == 1
    assert new_model.reembedded == 1
    assert embed.embedded == ["alpha body", "beta body", "beta body, edited", "alpha body"]
    assert rows == [("Alpha", "alpha body", "other-model")]


@pytest.mark.db
def test_rejects_vectors_of_the_wrong_size(migrated_url):
    with connect(migrated_url) as conn:
        with pytest.raises(ValueError, match="768"):
            upsert_collection(conn, "nordlight", ARTICLES, FakeEmbedder({"alpha body": [0.1] * 768}), "nomic")
        assert conn.execute("SELECT count(*) FROM kb_articles").fetchone() == (0,)


def axis(index, weight=1.0):
    vector = [0.0] * EMBEDDING_DIM
    vector[index] = weight
    vector[EMBEDDING_DIM - 1] = 0.1  # never all zeros
    return vector


@pytest.mark.db
def test_retrieves_closest_first_within_one_collection(migrated_url):
    nordlight = [Article(f"0{i}.md", title, title.lower()) for i, title in enumerate(["A", "B", "C", "D"])]
    vectors = {"a": axis(0), "b": axis(1), "c": axis(2), "d": axis(3)}
    with connect(migrated_url) as conn:
        upsert_collection(conn, "nordlight", nordlight, FakeEmbedder(vectors), "fake")
        upsert_collection(conn, "taskwire", [Article("01.md", "T", "t")], FakeEmbedder({"t": axis(0)}), "fake")
        query = [0.0] * EMBEDDING_DIM
        query[2], query[0], query[3] = 1.0, 0.6, 0.3

        results = retrieve(conn, "nordlight", query)

    assert [title for title, _ in results] == ["C", "A", "D"]
    assert results[0][1] < results[1][1] < results[2][1]
