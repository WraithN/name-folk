/* Waffo Pancake checkout + webhook helpers, using Web Crypto only so the same
 * module runs on Cloudflare Pages Functions and in Node's test runner.
 *
 * Protocol notes from https://docs.waffo.ai/api-reference:
 * - POST /v1/actions/checkout/create-session
 * - X-Store-Slug + X-Environment, or X-Merchant-Id/X-Timestamp/X-Signature
 * - X-Waffo-Signature: t=<ms>,v1=<base64>, RSA-SHA256 over `${t}.${rawBody}`
 * - the platform webhook key is shared by stores, so the signed storeId must
 *   also match this deployment or another store's valid event could be replayed
 *
 * This deliberately does not implement Waffo Acquiring.
 */

export const TOOL_PAGES = {
  review: "/name-review/",
  name: "/ai-name-generator/",
};

function intEnv(value) {
  const n = Number.parseInt(value || "", 10);
  return Number.isSafeInteger(n) && n > 0 ? n : 0;
}

export function waffoMode(env) {
  return String(env.WAFFO_ENVIRONMENT || "test").trim().toLowerCase() === "prod"
    ? "prod" : "test";
}

function modeSettingValid(env) {
  const raw = String(env.WAFFO_ENVIRONMENT || "test").trim().toLowerCase();
  return raw === "test" || raw === "prod";
}

export function packFor(env, tool) {
  const prefix = tool === "review" ? "REVIEW" : tool === "name" ? "NAME" : "";
  if (!prefix) return null;
  const productId = String(env[`WAFFO_${prefix}_PRODUCT_ID`] || "").trim().slice(0, 160);
  const credits = Math.min(1000000, intEnv(env[`WAFFO_${prefix}_CREDITS`]));
  if (!productId || !credits) return null;
  const currency = String(env.WAFFO_CURRENCY || "USD").trim().toUpperCase();
  return {
    tool,
    productId,
    credits,
    // Display only. The amount charged is whatever the Waffo product contains;
    // launch checks must keep this label aligned with that product.
    priceLabel: String(env[`WAFFO_${prefix}_PRICE_LABEL`] || "").trim().slice(0, 80),
    currency: /^[A-Z]{3}$/.test(currency) ? currency : "USD",
  };
}

export function webhookKey(env, mode) {
  const expected = mode || waffoMode(env);
  return String(
    expected === "prod"
      ? (env.WAFFO_WEBHOOK_PUBLIC_KEY_PROD || env.WAFFO_WEBHOOK_PUBLIC_KEY || "")
      : (env.WAFFO_WEBHOOK_PUBLIC_KEY_TEST || env.WAFFO_WEBHOOK_PUBLIC_KEY || "")
  ).trim();
}

export function checkoutConfigured(env) {
  if (!modeSettingValid(env)) return false;
  const merchant = !!String(env.WAFFO_MERCHANT_ID || "").trim();
  const privateKey = !!String(env.WAFFO_PRIVATE_KEY || "").trim();
  if (merchant !== privateKey) return false;
  return (merchant && privateKey) || !!String(env.WAFFO_STORE_SLUG || "").trim();
}

/* Do not show or accept paid checkout unless signed events from THIS store can
 * be verified and matched. Taking money without that path would be unsafe. */
export function paymentsConfigured(env) {
  return checkoutConfigured(env)
    && !!String(env.WAFFO_STORE_ID || "").trim()
    && !!webhookKey(env);
}

export function publicPack(pack) {
  if (!pack) return null;
  return {
    tool: pack.tool,
    credits: pack.credits,
    priceLabel: pack.priceLabel,
    currency: pack.currency,
  };
}

function pemBytes(pem) {
  const normalized = String(pem || "").replace(/\\n/g, "\n").trim();
  if (!normalized) return null;
  const body = normalized.replace(/-----BEGIN [^-]+-----/g, "")
    .replace(/-----END [^-]+-----/g, "").replace(/\s+/g, "");
  try {
    const binary = atob(body);
    return Uint8Array.from(binary, (ch) => ch.charCodeAt(0));
  } catch (e) {
    return null;
  }
}

function concatBytes(...parts) {
  const length = parts.reduce((sum, part) => sum + part.length, 0);
  const out = new Uint8Array(length);
  let offset = 0;
  for (const part of parts) {
    out.set(part, offset);
    offset += part.length;
  }
  return out;
}

function derLength(length) {
  if (length < 128) return Uint8Array.of(length);
  const bytes = [];
  let n = length;
  while (n > 0) {
    bytes.unshift(n & 0xff);
    n = Math.floor(n / 256);
  }
  return Uint8Array.from([0x80 | bytes.length, ...bytes]);
}

function derElement(tag, content) {
  return concatBytes(Uint8Array.of(tag), derLength(content.length), content);
}

const RSA_ALGORITHM_IDENTIFIER = Uint8Array.from([
  0x30, 0x0d, 0x06, 0x09, 0x2a, 0x86, 0x48, 0x86,
  0xf7, 0x0d, 0x01, 0x01, 0x01, 0x05, 0x00,
]);

/* WebCrypto imports PKCS#8 private and SPKI public keys, not the older
 * "RSA PRIVATE KEY" / "RSA PUBLIC KEY" containers OpenSSL also emits. Wrapping
 * their DER is local and does not expose the key material. */
function pkcs1PrivateToPkcs8(pkcs1) {
  const version = Uint8Array.of(0x02, 0x01, 0x00);
  const octetString = derElement(0x04, pkcs1);
  return derElement(0x30, concatBytes(version, RSA_ALGORITHM_IDENTIFIER, octetString));
}

function pkcs1PublicToSpki(pkcs1) {
  const bitString = derElement(0x03, concatBytes(Uint8Array.of(0x00), pkcs1));
  return derElement(0x30, concatBytes(RSA_ALGORITHM_IDENTIFIER, bitString));
}

async function importRsa(pem, format, algorithm, usages) {
  const keyData = pemBytes(pem);
  if (!keyData) return null;
  const candidates = [keyData];
  try {
    if (format === "pkcs8") candidates.push(pkcs1PrivateToPkcs8(keyData));
    if (format === "spki") candidates.push(pkcs1PublicToSpki(keyData));
  } catch (e) {
    return null;
  }
  for (const candidate of candidates) {
    try {
      return await crypto.subtle.importKey(format, candidate, algorithm, false, usages);
    } catch (e) {
      // Try the PKCS#1 wrapper when the first import rejected the container.
    }
  }
  return null;
}

async function verifyRsa(pem, data, signatureB64) {
  let signature;
  try {
    signature = Uint8Array.from(atob(signatureB64), (ch) => ch.charCodeAt(0));
  } catch (e) {
    return false;
  }
  const algorithm = { name: "RSASSA-PKCS1-v1_5", hash: "SHA-256" };
  // Waffo publishes an SPKI public key; accept PKCS#1 as well because operators
  // sometimes copy the "RSA PUBLIC KEY" form from an existing key pair.
  const key = await importRsa(pem, "spki", algorithm, ["verify"]);
  if (!key) return false;
  try {
    return await crypto.subtle.verify("RSASSA-PKCS1-v1_5", key, signature, data);
  } catch (e) {
    return false;
  }
}

async function signRsa(pem, data) {
  const algorithm = { name: "RSASSA-PKCS1-v1_5", hash: "SHA-256" };
  const key = await importRsa(pem, "pkcs8", algorithm, ["sign"]);
  if (!key) throw new Error("invalid_private_key");
  const signature = await crypto.subtle.sign("RSASSA-PKCS1-v1_5", key, data);
  let binary = "";
  for (const b of new Uint8Array(signature)) binary += String.fromCharCode(b);
  return btoa(binary);
}

function successOrigin(env, request) {
  const configured = String(env.PUBLIC_SITE_ORIGIN || "").trim();
  if (configured) {
    try {
      const parsed = new URL(configured);
      if (parsed.protocol === "https:" || parsed.protocol === "http:") {
        return parsed.origin;
      }
    } catch (e) { /* fall back to the request origin */ }
  }
  return new URL(request.url).origin;
}

export async function createCheckoutSession(env, request, pack, purchaseId) {
  const base = (env.WAFFO_API_BASE || "https://api.waffo.ai/v1").replace(/\/+$/, "");
  const reqPath = "/actions/checkout/create-session";
  // The signature covers the canonical API path including /v1, independently
  // of a proxy base used for local testing.
  const canonicalPath = "/v1/actions/checkout/create-session";
  const body = {
    productId: pack.productId,
    currency: pack.currency,
    // This is the reliable order reference on both order and refund events.
    // The access-code hash and the code itself are never sent to Waffo.
    orderMerchantExternalId: purchaseId,
    metadata: {
      purchaseId,
      productId: pack.productId,
      tool: pack.tool,
      credits: String(pack.credits),
      source: "namefolk",
    },
    successUrl: successOrigin(env, request)
      + TOOL_PAGES[pack.tool] + "?paid=1",
    expiresInSeconds: 3600,
  };

  const raw = JSON.stringify(body);
  const headers = {
    "content-type": "application/json",
    // A retry of this local purchase must not create two provider sessions.
    "x-idempotency-key": purchaseId,
  };
  const merchantId = String(env.WAFFO_MERCHANT_ID || "").trim();
  const privateKey = String(env.WAFFO_PRIVATE_KEY || "").trim();
  if (!!merchantId !== !!privateKey) throw new Error("checkout_not_configured");
  if (merchantId && privateKey) {
    const timestamp = Math.floor(Date.now() / 1000).toString();
    const digest = await crypto.subtle.digest("SHA-256", new TextEncoder().encode(raw));
    const hash = btoa(String.fromCharCode(...new Uint8Array(digest)));
    const canonical = "POST\n" + canonicalPath + "\n" + timestamp + "\n" + hash;
    headers["X-Merchant-Id"] = merchantId;
    headers["X-Timestamp"] = timestamp;
    headers["X-Signature"] = await signRsa(privateKey, new TextEncoder().encode(canonical));
  } else {
    if (!String(env.WAFFO_STORE_SLUG || "").trim()) {
      throw new Error("checkout_not_configured");
    }
    headers["X-Store-Slug"] = String(env.WAFFO_STORE_SLUG).trim();
    headers["X-Environment"] = waffoMode(env);
  }

  const controller = new AbortController();
  const timer = setTimeout(() => controller.abort(), 20000);
  let res;
  try {
    res = await fetch(base + reqPath, {
      method: "POST",
      headers,
      body: raw,
      signal: controller.signal,
    });
  } finally {
    clearTimeout(timer);
  }
  if (!res.ok) throw new Error("checkout_upstream_error");
  const data = await res.json().catch(() => null);
  const url = data && (
    data.data?.checkoutUrl || data.session?.checkoutUrl ||
    data.checkoutUrl || data.data?.url || data.url
  );
  if (!url || !/^https:\/\//.test(String(url))) {
    throw new Error("checkout_upstream_error");
  }
  return String(url);
}

export function waffoEvent(payload, headerEvent) {
  const data = payload && payload.data && typeof payload.data === "object"
    ? payload.data : (payload || {});
  let metadata = data.orderMetadata || data.metadata || payload?.orderMetadata || {};
  if (typeof metadata === "string") {
    try { metadata = JSON.parse(metadata); } catch (e) { metadata = {}; }
  }
  const type = String(payload?.eventType || payload?.type || "");
  return {
    type,
    headerType: String(headerEvent || ""),
    id: String(payload?.eventId || payload?.id || data.eventId || ""),
    mode: String(payload?.mode || data.mode || "").toLowerCase(),
    storeId: String(payload?.storeId || data.storeId || ""),
    orderId: String(data.orderId || data.providerOrderId || ""),
    externalId: String(
      data.orderMerchantExternalId || payload?.orderMerchantExternalId || ""
    ),
    productId: String(
      data.productId || (data.product && (data.product.productId || data.product.id)) || ""
    ),
    currency: String(data.currency || "").toUpperCase(),
    chargedAmount: String(
      data.chargedAmount || (type === "order.completed" ? data.amount : "") || ""
    ),
    refundedAmount: String(data.refundedAmount || data.amount || ""),
    // originalPayment.total is NOT the refundable charge: it can include
    // tax/shipping or another tender amount. Without the explicit original
    // charged amount, the webhook must not guess that a refund is complete.
    originalAmount: String(data.originalChargedAmount || ""),
    metadata: metadata && typeof metadata === "object" ? metadata : {},
  };
}

/* Compare display-format money without converting through floating point.
 * "29.00" and "29" are the same; malformed values never count as equal. */
export function canonicalAmount(value) {
  const s = String(value || "").trim();
  if (!/^\d+(?:\.\d+)?$/.test(s)) return "";
  const [wholeRaw, fractionRaw = ""] = s.split(".");
  const whole = wholeRaw.replace(/^0+(?=\d)/, "");
  const fraction = fractionRaw.replace(/0+$/, "");
  return whole + (fraction ? "." + fraction : "");
}

export function amountsEqual(a, b) {
  const aa = canonicalAmount(a);
  const bb = canonicalAmount(b);
  return !!aa && aa === bb;
}

export async function verifyWebhook(env, request, rawBody) {
  const header = request.headers.get("x-waffo-signature") || "";
  const parts = {};
  for (const piece of header.split(",")) {
    const separator = piece.indexOf("=");
    if (separator === -1) continue;
    const key = piece.slice(0, separator).trim();
    // Split only on the first "=": Base64 signatures commonly end in "=".
    const value = piece.slice(separator + 1).trim();
    if (key && value) parts[key] = value;
  }
  const timestamp = Number(parts.t);
  if (!Number.isFinite(timestamp) || !parts.v1) {
    return { ok: false, reason: "bad_signature_header" };
  }
  // Waffo retries preserve the original timestamp, hence the 45-minute window.
  if (Math.abs(Date.now() - timestamp) > 45 * 60 * 1000) {
    return { ok: false, reason: "stale_signature" };
  }

  const mode = waffoMode(env);
  const pem = webhookKey(env, mode);
  // Verify the exact raw bytes before parsing or acting on event JSON.
  const valid = await verifyRsa(
    pem, new TextEncoder().encode(timestamp + "." + rawBody), parts.v1
  );
  if (!valid) return { ok: false, reason: "bad_signature" };

  let payload;
  try { payload = JSON.parse(rawBody); } catch (e) {
    return { ok: false, reason: "bad_json" };
  }
  const event = waffoEvent(payload, request.headers.get("x-waffo-event"));
  if (event.headerType && event.headerType !== event.type) {
    return { ok: false, reason: "event_header_mismatch" };
  }
  // A signed test event must never grant credits in production (or vice
  // versa). Fail closed if Waffo omits the mode or this deployment's store id.
  if (event.mode !== mode) return { ok: false, reason: "wrong_mode" };
  if (!env.WAFFO_STORE_ID || event.storeId !== String(env.WAFFO_STORE_ID)) {
    return { ok: false, reason: "wrong_store" };
  }
  return { ok: true, event };
}
