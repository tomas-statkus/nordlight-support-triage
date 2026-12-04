"""The knowledge base: articles in kb/<collection>/*.md, stored and searched in Postgres.

File format: a "# Title" line, a blank line, then the body; the body may have "## Heading" sections.
Files are read in name order; the numeric prefixes (01-returns.md) keep a stable order, which also
breaks retrieval ties.

Part H: each article is split into chunks (chunk_article), and search is either vector-only or
hybrid: vector and full-text rankings merged with reciprocal rank fusion (README, Part H).
"""

import hashlib
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Literal

import psycopg
from pgvector import Vector

from app.llm.embed import Embed

KB_DIR = Path(__file__).resolve().parents[3] / "kb"
EMBEDDING_DIM = 1024  # kb_chunks.embedding is vector(1024): bge-m3

# Chunking settings. They are part of content_hash, so changing them re-chunks and re-embeds every
# article on the next load_kb. Change CHUNKING whenever chunk_article's output would change.
CHUNK_SIZE = 800  # characters of article text per chunk, before the title prefix
CHUNK_OVERLAP = 100
CHUNKING = "h1-800-100-title-if-split"

Mode = Literal["vector", "hybrid", "hybrid_and"]
# The service's retrieval, chosen by scripts/retrieval_compare.py on recall@3 (README, Part H).
RETRIEVAL_MODE: Mode = "vector"
CANDIDATES = 10  # chunks taken from each ranking before fusion
RRF_K = 60  # reciprocal rank fusion constant: a chunk scores 1 / (RRF_K + rank) in each list

_HEADING = re.compile(r"^#{2,6}\s+(.+?)\s*$")


@dataclass(frozen=True)
class Article:
    source: str  # file name inside the collection folder
    title: str
    body: str

    @property
    def content_hash(self) -> str:
        """Changes with the title, the body or the chunking settings: any of them means re-embed."""
        return hashlib.sha256(f"{CHUNKING}\n{self.title}\n\n{self.body}".encode()).hexdigest()


@dataclass
class LoadReport:
    added: int = 0
    reembedded: int = 0
    unchanged: int = 0
    deleted: int = 0


def parse_article(path: Path) -> Article:
    lines = path.read_text(encoding="utf-8").split("\n")
    if not lines[0].startswith("# ") or len(lines) < 3 or lines[1] != "":
        raise ValueError(f"{path.name}: expected a '# Title' line, a blank line, then the body")
    body = "\n".join(lines[2:]).strip()
    if not body:
        raise ValueError(f"{path.name}: empty body")
    return Article(source=path.name, title=lines[0][2:].strip(), body=body)


def read_collection(collection: str, kb_dir: Path = KB_DIR) -> list[Article]:
    folder = kb_dir / collection
    if not folder.is_dir():
        raise ValueError(f"no folder {folder}")
    articles = [parse_article(path) for path in sorted(folder.glob("*.md"))]
    titles = [a.title for a in articles]
    if len(titles) != len(set(titles)):
        raise ValueError(f"article titles in {collection} must be unique")
    return articles


# -- chunking ----------------------------------------------------------------------------------------


def _sections(body: str) -> list[tuple[str | None, str]]:
    """(heading, text) per "## Heading" section; text before the first heading has heading None."""
    sections: list[tuple[str | None, list[str]]] = [(None, [])]
    for line in body.split("\n"):
        heading = _HEADING.match(line)
        if heading:
            sections.append((heading.group(1), []))
        else:
            sections[-1][1].append(line)
    return [(heading, "\n".join(lines).strip()) for heading, lines in sections if "\n".join(lines).strip()]


def split_text(text: str, size: int = CHUNK_SIZE, overlap: int = CHUNK_OVERLAP) -> list[str]:
    """Pieces of at most `size` characters, each starting about `overlap` characters before the
    previous one ended. Cuts at whitespace, so no word is split unless a word is longer than size/2."""
    pieces, start = [], 0
    while True:
        if len(text) - start <= size:
            pieces.append(text[start:].strip())
            return [p for p in pieces if p]
        end = start + size
        cut = max(text.rfind(" ", start + size // 2, end), text.rfind("\n", start + size // 2, end))
        end = cut if cut > 0 else end
        pieces.append(text[start:end].strip())
        start = end - overlap
        if not text[start - 1].isspace():  # move to the start of the next word
            space = re.compile(r"\s").search(text, start, end)
            start = space.end() if space else start


def chunk_article(article: Article) -> list[str]:
    """The texts to embed and search: the body split at its headings, then into ~CHUNK_SIZE pieces.
    A piece of a split article starts with "Title: " or "Title, Heading: " so it still makes sense on
    its own. An article that stays whole is embedded as its body, as before Part H: the prefix cost a
    Lithuanian case and gained none on the shipped KB (README, Part H), and the draft context shows the
    title anyway."""
    sections = _sections(article.body)
    if len(sections) == 1 and sections[0][0] is None and len(sections[0][1]) <= CHUNK_SIZE:
        return [article.body]
    chunks = []
    for heading, text in sections:
        prefix = f"{article.title}, {heading}: " if heading else f"{article.title}: "
        chunks.extend(prefix + piece for piece in split_text(text))
    return chunks


# -- loading -----------------------------------------------------------------------------------------


def upsert_collection(
    conn: psycopg.Connection, collection: str, articles: list[Article], embed: Embed, model: str
) -> LoadReport:
    """Stores a collection, embedding only articles that are new, whose title, body or chunking
    changed (all in content_hash), or whose chunks came from another model. Articles whose file is
    gone are deleted."""
    stored = {
        source: (article_hash, models)
        for source, article_hash, models in conn.execute(
            """SELECT a.source, a.content_hash, array_agg(DISTINCT c.embedding_model)
               FROM kb_articles a LEFT JOIN kb_chunks c ON c.article_id = a.id
               WHERE a.collection = %s GROUP BY a.source, a.content_hash""",
            (collection,),
        ).fetchall()
    }
    report = LoadReport()
    todo = []
    for article in articles:
        if article.source not in stored:
            report.added += 1
            todo.append(article)
        elif stored[article.source] != (article.content_hash, [model]):
            report.reembedded += 1
            todo.append(article)
        else:
            report.unchanged += 1

    # Embed before opening the transaction: no locks held while waiting on the model.
    chunks = [chunk_article(article) for article in todo]
    vectors = iter(embed([text for texts in chunks for text in texts]))
    embedded = [[(text, next(vectors)) for text in texts] for texts in chunks]
    for article, pairs in zip(todo, embedded, strict=True):
        for _, vector in pairs:
            if len(vector) != EMBEDDING_DIM:
                raise ValueError(
                    f"{model} returned {len(vector)} numbers for {article.source}; the column holds {EMBEDDING_DIM}"
                )

    with conn.transaction():
        for article, pairs in zip(todo, embedded, strict=True):
            (article_id,) = conn.execute(
                """INSERT INTO kb_articles (collection, title, body, source, content_hash)
                   VALUES (%s, %s, %s, %s, %s)
                   ON CONFLICT (collection, source) DO UPDATE
                   SET title = EXCLUDED.title, body = EXCLUDED.body,
                       content_hash = EXCLUDED.content_hash, updated_at = now()
                   RETURNING id""",
                (collection, article.title, article.body, article.source, article.content_hash),
            ).fetchone()
            conn.execute("DELETE FROM kb_chunks WHERE article_id = %s", (article_id,))
            for position, (text, vector) in enumerate(pairs):
                conn.execute(
                    """INSERT INTO kb_chunks (article_id, position, text, embedding, embedding_model)
                       VALUES (%s, %s, %s, %s, %s)""",
                    (article_id, position, text, Vector(vector), model),
                )
        gone = conn.execute(
            "DELETE FROM kb_articles WHERE collection = %s AND NOT (source = ANY(%s))",
            (collection, [a.source for a in articles]),
        )
        report.deleted = gone.rowcount
    return report


# -- retrieval ---------------------------------------------------------------------------------------


@dataclass(frozen=True)
class RetrievedArticle:
    title: str
    body: str
    distance: float  # cosine distance of the article's closest chunk: 0 is identical


@dataclass(frozen=True)
class _Hit:
    chunk_id: int
    source: str
    position: int
    title: str
    body: str
    distance: float


_HIT_COLUMNS = """c.id, a.source, c.position, a.title, a.body, c.embedding <=> %(v)s AS distance
           FROM kb_chunks c JOIN kb_articles a ON a.id = c.article_id
           WHERE a.collection = %(collection)s"""

# websearch_to_tsquery ANDs every word: a whole customer message then matches no chunk at all.
# hybrid ORs the same lexemes instead; hybrid_and keeps the spec's AND, to measure the difference.
_TSQUERY = {
    "hybrid": "replace(websearch_to_tsquery('simple', %(q)s)::text, ' & ', ' | ')::tsquery",
    "hybrid_and": "websearch_to_tsquery('simple', %(q)s)",
}


def rrf(*rankings: list[int], k: int = RRF_K) -> dict[int, float]:
    """Reciprocal rank fusion: each id scores 1 / (k + rank) in every ranking it is in (rank from 1),
    summed. Raw scores from different rankings (cosine distance, ts_rank) are never compared."""
    scores: dict[int, float] = {}
    for ranking in rankings:
        for rank, item in enumerate(ranking, start=1):
            scores[item] = scores.get(item, 0.0) + 1 / (k + rank)
    return scores


def _rank(
    conn: psycopg.Connection, collection: str, query: str, embedding: list[float], k: int, mode: Mode
) -> list[RetrievedArticle]:
    """The k best articles, never two chunks of one article."""
    params = {"v": Vector(embedding), "collection": collection, "q": query, "n": CANDIDATES}
    if mode == "vector":
        # Each article's closest chunk, then the closest articles. Same order as before Part H.
        rows = conn.execute(
            f"""SELECT title, body, distance FROM (
                    SELECT DISTINCT ON (a.id) {_HIT_COLUMNS}
                    ORDER BY a.id, distance, c.position) best
                ORDER BY distance, source LIMIT %(k)s""",
            {**params, "k": k},
        ).fetchall()
        return [RetrievedArticle(*row) for row in rows]
    if mode not in _TSQUERY:
        raise ValueError(f"unknown retrieval mode {mode!r}")

    by_vector = [_Hit(*row) for row in conn.execute(
        f"SELECT {_HIT_COLUMNS} ORDER BY distance, a.source, c.position LIMIT %(n)s", params).fetchall()]
    by_text = [_Hit(*row) for row in conn.execute(
        f"""SELECT {_HIT_COLUMNS} AND c.tsv @@ {_TSQUERY[mode]}
            ORDER BY ts_rank(c.tsv, {_TSQUERY[mode]}) DESC, a.source, c.position LIMIT %(n)s""",
        params).fetchall()]
    return fuse(by_vector, by_text, k)


def fuse(by_vector: list[_Hit], by_text: list[_Hit], k: int) -> list[RetrievedArticle]:
    """RRF over chunks, then each article scores as its best chunk (max, not sum: a long article
    must not win on chunk count). Ties: closer chunk, then file order."""
    scores = rrf([h.chunk_id for h in by_vector], [h.chunk_id for h in by_text])
    best: dict[str, tuple[float, _Hit]] = {}
    for hit in by_vector + by_text:
        score = scores[hit.chunk_id]
        kept = best.get(hit.source)
        if kept is None or (score, -hit.distance) > (kept[0], -kept[1].distance):
            best[hit.source] = (score, hit)
    ranked = sorted(best.values(), key=lambda pair: (-pair[0], pair[1].distance, pair[1].source))
    return [RetrievedArticle(hit.title, hit.body, hit.distance) for _, hit in ranked[:k]]


def retrieve_articles(
    conn: psycopg.Connection,
    collection: str,
    query_embedding: list[float],
    k: int = 3,
    *,
    query: str = "",
    mode: Mode = RETRIEVAL_MODE,
) -> list[RetrievedArticle]:
    """The k best articles in one collection, with bodies for the draft's context, best first.
    `query` is the text that was embedded: hybrid search needs it, vector search ignores it.
    <=> is pgvector's cosine distance (1 - cosine similarity), the measure n8n and the eval used."""
    return _rank(conn, collection, query, query_embedding, k, mode)


def retrieve(
    conn: psycopg.Connection,
    collection: str,
    query_embedding: list[float],
    k: int = 3,
    *,
    query: str = "",
    mode: Mode = RETRIEVAL_MODE,
) -> list[tuple[str, float]]:
    """retrieve_articles() as (title, cosine distance): the same ranking, by construction."""
    return [(a.title, a.distance) for a in _rank(conn, collection, query, query_embedding, k, mode)]
