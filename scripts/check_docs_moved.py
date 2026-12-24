#!/usr/bin/env python3
"""Check the links into the docs after a page was split.

Build first (``make docs-build``), then run this from the repo root. It reads
``site/`` and reports:

- an entry of ``docs/javascripts/moved.js`` whose new page or #anchor is missing,
  or whose old #anchor still exists on the old page (then it does nothing);
- a docs link in the app (frontend and Python) whose page or #anchor is missing
  and that ``moved.js`` does not send on;
- a page in the menu without an icon, or with one that Zensical doesn't have,
  and icons of groups that are of an older menu (``scripts/docs_menu_icons.py``).
"""
from __future__ import annotations

import re
import sys
import tomllib
from importlib.util import find_spec
from pathlib import Path

import docs_menu_icons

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


def menu(items) -> list[str]:
    """The pages of the menu."""
    out = []
    for item in items:
        for entry in [item] if isinstance(item, str) else item.values():
            out += [entry] if isinstance(entry, str) else menu(entry)
    return out


def bad_icons() -> list[str]:
    nav = tomllib.loads((ROOT / "zensical.toml").read_text())["project"]["nav"]
    spec = find_spec("zensical_ui")
    icons = Path(spec.submodule_search_locations[0]) / "templates/.icons" if spec else None
    errors = []
    for page in menu(nav):
        head = re.match(r"---\n(.*?)\n---\n", (ROOT / "docs" / page).read_text(), re.S)
        icon = head and re.search(r"^icon: *(\S+)", head[1], re.M)
        if not icon:
            errors.append(f"{page}: has no icon, every page in the menu needs one")
        elif icons and not (icons / f"{icon[1]}.svg").exists():
            errors.append(f"{page}: Zensical has no icon {icon[1]}")
    if icons and docs_menu_icons.CSS.read_text() != docs_menu_icons.css():
        errors.append("The menu has changed: run scripts/docs_menu_icons.py")
    return errors


def main() -> int:
    text = (ROOT / "docs/javascripts/moved.js").read_text()
    moved = {
        page: dict(re.findall(r'"([^"]+)": "([^"]+)"', body))
        for page, body in re.findall(r'^  "([^"]+)": \{\n(.*?)^  \},', text, re.S | re.M)
    }
    errors = bad_icons()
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
    print("\n".join(errors) or "All links into the docs lead somewhere.")
    return bool(errors)


if __name__ == "__main__":
    sys.exit(main())
