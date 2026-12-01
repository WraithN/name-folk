-- Namefolk demand counters (Cloudflare D1 / SQLite).
--
-- Apply once per environment:
--   wrangler d1 create namefolk-events
--   wrangler d1 execute namefolk-events --remote --file db/d1-events.sql
--
-- Two tables, one question: what do people want, and is anyone asking for it.
--
-- What is deliberately absent: no IP column, no user agent, no referrer, no
-- cookie or session id. `events` cannot be tied to a visitor. `leads` exists
-- only because a person typed an address on purpose — nothing else about them
-- is stored.
--
-- Retention: reply-to-delete is the promise made on the page. The funnel only
-- needs a quarter:
--   DELETE FROM events WHERE day < date('now', '-90 day');

CREATE TABLE IF NOT EXISTS events (
  id      INTEGER PRIMARY KEY AUTOINCREMENT,
  day     TEXT NOT NULL,
  kind    TEXT NOT NULL CHECK (kind IN ('generate', 'interest_submit', 'paid')),
  path    TEXT NOT NULL,
  name    TEXT,
  culture TEXT
);

CREATE INDEX IF NOT EXISTS events_day_kind ON events (day, kind);

-- One row per (address, feature): the count is people asking, not clicks.
CREATE TABLE IF NOT EXISTS leads (
  id      INTEGER PRIMARY KEY AUTOINCREMENT,
  email   TEXT NOT NULL,
  feature TEXT NOT NULL,
  day     TEXT NOT NULL,
  path    TEXT,
  name    TEXT,
  UNIQUE (email, feature)
);

CREATE INDEX IF NOT EXISTS leads_feature ON leads (feature, day);
