-- 002: per-call model usage on tickets (Part E). Never edit after it has been applied.

-- A ticket makes two or three model calls (classify, embed, draft), possibly on different models
-- (qwen locally, Claude for the cloud route). One model/token column can't price that, so each call
-- is kept: [{"step", "model", "latency_s", "input_tokens", "output_tokens", "attempts"}, ...].
-- tickets.model keeps the drafting model; latency_ms and the token columns hold the totals.
-- Part O computes cost_usd from this.
ALTER TABLE tickets ADD COLUMN calls jsonb NOT NULL DEFAULT '[]'::jsonb;
