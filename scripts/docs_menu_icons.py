#!/usr/bin/env python3
"""Icons for the groups in the menu of the docs.

A page has its icon in its first lines, but Zensical has none for a group without
an index page. This writes them to ``docs/stylesheets/menu-icons.css``, by the
place of the group in ``zensical.toml``. Run it after changing the menu;
``scripts/check_docs_moved.py`` says when it is needed.
"""
from __future__ import annotations

import re
import tomllib
from importlib.util import find_spec
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
CSS = ROOT / "docs/stylesheets/menu-icons.css"

#: As in the sidebar of the app, where it has the group.
GROUPS = {
    "Getting started": "rocket", "Organization": "users", "Planning": "square-kanban",
    "Change sets": "file-stack", "Blueprints": "drafting-compass", "Devices": "server",
    "Device access": "key-round", "Catalog": "book-open", "Device types & roles": "box",
    "Device library": "library", "Racks & cabinets": "container", "Racks": "container",
    "Connections": "cable", "Software & lifecycle": "package", "Vulnerabilities": "shield-alert",
    "Maps": "map", "Site map": "map", "Floor plans": "layout-grid", "Topology": "share-2",
    "Facilities": "zap", "Routing": "route", "VPN": "shield", "Virtualization": "boxes",
    "Monitoring": "activity", "SLAs": "target", "Discovery": "scan-search", "SNMP": "radar",
    "Governance": "shield-check", "Certificates": "file-badge", "Compliance": "shield-check",
    "Customize": "square-stack", "Automation": "workflow", "Zabbix": "monitor-check",
    "PRTG": "monitor-dot", "ServiceNow": "building-2", "Everyday tools": "wrench",
    "Admin": "user-cog", "Reference": "book-text", "API by area": "plug",
    "For developers": "code", "How it works": "cog", "Data model": "database",
    "Design": "palette", "Working on Danbyte": "hammer",
}


def groups(items, at="__nav"):
    """(id of the label, name) of each group without an index page."""
    for n, item in enumerate(items, 1):
        if isinstance(item, str):
            continue
        for name, inside in item.items():
            if isinstance(inside, list):
                if not (isinstance(inside[0], str) and inside[0].endswith("index.md")):
                    yield f"{at}_{n}_label", name
                yield from groups(inside, f"{at}_{n}")


def css() -> str:
    icons = Path(find_spec("zensical_ui").submodule_search_locations[0]) / "templates/.icons/lucide"
    nav = tomllib.loads((ROOT / "zensical.toml").read_text())["project"]["nav"]
    by_icon: dict[str, list[str]] = {}
    every = []
    for label, name in groups(nav):
        if name not in GROUPS:
            raise SystemExit(f"Give the group {name} an icon in scripts/docs_menu_icons.py.")
        by_icon.setdefault(GROUPS[name], []).append(f"#{label}::before")
        every.append(f"#{label}::before")
    out = ["/* Made by scripts/docs_menu_icons.py. */", ",\n".join(every) + " {", '  content: "";',
           "  flex: none;", "  width: 0.9rem;", "  height: 0.9rem;", "  opacity: 0.6;",
           "  background-color: currentcolor;", "  mask: var(--icon) center / contain no-repeat;", "}"]
    for icon, labels in sorted(by_icon.items()):
        svg = re.sub(r"\s+", " ", (icons / f"{icon}.svg").read_text()).strip()
        svg = svg.replace("%", "%25").replace("#", "%23").replace("<", "%3C").replace(">", "%3E").replace('"', "'")
        out.append(",\n".join(labels) + f' {{ --icon: url("data:image/svg+xml,{svg}"); }}')
    return "\n".join(out) + "\n"


if __name__ == "__main__":
    CSS.write_text(css())
