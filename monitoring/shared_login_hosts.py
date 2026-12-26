"""On which hosts a shared login is used, and who may use it: the figures of the
list and the tabs of its page. Which hosts those are is decided in
``monitoring.credentials``; nothing here reads a secret."""
from __future__ import annotations

from django.contrib.auth import get_user_model
from django.contrib.auth.models import Group
from django.db.models import CharField, Count, F, Max, Q, Sum, Value
from django.utils import timezone
from rest_framework.exceptions import ValidationError

from auth_api import rbac

from . import host_key_trust
from .credentials import CredentialResolver, as_set, ids_of, scope_q
from .models import SharedCredential, SharedLoginUse

MAX_PAGE = 200
SSH = ("ssh_key", "ssh_password")


def _kinds():
    """``(kind in credentials, RBAC type, model)``."""
    from api.models import Device, VirtualMachine

    return (("device", "device", Device), ("virtual_machine", "virtualmachine", VirtualMachine))


def used(login_id, *, device_id=None, virtual_machine_id=None) -> None:
    """It signed in there, now."""
    where = {"login_id": login_id, "device_id": device_id,
             "virtual_machine_id": virtual_machine_id}
    now = timezone.now()
    if SharedLoginUse.objects.filter(**where).update(last_used_at=now, times=F("times") + 1):
        return
    if SharedCredential.objects.filter(pk=login_id).exists():
        SharedLoginUse.objects.get_or_create(**where, defaults={"last_used_at": now})


def facts(rows, user, tenant) -> dict:
    """``{id: {hosts, last_used_at, times_used}}`` for a page of logins: two or four
    queries for the hosts of all of them, one for the uses."""
    rows = list(rows)
    seen, there = dict.fromkeys((r.pk for r in rows), 0), dict.fromkeys((r.pk for r in rows), 0)
    ids = {r.pk: ids_of(r) for r in rows}
    for kind, slug, model in _kinds():
        counts = {}
        for n, row in enumerate(rows):
            q = scope_q(row, ids[row.pk], kind)
            if q is not None:
                counts[f"n{n}"] = Count("pk", filter=q) if q else Count("pk")
        if not counts:
            continue
        hosts = model.objects.filter(tenant=tenant)
        everything = hosts.aggregate(**counts)
        visible = rbac.restrict_queryset(hosts, user, tenant, slug, "view")
        mine = everything if visible is hosts else hosts.filter(
            pk__in=visible.order_by().values("pk")).aggregate(**counts)
        for n, row in enumerate(rows):
            there[row.pk] += everything.get(f"n{n}", 0)
            seen[row.pk] += mine.get(f"n{n}", 0)
    uses = {u["login_id"]: u for u in SharedLoginUse.objects.filter(login__in=rows).values(
        "login_id").annotate(last=Max("last_used_at"), times=Sum("times"))}
    return {r.pk: {
        "hosts": {"count": seen[r.pk], "hidden": there[r.pk] - seen[r.pk]},
        "last_used_at": uses.get(r.pk, {}).get("last"),
        "times_used": uses.get(r.pk, {}).get("times", 0)} for r in rows}


# ── its hosts ────────────────────────────────────────────────────────────────


def _number(params, name: str, default: int, most: int) -> int:
    try:
        return max(1, min(int(params.get(name) or default), most))
    except ValueError:
        raise ValidationError({name: ["A number."]}) from None


def page(login, user, tenant, params) -> dict:
    size = _number(params, "page_size", 25, MAX_PAGE)
    number = _number(params, "page", 1, 1_000_000)
    ids, lists, found, total, hidden = ids_of(login), [], [], 0, 0
    facets = {"kind": {}, "site": {}, "role": {}}
    for kind, slug, model in _kinds():
        q = scope_q(login, ids, kind)
        if q is None:
            continue
        hosts = model.objects.filter(tenant=tenant).filter(q)
        mine = rbac.restrict_queryset(hosts, user, tenant, slug, "view")
        if mine is not hosts:
            # A constraint may join; one row per host.
            mine = hosts.filter(pk__in=mine.order_by().values("pk"))
        seen = mine.count()
        total += seen
        hidden += 0 if user.is_superuser else hosts.count() - seen
        if seen:
            facets["kind"][slug] = {"id": slug, "name": "", "count": seen}
        for field in ("site", "role"):
            for row in mine.order_by().values(f"{field}_id", f"{field}__name").annotate(
                    n=Count("pk")):
                pk = str(row[f"{field}_id"] or "")
                one = facets[field].setdefault(
                    pk, {"id": pk, "name": row[f"{field}__name"] or "", "count": 0})
                one["count"] += row["n"]
        if params.get("kind") in (None, "", slug):
            mine = _narrow(mine, login, ids, kind, params)
            found.append(mine.count())
            lists.append(mine.order_by().values("pk", "name").annotate(
                kind=Value(kind, CharField())))
    rows = []
    if lists:
        names = lists[0].union(*lists[1:], all=True) if len(lists) > 1 else lists[0]
        start = (number - 1) * size
        rows = _rows(login, user, tenant, list(names.order_by("name", "pk")[start:start + size]))
    return {
        "count": sum(found), "total": total, "hidden": hidden, "page": number, "results": rows,
        "facets": {k: sorted(v.values(), key=lambda o: o["name"].lower())
                   for k, v in facets.items()}}


def _narrow(hosts, login, ids, kind, params):
    from .my_logins_api import is_uuid

    text = (params.get("search") or "").strip()
    if text:
        hosts = hosts.filter(Q(name__icontains=text) | Q(primary_ip__ip_address__startswith=text)
                             | Q(site__name__icontains=text) | Q(role__name__icontains=text)
                             | Q(platform__name__icontains=text))
    for field in ("site", "role"):
        asked = params.get(field)
        if asked == "none":
            hosts = hosts.filter(**{f"{field}__isnull": True})
        elif asked:
            if not is_uuid(asked):
                raise ValidationError({field: ["Not an id."]})
            hosts = hosts.filter(**{f"{field}_id": asked})
    by = params.get("by")
    if by == "hand":
        hosts = hosts.filter(pk__in=ids["devices" if kind == "device" else "virtual_machines"])
    elif by == "rule":
        rule = scope_q(login, {**ids, "devices": [], "virtual_machines": []}, kind)
        hosts = hosts.none() if rule is None else hosts.filter(rule)
    elif by:
        raise ValidationError({"by": ["hand or rule."]})
    return hosts


def _rows(login, user, tenant, names) -> list[dict]:
    whole, mine = as_set(login), {}
    pks = {kind: [n["pk"] for n in names if n["kind"] == kind] for kind, *_ in _kinds()}
    for kind, slug, model in _kinds():
        if not pks[kind]:
            continue
        hosts = model.objects.filter(tenant=tenant, pk__in=pks[kind])
        change = set(rbac.restrict_queryset(hosts, user, tenant, slug, "change").values_list(
            "pk", flat=True))
        uses = {getattr(u, f"{kind}_id"): u for u in SharedLoginUse.objects.filter(
            login=login, **{f"{kind}__in": pks[kind]})}
        for h in hosts.select_related("site", "role", "platform", "primary_ip").prefetch_related(
                "tags"):
            address = host_key_trust.address_of(h)
            use = uses.get(h.pk)
            mine[kind, h.pk] = {
                "id": str(h.pk), "kind": slug, "name": h.name or str(h),
                "address": address,
                **{f: {"id": str(o.pk), "name": o.name, "color": getattr(o, "color", "") or ""}
                   if (o := getattr(h, f)) else None for f in ("role", "site", "platform")},
                "why": CredentialResolver.why(whole, kind, h),
                "by_hand": (kind, h.pk) in whole.named, "may_change": h.pk in change,
                "last_used_at": use.last_used_at if use else None,
                "times_used": use.times if use else 0, "key": None}
    if login.kind in SSH and names:
        accepted = host_key_trust.accepted_at(tenant, pks["device"], pks["virtual_machine"])
        for at, row in mine.items():
            if not row["address"]:
                continue
            row["key"] = "accepted" if any(
                address == host_key_trust.bare(row["address"]) and port == (login.port or 22)
                for address, port, _key in accepted.get(at, ())) else "not_accepted"
    return [mine[n["kind"], n["pk"]] for n in names if (n["kind"], n["pk"]) in mine]


# ── who may use it ───────────────────────────────────────────────────────────


def holders(login, user, tenant) -> list[dict]:
    """The groups and users of ``tenant`` whose permissions let them *use* or *reveal*
    this login, with the sites that limit it. Superusers aren't listed: they always
    may."""
    from auth_api.models import ObjectPermission
    from auth_api.object_types import grant_covers
    from auth_api.people_api import member_q
    from auth_api.permissions import can_manage_deployment

    User = get_user_model()
    here = User.objects.filter(member_q(tenant), is_active=True)
    groups = Group.objects.all() if can_manage_deployment(user) else Group.objects.filter(
        user__in=here)
    found: dict = {}
    for perm in ObjectPermission.objects.filter(enabled=True).filter(
            Q(tenants=tenant) | Q(tenants__isnull=True)).distinct().prefetch_related("sites"):
        verbs = [v for v in ("use", "reveal") if v in (perm.actions or [])
                 and grant_covers(perm.object_types, "sharedcredential")
                 and rbac._reaches(perm, "sharedcredential", v)
                 and _covers(perm, login, v)]
        if not verbs:
            continue
        sites = {s.name for s in perm.sites.all() if s.tenant_id == tenant.pk}
        people = [("group", g.pk, g.name) for g in groups.filter(
            object_permissions=perm).distinct()]
        people += [("user", u.pk, u.get_username()) for u in here.filter(
            object_permissions=perm).distinct()]
        for who in people:
            row = found.setdefault(who, {
                "kind": who[0], "id": who[1], "name": who[2], "use": None, "reveal": None})
            for verb in verbs:
                # Any one without sites counts everywhere.
                row[verb] = [] if not perm.sites.all() or row[verb] == [] else sorted(
                    {*(row[verb] or []), *sites})
    return sorted(found.values(), key=lambda r: (r["kind"], r["name"].lower()))


def _covers(perm, login, verb) -> bool:
    """Whether a grant reaches this login. Sites limit *use* host by host, and
    *reveal* to logins for those sites alone."""
    if perm.constraints:
        q = rbac._perm_q(perm, None, verb)
        if not rbac._q_fits(SharedCredential, q) or not SharedCredential.objects.filter(
                pk=login.pk).filter(q).exists():
            return False
    limit = {s.pk for s in perm.sites.all()}
    if verb == "use" or not limit:
        return True
    sites = {s.pk for s in login.sites.all()}
    return bool(sites) and not login.all_hosts and sites <= limit
