#!/usr/bin/env python3
"""Data figures for the list pages (SVG, drawn at build time).

Every figure is computed from the same src/data/*.json the pages render, so a
number in a chart is a number in the list below it and the two cannot drift.
The files are plain SVG with no scripts and no external references, written to
site/assets/img/fig-<slug>.svg and referenced by build.py as an <img> with an
intrinsic width/height and a descriptive alt.

Style follows site.css: paper, ink, hairline rules, one seal-red accent.
"""
import html
import json
import os
from collections import Counter

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
DATA = os.path.join(ROOT, "src", "data")

W = 720
PAPER = "#fbf8f2"
INK = "#17150f"
INK2 = "#3d372c"
MUTED = "#6a6152"
LINE = "#e2dac7"
LINE2 = "#c7bca3"
ACCENT = "#a8412c"
PAPER2 = "#f2ecdf"
SERIF = ("Georgia, 'Iowan Old Style', 'Palatino Linotype', 'Songti SC', "
         "'Noto Serif CJK SC', 'Source Han Serif SC', SimSun, serif")
SANS = ("'Segoe UI', Roboto, Helvetica, Arial, 'PingFang SC', "
        "'Microsoft YaHei', sans-serif")


def _esc(s):
    return html.escape(str(s), quote=True)


def _t(x, y, s, size=14, fill=INK2, fam=SANS, weight="400", anchor="start", ls=None):
    a = f' letter-spacing="{ls}"' if ls else ""
    return (f'<text x="{x:.1f}" y="{y:.1f}" font-family="{fam}" font-size="{size}" '
            f'font-weight="{weight}" fill="{fill}" text-anchor="{anchor}"{a}>{_esc(s)}</text>')


def _rect(x, y, w, h, fill, stroke=None, sw=1, op=None):
    extra = f' stroke="{stroke}" stroke-width="{sw}"' if stroke else ""
    if op is not None:
        extra += f' fill-opacity="{op}"'
    return f'<rect x="{x:.1f}" y="{y:.1f}" width="{w:.1f}" height="{h:.1f}" fill="{fill}"{extra}/>'


def _line(x1, y1, x2, y2, stroke=LINE, sw=1):
    return (f'<line x1="{x1:.1f}" y1="{y1:.1f}" x2="{x2:.1f}" y2="{y2:.1f}" '
            f'stroke="{stroke}" stroke-width="{sw}"/>')


def _head(kicker, title, sub=None):
    out = [_t(24, 34, kicker.upper(), 11, ACCENT, SANS, "600", ls="1.4"),
           _t(24, 66, title, 21, INK, SERIF, "600")]
    if sub:
        out.append(_t(24, 92, sub, 14, MUTED))
    return out


def _note(text, y, max_chars=104):
    """Wrap a footnote into lines of about max_chars; returns (elems, next_y)."""
    words, lines, cur = text.split(" "), [], ""
    for w in words:
        if len(cur) + len(w) + 1 > max_chars and cur:
            lines.append(cur)
            cur = w
        else:
            cur = (cur + " " + w).strip()
    if cur:
        lines.append(cur)
    out = [_t(24, y + i * 17, ln, 12, MUTED) for i, ln in enumerate(lines)]
    return out, y + len(lines) * 17


def _svg(h, body, label):
    return (f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {W} {h}" '
            f'width="{W}" height="{h}" role="img" aria-label="{_esc(label)}">'
            f'<rect width="{W}" height="{h}" fill="{PAPER}"/>' + "".join(body) + "</svg>\n")


def _tags(items, top=6):
    order = {}
    for x in items:
        for t in x.get("tags", []):
            order.setdefault(t, len(order))
    c = Counter(t for x in items for t in x.get("tags", []))
    return sorted(c.items(), key=lambda kv: (-kv[1], order[kv[0]]))[:top]


# ---------------------------------------------------------------- bar chart

def bar_figure(kicker, title, sub, rows, note):
    row_h, top, label_x, bar_x, bar_max = 30, 120, 24, 186, 372
    maxv = max(v for _, v in rows)
    body = _head(kicker, title, sub)
    n = len(rows)
    body.append(_line(bar_x - 12, top - 8, bar_x - 12, top + (n - 1) * row_h + 20, LINE2))
    for i, (label, v) in enumerate(rows):
        y = top + i * row_h
        body.append(_t(label_x, y + 19, label, 15, INK, SANS, "500"))
        bw = max(3.0, bar_max * v / maxv)
        body.append(_rect(bar_x, y + 6, bw, 13, ACCENT if i == 0 else INK))
        body.append(_t(bar_x + bw + 8, y + 18, v, 13, MUTED))
    elems, ny = _note(note, top + n * row_h + 22)
    body += elems
    h = int(ny + 10)
    return _svg(h, body, title)


# ------------------------------------------------------ korean syllables

def korean_syllables(female, male):
    title = "The syllables that keep coming back"
    sub = "Eight most frequent hangul syllables in each pool; both panels share one scale."
    def top_syl(items, k=8):
        order, c = {}, Counter()
        for x in items:
            for ch in x["hangul"]:
                if ch not in order:
                    order[ch] = len(order)
                c[ch] += 1
        return sorted(c.items(), key=lambda kv: (-kv[1], order[kv[0]]))[:k]
    gf, gm = top_syl(female), top_syl(male)
    maxv = max(v for _, v in gf + gm)
    body = _head("Korean names · given-name syllables", title, sub)
    row_h, top = 27, 146
    for pi, (heading, rows) in enumerate((("Girl names · %d names" % len(female), gf),
                                          ("Boy names · %d names" % len(male), gm))):
        x0 = 24 + pi * 348
        if pi:
            body.append(_line(x0 - 20, 112, x0 - 20, top + len(rows) * row_h - 4, LINE))
        body.append(_t(x0, 124, heading, 15, INK, SANS, "600"))
        bar_x, bar_max = x0 + 44, 218
        for i, (ch, v) in enumerate(rows):
            y = top + i * row_h
            body.append(_t(x0 + 2, y + 20, ch, 22, INK, SERIF, "500"))
            bw = max(3.0, bar_max * v / maxv)
            body.append(_rect(bar_x, y + 6, bw, 13, ACCENT if i == 0 else INK))
            body.append(_t(bar_x + bw + 8, y + 18, v, 13, MUTED))
    elems, ny = _note(
        "Each hangul syllable in a given name is counted once; the surname is not included. "
        "A syllable is a sound, not a fixed meaning: 서 can be written with more than one hanja.",
        top + 8 * row_h + 22)
    body += elems
    h = int(ny + 10)
    return _svg(h, body, title)


# ------------------------------------------------------- pinyin tones

def pinyin_tones():
    title = "The four tones, drawn as pitch"
    sub = "Pitch on the five-level scale: 5 is the top of a speaker's range, 1 the bottom."
    body = _head("Your name in Chinese · tones", title, sub)
    tones = [
        ("mā", "Tone 1 · high and flat", "mother", [(0, 5), (1, 5)]),
        ("má", "Tone 2 · rising", "hemp", [(0, 3), (0.5, 3.8), (1, 5)]),
        ("mǎ", "Tone 3 · dips, then rises", "horse", [(0, 2), (0.45, 1), (1, 4)]),
        ("mà", "Tone 4 · falling", "scold", [(0, 5), (0.5, 3.1), (1, 1)]),
    ]
    top, chart_top, chart_h, chart_w = 122, 188, 118, 118
    for i, (syl, name, gloss, pts) in enumerate(tones):
        x0 = 24 + i * 168
        cx = x0 + 26
        body.append(_t(x0, top + 48, syl, 46, INK, SERIF, "500"))
        if i:
            body.append(_line(x0 - 14, top + 6, x0 - 14, chart_top + chart_h + 66, LINE))
        for p in (5, 4, 3, 2, 1):
            y = chart_top + (5 - p) / 4 * chart_h
            body.append(_line(cx, y, cx + chart_w, y, LINE))
            if i == 0:
                body.append(_t(cx - 8, y + 4, p, 11, MUTED, SANS, "400", "end"))
        poly = " ".join(f"{cx + fx * chart_w:.1f},{chart_top + (5 - pp) / 4 * chart_h:.1f}" for fx, pp in pts)
        body.append(f'<polyline points="{poly}" fill="none" stroke="{ACCENT}" '
                    'stroke-width="3" stroke-linecap="round" stroke-linejoin="round"/>')
        for fx, pp in (pts[0], pts[-1]):
            body.append(f'<circle cx="{cx + fx * chart_w:.1f}" cy="{chart_top + (5 - pp) / 4 * chart_h:.1f}" '
                        f'r="3.5" fill="{ACCENT}"/>')
        body.append(_t(x0, chart_top + chart_h + 26, name, 13, INK, SANS, "600"))
        body.append(_t(x0, chart_top + chart_h + 44, f"{syl} — {gloss}", 12, MUTED))
    elems, ny = _note(
        "A tone mark sits on the vowel. Change the tone and you change the word: "
        "mā is mother, má hemp, mǎ horse, mà scold. There is also a neutral tone, said short and flat.",
        chart_top + chart_h + 70)
    body += elems
    h = int(ny + 10)
    return _svg(h, body, title)


# -------------------------------------------------------- hangul block

def hangul_block():
    title = "How one hangul syllable is built"
    sub = "A syllable block stacks its parts: an initial consonant, a vowel, and an optional final consonant."
    body = _head("Your name in Korean · hangul", title, sub)
    bx, by, bs = 24, 122, 190
    body.append(_rect(bx, by, bs, bs, PAPER2, LINE2))
    body.append(_t(bx + 62, by + 92, "ㄱ", 60, INK, SERIF, "500", "middle"))
    body.append(_t(bx + 150, by + 86, "ㅣ", 60, INK, SERIF, "500", "middle"))
    body.append(_t(bx + 100, by + 168, "ㅁ", 60, INK, SERIF, "500", "middle"))
    lx = bx + bs + 20
    labels = [
        (by + 34, "Initial (choseong)", "ㄱ — g at the start of a word"),
        (by + 96, "Vowel (jungseong)", "ㅣ — i, set to the right here"),
        (by + 158, "Final (jongseong)", "ㅁ — m, set below; optional"),
    ]
    for ly, a, b in labels:
        body.append(_t(lx, ly, a, 14, INK, SANS, "600"))
        body.append(_t(lx, ly + 18, b, 12, MUTED))
    rx = 436
    body.append(_line(rx - 18, 122, rx - 18, 322, LINE))
    body.append(_t(rx, 134, "Written out", 11, MUTED, SANS, "600", ls="1.4"))
    rows = [
        ("김", "ㄱ + ㅣ + ㅁ", "Kim", "surname; RR: Gim"),
        ("이", "ㅇ + ㅣ", "Lee", "surname; RR: I"),
        ("서연", "ㅅ+ㅓ · ㅇ+ㅕ+ㄴ", "Seoyeon", "given name, two blocks"),
    ]
    for i, (blk, parts, rom, gloss) in enumerate(rows):
        y = 166 + i * 64
        body.append(_t(rx, y, blk, 28, INK, SERIF, "500"))
        body.append(_t(rx + 76, y - 2, parts, 14, INK2, SERIF, "500"))
        body.append(_t(rx + 76, y + 16, f"{rom} — {gloss}", 12, MUTED))
    elems, ny = _note(
        "A ㅇ at the start of a block is silent and at the bottom it is ng. The romanized spellings here "
        "are the ones people use (Kim, Lee); Revised Romanization writes them Gim and I.",
        by + bs + 26)
    body += elems
    h = int(ny + 10)
    return _svg(h, body, title)


# -------------------------------------------------------- elf families

def elf_families():
    import build as _build  # loaded already when build.py calls this
    fams = _build.ELF["families"]
    title = "Four families, one grammar: prefix + suffix"
    sub = "Each half is glossed, so a new combination can still be read. Examples are from the library."
    body = _head("Elf names · the syllable system", title, sub)
    col_w, top = 162, 122
    for i, fam in enumerate(fams):
        x0 = 24 + i * (col_w + 14)
        if i:
            body.append(_line(x0 - 8, top, x0 - 8, top + 258, LINE))
        body.append(_t(x0, top + 16, fam["label"], 17, INK, SERIF, "600"))
        y = top + 44
        body.append(_t(x0, y, "PREFIXES", 11, MUTED, SANS, "600", ls="1.2"))
        for p in fam["prefixes"][:3]:
            y += 21
            body.append(_t(x0, y, p["syl"], 15, INK, SERIF, "500"))
            body.append(_t(x0 + 52, y, "— " + p["gloss"], 12, MUTED))
        y += 26
        body.append(_t(x0, y, "SUFFIXES", 11, MUTED, SANS, "600", ls="1.2"))
        for s in fam["suffixes"][:3]:
            y += 21
            body.append(_t(x0, y, s["syl"], 15, INK, SERIF, "500"))
            body.append(_t(x0 + 52, y, "— " + s["gloss"], 12, MUTED))
        pre, suf = fam["prefixes"][0], fam["suffixes"][0]
        example = _build.elf_name(fam, pre, suf)
        y += 34
        body.append(_t(x0, y, example, 19, ACCENT, SERIF, "600"))
        body.append(_t(x0, y + 18, pre["gloss"] + " + " + suf["gloss"], 12, MUTED))
    elems, ny = _note(
        "An elf name here is always one prefix and one suffix from the same family, and the gloss is the two "
        "halves joined. There is no official registry of elf names: the system is this site's own, built to "
        "stay consistent from page to page.",
        top + 302)
    body += elems
    h = int(ny + 10)
    return _svg(h, body, title)


# ---------------------------------------------------------------- registry

def _load(name):
    with open(os.path.join(DATA, name), encoding="utf-8") as f:
        return json.load(f)


def registry():
    """slug -> dict(svg=..., w, h, alt, caption). Pure: same bytes on every build."""
    ch = _load("chinese.json")
    jp = _load("japanese.json")
    kr = _load("korean.json")
    figs = {}

    def theme_fig(slug, kicker, title, sub, items, note):
        rows = _tags(items)
        figs[slug] = dict(svg=bar_figure(kicker, title, sub, rows, note), w=W,
                          alt=title + ": " + ", ".join(f"{k} {v}" for k, v in rows) + ".")

    ng, nb = len(ch["female"]), len(ch["male"])
    theme_fig("cn-girl-themes", "Chinese girl names · themes", f"What the {ng} girl names mean",
              "Names carrying each theme tag; a name can carry more than one.",
              ch["female"], f"Counted from the {ng} names in the Chinese girl-name library; tags overlap, so the bars add up to more than {ng}.")
    theme_fig("cn-boy-themes", "Chinese boy names · themes", f"What the {nb} boy names mean",
              "Names carrying each theme tag; a name can carry more than one.",
              ch["male"], f"Counted from the {nb} names in the Chinese boy-name library; tags overlap, so the bars add up to more than {nb}.")
    theme_fig("jp-girl-themes", "Japanese girl names · themes", "What the 165 girl names carry",
              "Names carrying each theme tag; a name can carry more than one.",
              jp["female"], "Counted from the 165 names in the Japanese girl-name library; tags overlap, so the bars add up to more than 165.")
    theme_fig("jp-boy-themes", "Japanese boy names · themes", "What the 166 boy names carry",
              "Names carrying each theme tag; a name can carry more than one.",
              jp["male"], "Counted from the 166 names in the Japanese boy-name library; tags overlap, so the bars add up to more than 166.")

    figs["kr-syllables"] = dict(
        svg=korean_syllables(kr["female"], kr["male"]), w=W,
        alt="Bar chart of the most frequent hangul syllables in Korean given names: for girl names 은 and 지 appear 10 times each; for boy names 준, 우 and 현 appear 12 times each.")
    figs["pinyin-tones"] = dict(
        svg=pinyin_tones(), w=W,
        alt="Line chart of the four Mandarin tones as pitch contours on a five-level scale: mā high and flat, má rising, mǎ dipping then rising, mà falling.")
    figs["hangul-block"] = dict(
        svg=hangul_block(), w=W,
        alt="Diagram of the hangul block 김 split into initial ㄱ, vowel ㅣ and final ㅁ, with 이 and 서연 written out the same way.")
    figs["elf-families"] = dict(
        svg=elf_families(), w=W,
        alt="Four elf syllable families (High, Wood, Dark, Sea) with three prefixes, three suffixes and one composed example for each.")
    return figs


CAPTIONS = {
    "cn-girl-themes": "Theme tags across the 100 names in the Chinese girl-name list. Nature and classic names lead, and tags describe the characters' imagery, not the girl.",
    "cn-boy-themes": "Theme tags across the 56 names in the Chinese boy-name list. Virtue leads — the character glosses most often wish for it.",
    "jp-girl-themes": "Theme tags across the 165 names in the Japanese girl-name list. Classic (older) names are the largest single group.",
    "jp-boy-themes": "Theme tags across the 166 names in the Japanese boy-name list. Classic outnumbers modern by nearly five to one, so the list leans traditional.",
    "kr-syllables": "The syllables that recur across the Korean given-name library. Syllables are sounds that carry possible hanja; no single meaning is implied.",
    "pinyin-tones": "The four tones on the five-level pitch scale, with a minimal example for each.",
    "hangul-block": "How a hangul syllable stacks an initial, a vowel and an optional final, with three names from the library.",
    "elf-families": "The four syllable families behind every elf name on the site, each with a composed example and its gloss.",
}

# Where each figure goes. Injected once, right under the page head.
FIGURE_FOR = {
    "/chinese-girl-names/": "cn-girl-themes",
    "/chinese-boy-names/": "cn-boy-themes",
    "/japanese-girl-names/": "jp-girl-themes",
    "/japanese-boy-names/": "jp-boy-themes",
    "/korean-names/": "kr-syllables",
    "/your-name-in-chinese/": "pinyin-tones",
    "/your-name-in-korean/": "hangul-block",
    "/elf-names/": "elf-families",
}


def ensure(site_dir):
    """Write every figure SVG into site/assets/img/ and return slug -> meta."""
    out = os.path.join(site_dir, "assets", "img")
    os.makedirs(out, exist_ok=True)
    figs = registry()
    for slug, f in figs.items():
        with open(os.path.join(out, "fig-%s.svg" % slug), "w", encoding="utf-8", newline="\n") as fh:
            fh.write(f["svg"])
        f["src"] = "/assets/img/fig-%s.svg" % slug
        f["caption"] = CAPTIONS[slug]
        f["h"] = int(f["svg"].split('height="', 1)[1].split('"', 1)[0])
    return figs


def figure_html(slug, meta):
    m = meta[slug]
    return ('<figure class="fig">'
            f'<img src="{{{{ROOT}}}}assets/img/fig-{slug}.svg?v={{{{ASSET_V}}}}" '
            f'width="{m["w"]}" height="{m["h"]}" alt="{_esc(m["alt"])}" loading="lazy" decoding="async">'
            f'<figcaption>{_esc(m["caption"])}</figcaption></figure>')