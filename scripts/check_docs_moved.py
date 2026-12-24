#!/usr/bin/env python3
"""Check the links into the docs after a page was split.

Build first (``make docs-build``), then run this from the repo root. It reads
``site/`` and reports:

- an entry of ``docs/javascripts/moved.js`` whose new page or #anchor is missing,
  or whose old #anchor still exists on the old page (then it does nothing);
- a docs link in the app (frontend and Python) whose page or #anchor is missing
  and that ``moved.js`` does not send on.
"""
from __future__ import annotations

import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SITE = ROOT / "site"
APP = ("frontend/src", "core", "api", "monitoring", "integrations", "auth_api", "jobs")
LINK = re.compile(
    r"\b(?:features|dcim|monitoring|reference|access|getting-started|models|architecture)"
    r"/(?:[a-z0-9-]+/)+(?:#[a-z0-9_-]+)?"
)


def ids(page: str) -> set[str] | None:
    path = SITE / page / "index.html"
    if not path.exists():
        return None
    return set(re.findall(r'\bid="?([^"\s>]+)', path.read_text()))


def missing(link: str) -> bool:
    page, _, anchor = link.partition("#")
    found = ids(page)
    return found is None or bool(anchor and anchor not in found)


def main() -> int:
    text = (ROOT / "docs/javascripts/moved.js").read_text()
    moved = {
        page: dict(re.findall(r'"([^"]+)": "([^"]+)"', body))
        for page, body in re.findall(r'^  "([^"]+)": \{\n(.*?)^  \},', text, re.S | re.M)
    }
    errors = []
    for page, sections in moved.items():
        here = ids(page) or set()
        for anchor, target in sections.items():
            if missing(target):
                errors.append(f"moved.js: {page}#{anchor} goes to {target}, which is missing")
            if anchor in here:
                errors.append(f"moved.js: {page}#{anchor} still exists, drop the entry")
    for base in APP:
        for path in (ROOT / base).rglob("*"):
            if path.suffix not in (".ts", ".tsx", ".py", ".json") or ".test." in path.name:
                continue
            for link in LINK.findall(path.read_text()):
                page, _, anchor = link.partition("#")
                # Only links to a page the docs have: other paths look the same.
                if ids(page) is None or not missing(link):
                    continue
                if anchor not in moved.get(page, {}):
                    errors.append(f"{path.relative_to(ROOT)}: {link} is missing")
    for path in (ROOT / "docs").rglob("*.md"):
        # A menu where only some pages have an icon looks unfinished.
        if re.match(r"---\n(?:(?!---).*\n)*?icon: ", path.read_text()):
            errors.append(f"{path.relative_to(ROOT)}: no icon, the menu is text only")
    print("\n".join(errors) or "All links into the docs lead somewhere.")
    return bool(errors)


if __name__ == "__main__":
    sys.exit(main())
