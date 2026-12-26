"""SLA figures: from status changes to an agreement's number for a period.

Per check → per object → per unit → per agreement:

* **check**: its status segments (:func:`monitoring.timeline.segments_for_pairs`)
  classified by the agreement's counting rules, cut to service hours and the
  member's time in the agreement, minus maintenance and exclusions, with
  short outages forgiven (:mod:`monitoring.sla_time`);
* **object**: its counted checks combined - *all must pass* (down while any
  is down) or *weighted* (the weighted mean of their seconds, a required
  check's down time always counting);
* **unit**: a member, or a redundancy group of members, which is down only
  while all of them are;
* **agreement**: the units' time-weighted mean (sum up / sum measured), or
  the worst unit.

Every figure carries its coverage - measured time over service time - and
the agreement carries an error budget: the down time the target allows over
the whole period, and how much of it is spent.

Results are stored per period in :class:`SlaPeriodResult`; :func:`refresh`
keeps the open period current, closes the one that ended, recomputes it
while exclusions may still be added, and freezes it after ``GRACE``.
"""
from __future__ import annotations

import fnmatch
import logging
from collections import defaultdict
from datetime import date, datetime, time, timedelta
from zoneinfo import ZoneInfo

from django.conf import settings
from django.db.models import Q
from django.utils import timezone

from core.tenant_lock import leave_out

from . import sla_stale
from . import sla_time as st
from .gaps import AWAY
from .timeline import segments_for_pairs

log = logging.getLogger("monitoring.sla")

#: How long after a period ends exclusions may still be added.
GRACE = timedelta(days=7)
#: Maintenance events in these states never happened, or were never agreed.
_NOT_MAINTENANCE = ("cancelled", "rescheduled", "tentative")
MAX_INCIDENTS = 500


# ─── periods ────────────────────────────────────────────────────────────────


def agreement_tz(agreement) -> str:
    return agreement.timezone or agreement_tz_for_tenant(agreement.tenant)


def agreement_tz_for_tenant(tenant) -> str:
    """The tenant's display timezone - an agreement without its own uses it."""
    try:
        from core.effective_settings import effective_datetime_values

        tz = effective_datetime_values(tenant).get("timezone")
    except Exception:  # noqa: BLE001
        tz = None
    return tz or settings.TIME_ZONE or "UTC"


def period_for(agreement, when: datetime) -> tuple[str, datetime, datetime]:
    """``(key, start, end)`` of the period containing ``when``."""
    p = agreement.period
    if p.startswith("rolling_"):
        days = int(p.split("_")[1])
        return "rolling", when - timedelta(days=days), when
    zone = ZoneInfo(agreement_tz(agreement))
    local = when.astimezone(zone)
    y, m = local.year, local.month
    if p == "year":
        a, b, key = date(y, 1, 1), date(y + 1, 1, 1), f"{y}"
    elif p == "quarter":
        q = (m - 1) // 3
        a = date(y, 3 * q + 1, 1)
        b = date(y + 1, 1, 1) if q == 3 else date(y, 3 * q + 4, 1)
        key = f"{y}-Q{q + 1}"
    else:
        a = date(y, m, 1)
        b = date(y + 1, 1, 1) if m == 12 else date(y, m + 1, 1)
        key = f"{y}-{m:02d}"
    return key, datetime.combine(a, time(0), zone), datetime.combine(b, time(0), zone)


def previous_period(agreement, when: datetime):
    """The calendar period before the one containing ``when``; None for a
    rolling agreement, which has no closed periods."""
    if agreement.period.startswith("rolling_"):
        return None
    _key, start, _end = period_for(agreement, when)
    return period_for(agreement, start - timedelta(microseconds=1))


def period_by_key(agreement, key: str):
    """``(key, start, end)`` for a stored key like "2026-09" or "2026-Q3"."""
    if key == "rolling":
        return period_for(agreement, timezone.now())
    zone = ZoneInfo(agreement_tz(agreement))
    try:
        if "-Q" in key:
            y, q = key.split("-Q")
            when = datetime(int(y), 3 * (int(q) - 1) + 1, 15, tzinfo=zone)
        elif "-" in key:
            y, m = key.split("-")
            when = datetime(int(y), int(m), 15, tzinfo=zone)
        else:
            when = datetime(int(key), 6, 15, tzinfo=zone)
    except ValueError:
        return None
    return period_for(agreement, when)


# ─── rules ──────────────────────────────────────────────────────────────────


def rules_for(agreement, result=None) -> dict:
    """The rules a period runs under: the revision stored on its result once
    it is closed, else the agreement's current ones."""
    if result is not None and result.revision != agreement.revision:
        rev = agreement.revisions.filter(number=result.revision).first()
        if rev is not None:
            return rev.rules
    return agreement.rules()


def _time_rules(r: dict) -> st.Rules:
    return st.Rules(
        degraded=st.DOWN if r.get("count_degraded_as") == "down" else st.UP,
        stale=st.DOWN if r.get("count_stale_as") == "down" else st.UNMEASURED,
        unknown=st.DOWN if r.get("count_unknown_as") == "down" else st.UNMEASURED,
    )


# ─── members ────────────────────────────────────────────────────────────────


def _selector_devices(group):
    """Devices a group's selector matches (empty when it has no selector)."""
    from api.models import Device

    if not group.use_selector:
        return []
    qs = Device.objects.filter(tenant_id=group.tenant_id)
    sites = list(group.match_sites.values_list("pk", flat=True))
    roles = list(group.match_roles.values_list("pk", flat=True))
    types = list(group.match_device_types.values_list("pk", flat=True))
    platforms = list(group.match_platforms.values_list("pk", flat=True))
    if not (sites or roles or types or platforms or group.match_tags or group.match_name):
        return []  # a selector with nothing set must not mean "every device"
    if sites:
        qs = qs.filter(site_id__in=sites)
    if roles:
        qs = qs.filter(role_id__in=roles)
    if types:
        qs = qs.filter(device_type_id__in=types)
    if platforms:
        qs = qs.filter(platform_id__in=platforms)
    for slug in group.match_tags or []:
        qs = qs.filter(tags__slug=slug)
    devices = list(qs.distinct().only("id", "name", "site_id", "primary_ip_id"))
    if group.match_name:
        pat = group.match_name.lower()
        devices = [d for d in devices if fnmatch.fnmatch((d.name or "").lower(), pat)]
    return devices


def resolve_members(agreement, start: datetime, end: datetime) -> list[dict]:
    """Every member in the agreement at some point in ``[start, end)``:
    explicit ones (minus those that left before) and selector matches (minus
    explicit exclusions), with switch stacks folded (:func:`_fold_stacks`).
    Each with the part of the period it was in."""
    from .models import SlaMember

    rows = list(
        SlaMember.objects.filter(agreement=agreement)
        .filter(Q(left_at__isnull=True) | Q(left_at__gt=start))
        .filter(joined_at__lt=end)
        .select_related("group")
    )
    excluded = {(m.group_id, m.object_type, m.object_id) for m in rows if m.excluded}
    live = {str(m.id) for m in rows if m.left_at is None}
    out = []
    seen = set()
    for m in rows:
        if m.excluded:
            continue
        seen.add((m.group_id, m.object_type, m.object_id))
        out.append({
            "member_id": str(m.id), "group": m.group, "object_type": m.object_type,
            "object_id": m.object_id, "site_id": m.object_site_id,
            "redundancy_group": m.redundancy_group, "monitor_ip_id": m.monitor_ip_id,
            "active": (max(start, m.joined_at), min(end, m.left_at or end)),
        })
    for group in agreement.check_groups.all():
        for d in _selector_devices(group):
            key = (group.id, "api.device", d.id)
            if key in seen or key in excluded:
                continue
            seen.add(key)
            out.append({
                "member_id": None, "group": group, "object_type": "api.device",
                "object_id": d.id, "site_id": d.site_id, "redundancy_group": "",
                "monitor_ip_id": None, "active": (start, end),
            })
    return _fold_stacks(agreement, out, excluded, live)


#: A switch stack as one member.
VC = "api.virtualchassis"


def _fold_stacks(agreement, entries: list[dict], excluded: set, live: set) -> list[dict]:
    """A switch stack counts once where it has to.

    Only a stack's master usually has an address, so its other members,
    measured on their own, were "no data" rows beside a healthy stack. A
    group's device entries whose devices share a chassis become one chassis
    entry when the chassis itself is in the group, or when one of those
    devices has no address of its own for the group's target. A stack whose
    members all have addresses (a firewall pair, MLAG) keeps its devices as
    they are, so their figures do not move.

    Chassis membership is read as it is now, like a selector. An excluded
    chassis keeps its selector-matched members out; an excluded device keeps
    out only that match. The folded entry lists every folded row in
    ``member_ids`` (:func:`_stack_entry` picks its id and redundancy label),
    spans the earliest start to the latest end, sits at the stack owner's
    site, and names the folded devices in ``via``. ``stack`` is the stack
    owner-first (:func:`monitoring.vc_stack.stacks`), for the addresses and
    maintenance. ``live`` holds the ids of rows that have not left.
    Agreements with no stack come back as given."""
    from api.models import Device, IPAddress

    from .vc_stack import stacks

    dev_ids = {e["object_id"] for e in entries if e["object_type"] == "api.device"}
    own_vcs = {e["object_id"] for e in entries if e["object_type"] == VC}
    info = {}
    if dev_ids:
        info = {
            pk: (vc, ip) for pk, vc, ip in Device.objects.filter(
                tenant_id=agreement.tenant_id, pk__in=dev_ids, virtual_chassis_id__isnull=False,
            ).values_list("pk", "virtual_chassis_id", "primary_ip_id")
        }
    if not info and not own_vcs:
        return entries
    members = stacks({vc for vc, _ip in info.values()} | own_vcs, agreement.tenant_id)
    # A device pointing at a chassis outside the tenant stays itself.
    stack_of = {pk: vc for pk, (vc, _ip) in info.items() if vc in members}

    def vc_of(e):
        if e["object_type"] == VC:
            return e["object_id"]
        return stack_of.get(e["object_id"]) if e["object_type"] == "api.device" else None

    kept = [
        e for e in entries
        if not (e["object_type"] == "api.device" and e["member_id"] is None
                and vc_of(e) is not None and (e["group"].id, VC, vc_of(e)) in excluded)
    ]
    need_all = {
        e["object_id"] for e in kept
        if e["object_type"] == "api.device" and e["object_id"] in stack_of
        and e["group"].target == "all"
    }
    with_ips = set(
        IPAddress.objects.filter(tenant_id=agreement.tenant_id, assigned_device_id__in=need_all)
        .values_list("assigned_device_id", flat=True).distinct()
    ) if need_all else set()
    fold = {(e["group"].id, e["object_id"]) for e in kept if e["object_type"] == VC}
    for e in kept:
        vc = vc_of(e)
        if vc is None or e["object_type"] != "api.device":
            continue
        own = (e["object_id"] in with_ips if e["group"].target == "all"
               else bool(info[e["object_id"]][1]))
        if not own:
            fold.add((e["group"].id, vc))
    if not fold:
        return kept

    out: list = []
    parts: dict = {}
    for e in kept:
        key = (e["group"].id, vc_of(e))
        if key not in fold:
            out.append(e)
            continue
        if key not in parts:
            parts[key] = (len(out), [])
            out.append(None)
        parts[key][1].append(e)
    for (_group, vc), (slot, folded) in parts.items():
        out[slot] = _stack_entry(vc, folded, members.get(vc, []), live)
    return out


def _stack_entry(vc, parts: list[dict], stack: list, live: set) -> dict:
    """One chassis entry from a stack's entries in one group.

    Its rows rank by what they stand for, never by id: the chassis row, the
    stack owner's, the measured member's, then the other members' by
    position. The first non-empty redundancy label in that order is the
    stack's, so a master in a redundancy group keeps the stack in it. The
    entry's ``member_id``, which exclusions are written against, is the
    first row that has not left, else the first row."""
    from .vc_stack import measured_member

    own = [p for p in parts if p["object_type"] == VC]
    owner = stack[0] if stack else None
    measured = measured_member(stack)
    position = {d.id: i for i, d in enumerate(stack)}

    def role(p):
        if p["object_type"] == VC:
            return 0
        if owner is not None and p["object_id"] == owner.id:
            return 1
        if measured is not None and p["object_id"] == measured.id:
            return 2
        return 3 + position.get(p["object_id"], len(stack))

    def rank(p):
        # The latest row of an object first, then the id to settle a tie.
        return (role(p), p["member_id"] not in live, -p["active"][1].timestamp(),
                p["member_id"])

    rows = sorted((p for p in parts if p["member_id"]), key=rank)
    lead = next((p for p in rows if p["member_id"] in live), rows[0] if rows else None)
    member_id = lead["member_id"] if lead else None
    ids = ([member_id] + [p["member_id"] for p in rows if p["member_id"] != member_id]
           if member_id else [])
    devices = {p["object_id"] for p in parts if p["object_type"] == "api.device"}
    return {
        "member_id": member_id, "member_ids": ids, "group": parts[0]["group"],
        "object_type": VC, "object_id": vc,
        "site_id": owner.site_id if owner else (own[0]["site_id"] if own else None),
        "redundancy_group": next(
            (p["redundancy_group"] for p in rows if p["redundancy_group"]), ""),
        "monitor_ip_id": None,
        "active": (min(p["active"][0] for p in parts), max(p["active"][1] for p in parts)),
        "via": [{"id": str(d.id), "name": d.name} for d in stack if d.id in devices],
        "stack": stack,
    }


def _objects(members) -> dict:
    """``{(object_type, id): object}`` for names, sites and addresses."""
    from api.models import Circuit, Device, IPAddress, Prefix, VirtualChassis, VirtualMachine

    by_type = defaultdict(set)
    for m in members:
        by_type[m["object_type"]].add(m["object_id"])
    out = {}
    for label, model in (
        ("api.device", Device), ("api.virtualmachine", VirtualMachine),
        ("api.ipaddress", IPAddress), ("api.prefix", Prefix), ("api.circuit", Circuit),
        (VC, VirtualChassis),
    ):
        if by_type[label]:
            for o in model.objects.filter(pk__in=by_type[label]):
                out[(label, o.pk)] = o
    return out


def address_key(m) -> tuple:
    """How :func:`_addresses` keys a member: the same object can stand for
    different addresses in two groups, or with a monitor address."""
    return (m["object_type"], m["object_id"], m["group"].target, m.get("monitor_ip_id"))


def _addresses(members, objects) -> dict:
    """``{address_key(member): [ip_id, ...]}`` - the addresses whose checks
    stand for each member's object."""
    from api.models import IPAddress

    need_all = defaultdict(set)
    for m in members:
        if m["group"].target == "all" and m["object_type"] != "api.ipaddress":
            need_all[m["object_type"]].add(m["object_id"])
    all_ips = defaultdict(list)
    if need_all["api.device"]:
        for ip_id, dev_id in IPAddress.objects.filter(
            assigned_device_id__in=need_all["api.device"]
        ).values_list("id", "assigned_device_id"):
            all_ips[("api.device", dev_id)].append(ip_id)
    if need_all["api.virtualmachine"]:
        for ip_id, vm_id in IPAddress.objects.filter(
            assigned_vm_id__in=need_all["api.virtualmachine"]
        ).values_list("id", "assigned_vm_id"):
            all_ips[("api.virtualmachine", vm_id)].append(ip_id)
    circuit_ips = _circuit_addresses(
        [m["object_id"] for m in members
         if m["object_type"] == "api.circuit" and not m.get("monitor_ip_id")]
    )
    prefix_ips = _prefix_addresses(
        [objects[(m["object_type"], m["object_id"])] for m in members
         if m["object_type"] == "api.prefix" and (m["object_type"], m["object_id"]) in objects]
    )
    stack_ips = _stack_addresses(members)
    out = {}
    for m in members:
        key = (m["object_type"], m["object_id"])
        o = objects.get(key)
        if o is None:
            ips = []
        elif m["object_type"] == VC:
            # The stack's primary address: the owner's, else the first member
            # by position that has one. "Every address": all its members'.
            stack = m.get("stack") or []
            if m["group"].target == "all":
                ips = [ip for d in stack for ip in stack_ips.get(d.id, [])]
                m["measured_devices"] = [d.id for d in stack if stack_ips.get(d.id)]
            else:
                from .vc_stack import measured_member

                d = measured_member(stack)
                ips = [d.primary_ip_id] if d else []
                m["measured_devices"] = [d.id] if d else []
        elif m.get("monitor_ip_id"):
            ips = [m["monitor_ip_id"]]
        elif m["object_type"] == "api.circuit":
            ips = circuit_ips.get(o.pk, [])
        elif m["object_type"] == "api.ipaddress":
            ips = [o.pk]
        elif m["object_type"] == "api.prefix":
            # A prefix stands for every address in it, its children's too.
            ips = prefix_ips.get(o.pk, [])
        elif m["group"].target == "all":
            ips = all_ips.get(key, [])
        else:
            ips = [o.primary_ip_id] if getattr(o, "primary_ip_id", None) else []
        out[address_key(m)] = ips
    return out


def _stack_addresses(members) -> dict:
    """``{device id: [ip id, ...]}`` for the members of every stack a group
    reads on every address - one query, in the tenant."""
    from api.models import IPAddress

    wanted = {d.id for m in members if m["object_type"] == VC and m["group"].target == "all"
              for d in m.get("stack") or []}
    if not wanted:
        return {}
    tenant_id = members[0]["group"].tenant_id
    out = defaultdict(list)
    for ip_id, dev_id in IPAddress.objects.filter(
        tenant_id=tenant_id, assigned_device_id__in=wanted
    ).order_by("pk").values_list("pk", "assigned_device_id"):
        out[dev_id].append(ip_id)
    return out


def _circuit_addresses(circuit_ids) -> dict:
    """``{circuit id: [ip id, ...]}`` - the addresses on the interfaces the
    circuit's ends are cabled to, through patch panels. The far side of a
    circuit is the provider's; the trace stops at its terminations."""
    from api.models import CircuitTermination, IPAddress
    from api.trace import trace

    if not circuit_ids:
        return {}
    ifaces = defaultdict(set)
    for term in CircuitTermination.objects.filter(
        circuit_id__in=circuit_ids, terminations__isnull=False
    ).distinct():
        graph = trace([("circuit_termination", term)])
        for node in graph["nodes"]:
            if node["type"] == "interface":
                ifaces[term.circuit_id].add(node["id"].split(":", 1)[1])
    by_iface = defaultdict(list)
    wanted = {i for s_ in ifaces.values() for i in s_}
    for ip_id, iface_id in IPAddress.objects.filter(
        assigned_interface_id__in=wanted
    ).values_list("pk", "assigned_interface_id"):
        by_iface[str(iface_id)].append(ip_id)
    out = {cid: [ip for i in sorted(ids) for ip in by_iface.get(i, [])]
           for cid, ids in ifaces.items()}
    # An end bound to a VM interface (#432) has no cable to trace: the
    # addresses are that interface's own.
    for circuit_id, ip_id in IPAddress.objects.filter(
        assigned_vm_interface__circuit_terminations__circuit_id__in=circuit_ids
    ).order_by("pk").values_list(
        "assigned_vm_interface__circuit_terminations__circuit_id", "pk"
    ):
        out.setdefault(circuit_id, []).append(ip_id)
    return out


def _prefix_addresses(prefixes) -> dict:
    """``{prefix id: [ip id, ...]}`` - the addresses in each prefix or any
    prefix inside it (same VRF)."""
    import ipaddress as _ip

    from api.models import IPAddress, Prefix

    if not prefixes:
        return {}
    tenant_id = prefixes[0].tenant_id
    nets = {}
    for pk, cidr, vrf in Prefix.objects.filter(tenant_id=tenant_id).values_list(
        "pk", "cidr", "vrf_id"
    ):
        try:
            nets[pk] = (_ip.ip_network(cidr, strict=False), vrf)
        except ValueError:
            continue
    by_prefix = defaultdict(list)
    for ip_id, prefix_id in IPAddress.objects.filter(
        tenant_id=tenant_id, prefix_id__isnull=False
    ).values_list("pk", "prefix_id"):
        by_prefix[prefix_id].append(ip_id)
    out = {}
    for p in prefixes:
        mine = nets.get(p.pk)
        if mine is None:
            continue
        net, vrf = mine
        ips = []
        for pk, (other, other_vrf) in nets.items():
            if other_vrf == vrf and other.version == net.version and other.subnet_of(net):
                ips.extend(by_prefix.get(pk, []))
        out[p.pk] = ips
    return out


def member_ip_ids(agreement_ids, tenant=None) -> set:
    """The addresses whose checks count for these agreements' members now -
    what a dashboard or view scoped to an SLA narrows to. ``tenant`` keeps
    out agreements of any other tenant an id may name."""
    import uuid as _uuid

    from .models import SlaAgreement

    ids = []
    for raw in agreement_ids:
        try:
            ids.append(_uuid.UUID(str(raw)))
        except ValueError:
            continue
    now = timezone.now()
    out: set = set()
    agreements = SlaAgreement.objects.filter(pk__in=ids)
    if tenant is not None:
        agreements = agreements.filter(tenant=tenant)
    for agreement in agreements:
        members = resolve_members(agreement, now - timedelta(seconds=1), now)
        objects = _objects(members)
        for ips in _addresses(members, objects).values():
            out.update(ips)
    return out


def _name(o, object_type) -> str:
    if o is None:
        return "(deleted)"
    if object_type == "api.ipaddress":
        return str(o.ip_address)
    if object_type == "api.prefix":
        return str(o.cidr)
    if object_type == "api.circuit":
        return o.cid
    return o.name or str(o.pk)


# ─── excused time ───────────────────────────────────────────────────────────


def _maintenance(agreement, start, end, members, objects) -> dict:
    """``{address_key(member): [(start, end)]}`` of planned maintenance on
    each member - on the device itself, the device an address sits on, the
    circuit (a carrier's announced works), or a stack: the chassis, or the
    member whose address is measured. Work on another member of the stack
    does not excuse it. Call after :func:`_addresses`, which says which
    members of a stack are measured."""
    from .models import EventImpact

    target_of: dict = defaultdict(set)
    for m in members:
        key = (m["object_type"], m["object_id"])
        o = objects.get(key)
        if m["object_type"] in ("api.device", "api.circuit"):
            target_of[address_key(m)].add(key)
        elif m["object_type"] == "api.ipaddress" and o is not None and o.assigned_device_id:
            target_of[address_key(m)].add(("api.device", o.assigned_device_id))
        elif m["object_type"] == VC:
            target_of[address_key(m)].add(key)
            target_of[address_key(m)].update(
                ("api.device", d) for d in m.get("measured_devices") or [])
    if not target_of:
        return {}
    by_type = defaultdict(set)
    for targets in target_of.values():
        for otype, oid in targets:
            by_type[otype].add(oid)
    q = Q()
    for otype, ids in by_type.items():
        q |= Q(object_type=otype, object_id__in=ids)
    windows = defaultdict(list)
    recurring = defaultdict(list)
    for otype, oid, s, e, event_id, rec in (
        EventImpact.objects.filter(q, tenant_id=agreement.tenant_id,
                                   event__kind="maintenance", event__starts_at__lt=end)
        .exclude(level="no_impact")
        .exclude(event__status__slug__in=_NOT_MAINTENANCE)
        .filter(Q(event__ends_at__isnull=True) | Q(event__ends_at__gt=start))
        .values_list("object_type", "object_id", "event__starts_at", "event__ends_at",
                     "event_id", "event__recurrence")
    ):
        if rec:
            recurring[event_id].append((otype, oid))
        else:
            windows[(otype, oid)].append((s, e or end))
    if recurring:
        # A recurring event excuses its occurrences, not its validity span.
        from .models import MaintenanceEvent

        for event in MaintenanceEvent.objects.filter(pk__in=recurring):
            spans = event.occurrences(start, end)
            for key in recurring[event.pk]:
                windows[key].extend(spans)
    out = {}
    for key, targets in target_of.items():
        spans = [w for t in targets for w in windows.get(t, [])]
        if spans:
            out[key] = st.normalize(spans)
    return out


def _exclusions(agreement, start, end) -> tuple[list, dict]:
    """Agreement-wide excluded windows, and per member id."""
    from .models import SlaExclusion

    everyone, per = [], defaultdict(list)
    for member_id, s, e in SlaExclusion.objects.filter(
        agreement=agreement, starts_at__lt=end, ends_at__gt=start
    ).values_list("member_id", "starts_at", "ends_at"):
        (per[str(member_id)] if member_id else everyone).append((s, e))
    return st.normalize(everyone), {k: st.normalize(v) for k, v in per.items()}


# ─── the computation ────────────────────────────────────────────────────────


def _figure(up: float, down: float, service: float) -> dict:
    measured = up + down
    return {
        "availability": round(100 * up / measured, 4) if measured else None,
        "coverage": round(100 * measured / service, 2) if service else None,
    }


def _keep_member(m, filters: dict) -> bool:
    """A member passes the analysis filters (all given dimensions must match)."""
    if filters.get("group") and str(m["group"].id) not in filters["group"]:
        return False
    if filters.get("site") and str(m["site_id"] or "") not in filters["site"]:
        return False
    if filters.get("member") and str(m["object_id"]) not in filters["member"]:
        return False
    if filters.get("redundancy") and m["redundancy_group"] not in filters["redundancy"]:
        return False
    visible = filters.get("visible")
    if visible is not None and (m["object_type"], str(m["object_id"])) not in visible:
        return False
    return True


def _join_at_reset(tenant_id, members, addresses, start, end) -> None:
    """A member whose every address has had its availability reset inside the
    period joins at the earliest reset - as if it had been added then, which
    is what a reset says: a new host behind the address. Without it the time
    before the reset is unmeasured service time and drags coverage down
    (and raises "coverage low") for a figure the reset was meant to clean.
    A member with only some addresses reset keeps them clipped per check.
    A reset at or after the period's ``end`` is not inside it: a period that
    had ended keeps the figures it closed with."""
    from .counting import cuts

    cut_by_ip = cuts(tenant_id, start, resets_before=end)
    if not cut_by_ip:
        return
    for m in members:
        ips = [str(i) for i in addresses.get(address_key(m), [])]
        froms = [cut_by_ip[i].counts_from for i in ips if i in cut_by_ip]
        if not ips or len(froms) != len(ips) or any(f is None for f in froms):
            continue
        a, b = m["active"]
        m["active"] = (min(max(a, min(froms)), b), b)


def compute(agreement, start: datetime, end: datetime, *, rules: dict | None = None,
            now: datetime | None = None, filters: dict | None = None,
            detail: bool = False) -> dict:
    """The agreement's figures over ``[start, end)``, up to ``now``.

    ``filters`` narrows the members (``group``, ``site``, ``member`` - object
    ids, ``redundancy``, ``visible`` - a set of (object_type, id)) and the
    checks (``kind``) for the analysis view; ``detail`` also returns the
    member and unit timelines it was built from."""
    filters = filters or {}
    from api.models import IPAddress

    from .models import CheckState, SlaCheckItem

    now = now or timezone.now()
    rules = rules or agreement.rules()
    tz = rules.get("timezone") or agreement_tz(agreement)
    target = float(rules["target_pct"])
    warning = float(rules["warning_pct"]) if rules.get("warning_pct") not in (None, "") else None
    if rules.get("effective_from"):
        eff = datetime.combine(date.fromisoformat(str(rules["effective_from"])), time(0), ZoneInfo(tz))
        start = max(start, eff)
    until = min(end, now)
    holidays = []
    if rules.get("holiday_calendar_id"):
        from .models import HolidayCalendar

        cal = HolidayCalendar.objects.filter(pk=rules["holiday_calendar_id"]).first()
        holidays = cal.dates if cal else []
    weekly = rules.get("service_hours") or None
    full_service = st.total(st.service_windows(start, end, tz, weekly, holidays)) if end > start else 0
    base = {
        "target": target, "warning": warning, "since": start.isoformat(),
        "until": until.isoformat(), "period_end": end.isoformat(),
    }
    if until <= start:
        return {"figures": {**base, "state": "not_started"}, "units": [], "incidents": [],
                "days": [], "stale": False, "away": False}

    service = st.service_windows(start, until, tz, weekly, holidays)
    time_rules = _time_rules(rules)
    grace = int(rules.get("min_outage_seconds") or 0)

    members = [m for m in resolve_members(agreement, start, until) if _keep_member(m, filters)]
    objects = _objects(members)
    addresses = _addresses(members, objects)
    _join_at_reset(agreement.tenant_id, members, addresses, start, end)
    groups = {m["group"].id: m["group"] for m in members}
    items = defaultdict(list)
    for it in SlaCheckItem.objects.filter(group_id__in=groups).select_related("template"):
        items[it.group_id].append(it)
    # A group without items counts every check its members' addresses have.
    all_ips = {ip for ips in addresses.values() for ip in ips}
    states = defaultdict(list)
    state_ids = {}  # (ip, template) -> CheckState id, for links to the check
    for sid, ip_id, tmpl_id, tname, kind in CheckState.objects.filter(
        tenant_id=agreement.tenant_id, target_ip_id__in=all_ips
    ).values_list("id", "target_ip_id", "template_id", "template__name", "kind"):
        states[ip_id].append((tmpl_id, tname, kind))
        state_ids[(ip_id, tmpl_id)] = str(sid)

    plan = []  # per member: [(ip, template_id, name, kind, counts, weight, required)]
    pairs = set()
    for m in members:
        ips = addresses[address_key(m)]
        checks = []
        for ip in ips:
            if items[m["group"].id]:
                for it in items[m["group"].id]:
                    checks.append((ip, it.template_id, it.template.name, it.template.kind,
                                   it.counts, it.weight, it.required))
            else:
                for tmpl_id, tname, kind in states.get(ip, []):
                    checks.append((ip, tmpl_id, tname, kind, True, 1.0, False))
        if m["object_type"] == "api.prefix":
            # A prefix stands for its monitored addresses, not every address
            # in it: an unchecked address is not an outage, and a /16 would
            # otherwise be tens of thousands of unmeasured rows.
            checks = [c for c in checks if (c[0], c[1]) in state_ids]
        if filters.get("kind"):
            checks = [c for c in checks if c[3] in filters["kind"]]
        pairs.update((c[0], c[1]) for c in checks)
        plan.append(checks)

    # The minimum outage judges a whole outage, so read past the period's
    # (and the service hours') edges by that much: an outage that crosses
    # them is not cut into pieces that each look too short to count. Never
    # past now - the last status would be stretched into the future.
    margin = timedelta(seconds=grace)
    segments = (
        segments_for_pairs(
            agreement.tenant_id, pairs, start - margin, min(until + margin, now),
            resets_before=end,
        )
        if pairs else {}
    )
    maint = (
        _maintenance(agreement, start, until, members, objects)
        if rules.get("exclude_maintenance", True) else {}
    )
    everyone_off, member_off = _exclusions(agreement, start, until)

    ip_text = dict(
        IPAddress.objects.filter(tenant_id=agreement.tenant_id, pk__in={p[0] for p in pairs})
        .values_list("pk", "ip_address")
    )
    member_rows = []
    timelines = {}
    windows = {}  # each member's own service window, for redundancy units
    for m, checks in zip(members, plan, strict=True):
        key = (m["object_type"], m["object_id"])
        # A folded stack is excused by an exclusion on any of its rows.
        rows = m.get("member_ids") or [m["member_id"] or ""]
        excused = st.normalize(
            everyone_off + maint.get(address_key(m), [])
            + [w for r in rows for w in member_off.get(r, [])]
        )
        window = st.subtract(
            st.normalize(
                (max(a, m["active"][0]), min(b, m["active"][1])) for a, b in service
            ),
            excused,
        )
        service_s = st.total(window)
        item_rows, counted = [], []
        for ip, tmpl_id, tname, kind, counts, weight, required in checks:
            segs = segments.get((str(ip), str(tmpl_id)), [])
            tl = st.restrict(st.apply_grace(st.classify(segs, time_rules), grace), window)
            t = st.tally(tl)
            item_rows.append({
                "template_id": str(tmpl_id), "name": tname, "kind": kind, "ip_id": str(ip),
                "address": ip_text.get(ip, ""),
                "state_id": state_ids.get((ip, tmpl_id)),
                "counts": counts, "incidents": t["incidents"], "down_s": round(t["down_s"]),
                "up_s": round(t["up_s"]),
                **_figure(t["up_s"], t["down_s"], service_s),
            })
            if counts:
                counted.append((tl, t, weight, required))
        if not counted:
            tl = [(a, b, st.UNMEASURED) for a, b in window]
            t = st.tally(tl)
        elif m["group"].combine == "weighted":
            tl = st.combine([c[0] for c in counted], "all")  # for redundancy and days
            wsum = sum(c[2] for c in counted) or 1.0
            up = sum(c[1]["up_s"] * c[2] for c in counted) / wsum
            down = sum(c[1]["down_s"] * c[2] for c in counted) / wsum
            req = [c[0] for c in counted if c[3]]
            if req:
                down = max(down, st.tally(st.combine(req, "all"))["down_s"])
                up = min(up, max(0.0, service_s - down))
            t = {**st.tally(tl), "up_s": up, "down_s": down,
                 "unmeasured_s": max(0.0, service_s - up - down)}
        else:
            tl = st.combine([c[0] for c in counted], "all")
            t = st.tally(tl)
        timelines[m["member_id"] or f"sel:{m['group'].id}:{m['object_id']}"] = tl
        windows[m["member_id"] or f"sel:{m['group'].id}:{m['object_id']}"] = window
        worst = min(
            (i for i in item_rows if i["counts"] and i["availability"] is not None),
            key=lambda i: i["availability"], default=None,
        )
        row = {
            "member_id": m["member_id"],
            "key": m["member_id"] or f"sel:{m['group'].id}:{m['object_id']}",
            "object_type": m["object_type"], "object_id": str(m["object_id"]),
            "name": _name(objects.get(key), m["object_type"]),
            "site_id": str(m["site_id"]) if m["site_id"] else None,
            "group_id": str(m["group"].id), "group": m["group"].name,
            "redundancy_group": m["redundancy_group"], "selected": m["member_id"] is None,
            "up_s": round(t["up_s"]), "down_s": round(t["down_s"]),
            "unmeasured_s": round(t["unmeasured_s"]), "service_s": round(service_s),
            "incidents": t["incidents"], "items": item_rows,
            "worst_item": worst["name"] if worst else None,
            **_figure(t["up_s"], t["down_s"], service_s),
        }
        # Only on a folded stack, so a result without one stays as it was.
        if m.get("via"):
            row["via"] = m["via"]
        if len(m.get("member_ids") or []) > 1:
            row["member_ids"] = m["member_ids"]
        member_rows.append(row)

    # Units: a redundancy group is one unit, down only while all are down.
    by_unit = defaultdict(list)
    for row in member_rows:
        by_unit[f"rg:{row['redundancy_group']}" if row["redundancy_group"] else row["key"]].append(row)
    units = []
    unit_tls = {}
    for ukey, rows in by_unit.items():
        if len(rows) == 1 and not ukey.startswith("rg:"):
            r = rows[0]
            up, down, service_s, incidents = r["up_s"], r["down_s"], r["service_s"], r["incidents"]
            tl = timelines[r["key"]]
        else:
            tl = st.combine([timelines[r["key"]] for r in rows], "any")
            t = st.tally(tl)
            up, down, incidents = t["up_s"], t["down_s"], t["incidents"]
            # The time the group was in the agreement: members that served
            # one after the other (a device replaced mid-month) add up, so
            # coverage never passes 100%.
            service_s = st.total(st.normalize(w for r in rows for w in windows[r["key"]]))
        unit_tls[ukey] = tl
        units.append({
            "key": ukey, "label": ukey[3:] if ukey.startswith("rg:") else rows[0]["name"],
            "members": [r["key"] for r in rows],
            "up_s": round(up), "down_s": round(down), "service_s": round(service_s),
            "incidents": incidents, **_figure(up, down, service_s),
        })

    series = (st.tally(st.combine(list(unit_tls.values()), "all"))
              if rules.get("aggregation") == "all" else None)
    figures = headline(units, rules, full_service, start, until, end, series)
    figures.update(base)
    figures["members"] = len(member_rows)
    figures["full_service_s"] = round(full_service)
    figures["credit"] = credit(rules, figures.get("availability"))
    out = {
        "figures": figures,
        # Whether any of its checks was down for long (monitoring.sla_stale).
        "stale": any(seg["status"] == "stale" for segs in segments.values() for seg in segs),
        # Whether nobody could look for a while (monitoring.gaps).
        "away": any(seg.get("note") == AWAY for segs in segments.values() for seg in segs),
        "units": units + [{"member": True, **r} for r in member_rows],
        "incidents": _incidents(unit_tls, units, member_rows, timelines),
        "days": _days(unit_tls, service, tz, rules.get("aggregation", "mean")),
    }
    if detail:
        out["_detail"] = {
            "unit_tls": unit_tls, "member_tls": timelines, "tz": tz, "rules": rules,
            "service": service, "start": start, "until": until, "end": end,
            "full_service": full_service,
        }
    return out


def headline(units, rules, full_service, start, until, end, series=None) -> dict:
    """The agreement's figure from its units. Also used to recompute a
    partial figure over the units a scoped viewer may see.

    ``series`` is the tally of every unit combined "all must be up", for that
    aggregation. A partial view has no such tally for its subset, so it gets
    its worst visible unit: an upper bound on what the series would show."""
    target = float(rules["target_pct"])
    warning = rules.get("warning_pct")
    warning = float(warning) if warning not in (None, "") else None
    measured = [u for u in units if u["up_s"] + u["down_s"] > 0]
    service = sum(u["service_s"] for u in units)
    aggregation = rules.get("aggregation")
    if aggregation == "all" and series is not None:
        up, down = series["up_s"], series["down_s"]
        availability = round(100 * up / (up + down), 4) if up + down else None
        used = down
    elif aggregation in ("worst", "all"):
        worst = min(measured, key=lambda u: u["availability"], default=None)
        availability = worst["availability"] if worst else None
        used = max((u["down_s"] for u in units), default=0)
    else:
        up = sum(u["up_s"] for u in measured)
        down = sum(u["down_s"] for u in measured)
        availability = round(100 * up / (up + down), 4) if up + down else None
        # Per measured unit, like the availability beside it: a member with
        # no data yet must not make the budget look less used.
        used = down / len(measured) if measured else 0
    covered = sum(u["up_s"] + u["down_s"] for u in units)
    budget = (1 - target / 100) * full_service
    elapsed = st.secs(start, until) / max(1.0, st.secs(start, end))
    spent = used / budget if budget else (1.0 if used else 0.0)
    if availability is None:
        state = "no_data"
    elif availability < target:
        state = "breached"
    elif (warning is not None and availability < warning) or (warning is None and spent >= 0.75):
        state = "at_risk"
    else:
        state = "ok"
    return {
        "availability": availability,
        "coverage": round(100 * covered / service, 2) if service else None,
        "state": state,
        "units": len(units),
        "down_s": round(used),
        "budget_s": round(budget),
        "budget_left_s": round(budget - used),
        "budget_spent_pct": round(100 * spent, 1),
        "elapsed_pct": round(100 * min(1.0, elapsed), 1),
        # Spending faster than time passes: above 1.0 ends the period over budget.
        "burn_rate": round(spent / elapsed, 2) if elapsed > 0 else None,
        "incidents": (series["incidents"] if aggregation == "all" and series is not None
                      else sum(u["incidents"] for u in units)),
    }


def credit(rules: dict, availability) -> dict | None:
    """The service credit a figure earns under the agreement's tiers: the
    highest credit of every tier it falls below, and the amount of the
    period fee. None without tiers or a figure."""
    tiers = rules.get("credit_tiers") or []
    if not tiers or availability is None:
        return None
    pct = max((float(t["credit_pct"]) for t in tiers if availability < float(t["below"])),
              default=0.0)
    fee = rules.get("period_fee")
    amount = round(float(fee) * pct / 100, 2) if fee not in (None, "") else None
    return {"pct": pct, "amount": amount, "currency": rules.get("currency") or ""}


#: The forecast assumes the rest of the window goes like this much of the past.
FORECAST_TRAILING = timedelta(days=7)
#: Before this share of the window has passed there is too little to go on.
FORECAST_MIN_ELAPSED_PCT = 10


def forecast(agreement, figures: dict, end: datetime, now: datetime, rules: dict,
             filters: dict | None = None) -> dict | None:
    """Where a window that is still running ends if the rest of it goes like
    the trailing seven days: the figure so far and the trailing figure,
    weighted by the share of the window each covers."""
    av = figures.get("availability")
    elapsed = (figures.get("elapsed_pct") or 0) / 100
    if av is None or end <= now or not FORECAST_MIN_ELAPSED_PCT <= elapsed * 100 < 100:
        return None
    trailing = compute(agreement, now - FORECAST_TRAILING, now, rules=rules, now=now,
                       filters=filters)["figures"].get("availability")
    if trailing is None:
        trailing = av
    fc = round(av * elapsed + trailing * (1 - elapsed), 4)
    target = float(rules["target_pct"])
    warning = rules.get("warning_pct")
    warning = float(warning) if warning not in (None, "") else None
    state = ("breached" if fc < target
             else "at_risk" if warning is not None and fc < warning else "ok")
    return {"availability": fc, "trailing": trailing, "state": state}


def partial(result, visible_units: list, rules: dict) -> dict:
    """The headline over only the units a scoped viewer may see."""
    f = result.figures
    parse = datetime.fromisoformat
    out = headline(
        visible_units, rules, f.get("full_service_s") or 0,
        parse(f["since"]), parse(f["until"]), parse(f["period_end"]),
    )
    out["members"] = sum(len(u["members"]) for u in visible_units)
    # The forecast and the credit are the whole agreement's; a partial view
    # gets neither - a part of the service can't price the contract.
    out["forecast"] = None
    out["credit"] = None
    out["objectives"] = None
    out["stale_down"] = None
    return {**f, **out}


def _incidents(unit_tls, units, member_rows, timelines) -> list[dict]:
    """Each run of unit down time, newest first, with the checks that were
    down as it began."""
    by_key = {r["key"]: r for r in member_rows}
    label = {u["key"]: u["label"] for u in units}
    members_of = {u["key"]: u["members"] for u in units}
    out = []
    for ukey, tl in unit_tls.items():
        for a, b in st.down_runs(tl):
            causes = []
            for mkey in members_of[ukey]:
                for s, e, c in timelines.get(mkey, []):
                    if c == st.DOWN and s <= a < e:
                        causes.append(by_key[mkey]["name"])
                        break
            out.append({
                "unit": ukey, "label": label[ukey], "start": a.isoformat(),
                "end": b.isoformat(), "seconds": round(st.secs(a, b)),
                "members": sorted(causes),
            })
    out.sort(key=lambda x: x["start"], reverse=True)
    return out[:MAX_INCIDENTS]


def _days(unit_tls, service, tz, aggregation) -> list[dict]:
    """Availability per local day across the units."""
    zone = ZoneInfo(tz)
    if aggregation == "all":
        unit_tls = {"all": st.combine(list(unit_tls.values()), "all")}
    per_day: dict = defaultdict(lambda: defaultdict(lambda: [0.0, 0.0]))
    for ukey, tl in unit_tls.items():
        for s, e, c in tl:
            cur = s
            while cur < e:
                local = cur.astimezone(zone)
                nxt = datetime.combine(local.date() + timedelta(days=1), time(0), zone)
                hi = min(e, nxt)
                n = st.secs(cur, hi)
                if c == st.UP:
                    per_day[local.date()][ukey][0] += n
                elif c == st.DOWN:
                    per_day[local.date()][ukey][1] += n
                cur = hi
    out = []
    for d in sorted(per_day):
        vals = per_day[d].values()
        if aggregation == "worst":
            avs = [100 * u / (u + dn) for u, dn in vals if u + dn]
            av = round(min(avs), 4) if avs else None
        else:
            up = sum(v[0] for v in vals)
            down = sum(v[1] for v in vals)
            av = round(100 * up / (up + down), 4) if up + down else None
        out.append({"date": d.isoformat(), "availability": av,
                    "down_s": round(sum(v[1] for v in vals))})
    return out


# ─── storage ────────────────────────────────────────────────────────────────


def _objectives(agreement, rules, figures, start, until) -> None:
    """Add the latency objectives to a period's figures and, when they count,
    fold them into its state. The availability-only state stays beside it,
    so the availability alerts keep speaking about availability."""
    from . import sla_objectives

    objectives = rules.get("objectives") or []
    if not objectives:
        return
    members = resolve_members(agreement, start, until)
    ips = {ip for v in _addresses(members, _objects(members)).values() for ip in v}
    figures["objectives"] = sla_objectives.evaluate(
        agreement.tenant_id, objectives, ips, start, until)
    figures["availability_state"] = figures["state"]
    if rules.get("objectives_in_state"):
        figures["state"] = sla_objectives.worst_state(figures["state"], figures["objectives"])


def store(agreement, key: str, start, end, *, state: str, now=None, result=None):
    """Compute and write one period's result."""
    from .models import SlaPeriodResult

    now = now or timezone.now()
    running = state in ("open", "rolling")
    # The running period follows the rules as they are now; a closed one keeps
    # the revision it ran under.
    rules = agreement.rules() if running else rules_for(agreement, result)
    data = compute(agreement, start, end, rules=rules, now=now)
    if running and sla_stale.pending(agreement):
        after = sla_stale.compare(agreement, start, end, data, now)
        if after is not None:
            data["figures"]["stale_down"] = after
    if state == "open":
        data["figures"]["forecast"] = forecast(agreement, data["figures"], end, now, rules)
    _objectives(agreement, rules, data["figures"], start, min(end, now))
    defaults = {
        "tenant_id": agreement.tenant_id, "period_start": start, "period_end": end,
        "state": state, "figures": data["figures"], "units": data["units"],
        "incidents": data["incidents"], "days": data["days"], "computed_at": now,
    }
    if result is None or running:
        defaults["revision"] = agreement.revision
    if state == "closed" and (result is None or result.closed_at is None):
        defaults["closed_at"] = now
    if state == "frozen":
        defaults["frozen_at"] = now
    obj, _ = SlaPeriodResult.objects.update_or_create(
        agreement=agreement, period_key=key, defaults=defaults
    )
    return obj


def refresh_agreement(agreement, now=None) -> list:
    """Bring an agreement's stored results up to date. Frozen results are
    never recomputed."""
    from .models import SlaPeriodResult

    now = now or timezone.now()
    sla_stale.switch(agreement, now)
    done = []
    key, start, end = period_for(agreement, now)
    existing = {
        r.period_key: r for r in SlaPeriodResult.objects.filter(agreement=agreement)
        .exclude(state="frozen")
    }
    # Periods that were running before this run: only those may alert as
    # they close - an agreement created today must not alarm about last month.
    was_open = {k for k, r in existing.items() if r.state == "open"}
    state = "rolling" if key == "rolling" else "open"
    done.append(store(agreement, key, start, end, state=state, now=now,
                      result=existing.get(key)))
    # Every closed, unfrozen period: recompute until the grace passes, then
    # freeze. The one that just ended is created here if it is missing.
    prev = previous_period(agreement, now)
    if prev is not None and prev[0] not in existing and not SlaPeriodResult.objects.filter(
        agreement=agreement, period_key=prev[0]
    ).exists():
        existing[prev[0]] = None
    for pkey, res in existing.items():
        if pkey in (key, "rolling"):
            continue
        bounds = (
            (pkey, res.period_start, res.period_end) if res is not None
            else prev if prev and prev[0] == pkey else period_by_key(agreement, pkey)
        )
        if bounds is None:
            continue
        final = bounds[2] + GRACE <= now
        done.append(store(agreement, pkey, bounds[1], bounds[2],
                          state="frozen" if final else "closed", now=now, result=res))
    from .sla_notify import after_refresh

    after_refresh(agreement, done, now, was_open=was_open)
    return done


def refresh(now=None) -> dict:
    """Every active agreement, every tenant. Re-reads each agreement from the
    database - an id queued earlier may be gone or archived by now."""
    from .models import SlaAgreement

    now = now or timezone.now()
    n = failed = 0
    for agreement in leave_out(
            SlaAgreement.objects.filter(status="active")).select_related("tenant"):
        try:
            refresh_agreement(agreement, now)
            n += 1
        except Exception:  # noqa: BLE001 - one broken agreement must not stop the rest
            failed += 1
            log.exception("SLA refresh failed for agreement %s", agreement.pk)
    return {"agreements": n, "failed": failed}
