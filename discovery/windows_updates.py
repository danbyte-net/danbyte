"""What Microsoft's data says about a KB, and which hosts have it.

Updates replace each other: a host that lacks a KB is not behind by that. The
build decides, so a host at or past the build a KB brought has it in a newer
update. Microsoft's monthly documents (``Cve.msrc``) name the build and the KB
of every security update per Windows release; updates without a security fix
are in none of them, and then only the list the host gave can answer.

``known()`` reads those documents into two tables, cached until the store takes
in another document. ``verdicts`` is one SQL expression over the hosts' facts.
"""
from __future__ import annotations

import re
from collections import defaultdict
from dataclasses import dataclass, field

from django.core.cache import cache
from django.db.models import Case, CharField, Count, Exists, Max, OuterRef, Q, Value, When

from vulnerabilities.msrc_products import PRODUCTS

from .models import HostUpdate

#: Releases that take the same updates: only the first number differs. A PC on
#: 26300.10251 names its cumulative update 26100.10251.
SHARED = (("26100", "26200", "26300"), ("22621", "22631"),
          ("19041", "19042", "19043", "19044", "19045"), ("18362", "18363"))

_KEY = re.compile(r"^(?:KB)?(\d{4,8})$", re.IGNORECASE)
_BUILD = re.compile(r"^(\d{4,6})\.(\d{1,7})$")

#: ``missing``: the build of the host is older than the one that brought it.
#: ``not_listed``: only that its own list does not have it, no build to go by.
INSTALLED, NEWER, MISSING, NOT_LISTED, UNKNOWN, OTHER = (
    "installed", "newer", "missing", "not_listed", "unknown", "other_release")
LABELS = {INSTALLED: "Installed", NEWER: "In a newer update", MISSING: "Not installed",
          NOT_LISTED: "Not in the host's list", UNKNOWN: "Not known",
          OTHER: "Other Windows release"}


def kb_url(kb: str) -> str:
    return f"https://support.microsoft.com/help/{kb[2:]}" if kb else ""


def shares(line: str) -> tuple[str, ...]:
    """The build lines that take the updates of ``line``."""
    return next((g for g in SHARED if line in g), (line,))


@dataclass
class Known:
    #: ``{"KB5044281": {"20348": 2762}}``: the build a KB brings, per release.
    builds: dict = field(default_factory=dict)
    #: ``{"20348.2762": "KB5044281"}``, only where one KB brings the build.
    kbs: dict = field(default_factory=dict)


def _read() -> Known:
    from vulnerabilities.models import Cve

    # Per build line what the records say: the builds and the KBs of one.
    said: dict[str, set] = defaultdict(set)
    for msrc in Cve.objects.exclude(msrc={}).values_list("msrc", flat=True).iterator():
        for month in (msrc or {}).values():
            for key, p in ((month or {}).get("products") or {}).items():
                if key in PRODUCTS and p.get("fixed") and p.get("kbs"):
                    said[PRODUCTS[key].line].add((tuple(p["fixed"]), tuple(p["kbs"])))
    builds: dict[str, dict[str, int]] = defaultdict(dict)
    by_build: dict[str, set] = defaultdict(set)
    for line, entries in said.items():
        release = line.rsplit(".", 1)[1]
        # One build and one KB belong together. Where a month has two of each
        # (a hotpatch beside the cumulative update) nobody says which is whose.
        for fixed, kbs in entries:
            if len(fixed) != 1 or len(kbs) != 1:
                continue
            ubr = fixed[0].rsplit(".", 1)[1]
            if not ubr.isdecimal():
                continue
            kb = f"KB{kbs[0]}"
            have = builds[kb].get(release)
            builds[kb][release] = int(ubr) if have is None else min(have, int(ubr))
            by_build[f"{release}.{int(ubr)}"].add(kb)
    return Known(dict(builds), {b: next(iter(k)) for b, k in by_build.items() if len(k) == 1})


def known() -> Known:
    """Microsoft's builds and KBs. Read again once another document is stored."""
    from vulnerabilities.models import MsrcMonth

    at = MsrcMonth.objects.aggregate(n=Count("pk"), at=Max("read_at"))
    if not at["n"]:
        return Known()
    stamp = f"{at['n']}:{at['at'].isoformat()}"
    got = cache.get("discovery:kb-builds")
    if got and got[0] == stamp:
        return Known(*got[1:])
    found = _read()
    cache.set("discovery:kb-builds", (stamp, found.builds, found.kbs), 7 * 86_400)
    return found


def kb_of(build: str, data: Known) -> str:
    """The KB of a cumulative update that names only its build."""
    m = _BUILD.match(build or "")
    if not m:
        return ""
    found = {data.kbs[b] for b in (f"{r}.{int(m[2])}" for r in shares(m[1])) if b in data.kbs}
    exact = data.kbs.get(f"{m[1]}.{int(m[2])}")
    return exact or (found.pop() if len(found) == 1 else "")


@dataclass
class Update:
    """One update as the pages name it: a KB, or a cumulative update by build."""

    kb: str = ""
    build: str = ""
    #: ``{release: ubr}``: the build that brought it. Empty when nobody knows.
    builds: dict = field(default_factory=dict)

    @property
    def key(self) -> str:
        return self.kb or self.build

    def rows(self) -> Q:
        """The stored updates that are this one."""
        q = Q(kb=self.kb) if self.kb else Q(build=self.build)
        named = {f"{r}.{ubr}" for line, ubr in self.builds.items() for r in shares(line)}
        return q | Q(kb="", build__in=sorted(named)) if named else q


def update_for(text: str, data: Known | None = None) -> Update | None:
    """The update ``KB5044281``, ``5044281`` or ``26100.2033`` names."""
    text = (text or "").strip()
    data = data or known()
    if m := _KEY.match(text):
        kb = f"KB{m[1]}"
        return Update(kb=kb, builds=dict(data.builds.get(kb) or {}))
    if m := _BUILD.match(text):
        build = f"{m[1]}.{int(m[2])}"
        if kb := kb_of(build, data):
            return Update(kb=kb, builds=dict(data.builds[kb]))
        return Update(build=build, builds={r: int(m[2]) for r in shares(m[1])})
    return None


def verdicts(facts, update: Update):
    """``facts`` (HostOsFact rows) with ``verdict`` for one update."""
    mine = HostUpdate.objects.filter(update.rows(), tenant=OuterRef("tenant"))
    whens = [When(Exists(mine.filter(device=OuterRef("device"))), then=Value(INSTALLED)),
             When(Exists(mine.filter(virtual_machine=OuterRef("virtual_machine"))),
                  then=Value(INSTALLED))]
    if update.builds:
        past, behind = Q(pk__in=[]), Q(pk__in=[])
        for release, ubr in update.builds.items():
            past |= Q(build=release, ubr__gte=ubr)
            behind |= Q(build=release, ubr__lt=ubr)
        whens += [When(past, then=Value(NEWER)), When(behind, then=Value(MISSING)),
                  When(~Q(build="") & ~Q(build__in=list(update.builds)), then=Value(OTHER))]
    whens.append(When(updates_read_at__isnull=False, then=Value(NOT_LISTED)))
    return facts.annotate(verdict=Case(*whens, default=Value(UNKNOWN),
                                       output_field=CharField()))


__all__ = ["LABELS", "Known", "Update", "kb_of", "kb_url", "known", "shares",
           "update_for", "verdicts"]
