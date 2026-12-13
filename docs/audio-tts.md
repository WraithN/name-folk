# Name pronunciation audio

Speaker buttons on the Chinese, Japanese and Korean surfaces play real TTS
clips, not browser speech synthesis. This note is for whoever runs the build;
the visitor-facing behaviour is just a button that plays the name. The English
nonbinary list deliberately has no voice.

## What ships

- `site/assets/audio/<lang>/<hash>.mp3` — content-addressed clips, one per
  unique reading. Filenames are a hash of the audio bytes, so a clip is
  immutable and the year-long `/assets/*` cache can never serve a stale
  re-render. Two library entries that share a reading share one file.
  - `zh/` — 234 clips (109 surnames + 125 given names), ~860 KB, ~3.7 KB each
  - `ja/` — 433 clips (the 446 library entries de-duplicated by romaji; e.g.
    two kanji spelled `Hikaru` are one reading), ~3.9 MB, ~9 KB each
  - `ko/` — 163 clips (20 surnames + 74 female + 69 male), ~1.5 MB, ~9.6 KB each
- `site/assets/data/audio-manifest.json` — the logical key to root-absolute
  URL map. Keys are derivable from the source library alone:
  `zh:s:<hanzi>` / `zh:g:<hanzi>`, `ja:s:<romaji>` / `ja:g:<romaji>`,
  `ko:s:<roman>` / `ko:g:<roman>`. It lives under `assets/data`, so a change
  busts `asset_version()` and every page's `?v=`.
- Both are **committed**. CI holds no key and calls no TTS endpoint; it only
  verifies that every manifest URL is a real local mp3 (`tts_build.py
  --verify`), so a fresh checkout builds and passes the gate offline.

## The pipeline

No single account speaks all three languages, so the build has two backends
behind one orchestrator:

| Script | Role |
| --- | --- |
| `scripts/ttslib.py` | **Chinese backend.** TC3-HMAC-SHA256 signing and the Tencent `TextToVoice` call; stdlib only; reads credentials from the environment or `.dev.vars`, never prints them |
| `scripts/edgetts.py` | **Japanese + Korean backend.** edge-tts (Microsoft neural voices, the same engine behind Azure TTS); no API key; bounded concurrency and retries. The only module that imports `edge_tts` |
| `scripts/romaji_kana.py` | Deterministic, dependency-free Hepburn-romaji → hiragana converter used to build the Japanese synthesis text |
| `scripts/tts_build.py` | The production build: derives every logical key, synthesises missing entries per backend, content-addresses the files, writes the manifest, prunes orphans, then self-verifies |
| `scripts/tts-preview.py` | A throwaway listening test into any folder; never touches `site/` |

```bash
python scripts/tts_build.py            # synth what is missing, then self-verify
python scripts/tts_build.py --lang ja  # one language only: zh | ja | ko
python scripts/tts_build.py --verify   # offline integrity check, no API call
python scripts/tts_build.py --force    # re-synth everything (a voice change)
```

The Chinese path needs only stdlib plus the Tencent credentials. The Japanese
and Korean paths need the optional backend, installed in a local venv (CI never
imports it because `--verify` is offline):

```bash
python -m venv .ttsvenv
.ttsvenv\Scripts\pip install edge-tts   # pinned at 7.4.2 when this was written
.ttsvenv\Scripts\python scripts/tts_build.py --lang ja
```

Re-runs are idempotent: an entry whose manifest URL still exists as a valid
mp3 is skipped, so the normal cost of a data rebuild is zero API calls.
The Chinese build checkpoints the manifest every 25 clips, so a network
failure costs at most the current batch — rerun and it continues.

### Why Japanese is synthesised from hiragana, not kanji

The Japanese library stores kanji plus Hepburn romaji but no kana, and a name's
kanji often has a special *nanori* reading (陽菜 = **Hina**, not the dictionary
yōsai; 大翔 = **Hiroto**). Feeding raw kanji to a TTS engine risks a wrong
reading that no test could exhaustively catch. Instead `romaji_kana.py`
converts the romaji already printed on the page into hiragana, which has
exactly one pronunciation, so the spoken clip can never disagree with the
displayed reading. All 446 entries convert; the converter raises on a tail it
cannot parse rather than emitting a half-converted clip. Korean hangul is
already phonetic, so it is fed to the engine unchanged.

## Credentials and voices

`.dev.vars` (git-ignored) holds both halves of the Tencent key pair, used for
Chinese only:

```
TENCENT_SECRET_ID=AKID...
TENCENT_SECRET_KEY=...
```

Tencent signs every request with the SecretKey; the SecretId alone cannot
authenticate. Rotate the pair in the console if either half was ever pasted
into chat or a screenshot, and never commit `.dev.vars` (the repo's
`.gitignore` already excludes it). The edge-tts backend for Japanese and
Korean needs no credential and no account.

The Tencent account on file cannot synthesise Japanese or Korean: its text
validator rejects kana and hangul for every voice and `PrimaryLanguage`
tested (an empirical 38-combination probe), which is why those two languages
use edge-tts rather than a second Tencent voice.

One female voice per language, so a composed full name (surname clip then
given-name clip) never changes timbre halfway through:

| Lang | Voice | Backend |
| --- | --- | --- |
| zh | `101001` 智瑜 (standard Mandarin female) | Tencent |
| ja | `ja-JP-NanamiNeural` | edge-tts |
| ko | `ko-KR-SunHiNeural` | edge-tts |

The Mandarin validation included the polyphonic 行 in 宇航 (xíng). Switching
any voice means `--force`, listening to the preview set again, and committing
the new clip set plus manifest.

## How a page plays a name

- List rows (Chinese/Japanese/Korean last-name and girl/boy lists) carry one
  clip per row.
- Generator cards are composed names: the card plays the surname clip and then
  the given-name clip, both preloaded in parallel and chained on `ended`.
- The button is server-rendered with a fixed 26×26 box (no CLS), the engine
  is one delegated document listener in `app.js`, and state changes are
  colour-only — there is no motion to gate.
- Without JavaScript the button is inert; the romanisation remains the
  reading, matching how the Copy button already behaves. No content depends
  on JS. The same `speak_button()` markup is emitted by `build.py` and
  `app.js`, so client re-renders stay byte-identical to the SSR HTML.

## Boundaries

- The English nonbinary list has no validated voice and stays silent;
  `check_site.py` fails if a speaker button leaks onto it.
- **Japanese long vowels are not reconstructed.** The library's romaji carries
  no macron, so hiragana derived from it cannot mark a long vowel: a name like
  佐藤 `Satō` is spoken as さと rather than さとう. On a one-second isolated
  citation this is minor, and it is the deliberate price of guaranteeing the
  clip matches the printed romaji. Do not switch Japanese to kanji-direct
  synthesis without re-listening to the nanori trap set (陽菜, 大翔).
- Two-clip playback keeps each morpheme's citation form; Mandarin connected
  tone sandhi across the surname/given boundary is not modelled.
- edge-tts is an unofficial endpoint. It runs only at build time and the mp3s
  are committed, so the live site has no runtime dependency on it; if the
  endpoint ever disappears, existing clips keep working and only a re-synth
  would need a replacement backend.
- Clips are generated, not recorded by a person. If a reading is ever wrong,
  fix the source entry and rerun the build; do not hand-edit mp3s.
