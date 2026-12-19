/* Daily free allowances and paid-credit consumption for the AI routes.
 *
 * /api/name:   1 free model request per network and UTC day.
 * /api/review: 3 free model requests per network and UTC day.
 *
 * The free counter is keyed by day + tool + salted network hash, so the two
 * tools no longer spend one shared free budget. Paid credits live in D1 and
 * are consumed only after the free allowance for that tool is used. A paid
 * request inserts one consumption row; its trigger atomically takes one credit
 * from the oldest non-empty purchase lot. If the provider then fails or returns
 * no usable result, refundPaidCredit() inserts a refund row exactly once and
 * restores that same lot.
 *
 * Without D1, paid codes cannot be verified and the isolate-local free limiter
 * still works. A D1 outage after the free row was written fails closed; it does
 * not silently restart the visitor's free budget in isolate memory.
 */

import { hashAccessCode } from "./access-code.js";

export const FREE_PER_DAY = Object.freeze({ name: 1, review: 3 });

const SITE_DAY_CAP = 400;
const MEM = new Map();
let lastCleanupDay = "";

function memKey(day, hash) {
  return day + "|" + hash;
}

async function sha256(text) {
  const bytes = await crypto.subtle.digest("SHA-256", new TextEncoder().encode(text));
  return Array.from(new Uint8Array(bytes)).slice(0, 16)
    .map((b) => b.toString(16).padStart(2, "0")).join("");
}

function quota(freeLimit, freeUsed, paidRemaining, source, extra) {
  return Object.assign({
    freeLimit,
    freeUsed,
    freeRemaining: Math.max(0, freeLimit - freeUsed),
    paidRemaining: Number.isInteger(paidRemaining) ? paidRemaining : null,
    source,
  }, extra || {});
}

async function paidBalance(db, codeHash, tool) {
  try {
    const row = await db.prepare(
      "SELECT credits FROM ai_entitlements WHERE code_hash = ? AND tool = ?"
    ).bind(codeHash, tool).first();
    return row ? Number(row.credits) : 0;
  } catch (e) {
    return null;
  }
}

async function consumePaid(db, codeHash, tool, day) {
  const requestId = crypto.randomUUID();
  try {
    // The SELECT inserts a row only when this code still has a non-empty lot.
    // The AFTER INSERT trigger decrements that exact lot and the aggregate.
    const spent = await db.prepare(
      "INSERT INTO ai_credit_consumption " +
      "(request_id, purchase_id, code_hash, tool, created_day) " +
      "SELECT ?, purchase_id, code_hash, tool, ? FROM ai_credit_lots " +
      "WHERE code_hash = ? AND tool = ? AND remaining_credits > 0 " +
      "ORDER BY granted_day ASC, rowid ASC LIMIT 1"
    ).bind(requestId, day, codeHash, tool).run();
    if (!spent || !spent.meta || !(Number(spent.meta.changes) > 0)) {
      return { charged: false, paidRemaining: await paidBalance(db, codeHash, tool) };
    }
    return {
      charged: true,
      requestId,
      paidRemaining: await paidBalance(db, codeHash, tool),
    };
  } catch (e) {
    return { charged: false, paidRemaining: null, unavailable: true };
  }
}

export async function rateLimit(env, request, day, options) {
  const tool = options.tool;
  const freeLimit = options.freeLimit;
  const ip = request.headers.get("cf-connecting-ip") || "unknown";
  const hash = await sha256((env.AI_SALT || "namefolk") + ":" + ip + ":" + day + ":" + tool);
  const codeHash = await hashAccessCode(options.accessCode);

  if (env.DB) {
    let used;
    try {
      // RETURNING makes the increment and read one statement, so concurrent
      // requests from one network cannot each observe the same n.
      const row = await env.DB.prepare(
        "INSERT INTO ai_calls (day, ip_hash, n) VALUES (?, ?, 1) " +
        "ON CONFLICT(day, ip_hash) DO UPDATE SET n = CASE " +
        "WHEN ai_calls.n <= ? THEN ai_calls.n + 1 ELSE ai_calls.n END " +
        "RETURNING n"
      ).bind(day, hash, freeLimit).first();
      used = row ? Number(row.n) : 1;
    } catch (e) {
      // Missing ai_calls or a transient D1 error: use the separate isolate
      // fallback. No successful D1 increment is known to have happened.
      used = null;
    }

    if (used !== null) {
      let siteOk = true;
      try {
        // A denied retry must not be able to inflate the global breaker and
        // shut the tool off for everyone. Clamp old uncapped rows at the
        // largest tool's free-limit marker; paid provider attempts are counted
        // separately from their reservation ledger (including refunded calls).
        const maxRow = Math.max(...Object.values(FREE_PER_DAY)) + 1;
        const total = await env.DB.prepare(
          "SELECT SUM(CASE WHEN n > ? THEN ? ELSE n END) AS n " +
          "FROM ai_calls WHERE day = ?"
        ).bind(maxRow, maxRow, day).first();
        let paidAttempts = 0;
        try {
          const paid = await env.DB.prepare(
            "SELECT COUNT(*) AS n FROM ai_credit_consumption WHERE created_day = ?"
          ).bind(day).first();
          paidAttempts = paid ? Number(paid.n || 0) : 0;
        } catch (e) {
          // AI-only deployments do not have the paid ledger.
        }
        const usedSite = (total ? Number(total.n || 0) : 0) + paidAttempts;
        siteOk = usedSite <= SITE_DAY_CAP;
      } catch (e) {
        // The per-network row is still authoritative. The global ceiling is an
        // additional circuit breaker, not a reason to double-count this user.
      }

      if (lastCleanupDay !== day) {
        try {
          await env.DB.prepare(
            "DELETE FROM ai_calls WHERE day < date('now','-90 day')"
          ).run();
          lastCleanupDay = day;
        } catch (e) {
          // Cleanup failure must not discard the successful count update.
        }
      }

      if (used <= freeLimit) {
        const paidRemaining = codeHash
          ? await paidBalance(env.DB, codeHash, tool) : null;
        return {
          ok: siteOk,
          stored: true,
          remaining: Math.max(0, freeLimit - used),
          quota: quota(freeLimit, used, paidRemaining, "free"),
        };
      }

      if (codeHash && siteOk) {
        const paid = await consumePaid(env.DB, codeHash, tool, day);
        if (paid.charged) {
          return {
            ok: true,
            stored: true,
            remaining: paid.paidRemaining,
            charge: { requestId: paid.requestId, tool },
            quota: quota(freeLimit, used, paid.paidRemaining, "paid"),
          };
        }
        if (paid.unavailable) {
          return {
            ok: false,
            stored: true,
            remaining: 0,
            quota: quota(freeLimit, used, null, "none", { paidUnavailable: true }),
          };
        }
        return {
          ok: false,
          stored: true,
          remaining: 0,
          quota: quota(freeLimit, used, paid.paidRemaining, "none"),
        };
      }

      return {
        ok: false,
        stored: true,
        remaining: 0,
        quota: quota(freeLimit, used, null, "none", {
          invalidCode: !!options.accessCode && !codeHash,
        }),
      };
    }
  }

  const key = memKey(day, hash);
  if (MEM.size > 5000) MEM.clear();
  const current = MEM.get(key) || 0;
  // Keep the same bounded-counter behaviour as the D1 upsert: rejected retries
  // cannot grow the isolate-wide total without limit.
  const next = current <= freeLimit ? current + 1 : current;
  MEM.set(key, next);
  let sum = 0;
  for (const [k, v] of MEM) if (k.startsWith(day + "|")) sum += v;
  const siteOk = sum <= SITE_DAY_CAP;
  const allowed = next <= freeLimit && siteOk;
  const paidUnavailable = next > freeLimit && !!codeHash;
  return {
    ok: allowed,
    stored: false,
    remaining: Math.max(0, freeLimit - next),
    quota: quota(freeLimit, next, null, allowed ? "free" : "none", {
      paidUnavailable,
      invalidCode: !!options.accessCode && !codeHash,
    }),
  };
}

/* Give back one reserved credit after a provider/upstream failure. The primary
 * key on request_id makes duplicate compensation harmless. Returns the new
 * balance when it can be read. */
export async function refundPaidCredit(env, limit, day) {
  const charge = limit && limit.charge;
  if (!env.DB || !charge || !charge.requestId) return null;
  try {
    await env.DB.prepare(
      "INSERT OR IGNORE INTO ai_credit_refunds " +
      "(request_id, purchase_id, code_hash, tool, created_day) " +
      "SELECT request_id, purchase_id, code_hash, tool, ? " +
      "FROM ai_credit_consumption WHERE request_id = ?"
    ).bind(day, charge.requestId).run();
    const row = await env.DB.prepare(
      "SELECT credits FROM ai_entitlements WHERE code_hash = " +
      "(SELECT code_hash FROM ai_credit_consumption WHERE request_id = ?) " +
      "AND tool = ?"
    ).bind(charge.requestId, charge.tool).first();
    const paidRemaining = row ? Number(row.credits) : null;
    if (limit.quota && Number.isInteger(paidRemaining)) {
      limit.quota.paidRemaining = paidRemaining;
      limit.quota.source = "refunded";
      limit.quota.refunded = true;
    }
    return paidRemaining;
  } catch (e) {
    // The request that failed should still return its normal opaque error.
    // Operations can reconcile a rare missed compensation from the ledger.
    return null;
  }
}
