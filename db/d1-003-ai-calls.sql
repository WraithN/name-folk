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
-- Without this table POST /api/name catches the error and falls back to a
-- counter held in the isolate, so the feature keeps working and the limit gets
-- weaker rather than the page breaking. With it, the limit is shared by every
-- isolate and the global daily ceiling is real.
--
-- Retention (the privacy page states 90 days):
--   DELETE FROM ai_calls WHERE day < date('now','-90 day');

CREATE TABLE IF NOT EXISTS ai_calls (
  day     TEXT NOT NULL,
  ip_hash TEXT NOT NULL,
  n       INTEGER NOT NULL DEFAULT 0,
  PRIMARY KEY (day, ip_hash)
);
