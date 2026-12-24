"""What could not be compared, so that an empty list never reads as all clear.

A record is only ruled out when its versions were read and compared with the
host's. ``ProductMapping.coverage["not_compared"]`` counts, at the last full
recompute, those that were neither matched nor ruled out; this says why, for a
mapping, and for the page of a host, platform or application.
"""
from __future__ import annotations

from django.db.models import Q

from auth_api import rbac

from . import versions
from .models import CveProduct, ProductMapping

#: Why, by the flag that most records raised.
_REASONS = (("other_build", "build"), ("range_not_understood", "scheme"),
            ("unparsed_bounds", "bounds"))


def not_compared(m: ProductMapping) -> dict | None:
    """``{records, candidates, reason}``; None when all were compared.
    ``reason``: ``build`` (they are for another Windows build), ``exact_only``
    (somebody chose that scheme), ``scheme`` (no order is known for such
    versions) or ``bounds`` (the records name versions nobody can read)."""
    cov = m.coverage or {}
    n = cov.get("not_compared", cov.get("range_not_understood", 0))
    if not n:
        return None
    reason = max(_REASONS, key=lambda r: cov.get(r[0], 0))[1]
    if reason == "scheme" and m.version_scheme == "generic":
        reason = "exact_only"
    return {"records": n, "candidates": cov.get("candidates", n), "reason": reason}


def _facts(request, tenant, q):
    """The visible Windows hosts of ``q`` that are matched by their build."""
    from api.models import Device, VirtualMachine
    from discovery.gate import active
    from discovery.models import HostOsFact

    from .match_api import _restricted
    from .msrc_products import resolve_fact

    if not active(tenant) or not rbac.has_action(
            request.user, tenant, "installedsoftware", "view"):
        return []
    rows = HostOsFact.objects.filter(q, tenant=tenant, os_id="windows").filter(
        Q(device__in=_restricted(Device, request, tenant, "device").values("pk"))
        | Q(virtual_machine__in=_restricted(
            VirtualMachine, request, tenant, "virtualmachine").values("pk")))
    return [hp for hp in map(resolve_fact, rows) if not hp.flag]


def _loaded(products) -> bool:
    """Whether Microsoft's data names one of them."""
    from .msrc_products import KIND, VENDOR

    keys = {k for hp in products for k in hp.keys}
    return bool(keys) and CveProduct.objects.filter(
        kind=KIND, vendor=VENDOR, product__in=keys).exists()


def by_build(request, tenant, platform_ids) -> dict | None:
    """``{hosts, loaded}``: the platforms' hosts whose Windows build decides,
    and whether Microsoft's data is there. None without such hosts."""
    found = _facts(request, tenant, (
        Q(device__platform_id__in=platform_ids)
        | Q(device__platform__isnull=True, device__device_type__platform_id__in=platform_ids)
        | Q(virtual_machine__platform_id__in=platform_ids)))
    return {"hosts": len(found), "loaded": _loaded(found)} if found else None


def of_object(request, tenant, kind: str, obj) -> dict:
    """``compared``: whether anything of the object was compared at all, and
    ``not_compared``: ``[{name, records, candidates, reason}]`` per product.
    ``reason`` is also ``version``: what stands on ``hosts`` hosts or installs
    is no version Danbyte reads."""
    from .match_api import _host_versions, visible_mappings

    qs = visible_mappings(request, tenant).filter(enabled=True, device_type__isnull=True)
    if kind in ("platform", "application"):
        tested = [(m, *_host_versions(request, tenant, m))
                  for m in qs.filter(**{kind: obj}).select_related(kind)]
        windows = by_build(request, tenant, [obj.pk]) if kind == "platform" else None
        by_host = bool(windows and windows["loaded"])
    else:
        tested, by_host = _of_host(request, tenant, kind, obj, qs)
    compared, out = by_host, []
    for m, values, _total in tested:
        values = [v.strip() for v in values if (v or "").strip()]
        unread = sum(1 for v in values if versions.parse(v, m.scheme) is None)
        known = (m.coverage or {}).get("candidates", 0)
        compared |= len(values) > unread and known > 0
        if by_host and m.platform_id:
            continue
        what = {"name": str(m.subject), "mapping": m.identifier, "scheme": m.scheme}
        if unread:
            out.append({**what, "records": known, "candidates": known,
                        "reason": "version", "hosts": unread})
        elif values and (found := not_compared(m)):
            out.append({**what, **found})
    return {"compared": compared, "not_compared": out}


def _of_host(request, tenant, kind, host, mappings):
    from api.models import InstalledSoftware
    from discovery.gate import active
    from discovery.models import MATCHED_TYPES, HostPackage

    from .match_api import _restricted
    from .matching import _platform_of_id

    versions_of: dict = {}
    for app, version in _restricted(
            InstalledSoftware, request, tenant, "installedsoftware").filter(
            **{kind: host}).values_list("application_id", "version"):
        versions_of.setdefault(app, []).append(version)
    platform = _platform_of_id(host)
    tested = [(m, [host.software_version] if m.platform_id else versions_of[m.application_id], 1)
              for m in mappings.filter(
                  Q(platform_id=platform, platform__isnull=False)
                  | Q(application_id__in=list(versions_of)))
              .select_related("platform", "application")]
    found = _facts(request, tenant, Q(**{kind: host}))
    return tested, _loaded(found) or (active(tenant) and rbac.has_action(
        request.user, tenant, "installedsoftware", "view") and HostPackage.objects.filter(
        tenant=tenant, removed_at__isnull=True, purl_type__in=MATCHED_TYPES,
        **{kind: host}).exists())
