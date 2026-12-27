"""What is known about one object that a problem is reported on. Each part is
only read for somebody who may view it."""
from __future__ import annotations

import datetime as dt

from django.utils import timezone

from auth_api import rbac

CHANGES = 10
CHANGES_SINCE = dt.timedelta(days=7)
#: Of a site or a circuit with many of them.
ALERTS = 20

_ON = {
    "device": "target_ip__assigned_device",
    "virtualmachine": "target_ip__assigned_vm",
    "site": "target_ip__site",
}


def _named(obj, name="name") -> dict:
    return {"id": str(obj.pk), "name": getattr(obj, name)}


def _alerts(request, tenant, kind, obj):
    """The firing alerts on the object that this person may see."""
    from monitoring.views import _alert_base

    path = _ON.get(kind.slug)
    if path is None:
        return None
    return _alert_base(request, tenant).filter(status="firing", **{path: obj.pk})


def maintenance(request, tenant, kind, obj, now=None) -> list:
    """The events that count now, touch the object, and are this person's to
    view."""
    from monitoring.models import MaintenanceEvent

    now = now or timezone.now()
    events = rbac.restrict_queryset(
        MaintenanceEvent.objects.filter(tenant=tenant), request.user, tenant,
        "maintenanceevent", "view").filter(
        status__is_closed=False, starts_at__lte=now,
        impacts__object_type=kind.model._meta.label_lower, impacts__object_id=obj.pk,
    ).distinct().order_by("starts_at")
    out = []
    for e in events:
        window = e.window_at(now)
        if window and window[0] <= now <= window[1]:
            until = window[1] if e.rule is not None else e.ends_at or e.etr
            out.append({"id": str(e.pk), "title": e.name, "until": until})
    return out


def known_down_since(request, tenant, kind, obj) -> dt.datetime | None:
    """Since when it doesn't answer, by the alerts this person may see."""
    if kind.slug == "site":
        return None
    alerts = _alerts(request, tenant, kind, obj)
    if alerts is None:
        return None
    return alerts.filter(check_status="down", template__kind="icmp").order_by(
        "opened_at").values_list("opened_at", flat=True).first()


def _changes(request, kind, obj, now) -> list:
    from audit.api import ChangeLogSerializer, _visibility_q
    from audit.models import ChangeLogEntry

    seen = _visibility_q(request)
    if seen is None:
        return []
    rows = ChangeLogEntry.objects.filter(
        seen, object_type=kind.model._meta.label_lower, object_id=str(obj.pk),
        timestamp__gte=now - CHANGES_SINCE).select_related("user").order_by("-timestamp")[:CHANGES]
    out = []
    for row in ChangeLogSerializer(rows, many=True, context={"request": request}).data:
        fields = [str(name).replace("_", " ") for name in row.get("changes") or {}]
        more = f" and {len(fields) - 5} more" if len(fields) > 5 else ""
        out.append({"id": str(row["id"]), "at": row["timestamp"], "user": row["user_name"],
                    "action": row["action"],
                    "summary": row["cause"] or ", ".join(fields[:5]) + more})
    return out


def _support(request, tenant, device) -> dict:
    from api import support_coverage as sc
    from api.models import SupportContract

    contracts = rbac.restrict_queryset(
        SupportContract.objects.filter(tenant=tenant), request.user, tenant,
        "supportcontract", "view").filter(coverage__device=device)
    best = contracts.order_by(*sc.contract_order()).first()
    covered = sc.device_payload(device, request)
    return {"contract": best and {"id": str(best.pk), "name": str(best),
                                  "number": best.contract_number},
            "until": covered["end"], "state": covered["status"]}


def facts(request, tenant, kind, obj) -> dict:
    """The object beside a problem on it. A key that is missing is one this
    person may not see."""
    from oncall.mail import alert_target, alert_title

    now, user, out = timezone.now(), request.user, {}
    rows = rbac.ViewableRows(user, tenant)
    ip = getattr(obj, "primary_ip", None)
    if ip is not None and rows.may_view("ipaddress", ip.pk):
        out["address"] = ip.ip_address
    if kind.slug == "device":
        if obj.device_type_id:
            model = obj.device_type
            out["type"] = f"{model.manufacturer.name} {model.name or model.model}"
        out["serial"] = obj.serial_number or ""
        if obj.rack_id and rows.may_view("rack", obj.rack_id):
            out["rack"] = _named(obj.rack)
        if rbac.has_action(user, tenant, "supportcoverage", "view"):
            out["support"] = _support(request, tenant, obj)
    if kind.slug == "circuit":
        out["type"] = obj.provider.name
    site = getattr(obj, "site", None)
    if site is not None and rows.may_view("site", site.pk):
        out["site"] = _named(site)
    alerts = _alerts(request, tenant, kind, obj)
    if alerts is not None and rbac.has_action(user, tenant, "ipaddress", "view"):
        order = {s: n for n, s in enumerate(("critical", "warning"))}
        found = alerts.select_related("target_ip__assigned_device", "template",
                                      "watched_endpoint").order_by("-opened_at")[:ALERTS]
        out["alerts"] = [{
            "id": str(a.pk), "title": alert_title(a), "severity": a.severity,
            "target": alert_target(a), "opened_at": a.opened_at}
            for a in sorted(found, key=lambda a: order.get(a.severity, 9))]
    out["changes"] = _changes(request, kind, obj, now)
    if rbac.has_action(user, tenant, "maintenanceevent", "view"):
        out["maintenance"] = maintenance(request, tenant, kind, obj, now)
    return out


def person(contact, user, name: str) -> dict | None:
    """Who did something. The people who work on a problem read each other's
    names, as in the plan of who is on call. ``id`` is that of the contact."""
    from auth_api.avatars import avatar_for

    if contact is None and not name:
        return None
    account = user or (contact.user if contact is not None else None)
    return {"id": str(contact.pk) if contact is not None else None,
            "name": name or contact.name, "avatar": avatar_for(account) if account else None}
