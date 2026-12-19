-- 007: the claim check's items on chat turns (Part O PR 2). Additive. Never edit after it has been applied.

-- Shadow mode checks a chat answer after it was sent; until now only the verdict was kept (in calls), so a flag
-- couldn't be traced to its claim. Same shape as tickets.claim_check (006): the items with code's verdict, the
-- supporting article and quote, or the failure. NULL: not checked. Deleted with the turn by the 30-day purge
-- (app/retention.py), so it never outlives the chat message it is about.
ALTER TABLE chat_turns ADD COLUMN claim_check jsonb;
