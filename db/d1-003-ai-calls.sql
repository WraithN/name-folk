-- 0003 — the AI studio's daily limit.
--
-- One row per (day, hashed network). The row deliberately contains no name, no
-- brief and no address: ip_hash is a salted SHA-256 of the network and the day,
-- truncated to 16 bytes, and the salt lives in the Pages environment (AI_SALT),
-- not in this table. That makes the row useless for identifying anyone even if
-- the database is copied.
--
-- Apply with:
--   wrangler d1 execute namefolk-events --remote --file db/d1-003-ai-calls.sql
--
-- Without this table /api/name and /api/review catch the error and fall back
-- to the counter shared by both routes in the isolate, so the feature keeps
-- working and the limit gets weaker rather than the page breaking. With it,
-- both routes update the same row and the limit is shared by every isolate.
--
-- Retention (the privacy page states 90 days): the shared limiter runs this
-- delete after the first successful D1 count update per isolate and UTC day.
-- To enforce deletion even while no AI traffic arrives, schedule it separately:
--   DELETE FROM ai_calls WHERE day < date('now','-90 day');

CREATE TABLE IF NOT EXISTS ai_calls (
  day     TEXT NOT NULL,
  ip_hash TEXT NOT NULL,
  n       INTEGER NOT NULL DEFAULT 0,
  PRIMARY KEY (day, ip_hash)
);
