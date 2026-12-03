-- 001: initial schema. Applied once by app/db/migrate.py; never edit after it has been applied.
-- Add a new numbered file instead.

-- IF NOT EXISTS: on Azure an admin may have created it already (after allow-listing VECTOR).
CREATE EXTENSION IF NOT EXISTS vector;

-- Help articles, one row per file in kb/<collection>/.
CREATE TABLE kb_articles (
    id            bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    collection    text        NOT NULL,  -- nordlight, taskwire or a pilot's name
    title         text        NOT NULL,
    body          text        NOT NULL,
    source        text        NOT NULL,  -- file name inside the collection folder
    content_hash  text        NOT NULL,  -- sha256 of title and body; unchanged means no re-embed
    updated_at    timestamptz NOT NULL DEFAULT now(),
    UNIQUE (collection, source)
);

-- What retrieval searches. One chunk per article until Part H splits them.
CREATE TABLE kb_chunks (
    id               bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    article_id       bigint       NOT NULL REFERENCES kb_articles (id) ON DELETE CASCADE,
    position         integer      NOT NULL,
    text             text         NOT NULL,
    embedding        vector(1024) NOT NULL,  -- bge-m3 (README, decision 3)
    embedding_model  text         NOT NULL,  -- a different model means re-embed, even if the text is the same
    UNIQUE (article_id, position)
);
-- No vector index yet: with a handful of rows an exact scan is faster, and it is exact.

-- uuid, not a sequence: ticket ids appear in review links and email threads, so they must not be guessable.
CREATE TABLE tickets (
    id                 uuid        PRIMARY KEY DEFAULT gen_random_uuid(),
    created_at         timestamptz NOT NULL DEFAULT now(),
    channel            text        NOT NULL CHECK (channel IN ('form', 'chat', 'email')),
    language           text,
    customer_name      text,  -- personal data: nullable (anonymous chat), erased in Part O
    customer_email     text,
    order_number       text,
    message            text        NOT NULL,
    redacted_message   text,
    labels             jsonb,
    route              text,
    retrieved_titles   text[],  -- titles as they were when the draft was written
    draft              text,
    final_reply        text,
    status             text        NOT NULL DEFAULT 'pending_review'
                       CHECK (status IN ('pending_review', 'escalated', 'approved', 'edited', 'rejected')),
    escalation_reason  text,
    injection_flag     boolean     NOT NULL DEFAULT false,
    prompt_version     text,
    model              text,
    latency_ms         integer,
    input_tokens       integer,
    output_tokens      integer,
    cost_usd           numeric(10, 6)
);
CREATE INDEX tickets_status_created_at ON tickets (status, created_at);

-- The conversation behind a ticket: chat turns and email threads alike.
CREATE TABLE messages (
    id                bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    ticket_id         uuid        NOT NULL REFERENCES tickets (id) ON DELETE CASCADE,
    direction         text        NOT NULL CHECK (direction IN ('in', 'out')),
    email_message_id  text        UNIQUE,  -- NULL for chat; Postgres allows many NULLs in a UNIQUE column
    in_reply_to       text,
    sent_at           timestamptz NOT NULL DEFAULT now(),
    text              text        NOT NULL
);
CREATE INDEX messages_ticket_id ON messages (ticket_id);

-- No "edited" column: it would repeat decision = 'edit' and could disagree with it.
CREATE TABLE reviews (
    id           bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    ticket_id    uuid        NOT NULL REFERENCES tickets (id) ON DELETE CASCADE,
    decision     text        NOT NULL CHECK (decision IN ('approve', 'edit', 'reject')),
    reviewer     text        NOT NULL,
    reviewed_at  timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX reviews_ticket_id ON reviews (ticket_id);
