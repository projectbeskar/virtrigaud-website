#!/usr/bin/env python3
# Copyright (c) 2026 VirtRigaud Creators
# SPDX-License-Identifier: Apache-2.0
"""Check the built site and its sources. Standard library only.

Usage: tools/check_site.py [SITE_DIR]

1. Every link, image, style and script in the built pages resolves, and every
   #anchor exists on the page it names.
2. No page loads anything from another host, so the site works without one.
3. The sources describe one release: no other version, no history words, and
   no em dash. docs/operate/upgrade.md may name the release before.
"""

import re
import sys
from html.parser import HTMLParser
from pathlib import Path
from urllib.parse import unquote, urljoin, urlsplit

ROOT = Path(__file__).resolve().parent.parent
SITE = Path(sys.argv[1] if len(sys.argv) > 1 else ROOT / "site").resolve()
ORIGIN = "https://virtrigaud.io/"
problems = []


class Page(HTMLParser):
    def __init__(self):
        super().__init__()
        self.ids, self.links, self.assets = set(), [], []

    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        self.ids.update(v for v in (a.get("id"), a.get("name") if tag == "a" else None) if v)
        if tag == "a" and a.get("href"):
            self.links.append(a["href"])
        if tag in ("img", "script", "source") and a.get("src"):
            self.assets.append(a["src"])
        if tag == "link" and a.get("rel") in ("stylesheet", "icon", "preload") and a.get("href"):
            self.assets.append(a["href"])


pages = {}
for file in SITE.rglob("*.html"):
    page = Page()
    page.feed(file.read_text(encoding="utf-8"))
    pages[file] = page


def resolve(url, file):
    """The file a URL of this site is served from, or None for another site."""
    where = "" if file.name == "404.html" else file.relative_to(SITE).as_posix()
    full = urlsplit(urljoin(ORIGIN + where, url))
    if f"{full.scheme}://{full.netloc}/" != ORIGIN:
        return None, ""
    target = SITE / unquote(full.path).lstrip("/")
    return (target / "index.html" if target.is_dir() else target), unquote(full.fragment)


for file, page in pages.items():
    name = file.relative_to(SITE)
    for url in page.links:
        if urlsplit(url).scheme in ("mailto", "javascript"):
            continue
        target, anchor = resolve(url, file)
        if target is None:
            continue
        if not target.is_file():
            problems.append(f"{name}: broken link {url}")
        elif anchor and target in pages and anchor not in pages[target].ids and not anchor.startswith("__"):
            problems.append(f"{name}: no #{anchor} in {url}")
    for url in page.assets:
        target, _ = resolve(url, file)
        if target is None:
            problems.append(f"{name}: loads {url} from another host")
        elif not target.is_file():
            problems.append(f"{name}: missing file {url}")

version = (ROOT / "VIRTRIGAUD_VERSION").read_text().strip()
HISTORY = re.compile(r"\b(since|as of|new in|introduced in|added in|prior to|before) v?\d+\.\d+\.\d+", re.I)
OTHER = re.compile(r"\bv0\.\d+\.\d+\b")
for file in sorted([*(ROOT / "src").rglob("*.md"), *(ROOT / "overrides").rglob("*.html")]):
    text = file.read_text(encoding="utf-8")
    if re.search(r"^generated: true$", text, re.M):
        continue
    where = file.relative_to(ROOT)
    for number, line in enumerate(text.splitlines(), 1):
        if "—" in line:
            problems.append(f"{where}:{number}: em dash")
        if file.name != "upgrade.md":
            if HISTORY.search(line):
                problems.append(f"{where}:{number}: history: {HISTORY.search(line).group(0)}")
            for found in OTHER.findall(line):
                problems.append(f"{where}:{number}: {found}; write {{{{ version }}}}")
for file in sorted((ROOT / "src/examples").rglob("*.yaml")):
    for found in set(re.findall(r"virtrigaud/[a-z-]+:(v[\w.]+)", file.read_text())):
        if found != version:
            problems.append(f"{file.relative_to(ROOT)}: image {found}, but the site describes {version}")

for problem in sorted(set(problems)):
    print(problem)
print(f"{len(pages)} pages checked, {len(set(problems))} problems")
sys.exit(1 if problems else 0)
