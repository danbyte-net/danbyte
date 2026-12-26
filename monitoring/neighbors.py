"""Neighbours read over LLDP and CDP: which device each one is, and the row
that remembers it (#581).

:class:`Matcher` answers "which device is this?" for many neighbours in a few
queries, always over the whole tenant. A caller that shows the answer cuts it
to what the reader may view; "nobody documented it" is only ever said about a
neighbour no device in the tenant fits.
"""
from __future__ import annotations

import ipaddress
import re
from collections import defaultdict
from dataclasses import dataclass, field

from django.core.cache import cache
from django.db import transaction
from django.db.models import CharField, Func, Value
from django.db.models.fields.json import KT
from django.db.models.functions import Lower, Trim
from django.utils import timezone

from api.models import Device, Interface, IPAddress, MACAddress

from .mac_tables import _usable_mac, canon_mac, parse_caps, port_key_of, port_map, stack_of
from .models import DeviceSnmp, NetworkNeighbor, SnmpProfileBinding
from .vc_stack import position_from_name

#: A neighbour a poll didn't list is gone at once when the read was complete.
#: An older Outpost doesn't say, so there it has to be missing this long.
GONE_AFTER = timezone.timedelta(hours=24)

#: How often opening a page looks again at which device each neighbour is.
_REMATCH_EVERY = 30


def _norm(value) -> str:
    return str(value or "").strip().lower()


def _is_address(text: str) -> bool:
    try:
        ipaddress.ip_address(text)
    except ValueError:
        return False
    return True


def short_name(name: str) -> str:
    """``sw1`` for ``sw1.example.com``. An IP address has no short form."""
    name = _norm(name)
    return name if _is_address(name) else name.split(".")[0]


def _notations(mac: str) -> list[str]:
    """The ways a MAC column may hold ``mac``, lower case - so the lookup
    uses the column's index instead of rewriting every row."""
    key = mac.replace(":", "")
    pairs, quads = [key[i:i + 2] for i in range(0, 12, 2)], [key[i:i + 4] for i in range(0, 12, 4)]
    return [":".join(pairs), "-".join(pairs), ".".join(quads), "-".join(quads), key]


@dataclass
class Facts:
    """What a neighbour says about itself, cleaned."""

    name: str = ""
    mac: str = ""
    chassis_id: str = ""
    remote_port: str = ""
    remote_port_id: str = ""
    addresses: list[str] = field(default_factory=list)
    platform: str = ""
    serial: str = ""
    description: str = ""
    capabilities: list[str] = field(default_factory=list)
    protocols: list[str] = field(default_factory=list)

    @classmethod
    def of(cls, row: dict) -> Facts:
        """From a collector's row; an older Outpost's has only the name and port."""
        def text(key, size):
            return str(row.get(key) or "").replace("\x00", "").strip()[:size]

        addresses = []
        found = row.get("mgmt_addresses")
        for value in found if isinstance(found, list) else []:
            value = str(value).strip()
            if _is_address(value):
                value = str(ipaddress.ip_address(value))
                if value not in addresses:
                    addresses.append(value)
        name = text("remote_device", 255)
        if _is_address(name) and str(ipaddress.ip_address(name)) not in addresses:
            addresses.append(str(ipaddress.ip_address(name)))
        mac = canon_mac(row.get("remote_mac"))
        protocols = [p for p in row.get("protocols") or ["lldp"] if p in ("lldp", "cdp")]
        return cls(
            name=name, mac=mac if _usable_mac(mac) else "", chassis_id=text("chassis_id", 255),
            remote_port=text("remote_port", 255), remote_port_id=text("remote_port_id", 255),
            addresses=addresses[:8], platform=text("platform", 255), serial=text("serial", 128),
            description=text("remote_descr", 512),
            capabilities=parse_caps(row.get("remote_caps")), protocols=protocols or ["lldp"],
        )

    @classmethod
    def of_neighbor(cls, n: NetworkNeighbor) -> Facts:
        return cls(name=n.name, mac=n.mac, addresses=list(n.addresses or []),
                   remote_port=n.remote_port, remote_port_id=n.remote_port_id)

    @property
    def key(self) -> str:
        if self.mac:
            return f"mac:{self.mac}"
        if self.chassis_id:
            return f"id:{self.chassis_id.lower()}"[:255]
        if self.name:
            return f"name:{self.name.lower()}"[:255]
        return f"ip:{self.addresses[0]}" if self.addresses else ""


@dataclass(frozen=True)
class Match:
    device_id: object = None
    by: str = ""
    #: More than one device fits.
    candidates: tuple = ()


class Matcher:
    """Which device each of ``facts`` is: by MAC, then management address, then
    name - the exact name first, then with the domain left off on both sides.
    Later evidence only narrows down earlier evidence. Several devices left
    means a person has to say; the members of one stack count as one box."""

    def __init__(self, tenant, facts):
        facts = list(facts)
        self.tenant = tenant
        self._stacks: dict = {}
        self._macs(tenant, {f.mac for f in facts if f.mac})
        self._addresses(tenant, {a for f in facts for a in f.addresses})
        self._names(tenant, {f.name for f in facts if f.name and not _is_address(f.name)})
        self._load_stacks(tenant)

    def _macs(self, tenant, macs):
        self.by_mac: dict = defaultdict(set)
        if not macs:
            return
        wanted = [n for m in macs for n in _notations(m)]
        found = [
            Interface.objects.filter(device__tenant=tenant).exclude(mac_address="")
            .annotate(key=Lower(Trim("mac_address"))).filter(key__in=wanted)
            .values_list("mac_address", "device_id"),
            MACAddress.objects.filter(tenant=tenant, assigned_interface__device__tenant=tenant)
            .exclude(mac_address="")
            .annotate(key=Lower(Trim("mac_address"))).filter(key__in=wanted)
            .values_list("mac_address", "assigned_interface__device_id"),
            # What the device calls itself over LLDP - usually on no port.
            DeviceSnmp.objects.filter(tenant=tenant, device__isnull=False)
            .annotate(key=KT("data__chassis_mac")).filter(key__in=list(macs))
            .values_list("key", "device_id"),
        ]
        for rows in found:
            for mac, device_id in rows:
                self.by_mac[canon_mac(mac)].add(device_id)

    def _addresses(self, tenant, addresses):
        self.by_address: dict = defaultdict(set)
        if not addresses:
            return
        wanted = list(addresses)
        for ip, a, b, c, d in IPAddress.objects.filter(
            tenant=tenant, ip_address__in=wanted
        ).values_list("ip_address", "assigned_device_id", "assigned_interface__device_id",
                      "primary_for", "oob_for"):
            self.by_address[str(ip).split("/")[0]].update(x for x in (a, b, c, d) if x)
        for target, device_id in SnmpProfileBinding.objects.filter(
            tenant=tenant, scope=SnmpProfileBinding.SCOPE_DEVICE, target__in=wanted
        ).values_list("target", "object_id"):
            self.by_address[target].add(device_id)

    def _names(self, tenant, names):
        self.by_name: dict = defaultdict(set)
        self.by_sysname: dict = defaultdict(set)
        self.by_short: dict = defaultdict(set)
        if not names:
            return
        shorts = {short_name(n) for n in names} - {""}

        def first(expr):
            return Func(expr, Value("."), Value(1), function="split_part",
                        output_field=CharField())

        for name, device_id in (
            Device.objects.filter(tenant=tenant).exclude(name="")
            .annotate(short=first(Lower(Trim("name")))).filter(short__in=shorts)
            .order_by().values_list("name", "id")
        ):
            self.by_name[_norm(name)].add(device_id)
            self.by_short[short_name(name)].add((device_id, _norm(name)))
        for name, device_id in (
            DeviceSnmp.objects.filter(tenant=tenant, device__isnull=False)
            .annotate(sysname=KT("data__sys_name"))
            .annotate(short=first(Lower(Trim("sysname")))).filter(short__in=shorts)
            .order_by().values_list("sysname", "device_id")
        ):
            self.by_sysname[_norm(name)].add(device_id)
            self.by_short[short_name(name)].add((device_id, _norm(name)))

    def _load_stacks(self, tenant):
        found = set()
        for table in (self.by_mac, self.by_address, self.by_name, self.by_sysname):
            found.update(*table.values())
        found.update(i for ids in self.by_short.values() for i, _name in ids)
        # Only this tenant's devices: a binding's object id is plain data.
        self._vc = dict(
            Device.objects.filter(tenant=tenant, pk__in=found)
            .values_list("pk", "virtual_chassis_id")
        ) if found else {}

    def _groups(self, ids) -> dict:
        """``{stack or device: {device ids}}`` - a stack counts once."""
        out: dict = defaultdict(set)
        for i in ids:
            if i in self._vc:
                out[self._vc[i] or i].add(i)
        return out

    def match(self, f: Facts) -> Match:
        name = _norm(f.name)
        evidence = [
            (NetworkNeighbor.MAC, self.by_mac.get(f.mac, ()) if f.mac else ()),
            (NetworkNeighbor.ADDRESS,
             set().union(*(self.by_address.get(a, ()) for a in f.addresses))),
        ]
        if name and not _is_address(name):
            # sw1.example.com is sw1, but it is not sw1.example.net.
            short = {i for i, other in self.by_short.get(short_name(name), ())
                     if "." not in name or "." not in other}
            evidence += [
                (NetworkNeighbor.NAME, ids)
                for ids in (self.by_name.get(name, ()), self.by_sysname.get(name, ()), short)
            ]
        pool: dict = {}
        for by, ids in evidence:
            hits = self._groups(ids)
            if pool:
                hits = {k: v | hits[k] for k, v in pool.items() if k in hits}
            if not hits:
                continue
            pool = hits
            if len(pool) == 1:
                (group, members), = pool.items()
                return Match(self._member(group, members, f), by)
        if not pool:
            return Match()
        return Match(candidates=tuple(sorted(str(next(iter(v))) for v in pool.values())))

    def _member(self, group, members, f: Facts):
        """The one device, or the stack member the neighbour's port is on."""
        one = next(iter(members))
        if self._vc.get(one) is None:
            return one
        if group not in self._stacks:
            from .vc_stack import stacks

            rows = stacks({group}, self.tenant.id).get(group) or []
            names = defaultdict(set)
            for device_id, name, snmp_name in Interface.objects.filter(
                device_id__in=[m.id for m in rows]
            ).values_list("device_id", "name", "snmp_name"):
                names[device_id].update({_norm(name), _norm(snmp_name)} - {""})
            self._stacks[group] = (rows, names)
        rows, names = self._stacks[group]
        ports = [_norm(p) for p in (f.remote_port_id, f.remote_port) if p]
        for m in rows:
            if any(p in names[m.id] for p in ports):
                return m.id
        for p in (f.remote_port_id, f.remote_port):
            position = position_from_name(p or "")
            for m in rows:
                if position is not None and m.vc_position == position:
                    return m.id
        return rows[0].id if rows else one


# ─── ports ───────────────────────────────────────────────────────────────────


def _squash(name: str) -> str:
    return re.sub(r"[^a-z0-9/]+", "", (name or "").lower())


def same_port(a: str, b: str) -> bool:
    """Whether two names are one port: ``Port #1`` and ``Port 1``, or a short
    and a long form of the same kind and number, ``Gi1/0/1`` and
    ``GigabitEthernet1/0/1``."""
    a, b = _squash(a), _squash(b)
    if not a or not b or a == b:
        return bool(a) and a == b
    x, y = (re.fullmatch(r"([a-z]{2,})(\d[\d/]*)", n) for n in (a, b))
    return bool(x and y) and x[2] == y[2] and (
        x[1].startswith(y[1]) or y[1].startswith(x[1]))


def find_port(devices, device_id, *names):
    """The interface of ``device_id``, one of ``devices``, that an agent calls
    one of ``names``: the exact name, the SNMP name link, then the looser
    reading of :func:`same_port`. Several loose matches are none."""
    names = [n for n in names if n]
    if not device_id or not names:
        return None
    ports = list(Interface.objects.filter(
        device__in=devices, device_id=device_id).select_related("device"))
    for test in (
        lambda i, n: i.name == n,
        lambda i, n: i.snmp_name and i.snmp_name.lower() == n.lower(),
        lambda i, n: _squash(i.name) == _squash(n) != "",
        lambda i, n: same_port(i.name, n),
    ):
        for n in names:
            hits = [i for i in ports if test(i, n)]
            if len(hits) == 1:
                return hits[0]
            if hits:
                return None
    return None


# ─── recording ───────────────────────────────────────────────────────────────


def record_neighbors(state, result: dict, now=None) -> int:
    """Bring the rows of ``state``'s device in line with one reachable poll.
    Returns how many neighbours are there now."""
    if state.device_id is None:
        return 0  # a virtual machine's vNIC has no port to follow
    now = now or timezone.now()
    owner, members = stack_of(state.device)
    observed = [o for o in result.get("interfaces") or [] if isinstance(o, dict)]
    ports = port_map(owner, members, observed)
    by_name = {}
    for o in observed:
        for n in (o.get("name"), o.get("descr")):
            if n:
                by_name.setdefault(_norm(n), str(o.get("if_index") or "").strip())

    seen: dict[tuple, tuple] = {}
    for row in result.get("neighbors") or []:
        if not isinstance(row, dict):
            continue
        facts = Facts.of(row)
        if not facts.key:
            continue
        local = str(row.get("local_port") or "").strip()[:128]
        index = str(row.get("local_if_index") or "").strip()
        port = ports.get(index) or ports.get(by_name.get(_norm(local), ""))
        key = (port.key if port else port_key_of({"name": local})) or "?"
        seen[(key, facts.key)] = (facts, port, local)

    meta = result.get("neighbors_meta")
    complete = isinstance(meta, dict) and meta.get("complete") is True
    with transaction.atomic():
        rows = _store(state.tenant, owner, seen, complete, now)
    rehome(state.tenant)
    return len(rows)


#: What one box may add to the list while following neighbours: it is
#: whatever answered, and its table is only its word.
MAX_FOLLOWED_ROWS = 512


def record_followed(found_on: NetworkNeighbor, result: dict, skip, now=None) -> list:
    """The rows for what the unknown box ``found_on`` reports, read while
    following neighbours. Those that are a documented device, or for which
    ``skip(facts)`` says so (a box the run has read already: the same link
    seen from its other end), are left out."""
    now = now or timezone.now()
    read = [Facts.of(r) for r in result.get("neighbors") or [] if isinstance(r, dict)]
    matcher = Matcher(found_on.tenant, read)
    seen: dict[tuple, tuple] = {}
    for row in result.get("neighbors") or []:
        if not isinstance(row, dict) or len(seen) >= MAX_FOLLOWED_ROWS:
            continue
        facts = Facts.of(row)
        if not facts.key or skip(facts) or matcher.match(facts).device_id:
            continue
        local = str(row.get("local_port") or "").strip()[:100]
        key = f"{found_on.pk.hex[:12]}/{port_key_of({'name': local}) or '?'}"
        seen[(key, facts.key)] = (facts, None, local)
    meta = result.get("neighbors_meta")
    complete = isinstance(meta, dict) and meta.get("complete") is True
    with transaction.atomic():
        return _store(found_on.tenant, found_on.polled_device, seen, complete, now,
                      seen_by=found_on)


def rehome(tenant) -> int:
    """A box found by following is a device now: what it reported belongs to
    that device, on its own ports."""
    rows = list(NetworkNeighbor.objects.filter(
        tenant=tenant, seen_by__matched_device__isnull=False
    ).select_related("seen_by__matched_device")[:5000])
    for r in rows:
        device = r.seen_by.matched_device
        owner = stack_of(device)[0]
        key = r.port_key.split("/", 1)[-1]
        if NetworkNeighbor.objects.filter(
            polled_device=owner, port_key=key, remote_key=r.remote_key
        ).exists():
            r.delete()  # its own poll has reported it since
            continue
        port = find_port(Device.objects.filter(pk=device.pk), device.pk, r.port_name)
        NetworkNeighbor.objects.filter(pk=r.pk).update(
            seen_by=None, polled_device=owner, device=device, interface=port, port_key=key)
    return len(rows)


def _store(tenant, owner, seen, complete, now, seen_by=None) -> list:
    """The rows of what ``owner`` reports, or of what the unknown box
    ``seen_by`` does."""
    from .mac_tables import _advisory_lock, _lock_key

    # A stack's members may be polled at the same moment by an Outpost.
    _advisory_lock(_lock_key("neighbors", owner.pk))
    rows = list(NetworkNeighbor.objects.filter(polled_device=owner, seen_by=seen_by))
    by_key = {(r.port_key, r.remote_key): r for r in rows}
    by_port: dict = defaultdict(list)
    for r in rows:
        by_port[r.port_key].append(r)
    matcher = Matcher(tenant, [s[0] for s in seen.values()])
    fresh, changed, kept = [], [], set()
    for (port_key, remote_key), (facts, port, local) in seen.items():
        row = by_key.get((port_key, remote_key)) or _same_box(
            by_port[port_key], facts, {k[1] for k in seen if k[0] == port_key})
        if row is None or row.pk in kept:
            row = NetworkNeighbor(
                tenant=tenant, polled_device=owner, seen_by=seen_by, first_seen=now)
            fresh.append(row)
        else:
            changed.append(row)
        kept.add(row.pk)
        row.port_key, row.remote_key = port_key, remote_key
        row.device_id = port.member_id if port else (
            seen_by.device_id if seen_by is not None else owner.pk)
        row.interface_id = port.interface_id if port else None
        row.port_name = (port.name if port else "") or local
        for f in ("name", "mac", "chassis_id", "remote_port", "remote_port_id", "addresses",
                  "platform", "serial", "description", "capabilities", "protocols"):
            setattr(row, f, getattr(facts, f))
        row.address = facts.addresses[0] if facts.addresses else None
        row.kind = kind_of(facts.capabilities, facts.platform, facts.description)
        row.last_seen, row.gone_at = now, None
        _apply(row, matcher.match(facts))
    if fresh:
        # Ignoring a phone holds when it is plugged in elsewhere.
        ignored = dict(
            NetworkNeighbor.objects.filter(
                tenant=tenant, ignored=True, remote_key__in={r.remote_key for r in fresh}
            ).values_list("remote_key", "ignored_by_id")
        )
        for r in fresh:
            if r.remote_key in ignored:
                r.ignored, r.ignored_by_id = True, ignored[r.remote_key]
        NetworkNeighbor.objects.bulk_create(fresh, batch_size=1000)
    if changed:
        NetworkNeighbor.objects.bulk_update(changed, _WRITTEN, batch_size=500)
    left = [
        r.pk for r in rows if r.pk not in kept and r.gone_at is None
        and (complete or r.last_seen < now - GONE_AFTER)
    ]
    while left:
        NetworkNeighbor.objects.filter(pk__in=left).update(gone_at=now)
        # What was only known through a box that is gone goes with it.
        left = list(NetworkNeighbor.objects.filter(
            seen_by__in=left, gone_at__isnull=True).values_list("pk", flat=True))
    if owner.virtual_chassis_id and seen_by is None:
        # What a member reported before the stack had this owner.
        NetworkNeighbor.objects.filter(
            polled_device__virtual_chassis_id=owner.virtual_chassis_id, gone_at__isnull=True,
        ).exclude(polled_device=owner).update(gone_at=now)
    return [*changed, *fresh]


_WRITTEN = [
    "port_key", "remote_key", "device", "interface", "port_name", "name", "mac", "chassis_id",
    "remote_port", "remote_port_id", "address", "addresses", "platform", "serial", "description",
    "capabilities", "protocols", "kind", "last_seen", "gone_at", "matched_device", "matched_by",
    "candidates",
]


def _same_box(rows, facts: Facts, reported: set):
    """The row this neighbour had before it said more about itself: an older
    poll knew the name, this one the MAC too."""
    for r in rows:
        if r.remote_key in reported:
            continue
        if facts.mac and r.mac:
            if facts.mac == r.mac:
                return r
            continue
        if facts.name and short_name(facts.name) == short_name(r.name):
            return r
        if facts.addresses and r.address and str(r.address) in facts.addresses:
            return r
    return None


def _apply(row, match: Match) -> bool:
    """Put a match on a row; a device chosen by hand stays. True when changed."""
    if row.matched_by == NetworkNeighbor.USER and row.matched_device_id:
        return False
    new = (match.device_id, match.by, list(match.candidates))
    old = (row.matched_device_id, row.matched_by, row.candidates)
    row.matched_device_id, row.matched_by, row.candidates = new
    return new != old


def rematch(tenant, rows=None) -> int:
    """Look again at which device each present neighbour is. Without ``rows``
    every one of the tenant's."""
    if rows is None:
        rows = NetworkNeighbor.objects.filter(tenant=tenant, gone_at__isnull=True)
    rows = list(rows.only(
        "id", "name", "mac", "addresses", "remote_port", "remote_port_id",
        "matched_device", "matched_by", "candidates",
    ))
    if not rows:
        return 0
    facts = [Facts.of_neighbor(r) for r in rows]
    matcher = Matcher(tenant, facts)
    changed = [r for r, f in zip(rows, facts, strict=True) if _apply(r, matcher.match(f))]
    if changed:
        NetworkNeighbor.objects.bulk_update(
            changed, ["matched_device", "matched_by", "candidates"], batch_size=500)
        rehome(tenant)
    return len(changed)


def describe(state, user) -> list[dict]:
    """``state``'s neighbour rows with ``state`` (unknown, ambiguous, known,
    hidden), ``matched_device``, and the ``neighbor_id`` of the row that
    remembers it. A hidden one keeps its port and nothing else."""
    from .mac_location import viewable_devices

    raw = [n for n in state.neighbors or [] if isinstance(n, dict)]
    if not raw:
        return []
    tenant = state.tenant
    facts = [Facts.of(n) for n in raw]
    matcher = Matcher(tenant, facts)
    kept: dict = {}
    if state.device_id:
        for r in NetworkNeighbor.objects.filter(
            tenant=tenant, polled_device=stack_of(state.device)[0], seen_by__isnull=True
        ).only("id", "remote_key", "port_name", "matched_device", "matched_by", "ignored"):
            kept[(r.remote_key, _norm(r.port_name))] = r
            kept.setdefault((r.remote_key, None), r)
    found = []
    for n, f in zip(raw, facts, strict=True):
        row = kept.get((f.key, _norm(n.get("local_port")))) or kept.get((f.key, None))
        by_hand = row and row.matched_by == NetworkNeighbor.USER and row.matched_device_id
        found.append((n, f, row, Match(by_hand) if by_hand else matcher.match(f)))
    ids = {str(m.device_id) for *_, m in found if m.device_id}
    for *_, m in found:
        ids.update(m.candidates)
    qs = Device.objects.filter(tenant=tenant, pk__in=ids)
    scope = viewable_devices(tenant, user)
    if scope is not None:
        qs = qs.filter(pk__in=scope)
    names = {str(pk): name for pk, name in qs.values_list("pk", "name")}
    out = []
    for n, f, row, m in found:
        one = str(m.device_id) if m.device_id else None
        if (one and one not in names) or (
                not one and m.candidates and not any(c in names for c in m.candidates)):
            out.append({"local_port": n.get("local_port", ""), "remote_device": "",
                        "remote_port": "", "state": "hidden", "matched_device": None,
                        "neighbor_id": None})
            continue
        out.append({
            **n,
            "remote_device": f.name or (f.addresses or [""])[0] or f.mac or f.chassis_id,
            "state": "known" if one else "ambiguous" if m.candidates else "unknown",
            "matched_device": {"id": one, "name": names[one]} if one else None,
            "neighbor_id": str(row.pk) if row else None,
        })
    return out


HIDDEN = "A device you can't view"


def hidden_names(tenant, user, names) -> set[str]:
    """Those of ``names``, neighbours a switch reported, that are a device
    ``user`` may not view: by the row a poll kept, and by the name itself."""
    from .mac_location import viewable_devices

    names = {n for n in names if n}
    scope = viewable_devices(tenant, user)
    if scope is None or not names:
        return set()
    out = set(
        NetworkNeighbor.objects.filter(
            tenant=tenant, name__in=names, matched_device__isnull=False
        ).exclude(matched_device_id__in=scope).values_list("name", flat=True)
    )
    facts = {n: Facts(name=n) for n in names - out}
    matcher = Matcher(tenant, facts.values())
    found = {n: matcher.match(f) for n, f in facts.items()}
    ids = {i for m in found.values() for i in (m.candidates or (m.device_id,)) if i}
    seen = {str(pk) for pk in Device.objects.filter(
        tenant=tenant, pk__in=ids).filter(pk__in=scope).values_list("pk", flat=True)}
    for n, m in found.items():
        fits = {str(i) for i in (m.candidates or (m.device_id,)) if i}
        if fits and not fits & seen:
            out.add(n)
    return out


def hide_reasons(tenant, user, uplinks) -> None:
    """Take the names of devices ``user`` may not view out of uplink payloads
    (``{reasons: [{code: "lldp", neighbor}]}``), in place."""
    reasons = [r for u in uplinks for r in u["reasons"] if r.get("code") == "lldp"]
    hidden = hidden_names(tenant, user, {r.get("neighbor") for r in reasons})
    for r in reasons:
        if r.get("neighbor") in hidden:
            r.update(text=HIDDEN, neighbor="")


def keep_fresh(tenant) -> None:
    """:func:`rematch` for a page about to be read, at most twice a minute: a
    device added or renamed since the last poll must not still read as unknown."""
    if cache.add(f"neighbors:rematch:{tenant.pk}", 1, _REMATCH_EVERY):
        rematch(tenant)


# ─── what kind of box it is ──────────────────────────────────────────────────

_AP = re.compile(r"\b(AIR-|C91\d\d|CW91|access point|UniFi AP|aruba ap|AP-\d)", re.I)
PHONE, WLAN, SWITCH, OTHER = (
    NetworkNeighbor.PHONE, NetworkNeighbor.AP, NetworkNeighbor.SWITCH, NetworkNeighbor.OTHER)


def kind_of(capabilities, platform="", description="") -> str:
    """Phone, access point, switch or other, from what it says it can do."""
    caps = set(capabilities or ())
    if "telephone" in caps:
        return PHONE
    if "wlan" in caps or _AP.search(platform or "") or _AP.search(description or ""):
        return WLAN
    return SWITCH if caps & {"bridge", "router"} else OTHER
