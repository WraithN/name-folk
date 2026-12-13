#!/usr/bin/env python3
"""Generate a Tencent Cloud TTS preview for ten Chinese names.

A listening test, not a build step: writes one mp3 per name plus an index.html
into a throwaway output directory and never touches site/. The real site
library is built by scripts/tts_build.py; the signing and synth call live in
scripts/ttslib.py.

    python scripts/tts-preview.py --out <dir> [--voice 101001]
    python -m http.server -d <dir> 8765

Credentials are read from the environment or .dev.vars (git-ignored).
"""

import argparse
import os
import sys

# Allow running both as a module (python -m scripts.tts-preview is impossible
# with the hyphen) and as a plain file path.
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from ttslib import DEFAULT_VOICE, load_dotenv, synth  # noqa: E402

# Ten characters from src/data/chinese.json, chosen to be worth hearing: the
# polyphonic 行 in 宇航 is the one most likely to come back wrong.
NAMES = [
    ("浩然", "Hàorán", "vast and upright"),
    ("子轩", "Zǐxuān", "the noble one, in a high carriage"),
    ("俊杰", "Jùnjié", "outstanding and capable"),
    ("宇航", "Yǔháng", "sailing through the universe"),
    ("天佑", "Tiānyòu", "heaven protects him"),
    ("雨萱", "Yǔxuān", "rain and daylily"),
    ("诗涵", "Shīhán", "poetry held inside"),
    ("若曦", "Ruòxī", "like the first light of morning"),
    ("一诺", "Yīnuò", "a single promise"),
    ("欣怡", "Xīnyí", "glad and harmonious"),
]

VOICE_LABEL = DEFAULT_VOICE


def write_index(out_dir, rows):
    cards = "\n".join(
        f'<figure><audio controls preload="none" src="{slug}.mp3"></audio>'
        f'<figcaption><b>{hanzi}</b><span>{pinyin}</span>'
        f'<em>{gloss}</em></figcaption></figure>'
        for hanzi, pinyin, gloss, slug in rows
    )
    html = f"""<!doctype html><html lang="en"><head><meta charset="utf-8">
<title>Tencent TTS — ten Chinese names</title>
<style>
 body{{background:#fbf8f2;color:#17150f;font:16px/1.6 Georgia,serif;margin:0;padding:40px}}
 h1{{font-size:24px;margin:0 0 8px}} p{{color:#6a6152;margin:0 0 28px;max-width:60ch}}
 .grid{{display:grid;gap:18px;grid-template-columns:repeat(auto-fill,minmax(260px,1fr));max-width:1100px}}
 figure{{margin:0;border-top:1px solid #c7bca3;padding:14px 0}}
 audio{{width:100%;height:34px}}
 figcaption{{display:grid;grid-template-columns:auto 1fr;gap:2px 12px;align-items:baseline;margin-top:10px}}
 figcaption b{{font-size:26px;font-weight:600}} figcaption span{{color:#3d372c}}
 figcaption em{{grid-column:1/-1;font-style:normal;color:#6a6152;font-size:14px}}
</style></head><body>
<h1>Tencent TTS — ten Chinese names</h1>
<p>Voice {VOICE_LABEL}. Play each clip against its pinyin: the test is whether
the reading matches the characters, especially 行 in 宇航 (xíng, not háng).</p>
<div class="grid">{cards}</div>
</body></html>"""
    with open(os.path.join(out_dir, "index.html"), "w", encoding="utf-8", newline="\n") as f:
        f.write(html)


def main():
    global VOICE_LABEL
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", required=True)
    ap.add_argument("--voice", default=DEFAULT_VOICE)
    args = ap.parse_args()

    load_dotenv()
    VOICE_LABEL = args.voice
    os.makedirs(args.out, exist_ok=True)
    rows = []
    for hanzi, pinyin, gloss in NAMES:
        slug = "name-" + str(len(rows) + 1)
        try:
            audio = synth(hanzi, voice=args.voice)
        except RuntimeError as e:
            print(f"{hanzi}: FAILED — {e}", file=sys.stderr)
            continue
        with open(os.path.join(args.out, slug + ".mp3"), "wb") as f:
            f.write(audio)
        rows.append((hanzi, pinyin, gloss, slug))
        print(f"{hanzi} {pinyin:10} {len(audio) // 1024} KB")

    if not rows:
        return 1
    write_index(args.out, rows)
    print(f"\n{len(rows)} clips + index.html -> {args.out}")
    print(f'serve: python -m http.server -d "{args.out}" 8765')
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
