/* POST /api/event — the only endpoint on this site.
 *
 * It exists to answer one question: of the people who see a name, how many ask
 * about a review, and how many pay. Three counters and nothing else.
 *
 * Stored per event: the kind, the page path, the generated name (when there is
 * one), the culture. Not stored: IP, user agent, referrer, cookie, session, or
 * any identifier that could join two visits into one person. The name is drawn
 * from our own library, not typed by the visitor.
 *
 * The endpoint never fails loudly: counting is best-effort, and a broken counter
 * must not break the page that sent it.
 */

const KINDS = new Set(["generate", "review_click", "review_waitlist", "paid"]);

function clean(value, max) {
  if (typeof value !== "string") return "";
  return value.slice(0, max).replace(/[\u0000-\u001f\u007f<>]/g, "");
}

export async function onRequestPost({ request, env }) {
  const url = new URL(request.url);

  // Same-origin only. No CORS headers are emitted, and a browser will not let
  // another site's page send a JSON content-type across origins anyway; the
  // Origin check is the second belt on the same trousers.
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
  if (!body || typeof body.k !== "string" || !KINDS.has(body.k)) {
    return new Response(null, { status: 400 });
  }

  const path = clean(body.p, 64) || "/";
  const name = clean(body.n, 24);
  const culture = clean(body.c, 8);

  // No D1 binding yet (fresh project, local dev, or a deliberate opt-out):
  // accept and drop. The site must work before the schema exists.
  if (!env.DB) return new Response(null, { status: 204 });

  try {
    await env.DB.prepare(
      "INSERT INTO events (day, kind, path, name, culture) VALUES (date('now'), ?, ?, ?, ?)"
    )
      .bind(body.k, path, name || null, culture || null)
      .run();
  } catch (e) {
    return new Response(null, { status: 204 });
  }

  return new Response(null, { status: 204 });
}

export async function onRequest({ request }) {
  return new Response("POST only", { status: 405, headers: { allow: "POST" } });
}
