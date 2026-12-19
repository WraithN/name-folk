-- 0004 — anonymous AI credit packs purchased through Waffo Pancake.
--
-- Apply once to the production D1 database:
--   wrangler d1 execute namefolk-events --remote --file db/d1-004-ai-packs.sql
--
-- The browser holds an NF-... access code. Only its SHA-256 hash is stored in
-- orders, lots and ledgers. Names, briefs, review notes, buyer email and card
-- details are deliberately absent.
--
-- ai_calls is unchanged: its hash now includes the tool, so one network gets
-- 1 generator request and 3 review requests per UTC day without a migration.

CREATE TABLE IF NOT EXISTS ai_orders (
  purchase_id       TEXT PRIMARY KEY,
  code_hash         TEXT NOT NULL,
  tool              TEXT NOT NULL CHECK (tool IN ('name', 'review')),
  credits           INTEGER NOT NULL CHECK (credits > 0),
  product_id        TEXT NOT NULL,
  currency          TEXT NOT NULL DEFAULT 'USD',
  status            TEXT NOT NULL DEFAULT 'pending'
                    CHECK (status IN ('pending', 'paid', 'refunded', 'failed')),
  provider_order_id TEXT,
  charged_amount    TEXT,
  created_day       TEXT NOT NULL,
  updated_day       TEXT
);

CREATE INDEX IF NOT EXISTS ai_orders_code_idx
  ON ai_orders (code_hash, created_day);

CREATE INDEX IF NOT EXISTS ai_orders_provider_idx
  ON ai_orders (provider_order_id);

-- One lot per purchased pack. Keeping the remaining count per purchase lets a
-- full refund revoke only that pack's unused credits, not another pack bought
-- by the same anonymous code. ai_entitlements is the aggregate balance used by
-- fast quota lookups and is kept in step by the triggers below.
CREATE TABLE IF NOT EXISTS ai_credit_lots (
  purchase_id       TEXT PRIMARY KEY,
  code_hash         TEXT NOT NULL,
  tool              TEXT NOT NULL CHECK (tool IN ('name', 'review')),
  granted_credits   INTEGER NOT NULL CHECK (granted_credits > 0),
  remaining_credits INTEGER NOT NULL CHECK (remaining_credits >= 0),
  revoked           INTEGER NOT NULL DEFAULT 0 CHECK (revoked IN (0, 1)),
  granted_day       TEXT NOT NULL,
  updated_day       TEXT
);

CREATE INDEX IF NOT EXISTS ai_credit_lots_pick_idx
  ON ai_credit_lots (code_hash, tool, remaining_credits, granted_day);

CREATE TABLE IF NOT EXISTS ai_entitlements (
  code_hash   TEXT NOT NULL,
  tool        TEXT NOT NULL CHECK (tool IN ('name', 'review')),
  credits     INTEGER NOT NULL DEFAULT 0 CHECK (credits >= 0),
  updated_day TEXT,
  PRIMARY KEY (code_hash, tool)
);

-- One ledger row per completed purchase. INSERT OR IGNORE on the primary key
-- fires the AFTER INSERT trigger only once for repeated order.completed
-- deliveries. Both the lot and the aggregate are created/updated atomically.
CREATE TABLE IF NOT EXISTS ai_credit_ledger (
  purchase_id TEXT PRIMARY KEY,
  code_hash   TEXT NOT NULL,
  tool        TEXT NOT NULL,
  credits     INTEGER NOT NULL,
  created_day TEXT NOT NULL
);

CREATE TRIGGER IF NOT EXISTS ai_credit_ledger_grant
AFTER INSERT ON ai_credit_ledger
BEGIN
  INSERT INTO ai_credit_lots
    (purchase_id, code_hash, tool, granted_credits, remaining_credits, granted_day)
  VALUES
    (NEW.purchase_id, NEW.code_hash, NEW.tool, NEW.credits, NEW.credits, NEW.created_day);

  INSERT INTO ai_entitlements (code_hash, tool, credits, updated_day)
  VALUES (NEW.code_hash, NEW.tool, NEW.credits, NEW.created_day)
  ON CONFLICT(code_hash, tool) DO UPDATE SET
    credits = ai_entitlements.credits + excluded.credits,
    updated_day = excluded.updated_day;
END;

-- One row per paid model attempt. The INSERT ... SELECT in rateLimit() only
-- inserts when a non-empty lot exists, and chooses the oldest one. The trigger
-- performs the actual decrement. request_id makes failure compensation and
-- duplicate refund deliveries idempotent.
CREATE TABLE IF NOT EXISTS ai_credit_consumption (
  request_id  TEXT PRIMARY KEY,
  purchase_id TEXT NOT NULL,
  code_hash   TEXT NOT NULL,
  tool        TEXT NOT NULL,
  created_day TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS ai_credit_consumption_order_idx
  ON ai_credit_consumption (purchase_id, created_day);

CREATE TRIGGER IF NOT EXISTS ai_credit_consumption_spend
AFTER INSERT ON ai_credit_consumption
BEGIN
  UPDATE ai_credit_lots
     SET remaining_credits = remaining_credits - 1,
         updated_day = NEW.created_day
   WHERE purchase_id = NEW.purchase_id AND remaining_credits > 0;

  UPDATE ai_entitlements
     SET credits = MAX(0, credits - 1),
         updated_day = NEW.created_day
   WHERE code_hash = NEW.code_hash AND tool = NEW.tool;
END;

-- Compensation for an upstream/provider failure. Exactly one row per request;
-- restoring into the originating lot preserves later refund accounting. A lot
-- already revoked by a full order refund is not restored.
CREATE TABLE IF NOT EXISTS ai_credit_refunds (
  request_id  TEXT PRIMARY KEY,
  purchase_id TEXT NOT NULL,
  code_hash   TEXT NOT NULL,
  tool        TEXT NOT NULL,
  created_day TEXT NOT NULL
);

CREATE TRIGGER IF NOT EXISTS ai_credit_refund_restore
AFTER INSERT ON ai_credit_refunds
BEGIN
  UPDATE ai_credit_lots
     SET remaining_credits = MIN(granted_credits, remaining_credits + 1),
         updated_day = NEW.created_day
   WHERE purchase_id = NEW.purchase_id AND revoked = 0;

  UPDATE ai_entitlements
     SET credits = credits + 1,
         updated_day = NEW.created_day
   WHERE code_hash = NEW.code_hash
     AND tool = NEW.tool
     AND EXISTS (
       SELECT 1 FROM ai_credit_lots
        WHERE purchase_id = NEW.purchase_id AND revoked = 0
     );
END;

-- Waffo refund notifications. event_id is Waffo's refund event id, so replays
-- do not insert twice. A full refund (refunded amount == original charged
-- amount) revokes only the refunded lot's remaining credits. Partial and
-- amount-unknown refunds are recorded with revoke_remaining = 0 and
-- needs_review = 1: Waffo does not report the cumulative refunded total, so
-- multiple partial refunds must be reviewed rather than guessed to be full.
CREATE TABLE IF NOT EXISTS ai_order_refunds (
  event_id          TEXT PRIMARY KEY,
  purchase_id       TEXT NOT NULL,
  code_hash         TEXT NOT NULL,
  tool              TEXT NOT NULL,
  refunded_amount   TEXT,
  original_amount   TEXT,
  revoke_remaining  INTEGER NOT NULL DEFAULT 0 CHECK (revoke_remaining IN (0, 1)),
  needs_review      INTEGER NOT NULL DEFAULT 0 CHECK (needs_review IN (0, 1)),
  created_day       TEXT NOT NULL
);

CREATE UNIQUE INDEX IF NOT EXISTS ai_order_refunds_one_full
  ON ai_order_refunds (purchase_id)
  WHERE revoke_remaining = 1;

CREATE TRIGGER IF NOT EXISTS ai_order_refund_full_revoke
AFTER INSERT ON ai_order_refunds
WHEN NEW.revoke_remaining = 1
BEGIN
  UPDATE ai_entitlements
     SET credits = MAX(0, credits - COALESCE((
       SELECT remaining_credits FROM ai_credit_lots
        WHERE purchase_id = NEW.purchase_id
     ), 0)),
         updated_day = NEW.created_day
   WHERE code_hash = NEW.code_hash AND tool = NEW.tool;

  UPDATE ai_credit_lots
     SET remaining_credits = 0,
         revoked = 1,
         updated_day = NEW.created_day
   WHERE purchase_id = NEW.purchase_id;
END;
