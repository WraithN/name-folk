#!/usr/bin/env python3
"""Count inbound internal links per page, from the built HTML.

    python scripts/linkgraph.py

Prints one line per page with the number of distinct pages linking to it, then
the pages that fall below the threshold. This is the audit behind the gate in
check_site.py: a page nobody links to is a page that only exists in the sitemap.
"""

import os
import posixpath
import re
import sys
from collections import defaultdict

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SITE = os.path.join(ROOT, "site")
THRESHOLD = int(sys.argv[1]) if len(sys.argv) > 1 else 3


def pages():
    out = []
    for base, _dirs, files in os.walk(SITE):
        if "index.html" in files:
            rel = os.path.relpath(os.path.join(base, "index.html"), SITE).replace(os.sep, "/")
            out.append(rel)
    return sorted(out)


def resolve(page, href):
    """Page-relative href -> site path (slash form), or None when external."""
    if not href or href.startswith(("#", "mailto:", "tel:", "javascript:")):
        return None
    href = href.split("#")[0].split("?")[0]
    if not href:
        return None
    if href.startswith("http"):
        m = re.match(r"https?://namefolk\.app(/.*)?$", href)
        if not m:
            return None
        href = m.group(1) or "/"
    if href.startswith("/"):
        path = href
    else:
        path = "/" + posixpath.normpath(posixpath.join(posixpath.dirname("/" + page), href)).lstrip("/")
    if path.endswith("/"):
        path += "index.html"
    elif not posixpath.splitext(path)[1]:
        path += "/index.html"
    return path.lstrip("/")


def main():
    inbound = defaultdict(set)
    sources = pages()
    for page in sources:
        html = open(os.path.join(SITE, page), encoding="utf-8").read()
        body = html.split("<body", 1)[-1]
        for href in re.findall(r'<a\b[^>]*href="([^"]+)"', body):
            target = resolve(page, href)
            if target and target != page:
                inbound[target].add(page)

    weak = []
    print(f"{'page':38} inbound")
    for page in sources:
        n = len(inbound[page])
        flag = "" if n >= THRESHOLD else "  <-- below " + str(THRESHOLD)
        print(f"{page:38} {n:>3}{flag}")
        if n < THRESHOLD:
            weak.append(page)

    print()
    if weak:
        print("FAIL:", len(weak), "page(s) with fewer than", THRESHOLD, "inbound links")
        return 1
    print("OK: every page has at least", THRESHOLD, "inbound internal links")
    return 0


if __name__ == "__main__":
    sys.exit(main())
