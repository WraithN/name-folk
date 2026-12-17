# The AI tools

`/ai-name-generator/` + `POST /api/name`, and `/name-review/` +
`POST /api/review`. This note is for whoever runs the deployment, not for
visitors — the pages say the visitor-facing half in plain English.

## Status: built, not published

`scripts/build.py` starts with `AI_STUDIO = False`, and `scripts/check_site.py`
carries the same constant. With it false:

- `/ai-name-generator/` and `/name-review/` are not built and any previous
  copies are deleted from `site/`
- the nav item, footer link, home-page index entries and related links are removed
- the sitemap lists 33 pages, not 35
- `/about/`, `/privacy/`, `/terms/`, `/pricing/` and `/chinese-name-check/`
  drop or replace the paragraphs that mention the AI tools, so no public page
  describes a feature that is not there

Both routes stay deployed and answer `503 ai_unconfigured` because no key is
configured; they cannot spend money in that state. To publish, see the launch
checklist at the end of this file.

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

The review shares the generator's model variables, D1 `ai_calls` table and
12-requests-per-network-per-day counter. Its timeout is 30 s and its output cap
is 900 tokens. Review product events go to pvuv with only culture, use, verdict,
match status and error code; never the submitted name or free text.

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
| 429 | `rate_limited` | same, and says the day's twelve are used |
| 400 | `bad_request` | nothing useful to say; the form is wrong |
| 502 | `model_output_invalid` / `upstream_error` | falls back |
| 504 | `upstream_timeout` | falls back |

## Configuration

| variable | required | notes |
|---|---|---|
| `OPENAI_API_KEY` | yes | Pages → Settings → Variables, as a secret |
| `OPENAI_BASE_URL` | no | default `https://api.openai.com/v1`; any OpenAI-compatible endpoint works |
| `OPENAI_MODEL` | no | default `gpt-4o-mini` |
| `AI_SALT` | recommended | pepper for the limit hash; rotate it and yesterday's rows stop matching |
| `DB` (D1 binding) | optional | enables the shared daily counter |

Cost control: one upstream call per request, `max_tokens: 500`, at most 64
candidate lines, 25 s timeout, no retries. Twelve requests per network per day,
shared with `/api/review`.

## Limits, stated honestly

- Without the D1 binding the counter lives in the shared limiter module's
  isolate memory and is used by BOTH routes: it bounds accidental loops and
  casual abuse, not a botnet. Cloudflare's Rate limiting rules on `/api/name`
  and `/api/review` are the real control; the code is the second belt.
- The daily ceiling is per network, so a shared office or school IP shares one
  bucket of twelve across both tools. The shared global ceiling is 400/day;
  with D1 both routes also check the same daily total.
- With a working D1 binding, the first successful count update in each isolate
  and UTC day also deletes `ai_calls` rows older than 90 days. This is
  traffic-triggered maintenance, not a standalone cron job: an idle database
  is cleaned on the next AI request. If exact idle-time deletion matters, run
  the SQL in `db/d1-003-ai-calls.sql` on a scheduler as well.
- The model can still pick badly — the reason is its opinion. The name is not.
- `library.json` is rebuilt by `scripts/build.py`; editing it by hand is
  editing a build artefact and will be overwritten.

## Testing

```
python scripts/build.py
python scripts/check_site.py
node --test scripts/test-ai.mjs
```

`test-ai.mjs` stubs both the provider and the asset fetcher, so it needs no key
and no network. Its 29 tests cover the generator (unconfigured, cross-origin,
bad culture, prompt contents, library rebuilding, out-of-range indices,
duplicates, prose-wrapped JSON, malformed output, elf syllables, upstream 500,
the thirteenth request) and review (exact facts, unmatched names, family flags,
ambiguous/multiple matches, output cleaning and caps, validation, Japanese and
Korean guidance, malformed output, missing key and a generator/review request
spending the same fallback daily budget).

To exercise the real route locally:

```
npx wrangler pages dev site --binding OPENAI_API_KEY=<key>
```

With no key it answers 503 and the page falls back — that path is worth testing
too, because it is the one every visitor sees until a key is configured.

## Launch checklist

1. `scripts/build.py`: `AI_STUDIO = False` → `True`
2. `scripts/check_site.py`: the same change (the gate fails if they disagree)
3. Pages → Settings → Variables: `OPENAI_API_KEY` (secret) and `AI_SALT`;
   `OPENAI_MODEL` / `OPENAI_BASE_URL` are optional. Apply
   `db/d1-003-ai-calls.sql` to the production `namefolk-events` D1 database.
4. Confirm the 90-day retention behaviour matches the privacy copy. D1-backed
   cleanup runs on the first AI count update per isolate/day, not on an
   independent schedule; add the SQL from `db/d1-003-ai-calls.sql` to a
   scheduler if rows must be deleted even while no AI traffic arrives.
5. `python scripts/build.py && python scripts/check_site.py && python scripts/linkgraph.py && node --test scripts/test-ai.mjs`
6. Commit and push. Environment variables apply to a deployment, so 3 and 6 go
   together — setting the key without redeploying changes nothing.
7. Send one real request from each live page and confirm 200, not 503. For the
   review, inspect the actual answer for fabricated readings, homophone
   guarantees and overconfident Korean/Japanese meaning claims; mocked tests
   cannot certify model behaviour. Verify pvuv receives only metadata and no
   submitted name, then check the 390px layout.

Local preview without publishing: use a temporary worktree, flip the flag there,
build, and serve `site/` — the generator falls back to the library picker
because `/api/name` is not there; the review shows a network error. Use
`npx wrangler pages dev site` to exercise the Functions route. Do not commit a
local `AI_STUDIO = True` switch or generated `site/name-review/` accidentally.
