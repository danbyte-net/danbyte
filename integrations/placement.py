"""Decide which Site a synced host or VM belongs to.

The hypervisor already knows where things sit - a datacenter, some folders, a
cluster, a host. This turns that **placement path** into a Danbyte Site, using
the operator's rules first and the hierarchy as the last rule.

Two things it will never do:

* **Invent a Site.** Sites are physical facts the operator owns. A rule points
  at a real Site row; the hierarchy fallback only ever *matches* an existing
  Site by name. An unmatched name places nothing and is reported.
* **Invent a Location.** A rule may point at one the operator created, but the
  hypervisor's folder tree is never minted as Locations - those are physical,
  and folders encode function.

Addresses *are* matchable (``ip`` scope), because the operator asking for
``192.168.110.* = UA`` is describing a real convention: management subnets are
per-site. Both a glob and a CIDR work. A glob only reaches octet boundaries, so anything
that is not a /8, /16 or /24 needs the CIDR form.

Both hypervisors produce the same path shape, so Proxmox gets rules for free:

    {"datacenter": "Lab", "folders": ["Test site", "Linux"],
     "cluster": "cl-01", "host": "esxi-01"}
"""
from __future__ import annotations

import difflib
import fnmatch
import glob
import ipaddress
import logging
import re
from dataclasses import dataclass, field

from danbyte_checks import patterns

log = logging.getLogger(__name__)

# Outermost → innermost. Index is specificity: a host rule beats a folder rule
# beats a cluster rule beats a datacenter rule, whatever their weights.
#
# ``ip`` is the most specific of all: an address names one machine, and an
# operator who writes "10.0.9.* is RS" means it regardless of which folder or
# cluster the machine happens to sit in.
SCOPE_ORDER = ["datacenter", "cluster", "folder", "host", "ip"]

# vCenter's built-in top-level folders. They exist in every inventory and carry
# no operator meaning, so they never appear in a path.
_BUILTIN_FOLDERS = {"vm", "host", "network", "datastore", "Datacenters"}


@dataclass(frozen=True)
class Placement:
    """Where one object should sit, and why - ``reason`` is operator-facing."""

    site: object = None
    location: object = None
    reason: str = ""

    @property
    def ok(self) -> bool:
        return self.site is not None


@dataclass
class PlacementPath:
    """Where the hypervisor says an object sits."""

    datacenter: str = ""
    cluster: str = ""
    host: str = ""
    #: Outermost → innermost, built-ins already stripped.
    folders: list = field(default_factory=list)
    #: Addresses the hypervisor reports for this object, if any.
    ips: list = field(default_factory=list)
    #: ``{scope: [...]}``: other names of the same place a rule may use, shown
    #: beside the first.
    more: dict = field(default_factory=dict)
    #: The same, but only so that older rules keep working.
    also: dict = field(default_factory=dict)
    #: Other names of the datacenter that a site may have.
    site_names: list = field(default_factory=list)

    @property
    def asked(self) -> tuple[str, str]:
        """``(scope, name)`` to ask a person about when nothing places it."""
        for scope in ("datacenter", "cluster", "host"):
            if name := getattr(self, scope):
                return scope, name
        return "cluster", ""

    def values_for(self, scope: str) -> list:
        """Candidate strings for one scope, **innermost first**.

        Folders yield both the bare name and the full path, so a rule can be
        written either way - and they come innermost-first so the closest
        matching ancestor wins.
        """
        if scope == "folder":
            out = []
            for i in range(len(self.folders) - 1, -1, -1):
                out.append(self.folders[i])
                out.append("/".join(self.folders[: i + 1]))
            return out
        if scope == "ip":
            return list(self.ips)
        return [getattr(self, scope, "") or "", *self.more.get(scope, ()),
                *self.also.get(scope, ())]

    def stored(self) -> dict:
        """What a guest keeps of it: ``shown``, the names to pick from, and
        ``values``, all that a rule is tried on. Per scope."""
        shown = {s: [v for v in (getattr(self, s), *self.more.get(s, ())) if v]
                 for s in ("datacenter", "cluster", "host")}
        shown["folder"] = [str(f) for f in self.folders]
        return {"shown": shown, "values": {
            s: [v for v in self.values_for(s) if v] for s in SCOPE_ORDER}}


class StoredPath:
    """A guest's :meth:`PlacementPath.stored`, to try rules on again."""

    def __init__(self, place: dict):
        self.shown = (place or {}).get("shown") or {}
        self.values = (place or {}).get("values") or {}

    def values_for(self, scope: str) -> list:
        return self.values.get(scope) or []

    def matches(self, scope: str, pattern: str) -> bool:
        return any(_matches(pattern, v, scope=scope) for v in self.values_for(scope))


def found_names(paths, rules) -> dict:
    """``{scope: [{name, count, covered}]}`` over the guests of a source, those
    no rule reaches first."""
    out: dict = {}
    for path in paths:
        covered = resolve(path, rules).ok
        for scope, names in path.shown.items():
            for name in dict.fromkeys(names):
                row = out.setdefault(scope, {}).setdefault(
                    name, {"name": name, "count": 0, "covered": True})
                row["count"] += 1
                row["covered"] &= covered
    return {scope: sorted(rows.values(), key=lambda r: (r["covered"], r["name"].casefold()))
            for scope, rows in out.items()}


def strip_builtin_folders(names) -> list:
    return [n for n in names if n and n not in _BUILTIN_FOLDERS]


def pattern_matches(pattern: str, value: str, *, scope: str = "") -> bool:
    """Glob by default, ``regex:`` for a regular expression, and a CIDR when
    ``scope`` is ``ip``. Shared with the Zabbix adoption rules, so "which site
    does this name belong to" is answered one way everywhere."""
    return _matches(pattern, value, scope=scope)


def _matches(pattern: str, value: str, *, scope: str = "") -> bool:
    pattern = (pattern or "").strip()
    if not pattern or not value:
        return False
    if pattern.startswith("regex:"):
        try:
            return patterns.compile(pattern[6:], patterns.IGNORECASE).search(value) is not None
        except patterns.PatternError as exc:
            # A broken or slow rule matches nothing rather than exploding.
            log.warning("placement rule %r: %s", pattern, exc)
            return False
    if scope == "ip" and "/" in pattern:
        # A glob only reaches octet boundaries - no glob expresses a /22, or
        # any mask that splits an octet. A CIDR says the actual subnet.
        try:
            net = ipaddress.ip_network(pattern, strict=False)
            return ipaddress.ip_address(value) in net
        except ValueError:
            return False  # a malformed rule matches nothing
    return fnmatch.fnmatch(value.lower(), pattern.lower())


def resolve(path: PlacementPath, rules, *, site_by_name=None) -> Placement:
    """Resolve ``path`` to a Site.

    ``rules`` is this source's :class:`VirtPlacementRule` rows (already
    fetched - this runs per object, so it must not query). ``site_by_name`` is
    an optional ``{lowercased name: Site}`` map used for the hierarchy
    fallback; omit it to disable the fallback entirely.
    """
    best = None  # (scope_rank, folder_depth, weight, rule)
    for rule in rules:
        try:
            rank = SCOPE_ORDER.index(rule.scope)
        except ValueError:
            continue  # unknown scope - ignore rather than guess
        for depth, value in enumerate(path.values_for(rule.scope)):
            if not _matches(rule.pattern, value, scope=rule.scope):
                continue
            key = (-rank, depth, rule.weight)
            if best is None or key < best[0]:
                best = (key, rule)
            break  # innermost match for this rule is the one that counts
    if best is not None:
        rule = best[1]
        loc = rule.location if rule.location_id else None
        # A Location only means anything inside its own Site.
        if loc is not None and loc.site_id != rule.site_id:
            loc = None
        return Placement(rule.site, loc, f"rule: {rule.scope} {rule.pattern}")

    # The hierarchy, as the implicit last rule: a Site already named after the
    # datacenter (vCenter) or the cluster (Proxmox).
    if site_by_name:
        for scope, name in (("datacenter", path.datacenter),
                            *(("datacenter", n) for n in path.site_names),
                            ("cluster", path.cluster)):
            name = (name or "").strip().lower()
            site = site_by_name.get(name) if name else None
            if site is not None:
                return Placement(site, None, f"site named after the {scope}")
    return Placement(None, None, "")


def literal(name: str) -> str:
    """The rule pattern that matches ``name`` and nothing else."""
    return glob.escape(name)


def similar_sites(name: str, sites) -> list:
    """The sites that may be the place called ``name``, best first: one has
    the other's name in it, or a code like FRA1 for Frankfurt."""
    place = name.casefold()
    words = [w for w in re.split(r"[^\w]+", place) if len(w) > 3]
    code = re.compile(rf"{re.escape(place[:3])}[\W_]*\d*") if len(place) > 3 else None
    found = []
    for site in sites:
        own = site.name.casefold()
        codes = [own, (getattr(site, "code", "") or "").casefold()]
        if own in place.split(" ") or place in own or (len(own) > 3 and own in place):
            rank = 0
        elif words and words[0] in re.split(r"[^\w]+", own):
            rank = 1
        elif code and any(c and code.fullmatch(c) for c in codes):
            rank = 2
        elif difflib.SequenceMatcher(None, own, place).ratio() > 0.8:
            rank = 3
        else:
            continue
        found.append((rank, own, site))
    return [site for _rank, _own, site in sorted(found, key=lambda f: f[:2])]


def unplaced_warning(path: PlacementPath) -> str:
    """Why nothing matched, and what to do about it."""
    where = path.datacenter or path.cluster or path.host or "this source"
    return (
        f'"{where}": no placement rule matched and no site is named after it '
        f"- add a rule for this source, or create a site with that name"
    )
