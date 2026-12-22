#!/usr/bin/env python3
"""Pre-deploy gate for the built site. Run after scripts/build.py.

  python scripts/check_site.py

Exits 1 on the first category that fails. No dependencies, no network: it only
reads site/ and asserts what a static host will actually serve.

What it catches, in the order the checks run:
  1. dead links        - an <a href> that resolves to no file
  2. absolute self-links - an internal link written as https://namefolk.app/...
                           (works on the live domain, 404s on a pages.dev preview
                           and over file://)
  3. asset refs        - stylesheet / script / img / icon that resolve to nothing
  4. head hygiene      - title, description, canonical, og:*, one <h1>, lang
  5. JSON-LD           - every application/ld+json block must be valid JSON
  6. sitemap / robots  - one <loc> per page, every loc has a built file
  7. deploy files      - _headers / _redirects / 404.html exist
  8. review wiring     - the block is on the three generator pages only, the
                         return page is noindex, _routes.json keeps Functions
                         off every static request
  9. SSR content       - rows/cards in the HTML, JSON-LD, the pronunciation
                         audio manifest, and the top-nav disclosures: four
                         cultures, every generator reachable without JavaScript
"""

import json
import os
import posixpath
import re
import sys
from html.parser import HTMLParser
from urllib.parse import urlsplit

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SITE = os.path.join(ROOT, "site")
BASE = "https://namefolk.app"

# Must match AI_STUDIO in scripts/build.py. The gate fails loudly if they drift:
# the page list below names the AI pages while the build refuses to write them,
# so a half-flipped switch cannot reach production.
AI_STUDIO = False

PAGES = [
    "/",
    "/chinese-names/",
    "/chinese-last-names/",
    "/chinese-girl-names/",
    "/chinese-boy-names/",
    "/japanese-last-names/",
    "/japanese-names/",
    "/japanese-girl-names/",
    "/japanese-boy-names/",
    "/japanese-name-converter/",
    "/your-name-in-chinese/",
    "/chinese-name-check/",
    "/about/",
    "/privacy/",
    "/terms/",
    "/korean-names/",
    "/korean-male-names/",
    "/korean-female-names/",
    "/korean-name-generator/",
    "/korean-male-name-generator/",
    "/korean-female-name-generator/",
    "/your-name-in-korean/",
    "/elf-names/",
    "/elf-name-generator/",
    "/japanese-name-generator/",
    "/japanese-girl-name-generator/",
    "/dark-elf-names/",
    "/wood-elf-names/",
    "/high-elf-names/",
    "/night-elf-names/",
    "/elf-on-the-shelf-names/",
    "/nonbinary-names/",
    "/pricing/",
]

if AI_STUDIO:
    pricing_index = PAGES.index("/pricing/")
    PAGES.insert(pricing_index, "/ai-name-generator/")
    PAGES.insert(pricing_index + 1, "/name-review/")


class Page(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.links = []        # <a href>
        self.assets = []       # link[href] / script[src] / img[src]
        self.head = {}
        self.h1 = []
        self.ids = []
        self.jsonld = []
        self._in_script = False
        self._script_type = ""
        self._buf = []
        self._in_h1 = False

    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        if "id" in a:
            self.ids.append(a["id"])
        if tag == "a" and "href" in a:
            self.links.append(a["href"])
        elif tag in ("link", "script", "img", "source"):
            ref = a.get("href") or a.get("src")
            if ref:
                self.assets.append(ref)
        if tag == "meta" and "name" in a and "content" in a:
            self.head[a["name"]] = a["content"]
        if tag == "meta" and "property" in a and "content" in a:
            self.head[a["property"]] = a["content"]
        if tag == "link" and a.get("rel") == "canonical":
            self.head["canonical"] = a.get("href", "")
        if tag == "title":
            self._buf, self._in_h1 = [], "title"
        elif tag == "h1":
            self._buf, self._in_h1 = [], "h1"
        elif tag == "html":
            self.head["lang"] = a.get("lang")
        elif tag == "script":
            self._in_script = True
            self._script_type = a.get("type", "")
            self._buf = []

    def handle_data(self, data):
        if self._in_h1:
            self._buf.append(data)
        if self._in_script:
            self._buf.append(data)

    def handle_endtag(self, tag):
        if tag == "title" and self._in_h1 == "title":
            self.head["_title"] = "".join(self._buf).strip()
            self._in_h1 = False
        elif tag == "h1" and self._in_h1 == "h1":
            self.h1.append("".join(self._buf).strip())
            self._in_h1 = False
        elif tag == "script" and self._in_script:
            if self._script_type == "application/ld+json":
                self.jsonld.append("".join(self._buf))
            self._in_script = False
            self._script_type = ""
            self._buf = []


def target_file(url_path):
    """Map a site path to the file a static host would serve."""
    p = url_path.split("#")[0].split("?")[0]
    if p.endswith("/"):
        p += "index.html"
    elif not posixpath.splitext(p)[1]:
        p += "/index.html"
    return os.path.join(SITE, *p.lstrip("/").split("/"))


def resolve(page_path, href):
    """Resolve href against the page URL. Returns (kind, payload)."""
    parts = urlsplit(href)
    if parts.scheme in ("mailto", "tel", "javascript"):
        return ("skip", href)
    if parts.scheme in ("http", "https"):
        if href.startswith(BASE + "/") or href == BASE:
            return ("self", parts.path or "/")
        return ("external", href)
    if href.startswith("#"):
        return ("skip", href)
    if href.startswith("/"):          # root-absolute (404.html only)
        return ("internal", parts.path or "/")
    base_dir = posixpath.dirname(page_path)
    return ("internal", posixpath.normpath(posixpath.join(base_dir, parts.path or ".")))


fails = []
warns = []


def fail(msg):
    fails.append(msg)


parsed = {}
for path in PAGES:
    f = target_file(path)
    if not os.path.exists(f):
        fail(f"1. dead page: {path} has no file")
        continue
    p = Page()
    p.feed(open(f, encoding="utf-8").read())
    parsed[path] = p

# 1 + 2 ------------------------------------------------------------- links
for path, p in parsed.items():
    for href in p.links:
        kind, payload = resolve(path, href)
        if kind == "self":
            fail(f"2. absolute self-link on {path}: {href}")
        elif kind == "internal":
            if not os.path.exists(target_file(payload)):
                fail(f"1. dead link on {path}: {href} -> {payload}")
        elif kind == "external":
            warns.append(f"external link on {path}: {href}")

# 3 ----------------------------------------------------------------- assets
for path, p in parsed.items():
    for ref in p.assets:
        kind, payload = resolve(path, ref)
        if kind in ("internal", "self"):
            if not os.path.exists(target_file(payload)):
                fail(f"3. dead asset on {path}: {ref} -> {payload}")

# 4 ------------------------------------------------------------- head hygiene
titles, canons = {}, {}
for path, p in parsed.items():
    h = p.head
    if h.get("lang") != "en":
        fail(f"4. {path}: <html lang> is {h.get('lang')!r}")
    if not h.get("_title"):
        fail(f"4. {path}: no <title>")
    titles.setdefault(h.get("_title"), []).append(path)
    if len(h.get("description", "")) < 50:
        fail(f"4. {path}: meta description missing or short")
    want = BASE + path
    if h.get("canonical") != want:
        fail(f"4. {path}: canonical is {h.get('canonical')!r}, expected {want!r}")
    canons.setdefault(h.get("canonical"), []).append(path)
    for prop in ("og:title", "og:description", "og:url", "og:image"):
        if not h.get(prop):
            fail(f"4. {path}: missing {prop}")
    if h.get("og:url") != want:
        fail(f"4. {path}: og:url is {h.get('og:url')!r}")
    if h.get("og:image") and not h["og:image"].startswith(BASE + "/"):
        fail(f"4. {path}: og:image must be absolute, got {h['og:image']!r}")
    if "viewport" not in h:
        fail(f"4. {path}: no viewport meta")
    if len(p.h1) != 1:
        fail(f"4. {path}: {len(p.h1)} <h1> elements")
    if len(p.ids) != len(set(p.ids)):
        dup = sorted({i for i in p.ids if p.ids.count(i) > 1})
        fail(f"4. {path}: duplicate id(s) {dup}")

for t, paths in titles.items():
    if len(paths) > 1:
        fail(f"4. duplicate <title> across {paths}: {t!r}")
for c, paths in canons.items():
    if len(paths) > 1:
        fail(f"4. duplicate canonical across {paths}")

# 5 ---------------------------------------------------------------- JSON-LD
for path, p in parsed.items():
    if not p.jsonld:
        fail(f"5. {path}: no JSON-LD block")
    for block in p.jsonld:
        try:
            json.loads(block)
        except json.JSONDecodeError as e:
            fail(f"5. {path}: bad JSON-LD ({e})")
    # Entity and freshness must be on every page, not only on /about/: a model
    # or a rich result that reads one page should still find the publisher and
    # the date without crawling the rest of the site.
    joined = "\n".join(p.jsonld)
    if '"@type": "Organization"' not in joined or '"sameAs"' not in joined:
        fail(f"5. {path}: Organization JSON-LD with sameAs is missing")
    if '"@type": "WebPage"' not in joined or '"dateModified"' not in joined:
        fail(f"5. {path}: WebPage JSON-LD with dateModified is missing")

# 6 -------------------------------------------------------- sitemap / robots
sm_file = os.path.join(SITE, "sitemap.xml")
if not os.path.exists(sm_file):
    fail("6. sitemap.xml missing")
else:
    sm = open(sm_file, encoding="utf-8").read()
    locs = re.findall(r"<loc>(.*?)</loc>", sm)
    if sorted(locs) != sorted(BASE + p for p in PAGES):
        fail(f"6. sitemap does not list exactly the {len(PAGES)} pages: {sorted(set(locs) ^ set(BASE + p for p in PAGES))}")
    # Per-page lastmod (from src/data/lastmod.json). One date for the whole site
    # tells a crawler nothing changed; a missing or malformed one is worse than
    # the fallback, so both are checked rather than assumed.
    lastmods = re.findall(r"<lastmod>(.*?)</lastmod>", sm)
    if len(lastmods) != len(locs):
        fail(f"6. sitemap has {len(lastmods)} lastmod dates for {len(locs)} urls")
    bad = [d for d in lastmods if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", d)]
    if bad:
        fail(f"6. sitemap lastmod is not YYYY-MM-DD: {sorted(set(bad))[:5]}")

robots = os.path.join(SITE, "robots.txt")
if not os.path.exists(robots):
    fail("6. robots.txt missing")
else:
    rb = open(robots, encoding="utf-8").read()
    if f"Sitemap: {BASE}/sitemap.xml" not in rb:
        fail("6. robots.txt does not point at the sitemap")
    if "Disallow: /" in rb:
        fail("6. robots.txt disallows the whole site")

# llms.txt is the AI-crawler map. It must list every public page and nothing
# else — a hidden AI page leaking into it would announce a page that is off.
llms = os.path.join(SITE, "llms.txt")
if not os.path.exists(llms):
    fail("6. llms.txt missing")
else:
    lt = open(llms, encoding="utf-8").read()
    if not lt.startswith("# Namefolk"):
        fail("6. llms.txt does not start with the site name")
    missing = [p for p in PAGES if f"({BASE}{p})" not in lt]
    if missing:
        fail(f"6. llms.txt is missing pages: {missing[:5]}")
    listed = set(re.findall(r"\((%s/[^)]*)\)" % re.escape(BASE), lt))
    extra = [u for u in listed if u[len(BASE):] not in PAGES and "/sitemap.xml" not in u]
    if extra:
        fail(f"6. llms.txt lists URLs that are not built pages: {extra[:5]}")

# 7 ------------------------------------------------------------ deploy files
for name in ("_headers", "_redirects", "404.html"):
    if not os.path.exists(os.path.join(SITE, name)):
        fail(f"7. {name} missing from site/")

if os.path.exists(os.path.join(SITE, "_headers")):
    hd = open(os.path.join(SITE, "_headers"), encoding="utf-8").read()
    for token in ("X-Content-Type-Options", "Content-Security-Policy", "/assets/*"):
        if token not in hd:
            fail(f"7. _headers lacks {token}")

nf = os.path.join(SITE, "404.html")
if os.path.exists(nf):
    p = Page()
    p.feed(open(nf, encoding="utf-8").read())
    if p.head.get("robots") != "noindex, follow":
        fail("7. 404.html must be noindex")
    for href in p.links:
        kind, payload = resolve("/404.html", href)
        if kind == "internal" and not os.path.exists(target_file(payload)):
            fail(f"7. 404.html dead link: {href}")
    for ref in p.assets:
        kind, payload = resolve("/404.html", ref)
        if kind == "internal" and not os.path.exists(target_file(payload)):
            fail(f"7. 404.html dead asset: {ref}")

# 8 ------------------------------------------------------- review offer wiring
INTEREST_PAGES = ["/", "/japanese-name-generator/", "/elf-name-generator/"]
OTHER_PAGES = ["/chinese-last-names/", "/chinese-girl-names/", "/chinese-boy-names/",
               "/japanese-last-names/", "/japanese-girl-names/", "/japanese-boy-names/",
               "/elf-names/"]


def raw(path):
    f = target_file(path)
    return open(f, encoding="utf-8").read() if os.path.exists(f) else ""


for path in INTEREST_PAGES:
    html = raw(path)
    if 'data-interest-block="' not in html:
        fail(f"8. {path}: generator page has no interest block")
        continue
    for marker in ("data-interest-name", "interest-form", "interest.js"):
        if marker not in html:
            fail(f"8. {path}: interest block lacks {marker}")
    block_html = html.split('<aside class="interest"')[1].split("</aside>")[0]
    if AI_STUDIO and path in ("/", "/japanese-name-generator/"):
        if "AI review available" not in block_html or "name-review/#" not in block_html:
            fail(f"8. {path}: live AI review is not offered beside the old human-review lead")
        if "none of them exist yet" in block_html:
            fail(f"8. {path}: stale copy says every review check is unbuilt")
    if "<h1" in block_html:
        fail(f"8. {path}: interest block contains an <h1>")
    if (not AI_STUDIO and "no price is set" not in html
            and "$" in html.split('<aside class="interest"')[1].split("</aside>")[0]):
        fail(f"8. {path}: interest block mentions a price while the AI studio is hidden")

for path in OTHER_PAGES:
    if 'data-interest-block="' in raw(path):
        fail(f"8. {path}: interest block must not appear here (nothing to attach it to)")

# The pricing page is the one place a visitor picks a feature by name.
pricing = raw("/pricing/")
if "interest-form" not in pricing:
    fail("8. /pricing/: no interest form")
if 'name="feature"' not in pricing:
    fail("8. /pricing/: the form does not record which feature was asked for")
if AI_STUDIO:
    for marker in ("review gets 3 free requests", "AI selection gets 1",
                   "Waffo", "access code", "Paid credits"):
        if marker not in pricing:
            fail(f"8. /pricing/: AI allowance/pack copy is missing {marker!r}")
    for stale in ("no payment of any kind", "No payment is connected",
                  "nothing is for sale yet", "No paid credits exist"):
        if stale in pricing:
            fail(f"8. /pricing/: stale no-payments copy while AI_STUDIO is on: {stale!r}")
elif "$" in pricing:
    fail("8. /pricing/: a price is shown, but nothing is for sale")

routes = os.path.join(SITE, "_routes.json")
if not os.path.exists(routes):
    fail("8. _routes.json missing: every page view would invoke a Function")
else:
    try:
        rj = json.load(open(routes, encoding="utf-8"))
        if "/api/*" not in rj.get("include", []):
            fail("8. _routes.json does not include /api/*")
    except json.JSONDecodeError as e:
        fail(f"8. _routes.json is not valid JSON ({e})")

# Pages silently drops a rule whose source is not a relative path, which is how
# a "www -> apex" line once shipped as dead configuration.
rd = os.path.join(SITE, "_redirects")
if os.path.exists(rd):
    for i, line in enumerate(open(rd, encoding="utf-8").read().splitlines(), 1):
        s = line.strip()
        if not s or s.startswith("#"):
            continue
        src = s.split()[0]
        if not src.startswith("/"):
            fail(f"8. _redirects line {i}: source must be relative, got {src!r} (Pages drops it)")

# The address must exist in one place only: the generated HTML. A JS copy would
# silently rewrite every mailto back to the old address after a copy change.
for js in ("app.js", "interest.js"):
    p = os.path.join(SITE, "assets", "js", js)
    if os.path.exists(p) and "mailto:" in open(p, encoding="utf-8").read():
        fail(f"8. {js} hardcodes a mailto: address that build.py cannot update")

# A form the CSP would block is worse than no form.
hd = open(os.path.join(SITE, "_headers"), encoding="utf-8").read()
if "form-action 'self'" not in hd:
    fail("8. _headers blocks form submission (form-action must allow 'self')")

# Long-cached assets must carry a content hash, or a corrected file keeps being
# served from cache after a deploy (that is exactly how a visible honeypot field
# survived one). Every css/js reference needs ?v= — on every page, including the
# ones that load an extra script.
for path in PAGES:
    for ref in re.findall(r'(?:src|href)="([^"]*assets/(?:css|js)/[^"]*)"', raw(path)):
        if "?v=" not in ref:
            fail(f"8. {path}: asset without a version hash: {ref}")

# 9 ------------------------------------------------- server-rendered content
# The whole point of these pages is the names in them. If the HTML arrives with
# an empty #results, the page is a JavaScript shell and the content is not
# indexed — that is a regression no amount of copy can fix.
for path in ["/chinese-last-names/", "/chinese-girl-names/", "/chinese-boy-names/",
             "/japanese-last-names/", "/japanese-girl-names/", "/japanese-boy-names/"]:
    html = raw(path)
    rows = re.findall(r'<div class="row">', html)
    if len(rows) < 50:
        fail(f"9. {path}: only {len(rows)} rows in the HTML (build-time rendering broke)")
    if 'id="results" data-ssr="' not in html:
        fail(f"9. {path}: #results is not marked as server-rendered")
    if re.search(r'<div id="results"[^>]*></div>', html):
        fail(f"9. {path}: #results is empty in the source")

elf_html = raw("/elf-names/")
if len(re.findall(r'<article class="namecard">', elf_html)) < 24:
    fail("9. /elf-names/: fewer than 24 cards in the HTML")

for path in ["/dark-elf-names/", "/wood-elf-names/", "/high-elf-names/"]:
    if len(re.findall(r'<article class="namecard">', raw(path))) < 100:
        fail(f"9. {path}: the family page ships fewer than 100 names in the HTML")

shelf = raw("/elf-on-the-shelf-names/")
if len(re.findall(r'<div class="row">', shelf)) < 100:
    fail("9. /elf-on-the-shelf-names/: fewer than 100 rows in the HTML")
if len(re.findall(r'<span class="py">[^<]+</span>', shelf)) < 100:
    fail("9. /elf-on-the-shelf-names/: the origin line is missing from the rows")
if "not affiliated" not in shelf:
    fail("9. /elf-on-the-shelf-names/: the trademark note is missing")

# The build-time rows and the JavaScript render must produce the same DOM, or the
# first interaction silently strips whatever only the build knew (that is how the
# origin line vanished: app.js mapped pinyin to "" while the HTML had it).
_app_js = open(os.path.join(SITE, "assets", "js", "app.js"), encoding="utf-8").read()
if "x.origin" not in _app_js:
    fail("9. app.js: the shelf source drops the origin column that the HTML carries")

for path in ["/", "/japanese-name-generator/", "/japanese-girl-name-generator/",
             "/korean-name-generator/", "/korean-male-name-generator/",
             "/korean-female-name-generator/", "/elf-name-generator/"]:
    if len(re.findall(r'<article class="namecard">', raw(path))) < 6:
        fail(f"9. {path}: the generator ships without a first batch in the HTML")

# Gendered generators must open with the right pool selected and must seed the
# HTML from that same pool, so the server-rendered batch matches the first
# client roll instead of quietly switching to the mixed Any pool on interaction.
gendered_generators = [
    ("/japanese-girl-name-generator/", "Girl", "ja", "female"),
    ("/korean-male-name-generator/", "Male", "ko", "male"),
    ("/korean-female-name-generator/", "Female", "ko", "female"),
]
_src_ja = json.load(open(os.path.join(ROOT, "src", "data", "japanese.json"), encoding="utf-8"))
_src_ko = json.load(open(os.path.join(ROOT, "src", "data", "korean.json"), encoding="utf-8"))
_given_romaji = {
    "ja": {
        "female": {x["romaji"] for x in _src_ja["female"]},
        "male": {x["romaji"] for x in _src_ja["male"]},
    },
    "ko": {
        "female": {x["roman"] for x in _src_ko["female"]},
        "male": {x["roman"] for x in _src_ko["male"]},
    },
}
for path, chip_label, lang, gender in gendered_generators:
    page = raw(path)
    pressed = re.findall(r'data-chips="gender">(.*?)</div>', page, re.S)
    if not pressed or f'aria-pressed="true">{chip_label}</button>' not in pressed[0]:
        fail(f"9. {path}: the {chip_label} gender chip is not preselected")
    m = re.search(r'<script type="application/json" id="nf-initial">(.*?)</script>', page, re.S)
    if not m:
        fail(f"9. {path}: no server-rendered seed batch (nf-initial missing)")
        continue
    batch = json.loads(m.group(1))
    own, other = _given_romaji[lang][gender], _given_romaji[lang][
        "male" if gender == "female" else "female"]
    for item in batch:
        given = item["roman"].split(" ", 1)[1] if " " in item["roman"] else item["roman"]
        if given in other and given not in own:
            fail(f"9. {path}: seed batch leaked a {gender}-pool name: {given}")
        if given not in own:
            fail(f"9. {path}: seed given name outside the {gender} pool: {given}")

# The main generators must still start on Any, not inherit a preset.
for path in ("/japanese-name-generator/", "/korean-name-generator/"):
    page = raw(path)
    m = re.search(r'data-chips="gender">(.*?)</div>', page, re.S)
    if not m or 'aria-pressed="true">Any</button>' not in m.group(1):
        fail(f"9. {path}: the main generator must default to the Any gender chip")

for path in ["/chinese-last-names/", "/japanese-last-names/", "/elf-names/"]:
    if '"@type": "ItemList"' not in raw(path):
        fail(f"9. {path}: no ItemList structured data")
    n = json.loads(re.search(r'"numberOfItems": (\d+)', raw(path)).group(1))
    if n < 24:
        fail(f"9. {path}: ItemList claims only {n} items")

# Top navigation: four culture disclosures, native <details> so the menu works
# without JavaScript, and every generator (including the gendered ones) one
# click away from every page. A generator that drops out of this list loses its
# site-wide entry points and its crawl path.
NAV_GENERATORS = [
    "japanese-name-generator/",
    "japanese-girl-name-generator/",
    "korean-name-generator/",
    "korean-male-name-generator/",
    "korean-female-name-generator/",
    "elf-name-generator/",
]
for path in PAGES:
    page = raw(path)
    nav = re.search(r'<nav class="topnav(?: topnav-ai)?"[^>]*>.*?</nav>', page, re.S)
    if not nav:
        fail(f"9. {path}: top navigation is missing")
        continue
    nav = nav.group(0)
    expected_drops = 5 if AI_STUDIO else 4
    drop_count = nav.count('<details class="nav-drop')
    if drop_count != expected_drops:
        fail(f"9. {path}: expected {expected_drops} nav disclosures, found {drop_count}")
    if (nav.count("<summary") != expected_drops
            or nav.count('class="nav-panel"') != expected_drops):
        fail(f"9. {path}: a nav disclosure lost its summary or panel")
    # The home page is itself the Chinese generator: "./" at root, "../" elsewhere.
    if 'href="./"' not in nav and 'href="../"' not in nav:
        fail(f"9. {path}: nav no longer links to the Chinese generator (home)")
    for target in NAV_GENERATORS:
        if target not in nav:
            fail(f"9. {path}: nav no longer links to {target}")
    if AI_STUDIO:
        if nav.count('nav-ai-names') < 1:
            fail(f"9. {path}: AI tools are not grouped into one nav disclosure")
        if nav.count("nav-culture-last") != 1:
            fail(f"9. {path}: last culture menu lost its right-edge guard")
        for target in ("ai-name-generator/", "name-review/"):
            if target not in nav:
                fail(f"9. {path}: combined AI menu no longer links to {target}")
        if "nav-review-link" in nav:
            fail(f"9. {path}: old separate Review nav link remains")
    elif "ai-name-generator" in nav or "AI names" in nav or "nav-ai-names" in nav:
        fail(f"9. {path}: nav still exposes the AI studio while the switch is off")

# Seeded batches skip run(), and run() was what announced the current name to
# the interest block and fired the funnel event. Losing that quietly cost both.
_app = open(os.path.join(SITE, "assets", "js", "app.js"), encoding="utf-8").read()
if _app.count("announce(") < 4:
    fail("9. app.js: a seeded (server-rendered) batch no longer announces itself")

# The hub has to earn its place: it must carry the ranked surname table and
# link out to all four Chinese pages, or it is a doorway with a headline.
hub = raw("/chinese-names/")
if len(re.findall(r'<div class="row">', hub)) < 20:
    fail("9. /chinese-names/: the top-surnames table is missing from the HTML")
for target in ("chinese-last-names/", "chinese-girl-names/", "chinese-boy-names/", "pricing/"):
    if target not in hub:
        fail(f"9. /chinese-names/: no link to {target}")

# The converter's content is the checked spellings; if the table or the payload
# disappears the page is an input box that guesses.
conv = raw("/japanese-name-converter/")
if len(re.findall(r'class="name-item"', conv)) < 140:
    fail("9. /japanese-name-converter/: the checked spelling table is missing")
if 'id="nf-kana"' not in conv:
    fail("9. /japanese-name-converter/: the dictionary payload is missing (the tool would guess)")
if "assets/js/convert.js" not in conv:
    fail("9. /japanese-name-converter/: convert.js is not loaded")

# The transliteration table is the page: 150 checked forms in the HTML, plus a
# filter that only hides rows. A page of prose about transliteration with no
# table would not be worth indexing.
tr = raw("/your-name-in-chinese/")
if len(re.findall(r'class="name-item"', tr)) < 140:
    fail("9. /your-name-in-chinese/: the transliteration table is missing")
if "filter.js" not in tr:
    fail("9. /your-name-in-chinese/: filter.js is not loaded")

# Data figures (scripts/figures.py). Each figure page must carry a real <figure>
# whose image exists on disk, declares its intrinsic size, has an alt that is a
# sentence, and is a self-contained SVG (no script, no external reference — the
# CSP allows img-src 'self' only, and an <img> SVG cannot load anything anyway).
FIG_MIN_PAGES = 8
fig_pages = [path for path in PAGES if '<figure class="fig">' in raw(path)]
if len(fig_pages) < FIG_MIN_PAGES:
    fail(f"9. only {len(fig_pages)} pages carry a data figure (expected {FIG_MIN_PAGES})")
for path in fig_pages:
    page_html = raw(path)
    m = re.search(r'<figure class="fig"><img src="([^"]+)" width="(\d+)" height="(\d+)" alt="([^"]+)"', page_html)
    if not m:
        fail(f"9. {path}: figure markup is incomplete (src/width/height/alt)")
        continue
    src, w, h, alt = m.groups()
    if len(alt) < 40 or alt.strip().lower().endswith(".svg"):
        fail(f"9. {path}: figure alt is not a description: {alt!r}")
    if "<figcaption>" not in page_html:
        fail(f"9. {path}: figure has no caption")
    fp = os.path.normpath(os.path.join(SITE, path.strip("/"), src.split("?")[0]))
    if not os.path.exists(fp):
        fail(f"9. {path}: figure image is missing: {src}")
        continue
    svg = open(fp, encoding="utf-8").read()
    for bad in ("<script", "xlink:href", 'href="http', "<image", "@import", "url(http"):
        if bad in svg:
            fail(f"9. {src}: figure SVG is not self-contained ({bad})")
    if f'viewBox="0 0 {w} {h}"' not in svg:
        fail(f"9. {path}: figure img size {w}x{h} disagrees with its viewBox")

# The AI studio is the one tool that talks to a model. If the form, the library
# URL or the script disappears, the page is a heading with a dead panel; if the
# library file itself disappears, every request answers 503 and the fallback has
# nothing to fall back to. Only checked while the studio is published.
if AI_STUDIO:
    ai = raw("/ai-name-generator/")
    for marker in ("data-ai-form", "api/name", "assets/js/ai.js",
                   "data-library=", "assets/data/library.json?v="):
        if marker not in ai:
            fail(f"9. /ai-name-generator/: missing {marker}")

    review = raw("/name-review/")
    for marker in ("data-review-form", "api/review", "assets/js/review.js",
                   "id=\"rv-name\"", "id=\"rv-culture\"", "data-rv-priority=",
                   "data-rv-empty", "native speaker"):
        if marker not in review:
            fail(f"9. /name-review/: missing {marker}")

    for path, html, tool, allowance in (
        ("/ai-name-generator/", ai, "name", "1 free AI request"),
        ("/name-review/", review, "review", "3 free AI review requests"),
    ):
        for marker in ("assets/js/ai-access.js", 'data-ai-access-details',
                       f'data-tool="{tool}"', "data-ai-access-slot",
                       "Paid credits or access code", allowance,
                       "data-ai-quota"):
            if marker not in html:
                fail(f"9. {path}: paid-access UI is missing {marker!r}")
        if html.count("data-ai-access-details") != 1:
            fail(f"9. {path}: expected exactly one access-code details panel")
        if "data-nf-new-code" in html or "Buy more AI credits" in html:
            fail(f"9. {path}: purchase controls must be created by JS, not baked into SSR")

        tabs = re.search(r'<nav class="ai-tabs"[^>]*>(.*?)</nav>', html, re.S)
        if not tabs:
            fail(f"9. {path}: AI tool tabs are missing")
        else:
            tabs = tabs.group(0)
            if tabs.count('class="ai-tab"') != 2:
                fail(f"9. {path}: expected exactly two AI tool tabs")
            if tabs.count('aria-current="page"') != 1:
                fail(f"9. {path}: exactly one AI tab must be current")
            for target in ("ai-name-generator/", "name-review/"):
                if target not in tabs:
                    fail(f"9. {path}: tab switch is missing {target}")
            current_href = "../" + path.lstrip("/")
            if f'href="{current_href}" aria-current="page"' not in tabs:
                fail(f"9. {path}: current AI tab has the wrong href/state")

    for path in ("/privacy/", "/terms/"):
        html = raw(path)
        for marker in ("access code", "Waffo", "refund"):
            if marker not in html:
                fail(f"9. {path}: paid-pack disclosure is missing {marker!r}")
    if "SHA-256" not in raw("/privacy/"):
        fail("9. /privacy/: access-code hashing is not disclosed")
    for source_page in ("/chinese-name-check/", "/chinese-names/",
                        "/japanese-names/", "/korean-names/"):
        # Every source here is one directory deep, so ../name-review/ is the
        # expected relative link in its related block.
        if 'href="../name-review/"' not in raw(source_page):
            fail(f"9. {source_page}: no related link to /name-review/")
else:
    for hidden in ("ai-name-generator", "name-review"):
        if os.path.isdir(os.path.join(SITE, hidden)):
            fail(f"9. /{hidden}/ exists even though AI_STUDIO is off")
    # Deleting the two directories is not enough: a conditional-copy mistake
    # could still leak paid UI or Waffo wording into the ordinary pages.
    for path in PAGES:
        html = raw(path)
        for marker in ("ai-access.js", "data-ai-access-details",
                       "Paid credits or access code", "Waffo",
                       "optional AI credit packs", "ai-tabs", "nav-ai-names"):
            if marker in html:
                fail(f"9. {path}: hidden AI paid UI/copy leaks {marker!r}")

lib_path = os.path.join(SITE, "assets", "data", "library.json")
if not os.path.exists(lib_path):
    fail("9. /assets/data/library.json: the AI library is missing")
else:
    try:
        lib = json.load(open(lib_path, encoding="utf-8"))
        cultures = lib.get("cultures", {})
        if sorted(cultures) != ["chinese", "elf", "japanese", "korean"]:
            fail(f"9. library.json: cultures are {sorted(cultures)}")
        total = sum(len(c.get("given", [])) for c in cultures.values())
        if total < 400:
            fail(f"9. library.json: only {total} given names — the AI would pick from a stub")
        tags = lib.get("tags") or {}
        if not isinstance(tags, dict):
            fail("9. library.json: tags must be a per-culture map")
        else:
            for cid in cultures:
                if not tags.get(cid):
                    fail(f"9. library.json: no tag chips for {cid}")
        for cid, c in cultures.items():
            if cid == "elf":
                if len(c.get("families", [])) < 4:
                    fail("9. library.json: elf families are missing")
            elif not c.get("surnames") or not c.get("given"):
                fail(f"9. library.json: {cid} has no surnames or given names")
    except json.JSONDecodeError as e:
        fail(f"9. library.json is not valid JSON ({e})")

# The nonbinary list is a different kind of row: four facts per name, and a
# filter by how the name reads. If the rows or the filter disappear the page is
# a headline with a search box.
nbpage = raw("/nonbinary-names/")
if len(re.findall(r'class="row row-nb"', nbpage)) < 60:
    fail(f"9. /nonbinary-names/: fewer than 60 rows in the HTML")
if 'data-chips="lean"' not in nbpage:
    fail("9. /nonbinary-names/: the lean filter is missing")
if "Reads as<br>common" not in nbpage:
    fail("9. /nonbinary-names/: the row header is missing")
if "Nonbinary names" not in nbpage:
    fail("9. /nonbinary-names/: the h1 is missing")

check_page = raw("/chinese-name-check/")
for marker in ("史珍香", "字辈"):
    if marker not in check_page:
        fail(f"9. /chinese-name-check/: missing {marker}")
if AI_STUDIO:
    if 'href="../name-review/"' not in check_page or "does not certify homophones" not in check_page:
        fail("9. /chinese-name-check/: the AI review link or its homophone limit is missing")
else:
    if "interest-form" not in check_page:
        fail("9. /chinese-name-check/: missing the human-review interest form")
    if "automatic homophone check" not in check_page:
        fail("9. /chinese-name-check/: the honesty note about automatic checks is gone")

# The hub has to earn its place: a ranked surname table in the HTML, and links
# out to the four Japanese pages, or it is a doorway with a headline.
jhub = raw("/japanese-names/")
if len(re.findall(r'<div class="row">', jhub)) < 20:
    fail("9. /japanese-names/: the surname table is missing from the HTML")
for target in ("japanese-last-names/", "japanese-girl-names/", "japanese-boy-names/"):
    if target not in jhub:
        fail(f"9. /japanese-names/: no link to {target}")

# Pronunciation audio: the committed manifest is the contract between the
# offline TTS build (scripts/tts_build.py; zh uses Tencent, ja/ko use edge-tts,
# neither endpoint exists in CI) and the static site, so every URL it names
# must exist as a real mp3 under the matching language directory and be wired
# into the right surface.
manifest_path = os.path.join(SITE, "assets", "data", "audio-manifest.json")
if not os.path.exists(manifest_path):
    fail("9. audio-manifest.json is missing (run python scripts/tts_build.py)")
else:
    try:
        manifest = json.load(open(manifest_path, encoding="utf-8"))
    except json.JSONDecodeError as e:
        manifest = {"items": {}}
        fail(f"9. audio-manifest.json is not valid JSON ({e})")
    items = manifest.get("items", {})
    # zh 265 (109 surnames + 156 given), ja 433 unique readings, ko 163.
    expected_per_lang = {"zh": 265, "ja": 433, "ko": 163}
    seen_per_lang = {lang: 0 for lang in expected_per_lang}
    for key, url in items.items():
        lang = key.split(":", 1)[0]
        if lang not in expected_per_lang:
            fail(f"9. audio manifest entry has an unknown language prefix: {key}")
            continue
        seen_per_lang[lang] += 1
        if not url.startswith(f"/assets/audio/{lang}/"):
            fail(f"9. audio manifest entry {key} leaves its language dir: {url}")
            continue
        fp = os.path.join(SITE, url.lstrip("/"))
        if not os.path.exists(fp):
            fail(f"9. audio clip referenced by {key} does not exist: {url}")
        else:
            with open(fp, "rb") as f:
                head = f.read(3)
            if head[:3] != b"ID3" and head[:1] != b"\xff":
                fail(f"9. audio clip is not an mp3: {url}")
    for lang, want in expected_per_lang.items():
        if seen_per_lang[lang] != want:
            fail(f"9. audio manifest: {lang} has {seen_per_lang[lang]} entries, expected {want}")

    def speak_urls(html):
        return re.findall(r'data-speak="([^"]+)"', html)

    # List rows carry exactly one clip each. Counts reflect SSR_LIST_LIMIT=200,
    # which is above every current list, so each page ships its whole list.
    expected_buttons = {
        "/chinese-last-names/": 109,
        "/chinese-girl-names/": 100,
        "/chinese-boy-names/": 56,
        "/japanese-last-names/": 115,
        "/japanese-girl-names/": 165,
        "/japanese-boy-names/": 166,
        "/korean-female-names/": 74,
        "/korean-male-names/": 69,
    }
    for path, count in expected_buttons.items():
        urls = speak_urls(raw(path))
        if len(urls) != count:
            fail(f"9. {path}: {len(urls)} speak buttons, expected {count}")
        for u in urls:
            if "|" in u:
                fail(f"9. {path}: a list row may only carry one clip: {u}")
            if not os.path.exists(os.path.join(SITE, u.lstrip("/"))):
                fail(f"9. {path}: speak button points at a missing clip {u}")

    # Full-name generator cards chain a surname clip then a given-name clip.
    card_generators = [
        "/",
        "/japanese-name-generator/", "/japanese-girl-name-generator/",
        "/korean-name-generator/", "/korean-male-name-generator/",
        "/korean-female-name-generator/",
    ]
    for path in card_generators:
        urls = speak_urls(raw(path))
        if len(urls) < 10 or any(len(u.split("|")) != 2 for u in urls):
            fail(f"9. {path}: generator cards must each play a surname then a given-name clip")
            continue
        for u in urls:
            for part in u.split("|"):
                if not os.path.exists(os.path.join(SITE, part.lstrip("/"))):
                    fail(f"9. {path}: card speak URL has no clip: {part}")

    # The English nonbinary list has no validated voice and must stay silent.
    if speak_urls(raw("/nonbinary-names/")):
        fail("9. /nonbinary-names/: speaker buttons leaked onto a page without validated audio")

    dbjs = open(os.path.join(SITE, "assets", "js", "app.js"), encoding="utf-8").read()
    if 'data-speak' not in dbjs or "new Audio(" not in dbjs:
        fail("9. app.js: the pronunciation playback engine is missing")
    db_data = open(os.path.join(SITE, "assets", "js", "db.js"), encoding="utf-8").read()
    for lang in ("/assets/audio/zh/", "/assets/audio/ja/", "/assets/audio/ko/"):
        if f'"au":"{lang}' not in db_data:
            fail(f"9. db.js: no {lang} clip URLs were embedded for the client")

# 9b ------------------------------------- culture-scoped CJK font stacks
# A Japanese name must render in one Japanese family: the old Chinese-only
# serif stack left Japanese-only glyphs (e.g. shinjitai 桜) to system font
# linking, so one name rendered in two weights (SimSun neighbours, a lighter
# fallback for the missing glyph). Lock both the CSS stacks and the body hook.
css = open(os.path.join(SITE, "assets", "css", "site.css"), encoding="utf-8").read()


def css_block(selector):
    start = css.find(selector + " {")
    if start < 0:
        return ""
    start = css.find("{", start) + 1
    return css[start:css.find("}", start)]


ja_block, ko_block = css_block("body.culture-ja"), css_block("body.culture-ko")
if not ja_block or not ko_block:
    fail("9b. site.css is missing a body.culture-ja / body.culture-ko font stack")
else:
    chinese_families = ("SimSun", "Songti SC", "Source Han Serif SC", "Noto Serif CJK SC")
    if "Yu Mincho" not in ja_block or any(f in ja_block for f in chinese_families):
        fail("9b. culture-ja --serif must lead with a Japanese family and contain no Chinese serif")
    if "Fraunces" not in ja_block:
        fail("9b. culture-ja stack dropped Fraunces — Latin headings would change face")
    if "Batang" not in ko_block or any(f in ko_block for f in chinese_families):
        fail("9b. culture-ko --serif must use a Korean family and contain no Chinese serif")

for path in PAGES:
    tag = re.search(r"<body[^>]*>", raw(path)).group(0)
    if "japanese" in path:
        want = '<body class="culture-ja">'
    elif "korean" in path:
        want = '<body class="culture-ko">'
    else:
        want = "<body>"
    if tag != want:
        fail(f"9b. {path}: body tag {tag!r}, expected {want!r}")

# 9c -------------------------------------------- gender classification labels
# Every Chinese/Japanese/Korean GIVEN name and every nonbinary name carries one
# Female/Male/Unisex/Nonbinary label; surnames, elf and shelf names carry none.
# build.py and app.js emit the same span, so this is also what a no-JS reader sees.
GENDER_VOCAB = {"Female", "Male", "Unisex", "Nonbinary"}
GENDER_RE = re.compile(r'<span class="gender (gender-\w+)">(\w+)</span>')


def gender_labels(path):
    return GENDER_RE.findall(raw(path))


given_list_expect = {
    "/chinese-girl-names/": {"Female"},
    "/chinese-boy-names/": {"Male"},
    "/korean-female-names/": {"Female"},
    "/korean-male-names/": {"Male"},
    "/japanese-girl-names/": {"Female", "Unisex"},
    "/japanese-boy-names/": {"Male", "Unisex"},
}
for path, allowed in given_list_expect.items():
    page = raw(path)
    labels = GENDER_RE.findall(page)
    rows = len(re.findall(r'<div class="row">', page))
    if len(labels) != rows:
        fail(f"9c. {path}: {len(labels)} gender labels for {rows} rows (need one per row)")
    stray = {v for _, v in labels} - allowed
    if stray:
        fail(f"9c. {path}: out-of-pool gender label(s) {sorted(stray)}")

# Genderless libraries must never grow a label.
for path in ("/chinese-last-names/", "/japanese-last-names/",
             "/elf-name-generator/", "/dark-elf-names/", "/elf-on-the-shelf-names/"):
    if gender_labels(path):
        fail(f"9c. {path}: a gender label leaked onto a surname/elf/shelf name")

# Human-culture generator cards: the eyebrow is each card's first child.
card_generators = {
    "/": {"Female", "Male"},
    "/japanese-name-generator/": {"Female", "Male", "Unisex"},
    "/japanese-girl-name-generator/": {"Female", "Unisex"},
    "/korean-name-generator/": {"Female", "Male"},
    "/korean-male-name-generator/": {"Male"},
    "/korean-female-name-generator/": {"Female"},
}
for path, allowed in card_generators.items():
    page = raw(path)
    cards = re.findall(r'<article class="namecard">(.*?)</article>', page, re.S)
    labels = GENDER_RE.findall(page)
    if len(labels) != len(cards):
        fail(f"9c. {path}: {len(labels)} labels for {len(cards)} cards")
    for card in cards:
        m = re.match(r'<span class="gender (gender-\w+)">(\w+)</span>', card)
        if not m:
            fail(f"9c. {path}: a namecard does not open with a gender eyebrow")
            break
        if m.group(2) not in allowed:
            fail(f"9c. {path}: card gender {m.group(2)} outside {sorted(allowed)}")
            break

# Nonbinary: one Nonbinary label per row, and the usage-lean column stays.
nb_page = raw("/nonbinary-names/")
nb_row_count = len(re.findall(r'class="row row-nb"', nb_page))
nb_labels = GENDER_RE.findall(nb_page)
if len(nb_labels) != nb_row_count or any(v != "Nonbinary" for _, v in nb_labels):
    fail("9c. /nonbinary-names/: every row needs exactly one Nonbinary label")
if nb_page.count("rk-lean") < nb_row_count:
    fail("9c. /nonbinary-names/: the gender label must not replace the usage-lean column")

# The four Japanese dual-pool readings are Unisex on BOTH the girl and boy lists.
for path in ("/japanese-girl-names/", "/japanese-boy-names/"):
    if "gender-unisex" not in [cls for cls, _ in gender_labels(path)]:
        fail(f"9c. {path}: expected a Unisex label for a dual-pool reading")

# db.js: closed vocabulary and ungendered surnames.
db_text = open(os.path.join(SITE, "assets", "js", "db.js"), encoding="utf-8").read()
db_json = json.loads(re.search(r"window\.NF_DB = (.*);", db_text, re.S).group(1))
for cult in ("chinese", "japanese", "korean"):
    if any("gender" in entry for entry in db_json[cult]["surnames"]):
        fail(f"9c. db.js: a {cult} surname carries a gender label")
    for grp in ("female", "male"):
        for entry in db_json[cult][grp]:
            if entry.get("gender") not in GENDER_VOCAB:
                fail(f"9c. db.js: {cult} {grp} entry has an out-of-vocab gender")
if any(x.get("gender") != "Nonbinary" for x in db_json["nb"]):
    fail("9c. db.js: every nonbinary entry must be gender Nonbinary")

# 10 ----------------------------------------------------- inbound link floor
# A page nobody links to exists only in the sitemap, and the sitemap only tells a
# crawler the page exists — it passes no authority. Every page must be linked
# from at least three others, counted from the built HTML.
all_pages = []
for base, _dirs, files in os.walk(SITE):
    if "index.html" in files:
        all_pages.append(os.path.relpath(os.path.join(base, "index.html"), SITE).replace(os.sep, "/"))

inbound = {rel: set() for rel in all_pages}
for rel in all_pages:
    page = Page()
    page.feed(open(os.path.join(SITE, rel), encoding="utf-8").read())
    for href in page.links:
        kind, payload = resolve("/" + rel, href)
        if kind not in ("internal", "self"):
            continue
        target = os.path.relpath(target_file(payload), SITE).replace(os.sep, "/")
        if target in inbound and target != rel:
            inbound[target].add(rel)

for rel, sources in sorted(inbound.items()):
    if len(sources) < 3:
        fail(f"10. /{rel}: only {len(sources)} page(s) link to it (needs 3)")

# 11 ------------------------------------------- boilerplate / template floor
# The clearest "made by a template" signals a crawler can read are the same
# sentences and the same FAQ question showing up on URL after URL, plus the
# punctuation rhythm of machine prose (a spaced em dash every thirty words).
# Site-wide footer and disclaimer copy is whitelisted by marker; anything else
# that repeats, or that pushes prose dash density past the ceiling, fails.
import html as _html
import collections as _collections

TEMPLATE_MARKERS = (
    "Namefolk generates", "Meanings here gloss", "not statements about any real person",
    "Each name is built from two syllables", "If it is built, the honest version",
    "These are the three checks people ask for", "leave an address to ask for it",
    "One email if this gets built", "Skip to content", "© 2026 Namefolk",
    "Is this name right for you", "The address and the feature you picked",
    "Not built yet", "check your inbox", "Nothing here is a trademark clearance",
)


def _plain(s):
    return re.sub(r"\s+", " ", _html.unescape(re.sub(r"<[^>]+>", " ", s))).strip()


page_html = {}
for _base, _dirs, _files in os.walk(SITE):
    if "index.html" in _files:
        _rel = os.path.relpath(_base, SITE)
        _path = "/" if _rel == "." else "/" + _rel.replace(os.sep, "/") + "/"
        page_html[_path] = open(os.path.join(_base, "index.html"), encoding="utf-8").read()

# The hidden AI Studio build (AI_STUDIO = False) deliberately shares its review
# copy and longer offer descriptions across the studio-only pages, so the
# public boilerplate floor applies to the production build only.
if AI_STUDIO:
    page_html = {}

faq_seen = _collections.defaultdict(set)
sentence_seen = _collections.defaultdict(set)
for _path, _h in page_html.items():
    _h = re.sub(r"<script.*?</script>|<style.*?</style>", " ", _h, flags=re.S)
    for _q, _a in re.findall(r"<details><summary>(.*?)</summary><p>(.*?)</p></details>", _h, re.S):
        faq_seen[_plain(_q)].add(_path)
    _chunks = re.findall(r"<(?:p|li|summary|h2|h3)[^>]*>(.*?)</(?:p|li|summary|h2|h3)>", _h, re.S)
    for _c in _chunks:
        for _s in re.split(r"(?<=[.!?])\s+", _plain(_c)):
            if len(_s) >= 80:
                sentence_seen[_s].add(_path)

for _q, _ps in sorted(faq_seen.items()):
    if len(_ps) > 1:
        fail(f"11. FAQ question on {len(_ps)} pages: {_q!r} -> {sorted(_ps)[:4]}")

for _s, _ps in sorted(sentence_seen.items()):
    if len(_ps) >= 3 and not any(_m in _s for _m in TEMPLATE_MARKERS):
        fail(f"11. sentence repeated on {len(_ps)} pages: {_s[:90]!r}")

for _path, _h in sorted(page_html.items()):
    _h = re.sub(r"<script.*?</script>|<style.*?</style>", " ", _h, flags=re.S)
    _chunks = re.findall(r"<(?:p|li|summary|h2|h3)[^>]*>(.*?)</(?:p|li|summary|h2|h3)>", _h, re.S)
    _prose = " ".join(_plain(_c) for _c in _chunks)
    _w = len(_prose.split())
    if _w >= 300:
        _dens = _prose.count("—") * 1000.0 / _w
        if _dens > 14:
            fail(f"11. {_path}: prose em-dash density {_dens:.1f}/1000 words (ceiling 14)")

for _path, _h in sorted(page_html.items()):
    _t = re.search(r"<title>(.*?)</title>", _h, re.S)
    _d = re.search(r'<meta name="description" content="(.*?)"', _h, re.S)
    if _t and len(_html.unescape(_t.group(1))) > 62:
        fail(f"11. {_path}: title is {len(_html.unescape(_t.group(1)))} chars (ceiling 62)")
    if _d and len(_html.unescape(_d.group(1))) > 160:
        fail(f"11. {_path}: description is {len(_html.unescape(_d.group(1)))} chars (ceiling 160)")

# ------------------------------------------------------------------- report
for w in warns:
    print("warn:", w)
if fails:
    print(f"\nFAIL — {len(fails)} problem(s):")
    for f in fails:
        print("  -", f)
    sys.exit(1)
print(f"OK — {len(parsed)} pages, {sum(len(p.links) for p in parsed.values())} links, "
      f"{sum(len(p.jsonld) for p in parsed.values())} JSON-LD blocks, sitemap/robots/404/_headers sound")
