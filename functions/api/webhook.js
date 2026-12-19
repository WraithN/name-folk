/* POST /api/webhook — Waffo Pancake payment notifications.
 *
 * The raw body is verified before JSON parsing. The signed order reference
 * (orderMerchantExternalId) is our purchase id and is inherited by refund
 * events; metadata and provider order id are fallbacks. Credit grants and
 * refund revocations are idempotent through primary keys and a partial unique
 * index, so repeated deliveries cannot grant or revoke twice.
 */

import { amountsEqual, canonicalAmount, verifyWebhook } from "../../lib/waffo.js";

function json(body, status) {
  return new Response(JSON.stringify(body), {
    status,
    headers: { "content-type": "application/json; charset=utf-8", "cache-control": "no-store" },
  });
}

async function rawEventId(raw, event) {
  const supplied = String(event.id || "").trim().slice(0, 160);
  if (supplied) return supplied;
  const digest = await crypto.subtle.digest("SHA-256", new TextEncoder().encode(raw));
  return "raw-" + Array.from(new Uint8Array(digest))
    .map((b) => b.toString(16).padStart(2, "0")).join("");
}

export async function onRequestPost({ request, env }) {
  const raw = await request.text();
  if (new TextEncoder().encode(raw).length > 100000) {
    return json({ ok: false, error: "too_large" }, 413);
  }

  const verified = await verifyWebhook(env, request, raw);
  if (!verified.ok) return json({ ok: false, error: "invalid_signature" }, 401);

  const event = verified.event;
  if (event.type !== "order.completed" && event.type !== "refund.succeeded") {
    return json({ received: true, ignored: true }, 200);
  }
  if (!env.DB) return json({ ok: false, error: "database_unavailable" }, 503);

  let purchaseId = event.externalId
    || String(event.metadata.purchaseId || "").slice(0, 80);
  try {
    let order;
    const signedPurchaseId = purchaseId;
    const metadataPurchaseId = String(event.metadata.purchaseId || "").slice(0, 80);
    if (metadataPurchaseId && signedPurchaseId && metadataPurchaseId !== signedPurchaseId) {
      return json({ ok: false, error: "order_mismatch" }, 400);
    }
    if (purchaseId) {
      order = await env.DB.prepare(
        "SELECT purchase_id, code_hash, tool, credits, product_id, currency, status, " +
        "provider_order_id, charged_amount " +
        "FROM ai_orders WHERE purchase_id = ?"
      ).bind(purchaseId).first();
    }
    if (!order && event.orderId) {
      // Older sessions or unusual refund payloads may omit both the merchant
      // reference and metadata. The completed notification stored Waffo's id.
      order = await env.DB.prepare(
        "SELECT purchase_id, code_hash, tool, credits, product_id, currency, status, " +
        "provider_order_id, charged_amount " +
        "FROM ai_orders WHERE provider_order_id = ?"
      ).bind(event.orderId).first();
    }
    if (!order) return json({ ok: false, error: "unknown_order" }, 400);
    if (signedPurchaseId && signedPurchaseId !== order.purchase_id) {
      return json({ ok: false, error: "order_mismatch" }, 400);
    }
    purchaseId = order.purchase_id;

    // The local order is authoritative for code/credits. Reject an inconsistent
    // signed payload rather than granting a different pack's amount.
    if (event.metadata.tool && String(event.metadata.tool) !== order.tool) {
      return json({ ok: false, error: "order_mismatch" }, 400);
    }
    if (event.metadata.credits !== undefined && event.metadata.credits !== null
      && String(event.metadata.credits) !== String(order.credits)) {
      return json({ ok: false, error: "order_mismatch" }, 400);
    }
    if (event.metadata.productId !== undefined && event.metadata.productId !== null
      && String(event.metadata.productId) !== String(order.product_id)) {
      return json({ ok: false, error: "order_mismatch" }, 400);
    }
    if (event.productId && event.productId !== String(order.product_id)) {
      return json({ ok: false, error: "order_mismatch" }, 400);
    }
    if (event.currency && order.currency && event.currency !== order.currency) {
      return json({ ok: false, error: "order_mismatch" }, 400);
    }
    if (order.provider_order_id && event.orderId
      && order.provider_order_id !== event.orderId) {
      return json({ ok: false, error: "order_mismatch" }, 400);
    }

    const day = new Date().toISOString().slice(0, 10);
    const providerOrderId = event.orderId || null;
    const chargedAmount = event.chargedAmount || null;

    // A refund can theoretically arrive before order.completed. Ensure the
    // purchase exists first; the ledger primary key makes this safe in either
    // order and under redelivery.
    await env.DB.prepare(
      "INSERT OR IGNORE INTO ai_credit_ledger " +
      "(purchase_id, code_hash, tool, credits, created_day) VALUES (?, ?, ?, ?, ?)"
    ).bind(purchaseId, order.code_hash, order.tool, order.credits, day).run();

    if (event.type === "order.completed") {
      if (order.status !== "refunded") {
        await env.DB.prepare(
          "UPDATE ai_orders SET status = 'paid', " +
          "provider_order_id = COALESCE(?, provider_order_id), " +
          "charged_amount = COALESCE(?, charged_amount), updated_day = ? " +
          "WHERE purchase_id = ? AND status != 'refunded'"
        ).bind(providerOrderId, chargedAmount, day, purchaseId).run();
      }
      return json({ received: true }, 200);
    }

    const refundedAmount = event.refundedAmount || "";
    const originalAmount = event.originalAmount || order.charged_amount || "";
    const knownAmounts = !!canonicalAmount(refundedAmount)
      && !!canonicalAmount(originalAmount);
    const fullRefund = knownAmounts && amountsEqual(refundedAmount, originalAmount);
    // Waffo does not report the cumulative refunded total. Every partial
    // refund therefore stays for review; two partials must not be guessed to
    // equal a full refund and do not automatically revoke the lot.
    const needsReview = !fullRefund;
    const eventId = await rawEventId(raw, event);

    await env.DB.prepare(
      "INSERT OR IGNORE INTO ai_order_refunds " +
      "(event_id, purchase_id, code_hash, tool, refunded_amount, original_amount, " +
      "revoke_remaining, needs_review, created_day) " +
      "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)"
    ).bind(
      eventId, purchaseId, order.code_hash, order.tool,
      refundedAmount || null, originalAmount || null,
      fullRefund ? 1 : 0, needsReview ? 1 : 0, day
    ).run();

    await env.DB.prepare(
      "UPDATE ai_orders SET " +
      "status = CASE WHEN status = 'refunded' THEN 'refunded' ELSE ? END, " +
      "provider_order_id = COALESCE(?, provider_order_id), " +
      "charged_amount = COALESCE(?, charged_amount), updated_day = ? " +
      "WHERE purchase_id = ?"
    ).bind(fullRefund ? "refunded" : "paid", providerOrderId,
      chargedAmount, day, purchaseId).run();

    return json({ received: true }, 200);
  } catch (e) {
    // A 5xx makes Waffo retry; ledger/event primary keys keep retries safe.
    return json({ ok: false, error: "webhook_processing_failed" }, 503);
  }
}

export async function onRequest() {
  return new Response("POST only", { status: 405, headers: { allow: "POST" } });
}
