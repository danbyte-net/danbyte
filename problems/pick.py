"""The one field that names a part: what it offers for what was typed.

Empty it shows the parts of the problem's own object, typed the matches there
and then in all of Danbyte. Danbyte suggests no cause: only two facts put a part
first, an open alert on it or a change in the last 7 days, and both are shown.
"""
from __future__ import annotations

from collections import defaultdict

from django.db.models import (
    Case,
    CharField,
    DateTimeField,
    IntegerField,
    OuterRef,
    Q,
    Subquery,
    TextField,
    Value,
    When,
)
from django.db.models.functions import Cast
from django.utils import timezone

from api.natural import natural

from . import about
from .kinds import KINDS
from .parts import GROUPS, HOSTS, PARTS, connected, version_and_host

#: Of one kind while nothing is typed, and of one that was searched for.
FEW, SOME = 6, 8
ELSEWHERE = 12
LONGEST = 100


def _alerts(request, tenant, anchor) -> dict:
    """``{kind: {id: since when}}`` of what an open alert on the object is on."""
    rows = about._alerts(request, tenant, KINDS[anchor._meta.model_name], anchor)
    out: dict = defaultdict(dict)
    for ip, device, port, vm_port, at in () if rows is None else rows.order_by(
            "-opened_at").values_list(
            "target_ip", "target_ip__assigned_device", "target_ip__assigned_interface",
            "target_ip__assigned_vm_interface", "opened_at"):
        for slug, pk in (("ipaddress", ip), ("device", device), ("interface", port),
                         ("vminterface", vm_port)):
            if pk is not None:
                out[slug][pk] = at
    return out


def _changed(kind, seen_changes):
    """When a person last changed the row."""
    if seen_changes is None:
        return Value(None, output_field=DateTimeField())
    return Subquery(seen_changes.filter(
        object_type=kind.model._meta.label_lower,
        object_id=Cast(OuterRef("pk"), CharField()),
    ).order_by("-timestamp").values("timestamp")[:1])


def _by_name(kind):
    """The order of its first column: numbers in a name by their value."""
    model, path = kind.model, kind.find[0].split("__")
    for step in path[:-1]:
        model = model._meta.get_field(step).related_model
    first = kind.find[0]
    # Of the fields only these take a collation: an address sorts by itself.
    return natural(first) if type(model._meta.get_field(path[-1])) in (
        CharField, TextField) else first


def _matching(kind, words) -> Q:
    q = Q()
    for word in words:
        any_of = Q()
        for column in kind.find:
            any_of |= Q(**{f"{column}__icontains": word})
        q &= any_of
    return q


def _row(kind, obj, anchor, fact=None) -> dict:
    version, host = version_and_host(kind, obj, anchor)
    here = anchor is not None and host is not None and host.pk == anchor.pk
    return {
        "object_type": kind.slug, "id": str(obj.pk), "label": kind.label,
        "name": str(kind.name(obj)), "version": version,
        # Which device it is on is only said by _with_hosts.
        "where": "", "host": None if here or host is None else (host._meta.model_name, host.pk),
        "host_name": host.name if host is not None else "",
        "note": str(kind.note(obj) or ""), "fact": fact,
    }


def _fact(obj, alerts) -> dict | None:
    if obj.pk in alerts:
        return {"kind": "alert", "at": alerts[obj.pk]}
    return {"kind": "changed", "at": obj.changed_at} if obj.changed_at else None


def _of(user, tenant, kind, anchor, words, most, alerts=None, changes=None):
    """``(rows, whether there are more)`` of one kind on one object."""
    alerts = (alerts or {}).get(kind.slug, {})
    rows = kind.seen(user, tenant).filter(kind.on[anchor._meta.model_name](anchor.pk))
    if words:
        rows = rows.filter(_matching(kind, words))
    rows = rows.annotate(changed_at=_changed(kind, changes)).annotate(order=Case(
        When(pk__in=list(alerts), then=Value(0)), When(changed_at__isnull=False, then=Value(1)),
        default=Value(2), output_field=IntegerField())).order_by("order", _by_name(kind), "pk")
    found = list(rows.select_related(*kind.joins)[:most + 1])
    return [_row(kind, o, anchor, _fact(o, alerts)) for o in found[:most]], len(found) > most


def _with_hosts(user, tenant, rows) -> None:
    """Names the device a row is on, for a reader who may view it."""
    seen = {}
    for slug in HOSTS:
        ids = {r["host"][1] for r in rows if r["host"] and r["host"][0] == slug}
        if ids:
            seen[slug] = set(PARTS[slug].seen(user, tenant).filter(
                pk__in=ids).values_list("pk", flat=True))
    for r in rows:
        host, name = r.pop("host"), r.pop("host_name")
        if host and host[1] in seen.get(host[0], ()):
            r["where"] = name


def _on_a_named_host(user, tenant, words, not_on) -> list:
    """"aalborg-sw1 gi1/0/24": the first word names a device, the rest a part."""
    if len(words) < 2:
        return []
    for slug in HOSTS:
        hosts = PARTS[slug].seen(user, tenant).filter(name__istartswith=words[0])
        if not_on is not None:
            hosts = hosts.exclude(pk=not_on.pk)
        host = hosts.order_by(natural("name")).first()
        if host is None:
            continue
        out = []
        for kind in PARTS.values():
            if slug in (kind.on or {}):
                rows, _more = _of(user, tenant, kind, host, words[1:], SOME)
                out += [{**r, "host": (slug, host.pk)} for r in rows]
            if len(out) >= ELSEWHERE:
                break
        return out[:ELSEWHERE]
    return []


def _elsewhere(user, tenant, q, not_on, already) -> list:
    from api.search_index import SPECS
    from api.search_views import hits_of

    if out := _on_a_named_host(user, tenant, q.split(), not_on):
        return out
    hits = [h for h in hits_of(q, [s for s in PARTS if s in SPECS], user, tenant)
            if h not in already][:ELSEWHERE]
    objects = {}
    for slug in {s for s, _pk in hits}:
        kind = PARTS[slug]
        for o in kind.seen(user, tenant).filter(
                pk__in=[pk for s, pk in hits if s == slug]).select_related(*kind.joins):
            # The search also finds what is only alike: not here, where it was
            # asked for exactly.
            if not_on is None or kind.host_of(o) != not_on:
                objects[slug, str(o.pk)] = _row(kind, o, None)
    return [objects[h] for h in hits if h in objects]


def offered(request, problem, q: str) -> list[dict]:
    """``[{"title", "more", "parts"}]``, only what this person may view."""
    from audit.api import _visibility_q
    from audit.models import ChangeLogEntry

    user, tenant, q = request.user, problem.tenant, " ".join(q[:LONGEST].split())
    words, groups, already = q.split(), [], set()
    kind = PARTS[problem.object_type]
    anchor = kind.seen(user, tenant).filter(pk=problem.object_id).select_related(
        *kind.joins).first()
    if anchor is not None:
        seen, alerts = _visibility_q(request), _alerts(request, tenant, anchor)
        changes = None if seen is None else ChangeLogEntry.objects.filter(
            seen, routine=False, timestamp__gte=timezone.now() - about.CHANGES_SINCE)
        if all(w.lower() in str(kind.name(anchor)).lower() for w in words):
            changed = kind.of_tenant(tenant).filter(pk=anchor.pk).annotate(
                changed_at=_changed(kind, changes)).values_list("changed_at", flat=True).first()
            anchor.changed_at = changed
            groups.append({"title": kind.label, "more": False, "parts": [
                _row(kind, anchor, anchor, _fact(anchor, alerts[kind.slug]))]})
        for title, kinds in GROUPS.items():
            rows, more = [], False
            for k in kinds:
                if problem.object_type in (k.on or {}):
                    got, has_more = _of(user, tenant, k, anchor, words, SOME if q else FEW,
                                        alerts, changes)
                    rows, more = rows + got, more or has_more
            if rows:
                rows.sort(key=lambda r: {"alert": 0, "changed": 1}[r["fact"]["kind"]]
                          if r["fact"] else 2)
                groups.append({"title": title, "more": more, "parts": rows})
        already = {(r["object_type"], r["id"]) for g in groups for r in g["parts"]}
    if q:
        rows = _elsewhere(user, tenant, q, anchor, already)
        if rows:
            groups.append({"title": "Elsewhere", "more": False, "parts": rows})
    every = [r for g in groups for r in g["parts"]]
    _with_hosts(user, tenant, every)
    _name_cables(user, tenant, every)
    return groups


def _name_cables(user, tenant, rows) -> None:
    """A cable is told by its ends."""
    cables = {r["id"]: r for r in rows if r["object_type"] == "cable"}
    if cables:
        objects = PARTS["cable"].seen(user, tenant).filter(pk__in=list(cables))
        for (_slug, pk), ends in connected(user, tenant, [("cable", o) for o in objects]).items():
            cables[str(pk)]["note"] = ends
