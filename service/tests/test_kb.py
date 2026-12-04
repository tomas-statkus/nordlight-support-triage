import hashlib
import sys
from itertools import pairwise
from pathlib import Path

import pytest

import app.kb
from app.db import connect
from app.kb import (
    CHUNK_OVERLAP,
    CHUNK_SIZE,
    EMBEDDING_DIM,
    KB_DIR,
    Article,
    _Hit,
    chunk_article,
    fuse,
    parse_article,
    read_collection,
    retrieve,
    retrieve_articles,
    rrf,
    split_text,
    upsert_collection,
)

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


# -- Part H: chunking ---------------------------------------------------------------------------------


def test_content_hash_follows_the_chunking_settings(monkeypatch):
    """A chunker change must re-embed, even though no article changed (load_kb compares this hash)."""
    before = Article("a.md", "Returns", "Body").content_hash
    monkeypatch.setattr(app.kb, "CHUNKING", "something-else")

    assert Article("a.md", "Returns", "Body").content_hash != before


def test_a_short_article_without_headings_is_its_body():
    """No title prefix on an article that stays whole: it cost lt E16 and gained nothing (README, Part H)."""
    assert chunk_article(Article("a.md", "Warranty", "All products have a 2-year legal guarantee.")) == [
        "All products have a 2-year legal guarantee."
    ]


def test_every_shipped_article_is_one_chunk_as_in_part_a():
    """Why Part H's chunking changes nothing on this KB: the chunk is the body, as Part A embedded it."""
    for article in read_collection("nordlight", KB_DIR):
        assert chunk_article(article) == [article.body]


def test_pieces_of_a_split_article_start_with_its_title():
    chunks = chunk_article(Article("a.md", "Returns", " ".join(["word"] * 300)))

    assert len(chunks) == 2
    assert all(chunk.startswith("Returns: word") for chunk in chunks)


def test_sections_are_split_at_headings_and_carry_them():
    body = "Intro line.\n\n## Damaged items\n\nPhoto within 48 hours.\n\n### Large items\nCourier collects."
    assert chunk_article(Article("a.md", "Returns", body)) == [
        "Returns: Intro line.",
        "Returns, Damaged items: Photo within 48 hours.",
        "Returns, Large items: Courier collects.",
    ]


def test_long_text_is_cut_at_words_with_overlap():
    words = [f"w{i:03d}" for i in range(400)]  # 400 x 5 characters with spaces, about 2000
    text = " ".join(words)

    pieces = split_text(text)

    assert len(pieces) == 3
    assert all(len(p) <= CHUNK_SIZE for p in pieces)
    assert all(set(p.split()) <= set(words) for p in pieces)  # no word cut in half
    for first, second in pairwise(pieces):
        shared = set(first.split()) & set(second.split())
        assert CHUNK_OVERLAP - 10 <= len(" ".join(sorted(shared))) <= CHUNK_OVERLAP  # ~100 characters
    assert pieces[0].startswith("w000") and pieces[-1].endswith("w399")


def test_a_section_heading_without_text_makes_no_chunk():
    assert chunk_article(Article("a.md", "T", "Text.\n\n## Empty\n\n## Full\nMore.")) == ["T: Text.", "T, Full: More."]


# -- Part H: reciprocal rank fusion -------------------------------------------------------------------


def test_rrf_sums_one_over_60_plus_rank():
    scores = rrf([1, 2, 3], [3, 4])

    assert scores[1] == pytest.approx(1 / 61)
    assert scores[3] == pytest.approx(1 / 63 + 1 / 61)
    assert scores[4] == pytest.approx(1 / 62)
    assert max(scores, key=scores.get) == 3  # in both lists beats first in one


def hit(chunk_id, source, distance):
    return _Hit(chunk_id, source, 0, source.upper(), "", distance)


def test_an_article_counts_once_by_its_best_chunk():
    """Two mediocre chunks of one article must not outscore one good chunk of another (max, not sum)."""
    by_vector = [hit(1, "a", 0.1), hit(2, "b", 0.2), hit(3, "b", 0.3), hit(4, "c", 0.4)]
    by_text = [hit(3, "b", 0.3), hit(1, "a", 0.1)]

    ranked = fuse(by_vector, by_text, k=3)

    # a: chunk 1 = 1/61 + 1/62; b: best chunk 3 = 1/63 + 1/61 (chunk 2 alone is 1/62); c: 1/64
    assert [a.title for a in ranked] == ["A", "B", "C"]
    assert ranked[1].distance == 0.3  # the distance of the chunk that scored


# -- Part H: database ---------------------------------------------------------------------------------


@pytest.mark.db
def test_fulltext_column_and_index_exist(migrated_url):
    with connect(migrated_url) as conn:
        upsert_collection(conn, "nordlight", ARTICLES, FakeEmbedder(), "fake")
        tsv = conn.execute("SELECT tsv::text FROM kb_chunks ORDER BY position, id LIMIT 1").fetchone()[0]
        index = conn.execute("SELECT indexdef FROM pg_indexes WHERE indexname = 'kb_chunks_tsv'").fetchone()[0]

    assert tsv == "'alpha':1 'body':2"  # simple: lower-cased words, no stemming
    assert "USING gin (tsv)" in index


@pytest.mark.db
def test_a_chunking_change_reembeds_every_article(migrated_url, monkeypatch):
    embed = FakeEmbedder()
    with connect(migrated_url) as conn:
        upsert_collection(conn, "nordlight", ARTICLES, embed, "fake")
        monkeypatch.setattr(app.kb, "CHUNKING", "next-version")
        report = upsert_collection(conn, "nordlight", ARTICLES, embed, "fake")

    assert (report.reembedded, report.unchanged) == (2, 0)


@pytest.mark.db
def test_a_long_article_is_stored_as_several_chunks_and_retrieved_once(migrated_url):
    long_body = " ".join(["filler"] * 300)  # about 2100 characters: 3 chunks
    articles = [Article("01.md", "Long", long_body), Article("02.md", "Short", "short")]
    with connect(migrated_url) as conn:
        upsert_collection(conn, "nordlight", articles, FakeEmbedder(), "fake")
        positions = conn.execute("SELECT position FROM kb_chunks ORDER BY position").fetchall()
        for mode in ("vector", "hybrid"):
            assert sorted(t for t, _ in retrieve(conn, "nordlight", axis(0), query="filler", mode=mode)) == [
                "Long", "Short"
            ]

    assert [p for (p,) in positions] == [0, 0, 1, 2]


@pytest.mark.db
def test_hybrid_lifts_an_exact_term_that_vectors_rank_last(migrated_url):
    nordlight = [Article(f"0{i}.md", title, body) for i, (title, body) in enumerate(
        [("Alpha", "one"), ("Beta", "two"), ("Gamma", "three"), ("Delta", "company VAT invoice")])]
    vectors = {"one": axis(0), "two": axis(1), "three": axis(2), "company VAT invoice": axis(3)}
    query = [0.0] * EMBEDDING_DIM
    query[0], query[1], query[2], query[3] = 1.0, 0.9, 0.8, 0.1
    with connect(migrated_url) as conn:
        upsert_collection(conn, "nordlight", nordlight, FakeEmbedder(vectors), "fake")
        text = "I need a VAT invoice for my company please"
        vector_only = retrieve(conn, "nordlight", query, query=text, mode="vector")
        hybrid = retrieve(conn, "nordlight", query, query=text, mode="hybrid")
        hybrid_and = retrieve(conn, "nordlight", query, query=text, mode="hybrid_and")
        for mode in ("vector", "hybrid", "hybrid_and"):  # one ranking, two shapes
            assert [a.title for a in retrieve_articles(conn, "nordlight", query, query=text, mode=mode)] == [
                t for t, _ in retrieve(conn, "nordlight", query, query=text, mode=mode)
            ]

    assert [t for t, _ in vector_only] == ["Alpha", "Beta", "Gamma"]
    assert [t for t, _ in hybrid] == ["Delta", "Alpha", "Beta"]  # 1/64 + 1/61 beats 1/61
    assert [t for t, _ in hybrid_and] == ["Alpha", "Beta", "Gamma"]  # AND: "please" is in no chunk, so no text match


def test_an_unknown_mode_is_refused():
    with pytest.raises(ValueError, match="mode"):
        retrieve(None, "nordlight", [0.0] * EMBEDDING_DIM, mode="bm25")
