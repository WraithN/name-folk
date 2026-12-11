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

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SRC = os.path.join(ROOT, "src")
SITE = os.path.join(ROOT, "site")
BASE = "https://namefolk.app"
TODAY = "2026-12-04"

# The AI studio is built but not published. One switch: it removes the page, the
# nav item, the footer link, the home-page index entry, its related links, its
# place in the sitemap, and the copy on /about/ and /terms/ that points at it —
# so nothing public mentions a feature that is not there. Flip it to True when
# the studio is finished; scripts/check_site.py carries the same flag and the
# deployment gate fails loudly if the two disagree.
AI_STUDIO = False

# One source for the date: the sitemap lastmod and the footer must agree, or the
# page claims an older update than the file that describes it.
_UPDATED = date(*[int(x) for x in TODAY.split("-")])
UPDATED_HUMAN = f"{_UPDATED.day} {_UPDATED.strftime('%B')} {_UPDATED.year}"

# Internal links are page-relative, never absolute. BASE stays in canonical,
# og:url, JSON-LD and sitemap; <a href> uses this token so the same build works
# at the domain root, on a *.pages.dev preview, under a sub-path and over
# file:// — an absolute https://namefolk.app href breaks all three of those.
ROOT_TOKEN = "{{ROOT}}"

# Cloudflare Web Analytics. Paste the token from the Cloudflare dashboard
# (Analytics & Logs -> Web Analytics -> Add site) and rebuild. Leave it empty
# and no script is emitted at all — the site ships with zero tracking by default.
CF_ANALYTICS_TOKEN = ""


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

# The tag vocabulary the AI studio offers. Data tags differ per culture
# (Japanese has top10/top20/…, Korean has native), so each chip carries the
# data tags it stands for; the API matches on those, never on the chip id.
AI_TAGS = [
    ("classic", "Classic", ["classic", "top10", "top20", "top30", "top40", "top50"]),
    ("modern", "Modern", ["modern"]),
    ("nature", "Nature", ["nature", "water", "sky", "flower", "season", "weather",
                          "moon", "stars", "animal"]),
    ("literary", "Literary", ["literary", "poetic"]),
    ("virtue", "Virtue", ["virtue", "blessing", "peace"]),
    ("gentle", "Gentle", ["gentle", "beauty", "feeling"]),
    ("light", "Light", ["light", "stars", "moon"]),
    ("rare", "Rare", []),
    ("native", "Native Korean", ["native"]),
    ("short", "Short", []),
]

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
# zero names — the content these pages exist for was, in the only sense that
# matters to a search engine, not written. These helpers render the first batch
# into the document at build time; the browser takes over from there.
#
# The markup must match app.js nameCard / listRow byte for byte, or the first
# interaction would visibly reflow the page.

ELF_BRIDGE = {"high": "l", "wood": "r", "dark": "l", "sea": "n"}
VOWELS = "aeiouy"

# How many list rows the build writes into the HTML. The rest are rendered on
# demand, so the first paint is ~100 names rather than a spinner and "Show more"
# still has something to do.
SSR_LIST_LIMIT = 100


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
    why the class is neutral — the same markup, two scripts."""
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
        "in it is not a name you should invent — the characters were fixed by convention.</p>"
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
        ("-i after z c s", "not “ee” — a flat “uh”", "Sī 斯", "suh"),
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
        '<p class="tool-status" id="convert-status">Type a name — the katakana updates as you type.</p>'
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
# Malaysia). Only variants that are well established are listed — a guessed
# romanisation is worse than none.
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
    ]),
    ("Chinese", [
        ("/", "Chinese name generator"),
        ("/chinese-names/", "Chinese names and meanings"),
        ("/chinese-last-names/", "Chinese last names"),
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
        ("/your-name-in-korean/", "Your name in Korean"),
    ]),
    ("This site", [
        ("/about/", "About Namefolk"),
        ("/pricing/", "Pricing — nothing for sale yet"),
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
                 if AI_STUDIO or href != "/ai-name-generator/"]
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
    repeat the dark elf list — the whole point is that night and dark elves are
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


def list_items(cfg):
    """The same ordered source app.js builds for list mode."""
    src = cfg.get("source")
    if src == "shelf":
        return shelf_items()
    if src == "cn-surnames":
        return [{"hanzi": x["hanzi"], "pinyin": x["pinyin"], "meaning": x["meaning"],
                 "rarity": x.get("rarity", "common"), "rank": x.get("rank")}
                for x in CH["surnames"]]
    if src == "cn-given":
        pool = CH["male"] if cfg.get("gender") == "male" else CH["female"]
        return [{"hanzi": x["hanzi"], "pinyin": x["pinyin"], "meaning": x["meaning"],
                 "rarity": x.get("rarity", "common"), "rank": None} for x in pool]
    if src == "kr-given":
        pool = KOREAN["male"] if cfg.get("gender") == "male" else KOREAN["female"]
        return [{"hanzi": x["hangul"], "pinyin": x["roman"], "meaning": x["meaning"],
                 "rarity": x.get("rarity", "common"), "rank": None} for x in pool]
    if src == "jp-given":
        pool = JA["male"] if cfg.get("gender") == "male" else JA["female"]
        return [{"hanzi": x["kanji"], "pinyin": x["romaji"], "meaning": x["meaning"],
                 "rarity": x.get("rarity", "common"), "rank": None} for x in pool]
    return [{"hanzi": x["kanji"], "pinyin": x["romaji"], "meaning": x["meaning"],
             "rarity": x.get("rarity", "common"), "rank": None} for x in JA["surnames"]]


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
        surnames, givens = KOREAN["surnames"], KOREAN["female"] + KOREAN["male"]
        out = []
        for i in range(count):
            s = surnames[i % len(surnames)]
            g = givens[(i * 13) % len(givens)]
            out.append({"name": s["hangul"] + g["hangul"],
                        "roman": s["roman"] + " " + g["roman"],
                        "meaning": g["meaning"], "tags": (g.get("tags") or [])[:3],
                        "copy": s["hangul"] + g["hangul"] + " (" + s["roman"] + " " + g["roman"] + ")",
                        "rarity": g.get("rarity", "common")})
        return out
    if mode == "jp-full":
        surnames, givens = JA["surnames"], JA["female"] + JA["male"]
        out = []
        for i in range(count):
            s = surnames[i % len(surnames)]
            g = givens[(i * 13) % len(givens)]
            out.append({"name": s["kanji"] + g["kanji"],
                        "roman": s["romaji"] + " " + g["romaji"],
                        "meaning": g["meaning"], "tags": (g.get("tags") or [])[:3],
                        "copy": s["kanji"] + g["kanji"] + " (" + s["romaji"] + " " + g["romaji"] + ")",
                        "rarity": g.get("rarity", "common")})
        return out
    surnames = CH["surnames"] if mode == "cn-full" else None
    givens = CH["female"] + CH["male"]
    out = []
    for i in range(count):
        s = surnames[i % len(surnames)]
        g = givens[(i * 13) % len(givens)]
        out.append({"name": s["hanzi"] + g["hanzi"],
                    "roman": s["pinyin"] + " " + g["pinyin"],
                    "meaning": g["meaning"], "tags": (g.get("tags") or [])[:3],
                    "copy": s["hanzi"] + g["hanzi"] + " (" + s["pinyin"] + " " + g["pinyin"] + ")",
                    "rarity": g.get("rarity", "common")})
    return out


def ssr_rows(items):
    return "".join(
        '<div class="row"><span class="cell"><span class="han">' + esc(o["hanzi"])
        + '</span><span class="py">' + esc(o["pinyin"]) + "</span></span>"
        + '<span class="gl">' + esc(o["meaning"]) + "</span>"
        + '<span class="rk">' + ("#" + str(o["rank"]) if o.get("rank") else esc(o.get("rarity", ""))) + "</span></div>"
        for o in items
    )


def ssr_cards(items):
    out = []
    for o in items:
        tags = "".join('<span class="tag">' + esc(t) + "</span>" for t in (o.get("tags") or [])[:3])
        out.append(
            '<article class="namecard">'
            '<button class="copy" type="button" aria-label="Copy name" data-copy="'
            + esc(o.get("copy") or o["name"]) + '">Copy</button>'
            '<span class="nm">' + esc(o["name"]) + "</span>"
            '<span class="rm">' + esc(o["roman"]) + "</span>"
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
        "tags": [{"id": i, "label": l, "matches": m} for i, l, m in AI_TAGS],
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
    """The same batch as JSON, so `Copy all` works before anything is generated."""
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
            # page "./". Never an absolute "/" — that leaves the site over file://.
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
        for i, o in enumerate(source_items[:120], start=1):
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
    if page["path"] == "/about/":
        blocks.append({
            "@context": "https://schema.org",
            "@type": "Organization",
            "name": "Namefolk",
            "url": BASE,
            "description": ("Namefolk is a tool that generates Chinese names, Japanese names and elf names "
                            "from checked libraries, with the reading and the meaning printed next to every name."),
            "email": "support@namefolk.app",
        })
    if page["path"] == "/":
        blocks.append({
            "@context": "https://schema.org",
            "@type": "WebSite",
            "name": "Namefolk",
            "url": BASE,
            "description": page["desc"],
            "inLanguage": "en",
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
        '<div class="tool-head"><p class="tool-status" id="status"></p>'
        '<button class="linkbtn" id="copyall" type="button">Copy all</button></div>'
        "</div>"
        f'<div class="tool-main"><div id="results" class="{results_class}"></div></div>'
        f'<p class="hint tool-note">{note}</p>'
        "</section>"
    )


def analytics_block():
    """Cookie-free page-view counting. Emitted only when a token is configured."""
    if not CF_ANALYTICS_TOKEN:
        return ""
    return (
        '<script defer src="https://static.cloudflareinsights.com/beacon.min.js" '
        "data-cf-beacon='{\"token\": \"" + CF_ANALYTICS_TOKEN + "\"}'></script>\n"
    )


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


def interest_block(culture):
    """The demand hook, attached to the name on screen rather than to a pricing page.

    It asks for a want, not a payment: no price, no checkout, no promise of
    delivery. The three checks are the ones people ask for by email, and the
    copy says plainly which part of them cannot be judged from the outside.
    """
    if not culture:
        return ""
    return (
        f'<aside class="interest" data-interest-block="{culture}">'
        '<p class="interest-kicker">Not built yet · leave an address to ask for it</p>'
        '<h2 class="interest-h">Is <span data-interest-name>this name</span> right for you?</h2>'
        "<p class=\"interest-lead\">The generator ranks a name by what its characters mean. It cannot "
        "know your family, and it will happily hand you a name that reads well in Mandarin and badly in "
        "the language your child will actually grow up speaking. These are the three checks people ask "
        "for, and none of them exist yet:</p>"
        '<ul class="interest-list">'
        "<li><strong>Homophones.</strong> The obvious Mandarin collisions, and — for a child growing up "
        "abroad — how the romanised name sounds said out loud in English.</li>"
        "<li><strong>Family fit.</strong> 字辈 characters, sibling pairs, characters the family already "
        "uses, and names already taken in the household.</li>"
        "<li><strong>Use.</strong> A person, a character in a book, a brand: the same name is judged "
        "differently, and it would be judged against the one you state.</li>"
        "</ul>"
        '<p class="interest-caveat">If it is built, the honest version says what it cannot judge. Pun '
        "judgement depends on the dialect a family actually speaks: Cantonese, Hokkien and Hakka do not "
        "agree with Mandarin, and a name that is clean in Beijing can be a joke in Guangzhou.</p>"
        + interest_box("name-review")
        + "</aside>"
    )


def tool_list(source, gender=None, placeholder="moon, jade, Yǔ…"):
    search = (
        '<div class="field"><label class="field-label" for="q">Search by meaning or sound</label>'
        f'<input class="search" id="q" type="search" placeholder="{placeholder}" autocomplete="off"></div>'
    )
    letter_field = (
        '<div class="field field-wide"><span class="field-label">First letter</span>'
        f'{chips("initial", [("All", "any")] + [(l, l) for l in "ABCDEFGHIJKLMNOPQRSTUVWXYZ"], "any")}'
        "</div>"
    )
    sort_field = (
        '<div class="field"><span class="field-label">Order</span>'
        '<div class="chips" data-chips="sort"></div></div>'
    )
    return (
        '<section class="tool">'
        '<div class="tool-rail">'
        f'<div class="tool-bar tool-bar-stack">{search}{letter_field}{sort_field}</div>'
        '<div class="tool-head"><p class="tool-status" id="tally"></p></div>'
        "</div>"
        '<div class="tool-main">'
        '<div class="listwrap">'
        '<div class="row row-head"><span>Name</span><span>Meaning</span><span>Frequency</span></div>'
        '<div id="results"></div>'
        "</div>"
        '<div class="tool-foot"><button class="btn btn-ghost" id="more" type="button" hidden>Show more</button></div>'
        "</div>"
        '<p class="hint tool-note">Every row shows the characters, the romanized reading, and what the characters mean.</p>'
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
        '<div class="tool-main">'
        '<div class="listwrap">'
        '<div class="row row-head"><span>Name</span><span>What it suits</span><span>For</span></div>'
        '<div id="results" class="shelf-results"></div>'
        "</div>"
        '<div class="tool-foot"><button class="btn btn-ghost" id="more" type="button" hidden>Show more</button></div>'
        "</div>"
        '<p class="hint tool-note">Each row gives the name, where it comes from, and the sort of elf it suits. '
        "Pick by behaviour, not by sound.</p>"
        "</section>"
    )


def nav_html(page):
    root = "" if page["dir"] == "" else "../"
    cur = page["path"]

    def link(href, label, active):
        mark = ' aria-current="page"' if active else ""
        target = (root + href) if href else (root or "./")
        return f'<a href="{target}"{mark}>{label}</a>'

    return (
        '<nav class="topnav" aria-label="Sections">'
        + link("chinese-names/", "Chinese names", cur.startswith("/chinese"))
        + link("japanese-names/", "Japanese names", cur.startswith("/japanese"))
        + link("korean-names/", "Korean names", cur.startswith("/korean"))
        + link("elf-names/", "Elf names", cur.startswith("/elf"))
        + (link("ai-name-generator/", "AI names", cur.startswith("/ai")) if AI_STUDIO else "")
        + "</nav>"
    )


def tool_elf_night():
    return (
        '<section class="tool">'
        '<div class="tool-rail">'
        '<div class="tool-head"><p class="tool-status" id="status"></p>'
        '<button class="linkbtn" id="copyall" type="button">Copy all</button></div>'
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
        '<div class="tool-head"><p class="tool-status" id="status"></p>'
        '<button class="linkbtn" id="copyall" type="button">Copy all</button></div>'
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
    "title": "Chinese Name Generator — Surname and Given Name, With Meanings",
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
<li><strong>Surnames are weighted by real frequency.</strong> Wang, Li and Zhang come up far more often than Wei or Xue, because that is how the population is actually distributed — the top 20 names cover a large share of 1.4 billion people.</li>
<li><strong>Given names are picked from a curated set, not assembled letter by letter.</strong> Every entry was written as a name a person could plausibly carry, with a meaning that explains both characters.</li>
<li><strong>Nothing is invented at request time.</strong> The generator is a weighted random draw over the library, so it returns the same name twice rather than producing a string no Chinese speaker would recognise.</li>
</ul>
<p>Switch the <em>How common</em> filter to <em>Rare</em> if you want names that stand out; the rare pool leans toward literary and classical characters.</p>
"""),
        section("Reading the pinyin", """
<p>Pinyin is written with tone marks in this library: <em>Lǐ</em> is the third tone, <em>Wáng</em> the second. Tones are not decoration — <em>mǎi</em> (buy) and <em>mài</em> (sell) differ only by tone.</p>
<p>If you need the name without diacritics — for a passport, a form, an email signature — drop the marks and use <em>Li Yuxuan</em>. Do not drop the space: <em>Li</em> is the surname, <em>Yuxuan</em> the given name, and mashing them into <em>Liyuxuan</em> makes the surname ambiguous.</p>
"""),
        section("Everything on this site", """
<p>Every page, in one place. The sections are independent — a Chinese name and an elf name are not variations of each other — but all of them share the same rule: no invented meanings, no model writing the names, and a reading printed next to every name.</p>
""" + site_index_html("/") ),
    ],
    "faq": [
        ("Is this a real Chinese name?",
         "The surname is real and common, and the given name is a name people actually carry. What it is not is a registered name for a specific person — it is a plausible, defensible combination. If you are choosing a name for yourself, have a native speaker read it aloud before you commit."),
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
    "title": "Chinese Surnames and Last Names — 109 With Pinyin and Meaning",
    "desc": ("The 109 most common Chinese surnames — the same list as Chinese last names — with pinyin, "
             "meaning, frequency rank, and the English spellings people actually meet (Lee, Chang, Wong)."),
    "h1": "Chinese surnames and last names",
    "lead": ("A Chinese surname is one character, inherited, and the same family turns up as Lee and Li, Chang "
             "and Zhang, Wong and Huang — one name, four romanisation systems. Here are 109, with the "
             "characters, the reading and the meaning."),
    "mode": "list",
    "modecfg": {"mode": "list", "source": "cn-surnames"},
    "tool": tool_list("cn-surnames"),
    "sections": [
        section("What a Chinese surname is, and why it is also Lee, Chang and Wong", """
<p>There are thousands of Chinese surnames, but the distribution is extremely top-heavy: the twenty most common ones cover roughly half the population, and the top hundred cover the large majority. That is why a name generator leaning on Wang, Li, Zhang, Liu and Chen feels realistic — it is.</p>
<p>A Chinese surname is inherited rather than chosen, which is why the meaning column here glosses the character instead of explaining a choice nobody made. The Chinese last names on this page are ordered by how often they are carried, so the top of the list is the list you will actually meet.</p>
<p>Three things trip up English speakers:</p>
<ul>
<li><strong>The surname is written first.</strong> 王小明 is surnamed Wang. Translators often flip it to Xiaoming Wang for English readers, which is a formatting choice, not a different name.</li>
<li><strong>One sound, several characters.</strong> Zhang can be 张 or 章; Xiao can be 肖 or 萧; Ji can be 纪 or 吉. The pinyin does not tell you which one you have met — the characters do.</li>
<li><strong>Compound surnames exist.</strong> Most surnames are one character, but a small group take two: 欧阳, 司马, 上官, 诸葛. They are rare and instantly recognisable as such.</li>
</ul>
<p>Historically 姓 and 氏 were different things — 姓 marked a lineage, 氏 a branch or territory — but in modern usage 姓 simply means surname, and the two words are used interchangeably.</li>
"""),
        section("The twenty most common", """
<p>The first twenty entries in the list above carry a rank, taken from the current frequency table for the People's Republic of China. Rank is a rough ordering, not an exact count: the top few names are separated by fractions of a percent, and the ordering shifts slowly between censuses.</p>
<p>Ranking matters for one practical reason. If you are picking a surname for a character, a common one reads as an ordinary person and a rare one reads as a deliberate choice. If you are transliterating your own name into a Chinese surname, the most common characters are also the easiest for others to write from memory.</p>
"""),
        section("Choosing between characters", """
<p>When two surnames share a reading, the choice is usually fixed by family, not preference. The exceptions are people who changed their surname, or who chose a Chinese name for themselves — there, pick the character whose meaning you can defend, because someone will ask.</p>
<p>王 for 'king', 文 for 'literary', 高 for 'tall', 康 for 'health', 安 for 'calm' — these read as deliberate. 朱 is vermilion, 黄 is yellow, 白 is white; colour surnames are common and unremarkable, not poetic.</p>
"""),
        section("Chinese family names — the same list, three names for it", """
<p>Surname, last name and family name are not three things. They are three English words for one Chinese word: <strong>姓</strong> (xìng). The only difference is which tradition you learned the naming vocabulary in — <em>last name</em> comes from the western habit of writing the family name second, which is exactly why it is called "last" and exactly what Chinese does not do.</p>
<p>Every entry on this page is all three at once: it is the surname a Chinese speaker writes first, the family name inherited from the father in the overwhelming majority of cases, and the last name an English form would put at the end. If you are searching for "Chinese family names", this is the list.</p>
"""),
        section("Chinese last names and what they mean", """
<p>Most Chinese surnames are not poetic, and it is worth saying what they actually are. Three origins cover the majority: <strong>place names</strong> (the state, estate or village a family came from), <strong>titles and offices</strong> held by an ancestor, and <strong>a character borrowed</strong> from an earlier name in the same line.</p>
<p>The meaning column here glosses the character as it is used today. 王 is "king" because that is what the character means and what the title meant — not because every Wang descends from royalty, which would be both unlikely and untraceable after three thousand years. 马 is "horse". 牛 is "ox". A surname built from an animal is a common pattern across many cultures and is not an insult in Chinese.</p>
<p>What the gloss is <em>not</em> is an etymology of your family. Chinese surnames are old enough that most claimed origins are clan legend; the character's meaning is the only part that can be checked.</p>
"""),
        section("The table is also published as open data", """
<p>The same 109 surnames are on GitHub as CSV and JSON — the characters, the pinyin with and without tone marks, the gloss, the frequency rank and the rarity tag — under CC BY 4.0.</p>
<p><a href="https://github.com/WraithN/chinese-surnames">github.com/WraithN/chinese-surnames</a>. Take it if it saves you the transcription, credit the source, and open an issue if a reading is wrong so the fix lands in both places rather than one.</p>
"""),
        section("Why one surname has three English spellings", """
<p>The name on the immigration record, the name on the passport and the name on the restaurant sign can all belong to the same family. Four romanisation systems are in use, and which one a family ended up with usually depends on where the paperwork was filed and when.</p>
<ul>
<li><strong>Hanyu Pinyin</strong> — the mainland standard since 1958, and what this page uses: Zhang, Li, Chen, Huang.</li>
<li><strong>Wade-Giles</strong> — the older system, still visible in Taiwan and in anything printed before 1980: Chang, Hsu, Tsai, Hsieh.</li>
<li><strong>Cantonese</strong> — Hong Kong and many overseas families: Wong, Chan, Lee, Ng, Cheung.</li>
<li><strong>Hokkien and other southern systems</strong> — Singapore, Malaysia, the Chinese diaspora in Southeast Asia: Tan for 陈, Lim for 林, Ong for 王.</li>
</ul>
<p>So "Lee" and "Li" are the same surname, "Chang" and "Zhang" are the same surname, and "Wong" and "Huang" are the same surname. If you are searching for a family, search all of them.</p>
""" + variant_list_html() ),
        section("The Hundred Family Surnames, and why the classic order looks wrong", """
<p>For a thousand years the standard introduction to surnames was a primer called <strong>百家姓</strong> (Bǎijiāxìng), "the hundred family surnames": four characters to a line, rhymed, so a child could chant it. It first appears in the Song dynasty, and its opening line gives the date away — <strong>赵 钱 孙 李</strong>, the surname of the imperial house followed by those of the court around it.</p>
<p>The received text carries roughly five hundred surnames, most of them single-character, with around sixty compound names (欧阳, 司马, 上官, 诸葛) at the end. So "hundred" in the title was never a count — it meant "the standard set", the way "the hundred" is used for the people who matter.</p>
<p>That is why the classic order looks arbitrary next to this page. 百家姓 is ordered by politics and by rhyme, not by how many people carry each surname. This list is the opposite: frequency first, so the top of the page is what you will actually meet.</p>
"""),
        section("Three orders, and which one you want", """
<p>A list of Chinese surnames can be sorted three ways, and they answer different questions.</p>
<ul>
<li><strong>By frequency</strong> — this page's default. Answers "what will I actually meet?". The top twenty cover roughly half the population.</li>
<li><strong>By pinyin</strong> — the dictionary order used in indexes, registries and forms. Answers "where do I find this surname on a list?". The <em>Order</em> control above switches to it; tone marks are ignored for sorting, so Wáng and Wāng sit together the way they do in a printed index.</li>
<li><strong>By 百家姓 order</strong> — historical and pedagogical, not useful for lookup, but it is the order a grandparent may expect.</li>
</ul>
<p>If you are building anything that a Chinese reader will search, sort by pinyin. If you are writing or choosing, sort by frequency.</p>
"""),
        section("Where the surnames cluster", """
<p>Chinese surnames are not spread evenly across the country, and the pattern is old enough to be a useful clue when a character's home province matters.</p>
<p>Broadly: <strong>王, 李, 张, 刘, 赵</strong> dominate the north and centre; <strong>陈, 林, 黄, 吴</strong> are strongest in Fujian, Guangdong and Taiwan; <strong>梁, 韦, 罗</strong> are more common in the south-west; <strong>马, 韩, 杨</strong> in the north-west. A surname rare nationally can be the most common one in a single county, because a family that settled somewhere stayed there for centuries.</p>
<p>These are broad patterns rather than statistics — the exact percentages move with every census and differ between the mainland, Taiwan and the diaspora. Treat them as a hint, not a fact about any individual.</p>
"""),
    ],
    "faq": [
        ("What is the most common Chinese surname?",
         "王 (Wáng), carried by roughly 7% of the population — close to a hundred million people. 李 (Lǐ) is second and 张 (Zhāng) third. Together the top three cover about one person in five, which is why a name generator leaning on them feels realistic."),
        ("Why is the same Chinese surname spelled differently in English?",
         "Because four romanisation systems are in use. Hanyu Pinyin is the mainland standard (Zhang, Li, Huang), Wade-Giles is older and still common in Taiwan (Chang, Hsu, Tsai), Cantonese spellings dominate Hong Kong and many overseas families (Cheung, Lee, Wong), and Hokkien appears in Singapore and Malaysia (Tan, Lim). Lee and Li are one surname; so are Chang and Zhang, and Wong and Huang."),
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
    "title": "Chinese Girl Names — Given Names With Meaning and Pinyin",
    "desc": ("Chinese given names with a feminine lean, each with characters, pinyin and a plain-language "
             "meaning. Filter by first letter or search by meaning."),
    "h1": "Chinese girl names",
    "lead": ("Given names with a feminine lean, sorted by how the characters read rather than by popularity "
             "charts — every entry explains what the two characters mean."),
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
<p>The safe procedure is short. Write the pinyin with tones, say it three times at conversation speed, then ask a Chinese speaker whether it resembles any everyday word. If it does, swap one character — usually the second one — and repeat.</p>
<div class="note">This list deliberately excludes combinations with known homophone problems. That is also why some pretty character pairs you might expect are missing.</div>
"""),
        section("Chinese female names, women's names, names for girls", """
<p>English searchers use four phrasings for the same list: <em>Chinese girl names</em>, <em>Chinese female names</em>, <em>Chinese names for girls</em>, and <em>Chinese women's names</em>. Chinese has one: 女名 (nǚmíng), "female given name". There is no separate naming grammar — a woman's name is not marked, and the same characters can appear in a man's name.</p>
<p>What actually separates them is convention, and convention moves by decade. 秀, 英, 兰 and 芳 cluster in names from the 1950s–70s. 静, 怡, 欣 and 悦 belong to the 1990s. 一诺, 梓涵 and 可欣 read as 2010s. A name that sounds dated to a Chinese speaker is usually a birth year, not a mistake — which is why the tags on this list name an era rather than a rule.</p>
<p>The practical consequence: if you want a name that sounds current, you are looking for the character families a decade is using, not for a feminine suffix. Chinese has none.</p>
"""),
    ],
    "faq": [
        ("What is the difference between Chinese girl names and Chinese female names?",
         "None. Both translate 女名 (nǚmíng). English has four phrasings for the same list — girl names, female names, names for girls, women's names — and Chinese treats them as one category, marked by convention rather than by grammar."),
        ("Are these names common in China today?",
         "They fall into two groups. Names like 秀英, 丽华, 慧敏 are extremely common but belong to earlier generations; names like 雨萱, 若曦, 芷晴 are common among children born since about 2000. Both are ordinary Chinese names — just from different decades."),
        ("Can a girl's name be used for a boy?",
         "Some characters are neutral — 宇, 晨, 一, 欣 — and carry no strong gender signal. Others, like 婉, 淑, 兰, 瑶, are firmly feminine, and a boy with one of those would be commented on. If you want a neutral name, pick from the neutral character list rather than from this page."),
        ("Should the given name be one character or two?",
         "Two is the modern default and the safer choice. One-character given names exist and are perfectly valid, but a large share of the population already uses the most common single characters, so single-character names collide far more often."),
        ("What does the meaning line describe?",
         "It explains the two characters of the given name, not the surname. Surnames are inherited and nobody chose them for their meaning, so glossing them would be misleading in a name-picking context."),
    ],
    "related": [
        ("Chinese name generator", "Pair a given name with a surname", "/"),
        ("Chinese boy names", "The masculine side of the same library", "/chinese-boy-names/"),
        ("Chinese last names", "Surname list with pinyin and meaning", "/chinese-last-names/"),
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
             "many of them come from — each with characters and reading."),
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
<li><strong>Classical sources:</strong> 浩然 from Mencius, 致远 from Zhuge Liang, 修远 from Qu Yuan, 思齐 from the Analects — a name lifted from a line of text reads as educated.</li>
</ul>
<p>The generational pattern is as visible as it is for girls' names: 建国, 志强, 国强 for the mid-century; 伟, 磊, 涛, 峰 as single characters through the 1980s and 90s; 子轩, 浩宇, 泽宇, 亦辰 since 2000.</p>
"""),
        section("How to tell a name from a word", """
<p>Some characters are so common in names that they barely function as words any more: 伟 (great), 磊 (upright stones), 浩 (vast) appear in names constantly and rarely in conversation. Others are ordinary nouns — 石 stone, 江 river, 林 forest — and a name built from them reads plainer, almost rustic.</p>
<p>Neither is wrong. A rustic name is a legitimate register, and plenty of real names use 石 or 山. What you want to avoid is mixing registers: a formal classical character next to an everyday one reads as accidental rather than deliberate.</p>
"""),
        section("Gender-neutral options", """
<p>If you need a name that does not commit to a gender, the neutral pool is small but reliable: 一 (one), 欣 (glad), 宇 (universe), 晨 (dawn), 亦 (also), 宁 (peace), 安 (calm), 文 (literary). Two neutral characters together, like 一诺 or 亦辰, work for anyone.</p>
<p>Beware of assuming a character is neutral because it sounds neutral in translation. 涛 and 峰 are overwhelmingly male; 瑶, 婉 and 蕾 overwhelmingly female.</p>
"""),
        section("Male Chinese names, and the ones that mean warrior", """
<p>The English phrasings vary — <em>Chinese boy names</em>, <em>Chinese male names</em>, <em>names for boys</em>, <em>first names for males</em> — but Chinese has one word, 男名 (nánmíng), and one convention. Nothing in the grammar marks a name as male; what marks it is the character set a generation reaches for.</p>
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
<p><strong>Names that age well</strong> tend to be one strong character and one neutral one — 志远, 明轩, 若川 — because the strong half does the characterising and the neutral half keeps it sayable at forty. <strong>Names that date</strong> are the ones that were fashionable in a single decade: 建国 and 卫东 read 1960s the way 子轩 and 浩然 read 2010s. Neither is wrong; both are a birth certificate for the era.</p>
<p>If you want a name that reads timeless rather than young, avoid the character currently at the top of the popularity chart and check the pair against a person in their fifties: 志远 works at 8 and at 58; some of the prettiest modern pairs do not.</p>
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
        ("Chinese last names", "Surname list with pinyin and meaning", "/chinese-last-names/"),
        ("Elf names", "For fantasy characters instead", "/elf-names/"),
    ],
})

PAGES.append({
    "path": "/chinese-names/",
    "dir": "chinese-names",
    "title": "Chinese Names and Meanings — How a Name Is Actually Built",
    "desc": ("How a Chinese name works: surname then given name, usually three characters, with the meaning "
             "carried by the characters. The twenty most common surnames and where to find the full lists."),
    "h1": "Chinese names and meanings",
    "lead": ("A Chinese name is usually three characters doing three jobs: a surname, a given name, and a "
             "meaning carried across both. Once you can see the three parts, every list on this site reads differently."),
    "mode": "none",
    "modecfg": {"mode": "none"},
    "tool": "",
    "sections": [
        section("The shape of a Chinese name", """
<p>Surname first, given name second, no space. <strong>王浩然</strong> is 王 (Wáng) plus 浩然 (Hàorán) — the surname is one character, the given name is two, and together they are three. Nothing goes between them, and there is no middle name in the English sense: 浩然 is one name, not a first name plus something else.</p>
<p>Single-character given names exist (王伟) but they have been the minority since the 1980s, and a two-character given name is now the default. That is worth knowing before you pick: a name that looks elegant in a list of three-character names will read as older or more formal if you shorten it.</p>
<p>Written in English the order flips — <em>Haoran Wang</em>, given name first — which is why the romanised form of the same person looks like two different names depending on who wrote it down.</p>
"""),
        section("What the word for “name” actually is", """
<p>If you came here asking how to say <em>name</em> in Chinese, the answer is three different words doing three different jobs:</p>
<ul>
<li><strong>名字</strong> (míngzi) — the everyday word, "name", the thing you are given.</li>
<li><strong>姓名</strong> (xìngmíng) — the formal word, "full name", surname included. Used on forms.</li>
<li><strong>姓</strong> (xìng) — surname, the part you inherit and almost never change.</li>
</ul>
<p>"My name is…" is 我叫… (wǒ jiào…), which takes the full name and needs no verb for "is". Chinese rarely uses a copula when introducing a name, and that is the single most common thing non-speakers get wrong in the first sentence.</p>
"""),
        section("The twenty most common surnames", """
<p>Ranked by how often the surname is carried today. The full list — a hundred and nine, with the reading and the character gloss for each — is on the <a href="{{ROOT}}chinese-last-names/">Chinese last names</a> page.</p>
""" + top_surnames_html(20), wide=True ),
        section("Where the meaning comes from", """
<p>Two layers, and it is worth keeping them apart.</p>
<p><strong>The character's own gloss.</strong> 浩 is "vast", 然 is "so, thus" — a dictionary meaning that exists before any name does. The lists on this site carry that gloss, because it is the part you can check.</p>
<p><strong>The combination.</strong> 浩然 as a pair reads "vast and upright", which is a claim about a person rather than a translation of two characters. That layer is convention: Chinese readers will reach for the same association, but it is not in the dictionary.</p>
<p>What is <em>not</em> a source of meaning: the sound alone. A name that means something admirable and sounds like something unfortunate is not a good name, which is the check most name lists skip. <a href="{{ROOT}}chinese-boy-names/">The boy list</a> and <a href="{{ROOT}}chinese-girl-names/">the girl list</a> both keep the gloss visible so you can make that judgement yourself.</p>
"""),
        section("What changes between the generations", """
<p>Chinese given names carry a birth year the way English names carry a class. 秀英, 桂兰 and 建国 read 1950s–70s; 静怡, 欣悦 and 子轩 read 1990s; 一诺, 梓涵 and 可欣 read 2010s. This is not a rule anyone wrote down — it is what a decade of parents happened to like at the same time.</p>
<p>For a fictional character the era is useful: a 28-year-old with a 1950s name is either from a very traditional family or the author did not check. For a real child it is a warning against taking the most popular name of the moment, because the popularity is visible decades later.</p>
"""),
        section("The three checks before you commit", """
<p>Every name has to survive all three, and they fail in different ways.</p>
<ul>
<li><strong>Sound.</strong> Read the surname and given name as one word. The unfortunate pairs are the ones that only appear when the characters run together — 史珍香 is the example every Chinese speaker already knows.</li>
<li><strong>Family.</strong> A 字辈 character fixed by the generation, an older sibling whose name sets a pattern, a name already used in the household. Ignoring these is the most common reason a name gets rejected after the fact.</li>
<li><strong>Use.</strong> A name for a person, a character in a novel and a brand are judged by different standards, and a name that passes one can fail the others.</li>
</ul>
<p>This site does not sell anything yet; if you want a review of one specific name against those three checks, <a href="{{ROOT}}pricing/">say so on the pricing page</a> and it goes into the queue.</p>
"""),
    ],
    "faq": [
        ("Is a Chinese name one word or three?", "Three characters, usually: one surname plus a two-character given name. Chinese writes them with no space, which is why a name looks like one long word in a list and like three separate characters in a dictionary."),
        ("Do Chinese people have middle names?", "No. A Chinese name is a surname plus a one- or two-character given name, and the given name is a single unit. 浩然 is one name, not two."),
        ("Why does the surname come first?", "Because Chinese writes the family before the individual — the opposite of the English convention, which is why 王浩然 becomes Haoran Wang when it is romanised. Both orders describe the same person."),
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
    ],
})

PAGES.append({
    "path": "/your-name-in-chinese/",
    "dir": "your-name-in-chinese",
    "title": "My Name in Chinese — Type It, Get Characters and Pinyin",
    "desc": ("Type your name and get the standard Chinese transliteration: characters, pinyin split into "
             "syllables, and a plain-English reading for 143 checked names, plus how to say each sound."),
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
<p>That is not a flaw. It is the only honest way to carry a name that has no Chinese meaning: you are writing the sound, so you pick the sound. And the form was fixed once, by convention, then reused by everyone with your name — which is why "what is my name in Chinese?" has an answer to look up rather than a choice to make.</p>
<p>Say it the way the syllables are divided: surname or given name in one breath, one beat per character, no stress on any of them.</p>
""" + translit_grid(TRANSLIT) ),
        section("How to pronounce a Chinese name", """
<p><strong>Chinese name pronunciation</strong> comes down to two things English does not have: a tone inside every syllable, and a syllable boundary in a place you would not guess. That is why the pinyin above is divided — <strong>Mài-kè-ěr</strong>, not <em>Màikè'ěr</em> — and why the reading sits beside it.</p>
<p>Chinese has no stress and no consonant cluster at the end of a syllable: each character is one syllable, given roughly equal time, and the movement happens inside it.</p>
<p><strong>Tone is pitch, not emphasis.</strong> The mark on the vowel is one of four: mā (high and flat), má (rising), mǎ (dips, then rises), mà (falls). 迈 is mài, fourth tone — a short, decided fall, close to a curt "my!". A wrong tone still leaves the name recognisable; a wrong syllable boundary does not.</p>
<p>Four letters carry most of the confusion. <strong>x</strong> is "sh" with the lips spread, <strong>q</strong> is "ch", <strong>j</strong> is "j", and <strong>zh / ch / sh</strong> are those same sounds with the tongue curled further back. After z, c and s the letter i is not "ee" at all — it is the flat "uh" of Sī 斯.</p>
<p>The rest of the inventory, with a name it appears in:</p>
""" + pinyin_sounds_html(), wide=True ),
        section("Why it looks strange to a Chinese speaker", """
<p>Because transliteration draws on a small set of characters that are almost never used in real names. 迈, 尔, 姆, 斯, 特, 弗 appear constantly in foreign names and hardly ever in a Chinese one. A Chinese reader sees 迈克尔 and immediately knows the bearer is foreign — the same way an English reader sees "Zhang Wei" and knows the bearer is not.</p>
<p>Compare a name built for a person: 浩 (vast), 静 (still), 毅 (resolute), 欣 (glad). Those characters carry meaning, they are common in names, and they are chosen by families. A transliteration is chosen by convention, once, and then reused by everyone with your name.</p>
"""),
        section("Transliteration or a real Chinese name — pick one", """
<p>These are different decisions and most guides blur them.</p>
<ul>
<li><strong>A transliteration</strong> is for documents: a visa, a residence permit, a company registration, a signature on a Chinese contract. It is stable, official-ish, and carries no meaning. You do not choose it so much as adopt the standard one.</li>
<li><strong>A Chinese name</strong> is for living under: colleagues, friends, a name you introduce yourself with. It has a surname, characters with meanings, and it is judged by the same tests as any Chinese name — sound, family, use.</li>
</ul>
<p>Many people end up with both, and they are not translations of each other. If you want the second one, this site's <a href="{{ROOT}}">Chinese name generator</a> builds one from the surname and given-name library, and <a href="{{ROOT}}chinese-names/">the Chinese names guide</a> explains what the characters are doing.</p>
"""),
        section("How your name will actually be shortened", """
<p>Chinese speakers clip foreign names in speech, usually to the first two characters. 迈克尔 becomes 迈克 (Mike), 克里斯托弗 becomes 克里斯 (Chris), 亚历山大 becomes 亚历 (Alex). This is not laziness — three-character transliterations are long by Chinese standards, where a full name is three characters including the surname.</p>
<p>So the form that gets used at work is usually not the form on your passport. Worth knowing before you print either one: pick the short form deliberately rather than discovering it.</p>
"""),
        section("Where the standard form matters", """
<p>For anything official, consistency beats elegance. One spelling across the visa, the bank account, the lease and the delivery slip saves a queue at the counter, and Chinese clerks match names by characters, not by sound.</p>
<p>Two practical notes. Mainland Mandarin and Cantonese transliterations differ — Michael is 迈克尔 in Mandarin and 米高 in Hong Kong usage — so a name chosen in one place may not match a document issued in the other. And some well-known names use an older convention rather than a closer phonetic match: John is 约翰, not something that sounds more like "John", because the form was fixed long ago and everyone knows it.</p>
"""),
    ],
    "faq": [
        ("What is my name in Chinese?", "It is the standard transliteration of your name — 迈克尔 for Michael, 史密斯 for Smith — and it is in the table above if it is one of the 143 checked forms. The question gets asked three ways (what is my name in Chinese, what is my Chinese name, what is your name in Chinese) and has one answer. It is not a Chinese name: it carries the sound of your name and no meaning, which is exactly what it is for."),
        ("How do I say “my name is…” in Chinese?", "我叫 (wǒ jiào) plus your name: 我叫迈克尔 is “my name is Michael”, literally “I am called”. 我 is “I”, 叫 is “to be called”, and the name follows with no article. The polite written form introduces the surname instead — 免贵姓 plus the surname — but for a first meeting 我叫 is what people say."),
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
    "title": "How to Check a Chinese Name — The Three Tests",
    "desc": ("Before you commit to a Chinese name: does it sound like something else, does it fit the family, "
             "does it suit the use. The three checks, how to run them yourself, and what they cannot tell you."),
    "h1": "How to check a Chinese name",
    "lead": ("Most bad Chinese names fail the same three tests, and all three can be run before anything is "
             "written down. Two of them you can do yourself; the third needs a native ear."),
    "mode": "none",
    "modecfg": {"mode": "none"},
    "tool": "",
    "sections": [
        section("Test one: say it out loud, surname first", """
<p>Chinese names fail on sound more than on meaning. Read the surname and given name as one word — not as two words with a pause — because that is how they are spoken.</p>
<p>The example every Chinese speaker already knows is <strong>史珍香</strong> (Shǐ Zhēnxiāng): three perfectly respectable characters that, run together, sound like 屎真香. Nobody chose it on purpose. It is the classic proof that checking characters one at a time does not work.</p>
<p>The procedure takes a minute. Write the name in tone-marked pinyin. Say it three times at conversation speed. Then ask a Chinese speaker whether it resembles an everyday word. If it does, change one character — usually the second — and repeat. Tone matters: the same syllable at a different tone is a different word, so a name that is safe in one tone can be unfortunate in another.</p>
"""),
        section("Test two: does it fit the family", """
<p>A name is not chosen in isolation. Four things have to be checked, and none of them are visible in a name list.</p>
<ul>
<li><strong>字辈</strong> — the generational character fixed by the father's line. If your family uses one, a name without it reads as a break with the family, however good the characters are.</li>
<li><strong>Siblings</strong> — a pattern already set by an older child. Two children with unrelated naming styles read as two separate decisions.</li>
<li><strong>Characters already in use</strong> — a cousin, an uncle, a grandfather. Reusing a senior relative's character is the most common reason a name is rejected after the fact.</li>
<li><strong>Taboo characters</strong> — a character in an ancestor's name is avoided in many families, even today.</li>
</ul>
"""),
        section("Test three: does it fit the use", """
<p>The same name is judged differently depending on what it is for, and a name that passes one test can fail another.</p>
<p><strong>A person</strong> needs a name that survives being said by a teacher, a boss and a landlord — which usually means nothing too literary and nothing too clever. <strong>A character in a novel</strong> can carry a meaning on the nose, because the reader is meant to notice it. <strong>A brand</strong> needs the opposite of a personal name: short, easy to say, and checked for unfortunate readings in the languages your customers speak, not just in Mandarin.</p>
"""),
        section("A checklist you can run in ten minutes", """
<ul>
<li>Write the full name in characters and in tone-marked pinyin.</li>
<li>Say it aloud three times, surname joined to given name, at normal speed.</li>
<li>Ask a Chinese speaker: "does this sound like any everyday word?" — an open question, not "is this OK?".</li>
<li>Check the 字辈 with the family, and search the family for the characters you plan to use.</li>
<li>Say what the name is for: a person, a character, a brand. Judge it against that, not against a generic standard.</li>
<li>Write the name on something small — a name card, a form — and look at it again the next day. Names that fail usually fail on the second look, not the first.</li>
</ul>
"""),
        section("What these tests cannot tell you", """
<p>Three limits, stated plainly, because every guide that skips them is selling something.</p>
<p><strong>Dialect.</strong> The sound test above is a Mandarin test. A name that is clean in Beijing can be a joke in Guangzhou or Xiamen, where Cantonese, Hokkien and Hakka have different homophones. If your family speaks one of those, the check has to be run in that language too — and that needs a speaker of it, not a dictionary.</p>
<p><strong>Era.</strong> A name reads as a birth year. 建国 reads 1960s; 梓涵 reads 2010s. Whether that matters depends on whether you want the name to sound current, and no rule decides it for you.</p>
<p><strong>Two characters chosen separately.</strong> A pair can pass every individual check and still not read as a name, because names are recognised as units. That judgement is the one thing that genuinely needs a person who has heard thousands of them.</p>
"""),
        section("If you want someone to run them for you", """
<p>This site does not sell a checker, and there is no automatic one here — an automatic homophone check would need every dialect and would still miss the pair-reading that matters most. What is planned is a review: one name, checked against these three tests by a person, with the dialect limits stated rather than hidden.</p>
""" + interest_box("name-review"), wide=True ),
    ],
    "faq": [
        ("Can I check a Chinese name myself?", "Two of the three tests, yes — family fit and use. The sound test needs a native speaker, because homophones depend on tone and dialect, and no written rule covers both."),
        ("What is the most common mistake?", "Choosing characters one at a time and never reading the whole name aloud. 史珍香 is the famous example: three good characters, one unfortunate word."),
        ("Should I use 五行 or 五格 (name numerology)?", "This page does not. Those systems are widely used in Chinese naming practice, but they are not evidence about how a name sounds or reads, and this site only makes claims it can check. If a family wants them, that is a family decision, not a correction."),
        ("Why can't a tool check the sound?", "Because the failure mode is a pun in a specific dialect at a specific tone, and the set of dialects is large. A tool would either check Mandarin only and overstate its coverage, or miss the puns that matter."),
        ("Is a name that sounds fine in Mandarin safe everywhere?", "No. Cantonese, Hokkien and Hakka have different homophones. A name clean in Beijing can be a joke in Guangzhou — the check has to happen in the language the family actually speaks."),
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
    "desc": ("How a Japanese name works: surname then given name, why the reading cannot be guessed from the "
             "kanji, the twenty most common surnames, and where the full lists are."),
    "h1": "Japanese names and meanings",
    "lead": ("Two characters for the surname, one or two for the given name, and a reading that the "
             "characters do not tell you. Once those three facts are clear, every list on this site reads differently."),
    "mode": "none",
    "modecfg": {"mode": "none"},
    "tool": "",
    "sections": [
        section("The shape of a Japanese name", """
<p>Surname first, given name second: <strong>佐藤 蓮</strong> is Sato (surname) and Ren (given name). Written in English the order flips — <em>Ren Sato</em> — which is why the same person looks like two different names depending on the document. There is no middle name, and the two parts are usually separated by a space in romanisation and by nothing at all in Japanese.</p>
<p>Two characters per surname is the norm (佐藤, 鈴木, 高橋) and one or two for the given name. That means a full Japanese name is typically four characters, and reading a Japanese document is mostly a matter of knowing where the surname stops — which is not always obvious, because some surnames are one character and some are three.</p>
"""),
        section("Surnames and given names are different problems", """
<p>They behave differently, and mixing them up is the most common mistake in lists like this one.</p>
<ul>
<li><strong>Surnames</strong> are fixed by the family, comparatively few in number, and heavily concentrated: a small set covers most of the population. Their meanings are geography and occupation — 田 rice field, 山 mountain, 川 river, 木 tree.</li>
<li><strong>Given names</strong> are chosen, unlimited in combination, and carry the meaning a family wanted. Their readings are the hard part, because names use <em>nanori</em> — readings that exist only in names.</li>
</ul>
<p>So a name generator that invents a surname is doing something different from one that invents a given name. The <a href="{{ROOT}}japanese-last-names/">surname list</a> is a closed set with meanings; the <a href="{{ROOT}}japanese-girl-names/">girl</a> and <a href="{{ROOT}}japanese-boy-names/">boy</a> name pages are the open side.</p>
"""),
        section("The twenty most common surnames", """
<p>In frequency order. The full list — a hundred and fifteen, with romaji and the gloss of each character — is on the <a href="{{ROOT}}japanese-last-names/">Japanese last names</a> page.</p>
""" + top_surnames_ja_html(20), wide=True ),
        section("The reading is not in the characters", """
<p>This is the fact that breaks every foreign approximation of Japanese naming. <strong>陽菜</strong> is usually read Hina — sun and greens — but the same characters can be Haruna, and neither reading is derivable from the kanji. <strong>東海林</strong> is read Shoji. <strong>一</strong> can be Hajime, Ichi or Kazu.</p>
<p>Japanese naming uses <em>nanori</em>: readings that were coined for names and never appear in ordinary vocabulary. A dictionary tells you the character's everyday reading and is therefore wrong about the name roughly half the time. This is why every name on this site is printed with its reading next to it, and why a list of kanji alone is unusable.</p>
"""),
        section("What changes by generation", """
<p>Given names date their bearer, and the pattern is audible.</p>
<p><strong>Women:</strong> names ending in <em>-ko</em> (幸子, 京子, 恵子) belong to the pre-1980s; the 1980s–2000s dropped the ending for two-character names (美咲, 由美); the 2010s onward favour nature and light (陽菜, 結衣, 凛). <strong>Men:</strong> 一郎 and 太郎 are the numbered-son generation; 大輔, 健太 and 翔太 are the 1980s–2000s; 陽翔, 悠人, 颯太 and single-character names like 樹 or 湊 are current.</p>
<p>For a character this is a shortcut to age. A 25-year-old called 幸子 needs an explanation; so does a 60-year-old called 陽翔.</p>
"""),
        section("Gender-neutral names", """
<p>The list is short but real: 光 (Hikaru), 薫 (Kaoru), 樹 (Itsuki), 空 (Sora), 湊 (Minato), 蒼 (Ao), 誠 (Makoto), 春 (Haru), 葵 (Aoi). All are carried by both men and women, and none of them reads as a compromise — which is not true of most gendered names pushed into the middle.</p>
<p>Note that neutrality lives in the <em>reading</em> as much as the characters. 光 is neutral as Hikaru; the same character read Hikari leans feminine in modern use.</p>
"""),
        section("Two tests before you commit", """
<p><strong>Can it be read?</strong> Hand the name to a Japanese speaker without a reading written next to it. If they hesitate, the name costs its bearer a lifetime of corrections. This is the single most useful test, and it cannot be run by a non-speaker.</p>
<p><strong>Can it be written?</strong> All the kanji used here are in common use, so a form will accept them. The inventive names of the 2000s sometimes cannot be typed at all — a real problem when the child reaches a bank counter.</p>
"""),
    ],
    "faq": [
        ("Is it surname first or given name first?", "Surname first in Japanese and on Japanese forms; given name first when the name is romanised into English. Ren Sato and 佐藤 蓮 are the same person."),
        ("Why can't I guess the reading?", "Because Japanese names use nanori — readings coined for names that never appear in ordinary vocabulary. 陽菜 is usually Hina, 東海林 is Shoji, and no rule takes you from the characters to the reading."),
        ("Do Japanese people have middle names?", "No. A Japanese name is a surname plus a given name, and a middle name only appears when someone takes a foreign name or a baptismal name, in which case it is usually written in katakana."),
        ("Are there gender-neutral Japanese names?", "Yes, a small set: 光 Hikaru, 薫 Kaoru, 樹 Itsuki, 空 Sora, 湊 Minato, 蒼 Ao, 誠 Makoto, 春 Haru, 葵 Aoi. The reading matters as much as the characters."),
        ("How many Japanese surnames are there?", "Over a hundred thousand are recorded, but a small set dominates daily life: the hundred or so most common surnames cover the majority of the population. This site carries 115 of them with meanings."),
    ],
    "related": [
        ("Japanese last names", "115 surnames in frequency order", "/japanese-last-names/"),
        ("Japanese girl names", "Given names with readings and meanings", "/japanese-girl-names/"),
        ("Japanese boy names", "Given names with readings and meanings", "/japanese-boy-names/"),
        ("Japanese name generator", "A full name with kanji and reading", "/japanese-name-generator/"),
        ("Your name in Japanese", "Katakana for a name that is not Japanese", "/japanese-name-converter/"),
    ],
})

PAGES.append({
    "path": "/japanese-girl-names/",
    "dir": "japanese-girl-names",
    "title": "Japanese Girl Names — 165 Names With Kanji, Reading and Meaning",
    "desc": ("Japanese girl names with the kanji, the reading people actually use, and what the characters "
             "mean — sorted by the era each one reads as, from classic -ko names to 2020s favourites."),
    "h1": "Japanese girl names",
    "lead": ("Every name here is one people carry: the kanji, the reading actually used, and what the "
             "characters say. The era tag matters more than the meaning — a girl's name dates its bearer."),
    "mode": "list",
    "modecfg": {"mode": "list", "source": "jp-given", "gender": "female"},
    "tool": tool_list("jp-given", "female"),
    "sections": [
        section("What a Japanese girl's name is made of", """
<p>One or two kanji, rarely more, with a reading that is not derivable from the characters alone. <strong>陽菜</strong> is usually Hina — sun plus greens — and nothing about the characters tells you that. Japanese given names use <em>nanori</em>, readings that exist only in names, and the same pair of characters can belong to several different names.</p>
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
<p><strong>The reading is guessed.</strong> 陽菜 can be Hina or Haruna; 心 is Kokoro but also Shin. Ask the family, or check the intended reading against common usage — a name whose reading nobody gets right on the first attempt costs the child a lifetime of corrections.</p>
<p><strong>The sound collides.</strong> Japanese has few syllables, so homophones are dense. A name that means something lovely can sound like an ordinary word; the check is the same one you would do in any language — say the whole name, first and last, at speed.</p>
<p><strong>The kanji are too clever.</strong> The <em>kirakira</em> names of the 2000s pushed readings far from the characters (地球 read as "Earth", 光宙 as Pikachu). Some are now legal adults who go by a nickname. If the aim is a name rather than a statement, the characters should agree with the reading.</p>
"""),
        section("Choosing one", """
<p>Start from the sound, then check the characters, then check the era you are landing in. If the name reads as a decade you did not intend, that is not a mistake — it is a choice you should make on purpose, especially for a character whose age the reader is meant to infer.</p>
<p>For a real child, the practical test is simple: can a teacher read it from the register on the first day, and can a clerk write it without asking twice? Both are answered by the reading, not by the meaning.</p>
"""),
    ],
    "faq": [
        ("Are these real Japanese names?", "Yes. Each entry is a name people carry, with the kanji and the reading actually used. The combination of a real surname with one of them is plausible rather than a registered person's exact name."),
        ("Why do so many end in -ko?", "子 (ko) means child and was the default ending for girls' names from the Meiji period through the 1970s. It fell out of fashion in the 1980s and now reads as an older generation."),
        ("Can the same kanji have different readings?", "Constantly. 陽菜 is Hina or Haruna; 心 is Kokoro or Shin. Name readings (nanori) are not predictable from the characters, which is why the reading is printed next to every name here."),
        ("What is a kirakira name?", "A name whose reading is pushed far from what the characters say — the 2000s fashion for uniqueness. Some are striking, many cause the bearer a lifetime of explanations. This list keeps readings close to the characters."),
        ("Can I use one of these for a character in a novel?", "Yes. They are ordinary names, not trademarked characters. If the character is Japanese, pair it with a real surname — mixing a given name with an invented surname reads as a mistake."),
    ],
    "related": [
        ("Japanese boy names", "The other half of the same library", "/japanese-boy-names/"),
        ("Japanese last names", "115 surnames with romaji and meaning", "/japanese-last-names/"),
        ("Japanese name generator", "Roll a full name with kanji", "/japanese-name-generator/"),
        ("Your name in Japanese", "Katakana spelling of a foreign name", "/japanese-name-converter/"),
    ],
})

PAGES.append({
    "path": "/japanese-boy-names/",
    "dir": "japanese-boy-names",
    "title": "Japanese Boy Names — 166 Male and Masculine Names With Kanji",
    "desc": ("Masculine Japanese names and male given names with kanji, the reading people actually use and "
             "the meaning of each character — from -ro and -ta classics to the 2010s 陽翔, 悠人 and 颯太 generation."),
    "h1": "Japanese boy names — male and masculine names",
    "lead": ("Masculine Japanese names, male given names, boys' names: the same list, and the same problem — "
             "kanji you can read but cannot pronounce, and endings that date the bearer."),
    "mode": "list",
    "modecfg": {"mode": "list", "source": "jp-given", "gender": "male"},
    "tool": tool_list("jp-given", "male"),
    "sections": [
        section("What a Japanese boy's name is made of", """
<p>Usually two kanji, sometimes one, with a reading that follows convention rather than the characters. <strong>陽翔</strong> is Haruto — sun plus soar — and the reading is a name reading, not a dictionary one. The character 翔 ("to soar") appears in a large share of modern boys' names for exactly that reason.</p>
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
<p>English searchers reach for three phrases — <em>masculine Japanese names</em>, <em>male Japanese names</em>, <em>Japanese boy names</em> — and Japanese has one word, 男名 (nanamei), for a male given name. Nothing in the grammar marks a name as male; the marking is in the characters a generation favours and in the endings below.</p>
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
<p>Two practical tests apply to every name on this page. <strong>Can a teacher read it from a register?</strong> If the reading is unusual, the child spends their school years correcting people. <strong>Can a clerk type it?</strong> Every kanji here is in common use (the 常用漢字 set plus standard name characters), so a form will accept it — which is not true of the more inventive names of the 2000s.</p>
"""),
    ],
    "faq": [
        ("Are these real Japanese names?", "Yes — real given names with the kanji and reading people use. Paired with a real surname they are plausible combinations, not the registered name of a specific person."),
        ("Why do so many end in -ta or -ro?", "郎 (ro, son) marked birth order in the 一郎 / 二郎 era; 太 (ta, great) took over in the 1980s and 1990s. Endings are the fastest way to date a Japanese name."),
        ("Is 陽翔 really Haruto?", "Yes. 陽 (sun) and 翔 (soar) are read Haru and To in names. Name readings (nanori) are not predictable from the characters, which is why every entry prints the reading."),
        ("Can a boy's name be one kanji?", "Yes, and it has become more common: 樹, 湊, 蒼, 駿, 純. Single-character names read as modern and slightly spare."),
        ("Can I use these for a character?", "Yes. Pair them with a real surname from the Japanese last names list; an invented surname next to a real given name is what makes a name look wrong to a Japanese reader."),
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
    "title": "Your Name in Japanese — Katakana Converter, 150 Checked Names",
    "desc": ("Type your name and get the katakana Japanese actually uses for it, from a checked list of "
             "150 names, with the five rules that decide the spelling and what the result is not."),
    "h1": "Your name in Japanese",
    "lead": ("Foreign names are written in katakana, and the spelling is not a translation — it is how the "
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
<p>Hand-checked spellings, not machine output — these are the forms Japanese actually uses. Anything outside this list goes through the rule engine above, which is labelled as approximate for a reason.</p>
""" + kana_grid(KANA) ),
        section("Why your name comes out longer", """
<p>Japanese has about a fifth of the distinct syllables English does, so sounds that English distinguishes simply do not exist. <strong>Smith</strong> is five katakana for five letters because every consonant needed a vowel attached. <strong>Strengths</strong> — one syllable in English — becomes something close to ストレングス, five syllables, and most Japanese speakers will still find it hard.</p>
<p>This is not a defect in the conversion. It is what happens when a language with closed syllables meets one without them, and it is why Japanese speakers often shorten foreign names in speech: <em>Michael</em> becomes マイケル in writing and マイク in the office.</p>
"""),
        section("If you actually live in Japan", """
<p>Then the katakana spelling stops being a curiosity and becomes paperwork. Your residence card carries your name in katakana (or in Latin letters, for some nationalities), bank forms ask for カタカナ, and delivery slips are printed with it. Getting the spelling consistent matters more than getting it elegant — one version across every document.</p>
<p>Some residents also register a 通称名, a Japanese-style alias used for everyday life. That is a different thing again: an alias has kanji and a meaning, and it is registered, not invented. This page does neither; it gives you the phonetic spelling that the forms are asking for.</p>
"""),
    ],
    "faq": [
        ("Is this my real name in Japanese?", "It is your name written in Japanese script, phonetically. A Japanese name would have kanji and a meaning; a katakana form has neither, which is exactly why it is used for foreign names."),
        ("Why does my name have a ー in it?", "That is a long vowel, and it usually comes from an English \"er\", \"ar\" or \"or\". Peter → ピーター. It marks length, not an extra letter."),
        ("Should I use katakana or kanji?", "Katakana for a foreign name, on every official form. Kanji would mean assigning your name characters that carry meanings you did not choose — a different and much bigger decision."),
        ("Why is L written as R?", "Japanese has one liquid consonant row (ラ リ ル レ ロ) used for both l and r. Laura and Raura would be identical in katakana; context, not spelling, tells them apart."),
        ("Can I trust the output for a name not in the list?", "Treat it as a draft. The rule engine follows the same five rules, but unusual clusters need a speaker's ear. The list above is the part that is checked."),
        ("Can I use this for a tattoo or a business name?", "Please have a native speaker read it first. Katakana names look simple and are easy to get subtly wrong, and a tattoo is not a thing you revise."),
    ],
    "related": [
        ("Japanese name generator", "A Japanese-style name with kanji and meaning", "/japanese-name-generator/"),
        ("Japanese last names", "115 surnames with romaji and meaning", "/japanese-last-names/"),
        ("Chinese names", "How the Chinese equivalent works", "/chinese-names/"),
        ("Elf names", "For characters rather than people", "/elf-names/"),
    ],
})

PAGES.append({
    "path": "/japanese-last-names/",
    "dir": "japanese-last-names",
    "title": "Japanese Last Names — 100+ Surnames With Romaji and Meaning",
    "desc": ("Japanese surnames with kanji, romaji and the meaning of the kanji elements, plus notes on "
             "readings, regional origins and the top ten most common names."),
    "h1": "Japanese last names",
    "lead": ("Japanese surnames with the kanji, the romaji an English speaker would search for, and what the "
             "kanji elements actually mean — searchable and filterable by first letter."),
    "mode": "list",
    "modecfg": {"mode": "list", "source": "jp-surnames"},
    "tool": tool_list("jp-surnames"),
    "sections": [
        section("The ten most common Japanese surnames", """
<p>Sato, Suzuki, Takahashi, Tanaka, Watanabe, Ito, Yamamoto, Nakamura, Kobayashi and Kato account for a striking share of the population — roughly one person in ten carries one of the first three. If you are naming a Japanese character and want them to read as unremarkable, pick from this group.</p>
<p>Most Japanese surnames are two kanji, and most of them were adopted in the Meiji era (1868–1912), when commoners were required to register a family name. That is why so many are transparently geographic: 山 mountain, 田 rice field, 川 river, 村 village, 本 base, 上 above, 下 below. 山田 is literally "mountain field".</p>
"""),
        section("Readings are not predictable", """
<p>The one rule that matters: <strong>the same kanji can be read several ways, and the reading is not derivable from the characters.</strong> 東 is Higashi or Azuma. 上 is Ue or Kami. 角 is Sumi or Kaku. Two different families can share the kanji and pronounce it differently.</p>
<p>This cuts both ways. When writing a name, the kanji is what identifies it; when speaking, the reading is what identifies it, and you cannot infer one from the other. That is why Japanese forms ask for both, and why name dictionaries list readings rather than translating characters.</p>
<p>The romaji here uses Hepburn without macrons — <em>Takahashi</em>, not <em>Takahasi</em> or <em>Takahas.hi</em> — because that is the form people type into a search box.</p>
"""),
        section("Regional flavour", """
<p>Many surnames mark a region. 千葉 (Chiba), 宮崎 (Miyazaki) and 石川 (Ishikawa) are prefecture names used as surnames. 藤 (wisteria) appears in dozens of names — Fujiwara, Fujita, Fujimoto, Sato, Ito, Kato, Ando, Endo — because the Fujiwara clan was politically dominant for centuries and its name spread through branches and loyal retainers.</p>
<p>The names at the bottom of the list — 星野 (star field), 月島 (moon island), 朝霧 (morning mist) — are real surnames but read as poetic, and a character with one of those is being characterised by it whether the author intended that or not.</p>
"""),
        section("Japanese family names — the same list, three names for it", """
<p>Family name, surname and last name describe the same thing here. Japanese has one word for it — <strong>姓</strong> (sei) in the modern sense, or 名字 (myōji) in ordinary use — and the English alternatives are historical accidents, not distinctions.</p>
<p>The confusion comes from the word "last": English learned to call it the last name because its own names put the family at the end, and Japanese does the opposite. A Japanese surname is the <em>first</em> thing written and the <em>last</em> thing said in a romanised form. Every entry on this page is all three at once.</p>
<p>One more usage note worth knowing: Japanese women often keep their own surname after marriage rather than adopting the husband's, and in many contexts the family surname is a legal matter rather than a social one. 姓 is the right word on a form; 名字 is what people say out loud.</p>
"""),
    ],
    "faq": [
        ("Are Japanese surnames written before or after the given name?",
         "In Japanese, the surname comes first: 佐藤 蓮 is Sato Ren — Sato is the family name. In English-language writing, Japanese names are usually reordered to given-name-first, Ren Sato, to match Western convention. Both conventions are in use, so the order in a document is worth checking."),
        ("Why do so many Japanese surnames mean places?",
         "Because most of them were created in a short window. When the Meiji government required every household to register a surname, people took names from where they lived — a mountain, a field, a village, a river mouth. Surnames that predate that period belong mostly to former samurai and noble families, like Fujiwara or Sugawara."),
        ("Is 'Sato' the same as 'Satoh' or 'Satou'?",
         "Same name, different romanization. 佐藤 is Satō with a long final vowel; it is written Sato, Satoh or Satou depending on the system and the family's own preference. For search and forms, Sato is the standard."),
        ("Can I pick any kanji to go with a surname?",
         "For a real name no — the kanji are fixed by the family. For a fictional character, the given name kanji are a choice, but they should form a real, readable name: Japanese given names have conventional character sets, and a random pair of kanji reads as a mistake to a native reader."),
    ],
    "related": [
        ("Japanese name generator", "Combine a surname with a given name", "/japanese-name-generator/"),
        ("Chinese surnames", "The Chinese surname list, same format", "/chinese-last-names/"),
        ("Elf names", "Fantasy names built from syllables", "/elf-names/"),
        ("Chinese name generator", "Start from the Chinese side", "/"),
    ],
})

ELF_TEXT = """
<p>Want names rolled on demand instead of reading a list? The <a href="{{ROOT}}elf-name-generator/">elf name generator</a> does that, filtered by family.</p>
<p>Looking for the December toy instead? Those are the <a href="{{ROOT}}elf-on-the-shelf-names/">Elf on the Shelf names</a> — a scout elf on a shelf, not a fantasy elf, and a completely separate list.</p>
<p>There is no registry of elf names, so anything claiming to be authoritative is inventing its own authority. What a usable elf-name tool needs instead is a consistent sound system: a small set of syllables, each with a meaning, combined by rule.</p>
<p>This library has four families — High, Wood, Dark and Sea — and each has its own syllables:</p><ul>
<li><strong>High elf:</strong> long vowels and luminous starts. <em>Ael</em> light, <em>Cael</em> sky, <em>Ith</em> silver, <em>Syl</em> moon.</li>
<li><strong>Wood elf:</strong> soft consonants and short vowels. <em>Fen</em> leaf, <em>Thal</em> green, <em>Nim</em> brook, <em>Mae</em> blossom.</li>
<li><strong>Dark elf:</strong> sibilants and clipped endings. <em>Vae</em> shadow, <em>Zin</em> thorn, <em>Mor</em> night, <em>Cyr</em> raven.</li>
<li><strong>Sea elf:</strong> water and tide. <em>Mar</em> tide, <em>Ond</em> wave, <em>Cor</em> coral, <em>Pel</em> deep water.</li>
</ul>
<p>Endings carry the second half of the meaning: <em>thil</em> of the stars, <em>dith</em> veil, <em>essa</em> blessing or pearl, <em>ond</em> deep root. So <em>Aelthil</em> reads as "light of the stars" — a name whose meaning can be explained, which is exactly what a player or a writer needs when someone asks.</p>
"""

PAGES.append({
    "path": "/elf-names/",
    "dir": "elf-names",
    "title": "Elf Names — Four Families of Elf Names With Meanings",
    "desc": ("Elf names built from a syllable system: High, Wood, Dark and Sea elf families, each with "
             "pronounceable names and the meaning of their parts explained."),
    "h1": "Elf names",
    "lead": ("Names built from four syllable families — High, Wood, Dark and Sea — so every name is "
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
         "Each family combines eighteen to twenty prefixes with fifteen to seventeen endings, which works out to about 1,160 distinct names across all four. The list above is a sample, not the whole set — and the inventory is the limit, so extending it is a matter of adding syllables, not adding a model."),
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
# 15 to 17 endings per family — so each page ships 100+ real names at build time
# instead of a spinner, and each one answers the setting questions that sit in
# the same search results (Skyrim, D&D, WoW) without pretending to be a wiki.

PAGES.append({
    "path": "/dark-elf-names/",
    "dir": "dark-elf-names",
    "title": "Dark Elf Names — 100+ Shadow, Thorn and Cinder Names",
    "desc": ("Dark elf names built from the shadow syllable set: shadow, thorn, cinder, raven and night, "
             "with clipped endings. A hundred names with meanings, plus what makes one read as dark."),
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
<p>The names on this page are original combinations from one syllable system — not from any of those settings, and not lifted from their characters. That is deliberate: a borrowed name arrives with its setting's lore attached, and you spend the rest of the campaign explaining why your elf is called that.</p>
"""),
        section("The two mistakes everyone makes", """
<p><strong>Apostrophe soup.</strong> Two apostrophes in one name is a genre joke at this point. One is a rhythm mark; three is a keyboard accident. These names use none, and they still read dark.</p>
<p><strong>Consonant pileups.</strong> A name that the reader stumbles over gets skimmed, and a skimmed name is a forgotten character. The syllable table avoids collisions on purpose — the generator drops doubled letters and inserts a bridge consonant between two vowels — so every name on this page is readable on the first attempt.</p>
"""),
        section("Picking one for a character", """
<p>Start from the role, not from the sound. <strong>An enforcer</strong> takes a clipped two-syllable name (<em>Zinryn</em>, <em>Kaeiss</em>) because it sounds like a decision. <strong>An exile or a scholar</strong> takes three syllables with a veil or a gloom on the end (<em>Moraedith</em>, <em>Naevelir</em>) because it sounds like someone who has been elsewhere a long time. <strong>A villain</strong> should not get the darkest name in the list — the reader has to be able to say it without flinching, or the threat reads as theatrical.</p>
"""),
    ],
    "faq": [
        ("Are these drow names?",
         "No. They are original combinations from a syllable system, not names from D&D, Skyrim, War of Warcraft or any published setting. Drow names have their own conventions (apostrophes, doubled consonants) and this page deliberately does not copy them."),
        ("Why are there no apostrophes?",
         "Because most readers trip on them and the genre uses more of them than it needs. The dark sound here comes from the syllable meanings and the clipped endings, not from punctuation."),
        ("Can I use these in a novel or a game?",
         "Yes. They are ordinary combinations of invented syllables, so nothing stops you — the same is true of the whole library. Nothing on this site is a trademark clearance, though: a name you build a brand around deserves its own search."),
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
    "desc": ("Wood elf names from the growable half of the syllable set: leaf, green, brook, fern, blossom "
             "and oak, with endings for grove, moss and root. A hundred names with meanings."),
    "h1": "Wood elf names",
    "lead": ("Wood elf names are short and botanical: <em>fen</em> leaf, <em>thal</em> green, <em>nim</em> "
             "brook, <em>sil</em> fern, with endings that mean grove, moss or deep root."),
    "mode": "elf-list",
    "modecfg": {"mode": "elf-list", "count": 100, "family": "wood"},
    "tool": tool_elf_list(),
    "sections": [
        section("What a wood elf name sounds like", """
<p>Soft consonants, short vowels, and an ending that lands on something growing. The openings in this family are almost all nouns you could point at outdoors — <em>Fen</em> leaf, <em>Thal</em> green, <em>Nim</em> brook, <em>Sil</em> fern, <em>Mae</em> blossom, <em>Dor</em> oak, <em>Wynn</em> meadow, <em>Las</em> mist — and the endings are the part of the plant you are looking at: <em>-del</em> leaf-shadow, <em>-eth</em> grove, <em>-im</em> moss, <em>-ara</em> thicket, <em>-ond</em> deep root.</p>
"""),
        section("Two syllables, and why that matters", """
<p>Wood elf names run two syllables where high elf names run three or more. That is the whole difference in register: a two-syllable name sounds like someone you could meet, and a three-syllable one sounds like someone with a title. <em>Nimdel</em> is a ranger. <em>Aelthilwen</em> is a ranger's queen.</p>
<p>It also makes the names easier to keep apart in a party or a chapter. If two wood elves in the same story both end in <em>-eth</em>, the reader will merge them by page four.</p>
"""),
        section("Where these names fit", """
<p>D&amp;D wood elves, Skyrim's Bosmer, and any setting where elves live close to the ground rather than in towers. The names here are original — built from the syllable table, not taken from a published setting — so they can be dropped into any world without dragging a licence or a backstory along.</p>
"""),
        section("The mistake that flattens this family", """
<p>Soft endings are the point, and soft endings everywhere make every name sound the same. If a roster of six wood elves all end in <em>-eth</em> and <em>-del</em>, they read as one character with six names. Mix in one hard consonant — <em>Dorrin</em>, <em>Thalk</em> — and the soft ones start working again.</p>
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
             "tower. A hundred names with meanings, plus the stress rule that keeps them sayable."),
    "h1": "High elf names",
    "lead": ("High elf names are the long ones: open vowels, luminous openings — <em>ael</em> light, "
             "<em>cael</em> sky, <em>ith</em> silver, <em>syl</em> moon — and endings for crown, whisper or tower."),
    "mode": "elf-list",
    "modecfg": {"mode": "elf-list", "count": 100, "family": "high"},
    "tool": tool_elf_list(),
    "sections": [
        section("What makes a name sound high", """
<p>Light and altitude, stated in the syllables rather than implied by them. <em>Ael</em> light, <em>Cael</em> sky, <em>El</em> star, <em>Ith</em> silver, <em>Vaen</em> dawn, <em>Syl</em> moon, <em>Ther</em> gold, <em>Lyr</em> song — then an ending that closes with authority: <em>-ria</em> crown, <em>-ndor</em> high tower, <em>-wen</em> whisper, <em>-ien</em> ancient.</p>
<p>Nothing in that list is harsh. There is no <em>k</em>, no <em>x</em>, no clipped final consonant, which is exactly why the family reads as carved rather than grown — the sound never has to stop abruptly.</p>
"""),
        section("Three syllables and the stress rule", """
<p>High elf names here run three syllables or more, and the stress falls on the second: ael-THI-len, cae-LY-ria, ith-VAEN-or. Say them with the stress on the first syllable and they collapse into generic fantasy; put it late and they sound like a spell being cast.</p>
<p>The same rule is why the names in this family get long without becoming unreadable — the vowels are open and the bridge consonant between two vowels is fixed, so there is always something to hold on to.</p>
"""),
        section("Where these names fit", """
<p>D&amp;D high elves, Skyrim's Altmer, and any setting where the elves are older, richer and colder than the people around them. These names are original combinations rather than Tolkien's Elvish or a setting's canon, which means no lore arrives with them and no explanation is owed.</p>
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
             "stars, radiance and tide. A hundred names with meanings, and why they are not dark elf names."),
    "h1": "Night elf names",
    "lead": ("Night elf names are the moonlit half of the syllable set: night, moon, silver and dusk openings, "
             "closed with endings for stars, radiance or tide. Not the same tradition as dark elves — that is the "
             "point of the page."),
    "mode": "elf-list",
    "modecfg": {"mode": "elf-list", "count": 100, "source": "night"},
    "tool": tool_elf_night(),
    "sections": [
        section("What makes a name read as night elf", """
<p>Two things, and they pull in opposite directions on purpose. The <strong>opening</strong> is cold or nocturnal — <em>Mor</em> night, <em>Vae</em> shadow, <em>Nae</em> void, <em>Xan</em> dusk, <em>Syl</em> moon, <em>Ith</em> silver, <em>El</em> star — and the <strong>ending</strong> is luminous: <em>-thil</em> of the stars, <em>-ria</em> crown, <em>-ael</em> radiance, <em>-essa</em> blessing, or, from the sea set, <em>-yll</em> tide and <em>-ena</em> foam.</p>
<p>That combination is the whole trick. A name that ends on ash or silence is dark elf; a name that ends on stars or radiance while opening in the dark is night elf. <em>Mordith</em> is a veil over the night. <em>Morthil</em> is the stars through it.</p>
"""),
        section("Night elf is not dark elf", """
<p>The two get mixed constantly and they should not be. Dark elves in most settings are subterranean and severe — D&amp;D's drow, Skyrim's Dunmer — and their names are clipped and hard. Night elves are moon-and-forest creatures whose names are long and luminous even when the meaning is shadow.</p>
<p>Practically: if a name sounds like a warning, it is dark elf. If it sounds like a prayer said outdoors at midnight, it is night elf. The syllable table makes the difference explicit, and the two pages on this site share no names — the night list draws its openings from the dark set and its endings from the high and sea sets, so the result belongs to neither.</p>
"""),
        section("Where these names fit", """
<p>Night elves are most familiar from Warcraft, where the kaldorei convention pairs a nature word with a long, soft ending — the shape of Malfurion, Tyrande or Illidan without any of their letters. Those are Blizzard's characters; the names on this page are original combinations of invented syllables, built to sit in the same register without borrowing from a setting.</p>
<p>They also work outside it: any world where elves are nocturnal, druidic, or bound to a moon rather than a throne. If the setting has a moon cult, a night list reads more native than the high elf one.</p>
"""),
        section("Picking one for a character", """
<p>Start from what the character does at night. <strong>A sentinel or ranger</strong> takes a short two-syllable name ending in a tide or foam sound — it carries across a dark forest when shouted. <strong>A druid or priestess</strong> takes the long ending, stars or radiance, because the name is spoken in ritual and should sound like it. <strong>An exile</strong> takes a void or dusk opening with a luminous ending: the contrast does the work, and the reader hears the fall without being told about it.</p>
"""),
    ],
    "faq": [
        ("Are these night elf names from Warcraft?", "No. They are original combinations from a syllable system that pairs nocturnal openings with luminous endings. Warcraft's kaldorei names have their own sound and are Blizzard's — this page borrows the register, not the names."),
        ("What is the difference between night elf and dark elf names?", "The ending decides it. Dark elf names close on ash, silence or a blade; night elf names close on stars, radiance or tide even when they open in darkness. The two lists here share no names."),
        ("Can I use these in a novel or a game?", "Yes — they are ordinary combinations of invented syllables. Nothing here is a trademark clearance, and a name you build a brand around deserves its own search."),
        ("Why do night elf names sound longer?", "Because the endings are luminous and vowel-heavy, and the bridge consonant rule keeps them pronounceable. Two syllables is the minimum; three is where they start to sound like a tradition rather than a label."),
        ("Do night elves have surnames?", "In most settings they use a house or lineage name, often a second syllable pair. This library generates given names; a surname can be built the same way from another pair."),
    ],
    "related": [
        ("Elf names", "All four families in one list", "/elf-names/"),
        ("Dark elf names", "Shadow, thorn and ash — the colder cousin", "/dark-elf-names/"),
        ("High elf names", "Luminous, three syllables", "/high-elf-names/"),
        ("Elf name generator", "Roll a new batch by family", "/elf-name-generator/"),
    ],
})

PAGES.append({
    "path": "/elf-on-the-shelf-names/",
    "dir": "elf-on-the-shelf-names",
    "title": "Elf on the Shelf Names — 150+ Ideas for Your Christmas Elf",
    "desc": ("150+ Elf on the Shelf names for the Christmas scout elf, each with where the name comes from and "
             "the sort of mischief it suits — boy, girl and either-way, plus how to pick one a child can shout."),
    "h1": "Elf on the Shelf names",
    "lead": ("The doll arrives on the first of December and needs a name by breakfast. This is the Christmas "
             "toy — the scout elf that moves at night — not a fantasy elf, and the names below are the ones "
             "households actually use, each tagged with the sort of elf it fits."),
    "mode": "list",
    "modecfg": {"mode": "list", "source": "shelf"},
    "tool": tool_shelf_list(),
    "sections": [
        section("How to pick one in thirty seconds", """
<p>Three tests, in this order.</p>
<ul>
<li><strong>Can a five-year-old shout it across a room?</strong> Two syllables beats three. <em>Buddy</em> and <em>Pip</em> survive the school run; <em>Clementine</em> does not, and the child will shorten it anyway.</li>
<li><strong>Will you still like saying it on the twenty-third?</strong> The elf gets named once and discussed daily for three weeks. Anything you would not say forty times is the wrong name.</li>
<li><strong>Does it match what the elf actually does?</strong> This is the part that makes the name stick. A tidy elf called <em>Pickles</em> is a running argument; a destructive one called <em>Pickles</em> is a punchline.</li>
</ul>
"""),
        section("Match the name to the mischief", """
<p>Every note in the list above is about behaviour, because that is what a name is for here. Some patterns:</p>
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
<li><strong>Ordinary objects, used deliberately.</strong> Pickles, Biscuit, Pudding, Mittens, Noodle, Pixel, Biscuit-grade silliness. This is where a child's sense of humour actually lives — and where an adult's patience runs out fastest.</li>
</ul>
<p>The origin line under each name is the real answer to "what does it mean". Most are word origins rather than meanings: Holly is the plant, Buddy is an old word for a brother, Noelle is a birth. None of them carry the family meaning a Chinese or Japanese name does, which is exactly why the notes on behaviour sit beside them.</p>
"""),
        section("Names that backfire", """<p><strong>The joke name.</strong> <em>Elfis</em> is funny on day one and a chore by day ten, and the child will not let you retire it. If you want the joke, put it in the surname and give the elf an ordinary first name.</p>
<p><strong>A family member's name.</strong> Naming the elf after a sibling turns it into a comparison machine. The elf should be a character, not a stand-in.</p>
<p><strong>Anything you cannot spell.</strong> You will write it on a card, on a note from the elf, and in a group chat. Twice a week.</p>
"""),
        section("What the tradition actually is", """
<p>The doll and the book arrived together in 2005: a scout elf who watches during the day, flies back to report, and lands somewhere new each morning. The one rule that matters is that it cannot be touched, which is the rule that makes the whole thing work — the elf has to move on its own for the story to hold.</p>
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
         "Yes — the book and doll are from CCA and B, LLC. This page is an independent list of names families use, not an official one, and it is not affiliated with them."),
        ("What if my child picks a name I cannot stand?",
         "Say yes. The elf lasts three weeks and the child remembers being allowed to choose. You can steer the shortlist by reading two or three options out loud rather than the whole list."),
        ("Do the names have to be Christmassy?",
         "No. Half the list is ordinary human names — <em>Kevin</em>, <em>Pete</em>, <em>Suzy</em> — and those often age better than a pun, because the joke in the house becomes the elf rather than the name."),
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
        note="Roll again as many times as you like — the names come from a local syllable library, not a model call."
    ),
    "sections": [
        section("How to use it without producing a joke name", """
<p>An elf name generator has one failure mode: names that are technically grammatical but sound like a sneeze. Three habits prevent it.</p>
<ol>
<li><strong>Choose the family first.</strong> One family per character, or per faction. Mixing High and Dark in one culture reads as inconsistency, not variety.</li>
<li><strong>Say it out loud before you write it down.</strong> If you stumble, delete it. A name readers cannot pronounce is a name they skip over.</li>
<li><strong>Keep the endings apart across a cast.</strong> If your protagonist is Aelthil, do not name the antagonist Vaelthil — the two will blur, and readers will lose track of who is who.</li>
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
<p>The same engine is useful for any non-human culture that needs a consistent sound: dwarves if you favour the ground and growth syllables with shorter joins, sea peoples from the water set, and fae or spirits from the light set with three syllables instead of two.</p>
<p>The rule that makes it work is the same in every case — a small syllable inventory, used consistently. A culture whose names draw on fifty unrelated sounds does not sound like a culture; it sounds like a list.</p>
""" ),
    ],
    "faq": [
        ("Is the generator deterministic?",
         "No. Each roll draws independently, so you will get different names. If you want the same name again, copy it — there is no seed to reproduce the batch."),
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
             "romaji — so the name is usable in a story, a form, or a conversation."),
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
<p>What a <strong>Japanese name generator</strong> cannot do is invent kanji combinations and call them names. Japanese given names use <em>nanori</em> — readings that exist only in names — so a pair of pretty characters with an invented reading produces something no native reader recognises. The library here is curated for that reason, and the generator only draws from it.</p>
<p>If you came for a different job, three of them live next door: <a href="{{ROOT}}japanese-name-converter/">turn your own name into katakana</a>, <a href="{{ROOT}}japanese-last-names/">read the surname list</a>, or <a href="{{ROOT}}japanese-names/">start with how a Japanese name is built</a>.</p>
"""),
    ],
    "faq": [
        ("Is this a real Japanese name?",
         "The surname is real and common, and the given name is one people carry. It is a plausible combination rather than a registered name for a specific person — there is no claim that anyone on earth has exactly this name plus this spelling."),
        ("What does this Japanese name generator actually do?",
         "It draws a real surname from a list of 115 ranked by frequency, draws a given name from the male, female or combined pool, and shows the result in kanji with Hepburn romaji and the meaning of the given-name characters. It does not invent kanji or meanings."),
        ("Is there a Japanese name maker or converter as well?",
         "Those are the same job seen from two angles. A generator builds a Japanese name from the library, which is this page. A converter spells a name you already have — a foreign one — in katakana, and that is the separately linked page."),
        ("Why is the given name sometimes one kanji and sometimes two?",
         "Both are normal. Two-kanji given names (陽翔, 美咲) are common and read as modern; one-kanji names (蓮, 誠, 翼) are equally real and often read as slightly more classical or more assertive."),
        ("Can the surname and given name I get be combined differently?",
         "Yes, if it is your character. The surname is fixed by the family, but the given name kanji are a free choice — as long as the pairing forms a name a native reader recognises. Random kanji pairs read as a mistake."),
        ("How do I write a Japanese name in English?",
         "Given name first, surname second — Ren Sato — unless the document is a Japanese form or an official record, which keeps the surname first. Do not hyphenate, and do not abbreviate the given name to an initial."),
    ],
    "related": [
        ("Japanese names", "How the surname and given name fit together", "/japanese-names/"),
        ("Japanese last names", "115 surnames in frequency order", "/japanese-last-names/"),
        ("Japanese girl names", "Given names with readings and meanings", "/japanese-girl-names/"),
        ("Japanese boy names", "Male and masculine given names", "/japanese-boy-names/"),
        ("Your name in Japanese", "Katakana spelling of your own name", "/japanese-name-converter/"),
    ],
})


# ---------------------------------------------------------------- pricing

PRICING_INTRO = """
<p>Nothing here is for sale. The generators are free and stay free; the rest of this page is a list of things people keep asking for, and each one gets built when enough people ask. Leave an address against the one you want and you will hear when it exists — no account, no card, nothing charged.</p>
""".strip()

PRICE_CARDS = """
<div class="price-grid">
  <div class="price-card price-card-lead">
    <p class="caps">Available now</p>
    <p class="amount">Free</p>
    <p class="price-sub">No account, no limit</p>
    <ul class="price-list">
      <li>Every generator, unlimited rolls</li>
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
      <li><strong>Name review</strong> — homophones, family fit, and the use you state</li>
      <li><strong>From your own name</strong> — a Chinese or Japanese name built out of the one you already have</li>
    </ul>
    <p class="price-foot">Ask for one below</p>
  </div>
</div>
""" + interest_box("pricing", options=[
    ("bulk-export", "Bulk export — 100 names in a file"),
    ("commercial-batch", "Commercial batch — cleared for a game or brand"),
    ("name-review", "Name review — homophones and family fit"),
    ("name-from-mine", "From my own name — a Chinese or Japanese name built from mine"),
]) + """
<p class="price-caveat">No payment is connected, no price is set, and nothing on this page can be bought. The list above is a queue, not a catalogue.</p>
""".strip()

PAGES.append({
    "path": "/about/",
    "dir": "about",
    "title": "About Namefolk — Every Name Comes From a Checked Library",
    "desc": ("Namefolk generates Chinese names, Japanese names, Korean names and elf names from checked "
             "libraries, with the reading and the meaning printed next to every name."),
    "h1": "About Namefolk",
    "lead": ("Namefolk is a tool that generates Chinese names, Japanese names and elf names. Every name comes "
             "from a checked library, and every entry carries its reading and its meaning."),
    "mode": "none",
    "modecfg": {"mode": "none"},
    "tool": "",
    "sections": [
        section("What this site is", """
<p><strong>Namefolk is a name generator for Chinese names, Japanese names and elf names.</strong> It is one site rather than three because the three libraries are built the same way — a curated set of names, each with the characters, the reading a person actually uses, and a plain gloss of what those characters say.</p>
<p>There are two kinds of page here. The <strong>generators</strong> roll names from the library: <a href="{{ROOT}}">Chinese</a>, <a href="{{ROOT}}japanese-name-generator/">Japanese</a>, and <a href="{{ROOT}}elf-name-generator/">elf</a>. The <strong>lists</strong> are reference pages you can read and search: surnames, given names, elf families. Both draw on the same data, so a name you see in a list is a name the generator can produce.</p>
"""),
        section("What it is not", """
<p><strong>No language model writes a name here.</strong> Nothing invents a name, a reading or a meaning at request time. That is a deliberate constraint: a model asked for Chinese names will produce three characters that look plausible and are wrong — an unusable name for a person, and a fabricated etymology for a writer.</p>
<p><strong>Nothing is for sale.</strong> There is no account, no subscription, no price and no checkout. The pages that describe planned features say so in those words, and the only thing a visitor can submit is an email address against a feature they want.</p>
<p><strong>No invented authority.</strong> The site does not claim to know every dialect, does not promise that a name is free of puns, and does not describe itself as a cultural authority. Where a judgement needs a native speaker, the page says so and stops.</p>
"""),
        *([section("The one place a model is involved", """
<p>The <a href="{{ROOT}}ai-name-generator/">AI studio</a> sends a brief to a language model. The constraint above still holds, because the model is given a numbered list of library entries and answers with numbers and a reason — it never types a name. The name, the reading and the meaning in the result are rebuilt from the library, so the only thing the model can get wrong is the choice, and the choice is printed next to its reason where you can judge it.</p>
<p>It exists because a filter cannot read a sentence. "Born in winter, nothing my cousin already has, surname stays Li" is a judgement, and a shortlist with reasons is more useful than a hundred names sorted by tag. Without a model configured the same page falls back to the tag picker and says so.</p>
<p>What it sends: your optional name and the brief, to the model provider. What this site keeps: a salted counter for the daily limit, and nothing else. The <a href="{{ROOT}}privacy/">privacy page</a> has the detail.</p>
""")] if AI_STUDIO else []),
        section("How the libraries are built", """
<p>Names are curated by hand and stored as data, not generated at runtime. Each entry holds the characters, the reading, a short gloss of the characters, a rarity and, where it is useful, an era tag — because a Chinese name from the 1960s and one from the 2010s are different signals, and a list that ignores that is only half useful.</p>
<p>Readings are the part most name lists get wrong. Japanese given names use <em>nanori</em>, readings that exist only in names, so 陽菜 is Hina and not something derivable from the characters. Chinese surnames have several characters per sound — 张 and 章 are both Zhang. Printing a kanji or a character without its reading produces a list nobody can use, which is why every row on this site carries one.</p>
"""),
        section("Who it is for", """
<p>Writers and game masters naming characters, parents and grandparents naming a child, people choosing a Chinese or Japanese name for themselves, and anyone who needs to know what a name actually means before using it.</p>
<p>It is not built for bulk data buyers: there is no export, no API and no commercial licence yet. When those exist, they will be described on the <a href="{{ROOT}}pricing/">pricing page</a> before they are sold.</p>
"""),
        section("Corrections", """
<p>If a reading is wrong, a meaning is misleading, or a name is not one people actually carry, say so: <a href="mailto:support@namefolk.app">support@namefolk.app</a>. Corrections are applied to the library and the page is rebuilt, so the fix reaches every list at once.</p>
<p>The data is the product here, and a wrong entry costs more than a missing one.</p>
"""),
        section("How the site is built", """
<p>Static HTML, generated from the libraries by a script, deployed to Cloudflare. Each list page ships its first hundred rows in the HTML rather than filling them in with JavaScript, so the names exist for a reader with scripts off and for a crawler. The server-side code is a counter and the interest form — neither stores an IP or sets a cookie.""" + (" A third route serves the AI studio and writes a salted hash only to enforce a daily limit." if AI_STUDIO else "") + """</p>
"""),
    ],
    "faq": [
        ("Is Namefolk a single tool or three?", "One site with four libraries — Chinese, Japanese, Korean and elf — built the same way and sharing one design. A Chinese name and an elf name are not variations of each other, so the pages are separate even though the method is the same."),
        ("Does it use AI to generate names?",
         "Not to write them. One page sends your brief to a model so it can pick five entries from the library and explain why; the name, the reading and the meaning always come from the library. The other pages involve no model at all."
         if AI_STUDIO else
         "No. Names are stored, not generated by a model, and meanings are glosses of the characters rather than model output. This is the main reason the meanings can be trusted."),
        ("Can I ask for a correction?", "Yes — email support@namefolk.app with the name and what is wrong. Corrections go into the library and every page that lists the name is rebuilt from it."),
        ("Do you collect anything?",
         "The AI studio sends the name and brief you type to the model provider and stores neither. Beyond that: an aggregate count of page views that produced a name (no cookies, no IP, no session), a salted per-day counter for the AI limit, and any email address someone chooses to leave against a planned feature."
         if AI_STUDIO else
         "Two things, both described on the pages that do it: an aggregate count of page views that produced a name (no cookies, no IP, no session), and any email address someone chooses to leave against a planned feature. Nothing else."),
    ],
    "related": [
        ("AI name generator", "A brief in, five library names out, with reasons", "/ai-name-generator/"),
        ("Chinese names", "How a Chinese name is built, and what it means", "/chinese-names/"),
        ("Japanese names", "Surnames, given names and the reading problem", "/japanese-names/"),
        ("Pricing", "What is free, and what is only planned", "/pricing/"),
    ],
})

PAGES.append({
    "path": "/privacy/",
    "dir": "privacy",
    "title": "Privacy — What Namefolk Collects, in Plain English",
    "desc": "Namefolk sets no cookies, runs no analytics script and keeps no accounts. Here is exactly what is "
            "recorded when you use the site, where it goes, and how to have it deleted.",
    "h1": "Privacy",
    "lead": ("There is no account, no cookie and no analytics script here. "
             + ("Three things get recorded — a page-view counter, an email address if you type one, and a "
                "salted row for the AI studio's daily limit — each described below in the order it happens."
                if AI_STUDIO else
                "Two things get recorded — a page-view counter, and an email address if you type one — "
                "each described below in the order it happens.")),
    "mode": "none",
    "modecfg": {"mode": "none"},
    "tool": "",
    "sections": [
        section("A page view that produces a name is counted", """
<p>When a page produces a name, one row is written with four values: the kind of event, the page path, the generated name, and which library it came from. That is how the site knows which pages are used and which features people ask for.</p>
<p><strong>Not written:</strong> your IP address, your browser or device, the page you arrived from, any cookie, any session identifier, or anything else that could join two visits into one person. There is no identifier in the row at all, which means the rows cannot be traced back to you even in principle.</p>
"""),
        section("An email address, only if you type one", """
<p>The site has one form. It asks for an address against a planned feature, so that you can be told if that feature gets built. If you submit it, three things are stored: the address, the feature you picked, and the day.</p>
<p>An address is also used to send one notification email to the site's operator, so the request is actually seen. That email is relayed by Resend, which processes it as a service provider. Nothing is added to a mailing list, and nothing is sent to you unless the feature you asked for exists.</p>
"""),
        *([section("The AI studio", """
<p>One page sends what you type to a language model: the name you optionally give, the culture, the gender lean, the tags and the brief. That request goes to the model provider configured on this deployment so it can return a shortlist. Nothing else on the site calls a model.</p>
<p><strong>Not stored by this site:</strong> the name, the brief, the tags, or the model's reply. They exist for the length of the request and are not logged. One row per request is written with a salted hash of your network and the day, only to enforce a daily limit — the salt is a deployment secret, so the row cannot be turned back into an address from the database alone.</p>
<p><strong>The provider's terms apply to the request itself.</strong> If you would not paste something into a chat window, do not put it in the brief. When no model is configured the page falls back to a picker that runs in your browser against the same public library file, and that path sends nothing anywhere.</p>
""")] if AI_STUDIO else []),
        section("What is not here", """
<p>No cookies. No Google Analytics, no Meta pixel, no advertising tag. No account, no login, no profile. No selling or sharing of anything with a data broker — there is nothing to sell, because the data is a counter""" + (", a salted limit row," if AI_STUDIO else "") + """ and, if you typed it, an address.</p>
"""),
        section("Who processes it", """
<ul>
<li><strong>Cloudflare</strong> — hosting, DNS and the edge network that serves the pages.</li>
<li><strong>Resend</strong> — relays the single notification email described above.</li>""" + ("""
<li><strong>The model provider</strong> — receives the brief for the AI studio request, and nothing else. It is named on the request, not here, because the deployment can point the endpoint at any compatible provider.</li>""" if AI_STUDIO else "") + """
</ul>
<p>""" + ("All three are processors acting on the site's instructions." if AI_STUDIO else "Both are processors acting on the site's instructions.") + """ None is given data beyond what the paragraphs above describe.</p>
"""),
        section("How long it is kept", """
<p>Usage rows are kept for 90 days and then deleted — the site only needs a quarter to see a trend. An email address you submitted is kept until the feature ships or until you ask for it to be removed, whichever comes first.""" + (" The AI limit rows are kept for the same 90 days and contain no name, brief or address." if AI_STUDIO else "") + """</p>
"""),
        section("Asking for it to be deleted", """
<p>Email <a href="mailto:support@namefolk.app">support@namefolk.app</a> and say which address you used. It is deleted, along with any usage rows, and you get a reply confirming it. There is no account to close because there is no account.</p>
<p>Because the usage rows contain no identifier, a deletion request can only cover an email address you actually submitted — the counters cannot be traced to a person by design.</p>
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
        ("Pricing", "Nothing is for sale yet", "/pricing/"),
    ],
})

PAGES.append({
    "path": "/terms/",
    "dir": "terms",
    "title": "Terms of Use — Namefolk",
    "desc": "The plain version: Namefolk is free, there is no account, nothing is sold, and the names are "
            "suggestions rather than advice or a legal clearance.",
    "h1": "Terms of use",
    "lead": ("Short, because the site is small: it is free, there is nothing to sign up for, and nothing is "
             "being sold to you."),
    "mode": "none",
    "modecfg": {"mode": "none"},
    "tool": "",
    "sections": [
        section("What you are using", """
<p>A free set of name generators and reference lists for Chinese names, Japanese names and elf names. There is no account, no subscription and no payment of any kind. The pages that describe planned features say so and sell nothing.</p>
"""),
        section("The names are suggestions, not advice", """
<p>A name from this site is a plausible, defensible combination — not a registered name, not a cultural ruling, and not a legal clearance. Nothing here is trademark advice, and a name you build a brand around deserves its own search.</p>
""" + ("""
<p>The <a href="{{ROOT}}ai-name-generator/">AI studio</a> ranks the same library by reading a brief. The ranking is a suggestion about your text, not a judgement about a person, and the characters, readings and meanings still come from the library rather than from the model.</p>
""" if AI_STUDIO else "") + """
<p>Where a judgement needs a native speaker — homophones in a particular dialect, whether a character pair reads as a name — the pages say so rather than guessing. Take that seriously before you print anything permanent.</p>
"""),
        section("Using the names", """
<p>The names themselves are ordinary combinations of real characters or invented syllables, and you are free to use one for a person, a character or a product name. What you may not do is copy the compiled library in bulk for redistribution or resale — the selection, readings and glosses are the work.</p>
<p>Do not use the site in a way that degrades it for others: no scraping at a rate that costs the operator money, no automated abuse of the one form on the site.</p>
"""),
        section("Accuracy and corrections", """
<p>The data is checked by hand and will still contain mistakes. If a reading is wrong or a meaning is misleading, email <a href="mailto:support@namefolk.app">support@namefolk.app</a> and it gets fixed in the library, which updates every page that lists it.</p>
<p>The site is provided as it is, without warranty. It is not liable for a decision made on the basis of a name it suggested.</p>
"""),
        section("Changes", """
<p>These terms may change as the site does. The date at the bottom of every page reflects the last change. If you need something more formal than this page — a signed agreement, a licence for bulk use — email the address above and ask.</p>
"""),
    ],
    "faq": [],
    "related": [
        ("About Namefolk", "What the site is, and what it is not", "/about/"),
        ("Privacy", "What is collected, and what is not", "/privacy/"),
        ("Pricing", "Nothing is for sale yet", "/pricing/"),
    ],
})

PAGES.append({
    "path": "/korean-names/",
    "dir": "korean-names",
    "title": "Korean Names and Meanings — How a Name Is Built",
    "desc": ("How a Korean name works: one syllable for the surname, two for the given name, and an English "
             "spelling that is usually not the official romanisation (Kim, Lee, Park). The twenty surnames, and where the lists are."),
    "h1": "Korean names and meanings",
    "lead": ("One syllable for the surname, two for the given name, no middle name — and an English spelling "
             "that usually predates the official system. Those two facts explain most of what surprises people."),
    "mode": "none",
    "modecfg": {"mode": "none"},
    "tool": "",
    "sections": [
        section("The shape of a Korean name", """
<p>Surname first, one syllable; given name second, almost always two. <strong>홍길동</strong> is Hong (surname) plus Gildong (given name) — three syllables, written with no space in Korean and with a space in romanisation. There is no middle name: the two syllables of the given name are one unit, the way 浩然 is one Chinese given name.</p>
<p>So a full Korean name is short. That is why Korean given names carry so much weight: two syllables have to do the work that three or four would elsewhere, and the choice of hanja behind them is where the meaning lives.</p>
"""),
        section("The English spelling is usually not the official one", """
<p>This is the single most confusing thing about Korean names, and every list that ignores it is less useful than it looks.</p>
<p>The official system since 2000 is <strong>Revised Romanization</strong>, which writes 김 as <em>Gim</em>, 이 as <em>I</em>, 박 as <em>Bak</em> and 최 as <em>Choe</em>. Almost nobody uses those spellings. Families keep the forms their documents already had, which come from the older <strong>McCune-Reischauer</strong> system or from habit: <em>Kim</em>, <em>Lee</em>, <em>Park</em>, <em>Choi</em>.</p>
<p>Both are "correct" in their own context, which is why a Korean surname can appear three ways in three places. If you are searching for a family, search all of them — <em>Lee</em> and <em>I</em> are the same surname, so are <em>Park</em> and <em>Bak</em>.</p>
"""),
        section("The twenty surnames you will meet", """
<p>In frequency order. Roughly half of South Korea carries one of the top five, which is why a name list leaning on 김, 이, 박 feels realistic — it is.</p>
""" + top_surnames_ko_html(20), wide=True ),
        section("What a given name is made of", """
<p>Traditionally two hanja, chosen by the family, and read as a pair rather than as two separate words. Siblings and cousins often share one syllable — the <strong>돌림자</strong> (dollimja), a generation character — exactly as Chinese families use a 字辈. If a family has one, a name without it reads as a break with the family, however good the syllables are.</p>
<p>The other half of the picture is native Korean: names with no hanja at all, taken from ordinary words. 하늘 (sky), 슬기 (wisdom), 봄 (spring), 별 (star), 미소 (smile), 가온 (the centre). These have grown steadily since the 1990s and now sit comfortably beside hanja names.</p>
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
        section("Two tests before you commit", """
<p><strong>Can it be read aloud?</strong> Korean romanisation has real ambiguities — <em>ㅓ</em> becomes <em>eo</em>, <em>ㅡ</em> becomes <em>eu</em>, and a non-Korean reader will guess wrong on both. Write the name the way you want it pronounced and check that a Korean speaker reads it that way.</p>
<p><strong>Do the hanja agree?</strong> If the name has hanja, the pair is what a Korean reader will look up. Two respectful characters can still form an unfortunate word when read together — the test is the same as for a Chinese name, and it needs a native ear rather than a dictionary.</p>
"""),
    ],
    "faq": [
        ("Why is Kim sometimes written Gim?", "Because two romanisation systems are in use. Revised Romanization, official in South Korea since 2000, writes 김 as Gim; the older McCune-Reischauer form Kim is what families and passports kept. Both describe the same surname."),
        ("Do Korean names have middle names?", "No. A Korean name is a one-syllable surname plus a two-syllable given name, and the given name is a single unit. When a middle name appears, it is usually a Western or baptismal name."),
        ("What is a dollimja?", "A generation syllable shared by siblings and cousins — the Korean equivalent of the Chinese 字辈. One syllable of the given name is fixed by the family and the other is chosen."),
        ("Are native Korean names common?", "Increasingly. Names with no hanja, taken from ordinary words — 하늘 (sky), 슬기 (wisdom), 봄 (spring) — have grown since the 1990s, especially for girls."),
        ("Do Korean names have meanings like Chinese ones?", "Only if they have hanja. The meaning lives in the characters, not in the sound, so a native-word name means what the word means and a hanja name means what the pair of characters says."),
    ],
    "related": [
        ("Korean male names", "69 names with hangul, romanisation and meaning", "/korean-male-names/"),
        ("Korean female names", "74 names with hangul, romanisation and meaning", "/korean-female-names/"),
        ("Korean name generator", "Roll a full name in hangul", "/korean-name-generator/"),
        ("Your name in Korean", "Spell a foreign name in hangul", "/your-name-in-korean/"),
        ("Chinese names", "The three-character neighbour", "/chinese-names/"),
        ("Japanese names", "Surnames, given names and the reading problem", "/japanese-names/"),
    ],
})

PAGES.append({
    "path": "/korean-male-names/",
    "dir": "korean-male-names",
    "title": "Korean Male Names — 69 With Hangul, Romanization and Meaning",
    "desc": ("Korean male names with hangul, Revised Romanization and the sense of each syllable — the 준, 민, 호 "
             "and 현 clusters, why the English spelling differs, and how to read one aloud."),
    "h1": "Korean male names",
    "lead": ("Male Korean given names cluster on a small set of syllables — 준, 민, 호, 현, 성, 재. Here are 69 of "
             "them, with the hangul, the romanisation and what each syllable carries."),
    "mode": "list",
    "modecfg": {"mode": "list", "source": "kr-given", "gender": "male"},
    "tool": tool_list("kr-given", "male", placeholder="Minjun, wisdom, sky"),
    "sections": [
        section("How a Korean male name is built", """
<p>Two syllables, chosen as a pair. 민준, 서준, 도윤, 지호: the first syllable sets the register and the second completes it. Families read the pair as a unit, which is why the meaning column here glosses both halves rather than pretending the whole has a single definition.</p>
<p>The male clusters are consistent enough to be a signal. <strong>준</strong> (talented, handsome) appears in an enormous share of modern boys' names, <strong>민</strong> (people) and <strong>현</strong> (wise) in the generation above, and <strong>호</strong> (vast) in the 1970s–90s cohort. A name ending in 호 reads slightly older than one ending in 준.</p>
"""),
        section("Why the English spelling looks wrong", """
<p>Korean romanisation has two systems and the surnames kept the older one. Inside given names the official system (Revised Romanization, 2000) is more often followed — so you will see <em>Minjun</em> rather than <em>Min-chun</em> — but the surname in front of it may still be <em>Kim</em> instead of <em>Gim</em>, and <em>Lee</em> instead of <em>I</em>.</p>
<p>Two letters to watch: <strong>ㅓ</strong> is written <em>eo</em> (Seo, Jeong, Hyeon) and <strong>ㅡ</strong> as <em>eu</em> (Eun, Seung). An English reader who guesses will say "ee-oh" and "you"; neither is close.</p>
"""),
        section("The meaning depends on the hanja", """
<p>Most male names are written with hanja, and the same syllable can carry different characters: 민 can be 民 (people) or 旻 (autumn sky); 현 can be 賢 (wise) or 玄 (dark, profound). The gloss on this page gives the most common sense, not a claim about a specific family's characters.</p>
<p>That is also why two names that romanise identically can mean different things. For a real child, the hanja is the part the family decides and records.</p>
"""),
        section("Reading it before you choose", """
<p>Say the romanised form the way an English speaker would, then check it against what a Korean speaker hears. Names ending in <em>-eon</em>, <em>-eok</em> and <em>-eol</em> are the usual casualties: <em>Hyeon</em> comes out as "hee-on" and <em>Seok</em> as "see-ok".</p>
<p>The second test is the household: a generation syllable shared with cousins, and characters already used by an older relative, are the two reasons a name gets rejected after the fact.</p>
"""),
    ],
    "faq": [
        ("Are these real Korean names?", "Yes — real given names with the hangul and the romanisation people use. Paired with a surname they are plausible combinations rather than a registered person's exact name."),
        ("Why do so many end in -jun?", "준 (talented, handsome) has been the dominant male second syllable for two decades. It is the Korean equivalent of a name ending in -son in English: common enough to be neutral."),
        ("Should I write Min-jun or Minjun?", "Both appear. Revised Romanization does not hyphenate given names, so Minjun is the official form; older documents and sports coverage often hyphenate."),
        ("Do Korean men have hanja in their names?", "Most do, though native-Korean names without hanja are increasing. The hanja is recorded at birth and is what the name means."),
        ("Can I use these for a character?", "Yes — they are ordinary names. Pair them with a real surname from the Korean names page; an invented surname next to a real given name is what makes a name look wrong to a Korean reader."),
    ],
    "related": [
        ("Korean names", "How the surname and given name fit together", "/korean-names/"),
        ("Korean female names", "The other half of the same library", "/korean-female-names/"),
        ("Chinese boy names", "Given names with characters and meanings", "/chinese-boy-names/"),
        ("Japanese boy names", "Male and masculine Japanese given names", "/japanese-boy-names/"),
        ("Korean name generator", "Roll a full name in hangul", "/korean-name-generator/"),
    ],
})

PAGES.append({
    "path": "/korean-female-names/",
    "dir": "korean-female-names",
    "title": "Korean Female Names — 74 Names, Hangul and Romanization",
    "desc": ("Korean female names with hangul, Revised Romanization and the sense of each syllable — the 서, 연, "
             "은 and 지 clusters, the native-word names, and why the romanisation confuses English readers."),
    "h1": "Korean female names",
    "lead": ("Female Korean given names cluster on 서, 연, 은, 지, 아 — light, open syllables. Here are 74, with "
             "the hangul, the romanisation, and what each half carries."),
    "mode": "list",
    "modecfg": {"mode": "list", "source": "kr-given", "gender": "female"},
    "tool": tool_list("kr-given", "female", placeholder="Seoyeon, grace, star"),
    "sections": [
        section("What a Korean female name sounds like", """
<p>Open syllables and soft endings. 서연, 하은, 민서, 지아: the second syllable usually opens rather than closes, which is what makes the register read as light. Compare the male cluster — 준, 현, 성 are closed and harder — and you have the whole difference.</p>
<p>The top of the list is remarkably stable: 서연, 하은, 민서, 서윤 and 지민 have sat near the top for years. If you want a name that sounds current, those are the ones a Korean reader will place as "born in the 2010s".</p>
"""),
        section("The native-word names", """
<p>Not every Korean name has hanja. A steady share of female names is native Korean — ordinary words used as names:</p>
<ul>
<li><strong>하늘</strong> Haneul — the sky</li>
<li><strong>슬기</strong> Seulgi — wisdom</li>
<li><strong>봄</strong> Bom — spring</li>
<li><strong>별</strong> Byeol — a star</li>
<li><strong>미소</strong> Miso — a smile</li>
<li><strong>가온</strong> Gaon — the centre</li>
</ul>
<p>These carry their meaning directly, with no hanja to look up, which is exactly why they became popular: the name says what it means.</p>
"""),
        section("Romanisation: the same traps as the male list", """
<p><strong>ㅓ</strong> is <em>eo</em> (Seoyeon, Jeong), <strong>ㅡ</strong> is <em>eu</em> (Eun), and <strong>ㅕ</strong> is <em>yeo</em>. An English reader will produce "see-oh-yon" for 서연 and "ee-uhn" for 은; both are wrong in ways that matter when the name is spoken aloud.</p>
<p>Surnames keep the older spellings: Lee rather than I, Kim rather than Gim, Park rather than Bak. A Korean woman's full name therefore often mixes two systems — an old surname spelling and a new given-name one.</p>
"""),
        section("Choosing one", """
<p>Read the romanised form aloud and check that a Korean speaker would recognise it. Then check the household: a generation syllable (돌림자) if the family uses one, and characters already carried by an older relative.</p>
<p>If you are naming a character, the native-word names are the easiest to use well — 하늘 and 별 need no explanation, while a hanja pair invites a reader to look up characters you may not have chosen deliberately.</p>
"""),
    ],
    "faq": [
        ("Are these real Korean names?", "Yes — real given names with hangul and the romanisation in use. With a surname they are plausible combinations, not the registered name of a specific person."),
        ("Why is 서연 spelled Seoyeon and not Seo-yeon?", "Revised Romanization does not hyphenate given names, so Seoyeon is the official form; older documents often write Seo-yeon."),
        ("What are native Korean names?", "Names with no hanja, taken from ordinary words — 하늘 (sky), 슬기 (wisdom), 봄 (spring). They have grown steadily since the 1990s, especially for girls."),
        ("Do Korean women change their surname on marriage?", "By law a woman keeps her own surname; children usually take the father's. A couple's surnames staying different is normal and not a statement."),
        ("Can I use one for a character?", "Yes. Pair it with a real surname — an invented surname next to a real given name is what reads as a mistake."),
    ],
    "related": [
        ("Korean names", "How the surname and given name fit together", "/korean-names/"),
        ("Korean male names", "The other half of the same library", "/korean-male-names/"),
        ("Chinese girl names", "Given names with characters and meanings", "/chinese-girl-names/"),
        ("Japanese girl names", "Given names with readings and meanings", "/japanese-girl-names/"),
    ],
})

PAGES.append({
    "path": "/korean-name-generator/",
    "dir": "korean-name-generator",
    "title": "Korean Name Generator — Full Names in Hangul and Romanization",
    "desc": ("Roll a full Korean name: one of the twenty most common surnames plus a given name, shown in "
             "hangul, Revised Romanization, and what the syllables carry."),
    "h1": "Korean name generator",
    "lead": ("A surname people actually carry plus a given name, written in hangul and romanised twice over — "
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
<p>Surname first, given name second, no space in Korean and a space in romanisation: <strong>김민준</strong> is Kim Minjun. That ordering is not a style choice — Korean writes the family before the individual, and every form in Korea expects it.</p>
<p>Each result carries the hangul, the given name's syllables and what they carry, and two romanisations are worth knowing: the official Revised Romanization (Gim Minjun) and the form families actually use (Kim Minjun). The generator shows the familiar spelling, because that is what a reader will meet.</p>
"""),
        section("Why the surname is drawn from twenty, not invented", """
<p>Roughly half of South Korea carries one of five surnames — 김, 이, 박, 최, 정 — and the top twenty cover the great majority. An invented surname next to a real given name is the single clearest sign that a name was made by someone who does not know Korean naming: it reads the way "John Smithington" would read in English.</p>
<p>So the surname pool here is the real frequency list, and the given names are real given names. The combination is plausible rather than registered — a name you could meet, not a claim about a person.</p>
"""),
        section("Reading it out loud", """
<p>Two vowels decide whether the name is pronounceable by a non-Korean. <strong>ㅓ</strong> is written <em>eo</em> — Seo, Jeong, Hyeon — and sounds closer to "uh" than "ee-oh". <strong>ㅡ</strong> is written <em>eu</em> — Eun, Seung — and has no English equivalent; "oo" with the lips unrounded is the usual approximation.</p>
<p>The consonants are easier: ㄱ sits between k and g, ㅂ between p and b, and ㄹ between r and l. That is why the same surname can be written Kim or Gim without either being wrong.</p>
"""),
        section("What the generator will not do", """
<p>It will not invent hanja. A Korean name's meaning comes from the characters behind the syllables, and those are chosen by the family — 민 can be 民 (people) or 旻 (autumn sky). The gloss here gives the common syllable sense, and a family naming a child should fix the characters, not the sound alone.</p>
<p>It also will not translate a Western name. If that is what you need, the <a href="{{ROOT}}your-name-in-korean/">name-in-Korean page</a> spells foreign names in hangul — a different job, and not a Korean name.</p>
"""),
    ],
    "faq": [
        ("Are these real Korean names?", "The surnames are the twenty most common in South Korea and the given names are names people carry. The pairing is a plausible combination rather than a registered person's exact name."),
        ("Should I use Kim or Gim?", "Both are correct in different systems. Revised Romanization, official since 2000, writes 김 as Gim; families and passports kept the older Kim. Match whichever the person or document already uses."),
        ("Why is there no hanja in the output?", "Because the characters are the family's choice, not the generator's. The output gives the syllables and their common sense; a real name fixes specific characters at birth."),
        ("Can I use a generated name for a character?", "Yes. Pair it with a real surname — which the generator already does — and check the romanisation reads the way you want it pronounced."),
    ],
    "related": [
        ("Korean names", "How the surname and given name fit together", "/korean-names/"),
        ("Korean male names", "69 given names with meanings", "/korean-male-names/"),
        ("Korean female names", "74 given names with meanings", "/korean-female-names/"),
        ("Your name in Korean", "Spell a foreign name in hangul", "/your-name-in-korean/"),
    ],
})

PAGES.append({
    "path": "/your-name-in-korean/",
    "dir": "your-name-in-korean",
    "title": "Your Name in Korean — 140 Hangul Spellings",
    "desc": ("How Western names are written in Korean: the standard hangul spelling for 140 common names, "
             "the sounds Korean does not have, and why a transliteration is not a Korean name."),
    "h1": "Your name in Korean",
    "lead": ("Michael is 마이클. Korean writes foreign names in hangul, syllable by syllable, and the result "
             "follows rules rather than letters — which is why the spelling looks nothing like the English."),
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
<p>Hangul is a syllabary: every block is a consonant and a vowel (and sometimes a final consonant), so a foreign name is rebuilt syllable by syllable. <strong>Michael</strong> becomes <strong>마이클</strong> — ma-i-keul — which is three blocks standing in for two English syllables.</p>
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
<p>마이클 is how you write Michael in Korean script. It is not a Korean name: it has no hanja, no family choice behind it, and no meaning beyond the sound — which is exactly why Korean uses it for foreigners and never for itself.</p>
<p>If you live or work in Korea, most people end up with both: the hangul spelling for paperwork, and a Korean name for daily use. That second one comes from the same library as everything else on this site — <a href="{{ROOT}}korean-male-names/">male</a> and <a href="{{ROOT}}korean-female-names/">female</a> given names, with the surname rules on <a href="{{ROOT}}korean-names/">the Korean names page</a>.</p>
"""),
        section("Where the spelling has to be consistent", """
<p>For anything official — an alien registration card, a bank account, a lease — one hangul spelling carried across every document saves a counter argument. Korean clerks match names by characters, not by sound, so a variant spelling is a mismatch.</p>
<p>Two notes worth having. Korean does not put a space inside the given name, so 마이클 리 is written with the space only between family and given name. And the surname comes first in Korean, the reverse of the English order, which is why Michael Lee becomes 리 마이클 in a Korean document.</p>
"""),
    ],
    "faq": [
        ("Is this my real name in Korean?", "It is your name written in Korean script. It carries no meaning and no family history, which is what a transliteration is and why Korean uses it for foreign names."),
        ("Why does my name have extra vowels?", "Korean syllables need a vowel, so consonant clusters get one inserted: Smith becomes 스미스, five blocks for five letters."),
        ("Should I use hangul or romanised Korean?", "Hangul for anything inside Korea; romanisation only when the form is in Latin script. The official romanisation and the hangul spelling are two renderings of the same sound."),
        ("Can I get a Korean name instead?", "Yes, and if you live in Korea you probably will. A Korean name has a surname, hanja and a family's choice behind it — that is a different thing from transliterating your existing name."),
        ("Is the surname written first or last?", "First in Korean: 리 마이클, not 마이클 리. English order applies only when the whole name is romanised."),
    ],
    "related": [
        ("Korean names", "How a Korean name is built", "/korean-names/"),
        ("Korean male names", "Given names with hangul and meaning", "/korean-male-names/"),
        ("Korean female names", "Given names with hangul and meaning", "/korean-female-names/"),
        ("Your name in Chinese", "The same job for a language with characters", "/your-name-in-chinese/"),
    ],
})

def ai_example():
    """One server-rendered result, so the page shows the shape of an answer —
    and so a reader without JavaScript still sees a name, a reading and a
    meaning rather than an empty panel."""
    given = CH["male"][0]
    surname = CH["surnames"][0]
    return (
        '<div class="ai-example">'
        '<p class="caps">Example output</p>'
        '<article class="namecard namecard-ai">'
        '<span class="nm">' + esc(surname["hanzi"] + given["hanzi"]) + "</span>"
        '<span class="rm">' + esc(surname["pinyin"] + " " + given["pinyin"]) + "</span>"
        '<span class="mn">' + esc(given["meaning"]) + "</span>"
        '<span class="why">The 浩然 pair is Mencian — breadth that stays upright. It answers the '
        "classical brief without reading as archaic, which is the part a list cannot judge.</span>"
        "</article>"
        '<p class="hint">The name, the reading and the meaning come from the library. The reason '
        "is the part the model writes.</p>"
        "</div>"
    )


def ai_tool():
    options = "".join(
        f'<option value="{cid}">{esc(label)}</option>' for cid, label, _ in AI_CULTURES
    )
    tags = "".join(
        f'<button class="chip" type="button" data-ai-tag="{tid}" aria-pressed="false">{esc(label)}</button>'
        for tid, label, _ in AI_TAGS
    )
    return (
        '<section class="tool tool-ai">'
        '<div class="tool-rail">'
        '<noscript><p class="hint">This panel needs JavaScript: the brief is answered by the server '
        "and rendered here. The <a href=\"{{ROOT}}ai-name-generator/\">generator pages</a> work "
        "without it.</p></noscript>"
        '<form class="ai-form" data-ai-form action="{{ROOT}}api/name" method="post" '
        'data-library="{{ROOT}}assets/data/library.json?v={{ASSET_V}}">'
        '<div class="field"><label class="field-label" for="ai-name">Your own name (optional)</label>'
        '<input class="search" id="ai-name" name="name" type="text" maxlength="40" '
        'placeholder="Michael — or leave it blank" autocomplete="off"></div>'
        '<div class="field"><label class="field-label" for="ai-culture">Names from</label>'
        '<select class="search" id="ai-culture" name="culture">' + options + "</select></div>"
        '<div class="field"><span class="field-label">Given name for</span>'
        '<div class="chips" data-chips="ai-gender">'
        '<button class="chip" type="button" data-value="any" aria-pressed="true">Any</button>'
        '<button class="chip" type="button" data-value="male" aria-pressed="false">Male</button>'
        '<button class="chip" type="button" data-value="female" aria-pressed="false">Female</button>'
        "</div></div>"
        '<div class="field"><span class="field-label">What it should feel like</span>'
        '<div class="chips chips-wrap" data-ai-tags>' + tags + "</div></div>"
        '<div class="field"><label class="field-label" for="ai-brief">Anything else</label>'
        '<textarea class="search" id="ai-brief" name="brief" rows="3" maxlength="400" '
        'placeholder="Born in winter, surname Li if possible, nothing my cousin already has"></textarea>'
        "</div>"
        '<input class="ai-honey" type="text" name="company" tabindex="-1" autocomplete="off" aria-hidden="true">'
        '<button class="btn" type="submit">Find five names</button>'
        '<p class="hint">One request, five names. Nothing is stored.</p>'
        "</form>"
        '<div class="tool-head"><p class="tool-status" id="ai-status" aria-live="polite">Ready</p></div>'
        "</div>"
        '<div class="tool-main"><div id="ai-results" class="ai-results">' + ai_example() + "</div></div>"
        "</section>"
    )


PAGES.append({
    "path": "/ai-name-generator/",
    "dir": "ai-name-generator",
    "title": "AI Name Generator — Describe the Name, Get Five Picks",
    "desc": ("Describe the person, the sound and the feeling. A model reads the brief and picks "
             "five names from the checked library, with a reason for each — it never invents a "
             "character, a reading or a meaning."),
    "h1": "AI name generator",
    "lead": ("Write the brief once: who the name is for, what you want it to sound like, how it "
             "should feel. Five names come back from the library, each with the reason it was "
             "chosen. The model reads the brief; it does not write the name."),
    "mode": "none",
    "modecfg": {"mode": "none"},
    "tool": ai_tool(),
    "extra_js": '<script src="' + ROOT_TOKEN + 'assets/js/ai.js?v={{ASSET_V}}"></script>',
    "sections": [
        section("What the model is allowed to do", """
<p><strong>It picks; it does not write.</strong> Your brief, the culture and the tags are turned into a candidate list from this site's library — real names, each with its reading and its meaning. The model receives that list numbered and answers with numbers: <em>pick 12 with surname 3, because…</em>. The name, the reading and the meaning in the result are then rebuilt from the library on the server, not from what the model typed.</p>
<p>That constraint is the whole point. A model asked for a Chinese name will happily produce three characters that look plausible, a reading that is not how they are said, and an etymology it made up. Every one of those is worse than useless if the name is for a person, and a fabricated meaning is worse than useless for a writer. Here the only thing the model can get wrong is the choice — and a choice you can see, in a list, with its reason.</p>
<p>What it adds over the plain generator is the part a list cannot do: reading a requirement. "Born in winter, nothing my cousin has, surname stays Li" is not a filter — it is a judgement, and that is what the model is for.</p>
"""),
        section("How to write a brief that gets a good answer", """
<p>The brief is read by a model, so the usual rules apply: say what matters, and say what to avoid.</p>
<ul>
<li><strong>Say who it is for.</strong> "A girl born in December" beats "a nice name" — it gives the model something to weigh.</li>
<li><strong>Name the constraint that cannot move.</strong> A surname, a character already used in the family, a sound you cannot have. Those are the parts a list cannot infer.</li>
<li><strong>Say the feeling, not the category.</strong> "Quiet and a bit old-fashioned" is usable. "Poetic" alone is a tag, and the tags are already there.</li>
<li><strong>Leave it short.</strong> Three hundred characters is the limit; two sentences usually do better than ten.</li>
</ul>
<p>If nothing in the library answers it, the answer says so in the note under the results instead of pretending. That is deliberate: a made-up match is worse than an honest miss.</p>
"""),
        section("What happens to what you type", """
<p>The name you type and the brief are sent to the model provider to be read, and they are not written to any store on this site: no copy of the brief, no copy of the name, no log line. The only thing recorded is a counter — one row per network per day — so the endpoint cannot be used to run up a bill, and that row is a salted hash rather than an address.</p>
<p>What the provider does with a request is governed by the provider's own terms, not by this site. If the brief is something you would not paste into a chat window, do not put it here. The <a href="{{ROOT}}privacy/">privacy page</a> describes the whole data map, including this route.</p>
"""),
        section("When the model is not switched on", """
<p>This feature needs a model key configured on the deployment. Without one, the page does not pretend: the request comes back as unavailable, the panel says so, and the same filters are applied by a small picker in the browser using the same library file. You get names and reasons, without the model reading the brief.</p>
<p>That fallback is not a degraded lie — it is the same library, the same readings and the same meanings, sorted by tag instead of by judgement. The label above the results says which one you are looking at.</p>
"""),
        section("Why not just ask a chatbot", """
<p>You can, and for a first draft you probably will. The differences that matter here are narrow and practical:</p>
<ul>
<li><strong>The reading is checked.</strong> Pinyin and romaji come from the library entry, not from the same model that chose the name.</li>
<li><strong>The characters exist.</strong> Nothing is invented, so nothing has to be checked against a dictionary afterwards.</li>
<li><strong>The meaning is the site's gloss</strong>, written once, for the characters that are actually in the name.</li>
<li><strong>It is a shortlist, not a conversation.</strong> Five names with five reasons, and a button to try again with a different brief.</li>
</ul>
"""),
    ],
    "faq": [
        ("Does the AI invent names?", "No. It receives a numbered list of names from the library and answers with numbers, plus a reason. The name, the reading and the meaning are rebuilt from the library on the server, so an invented character cannot come back out."),
        ("Is it free?", "Yes, and there is no account. The endpoint allows 12 requests per network per day, which is enough to try several briefs and not enough to run a farm on someone else's key."),
        ("What happens to my name and my brief?", "They are sent to the model provider to be read, and this site stores neither — the only row written is a salted counter for the daily limit. The provider's own terms apply to the request. The privacy page spells that out."),
        ("Which model does it use?", "Whatever the deployment is configured with, through an OpenAI-compatible endpoint — by default gpt-4o-mini. The site owner sets the key; the page tells you when one is not set, and falls back to a library picker."),
        ("Can I use a result for a baby?", "Yes, with one check: the gloss describes the characters, and a family naming a child usually fixes the hanja or kanji themselves. Take the shortlist to a native speaker before it goes on a form."),
        ("Why only five names?", "Because a shortlist is usable and fifty names are not. Five with reasons lets you compare, and 'try again' with a different brief is one click."),
        ("Can it find a name meaning “otter”?", "Only if the library has one, and it usually does not. The model will say so in the note and offer the closest thing it can see, rather than inventing a character that means otter."),
    ],
    "related": [
        ("Chinese names", "How a Chinese name is built, and what it means", "/chinese-names/"),
        ("Japanese names", "Surnames, given names and the reading problem", "/japanese-names/"),
        ("Korean names", "The three-syllable shape and the romanisation trap", "/korean-names/"),
        ("Elf names", "Four syllable families, assembled rather than borrowed", "/elf-names/"),
    ],
})

PAGES.append({
    "path": "/pricing/",
    "dir": "pricing",
    "title": "Pricing — The Generators Are Free, the Rest Is a Queue",
    "desc": ("Every generator is free and unlimited. Nothing else is for sale yet: the planned features are "
             "listed in the order people ask for them, and an email against one is the whole price."),
    "h1": "Pricing",
    "lead": ("Nothing is for sale. The generators are free and stay free. Everything else on this page is a "
             "queue — say which one you want and it moves up."),
    "mode": "none",
    "modecfg": {"mode": "none"},
    "tool": "",
    "sections": [
        section("What is free, and what is planned", PRICING_INTRO + PRICE_CARDS, wide=True),
        section("Why nothing is for sale yet", """
<p>It is easy to put a price on a page and call the page a product. It is harder to find out whether anyone wants the thing before it exists. So the order here is reversed: ask first, build second, price third.</p>
<p>The free generators are not a trial and will not be taken away. Rolling names and reading their meanings costs almost nothing to serve, which is why it can stay free forever. The planned features cost real work — a file built to your columns, a batch cleared for commercial use, a person reading one name against a family — and each one gets built when the addresses asking for it justify the work.</p>
<p>That means no pre-order, no founding-member discount, no fake checkout button. If a planned feature never gets built, nothing was charged and nothing is owed.</p>
""" ),
        section("What the review would check, if it gets built", """
<p>You would send the name, the surname it sits next to, who it is for, and anything already fixed in the family — a 字辈 character, an older sibling, a name that is already used. Three checks, in this order:</p>
<ul>
<li><strong>Homophones.</strong> The obvious Mandarin collisions, including the ones that only appear once surname and given name are read as one word. If the child will grow up outside China, the romanised name gets read aloud in English too, because that is the version their classmates will use.</li>
<li><strong>Family fit.</strong> Generational characters, sibling sets, characters the family already uses, and names already taken in the household.</li>
<li><strong>Use.</strong> A person, a character in a book, a brand — the same name is judged differently, and it would be judged against the use you state rather than against a generic standard.</li>
</ul>
<p><strong>The honest part is what it cannot do.</strong> Pun judgement depends on the dialect a family actually speaks: Cantonese, Hokkien and Hakka do not agree with Mandarin, and a name that is clean in Beijing can be a joke in Guangzhou. Any version of this feature that promises "no puns, guaranteed" is lying to you, and that version will not be built here.</p>
""" ),
        section("What the bulk export would contain", """
<p>One row per name, with the fields you would otherwise be copying by hand:</p>
<ul>
<li><strong>name</strong> — the characters for Chinese and Japanese, the composed form for elf</li>
<li><strong>reading</strong> — pinyin or romaji, so it can be pronounced without a lookup</li>
<li><strong>meaning</strong> — the character gloss or the syllable gloss, in the same wording used on the pages</li>
<li><strong>frequency</strong> — common, mid or rare, so a list of a hundred is not a hundred identical choices</li>
<li><strong>tags</strong> — nature, virtue, literary, and so on, for filtering in your own tool</li>
</ul>
<p>A one-page PDF contact sheet is the other half of it, for reading on paper rather than in a spreadsheet.</p>
""" ),
    ],
    "faq": [
        ("Can I buy anything right now?",
         "No. Nothing on this site is for sale, no price is set, and no checkout exists. The free generators are the whole product today."),
        ("How does a planned feature get built?",
         "By people asking for it. Pick a feature, leave an address, and it goes into the queue with a count behind it. When enough addresses are behind one, it gets built — and the list gets one email, at that point, not before."),
        ("What happens to the email I leave?",
         "It is stored with the feature you picked and the day, so the count can be made and so you can be told when it exists. No IP, no cookie, no profile. Reply once and ask and it is deleted; there is no account to close."),
        ("Will the free version be limited later?",
         "No. Rolling names and reading their meanings stays free and unlimited. Anything paid would be a new capability — an export, a batch, a judgement — not a lock on what is already visible."),
        ("Can I use the names commercially?",
         "The names themselves are ordinary combinations of real characters or fantasy syllables, so nothing stops you using one today. A commercial batch, when it exists, would add the cleared data and the licence terms; it is not a trademark clearance, and a name you build a brand around deserves its own search."),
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
        "# Every asset is same-origin here: no CDN, no font host, no analytics",
        "# unless CF_ANALYTICS_TOKEN is set, so the policy can stay strict.",
        "/*",
        "  X-Content-Type-Options: nosniff",
        "  Referrer-Policy: strict-origin-when-cross-origin",
        "  X-Frame-Options: DENY",
        "  Permissions-Policy: camera=(), microphone=(), geolocation=()",
        "  Strict-Transport-Security: max-age=31536000",
        "  Content-Security-Policy: default-src 'self'; base-uri 'self'; object-src 'none'; frame-ancestors 'none'; form-action 'self'; img-src 'self' data:; style-src 'self' 'unsafe-inline'; script-src 'self' 'unsafe-inline' https://static.cloudflareinsights.com; connect-src 'self' https://cloudflareinsights.com; upgrade-insecure-requests",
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
    host-level `https://www.…` → apex redirect cannot live in this file — it is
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
    requested URL in the address bar — so everything here MUST be root-absolute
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
        <a class="rel" href="/chinese-last-names/"><span class="t">Chinese last names</span><span class="d">The 100 most frequent surnames, ranked.</span></a>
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
        <a href="/chinese-last-names/">Chinese last names</a>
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
    exactly the thing that goes stale — a new script (convert.js) once kept
    serving its old version because nobody added it here.
    """
    h = hashlib.sha256()
    for rel in ("assets/css", "assets/js", "assets/data"):
        folder = os.path.join(SITE, *rel.split("/"))
        if not os.path.isdir(folder):
            continue
        for name in sorted(os.listdir(folder)):
            if name.endswith((".css", ".js", ".json")):
                with open(os.path.join(folder, name), "rb") as f:
                    h.update(f.read())
    return h.hexdigest()[:10]


# The switch: with the studio off, the page is not built and nothing links to
# it. Related blocks are filtered here rather than in every page dict, so a page
# cannot keep a link to a page that no longer exists (which the deploy gate would
# catch as a dead link, but only after the mistake).
if not AI_STUDIO:
    PAGES = [p for p in PAGES if p["path"] != "/ai-name-generator/"]
    for _p in PAGES:
        _p["related"] = [r for r in _p["related"] if r[2] != "/ai-name-generator/"]


def build():
    tpl = open(os.path.join(SRC, "templates", "page.html"), encoding="utf-8").read()

    if not AI_STUDIO:
        # The footer is one static template, so the switch has to reach it here.
        tpl = re.sub(r'\s*<a href="\{\{ROOT\}\}ai-name-generator/">AI name generator</a>', "", tpl)
        # A flipped switch must also delete the page it used to write. Without
        # this the old file survives the build and the deploy keeps serving it,
        # which is exactly the opposite of hiding it.
        stale = os.path.join(SITE, "ai-name-generator")
        if os.path.isdir(stale):
            shutil.rmtree(stale)

    # db.js
    db = {"chinese": CH, "japanese": JA, "elf": ELF, "shelf": SHELF["names"], "korean": KOREAN}
    with open(os.path.join(SITE, "assets", "js", "db.js"), "w", encoding="utf-8", newline="\n") as f:
        f.write("/* generated by scripts/build.py — edit src/data/*.json instead */\n")
        f.write("window.NF_DB = ")
        f.write(json.dumps(db, ensure_ascii=False, separators=(",", ":")))
        f.write(";\n")

    # library.json — the AI studio's read-only source of truth. Written before
    # asset_version() so a data change also busts the cached URL.
    lib_dir = os.path.join(SITE, "assets", "data")
    os.makedirs(lib_dir, exist_ok=True)
    with open(os.path.join(lib_dir, "library.json"), "w", encoding="utf-8", newline="\n") as f:
        f.write(json.dumps(ai_library(), ensure_ascii=False, separators=(",", ":")))
        f.write("\n")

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
                ssr_html, ssr_kind = ssr_rows(ssr_items), "list"
            elif mode in ("cn-full", "jp-full", "elf-gen"):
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
            "{{CANONICAL}}": page["canonical"],
            "{{H1}}": esc(page["h1"]),
            "{{LEAD}}": esc(page["lead"]),
            "{{TOOL}}": tool_html,
            "{{ANALYTICS}}": analytics_block(),
            "{{PITCH}}": page.get("pitch", ""),
            "{{INTEREST}}": interest_block(page.get("interest")),
            "{{SECTIONS}}": '<div class="prose">' + "".join(page["sections"]) + "</div>",
            "{{FAQ}}": faq_block(page["faq"]),
            "{{RELATED}}": related_block(page["related"]),
            "{{JSONLD}}": jsonld_blocks(page),
            "{{NAV}}": nav_html(page),
            "{{CRUMB}}": crumbs(trail, root),
            "{{OGIMAGE}}": BASE + "/assets/og.png",
            "{{YEAR}}": "2026",
            "{{UPDATED}}": UPDATED_HUMAN,
            "{{MODECFG}}": json.dumps(page["modecfg"], ensure_ascii=False),
            "{{ROOT}}": root,
            "{{ASSET_V}}": asset_v,
            "{{EXTRA_JS}}": page.get("extra_js", ""),
        }
        for k, v in repl.items():
            html = html.replace(k, v)
        # Second pass: RELATED / PITCH are assembled before the page context is
        # known, so their links still carry {{ROOT}} at this point.
        html = html.replace(ROOT_TOKEN, root).replace("{{ASSET_V}}", asset_v)
        assert "{{" not in html, "unreplaced token in " + page["path"]

        out_dir = os.path.join(SITE, page["dir"]) if page["dir"] else SITE
        os.makedirs(out_dir, exist_ok=True)
        with open(os.path.join(out_dir, "index.html"), "w", encoding="utf-8", newline="\n") as f:
            f.write(html)
        sitemap.append(page["canonical"])

    sm = ['<?xml version="1.0" encoding="UTF-8"?>',
          '<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">']
    for url in sitemap:
        sm.append(f"  <url><loc>{url}</loc><lastmod>{TODAY}</lastmod>"
                  "<changefreq>weekly</changefreq><priority>"
                  + ("1.0" if url == BASE + "/" else "0.8") + "</priority></url>")
    sm.append("</urlset>")
    with open(os.path.join(SITE, "sitemap.xml"), "w", encoding="utf-8", newline="\n") as f:
        f.write("\n".join(sm) + "\n")

    with open(os.path.join(SITE, "robots.txt"), "w", encoding="utf-8", newline="\n") as f:
        f.write(f"User-agent: *\nAllow: /\n\nSitemap: {BASE}/sitemap.xml\n")

    for name, body in (("_headers", headers_file()),
                       ("_redirects", redirects_file()),
                       ("_routes.json", routes_file()),
                       ("404.html", not_found_page())):
        with open(os.path.join(SITE, name), "w", encoding="utf-8", newline="\n") as f:
            f.write(body.replace("__V__", asset_v))

    print(f"built {len(PAGES)} pages -> {SITE} (assets v={asset_v})")


if __name__ == "__main__":
    build()
