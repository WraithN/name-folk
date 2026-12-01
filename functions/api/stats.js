/* GET /api/stats?token=… — the funnel, as aggregates.
 *
 * Gated by STATS_TOKEN (set in the Pages project). When the variable is absent,
 * the route answers 501 rather than exposing counts to anyone who guesses the
 * path. There is no dashboard here on purpose: the numbers are four rows, and
 * SQL in the D1 console is a better tool than a UI we would have to maintain.
 */

export async function onRequestGet({ request, env }) {
  const token = new URL(request.url).searchParams.get("token") || "";
  if (!env.STATS_TOKEN || token !== env.STATS_TOKEN) {
    return new Response("forbidden", { status: 403 });
  }
  if (!env.DB) return new Response("no database bound", { status: 501 });

  const { results } = await env.DB.prepare(
    "SELECT day, kind, COUNT(*) AS n FROM events GROUP BY day, kind ORDER BY day DESC, kind"
  ).all();

  return Response.json({ ok: true, rows: results }, {
    headers: { "cache-control": "no-store" }
  });
}

export async function onRequest({ request }) {
  return new Response("GET only", { status: 405, headers: { allow: "GET" } });
}
