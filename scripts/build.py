#!/usr/bin/env python3
"""Build the Namefolk static site.

Reads the name libraries in src/data/, inlines them into site/assets/js/db.js,
and writes the eight pages of the first batch plus sitemap.xml and robots.txt.

Run:  python scripts/build.py
"""

import hashlib
import json
import os
import re
import shutil
import sys
from datetime import date

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import pinyin  # noqa: E402  (scripts/pinyin.py — syllable split + respelling)
import figures  # noqa: E402  (scripts/figures.py — data charts for list pages)

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SRC = os.path.join(ROOT, "src")
SITE = os.path.join(ROOT, "site")
BASE = "https://namefolk.app"
# The AI generator and existing-name review are built but not published. One
# switch removes both pages, their nav/footer/home-index/related links, their
# sitemap entries and the AI-specific copy on /about/, /privacy/, /terms/,
# /pricing/ and /chinese-name-check/, so nothing public mentions a feature
# that is not there. Flip it to True only after real-provider acceptance;
# scripts/check_site.py carries the same flag and the deployment gate fails
# loudly if the two disagree.
AI_STUDIO = False
AI_PATHS = {"/ai-name-generator/", "/name-review/"}

# One source for the date: the sitemap lastmod and the footer must agree, or the
# page claims an older update than the file that describes it. The date is per
# page and comes from src/data/lastmod.json, which scripts/lastmod.py derives
# from git history; that keeps the build a pure function of committed files,
# which the deploy check ("committed site/ must match a fresh build") needs.
# TODAY is only the fallback for a page that has no recorded date yet.
TODAY = "2026-12-18"


def _load_lastmod():
    path = os.path.join(SRC, "data", "lastmod.json")
    try:
        with open(path, encoding="utf-8") as f:
            raw = json.load(f)
    except (OSError, ValueError):
        return {}
    return {k: v for k, v in raw.items()
            if not k.startswith("_") and isinstance(v, str)}


LASTMOD = _load_lastmod()


def page_date(path):
    """The date one page last changed, for its sitemap entry and its footer."""
    return LASTMOD.get(path, TODAY)


def human_date(iso):
    d = date(*[int(x) for x in iso.split("-")])
    return f"{d.day} {d.strftime('%B')} {d.year}"

# Internal links are page-relative, never absolute. BASE stays in canonical,
# og:url, JSON-LD and sitemap; <a href> uses this token so the same build works
# at the domain root, on a *.pages.dev preview, under a sub-path and over
# file://, an absolute https://namefolk.app href breaks all three of those.
ROOT_TOKEN = "{{ROOT}}"

# Cloudflare Web Analytics. Paste the token from the Cloudflare dashboard
# (Analytics & Logs -> Web Analytics -> Add site) and rebuild. Leave it empty
# and no script is emitted at all, the site ships with zero tracking by default.
CF_ANALYTICS_TOKEN = ""

# pvuv.ai analytics. The site id is public - it ships in every page's HTML -
# so it can live here; set it empty to emit no script. Cookieless mode is
# hard-wired in analytics_block(): the script writes nothing to the browser at
# all (no cookie, no local storage) - ids live in memory for one page load,
# which the privacy page states.
PVUV_SITE_ID = "MD59WHTA"


# ---------------------------------------------------------------- helpers

def load(name):
    with open(os.path.join(SRC, "data", name), encoding="utf-8") as f:
        data = json.load(f)
    data.pop("_note", None)
    return data


CH = load("chinese.json")
JA = load("japanese.json")
ELF = load("elf.json")
SHELF = load("elf-shelf.json")
KANA = load("katakana.json")["names"]
TRANSLIT = load("chinese-translit.json")["names"]
KOREAN = load("korean.json")
KOREAN_TRANSLIT = load("korean-translit.json")["names"]
NB = load("nonbinary.json")

# ---------------------------------------------------------------- gender labels
# A given name's classification is derived from the pool it lives in. Four
# Japanese readings appear in BOTH pools, so they are Unisex rather than being
# labeled by whichever pool is currently drawn, the rule is pure data and is
# mirrored in app.js, which reads the same gender field out of db.js.
GENDER_CULTURES = (
    ("zh", CH, "hanzi"),
    ("ja", JA, "romaji"),
    ("ko", KOREAN, "roman"),
)
UNISEX_KEYS = {
    lang: ({x[kf] for x in data["female"]} & {x[kf] for x in data["male"]})
    for lang, data, kf in GENDER_CULTURES
}
_FEMALE_KEYS = {
    lang: {x[kf] for x in data["female"]}
    for lang, data, kf in GENDER_CULTURES
}


def entry_gender(lang, keyfield, entry):
    """The one gender label for a given-name entry. Surnames are never passed
    here — family names carry no gender."""
    key = entry[keyfield]
    if key in UNISEX_KEYS[lang]:
        return "Unisex"
    return "Female" if key in _FEMALE_KEYS[lang] else "Male"


# Class hook must match GENDER_CLASS in app.js exactly, or a client re-render
# changes the markup a no-JS reader and the SSR HTML agreed on.
GENDER_CLASS = {
    "Female": "gender-female",
    "Male": "gender-male",
    "Unisex": "gender-unisex",
    "Nonbinary": "gender-nonbinary",
}


def gender_span(label):
    if not label:
        return ""
    return ('<span class="gender ' + GENDER_CLASS[label] + '">'
            + esc(label) + "</span>")

# Pronunciation audio is built by scripts/tts_build.py against the Tencent TTS
# API and committed under site/assets/audio, because CI has no API key. build.py
# only reads the manifest; when it is absent the pages render without speaker
# buttons, so a fresh checkout still builds end to end.
def load_audio_manifest():
    path = os.path.join(SITE, "assets", "data", "audio-manifest.json")
    if not os.path.exists(path):
        return {}
    with open(path, encoding="utf-8") as f:
        return json.load(f).get("items", {})


AUDIO = load_audio_manifest()


def clip_url(lang, kind, key):
    """Manifest lookup for any culture. kind is 's' (surname) or 'g' (given)."""
    return AUDIO.get(f"{lang}:{kind}:{key}", "")


def audio_url(kind, hanzi):
    """Chinese lookup, kept as a thin wrapper so the call sites read the same."""
    return clip_url("zh", kind, hanzi)


def _with_audio(data, lang, keyfield):
    """Shallow-copy a culture library and attach each entry's clip URL ('' when
    the manifest has none), so app.js never needs a second fetch. The logical
    key uses the stable romanised identity, which also de-duplicates shared
    readings (e.g. two kanji spelled the same way share one Japanese clip).

    Given names additionally carry their gender label; surnames stay ungendered.
    """
    def tag(kind, items):
        out = []
        for x in items:
            y = dict(x)
            y["au"] = clip_url(lang, kind, x[keyfield])
            if kind == "g":
                y["gender"] = entry_gender(lang, keyfield, x)
            out.append(y)
        return out
    return {"surnames": tag("s", data["surnames"]),
            "female": tag("g", data["female"]),
            "male": tag("g", data["male"])}


def chinese_with_audio():
    return _with_audio(CH, "zh", "hanzi")


def japanese_with_audio():
    return _with_audio(JA, "ja", "romaji")


def korean_with_audio():
    return _with_audio(KOREAN, "ko", "roman")


def speak_svg():
    # Inline SVG only: the CSP allows no icon font or image host.
    return ('<svg viewBox="0 0 24 24" width="18" height="18" aria-hidden="true" '
            'focusable="false">'
            '<path d="M4 9v6h4l5 4V5L8 9H4z" fill="currentColor"/>'
            '<path d="M16 8.5a4.5 4.5 0 0 1 0 7" fill="none" stroke="currentColor" '
            'stroke-width="1.8" stroke-linecap="round"/>'
            '<path d="M18.5 6a8 8 0 0 1 0 12" fill="none" stroke="currentColor" '
            'stroke-width="1.8" stroke-linecap="round"/></svg>')


def speak_button(urls, label_name):
    """One button for one or more clips (a generated full name plays surname
    then given name). data-speak carries root-absolute URLs joined by '|'."""
    return ('<button class="speak" type="button" aria-label="Play pronunciation of '
            + esc(label_name) + '" data-speak="' + esc("|".join(urls)) + '">'
            + speak_svg() + "</button>")

# The tag vocabulary the AI studio offers, per culture. A single list was wrong:
# "Native Korean" is meaningless under Japanese, "Warrior" has no Chinese entries
# and "Jewel" has no Japanese ones, so the chips promised filters the data could
# not answer. Each chip carries the data tags it stands for (the API matches on
# those, never on the chip id) and only appears under the culture it belongs to.
AI_TAGS = {
    "chinese": [
        ("classic", "Classic", ["classic"]),
        ("modern", "Modern", ["modern"]),
        ("nature", "Nature", ["nature", "water", "sky", "season", "moon", "stars"]),
        ("literary", "Literary", ["literary", "poetic", "myth", "dream"]),
        ("virtue", "Virtue", ["virtue", "peace", "blessing", "family"]),
        ("jewel", "Jewel", ["jewel", "color", "beauty"]),
        ("gentle", "Gentle", ["gentle", "joy"]),
        ("rare", "Rare", []),
        ("short", "Short", []),
    ],
    "japanese": [
        ("classic", "Classic", ["classic"]),
        ("modern", "Modern", ["modern"]),
        ("nature", "Nature", ["nature", "season", "weather", "water", "sky"]),
        ("flower", "Flower", ["flower"]),
        ("warrior", "Warrior", ["warrior"]),
        ("poetic", "Poetic", ["poetic", "literary", "feeling"]),
        ("light", "Light", ["light", "stars", "moon"]),
        ("rare", "Rare", []),
        ("short", "Short", []),
    ],
    "korean": [
        ("modern", "Modern", ["modern"]),
        ("classic", "Classic", ["classic"]),
        ("native", "Native Korean", ["native"]),
        ("unisex", "Unisex", ["unisex"]),
        ("rare", "Rare", []),
        ("short", "Short", []),
    ],
    # Elf has no given-name tags; its chips are the syllable families, which is
    # the only choice the generator actually makes.
    "elf": [
        ("high", "High elf", ["high"]),
        ("wood", "Wood elf", ["wood"]),
        ("dark", "Dark elf", ["dark"]),
        ("sea", "Sea elf", ["sea"]),
    ],
}

AI_CULTURES = [
    ("chinese", "Chinese", "One syllable of surname, one or two of given name"),
    ("japanese", "Japanese", "Surname plus a given name with its reading"),
    ("korean", "Korean", "One syllable of surname, two of given name"),
    ("elf", "Elf", "An opening and an ending from the syllable families"),
]


# ------------------------------------------------- server-rendered results
#
# Every page used to ship an empty <div id="results"> and fill it in JavaScript,
# which meant the HTML a crawler (and a reader without JS) received contained
# zero names, the content these pages exist for was, in the only sense that
# matters to a search engine, not written. These helpers render the first batch
# into the document at build time; the browser takes over from there.
#
# The markup must match app.js nameCard / listRow byte for byte, or the first
# interaction would visibly reflow the page.

ELF_BRIDGE = {"high": "l", "wood": "r", "dark": "l", "sea": "n"}
VOWELS = "aeiouy"

# How many list rows the build writes into the HTML. Every current list fits
# inside this cap (the largest is the 166-name Japanese boy list): a name that
# only exists after "Show more" is invisible to a crawler that does not run
# JavaScript, and the title promises a count the document should actually carry.
# "Show more" still appears for any future list longer than the cap.
SSR_LIST_LIMIT = 200


def elf_name(family, pre, suf):
    """Same syllable rules as elfName() in app.js, minus the randomness."""
    a = pre["syl"].lower()
    b = suf["syl"]
    last, first = a[-1], b[0].lower()
    if last == first:
        body = a + b[1:]
    elif len(b) > 2 and a[-2:] == b[:2].lower():
        body = a + b[2:]
    elif last in VOWELS and first in VOWELS:
        body = a + ELF_BRIDGE.get(family["id"], "l") + b
    else:
        body = a + b
    return body[:1].upper() + body[1:]


def elf_items(count, family_id="high"):
    """Walk the prefix x suffix grid instead of sampling it, so the build is
    reproducible and the URL and the HTML agree."""
    fams = ELF["families"]
    fam = next((f for f in fams if f["id"] == family_id), fams[0])
    out, seen = [], set()
    for pre in fam["prefixes"]:
        for suf in fam["suffixes"]:
            if len(out) >= count:
                return out
            name = elf_name(fam, pre, suf)
            if name in seen:
                continue
            seen.add(name)
            out.append({"name": name, "roman": fam["label"],
                        "meaning": pre["gloss"] + " · " + suf["gloss"],
                        "tags": [], "copy": name, "rarity": "common"})
    return out


def elf_items_multi(count):
    """Same interleave as runList() for the "All families" view: a slice of each
    family in turn, so the list reads as four traditions rather than one."""
    fams = ELF["families"]
    per = -(-count // len(fams))
    out = []
    for fam in fams:
        out.extend(elf_items(per, fam["id"]))
    return out[:count]


def shelf_items():
    """Elf on the Shelf: the name, where it comes from, the sort of elf it suits."""
    return [{"hanzi": x["name"], "pinyin": x.get("origin", ""), "meaning": x["note"],
             "rarity": x["vibe"], "rank": None} for x in SHELF["names"]]


def top_surnames_html(limit=20):
    """The ranked head of the surname list, inlined on the hub page.

    Same markup and column order as the full list so the two pages look like
    one library, not two designs."""
    rows = sorted([x for x in CH["surnames"] if x.get("rank")], key=lambda x: x["rank"])[:limit]
    head = ('<div class="row row-head"><span>Surname</span><span>Meaning</span>'
            "<span>Rank</span></div>")
    body = "".join(
        '<div class="row"><span class="cell"><span class="han">' + esc(x["hanzi"])
        + '</span><span class="py">' + esc(x["pinyin"]) + "</span></span>"
        + '<span class="gl">' + esc(x["meaning"]) + "</span>"
        + '<span class="rk">#' + str(x["rank"]) + "</span></div>"
        for x in rows
    )
    return '<div class="listwrap">' + head + body + "</div>"


def name_grid(entries, filter_key=None):
    """Shared two-line grid: big script, small Latin reading.

    Used by the katakana table and the Chinese transliteration table, which is
    why the class is neutral, the same markup, two scripts."""
    cells = "".join(
        '<div class="name-item"><span class="k">' + esc(e["big"]) + "</span>"
        '<span class="l">' + esc(e["latin"]) + " · " + esc(e["small"]) + "</span></div>"
        for e in entries
    )
    attr = ' data-filter-list="' + filter_key + '"' if filter_key else ""
    return '<div class="name-grid"' + attr + ">" + cells + "</div>"


def kana_grid(entries):
    """The checked spellings, as a scannable grid."""
    return name_grid([{"big": e["kana"], "latin": e["latin"], "small": e["kind"]} for e in entries])


def translit_grid(entries):
    """The checked transliterations, with the pinyin already divided into
    syllables and a plain-English reading beside it.

    The divisions are not decoration: where the syllable boundary falls is the
    thing an English reader gets wrong, and a list that prints only "Màikè'ěr"
    leaves them to guess. The data-* attributes are what the lookup card reads
    when someone types a name, so the card and the table can never disagree."""
    cells = []
    for e in entries:
        syl = pinyin.split(e["pinyin"])
        divided = "-".join(syl)
        read = pinyin.reading_of(e["pinyin"])
        cells.append(
            '<div class="name-item" data-hanzi="' + esc(e["hanzi"]) + '"'
            ' data-pinyin="' + esc(divided) + '"'
            ' data-reading="' + esc(read) + '"'
            ' data-latin="' + esc(e["latin"]) + '"'
            ' data-kind="' + esc("Surname" if e["kind"] == "surname" else "Given name") + '"'
            ' data-syllables="' + str(len(syl)) + '">'
            '<span class="k">' + esc(e["hanzi"]) + "</span>"
            '<span class="l">' + esc(divided) + " · " + esc(read) + "</span></div>"
        )
    return '<div class="name-grid" data-filter-list="translit">' + "".join(cells) + "</div>"


def lookup_card(entry):
    """The result panel above the table: what a visitor came for, in one place.

    Server-rendered with a real example so the page has content with JavaScript
    off; filter.js swaps the same four fields when a name matches."""
    syl = pinyin.split(entry["pinyin"])
    return (
        '<div class="lookup-card" id="translit-lookup" aria-live="polite">'
        '<div class="lookup-hit" data-lookup-hit>'
        '<p class="lookup-kicker">Standard transliteration</p>'
        '<p class="lookup-hanzi" lang="zh-Hans" data-field="hanzi">' + esc(entry["hanzi"]) + "</p>"
        '<p class="lookup-line">Pinyin <b data-field="pinyin">' + esc("-".join(syl)) + "</b></p>"
        '<p class="lookup-line">Say it <b data-field="reading">' + esc(pinyin.reading_of(entry["pinyin"]))
        + "</b></p>"
        '<p class="lookup-meta"><span data-field="latin">' + esc(entry["latin"]) + "</span> · "
        '<span data-field="kind">' + esc("Surname" if entry["kind"] == "surname" else "Given name")
        + "</span> · <span data-field=\"syllables\">" + str(len(syl))
        + (" syllable" if len(syl) == 1 else " syllables") + "</span></p>"
        "</div>"
        '<div class="lookup-miss" data-lookup-miss hidden>'
        '<p class="lookup-kicker">Not in the checked list</p>'
        '<p class="lookup-miss-line">That spelling is not one of the 143 forms here. '
        "The table below still has every checked transliteration, and a name that is not "
        "in it is not a name you should invent, the characters were fixed by convention.</p>"
        '<p class="lookup-miss-line">If you need a name rather than a sound, '
        '<a href="{{ROOT}}">build a real Chinese name</a> from the surname and given-name '
        "library, or read <a href=\"{{ROOT}}chinese-names/\">how a Chinese name is built</a>.</p>"
        "</div></div>"
    )


def pinyin_sounds_html():
    """The letters that do not sound the way an English reader expects.

    A table, not prose: this is the reference part of the page, and the same
    sound appears in dozens of the names above it."""
    rows = [
        ("x", "“sh” with the lips spread and the tongue forward", "Xī 希", "shee"),
        ("q", "“ch”, but lighter — never “kw”", "Qiáo 乔", "chyow"),
        ("j", "“j” as in jeep", "Jié 杰", "jyeh"),
        ("zh", "“j” with the tongue curled back", "Zhān 詹", "jahn"),
        ("ch", "“ch” with the tongue curled back", "Chá 查", "chah"),
        ("sh", "“sh” with the tongue curled back", "Shǐ 史", "shir"),
        ("c", "“ts” as in cats", "Cí 茨", "tsuh"),
        ("z", "“ds” as in kids", "Zī 兹", "dzuh"),
        ("r", "between English r and the zh above", "Ruì 瑞", "rway"),
        ("ü", "“ee” with the lips rounded", "Lǜ 吕", "lyoo"),
        ("e", "“uh” as in the", "Kè 克", "kuh"),
        ("-i after z c s", "not “ee”, a flat “uh”", "Sī 斯", "suh"),
        ("ao", "“ow” as in now", "Bǎo 保", "bow"),
        ("ai", "“eye”", "Mài 迈", "my"),
        ("ou", "“oh”", "Lóu 娄", "loh"),
        ("ian", "“yen”", "Lián 连", "lyen"),
        ("iong", "“yong”", "Qióng 琼", "chyong"),
        ("er", "“ar” as in car", "Ěr 尔", "ar"),
    ]
    body = "".join(
        '<div class="row"><span class="cell"><span class="han">' + esc(letter) + "</span></span>"
        '<span class="gl">' + esc(sound) + "</span>"
        '<span class="ex"><span class="han">' + esc(word) + '</span> <span class="py">'
        + esc(say) + "</span></span></div>"
        for letter, sound, word, say in rows
    )
    head = ('<div class="row row-head"><span>Written</span><span>Sounds like</span>'
            "<span>Example</span></div>")
    return '<div class="listwrap soundwrap">' + head + body + "</div>"


def kana_payload():
    """The checked spellings, inline: the converter must work with no network
    call, and the same dictionary that renders the table is the one it looks up."""
    data = json.dumps([{"latin": e["latin"], "kana": e["kana"]} for e in KANA],
                      ensure_ascii=False, separators=(",", ":")).replace("<", "\\u003c")
    return '<script type="application/json" id="nf-kana">' + data + "</script>"


def converter_tool():
    return (
        '<section class="tool">'
        '<form id="convert-form">'
        '<div class="tool-bar">'
        '<div class="field" style="flex:1 1 320px">'
        '<label class="field-label" for="latin-name">Your name in Latin letters</label>'
        '<input class="search" id="latin-name" type="text" placeholder="Michael Smith" '
        'autocomplete="off" spellcheck="false" required>'
        "</div>"
        '<button class="btn" type="submit">Convert</button>'
        "</div>"
        "</form>"
        '<div class="tool-head">'
        '<p class="tool-status" id="convert-status">Type a name, the katakana updates as you type.</p>'
        '<button class="linkbtn" id="convert-copy" type="button">Copy</button>'
        "</div>"
        '<div class="convert-out"><span class="convert-kana" data-kana>—</span></div>'
        '<p class="hint tool-note">Runs entirely in your browser: no account, no API call, and the same '
        "input always gives the same output.</p>"
        "</section>"
    )


def top_surnames_ja_html(limit=20):
    """The head of the Japanese surname list, inlined on the hub page.

    The array is stored in frequency order, which is why this prints a position
    rather than a claimed rank."""
    rows = JA["surnames"][:limit]
    head = ('<div class="row row-head"><span>Surname</span><span>Meaning</span>'
            "<span>Order</span></div>")
    body = "".join(
        '<div class="row"><span class="cell"><span class="han">' + esc(x["kanji"])
        + '</span><span class="py">' + esc(x["romaji"]) + "</span></span>"
        + '<span class="gl">' + esc(x["meaning"]) + "</span>"
        + '<span class="rk">#' + str(i) + "</span></div>"
        for i, x in enumerate(rows, start=1)
    )
    return '<div class="listwrap">' + head + body + "</div>"


# The same surname under the systems an English reader actually meets: Mandarin
# pinyin (mainland, the standard), Wade-Giles (older, still used in Taiwan),
# Cantonese (Hong Kong and many overseas families), Hokkien (Singapore,
# Malaysia). Only variants that are well established are listed, a guessed
# romanization is worse than none.
SURNAME_VARIANTS = [
    ("王", "Wáng", "Wong (Cantonese), Ong (Hokkien)"),
    ("李", "Lǐ", "Lee (Cantonese, and the usual spelling abroad)"),
    ("张", "Zhāng", "Chang (Wade-Giles), Cheung (Cantonese)"),
    ("刘", "Liú", "Lau (Cantonese)"),
    ("陈", "Chén", "Chan (Cantonese), Tan (Hokkien)"),
    ("杨", "Yáng", "Yeung (Cantonese), Yong (Hokkien)"),
    ("黄", "Huáng", "Wong (Cantonese)"),
    ("赵", "Zhào", "Chiu (Cantonese), Chao (Wade-Giles)"),
    ("吴", "Wú", "Ng (Cantonese), Goh (Hokkien)"),
    ("周", "Zhōu", "Chow (Cantonese), Chou (Wade-Giles)"),
    ("徐", "Xú", "Hsu (Wade-Giles), Tsui (Cantonese)"),
    ("孙", "Sūn", "Suen (Cantonese)"),
    ("马", "Mǎ", "Mah (Cantonese)"),
    ("朱", "Zhū", "Chu (Wade-Giles)"),
    ("胡", "Hú", "Woo (Cantonese)"),
    ("郭", "Guō", "Kwok (Cantonese), Kuo (Wade-Giles)"),
    ("何", "Hé", "Ho (Cantonese)"),
    ("高", "Gāo", "Ko (Cantonese), Kao (Wade-Giles)"),
    ("林", "Lín", "Lam (Cantonese), Lim (Hokkien)"),
    ("罗", "Luó", "Lo (Cantonese), Law (Cantonese)"),
    ("郑", "Zhèng", "Cheng (Wade-Giles)"),
    ("梁", "Liáng", "Leung (Cantonese)"),
    ("谢", "Xiè", "Tse (Cantonese), Hsieh (Wade-Giles)"),
    ("蔡", "Cài", "Choi (Cantonese), Tsai (Wade-Giles)"),
    ("叶", "Yè", "Yip (Cantonese), Yeh (Wade-Giles)"),
]


def variant_list_html():
    items = "".join(
        f'<li><strong>{esc(h)} {esc(p)}</strong> — {esc(v)}</li>' for h, p, v in SURNAME_VARIANTS
    )
    return '<ul>' + items + "</ul>"


SITE_INDEX = [    ("AI", [
        ("/ai-name-generator/", "AI name generator"),
        ("/name-review/", "Review an existing name"),
    ]),
    ("Chinese", [
        ("/", "Chinese name generator"),
        ("/chinese-names/", "Chinese names and meanings"),
        ("/chinese-last-names/", "Chinese surnames"),
        ("/chinese-girl-names/", "Chinese girl names"),
        ("/chinese-boy-names/", "Chinese boy names"),
        ("/your-name-in-chinese/", "My name in Chinese"),
        ("/chinese-name-check/", "How to check a Chinese name"),
    ]),
    ("Japanese", [
        ("/japanese-names/", "Japanese names and meanings"),
        ("/japanese-last-names/", "Japanese last names"),
        ("/japanese-girl-names/", "Japanese girl names"),
        ("/japanese-boy-names/", "Japanese boy names"),
        ("/japanese-name-generator/", "Japanese name generator"),
        ("/japanese-girl-name-generator/", "Japanese girl name generator"),
        ("/japanese-name-converter/", "Your name in Japanese"),
    ]),
    ("Elf", [
        ("/elf-names/", "Elf names"),
        ("/elf-name-generator/", "Elf name generator"),
        ("/high-elf-names/", "High elf names"),
        ("/wood-elf-names/", "Wood elf names"),
        ("/dark-elf-names/", "Dark elf names"),
        ("/night-elf-names/", "Night elf names"),
        ("/elf-on-the-shelf-names/", "Elf on the Shelf names (the Christmas toy)"),
    ]),
    ("Korean", [
        ("/korean-names/", "Korean names and meanings"),
        ("/korean-male-names/", "Korean male names"),
        ("/korean-female-names/", "Korean female names"),
        ("/korean-name-generator/", "Korean name generator"),
        ("/korean-male-name-generator/", "Korean male name generator"),
        ("/korean-female-name-generator/", "Korean female name generator"),
        ("/your-name-in-korean/", "Your name in Korean"),
    ]),
    ("Nonbinary", [
        ("/nonbinary-names/", "Nonbinary names"),
    ]),
    ("This site", [
        ("/about/", "About Namefolk"),
        ("/pricing/", "Pricing — free AI allowances and optional credit packs" if AI_STUDIO else "Pricing — nothing for sale yet"),
        ("/privacy/", "Privacy"),
        ("/terms/", "Terms of use"),
    ]),
]


def site_index_html(current_path):
    """A complete index on the home page.

    Every page on the site is reachable from here in one hop. Without it, half
    the pages were only reachable from their parent section, which means the
    home page passed nothing to them and a crawler had to guess the shape of
    the site from the sitemap alone.
    """
    groups = []
    for title, links in SITE_INDEX:
        links = [(href, label) for href, label in links
                 if AI_STUDIO or href not in AI_PATHS]
        items = "".join(
            f'<li><a href="{ROOT_TOKEN}{href.lstrip("/")}">{esc(label)}</a></li>'
            for href, label in links if href != current_path
        )
        if not items:
            continue
        groups.append('<div><p class="caps">' + esc(title) + "</p><ul>" + items + "</ul></div>")
    return '<div class="index-grid">' + "".join(groups) + "</div>"


def night_items(count=100):
    """Night elf names: a night or moonlit opening taken from the dark and high
    sets, closed with a star, radiance or tide ending.

    A cross rather than a copy of an existing family, so this page does not
    repeat the dark elf list, the whole point is that night and dark elves are
    different traditions and should not read the same."""
    fams = {f["id"]: f for f in ELF["families"]}
    openings = ([(fams["dark"], p) for p in fams["dark"]["prefixes"]]
                + [(fams["high"], p) for p in fams["high"]["prefixes"]])
    endings = fams["high"]["suffixes"] + fams["sea"]["suffixes"]
    out, seen = [], set()
    for pf, pre in openings:
        for suf in endings:
            name = elf_name(pf, pre, suf)
            if name in seen:
                continue
            seen.add(name)
            out.append({"name": name, "roman": "Night elf",
                        "meaning": pre["gloss"] + " · " + suf["gloss"],
                        "tags": [], "copy": name, "rarity": "common"})
            if len(out) >= count:
                return out
    return out


def top_surnames_ko_html(limit=20):
    """The twenty surnames you will actually meet, in frequency order."""
    rows = KOREAN["surnames"][:limit]
    head = ('<div class="row row-head"><span>Surname</span><span>Meaning</span><span>Rank</span></div>')
    body = "".join(
        '<div class="row"><span class="cell"><span class="han">' + esc(x["hangul"])
        + '</span><span class="py">' + esc(x["roman"]) + "</span></span>"
        + '<span class="gl">' + esc(x["meaning"]) + "</span>"
        + '<span class="rk">#' + str(x.get("rank", "")) + "</span></div>"
        for x in rows
    )
    return '<div class="listwrap">' + head + body + "</div>"


def top_given_html(pool, script_key, roman_key, limit=12):
    """The head of a given-name library, inlined as a small table on a hub page.

    Only entries tagged common are shown; they stay in library order, so the
    number is a position in this table rather than a claimed national rank."""
    rows = [x for x in pool if x.get("rarity") == "common"][:limit]
    head = ('<div class="row row-head row-plain"><span>Name</span><span>Meaning</span>'
            "<span>No.</span></div>")
    body = "".join(
        '<div class="row row-plain"><span class="cell"><span class="han">' + esc(x[script_key])
        + '</span><span class="py">' + esc(x[roman_key]) + "</span></span>"
        + '<span class="gl">' + esc(x["meaning"]) + "</span>"
        + '<span class="rk">#' + str(i) + "</span></div>"
        for i, x in enumerate(rows, start=1)
    )
    return '<div class="listwrap">' + head + body + "</div>"


def list_items(cfg):
    """The same ordered source app.js builds for list mode."""
    src = cfg.get("source")
    if src == "nb":
        return [{"name": x["name"], "say": x["say"],
                 "meaning": x["meaning"] + " — " + x["origin"],
                 "lean": x["lean"], "style": x["style"],
                 "common": x["common"], "gender": "Nonbinary"} for x in NB["names"]]
    if src == "shelf":
        return shelf_items()
    if src == "cn-surnames":
        return [{"hanzi": x["hanzi"], "pinyin": x["pinyin"], "meaning": x["meaning"],
                 "rarity": x.get("rarity", "common"), "rank": x.get("rank"),
                 "au": audio_url("s", x["hanzi"])}
                for x in CH["surnames"]]
    if src == "cn-given":
        pool = CH["male"] if cfg.get("gender") == "male" else CH["female"]
        return [{"hanzi": x["hanzi"], "pinyin": x["pinyin"], "meaning": x["meaning"],
                 "rarity": x.get("rarity", "common"), "rank": None,
                 "au": audio_url("g", x["hanzi"]),
                 "gender": entry_gender("zh", "hanzi", x)} for x in pool]
    if src == "kr-given":
        pool = KOREAN["male"] if cfg.get("gender") == "male" else KOREAN["female"]
        return [{"hanzi": x["hangul"], "pinyin": x["roman"], "meaning": x["meaning"],
                 "rarity": x.get("rarity", "common"), "rank": None,
                 "au": clip_url("ko", "g", x["roman"]),
                 "gender": entry_gender("ko", "roman", x)} for x in pool]
    if src == "jp-given":
        pool = JA["male"] if cfg.get("gender") == "male" else JA["female"]
        return [{"hanzi": x["kanji"], "pinyin": x["romaji"], "meaning": x["meaning"],
                 "rarity": x.get("rarity", "common"), "rank": None,
                 "au": clip_url("ja", "g", x["romaji"]),
                 "gender": entry_gender("ja", "romaji", x)} for x in pool]
    return [{"hanzi": x["kanji"], "pinyin": x["romaji"], "meaning": x["meaning"],
             "rarity": x.get("rarity", "common"), "rank": None,
             "au": clip_url("ja", "s", x["romaji"])} for x in JA["surnames"]]


def gender_pool(cfg, female, male):
    """Mirror the client's givenPool selection exactly, so the SSR seed batch
    and the first client roll draw from the same pool. 'any' (the default on
    the main generators) keeps both; a gendered generator page presets one."""
    gender = (cfg.get("gender") or "any")
    if gender == "female":
        return female
    if gender == "male":
        return male
    return female + male


def gen_items(cfg, count=12):
    """A deterministic first batch for the generator pages.

    app.js keeps this batch until the visitor asks for another one, so the first
    paint is stable and the source contains twelve real names instead of a
    spinner. Picking by stride spreads the surnames rather than repeating one.
    """
    mode = cfg.get("mode")
    if mode == "elf-gen":
        return elf_items(count)
    if mode == "kr-full":
        surnames, givens = KOREAN["surnames"], gender_pool(cfg, KOREAN["female"], KOREAN["male"])
        out = []
        for i in range(count):
            s = surnames[i % len(surnames)]
            g = givens[(i * 13) % len(givens)]
            speak = [u for u in (clip_url("ko", "s", s["roman"]),
                                 clip_url("ko", "g", g["roman"])) if u]
            out.append({"name": s["hangul"] + g["hangul"],
                        "roman": s["roman"] + " " + g["roman"],
                        "meaning": g["meaning"], "tags": (g.get("tags") or [])[:3],
                        "copy": s["hangul"] + g["hangul"] + " (" + s["roman"] + " " + g["roman"] + ")",
                        "rarity": g.get("rarity", "common"),
                        "gender": entry_gender("ko", "roman", g),
                        "speak": speak})
        return out
    if mode == "jp-full":
        surnames, givens = JA["surnames"], gender_pool(cfg, JA["female"], JA["male"])
        out = []
        for i in range(count):
            s = surnames[i % len(surnames)]
            g = givens[(i * 13) % len(givens)]
            speak = [u for u in (clip_url("ja", "s", s["romaji"]),
                                 clip_url("ja", "g", g["romaji"])) if u]
            out.append({"name": s["kanji"] + g["kanji"],
                        "roman": s["romaji"] + " " + g["romaji"],
                        "meaning": g["meaning"], "tags": (g.get("tags") or [])[:3],
                        "copy": s["kanji"] + g["kanji"] + " (" + s["romaji"] + " " + g["romaji"] + ")",
                        "rarity": g.get("rarity", "common"),
                        "gender": entry_gender("ja", "romaji", g),
                        "speak": speak})
        return out
    surnames = CH["surnames"] if mode == "cn-full" else None
    givens = gender_pool(cfg, CH["female"], CH["male"])
    out = []
    for i in range(count):
        s = surnames[i % len(surnames)]
        g = givens[(i * 13) % len(givens)]
        speak = [u for u in (audio_url("s", s["hanzi"]),
                             audio_url("g", g["hanzi"])) if u]
        out.append({"name": s["hanzi"] + g["hanzi"],
                    "roman": s["pinyin"] + " " + g["pinyin"],
                    "meaning": g["meaning"], "tags": (g.get("tags") or [])[:3],
                    "copy": s["hanzi"] + g["hanzi"] + " (" + s["pinyin"] + " " + g["pinyin"] + ")",
                    "rarity": g.get("rarity", "common"),
                    "gender": entry_gender("zh", "hanzi", g),
                    "speak": speak})
    return out


def nb_rows(items):
    """The nonbinary list's row: name, say + usage class, meaning + origin, then
    the reading and the commonness in the third column.

    The JS builder (nbRow in app.js) must produce byte-identical markup or the
    first filter interaction silently reflows the list."""
    return "".join(
        '<div class="row row-nb"><span class="cell"><span class="han">' + esc(o["name"])
        + '</span><span class="py">' + esc(o["say"]) + " · " + esc(o["style"])
        + "</span>" + gender_span(o.get("gender"))
        + '</span><span class="gl">' + esc(o["meaning"])
        + '</span><span class="rk"><span class="rk-lean">' + esc(o["lean"])
        + '</span><span class="rk-n">' + esc(o["common"]) + "</span></span></div>"
        for o in items
    )


def ssr_rows(items):
    return "".join(
        '<div class="row"><span class="cell"><span class="han">' + esc(o["hanzi"])
        + '</span><span class="py">' + esc(o["pinyin"]) + "</span>"
        + (speak_button([o["au"]], o["hanzi"]) if o.get("au") else "")
        + gender_span(o.get("gender"))
        + '</span><span class="gl">' + esc(o["meaning"]) + "</span>"
        + '<span class="rk">' + ("#" + str(o["rank"]) if o.get("rank") else esc(o.get("rarity", ""))) + "</span></div>"
        for o in items
    )


def ssr_cards(items):
    out = []
    for o in items:
        tags = "".join('<span class="tag">' + esc(t) + "</span>" for t in (o.get("tags") or [])[:3])
        out.append(
            '<article class="namecard">'
            + gender_span(o.get("gender"))
            + '<button class="copy" type="button" aria-label="Copy name" data-copy="'
            + esc(o.get("copy") or o["name"]) + '">Copy</button>'
            '<span class="nm">' + esc(o["name"]) + "</span>"
            '<span class="rm">'
            + (speak_button(o["speak"], o["name"]) if o.get("speak") else "")
            + esc(o["roman"]) + "</span>"
            '<span class="mn">' + esc(o["meaning"]) + "</span>"
            '<span class="tags">' + tags + "</span></article>"
        )
    return "".join(out)


def ai_library():
    """The data the AI studio is allowed to pick from, written to
    site/assets/data/library.json for both sides to read.

    One file, two readers: the Pages Function uses it to build the candidate
    list and to rebuild the chosen name from its own copy of the reading and the
    meaning, and the browser uses it when the model is unavailable. The model
    never receives the authority to write a name — only to point at an index in
    this file."""
    def given(items, gender, name_key, roman_key):
        return [{"name": x[name_key], "roman": x[roman_key], "meaning": x["meaning"],
                 "tags": x.get("tags") or [], "gender": gender,
                 "rarity": x.get("rarity") or "common"} for x in items]

    def surnames(items, name_key, roman_key):
        return [{"name": x[name_key], "roman": x[roman_key], "meaning": x["meaning"]}
                for x in items]

    return {
        "version": 1,
        "note": ("Generated by scripts/build.py from src/data/*.json. Every name here is a "
                 "library entry with its own reading and meaning; the model selects, it does "
                 "not write."),
        "tags": {cid: [{"id": i, "label": l, "matches": m} for i, l, m in tags]
                 for cid, tags in AI_TAGS.items()},
        "cultures": {
            "chinese": {
                "label": "Chinese",
                "surnames": surnames(CH["surnames"], "hanzi", "pinyin"),
                "given": given(CH["male"], "male", "hanzi", "pinyin")
                         + given(CH["female"], "female", "hanzi", "pinyin"),
            },
            "japanese": {
                "label": "Japanese",
                "surnames": surnames(JA["surnames"], "kanji", "romaji"),
                "given": given(JA["male"], "male", "kanji", "romaji")
                         + given(JA["female"], "female", "kanji", "romaji"),
            },
            "korean": {
                "label": "Korean",
                "surnames": surnames(KOREAN["surnames"], "hangul", "roman"),
                "given": given(KOREAN["male"], "male", "hangul", "roman")
                         + given(KOREAN["female"], "female", "hangul", "roman"),
            },
            "elf": {
                "label": "Elf",
                "families": [{"id": f["id"], "label": f["label"],
                              "prefixes": [{"syl": p["syl"], "gloss": p["gloss"]}
                                           for p in f["prefixes"]],
                              "suffixes": [{"syl": p["syl"], "gloss": p["gloss"]}
                                           for p in f["suffixes"]]}
                             for f in ELF["families"]],
            },
        },
    }


def ssr_payload(items):
    """The seed batch as JSON, so the client rehydrates the exact cards the
    server rendered instead of drawing a different first batch."""
    if not items:
        return ""
    data = json.dumps(items, ensure_ascii=False, separators=(",", ":")).replace("<", "\\u003c")
    return '<script type="application/json" id="nf-initial">' + data + "</script>"


EMPTY_RESULTS = re.compile(r'<div id="results"([^>]*)></div>')


def with_results(tool_html, inner, count, payload=""):
    m = EMPTY_RESULTS.search(tool_html)
    if not m:
        return tool_html
    return tool_html.replace(
        m.group(0),
        '<div id="results"' + m.group(1) + ' data-ssr="' + str(count) + '">' + inner + "</div>" + payload,
    )


def esc(s):
    return (s.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
            .replace('"', "&quot;"))


def section(title, body_html, h_level=2, wide=False):
    """A numbered section. `wide` opts out of the two-column text flow: anything
    holding a table, a price grid or the interest form needs the full measure."""
    cls = ' class="sec-wide"' if wide else ""
    return f"<section{cls}><h{h_level}>{esc(title)}</h{h_level}><div class=\"sec-body\">{body_html}</div></section>"


def p(text):
    return f"<p>{text}</p>"


def faq_block(items):
    if not items:
        return ""
    rows = "".join(
        f"<details><summary>{esc(q)}</summary><p>{a}</p></details>"
        for q, a in items
    )
    return f'<section class="faq"><h2>Questions</h2><div class="faq-body">{rows}</div></section>'


def related_block(links):
    if not links:
        return ""
    cards = "".join(
        f'<a class="rel" href="{ROOT_TOKEN}{href.lstrip("/")}"><span class="t">{esc(t)}</span>'
        f'<span class="d">{esc(d)}</span></a>'
        for t, d, href in links
    )
    return f'<section class="related"><h2>Go deeper</h2><div class="related-grid">{cards}</div></section>'


def crumbs(trail, root):
    parts = []
    for label, href in trail:
        if href is None:
            parts.append(f"<span>{esc(label)}</span>")
        else:
            # "/" means Home: from a one-level page that is "../", from the root
            # page "./". Never an absolute "/"; that leaves the site over file://.
            target = (root or "./") if href == "/" else root + href.lstrip("/")
            parts.append(f'<a href="{target}">{esc(label)}</a>')
    return '<span class="sep">/</span>'.join(parts)


def jsonld_blocks(page):
    blocks = []
    crumb_items = []
    for i, (label, href) in enumerate(page["trail"], start=1):
        crumb_items.append({
            "@type": "ListItem",
            "position": i,
            "name": label,
            "item": (BASE + href) if href else page["canonical"],
        })
    blocks.append({
        "@context": "https://schema.org",
        "@type": "BreadcrumbList",
        "@id": page["canonical"] + "#breadcrumb",
        "itemListElement": crumb_items,
    })
    if page["faq"]:
        blocks.append({
            "@context": "https://schema.org",
            "@type": "FAQPage",
            "mainEntity": [
                {"@type": "Question", "name": q,
                 "acceptedAnswer": {"@type": "Answer", "text": re.sub("<[^>]+>", "", a)}}
                for q, a in page["faq"]
            ],
        })
    if page.get("itemlist") and (page.get("itemlist_items") or page.get("ssr_items")):
        entries = []
        source_items = page.get("itemlist_items") or page.get("ssr_items")
        for i, o in enumerate(source_items[:SSR_LIST_LIMIT], start=1):
            label = o.get("hanzi")
            if label:
                label = label + (" " + o["pinyin"] if o.get("pinyin") else "")
            else:
                label = o.get("name", "")
            if o.get("meaning"):
                label = label + " — " + o["meaning"]
            entries.append({"@type": "ListItem", "position": i, "name": label})
        blocks.append({
            "@context": "https://schema.org",
            "@type": "ItemList",
            "name": page["h1"],
            "url": page["canonical"],
            "numberOfItems": len(source_items),
            "itemListElement": entries,
        })
    # One Organization node, on every page, carrying the same @id so the blocks
    # resolve to one entity instead of one per URL. sameAs points at the only
    # off-site accounts this project actually has: the GitHub profile and the
    # open Chinese-surnames dataset (CC BY 4.0) that the surname page links to.
    blocks.append({
        "@context": "https://schema.org",
        "@type": "Organization",
        "@id": BASE + "/#organization",
        "name": "Namefolk",
        "url": BASE + "/",
        "description": ("Namefolk is a tool that generates Chinese names, Japanese names, Korean names and elf names "
                        "from checked libraries, with the reading and the meaning printed next to every name."),
        "email": "support@namefolk.app",
        "sameAs": ["https://github.com/WraithN",
                   "https://github.com/WraithN/chinese-surnames"],
    })
    if page["path"] == "/":
        blocks.append({
            "@context": "https://schema.org",
            "@type": "WebSite",
            "@id": BASE + "/#website",
            "name": "Namefolk",
            "url": BASE,
            "description": page["desc"],
            "inLanguage": "en",
            "publisher": {"@id": BASE + "/#organization"},
        })
        blocks.append({
            "@context": "https://schema.org",
            "@type": "WebApplication",
            "name": "Chinese name generator",
            "applicationCategory": "UtilitiesApplication",
            "operatingSystem": "Any",
            "url": BASE,
            "offers": {"@type": "Offer", "price": "0", "priceCurrency": "USD"},
        })
    # The other blocks have no date field, so the page itself carries it: the
    # same date as the footer and the sitemap lastmod, never a separate one.
    blocks.append({
        "@context": "https://schema.org",
        "@type": "WebPage",
        "@id": page["canonical"] + "#webpage",
        "url": page["canonical"],
        "name": page["title"],
        "description": page["desc"],
        "inLanguage": "en",
        "isPartOf": {"@id": BASE + "/#website"},
        "publisher": {"@id": BASE + "/#organization"},
        "dateModified": page_date(page["path"]),
        "breadcrumb": {"@id": page["canonical"] + "#breadcrumb"},
    })
    return "\n".join(
        '<script type="application/ld+json">' + json.dumps(b, ensure_ascii=False) + "</script>"
        for b in blocks
    )


# ---------------------------------------------------------------- tool markup

def chips(name, options, current):
    btns = "".join(
        f'<button class="chip" type="button" aria-pressed="{"true" if v == current else "false"}">{esc(l)}</button>'
        for l, v in options
    )
    return f'<div class="chips" data-chips="{name}">{btns}</div>'


def tool_generate(mode, count, extra_fields="", note="", results_class="results"):
    return (
        '<section class="tool">'
        '<div class="tool-rail">'
        f'<div class="tool-bar">{extra_fields}'
        f'<button class="btn" id="go" type="button">Generate {count} names</button>'
        "</div>"
        '<div class="tool-head"><p class="tool-status" id="status"></p></div>'
        "</div>"
        f'<div class="tool-main"><div id="results" class="{results_class}"></div></div>'
        f'<p class="hint tool-note">{note}</p>'
        "</section>"
    )


def analytics_block():
    """Page-view analytics. Each provider is emitted only when its id is set,
    so an empty configuration still ships zero third-party scripts."""
    parts = []
    if CF_ANALYTICS_TOKEN:
        parts.append(
            '<script defer src="https://static.cloudflareinsights.com/beacon.min.js" '
            "data-cf-beacon='{\"token\": \"" + CF_ANALYTICS_TOKEN + "\"}'></script>"
        )
    if PVUV_SITE_ID:
        # data-cookieless="always": no cookies and no local storage. The
        # visitor/session ids are random per page load and live in memory only,
        # so two visits cannot be joined. data-sensors="off": no motion sensors.
        parts.append(
            '<script defer src="https://www.pvuv.ai/f.js" '
            'data-api="https://in.pvuv.ai" data-site="' + PVUV_SITE_ID + '" '
            'data-cookieless="always" data-sensors="off"></script>'
        )
    return "\n".join(parts) + ("\n" if parts else "")


INTEREST_CTA = "Tell me when it exists"


def interest_box(feature, options=None):
    """One email field, used by the results block and by the pricing page.

    This site sells nothing yet: the only thing a visitor can do is say which
    unbuilt feature they want. Everything here is opt-in, one address, and the
    page says what is stored.
    """
    fid = "email-" + feature
    if options:
        picker = (
            f'<label class="interest-label" for="feature-{feature}">Which one</label>'
            f'<select class="interest-select" id="feature-{feature}" name="feature">'
            + "".join(f'<option value="{v}">{esc(l)}</option>' for v, l in options)
            + "</select>"
        )
        fixed = ""
    else:
        picker = ""
        fixed = f'<input type="hidden" name="feature" value="{feature}">'

    return (
        f'<form class="interest-form" data-interest="{feature}" novalidate>'
        + picker
        + '<label class="interest-label" for="' + fid + '">Your email</label>'
        '<div class="interest-row">'
        f'<input class="interest-input" id="{fid}" type="email" name="email" '
        'placeholder="you@example.com" autocomplete="email" required>'
        f'<button class="btn" type="submit">{INTEREST_CTA}</button>'
        "</div>"
        + fixed
        + '<div class="interest-hp" aria-hidden="true">'
        '<input type="text" name="company" tabindex="-1" autocomplete="off"></div>'
        '<p class="interest-status" data-interest-status role="status" aria-live="polite"></p>'
        '<p class="interest-note">One email if this gets built, nothing else. '
        "The address and the feature you picked are stored until you ask for them to be removed; "
        "no account, no IP, no tracking cookie.</p>"
        "</form>"
    )


# Per-page variants of the interest block. The girl-only Japanese generator and
# the male/female Korean generators sit directly beside their main generator in
# search and share its job; without these, the two pages carried the same
# paragraph verbatim, which reads as a template to a visitor and to a crawler.
INTEREST_VARIANTS = {
    "girl": (
        "The generator pairs a real surname with a feminine given name from the library. It cannot "
        "tell you which reading a Japanese family would actually register for a girl's name, or how the "
        "romanized form will sound read aloud by an English speaker. These are the three checks people ask "
        "for, and none of them exist yet:",
        [
            ("Readings", "Girls' names lean hardest on nanori: 結衣 is Yui, 陽菜 is Hina, and neither reading "
             "follows from the characters alone. The page prints the everyday reading, not every valid one."),
            ("Sound", "Whether a girl's full name stays light when said quickly in Japanese, and whether an "
             "English reader of the romaji lands anywhere near it; the -e and -o endings are where it slips."),
            ("Use", "A name for a daughter is judged differently from a name for a character in a novel — "
             "the check would depend on which one you are choosing for."),
        ],
        "If it is built, the honest version says what it cannot judge. A reading is a household decision as "
        "much as a dictionary one, and how a girl's name will age is not something any tool can see: a name "
        "that sounds fresh this year can date her whole generation by school age.",
    ),
    "male": (
        "The generator pairs one of the twenty most common surnames with a masculine given name from the "
        "library. It cannot tell you whether the hanja behind the hangul carry the sense you want, or how an "
        "English reader will say the romanized spelling. These are the three checks people ask for, and none "
        "of them exist yet:",
        [
            ("Hanja", "A boy's name is where the character choice carries the most weight: 俊 (talented), "
             "浩 (vast), 民 (people). The syllable and its common sense are printed; the hanja are the family's to fix."),
            ("Sound", "How a name with closing syllables (준, 현, 성) lands said fast in Korean, and whether a "
             "non-Korean reader gets the romanization right — ㅓ and ㅡ have no English equivalent."),
            ("Use", "A son's name, a protagonist's name and a pen name are judged by three different "
             "audiences; the check would judge against the one you state."),
        ],
        "If it is built, the honest version says what it cannot judge. A generation syllable (돌림자, dollimja) "
        "is fixed by the family rather than the dictionary, and two names that sound fine alone can collide "
        "with a cousin's — nothing outside the household can settle that.",
    ),
    "female": (
        "The generator pairs one of the twenty most common surnames with a feminine given name from the "
        "library. It cannot tell you which hanja a family would write behind the hangul, or how an English "
        "speaker reading the romanization will land. These are the three checks people ask for, and none of "
        "them exist yet:",
        [
            ("Hanja", "The generator gives the syllable and its common sense — 서연 might be 瑞姸 or 書延. "
             "Which characters a girl's name carries is settled by the family, not by a tool."),
            ("Sound", "How the open syllables of a girl's name (서, 연, 은, 지) flow when said quickly, and "
             "whether an English reader of \"Seoyeon\" gets anywhere near it."),
            ("Use", "A name for a daughter, a character and a pen name are judged by different tests; the "
             "check would be run against the one you state."),
        ],
        "If it is built, the honest version says what it cannot judge. Sibling sets, a shared generation "
        "syllable and how a name sits beside her surname are family knowledge, and a name that is fashionable "
        "this decade can feel dated by the time she is grown.",
    ),
}


def interest_block(culture, variant=None):
    """The demand hook, attached to the name on screen rather than to a pricing page.

    It asks for a want, not a payment: no price, no checkout, no promise of
    delivery. The three checks are the ones people ask for by email, and the
    copy says plainly which part of them cannot be judged from the outside.
    A page that shares a culture with another generator (the girl-only page
    beside its main generator, the male and female pages beside Korean) passes
    a variant so the two pages do not carry the same paragraph word for word.
    """
    if not culture:
        return ""
    if AI_STUDIO and culture in ("zh", "ja", "ko"):
        review_culture = {"zh": "chinese", "ja": "japanese", "ko": "korean"}[culture]
        return (
            f'<aside class="interest" data-interest-block="{culture}">'
            '<p class="interest-kicker">AI review available · human review still planned</p>'
            '<h2 class="interest-h">Is <span data-interest-name>this name</span> right for you?</h2>'
            '<p class="interest-lead">The <a href="' + ROOT_TOKEN + 'name-review/#' + review_culture + '">'
            "AI name review</a> assesses the name against the use you choose, a person, a character or a brand — "
            "and keeps checked library facts separate from its opinion. It cannot certify dialect homophones, "
            "every Japanese reading, Korean hanja meaning from Hangul or your family's own rules.</p>"
            '<ul class="interest-list">'
            "<li><strong>Use the AI report for fit.</strong> It gives concrete strengths, watchouts and questions "
            "to ask a native speaker; review and generator free allowances are separate.</li>"
            "<li><strong>Use this form for the planned human review.</strong> Leave an address if you want a person "
            "to check the sound and family context more deeply when that service exists.</li>"
            "</ul>"
            '<p class="interest-caveat">The AI report is a second opinion, not a cultural ruling or a name-safety '
            "guarantee. Cantonese, Hokkien, Hakka and other language contexts still need a speaker of the language "
            "your family actually uses.</p>"
            + interest_box("name-review")
            + "</aside>"
        )
    # One block per culture: the checks differ by naming tradition, and a
    # Chinese-only paragraph reused on the Japanese, Korean and elf generators
    # tells a visitor (and a crawler) that the page is boilerplate; it reads
    # as "reads well in Mandarin" next to an elf name.
    blocks = {
        "zh": (
            "The generator ranks a name by what its characters mean. It cannot "
            "know your family, and it will happily hand you a name that reads well in Mandarin and badly in "
            "the language your child will actually grow up speaking. These are the three checks people ask "
            "for, and none of them exist yet:",
            [
                ("Homophones", "The obvious Mandarin collisions, and, for a child growing up "
                 "abroad: how the romanized name sounds said out loud in English."),
                ("Family fit", "字辈 characters, sibling pairs, characters the family already "
                 "uses, and names already taken in the household."),
                ("Use", "A person, a character in a book, a brand: the same name is judged "
                 "differently, and it would be judged against the one you state."),
            ],
            "If it is built, the honest version says what it cannot judge. Pun "
            "judgment depends on the dialect a family actually speaks: Cantonese, Hokkien and Hakka do not "
            "agree with Mandarin, and a name that is clean in Beijing can be a joke in Guangzhou.",
        ),
        "ja": (
            "The generator pairs a real surname with a given name from the library. It cannot "
            "tell you which reading a Japanese family would actually register, or how the romanized name "
            "will land when someone reads it aloud in English. These are the three checks people ask "
            "for, and none of them exist yet:",
            [
                ("Readings", "The same kanji can be read more than one way, and a name-only reading "
                 "(nanori) is a household choice. The generator prints the common reading, not every valid one."),
                ("Sound", "How the full name lands said quickly in Japanese, and how it sounds when an "
                 "English speaker reads the romanization aloud — long vowels and the -e and -o endings are "
                 "where it usually goes wrong."),
                ("Use", "A person, a character in a book, a brand: the same name is judged "
                 "differently, and it would be judged against the one you state."),
            ],
            "If it is built, the honest version says what it cannot judge. A reading is a family "
            "decision as much as a dictionary one, and the kanji a family registers may not be the ones a tool "
            "would guess: a name that sounds current for one generation can read dated to the next, and "
            "nothing outside the family can settle which is right.",
        ),
        "ko": (
            "The generator pairs one of the twenty most common surnames with a given name from the "
            "library. It cannot tell you which hanja a family would write behind the hangul, or how the "
            "romanized spelling will read to someone who does not know Korean. These are the three checks people ask "
            "for, and none of them exist yet:",
            [
                ("Hanja", "The generator prints the syllable and its common sense. The actual characters "
                 "are chosen by the family at birth, and one syllable can stand for several: 서 can be 瑞, 書 or 序."),
                ("Sound", "How the full name sounds said quickly in Korean, and whether an English speaker "
                 "reading the romanization will land anywhere near it, the ㄹ and the tense consonants have "
                 "no English equivalent."),
                ("Use", "A person, a character in a book, a brand: the same name is judged "
                 "differently, and it would be judged against the one you state."),
            ],
            "If it is built, the honest version says what it cannot judge. A generation syllable "
            "(돌림자, dollimja) is fixed by the family rather than the dictionary, and romanization systems "
            "disagree: the same hangul can be spelled two ways and both will appear on documents.",
        ),
        "elf": (
            "The generator builds a name from syllables, so it can tell you what the parts mean. It "
            "cannot tell you whether the name fits the culture you are building, or whether it will blur into "
            "the other names around it. These are the three checks people ask for, and none of them exist yet:",
            [
                ("Consistency", "One syllable family per culture or faction. Mixing High and Dark in one "
                 "people reads as noise rather than variety, the generator cannot know which one you are building."),
                ("Sayability", "How the name holds up when a reader or a table says it aloud, and whether "
                 "two names in the same cast stop being distinguishable — Aelthil and Vaelthil blur at speed."),
                ("Use", "A player character, a novel, a brand: the same name is judged differently, and "
                 "it would be judged against the one you state."),
            ],
            "If it is built, the honest version says what it cannot judge. An elf name is only elf-like "
            "against a setting: D&D drow, Skyrim's Dunmer and Tolkien's Sindarin each follow their own conventions, "
            "and a tool that promises a “real” elf name is describing its own library, not a rule.",
        ),
    }
    lead, checks, caveat = blocks["zh"]
    if culture in ("ja", "ko", "elf"):
        lead, checks, caveat = blocks[culture]
    if variant and variant in INTEREST_VARIANTS:
        lead, checks, caveat = INTEREST_VARIANTS[variant]
    checks_html = "".join(
        f"<li><strong>{esc(title)}.</strong> {esc(body)}</li>" for title, body in checks
    )
    data_attr = culture + ("-" + variant if variant else "")
    return (
        f'<aside class="interest" data-interest-block="{esc(data_attr)}">'
        '<p class="interest-kicker">Not built yet · leave an address to ask for it</p>'
        '<h2 class="interest-h">Is <span data-interest-name>this name</span> right for you?</h2>'
        f'<p class="interest-lead">{esc(lead)}</p>'
        f'<ul class="interest-list">{checks_html}</ul>'
        f'<p class="interest-caveat">{esc(caveat)}</p>'
        + interest_box("name-review")
        + "</aside>"
    )


def tool_list(source, gender=None, placeholder="moon, jade, Yǔ…", lean=False,
              note=None, head=None, sort_field=True):
    search = (
        '<div class="field"><label class="field-label" for="q">Search by meaning or sound</label>'
        f'<input class="search" id="q" type="search" placeholder="{placeholder}" autocomplete="off"></div>'
    )
    lean_field = ""
    if lean:
        lean_field = (
            '<div class="field field-wide"><span class="field-label">Reads as</span>'
            + chips("lean", [("All", "all"), ("Neutral", "neutral"),
                             ("Masculine", "masculine"), ("Feminine", "feminine")], "all")
            + "</div>"
        )
    letter_field = (
        '<div class="field field-wide"><span class="field-label">First letter</span>'
        f'{chips("initial", [("All", "any")] + [(l, l) for l in "ABCDEFGHIJKLMNOPQRSTUVWXYZ"], "any")}'
        "</div>"
    )
    sort_html = (
        '<div class="field"><span class="field-label">Order</span>'
        '<div class="chips" data-chips="sort"></div></div>'
    ) if sort_field else ""
    return (
        '<section class="tool">'
        '<div class="tool-rail">'
        f'<div class="tool-bar tool-bar-stack">{search}{lean_field}{letter_field}{sort_html}</div>'
        '<div class="tool-head"><p class="tool-status" id="tally"></p></div>'
        "</div>"
        '<div class="tool-main">'
        '<div class="listwrap">'
        '<div class="row row-head' + (" row-nb" if lean else "") + '"><span>Name</span><span>'
        + (head or "Meaning") + "</span><span>"
        + ("Reads as<br>common" if lean else "Frequency") + "</span></div>"
        '<div id="results"></div>'
        "</div>"
        '<div class="tool-foot"><button class="btn btn-ghost" id="more" type="button" hidden>Show more</button></div>'
        "</div>"
        '<p class="hint tool-note">'
        + (note or "Every row shows the characters, the romanized reading, and what the characters mean.")
        + "</p>"
        "</section>"
    )


def tool_shelf_list():
    return (
        '<section class="tool">'
        '<div class="tool-rail">'
        '<div class="tool-bar tool-bar-stack">'
        '<div class="field"><label class="field-label" for="q">Search a name, or the sort of elf</label>'
        '<input class="search" id="q" type="search" placeholder="sparkle, mischief, quiet" autocomplete="off"></div>'
        '<div class="field field-wide"><span class="field-label">Who it is for</span>'
        '<div class="chips" data-chips="vibe"></div></div>'
        "</div>"
        '<div class="tool-head"><p class="tool-status" id="tally"></p></div>'
        "</div>"
        '<p class="hint">Here for a fantasy elf rather than the Christmas scout? The <a href="' + ROOT_TOKEN + 'elf-name-generator/">elf name generator</a> builds Tolkien-style names instead.</p>'
        '<div class="tool-main">'
        '<div class="listwrap">'
        '<div class="row row-head"><span>Name</span><span>What it suits</span><span>For</span></div>'
        '<div id="results" class="shelf-results"></div>'
        "</div>"
        '<div class="tool-foot"><button class="btn btn-ghost" id="more" type="button" hidden>Show more</button></div>'
        "</div>"
        '<p class="hint tool-note">Each row gives the name, where it comes from, and the sort of elf it suits. '
        "Pick by behavior, not by sound.</p>"
        "</section>"
    )


# Top-nav IA. Each culture is a disclosure: the summary names the culture, the
# panel lists its generator first (the entry people actually look for) then the
# hub and the lists. Everything is server-rendered <details> markup, so the
# whole menu works with JavaScript disabled; app.js only adds single-open and
# outside-click/Escape behavior on top.
NAV_TREE = [
    ("Chinese names", "Chinese", "/chinese", [
        ("/", "Chinese name generator"),
        ("/chinese-names/", "Chinese names overview"),
        ("/chinese-last-names/", "Chinese surnames"),
        ("/chinese-girl-names/", "Chinese girl names"),
        ("/chinese-boy-names/", "Chinese boy names"),
        ("/your-name-in-chinese/", "Your name in Chinese"),
        ("/chinese-name-check/", "Check a Chinese name"),
    ]),
    ("Japanese names", "Japanese", "/japanese", [
        ("/japanese-name-generator/", "Japanese name generator"),
        ("/japanese-girl-name-generator/", "Japanese girl name generator"),
        ("/japanese-names/", "Japanese names overview"),
        ("/japanese-last-names/", "Japanese last names"),
        ("/japanese-girl-names/", "Japanese girl names"),
        ("/japanese-boy-names/", "Japanese boy names"),
        ("/japanese-name-converter/", "Your name in Japanese"),
    ]),
    ("Korean names", "Korean", "/korean", [
        ("/korean-name-generator/", "Korean name generator"),
        ("/korean-male-name-generator/", "Korean male name generator"),
        ("/korean-female-name-generator/", "Korean female name generator"),
        ("/korean-names/", "Korean names overview"),
        ("/korean-male-names/", "Korean male names"),
        ("/korean-female-names/", "Korean female names"),
        ("/your-name-in-korean/", "Your name in Korean"),
    ]),
    ("Elf names", "Elf", "/elf", [
        ("/elf-name-generator/", "Elf name generator"),
        ("/elf-names/", "Elf names overview"),
        ("/high-elf-names/", "High elf names"),
        ("/wood-elf-names/", "Wood elf names"),
        ("/dark-elf-names/", "Dark elf names"),
        ("/night-elf-names/", "Night elf names"),
        ("/elf-on-the-shelf-names/", "Elf on the Shelf names"),
    ]),
]

CHEVRON_SVG = (
    '<svg class="chev" viewBox="0 0 16 16" width="11" height="11" aria-hidden="true" focusable="false">'
    '<path d="M4 6l4 4 4-4" fill="none" stroke="currentColor" stroke-width="1.6" '
    'stroke-linecap="round" stroke-linejoin="round"/></svg>'
)


def nav_html(page):
    root = "" if page["dir"] == "" else "../"
    cur = page["path"]

    def href_to(href):
        return (root or "./") if href == "/" else root + href.lstrip("/")

    nav_class = "topnav topnav-ai" if AI_STUDIO else "topnav"
    parts = [f'<nav class="{nav_class}" aria-label="Sections">']
    for index, (label, short, prefix, children) in enumerate(NAV_TREE):
        # The home page is itself the Chinese generator, so it highlights the
        # Chinese disclosure even though its path is "/".
        active = cur.startswith(prefix) or (prefix == "/chinese" and cur == "/")
        links = "".join(
            "<li>"
            f'<a href="{href_to(href)}"{" aria-current=\"page\"" if href == cur else ""}>'
            f"{esc(text)}</a></li>"
            for href, text in children
        )
        culture_last = (
            " nav-culture-last"
            if AI_STUDIO and index == len(NAV_TREE) - 1 else ""
        )
        parts.append(
            f'<details class="nav-drop{culture_last}{" is-active" if active else ""}">'
            f'<summary class="nav-sum"><span class="nav-long">{esc(label)}</span>'
            f'<span class="nav-short">{esc(short)}</span>{CHEVRON_SVG}</summary>'
            f'<div class="nav-panel"><ul>{links}</ul></div>'
            "</details>"
        )
    if AI_STUDIO:
        ai_active = cur in ("/ai-name-generator/", "/name-review/")
        children = (
            ("/ai-name-generator/", "AI name generator"),
            ("/name-review/", "Review an existing name"),
        )
        links = "".join(
            "<li>"
            f'<a href="{root + href.lstrip("/")}"'
            f'{" aria-current=\"page\"" if href == cur else ""}>{text}</a></li>'
            for href, text in children
        )
        parts.append(
            f'<details class="nav-drop nav-ai-names{" is-active" if ai_active else ""}">'
            '<summary class="nav-sum"><span class="nav-long">AI names</span>'
            f'<span class="nav-short">AI</span>{CHEVRON_SVG}</summary>'
            f'<div class="nav-panel"><ul>{links}</ul></div></details>'
        )
    parts.append("</nav>")
    return "".join(parts)


def ai_tabs_html(page):
    """Direct, tab-shaped switch between the two AI tools.

    These are ordinary links rather than ARIA tabs: each tool has its own URL,
    title and static HTML, and the switch works without JavaScript.
    """
    if not AI_STUDIO or page["path"] not in ("/ai-name-generator/", "/name-review/"):
        return ""
    root = "" if page["dir"] == "" else "../"
    tabs = (
        ("/ai-name-generator/", "Name generator"),
        ("/name-review/", "Review a name"),
    )
    links = "".join(
        f'<a class="ai-tab" href="{root + href.lstrip("/")}"'
        f'{" aria-current=\"page\"" if href == page["path"] else ""}>{label}</a>'
        for href, label in tabs
    )
    return f'<nav class="ai-tabs" aria-label="AI name tools">{links}</nav>'


def tool_elf_night():
    return (
        '<section class="tool">'
        '<div class="tool-rail">'
        '<div class="tool-head"><p class="tool-status" id="status"></p></div>'
        "</div>"
        '<div class="tool-main"><div id="results" class="results"></div></div>'
        '<p class="hint tool-note">Each name pairs a nocturnal opening with a luminous ending; the line under it reads both parts.</p>'
        "</section>"
    )


def tool_elf_list():
    fams = [("All families", "all")] + [(f["label"], f["id"]) for f in ELF["families"]]
    return (
        '<section class="tool">'
        '<div class="tool-rail">'
        f'<div class="tool-bar"><div class="field"><span class="field-label">Family</span>'
        f'{chips("family", fams, "all")}</div></div>'
        '<div class="tool-head"><p class="tool-status" id="status"></p></div>'
        "</div>"
        '<div class="tool-main"><div id="results" class="results"></div></div>'
        '<p class="hint tool-note">Each name is built from two syllables; the line under it reads the two parts.</p>'
        "</section>"
    )


# ---------------------------------------------------------------- pages

PAGES = []

PAGES.append({
    "path": "/",
    "dir": "",
    "title": "Chinese Name Generator: Surname & Given Name, With Meanings",
    "desc": ("Build a Chinese name from a real surname list and a given name that fits, then read what every "
             "character means. Free, instant, no sign-up."),
    "h1": "Chinese name generator",
    "lead": ("Pick a surname, pick a given name, and see the characters, the reading and the meaning — "
             "the three things a Chinese name actually has to get right."),
    "mode": "cn-full",
    "modecfg": {"mode": "cn-full", "count": 12},
    "interest": "zh",
    "tool": tool_generate(
        "cn-full", 12,
        extra_fields=(
            '<div class="field"><span class="field-label">Given name for</span>'
            f'{chips("gender", [("Any", "any"), ("Girl", "female"), ("Boy", "male")], "any")}</div>'
            '<div class="field"><span class="field-label">How common</span>'
            f'{chips("rarity", [("Any", "any"), ("Common", "common"), ("Rare", "rare")], "any")}</div>'
        ),
        note="Everything comes from a local name library — no AI call per name, so it is instant."
    ),
    "sections": [
        section("What makes a Chinese name work", """
<p>A Chinese name is short and has three parts that have to agree with each other.</p>
<ol>
<li><strong>The surname comes first.</strong> 李雨萱 is surnamed Li and called Yuxuan. In English you would write it Yuxuan Li, so the order flips depending on who is reading it.</li>
<li><strong>Given names are one or two characters.</strong> Two is the modern default in mainland China; one character reads as older or more formal. This generator only produces two-character given names, which is what most people searching for a Chinese name actually want.</li>
<li><strong>Characters carry meaning, sound carries tone.</strong> A name is chosen for both: the characters should mean something decent, and the whole name should not sound like an unfortunate homophone.</li>
</ol>
<p>That last point is where most generators fall over. Random combinations of pretty characters produce names that a Chinese speaker immediately reads as a joke — 史珍香 is a well-known example of characters chosen without checking the sound.</p>
"""),
        section("How this generator picks names", """
<p>Two lists do the work: a surname list and a given-name list, each entry carrying characters, pinyin, a meaning gloss, a gender lean and a rarity tag.</p>
<ul>
<li><strong>Surnames are weighted by real frequency.</strong> Wang, Li and Zhang come up far more often than Wei or Xue, because that is how the population is actually distributed, the top 20 names cover a large share of 1.4 billion people.</li>
<li><strong>Given names are picked from a curated set, not assembled letter by letter.</strong> Every entry was written as a name a person could plausibly carry, with a meaning that explains both characters.</li>
<li><strong>Nothing is invented when you click Generate.</strong> The generator is a weighted random draw over the library, so it returns the same name twice rather than producing a string no Chinese speaker would recognize.</li>
</ul>
<p>Switch the <em>How common</em> filter to <em>Rare</em> if you want names that stand out; the rare pool leans toward literary and classical characters.</p>
"""),
        section("Reading the pinyin", """
<p>Pinyin is written with tone marks in this library: <em>Lǐ</em> is the third tone, <em>Wáng</em> the second. Tones are not decoration — <em>mǎi</em> (buy) and <em>mài</em> (sell) differ only by tone.</p>
<p>If you need the name without diacritics, for a passport, a form, an email signature — drop the marks and use <em>Li Yuxuan</em>. Do not drop the space: <em>Li</em> is the surname, <em>Yuxuan</em> the given name, and mashing them into <em>Liyuxuan</em> makes the surname ambiguous.</p>
"""),
        section("Everything on this site", """
<p>Every page, in one place. The sections are independent, a Chinese name and an elf name are not variations of each other, but all of them share the same rule: no invented meanings, no model writing the names, and a reading printed next to every name.</p>
""" + site_index_html("/") ),
    ],
    "faq": [
        ("Is this a real Chinese name?",
         "The surname is real and common, and the given name is a name people actually carry. What it is not is a registered name for a specific person; it is a plausible, defensible combination. If you are choosing a name for yourself, have a native speaker read it aloud before you commit."),
        ("Can I use one of these as my own Chinese name?",
         "Yes, that is what most people use this for. Keep the surname first, keep the tones, and check the full name for homophones: say it out loud next to your own language's sounds and ask a Chinese speaker whether it reads as anything unintended."),
        ("Why does the meaning only describe the given name?",
         "Surnames are inherited, not chosen — nobody picked 王 for its meaning of 'king'. So the meaning line explains the given name, and the surname is shown with its reading instead."),
        ("Is it free?",
         "Yes. Generating names, reading the meanings and copying a shortlist costs nothing and needs no account."),
    ],
    "related": [
        ("Chinese surnames", "The surname list, with pinyin and meaning", "/chinese-last-names/"),
        ("Chinese girl names", "Given names with a feminine lean", "/chinese-girl-names/"),
        ("Chinese boy names", "Given names with a masculine lean", "/chinese-boy-names/"),
        ("Japanese name generator", "The same approach, for Japanese names", "/japanese-name-generator/"),
        ("Elf name generator", "Names from four syllable families, on demand", "/elf-name-generator/"),
    ],
})

PAGES.append({
    "path": "/chinese-last-names/",
    "dir": "chinese-last-names",
    "title": "Common Chinese Surnames: 109 Last Names With Meanings",
    "desc": ("109 Chinese surnames ranked by how common they are, with characters, pinyin, meaning and the "
             "English spellings you actually see (Lee, Chang, Wong)."),
    "h1": "Chinese surnames: 109 common last names with meanings",
    "lead": ("In Chinese, surname is 姓 (xìng). Chinese surnames are one character each, inherited, and "
             "written before the given name. The same family turns up as Lee and Li, Chang and Zhang, Wong "
             "and Huang, one name, four romanization systems. Here are the 109 most common Chinese "
             "surnames, with the characters, the reading and the meaning."),
    "mode": "list",
    "modecfg": {"mode": "list", "source": "cn-surnames"},
    "tool": tool_list("cn-surnames"),
    "sections": [
        section("The Chinese surnames list, and how to read it", """
<p>The table above is the <strong>Chinese surnames list</strong> for this site: 109 surnames, ordered by how many people carry them. Each row gives the character, the pinyin reading with tone marks, a plain-English gloss and a frequency marker — <strong>#1</strong> to <strong>#20</strong> for the surnames whose place in the national frequency table is well established, and a common, mid or rare tag for the rest.</p>
<p>Use the search box for a meaning or a sound (<em>jade</em>, <em>Wang</em>), the first-letter chips to jump to a letter, and the order control to switch between frequency and pinyin. Every character also has a pronunciation button, so you can hear the tone before you say the name aloud.</p>
<p>The twenty most common Chinese surnames are written out with their meanings <strong>further down this page</strong>; what follows first is what a surname is and why one family can appear as Lee, Li and Wong.</p>
"""),
        section("What a Chinese surname is, and why it is also Lee, Chang and Wong", """
<p>There are thousands of Chinese surnames, but the distribution is extremely top-heavy: the twenty most common ones cover roughly half the population, and the top hundred cover the large majority. That is why a name generator leaning on Wang, Li, Zhang, Liu and Chen feels realistic; it is.</p>
<p>A Chinese surname is inherited rather than chosen, which is why the meaning column here glosses the character instead of explaining a choice nobody made. The Chinese last names on this page are ordered by how often they are carried, so the top of the list is the list you will actually meet.</p>
<p>Three things trip up English speakers:</p>
<ul>
<li><strong>The surname is written first.</strong> 王小明 is surnamed Wang. Translators often flip it to Xiaoming Wang for English readers, which is a formatting choice, not a different name.</li>
<li><strong>One sound, several characters.</strong> Zhang can be 张 or 章; Xiao can be 肖 or 萧; Ji can be 纪 or 吉. The pinyin does not tell you which one you have met, the characters do.</li>
<li><strong>Compound surnames exist.</strong> Most surnames are one character, but a small group take two: 欧阳, 司马, 上官, 诸葛. They are rare and instantly recognizable as such.</li>
</ul>
<p>Historically 姓 and 氏 were different things — 姓 marked a lineage, 氏 a branch or territory, but in modern usage 姓 simply means surname, and the two words are used interchangeably.</p>
"""),
        section("The 20 most common Chinese surnames, with readings and meanings", """
<p>The first twenty entries in the list above carry a rank, taken from the current frequency table for the People's Republic of China. Rank is a rough ordering, not an exact count: the top few names are separated by fractions of a percent, and the ordering shifts slowly between censuses.</p>
<p>The top three are 王 (Wáng, king or royal), 李 (Lǐ, plum tree) and 张 (Zhāng, to open, to spread out). They are followed by 刘 (Liú, an old battle-axe), 陈 (Chén, to lay out or old), 杨 (Yáng, poplar), 黄 (Huáng, yellow), 赵 (Zhào) and 吴 (Wú), both ancient state names, and 周 (Zhōu, a circle or all around).</p>
<p>Eleven to twenty keep the same register: 徐 (Xú, slow, unhurried), 孙 (Sūn, grandchild), 马 (Mǎ, horse), 朱 (Zhū, vermilion red), 胡 (Hú, beard or wild), 郭 (Guō, the outer city wall), 何 (Hé, to carry), 高 (Gāo, tall), 林 (Lín, forest) and 罗 (Luó, a net).</p>
<p>Read the twenty as a group and the pattern is plain: almost none of them is a compliment. Two are state names, one is a wall, one a forest, two are trees, one an animal, two are colors. A surname recorded what a family was known by, a place, a trade, a thing, which is why the glosses read flat beside a given name, where the wish is placed.</p>
<p>Ranking matters for one practical reason. If you are picking a surname for a character, a common one reads as an ordinary person and a rare one reads as a deliberate choice. If you are transliterating your own name into a Chinese surname, the most common characters are also the easiest for others to write from memory.</p>
<p>Once you have a surname, the <a href="{{ROOT}}">Chinese name generator</a> pairs it with a given name from the same library and prints the character, the reading and the meaning together.</p>
"""),
        section("Choosing between characters", """
<p>When two surnames share a reading, the choice is usually fixed by family, not preference. The exceptions are people who changed their surname, or who chose a Chinese name for themselves — there, pick the character whose meaning you can defend, because someone will ask.</p>
<p>王 for 'king', 文 for 'literary', 高 for 'tall', 康 for 'health', 安 for 'calm', these read as deliberate. 朱 is vermilion, 黄 is yellow, 白 is white; color surnames are common and unremarkable, not poetic.</p>
"""),
        section("Surname, last name, family name: one list, three words", """
<p>Surname, last name and family name are not three things. They are three English words for one Chinese word: <strong>姓</strong> (xìng). The only difference is which tradition you learned the naming vocabulary in — <em>last name</em> comes from the western habit of writing the family name second, which is exactly why it is called "last" and exactly what Chinese does not do.</p>
<p>Every entry on this page is all three at once: it is the surname a Chinese speaker writes first, the family name inherited from the father in the overwhelming majority of cases, and the last name an English form would put at the end. If you are searching for "Chinese family names", this is the list.</p>
"""),
        section("Chinese surnames and meanings: what the gloss tells you", """
<p>Most Chinese surnames are not poetic, and it is worth saying what they actually are. Three origins cover the majority: <strong>place names</strong> (the state, estate or village a family came from), <strong>titles and offices</strong> held by an ancestor, and <strong>a character borrowed</strong> from an earlier name in the same line.</p>
<p>The meaning column here glosses the character as it is used today. 王 is "king" because that is what the character means and what the title meant, not because every Wang descends from royalty, which would be both unlikely and untraceable after three thousand years. 马 is "horse". 牛 is "ox". A surname built from an animal is a common pattern across many cultures and is not an insult in Chinese.</p>
<p>What the gloss is <em>not</em> is an etymology of your family. Chinese surnames are old enough that most claimed origins are clan legend; the character's meaning is the only part that can be checked.</p>
"""),
        section("The table is also published as open data", """
<p>The same 109 surnames are on GitHub as CSV and JSON, the characters, the pinyin with and without tone marks, the gloss, the frequency rank and the rarity tag — under CC BY 4.0.</p>
<p><a href="https://github.com/WraithN/chinese-surnames">github.com/WraithN/chinese-surnames</a>. Take it if it saves you the transcription, credit the source, and open an issue if a reading is wrong so the fix lands in both places rather than one.</p>
"""),
        section("Why one surname has three English spellings", """
<p>The name on the immigration record, the name on the passport and the name on the restaurant sign can all belong to the same family. Four romanization systems are in use, and which one a family ended up with usually depends on where the paperwork was filed and when.</p>
<ul>
<li><strong>Hanyu Pinyin</strong>, the mainland standard since 1958, and what this page uses: Zhang, Li, Chen, Huang.</li>
<li><strong>Wade-Giles</strong>, the older system, still visible in Taiwan and in anything printed before 1980: Chang, Hsu, Tsai, Hsieh.</li>
<li><strong>Cantonese</strong> — Hong Kong and many overseas families: Wong, Chan, Lee, Ng, Cheung.</li>
<li><strong>Hokkien and other southern systems</strong> — Singapore, Malaysia, the Chinese diaspora in Southeast Asia: Tan for 陈, Lim for 林, Ong for 王.</li>
</ul>
<p>So "Lee" and "Li" are the same surname, "Chang" and "Zhang" are the same surname, and "Wong" and "Huang" are the same surname. If you are searching for a family, search all of them.</p>
""" + variant_list_html() ),
        section("The Hundred Family Surnames, and why the classic order looks wrong", """
<p>For a thousand years the standard introduction to surnames was a primer called <strong>百家姓</strong> (Bǎijiāxìng), "the hundred family surnames": four characters to a line, rhymed, so a child could chant it. It first appears in the Song dynasty, and its opening line gives the date away — <strong>赵 钱 孙 李</strong>, the surname of the imperial house followed by those of the court around it.</p>
<p>The received text carries roughly five hundred surnames, most of them single-character, with around sixty compound names (欧阳, 司马, 上官, 诸葛) at the end. So "hundred" in the title was never a count; it meant "the standard set", the way "the hundred" is used for the people who matter.</p>
<p>That is why the classic order looks arbitrary next to this page. 百家姓 is ordered by politics and by rhyme, not by how many people carry each surname. This list is the opposite: frequency first, so the top of the page is what you will actually meet.</p>
"""),
        section("Three orders, and which one you want", """
<p>A list of Chinese surnames can be sorted three ways, and they answer different questions.</p>
<ul>
<li><strong>By frequency</strong>; this page's default. Answers "what will I actually meet?". The top twenty cover roughly half the population.</li>
<li><strong>By pinyin</strong>, the dictionary order used in indexes, registries and forms. Answers "where do I find this surname on a list?". The <em>Order</em> control above switches to it; tone marks are ignored for sorting, so Wáng and Wāng sit together the way they do in a printed index.</li>
<li><strong>By 百家姓 order</strong> — historical and pedagogical, not useful for lookup, but it is the order a grandparent may expect.</li>
</ul>
<p>If you are building anything that a Chinese reader will search, sort by pinyin. If you are writing or choosing, sort by frequency.</p>
"""),
        section("Where the surnames cluster", """
<p>Chinese surnames are not spread evenly across the country, and the pattern is old enough to be a useful clue when a character's home province matters.</p>
<p>Broadly: <strong>王, 李, 张, 刘, 赵</strong> dominate the north and center; <strong>陈, 林, 黄, 吴</strong> are strongest in Fujian, Guangdong and Taiwan; <strong>梁, 韦, 罗</strong> are more common in the south-west; <strong>马, 韩, 杨</strong> in the north-west. A surname rare nationally can be the most common one in a single county, because a family that settled somewhere stayed there for centuries.</p>
<p>These are broad patterns rather than statistics, the exact percentages move with every census and differ between the mainland, Taiwan and the diaspora. Treat them as a hint, not a fact about any individual.</p>
"""),
    ],
    "faq": [
        ("How do you say 'surname' in Chinese?",
         "Surname is 姓 (xìng), the family name you inherit from your parents, written first in a Chinese name. In everyday speech people also say 姓氏 (xìngshì) when talking about surnames in general. The surname is not chosen; only the given name is."),
        ("What is the most common Chinese surname?",
         "王 (Wáng), carried by roughly 7% of the population — close to a hundred million people. 李 (Lǐ) is second and 张 (Zhāng) third. Together the top three cover about one person in five, which is why a name generator leaning on them feels realistic."),
        ("What are the most common Chinese surnames?",
         "王 (Wáng), 李 (Lǐ), 张 (Zhāng), 刘 (Liú) and 陈 (Chén), in that order. 杨, 黄, 赵, 吴 and 周 complete the top ten, and the twenty most common surnames cover roughly half the population, which is why the top of the list on this page is the list you will actually meet."),
        ("Do Chinese surnames have meanings?",
         "Each character has a literal gloss — 王 'king', 李 'plum tree', 张 'to open, to spread out', and that is what the meaning column shows. It is the character's dictionary meaning, not a family history: a surname records what a family was once known by, and most claimed clan origins are legend."),
        ("Why is the same Chinese surname spelled differently in English?",
         "Because four romanization systems are in use. Hanyu Pinyin is the mainland standard (Zhang, Li, Huang), Wade-Giles is older and still common in Taiwan (Chang, Hsu, Tsai), Cantonese spellings dominate Hong Kong and many overseas families (Cheung, Lee, Wong), and Hokkien appears in Singapore and Malaysia (Tan, Lim). Lee and Li are one surname; so are Chang and Zhang, and Wong and Huang."),
        ("What are uncommon Chinese last names?",
         "Any surname outside the top few hundred. The rarity column on this page marks common, mid and rare, and those sums it up better than a list could: a surname rare in the national table can still be the most common one in a single county, because a family that settled somewhere stayed for centuries."),
        ("Is a surname the same as a last name or family name?",
         "Yes. All three describe 姓 (xìng), the inherited part of a Chinese name. English uses three words because its own naming history is messier; Chinese has one, and it always comes first."),
        ("How many Chinese surnames are there?",
         "Several thousand are recorded in historical surname dictionaries, but the practical list is far smaller: the top hundred surnames account for the large majority of the population, and anything outside the top three hundred is unusual enough that people comment on it."),
        ("Is 'Li' the same as 'Lee'?",
         "Same Chinese surname, different romanization systems. 李 is Li in pinyin and Lee in older Cantonese or Wade-Giles transliterations, which is why the same family name appears under several spellings outside mainland China."),
        ("Which surname should I use for a character?",
         "Pick by how ordinary you want the character to read. Wang, Li, Zhang, Liu, Chen are the equivalent of Smith and Johnson — no comment invited. A compound surname like Ouyang or Simu announces itself as aristocratic or historical."),
        ("Do Chinese women take their husband's surname?",
         "No — by law a Chinese woman keeps her own surname on marriage, and the couple's children usually take the father's. A married couple with two different surnames is normal in mainland China, Hong Kong and Taiwan; the practice of a wife taking her husband's name belongs to Western usage, not Chinese. The only common exception is a child informally using the mother's surname where the family has no son, which is a family arrangement rather than a rule of law."),
        ("Why do some rows have a rank and others not?",
         "Rank is only shown for the surnames whose position in the frequency table is well established. For the rest, the rarity tag tells you whether the name is common, mid-frequency or rare."),
    ],
    "related": [
        ("Chinese name generator", "Combine a surname with a given name", "/"),
        ("Chinese girl names", "Given names with a feminine lean", "/chinese-girl-names/"),
        ("Chinese boy names", "Given names with a masculine lean", "/chinese-boy-names/"),
        ("Japanese last names", "The same list treatment, for Japanese", "/japanese-last-names/"),
    ],
})

GIRL_TEXT = """
<p>Girls' names in mainland China have moved through clear eras, and the era is readable from the name alone.</p>
<ul>
<li><strong>Mid-century:</strong> 秀英, 桂英, 玉兰, 淑贞 — virtue words paired with flowers or heroism. Still extremely common among women over sixty.</li>
<li><strong>1970s–90s:</strong> 丽, 静, 敏, 芳, 玲 as single characters or in pairs like 丽华, 慧敏. Shorter, plainer, often one character.</li>
<li><strong>2000s onward:</strong> two characters drawn from nature and mood — 雨萱, 若曦, 芷晴, 沐瑶. The characters are literary and the sound is soft.</li>
</ul>
<p>What the eras share is a preference for characters about grace, nature and light: 雅 (refined), 静 (quiet), 婉 (gentle), 萱 (daylily), 瑶 (fine jade), 曦 (morning light).</p>
"""


PAGES.append({
    "path": "/chinese-girl-names/",
    "dir": "chinese-girl-names",
    "title": "Chinese Girl Names: 100 Names for Girls With Meanings",
    "desc": ("Chinese girl names: 100 given names with a feminine lean, each with characters, pinyin and a "
             "plain-language meaning. Search by meaning or by sound."),
    "h1": "Chinese girl names: 100 names for girls with meanings",
    "lead": ("Chinese names for girls, sorted by how the characters read rather than by popularity charts — "
             "100 given names with a feminine lean, each with the pinyin reading and an explanation of what "
             "the two characters mean."),
    "mode": "list",
    "modecfg": {"mode": "list", "source": "cn-given", "gender": "female"},
    "tool": tool_list("cn-given", "female"),
    "sections": [
        section("Three generations of naming style", GIRL_TEXT),
        section("The characters that do the work", """
<p>A girl's name is usually built from one character about bearing and one about image. Learning a dozen characters covers most of the list:</p>
<ul>
<li><strong>雅</strong> refined · <strong>静</strong> quiet · <strong>婉</strong> gentle · <strong>淑</strong> virtuous · <strong>慧</strong> wise</li>
<li><strong>萱</strong> daylily, the flower said to erase sorrow · <strong>兰</strong> orchid · <strong>梅</strong> plum blossom · <strong>荷</strong> lotus · <strong>菊</strong> chrysanthemum</li>
<li><strong>瑶</strong> fine jade · <strong>琪</strong> rare jade · <strong>琳</strong> beautiful jade · <strong>珊</strong> coral</li>
<li><strong>月</strong> moon · <strong>晴</strong> clear sky · <strong>曦</strong> morning light · <strong>雪</strong> snow · <strong>云</strong> cloud</li>
</ul>
<p>Placing a virtue character first and an image character second (静怡, 婉清) reads classic. Reversing it, or pairing two image characters (雨萱, 月华), reads modern and slightly more poetic.</p>
"""),
        section("Check the sound before you commit", """
<p>The single most common mistake is choosing characters one at a time and never saying the pair aloud. Homophone traps are real and memorable: 诗婷 read quickly can sound like 尸停, and any name ending in 香 invites jokes about 屎香.</p>
<p>The safe procedure is short. Write the pinyin with tones, say it three times at conversation speed, then ask a Chinese speaker whether it resembles any everyday word. If it does, swap one character — usually the second one, and repeat.</p>
<p>If you would rather see finished pairs than assemble one, the <a href="{{ROOT}}">Chinese name generator</a> rolls a full name and shows the pinyin with tones.</p>
<div class="note">This list deliberately excludes combinations with known homophone problems. That is also why some pretty character pairs you might expect are missing.</div>
"""),
        section("Girl names, female names, or names for girls?", """
<p>English searchers use four phrasings for the same list: <em>Chinese girl names</em>, <em>Chinese female names</em>, <em>Chinese names for girls</em>, and <em>Chinese women's names</em>. Chinese has one: 女名 (nǚmíng), "female given name". There is no separate naming grammar, a woman's name is not marked, and the same characters can appear in a man's name.</p>
<p>What actually separates them is convention, and convention moves by decade. 秀, 英, 兰 and 芳 cluster in names from the 1950s–70s. 静, 怡, 欣 and 悦 belong to the 1990s. 一诺, 梓涵 and 可欣 read as 2010s. A name that sounds dated to a Chinese speaker is usually a birth year, not a mistake, which is why the tags on this list name an era rather than a rule.</p>
<p>The practical consequence: if you want a name that sounds current, you are looking for the character families a decade is using, not for a feminine suffix. Chinese has none.</p>
<p>A given name is only half of a Chinese name, though. The surname comes first and is fixed by the family, and the ranked list of <a href="{{ROOT}}chinese-last-names/">Chinese surnames</a> covers that half with the reading and the meaning of each.</p>
"""),
    ],
    "faq": [
        ("What are some Chinese names for girls?",
         "The list above holds 100 of them — from modern favourites like 梓涵 (Zǐhán) and 书瑶 (Shūyáo) to mid-century classics like 秀英 (Xiùyīng) and 桂兰 (Guìlán). Each row gives the characters, the pinyin with tones and what the characters mean, so you can choose by meaning, by sound or by era."),
        ("What is the difference between Chinese girl names and Chinese female names?",
         "None. Both translate 女名 (nǚmíng). English has four phrasings for the same list — girl names, female names, names for girls, women's names, and Chinese treats them as one category, marked by convention rather than by grammar."),
        ("Are these names common in China today?",
         "They fall into two groups. Names like 秀英, 丽华, 慧敏 are extremely common but belong to earlier generations; names like 雨萱, 若曦, 芷晴 are common among children born since about 2000. Both are ordinary Chinese names — just from different decades."),
        ("Can a girl's name be used for a boy?",
         "Some characters are neutral — 宇, 晨, 一, 欣, and carry no strong gender signal. Others, like 婉, 淑, 兰, 瑶, are firmly feminine, and a boy with one of those would be commented on. If you want a neutral name, pick from the neutral character list rather than from this page."),
        ("Should the given name be one character or two?",
         "Two is the modern default and the safer choice. One-character given names exist and are perfectly valid, but a large share of the population already uses the most common single characters, so single-character names collide far more often."),
        ("What does the meaning line describe?",
         "It explains the two characters of the given name, not the surname. Surnames are inherited and nobody chose them for their meaning, so glossing them would be misleading in a name-picking context."),
    ],
    "related": [
        ("Chinese name generator", "Pair a given name with a surname", "/"),
        ("Chinese boy names", "The masculine side of the same library", "/chinese-boy-names/"),
        ("Chinese surnames", "Surname list with pinyin and meaning", "/chinese-last-names/"),
        ("Japanese name generator", "Japanese given names and surnames", "/japanese-name-generator/"),
    ],
})

PAGES.append({
    "path": "/chinese-boy-names/",
    "dir": "chinese-boy-names",
    "title": "Chinese Boy Names — Given Names With Meaning and Pinyin",
    "desc": ("Chinese given names with a masculine lean, each with characters, pinyin and a plain-language "
             "meaning. Browse by first letter or search by meaning."),
    "h1": "Chinese boy names",
    "lead": ("Given names with a masculine lean: virtue words, landscape words, and the classical quotations "
             "many of them come from, each with characters and reading."),
    "mode": "list",
    "modecfg": {"mode": "list", "source": "cn-given", "gender": "male"},
    "tool": tool_list("cn-given", "male"),
    "sections": [
        section("What boys' names are built from", """
<p>Boys' names in China draw on a narrower set of themes than girls' names, and the themes are mostly about scale and character:</p>
<ul>
<li><strong>Virtue:</strong> 志 will · 诚 sincerity · 谦 humility · 毅 resolve · 仁 benevolence · 信 trust</li>
<li><strong>Scale:</strong> 宇 universe · 浩 vast · 海 sea · 峰 peak · 山 mountain · 天 sky · 龙 dragon</li>
<li><strong>Light:</strong> 明 bright · 光 light · 晨 dawn · 旭 rising sun · 晖 radiance</li>
<li><strong>Classical sources:</strong> 浩然 from Mencius, 致远 from Zhuge Liang, 修远 from Qu Yuan, 思齐 from the Analects, a name lifted from a line of text reads as educated.</li>
</ul>
<p>The generational pattern is as visible as it is for girls' names: 建国, 志强, 国强 for the mid-century; 伟, 磊, 涛, 峰 as single characters through the 1980s and 90s; 子轩, 浩宇, 泽宇, 亦辰 since 2000.</p>
"""),
        section("How to tell a name from a word", """
<p>Some characters are so common in names that they barely function as words any more: 伟 (great), 磊 (upright stones), 浩 (vast) appear in names constantly and rarely in conversation. Others are ordinary nouns — 石 stone, 江 river, 林 forest, and a name built from them reads plainer, almost rustic.</p>
<p>Neither is wrong. A rustic name is a legitimate register, and plenty of real names use 石 or 山. What you want to avoid is mixing registers: a formal classical character next to an everyday one reads as accidental rather than deliberate.</p>
"""),
        section("Gender-neutral options", """
<p>If you need a name that does not commit to a gender, the neutral pool is small but reliable: 一 (one), 欣 (glad), 宇 (universe), 晨 (dawn), 亦 (also), 宁 (peace), 安 (calm), 文 (literary). Two neutral characters together, like 一诺 or 亦辰, work for anyone.</p>
<p>Beware of assuming a character is neutral because it sounds neutral in translation. 涛 and 峰 are overwhelmingly male; 瑶, 婉 and 蕾 overwhelmingly female.</p>
"""),
        section("Which characters make a boy's name sound strong?", """
<p>The English phrasings vary — <em>Chinese boy names</em>, <em>Chinese male names</em>, <em>names for boys</em>, <em>first names for males</em>, but Chinese has one word, 男名 (nánmíng), and one convention. Nothing in the grammar marks a name as male; what marks it is the character set a generation reaches for.</p>
<p><strong>The warrior characters</strong> are a real cluster, and the search that finds this page usually wants them. 武 (wǔ) military, 勇 (yǒng) brave, 毅 (yì) resolute, 刚 (gāng) firm, 锋 (fēng) blade edge, 勋 (xūn) merit, 战 (zhàn) battle, 戈 (gē) halberd.</p>
<p>Use them with restraint. A name is a claim the child has to carry: 战 (battle) is a strong word to hand someone who turns out to be a quiet child, while 毅 (resolute) describes a quality rather than a weapon and ages far better. The pattern that works is one hard character plus one softening one — 毅 + 文, 锋 + 宁 — rather than two from the list above.</p>
"""),
        section("The characters that read male", """
<p>Male given names cluster around a smaller set of characters than people expect, and the set is stable enough to be a signal.</p>
<ul>
<li><strong>Scale and strength</strong> — 伟 (great), 强 (strong), 刚 (firm), 力 (force), 峰 (peak), 涛 (great wave).</li>
<li><strong>Aspiration</strong> — 鹏 (the roc, a bird of enormous wingspan), 浩 (vast), 宇 (universe), 航 (to sail), 翔 (to soar).</li>
<li><strong>Virtue</strong> — 毅 (resolute), 诚 (sincere), 谦 (modest), 信 (trustworthy).</li>
<li><strong>Scholarship</strong> — 文 (letters), 博 (learned), 学 (study), 智 (wisdom).</li>
</ul>
<p>Two of those characters together is a name: 伟强, 浩然, 宇轩, 鹏飞. Three is a slogan. The failure mode in male Chinese names is stacking — 刚强伟 reads less like a name than a list of requirements, and the child carries all of it.</p>
"""),
        section("Picking for the adult, not for the baby", """
<p>A Chinese name is fixed for life and appears on a diploma, a business card and a passport. That changes what "a nice name" means.</p>
<p><strong>Names that age well</strong> tend to be one strong character and one neutral one — 志远, 明轩, 若川, because the strong half does the characterising and the neutral half keeps it sayable at forty. <strong>Names that date</strong> are the ones that were fashionable in a single decade: 建国 and 卫东 read 1960s the way 子轩 and 浩然 read 2010s. Neither is wrong; both are a birth certificate for the era.</p>
<p>If you want a name that reads timeless rather than young, avoid the character currently at the top of the popularity chart and check the pair against a person in their fifties: 志远 works at 8 and at 58; some of the prettiest modern pairs do not.</p>
<p>None of this touches the surname. It is inherited rather than chosen, which is why the ranked list of <a href="{{ROOT}}chinese-last-names/">Chinese surnames</a> is worth reading before the given name rather than after it.</p>
<p>If you want to see either kind on a full name, the <a href="{{ROOT}}">Chinese name generator</a> builds one from this library and writes the character meanings underneath.</p>
"""),
    ],
    "faq": [
        ("Which Chinese characters mean warrior?", "武 (military), 勇 (brave), 毅 (resolute), 刚 (firm), 锋 (blade edge), 勋 (merit) and 战 (battle). They are a real cluster in male names, but 战 and 戈 are heavy for a child: 毅 and 勇 describe a quality, while 战 describes a war."),
        ("Which of these are the most common Chinese boy names?",
         "Across all living generations, 伟, 强, 军, 磊, 涛 and 建国 are the most frequent. Among children born since 2000, 子轩, 浩宇, 宇轩 and 泽宇 dominate. Both lists are represented here, and the era tag on each entry tells you which group it belongs to."),
        ("What does 子 mean at the start of a name?",
         "It is an honorific for a scholar or a noble, and in modern names it simply adds a classical flavour — 子轩, 子墨, 子涵. It is not a word meaning 'son' in this position, so it does not carry a family expectation."),
        ("Can I combine two characters myself?",
         "You can, and people do, but the result is not guaranteed. Two respectable characters can still produce an unfortunate sound, or read as two separate words stuck together. This list only contains pairs that were checked as pairs."),
        ("Do Chinese names have a middle name?",
         "No. A Chinese name is a surname plus a one- or two-character given name, and the given name is a single unit — 浩然 is one name, not a first name plus a middle name."),
    ],
    "related": [
        ("Chinese name generator", "Put a surname in front of a given name", "/"),
        ("Chinese girl names", "The feminine side of the same library", "/chinese-girl-names/"),
        ("Chinese surnames", "Surname list with pinyin and meaning", "/chinese-last-names/"),
        ("Elf names", "For fantasy characters instead", "/elf-names/"),
    ],
})

PAGES.append({
    "path": "/chinese-names/",
    "dir": "chinese-names",
    "title": "Chinese Names and Meanings — How a Name Is Actually Built",
    "desc": ("How a Chinese name works: surname then given name, about three characters, with the meaning "
             "carried by the characters. Plus the 20 most common surnames."),
    "h1": "Chinese names and meanings",
    "lead": ("A Chinese name is usually three characters doing three jobs: a surname, a given name, and a "
             "meaning carried across both. Once you can see the three parts, every list on this site reads differently."),
    "mode": "none",
    "modecfg": {"mode": "none"},
    "tool": "",
    "sections": [
        section("The shape of a Chinese name", """
<p>Surname first, given name second, no space. <strong>王浩然</strong> is 王 (Wáng) plus 浩然 (Hàorán), the surname is one character, the given name is two, and together they are three. Nothing goes between them, and there is no middle name in the English sense: 浩然 is one name, not a first name plus something else.</p>
<p>Single-character given names exist (王伟) but they have been the minority since the 1980s, and a two-character given name is now the default. That is worth knowing before you pick: a name that looks elegant in a list of three-character names will read as older or more formal if you shorten it.</p>
<p>Written in English the order flips — <em>Haoran Wang</em>, given name first, which is why the romanized form of the same person looks like two different names depending on who wrote it down.</p>
<p>To see the three parts assembled, the <a href="{{ROOT}}">Chinese name generator</a> prints a surname and a given name together, in that order, with both readings.</p>
"""),
        section("What the word for “name” actually is", """
<p>If you came here asking how to say <em>name</em> in Chinese, the answer is three different words doing three different jobs:</p>
<ul>
<li><strong>名字</strong> (míngzi), the everyday word, "name", the thing you are given.</li>
<li><strong>姓名</strong> (xìngmíng), the formal word, "full name", surname included. Used on forms.</li>
<li><strong>姓</strong> (xìng) — surname, the part you inherit and almost never change.</li>
</ul>
<p>"My name is…" is 我叫… (wǒ jiào…), which takes the full name and needs no verb for "is". Chinese rarely uses a copula when introducing a name, and that is the single most common thing non-speakers get wrong in the first sentence.</p>
"""),
        section("The twenty most common surnames", """
<p>Ranked by how often the surname is carried today. The full list, a hundred and nine <a href="{{ROOT}}chinese-last-names/">Chinese surnames</a>, each with its reading and character gloss — is on its own page.</p>
""" + top_surnames_html(20), wide=True ),
        section("Where the meaning comes from", """
<p>Two layers, and it is worth keeping them apart.</p>
<p><strong>The character's own gloss.</strong> 浩 is "vast", 然 is "so, thus", a dictionary meaning that exists before any name does. The lists on this site carry that gloss, because it is the part you can check.</p>
<p><strong>The combination.</strong> 浩然 as a pair reads "vast and upright", which is a claim about a person rather than a translation of two characters. That layer is convention: Chinese readers will reach for the same association, but it is not in the dictionary.</p>
<p>What is <em>not</em> a source of meaning: the sound alone. A name that means something admirable and sounds like something unfortunate is not a good name, which is the check most name lists skip. <a href="{{ROOT}}chinese-boy-names/">The boy list</a> and <a href="{{ROOT}}chinese-girl-names/">the girl list</a> both keep the gloss visible so you can make that judgment yourself.</p>
"""),
        section("What changes between the generations", """
<p>Chinese given names carry a birth year the way English names carry a class. 秀英, 桂兰 and 建国 read 1950s–70s; 静怡, 欣悦 and 子轩 read 1990s; 一诺, 梓涵 and 可欣 read 2010s. This is not a rule anyone wrote down; it is what a decade of parents happened to like at the same time.</p>
<p>For a fictional character the era is useful: a 28-year-old with a 1950s name is either from a very traditional family or the author did not check. For a real child it is a warning against taking the most popular name of the moment, because the popularity is visible decades later.</p>
"""),
        section("The three checks before you commit", """
<p>Every name has to survive all three, and they fail in different ways.</p>
<ul>
<li><strong>Sound.</strong> Read the surname and given name as one word. The unfortunate pairs are the ones that only appear when the characters run together — 史珍香 is the example every Chinese speaker already knows.</li>
<li><strong>Family.</strong> A 字辈 character fixed by the generation, an older sibling whose name sets a pattern, a name already used in the household. Ignoring these is the most common reason a name gets rejected after the fact.</li>
<li><strong>Use.</strong> A name for a person, a character in a novel and a brand are judged by different standards, and a name that passes one can fail the others.</li>
</ul>
""" + (
            """<p>The <a href="{{ROOT}}name-review/">AI name review</a> can assess an existing name against the use you have in mind and list the sound and family questions that still need a native speaker. A deeper human review remains a separate planned service; you can register interest on the <a href="{{ROOT}}pricing/">pricing page</a>.</p>"""
            if AI_STUDIO else
            """<p>This site does not sell anything yet; if you want a review of one specific name against those three checks, <a href="{{ROOT}}pricing/">say so on the pricing page</a> and it goes into the queue.</p>"""
        ) + """
"""),
    ],
    "faq": [
        ("Is a Chinese name one word or three?", "Three characters, usually: one surname plus a two-character given name. Chinese writes them with no space, which is why a name looks like one long word in a list and like three separate characters in a dictionary."),
        ("Do Chinese people have middle names?", "No. A Chinese name is a surname plus a one- or two-character given name, and the given name is a single unit. 浩然 is one name, not two."),
        ("Why does the surname come first?", "Because Chinese writes the family before the individual, the opposite of the English convention, which is why 王浩然 becomes Haoran Wang when it is romanized. Both orders describe the same person."),
        ("How do you say “name” in Chinese?", "名字 (míngzi) for the everyday word, 姓名 (xìngmíng) on forms, 姓 (xìng) for the surname alone. “My name is…” is 我叫… (wǒ jiào…)."),
        ("Can I choose a Chinese name for myself?", "People do, and it is common among learners and for professional use. The three checks above still apply, and the surname is the part to be most careful with: taking a rare or famous surname reads as a claim about your family."),
    ],
    "related": [
        ("Chinese name generator", "Surname plus given name, with readings", "/"),
        ("Chinese surnames", "109 surnames, ranked, with meanings", "/chinese-last-names/"),
        ("Chinese girl names", "Given names with a feminine lean", "/chinese-girl-names/"),
        ("Chinese boy names", "Given names with a masculine lean", "/chinese-boy-names/"),
        ("Your name in Chinese", "Standard transliterations, and when to pick a real name", "/your-name-in-chinese/"),
        ("How to check a Chinese name", "The three tests before you commit", "/chinese-name-check/"),
        ("Gender neutral names", "Names that carry no gender of their own", "/nonbinary-names/"),
    ],
})

PAGES.append({
    "path": "/your-name-in-chinese/",
    "dir": "your-name-in-chinese",
    "title": "My Name in Chinese — Type It, Get Characters and Pinyin",
    "desc": ("Type your name for the standard Chinese transliteration: characters, pinyin split into "
             "syllables, and a plain-English reading for 143 checked names."),
    "h1": "My name in Chinese",
    "lead": ("Type your name and read it straight back: the characters, the pinyin divided into syllables, "
             "and how each one is said. Every form here is the standard transliteration, the same one a "
             "Chinese document would use, so there is nothing to choose — only something to look up."),
    "mode": "none",
    "modecfg": {"mode": "none"},
    "tool": (
        '<section class="tool">'
        '<div class="tool-rail">'
        '<div class="tool-bar tool-bar-stack">'
        '<div class="field"><label class="field-label" for="name-filter">Type your name</label>'
        '<input class="search" id="name-filter" data-filter="translit" type="search" '
        'placeholder="Michael, Sarah, Smith…" autocomplete="off" spellcheck="false" '
        'aria-describedby="name-filter-hint">'
        '<p class="hint" id="name-filter-hint">The characters, the pinyin and a reading appear as soon as '
        'the name matches one of the 143 checked forms.</p></div>'
        "</div>"
        '<div class="tool-head"><p class="tool-status" id="translit-tally">'
        + str(len(TRANSLIT)) + " names</p></div>"
        "</div>"
        '<div class="tool-main">' + lookup_card(TRANSLIT[0]) + "</div>"
        "</section>"
    ),
    "extra_js": '<script src="' + ROOT_TOKEN + 'assets/js/filter.js?v={{ASSET_V}}"></script>',
    "itemlist_items": [{"name": e["hanzi"] + " — " + e["latin"]} for e in TRANSLIT],
    "sections": [
        section("Type your name, read it back", """
<p>Michael is <strong>迈克尔</strong>, said <em>Mài-kè-ěr</em> — my-kuh-ar. Three characters standing in for three beats. Smith is <strong>史密斯</strong>, <em>Shǐ-mì-sī</em> — shir-mee-suh. The characters were chosen for their sound and nothing else: 迈 means "to stride", 尔 is a literary "you", 姆 is "nurse", and strung together they mean nothing at all.</p>
<p>That is not a flaw. It is the only honest way to carry a name that has no Chinese meaning: you are writing the sound, so you pick the sound. And the form was fixed once, by convention, then reused by everyone with your name, which is why "what is my name in Chinese?" has an answer to look up rather than a choice to make.</p>
<p>Say it the way the syllables are divided: surname or given name in one breath, one beat per character, no stress on any of them.</p>
""" + translit_grid(TRANSLIT) ),
        section("How to pronounce a Chinese name", """
<p><strong>Chinese name pronunciation</strong> comes down to two things English does not have: a tone inside every syllable, and a syllable boundary in a place you would not guess. That is why the pinyin above is divided — <strong>Mài-kè-ěr</strong>, not <em>Màikè'ěr</em>, and why the reading sits beside it.</p>
<p>Chinese has no stress and no consonant cluster at the end of a syllable: each character is one syllable, given roughly equal time, and the movement happens inside it.</p>
<p><strong>Tone is pitch, not emphasis.</strong> The mark on the vowel is one of four: mā (high and flat), má (rising), mǎ (dips, then rises), mà (falls). 迈 is mài, fourth tone, a short, decided fall, close to a curt "my!". A wrong tone still leaves the name recognizable; a wrong syllable boundary does not.</p>
<p>Four letters carry most of the confusion. <strong>x</strong> is "sh" with the lips spread, <strong>q</strong> is "ch", <strong>j</strong> is "j", and <strong>zh / ch / sh</strong> are those same sounds with the tongue curled further back. After z, c and s the letter i is not "ee" at all; it is the flat "uh" of Sī 斯.</p>
<p>The rest of the inventory, with a name it appears in:</p>
""" + pinyin_sounds_html(), wide=True ),
        section("Why it looks strange to a Chinese speaker", """
<p>Because transliteration draws on a small set of characters that are almost never used in real names. 迈, 尔, 姆, 斯, 特, 弗 appear constantly in foreign names and hardly ever in a Chinese one. A Chinese reader sees 迈克尔 and immediately knows the bearer is foreign, the same way an English reader sees "Zhang Wei" and knows the bearer is not.</p>
<p>Compare a name built for a person: 浩 (vast), 静 (still), 毅 (resolute), 欣 (glad). Those characters carry meaning, they are common in names, and they are chosen by families. A transliteration is chosen by convention, once, and then reused by everyone with your name.</p>
"""),
        section("Transliteration or a real Chinese name — pick one", """
<p>These are different decisions and most guides blur them.</p>
<ul>
<li><strong>A transliteration</strong> is for documents: a visa, a residence permit, a company registration, a signature on a Chinese contract. It is stable, official-ish, and carries no meaning. You do not choose it so much as adopt the standard one.</li>
<li><strong>A Chinese name</strong> is for living under: colleagues, friends, a name you introduce yourself with. It has a surname, characters with meanings, and it is judged by the same tests as any Chinese name — sound, family, use.</li>
</ul>
<p>Many people end up with both, and they are not translations of each other. If you want the second one, this site's <a href="{{ROOT}}">Chinese name generator</a> builds one from the surname and given-name library, and <a href="{{ROOT}}chinese-names/">the Chinese names guide</a> explains what the characters are doing.</p>
<p>If you take that option, choose the surname with the most care: it is the part that implies a family. The ranked list of <a href="{{ROOT}}chinese-last-names/">Chinese surnames</a> shows which ones read as ordinary and which as deliberate, so you do not pick a rare one by accident.</p>
"""),
        section("How your name will actually be shortened", """
<p>Chinese speakers clip foreign names in speech, usually to the first two characters. 迈克尔 becomes 迈克 (Mike), 克里斯托弗 becomes 克里斯 (Chris), 亚历山大 becomes 亚历 (Alex). This is not laziness — three-character transliterations are long by Chinese standards, where a full name is three characters including the surname.</p>
<p>So the form that gets used at work is usually not the form on your passport. Worth knowing before you print either one: pick the short form deliberately rather than discovering it.</p>
"""),
        section("Where the standard form matters", """
<p>For anything official, consistency beats elegance. One spelling across the visa, the bank account, the lease and the delivery slip saves a queue at the counter, and Chinese clerks match names by characters, not by sound.</p>
<p>Two practical notes. Mainland Mandarin and Cantonese transliterations differ — Michael is 迈克尔 in Mandarin and 米高 in Hong Kong usage, so a name chosen in one place may not match a document issued in the other. And some well-known names use an older convention rather than a closer phonetic match: John is 约翰, not something that sounds more like "John", because the form was fixed long ago and everyone knows it.</p>
"""),
    ],
    "faq": [
        ("What is my name in Chinese?", "It is the standard transliteration of your name — 迈克尔 for Michael, 史密斯 for Smith, and it is in the table above if it is one of the 143 checked forms. The question gets asked three ways (what is my name in Chinese, what is my Chinese name, what is your name in Chinese) and has one answer. It is not a Chinese name: it carries the sound of your name and no meaning, which is exactly what it is for."),
        ("How do I say “my name is…” in Chinese?", "我叫 (wǒ jiào) plus your name: 我叫迈克尔 is “my name is Michael”, literally “I am called”. 我 is “I”, 叫 is “to be called”, and the name follows with no article. The polite written form introduces the surname instead — 免贵姓 plus the surname, but for a first meeting 我叫 is what people say."),
        ("How do you pronounce Chinese names?", "One syllable per character, at an even pace, with the tone carried inside the syllable. Fix two things first: x, q and j are not the English letters, and the syllable division is not obvious — 迈克尔 is Mài-kè-ěr, three beats, not “my-keer”."),
        ("Is 迈克尔 my name in Chinese?", "It is your name written with Chinese characters for its sound. It carries no meaning and no family history, which is exactly what a transliteration is for."),
        ("Do Chinese people use these transliterations for themselves?", "No. They are used for foreign people and for translated works. A Chinese person's own name is chosen by the family, has meaning, and is normally written in characters they were given at birth."),
        ("Why is John 约翰 instead of something closer?", "Because the form was fixed by convention long before anyone tried for phonetic accuracy, and changing it now would break every document that already uses it. Established transliterations are habits, not calculations."),
        ("Should I get a real Chinese name as well?", "If you live or work in Chinese, yes — people will ask, and a transliteration is awkward to use as a personal name. Keep the transliteration for paperwork and choose a separate name for daily use."),
        ("Why is Michael 迈克尔 in mainland China but 米高 in Hong Kong?", "Two different sound systems. The mainland form follows Mandarin; the Hong Kong form follows Cantonese. Same name, two established spellings, and neither is wrong in its own place."),
        ("Are there variants of my transliteration?", "Yes — older books, Taiwan usage and Hong Kong usage all differ in places. The table here carries the most common mainland forms; if a document already has another spelling, keep that one for consistency."),
    ],
    "related": [
        ("Chinese names", "How a Chinese name is built, and what it means", "/chinese-names/"),
        ("Chinese name generator", "A real name from the surname and given-name library", "/"),
        ("Chinese surnames", "109 surnames, ranked, with meanings", "/chinese-last-names/"),
        ("How to check a Chinese name", "The three tests before you commit", "/chinese-name-check/"),
    ],
})

PAGES.append({
    "path": "/chinese-name-check/",
    "dir": "chinese-name-check",
    "title": "Chinese Name Check — The Three Tests Before You Commit",
    "desc": ("Before you commit to a Chinese name, run three checks: does it sound like something else, "
             "does it fit the family, and does it suit the use."),
    "h1": "How to check a Chinese name",
    "lead": ("Most bad Chinese names fail the same three tests, and all three can be run before anything is "
             "written down. Two of them you can do yourself; the third needs a native ear."),
    "mode": "none",
    "modecfg": {"mode": "none"},
    "tool": "",
    "sections": [
        section("Test one: say it out loud, surname first", """
<p>Chinese names fail on sound more than on meaning. Read the surname and given name as one word, not as two words with a pause, because that is how they are spoken.</p>
<p>The example every Chinese speaker already knows is <strong>史珍香</strong> (Shǐ Zhēnxiāng): three perfectly respectable characters that, run together, sound like 屎真香. Nobody chose it on purpose. It is the classic proof that checking characters one at a time does not work.</p>
<p>The procedure takes a minute. Write the name in tone-marked pinyin. Say it three times at conversation speed. Then ask a Chinese speaker whether it resembles an everyday word. If it does, change one character — usually the second, and repeat. Tone matters: the same syllable at a different tone is a different word, so a name that is safe in one tone can be unfortunate in another.</p>
"""),
        section("Test two: does it fit the family", """
<p>A name is not chosen in isolation. Four things have to be checked, and none of them are visible in a name list.</p>
<ul>
<li><strong>字辈</strong>, the generational character fixed by the father's line. If your family uses one, a name without it reads as a break with the family, however good the characters are.</li>
<li><strong>Siblings</strong>, a pattern already set by an older child. Two children with unrelated naming styles read as two separate decisions.</li>
<li><strong>Characters already in use</strong>, a cousin, an uncle, a grandfather. Reusing a senior relative's character is the most common reason a name is rejected after the fact.</li>
<li><strong>Taboo characters</strong>, a character in an ancestor's name is avoided in many families, even today.</li>
</ul>
<p>The surname itself is inherited rather than chosen, so this test is mostly about the given name. If you are choosing a Chinese name from scratch instead of checking one you already have, the ranked list of <a href="{{ROOT}}chinese-last-names/">Chinese surnames</a> shows which family names are ordinary (Wang, Li, Zhang) and which announce a deliberate choice.</p>
"""),
        section("Test three: does it fit the use", """
<p>The same name is judged differently depending on what it is for, and a name that passes one test can fail another.</p>
<p><strong>A person</strong> needs a name that survives being said by a teacher, a boss and a landlord, which usually means nothing too literary and nothing too clever. <strong>A character in a novel</strong> can carry a meaning on the nose, because the reader is meant to notice it. <strong>A brand</strong> needs the opposite of a personal name: short, easy to say, and checked for unfortunate readings in the languages your customers speak, not just in Mandarin.</p>
"""),
        section("A checklist you can run in ten minutes", """
<ul>
<li>Write the full name in characters and in tone-marked pinyin.</li>
<li>Say it aloud three times, surname joined to given name, at normal speed.</li>
<li>Ask a Chinese speaker: "does this sound like any everyday word?", an open question, not "is this OK?".</li>
<li>Check the 字辈 with the family, and search the family for the characters you plan to use.</li>
<li>Say what the name is for: a person, a character, a brand. Judge it against that, not against a generic standard.</li>
<li>Write the name on something small, a name card, a form, and look at it again the next day. Names that fail usually fail on the second look, not the first.</li>
</ul>
"""),
        section("What these tests cannot tell you", """
<p>Three limits, stated plainly, because every guide that skips them is selling something.</p>
<p><strong>Dialect.</strong> The sound test above is a Mandarin test. A name that is clean in Beijing can be a joke in Guangzhou or Xiamen, where Cantonese, Hokkien and Hakka have different homophones. If your family speaks one of those, the check has to be run in that language too, and that needs a speaker of it, not a dictionary.</p>
<p><strong>Era.</strong> A name reads as a birth year. 建国 reads 1960s; 梓涵 reads 2010s. Whether that matters depends on whether you want the name to sound current, and no rule decides it for you.</p>
<p><strong>Two characters chosen separately.</strong> A pair can pass every individual check and still not read as a name, because names are recognized as units. That judgment is the one thing that genuinely needs a person who has heard thousands of them.</p>
<p>If you have not chosen a name yet, start from the <a href="{{ROOT}}">Chinese name generator</a>, then run the three tests above on what it gives you.</p>
"""),
        section("If you want a second opinion" if AI_STUDIO else "If you want someone to run them for you", """
""" + (
            """<p>The <a href="{{ROOT}}name-review/">AI name review</a> can assess the name against your stated use, show which readings and meanings are actually in this site's library, and turn the sound and family questions into a list for a native speaker. It does not certify homophones or replace a human dialect check.</p>
""" if AI_STUDIO else
            """<p>This site does not sell a checker, and there is no automatic one here, an automatic homophone check would need every dialect and would still miss the pair-reading that matters most. What is planned is a review: one name, checked against these three tests by a person, with the dialect limits stated rather than hidden.</p>
""" + interest_box("name-review")
        ), wide=True ),
    ],
    "faq": [
        ("Can I check a Chinese name myself?", "Two of the three tests, yes — family fit and use. The sound test needs a native speaker, because homophones depend on tone and dialect, and no written rule covers both."),
        ("What is the most common mistake?", "Choosing characters one at a time and never reading the whole name aloud. 史珍香 is the famous example: three good characters, one unfortunate word."),
        ("Should I use 五行 or 五格 (name numerology)?", "This page does not. Those systems are widely used in Chinese naming practice, but they are not evidence about how a name sounds or reads, and this site only makes claims it can check. If a family wants them, that is a family decision, not a correction."),
        ("Why can't a tool check the sound?", "Because the failure mode is a pun in a specific dialect at a specific tone, and the set of dialects is large. A tool would either check Mandarin only and overstate its coverage, or miss the puns that matter." + (" The AI review can suggest precise questions for a native speaker, but it does not claim to have heard every dialect." if AI_STUDIO else "")),
        ("Is a name that sounds fine in Mandarin safe everywhere?", "No. Cantonese, Hokkien and Hakka have different homophones. A name clean in Beijing can be a joke in Guangzhou, the check has to happen in the language the family actually speaks."),
    ],
    "related": [
        ("Chinese names", "How the parts are built, and what meanings do", "/chinese-names/"),
        ("Chinese name generator", "Roll a name, then run the three tests on it", "/"),
        ("Your name in Chinese", "If what you need is the transliteration, not a name", "/your-name-in-chinese/"),
        ("Chinese girl names", "Given names with meanings and eras", "/chinese-girl-names/"),
        ("Chinese boy names", "Given names with meanings and eras", "/chinese-boy-names/"),
    ],
})

PAGES.append({
    "path": "/japanese-names/",
    "dir": "japanese-names",
    "title": "Japanese Names and Meanings — How a Name Is Actually Built",
    "desc": ("How Japanese names work: surname first, why the reading can't be guessed from the kanji, the "
             "20 most common surnames and what -san actually means."),
    "h1": "Japanese names and meanings",
    "lead": ("Two characters for the surname, one or two for the given name, and a reading that the "
             "characters do not tell you. Once those three facts are clear, every list on this site reads differently."),
    "mode": "none",
    "modecfg": {"mode": "none"},
    "tool": "",
    "sections": [
        section("The shape of a Japanese name", """
<p>Surname first, given name second: <strong>佐藤 蓮</strong> is Sato (surname) and Ren (given name). Written in English the order flips — <em>Ren Sato</em>, which is why the same person looks like two different names depending on the document. There is no middle name, and the two parts are usually separated by a space in romanization and by nothing at all in Japanese.</p>
<p>Two characters per surname is the norm (佐藤, 鈴木, 高橋) and one or two for the given name. That means a full Japanese name is typically four characters, and reading a Japanese document is mostly a matter of knowing where the surname stops, which is not always obvious, because some surnames are one character and some are three.</p>
"""),
        section("Surnames and given names are different problems", """
<p>They behave differently, and mixing them up is the most common mistake in lists like this one.</p>
<ul>
<li><strong>Surnames</strong> are fixed by the family, comparatively few in number, and heavily concentrated: a small set covers most of the population. Their meanings are geography and occupation — 田 rice field, 山 mountain, 川 river, 木 tree.</li>
<li><strong>Given names</strong> are chosen, unlimited in combination, and carry the meaning a family wanted. Their readings are the hard part, because names use <em>nanori</em> — readings that exist only in names.</li>
</ul>
<p>So a name generator that invents a surname is doing something different from one that invents a given name. The <a href="{{ROOT}}japanese-last-names/">surname list</a> is a closed set with meanings; the <a href="{{ROOT}}japanese-girl-names/">girl</a> and <a href="{{ROOT}}japanese-boy-names/">boy</a> name pages are the open side.</p>
<p>And if the name is not Japanese at all, it is not chosen but transliterated: the <a href="{{ROOT}}japanese-name-converter/">Japanese name converter</a> is the page for that.</p>
"""),
        section("The twenty most common surnames", """
<p>In frequency order. The full list, a hundred and fifteen, with romaji and the gloss of each character — is on the <a href="{{ROOT}}japanese-last-names/">Japanese last names</a> page.</p>
""" + top_surnames_ja_html(20), wide=True ),
        section("The reading is not in the characters", """
<p>This is the fact that breaks every foreign approximation of Japanese naming. <strong>陽菜</strong> is usually read Hina — sun and greens, but the same characters can be Haruna, and neither reading is derivable from the kanji. <strong>東海林</strong> is read Shoji. <strong>一</strong> can be Hajime, Ichi or Kazu.</p>
<p>Japanese naming uses <em>nanori</em>: readings that were coined for names and never appear in ordinary vocabulary. A dictionary tells you the character's everyday reading and is therefore wrong about the name roughly half the time. This is why every name on this site is printed with its reading next to it, and why a list of kanji alone is unusable.</p>
"""),
        section("What changes by generation", """
<p>Given names date their bearer, and the pattern is audible.</p>
<p><strong>Women:</strong> names ending in <em>-ko</em> (幸子, 京子, 恵子) belong to the pre-1980s; the 1980s–2000s dropped the ending for two-character names (美咲, 由美); the 2010s onward favor nature and light (陽菜, 結衣, 凛). <strong>Men:</strong> 一郎 and 太郎 are the numbered-son generation; 大輔, 健太 and 翔太 are the 1980s–2000s; 陽翔, 悠人, 颯太 and single-character names like 樹 or 湊 are current.</p>
<p>For a character this is a shortcut to age. A 25-year-old called 幸子 needs an explanation; so does a 60-year-old called 陽翔.</p>
"""),
        section("Gender-neutral names", """
<p>The list is short but real: 光 (Hikaru), 薫 (Kaoru), 樹 (Itsuki), 空 (Sora), 湊 (Minato), 蒼 (Ao), 誠 (Makoto), 春 (Haru), 葵 (Aoi). All are carried by both men and women, and none of them reads as a compromise, which is not true of most gendered names pushed into the middle.</p>
<p>Note that neutrality lives in the <em>reading</em> as much as the characters. 光 is neutral as Hikaru; the same character read Hikari leans feminine in modern use.</p>
"""),
        section("Japanese names for girls and boys", """
<p>Given names are where Japanese naming keeps moving, and the two lists on this site are built around what people carry today: <a href="{{ROOT}}japanese-girl-names/">Japanese girl names</a> (165 with kanji, readings and meanings) and <a href="{{ROOT}}japanese-boy-names/">Japanese boy names</a> (166, including the male and masculine phrasings people search for).</p>
<p>The twelve most common entries in each pool give the shape of it. Girl names first:</p>
""" + top_given_html(JA["female"], "kanji", "romaji", 12) + """
<p>And the boy names:</p>
""" + top_given_html(JA["male"], "kanji", "romaji", 12) + """
<p>To roll a full name from these pools with a real surname, use the <a href="{{ROOT}}japanese-name-generator/">Japanese name generator</a>, or the <a href="{{ROOT}}japanese-girl-name-generator/">Japanese girl name generator</a> for the feminine pool on its own.</p>
""", wide=True ),
        section("How Japanese names are written in English", """
<p>Three conventions change how a Japanese name looks once it leaves Japanese:</p>
<ul>
<li><strong>Order flips.</strong> 佐藤 蓮 is Sato Ren in Japan and almost always Ren Sato in English-language writing. Both are correct; pick one and keep it within a document.</li>
<li><strong>Hepburn romanization.</strong> し is <em>shi</em>, つ is <em>tsu</em>, ふ is <em>fu</em>; a long vowel is written with a macron (Satō) in careful text and plainly (Sato) in forms, search and headlines; this site uses the plain form.</li>
<li><strong>No middle name, no hyphen.</strong> Ren Sato is two words. A hyphenated given name is a Western habit, not a Japanese one.</li>
</ul>
<p>If your name is not Japanese and you need it written in Japanese script, that is transliteration rather than translation: the <a href="{{ROOT}}japanese-name-converter/">Japanese name converter</a> does it in katakana, the script Japanese reserves for foreign names.</p>
"""),
        section("Two tests before you commit", """
<p><strong>Can it be read?</strong> Hand the name to a Japanese speaker without a reading written next to it. If they hesitate, the name costs its bearer a lifetime of corrections. This is the single most useful test, and it cannot be run by a non-speaker.</p>
<p><strong>Can it be written?</strong> All the kanji used here are in common use, so a form will accept them. The inventive names of the 2000s sometimes cannot be typed at all, a real problem when the child reaches a bank counter.</p>
"""),
    ],
    "faq": [
        ("What are the most common Japanese names?", "For surnames: Sato, Suzuki, Takahashi, Tanaka and Watanabe (佐藤, 鈴木, 高橋, 田中, 渡辺). For given names the popular set today includes 蓮 (Ren), 陽翔 (Haruto) and 颯太 (Sota) for boys, and 陽菜 (Hina), 結衣 (Yui) and 凛 (Rin) for girls, the full lists carry the kanji, the reading and the meaning."),
        ("How do you write a Japanese name in English?", "Given name first, surname second — Ren Sato — in Hepburn romanization, with long vowels usually written plainly (Sato rather than Satō) in forms and search. On Japanese documents the order is reversed: Sato Ren."),
        ("Is it surname first or given name first?", "Surname first in Japanese and on Japanese forms; given name first when the name is romanized into English. Ren Sato and 佐藤 蓮 are the same person."),
        ("Why can't I guess the reading?", "Because Japanese names use nanori — readings coined for names that never appear in ordinary vocabulary. 陽菜 is usually Hina, 東海林 is Shoji, and no rule takes you from the characters to the reading."),
        ("Do Japanese people have middle names?", "No. A Japanese name is a surname plus a given name, and a middle name only appears when someone takes a foreign name or a baptismal name, in which case it is usually written in katakana."),
        ("Are there gender-neutral Japanese names?", "Yes, a small set: 光 Hikaru, 薫 Kaoru, 樹 Itsuki, 空 Sora, 湊 Minato, 蒼 Ao, 誠 Makoto, 春 Haru, 葵 Aoi. The reading matters as much as the characters."),
        ("How many Japanese surnames are there?", "Over a hundred thousand are recorded, but a small set dominates daily life: the hundred or so most common surnames cover the majority of the population. This site carries 115 of them with meanings."),
        ("What does -san mean after a Japanese name?", "San (さん) is the polite, all-purpose honorific: it is added after a surname or given name to mean Mr, Ms or Mrs, and it is standard with people you have just met. Never use it about yourself, and never attach it to your own name. Other common suffixes are -sama (higher respect), -kun and -chan (familiar or younger), and -sensei (teachers, doctors and other experts)."),
    ],
    "related": [
        ("Japanese last names", "115 surnames in frequency order", "/japanese-last-names/"),
        ("Japanese girl names", "Given names with readings and meanings", "/japanese-girl-names/"),
        ("Japanese boy names", "Given names with readings and meanings", "/japanese-boy-names/"),
        ("Japanese name generator", "A full name with kanji and reading", "/japanese-name-generator/"),
        ("Your name in Japanese", "Katakana for a name that is not Japanese", "/japanese-name-converter/"),
        ("Enby names", "The English list, where no script decides the reading", "/nonbinary-names/"),
    ],
})

PAGES.append({
    "path": "/japanese-girl-names/",
    "dir": "japanese-girl-names",
    "title": "Japanese Girl Names — 165 Names, Kanji, Reading & Meaning",
    "desc": ("Japanese girl names with kanji, the reading people actually use, and what each one means — "
             "sorted by era, from classic -ko names to 2020s favorites."),
    "h1": "Japanese girl names",
    "lead": ("Every name here is one people carry: the kanji, the reading actually used, and what the "
             "characters say. The era tag matters more than the meaning, a girl's name dates its bearer."),
    "mode": "list",
    "modecfg": {"mode": "list", "source": "jp-given", "gender": "female"},
    "tool": tool_list("jp-given", "female"),
    "sections": [
        section("What a Japanese girl's name is made of", """
<p>One or two kanji, rarely more, with a reading that is not derivable from the characters alone. <strong>陽菜</strong> is usually Hina — sun plus greens, and nothing about the characters tells you that. Japanese given names use <em>nanori</em>, readings that exist only in names, and the same pair of characters can belong to several different names.</p>
<p>This is why every entry on this page carries the reading next to the kanji. A list of kanji without readings is unusable: a Japanese reader would have to guess, and would often guess wrong.</p>
"""),
        section("The three eras you can hear", """
<p>Japanese girl names date their bearer more sharply than most naming traditions, and the pattern is audible.</p>
<ul>
<li><strong>Pre-1980s:</strong> names ending in <em>-ko</em> (child) — 幸子, 京子, 恵子, 久美子. Massively common, now read as a grandmother's or mother's generation.</li>
<li><strong>1980s–2000s:</strong> the <em>-ko</em> ending drops away and two-character names take over — 美咲, 由美, 沙耶香. Still readable as a woman in her forties.</li>
<li><strong>2010s–2020s:</strong> nature and light, often ending in <em>-na</em>, <em>-ri</em> or <em>-ka</em> — 陽菜, 結衣, 凛, 陽葵, 芽依. This is the current fashion, and it will date the same way.</li>
</ul>
<p>For a fictional character the era is a shortcut: a 25-year-old called 幸子 reads as either a very traditional family or an author who did not check.</p>
"""),
        section("Reading it out loud is the hard part", """
<p>Three things go wrong when non-speakers choose a Japanese name.</p>
<p><strong>The reading is guessed.</strong> 陽菜 can be Hina or Haruna; 心 is Kokoro but also Shin. Ask the family, or check the intended reading against common usage, a name whose reading nobody gets right on the first attempt costs the child a lifetime of corrections.</p>
<p><strong>The sound collides.</strong> Japanese has few syllables, so homophones are dense. A name that means something lovely can sound like an ordinary word; the check is the same one you would do in any language — say the whole name, first and last, at speed.</p>
<p><strong>The kanji are too clever.</strong> The <em>kirakira</em> names of the 2000s pushed readings far from the characters (地球 read as "Earth", 光宙 as Pikachu). Some are now legal adults who go by a nickname. If the aim is a name rather than a statement, the characters should agree with the reading.</p>
"""),
        section("Choosing one", """
<p>Start from the sound, then check the characters, then check the era you are landing in. If the name reads as a decade you did not intend, that is not a mistake; it is a choice you should make on purpose, especially for a character whose age the reader is meant to infer.</p>
<p>For a real child, the practical test is simple: can a teacher read it from the register on the first day, and can a clerk write it without asking twice? Both are answered by the reading, not by the meaning.</p>
<p>If you would rather see the names in full, paired with a real surname, the <a href="{{ROOT}}japanese-girl-name-generator/">Japanese girl name generator</a> rolls them into full names with the kanji and romaji, and the <a href="{{ROOT}}japanese-names/">Japanese names</a> page explains how the surname and given name fit together.</p>
<p>All of that assumes the name is Japanese. A name from outside Japan is not chosen from kanji; it is written in katakana, and the <a href="{{ROOT}}japanese-name-converter/">Japanese name converter</a> handles that case from a checked list rather than a rule.</p>
"""),
    ],
    "faq": [
        ("Are these real Japanese names?", "Yes. Each entry is a name people carry, with the kanji and the reading actually used. The combination of a real surname with one of them is plausible rather than a registered person's exact name."),
        ("Why do so many end in -ko?", "子 (ko) means child and was the default ending for girls' names from the Meiji period through the 1970s. It fell out of fashion in the 1980s and now reads as an older generation."),
        ("Can the same kanji have different readings?", "Constantly. 陽菜 is Hina or Haruna; 心 is Kokoro or Shin. Name readings (nanori) are not predictable from the characters, which is why the reading is printed next to every name here."),
        ("What is a kirakira name?", "A name whose reading is pushed far from what the characters say, the 2000s fashion for uniqueness. Some are striking, many cause the bearer a lifetime of explanations. This list keeps readings close to the characters."),
        ("Can I use one of these for a character in a novel?", "Yes. They are ordinary names, not trademarked characters. If the character is Japanese, pair it with a real surname — mixing a given name with an invented surname reads as a mistake."),
    ],
    "related": [
        ("Japanese boy names", "The other half of the same library", "/japanese-boy-names/"),
        ("Japanese girl name generator", "Roll these names into full names", "/japanese-girl-name-generator/"),
        ("Japanese last names", "115 surnames with romaji and meaning", "/japanese-last-names/"),
        ("Japanese name generator", "Roll a full name with kanji", "/japanese-name-generator/"),
        ("Your name in Japanese", "Katakana spelling of a foreign name", "/japanese-name-converter/"),
    ],
})

PAGES.append({
    "path": "/japanese-boy-names/",
    "dir": "japanese-boy-names",
    "title": "Japanese Boy Names — 166 Male and Masculine Names With Kanji",
    "desc": ("Japanese boy names with kanji, the reading people actually use and the meaning of each "
             "character — from -ro and -ta classics to today's 陽翔 and 颯太."),
    "h1": "Japanese boy names — male and masculine names",
    "lead": ("Masculine Japanese names, male given names, boys' names: the same list, and the same problem — "
             "kanji you can read but cannot pronounce, and endings that date the bearer."),
    "mode": "list",
    "modecfg": {"mode": "list", "source": "jp-given", "gender": "male"},
    "tool": tool_list("jp-given", "male"),
    "sections": [
        section("What a Japanese boy's name is made of", """
<p>Usually two kanji, sometimes one, with a reading that follows convention rather than the characters. <strong>陽翔</strong> is Haruto — sun plus soar, and the reading is a name reading, not a dictionary one. The character 翔 ("to soar") appears in a large share of modern boys' names for exactly that reason.</p>
<p>The endings do most of the signalling: <em>-ro</em> (郎, son) belongs to the 一郎 / 太郎 generation, <em>-ta</em> and <em>-to</em> (太, 人, 斗) belong to the 1990s and after, and single-character names like 樹, 湊 and 蒼 have come back over the last twenty years.</p>
"""),
        section("The three eras you can hear", """
<ul>
<li><strong>Pre-1980s:</strong> 一郎, 太郎, 健一, 和夫, 正雄. Numbered sons and qualities — reads as a grandfather.</li>
<li><strong>1980s–2000s:</strong> 大輔, 健太, 翔太, 拓也, 直樹. Two kanji, a strong second character, still everywhere in offices.</li>
<li><strong>2010s–2020s:</strong> 陽翔, 悠人, 颯太, 湊, 樹, 蒼. Sky and nature, softer readings, and a strong preference for how the name sounds rather than what it means.</li>
</ul>
<p>For a character, the era is the fastest way to signal age without stating it. A 20-year-old called 和夫 needs an explanation; a 60-year-old called 陽翔 needs a different one.</p>
"""),
        section("Masculine, male, or just boys' names", """
<p>English searchers reach for three phrases — <em>masculine Japanese names</em>, <em>male Japanese names</em>, <em>Japanese boy names</em>, and Japanese has one word, 男名 (nanamei), for a male given name. Nothing in the grammar marks a name as male; the marking is in the characters a generation favors and in the endings below.</p>
<p>What actually makes a Japanese given name read as masculine, in order of strength:</p>
<ul>
<li><strong>Endings.</strong> <em>-ta</em> (太), <em>-to</em> (人, 斗), <em>-suke</em> (介, 助) and the older <em>-ro</em> (郎, son) are overwhelmingly male. A name ending in 子 is overwhelmingly female, which is the single clearest signal in the language.</li>
<li><strong>Character clusters.</strong> 剛, 健, 駿, 拓, 翔, 颯, 陽 appear in male names and rarely in female ones. The clusters move by decade — 翔 and 颯 are 2010s, 剛 and 健 are mid-century.</li>
<li><strong>Length.</strong> Weakly. One-kanji names (樹, 湊, 蒼, 駿) now read masculine-leaning but are used for both.</li>
</ul>
<p>The practical consequence is the same as everywhere on this site: a name can be masculine without containing a single "strong" character, and a name full of them can still read as a costume. The era tag on each row tells you which generation the combination belongs to.</p>
"""),
        section("The warrior characters, and when not to use them", """<p>勇 (courage), 武 (martial), 剛 (firm), 毅 (resolute) and 駿 (a fast horse) are the cluster people search for when they want a masculine name, and they are real: 武 and 勇 both appear in ordinary names of the pre-war and post-war generations.</p>
<p>They are also heavy. 武 reads as a claim about the person, and a quiet child carries it awkwardly. The names that age best combine one strong character with a neutral one — 勇 + 人, 剛 + 太 — rather than stacking two from the list.</p>
"""),
        section("Reading and paperwork", """
<p>Two practical tests apply to every name on this page. <strong>Can a teacher read it from a register?</strong> If the reading is unusual, the child spends their school years correcting people. <strong>Can a clerk type it?</strong> Every kanji here is in common use (the 常用漢字 set plus standard name characters), so a form will accept it, which is not true of the more inventive names of the 2000s.</p>
<p>Both tests assume a Japanese name. For a name that is not, the question is not which kanji to choose but which katakana the language already uses for it, the <a href="{{ROOT}}japanese-name-converter/">Japanese name converter</a> answers that one.</p>
"""),
    ],
    "faq": [
        ("Are the boy names here genuine Japanese names?", "Yes — real given names with the kanji and reading people use. Paired with a real surname they are plausible combinations, not the registered name of a specific person."),
        ("Why do so many end in -ta or -ro?", "郎 (ro, son) marked birth order in the 一郎 / 二郎 era; 太 (ta, great) took over in the 1980s and 1990s. Endings are the fastest way to date a Japanese name."),
        ("Is 陽翔 really Haruto?", "Yes. 陽 (sun) and 翔 (soar) are read Haru and To in names. Name readings (nanori) are not predictable from the characters, which is why every entry prints the reading."),
        ("Can a boy's name be one kanji?", "Yes, and it has become more common: 樹, 湊, 蒼, 駿, 純. Single-character names read as modern and slightly spare."),
        ("Can I give one of these names to a character?", "Yes. Pair them with a real surname from the Japanese last names list; an invented surname next to a real given name is what makes a name look wrong to a Japanese reader."),
    ],
    "related": [
        ("Japanese girl names", "The other half of the same library", "/japanese-girl-names/"),
        ("Japanese last names", "115 surnames with romaji and meaning", "/japanese-last-names/"),
        ("Japanese name generator", "Roll a full name with kanji", "/japanese-name-generator/"),
        ("Your name in Japanese", "Katakana spelling of a foreign name", "/japanese-name-converter/"),
    ],
})

PAGES.append({
    "path": "/japanese-name-converter/",
    "dir": "japanese-name-converter",
    "title": "Japanese Name Converter — Your Name in Katakana (164 Names)",
    "desc": ("Type your name and get the exact katakana Japanese uses, from 164 checked names, plus the "
             "five rules that decide the spelling and how to say \"my name is\"."),
    "h1": "Japanese name converter: your name in Japanese",
    "lead": ("Foreign names are written in katakana, and the spelling is not a translation; it is how the "
             "sounds survive in Japanese. Type a name below; the list underneath covers the ones people ask about most."),
    "mode": "none",
    "modecfg": {"mode": "none"},
    "tool": converter_tool() + kana_payload(),
    "extra_js": '<script src="' + ROOT_TOKEN + 'assets/js/convert.js?v={{ASSET_V}}"></script>',
    "itemlist_items": [{"name": e["kana"] + " — " + e["latin"]} for e in KANA[:120]],
    "sections": [
        section("What a katakana name is, and what it is not", """
<p>Katakana is the script Japanese uses for foreign words, so a foreign name is written in it: <strong>Michael</strong> becomes <strong>マイケル</strong>. That is a phonetic rendering, not a Japanese name. A Japanese person called 山田 is 山田 in every document and never ヤマダ; the katakana version exists so that the name can be pronounced by someone reading Japanese.</p>
<p>Which means two things. It is the correct thing to write on a Japanese form, and it is not something you can translate back — <em>マイケル</em> contains no meaning, no kanji, and no family history. If you want a name that carries meaning, that is a different job: this site's <a href="{{ROOT}}japanese-name-generator/">Japanese name generator</a> does that one.</p>
"""),
        section("The five rules that decide the spelling", """
<p>Every katakana name is the result of the same five decisions. Knowing them explains why your name looks the way it does.</p>
<ul>
<li><strong>Consonants get vowels.</strong> Japanese syllables are consonant-plus-vowel, so a cluster is broken up: <em>Smith</em> has one vowel and five katakana — スミス.</li>
<li><strong>Long vowels get a ー.</strong> English "er", "ar" and "or" usually become a long vowel: <em>Peter</em> → ピーター, <em>Car</em>- names → カー.</li>
<li><strong>Final n is ン</strong>, and it is written ン before b, p and m rather than ム: <em>Compton</em> → コンプトン.</li>
<li><strong>t and d before i take small vowels.</strong> <em>ti</em> becomes ティ and <em>di</em> becomes ディ — party is パーティー, not パーチー. Older texts write チ and ジ; modern usage prefers ティ and ディ.</li>
<li><strong>Doubled consonants get a small ッ.</strong> <em>Bedford</em> → ベッドフォード, <em>Hilton</em> → ヒルトン but <em>Hitton</em> → ヒットン.</li>
</ul>
<p>Two more that come up constantly: <strong>v</strong> is written ヴ in modern usage (ヴィクター) though older text uses バ; and <strong>l</strong> and <strong>r</strong> collapse into the same row, which is why <em>Laura</em> and <em>Raura</em> would look identical.</p>
"""),
        section("The names people ask about most", """
<p>Hand-checked spellings, not machine output, these are the forms Japanese actually uses. Anything outside this list goes through the rule engine above, which is labeled as approximate for a reason.</p>
""" + kana_grid(KANA) ),
        section("Why your name comes out longer", """
<p>Japanese has about a fifth of the distinct syllables English does, so sounds that English distinguishes simply do not exist. <strong>Smith</strong> is five katakana for five letters because every consonant needed a vowel attached. <strong>Strengths</strong>, one syllable in English — becomes something close to ストレングス, five syllables, and most Japanese speakers will still find it hard.</p>
<p>This is not a defect in the conversion. It is what happens when a language with closed syllables meets one without them, and it is why Japanese speakers often shorten foreign names in speech: <em>Michael</em> becomes マイケル in writing and マイク in the office.</p>
"""),
        section("How to write your name in Japanese, step by step", """
<p>The converter above does one thing: it turns the Latin letters of your name into the katakana that Japanese actually uses for it. Three steps get you a spelling you can trust.</p>
<ol>
<li><strong>Type the name the way it is said.</strong> Use the everyday spoken form — <em>Michael</em>, not <em>Mychael</em>; <em>Katherine</em> or <em>Kathryn</em>, whichever the person actually answers to. Katakana records sound, so the spelling of the English name matters less than how it is pronounced.</li>
<li><strong>Read the result syllable by syllable.</strong> マイケル is Ma-i-ke-ru, four beats. Every kana is one beat, and none is silent.</li>
<li><strong>Check it against the list.</strong> If the name appears in the checked list on this page, that spelling is the conventional one — use it as printed. If it does not, the rule engine produces an approximate form and labels it as such; have a Japanese speaker read it before you commit it to a form, a tattoo or a business card.</li>
</ol>
<p>One spelling, one version: whoever fills in the residence card, the bank form and the delivery slip should be working from the same katakana.</p>
"""),
        section("How to say \"my name is\" in Japanese", """
<p>Once you have the katakana, introducing yourself takes one sentence. The everyday form is <strong>私の名前はマイケルです</strong> — <em>watashi no namae wa Maikeru desu</em>, "my name is Michael". 名前 (namae) is "name"; 私の (watashi no) is "my".</p>
<p>Two phrases are worth knowing alongside it:</p>
<ul>
<li><strong>〜と申します</strong> (<em>to mōshimasu</em>), the polite, businesslike "I am called…": マイケルと申します. Use it on the phone or at a first meeting.</li>
<li><strong>よろしくお願いします</strong> (<em>yoroshiku onegaishimasu</em>) — "pleased to meet you", said at the end of the introduction. There is no exact English equivalent, and leaving it out is not rude, only abrupt.</li>
</ul>
<p>Note that the name does not change inside the sentence: マイケル stays マイケル whether you write it on a form or say it aloud.</p>
"""),
        section("If you actually live in Japan", """
<p>Then the katakana spelling stops being a curiosity and becomes paperwork. Your residence card carries your name in katakana (or in Latin letters, for some nationalities), bank forms ask for カタカナ, and delivery slips are printed with it. Getting the spelling consistent matters more than getting it elegant, one version across every document.</p>
<p>Some residents also register a 通称名, a Japanese-style alias used for everyday life. That is a different thing again: an alias has kanji and a meaning, and it is registered, not invented. This page does neither; it gives you the phonetic spelling that the forms are asking for.</p>
"""),
    ],
    "faq": [
        ("What is my name in Japanese?", "Type it in the converter above. An English name is written phonetically in katakana — Michael is マイケル (Ma-i-ke-ru), Emily is エミリー (E-mi-rii), and the checked list on this page gives the conventional spelling for 164 common names. If your name is on the list, use that form; if not, treat the rule-engine output as a draft."),
        ("How do you say \"my name is\" in Japanese?", "私の名前は [name] です — watashi no namae wa … desu. For example, 私の名前はマイケルです is \"my name is Michael\". A more formal alternative is [name] と申します (… to mōshimasu), used on the phone or at a business meeting."),
        ("Is this my real name in Japanese?", "It is your name written in Japanese script, phonetically. A Japanese name would have kanji and a meaning; a katakana form has neither, which is exactly why it is used for foreign names."),
        ("Why does my name have a ー in it?", "That is a long vowel, and it usually comes from an English \"er\", \"ar\" or \"or\". Peter → ピーター. It marks length, not an extra letter."),
        ("Should I use katakana or kanji?", "Katakana for a foreign name, on every official form. Kanji would mean assigning your name characters that carry meanings you did not choose, a different and much bigger decision."),
        ("Why is L written as R?", "Japanese has one liquid consonant row (ラ リ ル レ ロ) used for both l and r. Laura and Raura would be identical in katakana; context, not spelling, tells them apart."),
        ("Can I trust the output for a name not in the list?", "Treat it as a draft. The rule engine follows the same five rules, but unusual clusters need a speaker's ear. The list above is the part that is checked."),
        ("Can I use this for a tattoo or a business name?", "Please have a native speaker read it first. Katakana names look simple and are easy to get subtly wrong, and a tattoo is not a thing you revise."),
    ],
    "related": [
        ("Japanese names", "How a Japanese name is built — surname, given name, reading", "/japanese-names/"),
        ("Japanese name generator", "A Japanese-style name with kanji and meaning", "/japanese-name-generator/"),
        ("Japanese last names", "115 surnames with romaji and meaning", "/japanese-last-names/"),
        ("Japanese girl names", "165 given names with kanji and readings", "/japanese-girl-names/"),
        ("Japanese boy names", "166 male and masculine given names", "/japanese-boy-names/"),
        ("Chinese names", "How the Chinese equivalent works", "/chinese-names/"),
    ],
})

PAGES.append({
    "path": "/japanese-last-names/",
    "dir": "japanese-last-names",
    "title": "Japanese Last Names: 115 Surnames With Meanings & Romaji",
    "desc": ("115 Japanese last names in frequency order — kanji, romaji, what the kanji elements mean, the "
             "20 most common surnames, and notes on readings and origins."),
    "h1": "Japanese last names: 115 common surnames with meanings",
    "lead": ("Japanese surnames with the kanji, the romaji an English speaker would search for, and what the "
             "kanji elements actually mean — searchable and filterable by first letter, in frequency order."),
    "mode": "list",
    "modecfg": {"mode": "list", "source": "jp-surnames"},
    "tool": tool_list("jp-surnames"),
    "sections": [
        section("The Japanese last names list, and how to read it", """
<p>The table above is the <strong>Japanese last names list</strong> for this site: 115 surnames, ordered by how many people carry them. Each row gives the surname in kanji, its Hepburn romaji reading, and a gloss of the kanji elements — 佐藤 is <em>assist + wisteria</em>, 鈴木 is <em>bell + tree</em>.</p>
<p>Use the search box for a reading or a meaning (<em>Sato</em>, <em>mountain</em>), the first-letter chips to jump to a letter, and the order control to switch between frequency and alphabetical order. Nothing here is guessed: the readings are the ones families use, which — as the section below explains — are not always what the characters suggest.</p>
"""),
        section("The 20 most common Japanese surnames", """
<p>Sato, Suzuki, Takahashi, Tanaka, Watanabe, Ito, Yamamoto, Nakamura, Kobayashi and Kato account for a striking share of the population — roughly one person in ten carries one of the first three. If you are naming a Japanese character and want them to read as unremarkable, pick from this group.</p>
""" + top_surnames_ja_html(20) + """
<p>Most Japanese surnames are two kanji, and most of them were adopted in the Meiji era (1868–1912), when commoners were required to register a family name. That is why so many are transparently geographic: 山 mountain, 田 rice field, 川 river, 村 village, 本 base, 上 above, 下 below. 山田 is literally "mountain field".</p>
""", wide=True ),
        section("Japanese surnames and meanings: the kanji that keep showing up", """
<p>Once you can read a dozen kanji elements, a Japanese surname starts to explain itself. These are the ones that recur most across the list:</p>
<dl class="spec">
<div><dt>山 / 田</dt><dd>mountain / rice field — 山田 (Yamada) "mountain field", 山本 (Yamamoto) "foot of the mountain"</dd></div>
<div><dt>川 / 河</dt><dd>river — 石川 (Ishikawa) "stone river", 小川 (Ogawa) "small river"</dd></div>
<div><dt>木 / 林 / 森</dt><dd>tree / woods / forest — 鈴木 (Suzuki), 小林 (Kobayashi), 森 (Mori)</dd></div>
<div><dt>村 / 野</dt><dd>village / field — 中村 (Nakamura) "middle village", 野村 (Nomura)</dd></div>
<div><dt>中 / 上 / 下 / 小 / 大 / 高</dt><dd>middle, above, below, small, big, tall — position and size words used to tell one place from another</dd></div>
<div><dt>藤</dt><dd>wisteria, the mark of the Fujiwara clan and their retainers: 佐藤, 伊藤, 加藤, 藤田, 藤井</dd></div>
<div><dt>口 / 石 / 松 / 井</dt><dd>mouth (an opening), stone, pine, well — 山口 (Yamaguchi) "mountain mouth", 松本 (Matsumoto) "pine base"</dd></div>
</dl>
<p>A gloss is not a family legend. 鈴木 does not mean every Suzuki sells bells; it records what the family was known by when the name was registered, and the characters are the part that can be checked.</p>
"""),
        section("Readings are not predictable", """
<p>The one rule that matters: <strong>the same kanji can be read several ways, and the reading is not derivable from the characters.</strong> 東 is Higashi or Azuma. 上 is Ue or Kami. 角 is Sumi or Kaku. Two different families can share the kanji and pronounce it differently.</p>
<p>This cuts both ways. When writing a name, the kanji is what identifies it; when speaking, the reading is what identifies it, and you cannot infer one from the other. That is why Japanese forms ask for both, and why name dictionaries list readings rather than translating characters.</p>
<p>The romaji here uses Hepburn without macrons — <em>Takahashi</em>, not <em>Takahasi</em> or <em>Takahas.hi</em>, because that is the form people type into a search box.</p>
<p>The reverse problem has its own page. Writing a name that is not Japanese in Japanese does not depend on nanori at all, the spelling is fixed by convention, and the <a href="{{ROOT}}japanese-name-converter/">Japanese name converter</a> works from a 164-entry checked list.</p>
<p>To see these surnames paired with given names, the <a href="{{ROOT}}japanese-girl-names/">Japanese girl names</a> and <a href="{{ROOT}}japanese-boy-names/">Japanese boy names</a> pages carry the other half, and the <a href="{{ROOT}}japanese-name-generator/">Japanese name generator</a> combines a surname from this list with a given name from either pool.</p>
"""),
        section("Regional flavour", """
<p>Many surnames mark a region. 千葉 (Chiba), 宮崎 (Miyazaki) and 石川 (Ishikawa) are prefecture names used as surnames. 藤 (wisteria) appears in dozens of names — Fujiwara, Fujita, Fujimoto, Sato, Ito, Kato, Ando, Endo, because the Fujiwara clan was politically dominant for centuries and its name spread through branches and loyal retainers.</p>
<p>The names at the bottom of the list — 星野 (star field), 月島 (moon island), 朝霧 (morning mist) — are real surnames but read as poetic, and a character with one of those is being characterised by it whether the author intended that or not.</p>
"""),
        section("Family name, surname, last name: one list, three words", """
<p>Family name, surname and last name describe the same thing here. Japanese has one word for it — <strong>姓</strong> (sei) in the modern sense, or 名字 (myōji) in ordinary use, and the English alternatives are historical accidents, not distinctions.</p>
<p>The confusion comes from the word "last": English learned to call it the last name because its own names put the family at the end, and Japanese does the opposite. A Japanese surname is the <em>first</em> thing written and the <em>last</em> thing said in a romanized form. Every entry on this page is all three at once.</p>
<p>One more usage note worth knowing: Japanese women often keep their own surname after marriage rather than adopting the husband's, and in many contexts the family surname is a legal matter rather than a social one. 姓 is the right word on a form; 名字 is what people say out loud.</p>
"""),
    ],
    "faq": [
        ("What is the most common Japanese surname?",
         "佐藤 (Sato). 鈴木 (Suzuki) and 高橋 (Takahashi) follow, then 田中 (Tanaka) and 渡辺 (Watanabe). The top five cover a large share of the population. Sato is written with the characters for 'assist' and 'wisteria'."),
        ("What are common Japanese last names?",
         "Sato, Suzuki, Takahashi, Tanaka, Watanabe, Ito, Yamamoto, Nakamura, Kobayashi, Kato, Yoshida and Yamada make up the top of the frequency list, the same twelve are shown in the table above with their readings and kanji meanings."),
        ("Are Japanese surnames written before or after the given name?",
         "In Japanese, the surname comes first: 佐藤 蓮 is Sato Ren — Sato is the family name. In English-language writing, Japanese names are usually reordered to given-name-first, Ren Sato, to match Western convention. Both conventions are in use, so the order in a document is worth checking."),
        ("Why do so many Japanese surnames mean places?",
         "Because most of them were created in a short window. When the Meiji government required every household to register a surname, people took names from where they lived, a mountain, a field, a village, a river mouth. Surnames that predate that period belong mostly to former samurai and noble families, like Fujiwara or Sugawara."),
        ("Is 'Sato' the same as 'Satoh' or 'Satou'?",
         "Same name, different romanization. 佐藤 is Satō with a long final vowel; it is written Sato, Satoh or Satou depending on the system and the family's own preference. For search and forms, Sato is the standard."),
        ("Can I pick any kanji to go with a surname?",
         "For a real name no, the kanji are fixed by the family. For a fictional character, the given name kanji are a choice, but they should form a real, readable name: Japanese given names have conventional character sets, and a random pair of kanji reads as a mistake to a native reader."),
    ],
    "related": [
        ("Japanese names", "How a Japanese name is built — surname, given name, reading", "/japanese-names/"),
        ("Japanese name generator", "Combine a surname with a given name", "/japanese-name-generator/"),
        ("Japanese girl names", "165 given names with kanji and readings", "/japanese-girl-names/"),
        ("Japanese boy names", "166 male and masculine given names", "/japanese-boy-names/"),
        ("Chinese surnames", "The Chinese surname list, same format", "/chinese-last-names/"),
        ("Elf names", "Fantasy names built from syllables", "/elf-names/"),
    ],
})

ELF_TEXT = """
<p>Want names rolled on demand instead of reading a list? The <a href="{{ROOT}}elf-name-generator/">elf name generator</a> does that, filtered by family.</p>
<p>Looking for the December toy instead? Those are the <a href="{{ROOT}}elf-on-the-shelf-names/">Elf on the Shelf names</a>, a scout elf on a shelf, not a fantasy elf, and a completely separate list.</p>
<p>There is no registry of elf names, so anything claiming to be authoritative is inventing its own authority. What a usable elf-name tool needs instead is a consistent sound system: a small set of syllables, each with a meaning, combined by rule.</p>
<p>This library has four families — High, Wood, Dark and Sea, and each has its own syllables:</p><ul>
<li><strong>High elf:</strong> long vowels and luminous starts. <em>Ael</em> light, <em>Cael</em> sky, <em>Ith</em> silver, <em>Syl</em> moon.</li>
<li><strong>Wood elf:</strong> soft consonants and short vowels. <em>Fen</em> leaf, <em>Thal</em> green, <em>Nim</em> brook, <em>Mae</em> blossom.</li>
<li><strong>Dark elf:</strong> sibilants and clipped endings. <em>Vae</em> shadow, <em>Zin</em> thorn, <em>Mor</em> night, <em>Cyr</em> raven.</li>
<li><strong>Sea elf:</strong> water and tide. <em>Mar</em> tide, <em>Ond</em> wave, <em>Cor</em> coral, <em>Pel</em> deep water.</li>
</ul>
<p>Endings carry the second half of the meaning: <em>thil</em> of the stars, <em>dith</em> veil, <em>essa</em> blessing or pearl, <em>ond</em> deep root. So <em>Aelthil</em> reads as "light of the stars", a name whose meaning can be explained, which is exactly what a player or a writer needs when someone asks.</p>
"""

PAGES.append({
    "path": "/elf-names/",
    "dir": "elf-names",
    "title": "Elf Names — Four Families of Elf Names With Meanings",
    "desc": ("Elf names built from a syllable system: High, Wood, Dark and Sea elf families, each with "
             "pronounceable names and the meaning of their parts explained."),
    "h1": "Elf names",
    "lead": ("Names built from four syllable families — High, Wood, Dark and Sea, so every name is "
             "pronounceable, consistent within its family, and has a meaning you can explain."),
    "mode": "elf-list",
    "modecfg": {"mode": "elf-list", "count": 48},
    "tool": tool_elf_list(),
    "sections": [
        section("How elf names are built here", ELF_TEXT),
        section("The four families at a glance", """
<p>The family you pick does most of the characterisation for you. These are the conventions the syllable system follows:</p>
<dl class="spec">
<div><dt>High elf</dt><dd>Three syllables or more, open vowels, no hard stops. Reads formal, old, slightly cold.</dd></div>
<div><dt>Wood elf</dt><dd>Two syllables, soft endings on -el, -im, -eth. Reads practical and close to the ground.</dd></div>
<div><dt>Dark elf</dt><dd>One sharp consonant cluster, clipped final syllable. Reads severe — useful, but easy to overdo.</dd></div>
<div><dt>Sea elf</dt><dd>Flowing liquids, endings on -an, -il, -ena. Reads calm and slightly mournful.</dd></div>
</dl>
<p>If a name sounds wrong for the character, the fix is usually the family rather than the syllables. A Wood elf name borrowed for a Dark elf reads as soft; a Dark elf name borrowed for a High elf reads as a threat.</p>
"""),
        section("Pronouncing them", """
<p>The syllables are designed so an English reader gets them right on the first attempt: every vowel is short and pure, <em>ae</em> is two sounds ("ah-eh"), and stress falls on the first syllable of a two-syllable name and on the second of a three-syllable one.</p>
<p><em>Aelthil</em> is EL-thil. <em>Vaedith</em> is VAY-dith. <em>Nimdell</em> is NIM-dell. If a name needs a pronunciation note longer than that sentence, the syllable pair was a bad pick and the generator should have avoided it.</p>
"""),
    ],
    "faq": [
        ("Are these names from a specific book or game?",
         "No. These are original combinations from a syllable system, not names taken from any published setting. That is deliberate: borrowed names carry a setting's lore with them, and original ones can be dropped into any world without contradiction."),
        ("How many elf names can this generate?",
         "Each family combines eighteen to twenty prefixes with fifteen to seventeen endings, which works out to about 1,160 distinct names across all four. The list above is a sample, not the whole set, and the inventory is the limit, so extending it is a matter of adding syllables, not adding a model."),
        ("Why does each name have a meaning?",
         "Because the syllables have meanings, so the name does too — <em>Vae</em> shadow plus <em>dith</em> veil gives a shadow veil. A meaning line is the difference between a name and a random string of letters, and it is what lets you answer when someone asks what it means."),
        ("How do I pick one for a character?",
         "Start with the family, not the name. Decide whether the character is luminous, grounded, severe or calm, then take the first name from that family that you can pronounce without hesitating. If you stumble saying it, readers will too."),
    ],
    "related": [
        ("Elf name generator", "Roll names on demand with filters", "/elf-name-generator/"),
        ("Dark elf names", "Shadow, thorn and clipped endings", "/dark-elf-names/"),
        ("Night elf names", "Moonlight openings, luminous endings", "/night-elf-names/"),
        ("Wood elf names", "Greens, brooks and groves", "/wood-elf-names/"),
        ("High elf names", "Luminous three-syllable names", "/high-elf-names/"),
        ("Elf on the Shelf names", "The Christmas toy, not the fantasy kind", "/elf-on-the-shelf-names/"),
    ],
})


# ---------------------------------------------------------------- elf families
#
# One page per syllable family. The data already exists — 18 to 20 openings and
# 15 to 17 endings per family, so each page ships 100+ real names at build time
# instead of a spinner, and each one answers the setting questions that sit in
# the same search results (Skyrim, D&D, WoW) without pretending to be a wiki.

PAGES.append({
    "path": "/dark-elf-names/",
    "dir": "dark-elf-names",
    "title": "Dark Elf Names — 100+ Shadow, Thorn and Cinder Names",
    "desc": ("Dark elf names from the shadow syllable set — shadow, thorn, cinder, raven and night, with "
             "clipped endings. 100 names with meanings."),
    "h1": "Dark elf names",
    "lead": ("The same syllable system as the other families, turned cold: shadow, thorn, cinder, raven, "
             "with endings that stop the name short instead of letting it ring."),
    "mode": "elf-list",
    "modecfg": {"mode": "elf-list", "count": 100, "family": "dark"},
    "tool": tool_elf_list(),
    "sections": [
        section("What makes a name read as dark", """
<p>Four things, and they are all in the syllable table rather than in a mood. <strong>Openings</strong> come from loss and edge: <em>Vae</em> shadow, <em>Zin</em> thorn, <em>Kae</em> cinder, <em>Mor</em> night, <em>Nae</em> void, <em>Cyr</em> raven, <em>Dra</em> crimson. <strong>Endings</strong> stop rather than trail: <em>-dith</em> veil, <em>-ryn</em> blade, <em>-ish</em> ash, <em>-iss</em> silence, <em>-ir</em> gloom.</p>
<p>Put together, the name ends on a consonant cluster or a clipped vowel, which is why it sounds like something closing. A dark elf called <em>Vaelthil</em> would read high elf with a black coat on; <em>Vaedith</em> reads dark, because the ending is a veil and not a star.</p>
"""),
        section("Where these names fit, and where they do not", """
<p>Three settings own this corner of the genre and they do not agree with each other. Dungeons &amp; Dragons drow names lean on apostrophes and doubled consonants. Skyrim's Dunmer use short, blunt, almost Japanese-sounding forms. World of Warcraft blood elves go ornate and melodic, closer to high elf than to dark.</p>
<p>The names on this page are original combinations from one syllable system, not from any of those settings, and not lifted from their characters. That is deliberate: a borrowed name arrives with its setting's lore attached, and you spend the rest of the campaign explaining why your elf is called that.</p>
<p>Where these names do not fit: the December scout elf. That tradition has its own list, <a href="{{ROOT}}elf-on-the-shelf-names/">Elf on the Shelf names</a>, where a name has to survive being shouted across a room by a five-year-old.</p>
"""),
        section("The two mistakes everyone makes", """
<p><strong>Apostrophe soup.</strong> Two apostrophes in one name is a genre joke at this point. One is a rhythm mark; three is a keyboard accident. These names use none, and they still read dark.</p>
<p><strong>Consonant pileups.</strong> A name that the reader stumbles over gets skimmed, and a skimmed name is a forgotten character. The syllable table avoids collisions on purpose, the generator drops doubled letters and inserts a bridge consonant between two vowels, so every name on this page is readable on the first attempt.</p>
"""),
        section("Picking one for a character", """
<p>Start from the role, not from the sound. <strong>An enforcer</strong> takes a clipped two-syllable name (<em>Zinryn</em>, <em>Kaeiss</em>) because it sounds like a decision. <strong>An exile or a scholar</strong> takes three syllables with a veil or a gloom on the end (<em>Moraedith</em>, <em>Naevelir</em>) because it sounds like someone who has been elsewhere a long time. <strong>A villain</strong> should not get the darkest name in the list, the reader has to be able to say it without flinching, or the threat reads as theatrical.</p>
"""),
    ],
    "faq": [
        ("Are these drow names?",
         "No. They are original combinations from a syllable system, not names from D&D, Skyrim, World of Warcraft or any published setting. Drow names have their own conventions (apostrophes, doubled consonants) and this page deliberately does not copy them."),
        ("Why are there no apostrophes?",
         "Because most readers trip on them and the genre uses more of them than it needs. The dark sound here comes from the syllable meanings and the clipped endings, not from punctuation."),
        ("Can I use these in a novel or a game?",
         "Yes. They are ordinary combinations of invented syllables, so nothing stops you, the same is true of the whole library. Nothing on this site is a trademark clearance, though: a name you build a brand around deserves its own search."),
        ("What is the difference between these and the names on the elf names page?",
         "Only the family. That page mixes all four syllable sets; this one is the dark set alone, so every name here reads cold."),
    ],
    "related": [
        ("Elf names", "All four families in one list", "/elf-names/"),
        ("High elf names", "Luminous, three syllables", "/high-elf-names/"),
        ("Wood elf names", "Greens, brooks and groves", "/wood-elf-names/"),
        ("Elf name generator", "Roll a new batch by family", "/elf-name-generator/"),
        ("Elf on the Shelf names", "The Christmas toy, not the fantasy kind", "/elf-on-the-shelf-names/"),
    ],
})

PAGES.append({
    "path": "/wood-elf-names/",
    "dir": "wood-elf-names",
    "title": "Wood Elf Names — 100+ Names From Leaves, Brooks and Groves",
    "desc": ("Wood elf names from the green half of the syllable set — leaf, brook, fern, blossom and oak — "
             "with 100 names and the meaning of every part."),
    "h1": "Wood elf names",
    "lead": ("Wood elf names are short and botanical: <em>fen</em> leaf, <em>thal</em> green, <em>nim</em> "
             "brook, <em>sil</em> fern, with endings that mean grove, moss or deep root."),
    "mode": "elf-list",
    "modecfg": {"mode": "elf-list", "count": 100, "family": "wood"},
    "tool": tool_elf_list(),
    "sections": [
        section("What a wood elf name sounds like", """
<p>Soft consonants, short vowels, and an ending that lands on something growing. The openings in this family are almost all nouns you could point at outdoors — <em>Fen</em> leaf, <em>Thal</em> green, <em>Nim</em> brook, <em>Sil</em> fern, <em>Mae</em> blossom, <em>Dor</em> oak, <em>Wynn</em> meadow, <em>Las</em> mist, and the endings are the part of the plant you are looking at: <em>-del</em> leaf-shadow, <em>-eth</em> grove, <em>-im</em> moss, <em>-ara</em> thicket, <em>-ond</em> deep root.</p>
"""),
        section("Two syllables, and why that matters", """
<p>Wood elf names run two syllables where high elf names run three or more. That is the whole difference in register: a two-syllable name sounds like someone you could meet, and a three-syllable one sounds like someone with a title. <em>Nimdel</em> is a ranger. <em>Aelthilwen</em> is a ranger's queen.</p>
<p>It also makes the names easier to keep apart in a party or a chapter. If two wood elves in the same story both end in <em>-eth</em>, the reader will merge them by page four.</p>
"""),
        section("Where these names fit", """
<p>D&amp;D wood elves, Skyrim's Bosmer, and any setting where elves live close to the ground rather than in towers. The names here are original — built from the syllable table, not taken from a published setting, so they can be dropped into any world without dragging a license or a backstory along.</p>
<p>If you came here looking for the Christmas toy rather than a fantasy wood elf, the list you want is <a href="{{ROOT}}elf-on-the-shelf-names/">Elf on the Shelf names</a>.</p>
"""),
        section("The mistake that flattens this family", """
<p>Soft endings are the point, and soft endings everywhere make every name sound the same. If a roster of six wood elves all end in <em>-eth</em> and <em>-del</em>, they read as one character with six names. Mix in one hard consonant — <em>Dorrin</em>, <em>Thalk</em>, and the soft ones start working again.</p>
"""),
    ],
    "faq": [
        ("Are these Tolkien's wood elf names?",
         "No. Tolkien's Elvish has its own grammar and vocabulary, and borrowing from it usually shows. These are original syllable combinations that follow the same broad instinct — soft consonants, botanical meanings — without copying his language."),
        ("Do wood elves have surnames?",
         "In most settings yes, and they are usually place- or tree-based. This library generates given names; the elf names page covers how the family sets work, and a surname can be built from a second syllable pair."),
        ("Can I use these in a game or a novel?",
         "Yes. They are invented combinations of invented syllables. Nothing here is a trademark clearance, and a name you build a brand around deserves its own search."),
    ],
    "related": [
        ("Elf names", "All four families in one list", "/elf-names/"),
        ("Dark elf names", "Shadow, thorn and ash", "/dark-elf-names/"),
        ("High elf names", "Luminous, three syllables", "/high-elf-names/"),
        ("Elf name generator", "Roll a new batch by family", "/elf-name-generator/"),
        ("Elf on the Shelf names", "The Christmas toy, not the fantasy kind", "/elf-on-the-shelf-names/"),
    ],
})

PAGES.append({
    "path": "/high-elf-names/",
    "dir": "high-elf-names",
    "title": "High Elf Names — 100+ Luminous, Long-Syllable Names",
    "desc": ("High elf names with light, sky, silver and dawn in them, and endings for crown, whisper and "
             "tower — 100 names with meanings."),
    "h1": "High elf names",
    "lead": ("High elf names are the long ones: open vowels, luminous openings — <em>ael</em> light, "
             "<em>cael</em> sky, <em>ith</em> silver, <em>syl</em> moon, and endings for crown, whisper or tower."),
    "mode": "elf-list",
    "modecfg": {"mode": "elf-list", "count": 100, "family": "high"},
    "tool": tool_elf_list(),
    "sections": [
        section("What makes a name sound high", """
<p>Light and altitude, stated in the syllables rather than implied by them. <em>Ael</em> light, <em>Cael</em> sky, <em>El</em> star, <em>Ith</em> silver, <em>Vaen</em> dawn, <em>Syl</em> moon, <em>Ther</em> gold, <em>Lyr</em> song — then an ending that closes with authority: <em>-ria</em> crown, <em>-ndor</em> high tower, <em>-wen</em> whisper, <em>-ien</em> ancient.</p>
<p>Nothing in that list is harsh. There is no <em>k</em>, no <em>x</em>, no clipped final consonant, which is exactly why the family reads as carved rather than grown, the sound never has to stop abruptly.</p>
"""),
        section("Three syllables and the stress rule", """
<p>High elf names here run three syllables or more, and the stress falls on the second: ael-THI-len, cae-LY-ria, ith-VAEN-or. Say them with the stress on the first syllable and they collapse into generic fantasy; put it late and they sound like a spell being cast.</p>
<p>The same rule is why the names in this family get long without becoming unreadable, the vowels are open and the bridge consonant between two vowels is fixed, so there is always something to hold on to.</p>
"""),
        section("Where these names fit", """
<p>D&amp;D high elves, Skyrim's Altmer, and any setting where the elves are older, richer and colder than the people around them. These names are original combinations rather than Tolkien's Elvish or a setting's canon, which means no lore arrives with them and no explanation is owed.</p>
<p>For the December scout elf, none of this applies, the names for that tradition are in <a href="{{ROOT}}elf-on-the-shelf-names/">Elf on the Shelf names</a>.</p>
"""),
        section("Two ways this family goes wrong", """
<p><strong>Everything ends in -iel.</strong> Or <em>-wen</em>, or <em>-ria</em>. One ending repeated across a cast turns six characters into one. Vary the ending before you vary anything else.</p>
<p><strong>Too many vowels.</strong> <em>Aelaeiel</em> looks impressive and cannot be said. If a name has three vowel pairs in a row, it is decoration, not a name.</p>
"""),
    ],
    "faq": [
        ("Are these Tolkien's elf names?",
         "No. Tolkien's languages have their own grammar, and half-recalled Elvish is easy to spot. These are original syllable combinations that share the instinct — light, height, long open vowels — without reproducing his vocabulary."),
        ("Why do high elf names have more syllables?",
         "Because length reads as age and rank. A two-syllable name sounds like someone you could meet; a three- or four-syllable one sounds like someone with a title. The family is built so the extra syllables stay pronounceable."),
        ("Where is the stress?",
         "On the second syllable for the names on this page: ael-THI-len, cae-LY-ria, ith-VAEN-or. Stress on the first syllable flattens them; stress on the last makes them sound like an incantation."),
    ],
    "related": [
        ("Elf names", "All four families in one list", "/elf-names/"),
        ("Dark elf names", "Shadow, thorn and ash", "/dark-elf-names/"),
        ("Wood elf names", "Greens, brooks and groves", "/wood-elf-names/"),
        ("Elf name generator", "Roll a new batch by family", "/elf-name-generator/"),
        ("Elf on the Shelf names", "The Christmas toy, not the fantasy kind", "/elf-on-the-shelf-names/"),
    ],
})


# ---------------------------------------------------------------- elf on the shelf

PAGES.append({
    "path": "/night-elf-names/",
    "dir": "night-elf-names",
    "title": "Night Elf Names — 100+ Moonlit Names With Meanings",
    "desc": ("Night elf names built from moonlight: night, moon, silver and dusk openings with endings for "
             "stars and tide — 100 names with meanings."),
    "h1": "Night elf names",
    "lead": ("Night elf names are the moonlit half of the syllable set: night, moon, silver and dusk openings, "
             "closed with endings for stars, radiance or tide. Not the same tradition as dark elves; that is the "
             "point of the page."),
    "mode": "elf-list",
    "modecfg": {"mode": "elf-list", "count": 100, "source": "night"},
    "tool": tool_elf_night(),
    "sections": [
        section("What makes a name read as night elf", """
<p>Two things, and they pull in opposite directions on purpose. The <strong>opening</strong> is cold or nocturnal — <em>Mor</em> night, <em>Vae</em> shadow, <em>Nae</em> void, <em>Xan</em> dusk, <em>Syl</em> moon, <em>Ith</em> silver, <em>El</em> star, and the <strong>ending</strong> is luminous: <em>-thil</em> of the stars, <em>-ria</em> crown, <em>-ael</em> radiance, <em>-essa</em> blessing, or, from the sea set, <em>-yll</em> tide and <em>-ena</em> foam.</p>
<p>That combination is the whole trick. A name that ends on ash or silence is dark elf; a name that ends on stars or radiance while opening in the dark is night elf. <em>Mordith</em> is a veil over the night. <em>Morthil</em> is the stars through it.</p>
"""),
        section("Night elf is not dark elf", """
<p>The two get mixed constantly and they should not be. Dark elves in most settings are subterranean and severe — D&amp;D's drow, Skyrim's Dunmer, and their names are clipped and hard. Night elves are moon-and-forest creatures whose names are long and luminous even when the meaning is shadow.</p>
<p>Practically: if a name sounds like a warning, it is dark elf. If it sounds like a prayer said outdoors at midnight, it is night elf. The syllable table makes the difference explicit, and the two pages on this site share no names, the night list draws its openings from the dark set and its endings from the high and sea sets, so the result belongs to neither.</p>
"""),
        section("Where these names fit", """
<p>Night elves are most familiar from Warcraft, where the kaldorei convention pairs a nature word with a long, soft ending, the shape of Malfurion, Tyrande or Illidan without any of their letters. Those are Blizzard's characters; the names on this page are original combinations of invented syllables, built to sit in the same register without borrowing from a setting.</p>
<p>They also work outside it: any world where elves are nocturnal, druidic, or bound to a moon rather than a throne. If the setting has a moon cult, a night list reads more native than the high elf one.</p>
"""),
        section("Picking one for a character", """
<p>Start from what the character does at night. <strong>A sentinel or ranger</strong> takes a short two-syllable name ending in a tide or foam sound; it carries across a dark forest when shouted. <strong>A druid or priestess</strong> takes the long ending, stars or radiance, because the name is spoken in ritual and should sound like it. <strong>An exile</strong> takes a void or dusk opening with a luminous ending: the contrast does the work, and the reader hears the fall without being told about it.</p>
"""),
    ],
    "faq": [
        ("Are these night elf names from Warcraft?", "No. They are original combinations from a syllable system that pairs nocturnal openings with luminous endings. Warcraft's kaldorei names have their own sound and are Blizzard's; this page borrows the register, not the names."),
        ("What is the difference between night elf and dark elf names?", "The ending decides it. Dark elf names close on ash, silence or a blade; night elf names close on stars, radiance or tide even when they open in darkness. The two lists here share no names."),
        ("Are these elf names free to use in a story or a game?", "Yes; they are ordinary combinations of invented syllables. Nothing here is a trademark clearance, and a name you build a brand around deserves its own search."),
        ("Why do night elf names sound longer?", "Because the endings are luminous and vowel-heavy, and the bridge consonant rule keeps them pronounceable. Two syllables is the minimum; three is where they start to sound like a tradition rather than a label."),
        ("Do night elves have surnames?", "In most settings they use a house or lineage name, often a second syllable pair. This library generates given names; a surname can be built the same way from another pair."),
    ],
    "related": [
        ("Elf names", "All four families in one list", "/elf-names/"),
        ("Dark elf names", "Shadow, thorn and ash, the colder cousin", "/dark-elf-names/"),
        ("High elf names", "Luminous, three syllables", "/high-elf-names/"),
        ("Elf name generator", "Roll a new batch by family", "/elf-name-generator/"),
    ],
})

PAGES.append({
    "path": "/elf-on-the-shelf-names/",
    "dir": "elf-on-the-shelf-names",
    "title": "Elf on the Shelf Names: 150+ Best Cute & Funny Ideas (2026)",
    "desc": ("150+ Elf on the Shelf names — cute, funny and magical, with meanings, boy and girl ideas, "
             "and how to pick one your child can actually shout."),
    "h1": "Elf on the Shelf names",
    "lead": ("The doll arrives on the first of December and needs a name by breakfast. This is the Christmas "
             "toy, the scout elf that moves at night, not a fantasy elf, and the names below are the ones "
             "households actually use, each tagged with the sort of elf it fits."),
    "mode": "list",
    "modecfg": {"mode": "list", "source": "shelf"},
    "tool": tool_shelf_list(),
    "sections": [
        section("Elf on the Shelf name ideas: how to pick one in thirty seconds", """
<p>Three tests, in this order.</p>
<ul>
<li><strong>Can a five-year-old shout it across a room?</strong> Two syllables beats three. <em>Buddy</em> and <em>Pip</em> survive the school run; <em>Clementine</em> does not, and the child will shorten it anyway.</li>
<li><strong>Will you still like saying it on the twenty-third?</strong> The elf gets named once and discussed daily for three weeks. Anything you would not say forty times is the wrong name.</li>
<li><strong>Does it match what the elf actually does?</strong> This is the part that makes the name stick. A tidy elf called <em>Pickles</em> is a running argument; a destructive one called <em>Pickles</em> is a punchline.</li>
</ul>
"""),
        section("Character names that match the mischief", """
<p>Every note in the list above is about behavior, because that is what a name is for here. Some patterns:</p>
<ul>
<li><strong>The tidy elf</strong> — <em>Toby</em>, <em>Eli</em>, <em>Hazel</em>. Gets the gentle names, and the gentle jokes.</li>
<li><strong>The destructive one</strong> — <em>Ozzy</em>, <em>Fathead</em>-grade syllables, <em>Pickles</em>, <em>Zigzag</em>. Plurals and hard consonants help: <em>Sprinkles</em> is impossible to say angrily.</li>
<li><strong>The one that hangs upside down</strong> — <em>Comet</em>, <em>Dash</em>, <em>Nix</em>. One movement per name.</li>
<li><strong>The one that brings tiny props</strong> — <em>Pixel</em>, <em>Gizmo</em>, <em>Tinsel</em>. Slightly mechanical, slightly too much.</li>
</ul>
"""),
        section("Where these names actually come from", """
<p>Almost every name on this list falls into one of four groups, and the group tells you what the name will sound like at breakfast.</p>
<ul>
<li><strong>Diminutives of ordinary names.</strong> Buddy, Ollie, Toby, Tilly, Winnie, Greta, Hattie, Lottie. These read as warm and lived-in, and they are the safest choice: nobody has ever been confused by an elf called Tilly.</li>
<li><strong>Plants and nature.</strong> Holly, Ivy, Juniper, Hazel, Willow, Cedar, Fig, Plum, Moss, Twig. Seasonal without being a pun, and the ones that work in January as well as December.</li>
<li><strong>Festive words.</strong> Noelle (from <em>natalis</em>, birth), Tinsel, Jingle, Frost, Snowflake, Comet, Star. The highest-risk group: the name announces the joke, and by the twenty-third you have said it forty times.</li>
<li><strong>Ordinary objects, used deliberately.</strong> Pickles, Biscuit, Pudding, Mittens, Noodle, Pixel, Biscuit-grade silliness. This is where a child's sense of humour actually lives, and where an adult's patience runs out fastest.</li>
</ul>
<p>The origin line under each name is the real answer to "what does it mean". Most are word origins rather than meanings: Holly is the plant, Buddy is an old word for a brother, Noelle is a birth. None of them carry the family meaning a Chinese or Japanese name does, which is exactly why the notes on behavior sit beside them.</p>
"""),
        section("Names that backfire", """<p><strong>The joke name.</strong> <em>Elfis</em> is funny on day one and a chore by day ten, and the child will not let you retire it. If you want the joke, put it in the surname and give the elf an ordinary first name.</p>
<p><strong>A family member's name.</strong> Naming the elf after a sibling turns it into a comparison machine. The elf should be a character, not a stand-in.</p>
<p><strong>Anything you cannot spell.</strong> You will write it on a card, on a note from the elf, and in a group chat. Twice a week.</p>
"""),
        section("What the tradition actually is", """
<p>The doll and the book arrived together in 2005: a scout elf who watches during the day, flies back to report, and lands somewhere new each morning. The one rule that matters is that it cannot be touched, which is the rule that makes the whole thing work, the elf has to move on its own for the story to hold.</p>
<p>Naming the elf is not in the book. Households added it, the way households add everything. That is also why the names on this page are ordinary human names and kitchen-shelf words rather than fantasy inventions: nobody is naming an elf in the Tolkien sense. They are naming a doll that is about to end up in the fruit bowl.</p>
<p><em>The Elf on the Shelf is a book and doll from CCA and B, LLC. This page is an independent list of names families use and is not affiliated with or endorsed by them.</em></p>
"""),
        section("Renaming, second elves, and hand-me-downs", """
<p><strong>Can you rename it?</strong> Yes. Nothing breaks. Children do it, usually in the second week, when the elf has revealed its personality.</p>
<p><strong>Two elves, two names.</strong> Make them clearly different in length and first letter — <em>Pip</em> and <em>Sparkle</em>, not <em>Sparkle</em> and <em>Sparkles</em>. The child has to keep them apart at speed.</p>
<p><strong>A hand-me-down elf</strong> arrives with a name from another household. Keeping it is fine and often better: the name is the only continuity the doll has.</p>
"""),
    ],
    "faq": [
        ("Does the elf come with a name?",
         "No. The book never names the scout elf, and the doll is sold unnamed. Families invent the name, which is why there is no official list to check against."),
        ("Can we rename our elf after the first week?",
         "Yes, and children usually do once they see what the elf is like. Nothing about the tradition depends on the name staying fixed."),
        ("Is Elf on the Shelf a brand?",
         "Yes, the book and doll are from CCA and B, LLC. This page is an independent list of names families use, not an official one, and it is not affiliated with them."),
        ("What if my child picks a name I cannot stand?",
         "Say yes. The elf lasts three weeks and the child remembers being allowed to choose. You can steer the shortlist by reading two or three options out loud rather than the whole list."),
        ("Do the names have to be Christmassy?",
         "No. Half the list is ordinary human names — <em>Pete</em>, <em>Toby</em>, <em>Maisie</em>, and those often age better than a pun, because the joke in the house becomes the elf rather than the name."),
        ("What are good boy Elf on the Shelf names?",
         "The list tags 55 names as boy names: <em>Buddy</em>, <em>Sparky</em>, <em>Jasper</em>, <em>Milo</em>, <em>Pip</em>, <em>Finn</em>, <em>Ollie</em>, <em>Toby</em>, <em>Max</em> and <em>Theo</em> are the ones families reach for first. Favor two syllables that a five-year-old can shout, and avoid anything you would not want to say forty times before Christmas."),
        ("What are cute Elf on the Shelf names for a girl?",
         "The list tags 56 names as girl names: <em>Sparkle</em>, <em>Holly</em>, <em>Ivy</em>, <em>Noelle</em>, <em>Belle</em>, <em>Tilly</em>, <em>Poppy</em>, <em>Hazel</em>, <em>Winnie</em> and <em>Willow</em> are the most-picked. Festive words like <em>Snowflake</em> and <em>Tinsel</em> sit in the either-way group, so they work for any elf."),
        ("What are funny Elf on the Shelf names?",
         "The either-way list has the joke names: <em>Pickles</em>, <em>Sprinkles</em>, <em>Zigzag</em>, <em>Biscuit</em>, <em>Noodle</em>, <em>Pudding</em>, <em>Gizmo</em>, <em>Patches</em> and <em>Bubbles</em>. They suit an elf that gets into mischief, but a pun wears thin by the third week, so pair it with an ordinary first name if you are unsure."),
        ("What should we name two Elf on the Shelf friends?",
         "Give the pair clearly different lengths and first letters so a child can keep them apart at speed — <em>Pip</em> and <em>Sparkle</em>, or <em>Buddy</em> and <em>Tilly</em>. Avoid pairs that sound alike, like <em>Sparkle</em> and <em>Sparkles</em>, and keep the names you choose consistent from December to December."),
    ],
    "related": [
        ("Elf names", "The fantasy side: four syllable families", "/elf-names/"),
        ("Elf name generator", "Roll a fantasy elf name", "/elf-name-generator/"),
        ("High elf names", "For a very different sort of elf", "/high-elf-names/"),
    ],
})

PAGES.append({
    "path": "/elf-name-generator/",
    "dir": "elf-name-generator",
    "title": "Elf Name Generator — Roll Names by Family, With Meanings",
    "desc": ("Generate elf names on demand from four syllable families. Pick High, Wood, Dark or Sea, "
             "get a pronounceable name and the meaning of its parts."),
    "h1": "Elf name generator",
    "lead": ("Pick a family, roll a batch, keep what fits. Every name comes with a pronunciation-safe "
             "shape and a meaning built from its syllables."),
    "mode": "elf-gen",
    "modecfg": {"mode": "elf-gen", "count": 12},
    "interest": "elf",
    "tool": tool_generate(
        "elf-gen", 12,
        extra_fields=(
            '<div class="field"><span class="field-label">Family</span>'
            '<div class="chips" data-chips="family">'
            + "".join(f'<button class="chip" type="button" aria-pressed="false">{f["label"]}</button>'
                      for f in ELF["families"])
            + "</div></div>"
        ),
        note="Roll again as many times as you like, the names come from a local syllable library, not a model call."
    ),
    "sections": [
        section("How to use it without producing a joke name", """
<p>An elf name generator has one failure mode: names that are technically grammatical but sound like a sneeze. Three habits prevent it.</p>
<ol>
<li><strong>Choose the family first.</strong> One family per character, or per faction. Mixing High and Dark in one culture reads as inconsistency, not variety.</li>
<li><strong>Say it out loud before you write it down.</strong> If you stumble, delete it. A name readers cannot pronounce is a name they skip over.</li>
<li><strong>Keep the endings apart across a cast.</strong> If your protagonist is Aelthil, do not name the antagonist Vaelthil, the two will blur, and readers will lose track of who is who.</li>
</ol>
<p>The generator avoids double consonants at the join and caps names at thirteen letters for exactly this reason.</p>
""" ),
        section("What the syllables mean", """
<p>Names are composed from two parts, and the meaning line is simply the two glosses joined. Learn a dozen syllables and you can read almost any name the tool produces:</p>
<ul>
<li><strong>Light and sky:</strong> ael light · cael sky · el star · ith silver · vaen dawn · syl moon · ther gold · ori sunrise</li>
<li><strong>Ground and growth:</strong> fen leaf · thal green · nim brook · sil fern · mae blossom · dor oak · wynn meadow · las mist</li>
<li><strong>Night and edge:</strong> vae shadow · zin thorn · kae cinder · mor night · nae void · cyr raven · xan dusk · dra crimson</li>
<li><strong>Water:</strong> mar tide · ond wave · mer sea · cor coral · pel deep water · ria current · ner undertow</li>
</ul>
<p>Endings work the same way: <em>-thil</em> of the stars, <em>-wen</em> whisper, <em>-ria</em> crown, <em>-essa</em> blessing or pearl, <em>-ond</em> deep root, <em>-dith</em> veil.</p>
""" ),
        section("Beyond elves", """
<p>The same engine is useful for any non-human culture that needs a consistent sound: dwarves if you favor the ground and growth syllables with shorter joins, sea peoples from the water set, and fae or spirits from the light set with three syllables instead of two.</p>
<p>The rule that makes it work is the same in every case, a small syllable inventory, used consistently. A culture whose names draw on fifty unrelated sounds does not sound like a culture; it sounds like a list.</p>
""" ),
    ],
    "faq": [
        ("Is the generator deterministic?",
         "No. Each roll draws independently, so you will get different names. If you want the same name again, copy it; there is no seed to reproduce the batch."),
        ("Can the same name appear twice?",
         "Not within one batch: duplicates are filtered out. Across batches it can happen, because the syllable pool is deliberately finite."),
        ("What if I want a name for a male or female elf?",
         "Elf names in this system are unisex. Families carry the character, not gender; if you want a gendered feel, softer endings like -wen, -illa and -essa read feminine to most English readers while -dith, -ryn and -ath read masculine, but that is a convention of English, not a rule."),
        ("Can I use these names commercially?",
         "The names are generated combinations of common fantasy syllables and are not taken from any published work, so there is no licensing issue with them. That is not legal advice, and a distinctive name you build a brand around is worth a trademark search."),
    ],
    "related": [
        ("Elf names", "The full list, family by family", "/elf-names/"),
        ("Elf on the Shelf names", "For the December doll, not the fantasy kind", "/elf-on-the-shelf-names/"),
        ("High elf names", "Luminous three-syllable names", "/high-elf-names/"),
        ("Night elf names", "Moonlight openings, luminous endings", "/night-elf-names/"),
        ("Japanese name generator", "Japanese names with kanji", "/japanese-name-generator/"),
    ],
})

PAGES.append({
    "path": "/japanese-name-generator/",
    "dir": "japanese-name-generator",
    "title": "Japanese Name Generator — Surname and Given Name in Kanji",
    "desc": ("Generate a Japanese name: a real surname plus a given name, shown in kanji and Hepburn "
             "romaji, with the meaning of the given-name kanji."),
    "h1": "Japanese name generator",
    "lead": ("A surname people actually carry, a given name that goes with it, and both the kanji and the "
             "romaji, so the name is usable in a story, a form, or a conversation."),
    "mode": "jp-full",
    "modecfg": {"mode": "jp-full", "count": 12},
    "interest": "ja",
    "tool": tool_generate(
        "jp-full", 12,
        extra_fields=(
            '<div class="field"><span class="field-label">Given name for</span>'
            f'{chips("gender", [("Any", "any"), ("Girl", "female"), ("Boy", "male")], "any")}</div>'
            '<div class="field"><span class="field-label">How common</span>'
            f'{chips("rarity", [("Any", "any"), ("Common", "common"), ("Rare", "rare")], "any")}</div>'
        ),
        note="Surnames come from a frequency-ordered list; given names are curated, not assembled character by character."
    ),
    "sections": [
        section("What you get, and why it is ordered that way", """
<p>Each result shows three things: the name in kanji (佐藤 蓮), the romaji (Sato Ren), and the meaning of the given name's kanji (lotus). That is the minimum a usable Japanese name needs, because each layer is used in a different place.</p>
<p>The kanji is the name as it appears on a document, a business card or a sign. The romaji is what a non-Japanese reader will use, and the only part most people can pronounce. The meaning explains the choice, and it is the part that tells you whether the name suits the character you have in mind.</p>
<p>Note the order: <em>Sato</em> is the surname, written first. If you are writing for an English-language audience, that is usually reordered to <em>Ren Sato</em> to match Western convention — both are correct, but mixing them within one document is not.</p>
""" ),
        section("Surnames carry the region, given names carry the choice", """
<p>Surnames in Japan are inherited and mostly geographic in origin: 山田 mountain field, 小林 small forest, 中村 middle village, 石川 stone river. They were largely fixed in the Meiji era, which is why they are so transparent.</p>
<p>Given names are where the choosing happens, and they divide into three groups:</p>
<ul>
<li><strong>Nature:</strong> 蓮 lotus, 桜 cherry blossom, 楓 maple, 葵 hollyhock, 海 sea, 空 sky, 大地 the wide earth.</li>
<li><strong>Virtue:</strong> 誠 sincerity, 仁 benevolence, 勇 courage, 智 wisdom, 和 harmony.</li>
<li><strong>Sound and mood:</strong> 琴音 koto sound, 詩織 poem woven, 千尋 a thousand fathoms, 未来 the future.</li>
</ul>
<p>Modern Japanese given names are read by sound first and kanji second — parents choose how the name should sound, then pick kanji to match. That is why a single reading can map to several kanji sets, and why the kanji is not predictable from the pronunciation.</p>
""" ),
        section("Reading the romaji correctly", """
<p>Hepburn romanization is used here, without macrons: long vowels are written plainly, so <em>Yūto</em> appears as <em>Yuto</em> and <em>Satō</em> as <em>Sato</em>. For search, forms and casual use, that is the practical form.</p>
<p>Watch three things when pronouncing:</p>
<ul>
<li><strong>Every vowel is pronounced.</strong> <em>Sakura</em> is sa-ku-ra, three beats, not "sak-ra".</li>
<li><strong>Consonants are short.</strong> <em>Kaito</em> is ka-i-to; there is no stress accent, so do not hit the first syllable hard.</li>
<li><strong>Final -e and -o are not silent.</strong> <em>Misaki</em>, <em>Tomoko</em>, <em>Kaede</em> all end on a sounded vowel.</li>
</ul>
""" ),
        section("What a Japanese name generator can and cannot do", """
<p>A <strong>Japanese name generator</strong> has one honest job: pick a surname and a given name from data and show both with their readings. That is what this page does, and it is why every result carries kanji, romaji and the gloss of the given-name characters rather than a name on its own.</p>
<p>What a <strong>Japanese name generator</strong> cannot do is invent kanji combinations and call them names. Japanese given names use <em>nanori</em> — readings that exist only in names, so a pair of pretty characters with an invented reading produces something no native reader recognizes. The library here is curated for that reason, and the generator only draws from it.</p>
<p>If you came for a different job, several of them live next door: <a href="{{ROOT}}japanese-name-converter/">turn your own name into katakana</a>, <a href="{{ROOT}}japanese-last-names/">read the surname list</a>, or <a href="{{ROOT}}japanese-names/">start with how a Japanese name is built</a>. If you only want a feminine given name, the <a href="{{ROOT}}japanese-girl-name-generator/">Japanese girl name generator</a> is the same tool with the Girl pool already selected, and the <a href="{{ROOT}}japanese-girl-names/">Japanese girl names</a> and <a href="{{ROOT}}japanese-boy-names/">Japanese boy names</a> pages list the whole pool with kanji, readings and meanings.</p>
"""),
    ],
    "faq": [
        ("Is this a real Japanese name?",
         "The surname is real and common, and the given name is one people carry. It is a plausible combination rather than a registered name for a specific person; there is no claim that anyone on earth has exactly this name plus this spelling."),
        ("What does this Japanese name generator actually do?",
         "It draws a real surname from a list of 115 ranked by frequency, draws a given name from the male, female or combined pool, and shows the result in kanji with Hepburn romaji and the meaning of the given-name characters. It does not invent kanji or meanings."),
        ("Is there a Japanese name maker or converter as well?",
         "Those are the same job seen from two angles. A generator builds a Japanese name from the library, which is this page. A converter spells a name you already have, a foreign one — in katakana, and that is the separately linked page."),
        ("Why is the given name sometimes one kanji and sometimes two?",
         "Both are normal. Two-kanji given names (陽翔, 美咲) are common and read as modern; one-kanji names (蓮, 誠, 翼) are equally real and often read as slightly more classical or more assertive."),
        ("Can the surname and given name I get be combined differently?",
         "Yes, if it is your character. The surname is fixed by the family, but the given name kanji are a free choice — as long as the pairing forms a name a native reader recognizes. Random kanji pairs read as a mistake."),
        ("How do I write a Japanese name in English?",
         "Given name first, surname second — Ren Sato — unless the document is a Japanese form or an official record, which keeps the surname first. Do not hyphenate, and do not abbreviate the given name to an initial."),
        ("Is this a random Japanese name generator?",
         "Yes. Each roll randomly draws a real surname and a real given name from the library, with no repeat inside a batch, so a Japanese names generator that produces fresh combinations on every click is exactly what this is. The entries are curated even though the pairing is random; no kanji or reading is invented."),
        ("Does every generated Japanese name show its meaning?",
         "It does; this is a Japanese name generator with meanings built in. Each result prints the kanji, the Hepburn romaji and the gloss of the given-name characters together, rather than a name on its own, so you can judge whether the meaning fits the person or character."),
    ],
    "related": [
        ("Japanese names", "How the surname and given name fit together", "/japanese-names/"),
        ("Japanese girl name generator", "The same tool, preset to feminine names", "/japanese-girl-name-generator/"),
        ("Japanese last names", "115 surnames in frequency order", "/japanese-last-names/"),
        ("Japanese girl names", "Given names with readings and meanings", "/japanese-girl-names/"),
        ("Japanese boy names", "Male and masculine given names", "/japanese-boy-names/"),
        ("Your name in Japanese", "Katakana spelling of your own name", "/japanese-name-converter/"),
    ],
})


PAGES.append({
    "path": "/japanese-girl-name-generator/",
    "dir": "japanese-girl-name-generator",
    "title": "Japanese Girl Name Generator — Names in Kanji and Romaji",
    "desc": ("Generate a Japanese girl's name: a real surname plus a feminine given name, in kanji and "
             "Hepburn romaji, with the meaning of every name."),
    "h1": "Japanese girl name generator",
    "lead": ("A surname people actually carry and a feminine given name that goes with it, rolled together "
             "and shown in kanji, romaji and meaning. The Girl pool is selected by default; the chip above "
             "lets you widen it."),
    "mode": "jp-full",
    "modecfg": {"mode": "jp-full", "count": 12, "gender": "female"},
    "interest": "ja",
    "interest_variant": "girl",
    "tool": tool_generate(
        "jp-full", 12,
        extra_fields=(
            '<div class="field"><span class="field-label">Given name for</span>'
            f'{chips("gender", [("Any", "any"), ("Girl", "female"), ("Boy", "male")], "female")}</div>'
            '<div class="field"><span class="field-label">How common</span>'
            f'{chips("rarity", [("Any", "any"), ("Common", "common"), ("Rare", "rare")], "any")}</div>'
        ),
        note="The Girl pool is 165 curated feminine given names; surnames stay real and frequency-ordered.",
    ),
    "sections": [
        section("What makes a Japanese given name read as feminine", """
<p>Japanese names are not grammatically gendered the way many European names are, so a name signals feminine through convention rather than a rule. Three patterns carry most of the signal, and every name in the Girl pool follows at least one of them.</p>
<ul>
<li><strong>Feminine endings.</strong> <em>-ko</em> (子, child) in 花子 and 莉子, <em>-mi</em> (美, beauty) in 美咲 and 絵美, <em>-ka</em> (花/香, flower or fragrance) in 百花, and <em>-na</em> in 陽菜. The endings are tendencies, not laws — 蓮 can be used for any gender, but they are how a reader guesses.</li>
<li><strong>Nature kanji read as gentle.</strong> 桜 cherry blossom, 葵 hollyhock, 楓 maple, 咲 blossom, 雛 the young bird. The same characters appear in masculine names with different readings, which is why the curated reading matters more than the character alone.</li>
<li><strong>Sound-first modern names.</strong> Parents increasingly choose a soft spoken form — Hina, Yua, Himari, and then fit kanji to it. Two different kanji sets can share one sound, so the generator always prints the kanji and the romaji together rather than a sound on its own.</li>
</ul>
<p>None of this is a verdict about who may use a name. It describes how the name is read in present-day Japanese usage, which is the information a writer or a parent actually needs.</p>
"""),
        section("How this generator builds a girl's name", """
<p>Every roll does the same two draws, in order. First a surname from the 115-name frequency list, so the result looks like a name you could meet rather than an invented family. Then a given name from the feminine pool of 165 curated entries, never assembled character by character.</p>
<p>The result is printed three ways at once: the kanji as it appears on a document (佐藤 陽菜), the Hepburn romaji a non-Japanese reader can say (Sato Hina), and the meaning of the given-name kanji. The kanji is not predictable from the sound because of <em>nanori</em>, the name-only readings, so a generator that invented pretty characters with guessed readings would produce something no native reader recognizes; this one only draws names people carry.</p>
<p>It is a <strong>random Japanese girl name generator</strong> in the honest sense: each roll is a fresh random pairing from the library, and no combination is repeated inside one batch. Switch the chip to Any to draw from the combined male and female pools, or to Boy to compare.</p>
"""),
        section("Surname first, then the given name", """
<p>The output keeps Japanese order — <em>Sato Hina</em> has the family name first. For an English-language document the convention is usually reversed to <em>Hina Sato</em>; both are correct, but pick one order and hold it across the whole piece rather than mixing them.</p>
<p>Hepburn romaji here omits macrons, so long vowels are written plainly (Yūto becomes Yuto). When you say the name, every vowel is sounded, consonants are short, and a final -e or -o is never silent: <em>Hina</em> is hi-na, two even beats with no stress accent.</p>
"""),
    ],
    "faq": [
        ("Does every name come with its meaning?",
         "Yes. Each result shows the kanji, the Hepburn romaji and the meaning of the given-name characters together, so this is a Japanese girl name generator with meanings printed next to the name rather than a list of sounds."),
        ("Are these real Japanese girl names?",
         "The surnames are real and frequency-ranked, and the given names are 165 feminine names people carry. The pairing of the two is a plausible combination, not the registered name of one specific person."),
        ("Is this a random generator?",
         "It is. Every roll randomly draws one surname and one feminine given name from the library, with no repeat inside a batch of twelve. Nothing is invented — random here means a fresh combination of real entries."),
        ("Can I generate a boy's name or a gender-neutral one here?",
         "Use the chip above the results. Girl is selected by default on this page; Any draws from the combined 331-name pool and Boy from the masculine one. The main Japanese name generator starts on Any."),
        ("Why can the same kanji mean different things in different names?",
         "Japanese given names use nanori readings that exist only in names, so a character's dictionary reading is not always its name reading. The library fixes the reading per entry, which is why the romaji is shown with the kanji instead of being guessed."),
        ("How do I write the name in English?",
         "Given name first, surname second — Hina Sato — unless you are filling a Japanese form, which keeps the surname first. Do not hyphenate it or shorten the given name to an initial."),
    ],
    "related": [
        ("Japanese name generator", "The main generator, starting on Any gender", "/japanese-name-generator/"),
        ("Japanese girl names", "Read and search the 165-name feminine list", "/japanese-girl-names/"),
        ("Japanese boy names", "The masculine half of the same library", "/japanese-boy-names/"),
        ("Japanese last names", "115 surnames in frequency order", "/japanese-last-names/"),
        ("Your name in Japanese", "Katakana spelling of a non-Japanese name", "/japanese-name-converter/"),
    ],
})


# ---------------------------------------------------------------- pricing

PRICING_INTRO = (
    """<p>The ordinary generators are free and stay free. AI review and AI name selection each have their own daily free allowance. Optional one-time AI credit packs are shown inside the relevant tool only when Waffo checkout is configured; the exact price is displayed before you pay. The other features below are still a queue — leave an address against one and you will hear when it exists.</p>"""
    if AI_STUDIO else
    """<p>Nothing here is for sale. The generators are free and stay free; the rest of this page is a list of things people keep asking for, and each one gets built when enough people ask. Leave an address against the one you want and you will hear when it exists — no account, no card, nothing charged.</p>"""
).strip()

PRICING_WHY_TITLE = "Free allowances and optional credit packs" if AI_STUDIO else "Why nothing is for sale yet"
PRICING_WHY_BODY = (
    """<p>The ordinary generators are not a trial and will not be taken away. Rolling names and reading their meanings costs almost nothing to serve. AI requests cost more, so review gets 3 free requests per network per UTC day and AI selection gets 1; these are request allowances for syntactically valid submissions that reach the allowance check; malformed input rejected before that point is not counted. A provider failure still uses a free request, while a paid credit reserved for a failed provider call or unusable model output is returned.</p>
<p>If the operator has configured Waffo, each tool can offer a separate paid pack of review or name-generation credits. Paid credits are spent only after that network's free allowance for that tool is used. There is no subscription and no account: the browser creates an <strong>NF-… access code</strong>, and the server stores only its SHA-256 hash plus the balance. Save the code; it is the only way to restore paid usage after clearing browser data or changing device. Prices, taxes and the final charge are shown by Waffo checkout, not invented here.</p>
<p>The planned export, commercial-batch, human-review and name-from-mine features are not included in these AI credit packs and are not pre-sold. If one never gets built, no payment for that feature has been taken.</p>"""
    if AI_STUDIO else
    """<p>It is easy to put a price on a page and call the page a product. It is harder to find out whether anyone wants the thing before it exists. So the order here is reversed: ask first, build second, price third.</p>
<p>The free generators are not a trial and will not be taken away. Rolling names and reading their meanings costs almost nothing to serve, which is why it can stay free forever. The planned features cost real work, a file built to your columns, a batch cleared for commercial use, a person reading one name against a family, and each one gets built when the addresses asking for it justify the work.</p>
<p>That means no pre-order, no founding-member discount, no fake checkout button. If a planned feature never gets built, nothing was charged and nothing is owed.</p>"""
)

REVIEW_AVAILABLE_ITEM = (
    "\n      <li><strong>AI name review</strong>, an existing Chinese, Japanese or Korean name, judged against your use; 3 free requests per network per UTC day</li>"
    "\n      <li><strong>AI name generator</strong> — 1 free model request per network per UTC day; the ordinary generators remain unlimited</li>"
    if AI_STUDIO else ""
)
PRICE_FREE_SUB = (
    "Generators unlimited; separate free AI allowances" if AI_STUDIO else "No account, no limit"
)
REVIEW_PLANNED_ITEM = (
    "<li><strong>Human name review</strong> — native-speaker dialect and family checks beyond the AI report</li>"
    if AI_STUDIO else
    "<li><strong>Name review</strong> — homophones, family fit, and the use you state</li>"
)

PRICE_CARDS = f"""
<div class="price-grid">
  <div class="price-card price-card-lead">
    <p class="caps">Available now</p>
    <p class="amount">Free</p>
    <p class="price-sub">{PRICE_FREE_SUB}</p>
    <ul class="price-list">
      <li>Every generator, unlimited rolls</li>{REVIEW_AVAILABLE_ITEM}
      <li>All eight reference pages</li>
      <li>Copy one name at a time</li>
      <li>Meaning explained for every name</li>
    </ul>
    <p class="price-foot">Working today</p>
  </div>
  <div class="price-card">
    <p class="caps">Planned</p>
    <p class="price-sub">Not built, not priced</p>
    <ul class="price-list">
      <li><strong>Bulk export</strong> — 100 names in one file, readings and meanings filled in</li>
      <li><strong>Commercial batch</strong> — names cleared for a game, a brand or a novel</li>
      {REVIEW_PLANNED_ITEM}
      <li><strong>From your own name</strong>, a Chinese or Japanese name built out of the one you already have</li>
    </ul>
    <p class="price-foot">Ask for one below</p>
  </div>
</div>
""" + interest_box("pricing", options=[
    ("bulk-export", "Bulk export — 100 names in a file"),
    ("commercial-batch", "Commercial batch — cleared for a game or brand"),
    ("name-review", "Human name review — dialect homophones and family fit" if AI_STUDIO else "Name review — homophones and family fit"),
    ("name-from-mine", "From my own name, a Chinese or Japanese name built from mine"),
]) + ("""
<p class="price-caveat">AI credit packs appear in the tool only when Waffo checkout and D1 credit storage are configured. If no pack or price is shown, AI paid checkout is unavailable and nothing can be bought. The other planned features above are a queue, not a catalogue or a pre-order.</p>
""" if AI_STUDIO else """
<p class="price-caveat">No payment is connected, no price is set, and nothing on this page can be bought. The list above is a queue, not a catalogue.</p>
""").strip()

PAGES.append({
    "path": "/about/",
    "dir": "about",
    "title": "About Namefolk — Every Name Comes From a Checked Library",
    "desc": ("Namefolk generates Chinese, Japanese and Korean names and elf names from checked "
             "libraries, with the reading and the meaning printed next to every name."),
    "h1": "About Namefolk",
    "lead": ("Namefolk is a tool that generates Chinese names, Japanese names, Korean names and elf names. Every name comes "
             "from a checked library, and every entry carries its reading and its meaning."),
    "mode": "none",
    "modecfg": {"mode": "none"},
    "tool": "",
    "sections": [
        section("What this site is", """
<p><strong>Namefolk is a name generator for Chinese names, Japanese names, Korean names and elf names.</strong> It is one site rather than four because the four libraries are built the same way, a curated set of names, each with the characters, the reading a person actually uses, and a plain gloss of what those characters say.</p>
<p>There are two kinds of page here. The <strong>generators</strong> roll names from the library: <a href="{{ROOT}}">Chinese</a>, <a href="{{ROOT}}japanese-name-generator/">Japanese</a>, and <a href="{{ROOT}}elf-name-generator/">elf</a>. The <strong>lists</strong> are reference pages you can read and search: surnames, given names, elf families. Both draw on the same data, so a name you see in a list is a name the generator can produce.</p>
"""),
        section("What it is not", """
<p><strong>No language model writes a name here.</strong> Nothing invents a name, a reading or a meaning when you click Generate. That is a deliberate constraint: a model asked for Chinese names will produce three characters that look plausible and are wrong, an unusable name for a person, and a fabricated etymology for a writer.</p>
""" + (
"""<p><strong>Free tools, with optional AI credits.</strong> There is no account and no subscription. The ordinary generators are free; the AI tools have separate daily free allowances, and may offer one-time paid credit packs through Waffo when the operator has configured them. If no pack or price is shown in the tool, paid checkout is unavailable. Separately, a visitor can leave an email address against a planned feature.</p>""" if AI_STUDIO else """<p><strong>Nothing is for sale.</strong> There is no account, no subscription, no price and no checkout. The pages that describe planned features say so in those words, and the only thing a visitor can submit is an email address against a feature they want.</p>"""
) + """
<p><strong>No invented authority.</strong> The site does not claim to know every dialect, does not promise that a name is free of puns, and does not describe itself as a cultural authority. Where a judgment needs a native speaker, the page says so and stops.</p>
"""),
        *([section("Where the model is involved", """
<p>The <a href="{{ROOT}}ai-name-generator/">AI studio</a> sends a brief to a language model. The constraint above still holds, because the model is given a numbered list of library entries and answers with numbers and a reason; it never types a name. The name, the reading and the meaning in the result are rebuilt from the library, so the only thing the model can get wrong is the choice, and the choice is printed next to its reason where you can judge it.</p>
<p>The <a href="{{ROOT}}name-review/">AI name review</a> works the other way round: you bring an existing name, and the model assesses its fit for a person, character or brand. Exact library matches are shown separately from its opinion. If the writing is outside the library, or the reading and meaning are supplied by you, the report says so; the model is not allowed to present those as checked facts.</p>
<p>Neither feature saves the name or notes you send. What this site keeps is a salted counter for each daily allowance and, only if you buy or restore paid credits, an access-code hash and credit ledger. The <a href="{{ROOT}}privacy/">privacy page</a> has the detail.</p>
""")] if AI_STUDIO else []),
        section("How the libraries are built", """
<p>Names are curated by hand and stored as data, not generated at runtime. Each entry holds the characters, the reading, a short gloss of the characters, a rarity and, where it is useful, an era tag, because a Chinese name from the 1960s and one from the 2010s are different signals, and a list that ignores that is only half useful.</p>
<p>Readings are the part most name lists get wrong. Japanese given names use <em>nanori</em>, readings that exist only in names, so 陽菜 is Hina and not something derivable from the characters. Chinese surnames have several characters per sound — 张 and 章 are both Zhang. Printing a kanji or a character without its reading produces a list nobody can use, which is why every row on this site carries one.</p>
"""),
        section("Who it is for", """
<p>Writers and game masters naming characters, parents and grandparents naming a child, people choosing a Chinese or Japanese name for themselves, and anyone who needs to know what a name actually means before using it.</p>
<p>It is not built for bulk data buyers: there is no export, no API and no commercial license yet. When those exist, they will be described on the <a href="{{ROOT}}pricing/">pricing page</a> before they are sold.</p>
"""),
        section("Corrections", """
<p>If a reading is wrong, a meaning is misleading, or a name is not one people actually carry, say so: <a href="mailto:support@namefolk.app">support@namefolk.app</a>. Corrections are applied to the library and the page is rebuilt, so the fix reaches every list at once.</p>
<p>The data is the product here, and a wrong entry costs more than a missing one.</p>
"""),
        section("How the site is built", """
<p>Static HTML, generated from the libraries by a script, deployed to Cloudflare. Each list page ships its first hundred rows in the HTML rather than filling them in with JavaScript, so the names exist for a reader with scripts off and for a crawler. The server-side code is a counter and the interest form — neither stores an IP or sets a cookie.""" + (" The AI generator and review routes write separate salted daily counters; paid packs additionally store a code hash and credit balance." if AI_STUDIO else "") + """ Two cookieless analytics scripts count ordinary page views in the browser and neither writes a cookie; the privacy page spells out exactly what each one stores.</p>
"""),
    ],
    "faq": [
        ("Is Namefolk a single tool or four?", "One site with four libraries — Chinese, Japanese, Korean and elf — built the same way and sharing one design. A Chinese name and an elf name are not variations of each other, so the pages are separate even though the method is the same."),
        ("Does it use AI to generate names?",
         "Not to write them. One page sends your brief to a model so it can pick three entries from the library and explain why; another gives a qualitative second opinion on an existing name. In the generator, the name, reading and meaning always come from the library; in the review, verified facts and AI judgment are shown separately. The other pages involve no model at all."
         if AI_STUDIO else
         "No. Names are stored, not generated by a model, and meanings are glosses of the characters rather than model output. This is the main reason the meanings can be trusted."),
        ("Can I ask for a correction?", "Yes — email support@namefolk.app with the name and what is wrong. Corrections go into the library and every page that lists the name is rebuilt from it."),
        ("Do you collect anything?",
         "The AI generator and name review send the name, brief or review notes you type to the model provider and this site stores neither. Beyond that: ordinary page views from two cookieless analytics scripts (the analytics scripts store nothing in the browser; their random id is in memory for that page load only), review events containing only culture, use, verdict and error metadata, a separate aggregate count of page views that produced a name, separate salted per-day counters for the AI allowances, an access-code hash and credit ledger if paid packs are used, and any email address someone chooses to leave against a planned feature."
         if AI_STUDIO else
         "Three things, all described on the privacy page: ordinary page views from two cookieless analytics scripts (nothing stored in the browser; a random in-memory id for that page load only), an aggregate count of page views that produced a name, and any email address someone chooses to leave against a planned feature. Nothing else."),
    ],
    "related": [
        ("AI name generator", "A brief in, three library names out, with reasons", "/ai-name-generator/"),
        ("Chinese names", "How a Chinese name is built, and what it means", "/chinese-names/"),
        ("Japanese names", "Surnames, given names and the reading problem", "/japanese-names/"),
        ("Pricing", "What is free, and what is only planned", "/pricing/"),
    ],
})

PAID_PRIVACY_SECTION = section("Paid AI packs and your access code", """
<p>If you buy or restore paid AI credits, this site stores an <strong>SHA-256 hash of your access code</strong>, the tool it belongs to, its credit balance, product ID, purchase ID, Waffo order ID, order status and the relevant dates. The database also has append-only purchase and refund ledger rows so a repeated Waffo notification cannot grant or revoke the same pack twice. It does not store the plaintext code, your reviewed name, generator brief, reading, meaning, notes, buyer email or card details in those tables.</p>
<p>The plaintext <strong>NF-… code is kept in your browser's localStorage</strong> only after you create it at checkout or enter it to restore a balance. It is sent to this site as a request header or in a balance/checkout POST, never put in the page URL or sent to pvuv. Anyone who has the code can use its credits, so save it like a password. Clearing browser storage removes the only copy held by that browser; the server cannot turn its hash back into the code or email it to you.</p>
<p>Waffo handles the checkout and may collect your email, payment details and billing information under its own privacy policy. This site's checkout request sends Waffo the product ID, currency, purchase ID, tool and credit amount — <strong>not your access code, name or brief</strong>. Waffo's signed webhook is verified before any credit is granted.</p>
<p>Paid order, credit and refund records are retained while the code has a balance and for as long as needed to handle retries, refunds, disputes and financial record-keeping. They are not part of the 90-day anonymous free-request counter. To ask about or delete pseudonymous paid records, contact support and provide the access code so its hash can be located; do not post the code publicly.</p>
""") if AI_STUDIO else None


PAGES.append({
    "path": "/privacy/",
    "dir": "privacy",
    "title": "Privacy — What Namefolk Collects, in Plain English",
    "desc": "Namefolk keeps no accounts and sets no cookies. Exactly what the cookieless analytics record, "
            "where it goes and how to have it deleted.",
    "h1": "Privacy",
    "lead": ("There is no account and no cookie here. "
             + ("Five kinds of information can be recorded — page views and product events counted by cookieless analytics, a name-event "
                "counter, an email address if you type one, separate salted rows for the AI tools' daily "
                "allowances, and an access-code hash plus order/credit ledger if you use paid packs, each described below."
                if AI_STUDIO else
                "Three things get recorded — page views counted by two cookieless analytics scripts, a separate "
                "counter when a page produces a name, and an email address if you type one, each "
                "described below in the order it happens.")),
    "mode": "none",
    "modecfg": {"mode": "none"},
    "tool": "",
    "sections": [
        section("A page view that produces a name is counted", """
<p>When a page produces a name, one row is written with four values: the kind of event, the page path, the generated name, and which library it came from. That is how the site knows which pages are used and which features people ask for.</p>
<p><strong>Not written in this row:</strong> your IP address, your browser or device, or the page you arrived from. There is no identifier in it at all, which means these rows cannot be traced back to you even in principle. The separate analytics script described next does collect some of those things, which is why it gets its own section.</p>
"""),
        section("Two cookieless analytics scripts count ordinary page views", """
<p>Every page loads one small script from pvuv.ai, an analytics service, to count ordinary page views and sessions and to see which pages are read most and where readers arrive from. It runs in <strong>cookieless mode</strong> and writes nothing to your browser at all: no cookie, no local storage, no persistent identifier. The visitor and session ids are random values kept in the page's memory for that one page load and discarded afterwards, which means two separate visits cannot be joined into one person by anything stored on your device.</p>
<p>The events it sends contain the page path, the page you arrived from (including any UTM campaign parameters), your screen size, language and time zone, and coarse device signals the service uses to separate people from bots. Your IP address reaches the service only to be turned into a keyed hash and is never stored as plain text; nothing on this site gives it your name or email address. The service's own privacy policy is at <a href="https://www.pvuv.ai/privacy">pvuv.ai/privacy</a>.</p>""" + ("""
<p>The review tool also sends a small product event when you submit or finish a report. It contains the name tradition, intended use, verdict, whether the writing matched the library, and an error code when something fails — never the name, reading, meaning, notes or email address.</p>""" if AI_STUDIO else "") + """
<p>The second script is not added by this site's code at all: Cloudflare's edge network injects its own Web Analytics beacon into every response, and it counts the same kinds of page views from the same requests. It is cookieless as well, does not follow visitors across other websites, and is switched on or off in the Cloudflare dashboard rather than in these pages; its statistics stay inside the Cloudflare account that hosts the site.</p>
<p>Blocking either script changes nothing about the site, every generator and list works without them, and no feature is gated on being measured.</p>
"""),
        section("An email address, only if you type one", """
""" + ("""<p>The AI review form does not ask for or store an email address. The separate interest form asks for an address against a planned feature, so that you can be told if that feature gets built.""" if AI_STUDIO else """<p>The site has one form. It asks for an address against a planned feature, so that you can be told if that feature gets built.""") + """ If you submit it, three things are stored: the address, the feature you picked, and the day.</p>
<p>An address is also used to send one notification email to the site's operator, so the request is actually seen. That email is relayed by Resend, which processes it as a service provider. Nothing is added to a mailing list, and nothing is sent to you unless the feature you asked for exists.</p>
"""),
        *([section("The AI generator and name review", """
<p>Two tools send what you type to a language model. The generator sends your optional name, culture, gender lean, tags and brief so it can return a shortlist. The review sends the existing name, culture, use, priorities, optional reading and meaning, family characters and notes so it can assess fit. These requests go to the model provider configured on this deployment. Nothing else on the site calls a model.</p>
<p><strong>Not stored by this site:</strong> the names, review notes, readings, meanings, tags or the model's reply. They exist for the length of the request and are not logged in the application database. Each request increments a counter keyed by the day, the tool and a salted hash of your network, to enforce separate daily allowances — 3 review requests and 1 generator request. The salt is a deployment secret, so the row cannot be turned back into an address from the database alone. When the free allowance is exhausted, a valid paid code can be used and one credit is atomically deducted for that tool.</p>
<p><strong>The provider's terms apply to the request itself.</strong> If you would not paste something into a chat window, do not put it in the brief or review notes. When no model is configured the generator falls back to a picker that runs in your browser against the same public library file; the review says that it is unavailable rather than pretending to produce an AI report.</p>
""")] if AI_STUDIO else []),
        *([PAID_PRIVACY_SECTION] if AI_STUDIO else []),
        section("What is not here", """
<p>No cookies: both analytics scripts run in cookieless mode and nothing else on the site writes one. No Google Analytics, no Meta pixel, no advertising tag. No account, no login, no profile. No selling or sharing of anything with a data broker, the analytics services process page-view statistics and are never given an email address or anything you type, so the data here is a set of pseudonymous counters""" + (", salted allowance rows and, only for paid AI use, a code hash with order/credit rows" if AI_STUDIO else "") + """ and, if you typed it, an address.""" + (" The paid access code itself is stored in localStorage, not a cookie." if AI_STUDIO else "") + """</p>
"""),
        section("Who processes it", """
<ul>
<li><strong>Cloudflare</strong> — hosting, DNS and the edge network that serves the pages; the same edge injects the cookieless Web Analytics beacon described above.</li>
<li><strong>Resend</strong> — relays the single notification email described above.</li>
<li><strong>pvuv.ai</strong> — receives the cookieless page-view events described above""" + (""" and the review product events described above""" if AI_STUDIO else "") + """; it stores IP addresses only as keyed hashes and never receives an email address""" + (""" or reviewed name""" if AI_STUDIO else "") + """ from this site.</li>""" + ("""
<li><strong>The model provider</strong> — receives the generator brief or the name-review request, including the name and notes you chose to submit. It is named on the request, not here, because the deployment can point the endpoint at any compatible provider.</li>
<li><strong>Waffo Pancake</strong> — processes optional AI credit-pack checkout and sends signed payment/refund notifications when paid packs are configured. It receives the product and purchase metadata described above; this site does not receive or store card numbers.</li>""" if AI_STUDIO else "") + """
</ul>
<p>""" + ("These services act as processors for the functions described above; Waffo is involved only when optional paid checkout is used." if AI_STUDIO else "All three are processors acting on the site's instructions.") + """ None is given data beyond what the paragraphs above describe.</p>
"""),
        section("How long it is kept", """
<p>Usage rows are kept for 90 days and then deleted, the site only needs a quarter to see a trend. An email address you submitted is kept until the feature ships or until you ask for it to be removed, whichever comes first.""" + (" The AI limit rows contain no name, brief, review notes or address; during AI use, rows older than 90 days are cleaned up automatically, while cleanup during an idle period waits for the next AI request." if AI_STUDIO else "") + (""" Paid order, code-hash, credit and refund rows are kept separately for as long as balances, refund handling and financial records require them; they contain no reviewed names or briefs.""" if AI_STUDIO else "") + """</p>
<p>The two services keep their statistics under their own retention rules: pvuv.ai does not promise a fixed automatic deletion date, and Cloudflare's retention is set by the hosting account. Because neither script stores anything in your browser, there is nothing on your device to clear; each new pvuv visit starts from a new random identifier that cannot be linked to the previous one.</p>
"""),
        section("Asking for it to be deleted", """
<p>Email <a href="mailto:support@namefolk.app">support@namefolk.app</a> and say which address you used. It is deleted, along with any usage rows, and you get a reply confirming it. There is no account to close because there is no account.</p>
<p>Because the usage rows contain no identifier, a deletion request can only cover an email address you actually submitted, the counters cannot be traced to a person by design.""" + (""" Paid code-hash and ledger rows can be located only if you provide the access code through the support channel; clearing localStorage alone does not delete their server-side balance or order history.""" if AI_STUDIO else "") + """ The analytics statistics are pseudonymous: they hold no name or email, and because no identifier is stored in the browser, the service's random per-visit ids cannot be tied back to a person or linked across visits; email the address above to ask about any records.</p>
"""),
        section("Children", """
<p>The site is written for adults choosing a name, and it has no accounts, no comments and no user-generated content. The Elf on the Shelf page is written for parents, not for children. If a child has submitted an address, email the address above and it will be removed.</p>
"""),
        section("Changes", """
<p>If this page changes, the date at the bottom of the site changes with it. Anything that would meaningfully widen what is collected will be stated here before it happens, not after.</p>
"""),
    ],
    "faq": [],
    "related": [
        ("About Namefolk", "What the site is, and what it is not", "/about/"),
        ("Terms", "The short version of the rules", "/terms/"),
        ("Pricing", "Free AI allowances and optional credit packs" if AI_STUDIO else "Nothing is for sale yet", "/pricing/"),
    ],
})

PAGES.append({
    "path": "/terms/",
    "dir": "terms",
    "title": "Terms of Use — Namefolk",
    "desc": ("The plain version: the generators are free, there is no account, AI credit packs are optional when configured, and the names are suggestions rather than advice or legal clearance."
             if AI_STUDIO else
             "The plain version: Namefolk is free, there is no account, nothing is sold, and the names are "
             "suggestions rather than advice or a legal clearance."),
    "h1": "Terms of use",
    "lead": ("Short, because the site is small: the ordinary generators are free, there is nothing to sign up for, and AI credit packs are optional and shown only when checkout is configured."
             if AI_STUDIO else
             "Short, because the site is small: it is free, there is nothing to sign up for, and nothing is "
             "being sold to you."),
    "mode": "none",
    "modecfg": {"mode": "none"},
    "tool": "",
    "sections": [
        section("What you are using", (
            """<p>A free set of name generators and reference lists for Chinese names, Japanese names, Korean names and elf names. There is no account and no subscription. AI review and AI name selection have separate daily free request allowances. If Waffo checkout is configured, optional one-time packs buy credits for one tool; paid credits are used after that tool's free allowance. Credits have no cash value and are not a subscription.</p>
<p>The access code shown at checkout is the only way to restore paid usage on another browser or after clearing local storage. Keep it private. Prices, taxes and the final charge are shown by Waffo before payment. Refunds and consumer rights are handled through Waffo and applicable law; a completed refund revokes the remaining credits from that order, while credits already consumed are not converted into cash by this site. Export, commercial-batch and human-review services remain separate planned features and are not included in AI credits.</p>"""
            if AI_STUDIO else
            """<p>A free set of name generators and reference lists for Chinese names, Japanese names, Korean names and elf names. There is no account, no subscription and no payment of any kind. The pages that describe planned features say so and sell nothing.</p>"""
        )),
        section("The names are suggestions, not advice", """
<p>A name from this site is a plausible, defensible combination, not a registered name, not a cultural ruling, and not a legal clearance. Nothing here is trademark advice, and a name you build a brand around deserves its own search.</p>
""" + ("""
<p>The <a href="{{ROOT}}ai-name-generator/">AI studio</a> ranks the same library by reading a brief. The ranking is a suggestion about your text, not a judgment about a person, and the characters, readings and meanings still come from the library rather than from the model. The <a href="{{ROOT}}name-review/">AI name review</a> assesses an existing name for your stated use; its verdict and watchouts are AI opinions, not verified readings, cultural rulings, homophone clearance or legal advice.</p>
""" if AI_STUDIO else "") + """
<p>Where a judgment needs a native speaker — homophones in a particular dialect, whether a character pair reads as a name, the pages say so rather than guessing. Take that seriously before you print anything permanent.</p>
"""),
        section("Using the names", """
<p>The names themselves are ordinary combinations of real characters or invented syllables, and you are free to use one for a person, a character or a product name. What you may not do is copy the compiled library in bulk for redistribution or resale, the selection, readings and glosses are the work.</p>
<p>Do not use the site in a way that degrades it for others: no scraping at a rate that costs the operator money, no automated abuse of """ + ("""the forms or AI endpoints""" if AI_STUDIO else """the one form on the site""") + """.</p>
"""),
        section("Accuracy and corrections", """
<p>The data is checked by hand and will still contain mistakes. If a reading is wrong or a meaning is misleading, email <a href="mailto:support@namefolk.app">support@namefolk.app</a> and it gets fixed in the library, which updates every page that lists it.</p>
<p>The site is provided as it is, without warranty. It is not liable for a decision made on the basis of a name it suggested.</p>
"""),
        section("Changes", """
<p>These terms may change as the site does. The date at the bottom of every page reflects the last change. If you need something more formal than this page, a signed agreement, a license for bulk use — email the address above and ask.</p>
"""),
    ],
    "faq": [],
    "related": [
        ("About Namefolk", "What the site is, and what it is not", "/about/"),
        ("Privacy", "What is collected, and what is not", "/privacy/"),
        ("Pricing", "Free AI allowances and optional credit packs" if AI_STUDIO else "Nothing is for sale yet", "/pricing/"),
    ],
})

PAGES.append({
    "path": "/korean-names/",
    "dir": "korean-names",
    "title": "Korean Names and Meanings — How a Name Is Built",
    "desc": ("How a Korean name works: one syllable for the surname, two for the given name, and an English "
             "spelling that is usually not the official romanization."),
    "h1": "Korean names and meanings",
    "lead": ("One syllable for the surname, two for the given name, no middle name, and an English spelling "
             "that usually predates the official system. Those two facts explain most of what surprises people."),
    "mode": "none",
    "modecfg": {"mode": "none"},
    "tool": "",
    "sections": [
        section("The shape of a Korean name", """
<p>Surname first, one syllable; given name second, almost always two. <strong>홍길동</strong> is Hong (surname) plus Gildong (given name) — three syllables, written with no space in Korean and with a space in romanization. There is no middle name: the two syllables of the given name are one unit, the way 浩然 is one Chinese given name.</p>
<p>So a full Korean name is short. That is why Korean given names carry so much weight: two syllables have to do the work that three or four would elsewhere, and the choice of hanja behind them is where the meaning lives.</p>
"""),
        section("The English spelling is usually not the official one", """
<p>This is the single most confusing thing about Korean names, and every list that ignores it is less useful than it looks.</p>
<p>The official system since 2000 is <strong>Revised Romanization</strong>, which writes 김 as <em>Gim</em>, 이 as <em>I</em>, 박 as <em>Bak</em> and 최 as <em>Choe</em>. Almost nobody uses those spellings. Families keep the forms their documents already had, which come from the older <strong>McCune-Reischauer</strong> system or from habit: <em>Kim</em>, <em>Lee</em>, <em>Park</em>, <em>Choi</em>.</p>
<p>Both are "correct" in their own context, which is why a Korean surname can appear three ways in three places. If you are searching for a family, search all of them — <em>Lee</em> and <em>I</em> are the same surname, so are <em>Park</em> and <em>Bak</em>.</p>
"""),
        section("The twenty surnames you will meet", """
<p>In frequency order. Roughly half of South Korea carries one of the top five, which is why a name list leaning on 김, 이, 박 feels realistic; it is.</p>
""" + top_surnames_ko_html(20), wide=True ),
        section("What a given name is made of", """
<p>Traditionally two hanja, chosen by the family, and read as a pair rather than as two separate words. Siblings and cousins often share one syllable, the <strong>돌림자</strong> (dollimja), a generation character — exactly as Chinese families use a 字辈. If a family has one, a name without it reads as a break with the family, however good the syllables are.</p>
<p>The other half of the picture is native Korean: names with no hanja at all, taken from ordinary words. 하늘 (sky), 슬기 (wisdom), 봄 (spring), 별 (star), 미소 (smile), 가온 (the center). These have grown steadily since the 1990s and now sit comfortably beside hanja names.</p>
"""),
        section("Male names, female names, and where they overlap", """
<p>Korean given names are gendered by convention, not by grammar, and the conventions are audible in the syllables.</p>
<ul>
<li><strong>Male</strong> names cluster on 준, 민, 호, 현, 성, 재, 태. The register is aspiration and accomplishment.</li>
<li><strong>Female</strong> names cluster on 서, 연, 은, 지, 아, 윤. The register is light and grace.</li>
<li><strong>Both</strong> — 지우, 지민, 유진, 지안, 하늘 and the native-word names — are unisex and common for either.</li>
</ul>
<p>English searches for Korean names use <em>male</em> and <em>female</em>; "boy names" and "girl names" are almost never typed for Korean, unlike Chinese and Japanese. The two lists here are built around that.</p>
""" ),
        section("The Korean names you will meet most", """
<p>For surnames, the top five — 김 (Kim), 이 (Lee), 박 (Park), 최 (Choi) and 정 (Jeong) — cover about half the country; the table further up lists the twenty. For given names, these twelve are the common entries in the girl-name library, and the next table the common ones in the boy-name library.</p>
""" + top_given_html(KOREAN["female"], "hangul", "roman", 12) + """
""" + top_given_html(KOREAN["male"], "hangul", "roman", 12) + """
<p>Both pools sit in full on <a href="{{ROOT}}korean-female-names/">Korean female names</a> and <a href="{{ROOT}}korean-male-names/">Korean male names</a>; to pair a surname from the list above with either, use the <a href="{{ROOT}}korean-name-generator/">Korean name generator</a> or the dedicated <a href="{{ROOT}}korean-male-name-generator/">Korean male name generator</a>.</p>
""", wide=True ),
        section("Two tests before you commit", """
<p><strong>Can it be read aloud?</strong> Korean romanization has real ambiguities — <em>ㅓ</em> becomes <em>eo</em>, <em>ㅡ</em> becomes <em>eu</em>, and a non-Korean reader will guess wrong on both. Write the name the way you want it pronounced and check that a Korean speaker reads it that way.</p>
<p><strong>Do the hanja agree?</strong> If the name has hanja, the pair is what a Korean reader will look up. Two respectful characters can still form an unfortunate word when read together, the test is the same as for a Chinese name, and it needs a native ear rather than a dictionary.</p>
"""),
    ],
    "faq": [
        ("What are common Korean names?",
         "For surnames: 김 (Kim), 이 (Lee), 박 (Park), 최 (Choi) and 정 (Jeong) — about half the population carries one of the five. For given names, 민준 (Minjun), 서준 (Seojun), 도윤 (Doyun) and 예준 (Yejun) lead for boys, and 서연 (Seoyeon), 하은 (Haeun), 민서 (Minseo) and 서윤 (Seoyun) for girls."),
        ("Why is Kim sometimes written Gim?", "Because two romanization systems are in use. Revised Romanization, official in South Korea since 2000, writes 김 as Gim; the older McCune-Reischauer form Kim is what families and passports kept. Both describe the same surname."),
        ("Do Korean names have middle names?", "No. A Korean name is a one-syllable surname plus a two-syllable given name, and the given name is a single unit. When a middle name appears, it is usually a Western or baptismal name."),
        ("What is a dollimja?", "A generation syllable shared by siblings and cousins, the Korean equivalent of the Chinese 字辈. One syllable of the given name is fixed by the family and the other is chosen."),
        ("Are native Korean names common?", "Increasingly. Names with no hanja, taken from ordinary words — 하늘 (sky), 슬기 (wisdom), 봄 (spring) — have grown since the 1990s, especially for girls."),
        ("Do Korean names have meanings like Chinese ones?", "Only if they have hanja. The meaning lives in the characters, not in the sound, so a native-word name means what the word means and a hanja name means what the pair of characters says."),
    ],
    "related": [
        ("Korean male names", "69 names with hangul, romanization and meaning", "/korean-male-names/"),
        ("Korean female names", "74 names with hangul, romanization and meaning", "/korean-female-names/"),
        ("Korean name generator", "Roll a full name in hangul", "/korean-name-generator/"),
        ("Your name in Korean", "Spell a foreign name in hangul", "/your-name-in-korean/"),
        ("Chinese names", "The three-character neighbor", "/chinese-names/"),
        ("Japanese names", "Surnames, given names and the reading problem", "/japanese-names/"),
        ("Nonbinary names", "Seventy names used across genders, with pronunciation", "/nonbinary-names/"),
    ],
})

PAGES.append({
    "path": "/korean-male-names/",
    "dir": "korean-male-names",
    "title": "Korean Male Names: 69 Boy Names With Hangul & Meaning",
    "desc": ("69 Korean male names — boy names with hangul, Revised Romanization and the sense of each "
             "syllable, the 준, 민, 호 clusters, and the 12 most common in a table."),
    "h1": "Korean male names: 69 boy names with hangul and meanings",
    "lead": ("Korean boy names, the same list as Korean male names — cluster on a small set of syllables: 준, 민, "
             "호, 현, 성, 재. Here are 69 of them, with the hangul, the romanization and what each syllable carries."),
    "mode": "list",
    "modecfg": {"mode": "list", "source": "kr-given", "gender": "male"},
    "tool": tool_list("kr-given", "male", placeholder="Minjun, wisdom, sky"),
    "sections": [
        section("The most common Korean male names", """
<p>The twelve masculine names below carry the common tag in the library, the ones a Korean reader hears on boys and young men now, not on their grandfathers. Reading a row: hangul first, then Revised Romanization, then what the two syllables carry.</p>
""" + top_given_html(KOREAN["male"], "hangul", "roman", 12) + """
<p>The order reflects real usage rather than a guess about which syllables sound strong: 민준 (Minjun), 서준 (Seojun) and 도윤 (Doyun) have sat at the top of most-registered baby names in South Korea for years. To see any of them in a full name, the <a href="{{ROOT}}korean-male-name-generator/">Korean male name generator</a> pairs them with a real surname, and the <a href="{{ROOT}}korean-names/">Korean names</a> page explains how the surname and given name fit together.</p>
""", wide=True ),
        section("How a Korean male name is built", """
<p>Two syllables, chosen as a pair. 민준, 서준, 도윤, 지호: the first syllable sets the register and the second completes it. Families read the pair as a unit, which is why the meaning column here glosses both halves rather than pretending the whole has a single definition.</p>
<p>The male clusters are consistent enough to be a signal. <strong>준</strong> (talented, handsome) appears in an enormous share of modern boys' names, <strong>민</strong> (people) and <strong>현</strong> (wise) in the generation above, and <strong>호</strong> (vast) in the 1970s–90s cohort. A name ending in 호 reads slightly older than one ending in 준.</p>
"""),
        section("Why the English spelling looks wrong", """
<p>Korean romanization has two systems and the surnames kept the older one. Inside given names the official system (Revised Romanization, 2000) is more often followed, so you will see <em>Minjun</em> rather than <em>Min-chun</em>, but the surname in front of it may still be <em>Kim</em> instead of <em>Gim</em>, and <em>Lee</em> instead of <em>I</em>.</p>
<p>Two letters to watch: <strong>ㅓ</strong> is written <em>eo</em> (Seo, Jeong, Hyeon) and <strong>ㅡ</strong> as <em>eu</em> (Eun, Seung). An English reader who guesses will say "ee-oh" and "you"; neither is close.</p>
"""),
        section("The meaning depends on the hanja", """
<p>Most male names are written with hanja, and the same syllable can carry different characters: 민 can be 民 (people) or 旻 (autumn sky); 현 can be 賢 (wise) or 玄 (dark, profound). The gloss on this page gives the most common sense, not a claim about a specific family's characters.</p>
<p>That is also why two names that romanise identically can mean different things. For a real child, the hanja is the part the family decides and records.</p>
"""),
        section("Reading it before you choose", """
<p>Say the romanized form the way an English speaker would, then check it against what a Korean speaker hears. Names ending in <em>-eon</em>, <em>-eok</em> and <em>-eol</em> are the usual casualties: <em>Hyeon</em> comes out as "hee-on" and <em>Seok</em> as "see-ok".</p>
<p>The second test is the household: a generation syllable shared with cousins, and characters already used by an older relative, are the two reasons a name gets rejected after the fact.</p>
"""),
    ],
    "faq": [
        ("What are the most popular Korean male names?",
         "민준 (Minjun), 서준 (Seojun), 도윤 (Doyun), 예준 (Yejun) and 시우 (Siu) head the most-registered lists for boys born in South Korea in recent years. The table near the top of this page lists the same twelve with hangul, romanization and syllable meanings."),
        ("What is a common Korean boy's full name?",
         "A surname from the twenty most common — 김 Kim, 이 Lee, 박 Park — followed by a two-syllable given name: 김민준 (Kim Minjun), 이서준 (Lee Seojun), 박도윤 (Park Doyun). The <a href=\"{{ROOT}}korean-male-name-generator/\">Korean male name generator</a> builds pairs like these from the library."),
        ("Are the Korean male names here real names people are given?", "Yes — real given names with the hangul and the romanization people use. Paired with a surname they are plausible combinations rather than a registered person's exact name."),
        ("Why do so many end in -jun?", "준 (talented, handsome) has been the dominant male second syllable for two decades. It is the Korean equivalent of a name ending in -son in English: common enough to be neutral."),
        ("Should I write Min-jun or Minjun?", "Both appear. Revised Romanization does not hyphenate given names, so Minjun is the official form; older documents and sports coverage often hyphenate."),
        ("Do Korean men have hanja in their names?", "Most do, though native-Korean names without hanja are increasing. The hanja is recorded at birth and is what the name means."),
        ("Could one of these work for a character in a story?", "Yes; they are ordinary names. Pair them with a real surname from the Korean names page; an invented surname next to a real given name is what makes a name look wrong to a Korean reader."),
    ],
    "related": [
        ("Korean names", "How the surname and given name fit together", "/korean-names/"),
        ("Korean female names", "The other half of the same library", "/korean-female-names/"),
        ("Korean male name generator", "Roll these names into full names", "/korean-male-name-generator/"),
        ("Chinese boy names", "Given names with characters and meanings", "/chinese-boy-names/"),
        ("Japanese boy names", "Male and masculine Japanese given names", "/japanese-boy-names/"),
        ("Korean name generator", "Roll a full name in hangul", "/korean-name-generator/"),
    ],
})

PAGES.append({
    "path": "/korean-female-names/",
    "dir": "korean-female-names",
    "title": "Korean Female Names — 74 Girl Names With Hangul & Meaning",
    "desc": ("Korean female names — 74 Korean girl names with hangul, Revised Romanization and the sense of "
             "each syllable, plus the 12 most common names in a table."),
    "h1": "Korean female names: 74 girl names with hangul and meanings",
    "lead": ("Korean girl names, the same list as Korean female names — cluster on 서, 연, 은, 지, 아, light, open "
             "syllables. Here are 74, with the hangul, the romanization, and what each half carries."),
    "mode": "list",
    "modecfg": {"mode": "list", "source": "kr-given", "gender": "female"},
    "tool": tool_list("kr-given", "female", placeholder="Seoyeon, grace, star"),
    "sections": [
        section("The most common Korean female names", """
<p>These twelve are the entries tagged common in the library, the names a Korean reader will place as current and ordinary. Each row gives the hangul, the Revised Romanization and the sense of the two syllables.</p>
""" + top_given_html(KOREAN["female"], "hangul", "roman", 12) + """
<p>The top of the list is remarkably stable: 서연 (Seoyeon), 하은 (Haeun), 민서 (Minseo), 서윤 (Seoyun) and 지민 (Jimin) have sat near the top for years. If you want a Korean girl's name that sounds current, these are the ones a reader will place as born in the 2010s. To see one in a full name, the <a href="{{ROOT}}korean-female-name-generator/">Korean female name generator</a> pairs it with a real surname.</p>
""", wide=True ),
        section("What a Korean female name sounds like", """
<p>Open syllables and soft endings. 서연, 하은, 민서, 지아: the second syllable usually opens rather than closes, which is what makes the register read as light. Compare the male cluster — 준, 현, 성 are closed and harder, and you have the whole difference.</p>
<p>The top of the list is remarkably stable: 서연, 하은, 민서, 서윤 and 지민 have sat near the top for years. If you want a name that sounds current, those are the ones a Korean reader will place as "born in the 2010s".</p>
"""),
        section("The native-word names", """
<p>Not every Korean name has hanja. A steady share of female names is native Korean — ordinary words used as names:</p>
<ul>
<li><strong>하늘</strong> Haneul, the sky</li>
<li><strong>슬기</strong> Seulgi — wisdom</li>
<li><strong>봄</strong> Bom — spring</li>
<li><strong>별</strong> Byeol, a star</li>
<li><strong>미소</strong> Miso, a smile</li>
<li><strong>가온</strong> Gaon, the center</li>
</ul>
<p>These carry their meaning directly, with no hanja to look up, which is exactly why they became popular: the name says what it means.</p>
"""),
        section("Romanization: the same traps as the male list", """
<p><strong>ㅓ</strong> is <em>eo</em> (Seoyeon, Jeong), <strong>ㅡ</strong> is <em>eu</em> (Eun), and <strong>ㅕ</strong> is <em>yeo</em>. An English reader will produce "see-oh-yon" for 서연 and "ee-uhn" for 은; both are wrong in ways that matter when the name is spoken aloud.</p>
<p>Surnames keep the older spellings: Lee rather than I, Kim rather than Gim, Park rather than Bak. A Korean woman's full name therefore often mixes two systems, an old surname spelling and a new given-name one.</p>
"""),
        section("Choosing one", """
<p>Read the romanized form aloud and check that a Korean speaker would recognize it. Then check the household: a generation syllable (돌림자) if the family uses one, and characters already carried by an older relative.</p>
<p>If you are naming a character, the native-word names are the easiest to use well — 하늘 and 별 need no explanation, while a hanja pair invites a reader to look up characters you may not have chosen deliberately.</p>
"""),
    ],
    "faq": [
        ("What are the most popular Korean female names?",
         "서연 (Seoyeon), 하은 (Haeun), 민서 (Minseo), 서윤 (Seoyun) and 지민 (Jimin) have been among the most registered names for girls in South Korea for years. The twelve common entries at the top of this page are the same set, with their romanization and syllable meanings."),
        ("What are some Korean girl names with meanings?",
         "서연 (Seoyeon) \u2014 auspicious + soft, long; 하은 (Haeun) \u2014 river, summer + grace; 민서 (Minseo) \u2014 people + auspicious; 수아 (Sua) \u2014 water, excellence + child; 지아 (Jia) \u2014 wisdom + child. Native-word names such as 하늘 (sky) and 별 (star) carry their meaning directly."),
        ("Do Korean girls really carry these names?", "Yes — real given names with hangul and the romanization in use. With a surname they are plausible combinations, not the registered name of a specific person."),
        ("Why is 서연 spelled Seoyeon and not Seo-yeon?", "Revised Romanization does not hyphenate given names, so Seoyeon is the official form; older documents often write Seo-yeon."),
        ("What are native Korean names?", "Names with no hanja, taken from ordinary words — 하늘 (sky), 슬기 (wisdom), 봄 (spring). They have grown steadily since the 1990s, especially for girls."),
        ("Do Korean women change their surname on marriage?", "By law a woman keeps her own surname; children usually take the father's. A couple's surnames staying different is normal and not a statement."),
        ("Can I use one for a character?", "Yes. Pair it with a real surname; an invented surname next to a real given name is what reads as a mistake."),
    ],
    "related": [
        ("Korean names", "How the surname and given name fit together", "/korean-names/"),
        ("Korean male names", "The other half of the same library", "/korean-male-names/"),
        ("Korean female name generator", "Roll these names into full names", "/korean-female-name-generator/"),
        ("Chinese girl names", "Given names with characters and meanings", "/chinese-girl-names/"),
        ("Japanese girl names", "Given names with readings and meanings", "/japanese-girl-names/"),
    ],
})

PAGES.append({
    "path": "/korean-name-generator/",
    "dir": "korean-name-generator",
    "title": "Korean Name Generator — Full Names in Hangul & Romanization",
    "desc": ("Roll a full Korean name: one of the twenty most common surnames plus a given name, shown in "
             "hangul, Revised Romanization, and what the syllables carry."),
    "h1": "Korean name generator",
    "lead": ("A surname people actually carry plus a given name, written in hangul and romanized twice over — "
             "the official form and the one you will see on a passport."),
    "mode": "kr-full",
    "modecfg": {"mode": "kr-full", "count": 12},
    "tool": tool_generate(
        "kr-full", 12,
        extra_fields=(
            '<div class="field"><span class="field-label">Given name for</span>'
            f'{chips("gender", [("Any", "any"), ("Male", "male"), ("Female", "female")], "any")}</div>'
            '<div class="field"><span class="field-label">How common</span>'
            f'{chips("rarity", [("Any", "any"), ("Common", "common"), ("Rare", "rare")], "any")}</div>'
        ),
        note="Surnames come from the twenty most common, so a result looks like a name you would meet rather than a pair of syllables.",
    ),
    "sections": [
        section("What you get, and why it is ordered that way", """
<p>Surname first, given name second, no space in Korean and a space in romanization: <strong>김민준</strong> is Kim Minjun. That ordering is not a style choice — Korean writes the family before the individual, and every form in Korea expects it.</p>
<p>Each result carries the hangul, the given name's syllables and what they carry, and two romanizations are worth knowing: the official Revised Romanization (Gim Minjun) and the form families actually use (Kim Minjun). The generator shows the familiar spelling, because that is what a reader will meet.</p>
<p>If you only want one gender, two pages do the same job with the pool already restricted: the <a href="{{ROOT}}korean-male-name-generator/">Korean male name generator</a> and the <a href="{{ROOT}}korean-female-name-generator/">Korean female name generator</a>. Here, the <em>Given name for</em> chip changes the pool without leaving the page.</p>
"""),
        section("Why the surname is drawn from twenty, not invented", """
<p>Roughly half of South Korea carries one of five surnames — 김, 이, 박, 최, 정, and the top twenty cover the great majority. An invented surname next to a real given name is the single clearest sign that a name was made by someone who does not know Korean naming: it reads the way "John Smithington" would read in English.</p>
<p>So the surname pool here is the real frequency list, and the given names are real given names. The combination is plausible rather than registered, a name you could meet, not a claim about a person.</p>
"""),
        section("Reading it out loud", """
<p>Two vowels decide whether the name is pronounceable by a non-Korean. <strong>ㅓ</strong> is written <em>eo</em> — Seo, Jeong, Hyeon, and sounds closer to "uh" than "ee-oh". <strong>ㅡ</strong> is written <em>eu</em> — Eun, Seung, and has no English equivalent; "oo" with the lips unrounded is the usual approximation.</p>
<p>The consonants are easier: ㄱ sits between k and g, ㅂ between p and b, and ㄹ between r and l. That is why the same surname can be written Kim or Gim without either being wrong.</p>
"""),
        section("What the generator will not do", """
<p>It will not invent hanja. A Korean name's meaning comes from the characters behind the syllables, and those are chosen by the family — 민 can be 民 (people) or 旻 (autumn sky). The gloss here gives the common syllable sense, and a family naming a child should fix the characters, not the sound alone.</p>
<p>It also will not translate a Western name. If that is what you need, the <a href="{{ROOT}}your-name-in-korean/">name-in-Korean page</a> spells foreign names in hangul, a different job, and not a Korean name.</p>
"""),
    ],
    "faq": [
        ("Are the generated names real Korean names?", "The surnames are the twenty most common in South Korea and the given names are names people carry. The pairing is a plausible combination rather than a registered person's exact name."),
        ("Should I use Kim or Gim?", "Both are correct in different systems. Revised Romanization, official since 2000, writes 김 as Gim; families and passports kept the older Kim. Match whichever the person or document already uses."),
        ("Why is there no hanja in the output?", "Because the characters are the family's choice, not the generator's. The output gives the syllables and their common sense; a real name fixes specific characters at birth."),
        ("Can I use a generated name for a character?", "Yes. Pair it with a real surname, which the generator already does, and check the romanization reads the way you want it pronounced."),
        ("Can I generate a name specifically for a male or a female?",
         "Use the Given name for chip: Male draws only from the masculine pool and Female from the feminine one. There are also dedicated pages, the Korean male name generator and the Korean female name generator, which open with that pool already selected."),
        ("Is this a Korean name generator in Korean (한글)?",
         "The names it produces are written in hangul, so the output is Korean script, but the interface itself is in English. If you instead need your own non-Korean name spelled in hangul, that is a different job handled by the your-name-in-Korean page."),
        ("Is the generation random?",
         "Yes. Each roll randomly pairs one of the twenty common surnames with a given name from the selected pool, without repeats inside a batch, drawing only from names people carry rather than inventing syllables."),
    ],
    "related": [
        ("Korean names", "How the surname and given name fit together", "/korean-names/"),
        ("Korean male name generator", "The same tool, preset to masculine names", "/korean-male-name-generator/"),
        ("Korean female name generator", "The same tool, preset to feminine names", "/korean-female-name-generator/"),
        ("Korean male names", "69 given names with meanings", "/korean-male-names/"),
        ("Korean female names", "74 given names with meanings", "/korean-female-names/"),
        ("Your name in Korean", "Spell a foreign name in hangul", "/your-name-in-korean/"),
    ],
})


PAGES.append({
    "path": "/korean-male-name-generator/",
    "dir": "korean-male-name-generator",
    "title": "Korean Male Name Generator — Masculine Full Names in Hangul",
    "desc": ("Generate a Korean male name: one of the 20 most common surnames plus a masculine given "
             "name, in hangul and Revised Romanization, with syllable meanings."),
    "h1": "Korean male name generator",
    "lead": ("A real Korean surname and a masculine given name, rolled together and shown in hangul, "
             "romanization and meaning. The Male pool is selected by default and can be widened with the chip."),
    "mode": "kr-full",
    "modecfg": {"mode": "kr-full", "count": 12, "gender": "male"},
    "interest": "ko",
    "interest_variant": "male",
    "tool": tool_generate(
        "kr-full", 12,
        extra_fields=(
            '<div class="field"><span class="field-label">Given name for</span>'
            f'{chips("gender", [("Any", "any"), ("Male", "male"), ("Female", "female")], "male")}</div>'
            '<div class="field"><span class="field-label">How common</span>'
            f'{chips("rarity", [("Any", "any"), ("Common", "common"), ("Rare", "rare")], "any")}</div>'
        ),
        note="The Male pool is 69 curated masculine given names; surnames stay within the twenty most common.",
    ),
    "sections": [
        section("How a Korean given name reads as masculine", """
<p>A Korean name is a surname plus a two-syllable given name, and gender lives in those two syllables rather than in any grammar. Masculine given names draw repeatedly from a small set of hanja senses: 俊 (jun, talented), 浩 (ho, vast), 民 (min, the people), 勳 (hun, merit), 宇 (u, roof of the world), and 俊/서 (seo) in the hugely common Min-jun and Seo-jun.</p>
<p>The list of most-registered boy names in South Korea is dominated by a handful of these — Min-jun, Seo-jun, Do-yun, Ye-jun, Si-u, and the Male pool here is built from that real usage, not from a guess about which syllables sound strong. A syllable alone is not gendered: 敏 can appear in a woman's name. The reading comes from the combination and the usage, which is why each entry is a complete name people carry.</p>
<p>The gloss printed under a result is the common sense of its syllables. The underlying hanja are a family's choice, because one hangul syllable can stand for several characters — 민 may be 民 (people) or 旻 (autumn sky).</p>
"""),
        section("How this generator builds a name for a male character", """
<p>Every roll makes two draws. The surname comes from the twenty most common in South Korea — 김, 이, 박, 최, 정 and the rest, because an invented surname next to a real given name is the clearest marker of a name made by someone outside the naming system. The given name is then drawn from the 69-entry masculine pool.</p>
<p>The output keeps Korean order, surname first with no space in hangul: 김민준 is Kim Minjun. Two romanizations are worth knowing, the official Revised form (Gim Minjun) and the passport form families actually use (Kim Minjun); the generator shows the familiar spelling and the page explains the difference.</p>
<p>It is a <strong>random Korean name generator for male names</strong> in the strict sense: random pairing of real entries, no repeats within a batch of twelve, and nothing invented. The Female chip or Any lets you compare against the other pools without leaving the page.</p>
"""),
        section("What the male pool is made of, and how to choose from it", """
<p>This library holds 69 masculine given names: 44 common, 24 mid-frequency and exactly one rare (Gaon). Fifty-three are tagged modern and 14 classic. Every one is two syllables; there is no single-syllable male given name here, which matches the modern default for boys.</p>
<p>Choosing from a batch is a casting decision. A <strong>common</strong> name reads as a peer, because it is what a classroom actually contains: Minjun, Seojun and Doyun are all in the top ten most registered. A <strong>classic</strong> name reads a generation older without sounding invented. The single <strong>rare</strong> entry is the only one that will stand out, which is either the point or the problem, depending on the character.</p>
<p>Every entry, with its syllables and meaning, is listed on <a href="{{ROOT}}korean-male-names/">Korean male names</a>. If you want the generic tool instead — any surname, either pool — start at the <a href="{{ROOT}}korean-name-generator/">Korean name generator</a>.</p>
"""),
    ],
    "faq": [
        ("Is this a Korean name generator for a male name?",
         "Yes. The Male pool is selected by default, so every result pairs one of the twenty common surnames with a masculine given name from the 69-entry male pool. Switch to Any or Female with the chip if you want to compare."),
        ("Are the generated male names real?",
         "The surnames are the twenty most common in South Korea and the given names are names given to boys today. The specific pairing is plausible rather than registered to one person; it is a name you could meet, not a claim about an individual."),
        ("How random is each roll of the male pool?",
         "Each roll randomly combines a surname with a masculine given name from the library, with no repeat inside a batch. Random means a fresh pairing of real entries; no syllables are invented."),
        ("Why do the results show no hanja?",
         "Because the Chinese characters behind a hangul name are chosen by the family at birth. The result gives the syllables and their common sense; a family naming a son should settle the specific hanja, since one syllable can map to several characters."),
        ("Kim or Gim, which romanization is correct?",
         "Both, in different systems. Revised Romanization, official since 2000, writes 김 as Gim, while passports and families largely keep the older Kim. Match whichever the person or document already uses."),
        ("Can I use a generated name for a male character in a novel or game?",
         "Yes. Pair it with a real surname, which the generator already does, check the romanization says what you intend, and fix the hanja if the story ever shows the characters."),
    ],
    "related": [
        ("Korean name generator", "The main generator, starting on Any gender", "/korean-name-generator/"),
        ("Korean female name generator", "The feminine half, same library", "/korean-female-name-generator/"),
        ("Korean male names", "Read and search the 69-name masculine list", "/korean-male-names/"),
        ("Korean names", "How the surname and given name fit together", "/korean-names/"),
        ("Your name in Korean", "Spell a foreign name in hangul", "/your-name-in-korean/"),
    ],
})


PAGES.append({
    "path": "/korean-female-name-generator/",
    "dir": "korean-female-name-generator",
    "title": "Korean Female Name Generator — Feminine Full Names in Hangul",
    "desc": ("Generate a Korean female name: one of the 20 most common surnames plus a feminine given "
             "name, in hangul and Revised Romanization, with syllable meanings."),
    "h1": "Korean female name generator",
    "lead": ("A real Korean surname and a feminine given name, rolled together and shown in hangul, "
             "romanization and meaning. The Female pool is selected by default and can be widened with the chip."),
    "mode": "kr-full",
    "modecfg": {"mode": "kr-full", "count": 12, "gender": "female"},
    "interest": "ko",
    "interest_variant": "female",
    "tool": tool_generate(
        "kr-full", 12,
        extra_fields=(
            '<div class="field"><span class="field-label">Given name for</span>'
            f'{chips("gender", [("Any", "any"), ("Male", "male"), ("Female", "female")], "female")}</div>'
            '<div class="field"><span class="field-label">How common</span>'
            f'{chips("rarity", [("Any", "any"), ("Common", "common"), ("Rare", "rare")], "any")}</div>'
        ),
        note="The Female pool is 74 curated feminine given names; surnames stay within the twenty most common.",
    ),
    "sections": [
        section("How a Korean given name reads as feminine", """
<p>Gender in a Korean name sits in the two syllables of the given name, expressed through the hanja behind them. Feminine names return often to a cluster of soft or virtuous senses: 美 (mi, beauty), 智 (ji, wisdom), 秀 (su, refinement), 恩 (eun, grace), 瑞 (seo, auspicious), 雅 (a, elegance), and 妍 (yeon, graceful). The most-registered girl names — Seo-yeon, Ha-eun, Min-seo, Seo-yun, Ji-u — are built from exactly these.</p>
<p>As with masculine names, no syllable is exclusively feminine: 智 appears in men's names too. What makes a name read as a woman's is the combination and the live usage, which is why the Female pool is taken from names actually given to girls rather than from a list of "pretty" syllables. The meaning printed under each result is the common sense of those syllables, not the fixed hanja, which remain the family's choice.</p>
<p>One hangul syllable can stand for several characters, so 서연 might be 瑞姸 or 書延 among others. The generator fixes the sound and its common sense; a family naming a daughter chooses the specific characters.</p>
"""),
        section("How this generator builds a name for a female character", """
<p>Each roll draws the surname from the twenty most common and the given name from the 74-entry feminine pool. Keeping the surname real matters as much here as on the male side: a fabricated family name beside an authentic given name is the instant tell of an outsider-made name.</p>
<p>The output is surname-first, written without a space in hangul — 김서연 is Kim Seoyeon. The familiar passport romanization is shown rather than the literal Revised form, so 김 appears as Kim rather than Gim while the page documents both.</p>
<p>This is a <strong>random Korean name generator for female names</strong>: every roll is a fresh random pairing of real entries with no repeat inside the batch, and nothing is assembled from loose syllables. Use the Male chip or Any to move between pools in one click.</p>
"""),
        section("What the female pool is made of, and how to choose from it", """
<p>Seventy-four feminine given names sit in the pool below: 42 common, 28 mid-frequency, 4 rare. Modern and classic split 40 to 24. Ten are native Korean words rather than hanja readings, and two of them — 봄 (bom, spring) and 별 (byeol, star) — are the only single-syllable given names anywhere in the library.</p>
<p>What you keep from a batch depends on what the name has to do. A <strong>modern</strong> name reads as a peer born this decade — Seoyeon, Haeun and Minseo sit in the top ten. A <strong>classic</strong> name dates to an earlier generation. A <strong>native-word</strong> name reads as a deliberate choice, because its meaning arrives whole and there is no hanja to settle, which is also why a native name is the one a reader remembers from a story.</p>
<p>To read the whole pool with its meanings, see <a href="{{ROOT}}korean-female-names/">Korean female names</a>; the generic <a href="{{ROOT}}korean-name-generator/">Korean name generator</a> takes any surname and either pool.</p>
"""),
    ],
    "faq": [
        ("Is this a Korean name generator for a female name?",
         "Yes. Female is selected by default, so every result pairs a common surname with a given name from the 74-entry feminine pool. The chip switches to Male or the combined Any pool."),
        ("Are the names this page generates real?",
         "The surnames are the twenty most common in South Korea and the given names are names given to girls today. The pairing is a plausible combination rather than one registered person's exact name."),
        ("Does the generator really pick at random?",
         "Yes. Every roll randomly pairs a real surname with a feminine given name, with no repeat within a batch of twelve, and never invents a syllable."),
        ("What does the meaning under the name refer to?",
         "It is the common sense of the given-name syllables. The precise hanja are chosen by the family, because a single hangul syllable can represent several characters, so the generator explains the sound rather than claiming one fixed set of characters."),
        ("Why do some syllables appear in both male and female names?",
         "Korean syllables are not gendered in isolation. 智 or 敏 can appear in either; the gender reading comes from the full combination and current usage, which is why the pools are curated complete names rather than syllable rules."),
        ("Can I use this for a female character?",
         "Yes. The surname is already a real common one, the romanization is checked, and if your story shows hanja you should settle the specific characters to match the meaning you want."),
    ],
    "related": [
        ("Korean name generator", "The main generator, starting on Any gender", "/korean-name-generator/"),
        ("Korean male name generator", "The masculine half, same library", "/korean-male-name-generator/"),
        ("Korean female names", "Read and search the 74-name feminine list", "/korean-female-names/"),
        ("Korean names", "How the surname and given name fit together", "/korean-names/"),
        ("Your name in Korean", "Spell a foreign name in hangul", "/your-name-in-korean/"),
    ],
})


PAGES.append({
    "path": "/your-name-in-korean/",
    "dir": "your-name-in-korean",
    "title": "Your Name in Korean — 140 Hangul Spellings",
    "desc": ("How Western names are written in Korean: the standard hangul spelling for 140 common names, "
             "the sounds Korean lacks, and why it is not a Korean name."),
    "h1": "Your name in Korean",
    "lead": ("Michael is 마이클. Korean writes foreign names in hangul, syllable by syllable, and the result "
             "follows rules rather than letters, which is why the spelling looks nothing like the English."),
    "mode": "none",
    "modecfg": {"mode": "none"},
    "tool": (
        '<section class="tool">'
        '<div class="tool-rail">'
        '<div class="tool-bar tool-bar-stack">'
        '<div class="field"><label class="field-label" for="name-filter">Find your name</label>'
        '<input class="search" id="name-filter" data-filter="kokana" type="search" '
        'placeholder="Michael, Smith, 메리" autocomplete="off"></div>'
        "</div>"
        '<div class="tool-head"><p class="tool-status" id="kokana-tally"></p></div>'
        "</div>"
        '<div class="tool-main">'
        + name_grid([{"big": e["hangul"], "latin": e["latin"], "small": e["kind"]} for e in KOREAN_TRANSLIT],
                    filter_key="kokana")
        + "</div>"
        "</section>"
    ),
    "extra_js": '<script src="' + ROOT_TOKEN + 'assets/js/filter.js?v={{ASSET_V}}"></script>',
    "itemlist_items": [{"name": e["hangul"] + " — " + e["latin"]} for e in KOREAN_TRANSLIT[:120]],
    "sections": [
        section("How Korean writes a name from another language", """
<p>Hangul is a syllabary: every block is a consonant and a vowel (and sometimes a final consonant), so a foreign name is rebuilt syllable by syllable. <strong>Michael</strong> becomes <strong>마이클</strong> — ma-i-keul, which is three blocks standing in for two English syllables.</p>
<p>The rules are published by the National Institute of Korean Language and they are consistent: a foreign name gets one standard spelling, and Korean media, passports and textbooks use it. You do not choose the spelling so much as adopt it.</p>
"""),
        section("The sounds Korean does not have", """
<p>This is why the hangul looks so different from the English letters.</p>
<ul>
<li><strong>F</strong> becomes ㅍ: Paul → 폴, Smith → 스미스. There is no f, so the nearest stop is used.</li>
<li><strong>V</strong> becomes ㅂ: David → 데이비드, Victoria → 빅토리아.</li>
<li><strong>R and L</strong> are one consonant, ㄹ, sitting between the two: Laura and Raura are the same block sequence.</li>
<li><strong>Final consonants vanish or move.</strong> Smith ends in a "th" that Korean cannot close, so it becomes 스미스 — "seu-mi-seu".</li>
<li><strong>Clusters get vowels.</strong> Street would open with a vowel sound, because 스트 cannot start a word.</li>
</ul>
"""),
        section("A transliteration is not a Korean name", """
<p>마이클 is how you write Michael in Korean script. It is not a Korean name: it has no hanja, no family choice behind it, and no meaning beyond the sound, which is exactly why Korean uses it for foreigners and never for itself.</p>
<p>If you live or work in Korea, most people end up with both: the hangul spelling for paperwork, and a Korean name for daily use. That second one comes from the same library as everything else on this site — <a href="{{ROOT}}korean-male-names/">male</a> and <a href="{{ROOT}}korean-female-names/">female</a> given names, with the surname rules on <a href="{{ROOT}}korean-names/">the Korean names page</a>.</p>
"""),
        section("Where the spelling has to be consistent", """
<p>For anything official, an alien registration card, a bank account, a lease, one hangul spelling carried across every document saves a counter argument. Korean clerks match names by characters, not by sound, so a variant spelling is a mismatch.</p>
<p>Two notes worth having. Korean does not put a space inside the given name, so 마이클 리 is written with the space only between family and given name. And the surname comes first in Korean, the reverse of the English order, which is why Michael Lee becomes 리 마이클 in a Korean document.</p>
"""),
    ],
    "faq": [
        ("Is this my real name in Korean?", "It is your name written in Korean script. It carries no meaning and no family history, which is what a transliteration is and why Korean uses it for foreign names."),
        ("Why does my name have extra vowels?", "Korean syllables need a vowel, so consonant clusters get one inserted: Smith becomes 스미스, five blocks for five letters."),
        ("Should I use hangul or romanized Korean?", "Hangul for anything inside Korea; romanization only when the form is in Latin script. The official romanization and the hangul spelling are two renderings of the same sound."),
        ("Can I get a Korean name instead?", "Yes, and if you live in Korea you probably will. A Korean name has a surname, hanja and a family's choice behind it; that is a different thing from transliterating your existing name."),
        ("Is the surname written first or last?", "First in Korean: 리 마이클, not 마이클 리. English order applies only when the whole name is romanized."),
    ],
    "related": [
        ("Korean names", "How a Korean name is built", "/korean-names/"),
        ("Korean male names", "Given names with hangul and meaning", "/korean-male-names/"),
        ("Korean female names", "Given names with hangul and meaning", "/korean-female-names/"),
        ("Your name in Chinese", "The same job for a language with characters", "/your-name-in-chinese/"),
    ],
})

AI_ICONS = {
    "person": '<circle cx="8" cy="5.2" r="2.9"/><path d="M2.6 14.6c.9-3.3 2.9-4.9 5.4-4.9s4.5 1.6 5.4 4.9"/>',
    "case": ('<rect x="2" y="3.4" width="12" height="10.8"/>'
             '<path d="M2 7h12M2 10.4h12M6 3.4v10.8M10 3.4v10.8"/>'),
    "gender": ('<circle cx="8" cy="8" r="5.6"/>'
               '<path d="M8 2.4a5.6 5.6 0 0 0 0 11.2Z" fill="currentColor" stroke="none"/>'),
    "sprout": ('<path d="M8 14.2V7.4"/>'
               '<path d="M8 7.4C8 4.6 6.1 3 3.2 3c0 2.9 1.9 4.4 4.8 4.4z"/>'
               '<path d="M8 9.6c0-2.3 1.7-3.7 4.3-3.7 0 2.3-1.7 3.7-4.3 3.7z"/>'),
    "quill": ('<path d="M3 13.4l1-4.2 6.6-6.6 3.2 3.2L7.2 12.4l-4.2 1z"/>'
              '<path d="M8.8 4.8l2.9 2.9"/>'),
    "arrow": '<path d="M3 8h9.5"/><path d="M9.5 4.5L13 8l-3.5 3.5"/>',
}


def ai_icon(name, size=14):
    """A line icon cut in the site's stroke: 1.5px, round joins, currentColor.
    Inline SVG only, the CSP has no icon font and no CDN, and these weigh
    less than the bytes a webfont request would spend on the handshake."""
    return ('<svg class="ai-ic" width="' + str(size) + '" height="' + str(size)
            + '" viewBox="0 0 16 16" fill="none" stroke="currentColor" stroke-width="1.5" '
              'stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">'
            + AI_ICONS[name] + "</svg>")


def ai_label(icon_name, text, for_id=None):
    inner = ai_icon(icon_name) + "<span>" + esc(text) + "</span>"
    if for_id:
        return f'<label class="field-label" for="{for_id}">{inner}</label>'
    return f'<span class="field-label">{inner}</span>'


def type_case_svg():
    """The plate's opening illustration: the compositor's argument, drawn.

    Left: the type case, every cell a name in the library, one cell emptied
    because its sort has been lifted (that one in seal red). Right: the
    composing stick setting three sorts in a line, the shortlist, one of them
    already sealed. The picture is the page's one claim: the model picks sorts
    from the case; it never casts new metal."""
    # Type case: 4x3 grid, one cell (row 2, col 3) left empty on purpose.
    rows = [["名", "称", "字", "号"], ["譯", "文", "", "音"], ["真", "心", "雪", "月"]]
    cells = []
    x0, y0, cw, ch = 8, 26, 58, 48
    for r, row in enumerate(rows):
        for c, ch_ in enumerate(row):
            x, y = x0 + c * cw, y0 + r * ch
            if ch_ == "":
                cells.append(f'<rect class="tc-lift" x="{x}" y="{y}" width="{cw}" height="{ch}"/>')
            else:
                cells.append(f'<text class="tc-ch" x="{x + cw / 2}" y="{y + ch / 2 + 8}" '
                             f'text-anchor="middle">{ch_}</text>')
    grid_lines = "".join(
        f'<path d="M{x} {y0}v{ch * 3}"/>' for x in (x0 + cw, x0 + 2 * cw, x0 + 3 * cw)
    ) + "".join(
        f'<path d="M{x0} {y}h{cw * 4}"/>' for y in (y0 + ch, y0 + 2 * ch)
    )

    # Three sorts set in the composing stick; the third carries the seal.
    cards, seal = [], ""
    for i, nm in enumerate(("浩然", "静姝", "若曦")):
        x = 396 + i * 88
        cards.append(
            f'<g class="tc-card"><rect x="{x}" y="52" width="76" height="86"/>'
            f'<path class="tc-rule" d="M{x} 52h76"/>'
            f'<text class="tc-name" x="{x + 38}" y="94" text-anchor="middle">{nm}</text>'
            f'<path class="tc-reading" d="M{x + 18} 118h40"/></g>'
        )
    seal = ('<g class="tc-seal" transform="rotate(-6 624 118)">'
            '<rect x="612" y="106" width="24" height="24"/><text x="624" y="123" '
            'text-anchor="middle">名</text></g>')

    return (
        '<svg class="tc" viewBox="0 0 668 190" role="img" '
        'aria-label="A type case of names; one sort lifted out and set in a line with two others">'
        '<g class="tc-ink">'
        f'<rect class="tc-case" x="{x0}" y="{y0}" width="{cw * 4}" height="{ch * 3}"/>'
        + grid_lines + "".join(cells) +
        "</g>"
        # The lifted sort, mid-flight between case and stick.
        '<g class="tc-sort" transform="rotate(-8 300 52)">'
        '<rect x="272" y="30" width="52" height="42"/>'
        '<text x="298" y="58" text-anchor="middle">雅</text></g>'
        '<path class="tc-trail" d="M252 92c14-12 28-22 40-30"/>'
        # The composing stick: base plus lip.
        '<path class="tc-stick" d="M384 150h284M384 150v-16M668 150v-16"/>'
        + "".join(cards) + seal +
        "</svg>"
    )


def ai_plate_head():
    """The band across the top of the plate: illustration plus its caption.
    Grid-column 1 / -1, so it sits above the form and the results and sets the
    metaphor before a single word of the interface."""
    return (
        '<div class="ai-plate-head">'
        + type_case_svg() +
        '<p class="ai-plate-cap">The case holds every name in the library. The model is the '
        "compositor: it picks three sorts and sets them in a line; it never casts new metal.</p>"
        "</div>"
    )


def ai_card(name, roman, meaning, why, tags):
    """One result card. The same markup is built in ai.js, so a rendered result
    must look identical to the server-rendered example."""
    return (
        '<article class="namecard namecard-ai">'
        '<button class="copy" type="button" aria-label="Copy name" data-copy="' + esc(name) + '">'
        "Copy</button>"
        '<span class="nm">' + esc(name) + "</span>"
        '<span class="rm">' + esc(roman) + "</span>"
        '<span class="mn">' + esc(meaning) + "</span>"
        '<span class="why">' + esc(why) + "</span>"
        '<span class="tags">' + "".join(
            '<span class="tag">' + esc(t) + "</span>" for t in tags) + "</span>"
        "</article>"
    )


def ai_example():
    """Three server-rendered cards, so the page shows the shape of an answer —
    and so a reader without JavaScript sees names, readings and meanings rather
    than an empty panel. The reasons are written by hand to show the shape; the
    caption says so."""
    picks = [
        (CH["surnames"][0], CH["male"][0],
         "Classical and upright. 浩然 is Mencian — breadth that stays a claim about character "
         "rather than ambition, which is the part a list cannot judge."),
        (CH["surnames"][1], CH["female"][1],
         "Poetry held inside. It answers “literary” without the usual 诗/文 pair, and 涵 keeps it "
         "quiet instead of decorative."),
        (CH["surnames"][2], CH["female"][2],
         "First light of morning. 若曦 reads as a moment rather than an object — hopeful, and not "
         "sweet about it."),
    ]
    cards = "".join(
        ai_card(s["hanzi"] + g["hanzi"], s["pinyin"] + " " + g["pinyin"], g["meaning"], why,
                (g.get("tags") or [])[:3])
        for s, g, why in picks
    )
    return (
        '<div class="ai-example">'
        '<p class="caps">Example output</p>'
        '<div class="ai-cards">' + cards + "</div>"
        '<p class="hint">The names, the readings and the meanings come from the library. The reason '
        "is the part the model writes, these three are written to show the shape.</p>"
        "</div>"
    )


def ai_tool():
    options = "".join(
        f'<option value="{cid}">{esc(label)}</option>' for cid, label, _ in AI_CULTURES
    )
    # One chip group per culture, all in the HTML: the browser only toggles
    # `hidden`, so the right options are there for a reader with scripts off and
    # nothing has to be fetched when the select changes.
    groups = "".join(
        '<div class="chips chips-wrap" data-ai-tags data-for="' + cid + '"'
        + ("" if cid == "chinese" else " hidden") + ">"
        + "".join(
            f'<button class="chip" type="button" data-ai-tag="{tid}" aria-pressed="false">'
            + esc(label) + "</button>"
            for tid, label, _ in AI_TAGS[cid])
        + "</div>"
        for cid, _label, _ in AI_CULTURES
    )
    return (
        '<section class="tool tool-ai">'
        + ai_plate_head() +
        '<div class="tool-rail">'
        '<noscript><p class="hint">This panel needs JavaScript: the brief is answered by the server '
        "and rendered here. The <a href=\"{{ROOT}}ai-name-generator/\">generator pages</a> work "
        "without it.</p></noscript>"
        '<form class="ai-form" data-ai-form action="{{ROOT}}api/name" method="post" data-root="{{ROOT}}" '
        'data-library="{{ROOT}}assets/data/library.json?v={{ASSET_V}}" '
        'data-share-url="{{CANONICAL}}">'
        '<div class="field">' + ai_label("person", "Your own name (optional)", "ai-name") +
        '<input class="search" id="ai-name" name="name" type="text" maxlength="40" '
        'placeholder="Michael, or leave it blank" autocomplete="off"></div>'
        '<div class="field">' + ai_label("case", "Names from", "ai-culture") +
        '<select class="search" id="ai-culture" name="culture">' + options + "</select></div>"
        '<div class="field" data-ai-gender>' + ai_label("gender", "Given name for") +
        '<div class="chips" data-chips="ai-gender">'
        '<button class="chip" type="button" data-value="any" aria-pressed="true">Any</button>'
        '<button class="chip" type="button" data-value="male" aria-pressed="false">Male</button>'
        '<button class="chip" type="button" data-value="female" aria-pressed="false">Female</button>'
        "</div></div>"
        '<div class="field"><span class="field-label" id="ai-tags-label">'
        + ai_icon("sprout") + "<span>What it should feel like</span></span>"
        '<div class="ai-tags" role="group" aria-labelledby="ai-tags-label">' + groups + "</div>"
        '<p class="hint">The options change with the culture.</p></div>'
        '<div class="field">' + ai_label("quill", "Anything else", "ai-brief") +
        '<textarea class="search" id="ai-brief" name="brief" rows="3" maxlength="400" '
        'placeholder="Born in winter, surname Li if possible, nothing my cousin already has"></textarea>'
        "</div>"
        '<input class="ai-honey" type="text" name="company" tabindex="-1" autocomplete="off" aria-hidden="true">'
        '<button class="btn" type="submit">Find three names ' + ai_icon("arrow", 13) + "</button>"
        '<p class="hint">One request returns three names. Choose one to seal and share it.</p>'
        '<p class="hint" data-ai-quota>1 free AI request per network per UTC day; AI review has its own '
        'separate 3-request allowance. Paid credits are optional and used only after this tool’s free request.</p>'
        '<details class="ai-access-details" data-ai-access-details data-tool="name" data-root="{{ROOT}}">'
        '<summary>Paid credits or access code</summary>'
        '<div data-ai-access-slot></div></details>'
        "</form>"
        '<div class="tool-head"><p class="tool-status" id="ai-status" aria-live="polite">Ready</p></div>'
        "</div>"
        '<div class="tool-main"><div id="ai-results" class="ai-results">' + ai_example() + "</div></div>"
        "</section>"
    )


PAGES.append({
    "path": "/ai-name-generator/",
    "dir": "ai-name-generator",
    "title": "AI Name Generator — Describe the Name, Get Three Picks",
    "desc": ("Describe the person, the sound and the feeling. A model reads the brief and picks "
             "three names from the checked library, with a reason for each; it never invents a "
             "character, a reading or a meaning."),
    "h1": "AI name generator",
    "lead": ("Write the brief once: who the name is for, what you want it to sound like, how it "
             "should feel. Three names come back from the library, each with the reason it was "
             "chosen. The model reads the brief; it does not write the name."),
    "mode": "none",
    "modecfg": {"mode": "none"},
    "tool": ai_tool(),
    "extra_js": '<script src="' + ROOT_TOKEN + 'assets/js/ai-access.js?v={{ASSET_V}}"></script>'
                '<script src="' + ROOT_TOKEN + 'assets/js/ai.js?v={{ASSET_V}}"></script>',
    "sections": [
        section("What the model is allowed to do", """
<p><strong>It picks; it does not write.</strong> Your brief, the culture and the tags are turned into a candidate list from this site's library — real names, each with its reading and its meaning. The model receives that list numbered and answers with numbers: <em>pick 12 with surname 3, because…</em>. The name, the reading and the meaning in the result are then rebuilt from the library on the server, not from what the model typed.</p>
<p>That constraint is the whole point. A model asked for a Chinese name will happily produce three characters that look plausible, a reading that is not how they are said, and an etymology it made up. Every one of those is worse than useless if the name is for a person, and a fabricated meaning is worse than useless for a writer. Here the only thing the model can get wrong is the choice, and a choice you can see, in a list, with its reason.</p>
<p>What it adds over the plain generator is the part a list cannot do: reading a requirement. "Born in winter, nothing my cousin has, surname stays Li" is not a filter; it is a judgment, and that is what the model is for.</p>
"""),
        section("How to write a brief that gets a good answer", """
<p>The brief is read by a model, so the usual rules apply: say what matters, and say what to avoid.</p>
<ul>
<li><strong>Say who it is for.</strong> "A girl born in December" beats "a nice name"; it gives the model something to weigh.</li>
<li><strong>Name the constraint that cannot move.</strong> A surname, a character already used in the family, a sound you cannot have. Those are the parts a list cannot infer.</li>
<li><strong>Say the feeling, not the category.</strong> "Quiet and a bit old-fashioned" is usable. "Poetic" alone is a tag, and the tags are already there.</li>
<li><strong>Leave it short.</strong> Three hundred characters is the limit; two sentences usually do better than ten.</li>
</ul>
<p>If nothing in the library answers it, the answer says so in the note under the results instead of pretending. That is deliberate: a made-up match is worse than an honest miss.</p>
"""),
        section("What happens to what you type", """
<p>The name you type and the brief are sent to the model provider to be read, and they are not written to any store on this site: no copy of the brief, no copy of the name, no log line. The free limit writes one salted counter row per day, tool and network; review has its own separate allowance. If you buy or restore paid credits, the site also stores only the access-code hash and order/credit ledger needed to assign and refund them. None of those rows contains your brief.</p>
<p>What the provider does with a request is governed by the provider's own terms, not by this site. If the brief is something you would not paste into a chat window, do not put it here. The <a href="{{ROOT}}privacy/">privacy page</a> describes the whole data map, including this route.</p>
"""),
        section("Choosing one and sharing it", """
<p>Every card in a result carries a <strong>Choose this name</strong> button. Choosing collapses the shortlist to that one card, the other two disappear — stamps it with the red seal, and puts a share row underneath it: X, Facebook, Reddit, WhatsApp and Telegram, each opening the network's own share sheet with the name, its reading and its meaning already written.</p>
<p>What is shared is text plus a link to this page. The link does not encode the name and the site stores no choice: close the tab and the shortlist is gone, which is the same deal as everything else here. If you want the name itself kept, use the card's Copy button or your browser's share menu.</p>
"""),
        section("When the model is not switched on", """
<p>This feature needs a model key configured on the deployment. Without one, the page does not pretend: the request comes back as unavailable, the panel says so, and the same filters are applied by a small picker in the browser using the same library file. You get names and reasons, without the model reading the brief.</p>
<p>That fallback is not a degraded lie; it is the same library, the same readings and the same meanings, sorted by tag instead of by judgment. The label above the results says which one you are looking at.</p>
"""),
        section("Why not just ask a chatbot", """
<p>You can, and for a first draft you probably will. The differences that matter here are narrow and practical:</p>
<ul>
<li><strong>The reading is checked.</strong> Pinyin and romaji come from the library entry, not from the same model that chose the name.</li>
<li><strong>The characters exist.</strong> Nothing is invented, so nothing has to be checked against a dictionary afterwards.</li>
<li><strong>The meaning is the site's gloss</strong>, written once, for the characters that are actually in the name.</li>
<li><strong>It is a shortlist, not a conversation.</strong> Three names with three reasons, and a button to try again with a different brief.</li>
</ul>
"""),
    ],
    "faq": [
        ("Does the AI invent names?", "No. It receives a numbered list of names from the library and answers with numbers, plus a reason. The name, the reading and the meaning are rebuilt from the library on the server, so an invented character cannot come back out."),
        ("Is it free?", "Yes: one free model request per network per UTC day, with no account. After that, an optional paid name-generation pack can provide more requests if checkout is configured. The ordinary library generators remain free and unlimited."),
        ("What happens to my name and my brief?", "They are sent to the model provider to be read, and this site stores neither. A salted daily counter is written for the free limit; if you use paid credits, the server also stores the access code hash and credit balance. The provider's own terms apply to the request. The privacy page spells that out."),
        ("Which model does it use?", "Whatever the deployment is configured with, through an OpenAI-compatible endpoint — by default gpt-4o-mini. The site owner sets the key; the page tells you when one is not set, and falls back to a library picker."),
        ("Can I use a result for a baby?", "Yes, with one check: the gloss describes the characters, and a family naming a child usually fixes the hanja or kanji themselves. Take the shortlist to a native speaker before it goes on a form."),
        ("Why only three names?", "Because a shortlist is usable and fifty names are not. Three with reasons lets you compare, and 'try again' with a different brief is one click."),
        ("Can it find a name meaning “otter”?", "Only if the library has one, and it usually does not. The model will say so in the note and offer the closest thing it can see, rather than inventing a character that means otter."),
    ],
    "related": [
        ("Chinese names", "How a Chinese name is built, and what it means", "/chinese-names/"),
        ("Japanese names", "Surnames, given names and the reading problem", "/japanese-names/"),
        ("Korean names", "The three-syllable shape and the romanization trap", "/korean-names/"),
        ("Elf names", "Four syllable families, assembled rather than borrowed", "/elf-names/"),
    ],
})

def review_empty_state():
    """SSR for the results column: no blank panel and no layout jump when JS starts."""
    return (
        '<div class="rv-empty" data-rv-empty>'
        '<p class="rv-kicker">What you get</p>'
        '<h2>A report in three layers</h2>'
        '<ol class="rv-empty-list">'
        '<li><b>Checked facts.</b> The reading and meaning only when the exact writing is in this site\'s library.</li>'
        '<li><b>AI fit review.</b> How the name works for the use you chose, with concrete strengths and watchouts.</li>'
        '<li><b>Human checks.</b> The exact questions to ask a native speaker about sound, dialect and family custom.</li>'
        '</ol>'
        '<p class="rv-fact-note">This application does not save your name or notes. It writes an anonymous daily '
        'request count and, only if you buy or restore paid credits, the hash of your access code and its credit '
        'ledger. The name and context are sent to the configured model provider and are not written to this '
        'site\'s database.</p>'
        '</div>'
    )


def review_tool():
    options = "".join(
        f'<option value="{cid}">{esc(label)}</option>'
        for cid, label, _ in AI_CULTURES if cid in ("chinese", "japanese", "korean")
    )
    priorities = [
        ("natural", "Natural"),
        ("meaning", "Meaning"),
        ("sound", "Sound"),
        ("easy-english", "Easy in English"),
        ("rare", "Distinctive"),
        ("family", "Family fit"),
    ]
    chips_html = "".join(
        f'<button class="chip" type="button" data-rv-priority="{value}" aria-pressed="false">'
        + esc(label) + "</button>"
        for value, label in priorities
    )
    return (
        '<section class="tool tool-ai tool-review">'
        '<div class="tool-rail">'
        '<noscript><p class="hint">This review needs JavaScript because the answer comes from the server. '
        'The <a href="{{ROOT}}chinese-name-check/">DIY Chinese name checks</a> still work without it.</p></noscript>'
        '<form class="ai-form rv-form" data-review-form action="{{ROOT}}api/review" '
        'data-root="{{ROOT}}" method="post">'
        '<div class="field"><label class="field-label" for="rv-culture">Name tradition</label>'
        f'<select class="search" id="rv-culture" name="culture">{options}</select></div>'
        '<div class="field"><label class="field-label" for="rv-name" data-rv-name-label>'
        'Chinese name (characters)</label>'
        '<input class="search" id="rv-name" name="candidate" type="text" maxlength="40" required '
        'autocomplete="off" spellcheck="false" aria-describedby="rv-name-hint" '
        'placeholder="王浩然 / 佐藤陽菜 / 김민준">'
        '<p class="hint" id="rv-name-hint">Hanzi is best. If you only have pinyin, enter it, but the characters '
        'and meaning cannot be verified from it.</p></div>'
        '<div class="field"><label class="field-label" for="rv-use">What is it for?</label>'
        '<select class="search" id="rv-use" name="use">'
        '<option value="person">A person — work, school or daily life</option>'
        '<option value="character">A fictional character</option>'
        '<option value="brand">A brand or product</option>'
        '</select></div>'
        '<div class="field"><span class="field-label" id="rv-priorities-label">What matters most? (optional)</span>'
        '<div class="chips chips-wrap" role="group" aria-labelledby="rv-priorities-label">'
        + chips_html + "</div></div>"
        '<details class="rv-more"><summary>Reading, meaning and family constraints (optional)</summary>'
        '<div class="rv-more-grid">'
        '<div class="field"><label class="field-label" for="rv-own-name">Your usual name</label>'
        '<input class="search" id="rv-own-name" type="text" maxlength="60" autocomplete="off" '
        'placeholder="Michael — helps judge the English context"></div>'
        '<div class="field"><label class="field-label" for="rv-reading">Reading you were given</label>'
        '<input class="search" id="rv-reading" type="text" maxlength="80" autocomplete="off" '
        'placeholder="Pinyin, romaji or other reading">'
        '<p class="hint">Treated as your input, not as a verified dictionary reading.</p></div>'
        '<div class="field"><label class="field-label" for="rv-meaning">Meaning or story you were given</label>'
        '<textarea class="search" id="rv-meaning" rows="2" maxlength="400" '
        'placeholder="What the name was chosen to mean"></textarea></div>'
        '<div class="rv-family-grid">'
        '<div class="field"><label class="field-label" for="rv-include">Must include</label>'
        '<input class="search" id="rv-include" type="text" maxlength="12" autocomplete="off" placeholder="e.g. 清"></div>'
        '<div class="field"><label class="field-label" for="rv-avoid">Must avoid</label>'
        '<input class="search" id="rv-avoid" type="text" maxlength="24" autocomplete="off" placeholder="e.g. 王"></div>'
        '</div>'
        '<div class="field"><label class="field-label" for="rv-brief">Anything else the review should know</label>'
        '<textarea class="search" id="rv-brief" rows="3" maxlength="500" '
        'placeholder="Your surname, siblings’ names, the character’s role, target countries…"></textarea></div>'
        '</div></details>'
        '<input class="ai-honey" type="text" name="company" tabindex="-1" autocomplete="off" aria-hidden="true">'
        '<button class="btn" type="submit">Review this name</button>'
        '<p class="hint" data-ai-quota>3 free AI review requests per network per UTC day. The generator has a '
        'separate free allowance. Paid credits are optional and used after the free allowance.</p>'
        '<p class="hint">No account. Do not paste private family information you would not send to a chatbot.</p>'
        '<details class="ai-access-details" data-ai-access-details data-tool="review" data-root="{{ROOT}}">'
        '<summary>Paid credits or access code</summary>'
        '<div data-ai-access-slot></div></details>'
        '</form>'
        '<div class="tool-head"><p class="tool-status" id="rv-status" role="status" aria-live="polite">Ready</p></div>'
        '</div>'
        '<div class="tool-main"><div id="rv-results" class="rv-results">'
        + review_empty_state() + "</div></div>"
        "</section>"
    )


PAGES.append({
    "path": "/name-review/",
    "dir": "name-review",
    "title": "Is My Name Good? Chinese, Japanese & Korean Name Review",
    "desc": ("Already have a Chinese, Japanese or Korean name? Get an AI second opinion on fit for work, "
             "a character or a brand, with verified library facts and the questions a native speaker should answer."),
    "h1": "Is your Chinese, Japanese or Korean name a good fit?",
    "lead": ("You may already have the characters and still be unsure whether the name works. Enter it below "
             "and say what it is for. The report separates what this site can verify, what the AI judges, and "
             "what still needs a native speaker's ear."),
    "mode": "none",
    "modecfg": {"mode": "none"},
    "tool": review_tool(),
    "extra_js": '<script src="' + ROOT_TOKEN + 'assets/js/ai-access.js?v={{ASSET_V}}"></script>'
                '<script src="' + ROOT_TOKEN + 'assets/js/review.js?v={{ASSET_V}}"></script>',
    "trust": ["Free to try", "No sign-up", "Limits stated"],
    "sections": [
        section("What “is this name good?” actually means", """
<p>There is no single score that answers <em>is my Chinese name good?</em> A name for a character in a crime novel, a brand sold in English and a person using it in a Shanghai office should not be judged by the same standard. The useful question is narrower: <strong>does this name fit this use, and what still needs checking?</strong></p>
<p>The review therefore gives a qualitative second opinion, not a percentage. A promising name can still have a pronunciation problem in one dialect; a mixed name can be exactly right for a fictional character. You choose the context, and the report explains the trade-offs instead of pretending there is one universally correct answer.</p>
"""),
        section("Three layers, kept separate", """
<ul>
<li><strong>Checked library facts.</strong> If the exact writing matches an entry in this site's Chinese, Japanese or Korean library, its reading and gloss are shown as site data. A surname plus a given-name match verifies those components; it does not prove that every possible reading of the full name is the one you were given.</li>
<li><strong>AI judgment.</strong> The model considers your stated use, priorities and constraints. It can point out where an English-speaking colleague may stumble, whether a name suits a role, or where a brand explanation may be difficult. That part is opinion, not a dictionary entry.</li>
<li><strong>Questions for a human.</strong> The report ends with concrete checks to ask a native speaker, especially about speed, tone, dialect and family custom. These are deliberately questions rather than a guarantee that a bad homophone does or does not exist.</li>
</ul>
<p>If your name is outside the library, it can still be reviewed for fit, but the report says plainly that the writing is unverified. Any reading or meaning you paste is labeled as yours. The model is told not to turn that into a fabricated etymology, rarity claim or historical period.</p>
"""),
        section("Person, character or brand: the criteria change", """
<p><strong>For a person,</strong> daily usability matters most. Will teachers, colleagues and receptionists be able to say it? Does the romanized form create an unwanted English word? Does it satisfy a generational character or a family taboo? The review weighs repetition, explanations and first impressions rather than treating poetic meaning as enough.</p>
<p><strong>For a character,</strong> memorability and signal matter more. A name can sound too literary, too ordinary or too modern for the role; that may be a flaw or exactly what the story needs. Family rules can also be part of the fiction rather than obligations for the author.</p>
<p><strong>For a brand,</strong> the important questions are whether it is easy to say, spell and explain across languages. This tool does <strong>not</strong> check trademarks, domain availability, company registration or regulatory clearance. Those searches still have to be done separately before you put the name on packaging.</p>
"""),
        section("The cultural limits are part of the review", """
<p><strong>Chinese:</strong> Mandarin readings do not settle Cantonese, Hokkien, Hakka or other dialect homophones. The review can identify what to ask, but it cannot certify the full spoken name in every family language. If your family speaks a dialect other than Mandarin, ask specifically about the full name said quickly in that dialect.</p>
<p><strong>Japanese:</strong> the same kanji can have more than one legitimate reading. A reading absent from this site's library is not automatically wrong, and a matching kanji does not prove your reading is the standard one. If possible, include the reading you were given so the report can distinguish the writing from the sound.</p>
<p><strong>Korean:</strong> Hangul spelling alone often does not determine the hanja, and different hanja with the same sound can carry different meanings. If you know the hanja, include them in the meaning or context field. Without them, a responsible review should not invent a definitive meaning.</p>
"""),
        section("How to get a more useful report", """
<ul>
<li>Enter the <strong>exact writing</strong> you were given, not only a romanization. Spaces, apostrophes and Japanese middle dots are ignored when matching the library, but the characters themselves matter.</li>
<li>Choose one primary use. If the name will serve two purposes, mention the second one in the notes instead of leaving the model to guess.</li>
<li>Add only constraints that genuinely affect the decision: a required generational character, a character to avoid, the surname it sits beside, or the character's role.</li>
<li>Label the source of a reading or meaning you supply. “A teacher told us…” and “this is the family's reading” are more useful than presenting an unverified gloss as a fact.</li>
<li>Do not include addresses, birth dates, private family disputes or other sensitive information. The name and notes go to the model provider; this site does not save them, but the provider's terms apply to the request.</li>
</ul>
<p>After the report, use the native-speaker questions rather than asking only “is this okay?” An open question such as “what does the full name sound like when said fast?” catches problems that a yes/no question misses. For a Chinese name, the older <a href="{{ROOT}}chinese-name-check/">three-test DIY checklist</a> walks through that process without AI.</p>
"""),
        section("What this review does not decide", """
<p>It does not issue a cultural certificate, decide whether you are “allowed” to use a name, or rank every name against all alternatives. It also does not use 五行, 五格, 姓名判断, numerology or birth-chart claims. Those systems may matter to a family, but they are not evidence this tool can verify, so they are outside the report rather than dressed up as objective scores.</p>
<p>If the name is for a child, a legal document or a permanent brand mark, treat the AI report as a second opinion and confirm the reading and family considerations with people who know the language and the actual family context.</p>
"""),
    ],
    "faq": [
        ("Is my Chinese name good?", "There is no universal score. A good fit depends on whether it is for daily personal use, a character or a brand, and on its sound in the family's language. This review gives practical strengths, watchouts and native-speaker questions rather than declaring the name universally good or bad."),
        ("Can it check any Chinese name?", "It can accept an arbitrary name and discuss fit, but only exact matches in the curated library have verified readings and glosses. A name outside the library is marked unverified. Supplying pinyin or a meaning helps the discussion, but those remain user-supplied details rather than dictionary facts."),
        ("Can it check a Japanese name reading?", "It can show a reading when the exact writing is in the library. Japanese kanji may have several valid nanori readings, so an unmatched reading is not automatically incorrect. Include the reading you were given and confirm it with a Japanese speaker or the relevant family record."),
        ("Can it explain a Korean name from Hangul?", "Only within the checked library. Hangul often does not identify the hanja, so it cannot always fix the meaning. If you know the hanja, provide them; otherwise the report should treat the meaning as unconfirmed rather than guessing."),
        ("Does it check for bad homophones?", "It can suggest specific Mandarin, Japanese or Korean questions to ask a native speaker, but it does not guarantee that a name is free of unfortunate homophones. Chinese dialect variation in particular cannot be covered by a Mandarin-only check."),
        ("Is the AI review free?", "Yes: three free review requests per network per UTC day, with no account. The AI generator has its own separate free allowance of one request. If Waffo credit packs are configured, paid review credits are used only after the three free requests. The DIY Chinese checklist and all ordinary name lists remain available without AI."),
        ("Does it check brand names or trademarks?", "No. The brand-use review covers memorability, explanation and cross-language fit. It does not check trademark, domain, company-name or regulatory availability, and it is not legal clearance."),
        ("What is stored when I request a review?", "The name, reading, meaning and notes are not saved in this site's database or analytics events. They are sent to the configured model provider for the request. This site writes a salted daily request counter and, if you buy or use paid credits, a code hash and credit ledger. The provider's own terms govern the content it receives."),
    ],
    "related": [
        ("How to check a Chinese name", "The three DIY tests and their dialect limits", "/chinese-name-check/"),
        ("Chinese names", "Surname-first structure, meanings and era", "/chinese-names/"),
        ("Japanese names", "Kanji, readings and surname order", "/japanese-names/"),
        ("Korean names", "Hangul, hanja and romanization", "/korean-names/"),
        ("AI name generator", "If you would rather get three new library names", "/ai-name-generator/"),
    ],
})

PAGES.append({
    "path": "/nonbinary-names/",
    "dir": "nonbinary-names",
    "title": "Nonbinary Names — 70 Names, Meanings and How to Try One",
    "desc": ("Nonbinary names: 70 names English already uses across genders, with meaning, pronunciation, "
             "origin and how common each is."),
    "h1": "Nonbinary names",
    "lead": ("A name does not have a gender; usage does. These are names English already uses across "
             "genders, with where each comes from, how it is said and how often you will meet it, plus "
             "how to choose one, and how to try it before it goes on a form."),
    "mode": "list",
    "modecfg": {"mode": "list", "source": "nb"},
    "tool": tool_list(
        "nb",
        placeholder="Riley, river, Irish…",
        lean=True,
        sort_field=False,
        head="Meaning and origin",
        note=("“Reads as” is how a name is usually encountered in English, a reading of usage, not a rule "
              "and not a statement about the person. Common, familiar and uncommon are readings of how "
              "often you meet the name, not counts."),
    ),
    "sections": [
        section("How a name comes to read as neutral", """
<p>Three things decide it, and none of them is a name's “real” gender.</p>
<ul>
<li><strong>Sound.</strong> Short names with an unstressed ending — Kit, Wren, Ash — carry less gender than names built from a gendered root. English has no grammatical gender, so the sound is doing most of the work.</li>
<li><strong>Source.</strong> Surnames and ordinary words arrive without one: Riley was a family name, River is a river. They pick up a gender later, if at all, by fashion.</li>
<li><strong>Usage.</strong> A name given to everyone stays neutral; a name that tilts one way over a decade starts to read that way. That is what the “reads as” column records.</li>
</ul>
<p>The labels are a reading of recent English usage, not a verdict, and they differ by country and generation. Avery is a girls' name in the United States now and still a surname in Britain. Read the column as “how this is likely to land”, not “what this name is”.</p>
"""),
        section("Enby names", """
<p>Enby is a spelling of the letters NB — nonbinary — used as a noun by some people and disliked by others, so it is worth using only if the person you are talking about uses it. As a search phrase, “enby names” means the names nonbinary people use, and the honest answer is that there is no separate stock of them: any name can be an enby name, because the name is not what carries the identity.</p>
<p>What makes a list useful is not a special category but the information around each name: how it reads, where it comes from, whether it will be misspelled. That is what the table above gives you. The ones with the least to explain — Robin, Rowan, Quinn, Kit, Ari, Sage, Wren — are the ones that come up again and again, and every one of them is in the list with its origin and its usage class.</p>
"""),
        section("They/them names", """
<p>The phrase describes a pairing, not a category: a name someone uses while using they/them pronouns. No name requires a pronoun and no pronoun requires a name; the pronoun does the signalling, and the name does not have to help it.</p>
<p>What makes a name easy to pair with they/them is the same thing that makes it read neutral, a weak gender signal gives a stranger one less assumption to make. River and Kit need no explanation. A name that reads strongly one way will still work; it will simply be corrected more often.</p>
<p>If you are changing both at once, introduce them together — “I'm Rowan, I use they/them” — in writing where you can (a signature, a profile) and out loud where you must. People follow the sentence you give them far more reliably than they follow a hint.</p>
<p>For testing, ask someone to use the name and the pronoun in a sentence about you rather than to your face. “Rowan left their jacket” tells you more about how it lands than “hello, Rowan”.</p>
"""),
        section("Androgynous names", """
<p>Androgynous describes a look as much as a name: something that reads as both, or as neither. For a name it usually means the reader cannot tell, which is a different goal from “a name with no gender”. Some people want to be unreadable; others want to be unremarkable. The two lead to different shortlists.</p>
<p>The names that read androgynous in English are the ones with the least to decode: short, unstressed, often a noun or a surname — Ash, Sage, Wren, Quinn, Robin, Rowan. Androgyny is also fashion, and fashion moves. A name that reads in-between now may read feminine in five years, which is why the table records usage rather than promising neutrality.</p>
<p>And androgynous is not a synonym for nonbinary. Plenty of nonbinary people choose a name that reads clearly feminine or masculine on purpose; plenty of cis people choose an androgynous one. The word describes how the name is received, not who the person is.</p>
"""),
        section("Unisex names", """
<p>Unisex is a usage label: a name given to more than one gender. It says nothing about the person carrying it, and it makes no promise — English names migrate. Ashley was a surname, then a boys' name, then a girls' name; Avery has moved the same way within thirty years. A name can be unisex in one decade, one country or one family, and not in another.</p>
<p>You will also see gender neutral used for the same idea; it is the broader phrase, and it covers names, pronouns and language alike. The word unisex itself comes from clothing catalogues, and some people find it dated; it is still the word most lists use, so it is worth knowing what it means. The practical difference from nonbinary is simple: unisex describes how a name is used, nonbinary describes who is using it. A unisex name is not automatically a nonbinary name, and a nonbinary person's name does not have to be unisex.</p>
"""),
        section("Where these names come from", """
<p>Almost every name here arrives from one of five places, and the place explains why it reads the way it does.</p>
<ul>
<li><strong>Surnames</strong> — Riley, Quinn, Parker, Harper, Hayden. A family name passed down without a gender; when it becomes a given name it stays unmarked for a generation or two.</li>
<li><strong>Words</strong> — River, Wren, Sage, Sky, Winter, Indigo. English nouns carry no grammatical gender, so the name inherits none, though fashion still sorts them.</li>
<li><strong>Short forms</strong> (diminutives) — Charlie, Sam, Kit, Frankie, Ollie. A diminutive can outgrow the name it came from; once it is used on its own, the gender of the original loosens.</li>
<li><strong>Older given names</strong> — Jordan, Robin, Ariel, Micah, Kai. Names given to more than one gender for long enough that the usage is the evidence.</li>
<li><strong>Myth and place</strong> — Phoenix, Atlas, Orion, Skye. Myth names are usually male in the source and neutral in modern use; place names arrive with no gender at all.</li>
</ul>
<p>Two cautions. This page is about English usage: in languages where names are gendered grammatically or by convention — Chinese, Japanese and Korean among them, a name carries its gender differently, and this site's <a href="{{ROOT}}chinese-names/">other</a> <a href="{{ROOT}}japanese-names/">pages</a> cover those traditions on their own terms. And a name borrowed from another language is still borrowed: check with a speaker before using one you only know from a list.</p>
"""),
        section("How to choose", """
<p>The tests that matter are practical, and they are the same ones that apply to any name.</p>
<ul>
<li><strong>Say it with your surname.</strong> Rhythm and initials decide more than the name alone. Write it, sign it, read it in an email signature.</li>
<li><strong>Check the short forms.</strong> People will shorten it whether you plan to or not; decide now whether you mind the one they will land on.</li>
<li><strong>Check the spellings.</strong> A name with three common spellings will be misspelled. That is a cost you are choosing, not a surprise.</li>
<li><strong>Check the contexts that cannot change.</strong> A bank, a passport office, a family dinner. A name that is easy in one and hard in another is still a valid choice — make it knowingly.</li>
<li><strong>You do not have to retire the old one.</strong> Keeping it as a middle name, or as the name one group of people uses, is common and allowed. A name change does not have to be total.</li>
</ul>
"""),
        section("How to try a name", """
<p>A name is cheap to test and expensive to un-announce, so test it before you announce it.</p>
<ul>
<li><strong>Say it out loud</strong> in a sentence you will actually say: “Hi, I'm __.” Three times is enough to hear whether it catches.</li>
<li><strong>Use it where nobody knows you.</strong> A coffee order, a takeaway, a hotel booking. Strangers are the cheapest test there is.</li>
<li><strong>Live with it for a week.</strong> A game character, an account, a handle. A week is long enough for the novelty to wear off.</li>
<li><strong>Ask one person to use it</strong>, with they/them if that is the pairing you are testing, for a few days, and notice how it feels when someone else says it rather than when you do.</li>
<li><strong>Write it with your surname</strong> and read it back. The version on a form is the version you will live with.</li>
<li><strong>Give it a fortnight.</strong> The first day tells you about novelty; the second week tells you about fit.</li>
</ul>
<p>If it stops fitting, that is information rather than failure. People try two or three before one stays, and nobody outside your circle needs to have seen the earlier ones.</p>
"""),
    ],
    "faq": [
        ("What is the difference between nonbinary names and unisex names?", "Unisex describes how a name is used — given to more than one gender. Nonbinary describes a person. A unisex name is not automatically a nonbinary name, and a nonbinary person's name does not have to be unisex."),
        ("Do I have to choose a gender-neutral name to be nonbinary?", "No. Plenty of nonbinary people keep a name that reads clearly masculine or feminine, or use different names in different contexts. The name does not have to explain the identity."),
        ("Can I use one of these names if I am not nonbinary?", "Yes. They are ordinary English names with long histories; nobody owns them, and the table describes usage rather than permission."),
        ("Do I have to change my name legally?", "No. Most people use a new name socially first, sometimes for years. A legal change is a separate step with its own rules, it varies by country, and many people never do it."),
        ("What if people keep using my old name?", "Correct it once, briefly, and move on, a long explanation turns a slip into a debate. If the same person keeps doing it, that is a decision they are making, and you can treat it as one."),
        ("Why do some rows say a name leans masculine or feminine?", "Because that is how the name usually lands in English right now. It is a reading of usage, not a rule about the name, and it changes with country and decade."),
        ("Are these names only for people who are changing theirs?", "No. Most were given at birth. The list is about usage, and naming a child from it is as valid as choosing one for yourself."),
    ],
    "related": [
        ("Your name in Chinese", "If you also need it written in another script", "/your-name-in-chinese/"),
        ("AI name generator", "Describe what you want and get three names from the library", "/ai-name-generator/"),
        ("Chinese names", "How names work where the language genders them differently", "/chinese-names/"),
        ("About Namefolk", "What this site is, and what it is not", "/about/"),
    ],
})

PAGES.append({
    "path": "/pricing/",
    "dir": "pricing",
    "title": ("Pricing — Free Generators and Optional AI Credit Packs" if AI_STUDIO
              else "Pricing — The Generators Are Free, the Rest Is a Queue"),
    "desc": ("The ordinary generators are free and unlimited. AI review has 3 free requests per day and AI selection 1; optional Waffo credit packs are shown only when configured. Other planned features remain a queue."
             if AI_STUDIO else
             "Every generator is free and unlimited. Nothing else is for sale yet: planned features are "
             "listed in the order people ask for them."),
    "h1": "Pricing",
    "lead": ("The generators are free and stay free. AI tools have separate daily free allowances, and optional paid credit packs appear only when checkout is configured. Everything else on this page is a queue — say which one you want and it moves up."
             if AI_STUDIO else
             "Nothing is for sale. The generators are free and stay free. Everything else on this page is a "
             "queue — say which one you want and it moves up."),
    "mode": "none",
    "modecfg": {"mode": "none"},
    "tool": "",
    "sections": [
        section("What is free, and what is planned", PRICING_INTRO + PRICE_CARDS, wide=True),
        section(PRICING_WHY_TITLE, PRICING_WHY_BODY),
        section(
            "What the AI review checks" if AI_STUDIO else "What the review would check, if it gets built",
            ("""
<p>The <a href="{{ROOT}}name-review/">AI name review</a> takes an existing Chinese, Japanese or Korean name and the use you state, a person, a character or a brand. It checks the exact writing against this site's library, reports any family include/avoid characters directly, and gives a qualitative second opinion on sound in English, meaning, naturalness and fit.</p>
<p><strong>The honest part is what it cannot do.</strong> It does not certify dialect homophones, every possible Japanese reading, Korean hanja meaning from Hangul, family custom, trademark availability or luck. The report ends with specific questions for a native speaker. A human review of those language- and family-specific checks remains a separate planned feature.</p>
""" if AI_STUDIO else """
<p>You would send the name, the surname it sits next to, who it is for, and anything already fixed in the family, a generation character (字辈 in Chinese, 돌림자 in Korean), an older sibling, a name that is already used. Three checks, in this order:</p>
<ul>
<li><strong>Homophones.</strong> The obvious collisions in the language, including the ones that only appear once surname and given name are read as one word. If the child will grow up outside the country, the romanized name gets read aloud in English too, because that is the version their classmates will use.</li>
<li><strong>Family fit.</strong> Generational characters, sibling sets, characters the family already uses, and names already taken in the household, plus the hanja a Korean family would write behind the hangul, or the reading a Japanese family would register.</li>
<li><strong>Use.</strong> A person, a character in a book, a brand, the same name is judged differently, and it would be judged against the use you state rather than against a generic standard.</li>
</ul>
<p><strong>The honest part is what it cannot do.</strong> Pun judgment depends on the language and dialect a family actually speaks: Cantonese, Hokkien and Hakka do not agree with Mandarin, a name that is clean in Beijing can be a joke in Guangzhou, and a reading or a hanja is a household decision rather than a dictionary one. Any version of this feature that promises "no puns, guaranteed" is lying to you, and that version will not be built here.</p>
""" )),
        section("What the bulk export would contain", """
<p>One row per name, with the fields you would otherwise be copying by hand:</p>
<ul>
<li><strong>name</strong>, the characters for Chinese and Japanese, the composed form for elf</li>
<li><strong>reading</strong> — pinyin or romaji, so it can be pronounced without a lookup</li>
<li><strong>meaning</strong>, the character gloss or the syllable gloss, in the same wording used on the pages</li>
<li><strong>frequency</strong> — common, mid or rare, so a list of a hundred is not a hundred identical choices</li>
<li><strong>tags</strong> — nature, virtue, literary, and so on, for filtering in your own tool</li>
</ul>
<p>A one-page PDF contact sheet is the other half of it, for reading on paper rather than in a spreadsheet.</p>
""" ),
    ],
    "faq": [
        ("Can I buy anything right now?",
         "Optional one-time AI review and name-generation credit packs may be available through Waffo when the deployment has configured them. Open the tool's Paid credits or access code panel: if no pack and price appear, checkout is unavailable. Export, commercial batches and human review are not yet sold."
         if AI_STUDIO else
         "No. Nothing on this site is for sale, no price is set, and no checkout exists. The free generators are the whole product today."),
        ("How does a planned feature get built?",
         "By people asking for it. Pick a feature, leave an address, and it goes into the queue with a count behind it. When enough addresses are behind one, it gets built, and the list gets one email, at that point, not before."),
        ("What happens to the email I leave?",
         "It is stored with the feature you picked and the day, so the count can be made and so you can be told when it exists. No IP, no cookie, no profile. Reply once and ask and it is deleted; there is no account to close."),
        ("Will the free version be limited later?",
         "No. Rolling names and reading their meanings stays free and unlimited. Anything paid would be a new capability, an export, a batch, a judgment, not a lock on what is already visible."),
        ("Can I use the names commercially?",
         "The names themselves are ordinary combinations of real characters or fantasy syllables, so nothing stops you using one today. A commercial batch, when it exists, would add the cleared data and the license terms; it is not a trademark clearance, and a name you build a brand around deserves its own search."),
    ],
    "related": [
        ("Chinese name generator", "The main tool, with characters and meanings", "/"),
        ("Japanese name generator", "Real surnames and given names", "/japanese-name-generator/"),
        ("Elf name generator", "Names from four syllable families", "/elf-name-generator/"),
    ],
})


# ---------------------------------------------------------------- deploy files

def headers_file():
    """Cloudflare Pages _headers. Hosts that do not read it simply ignore it."""
    return "\n".join([
        "# Same-origin by default. The only cross-origin allowances are the",
        "# partner-badge image hosts (img-src) and the analytics script: its",
        "# file host in script-src and its ingest endpoint in connect-src.",
        "/*",
        "  X-Content-Type-Options: nosniff",
        "  Referrer-Policy: strict-origin-when-cross-origin",
        "  X-Frame-Options: DENY",
        "  Permissions-Policy: camera=(), microphone=(), geolocation=()",
        "  Strict-Transport-Security: max-age=31536000",
        # img-src allows the partner-badge hosts (footer badges); keep everything else same-origin.
        "  Content-Security-Policy: default-src 'self'; base-uri 'self'; object-src 'none'; frame-ancestors 'none'; form-action 'self'; img-src 'self' data: https://mydentify.com https://thesaasdir.com https://newproduct.app https://indielineup.com; style-src 'self' 'unsafe-inline'; script-src 'self' 'unsafe-inline' https://static.cloudflareinsights.com https://www.pvuv.ai; connect-src 'self' https://cloudflareinsights.com https://in.pvuv.ai; upgrade-insecure-requests",
        "",
        "# Filenames never change, so the URL carries a content hash instead.",
        "/assets/*",
        "  Cache-Control: public, max-age=31536000",
        "",
        "/sitemap.xml",
        "  Cache-Control: public, max-age=3600",
        "/robots.txt",
        "  Cache-Control: public, max-age=3600",
        "",
    ])


def redirects_file():
    """Cloudflare Pages _redirects.

    Deliberately rule-free: Pages only accepts a RELATIVE source path, so a
    host-level `https://www.…` → apex redirect cannot live in this file; it is
    parsed, rejected and silently skipped (wrangler warns: "Only relative URLs
    are allowed"). www → apex has to be a Redirect Rule in the dashboard, or the
    two hosts simply serve the same build and canonical sorts it out.
    """
    return (
        "# No rules on purpose. Pages accepts relative sources only, so a host-level\n"
        "# www -> apex redirect belongs in a Cloudflare Redirect Rule, not here:\n"
        "#   Dashboard -> Rules -> Redirect Rules -> from www.namefolk.app/* to\n"
        f"#   {BASE}/${{1}} , 301, preserve query string.\n"
        "# Everything else (trailing slashes, /index.html) is already normalised by\n"
        "# Pages, and the canonical tag names the exact URL for the crawler.\n"
    )


def not_found_page():
    """404.html. Cloudflare Pages serves it for any unmatched path, keeping the
    requested URL in the address bar, so everything here MUST be root-absolute
    (/assets/...), unlike the nine real pages, which are page-relative."""
    return """<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Page not found — Namefolk</title>
<meta name="description" content="This page does not exist. The three name libraries are linked below.">
<meta name="robots" content="noindex, follow">
<meta name="theme-color" content="#faf7f0">
<link rel="icon" href="/assets/favicon.svg" type="image/svg+xml">
<link rel="stylesheet" href="/assets/css/site.css?v=__V__">
</head>
<body>
<a class="skip" href="#main">Skip to content</a>

<header class="topbar">
  <div class="wrap topbar-in">
    <a class="brand" href="/">
      <span class="brand-mark" aria-hidden="true">N</span>
      <span class="brand-name">Namefolk</span>
    </a>
  </div>
</header>

<main id="main">
  <div class="wrap">
    <header class="pagehead">
      <h1>That page is not here</h1>
      <p class="lead">The link is broken or the page moved. Everything this site has is below.</p>
    </header>

    <section class="related">
      <h2>Go deeper</h2>
      <div class="related-grid">
        <a class="rel" href="/"><span class="t">Chinese name generator</span><span class="d">Surname plus given name, with the readings and meanings.</span></a>
        <a class="rel" href="/chinese-last-names/"><span class="t">Chinese surnames</span><span class="d">The 109 most frequent surnames, ranked.</span></a>
        <a class="rel" href="/japanese-last-names/"><span class="t">Japanese last names</span><span class="d">Kanji, romaji and what each name refers to.</span></a>
        <a class="rel" href="/elf-names/"><span class="t">Elf names</span><span class="d">Two-syllable names by family, with the parts spelled out.</span></a>
      </div>
    </section>
  </div>
</main>

<footer class="foot">
  <div class="wrap">
    <div class="foot-in">
      <p class="foot-brand">Namefolk</p>
      <nav class="foot-nav" aria-label="Footer">
        <a href="/chinese-last-names/">Chinese surnames</a>
        <a href="/japanese-last-names/">Japanese last names</a>
        <a href="/elf-names/">Elf names</a>
        <a href="/pricing/">Pricing</a>
      </nav>
    </div>
    <p class="foot-meta">© 2026 Namefolk</p>
  </div>
</footer>
</body>
</html>
"""


def routes_file():
    """Cloudflare Pages _routes.json: only /api/* invokes a Function.
    Everything else is served as a static asset, so a page view costs nothing."""
    return json.dumps({"version": 1, "include": ["/api/*"], "exclude": []}, indent=2) + "\n"


# ---------------------------------------------------------------- assemble

def asset_version():
    """Short content hash of every css/js file the pages load.

    /assets/* is served with a long cache and the filenames never change, so a
    deploy that edits site.css or app.js would otherwise keep serving the old
    bytes to anyone who visited within the cache window. This walks the two
    asset directories instead of naming files, because the list of names is
    exactly the thing that goes stale, a new script (convert.js) once kept
    serving its old version because nobody added it here.
    """
    h = hashlib.sha256()
    for rel in ("assets/css", "assets/js", "assets/data", "assets/img"):
        folder = os.path.join(SITE, *rel.split("/"))
        if not os.path.isdir(folder):
            continue
        for name in sorted(os.listdir(folder)):
            if name.endswith((".css", ".js", ".json", ".svg")):
                with open(os.path.join(folder, name), "rb") as f:
                    h.update(f.read())
    return h.hexdigest()[:10]


# The switch: with the studio off, the page is not built and nothing links to
# it. Related blocks are filtered here rather than in every page dict, so a page
# cannot keep a link to a page that no longer exists (which the deploy gate would
# catch as a dead link, but only after the mistake).
if not AI_STUDIO:
    PAGES = [p for p in PAGES if p["path"] not in AI_PATHS]
    for _p in PAGES:
        _p["related"] = [r for r in _p["related"] if r[2] not in AI_PATHS]
else:
    # The review needs at least three ordinary in-page links, not just its own
    # URL in the sitemap. Add them here so every culture keeps one relevant
    # entry without duplicating a nearly identical link in each page literal.
    review_related = {
        "/chinese-name-check/": (
            "AI name review", "A second opinion on the name you already have", "/name-review/"),
        "/chinese-names/": (
            "Review an existing Chinese name", "Sound, meaning and the use you state", "/name-review/"),
        "/japanese-names/": (
            "Review an existing Japanese name", "Kanji, reading uncertainty and use", "/name-review/"),
        "/japanese-name-converter/": (
            "Already have a Japanese name?", "Check its fit and the reading questions that remain", "/name-review/"),
        "/korean-names/": (
            "Review an existing Korean name", "Hangul, hanja context and English use", "/name-review/"),
        "/your-name-in-chinese/": (
            "Already have a Chinese name?", "Review the writing you were given, not a transliteration", "/name-review/"),
        "/your-name-in-korean/": (
            "Already have a Korean name?", "Review Hangul, hanja context and practical use", "/name-review/"),
        "/ai-name-generator/": (
            "Review a name you already have", "AI fit feedback instead of a new shortlist", "/name-review/"),
    }
    for _p in PAGES:
        if _p["path"] in review_related:
            _p["related"].append(review_related[_p["path"]])


def trust_html(page):
    if not page.get("trust"):
        # Keep the original indentation byte-for-byte on existing pages; only
        # the review replaces these three claims with limits of its own.
        return (
            '<ul class="trust">\n'
            '        <li>Free</li>\n'
            '        <li>No sign-up</li>\n'
            '        <li>Every name explained</li>\n'
            '      </ul>'
        )
    items = page["trust"]
    return '<ul class="trust">' + "".join(f"<li>{esc(item)}</li>" for item in items) + "</ul>"


def body_attr(page):
    """Culture hook for the CJK font stacks in site.css.

    The default --serif stack is Chinese-centric and contains no Japanese
    family, so on Windows a Japanese-only glyph (e.g. the shinjitai 桜) falls
    back to a different font while its neighbors stay in SimSun, one name
    rendered in two weights. Tagging Japanese and Korean pages lets the CSS
    resolve every glyph through a single in-language family. Chinese and
    English pages keep a bare <body> (empty string) and their existing stack.
    """
    path = page["path"]
    if "japanese" in path:
        culture = "ja"
    elif "korean" in path:
        culture = "ko"
    else:
        return ""
    return f' class="culture-{culture}"'


def llms_txt():
    """llms.txt (https://llmstxt.org): the site map an AI crawler can read.

    Written from the same PAGES dict the sitemap uses, so a page that exists is
    listed and a listed page exists, the deploy gate asserts both directions.
    Only pages in the public build appear: the AI studio pages stay out while
    the switch is off.
    """
    by_path = {p["path"]: p for p in PAGES}

    def entry(path):
        p = by_path.get(path)
        if not p:
            return None
        return f"- [{p['h1']}]({BASE}{p['path']}): {p['desc']}"

    groups = [
        ("Chinese names", [
            "/", "/chinese-names/", "/chinese-last-names/", "/chinese-girl-names/",
            "/chinese-boy-names/", "/your-name-in-chinese/", "/chinese-name-check/",
        ]),
        ("Japanese names", [
            "/japanese-name-generator/", "/japanese-girl-name-generator/", "/japanese-names/",
            "/japanese-last-names/", "/japanese-girl-names/", "/japanese-boy-names/",
            "/japanese-name-converter/",
        ]),
        ("Korean names", [
            "/korean-name-generator/", "/korean-male-name-generator/",
            "/korean-female-name-generator/", "/korean-names/", "/korean-male-names/",
            "/korean-female-names/", "/your-name-in-korean/",
        ]),
        ("Elf names", [
            "/elf-name-generator/", "/elf-names/", "/high-elf-names/", "/wood-elf-names/",
            "/dark-elf-names/", "/night-elf-names/", "/elf-on-the-shelf-names/",
        ]),
        ("English names", ["/nonbinary-names/"]),
        ("About this site", ["/about/", "/pricing/", "/privacy/", "/terms/"]),
    ]
    if AI_STUDIO:
        # Only announced when the pages are actually built: with the switch off
        # this section, like the pages, does not exist.
        groups.append(("AI tools", ["/ai-name-generator/", "/name-review/"]))
    lines = [
        "# Namefolk",
        "",
        "> Namefolk is a free name generator and name-meaning reference for Chinese, Japanese,"
        " Korean and elf names. Every name comes from a checked library with its characters, its"
        " reading and a plain-language gloss; no language model invents a name, a reading or a"
        " meaning, and no account is needed.",
        "",
        "Key facts:",
        "- Free and unlimited generators; nothing on the site is for sale.",
        "- Names are stored data, not model output, a name can be checked against the library.",
        "- Chinese entries carry characters, Hanyu Pinyin with tone marks and a gloss.",
        "- Japanese entries carry kanji, Hepburn romaji and a gloss; nanori readings are not guessed",
        "  from the characters.",
        "- Korean entries carry hangul, Revised Romanization and the sense of each syllable; hanja",
        "  are chosen by the family and are not printed as fact.",
        "- Elf names are built from four syllable families (High, Wood, Dark, Sea) with glossed parts.",
        "- Meanings gloss characters or syllables; they are not claims about any real person or clan.",
        "- A correction contact is on every page: support@namefolk.app.",
        "- The 109 Chinese surnames are also published as open data (CC BY 4.0):"
        " https://github.com/WraithN/chinese-surnames",
    ]
    if AI_STUDIO:
        lines += [
            "- Optional AI tools: an AI name generator that ranks the library against a written brief,"
            " and an AI name review that gives a second opinion on a name you already have. Names,"
            " readings and meanings still come from the library, never from the model.",
        ]
    for title, paths in groups:
        rows = [e for e in (entry(x) for x in paths) if e]
        if rows:
            lines += ["", f"## {title}", ""] + rows
    lines += [
        "",
        "## Optional",
        "",
        "- [Open dataset: 109 Chinese surnames (CSV and JSON, CC BY 4.0)](https://github.com/WraithN/chinese-surnames)",
    ]
    return "\n".join(lines) + "\n"


def build():
    tpl = open(os.path.join(SRC, "templates", "page.html"), encoding="utf-8").read()

    if not AI_STUDIO:
        # The footer is one static template, so the switch has to reach it here.
        tpl = re.sub(r'\s*<a href="\{\{ROOT\}\}ai-name-generator/">AI name generator</a>', "", tpl)
        tpl = re.sub(r'\s*<a href="\{\{ROOT\}\}name-review/">AI name review</a>', "", tpl)
        # A flipped switch must also delete the page it used to write. Without
        # this the old file survives the build and the deploy keeps serving it,
        # which is exactly the opposite of hiding it.
        for stale_name in ("ai-name-generator", "name-review"):
            stale = os.path.join(SITE, stale_name)
            if os.path.isdir(stale):
                shutil.rmtree(stale)

    # db.js
    db = {"chinese": chinese_with_audio(), "japanese": japanese_with_audio(),
          "elf": ELF, "shelf": SHELF["names"],
          "korean": korean_with_audio(),
          "nb": [dict(x, gender="Nonbinary") for x in NB["names"]]}
    with open(os.path.join(SITE, "assets", "js", "db.js"), "w", encoding="utf-8", newline="\n") as f:
        f.write("/* generated by scripts/build.py — edit src/data/*.json instead */\n")
        f.write("window.NF_DB = ")
        f.write(json.dumps(db, ensure_ascii=False, separators=(",", ":")))
        f.write(";\n")

    # library.json, the AI studio's read-only source of truth. Written before
    # asset_version() so a data change also busts the cached URL.
    lib_dir = os.path.join(SITE, "assets", "data")
    os.makedirs(lib_dir, exist_ok=True)
    with open(os.path.join(lib_dir, "library.json"), "w", encoding="utf-8", newline="\n") as f:
        f.write(json.dumps(ai_library(), ensure_ascii=False, separators=(",", ":")))
        f.write("\n")

    # The data figures are SVG assets under assets/img/; written here so that
    # asset_version() (and therefore every ?v= URL) covers them too.
    fig_meta = figures.ensure(SITE)

    asset_v = asset_version()

    sitemap = []
    for page in PAGES:
        page["canonical"] = BASE + page["path"]
        root = "" if page["dir"] == "" else "../"

        trail = [("Home", "/")] if page["path"] != "/" else [("Home", None)]
        if page["path"] != "/":
            trail.append((page["h1"], None))
        page["trail"] = trail

        html = tpl

        ssr_items, ssr_html, ssr_kind = [], "", None
        if page.get("tool"):
            mode = page["mode"]
            if mode == "list":
                # 100 in the document; the rest stays behind "Show more", which
                # is the mechanism this cap keeps exercised.
                ssr_items = list_items(page["modecfg"])[:SSR_LIST_LIMIT]
                if page["modecfg"].get("source") == "nb":
                    ssr_html, ssr_kind = nb_rows(ssr_items), "list"
                else:
                    ssr_html, ssr_kind = ssr_rows(ssr_items), "list"
            elif mode in ("cn-full", "jp-full", "kr-full", "elf-gen"):
                ssr_items = gen_items(page["modecfg"], page["modecfg"].get("count", 12))
                ssr_html, ssr_kind = ssr_cards(ssr_items), "cards"
            elif mode == "elf-list":
                fam = page["modecfg"].get("family")
                n = page["modecfg"].get("count", 48)
                if page["modecfg"].get("source") == "night":
                    ssr_items = night_items(n)
                elif fam:
                    ssr_items = elf_items(n, fam)
                else:
                    ssr_items = elf_items_multi(n)
                ssr_html, ssr_kind = ssr_cards(ssr_items), "cards"
        page["ssr_items"], page["ssr_kind"] = ssr_items, ssr_kind
        page["itemlist"] = page["mode"] in ("list", "elf-list") or bool(page.get("itemlist_items"))
        tool_html = with_results(
            page["tool"], ssr_html, len(ssr_items),
            ssr_payload(ssr_items) if ssr_kind == "cards" else "",
        )

        repl = {
            "{{TITLE}}": esc(page["title"]),
            "{{DESC}}": esc(page["desc"]),
            "{{BODY_ATTR}}": body_attr(page),
            "{{CANONICAL}}": page["canonical"],
            "{{H1}}": esc(page["h1"]),
            "{{LEAD}}": esc(page["lead"]),
            "{{TRUST}}": trust_html(page),
            "{{AI_TABS}}": ai_tabs_html(page),
            "{{LEADFIG}}": (figures.figure_html(figures.FIGURE_FOR[page["path"]], fig_meta)
                            if page["path"] in figures.FIGURE_FOR else ""),
            "{{TOOL}}": tool_html,
            "{{ANALYTICS}}": analytics_block(),
            "{{PITCH}}": page.get("pitch", ""),
            "{{INTEREST}}": interest_block(page.get("interest"), page.get("interest_variant")),
            "{{SECTIONS}}": '<div class="prose">' + "".join(page["sections"]) + "</div>",
            "{{FAQ}}": faq_block(page["faq"]),
            "{{RELATED}}": related_block(page["related"]),
            "{{JSONLD}}": jsonld_blocks(page),
            "{{NAV}}": nav_html(page),
            "{{CRUMB}}": crumbs(trail, root),
            "{{OGIMAGE}}": BASE + "/assets/og.png",
            "{{YEAR}}": "2026",
            "{{UPDATED}}": human_date(page_date(page["path"])),
            "{{MODECFG}}": json.dumps(page["modecfg"], ensure_ascii=False),
            "{{ROOT}}": root,
            "{{ASSET_V}}": asset_v,
            "{{EXTRA_JS}}": page.get("extra_js", ""),
        }
        for k, v in repl.items():
            html = html.replace(k, v)
        # Second pass: RELATED / PITCH are assembled before the page context is
        # known, so their links still carry {{ROOT}} at this point. {{CANONICAL}}
        # needs it too, the TOOL substitution happens after the first pass
        # replaced CANONICAL in the template, so a token inside the tool would
        # otherwise survive both passes.
        html = (html.replace(ROOT_TOKEN, root)
                    .replace("{{ASSET_V}}", asset_v)
                    .replace("{{CANONICAL}}", page["canonical"]))
        assert "{{" not in html, "unreplaced token in " + page["path"]

        out_dir = os.path.join(SITE, page["dir"]) if page["dir"] else SITE
        os.makedirs(out_dir, exist_ok=True)
        with open(os.path.join(out_dir, "index.html"), "w", encoding="utf-8", newline="\n") as f:
            f.write(html)
        sitemap.append(page["canonical"])

    sm = ['<?xml version="1.0" encoding="UTF-8"?>',
          '<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">']
    for url in sitemap:
        lastmod = page_date(url[len(BASE):] if url.startswith(BASE) else "/")
        sm.append(f"  <url><loc>{url}</loc><lastmod>{lastmod}</lastmod>"
                  "<changefreq>weekly</changefreq><priority>"
                  + ("1.0" if url == BASE + "/" else "0.8") + "</priority></url>")
    sm.append("</urlset>")
    with open(os.path.join(SITE, "sitemap.xml"), "w", encoding="utf-8", newline="\n") as f:
        f.write("\n".join(sm) + "\n")

    with open(os.path.join(SITE, "robots.txt"), "w", encoding="utf-8", newline="\n") as f:
        f.write(f"User-agent: *\nAllow: /\n\nSitemap: {BASE}/sitemap.xml\n")

    with open(os.path.join(SITE, "llms.txt"), "w", encoding="utf-8", newline="\n") as f:
        f.write(llms_txt())

    for name, body in (("_headers", headers_file()),
                       ("_redirects", redirects_file()),
                       ("_routes.json", routes_file()),
                       ("404.html", not_found_page())):
        with open(os.path.join(SITE, name), "w", encoding="utf-8", newline="\n") as f:
            f.write(body.replace("__V__", asset_v))

    print(f"built {len(PAGES)} pages -> {SITE} (assets v={asset_v})")


if __name__ == "__main__":
    build()
