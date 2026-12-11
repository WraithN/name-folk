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
# the page list below names /ai-name-generator/ while the build refuses to write
# it, so a half-flipped switch cannot reach production.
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
    "/your-name-in-korean/",
    "/elf-names/",
    "/elf-name-generator/",
    "/japanese-name-generator/",
    "/dark-elf-names/",
    "/wood-elf-names/",
    "/high-elf-names/",
    "/night-elf-names/",
    "/elf-on-the-shelf-names/",
    "/pricing/",
]

if AI_STUDIO:
    PAGES.insert(PAGES.index("/pricing/"), "/ai-name-generator/")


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

# 6 -------------------------------------------------------- sitemap / robots
sm_file = os.path.join(SITE, "sitemap.xml")
if not os.path.exists(sm_file):
    fail("6. sitemap.xml missing")
else:
    sm = open(sm_file, encoding="utf-8").read()
    locs = re.findall(r"<loc>(.*?)</loc>", sm)
    if sorted(locs) != sorted(BASE + p for p in PAGES):
        fail(f"6. sitemap does not list exactly the {len(PAGES)} pages: {sorted(set(locs) ^ set(BASE + p for p in PAGES))}")

robots = os.path.join(SITE, "robots.txt")
if not os.path.exists(robots):
    fail("6. robots.txt missing")
else:
    rb = open(robots, encoding="utf-8").read()
    if f"Sitemap: {BASE}/sitemap.xml" not in rb:
        fail("6. robots.txt does not point at the sitemap")
    if "Disallow: /" in rb:
        fail("6. robots.txt disallows the whole site")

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
    if "<h1" in html.split('<aside class="interest"')[1].split("</aside>")[0]:
        fail(f"8. {path}: interest block contains an <h1>")
    if "no price is set" not in html and "$" in html.split('<aside class="interest"')[1].split("</aside>")[0]:
        fail(f"8. {path}: interest block mentions a price — nothing is for sale")

for path in OTHER_PAGES:
    if 'data-interest-block="' in raw(path):
        fail(f"8. {path}: interest block must not appear here (nothing to attach it to)")

# The pricing page is the one place a visitor picks a feature by name.
pricing = raw("/pricing/")
if "interest-form" not in pricing:
    fail("8. /pricing/: no interest form")
if 'name="feature"' not in pricing:
    fail("8. /pricing/: the form does not record which feature was asked for")
if "$" in pricing:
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

for path in ["/", "/japanese-name-generator/", "/elf-name-generator/"]:
    if len(re.findall(r'<article class="namecard">', raw(path))) < 6:
        fail(f"9. {path}: the generator ships without a first batch in the HTML")

for path in ["/chinese-last-names/", "/japanese-last-names/", "/elf-names/"]:
    if '"@type": "ItemList"' not in raw(path):
        fail(f"9. {path}: no ItemList structured data")
    n = json.loads(re.search(r'"numberOfItems": (\d+)', raw(path)).group(1))
    if n < 24:
        fail(f"9. {path}: ItemList claims only {n} items")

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
        if len(lib.get("tags", [])) < 8:
            fail("9. library.json: the tag vocabulary is missing")
        for cid, c in cultures.items():
            if cid == "elf":
                if len(c.get("families", [])) < 4:
                    fail("9. library.json: elf families are missing")
            elif not c.get("surnames") or not c.get("given"):
                fail(f"9. library.json: {cid} has no surnames or given names")
    except json.JSONDecodeError as e:
        fail(f"9. library.json is not valid JSON ({e})")

check_page = raw("/chinese-name-check/")
for marker in ("史珍香", "字辈", "interest-form"):
    if marker not in check_page:
        fail(f"9. /chinese-name-check/: missing {marker}")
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
