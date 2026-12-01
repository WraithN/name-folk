-- Namefolk event counters (Cloudflare D1 / SQLite).
--
-- Apply once per environment:
--   wrangler d1 create namefolk-events
--   wrangler d1 execute namefolk-events --remote --file db/d1-events.sql
--
-- What is deliberately absent: no IP column, no user agent, no referrer, no
-- cookie or session id, no foreign key to any person. A row cannot be tied to a
-- visitor, only to a page view that produced a name.
--
-- Retention: the funnel only needs a quarter. Delete by hand or wire a cron:
--   DELETE FROM events WHERE day < date('now', '-90 day');

CREATE TABLE IF NOT EXISTS events (
  id      INTEGER PRIMARY KEY AUTOINCREMENT,
  day     TEXT NOT NULL,
  kind    TEXT NOT NULL CHECK (kind IN ('generate', 'review_click', 'review_waitlist', 'paid')),
  path    TEXT NOT NULL,
  name    TEXT,
  culture TEXT
);

CREATE INDEX IF NOT EXISTS events_day_kind ON events (day, kind);
