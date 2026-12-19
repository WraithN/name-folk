/* Tests for the two model routes and their independent free quotas.
 *
 *   node --test scripts/test-ai.mjs
 *
 * Current suite: 29 tests. No real network or OpenAI key is used: the provider
 * is a stub, and the library is the generated site/assets/data/library.json
 * (run scripts/build.py first if it is missing). Assertions cover the
 * library-only generator contract, review fact/opinion boundaries, and the
 * current limits: the second generator request and fourth review request from
 * one network are refused, while name/review fallback buckets are independent.
 * Paid reservation, refund and Waffo tests live in scripts/test-payments.mjs.
 */

import test from "node:test";
import assert from "node:assert/strict";
import { readFile } from "node:fs/promises";
import { fileURLToPath } from "node:url";
import { dirname, join } from "node:path";

import { onRequestPost } from "../functions/api/name.js";
import { onRequestPost as onReviewPost } from "../functions/api/review.js";

const HERE = dirname(fileURLToPath(import.meta.url));
const LIBRARY_PATH = join(HERE, "..", "site", "assets", "data", "library.json");

const library = JSON.parse(await readFile(LIBRARY_PATH, "utf8"));

let calls = 0;
let requestSeq = 0;
let lastBody = null;
let nextReply = null;
let nextStatus = 200;

const realFetch = globalThis.fetch;
globalThis.fetch = async (url, init) => {
  // The library fallback path fetches the same file over HTTP; serve it here so
  // a test can run without env.ASSETS.
  if (String(url).includes("library.json")) {
    return new Response(JSON.stringify(library), {
      status: 200,
      headers: { "content-type": "application/json" },
    });
  }
  calls += 1;
  lastBody = init && init.body ? JSON.parse(init.body) : null;
  if (nextStatus !== 200) {
    return new Response("upstream says no", { status: nextStatus });
  }
  const content = typeof nextReply === "string" ? nextReply : JSON.stringify(nextReply);
  return new Response(JSON.stringify({ choices: [{ message: { content } }] }), {
    status: 200,
    headers: { "content-type": "application/json" },
  });
};

const ENV = {
  OPENAI_API_KEY: "test-key",
  ASSETS: {
    fetch: async () => new Response(JSON.stringify(library), {
      status: 200,
      headers: { "content-type": "application/json" },
    }),
  },
};

const ORIGIN = "https://namefolk.app";

function request(body, opts = {}) {
  return new Request(ORIGIN + "/api/name", {
    method: "POST",
    headers: {
      "content-type": "application/json",
      origin: opts.origin || ORIGIN,
      "cf-connecting-ip": opts.ip || (() => {
        const n = ++requestSeq;
        return `198.18.${Math.floor(n / 250)}.${(n % 250) + 1}`;
      })(),
    },
    body: JSON.stringify(body),
  });
}

async function call(body, opts) {
  const res = await onRequestPost({ request: request(body, opts), env: opts && opts.env || ENV });
  const text = await res.text();
  let data = null;
  try {
    data = JSON.parse(text);
  } catch (e) {
    data = null;
  }
  return { status: res.status, data: data, raw: text };
}

const BRIEF = {
  name: "Michael",
  culture: "chinese",
  gender: "male",
  tags: ["classic", "virtue"],
  brief: "Born in winter, surname Li if possible",
};

test("no key: says so and does not call the provider", async () => {
  calls = 0;
  const res = await call(BRIEF, { env: { ASSETS: ENV.ASSETS } });
  assert.equal(res.status, 503);
  assert.equal(res.data.error, "ai_unconfigured");
  assert.equal(calls, 0);
});

test("another origin is refused before anything is parsed", async () => {
  const res = await call(BRIEF, { origin: "https://example.com" });
  assert.equal(res.status, 403);
});

test("an unknown culture is a bad request", async () => {
  const res = await call({ ...BRIEF, culture: "klingon" });
  assert.equal(res.status, 400);
  assert.equal(res.data.error, "bad_request");
});

test("the library can come over HTTP when env.ASSETS is not exposed", async () => {
  nextReply = { picks: [{ given: 0, surname: 0, why: "ok" }], note: "" };
  const res = await call(BRIEF, { env: { OPENAI_API_KEY: "test-key" }, ip: "203.0.113.92" });
  assert.equal(res.status, 200);
  assert.equal(res.data.names.length, 1);
});
test("the brief reaches the model, with numbered library candidates", async () => {
  calls = 0;
  nextReply = { picks: [{ given: 0, surname: 0, why: "Classical and upright." }], note: "" };
  const res = await call(BRIEF);
  assert.equal(res.status, 200);
  assert.equal(calls, 1);
  assert.equal(lastBody.model, "gpt-4o-mini");
  assert.deepEqual(lastBody.response_format, { type: "json_object" });
  const user = lastBody.messages[1].content;
  assert.match(user, /Born in winter, surname Li if possible/);
  assert.match(user, /own name \(optional\): Michael/);
  assert.match(user, /Given-name candidates/);
  assert.match(user, /^0\. /m);
});

test("at most three names come back, even when the model offers more", async () => {
  const picks = [];
  for (let i = 0; i < 10; i++) picks.push({ given: i, surname: 0, why: "different" });
  nextReply = { picks: picks, note: "" };
  const many = await call({ ...BRIEF, tags: [] }, { ip: "203.0.113.70" });
  assert.equal(many.status, 200);
  assert.equal(many.data.names.length, 3);
});

test("a pick is rebuilt from the library, never from model text", async () => {
  nextReply = {
    picks: [{ given: 0, surname: 0, why: "Uses the characters for vast and upright.", name: "跑跑跑" }],
    note: "",
  };
  const res = await call(BRIEF);
  assert.equal(res.status, 200);
  const got = res.data.names[0];
  const cn = library.cultures.chinese;
  assert.equal(got.name, cn.surnames[0].name + cn.given[0].name);
  assert.equal(got.roman, cn.surnames[0].roman + " " + cn.given[0].roman);
  assert.equal(got.meaning, cn.given[0].meaning);
  assert.equal(res.data.source, "library");
});

test("a pick outside the candidate list is dropped", async () => {
  nextReply = {
    picks: [
      { given: 99999, surname: 0, why: "Out of range." },
      { given: 0, surname: 99999, why: "Also out of range." },
    ],
    note: "",
  };
  const res = await call(BRIEF);
  assert.equal(res.status, 502);
  assert.equal(res.data.error, "model_output_invalid");
});

test("duplicates collapse, so twelve identical picks yield one name", async () => {
  const picks = [];
  for (let i = 0; i < 12; i++) picks.push({ given: 0, surname: 0, why: "same" });
  nextReply = { picks: picks, note: "" };
  const res = await call(BRIEF, { ip: "203.0.113.71" });
  assert.equal(res.status, 200);
  assert.equal(res.data.names.length, 1);
});

test("prose around the JSON object is tolerated, malformed output is not", async () => {
  nextReply = 'Here you go: {"picks":[{"given":0,"surname":0,"why":"ok"}],"note":""} — enjoy';
  let res = await call(BRIEF);
  assert.equal(res.status, 200);

  nextReply = "I could not decide.";
  res = await call(BRIEF);
  assert.equal(res.status, 502);
  assert.equal(res.data.error, "model_output_invalid");
});

test("elf names are validated against the syllable tables", async () => {
  const fam = library.cultures.elf.families[0];
  const good = fam.prefixes[0].syl + fam.suffixes[0].syl;
  nextReply = {
    picks: [
      { name: good, why: "Opening plus ending." },
      { name: "Zzyzx", why: "Invented letters." },
    ],
    note: "",
  };
  const res = await call({ ...BRIEF, culture: "elf" });
  assert.equal(res.status, 200);
  assert.equal(res.data.names.length, 1);
  const got = res.data.names[0];
  assert.equal(got.name.toLowerCase(), good.toLowerCase());
  assert.equal(got.meaning, fam.prefixes[0].gloss + " · " + fam.suffixes[0].gloss);
});


test("a tag that belongs to another culture is ignored, not passed on", async () => {
  nextReply = { picks: [{ given: 0, surname: 0, why: "ok" }], note: "" };
  const res = await call({ ...BRIEF, culture: "japanese", tags: ["jewel", "warrior"] },
    { ip: "203.0.113.60" });
  assert.equal(res.status, 200);
  assert.match(lastBody.messages[1].content, /tags: warrior/);
  assert.doesNotMatch(lastBody.messages[1].content, /tags: [^\n]*jewel/);
});

test("elf family chips narrow what the model is offered and what comes back", async () => {
  const fams = library.cultures.elf.families;
  const high = fams.find((f) => f.id === "high");
  const dark = fams.find((f) => f.id === "dark");
  const highName = high.prefixes[0].syl + high.suffixes[0].syl;
  const darkName = dark.prefixes[0].syl + dark.suffixes[0].syl;

  nextReply = { picks: [{ name: highName, why: "wrong family" }], note: "" };
  let res = await call({ ...BRIEF, culture: "elf", tags: ["dark"] }, { ip: "203.0.113.61" });
  assert.equal(res.status, 502);
  assert.match(lastBody.messages[1].content, /Dark elf/);
  assert.doesNotMatch(lastBody.messages[1].content, /High elf/);

  nextReply = { picks: [{ name: darkName, why: "right family" }], note: "" };
  res = await call({ ...BRIEF, culture: "elf", tags: ["dark"] }, { ip: "203.0.113.62" });
  assert.equal(res.status, 200);
  assert.equal(res.data.names.length, 1);
});

test("each culture ships its own chips", async () => {
  const ids = (c) => (library.tags[c] || []).map((t) => t.id);
  assert.ok(ids("chinese").includes("jewel"));
  assert.ok(ids("japanese").includes("warrior"));
  assert.ok(ids("korean").includes("native"));
  assert.deepEqual(ids("elf"), ["high", "wood", "dark", "sea"]);
  assert.equal(ids("korean").includes("jewel"), false);
});

test("an upstream failure is opaque, and a 500 is not leaked as a name", async () => {
  nextStatus = 500;
  const res = await call(BRIEF);
  nextStatus = 200;
  assert.equal(res.status, 502);
  assert.equal(res.data.error, "upstream_error");
  assert.equal(res.raw.includes("upstream says no"), false);
});

test("a database that is missing the table falls back instead of failing", async () => {
  nextReply = { picks: [{ given: 0, surname: 0, why: "ok" }], note: "" };
  const brokenDB = {
    prepare: () => {
      throw new Error("no such table: ai_calls");
    },
  };
  const res = await call(BRIEF, { env: { ...ENV, DB: brokenDB }, ip: "203.0.113.90" });
  assert.equal(res.status, 200);
});

test("the visitor's own name is optional", async () => {
  nextReply = { picks: [{ given: 0, surname: 0, why: "ok" }], note: "" };
  const res = await call({ culture: "chinese", gender: "any", tags: [], brief: "" },
    { ip: "203.0.113.91" });
  assert.equal(res.status, 200);
  assert.equal(lastBody.messages[1].content.includes("own name (optional): not given"), true);
});

test("the generator allows one free model request per network and day", async () => {
  nextReply = { picks: [{ given: 0, surname: 0, why: "ok" }], note: "" };
  const first = await call(BRIEF, { ip: "198.51.100.42" });
  assert.equal(first.status, 200);
  assert.equal(first.data.quota.freeLimit, 1);
  assert.equal(first.data.quota.freeRemaining, 0);
  const second = await call(BRIEF, { ip: "198.51.100.42" });
  assert.equal(second.status, 429);
  assert.equal(second.data.error, "rate_limited");
  assert.equal(second.data.quota.freeLimit, 1);
});

test("the rate limit is per network, not global", async () => {
  nextReply = { picks: [{ given: 0, surname: 0, why: "ok" }], note: "" };
  const res = await call(BRIEF, { ip: "198.51.100.43" });
  assert.equal(res.status, 200);
});

// ------------------------------------------------------------- name review

function reviewRequest(body, ip) {
  return new Request(ORIGIN + "/api/review", {
    method: "POST",
    headers: {
      "content-type": "application/json",
      origin: ORIGIN,
      "cf-connecting-ip": ip || (() => {
        const n = ++requestSeq;
        return `198.19.${Math.floor(n / 250)}.${(n % 250) + 1}`;
      })(),
    },
    body: JSON.stringify(body),
  });
}

async function reviewCall(body, opts = {}) {
  const res = await onReviewPost({
    request: reviewRequest(body, opts.ip),
    env: opts.env || ENV,
  });
  const text = await res.text();
  let data = null;
  try { data = JSON.parse(text); } catch (e) { data = null; }
  return { status: res.status, data, raw: text };
}

const REVIEW = {
  culture: "chinese",
  candidate: "李清和",
  use: "person",
  priorities: ["natural", "easy-english"],
  ownName: "Michael",
  reading: "",
  meaning: "",
  mustInclude: "",
  mustAvoid: "",
  brief: "I will use it at work in the United States.",
};

const REVIEW_REPLY = {
  verdict: "promising",
  summary: "A practical name for a workplace, with a reading that needs one explanation.",
  strengths: [
    { title: "Clear meaning", detail: "The library entry gives a calm, classical reading." },
    { title: "Easy rhythm", detail: "The two-syllable given name is straightforward." },
  ],
  watchouts: [
    { title: "English pronunciation", detail: "Expect to correct the first reading a few times." },
  ],
  nativeChecks: ["Ask a Mandarin speaker to say the full name at conversation speed."],
  nextStep: "Try it in a short email signature before committing.",
};

test("review: an exact library name is returned as verified facts", async () => {
  const cn = library.cultures.chinese;
  const candidate = cn.surnames[0].name + cn.given[0].name;
  nextReply = REVIEW_REPLY;
  const res = await reviewCall({ ...REVIEW, candidate }, { ip: "203.0.113.121" });
  assert.equal(res.status, 200);
  assert.equal(res.data.facts.matched, true);
  assert.equal(res.data.facts.kind, "full");
  assert.equal(res.data.facts.surname.name, cn.surnames[0].name);
  assert.equal(res.data.facts.given[0].name, cn.given[0].name);
  assert.equal(res.data.review.verdict, "promising");
  assert.match(lastBody.messages[1].content, /Verified library facts/);
  assert.match(lastBody.messages[1].content, /I will use it at work/);
});

test("review: a name outside the library is explicitly unverified", async () => {
  nextReply = REVIEW_REPLY;
  const res = await reviewCall({ ...REVIEW, candidate: "李不存在" }, { ip: "203.0.113.122" });
  assert.equal(res.status, 200);
  assert.equal(res.data.facts.matched, false);
  assert.equal(res.data.facts.given.length, 0);
  assert.match(res.data.facts.note, /not in the checked library/);
  assert.match(lastBody.messages[1].content, /"matched":false/);
  assert.match(lastBody.messages[0].content, /Only state a reading/);
});

test("review: an ambiguous surname split returns candidates, not one invented pairing", async () => {
  nextReply = REVIEW_REPLY;
  // 정 and 서 are both surname entries, and the same writing also decomposes
  // with either one. A prefix match alone must not certify one family reading.
  const res = await reviewCall({ ...REVIEW, culture: "korean", candidate: "정현서" },
    { ip: "203.0.113.221" });
  assert.equal(res.status, 200);
  assert.equal(res.data.facts.matched, true);
  assert.equal(res.data.facts.ambiguousSplit, true);
  assert.equal(res.data.facts.surname, null);
  assert.deepEqual(res.data.facts.surnames.map((s) => s.name).sort(), ["서", "정"]);
  assert.deepEqual(res.data.facts.order.sort(), ["given-first", "surname-first"]);
  assert.match(res.data.facts.note, /More than one surname\/given-name split/);
});

test("review: family include/avoid characters become deterministic flags", async () => {
  nextReply = REVIEW_REPLY;
  const res = await reviewCall({
    ...REVIEW, candidate: "李清和", mustInclude: "清", mustAvoid: "王",
  }, { ip: "203.0.113.123" });
  assert.equal(res.status, 200);
  assert.equal(res.data.facts.family.includesMust, true);
  assert.equal(res.data.facts.family.containsAvoid, false);
});

test("review: model text is cleaned and list lengths are capped", async () => {
  nextReply = {
    ...REVIEW_REPLY,
    summary: "<script>alert(1)</script>Clean summary",
    strengths: Array.from({ length: 8 }, (_, i) => ({ title: "S" + i, detail: "d" })),
    watchouts: Array.from({ length: 8 }, (_, i) => "w" + i),
    nativeChecks: Array.from({ length: 8 }, (_, i) => "q" + i),
  };
  const res = await reviewCall(REVIEW, { ip: "203.0.113.124" });
  assert.equal(res.status, 200);
  assert.equal(res.data.review.summary.includes("<"), false);
  assert.equal(res.data.review.strengths.length, 3);
  assert.equal(res.data.review.watchouts.length, 4);
  assert.equal(res.data.review.nativeChecks.length, 4);
});

test("review: missing candidate, bad use and unsupported culture are 400", async () => {
  assert.equal((await reviewCall({ ...REVIEW, candidate: "" }, { ip: "203.0.113.125" })).status, 400);
  assert.equal((await reviewCall({ ...REVIEW, use: "lucky" }, { ip: "203.0.113.126" })).status, 400);
  assert.equal((await reviewCall({ ...REVIEW, culture: "elf" }, { ip: "203.0.113.127" })).status, 400);
  assert.equal((await reviewCall({ ...REVIEW, brief: "x".repeat(5000) },
    { ip: "203.0.113.132" })).status, 413);
});

test("review: Japanese and Korean requests are accepted with their own guidance", async () => {
  nextReply = REVIEW_REPLY;
  let res = await reviewCall({ ...REVIEW, culture: "japanese", candidate: "李清和" },
    { ip: "203.0.113.128" });
  assert.equal(res.status, 200);
  assert.match(lastBody.messages[1].content, /kanji\/reading ambiguity/);

  res = await reviewCall({ ...REVIEW, culture: "korean", candidate: "이청화" },
    { ip: "203.0.113.129" });
  assert.equal(res.status, 200);
  assert.match(lastBody.messages[1].content, /Hangul alone often does not determine the hanja/);
});

test("review: malformed model output fails closed and no key means 503", async () => {
  nextReply = "not JSON at all";
  let res = await reviewCall(REVIEW, { ip: "203.0.113.130" });
  assert.equal(res.status, 502);
  assert.equal(res.data.error, "model_output_invalid");

  res = await reviewCall(REVIEW, { ip: "203.0.113.131", env: { ASSETS: ENV.ASSETS } });
  assert.equal(res.status, 503);
  assert.equal(res.data.error, "ai_unconfigured");
});

test("review: the fourth request from one network is rate limited", async () => {
  nextReply = REVIEW_REPLY;
  const ip = "203.0.113.222";
  let last;
  for (let i = 0; i < 4; i++) {
    last = await reviewCall(REVIEW, { ip });
  }
  assert.equal(last.status, 429);
  assert.equal(last.data.error, "rate_limited");
  assert.equal(last.data.quota.freeLimit, 3);
});

test("review and generator free budgets are independent in fallback memory", async () => {
  const ip = "203.0.113.223";
  nextReply = { picks: [{ given: 0, surname: 0, why: "ok" }], note: "" };
  assert.equal((await call(BRIEF, { ip })).status, 200);
  assert.equal((await call(BRIEF, { ip })).status, 429);

  nextReply = REVIEW_REPLY;
  for (let i = 0; i < 3; i++) {
    assert.equal((await reviewCall(REVIEW, { ip })).status, 200, `review ${i + 1}`);
  }
  assert.equal((await reviewCall(REVIEW, { ip })).status, 429);
});

test.after(() => {
  globalThis.fetch = realFetch;
});
