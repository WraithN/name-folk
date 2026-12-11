# The AI studio

`/ai-name-generator/` + `POST /api/name`. This note is for whoever runs the
deployment, not for visitors — the page says the visitor-facing half in plain
English.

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

## Request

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

Cost control: one upstream call per request, `max_tokens: 900`, at most 64
candidate lines, 25 s timeout, no retries. Twelve requests per network per day.

## Limits, stated honestly

- Without the D1 binding the counter lives in the isolate: it bounds accidental
  loops and casual abuse, not a botnet. Cloudflare's Rate limiting rule on
  `/api/name` is the real control; the code is the second belt.
- The daily ceiling is per network, so a shared office or school IP shares one
  bucket of twelve.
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
and no network. It covers: unconfigured, cross-origin, bad culture, the brief
reaching the prompt, the name being rebuilt from the library, out-of-range
indices, duplicates, prose-wrapped JSON, malformed output, elf syllable
validation, an upstream 500, and the thirteenth request from one network.

To exercise the real route locally:

```
npx wrangler pages dev site --binding OPENAI_API_KEY=<key>
```

With no key it answers 503 and the page falls back — that path is worth testing
too, because it is the one every visitor sees until a key is configured.
