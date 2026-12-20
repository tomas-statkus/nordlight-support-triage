-- 008: reason codes, alert throttling, chat turn stats (Part O PR 3). Additive, plus a backfill of reason
-- wording to codes. Never edit after it has been applied.

-- Reasons as snake_case codes (app/reasons.py): the code stays in escalation_reason / reason, the variable
-- part (the PII kinds, the model's reason, the failure) moves to the detail column.
ALTER TABLE tickets ADD COLUMN escalation_detail text;
ALTER TABLE chat_turns ADD COLUMN reason_detail text;

-- The same rules as app/reasons.py split(); tests/test_reasons.py checks the two agree on every wording.
-- pg_temp: the function exists only for this migration's session.
CREATE FUNCTION pg_temp.split_reason(r text) RETURNS text[] LANGUAGE sql IMMUTABLE AS $$
    SELECT CASE
        WHEN r IS NULL THEN ARRAY[NULL, NULL]
        WHEN r IN ('pii_guard', 'prompt_injection', 'sensitive', 'classify_failed', 'draft_failed',
                   'retrieval_failed', 'backend_unavailable', 'no_articles', 'not_covered', 'meta_talk',
                   'wrong_language', 'price_stated', 'model_escalated', 'unsupported_claim',
                   'customer_reply', 'daily_cap', 'unknown') THEN ARRAY[r, NULL]
        WHEN r = 'possible prompt injection' THEN ARRAY['prompt_injection', NULL]
        WHEN r = 'sensitive ticket' THEN ARRAY['sensitive', NULL]
        WHEN r = 'retrieval failed' THEN ARRAY['retrieval_failed', NULL]
        WHEN r = 'cloud backend not configured' THEN ARRAY['backend_unavailable', NULL]
        WHEN r = 'price stated' THEN ARRAY['price_stated', NULL]
        WHEN starts_with(r, 'PII guard blocked the cloud call: ')
            THEN ARRAY['pii_guard', nullif(substr(r, length('PII guard blocked the cloud call: ') + 1), '')]
        WHEN starts_with(r, 'classification failed: ')
            THEN ARRAY['classify_failed', nullif(substr(r, length('classification failed: ') + 1), '')]
        WHEN starts_with(r, 'draft failed: ')
            THEN ARRAY['draft_failed', nullif(substr(r, length('draft failed: ') + 1), '')]
        WHEN starts_with(r, 'model escalated: ')
            THEN ARRAY['model_escalated', nullif(substr(r, length('model escalated: ') + 1), '')]
        WHEN starts_with(r, 'unsupported_claim: ')
            THEN ARRAY['unsupported_claim', nullif(substr(r, length('unsupported_claim: ') + 1), '')]
        ELSE ARRAY['unknown', r]
    END
$$;

UPDATE tickets SET escalation_reason = (pg_temp.split_reason(escalation_reason))[1],
                   escalation_detail = (pg_temp.split_reason(escalation_reason))[2]
 WHERE escalation_reason IS NOT NULL;
UPDATE chat_turns SET reason = (pg_temp.split_reason(reason))[1],
                      reason_detail = (pg_temp.split_reason(reason))[2]
 WHERE reason IS NOT NULL;

-- Alerts (app/alerts.py): at most one email per kind an hour; the next one says how many were held back.
CREATE TABLE alerts_sent (
    kind        text        PRIMARY KEY,
    last_sent   timestamptz NOT NULL,
    suppressed  integer     NOT NULL DEFAULT 0
);

-- /stats: chat turns split by prompt version, and their latency (tickets already have both).
ALTER TABLE chat_turns ADD COLUMN prompt_version text;
ALTER TABLE chat_turns ADD COLUMN latency_ms integer;
