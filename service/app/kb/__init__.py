"""The knowledge base: articles in kb/<collection>/*.md, stored and searched in Postgres.

File format: a "# Title" line, a blank line, then the body. Files are read in name order;
the numeric prefixes (01-returns.md) keep a stable order, which also breaks retrieval ties.
"""

import hashlib
from dataclasses import dataclass
from pathlib import Path

import psycopg
from pgvector import Vector

from app.llm.embed import Embed

KB_DIR = Path(__file__).resolve().parents[3] / "kb"
EMBEDDING_DIM = 1024  # kb_chunks.embedding is vector(1024): bge-m3


@dataclass(frozen=True)
class Article:
    source: str  # file name inside the collection folder
    title: str
    body: str

    @property
    def content_hash(self) -> str:
        return hashlib.sha256(f"{self.title}\n\n{self.body}".encode()).hexdigest()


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


def upsert_collection(
    conn: psycopg.Connection, collection: str, articles: list[Article], embed: Embed, model: str
) -> LoadReport:
    """Stores a collection, embedding only articles that are new, whose title or body changed,
    or whose chunks came from another model. Articles whose file is gone are deleted.
    One chunk per article for now (Part H splits them); the chunk is the body, as in the eval."""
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
    vectors = embed([a.body for a in todo])
    for article, vector in zip(todo, vectors, strict=True):
        if len(vector) != EMBEDDING_DIM:
            raise ValueError(
                f"{model} returned {len(vector)} numbers for {article.source}; the column holds {EMBEDDING_DIM}"
            )

    with conn.transaction():
        for article, vector in zip(todo, vectors, strict=True):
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
            conn.execute(
                """INSERT INTO kb_chunks (article_id, position, text, embedding, embedding_model)
                   VALUES (%s, 0, %s, %s, %s)""",
                (article_id, article.body, Vector(vector), model),
            )
        gone = conn.execute(
            "DELETE FROM kb_articles WHERE collection = %s AND NOT (source = ANY(%s))",
            (collection, [a.source for a in articles]),
        )
        report.deleted = gone.rowcount
    return report


def retrieve(
    conn: psycopg.Connection, collection: str, query_embedding: list[float], k: int = 3
) -> list[tuple[str, float]]:
    """The k closest articles in one collection, as (title, cosine distance), closest first.
    <=> is pgvector's cosine distance (1 - cosine similarity), the measure n8n and the eval used."""
    return conn.execute(
        """SELECT a.title, c.embedding <=> %s AS distance
           FROM kb_chunks c JOIN kb_articles a ON a.id = c.article_id
           WHERE a.collection = %s
           ORDER BY distance, a.source, c.position
           LIMIT %s""",
        (Vector(query_embedding), collection, k),
    ).fetchall()


@dataclass(frozen=True)
class RetrievedArticle:
    title: str
    body: str
    distance: float  # cosine distance: 0 is identical


def retrieve_articles(
    conn: psycopg.Connection, collection: str, query_embedding: list[float], k: int = 3
) -> list[RetrievedArticle]:
    """retrieve() with each article's body, for the draft's context. Same SQL ranking and tie-break,
    so the titles are always retrieve()'s (tests/test_kb.py checks it)."""
    rows = conn.execute(
        """SELECT a.title, a.body, c.embedding <=> %s AS distance
           FROM kb_chunks c JOIN kb_articles a ON a.id = c.article_id
           WHERE a.collection = %s
           ORDER BY distance, a.source, c.position
           LIMIT %s""",
        (Vector(query_embedding), collection, k),
    ).fetchall()
    return [RetrievedArticle(title, body, distance) for title, body, distance in rows]
