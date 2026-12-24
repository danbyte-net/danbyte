"""Review-queue proposals from the package inventory (#451).

Beside the service-scan findings (``discovery.findings``), an inventory read
proposes, for a person to accept or ignore:

``platform``     the host's OS facts (Debian 13) do not fit its platform
                 (blank, "Linux 6.x/2.6 Kernel", "Debian 12"): set it to the
                 tenant's platform for that release - one mapped to the same
                 endoflife.date product and cycle, else one named "Debian 13",
                 else a per-OS "Debian" - or create "Debian 13" when the
                 tenant has none. Windows hosts: ``discovery.os_windows``.
                 With end-of-life data on, a created
                 platform (and a matched one without a mapping, named per
                 release) is mapped to the product and cycle (debian / 13)
                 through the same mapping the platform page writes. One per
                 host. Needs *change* on the host; *add* on platforms to
                 create one, *change* on it to map it.
``application``  well-known software (``discovery.known_software``) is on
                 hosts and the tenant has no application of that name: create
                 it with its package names (and its end-of-life product when
                 the catalog has it); the installs follow
                 (``discovery.software``). One per software, not per host.
                 Needs *add* on applications, tenant-wide.
``link``         the tenant has the application but it names no packages: set
                 its package names. Needs *change* on it.
``version``      what a source read (``discovery.readings``) is not what is
``serial``       recorded: the software version somebody typed, the serial
``dns_name``     number, or the empty DNS name of the primary address. One per
                 host, field and value, with every source that says so. Needs
                 *change* on the host, or on the address for its DNS name.

None of these is ever changed without an accept. A platform is never changed without an accept. Ignore is remembered per
finding (``InventoryFindingDecision``) until its evidence changes - for a
platform, the OS and release read or the host's platform.
"""
from __future__ import annotations

import hashlib
from collections import defaultdict

from django.db.models import Exists, OuterRef, Q
from django.utils.text import slugify

from . import known_software, os_platform, readings
from .findings import Already, Refused

#: About one field of a host, by what the finding is called.
TEXT_KINDS = {kind: field for field, (kind, _label) in readings.TEXT.items()}
KINDS = ("platform", *TEXT_KINDS, "application", "link")
MAX_HOSTS = 5000
EVIDENCE_HOSTS = 20


def _host_ref(kind, obj) -> dict:
    return {"kind": kind, "id": str(obj.pk), "name": str(obj.name or obj.pk)}


def _platform_ref(p) -> dict | None:
    return None if p is None else {"id": str(p.pk), "name": p.name}


def visible_facts(request, tenant, hosts_q: Q):
    """The OS facts of hosts the caller may view (``hosts_q`` from
    ``discovery.api._visible_hosts_q``)."""
    from .models import HostOsFact

    return HostOsFact.objects.filter(tenant=tenant).filter(
        Q(device__tenant=tenant) | Q(virtual_machine__tenant=tenant)).filter(hosts_q)


def _decisions(tenant) -> dict:
    from .models import InventoryFindingDecision

    return {d.key: d.evidence for d in InventoryFindingDecision.objects.filter(tenant=tenant)}


def platform_evidence(fact, host) -> str:
    if fact.os_id == "windows":
        # The build moves with every monthly update: the release is what counts.
        t = os_platform.target(fact, {})
        return f"windows|{t.name if t else ''}|{host.platform_id or ''}"[:400]
    return f"{fact.os_id}|{os_platform.version_of(fact)}|{host.platform_id or ''}"[:400]


def usable(platforms, host) -> list:
    """Those of ``platforms`` that ``host`` may have: global ones and those local
    to its own site."""
    return [p for p in platforms if p.owning_site_id in (None, host.site_id)]


def open_platforms(tenant, hosts_q):
    return readings.open_rows(tenant, hosts_q, "platform", MAX_HOSTS)


def _mark_manufacturers(tenant, rows) -> None:
    """The manufacturer a new platform gets: one that is there, never a new one."""
    from api.models import Manufacturer

    new = [r["proposal"] for r in rows if r["proposal"]["manufacturer"]]
    if not new:
        return
    have = {m.name.lower(): str(m.pk) for m in Manufacturer.objects.filter(
        tenant=tenant, owning_site__isnull=True)}
    for p in new:
        p["manufacturer_id"] = have.get(p["manufacturer"].lower())


def platform_rows(tenant, facts, hosts_q, *, include_ignored=False, decisions=None
                  ) -> list[dict]:
    """``platform`` findings for ``facts`` (a HostOsFact queryset of the hosts
    ``hosts_q``)."""
    from api.models import Platform

    from .models import HostReading

    decisions = _decisions(tenant) if decisions is None else decisions
    # Only hosts whose last read did not fit, or whose platform was changed
    # since. A host read before readings were kept is judged here.
    hosts = [(r.device_id, r.virtual_machine_id) for r in open_platforms(tenant, hosts_q)]
    known = HostReading.objects.filter(field="platform", source="discovery")
    facts = facts.annotate(kept=Exists(known.filter(
        Q(device=OuterRef("device")) | Q(virtual_machine=OuterRef("virtual_machine"))))).filter(
        Q(kept=False) | Q(device__in=[d for d, _v in hosts if d])
        | Q(virtual_machine__in=[v for _d, v in hosts if v]))
    facts = list(facts.select_related(
        "device__platform__eol_mapping", "device__device_type__platform__eol_mapping",
        "virtual_machine__platform__eol_mapping")[:MAX_HOSTS])
    if not facts:
        return []
    catalog = os_platform.load_catalog()
    platforms = list(Platform.objects.filter(tenant=tenant).select_related("eol_mapping"))
    out = []
    for f in facts:
        t = os_platform.target(f, catalog)
        if t is None:
            continue
        kind, host = ("device", f.device) if f.device_id else ("virtual_machine",
                                                               f.virtual_machine)
        current = readings.platform_of(host)
        if os_platform.fits(current, t):
            continue
        fid = f"platform:{kind}:{host.pk}"
        ev = platform_evidence(f, host)
        ignored = decisions.get(fid) == ev
        if ignored and not include_ignored:
            continue
        found = os_platform.find_platform(usable(platforms, host), t)
        name = found.name if found is not None else t.name
        mapped = None
        if t.eol_product and (found is None or (
                os_platform.per_release(found)
                and getattr(found, "eol_mapping", None) is None)):
            mapped = {"product": t.eol_product, "cycle": t.eol_cycle}
        out.append({
            "id": fid, "kind": "platform", "host": _host_ref(kind, host),
            "title": f"Set platform to {name}",
            "proposal": {"platform": _platform_ref(found), "platform_name": name,
                         "current": _platform_ref(current), "eol": mapped,
                         "manufacturer": "" if found is not None else t.manufacturer},
            "confidence": "high", "ignored": ignored, "evidence": [], "evidence_key": ev,
            "os": {"os_id": f.os_id, "version_id": f.version_id,
                   "pretty_name": f.pretty_name, "collected_at": f.collected_at},
        })
    _mark_manufacturers(tenant, out)
    return out


def text_id(kind, host, value) -> str:
    """The finding's id: another value is another finding."""
    digest = hashlib.sha256(value.lower().encode()).hexdigest()[:12]
    return f"{kind}:{readings.kind_of(host)}:{host.pk}:{digest}"


def text_rows(tenant, hosts_q, *, include_ignored=False, decisions=None, only=None
              ) -> list[dict]:
    """The ``version``, ``serial`` and ``dns_name`` findings on hosts of
    ``hosts_q``; ``only`` some of these kinds."""
    from api.software_versions import RANK

    decisions = _decisions(tenant) if decisions is None else decisions
    rows: dict = {}
    for kind, field in TEXT_KINDS.items():
        if only is not None and kind not in only:
            continue
        _kind, label = readings.TEXT[field]
        for r in readings.open_rows(tenant, hosts_q, field, MAX_HOSTS):
            host = r.device or r.virtual_machine
            fid = text_id(kind, host, r.value)
            current = readings.recorded(field, host)
            ignored = decisions.get(fid) == current[:400]
            if ignored and not include_ignored:
                continue
            row = rows.setdefault(fid, {
                "id": fid, "kind": kind, "host": _host_ref(readings.kind_of(host), host),
                "title": f"Set {label} to {r.value}"[:255],
                "proposal": {"value": r.value, "current": current, "sources": []},
                "confidence": "medium" if r.source == "certificate" else "high",
                "ignored": ignored, "evidence": [], "evidence_key": current[:400]})
            if kind == "dns_name":
                row["proposal"]["ip_address"] = {"id": str(host.primary_ip_id),
                                                 "ip_address": host.primary_ip.ip_address}
            row["proposal"]["sources"].append({
                "source": r.source, "label": readings.SOURCES.get(r.source, r.source),
                "seen_at": r.seen_at})
    for row in rows.values():
        row["proposal"]["sources"].sort(key=lambda s: (-RANK.get(s["source"], 0), s["label"]))
    return list(rows.values())


def _known_matcher():
    from api.package_names import Matcher

    return Matcher([(k.key, k.packages) for k in known_software.KNOWN])


def _known_names() -> tuple[set, list]:
    """The well-known names (exact) and glob prefixes: what one query asks
    the inventory for."""
    exact, prefixes = set(), set()
    for k in known_software.KNOWN:
        for entry in k.packages:
            pattern = entry.partition(":")[2] or entry
            if "*" in pattern:
                prefixes.add(pattern.split("*", 1)[0])
            else:
                exact.add(pattern)
    return exact, sorted(prefixes)


_KNOWN_EXACT, _KNOWN_PREFIXES = _known_names()


def software_rows(tenant, packages, *, include_ignored=False, decisions=None) -> list[dict]:
    """``application`` and ``link`` findings for ``packages`` (a HostPackage
    queryset of hosts the caller may view): one per well-known software."""
    from api.models import Application
    from api.package_names import matcher_for

    decisions = _decisions(tenant) if decisions is None else decisions
    known = _known_matcher()
    tenant_matcher = matcher_for(tenant)
    q = Q(name__in=sorted(_KNOWN_EXACT))
    for prefix in _KNOWN_PREFIXES:
        q |= Q(name__startswith=prefix)
    hits: dict = defaultdict(dict)
    for dev, vm, ptype, name, version in packages.filter(q).values_list(
            "device_id", "virtual_machine_id", "purl_type", "name", "version").iterator(
            chunk_size=5000):
        keys = known.apps_of(ptype, name)
        if not keys:
            continue
        # Already some application's package: nothing to propose for it.
        if tenant_matcher and tenant_matcher.apps_of(ptype, name):
            for key in keys:
                hits[key]["__linked__"] = True
            continue
        for key in keys:
            hits[key].setdefault((dev, vm), (name, version))
    if not hits:
        return []
    apps_by_name: dict = {}
    for a in Application.objects.filter(tenant=tenant).only("pk", "name", "slug",
                                                            "package_names"):
        apps_by_name.setdefault(a.name.lower(), a)
        apps_by_name.setdefault(a.slug, a)
    host_names = _host_names(tenant, {h for v in hits.values() for h in v if h != "__linked__"})
    out = []
    for key, by_host in hits.items():
        if by_host.pop("__linked__", False) or not by_host:
            continue
        k = known_software.BY_KEY[key]
        app = next((apps_by_name[n] for n in known_software.names_of(k) if n in apps_by_name),
                   None)
        if app is not None and app.package_names:
            continue
        n = len(by_host)
        fid = f"link:{key}" if app is not None else f"application:{key}"
        ignored = fid in decisions
        if ignored and not include_ignored:
            continue
        evidence = []
        for (dev, vm), (pkg, version) in sorted(by_host.items(), key=lambda kv: str(kv[0]))[
                :EVIDENCE_HOSTS]:
            ref = host_names.get((dev, vm))
            if ref is not None:
                evidence.append({**ref, "package": pkg, "version": version})
        hosts = f"{n} {'host' if n == 1 else 'hosts'}"
        if app is None:
            title = f"Application {k.name} found on {hosts}"
        else:
            title = f"Link packages to {app.name} ({hosts})"
        out.append({
            "id": fid, "kind": "link" if app is not None else "application", "host": None,
            "title": title,
            "proposal": {"application": None if app is None else {"id": str(app.pk),
                                                                  "name": app.name},
                         "application_name": k.name, "software": key,
                         "package_names": list(k.packages), "hosts": n},
            "confidence": "high", "ignored": ignored, "evidence": [], "evidence_key": "",
            "packages": evidence,
        })
    return out


def _host_names(tenant, keys) -> dict:
    from api.models import Device, VirtualMachine

    devs = [d for d, _v in keys if d]
    vms = [v for _d, v in keys if v]
    out = {}
    for pk, name in Device.objects.filter(tenant=tenant, pk__in=devs).values_list("pk", "name"):
        out[(pk, None)] = {"kind": "device", "id": str(pk), "name": name or str(pk)}
    for pk, name in VirtualMachine.objects.filter(tenant=tenant, pk__in=vms).values_list(
            "pk", "name"):
        out[(None, pk)] = {"kind": "virtual_machine", "id": str(pk), "name": name or str(pk)}
    return out


def build(request, tenant, hosts_q: Q, *, include_ignored=False, only=KINDS) -> list[dict]:
    """Every inventory proposal on hosts the caller may view, or those of the
    kinds ``only``."""
    from .models import HostPackage

    decisions = _decisions(tenant)
    said = {"include_ignored": include_ignored, "decisions": decisions}
    rows = []
    if "platform" in only:
        rows += platform_rows(tenant, visible_facts(request, tenant, hosts_q), hosts_q, **said)
    rows += text_rows(tenant, hosts_q, only=only, **said)
    if "application" in only or "link" in only:
        pkgs = HostPackage.objects.filter(tenant=tenant, removed_at__isnull=True).filter(hosts_q)
        rows += [r for r in software_rows(tenant, pkgs, **said) if r["kind"] in only]
    rank = {k: i for i, k in enumerate(KINDS)}
    rows.sort(key=lambda r: (rank[r["kind"]], r["title"]))
    return rows


# ─── accepting ───────────────────────────────────────────────────────────────


def _may_create_catalog(user, tenant, slug) -> bool:
    from auth_api import rbac

    return user.is_superuser or (rbac.has_action(user, tenant, slug, "add")
                                 and rbac.site_scope(user, tenant, slug, "add") is None)


def _unique_slug(model, tenant, name) -> str:
    base = slugify(name)[:120] or "item"
    slug, n = base, 1
    while model.objects.filter(tenant=tenant, slug=slug).exists():
        n += 1
        slug = f"{base}-{n}"
    return slug


def _map_platform(platform, tenant, product: str, cycle: str):
    from compliance.eol import fill_mapping, find_product
    from compliance.models import EolMapping

    cat = find_product(os_platform.EOL_SOURCE, product, tenant.pk)
    if cat is None:
        return None
    mapping = EolMapping(tenant=tenant, platform=platform, source=os_platform.EOL_SOURCE,
                         product=product, cycle=cycle)
    fill_mapping(mapping, cat)
    mapping.save()
    return mapping


def accept_platform(request, tenant, row, host) -> dict:
    """Put ``host`` on the proposed platform (creating and mapping it as the
    finding says). Everything is a normal change-logged save."""
    from api.models import Platform
    from auth_api import rbac

    user = request.user
    slug = "device" if row["host"]["kind"] == "device" else "virtualmachine"
    if not user.is_superuser and not rbac.can_act_on(user, tenant, slug, "change", host):
        raise Refused(f"You need permission to change {host.name}.")
    proposal = row["proposal"]
    platform = None
    if proposal["platform"]:
        platform = Platform.objects.filter(tenant=tenant, pk=proposal["platform"]["id"]).first()
    if platform is None:
        # Another accept in this batch may have made it already.
        name = proposal["platform_name"]
        platform = Platform.objects.filter(tenant=tenant).filter(
            Q(name__iexact=name) | Q(slug=slugify(name))).filter(
            Q(owning_site__isnull=True) | Q(owning_site=host.site_id)).first()
    created = False
    if platform is None:
        if not _may_create_catalog(user, tenant, "platform"):
            raise Refused(f"You need permission to add the platform {proposal['platform_name']}.")
        platform = Platform(tenant=tenant, name=proposal["platform_name"][:128],
                            slug=_unique_slug(Platform, tenant, proposal["platform_name"]),
                            manufacturer_id=proposal.get("manufacturer_id"))
        platform.save()
        created = True
    eol = proposal.get("eol")
    mapped = False
    if eol and getattr(platform, "eol_mapping", None) is None and (
            created or os_platform.per_release(platform)):
        from compliance.models import EolMapping

        if not EolMapping.objects.filter(platform=platform).exists() and (
                created or user.is_superuser
                or rbac.can_act_on(user, tenant, "platform", "change", platform)):
            mapped = _map_platform(platform, tenant, eol["product"], eol["cycle"]) is not None
    was = {"platform": str(host.platform_id) if host.platform_id else None, "created": created}
    host.platform = platform
    host.save()
    out = {"kind": "platform", "id": str(platform.pk), "name": platform.name,
           "made": [platform], "was": was}
    if created:
        out["created_platform"] = True
    if mapped:
        out["mapped"] = f"{eol['product']} {eol['cycle']}"
    return out


def accept_text(request, tenant, row, host) -> dict:
    """Record what was read. A software version stays with its source: later
    reads keep it up to date, as for one that nobody typed."""
    from auth_api import rbac

    user, kind = request.user, row["kind"]
    field, value = TEXT_KINDS[kind], row["proposal"]["value"]
    obj, slug, name = host, _slug(row), str(host.name)
    if kind == "dns_name":
        obj, slug = host.primary_ip, "ipaddress"
        name = str(obj.ip_address)
    if not user.is_superuser and not rbac.can_act_on(user, tenant, slug, "change", obj):
        raise Refused(f"You need permission to change {name}.")
    was = {field: getattr(obj, field), "value": value}
    setattr(obj, field, value)
    if kind == "version":
        source = row["proposal"]["sources"][0]
        was["source"] = obj.software_version_source
        was["seen_at"] = obj.software_version_seen_at.isoformat() \
            if obj.software_version_seen_at else None
        obj.software_version_source = source["source"]
        obj.software_version_seen_at = source["seen_at"]
    obj.save()
    return {"kind": kind, "id": str(obj.pk), "name": value, "made": [obj], "was": was}


def _slug(row) -> str:
    return "device" if row["host"]["kind"] == "device" else "virtualmachine"


def accept_application(request, tenant, row) -> dict:
    from api.models import Application
    from compliance.eol import find_product, load_config

    user = request.user
    p = row["proposal"]
    if not _may_create_catalog(user, tenant, "application"):
        raise Refused("You need permission to add applications at every site.")
    k = known_software.BY_KEY[p["software"]]
    existing = Application.objects.filter(tenant=tenant).filter(
        Q(name__iexact=k.name) | Q(slug=slugify(k.name))).first()
    if existing is not None:
        raise Refused(f"{existing.name} exists already; link its packages instead.")
    eol_product = ""
    if load_config().enabled:
        eol_product = next((n for n in k.eol
                            if find_product(os_platform.EOL_SOURCE, n, tenant.pk)), "")
    app = Application(tenant=tenant, name=k.name, slug=_unique_slug(Application, tenant, k.name),
                      package_names=list(k.packages),
                      eol_source=os_platform.EOL_SOURCE if eol_product else "",
                      eol_product=eol_product)
    app.save()
    return {"kind": "application", "id": str(app.pk), "name": app.name, "made": [app]}


def accept_link(request, tenant, row) -> dict:
    from api.models import Application
    from auth_api import rbac

    user = request.user
    ref = row["proposal"]["application"]
    app = Application.objects.filter(tenant=tenant, pk=ref["id"]).first()
    if app is None:
        raise Refused("Not found.")
    if not user.is_superuser and not rbac.can_act_on(user, tenant, "application", "change",
                                                     app):
        raise Refused(f"You need permission to change {app.name}.")
    if app.package_names:
        raise Already(f"{app.name} has package names already.")
    app.package_names = list(row["proposal"]["package_names"])
    app.save()
    return {"kind": "link", "id": str(app.pk), "name": app.name, "made": [app]}
