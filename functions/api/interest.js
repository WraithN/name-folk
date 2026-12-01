/* POST /api/interest — the only write the site accepts from a visitor.
 *
 * One address and one feature name. There is no payment anywhere in this
 * project yet: this endpoint is how "someone wants that" gets recorded so a
 * feature is built because people asked, not because it was built first.
 *
 * Stored: the address, the feature, the page, the day, and (when the form sits
 * under a generated name) that name. Not stored: IP, user agent, referrer,
 * cookie, session. A repeat submission from the same address for the same
 * feature is ignored, so the count is people, not clicks.
 */

const FEATURES = new Set([
  "name-review",
  "bulk-export",
  "commercial-batch",
  "name-from-mine",
  "pricing",
]);

const EMAIL = /^[^\s@]+@[^\s@]+\.[^\s@]{2,}$/;

function clean(value, max) {
  if (typeof value !== "string") return "";
  return value.slice(0, max).replace(/[\u0000-\u001f\u007f<>]/g, "").trim();
}

export async function onRequestPost({ request, env }) {
  const url = new URL(request.url);

  const origin = request.headers.get("origin");
  if (origin) {
    let host = "";
    try {
      host = new URL(origin).host;
    } catch (e) {
      return new Response(null, { status: 403 });
    }
    if (host !== url.host) return new Response(null, { status: 403 });
  }

  let body;
  try {
    body = await request.json();
  } catch (e) {
    return new Response(null, { status: 400 });
  }
  if (!body) return new Response(null, { status: 400 });

  // Honeypot: a real person never fills a field it cannot see. Answer 204 so a
  // bot learns nothing, and write nothing.
  if (clean(body.company, 40)) return new Response(null, { status: 204 });

  const email = clean(body.email, 254).toLowerCase();
  const feature = clean(body.feature, 32);
  const path = clean(body.path, 64) || "/";
  const name = clean(body.name, 24);

  if (!EMAIL.test(email)) return new Response(null, { status: 400 });
  if (!FEATURES.has(feature)) return new Response(null, { status: 400 });

  if (!env.DB) return new Response(null, { status: 204 });

  try {
    // The address row decides whether this counts. A repeat submission for the
    // same feature is ignored by the UNIQUE index, and must not add a second
    // event either — otherwise "interest" drifts towards "clicks".
    const lead = await env.DB.prepare(
      "INSERT OR IGNORE INTO leads (email, feature, day, path, name) VALUES (?, ?, date('now'), ?, ?)"
    ).bind(email, feature, path, name || null).run();

    const inserted = lead && lead.meta && lead.meta.changes ? lead.meta.changes : 0;
    if (inserted > 0) {
      await env.DB.prepare(
        "INSERT INTO events (day, kind, path, name, culture) VALUES (date('now'), 'interest_submit', ?, ?, ?)"
      ).bind(path, name || null, feature).run();
    }
  } catch (e) {
    return new Response(null, { status: 204 });
  }

  return new Response(null, { status: 204 });
}

export async function onRequest({ request }) {
  return new Response("POST only", { status: 405, headers: { allow: "POST" } });
}
