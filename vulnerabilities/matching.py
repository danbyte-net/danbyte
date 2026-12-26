"""Match the store against a tenant's inventory (#451).

``recompute(tenant)`` builds the tenant's current match set in memory and
diffs it against the open ``VulnerabilityMatch`` rows, streamed from a
server-side cursor: new ones are inserted (``first_seen_at``), still-matching
ones are updated only when ``version``/``confidence``/``priority`` or
``excepted`` (from the tenant's active exceptions) changed, vanished ones
resolved (``resolved_at``). A run that finds nothing new writes no match row
(#521); a full run records when it evaluated the tenant
(``VulnerabilityTenantState.evaluated_at``), which the API reports as an open
match's ``last_seen_at`` when it is later than the row's own. Each written
row carries its priority ``rank`` and the record's ``cvss_score`` (the match
list's order), and the records whose matches were written get their counts
refreshed (:mod:`vulnerabilities.record_stats`, #520). Bulk statements
only, so the query count does not grow with the inventory; a per-tenant
advisory lock keeps two recomputes from interleaving.

What runs where comes from the SBOM's query (``api.sbom.what_runs_where``):
each device and VM with its platform (its own, else its device type's), its
device type and its installs. A platform mapping tests the host's
``software_version``; an application mapping tests each install's
``version``; device type mappings are hardware context only. A distro
package (deb, rpm, apk) also takes the host's release and, for Debian and
Ubuntu, the source package name (``package_target``): OSV writes those
advisories per release and per source package.

Packages discovery read from a host (``discovery.HostPackage``, #451 B2)
are a third source, ``via="package"``, with no mapping: each current
package is tested under the OSV name its advisories use (the source package
for Debian and Ubuntu) at the release its host reported. Only while
Discovery is on for the tenant, and only packages some stored record names
- one query finds those (``_package_rows``), one more their records, so the
cost does not grow with the packages nobody advises.

Windows hosts discovery read are a fourth source, ``via="os_build"``, with
neither a mapping nor a package: the host's build (``10.0.20348.2849``) is
tested against the fixed builds Microsoft lists for its product
(:mod:`vulnerabilities.msrc_products`, ``evaluate.match_msrc``). A host
whose product or UBR is not known gets no match. Also only while Discovery
is on for the tenant. Where a platform is mapped to Windows as well, this
answer replaces the mapping's: one row for a CVE and a host, which keeps the
mapping (the platform's page, facet and exceptions go by it).

A package linked to an application (its ``package_names``) and that
application's own mapping never both report one record on one host: where
an advisory for the host's package names the record, the package decides
and the application match is dropped (``_drop_covered``).

A version a service scan read from a banner (``InstalledSoftware.
version_source``) is the upstream one: a distribution's fixes do not show in
it. Such a match has the confidence ``banner``. Where the banner names the
package's revision (Debian and Ubuntu SSH), the distribution's advisories judge
every record they name; where a package inventory read that package on the
host, the package does.

``objects`` narrows a run to some hosts (a version, platform or install
changed); ``cves`` to some records. Either way only the rows inside the scope
are diffed.
"""
from __future__ import annotations

import logging
import re
import zlib
from collections import defaultdict
from collections.abc import Iterable

from django.db import connection, transaction
from django.db.models import Exists, F, OuterRef, Q, Value
from django.db.models.functions import Greatest
from django.utils import timezone
from django.utils.text import slugify

from api.package_ids import render_purl

from . import evaluate, priority, record_stats
from .exceptions import Resolver
from .identifiers import (
    DISTRO_TYPES,
    cve_named,
    distro_release,
    ecosystem_release,
    platform_release,
    purl_key,
    purl_qualifiers,
    purl_version,
)
from .models import (
    Cve,
    CveProduct,
    ProductMapping,
    VulnerabilityMatch,
    VulnerabilityPolicy,
    VulnerabilityTenantState,
)
from .versions import resolve_scheme

log = logging.getLogger(__name__)

LOCK_CLASS = 451
#: Raised when a release judges differently: a tenant whose matches were made by
#: older rules is matched again once (``record_ids.catch_up``). 1: versions read
#: from a banner, patch levels (9.3p2), distribution records by CVE. 2: Windows
#: by its build, other systems and firmware by plain numbers. 3: a severity
#: without a score counts.
RULES = 3
CHUNK = 2000
_SOURCE_NAME = re.compile(r"^[a-z0-9][a-z0-9.+-]{0,127}$")
_CVE_FIELDS = ("id", "vuln_id", "configurations", "osv", "cvss_score", "cvss_severity", "epss",
               "kev_added", "rejected")


def _lock(tenant_id) -> None:
    key = zlib.crc32(str(tenant_id).encode()) - 2**31
    with connection.cursor() as cur:
        cur.execute("SELECT pg_advisory_xact_lock(%s, %s)", [LOCK_CLASS, key])


def _platform_of_id(host):
    if host.platform_id:
        return host.platform_id
    dt = getattr(host, "device_type", None) if hasattr(host, "device_type_id") else None
    return dt.platform_id if dt is not None else None


def _hosts(tenant, platform_ids: set, app_ids: set, objects: dict | None):
    from api.models import Device, InstalledSoftware, VirtualMachine
    from api.sbom import what_runs_where

    installs = InstalledSoftware.objects.filter(tenant=tenant, application_id__in=app_ids)
    dev_q = (Q(platform_id__in=platform_ids)
             | Q(platform__isnull=True, device_type__platform_id__in=platform_ids)
             | Q(pk__in=installs.filter(device__isnull=False).values("device_id")))
    vm_q = (Q(platform_id__in=platform_ids)
            | Q(pk__in=installs.filter(virtual_machine__isnull=False)
                .values("virtual_machine_id")))
    devices = Device.objects.filter(tenant=tenant).filter(dev_q)
    vms = VirtualMachine.objects.filter(tenant=tenant).filter(vm_q)
    if objects is not None:
        devices = devices.filter(pk__in=list(objects.get("device") or []))
        vms = vms.filter(pk__in=list(objects.get("virtual_machine") or []))
    return what_runs_where(devices, vms, installs)


def _candidates(keys: Iterable[tuple], cve_ids: Iterable[str] | None):
    """``{product key: [Cve]}`` for the mapped product keys."""
    keys = set(keys)
    if not keys:
        return {}
    q = Q()
    for kind, part, vendor, product in keys:
        q |= Q(kind=kind, part=part, vendor=vendor, product=product)
    rows = CveProduct.objects.filter(q, cve__rejected=False)
    if cve_ids is not None:
        rows = rows.filter(cve__vuln_id__in=list(cve_ids))
    by_key: dict[tuple, set] = defaultdict(set)
    for cve_id, kind, part, vendor, product in rows.values_list(
            "cve_id", "kind", "part", "vendor", "product"):
        by_key[(kind, part, vendor, product)].add(cve_id)
    ids = set().union(*by_key.values()) if by_key else set()
    cves = {c.pk: c for c in Cve.objects.filter(pk__in=ids).only(*_CVE_FIELDS)}
    return {k: _once([cves[i] for i in v if i in cves]) for k, v in by_key.items()}


def _once(cves: list) -> list:
    """Without the advisories whose CVEs all speak for themselves here: a DSA
    or USN over five CVEs beside the five records of the same package."""
    names = {c.vuln_id for c in cves}
    names |= {cve_named(n) for n in names}

    def said(c) -> bool:
        if c.configurations or not c.osv:
            return False
        named = [set(a.get("upstream") or ()) for a in c.osv.values()]
        return all(n and c.vuln_id not in n and n <= names for n in named)

    return [c for c in cves if not said(c)]


def _package_rows(tenant, objects, cves) -> list[tuple]:
    """``(pk, device, vm, purl type, match name, version, ecosystem, name)`` of
    the tenant's current inventoried packages that some stored record names
    - none while Discovery is off for the tenant."""
    from discovery.gate import active
    from discovery.models import HostPackage

    if not active(tenant):
        return []
    named = CveProduct.objects.filter(
        kind="purl", part="", vendor=OuterRef("purl_type"), product=OuterRef("match_name"),
        cve__rejected=False)
    if cves is not None:
        named = named.filter(cve__vuln_id__in=list(cves))
    from discovery.models import MATCHED_TYPES

    qs = HostPackage.objects.filter(tenant=tenant, removed_at__isnull=True,
                                    purl_type__in=MATCHED_TYPES).filter(Exists(named))
    if objects is not None:
        qs = qs.filter(Q(device_id__in=list(objects.get("device") or []))
                       | Q(virtual_machine_id__in=list(objects.get("virtual_machine") or [])))
    return list(qs.values_list("pk", "device_id", "virtual_machine_id", "purl_type",
                               "match_name", "match_version", "ecosystem", "name"))


def _package_candidates(tenant, objects, cves) -> dict:
    """``{product key: [Cve]}`` for the inventoried packages in scope, by a
    join rather than one OR term per package."""
    from discovery.models import HostPackage

    have = HostPackage.objects.filter(
        tenant=tenant, removed_at__isnull=True, purl_type=OuterRef("vendor"),
        match_name=OuterRef("product"))
    if objects is not None:
        have = have.filter(Q(device_id__in=list(objects.get("device") or []))
                           | Q(virtual_machine_id__in=list(objects.get("virtual_machine") or [])))
    rows = CveProduct.objects.filter(kind="purl", part="", vendor__in=sorted(DISTRO_TYPES),
                                     cve__rejected=False).filter(Exists(have))
    if cves is not None:
        rows = rows.filter(cve__vuln_id__in=list(cves))
    by_key: dict[tuple, set] = defaultdict(set)
    for cve_id, vendor, product in rows.values_list("cve_id", "vendor", "product"):
        by_key[("purl", "", vendor, product)].add(cve_id)
    ids = set().union(*by_key.values()) if by_key else set()
    found = {c.pk: c for c in Cve.objects.filter(pk__in=ids).only(*_CVE_FIELDS)}
    return {k: _once([found[i] for i in v if i in found]) for k, v in by_key.items()}


_MSRC_CVE_FIELDS = ("id", "vuln_id", "msrc", "cvss_score", "cvss_severity", "epss", "kev_added",
                    "rejected")


def os_build_hosts(tenant, objects=None) -> list[tuple]:
    """``(device id, vm id, HostProduct)`` of the tenant's Windows hosts as
    discovery last read them - none while Discovery is off for the tenant.
    One query; the host must still be in the tenant."""
    from discovery.gate import active
    from discovery.models import HostOsFact

    from .msrc_products import resolve_fact

    if not active(tenant):
        return []
    qs = HostOsFact.objects.filter(tenant=tenant, os_id="windows").filter(
        Q(device__tenant=tenant) | Q(virtual_machine__tenant=tenant))
    if objects is not None:
        qs = qs.filter(Q(device_id__in=list(objects.get("device") or []))
                       | Q(virtual_machine_id__in=list(objects.get("virtual_machine") or [])))
    return [(f.device_id, f.virtual_machine_id, resolve_fact(f)) for f in qs]


def os_build_summary(tenant, kind: str, host, fact) -> dict | None:
    """For a Windows host's package list: which Microsoft product it was
    matched as (or why not) and its open OS-build matches no exception
    covers. One count query; None for a host that is not Windows."""
    from .models import VulnerabilityMatch, VulnerabilitySettings
    from .msrc_products import resolve_fact

    if fact is None or fact.os_id != "windows":
        return None
    hp = resolve_fact(fact)
    enabled = VulnerabilitySettings.objects.filter(pk=1, enabled=True).exists()
    open_ = VulnerabilityMatch.objects.filter(
        tenant=tenant, via="os_build", resolved_at__isnull=True, excepted__isnull=True,
        **{kind: host}).count() if enabled else 0
    return {"product": hp.label, "build": hp.build, "flag": hp.flag, "open": open_}


def _msrc_candidates(keys: set, cves) -> dict:
    """``{product key: [Cve]}`` for Windows product keys."""
    from .msrc_products import KIND, VENDOR

    if not keys:
        return {}
    rows = CveProduct.objects.filter(kind=KIND, part="", vendor=VENDOR,
                                     product__in=sorted(keys), cve__rejected=False)
    if cves is not None:
        rows = rows.filter(cve__vuln_id__in=list(cves))
    by_key: dict[str, set] = defaultdict(set)
    for cve_id, product in rows.values_list("cve_id", "product"):
        by_key[product].add(cve_id)
    ids = set().union(*by_key.values()) if by_key else set()
    found = {c.pk: c for c in Cve.objects.filter(pk__in=ids).only(*_MSRC_CVE_FIELDS)}
    return {k: [found[i] for i in v if i in found] for k, v in by_key.items()}


def _platform_of(host):
    if host.platform_id:
        return host.platform
    dt = getattr(host, "device_type", None) if hasattr(host, "device_type_id") else None
    return dt.platform if dt is not None else None


def package_target(m, host, purl: str, version: str) -> tuple[str, str, tuple | None]:
    """``(package, version, release)`` the OSV test uses for mapping ``m``
    on ``host``; ``purl`` is the install's (or platform's) package URL.

    For a distro package (deb, rpm, apk) the release comes from the purl's
    ``distro=`` qualifier, else the platform's purl, else the platform's
    name and the host's version (:mod:`vulnerabilities.identifiers`). Debian
    and Ubuntu advisories name the source package: a deb purl's
    ``upstream=`` qualifier (``upstream=openssl`` or ``openssl@<version>``)
    gives it, otherwise the mapped name is taken as is."""
    if m.kind != "purl" or m.vendor not in DISTRO_TYPES:
        return m.product, version, None
    namespace, _, name = m.product.rpartition("/")
    quals = {}
    if purl and (purl_key(purl) or ("",))[0] == m.vendor:
        quals = purl_qualifiers(purl)
    release = distro_release(m.vendor, namespace, quals.get("distro"))
    if release is None:
        plat = _platform_of(host)
        if plat is not None:
            own = host.software_version or ""
            plat_purl = render_purl(plat.purl_template, version=own, os_version=own)
            release = (distro_release(m.vendor, namespace,
                                      purl_qualifiers(plat_purl).get("distro"))
                       or platform_release(m.vendor, namespace, plat.name, own))
    product = m.product
    upstream = quals.get("upstream", "") if m.vendor == "deb" else ""
    if upstream and namespace:
        src, _, src_version = upstream.partition("@")
        src = src.strip().lower()
        if src != name and _SOURCE_NAME.match(src):
            product = f"{namespace}/{src}"
            version = src_version.strip()[:128] or version
    return product, version, release


def _platform_ids(windows) -> dict:
    """``{host id: platform id}``, a device's own or its type's."""
    from api.models import Device, VirtualMachine

    out = {pk: own or typed for pk, own, typed in Device.objects.filter(
        pk__in=[d for d, *_ in windows if d]).values_list(
        "pk", "platform_id", "device_type__platform_id")}
    out.update(VirtualMachine.objects.filter(
        pk__in=[v for _d, v, _ in windows if v]).values_list("pk", "platform_id"))
    return out


def is_windows(m) -> bool:
    return (m.kind, m.part, m.vendor) == ("cpe", "o", "microsoft") \
        and m.product.startswith("windows")


class _Stand:
    """A mapping as one install is tested: as mapped with the version of a
    banner, or as the distribution's package. ``decided``: the package whose
    advisories decide for the records they name."""

    def __init__(self, m, *, purl_key=None, decided=None):
        self.decided = decided
        self.pk, self.platform_id, self.application_id = m.pk, m.platform_id, m.application_id
        if purl_key is None:
            self.kind, self.part, self.vendor, self.product = (
                m.kind, m.part, m.vendor, m.product)
            self.scheme = m.scheme
        else:
            self.kind, self.part = "purl", ""
            self.vendor, self.product = purl_key
            self.scheme = resolve_scheme("auto", "purl", "", *purl_key)
        self.banner = purl_key is None


class _Banners:
    """How installs whose version is a banner's are tested."""

    def __init__(self, tenant):
        from api.models import InstalledSoftware
        from discovery.gate import active
        from discovery.models import HostPackage

        rows = InstalledSoftware.objects.filter(tenant=tenant, version_source="banner")
        keys = {purl_key(p) for p in rows.exclude(purl="").values_list(
            "purl", flat=True).distinct()} - {None}
        #: Packages the store has advisories of.
        self.known = {(v, p) for v, p in keys if CveProduct.objects.filter(
            kind="purl", vendor=v, product=p).exists()}
        #: ``(device, VM, name)`` of the packages an inventory read.
        self.read = set()
        names = {slugify(n) for n in rows.values_list("application__name", flat=True).distinct()}
        if names and active(tenant):
            q = Q()
            for n in names:
                q |= Q(match_name=n) | Q(match_name__endswith=f"/{n}")
            self.read = {(d, v, name.rpartition("/")[2]) for d, v, name in
                         HostPackage.objects.filter(q, tenant=tenant, removed_at__isnull=True)
                         .values_list("device_id", "virtual_machine_id", "match_name")}

    def of(self, inst, host_key, ms) -> list:
        """The mappings to test ``inst`` by, in place of ``ms``."""
        if (*host_key, slugify(inst.application.name)) in self.read:
            return []
        key = purl_key(inst.purl) if inst.purl else None
        if key not in self.known:
            return [_Stand(m) for m in ms]
        return [_Stand(ms[0], purl_key=key),
                *(_Stand(m, decided=("purl", "", *key)) for m in ms)]


def _targets(tenant, by_platform, by_app, hardware, os_of, objects, counts=None,
             banners=None):
    """``(mapping, host key, install id, version, hardware, platforms, via,
    package, release)`` for every mapping on every host in scope."""
    devices, vms = _hosts(tenant, set(by_platform), set(by_app), objects)
    for kind, hosts in (("device", devices), ("virtual_machine", vms)):
        for host in hosts:
            if counts is not None:
                counts["hosts"] += 1
            host_key = (host.pk, None) if kind == "device" else (None, host.pk)
            hw = None
            if kind == "device" and host.device_type_id in hardware:
                hw = frozenset(hardware[host.device_type_id])
            pid = _platform_of_id(host)
            plats = os_of.get(pid)
            own = host.software_version or ""
            platform_ms = by_platform.get(pid, ())
            if platform_ms and own.strip():
                plat = _platform_of(host)
                purl = render_purl(plat.purl_template, version=own, os_version=own) if plat else ""
                for m in platform_ms:
                    product, version, release = package_target(
                        m, host, purl, own.strip()[:128])
                    yield (m, host_key, None, version, hw, plats, "platform", product,
                           release)
            for inst in host.installed_software.all():
                ms = by_app.get(inst.application_id, ())
                if not ms or not (inst.version or "").strip():
                    continue
                purl = render_purl(inst.purl or inst.application.purl_template,
                                   version=inst.version, os_version=own)
                if banners is not None and inst.version_source == "banner" \
                        and not inst.observed_version:
                    ms = banners.of(inst, host_key, ms)
                    if ms and not ms[0].banner:
                        package, *ms = ms
                        product, version, release = package_target(
                            package, host, inst.purl, purl_version(inst.purl))
                        yield (package, host_key, inst.pk, version, hw, plats, "application",
                               product, release)
                for m in ms:
                    product, version, release = package_target(
                        m, host, purl, inst.version.strip()[:128])
                    yield (m, host_key, inst.pk, version, hw, plats, "application",
                           product, release)


def package_releases() -> dict[tuple, set]:
    """``{product key: releases}`` over every tenant's enabled deb, rpm and
    apk mappings: what the OSV fetch asks for (``fetch.osv_queries``). A
    source package an install names (``upstream=``) is a key of its own; a
    host whose release is unknown adds ``None``."""
    out: dict[tuple, set] = defaultdict(set)
    rows = ProductMapping.objects.filter(enabled=True, kind="purl",
                                         vendor__in=sorted(DISTRO_TYPES)).exclude(
        platform__isnull=True, application__isnull=True)
    by_tenant: dict = defaultdict(lambda: (defaultdict(list), defaultdict(list)))
    for m in rows:
        plat, app = by_tenant[m.tenant_id]
        (plat[m.platform_id] if m.platform_id else app[m.application_id]).append(m)
    for tenant_id, (plat, app) in by_tenant.items():
        for m, *_rest, product, release in _targets(tenant_id, plat, app, {}, {}, None):
            out[(m.kind, m.part, m.vendor, product)].add(release)
    return dict(out)


def recompute(tenant, *, cves: Iterable[str] | None = None,
              objects: dict | None = None) -> dict:
    """Rebuild the tenant's matches; returns counts. ``cves``: vuln ids to
    limit the run to. ``objects``: ``{"device": ids, "virtual_machine": ids}``."""
    counts = {"created": 0, "unchanged": 0, "updated": 0, "resolved": 0, "hosts": 0}
    cves = None if cves is None else set(cves)
    with transaction.atomic():
        _lock(tenant.pk)
        policy = VulnerabilityPolicy.objects.filter(tenant=tenant).first()
        mappings = list(ProductMapping.objects.filter(tenant=tenant, enabled=True))
        by_platform: dict = defaultdict(list)
        by_app: dict = defaultdict(list)
        hardware: dict = defaultdict(set)
        for m in mappings:
            if m.device_type_id:
                if m.kind == "cpe" and m.part == "h":
                    hardware[m.device_type_id].add((m.vendor, m.product))
            elif m.platform_id:
                by_platform[m.platform_id].append(m)
            elif m.application_id:
                by_app[m.application_id].append(m)
        matching = [m for ms in (*by_platform.values(), *by_app.values()) for m in ms]
        os_of = {pid: frozenset((m.part, m.vendor, m.product) for m in ms if m.kind == "cpe")
                 for pid, ms in by_platform.items()}

        desired: dict[tuple, tuple] = {}
        resolver = Resolver(tenant.pk)
        stats: dict = defaultdict(lambda: defaultdict(set))
        cache: dict = {}
        #: The records a distribution's advisories name, by package.
        named: dict = {}
        levels: dict = {}

        def consider(m, host_key, install_id, version, hw, plats, via, product, release):
            target = evaluate.Target(
                kind=m.kind, part=m.part, vendor=m.vendor, product=product,
                scheme=m.scheme, version=version, hardware=hw,
                platforms=plats or None, release=release)
            decided = getattr(m, "decided", None)
            if decided is not None and decided not in named:
                named[decided] = {cve_named(c.vuln_id) for c in candidates.get(decided, ())}
            for cve in candidates.get((m.kind, m.part, m.vendor, product), ()):
                if decided is not None and cve.vuln_id in named[decided]:
                    continue
                ck = (cve.pk, target)
                if ck not in cache:
                    cache[ck] = evaluate.match(cve.configurations, cve.osv, target)
                conf, flags = cache[ck]
                for f in flags:
                    stats[m.pk][f].add(cve.pk)
                if conf is None and evaluate.NOT_COMPARED & flags:
                    stats[m.pk]["not_compared"].add(cve.pk)
                if conf is None:
                    continue
                if getattr(m, "banner", False):
                    conf = "banner"
                if cve.pk not in levels:
                    levels[cve.pk] = priority.of_cve(cve, policy)
                excepted = resolver.covering(cve.pk, *host_key, m.platform_id,
                                             m.application_id) if resolver else None
                desired[(cve.pk, *host_key, m.pk, install_id, None)] = (
                    target.version, conf, levels[cve.pk], via, excepted, cve.cvss_score)

        def consider_package(pk, device_id, vm_id, ptype, name, version, ecosystem,
                             _binary=""):
            key = ("purl", "", ptype, name)
            target = evaluate.Target(
                kind="purl", part="", vendor=ptype, product=name,
                scheme=resolve_scheme("auto", "purl", "", ptype, name), version=version,
                release=ecosystem_release(ecosystem) if ecosystem else None)
            for cve in pkg_candidates.get(key, ()):
                ck = (cve.pk, target)
                if ck not in cache:
                    cache[ck] = evaluate.match(cve.configurations, cve.osv, target)
                conf = cache[ck][0]
                if conf is None:
                    continue
                if cve.pk not in levels:
                    levels[cve.pk] = priority.of_cve(cve, policy)
                excepted = resolver.covering(cve.pk, device_id, vm_id, None, None) \
                    if resolver else None
                desired[(cve.pk, device_id, vm_id, None, None, pk)] = (
                    target.version, conf, levels[cve.pk], "package", excepted,
                    cve.cvss_score)

        items = list(_targets(tenant, by_platform, by_app, hardware, os_of, objects, counts,
                              _Banners(tenant)))
        source_keys = {(item[0].kind, item[0].part, item[0].vendor, item[7]) for item in items}
        candidates = _candidates({*(m.product_key for m in matching), *source_keys}, cves)
        for item in items:
            consider(*item)
        pkg_rows = _package_rows(tenant, objects, cves)
        pkg_candidates = _package_candidates(tenant, objects, cves) if pkg_rows else {}
        for row in pkg_rows:
            consider_package(*row)
        counts["covered"] = _drop_covered(tenant, desired, pkg_rows, pkg_candidates)

        windows = [h for h in os_build_hosts(tenant, objects) if not h[2].flag]
        counts["windows_hosts"] = len(windows)
        if windows:
            msrc_candidates = _msrc_candidates(
                {k for *_ids, hp in windows for k in hp.keys}, cves)
            by_build = {pid: sorted(own, key=lambda m: str(m.pk))
                        for pid, ms in by_platform.items()
                        if (own := [m for m in ms if is_windows(m)])}
            platform_of = _platform_ids(windows) if by_build else {}
            for device_id, vm_id, hp in windows:
                mapped = by_build.get(platform_of.get(device_id or vm_id), ())
                seen = {c.pk: c for k in hp.keys for c in msrc_candidates.get(k, ())}
                for cve in seen.values():
                    ck = ("msrc", cve.pk, hp.keys, hp.line, hp.ubr)
                    if ck not in cache:
                        cache[ck] = evaluate.match_msrc(cve.msrc, hp.keys, hp.line, hp.ubr)
                    conf, flags = cache[ck]
                    if conf is not None or not flags:
                        # Microsoft's answer for this build, not the mapping's.
                        for m in mapped:
                            desired.pop((cve.pk, device_id, vm_id, m.pk, None, None), None)
                    if conf is None:
                        continue
                    if cve.pk not in levels:
                        levels[cve.pk] = priority.of_cve(cve, policy)
                    excepted = resolver.covering(
                        cve.pk, device_id, vm_id, mapped[0].platform_id if mapped else None,
                        None) if resolver else None
                    desired[(cve.pk, device_id, vm_id, mapped[0].pk if mapped else None,
                             None, None)] = (
                        hp.build, conf, levels[cve.pk], "os_build", excepted,
                        cve.cvss_score)

        full = cves is None and objects is None
        state, _ = VulnerabilityTenantState.objects.get_or_create(tenant=tenant)
        diff = _diff(tenant, desired, cves=cves, objects=objects,
                     seen_before=state.evaluated_at)
        affected = diff.pop("cves")
        counts.update(diff)
        # The per-record counts (#520): a full run checks every record (it
        # writes only the rows that differ), a narrower one the records it
        # wrote matches of.
        counts["record_stats"] = record_stats.refresh(
            tenant.pk, None if full else affected, hosts=objects)
        if full:
            now = timezone.now()
            # One row per tenant: every open match was evaluated just now.
            VulnerabilityTenantState.objects.filter(pk=state.pk).update(
                evaluated_at=now, rules=RULES)
            for m in mappings:
                cand = candidates.get(m.product_key, ()) if not m.device_type_id else ()
                cov = {"candidates": len(cand),
                       **{f: len(stats[m.pk][f])
                          for f in (*evaluate.FLAGS, "not_compared")}}
                if cov != m.coverage or m.matched_at is None:
                    # UPDATE, not save(): bookkeeping stays out of the change log.
                    ProductMapping.objects.filter(pk=m.pk).update(coverage=cov, matched_at=now)
    return counts


def _drop_covered(tenant, desired: dict, pkg_rows, pkg_candidates) -> int:
    """The dedupe rule: an application match is dropped where the host's own
    package of that application answers for the same record.

    A package linked to an application (``Application.package_names``)
    and an application mapping would both judge one CVE on one host - the
    package by its distribution's advisory, the mapping by the upstream
    version. The distribution knows about its backports, so wherever an
    advisory for one of the host's linked packages names the record (match
    or not), the package decides and the application match for that host and
    record is not made (an open one resolves). Returns how many were
    dropped."""
    from api.package_names import matcher_for

    if not pkg_rows or not any(v[3] == "application" for v in desired.values()):
        return 0
    matcher = matcher_for(tenant)
    if not matcher:
        return 0
    covered = set()
    for _pk, device_id, vm_id, ptype, name, _v, _eco, binary in pkg_rows:
        apps = matcher.apps_of(ptype, binary)
        if not apps:
            continue
        for cve in pkg_candidates.get(("purl", "", ptype, name), ()):
            for app_id in apps:
                covered.add((cve_named(cve.vuln_id), device_id, vm_id, app_id))
    if not covered:
        return 0
    from api.models import InstalledSoftware

    install_ids = {k[4] for k, v in desired.items() if v[3] == "application"}
    app_of = dict(InstalledSoftware.objects.filter(pk__in=install_ids).values_list(
        "pk", "application_id"))
    name_of = dict(Cve.objects.filter(pk__in={
        k[0] for k, v in desired.items() if v[3] == "application"}).values_list("pk", "vuln_id"))
    drop = [k for k, v in desired.items() if v[3] == "application"
            and (name_of.get(k[0]), k[1], k[2], app_of.get(k[4])) in covered]
    for k in drop:
        del desired[k]
    return len(drop)


def _diff(tenant, desired: dict, *, cves, objects, seen_before=None) -> dict:
    """Write what differs between ``desired`` (consumed) and the open rows
    in scope. Rows that still match unchanged are not written (#521). The
    open rows are streamed, never held: memory is ``desired`` and what
    changes. ``seen_before``: the tenant's last full evaluation, kept as a
    resolved row's ``last_seen_at`` when later than its own."""
    now = timezone.now()
    open_rows = VulnerabilityMatch.objects.filter(tenant=tenant, resolved_at__isnull=True)
    if cves is not None:
        open_rows = open_rows.filter(cve__vuln_id__in=list(cves))
    if objects is not None:
        open_rows = open_rows.filter(
            Q(device_id__in=list(objects.get("device") or []))
            | Q(virtual_machine_id__in=list(objects.get("virtual_machine") or [])))

    changed, gone, unkeyed = [], [], []
    affected: set = set()

    def row_of(pk, key, want):
        version, conf, prio, via, excepted, score = want
        return VulnerabilityMatch(pk=pk, version=version, confidence=conf, priority=prio,
                                  rank=rank_of[prio], cvss_score=score, excepted_id=excepted,
                                  via=via, mapping_id=key[3], last_seen_at=now)

    unchanged = 0
    rank_of = priority.RANK
    for row in open_rows.values_list("pk", "cve_id", "device_id", "virtual_machine_id",
                                     "mapping_id", "installed_software_id",
                                     "host_package_id", "version",
                                     "confidence", "priority", "excepted_id", "rank",
                                     "cvss_score", "via").iterator(chunk_size=CHUNK * 5):
        pk, *key, version, conf, prio, excepted, rank, score, via = row
        want = desired.pop(tuple(key), None)
        if want is None and via == "os_build":
            unkeyed.append((pk, key))
            continue
        if want is None:
            gone.append(pk)
            affected.add(key[0])
            continue
        w_version, w_conf, w_prio, w_via, w_excepted, w_score = want
        if (version, conf, prio, excepted, rank, score, via) != (
                w_version, w_conf, w_prio, w_excepted, rank_of[w_prio], w_score, w_via):
            changed.append(row_of(pk, key, want))
            affected.add(key[0])
        else:
            unchanged += 1

    # A Windows host whose platform was mapped (or no longer is) keeps its rows
    # and when they were first seen: only the mapping on them changes.
    if unkeyed:
        by_host = {k[:3]: k for k, v in desired.items() if v[3] == "os_build"}
        for pk, key in unkeyed:
            affected.add(key[0])
            now_key = by_host.get(tuple(key[:3]))
            want = desired.pop(now_key, None) if now_key else None
            if want is None:
                gone.append(pk)
            else:
                changed.append(row_of(pk, now_key, want))

    new = []
    for key, (version, conf, prio, via, excepted, score) in desired.items():
        cve_id, device_id, vm_id, mapping_id, install_id, package_id = key
        new.append(VulnerabilityMatch(
            tenant=tenant, cve_id=cve_id, device_id=device_id, virtual_machine_id=vm_id,
            via=via, mapping_id=mapping_id, installed_software_id=install_id,
            host_package_id=package_id,
            version=version, confidence=conf, priority=prio, rank=rank_of[prio],
            cvss_score=score, excepted_id=excepted, first_seen_at=now, last_seen_at=now))
        affected.add(cve_id)
    desired.clear()

    VulnerabilityMatch.objects.bulk_create(new, batch_size=CHUNK)
    VulnerabilityMatch.objects.bulk_update(
        changed, ["version", "confidence", "priority", "rank", "cvss_score", "excepted",
                  "via", "mapping", "last_seen_at"], batch_size=CHUNK)
    last_seen = F("last_seen_at")
    if seen_before is not None:
        last_seen = Greatest(F("last_seen_at"), Value(seen_before))
    for i in range(0, len(gone), CHUNK * 5):
        VulnerabilityMatch.objects.filter(pk__in=gone[i:i + CHUNK * 5]).update(
            resolved_at=now, last_seen_at=last_seen)
    return {"created": len(new), "updated": len(changed), "unchanged": unchanged,
            "resolved": len(gone), "cves": affected}


def reprioritise(tenant) -> int:
    """Rewrite the open matches' priority (and rank) after a policy change,
    without re-evaluating any version; the per-record counts of the records
    whose priority moved follow."""
    policy = VulnerabilityPolicy.objects.filter(tenant=tenant).first()
    rows = VulnerabilityMatch.objects.filter(tenant=tenant, resolved_at__isnull=True)
    cve_ids = set(rows.order_by().values_list("cve_id", flat=True).distinct())
    by_level: dict[str, list] = defaultdict(list)
    for cve in Cve.objects.filter(pk__in=cve_ids).only(
            "id", "cvss_score", "cvss_severity", "epss", "kev_added"):
        by_level[priority.of_cve(cve, policy)].append(cve.pk)
    n = 0
    with transaction.atomic():
        _lock(tenant.pk)
        moved: set = set()
        for level, ids in by_level.items():
            stale = rows.filter(cve_id__in=ids).exclude(priority=level, rank=priority.RANK[level])
            moved |= set(stale.order_by().values_list("cve_id", flat=True).distinct())
            n += stale.update(priority=level, rank=priority.RANK[level])
        record_stats.refresh(tenant.pk, moved)
    return n
