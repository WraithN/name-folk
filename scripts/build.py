#!/usr/bin/env python3
"""Build the Namefolk static site.

Reads the name libraries in src/data/, inlines them into site/assets/js/db.js,
and writes the eight pages of the first batch plus sitemap.xml and robots.txt.

Run:  python scripts/build.py
"""

import json
import os
import re
from datetime import date

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SRC = os.path.join(ROOT, "src")
SITE = os.path.join(ROOT, "site")
BASE = "https://namefolk.app"
TODAY = "2026-12-01"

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


def esc(s):
    return (s.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
            .replace('"', "&quot;"))


def section(title, body_html, h_level=2):
    return f"<section><h{h_level}>{esc(title)}</h{h_level}>{body_html}</section>"


def p(text):
    return f"<p>{text}</p>"


def faq_block(items):
    if not items:
        return ""
    rows = "".join(
        f"<details><summary>{esc(q)}</summary><p>{a}</p></details>"
        for q, a in items
    )
    return f'<section class="faq"><h2>Questions</h2>{rows}</section>'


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
        f'<div class="tool-bar">{extra_fields}'
        f'<button class="btn" id="go" type="button">Generate {count} names</button>'
        "</div>"
        '<div class="tool-head"><p class="tool-status" id="status"></p>'
        '<button class="linkbtn" id="copyall" type="button">Copy all</button></div>'
        f'<div id="results" class="{results_class}"></div>'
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


def pitch_band():
    """Inline upsell under the tool. One product, one price, no subscription."""
    return (
        '<aside class="pitch">'
        '<p class="pitch-txt"><strong>Need a hundred at once?</strong> '
        'The Name Pack exports 100 names per culture as CSV and PDF, with the readings and meanings '
        'already filled in. $4.99 once, no subscription, no ads.</p>'
        f'<a class="pitch-cta" href="{ROOT_TOKEN}pricing/">See what is in the pack</a>'
        "</aside>"
    )


REVIEW_MAILTO = "mailto:support@namefolk.app?subject=Name%20review"
WAITLIST_MAILTO = "mailto:support@namefolk.app?subject=Automatic%20review%20waitlist"


def review_block(culture):
    """The paid hook, attached to the name on screen rather than to a pricing page.

    It sells a judgement, not a file, and it says what it cannot judge — a pun
    check that claims to cover every dialect is a refund waiting to happen.
    """
    if not culture:
        return ""
    return (
        f'<aside class="review" data-review="{culture}">'
        '<p class="review-kicker">Name review · $6 · one name · answered in 24 hours</p>'
        '<h2 class="review-h">Is <span data-review-name>this name</span> right for you?</h2>'
        "<p class=\"review-lead\">The generator can rank a name by what its characters mean. It cannot know "
        "your family, and it will happily hand you a name that reads well in Mandarin and badly in the "
        "language your child will actually grow up speaking.</p>"
        '<ul class="review-list">'
        "<li><strong>Homophones.</strong> The obvious Mandarin collisions, and — if you are naming a child "
        "abroad — how the romanised name sounds said out loud in English.</li>"
        "<li><strong>Family fit.</strong> 字辈 characters, sibling pairs, characters the family already uses, "
        "and names already taken in the household.</li>"
        "<li><strong>Use.</strong> A person, a character in a book, a brand: the same name is judged "
        "differently, and it is judged against the one you tell us.</li>"
        "</ul>"
        '<p class="review-caveat"><strong>What it will not claim: a guarantee.</strong> Pun judgements depend '
        "on the dialect your family actually speaks, and Cantonese, Hokkien and Hakka do not agree with "
        "Mandarin. The answer says which ones were checked and which cannot be judged without asking them.</p>"
        '<div class="review-actions">'
        f'<a class="btn" href="{REVIEW_MAILTO}" data-review-pay>Email about a review — $6</a>'
        f'<a class="linkbtn" href="{WAITLIST_MAILTO}" data-review-wait>Tell me when this runs by itself</a>'
        "</div>"
        '<p class="review-note">The first 20 are done by hand, and you pay after reading the answer. '
        "Clicks on this box are counted as a number — no cookies, no IP, no account.</p>"
        "</aside>"
    )


def tool_list(source, gender=None):
    search = (
        '<div class="field"><label class="field-label" for="q">Search by meaning or sound</label>'
        '<input class="search" id="q" type="search" placeholder="moon, jade, Yǔ…" autocomplete="off"></div>'
    )
    letter_field = (
        '<div class="field field-wide"><span class="field-label">First letter</span>'
        f'{chips("initial", [("All", "any")] + [(l, l) for l in "ABCDEFGHIJKLMNOPQRSTUVWXYZ"], "any")}'
        "</div>"
    )
    return (
        '<section class="tool">'
        f'<div class="tool-bar tool-bar-stack">{search}{letter_field}</div>'
        '<div class="tool-head"><p class="tool-status" id="tally"></p></div>'
        '<div class="listwrap">'
        '<div class="row row-head"><span>Name</span><span>Meaning</span><span>Frequency</span></div>'
        '<div id="results"></div>'
        "</div>"
        '<div class="tool-foot"><button class="btn btn-ghost" id="more" type="button" hidden>Show more</button></div>'
        '<p class="hint tool-note">Every row shows the characters, the romanized reading, and what the characters mean.</p>'
        "</section>"
    )


def nav_html(page):
    root = "" if page["dir"] == "" else "../"
    cur = page["path"]

    def link(href, label, active):
        mark = ' aria-current="page"' if active else ""
        return f'<a href="{root}{href}"{mark}>{label}</a>'

    return (
        '<nav class="topnav" aria-label="Sections">'
        + link("chinese-last-names/", "Chinese names", cur.startswith("/chinese"))
        + link("japanese-name-generator/", "Japanese names", cur.startswith("/japanese"))
        + link("elf-names/", "Elf names", cur.startswith("/elf"))
        + "</nav>"
    )


def tool_elf_list():
    fams = [("All families", "all")] + [(f["label"], f["id"]) for f in ELF["families"]]
    return (
        '<section class="tool">'
        f'<div class="tool-bar"><div class="field"><span class="field-label">Family</span>'
        f'{chips("family", fams, "all")}</div></div>'
        '<div class="tool-head"><p class="tool-status" id="status"></p>'
        '<button class="linkbtn" id="copyall" type="button">Copy all</button></div>'
        '<div id="results" class="results"></div>'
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
    "pitch": pitch_band(),
    "review": "zh",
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
        ("Chinese last names", "The surname list, with pinyin and meaning", "/chinese-last-names/"),
        ("Chinese girl names", "Given names with a feminine lean", "/chinese-girl-names/"),
        ("Chinese boy names", "Given names with a masculine lean", "/chinese-boy-names/"),
        ("Japanese name generator", "The same approach, for Japanese names", "/japanese-name-generator/"),
    ],
})

PAGES.append({
    "path": "/chinese-last-names/",
    "dir": "chinese-last-names",
    "title": "Chinese Last Names — 100+ Surnames With Pinyin and Meaning",
    "desc": ("A browsable list of Chinese surnames with characters, pinyin, meaning and rough frequency rank. "
             "Search by sound or meaning, or filter by first letter."),
    "h1": "Chinese last names",
    "lead": ("Every surname here is one people actually carry, with the characters, the reading and what the "
             "characters mean — plus a rough frequency rank for the biggest ones."),
    "mode": "list",
    "modecfg": {"mode": "list", "source": "cn-surnames"},
    "tool": tool_list("cn-surnames"),
    "sections": [
        section("How Chinese surnames work", """
<p>There are thousands of Chinese surnames, but the distribution is extremely top-heavy: the twenty most common ones cover roughly half the population, and the top hundred cover the large majority. That is why a name generator leaning on Wang, Li, Zhang, Liu and Chen feels realistic — it is.</p>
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
    ],
    "faq": [
        ("How many Chinese surnames are there?",
         "Several thousand are recorded in historical surname dictionaries, but the practical list is far smaller: the top hundred surnames account for the large majority of the population, and anything outside the top three hundred is unusual enough that people comment on it."),
        ("Is 'Li' the same as 'Lee'?",
         "Same Chinese surname, different romanization systems. 李 is Li in pinyin and Lee in older Cantonese or Wade-Giles transliterations, which is why the same family name appears under several spellings outside mainland China."),
        ("Which surname should I use for a character?",
         "Pick by how ordinary you want the character to read. Wang, Li, Zhang, Liu, Chen are the equivalent of Smith and Johnson — no comment invited. A compound surname like Ouyang or Simu announces itself as aristocratic or historical."),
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
    ],
    "faq": [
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
    ],
    "faq": [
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
        ("Chinese last names", "The Chinese surname list, same format", "/chinese-last-names/"),
        ("Elf names", "Fantasy names built from syllables", "/elf-names/"),
        ("Chinese name generator", "Start from the Chinese side", "/"),
    ],
})

ELF_TEXT = """
<p>There is no registry of elf names, so anything claiming to be authoritative is inventing its own authority. What a usable elf-name tool needs instead is a consistent sound system: a small set of syllables, each with a meaning, combined by rule.</p>
<p>This library has four families — High, Wood, Dark and Sea — and each has its own syllables:</p>
<ul>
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
        ("Japanese name generator", "Real-world names, same interface", "/japanese-name-generator/"),
        ("Chinese name generator", "Real-world Chinese names", "/"),
        ("Japanese last names", "Surname list with meanings", "/japanese-last-names/"),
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
    "pitch": pitch_band(),
    "review": "elf",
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
        ("Japanese last names", "Real surnames with meanings", "/japanese-last-names/"),
        ("Chinese name generator", "Chinese names with characters", "/"),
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
    "pitch": pitch_band(),
    "review": "ja",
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
    ],
    "faq": [
        ("Is this a real Japanese name?",
         "The surname is real and common, and the given name is one people carry. It is a plausible combination rather than a registered name for a specific person — there is no claim that anyone on earth has exactly this name plus this spelling."),
        ("Why is the given name sometimes one kanji and sometimes two?",
         "Both are normal. Two-kanji given names (陽翔, 美咲) are common and read as modern; one-kanji names (蓮, 誠, 翼) are equally real and often read as slightly more classical or more assertive."),
        ("Can the surname and given name I get be combined differently?",
         "Yes, if it is your character. The surname is fixed by the family, but the given name kanji are a free choice — as long as the pairing forms a name a native reader recognises. Random kanji pairs read as a mistake."),
        ("How do I write a Japanese name in English?",
         "Given name first, surname second — Ren Sato — unless the document is a Japanese form or an official record, which keeps the surname first. Do not hyphenate, and do not abbreviate the given name to an initial."),
    ],
    "related": [
        ("Japanese last names", "The full surname list with meanings", "/japanese-last-names/"),
        ("Chinese name generator", "Chinese names with characters and pinyin", "/"),
        ("Elf name generator", "For fantasy characters", "/elf-name-generator/"),
        ("Chinese last names", "The Chinese surname list", "/chinese-last-names/"),
    ],
})


# ---------------------------------------------------------------- pricing

PRICING_INTRO = """
<p>Two things cost money here, and neither of them is reading names. The generators stay free and unlimited. What you pay for is either <strong>a file you can work with</strong> (the export) or <strong>a judgement about one specific name</strong> (the review). Those are different jobs and they are priced separately on purpose.</p>
""".strip()

REVIEW_PAGE = "/pricing/#name-review"

PRICE_CARDS = """
<div class="price-grid">
  <div class="price-card">
    <p class="caps">Free</p>
    <p class="amount">$0</p>
    <p class="price-sub">No account, no limit</p>
    <ul class="price-list">
      <li>Every generator, unlimited rolls</li>
      <li>All eight reference pages</li>
      <li>Copy one name at a time</li>
      <li>Meaning explained for every name</li>
    </ul>
    <p class="price-foot">Available now</p>
  </div>
  <div class="price-card price-card-lead">
    <p class="caps">Name Pack</p>
    <p class="amount">$4.99<span class="once">once</span></p>
    <p class="price-sub">One culture, one export</p>
    <ul class="price-list">
      <li>100 names in a single file</li>
      <li>CSV and a one-page PDF</li>
      <li>Reading, meaning and frequency columns</li>
      <li>No ads, kept forever</li>
    </ul>
    <p class="price-foot">Opening soon</p>
  </div>
  <div class="price-card">
    <p class="caps">Studio</p>
    <p class="amount">$24<span class="once">once</span></p>
    <p class="price-sub">All three cultures</p>
    <ul class="price-list">
      <li>1,000 names across Chinese, Japanese and elf</li>
      <li>CSV and JSON, ready for a game or a novel</li>
      <li>Commercial licence for characters and brand work</li>
      <li>One year of updates to the same library</li>
    </ul>
    <p class="price-foot">Opening soon</p>
  </div>
  <div class="price-card price-card-review" id="name-review">
    <p class="caps">Name review</p>
    <p class="amount">$6<span class="once">one name</span></p>
    <p class="price-sub">A judgement, not a file</p>
    <ul class="price-list">
      <li>Homophones in Mandarin — and in English if the child grows up abroad</li>
      <li>Family fit: 字辈, sibling pairs, characters your family already uses</li>
      <li>Judged against your use: a person, a character, a brand</li>
      <li>Written answer within 24 hours, by hand</li>
    </ul>
    <p class="price-foot"><a href="mailto:support@namefolk.app?subject=Name%20review">First 20, by hand</a></p>
  </div>
</div>
<p class="price-caveat">No payment flow is connected yet — see the note below before you plan around it. The review is the only option you can act on today, and it runs by email.</p>
<div class="note">
<p><strong>Payments are not open.</strong> When they are, the first hundred people on the list get the pack at $3.99 instead of $4.99. There is no form and no account: send an empty email to <a href="mailto:support@namefolk.app?subject=Name%20Pack%20waitlist">support@namefolk.app</a> with the subject line left as it is, and you are on it. Nothing else is collected, and nothing is sent to you until the pack opens.</p>
</div>
""".strip()

PAGES.append({
    "path": "/pricing/",
    "dir": "pricing",
    "title": "Pricing — Free Generators, One-Time Name Pack",
    "desc": ("The generators are free and unlimited. A one-time Name Pack exports 100 names with readings and "
             "meanings as CSV and PDF. No subscription, no account."),
    "h1": "Pricing",
    "lead": ("Free while it is being built, free afterwards for single names. One payment, once, if you need a "
             "hundred names in a file."),
    "mode": "none",
    "modecfg": {"mode": "none"},
    "tool": "",
    "sections": [
        section("What each option is for", PRICING_INTRO + PRICE_CARDS),
        section("Why one-time, and why two different products", """
<p>A subscription assumes you keep using the tool. Naming a character is something most people do a few times a year, for one project at a time — charging a monthly fee for that would be a worse deal than charging once, and it invites cancellation the moment the project ends.</p>
<p>So the split is by <em>what you are buying</em>, not by time. Rolling names and reading their meanings stays free: it costs nothing to serve, and it is what these pages are for. The two paid things are the ones that cost real work — <strong>a file built to your columns</strong> (the export), and <strong>a person reading one name against your family and your use</strong> (the review).</p>
<p>They are deliberately separate. Most visitors want neither. Some want a hundred names in a spreadsheet and can judge the shortlist themselves; some want one name checked and will never export a list. Bundling them would mean charging every buyer for work they did not ask for.</p>
""" ),
        section("What a name review actually checks", """
<p>You send the name, the surname it sits next to, who it is for, and anything already fixed in the family — a 字辈 character, an older sibling, a name that is already used. The answer covers:</p>
<ul>
<li><strong>Homophones.</strong> The obvious Mandarin collisions, including the ones that only appear once surname and given name are read as one word. If the child will grow up outside China, the romanised name is read aloud in English too, because that is the version their classmates will use.</li>
<li><strong>Family fit.</strong> Generational characters, sibling sets, characters the family already uses, and names already taken in the household.</li>
<li><strong>Use.</strong> A person, a character in a book, a brand — the same name is judged differently, and it is judged against the use you state rather than against a generic standard.</li>
</ul>
<p><strong>What it will not claim is a guarantee.</strong> Pun judgement depends on the dialect a family actually speaks: Cantonese, Hokkien and Hakka do not agree with Mandarin, and a name that is clean in Beijing can be a joke in Guangzhou. Every answer says which readings were checked and which cannot be judged without asking the family directly.</p>
<p><strong>Why it is done by hand.</strong> A model will confidently clear a name it has no business clearing, and the failure mode is a person living with it. The first twenty reviews are answered by a person, in writing, within 24 hours. You read the answer first and pay afterwards.</p>
""" ),
        section("What the export actually contains", """
<p>One row per name, with the fields you would otherwise be copying by hand:</p>
<ul>
<li><strong>name</strong> — the characters for Chinese and Japanese, the composed form for elf</li>
<li><strong>reading</strong> — pinyin or romaji, so it can be pronounced without a lookup</li>
<li><strong>meaning</strong> — the character gloss or the syllable gloss, in the same wording used on the pages</li>
<li><strong>frequency</strong> — common, mid or rare, so a list of a hundred is not a hundred identical choices</li>
<li><strong>tags</strong> — nature, virtue, literary, and so on, for filtering in your own tool</li>
</ul>
<p>The PDF is the same data as a one-page contact sheet, for when you want to read it on paper rather than in a spreadsheet.</p>
""" ),
    ],
    "faq": [
        ("Can I buy anything right now?",
         "The name review is the only thing you can act on today, and it runs by email: send the name and the context, and you get an answer within 24 hours. The Name Pack and Studio exports are not open yet — their prices are the plan, not a checkout."),
        ("What does the $6 name review include?",
         "One name, checked for homophones in Mandarin and in English if the child grows up abroad, for family fit (字辈, sibling pairs, names already in use), and for the use you state — a person, a character, a brand. One written answer, within 24 hours, by hand. Not a list, not a batch."),
        ("Will the free version be limited once the pack exists?",
         "No. Rolling names and reading their meanings stays free and unlimited. The pack only adds a file export; it does not unlock anything that is currently visible for free."),
        ("Why is there no subscription?",
         "Because naming is not a monthly need. A one-time price is easier to justify and easier to say no to, which is the point — if the pack is not worth $4.99 once, it is not worth $4.99 a month either."),
        ("Can I use the names commercially?",
         "The names themselves are ordinary combinations of real characters or fantasy syllables, so nothing stops you using one. The Studio licence covers bulk export and the accompanying data; it is not a trademark clearance, and a name you build a brand around deserves its own search."),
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
        "  Content-Security-Policy: default-src 'self'; base-uri 'self'; object-src 'none'; frame-ancestors 'none'; form-action 'none'; img-src 'self' data:; style-src 'self' 'unsafe-inline'; script-src 'self' 'unsafe-inline' https://static.cloudflareinsights.com; connect-src 'self' https://cloudflareinsights.com; upgrade-insecure-requests",
        "",
        "# Filenames are not content-hashed, so this is a short cache, not immutable.",
        "/assets/*",
        "  Cache-Control: public, max-age=3600",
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
<link rel="stylesheet" href="/assets/css/site.css">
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


def review_thanks_page():
    """Where a payment provider sends the buyer after a review purchase.

    It records one `paid` event and says nothing else: the answer itself arrives
    by email, and this page must not imply an automatic delivery that does not
    exist. noindex, and it is never linked from the site."""
    return """<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Thank you — Namefolk</title>
<meta name="description" content="Your name review request was received.">
<meta name="robots" content="noindex, nofollow">
<meta name="theme-color" content="#faf7f0">
<link rel="icon" href="/assets/favicon.svg" type="image/svg+xml">
<link rel="stylesheet" href="/assets/css/site.css">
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
      <h1>Thank you</h1>
      <p class="lead">The name is in the queue. A written answer goes to the address you paid with, within 24 hours — it comes from a person, not an automated report, so it will look like ordinary email.</p>
    </header>
    <section class="related">
      <h2>While you wait</h2>
      <div class="related-grid">
        <a class="rel" href="/"><span class="t">Keep rolling names</span><span class="d">The generator stays free and unlimited.</span></a>
        <a class="rel" href="/pricing/"><span class="t">What was included</span><span class="d">Homophones, family fit, and the use you stated.</span></a>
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

<script>
/* One event, no payload beyond the page path. Best-effort: if the endpoint is
   not deployed, nothing happens and the buyer is not affected. */
try {
  fetch("/api/event", {
    method: "POST",
    headers: { "content-type": "application/json" },
    body: JSON.stringify({ k: "paid", p: "/review/thanks/", n: "", c: "" }),
    credentials: "omit"
  }).catch(function () {});
} catch (e) {}
</script>
</body>
</html>
"""


def routes_file():
    """Cloudflare Pages _routes.json: only /api/* invokes a Function.
    Everything else is served as a static asset, so a page view costs nothing."""
    return json.dumps({"version": 1, "include": ["/api/*"], "exclude": []}, indent=2) + "\n"


# ---------------------------------------------------------------- assemble

def build():
    tpl = open(os.path.join(SRC, "templates", "page.html"), encoding="utf-8").read()

    # db.js
    db = {"chinese": CH, "japanese": JA, "elf": ELF}
    with open(os.path.join(SITE, "assets", "js", "db.js"), "w", encoding="utf-8", newline="\n") as f:
        f.write("/* generated by scripts/build.py — edit src/data/*.json instead */\n")
        f.write("window.NF_DB = ")
        f.write(json.dumps(db, ensure_ascii=False, separators=(",", ":")))
        f.write(";\n")

    sitemap = []
    for page in PAGES:
        page["canonical"] = BASE + page["path"]
        root = "" if page["dir"] == "" else "../"

        trail = [("Home", "/")] if page["path"] != "/" else [("Home", None)]
        if page["path"] != "/":
            trail.append((page["h1"], None))
        page["trail"] = trail

        html = tpl
        repl = {
            "{{TITLE}}": esc(page["title"]),
            "{{DESC}}": esc(page["desc"]),
            "{{CANONICAL}}": page["canonical"],
            "{{H1}}": esc(page["h1"]),
            "{{LEAD}}": esc(page["lead"]),
            "{{TOOL}}": page["tool"],
            "{{ANALYTICS}}": analytics_block(),
            "{{PITCH}}": page.get("pitch", ""),
            "{{REVIEW}}": review_block(page.get("review")),
            "{{SECTIONS}}": '<div class="prose">' + "".join(page["sections"]) + "</div>",
            "{{FAQ}}": faq_block(page["faq"]),
            "{{RELATED}}": related_block(page["related"]),
            "{{JSONLD}}": jsonld_blocks(page),
            "{{NAV}}": nav_html(page),
            "{{CRUMB}}": crumbs(trail, root),
            "{{OGIMAGE}}": BASE + "/assets/og.png",
            "{{YEAR}}": "2026",
            "{{UPDATED}}": "1 December 2026",
            "{{MODECFG}}": json.dumps(page["modecfg"], ensure_ascii=False),
            "{{ROOT}}": root,
        }
        for k, v in repl.items():
            html = html.replace(k, v)
        # Second pass: RELATED / PITCH are assembled before the page context is
        # known, so their links still carry {{ROOT}} at this point.
        html = html.replace(ROOT_TOKEN, root)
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
            f.write(body)

    thanks_dir = os.path.join(SITE, "review", "thanks")
    os.makedirs(thanks_dir, exist_ok=True)
    with open(os.path.join(thanks_dir, "index.html"), "w", encoding="utf-8", newline="\n") as f:
        f.write(review_thanks_page())

    print(f"built {len(PAGES)} pages -> {SITE}")


if __name__ == "__main__":
    build()
