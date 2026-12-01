-- 0002 — demand capture replaces the paid-review experiment.
--
-- The first schema carried CHECK (kind IN ('generate','review_click',
-- 'review_waitlist','paid')) because the page was selling a $6 review. Nothing
-- is sold now: the only thing a visitor can do is ask for a feature, so the
-- kinds are generate / interest_submit / paid (paid reserved for later), and
-- the addresses live in their own table.
--
-- SQLite cannot alter a CHECK constraint, so `events` is rebuilt and copied.
-- Apply with:
--   wrangler d1 execute namefolk-events --remote --file db/d1-002-interest.sql
--
-- Existing rows: the two retired kinds would now fail the new CHECK, so they are
-- mapped onto the new vocabulary rather than dropped — the counts stay honest.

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

CREATE TABLE IF NOT EXISTS events_v2 (
  id      INTEGER PRIMARY KEY AUTOINCREMENT,
  day     TEXT NOT NULL,
  kind    TEXT NOT NULL CHECK (kind IN ('generate', 'interest_submit', 'paid')),
  path    TEXT NOT NULL,
  name    TEXT,
  culture TEXT
);

INSERT INTO events_v2 (day, kind, path, name, culture)
SELECT day,
       CASE kind
         WHEN 'review_click' THEN 'interest_submit'
         WHEN 'review_waitlist' THEN 'interest_submit'
         WHEN 'paid' THEN 'paid'
         WHEN 'generate' THEN 'generate'
         ELSE 'interest_submit'
       END,
       path, name, culture
FROM events;

DROP TABLE events;
ALTER TABLE events_v2 RENAME TO events;
CREATE INDEX IF NOT EXISTS events_day_kind ON events (day, kind);
