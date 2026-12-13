#!/usr/bin/env python3
"""Build the committed name-pronunciation audio library (Chinese + JP + KR).

Run this manually when the name data or a chosen voice changes; CI never runs
a synthesis (there is no key / third-party endpoint in CI), it only consumes
the committed output and runs the offline --verify check.

    python scripts/tts_build.py                 # synthesise what is missing
    python scripts/tts_build.py --lang ja       # only one language
    python scripts/tts_build.py --force         # re-synthesise every entry
    python scripts/tts_build.py --verify        # offline integrity check, no API

Backends, chosen per language because no single account speaks all three:
    zh -> Tencent TTS (ttslib.py, stdlib only, needs TENCENT_* credentials)
    ja -> edge-tts neural voice, hiragana input converted from the library
          romaji so the spoken clip can never disagree with the printed reading
    ko -> edge-tts neural voice, hangul input (phonetic, unambiguous)

Outputs (all committed; build.py only reads the manifest):
    site/assets/audio/<lang>/<hash>.mp3         content-addressed, immutable
    site/assets/data/audio-manifest.json        logical key -> root-absolute URL

The logical key scheme is derivable from the source library alone:
    zh:s:<hanzi> / zh:g:<hanzi>     Chinese surnames / given names
    ja:s:<romaji> / ja:g:<romaji>   Japanese (romaji is the stable identity;
                                    duplicate romaji share one clip because the
                                    hiragana, and thus the audio, is identical)
    ko:s:<roman>  / ko:g:<roman>    Korean surnames / given names
"""

import argparse
import asyncio
import hashlib
import json
import os
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from romaji_kana import romaji_to_hiragana  # noqa: E402
from ttslib import DEFAULT_VOICE, load_dotenv, synth  # noqa: E402

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DATA_DIR = os.path.join(ROOT, "src", "data")
AUDIO_ROOT = os.path.join(ROOT, "site", "assets", "audio")
MANIFEST = os.path.join(ROOT, "site", "assets", "data", "audio-manifest.json")
URL_ROOT = "/assets/audio"

# edge-tts voices; imported lazily so --verify and a Chinese-only run never
# require the edge_tts package.
EDGE_VOICES = {"ja": "ja-JP-NanamiNeural", "ko": "ko-KR-SunHiNeural"}
LANGS = ("zh", "ja", "ko")


def _load(name):
    with open(os.path.join(DATA_DIR, name), encoding="utf-8") as f:
        return json.load(f)


def logical_entries():
    """All (logical key, synthesis text, language) pairs the library needs.

    Japanese text is hiragana derived from the displayed romaji, never the raw
    kanji: a TTS engine can misread a nanori name, but hiragana has exactly one
    pronunciation. Korean is the hangul itself. Keys de-duplicate naturally, so
    a repeated romaji is synthesised once and shared.
    """
    entries = {}  # key -> (text, lang), dict keeps the first occurrence only

    ch = _load("chinese.json")
    for x in ch["surnames"]:
        entries[f'zh:s:{x["hanzi"]}'] = (x["hanzi"], "zh")
    for group in ("female", "male"):
        for x in ch[group]:
            entries[f'zh:g:{x["hanzi"]}'] = (x["hanzi"], "zh")

    ja = _load("japanese.json")
    for x in ja["surnames"]:
        entries.setdefault(f'ja:s:{x["romaji"]}', (romaji_to_hiragana(x["romaji"]), "ja"))
    for group in ("female", "male"):
        for x in ja[group]:
            entries.setdefault(f'ja:g:{x["romaji"]}', (romaji_to_hiragana(x["romaji"]), "ja"))

    ko = _load("korean.json")
    for x in ko["surnames"]:
        entries[f'ko:s:{x["roman"]}'] = (x["hangul"], "ko")
    for group in ("female", "male"):
        for x in ko[group]:
            entries[f'ko:g:{x["roman"]}'] = (x["hangul"], "ko")

    return [(k, v[0], v[1]) for k, v in sorted(entries.items())]


def load_manifest():
    if os.path.exists(MANIFEST):
        return json.load(open(MANIFEST, encoding="utf-8"))
    return {"version": 2, "codec": "mp3", "sample_rate": 16000,
            "voices": {}, "items": {}}


def is_mp3(path):
    with open(path, "rb") as f:
        head = f.read(3)
    return head[:3] == b"ID3" or head[:1] == b"\xff"


def write_manifest(manifest):
    os.makedirs(os.path.dirname(MANIFEST), exist_ok=True)
    ordered = dict(manifest)
    ordered["items"] = dict(sorted(manifest["items"].items()))
    with open(MANIFEST, "w", encoding="utf-8", newline="\n") as f:
        json.dump(ordered, f, ensure_ascii=False, indent=2, sort_keys=False)
        f.write("\n")


def prune_orphans(manifest):
    """Delete audio files in every language dir that no entry points at."""
    live = {u.rsplit("/", 1)[-1] for u in manifest["items"].values()}
    removed = 0
    if not os.path.isdir(AUDIO_ROOT):
        return 0
    for lang in LANGS:
        d = os.path.join(AUDIO_ROOT, lang)
        if not os.path.isdir(d):
            continue
        for name in os.listdir(d):
            if name.endswith(".mp3") and name not in live:
                os.remove(os.path.join(d, name))
                removed += 1
    return removed


def _url_for(lang, name):
    return f"{URL_ROOT}/{lang}/{name}"


def verify():
    """Offline check used by the deploy gate and pre-push runs. No backend."""
    problems = []
    manifest = load_manifest()
    entries = logical_entries()
    items = manifest.get("items", {})
    for key, _text, lang in entries:
        url = items.get(key)
        if not url:
            problems.append(f"missing manifest entry {key}")
            continue
        expected_prefix = f"{URL_ROOT}/{lang}/"
        if not url.startswith(expected_prefix):
            problems.append(f"{key}: URL outside {expected_prefix}: {url}")
            continue
        path = os.path.join(ROOT, "site", url.lstrip("/"))
        if not os.path.exists(path):
            problems.append(f"{key}: file missing {url}")
        elif not is_mp3(path):
            problems.append(f"{key}: not an mp3 {url}")
    extra = sorted(set(items) - {k for k, _, _ in entries})
    if extra:
        problems.append("stale manifest entries: " + ", ".join(extra[:5]))
    by_lang = {}
    for key, _, lang in entries:
        by_lang[lang] = by_lang.get(lang, 0) + 1
    if problems:
        for p in problems[:20]:
            print("FAIL " + p)
        print(f"\n{len(problems)} problem(s); run python scripts/tts_build.py")
        return 1
    print("OK — " + ", ".join(f"{n} {lang}" for lang, n in sorted(by_lang.items()))
          + f" ({len(entries)} total); every manifest URL is a local mp3")
    return 0


def _write_clip(lang, audio):
    digest = hashlib.sha256(audio).hexdigest()[:12]
    name = digest + ".mp3"
    d = os.path.join(AUDIO_ROOT, lang)
    os.makedirs(d, exist_ok=True)
    path = os.path.join(d, name)
    if not os.path.exists(path):
        with open(path, "wb") as f:
            f.write(audio)
    return name


def build(force, only_lang):
    manifest = load_manifest()
    manifest["version"] = 2
    manifest.setdefault("codec", "mp3")
    manifest.setdefault("sample_rate", 16000)
    manifest.setdefault("voices", {})
    manifest["voices"].setdefault("zh", DEFAULT_VOICE)
    manifest["voices"].update(EDGE_VOICES)

    entries = [(k, t, lang) for (k, t, lang) in logical_entries()
               if only_lang in (None, lang)]

    # Split the work by backend. Existing valid clips are skipped regardless.
    pending = {"zh": [], "edge": []}
    skipped = 0
    for key, text, lang in entries:
        existing = manifest["items"].get(key)
        if not force and existing:
            path = os.path.join(ROOT, "site", existing.lstrip("/"))
            if os.path.exists(path) and is_mp3(path):
                skipped += 1
                continue
        if lang == "zh":
            pending["zh"].append((key, text))
        else:
            pending["edge"].append((key, text, lang))

    made = failed = 0

    # Chinese: Tencent, sequential, stdlib signing.
    if pending["zh"]:
        load_dotenv()
        for i, (key, hanzi) in enumerate(pending["zh"], 1):
            try:
                audio = synth(hanzi, voice=manifest["voices"]["zh"])
            except RuntimeError as e:
                print(f"  [zh {i}/{len(pending['zh'])}] {hanzi} FAILED — {e}", file=sys.stderr)
                failed += 1
                continue
            name = _write_clip("zh", audio)
            manifest["items"][key] = _url_for("zh", name)
            made += 1
            if made % 25 == 0:
                write_manifest(manifest)
            time.sleep(0.08)

    # Japanese + Korean: edge-tts, bounded concurrency. Imported here so a
    # Chinese-only run never needs the optional dependency.
    if pending["edge"]:
        import edgetts
        jobs = [(key, text, EDGE_VOICES[lang]) for key, text, lang in pending["edge"]]
        results, failures = asyncio.run(edgetts.synth_many(jobs))
        for key, text, lang in pending["edge"]:
            if key in failures:
                print(f"  [{lang}] {text} ({key}) FAILED — {failures[key]}", file=sys.stderr)
                failed += 1
                continue
            name = _write_clip(lang, results[key])
            manifest["items"][key] = _url_for(lang, name)
            made += 1
        write_manifest(manifest)

    write_manifest(manifest)
    removed = prune_orphans(manifest)
    print(f"\nsynthesised {made} · skipped {skipped} · failed {failed} "
          f"· pruned {removed} orphan(s)")
    print(f"manifest: {os.path.relpath(MANIFEST, ROOT)} ({len(manifest['items'])} entries)")
    if failed:
        return 1
    return verify()


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--force", action="store_true",
                    help="re-synthesise every selected entry even if present")
    ap.add_argument("--lang", choices=LANGS,
                    help="limit the run to one language (default: all)")
    ap.add_argument("--verify", action="store_true",
                    help="offline integrity check; never calls any API")
    args = ap.parse_args()
    if args.verify:
        raise SystemExit(verify())
    raise SystemExit(build(args.force, args.lang))


if __name__ == "__main__":
    main()
