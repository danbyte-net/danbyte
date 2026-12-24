"""What working out a device's drift reads, one device at a time or many at once.

:func:`monitoring.snmp_drift.compute_device_drift` asks a :class:`DriftFacts`.
A device's own page asks as it goes. :class:`FleetFacts` has loaded the answers
for a batch of devices beforehand, so a list costs the same queries for one
device as for five hundred.
"""
from __future__ import annotations

import ipaddress
from collections import defaultdict
from functools import cached_property

from api.models import Interface, InventoryItem, IPAddress, Prefix

from . import vc_stack
from .models import DeviceSnmp, MacSighting, MonitoringSettings, SnmpVrfBinding


class DriftFacts:
    def __init__(self, tenant):
        self.tenant = tenant

    # ── the tenant ──────────────────────────────────────────────────────

    @cached_property
    def policy(self) -> dict:
        from .snmp_drift import _snmp_policy

        return _snmp_policy(self.tenant)

    @cached_property
    def skip_absent(self) -> bool:
        from .snmp_drift import _skip_not_present

        return _skip_not_present(self.tenant)

    @cached_property
    def _networks(self) -> dict:
        """``{(version, length): {network address}}`` of every prefix."""
        out: dict = defaultdict(set)
        for cidr in Prefix.objects.filter(tenant=self.tenant).values_list("cidr", flat=True):
            try:
                net = ipaddress.ip_network(cidr, strict=False)
            except (ValueError, TypeError):
                continue
            out[(net.version, net.prefixlen)].add(int(net.network_address))
        return out

    def has_prefix(self, ip: str) -> bool:
        try:
            addr = ipaddress.ip_address(ip)
        except ValueError:
            return False
        number, bits = int(addr), addr.max_prefixlen
        return any(version == addr.version and (number >> (bits - length) << (bits - length)) in nets
                   for (version, length), nets in self._networks.items())

    # ── the device ──────────────────────────────────────────────────────

    def interfaces(self, device) -> list:
        return list(Interface.objects.filter(device=device).select_related("vlan", "lag"))

    def stack_owner(self, device):
        return vc_stack.stack_owner(device)

    def observed_for(self, device, state, observed: list[dict]) -> list[dict]:
        return vc_stack.observed_for(device, observed)

    def ip_rows(self, observed: list[dict]) -> dict:
        from .snmp_drift import _observed_ip_rows

        return _observed_ip_rows(self.tenant, observed)

    def fdb_macs(self, state) -> dict:
        from .snmp_drift import _fdb_single_macs

        return _fdb_single_macs(state)

    def snmp_vrf(self, device):
        from .snmp_resolve import resolve_snmp_vrf

        return resolve_snmp_vrf(device, self.tenant)

    def parts(self, device) -> list:
        return list(InventoryItem.objects.filter(device=device).select_related("status"))

    def located(self, device, state) -> tuple[dict, dict]:
        """``({mac: Location}, {mac: ip})``: the hosts whose MAC is on an access
        port of this device, and the address each one's ARP entry names."""
        from .mac_location import locate_for_device
        from .mac_tables import polled_id_for
        from .snmp_drift import _mac_to_ip

        polled_id = polled_id_for(state)
        here = access_ports(locate_for_device(self.tenant, polled_id, member_id=device.id), device)
        return here, _mac_to_ip(self.tenant, polled_id, set(here)) if here else {}

    def switch_rows(self, ips) -> dict:
        """The recorded addresses with the port each is linked to."""
        from .snmp_drift import _rows_by_address

        return _rows_by_address(IPAddress.objects.filter(
            tenant=self.tenant, ip_address__in=set(ips)).select_related("switch", "switch_interface"))

    def observations(self, device) -> list:
        from .observations import observations_for

        return observations_for(device, self.tenant)


def access_ports(locations: dict, device) -> dict:
    return {mac: loc for mac, loc in locations.items()
            if loc is not None and loc.kind == "access"
            and loc.at.device_id == device.id and loc.at.interface_id}


class FleetFacts(DriftFacts):
    """The same for the devices given to :meth:`load`, asked for all at once.
    What concerns the whole tenant is kept from one batch to the next."""

    def load(self, states, polled_ids=frozenset(), only=None) -> list[tuple]:
        """Load what ``states`` speak about and give ``(state, device)`` pairs. A
        stack's owner speaks for every member (#148), except for one that was
        polled itself (``polled_ids``). ``only``: these devices."""
        self._load_stacks({s.device.virtual_chassis_id for s in states} - {None})
        pairs = [(state, d) for state in states for d in self.members(state.device)
                 if (d.id == state.device_id or d.id not in polled_ids)
                 and (only is None or d.id in only)]
        self._ids = {device.id for _state, device in pairs}
        self._by_device: dict = defaultdict(list)
        for iface in Interface.objects.filter(
                device_id__in=self._ids).select_related("vlan", "lag").only(*_COMPARED):
            self._by_device[iface.device_id].append(iface)
        reached = [(s, d) for s, d in pairs if s.reachable is True]
        self._load_addresses(reached)
        self._load_parts(reached)
        self._load_hosts(reached)
        self._load_observations([d for _s, d in reached])
        return pairs

    def interfaces(self, device) -> list:
        return self._by_device.get(device.id, [])

    # ── stacks ──────────────────────────────────────────────────────────

    def _load_stacks(self, ids) -> None:
        from api.models import Device

        self._members: dict = defaultdict(list)
        self._slices: dict = {}
        if not ids:
            return
        for member in (
                Device.objects.filter(virtual_chassis_id__in=ids)
                .select_related("device_type", "virtual_chassis")
                .prefetch_related("device_type__interface_templates", "modules__module_bay",
                                  "modules__module_type__interface_templates")
                .order_by("vc_position", "name")):
            self._members[member.virtual_chassis_id].append(member)
        names: dict = defaultdict(list)
        for device_id, name, snmp_name in Interface.objects.filter(
                device__virtual_chassis_id__in=ids).values_list("device_id", "name", "snmp_name"):
            names[device_id].append((name, snmp_name))
        self._keys = {m.id: vc_stack.member_name_keys(m, names[m.id])
                      for members in self._members.values() for m in members}

    def members(self, device) -> list:
        return self._members.get(device.virtual_chassis_id) or [device]

    def stack_owner(self, device):
        members = self.members(device)
        if not device.virtual_chassis_id:
            return device
        master = members[0].virtual_chassis and members[0].virtual_chassis.master_id
        return next((m for m in members if m.id == master), members[0])

    def observed_for(self, device, state, observed):
        if not device.virtual_chassis_id:
            return observed
        key = (state.id, device.virtual_chassis_id)
        if key not in self._slices:
            members = self.members(device)
            self._slices[key] = vc_stack.partition_observed(
                observed, members, self.stack_owner(device), self._keys)
        return self._slices[key].get(device.id, [])

    # ── addresses, parts and hosts ──────────────────────────────────────

    def _load_addresses(self, pairs) -> None:
        self._addresses = super().ip_rows(
            [o for state, _d in pairs for o in (state.interfaces or [])]) if pairs else {}

    def ip_rows(self, observed):
        return self._addresses

    @cached_property
    def _vrf_policy(self) -> tuple[dict, object]:
        bound = {(b.scope, b.object_id): b.vrf for b in SnmpVrfBinding.objects.filter(
            tenant=self.tenant).select_related("vrf")}
        settings = MonitoringSettings.objects.filter(
            tenant=self.tenant).select_related("snmp_default_vrf").first()
        return bound, settings.snmp_default_vrf if settings else None

    def snmp_vrf(self, device):
        bound, default = self._vrf_policy
        for key in ((SnmpVrfBinding.SCOPE_DEVICE, device.pk),
                    (SnmpVrfBinding.SCOPE_ROLE, device.role_id),
                    (SnmpVrfBinding.SCOPE_TYPE, device.device_type_id),
                    (SnmpVrfBinding.SCOPE_SITE, device.site_id)):
            if key in bound:
                return bound[key]
        return default

    def _load_parts(self, pairs) -> None:
        self._parts: dict = defaultdict(list)
        for part in InventoryItem.objects.filter(
                device_id__in={d.id for s, d in pairs if s.sensors}).select_related("status"):
            self._parts[part.device_id].append(part)

    def parts(self, device) -> list:
        return self._parts.get(device.id, [])

    def _load_hosts(self, pairs) -> None:
        """Every MAC on a port of these devices, where it is, and its address."""
        from .mac_location import UplinkContext, locate_rows, present_candidates
        from .mac_tables import legacy_state

        self._polled = {s.id: self.stack_owner(s.device).id for s, _d in pairs}
        now = [(s, d) for s, d in pairs if not legacy_state(s)]
        own = MacSighting.objects.filter(
            tenant=self.tenant, polled_device_id__in={self._polled[s.id] for s, _d in now},
            gone_at__isnull=True)
        self._heard: dict = defaultdict(list)
        if now and self.policy["snmp_mac_from_fdb"]:
            for polled, idx, mac in own.values_list("polled_device_id", "if_index", "mac"):
                self._heard[polled].append((idx, mac))
        self._here: dict = defaultdict(dict)
        self._answers: dict = {}
        self._linked: dict = {}
        if not now:
            return
        if not hasattr(self, "_uplinks"):
            self._uplinks = UplinkContext(self.tenant)
        own = own.filter(device_id__in={d.id for _s, d in now})
        places = locate_rows(self.tenant, present_candidates(
            self.tenant, MacSighting.objects.filter(mac__in=own.values("mac")), None),
            self._uplinks)
        for mac, loc in places.items():
            if loc is not None and loc.kind == "access" and loc.at.interface_id:
                self._here[loc.at.device_id][mac] = loc
        macs = {mac for device_id in self._ids for mac in self._here.get(device_id, ())}
        if macs:
            self._answers = self._ask_arp(macs)
            self._linked = super().switch_rows(
                {ip for found in self._answers.values() for *_order, ip in found})

    def _ask_arp(self, macs) -> dict:
        from .snmp_drift import _arp_answers

        out: dict = defaultdict(list)
        for device_id, name, ip, mac in _arp_answers(self.tenant, macs):
            out[mac].append((device_id, name, str(ip)))
        return out

    @cached_property
    def _named_sources(self) -> bool:
        from .mac_location import arp_source_ids

        return bool(arp_source_ids(self.tenant))

    def located(self, device, state):
        here = self._here.get(device.id, {})
        polled = self._polled[state.id]
        mac_ip = {}
        for mac in here:
            found = self._answers.get(mac)
            if found:
                mac_ip[mac] = min(found, key=lambda a: (
                    not self._named_sources and a[0] != polled, a[1], a[2]))[2]
        return here, mac_ip

    def switch_rows(self, ips) -> dict:
        return self._linked

    def fdb_macs(self, state) -> dict:
        from .mac_tables import legacy_state
        from .snmp_drift import single_macs

        if legacy_state(state):
            return super().fdb_macs(state)  # from the row itself
        return single_macs(self._heard.get(self._polled[state.id], ()))

    # ── what integrations say ───────────────────────────────────────────

    def _load_observations(self, devices) -> None:
        from .observations import observations_for_many

        self._said = observations_for_many(devices, self.tenant)

    def observations(self, device) -> list:
        return self._said.get(device.id, [])


def configured(tenant):
    """A filter for devices that somebody chose SNMP for: a binding on the
    device, its role or type, or a tenant default. One that was polled with the
    only profile there is has no intent to drift from."""
    from django.db.models import Q

    from .models import SnmpProfile
    from .models import SnmpProfileBinding as Bound

    if SnmpProfile.objects.filter(tenant=tenant, is_default=True).exists():
        return Q()
    of = Bound.objects.filter(tenant=tenant)
    return (Q(device_id__in=of.filter(scope=Bound.SCOPE_DEVICE).values("object_id"))
            | Q(device__role_id__in=of.filter(scope=Bound.SCOPE_ROLE).values("object_id"))
            | Q(device__device_type_id__in=of.filter(scope=Bound.SCOPE_TYPE).values("object_id")))


#: Of a port and what it points at: what the comparison reads. A list has
#: hundreds of thousands of them, and most of a row is something else.
_COMPARED = ("device_id", "name", "snmp_name", "snmp_ignore", "mac_address", "enabled", "speed",
             "vrf_id", "vlan__vlan_id", "lag__name")
#: So many polled devices at a time: their ports and tables are in memory.
BATCH = 500


def fleet_drift(states, tenant, only=None, answered=None):
    """``(state, device, items)`` for every device the polled ``states`` speak
    about, newest poll first; ``items`` is None for one that did not answer.
    ``only`` limits it to these device ids, ``answered`` to those that did or
    did not."""
    from .snmp_drift import compute_device_drift

    order = list(states.order_by("-polled_at").values_list("pk", "device_id", "reachable"))
    polled_ids = {device_id for _pk, device_id, _reachable in order}
    if answered is not None:
        order = [row for row in order if (row[2] is True) is answered]
    facts = FleetFacts(tenant)
    for at in range(0, len(order), BATCH):
        part = [pk for pk, *_rest in order[at:at + BATCH]]
        rows = DeviceSnmp.objects.select_related("device", "profile").in_bulk(part)
        for state, device in facts.load([rows[pk] for pk in part if pk in rows], polled_ids, only):
            # Reachable False *or* None: nothing was observed, so nothing agrees.
            yield state, device, (compute_device_drift(device, tenant, state=state, facts=facts)
                                  if state.reachable is True else None)
