/* POST /api/entitlements — look up paid balances for one anonymous code. */

import { hashAccessCode, normalizeAccessCode } from "../../lib/access-code.js";

function json(body, status) {
  return new Response(JSON.stringify(body), {
    status,
    headers: { "content-type": "application/json; charset=utf-8", "cache-control": "no-store" },
  });
}

export async function onRequestPost({ request, env }) {
  const url = new URL(request.url);
  const origin = request.headers.get("origin");
  if (origin) {
    try {
      if (new URL(origin).origin !== url.origin) return new Response(null, { status: 403 });
    } catch (e) {
      return new Response(null, { status: 403 });
    }
  }

  const raw = await request.text();
  if (raw.length > 4096) return json({ ok: false, error: "too_large" }, 413);
  let body;
  try { body = JSON.parse(raw); } catch (e) {
    return json({ ok: false, error: "bad_request" }, 400);
  }
  const code = normalizeAccessCode(body && body.code);
  if (!code) return json({ ok: false, error: "bad_access_code" }, 400);
  if (!env.DB) return json({ ok: false, error: "unavailable" }, 503);

  const codeHash = await hashAccessCode(code);
  try {
    const rows = await env.DB.prepare(
      "SELECT tool, credits FROM ai_entitlements WHERE code_hash = ?"
    ).bind(codeHash).all();
    const balances = { name: 0, review: 0 };
    for (const row of rows.results || []) {
      if (row.tool === "name" || row.tool === "review") balances[row.tool] = row.credits;
    }
    return json({ ok: true, credits: balances }, 200);
  } catch (e) {
    return json({ ok: false, error: "unavailable" }, 503);
  }
}

export async function onRequest() {
  return new Response("POST only", { status: 405, headers: { allow: "POST" } });
}
