"""Checks on how things are connected (#580): ``uplinks``, ``power_feeds``
and ``single_point``.

Each judges an object as *failed*, *passed* or *unknown* - unknown when what
is documented is not enough to say, which is never read as either of the
others. :func:`compute` loads the tenant's cabling once as plain columns, a
fixed number of queries however many devices there are, and judges every rule
over it. ``compliance.runs`` stores what it returns; a preview calls it
directly.

**Uplinks.** Cables have no direction, so an uplink is a far end with one of
the rule's device roles. Far ends are read through patch panels by the
topology map's own walk (``topology_views._collapse``). Several cables to one
device are one uplink, and so are cables to several members of one stack unless
the rule counts members. A stack is judged as one device, on its master.

A cable that ends at an open panel port may lead to another uplink, so a
device with too few is unknown then - but only where that port could be an
uplink: every desk port patched to an undocumented wall outlet would otherwise
make each access switch unknown. A port set to *Always* uplink counts, one set
to *Never* does not, and otherwise a port counts unless it is of the kind most
of the device's ports are.

**Power on two feeds.** Each power supply is followed over its cable to a feed,
through PDUs from outlet to inlet. Two feeds pass, unless both are recorded as
the same side.

**Single point of failure.** A site fails when the loss of one device takes
down everything there that has dependencies recorded, apart from what that
device itself depends on.
"""
from __future__ import annotations

import hashlib
import json
from collections import Counter, defaultdict

from django.db.models import Count, Q

from .models import CONNECTION_OBJECT_TYPE

FAILED, UNKNOWN, PASSED = "failed", "unknown", "passed"

#: Devices one result names.
MAX_NAMED = 10
#: The share of a site's devices that need dependencies recorded before the
#: site can be judged.
MIN_COVERAGE = 0.5

_PANEL_ENDS = ("front_port", "rear_port")


def spec_of(rule) -> str:
    """A hash of everything about ``rule`` its results depend on: stored
    results of another one are out of date."""
    body = [rule.check_type, rule.types, rule.scope, rule.min_count,
            sorted(rule.uplink_roles or []), rule.count_members]
    return hashlib.sha256(json.dumps(body, sort_keys=True, default=str).encode()).hexdigest()[:16]


def _laid(path: str = "") -> Q:
    """Cables that are there: not planned, and not marked as unplugged."""
    return Q(**{f"{path}status__isnull": True}) | ~(
        Q(**{f"{path}status__is_planned": True})
        | Q(**{f"{path}status__slug__in": ("planned", "not_connected", "not-connected")})
    )


# ─── the cabling, as plain columns ───────────────────────────────────────────


class _Dev:
    __slots__ = ("id", "name")

    def __init__(self, pk):
        self.id = pk
        self.name = ""


class _Port:
    """A cabled port as the topology walk reads one."""

    __slots__ = ("id", "device", "is_splitter", "rear_port", "start", "positions",
                 "type", "uplink")

    def __init__(self, pk, device, *, is_splitter=False, rear_port=None, start=1,
                 positions=1, type="", uplink=None):
        self.id = pk
        self.device = device
        self.is_splitter = is_splitter
        self.rear_port = rear_port
        self.start = start
        self.positions = positions
        self.type = type
        #: True - always an uplink; False - never; None - not said.
        self.uplink = uplink


#: Patch panels one cable run is followed through when only part of the
#: cabling is read.
MAX_HOPS = 12


def _cables_from(tenant, devices, ports) -> set:
    """The ids of the cables on ``devices``' interfaces and on ``ports``
    (``{"interface": ids, "front_port": ids, "rear_port": ids}``), and of
    those behind the patch panels they lead to: a few queries per panel
    crossed, whatever else the tenant has cabled."""
    from api.models import CableTermination, FrontPort

    terms = CableTermination.objects.filter(cable__tenant=tenant)
    kinds = ("interface", "front_port", "rear_port")
    start = Q(interface__device_id__in=devices)
    for kind in kinds:
        start |= Q(**{f"{kind}_id__in": ports.get(kind) or ()})
    cables = set(terms.filter(start).values_list("cable_id", flat=True))
    rears = set(ports.get("rear_port") or ()) | set(FrontPort.objects.filter(
        pk__in=ports.get("front_port") or ()).values_list("rear_port_id", flat=True))
    found: set = set()
    seen: set = set()
    for _hop in range(MAX_HOPS):
        found |= cables
        rears |= {front_rear or rear for front_rear, rear in terms.filter(
            Q(front_port__isnull=False) | Q(rear_port__isnull=False), cable_id__in=cables,
        ).values_list("front_port__rear_port_id", "rear_port_id")}
        fresh = rears - seen
        if not fresh:
            break
        seen |= fresh
        # Both sides of each panel port: its rear, and the fronts on it.
        cables = set(terms.filter(
            Q(rear_port_id__in=fresh) | Q(front_port__rear_port_id__in=fresh)
        ).values_list("cable_id", flat=True)) - found
    return found


class Network:
    """Which device each cabled interface leads to: in the whole tenant, or
    just around some ``devices`` and ``ports``, complete for those."""

    def __init__(self, tenant, devices=None, ports=None):
        #: device id → [(far device id, port)], a panel end left out.
        self.ends: dict = defaultdict(list)
        #: device id → ports whose cable was not followed to a device.
        self.open: dict = defaultdict(list)
        self._load(tenant, devices, ports)

    def _load(self, tenant, devices, ports):
        from api.models import CableTermination, FrontPort
        from api.topology_views import _collapse

        devs: dict = {}
        rears: dict = {}
        fronts: dict = {}

        def dev(pk):
            return devs.get(pk) or devs.setdefault(pk, _Dev(pk))

        def rear(pk, device_id, splitter):
            return rears.get(pk) or rears.setdefault(
                pk, _Port(pk, dev(device_id), is_splitter=splitter))

        def front(pk, device_id, rear_port, start, positions):
            return fronts.get(pk) or fronts.setdefault(pk, _Port(
                pk, dev(device_id), rear_port=rear_port, start=start,
                positions=positions or 1))

        cabled: dict = {}
        by_cable: dict = defaultdict(lambda: ([], []))
        rows = CableTermination.objects.filter(
            Q(interface__isnull=False) | Q(front_port__isnull=False)
            | Q(rear_port__isnull=False),
            _laid("cable__"), cable__tenant=tenant,
        )
        if devices is not None or ports is not None:
            rows = rows.filter(cable__in=_cables_from(tenant, devices or (), ports or {}))
        rows = rows.order_by("cable_id", "end", "created_at", "id").values_list(
            "cable_id", "end",
            "interface_id", "interface__device_id", "interface__type",
            "interface__is_uplink", "interface__never_uplink",
            "front_port_id", "front_port__device_id", "front_port__rear_port_position",
            "front_port__positions", "front_port__rear_port_id",
            "front_port__rear_port__device_id", "front_port__rear_port__is_splitter",
            "rear_port_id", "rear_port__device_id", "rear_port__is_splitter",
        )
        for (cable, end, if_id, if_dev, if_type, always, never, fp_id, fp_dev, start, npos,
             fr_id, fr_dev, fr_split, rp_id, rp_dev, rp_split) in rows.iterator(chunk_size=5000):
            if if_id is not None:
                port = _Port(if_id, dev(if_dev), type=if_type,
                             uplink=True if always else False if never else None)
                cabled[if_id] = port
                point = ("interface", port)
            elif fp_id is not None:
                point = ("front_port",
                         front(fp_id, fp_dev, rear(fr_id, fr_dev, fr_split), start, npos))
            else:
                point = ("rear_port", rear(rp_id, rp_dev, rp_split))
            by_cable[cable][0 if end == "A" else 1].append(point)

        links = [
            (cable, pa.device, pa, ka, pb.device, pb, kb)
            for cable, (a_ends, b_ends) in by_cable.items()
            for ka, pa in a_ends for kb, pb in b_ends
            if pa.device.id != pb.device.id
        ]

        # The front ports a walk out of a rear port can come to.
        behind: dict = defaultdict(list)
        crossed = {pk for pk, p in rears.items() if not p.is_splitter}
        if crossed:
            on = (Q(device__tenant=tenant) if devices is None and ports is None
                  else Q(rear_port_id__in=crossed))
            for pk, d, r, start, npos in FrontPort.objects.filter(on).order_by("-rear_port_position").values_list(
                "id", "device_id", "rear_port_id", "rear_port_position", "positions"
            ).iterator(chunk_size=5000):
                if r in crossed:
                    behind[r].append(front(pk, d, rears[r], start, npos))

        def strand_of(port, kind, position=1):
            # As cable_points.strands_of maps them.
            if kind == "front_port":
                return ("rear_port", port.rear_port, port.start + position - 1)
            if kind == "rear_port":
                for fp in behind.get(port.id, ()):
                    if fp.start <= position:
                        if fp.start + fp.positions - 1 >= position:
                            return ("front_port", fp, position - fp.start + 1)
                        return None
            return None

        followed = set()
        out, _panels = _collapse(links, strand_of=strand_of)
        for _cable, da, pa, ka, db, pb, kb, _vias in out:
            for far, port, kind, far_kind in ((db, pa, ka, kb), (da, pb, kb, ka)):
                if kind == "interface" and far_kind not in _PANEL_ENDS:
                    self.ends[port.device.id].append((far.id, port))
                    followed.add(port.id)
        circuits = set(CableTermination.objects.filter(
            cable__tenant=tenant,
            **({"interface__isnull": False} if devices is None and ports is None
               else {"interface_id__in": list(cabled)}),
            cable__terminations__circuit_termination__isnull=False,
        ).values_list("interface_id", flat=True))
        for pk, port in cabled.items():
            # A circuit is a known far end, just no device.
            if pk not in followed and pk not in circuits:
                self.open[port.device.id].append(port)
        self.cabled = {p.device.id for p in cabled.values()}


def _powered_through(tenant, devices: set) -> set:
    """``devices`` and the PDUs they are plugged into, up to the feeds."""
    from api.models import CableTermination

    terms = CableTermination.objects.filter(cable__tenant=tenant)
    found, new = set(), set(devices)
    for _hop in range(MAX_HOPS):
        found |= new
        new = set(terms.filter(power_outlet__isnull=False, cable__in=terms.filter(
            power_port__device_id__in=new).values("cable")
        ).values_list("power_outlet__device_id", flat=True)) - found
        if not new:
            break
    return found


def powered_by(tenant, devices: set) -> set:
    """``devices`` and everything plugged into their outlets, on down."""
    from api.models import CableTermination

    terms = CableTermination.objects.filter(cable__tenant=tenant)
    found, new = set(), set(devices)
    for _hop in range(MAX_HOPS):
        found |= new
        new = set(terms.filter(power_port__isnull=False, cable__in=terms.filter(
            power_outlet__device_id__in=new).values("cable")
        ).values_list("power_port__device_id", flat=True)) - found
        if not new:
            break
    return found


class Power:
    """The feeds each device's power supplies lead to: all of the tenant's
    devices, or only ``devices`` with what they are plugged into."""

    def __init__(self, tenant, devices=None):
        from api.models import CableTermination, PowerFeed, PowerOutlet, PowerPort

        self.sides = dict(PowerFeed.objects.filter(tenant=tenant).values_list("id", "side"))
        if devices is not None:
            devices = _powered_through(tenant, set(devices))
        #: device id → [(power port id, name)]
        self.supplies: dict = defaultdict(list)
        ports = PowerPort.objects.filter(
            **({"device__tenant": tenant} if devices is None else {"device_id__in": devices})
        ).order_by().values_list(
            "id", "device_id", "name")
        for pk, device, name in ports.iterator(chunk_size=5000):
            self.supplies[device].append((pk, name))
        far: dict = defaultdict(lambda: ([], []))
        for cable, end, port, outlet, feed in CableTermination.objects.filter(
            Q(power_port__isnull=False) | Q(power_outlet__isnull=False)
            | Q(power_feed__isnull=False),
            _laid("cable__"),
            *(() if devices is None else (Q(cable__in=CableTermination.objects.filter(
                power_port__device_id__in=devices).values("cable")),)),
            cable__tenant=tenant,
        ).order_by("cable_id", "id").values_list(
            "cable_id", "end", "power_port_id", "power_outlet_id", "power_feed_id"
        ).iterator(chunk_size=5000):
            point = (("port", port) if port else ("outlet", outlet) if outlet
                     else ("feed", feed))
            far[cable][0 if end == "A" else 1].append(point)
        #: power port id → what its cable's other end is.
        self._up: dict = {}
        for a_ends, b_ends in far.values():
            for near, other in ((a_ends, b_ends), (b_ends, a_ends)):
                for kind, pk in near:
                    if kind == "port":
                        self._up[pk] = next((p for p in other if p[0] != "port"), None)
        outlets = {pk for p in self._up.values() if p and p[0] == "outlet" for pk in (p[1],)}
        #: outlet id → the inlet that feeds it. An outlet that names none is
        #: fed by its device's only inlet, when there is one.
        self._inlet = {}
        for pk, port, device in PowerOutlet.objects.filter(
            **({"device__tenant": tenant} if devices is None else {"pk__in": outlets})
        ).values_list("id", "power_port_id", "device_id").iterator(chunk_size=5000):
            if pk in outlets:
                inlets = self.supplies.get(device, ())
                self._inlet[pk] = port or (inlets[0][0] if len(inlets) == 1 else None)

    def feed_of(self, port):
        """The feed a power port leads to, or None where the path breaks."""
        seen = set()
        while port is not None and port not in seen:
            seen.add(port)
            up = self._up.get(port)
            if up is None:
                return None
            if up[0] == "feed":
                return up[1]
            port = self._inlet.get(up[1])
        return None


# ─── the checks ──────────────────────────────────────────────────────────────


class _Context:
    """What the rules of one run share, each loaded once when first needed."""

    def __init__(self, tenant):
        self.tenant = tenant
        self._memo: dict = {}

    def _get(self, key, load):
        if key not in self._memo:
            self._memo[key] = load()
        return self._memo[key]

    @property
    def network(self) -> Network:
        return self._get("network", lambda: Network(self.tenant))

    @property
    def power(self) -> Power:
        return self._get("power", lambda: Power(self.tenant))

    @property
    def devices(self) -> dict:
        """``{device id: (role id, stack id, position)}``."""
        from api.models import Device

        return self._get("devices", lambda: {
            pk: (role, stack, position) for pk, role, stack, position in
            Device.objects.filter(tenant=self.tenant).order_by().values_list(
                "id", "role_id", "virtual_chassis_id", "vc_position")
        })

    @property
    def graph(self):
        """The dependency graph."""
        from api.dependencies import load_graph

        return self._get("graph", lambda: load_graph(self.tenant.pk))

    @property
    def stacks(self) -> dict:
        """``{stack id: (master id, [member ids, lowest position first])}``."""
        def load():
            from api.models import VirtualChassis

            members = defaultdict(list)
            for pk, (_role, stack, position) in self.devices.items():
                if stack is not None:
                    members[stack].append((position is None, position or 0, str(pk), pk))
            return {
                pk: (master, [m[3] for m in sorted(members.get(pk, ()))])
                for pk, master in VirtualChassis.objects.filter(
                    tenant=self.tenant).values_list("id", "master_id")
            }
        return self._get("stacks", load)

    def lead(self, stack, among=None):
        """The device that stands for a stack: its master, else its lowest
        member - of those in ``among`` when given."""
        master, members = self.stacks.get(stack, (None, []))
        order = [master, *members] if master is not None else members
        return next((d for d in order if among is None or d in among), None)


def _usual_types(device_ids) -> dict:
    """``{device id: the type most of its ports have}`` - None when all have
    one type, since then nothing tells its uplinks from the rest."""
    from api.models import Interface

    kinds: dict = defaultdict(Counter)
    for device, kind, n in Interface.objects.filter(device_id__in=device_ids).exclude(
        type__in=("", "lag", "virtual", "bridge")
    ).order_by().values_list("device_id", "type").annotate(n=Count("id")):
        kinds[device][kind] += n
    return {
        d: None if len(c) < 2 else c.most_common(1)[0][0] for d, c in kinds.items()
    }


def _uplinks(ctx: _Context, rule, judged: set) -> dict:
    net, need = ctx.network, rule.min_count or 2
    roles = {str(r) for r in rule.uplink_roles or ()}
    out, short = {}, {}
    for pk in judged:
        role_stack = ctx.devices.get(pk)
        if role_stack is None:
            continue
        stack = None if rule.count_members else role_stack[1]
        if stack is not None and ctx.lead(stack, judged) != pk:
            continue  # judged with its stack, on the lead
        members = ctx.stacks[stack][1] if stack is not None else [pk]
        up, links = {}, 0
        for member in members:
            for far, _port in net.ends.get(member, ()):
                role, far_stack, _pos = ctx.devices.get(far, (None, None, None))
                if str(role) not in roles or (stack is not None and far_stack == stack):
                    continue
                links += 1
                if far_stack is not None and not rule.count_members:
                    up.setdefault(far_stack, ctx.lead(far_stack))
                else:
                    up.setdefault(far, far)
        facts = {"need": need, "have": len(up), "links": links,
                 "up": sorted(str(d) for d in up.values())[:MAX_NAMED]}
        if len(up) >= need:
            out[pk] = (PASSED, facts)
        elif not any(m in net.cabled for m in members):
            out[pk] = (UNKNOWN, {**facts, "why": "no_cables"})
        else:
            ports = [p for m in members for p in net.open.get(m, ()) if p.uplink is not False]
            out[pk] = (FAILED, facts)
            if ports:
                short[pk] = ports
    usual = _usual_types({p.device.id for ports in short.values() for p in ports}) \
        if short else {}
    for pk, ports in short.items():
        n = sum(1 for p in ports
                if p.uplink or not p.type or p.type != usual.get(p.device.id))
        if n:
            out[pk] = (UNKNOWN, {**out[pk][1], "why": "open", "open": n})
    return out


def _power_feeds(ctx: _Context, rule, judged: set) -> dict:
    power = ctx.power
    out = {}
    for pk in judged:
        supplies = power.supplies.get(pk, ())
        if not supplies:
            out[pk] = (UNKNOWN, {"why": "no_supplies"})
            continue
        feeds, broken = set(), []
        for port, name in supplies:
            feed = power.feed_of(port)
            if feed is None:
                broken.append(name)
            else:
                feeds.add(feed)
        sides = {power.sides.get(f, "") for f in feeds}
        facts = {"supplies": len(supplies), "feeds": sorted(map(str, feeds))[:MAX_NAMED],
                 "have": len(feeds)}
        same = len(feeds) > 1 and len(sides) == 1 and "" not in sides
        if same:
            facts["side"] = next(iter(sides))
        if len(feeds) > 1 and not same:
            out[pk] = (PASSED, facts)
        elif broken and len(supplies) > 1:
            out[pk] = (UNKNOWN, {**facts, "why": "broken", "broken": sorted(broken)[:MAX_NAMED]})
        else:
            out[pk] = (FAILED, facts)
    return out


def _single_point(ctx: _Context, rule, judged: set) -> dict:
    from api.arrival import installed_q
    from api.dependencies import OUTAGE, ancestors, walk
    from api.models import Device

    from .fields import _passive_devices

    graph = ctx.graph
    at: dict = defaultdict(list)
    for pk, site in Device.objects.filter(
        installed_q(), tenant=ctx.tenant, site_id__in=judged
    ).exclude(pk__in=_passive_devices().values("pk")).order_by("name").values_list("id", "site_id"):
        at[site].append(str(pk))
    down: dict = {}
    over: dict = {}

    def falls(root) -> set:
        """What goes down with ``root``."""
        if root not in down:
            down[root] = {
                d for d, level in walk(graph, {root}).levels.items() if level == OUTAGE
            } | {root}
        return down[root]

    def upstream(root):
        if root not in over:
            over[root] = ancestors(graph, {root})
        return over[root]

    out = {}
    for site in judged:
        devices = at.get(site, ())
        known = [d for d in devices if graph.up.get(d) or graph.down.get(d)]
        facts = {"known": len(known), "of": len(devices)}
        if not known or len(known) < MIN_COVERAGE * len(devices):
            out[site] = (UNKNOWN, facts)
            continue
        # Whatever takes them all down takes this one, on which nothing
        # depends, down too. Nearest first.
        leaves = [d for d in known if not graph.down.get(d)] or known
        above = min((ancestors(graph, {d}) for d in leaves), key=len)
        by = []
        for root in sorted(above, key=lambda d: (above[d], d)):
            fallen = falls(root)
            if len(fallen.intersection(known) - {root}) >= 2 and all(
                d in fallen or d in upstream(root) for d in known
            ):
                by.append(root)
        out[site] = (FAILED, {**facts, "by": by[:MAX_NAMED]}) if by else (PASSED, facts)
    return out


_CHECKS = {"uplinks": _uplinks, "power_feeds": _power_feeds, "single_point": _single_point}


def compute(tenant, plan, rules, base_of, ctx: _Context | None = None, beat=None):
    """``{rule id: {object id: (state, facts)}}`` for connection ``rules``,
    over the rows of ``base_of(object type)`` in each rule's scope. The
    cabling itself is read whole: a device's far end counts whoever asks.
    ``beat`` is called between rules."""
    ctx = ctx or _Context(tenant)
    out = {}
    for rule in rules:
        object_type = CONNECTION_OBJECT_TYPE[rule.check_type]
        qs = base_of(object_type)
        scope_q = plan.scope_q(rule, object_type)
        if scope_q is not None:
            qs = qs.filter(scope_q)
        judged = set(qs.order_by().values_list("pk", flat=True))
        out[rule.id] = _CHECKS[rule.check_type](ctx, rule, judged) if judged else {}
        if beat is not None:
            beat()
    return out


# ─── a result in words ───────────────────────────────────────────────────────

RESTRICTED = "(restricted)"


def _n(count: int, one: str, many: str | None = None) -> str:
    return f"{count:,} {one if count == 1 else many or one + 's'}"


class Namer:
    """Names the devices and feeds a page of results mentions, one query per
    type. ``scope(object type, queryset)`` is what the reader may view (None =
    all of it); anything else reads ``(restricted)``. ``also`` names objects
    that are not live, by id."""

    def __init__(self, tenant, results, scope=None, also=None):
        from api.models import Device, PowerFeed

        devices, feeds = set(), set()
        for facts in results:
            devices.update(facts.get("up") or ())
            devices.update(facts.get("by") or ())
            feeds.update(facts.get("feeds") or ())
        self.names: dict = dict(also or {})
        for model, slug, ids in ((Device, "device", devices), (PowerFeed, "powerfeed", feeds)):
            if not ids:
                continue
            qs = model.objects.filter(tenant=tenant, pk__in=ids)
            if scope is not None:
                viewable = scope(slug, qs)
                qs = qs if viewable is None else viewable
            self.names.update((str(pk), name) for pk, name in qs.values_list("id", "name"))

    def of(self, ids, total: int | None = None) -> str:
        """``sw-1, sw-2 and 3 more``; the restricted ones last, once."""
        shown = sorted(self.names[i] for i in ids if i in self.names)
        hidden = len(ids) - len(shown)
        if hidden:
            shown.append(RESTRICTED if hidden == 1 else f"{hidden} {RESTRICTED}")
        more = (total or len(ids)) - len(ids)
        return ", ".join(shown) + (f" and {more} more" if more > 0 else "")


def sentence(check_type: str, state: str, facts: dict, namer: Namer) -> str:
    if check_type == "uplinks":
        return _uplink_sentence(state, facts, namer)
    if check_type == "power_feeds":
        return _power_sentence(state, facts, namer)
    known, of = facts.get("known", 0), facts.get("of", 0)
    if state == UNKNOWN:
        return ("No device dependencies recorded" if not known
                else f"Dependencies recorded for {known:,} of {_n(of, 'device')}")
    if state == PASSED:
        return "No single device takes the site down"
    return f"Goes down with {' or '.join(namer.of([i]) for i in facts.get('by', ())[:3])}"


def _uplink_sentence(state, facts, namer) -> str:
    have, need, links = facts.get("have", 0), facts.get("need", 2), facts.get("links", 0)
    if facts.get("why") == "no_cables":
        return "No network cables recorded"
    names = namer.of(facts.get("up") or [], have)
    if have:
        cables = f", {_n(links, 'cable')}" if links > have and state != PASSED else ""
        text = f"{_n(have, 'uplink')} ({names}{cables})"
    else:
        text = "No uplinks"
    if state == PASSED:
        return text
    text += f", needs {need}"
    if facts.get("why") == "open":
        ports = facts.get("open", 0)
        text += f". {_n(ports, 'cable')} not documented to the far end"
    return text


def _power_sentence(state, facts, namer) -> str:
    if facts.get("why") == "no_supplies":
        return "No power supplies recorded"
    have = facts.get("have", 0)
    names = namer.of(facts.get("feeds") or [], have)
    if state == PASSED:
        return f"On {names}"
    if state == UNKNOWN:
        broken = ", ".join(facts.get("broken") or ())
        text = f"{broken} not documented to a feed"
        return f"{text}, the rest on {names}" if have else text
    if facts.get("side"):
        return f"{names} are all side {facts['side']}"
    if facts.get("supplies") == 1:
        return f"One power supply, on {names}" if have else "One power supply"
    return f"Every power supply is on {names}"


def sentences(tenant, rows, scope=None) -> dict:
    """``{(rule id, object id): text}`` for ``(rule, object id, state,
    facts)`` rows, named for one reader."""
    rows = list(rows)
    namer = Namer(tenant, [facts for _r, _o, _s, facts in rows], scope)
    return {
        (rule.id, str(oid)): sentence(rule.check_type, state, facts, namer)
        for rule, oid, state, facts in rows
    }


def link_for(rule, object_id) -> str:
    """Where the connection is seen: the device in the topology."""
    if rule.check_type == "uplinks":
        return f"/topology/map?device={object_id}"
    if rule.check_type == "power_feeds":
        return f"/devices/{object_id}?tab=power"
    return f"/sites/{object_id}"


