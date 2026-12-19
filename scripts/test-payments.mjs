/* Tests for anonymous access codes, D1 credit accounting and Waffo webhooks.
 *
 *   node --test scripts/test-payments.mjs
 *
 * Current Node 22.x/24 supplies node:sqlite without extra flags; early 22.x
 * releases may require --experimental-sqlite. The real migration, triggers,
 * partial unique index and SQL statements run against in-memory SQLite.
 * The D1 adapter below implements the small prepare/bind/first/all/run surface
 * used by the Functions. No network, Waffo credentials or AI key are needed.
 */

import test from "node:test";
import assert from "node:assert/strict";
import { readFile } from "node:fs/promises";
import { fileURLToPath } from "node:url";
import { dirname, join } from "node:path";
import {
  generateKeyPairSync,
  createSign,
  createVerify,
  createHash,
} from "node:crypto";

import {
  normalizeAccessCode,
  hashAccessCode,
  createAccessCode,
} from "../lib/access-code.js";
import { rateLimit, refundPaidCredit, FREE_PER_DAY } from "../lib/ai-rate-limit.js";
import {
  amountsEqual,
  canonicalAmount,
  createCheckoutSession,
  packFor,
} from "../lib/waffo.js";
import { onRequestGet as checkoutGet, onRequestPost as checkoutPost } from "../functions/api/checkout.js";
import { onRequestPost as entitlementsPost } from "../functions/api/entitlements.js";
import { onRequestPost as webhookPost } from "../functions/api/webhook.js";
import { onRequestPost as reviewPost } from "../functions/api/review.js";
import { onRequestPost as namePost } from "../functions/api/name.js";

let DatabaseSync = null;
try {
  ({ DatabaseSync } = await import("node:sqlite"));
} catch (e) {
  // Node 20 has no built-in SQLite. The non-DB tests still run; DB-backed tests
  // are skipped with an explicit reason instead of pretending to pass.
}

const HERE = dirname(fileURLToPath(import.meta.url));
const ROOT = join(HERE, "..");
const ORIGIN = "https://namefolk.app";
const CODE_A = "NF-ABCD-EF01-2345-6789-ABCD-EF01-2345-6789";
const CODE_B = "NF-1111-2222-3333-4444-5555-6666-7777-8888";

const { privateKey: waffoPrivateKey, publicKey: waffoPublicKey } = generateKeyPairSync("rsa", {
  modulusLength: 2048,
});
const PUBLIC_PEM = waffoPublicKey.export({ type: "spki", format: "pem" });
const PRIVATE_PEM = waffoPrivateKey.export({ type: "pkcs8", format: "pem" });

const library = JSON.parse(await readFile(
  join(ROOT, "site", "assets", "data", "library.json"), "utf8"
));

class MemoryD1 {
  constructor() {
    this.db = new DatabaseSync(":memory:");
    this.db.exec("PRAGMA foreign_keys = ON");
    this.db.exec(readFileSync(join(ROOT, "db", "d1-003-ai-calls.sql"), "utf8"));
    this.db.exec(readFileSync(join(ROOT, "db", "d1-004-ai-packs.sql"), "utf8"));
  }

  prepare(sql) {
    const statement = this.db.prepare(sql);
    const normalize = (values) => values.map((v) => (v === undefined ? null : v));
    const api = {
      bind(...params) {
        const bound = normalize(params);
        return {
          first: async () => statement.get(...bound),
          all: async () => ({ results: statement.all(...bound) }),
          run: async () => {
            const info = statement.run(...bound);
            return {
              success: true,
              meta: {
                changes: Number(info.changes),
                last_row_id: Number(info.lastInsertRowid || 0),
              },
            };
          },
        };
      },
      first: async () => statement.get(),
      all: async () => ({ results: statement.all() }),
      run: async () => {
        const info = statement.run();
        return { success: true, meta: { changes: Number(info.changes) } };
      },
    };
    return api;
  }

  first(sql, ...params) {
    return this.db.prepare(sql).get(...params);
  }

  all(sql, ...params) {
    return this.db.prepare(sql).all(...params);
  }
}

// node:sqlite's DatabaseSync.exec is synchronous; read once at module load so
// the adapter constructor stays small.
import { readFileSync } from "node:fs";

function makeDB() {
  return new MemoryD1();
}

// Pure code/money tests still run on Node 20; real migration tests need the
// built-in SQLite module. Early Node 22 releases may also require
// --experimental-sqlite; use a current Node 22.x/24 for the full suite.
function dbTest(name, fn) {
  return test(name, {
    skip: DatabaseSync ? false : "requires Node 22.5+ node:sqlite (use current Node 22.x/24)",
  }, fn);
}

function envFor(db, overrides = {}) {
  return {
    DB: db,
    AI_SALT: "test-salt",
    WAFFO_STORE_SLUG: "namefolk-test",
    WAFFO_STORE_ID: "STO_namefolk_test",
    WAFFO_ENVIRONMENT: "test",
    WAFFO_WEBHOOK_PUBLIC_KEY_TEST: PUBLIC_PEM,
    WAFFO_REVIEW_PRODUCT_ID: "PROD_review_pack",
    WAFFO_REVIEW_CREDITS: "3",
    WAFFO_REVIEW_PRICE_LABEL: "$9",
    WAFFO_NAME_PRODUCT_ID: "PROD_name_pack",
    WAFFO_NAME_CREDITS: "2",
    WAFFO_NAME_PRICE_LABEL: "$6",
    WAFFO_CURRENCY: "USD",
    OPENAI_API_KEY: "test-ai-key",
    ASSETS: {
      fetch: async () => new Response(JSON.stringify(library), {
        status: 200, headers: { "content-type": "application/json" },
      }),
    },
    ...overrides,
  };
}

function request(path, { method = "POST", body, headers = {}, origin = ORIGIN } = {}) {
  const h = { ...headers };
  if (body !== undefined) h["content-type"] = "application/json";
  if (origin !== null) h.origin = origin;
  return new Request(ORIGIN + path, {
    method,
    headers: h,
    body: body === undefined ? undefined : (typeof body === "string" ? body : JSON.stringify(body)),
  });
}

async function jsonResponse(res) {
  const text = await res.text();
  let data = null;
  try { data = JSON.parse(text); } catch (e) { /* non-JSON response */ }
  return { status: res.status, data, text };
}

async function createOrder(db, opts = {}) {
  const code = opts.code || CODE_A;
  const tool = opts.tool || "review";
  const credits = opts.credits || (tool === "review" ? 3 : 2);
  const purchaseId = opts.purchaseId || crypto.randomUUID();
  const codeHash = await hashAccessCode(code);
  const day = "2026-12-19";
  await db.prepare(
    "INSERT INTO ai_orders (purchase_id, code_hash, tool, credits, product_id, currency, status, created_day) " +
    "VALUES (?, ?, ?, ?, ?, 'USD', ?, ?)"
  ).bind(
    purchaseId, codeHash, tool, credits,
    opts.productId || "PROD_" + tool, opts.status || "pending", day
  ).run();
  return { purchaseId, codeHash, tool, credits };
}

async function grantOrder(db, order, day = "2026-12-19") {
  await db.prepare(
    "INSERT INTO ai_credit_ledger (purchase_id, code_hash, tool, credits, created_day) " +
    "VALUES (?, ?, ?, ?, ?)"
  ).bind(order.purchaseId, order.codeHash, order.tool, order.credits, day).run();
  await db.prepare(
    "UPDATE ai_orders SET status = 'paid', provider_order_id = ? WHERE purchase_id = ?"
  ).bind("ORD_" + order.purchaseId, order.purchaseId).run();
}

function signedWebhook(env, event, opts = {}) {
  const raw = opts.raw || JSON.stringify(event);
  const timestamp = opts.timestamp || Date.now();
  const signature = createSign("RSA-SHA256")
    .update(`${timestamp}.${raw}`).sign(waffoPrivateKey, "base64");
  return request("/api/webhook", {
    body: raw,
    headers: {
      "x-waffo-signature": `t=${timestamp},v1=${signature}`,
      "x-waffo-event": opts.headerEvent === undefined ? event.eventType : opts.headerEvent,
    },
  });
}

function waffoEvent(type, opts = {}) {
  const eventId = opts.eventId || ("EVT_" + crypto.randomUUID());
  const data = {
    orderId: opts.orderId === undefined
      ? (opts.purchaseId ? "ORD_" + opts.purchaseId : "ORD_1")
      : opts.orderId,
    orderMetadata: opts.metadata === undefined ? {} : opts.metadata,
    orderMerchantExternalId: opts.externalId === undefined
      ? (opts.purchaseId || "") : opts.externalId,
    currency: opts.currency || "USD",
    storeId: undefined,
  };
  if (opts.productId !== undefined) data.productId = opts.productId;
  if (opts.chargedAmount !== undefined) data.chargedAmount = opts.chargedAmount;
  if (opts.amount !== undefined) data.amount = opts.amount;
  if (opts.refundedAmount !== undefined) data.refundedAmount = opts.refundedAmount;
  if (opts.originalChargedAmount !== undefined) {
    data.originalChargedAmount = opts.originalChargedAmount;
  }
  if (opts.originalPayment !== undefined) data.originalPayment = opts.originalPayment;
  return {
    id: eventId,
    eventId,
    eventType: type,
    mode: opts.mode || "test",
    storeId: opts.storeId || "STO_namefolk_test",
    data,
  };
}

async function postEvent(env, event, opts = {}) {
  return jsonResponse(await webhookPost({
    request: signedWebhook(env, event, opts), env,
  }));
}

async function balance(db, codeHash, tool = "review") {
  const row = db.first(
    "SELECT credits FROM ai_entitlements WHERE code_hash = ? AND tool = ?",
    codeHash, tool
  );
  return row ? Number(row.credits) : 0;
}

// --------------------------------------------------------------------------

test("access codes are normalised, high entropy and only hashed server-side", async () => {
  const spaced = CODE_A.replace(/-/g, " ");
  assert.equal(normalizeAccessCode(spaced.toLowerCase()), CODE_A);
  assert.equal(normalizeAccessCode("NF-TOO-SHORT"), "");
  const hash = await hashAccessCode(CODE_A);
  assert.match(hash, /^[a-f0-9]{64}$/);
  assert.equal(hash.includes(CODE_A), false);
  assert.notEqual(hash, await hashAccessCode(CODE_B));
  const generated = await createAccessCode();
  assert.equal(normalizeAccessCode(generated), generated);
  assert.notEqual(generated, await createAccessCode());
  assert.equal(await hashAccessCode("not-a-code"), "");
});

test("money comparison does not use floating point or accept malformed values", () => {
  assert.equal(canonicalAmount("29.00"), "29");
  assert.equal(amountsEqual("29.00", "29"), true);
  assert.equal(amountsEqual("0.10", "0.1"), true);
  assert.equal(amountsEqual("10.00", "29.00"), false);
  assert.equal(amountsEqual("", "0"), false);
  assert.equal(amountsEqual("1e2", "100"), false);
});

dbTest("public pack availability requires D1, store and webhook verification key", async () => {
  const db = makeDB();
  const unavailable = await jsonResponse(await checkoutGet({
    env: envFor(db, { WAFFO_WEBHOOK_PUBLIC_KEY_TEST: "" }),
  }));
  assert.equal(unavailable.status, 200);
  assert.equal(unavailable.data.packs.review, null);
  assert.equal(unavailable.data.packs.name, null);

  const available = await jsonResponse(await checkoutGet({ env: envFor(db) }));
  assert.equal(available.data.free.review, FREE_PER_DAY.review);
  assert.equal(available.data.free.name, FREE_PER_DAY.name);
  assert.deepEqual(available.data.packs.review, {
    tool: "review", credits: 3, priceLabel: "$9", currency: "USD",
  });
  assert.equal("productId" in available.data.packs.review, false);
});

dbTest("checkout creates a pending local order and never sends the code to Waffo", async () => {
  const db = makeDB();
  const env = envFor(db);
  let sent = null;
  let calls = 0;
  let completionStatus = 0;
  const realFetch = globalThis.fetch;
  globalThis.fetch = async (url, init) => {
    calls += 1;
    sent = { url: String(url), init };
    if (calls === 2) {
      // Simulate Waffo completing payment before a failed/lost create-session
      // response reaches checkout's local error handler.
      const purchaseId = JSON.parse(init.body).orderMerchantExternalId;
      const delivered = await postEvent(env, waffoEvent("order.completed", {
        purchaseId, metadata: {}, chargedAmount: "9.00",
      }));
      completionStatus = delivered.status;
      return new Response("upstream error", { status: 500 });
    }
    return new Response(JSON.stringify({ data: { checkoutUrl: "https://checkout.waffo.ai/cs_test" } }), {
      status: 200, headers: { "content-type": "application/json" },
    });
  };
  try {
    const res = await jsonResponse(await checkoutPost({
      request: request("/api/checkout", { body: { tool: "review", code: CODE_A } }), env,
    }));
    assert.equal(res.status, 200);
    assert.match(res.data.purchaseId, /^[0-9a-f-]{36}$/);
    assert.equal(res.data.checkoutUrl, "https://checkout.waffo.ai/cs_test");

    const row = db.first("SELECT * FROM ai_orders WHERE purchase_id = ?", res.data.purchaseId);
    assert.equal(row.status, "pending");
    assert.equal(row.credits, 3);
    assert.equal(row.currency, "USD");
    assert.equal(row.code_hash, await hashAccessCode(CODE_A));

    const bodyText = sent.init.body;
    assert.equal(bodyText.includes(CODE_A), false);
    assert.equal(sent.url, "https://api.waffo.ai/v1/actions/checkout/create-session");
    const body = JSON.parse(bodyText);
    assert.equal(body.orderMerchantExternalId, res.data.purchaseId);
    assert.equal(body.metadata.purchaseId, res.data.purchaseId);
    assert.equal(body.metadata.productId, "PROD_review_pack");
    assert.equal(body.metadata.tool, "review");
    assert.equal(sent.init.headers["x-idempotency-key"], res.data.purchaseId);

    const race = await jsonResponse(await checkoutPost({
      request: request("/api/checkout", { body: { tool: "review", code: CODE_A } }), env,
    }));
    assert.equal(race.status, 502);
    assert.equal(completionStatus, 200);
    const raceOrder = db.first("SELECT status FROM ai_orders WHERE purchase_id != ?", res.data.purchaseId);

    assert.equal(raceOrder.status, "paid", "checkout error must not overwrite a completed webhook");
    assert.equal(await balance(db, await hashAccessCode(CODE_A)), 3);
  } finally {
    globalThis.fetch = realFetch;
  }
});

dbTest("checkout rejects bad codes and cross-origin browser posts", async () => {
  const db = makeDB();
  const env = envFor(db);
  const bad = await jsonResponse(await checkoutPost({
    request: request("/api/checkout", { body: { tool: "review", code: "NF-NOPE" } }), env,
  }));
  assert.equal(bad.status, 400);
  const cross = await checkoutPost({
    request: request("/api/checkout", {
      body: { tool: "review", code: CODE_A }, origin: "https://evil.example",
    }), env,
  });
  assert.equal(cross.status, 403);
});

dbTest("entitlements returns both tool balances without echoing the code", async () => {
  const db = makeDB();
  const env = envFor(db);
  const order = await createOrder(db, { tool: "name", credits: 2 });
  await grantOrder(db, order);
  const res = await jsonResponse(await entitlementsPost({
    request: request("/api/entitlements", { body: { code: CODE_A } }), env,
  }));
  assert.equal(res.status, 200);
  assert.deepEqual(res.data.credits, { name: 2, review: 0 });
  assert.equal(res.text.includes(CODE_A), false);
  const cross = await entitlementsPost({
    request: request("/api/entitlements", {
      body: { code: CODE_A }, origin: "https://evil.example",
    }), env,
  });
  assert.equal(cross.status, 403);
});

dbTest("signed order.completed grants once even without metadata and on replay", async () => {
  const db = makeDB();
  const env = envFor(db);
  const order = await createOrder(db);
  // A lost checkout response can mark the local attempt failed after Waffo
  // actually created the session. A later signed completion must still grant.
  await db.prepare("UPDATE ai_orders SET status = 'failed' WHERE purchase_id = ?")
    .bind(order.purchaseId).run();
  const event = waffoEvent("order.completed", {
    purchaseId: order.purchaseId,
    externalId: "", // metadata absent too: provider order id is not known yet,
    orderId: "ORD_completed_1", // so this first event intentionally has no local ref.
    metadata: {},
  });
  // Without either purchase reference the endpoint cannot attribute the order.
  const unknown = await postEvent(env, event);
  assert.equal(unknown.status, 400);

  const attributable = waffoEvent("order.completed", {
    purchaseId: order.purchaseId,
    metadata: {},
    orderId: "ORD_completed_1",
    chargedAmount: "30.00",
  });
  const first = await postEvent(env, attributable);
  assert.equal(first.status, 200, JSON.stringify(first.data));
  const replay = await postEvent(env, attributable);
  assert.equal(replay.status, 200);
  assert.equal(await balance(db, order.codeHash), 3);
  assert.equal(db.first("SELECT COUNT(*) AS n FROM ai_credit_ledger").n, 1);
  assert.equal(db.first("SELECT status, provider_order_id, charged_amount FROM ai_orders").status, "paid");
  assert.equal(db.first("SELECT provider_order_id FROM ai_orders").provider_order_id, "ORD_completed_1");
  assert.equal(db.first("SELECT charged_amount FROM ai_orders").charged_amount, "30.00");
});

dbTest("full refund uses inherited external id or provider order id and only revokes that lot", async () => {
  const db = makeDB();
  const env = envFor(db);
  const first = await createOrder(db, { credits: 3 });
  await grantOrder(db, first);
  const second = await createOrder(db, { code: CODE_A, tool: "review", credits: 2 });
  await grantOrder(db, second);

  // Consume one from the oldest (first) lot before the second purchase exists.
  const day = new Date().toISOString().slice(0, 10);
  const ip = "203.0.113.240";
  const req = request("/api/review", {
    headers: { "cf-connecting-ip": ip, "x-ai-code": CODE_A },
    body: {},
  });
  for (let i = 0; i < 4; i++) {
    await rateLimit(env, req, day, { tool: "review", freeLimit: 3, accessCode: CODE_A });
  }
  // Denied retries without a code must not keep incrementing the row and
  // inflating the site-wide breaker.
  const retryReq = request("/api/review", {
    headers: { "cf-connecting-ip": ip }, body: {},
  });
  for (let i = 0; i < 10; i++) {
    await rateLimit(env, retryReq, day, { tool: "review", freeLimit: 3, accessCode: "" });
  }
  assert.equal(db.first("SELECT n FROM ai_calls WHERE day = ?", day).n, 4);
  assert.equal(await balance(db, first.codeHash), 4); // 2 left in first + 2 in second

  // The refund has neither metadata nor the merchant external id. It must find
  // the order through the provider_order_id stored by order.completed.
  const refund = waffoEvent("refund.succeeded", {
    eventId: "REF_full_1",
    externalId: "",
    metadata: {},
    orderId: "ORD_" + first.purchaseId,
    refundedAmount: "30.00",
    originalChargedAmount: "30.00",
  });
  const result = await postEvent(env, refund);
  assert.equal(result.status, 200, JSON.stringify(result.data));
  assert.equal(await balance(db, first.codeHash), 2,
    JSON.stringify({ lots: db.all("SELECT purchase_id, granted_credits, remaining_credits, revoked FROM ai_credit_lots"),
      ledger: db.all("SELECT request_id, purchase_id FROM ai_credit_consumption"),
      refunds: db.all("SELECT request_id, purchase_id FROM ai_credit_refunds") }));
  assert.equal(db.first("SELECT remaining_credits, revoked FROM ai_credit_lots WHERE purchase_id = ?",
    first.purchaseId).remaining_credits, 0);
  assert.equal(db.first("SELECT remaining_credits, revoked FROM ai_credit_lots WHERE purchase_id = ?",
    second.purchaseId).remaining_credits, 2);
  assert.equal(db.first("SELECT status FROM ai_orders WHERE purchase_id = ?", first.purchaseId).status,
    "refunded");

  const replay = await postEvent(env, refund);
  assert.equal(replay.status, 200);
  assert.equal(await balance(db, first.codeHash), 2);
  assert.equal(db.first("SELECT COUNT(*) AS n FROM ai_order_refunds").n, 1);
});

dbTest("partial and amount-unknown refunds are recorded without guessed revocation", async () => {
  const db = makeDB();
  const env = envFor(db);
  const partialOrder = await createOrder(db, { purchaseId: "order_partial" });
  await grantOrder(db, partialOrder);
  const partial = await postEvent(env, waffoEvent("refund.succeeded", {
    eventId: "REF_partial_1", purchaseId: partialOrder.purchaseId,
    refundedAmount: "10.00", originalChargedAmount: "30.00",
  }));
  assert.equal(partial.status, 200);
  assert.equal(await balance(db, partialOrder.codeHash), 3);
  assert.equal(db.first("SELECT revoke_remaining, needs_review FROM ai_order_refunds").revoke_remaining, 0);
  assert.equal(db.first("SELECT needs_review FROM ai_order_refunds").needs_review, 1);
  assert.equal(db.first("SELECT status FROM ai_orders WHERE purchase_id = ?", partialOrder.purchaseId).status,
    "paid");

  // A second partial is not evidence that the two amounts add up to a full
  // refund: Waffo sends this event's amount, not a cumulative refunded total.
  const secondPartial = await postEvent(env, waffoEvent("refund.succeeded", {
    eventId: "REF_partial_2", purchaseId: partialOrder.purchaseId,
    refundedAmount: "20.00", originalChargedAmount: "30.00",
  }));
  assert.equal(secondPartial.status, 200, JSON.stringify(secondPartial.data));
  assert.equal(await balance(db, partialOrder.codeHash), 3);
  assert.equal(db.first("SELECT remaining_credits, revoked FROM ai_credit_lots WHERE purchase_id = ?",
    partialOrder.purchaseId).remaining_credits, 3);
  assert.equal(db.first("SELECT COUNT(*) AS n FROM ai_order_refunds WHERE purchase_id = ? AND needs_review = 1",
    partialOrder.purchaseId).n, 2);

  const misleadingOriginal = await postEvent(env, waffoEvent("refund.succeeded", {
    eventId: "REF_partial_original_payment", purchaseId: partialOrder.purchaseId,
    refundedAmount: "10.00", originalChargedAmount: "",
    originalPayment: { total: "10.00" },
  }));
  assert.equal(misleadingOriginal.status, 200, JSON.stringify(misleadingOriginal.data));
  assert.equal(await balance(db, partialOrder.codeHash), 3);
  assert.equal(db.first("SELECT revoke_remaining FROM ai_order_refunds WHERE event_id = ?",
    "REF_partial_original_payment").revoke_remaining, 0,
  "originalPayment.total must not stand in for originalChargedAmount");

  const unknownOrder = await createOrder(db, { purchaseId: "order_unknown" });
  await grantOrder(db, unknownOrder);
  const unknown = await postEvent(env, waffoEvent("refund.succeeded", {
    eventId: "REF_unknown_1", purchaseId: unknownOrder.purchaseId,
    refundedAmount: "", originalChargedAmount: "",
  }));
  assert.equal(unknown.status, 200);
  assert.equal(await balance(db, unknownOrder.codeHash), 6);
  assert.equal(db.first("SELECT needs_review FROM ai_order_refunds WHERE purchase_id = ?",
    unknownOrder.purchaseId).needs_review, 1);
});

dbTest("webhooks reject bad signatures, wrong mode/store and event-header substitution", async () => {
  const db = makeDB();
  const env = envFor(db);
  const order = await createOrder(db);
  const event = waffoEvent("order.completed", { purchaseId: order.purchaseId });

  const bad = await jsonResponse(await webhookPost({
    request: request("/api/webhook", {
      body: JSON.stringify(event),
      headers: { "x-waffo-signature": "t=" + Date.now() + ",v1=bm90LXNpZ25lZA==" },
    }), env,
  }));
  assert.equal(bad.status, 401);

  const wrongMode = await postEvent(env, waffoEvent("order.completed", {
    purchaseId: order.purchaseId, mode: "prod",
  }));
  assert.equal(wrongMode.status, 401);

  const wrongStore = await postEvent(env, waffoEvent("order.completed", {
    purchaseId: order.purchaseId, storeId: "STO_someone_else",
  }));
  assert.equal(wrongStore.status, 401);

  const mismatch = await postEvent(env, event, { headerEvent: "refund.succeeded" });
  assert.equal(mismatch.status, 401);

  const stale = await postEvent(env, event, { timestamp: Date.now() - 46 * 60 * 1000 });
  assert.equal(stale.status, 401);

  const wrongMetadata = await postEvent(env, waffoEvent("order.completed", {
    purchaseId: order.purchaseId,
    metadata: { productId: "PROD_some_other_pack" },
  }));
  assert.equal(wrongMetadata.status, 400);

  const wrongProduct = await postEvent(env, waffoEvent("order.completed", {
    purchaseId: order.purchaseId, productId: "PROD_some_other_pack", metadata: {},
  }));
  assert.equal(wrongProduct.status, 400);
  assert.equal(await balance(db, order.codeHash), 0);

  // An RSA signature normally ends in "="; parsing must retain its padding.
  const pkcs1Env = envFor(db, {
    WAFFO_WEBHOOK_PUBLIC_KEY_TEST: waffoPublicKey.export({ type: "pkcs1", format: "pem" }),
  });
  const accepted = await postEvent(pkcs1Env, event);
  assert.equal(accepted.status, 200, JSON.stringify(accepted.data));
  assert.equal(await balance(db, order.codeHash), 3);

  const wrongProviderOrder = await postEvent(env, waffoEvent("order.completed", {
    purchaseId: order.purchaseId, orderId: "ORD_different",
  }));
  assert.equal(wrongProviderOrder.status, 400);

  // An unknown merchant reference must not be silently ignored in favour of a
  // provider-order fallback that resolves to a different local purchase.
  const conflictingExternal = await postEvent(env, waffoEvent("order.completed", {
    externalId: "purchase_does_not_exist", metadata: {},
    orderId: "ORD_" + order.purchaseId,
  }));
  assert.equal(conflictingExternal.status, 400);
  assert.equal(await balance(db, order.codeHash), 3);
});

dbTest("D1 free buckets are separate and paid consumption/refund is atomic and idempotent", async () => {
  const db = makeDB();
  const env = envFor(db);
  const order = await createOrder(db, { credits: 2 });
  await grantOrder(db, order);
  const day = "2026-12-19";
  const ip = "203.0.113.241";
  const req = request("/api/review", {
    headers: { "cf-connecting-ip": ip, "x-ai-code": CODE_A }, body: {},
  });

  let last;
  for (let i = 0; i < 3; i++) {
    last = await rateLimit(env, req, day, { tool: "review", freeLimit: 3, accessCode: CODE_A });
    assert.equal(last.ok, true);
    assert.equal(last.quota.source, "free");
  }
  const paid1 = await rateLimit(env, req, day,
    { tool: "review", freeLimit: 3, accessCode: CODE_A });
  assert.equal(paid1.ok, true);
  assert.equal(paid1.quota.source, "paid");
  assert.equal(paid1.quota.paidRemaining, 1);
  assert.ok(paid1.charge.requestId);

  await refundPaidCredit(env, paid1, day);
  await refundPaidCredit(env, paid1, day);
  assert.equal(await balance(db, order.codeHash), 2);
  assert.equal(db.first("SELECT COUNT(*) AS n FROM ai_credit_refunds").n, 1);
  assert.equal(db.first("SELECT remaining_credits FROM ai_credit_lots").remaining_credits, 2);

  const paidAgain = await rateLimit(env, req, day,
    { tool: "review", freeLimit: 3, accessCode: CODE_A });
  assert.equal(paidAgain.ok, true);
  const paidLast = await rateLimit(env, req, day,
    { tool: "review", freeLimit: 3, accessCode: CODE_A });
  assert.equal(paidLast.ok, true);
  assert.equal(paidLast.quota.paidRemaining, 0);
  const denied = await rateLimit(env, req, day,
    { tool: "review", freeLimit: 3, accessCode: CODE_A });
  assert.equal(denied.ok, false);
  assert.equal(denied.quota.paidRemaining, 0);

  // The generator's free request is independent even from the same network.
  const nameReq = request("/api/name", { headers: { "cf-connecting-ip": ip }, body: {} });
  const name = await rateLimit(env, nameReq, day,
    { tool: "name", freeLimit: 1, accessCode: "" });
  assert.equal(name.ok, true);
  assert.equal(name.quota.freeLimit, 1);
});

dbTest("a failed review provider call restores the paid credit and returns quota", async () => {
  const db = makeDB();
  const env = envFor(db);
  const order = await createOrder(db, { credits: 3 });
  await grantOrder(db, order);
  const ip = "203.0.113.242";
  const day = new Date().toISOString().slice(0, 10);
  const limitReq = request("/api/review", {
    headers: { "cf-connecting-ip": ip, "x-ai-code": CODE_A }, body: {},
  });
  for (let i = 0; i < 3; i++) {
    await rateLimit(env, limitReq, day,
      { tool: "review", freeLimit: 3, accessCode: CODE_A });
  }

  const realFetch = globalThis.fetch;
  globalThis.fetch = async () => new Response("provider down", { status: 500 });
  try {
    const res = await jsonResponse(await reviewPost({
      request: request("/api/review", {
        headers: { "cf-connecting-ip": ip, "x-ai-code": CODE_A },
        body: {
          culture: "chinese", candidate: "李清和", use: "person",
          priorities: [], brief: "", reading: "", meaning: "",
        },
      }), env,
    }));
    assert.equal(res.status, 502);
    assert.equal(res.data.error, "upstream_error");
    assert.equal(res.data.quota.paidRemaining, 3);
    assert.equal(res.data.quota.refunded, true);
    assert.equal(await balance(db, order.codeHash), 3);
  } finally {
    globalThis.fetch = realFetch;
  }
});

dbTest("a failed generator provider call also restores the paid credit", async () => {
  const db = makeDB();
  const env = envFor(db);
  const order = await createOrder(db, { tool: "name", credits: 2 });
  await grantOrder(db, order);
  const ip = "203.0.113.243";
  const day = new Date().toISOString().slice(0, 10);
  const limitReq = request("/api/name", {
    headers: { "cf-connecting-ip": ip, "x-ai-code": CODE_A }, body: {},
  });
  await rateLimit(env, limitReq, day, { tool: "name", freeLimit: 1, accessCode: CODE_A });

  const realFetch = globalThis.fetch;
  globalThis.fetch = async () => new Response("provider down", { status: 500 });
  try {
    const res = await jsonResponse(await namePost({
      request: request("/api/name", {
        headers: { "cf-connecting-ip": ip, "x-ai-code": CODE_A },
        body: { culture: "chinese", gender: "any", tags: [], brief: "test" },
      }), env,
    }));
    assert.equal(res.status, 502);
    assert.equal(res.data.quota.paidRemaining, 2);
    assert.equal(await balance(db, order.codeHash, "name"), 2);
  } finally {
    globalThis.fetch = realFetch;
  }
});

dbTest("RSA private keys in PKCS#8 and PKCS#1 PEM forms are accepted for signing", async () => {
  // This exercises the parser indirectly without a real Waffo request. The
  // generated key is PKCS#8; converting to PKCS#1 proves the fallback branch.
  const pkcs1 = waffoPrivateKey.export({ type: "pkcs1", format: "pem" });
  const env = envFor(makeDB(), {
    WAFFO_STORE_SLUG: "",
    WAFFO_MERCHANT_ID: "MER_test",
    WAFFO_PRIVATE_KEY: pkcs1,
  });
  const pack = packFor(env, "review");
  const realFetch = globalThis.fetch;
  let headers = null;
  let sent = null;
  globalThis.fetch = async (url, init) => {
    sent = { url: String(url), init };
    headers = init.headers;
    return new Response(JSON.stringify({ data: { checkoutUrl: "https://checkout.waffo.ai/x" } }), {
      status: 200,
    });
  };
  try {
    const url = await createCheckoutSession(env,
      request("/api/checkout", { body: {} }), pack, crypto.randomUUID());
    assert.match(url, /^https:/);
    assert.equal(headers["X-Merchant-Id"], "MER_test");
    assert.match(headers["X-Signature"], /^[A-Za-z0-9+/=]+$/);
    const bodyHash = createHash("sha256").update(sent.init.body).digest("base64");
    const canonical = "POST\n/v1/actions/checkout/create-session\n"
      + headers["X-Timestamp"] + "\n" + bodyHash;
    const valid = createVerify("RSA-SHA256")
      .update(canonical).verify(waffoPublicKey, headers["X-Signature"], "base64");
    assert.equal(valid, true, "signature must cover the documented /v1 canonical path");
  } finally {
    globalThis.fetch = realFetch;
  }
});
