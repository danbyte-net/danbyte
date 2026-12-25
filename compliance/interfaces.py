"""What a rule can ask of the interfaces of a host (#616): "has one named Gi1/0/1 with
link up, in VLAN 10", "every one named Gi1/0/4* has a cable".

All parts of a condition are about the same interface, and the parts about an address
about the same address. What is documented is always known. The link and the state of an
address are not: a switch that was not polled lately, or an address nobody checks, makes
a part *unknown*, never false. So each part has two answers, whether an interface surely
fits and whether it may. From these a host is judged:

* **at least N** is true when N surely fit, and false when fewer than N may.
* **every** is false when one that surely is meant surely does not do as it must, and
  true when none may fail and there is one at all. A name that no interface has says
  nothing: the host is not checked.

``compliance.subjects`` joins this with what is installed (:mod:`compliance.installed`).
"""
from __future__ import annotations

import ipaddress
import logging
import re
from collections import defaultdict
from dataclasses import dataclass

from django.db.models import (
    BooleanField,
    Case,
    CharField,
    Exists,
    F,
    Func,
    OuterRef,
    Q,
    Value,
    When,
)
from django.utils import timezone

from .installed import Part, _ago, _clean, _is_blank, name_q

log = logging.getLogger("danbyte.compliance")

FIELD = "interface"
MAX_LIST = 50
MAX_COUNT = 1000

_LINK = (("up", "Up"), ("down", "Down"))
_VLAN_AS = (("untagged", "Untagged"), ("tagged", "Tagged"))
_MODES = (("access", "Access"), ("tagged", "Tagged (trunk)"), ("tagged-all", "Tagged (all VLANs)"))

#: What only an interface of a device has.
DEVICE_ONLY = {"cable": "cable", "types": "type", "lag": "LAG", "peer_roles": "cable"}
#: The parts about its addresses, all of one address.
ADDRESS = ("addresses", "address_status", "address_state")
#: They say something about another part and nothing by themselves.
_WITH = {"vlan_as": ("vlans", "vlan_refs")}


def _types() -> tuple:
    from api.dcim_choices import INTERFACE_TYPE_CHOICES

    return tuple(c for _group, options in INTERFACE_TYPE_CHOICES for c in options)


def parts() -> tuple[Part, ...]:
    return (
        Part("names", "Name", "names"),
        Part("link", "Link", "choice", choices=_LINK),
        Part("cable", "Cable", "bool"),
        Part("vlans", "VLAN", "vlans"),
        Part("vlan_as", "Tagging", "choice", choices=_VLAN_AS),
        Part("vlan_refs", "One specific VLAN", "ref", ref="vlan"),
        Part("mode", "Mode", "choice", choices=_MODES),
        Part("enabled", "Enabled", "bool"),
        Part("types", "Type", "choices", choices=_types()),
        Part("speeds", "Speed", "speeds"),
        Part("lag", "In a LAG", "bool"),
        Part("vrfs", "VRF", "ref", ref="vrf"),
        Part("peer_roles", "Connected to role", "ref", ref="devicerole"),
        Part("addresses", "IP address", "networks"),
        Part("address_status", "Address status", "ref", ref="status"),
        Part("address_state", "Address in monitoring", "choice", choices=_LINK),
    )


# ─── checking what somebody asks ─────────────────────────────────────────────


def _list(raw, what: str, one) -> tuple[list | None, str | None]:
    raw = raw if isinstance(raw, list) else [raw]
    if len(raw) > MAX_LIST:
        return None, f"At most {MAX_LIST}."
    out = []
    for v in raw:
        v = one(v)
        if v is None:
            return None, what
        if v not in out:
            out.append(v)
    return out, None


def _vlan(v):
    if isinstance(v, str) and v.strip().isdigit():
        v = int(v)
    return v if isinstance(v, int) and not isinstance(v, bool) and 1 <= v <= 4094 else None


def _network(v):
    try:
        net = ipaddress.ip_network(v.strip(), strict=False)
    except (AttributeError, ValueError):
        return None
    return str(net.network_address) if net.prefixlen == net.max_prefixlen else str(net)


def _speed(v):
    """``10G``, ``2.5G`` or ``100M`` of any way to write it."""
    from api.speed import speed_mbps

    mbps = speed_mbps(v) if isinstance(v, str) else None
    if not mbps:
        return None
    return f"{mbps / 1000:g}G" if mbps >= 1000 else f"{mbps}M"


def _is_speed(speed: str) -> Q:
    """An interface's speed is text: "1G", "1 Gbps", "1000 Mbps", or kbps as a number."""
    from api.speed import speed_mbps

    mbps = speed_mbps(speed) or 0
    giga = re.escape(f"{mbps / 1000:g}")
    return Q(speed=str(mbps * 1000)) | Q(speed__iregex=(
        rf"^\s*({giga}(\.0+)?\s*g(bps|bit/?s?)?|{mbps}(\.0+)?\s*m(bps|bit/?s?)?)\s*$"))


def _clean_part(part: Part, raw):
    if part.kind == "vlans":
        return _list(raw, "A VLAN is a number from 1 to 4094.", _vlan)
    if part.kind == "networks":
        return _list(raw, "An address or a prefix, such as 10.0.10.0/24.", _network)
    if part.kind == "speeds":
        return _list(raw, "A speed, such as 10G.", _speed)
    if part.kind == "choices":
        known = {v for v, _l in part.choices}
        return _list(raw, "Not one of the types.", lambda v: v if isinstance(v, str) and v in known else None)
    return _clean(part, raw)


def _clean_parts(match: dict) -> tuple[dict | None, str | None]:
    by_key, out = {p.key: p for p in parts()}, {}
    for key, raw in match.items():
        if key not in by_key:
            return None, f"An interface has no {key}."
        if _is_blank(raw):
            continue
        value, problem = _clean_part(by_key[key], raw)
        if problem:
            return None, f"{by_key[key].label}: {problem}"
        out[key] = value
    for key, needs in _WITH.items():
        if key in out and not any(n in out for n in needs):
            return None, f"{by_key[key].label}: Say which VLAN."
    return out, None


# ─── one interface ───────────────────────────────────────────────────────────


class _Within(Func):
    """``address <<= network``, for one address too."""

    template = "(%(expressions)s::inet)"
    arg_joiner = "::inet <<= "
    output_field = BooleanField()


def _truth(q) -> Case:
    """``q`` as true or false, never NULL."""
    return Case(When(q, then=Value(True)), default=Value(False), output_field=BooleanField())


def address_state(ref="pk") -> Case:
    """``up``, ``down``, ``""`` when it is not known, or ``degraded``, of an address: the
    worst of its checks, as on its own page (``monitoring.rollup``). Stale is down for
    long."""
    from monitoring.models import CheckState

    def says(*statuses):
        return Exists(CheckState.objects.filter(target_ip=OuterRef(ref), status__in=statuses))

    return Case(When(says("down", "stale"), then=Value("down")),
                When(says("degraded"), then=Value("degraded")),
                When(says("unknown"), then=Value("")),
                When(says("up"), then=Value("up")),
                default=Value(""), output_field=CharField())


def _addresses(tenant, object_type: str, match: dict, *, may: bool, ref="pk"):
    """The addresses of one interface that fit, or that may."""
    from api.models import IPAddress

    column = "assigned_interface" if object_type == "device" else "assigned_vm_interface"
    rows = IPAddress.objects.filter(tenant=tenant, **{column: OuterRef(ref)})
    if match.get("addresses"):
        q = Q()
        for i, net in enumerate(match["addresses"]):
            rows = rows.alias(**{f"in{i}": _Within(F("ip_address"), Value(net))})
            q |= Q(**{f"in{i}": True})
        rows = rows.filter(q)
    if match.get("address_status"):
        rows = rows.filter(status__in=match["address_status"])
    if match.get("address_state"):
        rows = rows.alias(state=address_state()).filter(
            state__in=[match["address_state"], *([""] if may else [])])
    return rows


def _peers(tenant, roles) -> list:
    """The interfaces whose cable leads to a device with one of ``roles``, through patch
    panels too."""
    from api.models import Device

    from .connections import Network

    there = set(Device.objects.filter(tenant=tenant, role__in=roles).values_list("pk", flat=True))
    if not there:
        return []
    return [port.id for ends in Network(tenant, devices=there).ends.values()
            for far, port in ends if far in there]


@dataclass
class Asked:
    """The parts of one ``match`` as conditions on interface rows."""

    tenant: object
    object_type: str
    now: object

    def __post_init__(self):
        self._peers: dict = {}
        self._since = None

    @property
    def host(self) -> str:
        return "device_id" if self.object_type == "device" else "vm_id"

    def rows(self):
        """All interfaces of the tenant, with their ``host``."""
        from api.models import Interface, VMInterface

        model, owner = (Interface, "device") if self.object_type == "device" \
            else (VMInterface, "vm")
        return model.objects.filter(**{f"{owner}__tenant": self.tenant}).annotate(
            host=F(self.host)).order_by()

    @property
    def since(self):
        if self._since is None:
            from monitoring.links import fresh_since

            self._since = fresh_since(self.tenant, self.now)
        return self._since

    def with_columns(self, rows, *matches):
        """The columns the parts of ``matches`` are asked on."""
        keys = {k for m in matches for k in m}
        if "link" in keys:
            from monitoring.links import link_state

            rows = rows.annotate(link_is=link_state(self.host, self.since))
        return rows

    @staticmethod
    def _cable() -> Q:
        from api.models import CableTermination

        from .connections import _laid

        return Q(mark_connected=True) | Q(Exists(
            CableTermination.objects.filter(_laid("cable__"), interface=OuterRef("pk"))))

    def _tagged(self, **vlan) -> Q:
        from api.models import Interface, VMInterface

        model = Interface if self.object_type == "device" else VMInterface
        column = "interface" if self.object_type == "device" else "vminterface"
        return Q(mode="tagged-all") | Q(Exists(model.tagged_vlans.through.objects.filter(
            **{column: OuterRef("pk")}, **{f"vlan__{k}": v for k, v in vlan.items()})))

    def _in_vlan(self, match) -> Q:
        q = Q()
        for key, lookup in (("vlans", "vlan_id__in"), ("vlan_refs", "pk__in")):
            if not match.get(key):
                continue
            sides = {"untagged": Q(**{f"vlan__{lookup}": match[key]}),
                     "tagged": self._tagged(**{lookup: match[key]})}
            q &= sides[match["vlan_as"]] if match.get("vlan_as") \
                else sides["untagged"] | sides["tagged"]
        return q

    def of(self, match: dict) -> dict:
        """``{part: (surely, maybe)}``. The parts about a VLAN are one, and so are those
        about an address."""
        nothing = Q(pk__in=[])
        out = {}

        def known(key, q):
            out[key] = (q, q)

        if match.get("names"):
            known("names", name_q("name", match["names"]))
        if match.get("link"):
            out["link"] = (Q(link_is=match["link"]), Q(link_is__in=[match["link"], ""]))
        if match.get("vlans") or match.get("vlan_refs"):
            known("vlans", self._in_vlan(match))
        if match.get("mode"):
            known("mode", Q(mode=match["mode"]))
        if "enabled" in match:
            known("enabled", Q(enabled=match["enabled"]))
        if match.get("speeds"):
            q = Q()
            for v in match["speeds"]:
                q |= _is_speed(v)
            known("speeds", q)
        if match.get("vrfs"):
            known("vrfs", Q(vrf__in=match["vrfs"]))
        if self.object_type == "device":
            if "cable" in match:
                known("cable", self._cable() if match["cable"] else ~self._cable())
            if match.get("types"):
                known("types", Q(type__in=match["types"]))
            if "lag" in match:
                known("lag", Q(lag__isnull=not match["lag"]))
            if match.get("peer_roles"):
                roles = tuple(match["peer_roles"])
                if roles not in self._peers:
                    self._peers[roles] = _peers(self.tenant, roles)
                known("peer_roles", Q(pk__in=self._peers[roles]))
        else:
            for key in DEVICE_ONLY:
                if key in match:
                    known(key, nothing)
        if any(match.get(k) for k in ADDRESS):
            out["address"] = tuple(Q(Exists(_addresses(
                self.tenant, self.object_type, match, may=may))) for may in (False, True))
        return out

    def both(self, match: dict) -> tuple[Q, Q]:
        """``(surely, maybe)`` of all parts together."""
        sure, maybe = Q(), Q()
        for yes, may in self.of(match).values():
            sure, maybe = sure & yes, maybe & may
        return sure, maybe


# ─── one host ────────────────────────────────────────────────────────────────


def _split(match: dict) -> tuple[dict, dict | None, int]:
    """``(which interfaces, what every one of them must have, how many)``."""
    which = {k: v for k, v in match.items() if k not in ("must", "at_least")}
    return which, match.get("must"), match.get("at_least") or 1


def truth(tenant, object_type: str, match: dict, now=None) -> tuple[Q, Q]:
    """``(true, false)`` on the hosts. In neither: not known."""
    asked = Asked(tenant, object_type, now or timezone.now())
    which, must, n = _split(match)
    rows = asked.with_columns(asked.rows(), which, must or {}).filter(
        **{asked.host: OuterRef("pk")})
    sure, maybe = asked.both(which)

    def some(q, at=1):
        found = rows.filter(q)
        # Inside a CASE: PostgreSQL would turn a plain EXISTS into a join, and with its
        # guess at how many interfaces fit that join can be every host with every one.
        # Like this it looks at each host's own, or reads them all once.
        return Q(_truth(Q(Exists(found if at == 1 else found.order_by("pk")[at - 1:at]))))

    if must is None:
        return some(sure, n), ~some(maybe, n)
    does, may_do = asked.both(must)
    rows = rows.annotate(does=_truth(does), may_do=_truth(may_do))
    return (some(sure) & ~some(maybe & Q(does=False)), some(sure & Q(may_do=False)))


# ─── in words ────────────────────────────────────────────────────────────────


def _or(values) -> str:
    return " or ".join(map(str, values))


def _phrases(match: dict) -> list[str]:
    """What an interface has, to put after "that": names of records are left out, not
    everybody may see them."""
    out = []
    if match.get("link"):
        out.append(f"with link {match['link']}")
    if "cable" in match:
        out.append("with a cable" if match["cable"] else "without a cable")
    if "enabled" in match:
        out.append("that is enabled" if match["enabled"] else "that is disabled")
    if match.get("vlans"):
        side = {"untagged": "untagged ", "tagged": "tagged "}.get(match.get("vlan_as"), "")
        out.append(f"{side}in VLAN {_or(match['vlans'])}")
    if match.get("vlan_refs"):
        out.append("in the VLAN of the rule")
    if match.get("mode"):
        out.append({"access": "in access mode", "tagged": "in tagged mode",
                    "tagged-all": "tagged for all VLANs"}[match["mode"]])
    if match.get("types"):
        labels = dict(_types())
        out.append(f"of type {_or(labels[t] for t in match['types'])}")
    if match.get("speeds"):
        out.append(f"with speed {_or(match['speeds'])}")
    if "lag" in match:
        out.append("in a LAG" if match["lag"] else "not in a LAG")
    if match.get("vrfs"):
        out.append("in the VRF of the rule")
    if match.get("peer_roles"):
        out.append("connected to a role of the rule")
    if any(match.get(k) for k in ADDRESS):
        text = f"with an address in {_or(match['addresses'])}" if match.get("addresses") \
            else "with an address"
        if match.get("address_status"):
            text += " with the status of the rule"
        if match.get("address_state"):
            text += f" that is {match['address_state']} in monitoring"
        out.append(text)
    return out


def words(match: dict) -> str:
    """``Gi1/0/1 with link up, in VLAN 10``."""
    name = f"named {_or(match['names'])}" if match.get("names") else ""
    return " ".join(filter(None, [name, ", ".join(_phrases(match))]))


def describe(match: dict) -> str:
    which, must, n = _split(match)
    if must is not None:
        return f"every interface {words(which)}".strip()
    return (f"interface {words(which)}" if n == 1
            else f"{n} interfaces {words(which)}").strip()


# ─── why a host is what it is ────────────────────────────────────────────────

#: Interfaces named per host, and read in all for one page of hosts.
SHOWN = 3
MAX_ROWS = 20_000

_NOT = {"cable": {True: "no cable", False: "has a cable"},
        "enabled": {True: "disabled", False: "enabled"},
        "lag": {True: "not in a LAG", False: "in a LAG"}}


def _is_not(key: str, match: dict, row) -> str:
    """What is wrong about one part of one interface."""
    if key in _NOT:
        return _NOT[key][match[key]]
    if key == "link":
        return f"link {row.link_is}"
    if key == "vlans":
        side = f"{match['vlan_as']} " if match.get("vlan_as") else ""
        return f"not {side}in VLAN {_or(match['vlans'])}" if match.get("vlans") \
            else f"not {side}in the VLAN of the rule"
    if key == "speeds":
        return f"speed {row.speed}" if row.speed else "no speed"
    if key == "mode":
        return f"mode {dict(_MODES).get(row.mode, 'not set')}"
    if key == "types":
        return "another type"
    if key == "vrfs":
        return "not in the VRF of the rule"
    if key == "peer_roles":
        return "not connected to a role of the rule"
    if key == "address":
        return f"no address{words({k: match[k] for k in ADDRESS if k in match})[15:]}"
    return "another name"


@dataclass
class _Seen:
    """One interface of a host, looked at part by part."""

    name: str
    #: The parts that surely don't fit, and the ones nobody knows of, in words.
    wrong: list
    unsure: list

    @property
    def fits(self) -> bool | None:
        return False if self.wrong else None if self.unsure else True

    def line(self) -> str:
        return f"{self.name}: {', '.join(self.wrong or self.unsure)}" \
            if self.wrong or self.unsure else self.name


def _look(asked: Asked, match: dict, hosts) -> dict:
    """``{host: [(interface as "which" asks, the same as "must" asks)]}`` of the
    interfaces with the names of ``match``."""
    which, must, _n = _split(match)
    rows = asked.with_columns(asked.rows().filter(host__in=list(hosts)), which, must or {})
    if which.get("names"):
        rows = rows.filter(name_q("name", which["names"]))
    sides = []
    for prefix, part in (("w", which), ("m", must or {})):
        keys = {}
        for i, (key, (yes, may)) in enumerate(asked.of(part).items()):
            if key == "names" and prefix == "w":
                continue
            rows = rows.annotate(**{f"{prefix}y{i}": _truth(yes), f"{prefix}m{i}": _truth(may)})
            keys[key] = (f"{prefix}y{i}", f"{prefix}m{i}")
        sides.append((part, keys))
    out = defaultdict(list)
    for row in rows.order_by("host", "name")[:MAX_ROWS]:
        pair = []
        for part, keys in sides:
            seen = _Seen(row.name, [], [])
            for key, (yes, may) in keys.items():
                if getattr(row, yes):
                    continue
                if getattr(row, may):
                    seen.unsure.append("link not known" if key == "link"
                                       else "address not monitored")
                else:
                    seen.wrong.append(_is_not(key, part, row))
            pair.append(seen)
        out[row.host].append(tuple(pair))
    return out


def _some(lines: list[str]) -> str:
    return "; ".join(lines[:SHOWN]) + (
        f"; {len(lines) - SHOWN} more" if len(lines) > SHOWN else "")


def found(tenant, object_type: str, node: dict, hosts, now=None) -> dict:
    """``{host: "Gi1/0/41: link down"}``: which interfaces decided it."""
    asked = Asked(tenant, object_type, now or timezone.now())
    match = node["match"]
    which, must, n = _split(match)
    looked, out = _look(asked, match, hosts), {}
    for pk in hosts:
        rows = looked.get(pk, [])
        if must is not None:
            bad = [m.line() for w, m in rows if w.fits and m.fits is False]
            out[pk] = _some(bad or [w.name for w, _m in rows if w.fits])
            continue
        good = [w.name for w, _m in rows if w.fits]
        if len(good) >= n:
            out[pk] = _some(good)
        elif n > 1:
            out[pk] = f"{len(good)} of {n}" + (f": {_some(good)}" if good else "")
        else:
            # Without a name every interface would be a near miss.
            near = [w.line() for w, _m in rows if w.wrong] if which.get("names") else []
            out[pk] = _some(near) or f"No {describe(match)}"
    return {pk: text for pk, text in out.items() if text}


def _polled(tenant, object_type: str, hosts, since, now) -> dict:
    """``{host: why its links are not known}``, ``""`` when the poll is fine."""
    from api.models import Device
    from monitoring.models import DeviceSnmp

    own = {}
    column = "device_id" if object_type == "device" else "vm_id"
    for host, at, ok in DeviceSnmp.objects.filter(
            tenant=tenant, polled_at__isnull=False, **{f"{column}__in": hosts}).values_list(
            column, "polled_at", "reachable"):
        own[host] = (at, ok)
    if object_type == "device":
        # A member of a stack is polled with its owner, unless it is polled itself.
        for host, at, ok in Device.objects.filter(
                pk__in=set(hosts) - own.keys(),
                virtual_chassis__master__snmp__polled_at__isnull=False).values_list(
                "pk", "virtual_chassis__master__snmp__polled_at",
                "virtual_chassis__master__snmp__reachable"):
            own[host] = (at, ok)
    out = {}
    for pk in hosts:
        at, ok = own.get(pk, (None, None))
        out[pk] = ("Never polled by SNMP" if at is None
                   else "The last SNMP poll failed" if not ok
                   else f"Last polled by SNMP {_since(at, now)}" if at < since else "")
    return out


def _since(at, now) -> str:
    minutes = int((now - at).total_seconds() // 60)
    if minutes < 90:
        return f"{minutes} {'minute' if minutes == 1 else 'minutes'} ago"
    return f"{minutes // 60} hours ago" if minutes < 48 * 60 else _ago(at, now)


def why_not(tenant, object_type: str, node: dict, hosts, now=None) -> dict:
    """``{host: "Last polled by SNMP 5 hours ago"}`` for the hosts ``node`` can't tell
    of."""
    from .engine import _models

    now, match = now or timezone.now(), node["match"]
    yes, no = truth(tenant, object_type, match, now)
    base = _models()[object_type].objects.filter(tenant=tenant, pk__in=list(hosts))
    told = set(base.filter(yes | no).values_list("pk", flat=True))
    hosts = [pk for pk in hosts if pk not in told]
    if not hosts:
        return {}
    asked = Asked(tenant, object_type, now)
    which, must, _n = _split(match)
    looked = _look(asked, match, hosts)
    polled = _polled(tenant, object_type, hosts, asked.since, now) \
        if "link" in which or "link" in (must or {}) else {}
    out = {}
    for pk in hosts:
        rows = looked.get(pk, [])
        if must is not None and not any(w.fits is not False for w, _m in rows):
            out[pk] = f"No interface {words(which)}".strip()
            continue
        lines = [s.line() for pair in rows for s in pair if s.unsure and not s.wrong]
        out[pk] = polled.get(pk) or _some(lines) or "Not known"
        if polled.get(pk) == "" and any("link not known" in line for line in lines):
            out[pk] = f"Not in the last SNMP poll: {_some([x.split(': ')[0] for x in lines])}"
    return out


# ─── for the preview ─────────────────────────────────────────────────────────


def notes(tenant, object_type: str, node: dict, base, now=None) -> list[str]:
    """Plain lines about ``base``, the hosts the reader may see: that a name fits
    nothing, and how old the links are."""
    from django.db.models import Max, Min

    from monitoring.models import DeviceSnmp

    now = now or timezone.now()
    asked, out = Asked(tenant, object_type, now), []
    which, must, _n = _split(node["match"])
    many = "devices" if object_type == "device" else "virtual machines"
    one = "device" if object_type == "device" else "virtual machine"
    if which.get("names"):
        here = asked.rows().filter(name_q("name", which["names"]), host=OuterRef("pk"))
        n = base.filter(~Exists(here)).count()
        if n:
            out.append(f"{n:,} {one if n == 1 else many} {'has' if n == 1 else 'have'} no "
                       f"interface named {_or(which['names'])}.")
    if "link" in which or "link" in (must or {}):
        column = "device" if object_type == "device" else "vm"
        polls = DeviceSnmp.objects.filter(
            tenant=tenant, reachable=True, polled_at__gte=asked.since,
            **{f"{column}__in": base.order_by().values("pk")}).aggregate(
            old=Min("polled_at"), new=Max("polled_at"))
        out.append(
            "No device was polled by SNMP lately, so no link is known." if polls["old"] is None
            else f"Links as polled by SNMP {_since(polls['new'], now)}."
            if _since(polls["new"], now) == _since(polls["old"], now)
            else f"Links as polled by SNMP: the newest {_since(polls['new'], now)}, the oldest "
                 f"{_since(polls['old'], now)}.")
    return out


# ─── the subject, as the builder and the checks see it ───────────────────────


class _Subject:
    key = FIELD
    label = "Interface"
    has, has_none = "has one", "has none"
    tab = "interfaces"
    slug = "interface"

    @property
    def parts(self):
        return parts()

    def clean(self, match) -> tuple[dict | None, str | None]:
        if not isinstance(match, dict):
            return None, "Say which interface."
        match = dict(match)
        must, n = match.pop("must", None), match.pop("at_least", None)
        out, problem = _clean_parts(match)
        if problem:
            return None, problem
        if must is not None:
            if n is not None:
                return None, "Every one, or a number of them. Not both."
            clean, problem = _clean_parts(must) if isinstance(must, dict) else (None, None)
            if problem:
                return None, problem
            if not clean:
                return None, "Say what every one of them must have."
            return {**out, "must": clean}, None
        if n is not None:
            if isinstance(n, str) and n.strip().isdigit():
                n = int(n)
            if not isinstance(n, int) or isinstance(n, bool) or not 1 <= n <= MAX_COUNT:
                return None, f"A number from 1 to {MAX_COUNT}."
            out["at_least"] = n
        return (out, None) if out else (None, "Say which interface.")

    def refs(self, match) -> list[tuple[str, str]]:
        return [(p.ref, v) for side in (match, match.get("must") or {})
                for p in self.parts if p.ref for v in side.get(p.key) or ()]


SUBJECT = _Subject()


def slugs(match: dict) -> tuple[str, ...]:
    """What one has to be allowed to view to ask this."""
    sides = (match, match.get("must") or {})
    return (FIELD, *(("ipaddress",) if any(k in s for s in sides for k in ADDRESS) else ()))


def not_on(match: dict, types) -> str | None:
    """A part that one of ``types`` does not have."""
    if "virtualmachine" not in types:
        return None
    for side in (match, match.get("must") or {}):
        for key, what in DEVICE_ONLY.items():
            if key in side:
                return f"An interface of a virtual machine has no {what}."
    return None


def there(tenant, hosts: dict, match: dict, search: str) -> list[dict]:
    """Interface names that contain ``search``, each with how many hosts have it."""
    from django.db.models import Count

    from .installed import OFFERED

    counts: dict = {}
    for t, visible in hosts.items():
        rows = Asked(tenant, t, None).rows().filter(
            host__in=visible.order_by().values("pk"), name__icontains=search)
        for name, n in rows.values_list("name").annotate(
                n=Count("host", distinct=True)).order_by("-n", "name")[:OFFERED]:
            counts[name] = counts.get(name, 0) + n
    return [{"value": v, "hosts": n} for v, n in sorted(
        counts.items(), key=lambda kv: (-kv[1], kv[0]))[:OFFERED]]


# ─── what changed ────────────────────────────────────────────────────────────


def asks(rule) -> bool:
    """Whether a compliance rule asks for interfaces."""
    from core.expressions import leaves

    return any(node.get("kind") == "has" and node.get("field") == FIELD
               for ast in (rule.scope, rule.condition) for _p, node in leaves(ast))


def asking(**which) -> set:
    """The tenants with a rule that sets tags and asks for interfaces: only then does a
    change of one matter before the nightly run."""
    from core.expressions import leaves

    from .auto_tags import SETS_TAGS
    from .models import ComplianceRule, TagRule

    rows = [*TagRule.objects.filter(enabled=True, **which).values_list("tenant", "condition"),
            *ComplianceRule.objects.filter(SETS_TAGS, enabled=True, **which).values_list(
                "tenant", "scope", "condition")]
    return {tenant for tenant, *asts in rows
            if any(node.get("kind") == "has" and node.get("field") == FIELD
                   for ast in asts for _p, node in leaves(ast))}


def asked_in(tenant_id) -> bool:
    return bool(asking(tenant=tenant_id))


def _changed(items: set) -> None:
    """``{(kind, id)}`` of what was written, resolved to the hosts it is about."""
    from api.models import CableTermination, Device, Interface, VirtualMachine, VMInterface

    from .auto_tags import touch_hosts

    tenants = asking()
    if not tenants:
        return
    ids = defaultdict(set)
    for kind, pk in items:
        ids[kind].add(pk)
    # Both ends of a cable: what it is connected to changed for each of them.
    ports = Q(pk__in=ids["port"]) | Q(pk__in=CableTermination.objects.filter(
        cable__in=ids["cable"], interface__isnull=False).values("interface"))
    devices = Q(pk__in=ids["device"])
    if ids["port"] or ids["cable"]:
        devices |= Q(pk__in=set(Interface.objects.filter(ports).values_list(
            "device", flat=True)))
    vms = Q(pk__in=ids["vm"])
    if ids["nic"]:
        vms |= Q(pk__in=set(VMInterface.objects.filter(pk__in=ids["nic"]).values_list(
            "vm", flat=True)))
    for model, q, kind in ((Device, devices, "device"), (VirtualMachine, vms, "virtualmachine")):
        by_tenant = defaultdict(set)
        for pk, tenant in model.objects.filter(q, tenant__in=tenants).values_list("pk", "tenant"):
            by_tenant[tenant].add(pk)
        for tenant, pks in by_tenant.items():
            touch_hosts(tenant, kind, pks)


def states_changed(transitions) -> None:
    """The state of an address changed: ``monitoring`` says so once per batch of results,
    only for a change, and after it wrote the states. Never raises: monitoring goes on,
    and the nightly run takes what is missed."""
    from django.db import transaction

    try:
        if not asking():
            return
        # In a transaction of the caller, a savepoint: a fault here doesn't spoil it.
        with transaction.atomic():
            _states_changed(transitions)
    except Exception:  # noqa: BLE001
        log.exception("could not note the changed state of %s addresses", len(transitions))


def _states_changed(transitions) -> None:
    from api.models import IPAddress

    items = set()
    for port, nic in IPAddress.objects.filter(
            pk__in={t.target_ip_id for t in transitions}).values_list(
            "assigned_interface", "assigned_vm_interface"):
        items |= {("port", port), ("nic", nic)}
    _note(items)


def _note(items) -> None:
    from .auto_tags import at_commit

    items = {i for i in items if i[1]}
    if items:
        at_commit("_interfaces_due", items, _changed)


def connect() -> None:
    from django.db.models.signals import m2m_changed, post_delete, post_save

    from api.models import CableTermination, Interface, IPAddress, VMInterface

    def said(update_fields, *asked) -> bool:
        """Whether a save touched what a condition can ask, not only a counter."""
        return update_fields is None or bool(set(update_fields) & set(asked))

    def on_interface(sender, instance, raw=False, update_fields=None, **kwargs):
        if not raw and said(update_fields, "name", "snmp_name", "enabled", "speed", "type",
                            "mode", "vlan", "lag", "vrf", "mark_connected", "device", "vm"):
            _note({("device", instance.device_id)} if sender is Interface
                  else {("vm", instance.vm_id)})

    def on_vlans(sender, instance, action, **kwargs):
        if action.startswith("post_") and isinstance(instance, (Interface, VMInterface)):
            on_interface(type(instance), instance)

    def on_cable(sender, instance, raw=False, **kwargs):
        if not raw:
            _note({("port", instance.interface_id), ("cable", instance.cable_id)})

    def on_address(sender, instance, raw=False, update_fields=None, **kwargs):
        if raw or not said(update_fields, "ip_address", "status", "assigned_interface",
                           "assigned_vm_interface"):
            return
        # The host it leaves too, as the change log has it.
        old = getattr(instance, "_audit_old", None) or {}
        _note({("port", instance.assigned_interface_id),
               ("nic", instance.assigned_vm_interface_id),
               ("port", old.get("assigned_interface")),
               ("nic", old.get("assigned_vm_interface"))})

    for model, hook in ((Interface, on_interface), (VMInterface, on_interface),
                        (CableTermination, on_cable), (IPAddress, on_address)):
        for signal, when in ((post_save, "saved"), (post_delete, "gone")):
            signal.connect(hook, sender=model, weak=False,
                           dispatch_uid=f"rules-{model.__name__}-{when}")
    for model in (Interface, VMInterface):
        m2m_changed.connect(on_vlans, sender=model.tagged_vlans.through, weak=False,
                            dispatch_uid=f"rules-{model.__name__}-vlans")
