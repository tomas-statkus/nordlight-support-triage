-- 003: full-text search beside vectors (Part H). Never edit after it has been applied.

-- 'simple': lower-case and split, no stemming and no stopwords. Postgres has no Lithuanian stemmer,
-- and one configuration for all three languages keeps the column language-free.
-- STORED: computed once on write (existing rows are filled now), not on every search.
ALTER TABLE kb_chunks
    ADD COLUMN tsv tsvector GENERATED ALWAYS AS (to_tsvector('simple', text)) STORED;
CREATE INDEX kb_chunks_tsv ON kb_chunks USING gin (tsv);

-- From Part H, kb_articles.content_hash also covers the chunking settings (app/kb CHUNKING), so a
-- chunker change re-embeds every article on the next load, like an edited title or body.
COMMENT ON COLUMN kb_articles.content_hash IS
    'sha256 of the chunking settings, title and body; unchanged means no re-embed';
