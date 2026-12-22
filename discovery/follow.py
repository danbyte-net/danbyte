"""Follow neighbours from a switch (#581): ask each unknown neighbour that is
a switch or router for its own neighbours, step by step.

A run is a person's, started from one or more documented devices, or the
devices in a prefix. It rides on a discovery profile: that profile's
authorisation and window apply, the person needs ``scan`` on it, and only the
ranges it names are entered. The profile has to allow it (``follow_neighbours``,
off unless somebody turned it on and authorised that). It creates no device. What it finds are rows in
the Neighbours list (``monitoring.neighbors.record_followed``).

**An announced address is untrusted.** Anything on a switch port can claim to
be a switch at any address. So:

* only addresses in the profile's ranges - its prefixes, those of its sites,
  regions and VRFs, or every prefix for a profile on the whole tenant;
* then the rules every discovery target passes: exempt, deny subnets,
  link-local, the server's target policy, maintenance. The announcement names
  no VRF, so an exempt or deny subnet in any VRF counts;
* one address per box, and few boxes per port: an announcement can't be used
  to scan;
* only what says it is a bridge or a router. Never a phone, an access point
  or a station;
* one SNMP profile per address, the one the site has or the tenant's default.
  Others are never tried, so a liar learns no more than that one community;
* a hard limit on devices contacted per run, and a time limit per device:
  the walks end with it, whatever the agent sends.

Only the server follows. A device an Outpost polls is on another network,
where the same address may be another box: its last poll is used, and nothing
behind it is contacted.
"""
from __future__ import annotations

import asyncio
import ipaddress
import logging
from collections import defaultdict
from dataclasses import dataclass
from datetime import timedelta

from django.db import transaction
from django.db.models import Q
from django.utils import timezone

from .models import FOLLOW, InventoryHostResult, InventoryRun

log = logging.getLogger(__name__)

STEPS_MAX, STEPS_DEFAULT = 5, 2
LIMIT_MAX, LIMIT_DEFAULT = 200, 50
STARTS_MAX = 50
#: Switch-like neighbours followed on one port. A cable has one end.
PER_PORT = 2
#: Seconds one device may take, all its tables together.
DEVICE_SECONDS = 60
SNMP_TIMEOUT_MAX_MS = 5000
#: A documented device read this recently is not read again.
FRESH = timedelta(hours=1)
#: A running follow says so at least this often, or it is given up.
SILENT_AFTER = timedelta(minutes=10)
JOB_TIMEOUT = 2 * 3600
#: Documented devices the way may pass through.
PASS_MAX = 1000
RESULTS_MAX = 2000
#: VRRP and HSRP: two routers wear the same one.
_SHARED_MACS = ("00:00:5e:00:01", "00:00:5e:00:02", "00:00:0c:07:ac", "00:00:0c:9f:f")
GAVE_UP = "The run stopped without finishing; given up."


# ─── ranges and guards ───────────────────────────────────────────────────────


def range_prefixes(profile):
    """The prefixes ``profile`` lets a follow run into, as a queryset."""
    from api.models import Prefix

    from .shared_scope import region_site_ids

    tenant = profile.tenant
    qs = Prefix.objects.filter(tenant=tenant)
    if profile.scope_global:
        return qs
    sites = set(profile.sites.filter(tenant=tenant).values_list("pk", flat=True))
    regions = list(profile.regions.filter(tenant=tenant).values_list("pk", flat=True))
    if regions:
        sites |= set(region_site_ids(tenant, regions))
    return qs.filter(
        Q(pk__in=profile.prefixes.filter(tenant=tenant).values("pk"))
        | Q(site_id__in=sites)
        | Q(vrf_id__in=profile.vrfs.filter(tenant=tenant).values("pk")))


def not_allowed(profile) -> str:
    """Why the profile's own settings rule a follow run out; "" when not."""
    if not profile.follow_neighbours:
        return "This profile does not allow following neighbours."
    if profile.runs_on != "server":
        return "This profile runs on an Outpost. Neighbours are followed from the server."
    return ""


def usable(profile) -> str:
    """Why ``profile`` cannot carry a follow run now; "" when it can."""
    from .runner import can_run

    reason = not_allowed(profile) or can_run(profile)
    if reason:
        return reason
    if not range_prefixes(profile).exists():
        return "This profile names no prefix, site, region or VRF with prefixes."
    return ""


class Guard:
    """Whether an address may be contacted, decided once per run from one
    read of the tenant's rules."""

    def __init__(self, profile, now):
        from api.models import Prefix
        from monitoring.models import MonitoringDenySubnet

        from .models import DiscoverySettings
        from .scope import _nets, _open_maintenance

        self.tenant = tenant = profile.tenant
        self.ranges = []
        for p in range_prefixes(profile).select_related("site"):
            try:
                self.ranges.append((ipaddress.ip_network(p.cidr, strict=False), p))
            except ValueError:
                continue
        self.exempt = _nets(Prefix.objects.filter(tenant=tenant, scan_exempt=True)
                            .values_list("cidr", "vrf_id"))
        self.denied = _nets((c, None) for c in
                            DiscoverySettings.for_tenant(tenant).deny_subnets or [])
        self.denied += _nets(MonitoringDenySubnet.objects.filter(tenant=tenant)
                             .values_list("cidr", "vrf_id"))
        self.maintenance = _open_maintenance(tenant, now)

    def prefix_of(self, address: str):
        """The narrowest authorised prefix around ``address``, or None."""
        addr = ipaddress.ip_address(address)
        best = None
        for net, prefix in self.ranges:
            if net.version == addr.version and addr in net and (
                    best is None or net.prefixlen > best[0].prefixlen):
                best = (net, prefix)
        return best[1] if best else None

    def refuse(self, address: str, device=None) -> tuple[str, str]:
        """``(status, message)`` why not to contact ``address``, or
        ``("", "")``. ``device``: the documented device it belongs to."""
        from api.models import IPAddress
        from danbyte_checks import netguard

        from .scope import LINK_LOCAL, _in, link_local
        from .services import host_of

        try:
            addr = ipaddress.ip_address(address)
        except ValueError:
            return "no_address", "The address is not valid."
        if link_local(addr):
            return "blocked", LINK_LOCAL
        mapped = getattr(addr, "ipv4_mapped", None)
        if mapped is not None or addr.is_unspecified or addr.is_loopback or addr.is_multicast \
                or addr.is_reserved:
            return "blocked", "Not the address of a device."
        inside = [net for net, _p in self.ranges
                  if net.version == addr.version and addr in net]
        if not inside:
            return "outside", "Outside the ranges of the profile."
        edge = max(inside, key=lambda n: n.prefixlen)
        if addr.version == 4 and edge.prefixlen < 31 and addr in (
                edge.network_address, edge.broadcast_address):
            return "blocked", "A network or broadcast address."
        if device is not None and device.scan_exempt or _in(addr, self.exempt, any_vrf=True):
            return "exempt", "Exempt from discovery."
        if _in(addr, self.denied, any_vrf=True):
            return "denied", "In a deny subnet."
        if netguard.target_blocked(address):
            return "blocked", "The server's target policy refuses this address."
        hosts = {("api.device", str(device.pk))} if device is not None else set()
        for ip in IPAddress.objects.filter(
                tenant=self.tenant, ip_address=address).select_related(
                "assigned_device", "assigned_interface__device", "assigned_vm",
                "assigned_vm_interface__vm"):
            kind, host = host_of(ip)
            if ip.scan_exempt or (host is not None and host.scan_exempt):
                return "exempt", "Exempt from discovery."
            if host is not None:
                hosts.add(("api.device" if kind == "device" else "api.virtualmachine",
                           str(host.pk)))
        if hosts & self.maintenance:
            return "maintenance", "In an open maintenance event."
        return "", ""

    def profile_for(self, address: str, root):
        """``(SnmpProfile, "")`` for an address no device has: what the site
        of its prefix (else of the device it was found from) is bound to,
        else the tenant's default. ``(None, why)`` without one, or when an
        Outpost polls there."""
        from api.models import Device
        from monitoring.engines import engine_for_prefix
        from monitoring.models import MonitoringEngine
        from monitoring.snmp_resolve import resolve_device_profile

        prefix = self.prefix_of(address)
        if engine_for_prefix(prefix).kind == MonitoringEngine.REMOTE:
            return None, "An Outpost polls this range."
        stand_in = Device(tenant=self.tenant, site_id=prefix.site_id or root.site_id)
        profile, _source = resolve_device_profile(stand_in, self.tenant)
        return profile, "" if profile is not None else "No SNMP profile applies here."


# ─── reading one box ─────────────────────────────────────────────────────────


async def read_box(address: str, version: str, params: dict, secret: dict,
                   timeout_ms: int) -> dict | None:
    """System facts, interfaces and neighbours of one box, or None when it
    does not answer. No MAC or ARP table."""
    from danbyte_checks import snmp_facts as sf

    args = (address, version, params, secret, timeout_ms)
    try:
        data = await sf.fetch_system_facts(*args)
        interfaces = await sf.fetch_interfaces(*args)
        topo = await sf.fetch_topology(*args, interfaces=interfaces, arp=False)
    except sf.SnmpFactsError:
        return None
    if topo.get("chassis_mac"):
        data["chassis_mac"] = topo["chassis_mac"]
    return {"data": data, "interfaces": interfaces, "neighbors": topo["neighbors"],
            "neighbors_meta": topo["neighbors_meta"]}


async def _read_many(jobs: list, read) -> list:
    async def one(address, profile):
        try:
            return await asyncio.wait_for(read(
                address, profile.version, dict(profile.params or {}),
                profile.secret_params or {},
                min(profile.timeout_ms or 2000, SNMP_TIMEOUT_MAX_MS)), DEVICE_SECONDS)
        except TimeoutError:
            return "timeout"
        except Exception:  # noqa: BLE001 - whatever a stranger answers fails that box alone
            log.exception("follow: reading a neighbour failed")
            return "failed"

    return await asyncio.gather(*(one(a, p) for a, p in jobs))


# ─── the walk ────────────────────────────────────────────────────────────────


@dataclass
class Box:
    """One box on the way: a documented ``device``, or the unknown neighbour
    ``row`` at ``address``."""

    root: object
    step: int
    device: object = None
    row: object = None
    address: str = ""

    @property
    def label(self) -> str:
        return "" if self.row is None else self.row.label


class _Stopped(Exception):
    """The run was cancelled, given up, or may not go on."""


class Walk:
    def __init__(self, run, profile, *, user, read=None):
        from monitoring.mac_location import viewable_devices

        self.run, self.profile, self.user = run, profile, user
        self.tenant = profile.tenant
        self.read = read or read_box
        self.guard = Guard(profile, timezone.now())
        self.steps = int(run.options.get("steps") or STEPS_DEFAULT)
        self.limit = min(int(run.options.get("limit") or LIMIT_DEFAULT), LIMIT_MAX)
        self.parallel = max(1, min(16, profile.max_concurrency or 1))
        self.scope = viewable_devices(self.tenant, user)
        self.counts = defaultdict(int, max_steps=self.steps, max_devices=self.limit)
        self.errors: list[str] = []
        self.contacted = 0
        #: What the run has met: documented devices, addresses asked, and the
        #: MACs and addresses of the boxes that answered, each with ``(name,
        #: device the way started from)``. A documented device has no name
        #: here: who reads the run may not view it.
        self.devices: set = set()
        self.asked: dict[str, tuple] = {}
        self.macs: dict[str, tuple] = {}
        self.addresses: dict[str, tuple] = {}
        #: Neighbour rows that led somewhere, or were decided on.
        self.decided: set = set()

    # ── bookkeeping ──

    def beat(self) -> None:
        """Say the run is alive, and stop when it may not go on."""
        from .runner import _still_allowed

        alive = InventoryRun.objects.filter(pk=self.run.pk, status="running").update(
            updated_at=timezone.now(), counts=dict(self.counts))
        if not alive:
            raise _Stopped("")
        run = InventoryRun.objects.select_related("profile__tenant", "started_by").filter(
            pk=self.run.pk).first()
        reason = _still_allowed(run, window=False) if run else "The run is gone."
        if reason:
            raise _Stopped(reason)

    def result(self, box: Box, status: str, message: str = "", address: str = "",
               device=None) -> None:
        self.counts["hosts"] += 1
        self.counts[status] += 1
        if self.counts["hosts"] > RESULTS_MAX:
            return
        InventoryHostResult.objects.create(
            tenant=self.tenant, run=self.run, device=device or box.device,
            found_from=box.root, name=box.label[:255], step=box.step,
            address=(address or box.address)[:64], status=status, message=message[:300],
            finished_at=timezone.now())

    # ── the steps ──

    def go(self, starts: list) -> None:
        level = [Box(root=d, step=0, device=d) for d in starts]
        self.devices.update(d.pk for d in starts)
        for step in range(self.steps + 1):
            self.counts["step"] = step
            if step:
                # A long run: what is exempt or in maintenance may have changed.
                self.guard = Guard(self.profile, timezone.now())
            following: list[Box] = []
            for i in range(0, len(level), self.parallel):
                self.beat()
                for box, rows in self.visit(level[i:i + self.parallel]):
                    if step < self.steps:
                        following += self.onward(box, rows)
            level = following
            if not level:
                break

    def visit(self, boxes: list[Box]) -> list[tuple]:
        """Read ``boxes`` at once; ``[(box, its neighbour rows)]`` of those
        there is something to go on from."""
        jobs, out = [], []
        for box in boxes:
            if box.device is not None:
                target = self._device_target(box)
                if target is None:
                    out.append((box, self._stored(box.device)))
                else:
                    jobs.append((box, *target))
                continue
            if self._known(box):
                continue
            profile, why = self.guard.profile_for(box.address, box.root)
            if profile is None:
                self.result(box, "no_outpost" if "Outpost" in why else "no_credential", why)
                continue
            if self.contacted >= self.limit:
                self.result(box, "limit", f"The run reads at most {self.limit} devices.")
                continue
            self.contacted += 1
            self.asked[box.address] = (box.label, box.root.pk)
            jobs.append((box, box.address, profile))
        answers = asyncio.run(_read_many([(a, p) for _b, a, p in jobs], self.read)) \
            if jobs else []
        self.counts["contacted"] = self.contacted
        for (box, address, _profile), answer in zip(jobs, answers, strict=True):
            rows = self._keep(box, address, answer)
            if rows is not None:
                out.append((box, rows))
        return out

    def _device_target(self, box: Box):
        """``(address, SNMP profile)`` to read a documented device now, or
        None to go on from its last poll."""
        from monitoring.engines import engine_for_device
        from monitoring.mac_tables import stack_of
        from monitoring.models import DeviceSnmp, MonitoringEngine
        from monitoring.snmp_poll import _device_target
        from monitoring.snmp_resolve import resolve_device_profile

        device = stack_of(box.device)[0]
        polled = DeviceSnmp.objects.filter(
            device=device, reachable=True).values_list("polled_at", flat=True).first()
        if box.step and polled and polled > timezone.now() - FRESH:
            self.result(box, "ok", "Its last poll was used.")
            return None

        def leave(status, message):
            self.result(box, "ok" if polled else status, (
                f"{message} Its last poll was used." if polled else message),
                address=address)

        address = _device_target(device) or ""
        if engine_for_device(device).kind == MonitoringEngine.REMOTE:
            leave("no_outpost", "An Outpost polls it.")
            return None
        try:
            address = str(ipaddress.ip_address(address))
        except ValueError:
            leave("no_address", "No address to read it on.")
            address = ""
            return None
        status, message = self.guard.refuse(address, device)
        if status:
            leave(status, message)
            return None
        profile, _source = resolve_device_profile(device, self.tenant)
        if profile is None:
            leave("no_credential", "No SNMP profile applies to it.")
            return None
        if self.contacted >= self.limit:
            leave("limit", f"The run reads at most {self.limit} devices.")
            return None
        self.contacted += 1
        self.asked[address] = ("", box.root.pk)
        return address, profile

    def _stored(self, device) -> list:
        from monitoring.mac_tables import stack_of
        from monitoring.models import NetworkNeighbor

        return list(NetworkNeighbor.objects.filter(
            tenant=self.tenant, polled_device=stack_of(device)[0], seen_by=None,
            gone_at__isnull=True).order_by("port_key", "remote_key"))

    def _known(self, box: Box) -> bool:
        """Whether the run has read this box by now, under another name or on
        another port. Says so on its row."""
        seen = self.macs.get(box.row.mac) if box.row.mac else None
        for a in box.row.addresses or []:
            seen = seen or self.addresses.get(str(a)) or self.asked.get(str(a))
        if seen is None:
            return False
        name = self._name(seen, box)
        self.result(box, "not_followed", f"Read already as {name}." if name else "Read already.")
        return True

    @staticmethod
    def _name(seen: tuple, box: Box) -> str:
        """The other name of a box read before, when it says something and
        was found from the same device."""
        name, root = seen
        return name if name != box.label and root == box.root.pk else ""

    def _keep(self, box: Box, address: str, answer) -> list | None:
        """Store what a box answered. Its neighbour rows, or None when there
        is nothing to go on from."""
        from monitoring.mac_tables import _usable_mac, canon_mac
        from monitoring.models import DeviceSnmp
        from monitoring.neighbors import record_followed, record_neighbors

        if not isinstance(answer, dict):
            self.result(box, *{
                "timeout": ("timeout", f"Not done in {DEVICE_SECONDS} seconds."),
                "failed": ("failed", "Its answer could not be read."),
            }.get(answer, ("unreachable", "No SNMP answer.")), address=address)
            return self._stored(box.device) if box.device is not None else None
        data = answer["data"]
        own = canon_mac(data.get("chassis_mac"))
        macs = {own} | {canon_mac(i.get("mac")) for i in answer["interfaces"]}
        macs = {m for m in macs if _usable_mac(m)}
        name = str(data.get("sys_name") or "").replace("\x00", "").strip()[:255]
        if box.device is not None:
            self._remember(("", box.root.pk), macs, address, answer)
            record_neighbors(DeviceSnmp(tenant=self.tenant, device=box.device), answer)
            self.result(box, "ok", address=address)
            return self._stored(box.device)
        # The same box may answer under two names and two addresses.
        twin = next((self.macs[m] for m in ([own] if own else macs) if m in self.macs), None)
        if twin is not None:
            name = self._name(twin, box)
            self.result(box, "not_followed",
                        f"The same device as {name}." if name else "Read already.")
            return None
        match = self._match(name, own, address)
        known = bool(match.device_id or match.candidates)
        self._remember(("" if known else box.label, box.root.pk), macs, address, answer)
        if known:
            return self._documented(box, match)
        rows = record_followed(box.row, answer, self._read_already)
        self._describe(box.row, name, own, data)
        self.result(box, "ok", f"{len(rows)} neighbours.")
        self.counts["found"] += len(rows)
        return rows

    def _match(self, name, mac, address):
        from monitoring.neighbors import Facts, Matcher

        facts = Facts(name=name, mac=mac or "", addresses=[address])
        return Matcher(self.tenant, [facts]).match(facts)

    def _documented(self, box: Box, match) -> list | None:
        """What was announced as unknown answers as a device Danbyte has."""
        device = self._visible(match.device_id) if match.device_id else None
        if device is None:
            self.result(box, "not_followed", "It answers as a device that is documented already.")
            return None
        if device.pk in self.devices:
            self.result(box, "not_followed", "Read already.", device=device)
            return None
        self.devices.add(device.pk)
        self.result(box, "ok", "It answers as this device.", device=device)
        box.device, box.row = device, None
        return self._stored(device)

    def _remember(self, seen: tuple, macs: set, address: str, answer: dict) -> None:
        self.addresses.setdefault(address, seen)
        for m in macs:
            if not m.startswith(_SHARED_MACS):
                self.macs.setdefault(m, seen)
        for i in answer["interfaces"]:
            for a in i.get("ip_addresses") or []:
                try:
                    addr = ipaddress.ip_address(str(a))
                except ValueError:
                    continue
                if not (addr.is_loopback or addr.is_link_local or addr.is_unspecified):
                    self.addresses.setdefault(str(addr), seen)

    def _read_already(self, facts) -> bool:
        return (bool(facts.mac) and facts.mac in self.macs) or any(
            a in self.addresses for a in facts.addresses)

    @staticmethod
    def _describe(row, name, mac, data) -> None:
        """Fill in what the announcement left blank."""
        from monitoring.models import NetworkNeighbor

        given = {
            "name": name, "mac": mac or "",
            "description": str(data.get("sys_descr") or "").replace("\x00", "")[:512],
        }
        changed = {k: v for k, v in given.items() if v and not getattr(row, k)}
        if changed:
            NetworkNeighbor.objects.filter(pk=row.pk).update(**changed)

    def _visible(self, pk):
        from api.models import Device

        qs = Device.objects.filter(tenant=self.tenant, pk=pk)
        if self.scope is not None:
            qs = qs.filter(pk__in=self.scope)
        return qs.first()

    def onward(self, box: Box, rows: list) -> list[Box]:
        """The boxes to visit next from ``rows``; every other one gets the
        reason it is not."""
        out = []
        per_port: dict = defaultdict(int)
        for row in rows:
            if row.pk in self.decided:
                continue
            self.decided.add(row.pk)
            nxt = Box(root=box.device or box.root, step=box.step + 1, row=row,
                      address=str(row.address or ""))
            if row.matched_device_id:
                if row.matched_device_id in self.devices:
                    continue
                device = self._visible(row.matched_device_id)
                self.devices.add(row.matched_device_id)
                if device is None:
                    self.counts["hidden"] += 1
                elif len(self.devices) <= PASS_MAX:
                    out.append(Box(root=device, step=nxt.step, device=device))
                continue
            status, message = self._why_not(row, nxt)
            if not status and per_port[row.port_key] >= PER_PORT:
                status, message = "not_followed", (
                    f"More than {PER_PORT} switches on this port; the rest are left out.")
            if status:
                self.result(nxt, status, message)
                continue
            per_port[row.port_key] += 1
            out.append(nxt)
        return out

    def _why_not(self, row, box: Box) -> tuple[str, str]:
        """Why the unknown neighbour ``row`` is not read. Sets the address it
        is read on."""
        caps = set(row.capabilities or ())
        if caps & {"telephone", "wlan", "station"} or row.kind in (row.PHONE, row.AP):
            return "not_followed", "A phone, an access point or a station."
        if not caps & {"bridge", "router"}:
            return "not_followed", "It does not say it is a switch or router."
        if row.ignored:
            return "not_followed", "Ignored."
        if row.candidates:
            return "not_followed", "More than one device fits. Choose one under Neighbours."
        if not row.addresses:
            return "no_address", "It announces no management address."
        from monitoring.engines import engine_for_device
        from monitoring.models import MonitoringEngine

        if engine_for_device(box.root).kind == MonitoringEngine.REMOTE:
            return "no_outpost", "Behind an Outpost. Neighbours are followed from the server."
        first = ("", "")
        for a in row.addresses:
            status, message = self.guard.refuse(str(a))
            if not status:
                box.address = str(a)
                return "", ""
            first = first if first[0] else (status, message)
        return first


# ─── starting, running, stopping ─────────────────────────────────────────────


def start_devices(profile, options: dict, user) -> list:
    """The documented devices a run starts from, as ``user`` may see them."""
    from api.models import Device
    from auth_api import rbac

    from .scope import _nets

    tenant = profile.tenant
    qs = Device.objects.filter(tenant=tenant)
    if user is not None and not user.is_superuser:
        # What Poll now asks for: the run reads these over SNMP.
        qs = rbac.restrict_queryset(qs, user, tenant, "device", "change")
    ids = options.get("devices") or []
    if ids:
        return list(qs.filter(pk__in=ids).order_by("name", "pk"))
    nets = _nets(_visible_prefixes(tenant, user).filter(
        pk=options.get("prefix")).values_list("cidr", "vrf_id"))
    out = []
    for d in qs.filter(Q(primary_ip__isnull=False) | Q(oob_ip__isnull=False)).select_related(
            "primary_ip", "oob_ip").order_by("name", "pk"):
        if nets and any(
            ipaddress.ip_address(ip.ip_address) in nets[0][0] and ip.vrf_id == nets[0][1]
            for ip in (d.primary_ip, d.oob_ip) if ip is not None
        ):
            out.append(d)
    return out


def _visible_prefixes(tenant, user):
    from api.models import Prefix
    from auth_api import rbac

    qs = Prefix.objects.filter(tenant=tenant)
    if user is not None and not user.is_superuser:
        qs = rbac.restrict_queryset(qs, user, tenant, "prefix", "view")
    return qs


def start(profile, options: dict, *, user):
    """Queue a follow run. Raises ``runner.RunRefused``."""
    from core.models import Tenant

    from .runner import OPEN, RunRefused, enqueue

    reason = usable(profile)
    if reason:
        raise RunRefused(reason)
    give_up_silent()
    with transaction.atomic():
        # One at a time per tenant, whatever the profile.
        Tenant.objects.select_for_update().filter(pk=profile.tenant_id).first()
        if InventoryRun.objects.filter(
                tenant=profile.tenant, kind=FOLLOW, status__in=OPEN).exists():
            raise RunRefused("Neighbours are being followed already.")
        run = InventoryRun.objects.create(
            tenant=profile.tenant, profile=profile, kind=FOLLOW, trigger="manual",
            options=options, started_by=user, started_by_name=user.get_username()[:150],
            authorisation=profile.authorisation or "",
            authorised_by_name=profile.authorised_by_name or "")
    transaction.on_commit(lambda: enqueue(run, timeout=JOB_TIMEOUT))
    return run


def cancel(run) -> bool:
    """Stop a follow run: at once when queued, before the next device when it
    runs. False when it is over already."""
    from .runner import OPEN

    return bool(InventoryRun.objects.filter(
        pk=run.pk, kind=FOLLOW, status__in=OPEN).update(
        status="cancelled", finished_at=timezone.now(), updated_at=timezone.now()))


def give_up_silent(now=None) -> int:
    """A running follow that stopped saying it is alive: its worker died."""
    now = now or timezone.now()
    return InventoryRun.objects.filter(
        kind=FOLLOW, status="running", updated_at__lt=now - SILENT_AFTER).update(
        status="failed", finished_at=now, errors=[GAVE_UP])


def outcome(counts: dict) -> str:
    """Read everything it could: ok. Some boxes did not answer: partial."""
    failed = sum(counts.get(k, 0) for k in ("unreachable", "timeout", "failed", "limit"))
    if not failed:
        return "ok" if counts.get("ok") else "nothing_read"
    return "partial" if counts.get("ok") else "failed"


def execute(run, profile, *, user, read=None) -> dict:
    """The body of a follow run. Always ends it."""
    walk, status, errors = None, "failed", []
    try:
        walk = Walk(run, profile, user=user, read=read)
        starts = start_devices(profile, run.options, user)
        if len(starts) > STARTS_MAX:
            errors.append(f"Started from the first {STARTS_MAX} of {len(starts)} devices.")
            starts = starts[:STARTS_MAX]
        if starts:
            walk.go(starts)
            status = outcome(walk.counts)
        else:
            status, errors = "nothing_read", ["No device to start from."]
    except _Stopped as stopped:
        errors.append(str(stopped)) if str(stopped) else None
    except Exception:
        log.exception("follow: run %s failed", run.pk)
        errors.append("The run failed. The details are in the server log.")
        raise
    finally:
        counts = dict(walk.counts) if walk is not None else {}
        # Only a run still running: a cancelled one stays cancelled.
        InventoryRun.objects.filter(pk=run.pk, status="running").update(
            status=status, finished_at=timezone.now(), updated_at=timezone.now(),
            counts=counts, errors=errors)
        InventoryRun.objects.filter(pk=run.pk, status="cancelled").update(counts=counts)
    return counts
