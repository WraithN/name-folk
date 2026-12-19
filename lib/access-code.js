/* Anonymous paid-credit access codes.
 *
 * A code is a 128-bit bearer credential. The browser keeps it in localStorage
 * only after the user buys or enters one; D1 stores just its SHA-256 hash. It is
 * deliberately not salted with AI_SALT: rotating that operational pepper must
 * not invalidate paid entitlements.
 */

function toHex(bytes) {
  return Array.from(new Uint8Array(bytes))
    .map((b) => b.toString(16).padStart(2, "0")).join("").toUpperCase();
}

export function normalizeAccessCode(value) {
  // Accept the canonical dashed form, lower-case input and copies where the
  // dash groups were separated by spaces. Only the 32 hex characters matter.
  const compact = String(value || "").toUpperCase().replace(/[\s-]/g, "");
  if (!/^NF[A-F0-9]{32}$/.test(compact)) return "";
  return "NF-" + compact.slice(2).match(/.{4}/g).join("-");
}

export async function hashAccessCode(value) {
  const code = normalizeAccessCode(value);
  if (!code) return "";
  const bytes = await crypto.subtle.digest("SHA-256", new TextEncoder().encode(code));
  return toHex(bytes).toLowerCase();
}

export async function createAccessCode() {
  const bytes = crypto.getRandomValues(new Uint8Array(16));
  const hex = toHex(bytes);
  return "NF-" + hex.match(/.{4}/g).join("-");
}
