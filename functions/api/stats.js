/* GET /api/stats?token=… — demand, as counts plus the addresses behind it.
 *
 * Gated by STATS_TOKEN. When the variable is absent the route answers 501
 * rather than exposing addresses to anyone who guesses the path.
 *
 * Two questions it answers:
 *   rows  — how many page views produced a name, and how many of those asked
 *           for a feature (the only funnel that exists before anything is sold)
 *   leads — who asked, for what, on which day, so the list can be mailed when
 *           a feature actually ships
 */

export async function onRequestGet({ request, env }) {
  const token = new URL(request.url).searchParams.get("token") || "";
  if (!env.STATS_TOKEN || token !== env.STATS_TOKEN) {
    return new Response("forbidden", { status: 403 });
  }
  if (!env.DB) return new Response("no database bound", { status: 501 });

  const [events, byFeature, leads] = await env.DB.batch([
    env.DB.prepare(
      "SELECT day, kind, COUNT(*) AS n FROM events GROUP BY day, kind ORDER BY day DESC, kind"
    ),
    env.DB.prepare(
      "SELECT feature, COUNT(*) AS n FROM leads GROUP BY feature ORDER BY n DESC"
    ),
    env.DB.prepare(
      "SELECT email, feature, day FROM leads ORDER BY day DESC, email LIMIT 500"
    ),
  ]);

  return Response.json({
    ok: true,
    rows: events.results || [],
    features: byFeature.results || [],
    leads: leads.results || []
  }, { headers: { "cache-control": "no-store" } });
}

export async function onRequest({ request }) {
  return new Response("GET only", { status: 405, headers: { allow: "GET" } });
}
