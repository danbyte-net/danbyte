"""Accept findings, of any kind and in one call, and take them back.

The kinds go in the order they need each other: an application is there before
the install and the package names that hang on it, a service before the
software that answers on it. Each finding is a small
transaction of its own; one that is refused stays in the list with its reason
and never holds up the others.

What was made is written down (:class:`~discovery.models.AcceptedFinding`), so
that :func:`take_back` can remove exactly that again. Something a user changed
since, or built on, is left alone.
"""
from __future__ import annotations

import uuid

from django.db import IntegrityError, transaction
from django.db.models import Q
from django.utils import timezone

from audit.context import cause
from auth_api import rbac

from . import eol_findings, findings, inventory_findings, outpost_findings
from .findings import Already, Refused, row_host

ALL_KINDS = (*findings.KINDS, *inventory_findings.KINDS, eol_findings.KIND)
#: Kinds whose Ignore is kept by the id of the finding, not by port.
BY_ID = (*inventory_findings.KINDS, eol_findings.KIND)


def kept_by_id(fid: str) -> bool:
    """Whether an Ignore of the finding ``fid`` is kept by its id."""
    return fid.partition(":")[0] in BY_ID or outpost_findings.is_id(fid)


ORDER = {k: i for i, k in enumerate(
    ("platform", "version", "serial", "dns_name", "application", "link", "service", "software",
     "join", "cpe", "eol"))}
#: What accepting needs, by kind: ``(type, action)``. :data:`ON_HOST` need
#: *change* on their host, and a DNS name on its address.
NEEDS = {"service": ("service", "add"), "software": ("installedsoftware", "add"),
         "join": ("installedsoftware", "change"), "cpe": ("application", "change"),
         "application": ("application", "add"), "link": ("application", "change"),
         "eol": ("application", "change")}
#: The same in words.
WHAT = {"service": "add services", "software": "add installed software",
        "join": "change installed software", "cpe": "change applications",
        "application": "add applications", "link": "change applications",
        "eol": "change applications"}
#: Where on the host's page the result would stand: the page shows a finding
#: there while it waits. A new kind names its place and is shown.
PLACE = {"service": "services", "platform": "platform", "version": "software_version",
         "serial": "serial_number", "dns_name": "dns_name"}
#: Findings about a field of the host itself.
ON_HOST = ("platform", "version", "serial")
NOT_THERE = "Not found."


def is_uuid(value: str) -> bool:
    try:
        uuid.UUID(value)
    except ValueError:
        return False
    return True


def host_slug(row) -> str:
    return "device" if row["host"]["kind"] == "device" else "virtualmachine"


# ─── the rows behind the ids ─────────────────────────────────────────────────


def service_rows(request, tenant, ids) -> tuple[dict, dict]:
    """The service-scan findings among ``ids`` as they are now, and their
    observations: ``({finding id: row}, {observation id: observation})``."""
    from vulnerabilities.models import VulnerabilitySettings

    oids, idents = [], []
    for fid in ids:
        kind, _sep, rest = fid.partition(":")
        if kind in ("service", "software", "join") and is_uuid(rest):
            oids.append(rest)
        elif kind == "cpe" and ":" in rest:
            idents.append(rest.split(":", 1)[1])
    if not (oids or idents):
        return {}, {}
    q = Q(pk__in=oids)
    for ident in set(idents):
        q |= Q(cpe__startswith=f"{ident}:")
    obs = list(findings.visible_observations(request, tenant).filter(q)[:findings.MAX_ROWS])
    rows = findings.build(
        tenant, obs, include_ignored=True,
        vulnerabilities_on=VulnerabilitySettings.objects.filter(pk=1, enabled=True).exists())
    return {r["id"]: r for r in rows}, {str(o.pk): o for o in obs}


def inventory_rows(request, tenant, ids, hosts_q) -> dict:
    """The package inventory's findings among ``ids``, by id."""
    kinds, hosts = set(), {"device": set(), "virtual_machine": set()}
    for i in ids:
        kind, *rest = i.split(":")
        if kind not in inventory_findings.KINDS:
            continue
        kinds.add(kind)
        if kind not in ("application", "link") and len(rest) > 1 and rest[0] in hosts \
                and is_uuid(rest[1]):
            hosts[rest[0]].add(rest[1])
    # Those about a host only read these hosts: a long list comes in small
    # batches, and each would otherwise read the whole tenant.
    of_hosts, of_packages = kinds - {"application", "link"}, kinds & {"application", "link"}
    rows = []
    if of_hosts:
        rows += inventory_findings.build(
            request, tenant, hosts_q & (Q(device__in=hosts["device"])
                                        | Q(virtual_machine__in=hosts["virtual_machine"])),
            include_ignored=True, only=of_hosts)
    if of_packages:
        rows += inventory_findings.build(request, tenant, hosts_q, include_ignored=True,
                                         only=of_packages)
    return {r["id"]: r for r in rows}


def eol_rows(request, tenant, ids, hosts_q, *, services=True) -> dict:
    """The end-of-life findings among ``ids``, by id."""
    apps = {a for i in ids if (a := eol_findings.app_of(i))}
    if not apps:
        return {}
    rows = eol_findings.build(
        tenant, findings.visible_observations(request, tenant) if services else None, hosts_q,
        include_ignored=True, app_ids=apps)
    return {r["id"]: r for r in rows}


def outpost_rows(request, tenant, ids) -> dict:
    """The findings about Outposts among ``ids``, by id."""
    if not any(outpost_findings.is_id(i) for i in ids):
        return {}
    return {r["id"]: r for r in outpost_findings.build(request, tenant, include_ignored=True)}


# ─── who may ─────────────────────────────────────────────────────────────────


def mark_logins(user, tenant, rows) -> None:
    """Say on a platform finding which shared logins start to cover the host
    with it (``logins``): a login can be scoped by platform. A login the reader
    may not see is counted, not named."""
    from api.models import Device, Platform, VirtualMachine
    from monitoring.credentials import CredentialResolver
    from monitoring.models import DeviceCredential, SharedCredential

    rows = [r for r in rows if r["kind"] == "platform" and r["proposal"]["platform"]]
    if not rows or not SharedCredential.objects.filter(
            tenant=tenant, enabled=True,
            platforms__in={r["proposal"]["platform"]["id"] for r in rows}).exists():
        return
    resolver = CredentialResolver(tenant, kinds=[k for k, _l in DeviceCredential.Kind.choices])
    sees = user.is_superuser or rbac.has_action(user, tenant, "sharedcredential", "view")
    platforms = {str(p.pk): p for p in Platform.objects.filter(
        tenant=tenant, pk__in=[r["proposal"]["platform"]["id"] for r in rows])}
    hosts = {}
    for kind, model in (("device", Device), ("virtual_machine", VirtualMachine)):
        hosts.update({str(h.pk): h for h in model.objects.filter(
            tenant=tenant, pk__in=[r["host"]["id"] for r in rows if r["host"]["kind"] == kind]
        ).prefetch_related("tags")})
    for r in rows:
        host = hosts.get(r["host"]["id"])
        platform = platforms.get(r["proposal"]["platform"]["id"])
        if host is None or platform is None:
            continue
        before = {c.pk for c in resolver.shared_for(host)}
        host.platform = platform  # only here, never saved
        new = [c.name for c in resolver.shared_for(host) if c.pk not in before]
        if new:
            r["logins"] = new if sees else [""] * len(new)


def mark_acceptable(user, tenant, rows) -> None:
    """Set ``can_accept`` on each row: whether ``user`` may accept it. The
    object itself is checked again when it is accepted."""
    from api.models import Device, IPAddress, VirtualMachine

    for r in rows:
        r["place"] = PLACE.get(r["kind"], "software")
    mark_logins(user, tenant, rows)
    if user.is_superuser:
        for r in rows:
            r["can_accept"] = True
        return
    hosts: dict = {"device": set(), "virtual_machine": set(), "ip_address": set()}
    for r in rows:
        if r["host"] and r["host"]["kind"] in hosts:
            hosts[r["host"]["kind"]].add(r["host"]["id"])
    sites, change = {}, {}
    for kind, model, slug in (("device", Device, "device"),
                              ("virtual_machine", VirtualMachine, "virtualmachine")):
        qs = model.objects.filter(tenant=tenant, pk__in=hosts[kind])
        sites.update({str(pk): {s} for pk, s in qs.values_list("pk", "site_id")})
        if any(r["kind"] in ON_HOST for r in rows):
            change[kind] = {str(pk) for pk in rbac.restrict_queryset(
                qs, user, tenant, slug, "change").values_list("pk", flat=True)}
    sites.update({str(pk): {own, prefix} for pk, own, prefix in IPAddress.objects.filter(
        tenant=tenant, pk__in=hosts["ip_address"]).values_list(
        "pk", "site_id", "prefix__site_id")})
    addresses = [r["proposal"]["ip_address"]["id"] for r in rows if r["kind"] == "dns_name"]
    named = {str(pk) for pk in rbac.restrict_queryset(
        IPAddress.objects.filter(tenant=tenant, pk__in=addresses), user, tenant, "ipaddress",
        "change").values_list("pk", flat=True)} if addresses else set()
    scopes: dict = {}
    for r in rows:
        if r["kind"] in ON_HOST:
            r["can_accept"] = r["host"]["id"] in change[r["host"]["kind"]]
            continue
        if r["kind"] == "dns_name":
            r["can_accept"] = r["proposal"]["ip_address"]["id"] in named
            continue
        need = NEEDS[r["kind"]]
        if need not in scopes:
            scopes[need] = (rbac.has_action(user, tenant, *need),
                            rbac.site_scope(user, tenant, *need))
        has, scope = scopes[need]
        if r["kind"] == "application":
            r["can_accept"] = has and scope is None
        else:
            r["can_accept"] = has and bool(
                scope is None or r["host"] is None or sites.get(r["host"]["id"], set()) & set(scope))


# ─── accept ──────────────────────────────────────────────────────────────────


def accept_cpe(request, tenant, row) -> dict:
    from rest_framework.exceptions import ValidationError

    from api.models import Application
    from vulnerabilities.match_api import _check_kind, parse_identifier
    from vulnerabilities.models import ProductMapping

    user = request.user
    app = Application.objects.filter(tenant=tenant, pk=row["proposal"]["application"]["id"]).first()
    if app is None:
        raise Refused(NOT_THERE)
    if not rbac.can_act_on(user, tenant, "application", "change", app):
        raise Refused(f"You need permission to change {app.name}.")
    try:
        kind, part, vendor, product = parse_identifier(row["proposal"]["identifier"])
        _check_kind("application", kind, part)
    except ValidationError as exc:
        raise Refused(str(next(iter(exc.detail.values())))) from None
    m = ProductMapping(tenant=tenant, application=app, kind=kind, part=part,
                       vendor=vendor[:128], product=product[:255])
    try:
        with transaction.atomic():
            m.save()
    except IntegrityError:
        raise Already(f"{app.name} is mapped to this product already.") from None
    return {"kind": "cpe", "id": str(m.pk), "name": str(app.name), "made": [m]}


def _accept_one(request, tenant, row, obs) -> dict:
    kind, user = row["kind"], request.user
    if kind == "platform":
        host = row_host(tenant, row)
        if host is None:
            raise Refused(NOT_THERE)
        return inventory_findings.accept_platform(request, tenant, row, host)
    if kind in inventory_findings.TEXT_KINDS:
        host = row_host(tenant, row)
        if host is None:
            raise Refused(NOT_THERE)
        return inventory_findings.accept_text(request, tenant, row, host)
    if not user.is_superuser and not rbac.has_action(user, tenant, *NEEDS[kind]):
        raise Refused(f"You need permission to {WHAT[kind]}.")
    if kind == "application":
        return inventory_findings.accept_application(request, tenant, row)
    if kind == "link":
        return inventory_findings.accept_link(request, tenant, row)
    if kind == "cpe":
        return accept_cpe(request, tenant, row)
    if kind == "eol":
        return eol_findings.accept(request, tenant, row)
    if outpost_findings.is_id(row["id"]):
        return outpost_findings.accept(request, tenant, row)
    o = obs[row["evidence"][0]["observed_id"]]
    return ACCEPT[kind](request, tenant, o)


ACCEPT = {"service": findings.accept_service, "software": findings.accept_software,
          "join": findings.accept_join}


def accept(request, tenant, ids, *, services=True, inventory_q=None, why="Accepted from Discovery",
           run=None) -> dict:
    """Accept the findings ``ids`` as ``request.user``. ``services``: the user
    may see service-scan findings; ``inventory_q``: the hosts whose inventory
    findings they may see, ``None`` for none. ``run``: accepted by itself, by
    the profile of that run (``discovery.automatic``).

    Answers ``created`` (``{finding, kind, id, name, accepted}``), ``already``
    (ids whose object was there: nothing was left to do) and ``refused``
    (``{id, title, reason}``)."""
    ids = list(dict.fromkeys(ids))
    rows, obs = service_rows(request, tenant, ids) if services else ({}, {})
    if inventory_q is not None:
        rows.update(inventory_rows(request, tenant, ids, inventory_q))
        rows.update(outpost_rows(request, tenant, ids))
    rows.update(eol_rows(request, tenant, ids, inventory_q, services=services))
    out: dict = {"created": [], "already": [], "refused": []}
    for fid in sorted(ids, key=lambda i: ORDER.get(i.partition(":")[0], 9)):
        row = rows.get(fid)
        if row is None:
            # An observation that is there and no longer proposes this.
            if fid.partition(":")[2] in obs:
                out["already"].append(fid)
            else:
                out["refused"].append({"id": fid, "title": "", "reason": NOT_THERE})
            continue
        try:
            with transaction.atomic(), cause(why):
                made = _accept_one(request, tenant, row, obs)
                record = _write_down(request, tenant, row, made, run)
        except Already:
            out["already"].append(fid)
            continue
        except Refused as exc:
            out["refused"].append({"id": fid, "title": row["title"], "reason": str(exc)})
            continue
        made.pop("made")
        made.pop("was", None)
        out["created"].append({"finding": fid, **made, "accepted": str(record.pk)})
    return out


def _write_down(request, tenant, row, made, run=None):
    from .models import AcceptedFinding

    host = row["host"] or {}
    return AcceptedFinding.objects.create(
        tenant=tenant, finding=row["id"][:200], kind=row["kind"], title=row["title"][:255],
        confidence=row["confidence"] or "",
        device_id=host["id"] if host.get("kind") == "device" else None,
        virtual_machine_id=host["id"] if host.get("kind") == "virtual_machine" else None,
        ip_address_id=host["id"] if host.get("kind") == "ip_address" else None,
        made=[_stamp(obj) for obj in made["made"]], was=made.get("was") or {},
        accepted_by=request.user, accepted_by_name=request.user.get_username()[:150],
        accepted_at=timezone.now(),
        **({"automatic": True, "run": run, "profile": run.profile,
            "profile_name": run.profile.name} if run is not None else {}))


def restamp(tenant, obj, before=None) -> None:
    """``obj`` was just changed by another accept: what made it still knows it
    as untouched. ``before``: its ``updated_at`` until then, to leave alone what
    somebody else had changed by then."""
    from .models import AcceptedFinding

    for rec in AcceptedFinding.objects.filter(tenant=tenant, made__contains=[{"id": str(obj.pk)}]):
        rec.made = [_stamp(obj) if m["id"] == str(obj.pk) and (
            before is None or m["at"] == before.isoformat()) else m for m in rec.made]
        rec.save(update_fields=["made"])


def _stamp(obj) -> dict:
    return {"type": obj._meta.label_lower, "id": str(obj.pk), "name": str(obj)[:200],
            "at": obj.updated_at.isoformat()}


# ─── take back ───────────────────────────────────────────────────────────────

CHANGED = "{} was changed since. Delete it on its own page."
IN_USE = "{} is used by something else now. Delete it on its own page."


def _made(tenant, item):
    """The object of a ``made`` entry as it is now; None when it is gone."""
    from django.apps import apps

    return apps.get_model(item["type"]).objects.filter(tenant=tenant, pk=item["id"]).first()


def _untouched(obj, item) -> None:
    if obj.updated_at.isoformat() != item["at"]:
        raise Refused(CHANGED.format(item["name"]))


def _may(user, tenant, slug, action, obj, words) -> None:
    if not user.is_superuser and not rbac.can_act_on(user, tenant, slug, action, obj):
        raise Refused(f"You need permission to {words}.")


def _undo_platform(user, tenant, rec) -> None:
    from api.models import Device, Platform, VirtualMachine

    host = rec.device or rec.virtual_machine
    item = rec.made[0]
    if host is not None and str(host.platform_id or "") == item["id"]:
        _may(user, tenant, "device" if rec.device_id else "virtualmachine", "change", host,
             f"change {host.name}")
        before = rec.was.get("platform")
        host.platform = Platform.objects.filter(tenant=tenant, pk=before).first() \
            if before else None
        host.save()
    platform = _made(tenant, item)
    if rec.was.get("created") and platform is not None and not (
            Device.objects.filter(platform=platform).exists()
            or VirtualMachine.objects.filter(platform=platform).exists()
            or platform.device_types.exists()) and (
            user.is_superuser or rbac.can_act_on(user, tenant, "platform", "delete", platform)):
        platform.delete()


def _undo_text(user, tenant, rec) -> None:
    """Put back what was recorded, unless somebody changed it since."""
    from django.utils.dateparse import parse_datetime

    obj = _made(tenant, rec.made[0])
    field = inventory_findings.TEXT_KINDS[rec.kind]
    if obj is None or getattr(obj, field) != rec.was["value"]:
        return
    slug = {"dns_name": "ipaddress"}.get(
        rec.kind, "device" if rec.device_id else "virtualmachine")
    _may(user, tenant, slug, "change", obj, f"change {rec.made[0]['name']}")
    setattr(obj, field, rec.was[field])
    if rec.kind == "version":
        obj.software_version_source = rec.was["source"]
        at = rec.was["seen_at"]
        obj.software_version_seen_at = parse_datetime(at) if at else None
    obj.save()


def _undo_link(user, tenant, rec) -> None:
    app = _made(tenant, rec.made[0])
    if app is None:
        return
    _untouched(app, rec.made[0])
    _may(user, tenant, "application", "change", app, f"change {app.name}")
    app.package_names = []
    app.save()


def _undo_cpe(user, tenant, rec) -> None:
    mapping = _made(tenant, rec.made[0])
    if mapping is None:
        return
    _may(user, tenant, "application", "change", mapping.application,
         f"change {mapping.application}")
    mapping.delete()


def _undo_join(user, tenant, rec) -> None:
    install = _made(tenant, rec.made[0])
    # Records from before a program could have several name the one.
    made = set(rec.was.get("services") or [rec.was.get("service")])
    left = None if install is None else [
        s for s in install.services.all() if str(s.pk) not in made]
    if left is None or len(left) == install.services.count():
        return
    _may(user, tenant, "installedsoftware", "change", install, f"change {install}")
    # Only the link this made.
    install.set_services(left)
    restamp(tenant, install)


def _built_on(app) -> bool:
    """Whether something else hangs on an application."""
    return any(getattr(app, name).exists() for name in (
        "children", "group_memberships", "service_templates", "flows", "flow_requirements",
        "required_as_source", "required_as_destination", "product_mappings",
        "vulnerability_exceptions"))


def _undo_added(user, tenant, rec) -> None:
    from api.models import InstalledSoftware

    slugs = {"api.service": "service", "api.installedsoftware": "installedsoftware",
             "api.application": "application"}
    # The last made goes first: an install before its application.
    for item in reversed(rec.made):
        obj = _made(tenant, item)
        if obj is None:
            continue
        slug = slugs[item["type"]]
        if slug == "application":
            installs = InstalledSoftware.objects.filter(application=obj)
            if rec.kind == "software":
                # Made along with the install: it stays while anything uses it.
                if installs.exists() or _built_on(obj) \
                        or obj.updated_at.isoformat() != item["at"]:
                    continue
            elif installs.exclude(source="discovery").exists() or _built_on(obj):
                raise Refused(IN_USE.format(item["name"]))
            _untouched(obj, item)
            _may(user, tenant, slug, "delete", obj, f"delete {item['name']}")
            # The installs its packages brought go with it.
            installs.delete()
            obj.delete()
            continue
        _untouched(obj, item)
        _may(user, tenant, slug, "delete", obj, f"delete {item['name']}")
        obj.delete()


UNDO = {"platform": _undo_platform, **dict.fromkeys(inventory_findings.TEXT_KINDS, _undo_text),
        "link": _undo_link, "cpe": _undo_cpe, "join": _undo_join,
        "eol": eol_findings.undo}


def take_back(user, tenant, records, *, ignore: bool) -> dict:
    """Undo accepted findings. ``ignore``: leave them ignored, so that they
    neither come back as findings nor are accepted again. Answers ``done``
    (record ids) and ``refused`` (``{id, reason}``)."""
    from .models import AcceptedFinding

    out: dict = {"done": [], "refused": []}
    # Applications last: an install found by the same scan goes first.
    for rec in sorted(records, key=lambda r: -ORDER.get(r.kind, 9)):
        try:
            with transaction.atomic():
                # One undone before this may have changed the same object.
                rec.refresh_from_db(fields=["made"])
                UNDO.get(rec.kind, _undo_added)(user, tenant, rec)
                AcceptedFinding.objects.filter(pk=rec.pk).update(
                    undone_at=timezone.now(), undone_by_name=user.get_username()[:150])
                if ignore:
                    _ignore(user, tenant, rec)
        except Refused as exc:
            out["refused"].append({"id": str(rec.pk), "reason": str(exc)})
            continue
        out["done"].append(str(rec.pk))
    return out


def _ignore(user, tenant, rec) -> None:
    from .models import (
        FindingDecision,
        HostOsFact,
        InventoryFindingDecision,
        ObservedService,
    )

    by = {"decided_by": user, "decided_by_name": user.get_username()[:150],
          "decided_at": timezone.now()}
    kind, _sep, rest = rec.finding.partition(":")
    if kept_by_id(rec.finding):
        evidence = ""
        if kind == "platform":
            host = rec.device or rec.virtual_machine
            fact = HostOsFact.objects.filter(
                tenant=tenant, device=rec.device, virtual_machine=rec.virtual_machine).first()
            if host is None or fact is None:
                return
            host.refresh_from_db(fields=["platform"])
            evidence = inventory_findings.platform_evidence(fact, host)
        elif kind in inventory_findings.TEXT_KINDS:
            evidence = rec.was[inventory_findings.TEXT_KINDS[kind]][:400]
        InventoryFindingDecision.objects.update_or_create(
            tenant=tenant, key=rec.finding, defaults={"kind": kind, "evidence": evidence, **by})
        return
    if kind == "cpe":
        obs = ObservedService.objects.filter(tenant=tenant,
                                             cpe__startswith=f"{rest.split(':', 1)[1]}:")
    else:
        obs = ObservedService.objects.filter(tenant=tenant, pk=rest)
    for o in obs:
        FindingDecision.objects.update_or_create(
            tenant=tenant, observed=o, kind=kind, defaults={"evidence": o.evidence_key(), **by})
