"""Findings of kind ``eol``: an application discovery has seen, without an
end-of-life product, and its name says clearly which one it is
(``compliance.eol.ClearProducts``).

Seen means that a program of that name answers on a port of a device or VM
(with ``ipaddress`` view), or that a read recorded it as installed
(``installedsoftware`` view). It is one finding for the application, however
many hosts have it and whichever way it was seen, so what somebody decided
about it is kept by its id (``InventoryFindingDecision``) and not by port. The
id names the product: another product is another finding.

The clear names are worked out first, so a tenant where nothing is open costs
three queries, and any other a fixed number however many rows there are.
"""
from __future__ import annotations

from collections import defaultdict

from django.db.models import Q
from django.utils import timezone
from django.utils.text import slugify

from .findings import Already, Refused, evidence

KIND = "eol"
#: What a finding lists at most; ``proposal.hosts`` counts them all.
EVIDENCE = 20


def finding_id(app_id, source: str, product: str) -> str:
    return f"{KIND}:{app_id}:{source}:{product}"


def app_of(fid: str) -> str:
    """The application id in a finding id."""
    return fid.split(":")[1] if fid.startswith(f"{KIND}:") and fid.count(":") > 2 else ""


def clear_products(tenant, app_ids=None) -> tuple[dict, list]:
    """``({application id: product}, rows)``: the applications without a
    product (among ``app_ids``) whose product is clear, and ``(id, name, slug)``
    of every application of the tenant."""
    from api.models import Application
    from compliance.eol import ClearProducts, load_config

    if not load_config().enabled:
        return {}, []
    apps = list(Application.objects.filter(tenant=tenant).order_by("name", "pk").values_list(
        "pk", "name", "slug", "eol_product"))
    only = None if app_ids is None else {str(a) for a in app_ids}
    unset = [a for a in apps if not a[3] and (only is None or str(a[0]) in only)]
    if not unset:
        return {}, []
    names = ClearProducts(tenant.pk)
    hits = {pk: names.application(name, slug) for pk, name, slug, _p in unset}
    return {pk: p for pk, p in hits.items() if p is not None}, [a[:3] for a in apps]


def _on_ports(observations, clear, apps) -> tuple[dict, dict]:
    """``({application: hosts}, {application: evidence})`` from open ports."""
    # A product is the application of that name, else of that slug, as in
    # ``findings.build``.
    by_name, by_slug = {}, {}
    for pk, name, slug in apps:
        by_name.setdefault(name.lower(), pk)
        by_slug.setdefault(slug, pk)
    seen = observations.exclude(product="").filter(
        Q(device__isnull=False) | Q(virtual_machine__isnull=False))
    of = {}
    for product in seen.order_by().values_list("product", flat=True).distinct():
        pk = by_name.get(product.strip().lower()) or by_slug.get(slugify(product))
        if pk in clear:
            of[product] = pk
    hosts, first = defaultdict(set), defaultdict(list)
    if of:
        for pk, product, dev, vm in seen.filter(product__in=list(of)).order_by(
                "address", "port").values_list("pk", "product", "device_id",
                                               "virtual_machine_id"):
            app = of[product]
            hosts[app].add((dev, vm))
            if len(first[app]) < EVIDENCE:
                first[app].append(pk)
    rows = {o.pk: o for o in seen.filter(pk__in=[p for pks in first.values() for p in pks])} \
        if first else {}
    return hosts, {app: [evidence(rows[p]) for p in pks if p in rows]
                   for app, pks in first.items()}


def _installed(tenant, hosts_q, clear) -> tuple[dict, dict]:
    """The same from what reads recorded as installed."""
    from api.models import InstalledSoftware

    hosts, first = defaultdict(set), defaultdict(list)
    for app, name, version, dev, dev_name, vm, vm_name in InstalledSoftware.objects.filter(
            tenant=tenant, application_id__in=list(clear)).filter(
            Q(source="discovery") | Q(observed_version__gt="")).filter(hosts_q).order_by(
            "device__name", "virtual_machine__name", "version").values_list(
            "application_id", "application__name", "version", "device_id", "device__name",
            "virtual_machine_id", "virtual_machine__name"):
        if (dev, vm) not in hosts[app] and len(first[app]) < EVIDENCE:
            first[app].append({"kind": "device" if dev else "virtual_machine",
                               "id": str(dev or vm), "name": dev_name or vm_name or "",
                               "package": name, "version": version})
        hosts[app].add((dev, vm))
    return hosts, first


def _row(app_id, name: str, p, hosts: int) -> dict:
    label = p.label or p.name
    return {"id": finding_id(app_id, p.source, p.name), "kind": KIND, "host": None,
            "title": f"Set the end-of-life product of {name} to {label}",
            "proposal": {"application": {"id": str(app_id), "name": name},
                         "product": {"source": p.source, "name": p.name, "label": label},
                         "hosts": hosts},
            "confidence": "high", "ignored": False, "evidence": [], "evidence_key": ""}


def build(tenant, observations, hosts_q, *, include_ignored=False, app_ids=None) -> list[dict]:
    """The findings for what the caller may see: ``observations`` (a queryset)
    and the hosts ``hosts_q``, either ``None`` for none."""
    from .models import InventoryFindingDecision

    clear, apps = clear_products(tenant, app_ids)
    if not clear:
        return []
    ignored = set(InventoryFindingDecision.objects.filter(tenant=tenant, kind=KIND).values_list(
        "key", flat=True))
    if not include_ignored:
        clear = {pk: p for pk, p in clear.items()
                 if finding_id(pk, p.source, p.name) not in ignored}
    on_ports, ports = ({}, {}) if observations is None or not clear else _on_ports(
        observations, clear, apps)
    installed, packages = ({}, {}) if hosts_q is None or not clear else _installed(
        tenant, hosts_q, clear)
    out = []
    for pk, name, _slug in apps:
        hosts = on_ports.get(pk, set()) | installed.get(pk, set())
        if not hosts:
            continue
        row = _row(pk, name, clear[pk], len(hosts))
        out.append({**row, "ignored": row["id"] in ignored, "evidence": ports.get(pk, []),
                    "packages": packages.get(pk, [])})
    return out


def accept(request, tenant, row) -> dict:
    """Name the product and give every install its cycle, as the page of the
    application does."""
    from api.applications import set_product
    from api.models import Application
    from auth_api import rbac

    from .accepting import restamp

    p = row["proposal"]
    app = Application.objects.select_for_update().filter(
        tenant=tenant, pk=p["application"]["id"]).first()
    if app is None:
        raise Refused("Not found.")
    if not rbac.can_act_on(request.user, tenant, "application", "change", app):
        raise Refused(f"You need permission to change {app.name}.")
    if app.eol_product:
        raise Already(f"{app.name} has an end-of-life product already.")
    before = app.updated_at
    set_product(app, p["product"]["source"], p["product"]["name"])
    restamp(tenant, app, before)
    return {"kind": KIND, "id": str(app.pk), "name": app.name, "made": [app],
            "was": {"source": app.eol_source, "product": app.eol_product}}


def undo(user, tenant, rec) -> None:
    """Without a product again, unless somebody chose another one since."""
    from api.applications import set_product
    from api.models import Application
    from auth_api import rbac

    from .accepting import restamp

    app = Application.objects.select_for_update().filter(
        tenant=tenant, pk=rec.made[0]["id"]).first()
    if app is None or not app.eol_product:
        return
    if (app.eol_source, app.eol_product) != (rec.was["source"], rec.was["product"]):
        raise Refused(f"The end-of-life product of {app.name} was changed since.")
    if not rbac.can_act_on(user, tenant, "application", "change", app):
        raise Refused(f"You need permission to change {app.name}.")
    before = app.updated_at
    set_product(app, "", "")
    restamp(tenant, app, before)


def removed(user, app, source: str, product: str) -> None:
    """Somebody took the product off ``app``: that is a no, kept like an
    Ignore. It is not proposed or set again."""
    from .models import InventoryFindingDecision

    InventoryFindingDecision.objects.update_or_create(
        tenant_id=app.tenant_id, key=finding_id(app.pk, source, product),
        defaults={"kind": KIND, "evidence": "", "decided_by": user,
                  "decided_by_name": user.get_username()[:150], "decided_at": timezone.now()})


def undecided(tenant, app_ids) -> list[dict]:
    """The findings of ``app_ids`` a run may accept by itself: nobody ignored,
    removed or took back a product of that application before."""
    from .models import AcceptedFinding, InventoryFindingDecision

    clear, apps = clear_products(tenant, app_ids)
    if not clear:
        return []
    decided = {app_of(f) for f in (
        *AcceptedFinding.objects.filter(tenant=tenant, kind=KIND).values_list(
            "finding", flat=True),
        *InventoryFindingDecision.objects.filter(tenant=tenant, kind=KIND).values_list(
            "key", flat=True))}
    names = {pk: name for pk, name, _slug in apps}
    return [_row(pk, names[pk], p, 0) for pk, p in clear.items() if str(pk) not in decided]
