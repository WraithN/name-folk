/* Shared daily request limiter for /api/name and /api/review.
 *
 * With D1, both routes update the same (day, ip_hash) row. Without it, they
 * share this module's isolate-local Map rather than keeping separate budgets.
 * The map contains only a salted network hash and a count; names, briefs and
 * network addresses never enter it.
 */

const PER_IP_DAY = 12;
const PER_ISOLATE_DAY = 400;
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

export async function rateLimit(env, request, day) {
  const ip = request.headers.get("cf-connecting-ip") || "unknown";
  const hash = await sha256((env.AI_SALT || "namefolk") + ":" + ip + ":" + day);

  if (env.DB) {
    try {
      await env.DB.prepare(
        "INSERT INTO ai_calls (day, ip_hash, n) VALUES (?, ?, 1) " +
        "ON CONFLICT(day, ip_hash) DO UPDATE SET n = n + 1"
      ).bind(day, hash).run();
      const mine = await env.DB.prepare(
        "SELECT n FROM ai_calls WHERE day = ? AND ip_hash = ?"
      ).bind(day, hash).first();
      const total = await env.DB.prepare(
        "SELECT SUM(n) AS n FROM ai_calls WHERE day = ?"
      ).bind(day).first();

      if (lastCleanupDay !== day) {
        try {
          await env.DB.prepare(
            "DELETE FROM ai_calls WHERE day < date('now','-90 day')"
          ).run();
          lastCleanupDay = day;
        } catch (e) {
          // A cleanup failure must not discard an otherwise successful rate
          // limit update or turn the request into the in-memory fallback.
        }
      }

      return {
        ok: (mine ? mine.n : 0) <= PER_IP_DAY && (total ? total.n : 0) <= PER_ISOLATE_DAY,
        hash,
        stored: true,
        remaining: null,
      };
    } catch (e) {
      // Missing table or a transient D1 problem: fall through to the shared
      // isolate-local limiter. The feature stays available, with weaker limits.
    }
  }

  const key = memKey(day, hash);
  if (MEM.size > 5000) MEM.clear(); // bound the map on a long-lived isolate
  const next = (MEM.get(key) || 0) + 1;
  MEM.set(key, next);
  let sum = 0;
  for (const [k, v] of MEM) if (k.startsWith(day + "|")) sum += v;
  return {
    ok: next <= PER_IP_DAY && sum <= PER_ISOLATE_DAY,
    hash,
    stored: false,
    remaining: Math.max(0, PER_IP_DAY - next),
  };
}
