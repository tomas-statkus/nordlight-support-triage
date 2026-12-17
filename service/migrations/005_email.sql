-- 005: the email channel (Part N). Never edit after it has been applied.

ALTER TABLE tickets ADD COLUMN subject text;  -- the first email's; replies go out as "Re: <subject>"

-- messages.email_message_id (001, UNIQUE) is the customer's Message-ID: it makes a webhook retry harmless
-- and is what a later reply's References points at.
ALTER TABLE messages ADD COLUMN refs text[];  -- the References chain the email arrived with
ALTER TABLE messages ADD COLUMN note text;    -- for the reviewer: attachments left out, sender check, truncation

-- One row per reply a reviewer approved, written before the provider is called, so a crash or a timeout
-- leaves a visible row instead of a lost email. It holds the exact payload: a retry must send the same
-- one, because the provider refuses an idempotency key with a different payload.
CREATE TABLE email_sends (
    id           uuid        PRIMARY KEY DEFAULT gen_random_uuid(),
    ticket_id    uuid        NOT NULL REFERENCES tickets (id) ON DELETE CASCADE,
    created_at   timestamptz NOT NULL DEFAULT now(),
    updated_at   timestamptz NOT NULL DEFAULT now(),
    to_email     text        NOT NULL,
    subject      text        NOT NULL,
    body         text        NOT NULL,
    in_reply_to  text,
    refs         text[]      NOT NULL DEFAULT '{}',
    -- sent: accepted by the provider, not proof of delivery. unknown: no clear answer, it may have been
    -- sent. superseded: failed, and the reviewer has since approved another reply for the ticket.
    status       text        NOT NULL DEFAULT 'sending'
                 CHECK (status IN ('sending', 'sent', 'failed', 'unknown', 'superseded')),
    attempt      integer     NOT NULL DEFAULT 1,  -- part of the idempotency key
    key_since    timestamptz NOT NULL DEFAULT now(),  -- when that key was first used: it expires after 24 h
    provider_id  text,
    error        text
);
CREATE INDEX email_sends_ticket_id ON email_sends (ticket_id);
CREATE INDEX messages_sent_at ON messages (sent_at);  -- the per-sender and daily limits
