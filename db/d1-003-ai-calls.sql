-- 0003 — the AI studio's daily free-request counters.
--
-- One logical row per day + tool + hashed network. Tool is included in the
-- ip_hash value, so the existing PRIMARY KEY (day, ip_hash) needs no tool
-- column. The hash also includes the salted network identifier and is
-- truncated to 16 bytes; AI_SALT lives in the Pages environment, not in this
-- table. name and review therefore have independent buckets: 1 and 3 free
-- model requests per network/UTC day. The row contains no IP, name, brief,
-- review text or email. Set a private random AI_SALT in production; an unset
-- salt uses the code's fixed fallback.
--
-- n counts free-allowed attempts (including later provider failures) plus one
-- exhaustion marker. Further denied retries leave it at freeLimit + 1 rather
-- than growing without bound. Request validation and missing-key/library
-- failures happen before quota; provider failures do not refund free allowance.
-- Paid credits and their separate order/lot/ledger tables are created by
-- 004-ai-packs.sql.
--
-- Apply with:
--   wrangler d1 execute namefolk-events --remote --file db/d1-003-ai-calls.sql
--
-- If preview and production use separate D1 databases, apply this to both.
-- db/d1-002-interest.sql is an old-event-table upgrade only; a fresh
-- d1-events.sql already contains leads and the current events schema.
--
-- Without this table or a working D1 binding, /api/name and /api/review fall
-- back to independent per-tool counters in isolate memory. That fallback is
-- not durable across isolates/restarts and does not support paid credits.
-- With D1, the same row is updated atomically across isolates. The separate
-- 400/day aggregate check is a global circuit breaker, not a shared per-user
-- allowance.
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
