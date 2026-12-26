"""The link of each interface as the last SNMP poll saw it, for rules (#616).

:func:`record_links` keeps :class:`~monitoring.models.InterfaceLink` in step with a
poll. A poll that changes nothing costs one query. :func:`link_state` reads it: up, down,
or unknown when the poll is too old, failed, or did not return the interface.
"""
from __future__ import annotations

from collections import defaultdict
from datetime import timedelta
from typing import NamedTuple

from django.db import connection, transaction
from django.db.models import (
    Case,
    CharField,
    DateTimeField,
    F,
    IntegerField,
    Q,
    UUIDField,
    Value,
    When,
)
from django.utils import timezone

from .models import DeviceSnmp, InterfaceLink, MonitoringSettings
from .snmp_drift import _intent_by_observed_name, _match_observed

UP, DOWN, UNKNOWN = "up", "down", ""


class _Port(NamedTuple):
    id: object
    host: object
    name: str
    snmp_name: str


class _Link(NamedTuple):
    up: bool
    host: object
    name: str
    snmp_name: str
    snmp: object


# ─── reading ─────────────────────────────────────────────────────────────────


def fresh_since(tenant, now=None):
    """A poll before this no longer says anything, as on the LEDs of the 3D view."""
    from api.led_state import STALE_SNMP_INTERVALS, STALE_SNMP_MANUAL_MINUTES

    minutes = (MonitoringSettings.objects.filter(tenant=tenant)
               .values_list("snmp_poll_interval_minutes", flat=True).first()) or 0
    return (now or timezone.now()) - timedelta(
        minutes=minutes * STALE_SNMP_INTERVALS if minutes else STALE_SNMP_MANUAL_MINUTES)


def link_state(host: str, since) -> Case:
    """``up``, ``down`` or ``""`` of an interface row, for ``annotate``. ``host`` is its
    column that names the host, ``since`` what :func:`fresh_since` gave."""
    valid = Q(observed_link__name=F("name"), observed_link__snmp_name=F("snmp_name"),
              observed_link__host_id=F(host), observed_link__snmp__reachable=True,
              observed_link__snmp__polled_at__gte=since)
    return Case(When(valid & Q(observed_link__up=True), then=Value(UP)),
                When(valid & Q(observed_link__up=False), then=Value(DOWN)),
                default=Value(UNKNOWN), output_field=CharField())


# ─── writing ─────────────────────────────────────────────────────────────────


def _is_up(o: dict) -> bool | None:
    """None: the agent does not say."""
    if str(o.get("admin_status") or "").lower() == "down":
        return False
    oper = str(o.get("oper_status") or "").lower()
    return None if oper in ("", "unknown") else oper == "up"


def _speaks_for(host, own, own_poll, state, master, master_there) -> bool:
    """Whether the poll of ``state``'s device says something of another member of its
    stack: when it is polled for the stack, and that member is not polled itself."""
    if host == own:
        return True
    if own_poll is not None:
        return False
    if master_there:
        return master == state.device_id
    from .vc_stack import stack_owner

    if not hasattr(state, "_stack_owner"):
        state._stack_owner = stack_owner(state.device).id
    return state._stack_owner == state.device_id


def _read(state) -> tuple[list, dict]:
    """``(ports the poll speaks for, {interface id: its link now})``, in one query: the
    second half has the links of this poll whose interface went to another host."""
    from api.models import Interface, VMInterface

    columns = ("up", "host_id", "name", "snmp_name", "snmp_id")
    joined = [f"observed_link__{c}" for c in columns]
    nothing = {"n1": IntegerField(), "n2": DateTimeField(), "n3": UUIDField(), "n4": UUIDField()}
    blank = {k: Value(None, output_field=f) for k, f in nothing.items()}
    if state.vm_id:
        ref, vc = "vm_interface_id", None
        ports_q = VMInterface.objects.filter(vm=state.vm_id).annotate(**blank).values_list(
            "id", "vm_id", "name", "snmp_name", *blank, *joined)
    else:
        ref, vc = "interface_id", state.device.virtual_chassis_id
        ports_q = Interface.objects.filter(
            **({"device__virtual_chassis": vc} if vc else {"device": state.device_id})
        ).values_list(
            "id", "device_id", "name", "snmp_name", "device__vc_position",
            "device__snmp__polled_at", "device__virtual_chassis__master_id",
            "device__virtual_chassis__master__virtual_chassis_id", *joined)
    # The second half is no filter on the first: no index would serve both.
    kept_q = InterfaceLink.objects.filter(snmp=state.pk).annotate(**blank).values_list(
        ref, "n3", "name", "snmp_name", *blank, *columns)
    own = state.device_id or state.vm_id
    ports, now = [], {}
    for pk, host, name, snmp_name, position, polled, master, master_vc, *link in (
            ports_q.order_by().union(kept_q.order_by(), all=True)):
        if host is not None:
            if not _speaks_for(host, own, polled, state, master, master_vc is not None
                               and master_vc == vc):
                continue
            ports.append((host != own, position if position is not None else 1 << 30,
                          _Port(pk, host, name, snmp_name)))
        if link[0] is not None:
            now[pk] = _Link(*link)
    ports.sort(key=lambda p: p[:2])
    return [p for *_order, p in ports], now


def _wanted(state, ports) -> dict:
    """``{interface id: link}`` as the poll has it. In a stack a name that two members
    have is the polled member's, then the lowest position's."""
    by_host = defaultdict(list)
    for p in ports:
        by_host[p.host].append(p)
    names = [_intent_by_observed_name(rows) for rows in by_host.values()]
    out: dict = {}
    for o in state.interfaces or []:
        if not isinstance(o, dict) or (up := _is_up(o)) is None:
            continue
        port = next((hit for by_name in names if (hit := _match_observed(o, by_name))), None)
        if port is not None and port.id not in out:
            out[port.id] = _Link(up, port.host, port.name, port.snmp_name, state.pk)
    return out


def record_links(state) -> int:
    """Bring the links in line with the poll just stored on ``state``. How many
    changed."""
    ports, now = _read(state)
    if _wanted(state, ports) == now:
        return 0
    return _write(state)


def _write(state) -> int:
    ref = "vm_interface_id" if state.vm_id else "interface_id"
    group = state.vm_id or state.device.virtual_chassis_id or state.device_id
    at, touched = state.polled_at or timezone.now(), set()
    with transaction.atomic():
        # One poll at a time per host or stack, and read again: another one may have
        # written since.
        with connection.cursor() as cur:
            cur.execute("SELECT pg_advisory_xact_lock(hashtextextended(%s, 6160))", [str(group)])
        newest = DeviceSnmp.objects.filter(pk=state.pk).values_list("polled_at", flat=True).first()
        if newest is None or newest > at:
            return 0   # deleted meanwhile, or a later poll has spoken
        ports, now = _read(state)
        wanted = _wanted(state, ports)
        new = [InterfaceLink(tenant_id=state.tenant_id, snmp_id=v.snmp, host_id=v.host,
                             name=v.name, snmp_name=v.snmp_name, up=v.up, since=at, **{ref: pk})
               for pk, v in sorted(wanted.items(), key=lambda kv: str(kv[0]))
               if now.get(pk) != v]
        gone = now.keys() - wanted.keys()
        def turned(r) -> bool:
            old = now.get(getattr(r, ref))
            return old is None or old.up != r.up

        # Under another name it is still up since the same moment.
        for rows, also in (([r for r in new if turned(r)], ["since"]),
                           ([r for r in new if not turned(r)], [])):
            InterfaceLink.objects.bulk_create(
                rows, update_conflicts=True, unique_fields=[ref],
                update_fields=["tenant", "snmp", "host_id", "name", "snmp_name", "up", *also],
                batch_size=1000)
        if gone:
            InterfaceLink.objects.filter(**{f"{ref}__in": gone}).delete()
        touched = {r.host_id for r in new} | {now[pk].host for pk in gone}
    if touched:
        from compliance.auto_tags import touch_hosts

        touch_hosts(state.tenant_id, "virtualmachine" if state.vm_id else "device", touched)
    return len(new) + len(gone)
