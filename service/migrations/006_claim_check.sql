-- 006: the claim check (Part O, app/pipeline/claims.py). Additive. Never edit after it has been applied.

-- The check of the stored draft or chat reply: the items with code's verdict, the supporting article and
-- quote, or the failure (check_timeout, ...). NULL: no model reply was checked (no draft, a holding reply).
ALTER TABLE tickets ADD COLUMN claim_check jsonb;

-- How a reviewer let through a reply with an unsupported claim or a failed check: 'edited' (rewrote it)
-- or 'send_anyway' (ticked it). NULL: nothing needed overriding.
ALTER TABLE reviews ADD COLUMN override text CHECK (override IN ('edited', 'send_anyway'));
