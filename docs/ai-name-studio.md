# The AI tools

`/ai-name-generator/` + `POST /api/name`, and `/name-review/` +
`POST /api/review`. This note is for whoever runs the deployment, not for
visitors — the pages say the visitor-facing half in plain English. Paid credit
packs, anonymous access codes and the Waffo Pancake webhook are documented here
too.

## Status: built, not published

The hidden release configuration uses `AI_STUDIO = False` in both
`scripts/build.py` and `scripts/check_site.py`; the two values must match. A
local validation checkout may temporarily switch them to `True` and rebuild,
so inspect both flags and the generated `site/` rather than assuming a local
enabled preview is deployed. With the flag false:

- `/ai-name-generator/` and `/name-review/` are not built and any previous
  copies are deleted from `site/`
- the AI nav menu, footer link, home-page index entries, related links and
  tool-page tabs are removed
- the sitemap lists 33 pages, not 35
- `/about/`, `/privacy/`, `/terms/`, `/pricing/` and `/chinese-name-check/`
  drop or replace the paragraphs that mention the AI tools, so no public page
  describes a feature that is not there
- the hidden build has no AI pricing, credit-pack or checkout UI; `/pricing/`
  remains a demand-capture page

When enabled, one **AI names** disclosure contains both tools. Their pages also
share a two-link tab strip (**Name generator** / **Review a name**) below the
page header; it sticks under the global header so the switch remains available
after a long report. These are ordinary URLs, not JavaScript-only ARIA tabs, so
both pages keep their own metadata, crawlable content and no-JS navigation.

The Functions are separate from the static build flag. The `name`, `review`,
`checkout`, `entitlements` and `webhook` routes remain part of the Pages code.
Without `OPENAI_API_KEY`, the two model routes answer `503 ai_unconfigured`.
However, a caller can still request a deployed API directly: **do not configure
a complete Waffo checkout while the studio is hidden if you do not want direct
API checkout to be possible.**

No production environment, live provider acceptance, sandbox checkout or real
merchant webhook is certified by this document or by the local test suite.

## The one rule

**The model selects; it does not write.** It gets a numbered candidate list
built from `site/assets/data/library.json` and answers with numbers plus a
reason. The route rebuilds `name`, `roman` and `meaning` from the library, so
model-authored text can only ever appear in the `why` field. Anything it points
at that is not in the list — an invented index, a name-shaped string, a syllable
that is not in the elf tables — is dropped before the response leaves the
server.

That is why this feature can sit on a site whose pitch is "checked names": the
reading and the meaning still come from the data.

## The review route is deliberately different

`/name-review/` accepts an existing Chinese, Japanese or Korean name, including
one outside the library, for a person, fictional character or brand. It cannot
use the generator's index-only output contract. Instead:

1. `findFacts()` returns exact library component matches only. An unmatched
   writing is explicitly `matched: false`; user-supplied readings and meanings
   are sent to the model as unverified context.
2. Family include/avoid characters are checked deterministically. Ambiguous
   surname splits return candidate surnames and `ambiguousSplit` rather than a
   false single reading.
3. The model returns a verdict, summary, strengths, watchouts, native-speaker
   questions and a next step. Output strings are length-capped and stripped of
   `<` / `>`; the browser renders them with `textContent`.
4. The UI puts verified facts, AI opinion and human checks in separate blocks.
   It never promises dialect-homophone safety, a canonical Japanese reading,
   Korean hanja meaning from Hangul, trademark clearance or numerology.

The review shares the generator's model variables and D1 tables, but **not**
its free or paid budget. Its timeout is 30 s and its output cap is 900 tokens.
Review product events go to pvuv with only culture, use, verdict, match status
and error code; never the submitted name or free text.

## Free allowances and paid credits

| tool | free model requests per network and UTC day | paid credits |
|---|---:|---|
| `name` | 1 | separate `name` balance |
| `review` | 3 | separate `review` balance |

The free-counter hash is keyed by **day + tool + salted network hash**. The two
tools therefore have independent buckets; this is not the old shared
12-request budget. `ai_calls` rows contain the day and truncated hash, not an IP
address, submitted name, brief or review notes. Set a private random
`AI_SALT`; when it is absent the code uses a fixed fallback pepper.

Requests are validated before quota is consumed: origin/body/field failures,
missing `OPENAI_API_KEY`, and library-loading failures generally return before
the quota call. Once a request reaches quota, it is a quota-checked model
attempt. A later provider failure, timeout or invalid model output **still uses
the free allowance**; free attempts are not compensated.

Paid credits are tool-specific and are considered only after the same tool's
free allowance is exhausted. A paid request:

1. atomically reserves one credit in D1 before calling the provider, selecting
   the oldest non-empty purchase lot;
2. calls the provider; and
3. receives an idempotent refund to that same lot for an upstream/transport
   failure or unusable/invalid model output.

Repeated requests after the free limit is exhausted do not keep incrementing
the per-network counter. The global aggregate breaker therefore counts
free-allowed attempts plus paid reservation rows, rather than allowing denied
retries from one network to inflate it without bound.

`ai_credit_consumption` and `ai_credit_refunds` use `request_id` as their
idempotency key. If D1 itself is unavailable during compensation, the normal
error response is still returned and an operator may need to reconcile the
consumption and refund ledgers. Without a working D1 binding, paid balances
cannot be verified or spent.

### Anonymous access codes

Paid entitlements belong to a 128-bit bearer code, not an account:

```
NF-XXXX-XXXX-XXXX-XXXX-XXXX-XXXX-XXXX-XXXX
```

There are **8 groups after `NF-`**, containing **32 hex characters** in total;
the canonical dashed string is **42 characters** long. The browser keeps the
code in `localStorage` after creation/restore and sends it in `X-AI-Code` on AI
requests or in POST bodies to the account-ish endpoints.

The server stores only an **unsalted SHA-256** hash. It deliberately does not
use `AI_SALT` for this hash, because rotating that operational pepper must not
invalidate purchased entitlements. Codes must never be put in URLs, analytics
events or application logs, and they are not sent to Waffo. Anyone who possesses
the code can spend its credits; losing it and the browser data can make the
balance unrecoverable.

Related endpoints:

- `POST /api/entitlements` — `{ "code": "NF-..." }`; returns separate `name`
  and `review` balances.
- `GET /api/checkout` — public free limits, test-mode flag and the currently
  sellable pack for each tool.
- `POST /api/checkout` — `{ "tool": "name" | "review", "code": "NF-..." }`;
  creates a pending local order and a Waffo session.
- `POST /api/webhook` — provider-to-server payment notifications; it does not
  receive the browser access code.

## Generator request

```
POST /api/name
content-type: application/json

{ "name": "Michael",            // optional, what the visitor is called now
  "culture": "chinese",         // chinese | japanese | korean | elf
  "gender": "any",              // any | male | female
  "tags": ["classic", "rare"],  // ids from library.json → tags
  "brief": "born in winter…"    // ≤ 400 characters
}
```

Success:

```json
{ "ok": true, "names": [ { "name": "李清和", "roman": "Lǐ Qīnghé",
  "meaning": "clear + harmony", "why": "…", "tags": ["nature"] } ],
  "note": "…", "model": "gpt-4o-mini", "source": "library" }
```

Errors are stable codes, because the browser branches on them:

| status | code | what the page does |
|---|---|---|
| 503 | `ai_unconfigured` | falls back to the tag picker, says so |
| 429 | `rate_limited` | same, and says that tool's free allowance is used; asks the visitor to use a paid code if available |
| 503 | `paid_unavailable` | paid accounting is temporarily unavailable; no provider request was made |
| 400 | `bad_request` | nothing useful to say; the form is wrong |
| 502 | `model_output_invalid` / `upstream_error` | falls back; a reserved paid credit is refunded |
| 504 | `upstream_timeout` | falls back; a reserved paid credit is refunded |

## AI configuration

| variable / binding | required | notes |
|---|---|---|
| `OPENAI_API_KEY` | yes for real model calls | Pages → Settings → Variables, as a secret; missing key returns 503 before quota |
| `OPENAI_BASE_URL` | no | default `https://api.openai.com/v1`; any OpenAI-compatible endpoint works |
| `OPENAI_MODEL` | no | default `gpt-4o-mini` |
| `AI_SALT` | strongly recommended | private random pepper for the free-network hash; rotating it changes the daily buckets |
| `DB` (D1 binding) | required for durable counters and all paid features | bind a D1 database under the name `DB` |

Cost control: one upstream call per request, `max_tokens: 500`, at most 64
candidate lines, 25 s timeout and no retries. The review route uses a 30 s
timeout and `max_tokens: 900`.

## D1 schema and environments

`db/d1-events.sql` is the **fresh-install** demand schema: it already creates
`leads` and the current `events` kind/check constraints. `db/d1-002-interest.sql`
is an **upgrade for old event tables only**; a fresh database does not need it.

Apply the AI migrations when enabling these features:

```
wrangler d1 execute namefolk-events --remote --file db/d1-003-ai-calls.sql
wrangler d1 execute namefolk-events --remote --file db/d1-004-ai-packs.sql
```

- `d1-003-ai-calls.sql` creates `ai_calls`. Its primary key remains
  `(day, ip_hash)`, but the hash now includes the tool, so independent name and
  review counters need no extra column or migration.
- `d1-004-ai-packs.sql` creates `ai_orders`, `ai_credit_lots`,
  `ai_entitlements`, `ai_credit_consumption`, `ai_credit_refunds`,
  `ai_order_refunds`, their indexes and atomic grant/spend/refund/revoke
  triggers.
- If preview and production bind **separate** D1 databases, apply the migrations
  to each. If they deliberately share one database, remember that their data is
  not isolated.

After the first successful D1 count update per isolate and UTC day, the limiter
also deletes `ai_calls` rows older than 90 days. This is traffic-triggered
maintenance, not a standalone cron job. If exact idle-time deletion matters,
schedule the DELETE shown in `d1-003-ai-calls.sql` externally.

## Waffo Pancake checkout

Packs are optional, one-time and tool-specific. `name` and `review` have
separate product IDs, credit quantities and display labels. A pack is publicly
sellable only when **all** of these are true:

- `DB` is bound and the order/credit schema is available;
- the tool has a valid product ID and positive credit count;
- checkout authentication is complete;
- `WAFFO_STORE_ID` is configured; and
- a webhook public key for the active mode is configured.

| variable | required / default | notes |
|---|---|---|
| `WAFFO_NAME_PRODUCT_ID`, `WAFFO_NAME_CREDITS` | for the name pack | name-only product and positive one-time credit count |
| `WAFFO_NAME_PRICE_LABEL` | recommended | display-only label, not the charged amount |
| `WAFFO_REVIEW_PRODUCT_ID`, `WAFFO_REVIEW_CREDITS` | for the review pack | review-only product and positive one-time credit count |
| `WAFFO_REVIEW_PRICE_LABEL` | recommended | display-only label for that review product |
| `WAFFO_STORE_ID` | for checkout and webhooks | must exactly match the signed event's `storeId` |
| `WAFFO_STORE_SLUG` | one authentication option | store-slug checkout auth |
| `WAFFO_MERCHANT_ID`, `WAFFO_PRIVATE_KEY` | alternative auth, both or neither | merchant-signature checkout auth; a half-configured pair disables checkout |
| `WAFFO_ENVIRONMENT` | `test` or `prod`; unset defaults to `test` | invalid values disable checkout; webhooks must match this mode |
| `WAFFO_WEBHOOK_PUBLIC_KEY_TEST` | test mode, unless generic fallback is set | verifies test webhook signatures |
| `WAFFO_WEBHOOK_PUBLIC_KEY_PROD` | prod mode, unless generic fallback is set | verifies production webhook signatures |
| `WAFFO_WEBHOOK_PUBLIC_KEY` | optional generic fallback | used only when the mode-specific key is absent |
| `WAFFO_CURRENCY` | default `USD` | three-letter checkout currency; must match the Waffo product |
| `PUBLIC_SITE_ORIGIN` | optional | explicit origin for the success URL; otherwise the request origin is used |
| `WAFFO_API_BASE` | test/proxy use only | overrides the Waffo API base; not required for normal operation |

RSA PEM handling accepts PKCS#1 and PKCS#8 private-key containers for signing.
For webhook verification it accepts Waffo's usual SPKI `PUBLIC KEY` form and
wraps PKCS#1 `RSA PUBLIC KEY` when necessary. Escaped `\n` sequences are
normalized, but real key material belongs in Pages secrets or the local,
git-ignored `.dev.vars`, never in this document or source.

**Price labels are display-only.** The actual charge is determined by the Waffo
product and checkout, including its currency and any taxes or buyer-side fees.
Check each product ID, credit count, label and currency against the provider
configuration before launch; do not claim that a label proves tax inclusion or
the final charged total.

There is no separate `/review/thanks/` page. Waffo returns the buyer to:

- `/ai-name-generator/?paid=1` for name; or
- `/name-review/?paid=1` for review.

`ai-access.js` recognizes `paid=1` and checks the saved code's balance. The
return URL alone is not proof of payment; only the verified webhook grants
credits.

## Waffo webhooks and refunds

Configure Waffo to send `order.completed` and `refund.succeeded` to:

```
POST /api/webhook
```

The route verifies the **raw request body** before parsing JSON. The signature
header is:

```
X-Waffo-Signature: t=<ms>,v1=<base64>
```

The signed payload is `${t}.${rawBody}` using RSA-SHA256. Timestamps outside a
45-minute replay window are rejected. The route also requires the event mode
and `storeId` to match this deployment, and rejects a mismatched event header.
The body is limited to 100 KB.

- `order.completed`: the local order is authoritative for code hash, tool,
  pack credits and product. The purchase ledger primary key makes delivery and
  replay idempotent, so a completed order grants once.
- `refund.succeeded`: a full refund requires exact equality between refunded
  and original charged amounts (`29` and `29.00` normalize to the same value;
  malformed values are not treated as equal). A full refund revokes only the
  remaining credits in **that purchase's lot**, leaving other packs on the
  same code untouched.
- Partial refunds, amount-unknown refunds and multiple partial refunds whose
  cumulative status cannot be established are stored with
  `needs_review = 1` and `revoke_remaining = 0`. The code does **not** guess
  that several partial refunds add up to a full refund and does not auto-revoke
  in those cases.

There is **no admin refund UI yet**. An operator must inspect Waffo and the D1
order/refund/lot rows and handle any review or reconciliation outside a
purpose-built admin workflow. No live sandbox checkout, real merchant
validation or production refund certification has been completed.

## Limits, stated honestly

- Without a working D1 counter, the free limiter is isolate memory. It bounds
  accidental loops and casual abuse within that isolate; it is not durable,
  cross-isolate or bot-resistant. There is no durable rate limit without D1.
- The fixed **400/day aggregate circuit breaker** is global total protection,
  not a shared per-network allowance and not a replacement for the independent
  1/3 quotas. With D1 it considers the day's summed `ai_calls`; without D1 the
  fallback total is local to the isolate. Once the aggregate is over the cap,
  requests can be blocked even when their own network allowance remains.
- A shared office, school or carrier NAT network shares one network bucket per
  tool. Cloudflare Rate limiting rules on `/api/name` and `/api/review` remain
  the real anti-abuse control; application quotas are a second belt.
- Paid balances and atomic reservation/refund require D1. Do not describe the
  memory fallback as paid-code support.
- The model can still pick badly — the reason is its opinion. The name is not.
- `library.json` is rebuilt by `scripts/build.py`; editing it by hand is
  editing a build artefact and will be overwritten.

## Testing

Generate the library first if it is absent:

```
python scripts/build.py
python scripts/check_site.py
node --test scripts/test-ai.mjs
node --test scripts/test-payments.mjs
```

`test-ai.mjs` stubs the provider and asset fetcher, so it needs no real key or
network. Its **29 tests** cover generator validation, prompt contents, library
rebuilding, invalid indices, duplicates, malformed output, elf syllables,
upstream failures, the second free generator request and fourth free review
request, exact/unmatched review facts, ambiguous surname splits, family flags,
output cleaning, Japanese/Korean guidance, and independent name/review memory
budgets.

`test-payments.mjs` currently has **14 tests** for access-code normalization and
hashing, money comparison, pack availability, checkout, entitlements, signed
webhook grants and replay, lot-specific full refunds, partial/unknown refunds,
signature/mode/store rejection, atomic paid consumption and idempotent refund,
provider-failure compensation on both tools, and PKCS#1/PKCS#8 signing keys.
It reads the generated `site/assets/data/library.json`, uses an in-memory
SQLite database for the real D1 migrations/triggers, and needs no network,
Waffo credentials, OpenAI key or live merchant account.

Current Node 22.x or 24 is recommended for the full payment suite because it
uses `node:sqlite`. Early Node 22 releases may need:

```
node --experimental-sqlite --test scripts/test-payments.mjs
```

On runtimes without `node:sqlite`, DB-backed payment tests are skipped rather
than pretending the migration/trigger assertions ran.

To exercise the real route locally:

```
npx wrangler pages dev site
```

Put local secrets and optional Waffo settings in `.dev.vars`; start from
`.dev.vars.example` and never commit the real file. The AI pages are hidden in
the default build, so use a temporary enabled build/worktree if you need the
visible UI. With no key, the route answers 503 and the generator falls back to
the library picker.

## Launch checklist

1. Set `AI_STUDIO = True` in both `scripts/build.py` and
   `scripts/check_site.py`; the gate fails if they disagree.
2. Bind D1 as `DB`. Apply `db/d1-003-ai-calls.sql`; apply
   `db/d1-004-ai-packs.sql` as well if selling packs. Repeat for a separate
   preview/production database as needed. Fresh demand databases use
   `d1-events.sql`; `d1-002` is upgrade-only.
3. Set `OPENAI_API_KEY` and a private `AI_SALT`; set `OPENAI_MODEL` /
   `OPENAI_BASE_URL` only if needed. Redeploy after changing environment
   variables.
4. For paid packs, configure separate NAME/REVIEW product IDs, credits and
   labels, complete checkout auth, `WAFFO_STORE_ID`, the active-mode webhook
   key and currency. Configure the Waffo webhook URL and verify test mode
   before production. Keep the hidden build unconfigured if direct API
   checkout should not be available.
5. Confirm the 90-day cleanup behaviour matches the privacy copy and add an
   external schedule if idle-time deletion matters.
6. Run build/check/linkgraph and both Node test suites:
   `python scripts/build.py && python scripts/check_site.py && python scripts/linkgraph.py && node --test scripts/test-ai.mjs && node --test scripts/test-payments.mjs`.
7. Send one real provider request from each live page and confirm 200, not
   503. Inspect review answers for fabricated readings, homophone guarantees
   and overconfident Korean/Japanese meaning claims. Verify pvuv receives only
   metadata, no submitted name, then check the 390 px layout.
8. Before claiming payments work, complete real Waffo sandbox checkout and
   signed-webhook testing, then validate the production merchant contract,
   displayed price/tax treatment, credit balance, replay behaviour and refund
   handling. Those validations have not been completed as of this note.
9. Remember that payment return is the tool page with `?paid=1`; there is no
   separate `/review/thanks/` page.

Local preview without publishing: use a temporary worktree, flip the flag
there, build, and serve `site/` — the generator falls back to the library picker
because `/api/name` is not there; the review shows a network error. Use
`npx wrangler pages dev site` to exercise the Functions route. Do not commit a
local `AI_STUDIO = True` switch or generated `site/name-review/` accidentally.
