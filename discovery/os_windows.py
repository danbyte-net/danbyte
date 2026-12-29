"""The platform a Windows host belongs on (#451), beside ``os_platform`` for
Linux.

The release comes from Microsoft's product table
(``vulnerabilities.msrc_products.resolve_fact``: the build and whether the host
is a server), so that the platform and the CVEs never call one host two things.

**One platform for each release**: ``Windows 11 24H2``, ``Windows Server 2022``.
Support ends per release, and so do the target version and the end-of-life
mapping. ``Windows 11 24H2`` and ``22H2`` on one platform could have only one
date. A tenant that has a general ``Windows 11`` or ``Windows Server`` and none
for the release keeps using that one, and a host on it is left alone.

Microsoft supports the Enterprise and Education editions of a client release a
year longer, and the LTSC releases for much longer. They get their own platform,
``Windows 11 24H2 Enterprise``, or the tenant's plain one while that has no
end-of-life mapping. Desktop Experience and Server Core of a server share one.

A build that is not in the table gets what the host says by itself: the release
of a client (``Windows 11 21H2``) or the year of a server. If the build and the
host contradict each other about the release, only ``Windows 11`` is left. If
they contradict each other about more than that, nothing is suggested.
"""
from __future__ import annotations

import re
from dataclasses import dataclass

from django.utils.text import slugify

CLIENT = "windows"
SERVER = "windows-server"
PRODUCTS = (CLIENT, SERVER)

#: Edition ids (``CurrentVersion\\EditionID``) by how long Microsoft supports them.
_ENTERPRISE = ("enterprise", "education", "serverrdsh")
_LTSC = ("enterprises", "enterprisesn", "enterpriseseval")
_IOT_LTSC = ("iotenterprises", "iotenterprisesk")
_CONSUMER = ("professional", "core")
#: Releases that end on one day for every edition.
_ONE_END = {("10", "22H2")}

_CLIENT_RELEASE = re.compile(r"^(?:\d\dH[12]|\d{4})$")
_YEAR = re.compile(r"\b(20\d\d)( ?r2)?\b", re.I)
_HALF = re.compile(r"\b(\d\dh[12])\b", re.I)
_MAJOR = re.compile(r"\bwin(?:dows)?[ -]?(xp|vista|7|8\.1|8|10|11)\b", re.I)
_OLD_RELEASE = re.compile(r"\b(1[5-9]0[0-9]|2004)\b")


@dataclass(frozen=True)
class WindowsTarget:
    #: ``Windows 11`` or ``Windows Server``: the general platform's name.
    label: str
    #: ``24H2``, ``2022``, ``2012 R2``; blank when it is not known.
    release: str
    name: str
    slug: str
    eol_product: str
    eol_cycle: str
    #: ``Windows 11 24H2`` for ``Windows 11 24H2 Enterprise``.
    plain: str
    server: bool = False
    #: The cycles of the release, whatever the edition: ``11-24h2``.
    root: str = ""
    manufacturer: str = "Microsoft"

    @property
    def key(self) -> str:
        """What an Ignore is about: the release, not the monthly update."""
        return self.name


def _edition(edition: str) -> tuple[str, str]:
    """``(words after the release, end-of-life suffix)``; the suffix is blank
    when the edition is not one we know."""
    e = (edition or "").strip().lower()
    if e in _IOT_LTSC:
        return "IoT Enterprise LTSC", "iot-lts"
    if e in _LTSC:
        return "Enterprise LTSC", "e-lts"
    if e.startswith(_ENTERPRISE) or e.startswith("iotenterprise"):
        return "Enterprise", "e"
    if e.startswith(_CONSUMER):
        return "", "w"
    return "", ""


def _is_server(fact) -> bool | None:
    kind = (fact.installation_type or "").strip().lower()
    if kind in ("server", "server core"):
        return True
    if kind == "client":
        return False
    text = f"{fact.pretty_name} {fact.edition}".lower()
    if "server" in text:
        return True
    return False if "windows" in text else None


def _release(fact) -> tuple[bool, str, str] | None:
    """``(server, major, release)`` of the host, from the table, else from what
    it says about itself."""
    from vulnerabilities.msrc_products import FAMILIES, resolve_fact

    got = resolve_fact(fact)
    server = _is_server(fact)
    if got.family:
        fam = FAMILIES[got.family]
        if fam.server:
            half = _HALF.search(fam.label)
            r2 = " R2" if fam.key.endswith("_r2") else ""
            return True, "Server", half[1].upper() if half else f"{fam.year}{r2}"
        return False, "11" if fam.key.startswith("windows_11") else "10", fam.release
    build = (fact.build or "").strip()
    if server is None or not build.isdecimal():
        return None
    lines = {f.line.rsplit(".", 1)[1] for f in FAMILIES.values() if f.server == server}
    text = (fact.pretty_name or "").lower()
    if server:
        years = {m[1] + (" R2" if m[2] else "") for m in _YEAR.finditer(text)}
        if "hci" in text or "azure" in text or len(years) != 1 or build in lines:
            return None
        return True, "Server", years.pop()
    if int(build) < 10240 or "windows" not in text:
        return None
    major = "11" if int(build) >= 22000 else "10"
    shown = (fact.display_version or "").strip().upper()
    known = build not in lines and _CLIENT_RELEASE.match(shown)
    return False, major, shown if known else ""


def target(fact, catalog: dict) -> WindowsTarget | None:
    """The platform the facts of a Windows host point at, or None."""
    got = _release(fact)
    if got is None:
        return None
    server, major, release = got
    if server:
        name = f"Windows Server {release}"
        root = release.lower().replace(" ", "-")
        cycles = (root, f"{root}-ac")
        label, product, plain = "Windows Server", SERVER, name
    else:
        label = f"Windows {major}"
        words, suffix = _edition(fact.edition)
        if (major, release) in _ONE_END:
            words = "" if suffix in ("w", "e") else words
        plain = f"{label} {release}".strip()
        name = f"{plain} {words}".strip() if release else label
        root = f"{major}-{release.lower()}" if release else ""
        # Without an edition only a cycle that holds for all of them is certain.
        cycles = (root, f"{root}-{suffix}") if suffix else (root,)
        product = CLIENT
    names = {str(r.get("name", "")).lower(): r.get("name", "")
             for r in getattr(catalog.get(product), "releases", None) or []}
    cycle = next((names[c] for c in cycles if c and c in names), "")
    return WindowsTarget(
        label=label, release=release, name=name[:128], slug=slugify(name)[:128],
        eol_product=product if cycle else "", eol_cycle=cycle, plain=plain, server=server,
        root=root)


def _plain(text: str) -> str:
    text = re.sub(r"^microsoft\s+", "", " ".join((text or "").lower().split()))
    return re.sub(r"^win(?=\s?\d)\s?", "windows ", text)


def _named(platform, name: str) -> bool:
    return _plain(platform.name) == name.lower() or platform.slug == slugify(name)


def _mapping(platform):
    from compliance.eol import mapping_of

    m = mapping_of(platform)
    return m if m is not None and m.product in PRODUCTS else None


def fits(platform, t: WindowsTarget) -> bool:
    """Whether ``platform`` already stands for the host: mapped to the release,
    whatever the edition, or named after it or after Windows in general."""
    m = _mapping(platform)
    if m is not None:
        product = SERVER if t.server else CLIENT
        cycle = m.cycle.lower()
        return m.product == product and (
            not t.root or cycle == t.root or cycle.startswith(f"{t.root}-"))
    text = _plain(f"{platform.name} {platform.slug.replace('-', ' ')}")
    if not re.search(r"\bwin(?:dows)?\b|\bwin\d", text):
        return False
    halves = {h.upper() for h in _HALF.findall(platform.name)}
    if ("server" in text) != t.server:
        # A plain "Windows" covers both.
        return _plain(platform.name) == "windows"
    if t.server:
        years = {y + (" R2" if r2 else "") for y, r2 in _YEAR.findall(platform.name)}
        return t.release in (years or halves) if years or halves else True
    if halves and t.release and t.release not in halves:
        return False
    majors = {m.lower() for m in _MAJOR.findall(platform.name)}
    if majors and t.label.split()[-1] not in majors:
        return False
    old = set(_OLD_RELEASE.findall(platform.name))
    return not (old and t.release and t.release not in old)


def find_platform(platforms, t: WindowsTarget):
    """The tenant's platform for the host, best first: mapped to its end-of-life
    cycle, named after the release, a general one. None when there is none."""
    if t.eol_cycle:
        for p in platforms:
            m = _mapping(p)
            if m is not None and (m.product, m.cycle) == (t.eol_product, t.eol_cycle):
                return p
    for name in dict.fromkeys((t.name, t.plain)):
        for p in platforms:
            m = _mapping(p)
            # One with the dates of another edition would show the wrong ones.
            if _named(p, name) and (m is None or m.cycle == t.eol_cycle or not t.eol_cycle):
                return p
    for p in platforms:
        if _named(p, t.label) and fits(p, t):
            return p
    return None


def per_release(platform) -> bool:
    """The platform names one release, so that one end-of-life cycle fits it."""
    return bool(_HALF.search(platform.name) or _YEAR.search(platform.name)
                or _OLD_RELEASE.search(platform.name))
