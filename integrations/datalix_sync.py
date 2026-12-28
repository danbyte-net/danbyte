"""Datalix account → inventory: KVM servers become virtual machines, dedicated
servers devices, assigned networks prefixes with their addresses.

Another kind of virtualization source. The virtual machines go through the
shared pass (:func:`integrations.virt_sync._run_pass`), with its modes, change
list and field ownership. This module adds what a hosting provider has and a
hypervisor doesn't: servers that are devices, and networks it assigns.

Only the services somebody chose are read; of the others the account's list is
all this ever sees.

A device is only linked by itself when its name fits and nothing speaks
against it; an address alone never is enough. Everything else is a question in
the change list. A service that is gone is marked there and never deleted, in
any mode.
"""
from __future__ import annotations

import ipaddress
import logging
from functools import partial

from django.db import IntegrityError, transaction
from django.utils import timezone

from api import vrf_placement
from api.serializers import StatusMiniSerializer
from audit.context import cause
from auth_api import rbac
from core import sync_lanes

from . import placement, sync_changes
from .datalix_client import DatalixClient
from .datalix_diagnostics import keep_log
from .servicenow_apply import Gone, Refused, _require
from .virt_sync import (
    _apply_placement,
    _attach_ips,
    _clear_change,
    _platform_known,
    _queue_change,
    _run_pass,
    _sync_vcloud_interfaces,
    apply_change,
)

logger = logging.getLogger("danbyte.virt_sync")

CAUSE = "Datalix sync"
MB = 1024 * 1024


def _power(status: str) -> str:
    return {"shutdown": "stopping"}.get(status, status)[:16]


# ─── Networks and addresses ──────────────────────────────────────────────────


def _net_of(row: dict) -> dict:
    return {"mac": row["mac"], "ips": row["ips"], "prefixes": row["prefixes"]}


def _wanted_prefixes(source, net: dict, prefixes) -> list[dict]:
    """The assigned networks Danbyte lacks. An IPv4 address only needs a
    prefix it fits in; an IPv6 network is the customer's, so it is wanted
    itself, also inside a larger one."""
    policy = vrf_placement.Placement.from_policy(source)
    have = {(p.cidr, p.vrf_id) for _, p in prefixes}
    out = []
    for item in net.get("prefixes") or []:
        network = ipaddress.ip_network(item["cidr"])
        if network.version == 6:
            found = any(cidr == item["cidr"] and (
                policy.allow_other_vrfs or vrf == policy.preferred_id) for cidr, vrf in have)
        else:
            inside = [ip for ip in net.get("ips") or [] if ipaddress.ip_address(ip) in network]
            found = all(_placed(source, ip, policy, prefixes) for ip in inside)
        if not found:
            out.append(item)
    return out


def _placed(source, ip: str, policy, prefixes) -> bool:
    row, _note = vrf_placement.existing_row(source.tenant, ip, policy)
    return row is not None or vrf_placement.place(
        source.tenant, ip, policy, prefixes=prefixes).ok


def _add_prefixes(source, wanted, site, prefixes, user=None) -> int:
    """Create ``wanted`` in the source's VRF, and add them to ``prefixes``."""
    from api.models import Prefix
    from api.status_registry import resolve_status

    made = 0
    for item in wanted:
        network = ipaddress.ip_network(item["cidr"])
        prefix, created = Prefix.objects.get_or_create(
            tenant=source.tenant, vrf=source.vrf, cidr=item["cidr"], defaults={
                "gateway": item.get("gateway") or None, "site": site,
                "status": resolve_status(source.tenant, "active", "prefix"),
                "description": f"Synced from «{source.name}»",
                # The gateway is the provider's; the site's own policy has no say.
                "auto_gateway": False,
                # An IPv4 network is shared with other customers: only the
                # addresses assigned here are ours to use.
                "allocate_from_ranges": network.version == 4 and network.prefixlen < 32,
            })
        if created:
            _require(user, source.tenant, "prefix", "add", prefix,
                     f"You may not add the network {prefix.cidr}.")
            logger.info("created prefix %s", prefix.cidr)
            made += 1
        if not any(p.pk == prefix.pk for _, p in prefixes):
            prefixes.append((network, prefix))
    return made


def _put_addresses(source, guest, net: dict, prefixes, warnings, user=None) -> tuple[int, int]:
    """Record the server's addresses on its VM or device."""
    if guest.device_id:
        return _device_addresses(source, guest, net, prefixes, warnings, user)
    if not guest.vm_id:
        return 0, 0
    from api.models import IPAddress

    before = set(IPAddress.objects.filter(assigned_vm=guest.vm).values_list("pk", flat=True))
    done = _attach_ips(source, guest, [{"mac": net.get("mac"), "ips": net["ips"]}],
                       prefixes=prefixes, warnings=warnings)
    rows = {r.ip_address: r for r in IPAddress.objects.filter(
        tenant=source.tenant, assigned_vm=guest.vm)}
    _check_addresses(user, source.tenant, [r for r in rows.values() if r.pk not in before])
    _primary(guest.vm, [rows[ip] for ip in net["ips"] if ip in rows])
    return done


def _device_addresses(source, guest, net, prefixes, warnings, user) -> tuple[int, int]:
    from api.models import IPAddress

    device, policy = guest.device, vrf_placement.Placement.from_policy(source)
    mine, skipped, changed = [], 0, []
    for ip in net["ips"]:
        row, note = vrf_placement.existing_row(source.tenant, ip, policy)
        if row is None:
            placed = vrf_placement.place(source.tenant, ip, policy, prefixes=prefixes)
            if note or not placed.ok:
                skipped += 1
                warnings.append(f"{device.name}: {note or placed.detail}")
                continue
            row = IPAddress(tenant=source.tenant, ip_address=ip, prefix=placed.prefix,
                            description=f"Synced from «{source.name}»")
        if row.assigned_vm_id or row.assigned_device_id not in (None, device.pk):
            skipped += 1
            warnings.append(f"{device.name}: {ip} belongs to another object")
            continue
        if row.assigned_device_id is None:
            row.assigned_device = device
            row.save()
            changed.append(row)
        mine.append(row)
    _check_addresses(user, source.tenant, changed)
    _primary(device, mine)
    return len(mine), skipped


def _check_addresses(user, tenant, rows) -> None:
    for row in rows:
        if user is not None and not any(
                rbac.can_act_on(user, tenant, "ipaddress", action, row)
                for action in ("add", "change")):
            raise Refused(f"You may not assign the address {row.ip_address}.")


def _primary(server, rows) -> None:
    """The first IPv4 address, else the first of all, when none is set."""
    if server.primary_ip_id is None and rows:
        v4 = [r for r in rows if ":" not in r.ip_address]
        server.primary_ip = (v4 or rows)[0]
        server.save(update_fields=["primary_ip"])


# ─── Which device is it ──────────────────────────────────────────────────────


def _match(source, guest, row, site) -> tuple[str, object, list]:
    """``("link", device, [])``, ``("ask", reason, devices)`` or ``("new", None, [])``."""
    from api.models import Device, IPAddress

    from .models import VirtGuest

    names = {n.casefold() for n in (
        row["name"], row["hostname"], row["hostname"].partition(".")[0]) if n}
    taken = set(VirtGuest.objects.filter(device__isnull=False).exclude(
        pk=guest.pk).filter(source__tenant=source.tenant).values_list("device_id", flat=True))
    devices = Device.objects.filter(tenant=source.tenant).exclude(pk__in=taken)
    named = {}
    for name in names:
        for d in devices.filter(name__iexact=name):
            named[d.pk] = d
    policy = vrf_placement.Placement.from_policy(source)
    owners = set()
    for ip in row["ips"]:
        found, _note = vrf_placement.existing_row(source.tenant, ip, policy)
        if found is not None and isinstance(found, IPAddress) and found.assigned_device_id:
            owners.add(found.assigned_device_id)
    owned = {d.pk: d for d in devices.filter(pk__in=owners)}
    both = list({**named, **owned}.values())
    if not both:
        return "new", None, []
    if not named:
        return "ask", "Its address is on a device with another name", both
    if owned and set(owned) != set(named):
        return "ask", "Its name and its address are on different devices", both
    if len(named) > 1:
        return "ask", "Several devices have its name", both
    device = both[0]
    if not owned and (site is None or device.site_id != site.pk):
        return "ask", "A device has its name, but not its address or site", both
    return "link", device, []


def _new_device(source, guest, name: str, status: str, site, user=None):
    from api.models import Device
    from api.status_registry import resolve_status

    device = Device.objects.create(
        tenant=source.tenant, name=name, site=site.site, location=site.location,
        description=f"Synced from «{source.name}»",
        status=resolve_status(
            source.tenant, "active" if status == "running" else "offline", "device"))
    _require(user, source.tenant, "device", "add", device,
             "The device would be outside your permission scope.")
    guest.device = device
    guest.save(update_fields=["device"])
    logger.info("created device %r", name)
    return device


def _link(guest, device, place=None) -> None:
    guest.device = device
    guest.save(update_fields=["device"])
    changed: list = []
    _apply_placement(device, place, changed)
    if changed:
        device.save(update_fields=changed)
    logger.info("linked %r to an existing device", device.name)


def _place_name(row: dict) -> str:
    """What the question about a server's place calls it."""
    return row.get("city") or row.get("center") or "Unknown data center"


def _path(source, row: dict) -> placement.PlacementPath:
    """The provider's names for where a server is. Its cluster and host are
    not Danbyte's: they only place it."""
    center = [row["center"]] if row.get("center") else []
    return placement.PlacementPath(
        datacenter=_place_name(row), cluster=row.get("at_cluster") or "",
        host=row.get("at_host") or "", ips=list(row.get("ips") or []),
        more={"datacenter": [c for c in center if c != _place_name(row)]},
        also={"cluster": [source.name], "host": center})


def _where(row: dict) -> dict:
    """What a proposal keeps to place its server when it is accepted."""
    return {k: row.get(k) or "" for k in ("city", "center", "at_cluster", "at_host")}


def _place(source, row: dict) -> placement.Placement:
    """Where a server goes: a rule, the source's site, or a site named after
    the city. The same order the shared pass uses for virtual machines."""
    from api.models import Site

    path = _path(source, row)
    rules = list(source.placement_rules.select_related("site", "location"))
    by_name = {} if source.site_id else {
        s.name.lower(): s for s in Site.objects.filter(tenant=source.tenant)}
    found = placement.resolve(path, rules, site_by_name=by_name)
    if not found.ok and source.site_id:
        return placement.Placement(source.site, None, "")
    return found


# ─── The pass ────────────────────────────────────────────────────────────────


def _resource(source, row: dict) -> dict:
    """A KVM server as the shared pass wants it."""
    return {
        "ext_id": row["id"], "name": row["name"], "kind": "qemu", "node": row["center"],
        "path": _path(source, row), "status": _power(row["status"]), "maxcpu": row["cores"],
        "maxmem": row["memory_mb"] * MB, "maxdisk": row["disk_mb"] * MB,
        "facts": row["facts"], "detail": {
            **_net_of(row), **_where(row),
            "ostype": row["facts"].get("ostype", ""), "uplink": row["facts"].get("uplink", 0)},
    }


def _interfaces(guest, nics, warnings=None) -> tuple[int, list]:
    """The one card Datalix states. It reports no others, so nothing here says
    that an interface somebody added is wrong."""
    made, _seen = _sync_vcloud_interfaces(guest, nics, warnings)
    return made, []


def _no_ips(*args, **kwargs) -> tuple[int, int]:
    """Addresses need their networks first: :func:`_after_guests`."""
    return 0, 0


def remember_services(source_id, listed: list[dict]) -> list[dict]:
    """Store the account's list, keeping what was said about each service. One
    that is chosen stays on the list when it is gone, so it can come back."""
    from .models import VirtualizationSource

    with transaction.atomic():
        source = VirtualizationSource.objects.select_for_update().filter(pk=source_id).first()
        if source is None:
            return []
        old = {s["id"]: s for s in source.services}
        rows = [{**{k: s[k] for k in ("id", "name", "product", "kind", "expires")},
                 "gone": False, "chosen": old.get(s["id"], {}).get("chosen")} for s in listed]
        here = {s["id"] for s in listed}
        rows += [{**s, "gone": True} for s in source.services
                 if s["id"] not in here and s["chosen"]]
        if rows != source.services:
            VirtualizationSource.objects.filter(pk=source_id).update(services=rows)
    return rows


def choose_services(source_id, chosen: set[str], seen: set[str] | None = None) -> list[dict]:
    """Say which services are brought in. One that was ``seen`` and not chosen
    is a no; one that turned up meanwhile stays undecided."""
    from .models import VirtualizationSource

    with transaction.atomic():
        source = VirtualizationSource.objects.select_for_update().get(pk=source_id)
        servers = {s["id"] for s in source.services if s["kind"]}
        if chosen - servers:
            raise Refused("The account has changed. Read the list again.")
        rows = [{**s, "chosen": True if s["id"] in chosen else (
            False if seen is None or s["id"] in seen else s["chosen"])} for s in source.services]
        rows = [s for s in rows if s["chosen"] or not s["gone"]]
        source.services = rows
        source.save(update_fields=["services"])
    return rows


def chosen_ids(source) -> set[str]:
    return {s["id"] for s in source.services if s.get("chosen")}


def service_rows(source, *, user) -> list[dict]:
    """The services with what became of each: ``state`` is ``other`` (no
    server), ``off``, ``unread``, ``place`` (nobody said where it is),
    ``review``, ``ignored`` or ``here``, then with ``record``."""
    from api.models import Device, VirtualMachine

    from .models import VirtChange, VirtGuest

    tenant = source.tenant
    guests = {g.ext_id: g for g in VirtGuest.objects.filter(source=source).select_related(
        "vm__status", "device__status")}
    changes = {c.guest_id: c for c in VirtChange.objects.filter(
        source=source, kind__in=("new_guest", "new_device", "match_device"))}
    seen = {
        "vm": set(rbac.restrict_queryset(VirtualMachine.objects.filter(
            tenant=tenant, virt_guests__source=source), user, tenant, "virtualmachine", "view",
        ).values_list("pk", flat=True)),
        "device": set(rbac.restrict_queryset(Device.objects.filter(
            tenant=tenant, virt_guests__source=source), user, tenant, "device", "view",
        ).values_list("pk", flat=True)),
    }
    out = []
    for s in source.services:
        guest, row = guests.get(s["id"]), {**s, "power_state": "", "record": None}
        if not s["kind"]:
            row["state"] = "other"
        elif not s["chosen"]:
            row["state"] = "off"
        elif guest is None:
            row["state"] = "unread"
        else:
            row["power_state"] = guest.power_state
            kind = "vm" if guest.vm_id else "device" if guest.device_id else ""
            if kind:
                row["state"] = "here"
                record = getattr(guest, kind)
                if record.pk in seen[kind]:
                    row["record"] = {
                        "type": kind, "id": str(record.pk), "name": record.name,
                        "status": StatusMiniSerializer(record.status).data
                        if record.status_id else None}
            else:
                change = changes.get(guest.pk)
                row["state"] = "place" if change is None else (
                    "ignored" if change.ignored else "review")
        out.append(row)
    return out


def _settle(source, rows, listed, seen) -> None:
    """The servers this pass did not read. One that is no longer chosen is let
    go of, with its record as it is; one that is still at Datalix was only not
    read yet. What is left is gone."""
    from .models import VirtGuest

    read, chosen = {r["id"] for r in rows}, chosen_ids(source)
    for guest in VirtGuest.objects.filter(source=source).exclude(ext_id__in=read):
        if guest.ext_id not in chosen:
            guest.delete()
        elif guest.ext_id in listed:
            seen.add(guest.pk)


def _after_guests(source, rows, listed, now, *, warnings, counts, seen, fresh_changes,
                  unplaced, **_pass) -> None:
    from .models import VirtGuest

    _settle(source, rows, listed, seen)
    auto = source.sync_mode == "auto"
    prefixes = vrf_placement.load_prefixes(source.tenant)
    guests = {g.ext_id: g for g in VirtGuest.objects.filter(
        source=source, ext_id__in=[r["id"] for r in rows]).select_related("vm", "device")}
    for row in rows:
        guest = guests.get(row["id"])
        place = _place(source, row)
        if row["kind"] == "dedicated":
            guest = guest or VirtGuest(source=source, ext_id=row["id"])
            guest.kind, guest.node = "dedi", row["center"]
            before, guest.power_state = guest.power_state, _power(row["status"])
            if guest.device_id and guest.power_state != before:
                sync_changes.say_power(guest.device.name, guest.power_state, before)
            guest.last_seen_at, guest.missing_since = now, None
            guest.facts, guest.place = row["facts"], _path(source, row).stored()
            guest.save()
            seen.add(guest.pk)
            counts["hosts"] += 1
            if not place.ok and not (guest.device_id and guest.device.site_id):
                unplaced["datacenter", _place_name(row)] += 1
                if not guest.device_id:
                    continue
            _dedicated(source, guest, row, place, auto, now, warnings, counts, fresh_changes)
        if guest is None or not (guest.vm_id or guest.device_id):
            continue
        if guest.created_vm and guest.vm.status_id is None:
            guest.vm.save(update_fields=_started(guest.vm))
        _fill_in(guest, row["facts"].get("ostype", ""), row["facts"].get("uplink", 0))
        warnings.extend(f"{row['name']}: {odd} could not be read" for odd in row["odd"])
        wanted = _wanted_prefixes(source, row, prefixes)
        if wanted and auto:
            counts["prefixes"] += _add_prefixes(source, wanted, place.site, prefixes)
        elif wanted:
            _propose_networks(guest, row, wanted, now, fresh_changes)
        waiting = [] if auto else [ipaddress.ip_network(p["cidr"]) for p in wanted]
        ready = [ip for ip in row["ips"] if not any(
            ipaddress.ip_address(ip) in net for net in waiting)]
        attached, skipped = _put_addresses(
            source, guest, {**_net_of(row), "ips": ready}, prefixes, warnings)
        counts["ips"] += attached
        counts["ips_skipped"] += skipped


def _propose_networks(guest, row, wanted, now, fresh_changes) -> None:
    from .models import VirtChange

    # Ignoring one network is no answer about the next.
    VirtChange.objects.filter(guest=guest, kind="new_prefix", ignored=True).exclude(
        detail__prefixes=wanted).update(ignored=False)
    _queue_change(guest, "new_prefix", {
        **_net_of(row), "name": row["name"], "prefixes": wanted, **_where(row)}, now, fresh_changes)


def _dedicated(source, guest, row, place, auto, now, warnings, counts, fresh_changes) -> None:
    from api.models import Device

    if guest.device_id:
        return
    kind, found, options = _match(source, guest, row, place.site)
    if kind == "link":
        _link(guest, found, place)
        return
    detail = {
        **_net_of(row), "name": row["name"], **_where(row),
        "status": row["status"], "vcpus": row["cores"] or None,
        "memory_mb": row["memory_mb"] or None, "ostype": row["facts"].get("ostype", ""),
    }
    if kind == "ask":
        _clear_change(guest, "new_device")
        _queue_change(guest, "match_device", {
            **detail, "reason": found, "candidates": [str(d.pk) for d in options],
        }, now, fresh_changes)
    elif not auto:
        _queue_change(guest, "new_device", detail, now, fresh_changes)
    elif Device.objects.filter(tenant=source.tenant, name=row["name"]).exists():
        warnings.append(f"\"{row['name']}\" is the name of another server's device, so it was "
                        "skipped. Rename one of them.")
    else:
        _new_device(source, guest, row["name"], row["status"], place)
        counts["devices_created"] += 1


def sync_datalix(source) -> dict:
    """Read the chosen servers, then bring the inventory in line with them."""
    with DatalixClient(source, patient=True) as client:
        try:
            listed, rows = client.read(chosen_ids(source), sync_lanes.progress)
        finally:
            keep_log(source, "run", client.log)
    remember_services(source.pk, listed)
    # Reading can take minutes: use the source, and the choice, as it is now.
    source.refresh_from_db()
    if not source.enabled:
        return {"skipped": "gone-or-disabled"}
    chosen = chosen_ids(source)
    rows = [r for r in rows if r["id"] in chosen]
    logger.info("read %d of %d services", len(rows), len(listed))
    now = timezone.now()
    counts = {"nodes": 0, "vms": 0, "vms_created": 0, "hosts": 0, "devices_created": 0,
              "interfaces": 0, "ips": 0, "ips_skipped": 0, "prefixes": 0, "disks": 0,
              "networks": 0, "pending": 0}
    guests = [r for r in rows if r["kind"] == "kvm"]
    details = {r["id"]: {
        "ifaces": [{"name": "eth0", "mac": r["mac"]}] if r["mac"] else [],
        # Read by placement rules on an address.
        "ips": [{"mac": r["mac"], "ips": r["ips"]}],
    } for r in guests}
    with cause(CAUSE):
        return _run_pass(
            source, source.name, [_resource(source, r) for r in guests], details, now, counts,
            _interfaces, _no_ips, 
            post_fn=partial(_after_guests, source, rows, {s["id"] for s in listed}, now),
            label="datalix")


# ─── Accepting a change ──────────────────────────────────────────────────────


def _still_free(model, tenant, name: str) -> None:
    if model.objects.filter(tenant=tenant, name=name).exists():
        raise Refused(f"\"{name}\" exists already. Rename one of them, then sync again.")


def _networks(source, guest, detail, user) -> list[str]:
    """Add the proposal's networks and the server's addresses."""
    prefixes = vrf_placement.load_prefixes(source.tenant)
    site = _place(source, detail).site
    _add_prefixes(source, _wanted_prefixes(source, detail, prefixes), site, prefixes, user)
    notes: list[str] = []
    _put_addresses(source, guest, detail, prefixes, notes, user)
    return notes


def _fill_in(guest, ostype: str, uplink: int) -> None:
    """The facts Danbyte has a field for, where it is still empty."""
    server = guest.vm or guest.device
    if ostype and server.platform_id is None:
        platform = _platform_known(server.tenant, ostype)
        if platform is not None:
            server.platform = platform
            server.save(update_fields=["platform"])
    if uplink and guest.vm_id:
        for card in guest.vm.interfaces.filter(speed="", created_interface=True):
            card.speed = str(uplink * 1000)  # kbit/s, which its save turns into 1G
            card.save(update_fields=["speed"])


def _started(vm) -> list[str]:
    """A new VM is meant to run, whatever it does at the moment."""
    from api.status_registry import resolve_status

    if vm.status_id is None:
        vm.status = resolve_status(vm.tenant, "active", "virtualmachine")
    return ["status"]


def _accept_vm(change, user, device) -> list[str]:
    from api.models import VirtualMachine

    source, guest, detail = change.source, change.guest, change.detail
    _still_free(VirtualMachine, source.tenant, detail.get("name"))
    apply_change(change)
    vm = guest.vm
    changed = _started(vm)
    _apply_placement(vm, _place(source, detail), changed)
    if changed:
        vm.save(update_fields=changed)
    _require(user, source.tenant, "virtualmachine", "add", vm,
             "The virtual machine would be outside your permission scope.")
    if detail.get("mac"):
        _interfaces(guest, [{"name": "eth0", "mac": detail["mac"]}])
    _fill_in(guest, detail.get("ostype", ""), detail.get("uplink", 0))
    return _networks(source, guest, detail, user)


def _accept_device(change, user, device) -> list[str]:
    from api.models import Device

    from .models import VirtGuest

    source, guest, detail = change.source, change.guest, change.detail
    place = _place(source, detail)
    if device is not None:
        if VirtGuest.objects.filter(device=device).exclude(pk=guest.pk).exists():
            raise Refused(f"{device.name} is linked to another server already.")
        _require(user, source.tenant, "device", "change", device,
                 "You may not change this device.")
        _link(guest, device, place)
    else:
        _still_free(Device, source.tenant, detail["name"])
        _new_device(source, guest, detail["name"], detail.get("status", ""), place, user)
    change.delete()
    _fill_in(guest, detail.get("ostype", ""), 0)
    return _networks(source, guest, detail, user)


def _accept_networks(change, user, device) -> list[str]:
    guest, detail, source = change.guest, change.detail, change.source
    if not (guest.vm_id or guest.device_id):
        raise Gone("The server is not in Danbyte any more.")
    change.delete()
    return _networks(source, guest, detail, user)


def _accept_gone(change, user, device) -> list[str]:
    """Mark the record offline and let go of it. Nothing is deleted."""
    from api.status_registry import resolve_status

    guest = change.guest
    slug = "device" if guest.device_id else "virtualmachine"
    server = guest.device or guest.vm
    if server is not None:
        status = resolve_status(change.source.tenant, "offline", slug)
        if status is not None and status.slug == "offline" and server.status_id != status.pk:
            server.status = status
            server.save(update_fields=["status"])
        _require(user, change.source.tenant, slug, "change", server,
                 f"You may not change {server.name}.")
    guest.delete()  # and with it the change
    return []


_ACCEPT = {"new_guest": _accept_vm, "new_device": _accept_device, "match_device": _accept_device,
           "new_prefix": _accept_networks, "gone": _accept_gone}


def accept(change_id, *, tenant, user=None, device=None) -> list[str]:
    """Apply one change of a Datalix source, with the rights of ``user``.
    Returns what could not be recorded."""
    from .models import VirtChange

    try:
        with cause(CAUSE), transaction.atomic():
            change = VirtChange.objects.select_for_update(of=("self",)).filter(
                pk=change_id, source__tenant=tenant).select_related(
                "source__tenant", "source__vrf", "source__site", "guest").first()
            if change is None:
                raise Gone("This change was already handled.")
            handler = _ACCEPT.get(change.kind)
            if handler is None:  # specs and names: as for every other source
                if change.vm is not None:
                    _require(user, tenant, "virtualmachine", "change", change.vm,
                             "You may not change this virtual machine.")
                apply_change(change)
                return []
            return handler(change, user, device)
    except IntegrityError:
        raise Refused("Another object took this name meanwhile. Sync again.") from None
