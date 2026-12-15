-- 004: the website chat (Part M2). Never edit after it has been applied.

-- One row per chat conversation. The id is the widget's only handle on it (kept in page memory, no
-- cookie): a uuid, so it can't be guessed. ticket_id is set on the first escalation; later escalations
-- and turns go into that ticket's messages, so one conversation is one review item.
CREATE TABLE chats (
    id          uuid        PRIMARY KEY DEFAULT gen_random_uuid(),
    created_at  timestamptz NOT NULL DEFAULT now(),
    language    text,  -- the page's language: en, lt or es
    ticket_id   uuid        REFERENCES tickets (id) ON DELETE SET NULL
);

-- Every visitor message and what happened to it. The daily cost cap sums today's tokens here, and the
-- 10-message cap counts a chat's rows. The question is stored redacted: an answered question needs no
-- name or email; an escalated one is also stored raw in its ticket, for the reviewer.
CREATE TABLE chat_turns (
    id                 bigint      GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    chat_id            uuid        NOT NULL REFERENCES chats (id) ON DELETE CASCADE,
    created_at         timestamptz NOT NULL DEFAULT now(),
    outcome            text        NOT NULL CHECK (outcome IN ('answer', 'escalate', 'capped')),
    reason             text,  -- the escalation reason; NULL for an answer
    language           text,
    question_redacted  text        NOT NULL,
    reply              text        NOT NULL,  -- what the visitor was shown
    retrieved_titles   text[],
    model              text,  -- the drafting model; NULL when no draft call was made
    input_tokens       integer,
    output_tokens      integer,
    calls              jsonb       NOT NULL DEFAULT '[]'::jsonb  -- as tickets.calls (002)
);
CREATE INDEX chat_turns_chat_id ON chat_turns (chat_id);
CREATE INDEX chat_turns_created_at ON chat_turns (created_at);  -- the daily cap and the retention purge
