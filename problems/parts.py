"""What the team can name on a problem: nearly everything with a page.

A kind is one entry in :data:`PARTS`. People, credentials, keys, tokens and
settings are none, and neither are the catalogs behind the objects (statuses,
roles, tags).

A name is only given out by :class:`Sight`, which asks what this one reader may
view. Being on the team gives no right on parts.
"""
from __future__ import annotations

import re
from collections import defaultdict
from collections.abc import Callable
from dataclasses import dataclass

from django.db.models import Q

from auth_api import rbac

from .kinds import as_uuid
from .models import ProblemPart

HOSTS = ("device", "virtualmachine")


def _on(**paths) -> dict:
    """``{kind of the problem's object: its id -> Q}`` from plain paths."""
    return {slug: (lambda pk, path=path: Q(**{path: pk})) for slug, path in paths.items()}


def _port_vlans(pk, model, owner) -> Q:
    ports = model.objects.filter(**{owner: pk})
    tagged = model.tagged_vlans.through.objects.filter(
        **{f"{model._meta.model_name}__{owner}": pk})
    return Q(pk__in=ports.values("vlan")) | Q(pk__in=tagged.values("vlan"))


def _vlans(slug) -> Callable:
    def q(pk):
        from api.models import Interface, VMInterface

        return (_port_vlans(pk, Interface, "device") if slug == "device"
                else _port_vlans(pk, VMInterface, "vm"))
    return q


def _vrfs(slug) -> Callable:
    def q(pk):
        from api.models import Interface, VMInterface

        ports = (Interface.objects.filter(device=pk) if slug == "device"
                 else VMInterface.objects.filter(vm=pk))
        return Q(pk__in=ports.values("vrf"))
    return q


def _cables_of_device(pk) -> Q:
    from api.cable_scope import _DEVICE_POINTS
    from api.models import CableTermination

    ends = Q()
    for point in _DEVICE_POINTS:
        ends |= Q(**{f"{point}__device": pk})
    return Q(pk__in=CableTermination.objects.filter(ends).values("cable"))


def _circuits_of_device(pk) -> Q:
    from api.models import Cable, CableTermination

    return Q(pk__in=CableTermination.objects.filter(
        cable__in=Cable.objects.filter(_cables_of_device(pk)).values("pk"),
        circuit_termination__isnull=False).values("circuit_termination__circuit"))


def _cables_of_circuit(pk) -> Q:
    from api.models import CableTermination

    return Q(pk__in=CableTermination.objects.filter(
        circuit_termination__circuit=pk).values("cable"))


def _devices_of_application(pk) -> Q:
    from api.models import InstalledSoftware

    return Q(pk__in=InstalledSoftware.objects.filter(application=pk).values("device"))


def _circuits_of_site(pk) -> Q:
    from api.models import CircuitTermination

    return Q(pk__in=CircuitTermination.objects.filter(site=pk).values("circuit"))


def _platform_of(slug) -> Callable:
    def q(pk):
        from auth_api.object_types import model_for

        return Q(pk__in=model_for(slug).objects.filter(pk=pk).values("platform"))
    return q


@dataclass(frozen=True)
class Part:
    #: Also the name of the right to view it (auth_api.object_types).
    slug: str
    label: str
    #: Where it opens: its page, or the tab that shows it. ``{id}``, ``{host}``.
    page: str
    #: How the parts of one object are found, by the kind of that object.
    on: dict | None = None
    #: The ways to the device or virtual machine it is on.
    host: tuple = ()
    name: Callable = str
    #: The columns a search looks in, the one it is ordered by first.
    find: tuple = ("name",)
    tenant: str = "tenant"
    related: tuple = ()
    version: Callable = lambda o: ""
    #: ``(kind, id)`` of what it is one of.
    of: Callable = lambda o: ("", None)
    #: More about it, to tell two of them apart.
    note: Callable = lambda o: ""
    #: A cable can end on it.
    cabled: bool = False

    @property
    def model(self):
        from auth_api.object_types import model_for

        return model_for(self.slug)

    @property
    def dated(self) -> bool:
        """Has a status of its own."""
        return any(f.name == "status" for f in self.model._meta.fields)

    @property
    def joins(self) -> tuple:
        return (*self.related, *(h.replace(".", "__") for h in self.host),
                *(("status",) if self.dated else ()))

    def of_tenant(self, tenant):
        return self.model._default_manager.filter(**{self.tenant: tenant})

    def seen(self, user, tenant):
        """The ones of the tenant this person may view."""
        return rbac.restrict_queryset(self.of_tenant(tenant), user, tenant, self.slug, "view")

    def host_of(self, obj):
        for path in self.host:
            at = obj
            for step in path.split("."):
                at = at and getattr(at, step, None)
            if at is not None:
                return at
        return None


def _named(o) -> str:
    return o.name


def _tab(tab: str) -> str:
    return f"{{host}}?tab={tab}"


def _port(slug, label, tab, **kw) -> Part:
    """A component of a device without a page of its own."""
    return Part(slug, label, _tab(tab), _on(device="device"), ("device",), _named,
                tenant="device__tenant", **kw)


_BOTH = {"on": _on(device="device", virtualmachine="virtual_machine"),
         "host": ("device", "virtual_machine")}
_IN_VRF = {**_BOTH, "related": ("vrf",)}


def _table(o) -> str:
    return o.vrf.name if o.vrf_id else ""


def _process(kind: str, field: str) -> Callable:
    return lambda o: f"{kind} {getattr(o, field) or ''}".strip()


def _static_route(o) -> str:
    via = o.next_hop or (o.via_interface.name if o.via_interface else o.kind)
    return f"{o.prefix} via {via}"


def _session(o) -> str:
    port = o.interface or o.vm_interface
    return o.name or o.remote_address or (port.name if port else "BGP session")


#: By the heading they are under in the list, in its order.
GROUPS: dict[str, tuple[Part, ...]] = {
    "Devices": (
        Part("device", "Device", "/devices/{id}",
             _on(site="site") | {"application": _devices_of_application}, name=_named,
             of=lambda o: ("devicetype", o.device_type_id) if o.device_type_id else ("", None)),
        Part("virtualmachine", "Virtual machine", "/virtual-machines/{id}", _on(
            site="site"), name=_named),
    ),
    "Interfaces": (
        Part("interface", "Interface", "/interfaces/{id}", _on(device="device"), ("device",),
             _named, ("name", "label"), "device__tenant", cabled=True),
        Part("vminterface", "VM interface", _tab("components"), _on(virtualmachine="vm"),
             ("vm",), _named, tenant="vm__tenant"),
    ),
    "Routing": (
        Part("bgpsession", "BGP session", "/bgp-sessions/{id}", _on(
            device="instance__device", virtualmachine="instance__virtual_machine"),
            ("instance.device", "instance.virtual_machine"), _session,
            ("name", "remote_address", "remote_asn"), related=("interface", "vm_interface"),
            note=lambda o: f"AS {o.remote_asn}" if o.remote_asn else ""),
        Part("ospfinstance", "OSPF", _tab("routing"), name=_process("OSPF", "process_id"),
             find=("process_id", "router_id", "vrf__name"), note=_table, **_IN_VRF),
        Part("isisinstance", "IS-IS", _tab("routing"), name=_process("IS-IS", "process"),
             find=("process", "net", "vrf__name"), note=_table, **_IN_VRF),
        Part("eigrpinstance", "EIGRP", _tab("routing"), name=_process("EIGRP", "asn"),
             find=("asn", "name", "vrf__name"), note=_table, **_IN_VRF),
        Part("bgpinstance", "BGP", _tab("routing"), name=lambda o: f"BGP AS {o.asn.asn}",
             find=("asn__asn", "router_id", "vrf__name"), note=_table,
             **{**_BOTH, "related": ("vrf", "asn")}),
        Part("staticroute", "Static route", "/static-routes/{id}", name=_static_route,
             find=("prefix", "next_hop", "vrf__name"), note=_table,
             **{**_BOTH, "related": ("vrf", "next_hop_interface", "next_hop_vm_interface")}),
        Part("vtep", "VTEP", _tab("routing"), _on(device="device"), ("device",),
             lambda o: "VTEP", ("description",)),
        Part("ldpinstance", "LDP", _tab("routing"), _on(device="device"), ("device",),
             lambda o: "LDP", ("description", "router_id")),
    ),
    "Software": (
        Part("platform", "Platform", "/platforms/{id}", {
            slug: _platform_of(slug) for slug in HOSTS}, name=_named),
        Part("installedsoftware", "Installed software", _tab("software"), _on(
            device="device", virtualmachine="virtual_machine", application="application"),
            ("device", "virtual_machine"), lambda o: o.application.name,
            ("application__name", "version"), related=("application",),
            version=lambda o: o.version,
            of=lambda o: ("application", o.application_id)),
        Part("application", "Application", "/applications/{id}", name=_named),
        Part("service", "Service", "/services/{id}", _on(
            device="device", virtualmachine="virtual_machine"), ("device", "virtual_machine"),
            _named, note=lambda o: f"{o.protocol} {', '.join(map(str, o.ports or []))}".strip()),
    ),
    "Modules": (
        Part("module", "Module", _tab("components&sub=hardware"), _on(device="device"),
             ("device",), lambda o: f"{o.module_type.name} in {o.module_bay.name}",
             ("module_bay__name", "module_type__name", "serial_number"), "device__tenant",
             ("module_type", "module_bay"),
             of=lambda o: ("moduletype", o.module_type_id) if o.module_type_id else ("", None)),
        Part("inventoryitem", "Inventory part", _tab("components&sub=hardware"),
             _on(device="device"), ("device",), _named, ("name", "part_id", "serial_number"),
             "device__tenant",
             of=lambda o: ("moduletype", o.module_type_id) if o.module_type_id else ("", None)),
        _port("antenna", "Antenna", "components&sub=hardware"),
        Part("virtualdisk", "Virtual disk", _tab("components"), _on(virtualmachine="vm"),
             ("vm",), lambda o: o.name or o.key, ("name", "key"), "vm__tenant"),
    ),
    "Power and cooling": (
        _port("powerport", "Power port", "components&sub=power", cabled=True),
        _port("poweroutlet", "Power outlet", "components&sub=power", cabled=True),
        Part("powerfeed", "Power feed", "/power-feeds/{id}", name=_named, cabled=True),
        Part("powerpanel", "Power panel", "/power-panels/{id}", _on(site="site"), name=_named),
        _port("coolingintake", "Cooling intake", "components&sub=cooling"),
        _port("coolingoutflow", "Cooling outflow", "components&sub=cooling"),
        Part("coolingfeed", "Cooling feed", "/cooling-feeds/{id}", name=_named),
        Part("coolingsource", "Cooling source", "/cooling-sources/{id}", _on(site="site"),
             name=_named),
    ),
    "Other ports": (
        _port("consoleport", "Console port", "components&sub=console", cabled=True),
        _port("consoleserverport", "Console server port", "components&sub=console", cabled=True),
        _port("frontport", "Front port", "components&sub=front-ports", cabled=True),
        _port("rearport", "Rear port", "components&sub=rear-ports", cabled=True),
    ),
    "VLANs and VRFs": (
        Part("vlan", "VLAN", "/vlans/{id}", {slug: _vlans(slug) for slug in HOSTS},
             name=lambda o: f"VLAN {o.vlan_id} {o.name}".strip(), find=("vlan_id", "name")),
        Part("vrf", "VRF", "/vrfs/{id}", {slug: _vrfs(slug) for slug in HOSTS}, name=_named),
    ),
    "Addresses": (
        Part("ipaddress", "IP address", "/ips/{id}", _on(
            device="assigned_device", virtualmachine="assigned_vm"),
            ("assigned_device", "assigned_vm"), lambda o: o.ip_address,
            ("ip_address", "dns_name")),
        Part("prefix", "Prefix", "/prefixes/{id}", name=lambda o: o.cidr, find=("cidr",)),
        Part("natrule", "NAT rule", "/nat-rules/{id}", _on(device="device"), ("device",), _named),
        Part("fhrpgroup", "FHRP group", "/fhrp-groups/{id}",
             note=lambda o: o.name, find=("group_id", "name")),
    ),
    "Cables and circuits": (
        Part("cable", "Cable", "/cables/{id}", {
            "device": _cables_of_device, "circuit": _cables_of_circuit},
            find=("label", "numid")),
        Part("circuit", "Circuit", "/circuits/{id}", {
            "device": _circuits_of_device, "site": _circuits_of_site},
            name=lambda o: o.cid, find=("cid",), related=("provider",),
            note=lambda o: o.provider.name),
        Part("provider", "Provider", "/providers/{id}", name=_named),
        Part("providernetwork", "Provider network", "/provider-networks/{id}", name=_named),
        Part("tunnel", "Tunnel", "/tunnels/{id}", name=_named),
        Part("l2vpn", "L2VPN", "/l2vpns/{id}", name=_named),
        Part("wirelesslan", "Wireless LAN", "/wireless-lans/{id}", name=lambda o: o.ssid,
             find=("ssid",)),
    ),
    "Places and groups": (
        Part("site", "Site", "/sites/{id}", name=_named),
        Part("location", "Location", "/locations/{id}", _on(site="site"), name=_named),
        Part("room", "Room", "/rooms/{id}", _on(site="location__site"), name=_named),
        Part("rack", "Rack", "/racks/{id}", _on(site="site"), name=_named),
        Part("cabinet", "Cabinet", "/cabinets/{id}", _on(site="site"), name=_named),
        Part("virtualchassis", "Stack", "/virtual-chassis/{id}", name=_named),
        Part("station", "Station", "/stations/{id}", name=_named),
        Part("iosystem", "I/O system", "/io-systems/{id}", name=_named),
        Part("cluster", "Cluster", "/clusters/{id}", name=_named),
        Part("virtualswitch", "Virtual switch", "/virtual-switches/{id}", name=_named),
    ),
    "Policies": (
        Part("ospfarea", "OSPF area", "/ospf-areas/{id}", name=_named),
        Part("bgppeergroup", "BGP peer group", "/bgp-peer-groups/{id}", name=_named),
        Part("routingpolicy", "Routing policy", "/routing-policies/{id}", name=_named),
        Part("prefixlist", "Prefix list", "/prefix-lists/{id}", name=_named),
        Part("ethernetsegment", "Ethernet segment", "/ethernet-segments/{id}", name=_named),
    ),
    "Types": (
        Part("devicetype", "Device type", "/device-types/{id}", name=lambda o: o.name or o.model,
             find=("name", "model")),
        Part("moduletype", "Module type", "/module-types/{id}", name=_named),
        Part("cabletype", "Cable type", "/cable-types/{id}", name=_named),
        Part("traytype", "Tray type", "/tray-types/{id}", name=_named),
    ),
}

PARTS: dict[str, Part] = {p.slug: p for parts in GROUPS.values() for p in parts}
#: Of the hosts a page is linked under.
_HOST_PAGE = {slug: PARTS[slug].page for slug in HOSTS}


def find(user, tenant, slug, object_id):
    """``(kind, object)`` when this person may view it, else None. The one way
    from ids a client sent to an object."""
    kind, pk = PARTS.get(slug) if isinstance(slug, str) else None, as_uuid(object_id)
    if kind is None or pk is None or tenant is None:
        return None
    obj = kind.seen(user, tenant).filter(pk=pk).select_related(*kind.joins).first()
    return None if obj is None else (kind, obj)


def version_and_host(kind: Part, obj, anchor=None):
    """A platform has a version only on a device: that of the problem."""
    if kind.slug == "platform":
        if anchor is not None and getattr(anchor, "platform_id", None) == obj.pk:
            return anchor.software_version, anchor
        return "", None
    return kind.version(obj), kind.host_of(obj)


def keep(problem, kind: Part, obj, **marks) -> ProblemPart:
    """The row for ``obj`` as it is now, with these marks set."""
    from audit.site_capture import entry_site_id

    from .kinds import KINDS

    anchor = None
    if kind.slug == "platform" and problem.object_type in HOSTS:
        anchor = KINDS[problem.object_type].of_tenant(problem.tenant).filter(
            pk=problem.object_id).first()
    version, host = version_and_host(kind, obj, anchor)
    of_type, of_id = kind.of(obj)
    row, _made = ProblemPart.objects.get_or_create(
        problem=problem, object_type=kind.slug, object_id=obj.pk,
        name=str(kind.name(obj))[:255], version=version[:64], defaults={
            "at_site": entry_site_id(host if kind.slug == "platform" and host else obj),
            "host_type": host._meta.model_name if host is not None else "",
            "host_id": host and host.pk, "host_name": host.name[:255] if host else "",
            "of_type": of_type, "of_id": of_id})
    if any(getattr(row, k) != v for k, v in marks.items()):
        for k, v in marks.items():
            setattr(row, k, v)
        row.save(update_fields=list(marks))
    return row


def copy_suspected(problem, into) -> None:
    """After a merge: what was suspected there is suspected here."""
    for row in problem.parts.filter(suspected=True):
        ProblemPart.objects.update_or_create(
            problem=into, object_type=row.object_type, object_id=row.object_id, name=row.name,
            version=row.version, defaults={"suspected": True, **{k: getattr(row, k) for k in (
                "at_site", "host_type", "host_id", "host_name", "of_type", "of_id")}})


# ─── reading ─────────────────────────────────────────────────────────────────

class Sight:
    """What one reader may be told of some parts. Every name of a part that
    leaves the server goes through here.

    An object that is there is asked for by the reader's own right to view it.
    One that was deleted can't be: its kept name is for who may view that kind
    at its site."""

    def __init__(self, user, tenant, rows):
        self.user, self.tenant = user, tenant
        self.rows = {r.pk: r for r in rows}
        self._live: dict = defaultdict(dict)
        self._there: dict = defaultdict(set)
        wanted, hosts = defaultdict(set), defaultdict(set)
        for r in self.rows.values():
            wanted[r.object_type].add(r.object_id)
            if r.host_id:
                hosts[r.host_type].add(r.host_id)
        for slug, ids in wanted.items():
            if (kind := PARTS.get(slug)) is not None:
                self._live[slug] = {o.pk: o for o in kind.seen(user, tenant).filter(
                    pk__in=ids).select_related(*kind.joins)}
        self._hosts = {}
        for slug, ids in hosts.items():
            if (kind := PARTS.get(slug)) is not None:
                self._hosts[slug] = {o.pk: o for o in kind.seen(user, tenant).filter(pk__in=ids)}
        for slug in {*wanted, *hosts} & set(PARTS):
            ids = (wanted[slug] | hosts[slug]) - set(self._live[slug]) - set(
                self._hosts.get(slug, ()))
            if ids:
                # In any tenant: one that moved away isn't deleted.
                self._there[slug] = set(PARTS[slug].model._base_manager.filter(
                    pk__in=ids).values_list("pk", flat=True))

    def _was_seen(self, slug, site) -> bool:
        if self.user.is_superuser:
            return True
        for perm in rbac._granting_perms(self.user, self.tenant, slug, "view"):
            sites = {s.pk for s in perm.sites.all()}
            if not perm.constraints and (not sites or site in sites):
                return True
        return False

    def gone(self, row) -> bool:
        return (row.object_id not in self._live[row.object_type]
                and row.object_id not in self._there[row.object_type])

    def sees(self, row) -> bool:
        if row.object_type not in PARTS:
            return False
        return row.object_id in self._live[row.object_type] or (
            self.gone(row) and self._was_seen(row.object_type, row.at_site))

    def sees_host(self, row) -> bool:
        if not row.host_id or row.host_type not in PARTS:
            return False
        return row.host_id in self._hosts.get(row.host_type, ()) or (
            row.host_id not in self._there[row.host_type]
            and self._was_seen(row.host_type, row.at_site))

    def version(self, row) -> str:
        """That of a platform was read from its device."""
        return row.version if row.object_type != "platform" or self.sees_host(row) else ""

    def words(self, row) -> str:
        """"IOS XE 17.9.4", or "aalborg-sw1 Gi1/0/24" for one on another device."""
        if not self.sees(row):
            return HIDDEN
        where = row.host_name if self.sees_host(row) and not _on_the_object(row) else ""
        return " ".join(x for x in (where, row.name, self.version(row)) if x)

    def views(self) -> dict:
        """``{id: what the page shows of it}``; one that is hidden isn't in it."""
        rows = [r for r in self.rows.values() if self.sees(r)]
        ends = connected(self.user, self.tenant, [
            (r.object_type, o) for r in rows
            if (o := self._live[r.object_type].get(r.object_id)) is not None])
        return {str(r.pk): self._view(r, ends) for r in rows}

    def _view(self, row, ends) -> dict:
        kind = PARTS[row.object_type]
        obj = self._live[row.object_type].get(row.object_id)
        host = self.sees_host(row)
        out = {
            "id": str(row.pk), "object_type": row.object_type, "object_id": str(row.object_id),
            "label": kind.label, "name": row.name, "version": self.version(row),
            "where": row.host_name if host and not _on_the_object(row) else "",
            "url": None, "deleted": obj is None, "status": None, "connected": "",
            "now": "",
        }
        if obj is None:
            return out
        out["connected"] = ends.get((row.object_type, obj.pk), "")
        out["url"] = url_of(kind, obj, row if host else None)
        if kind.dated and obj.status_id:
            out["status"] = {"name": obj.status.name, "color": obj.status.color}
        now = [n for n in [str(kind.name(obj))] if n != row.name]
        anchor = self._hosts.get(row.host_type, {}).get(row.host_id)
        version, _host = version_and_host(kind, obj, anchor)
        if version and version != row.version and (kind.slug != "platform" or host):
            now.append(version)
        out["now"] = " ".join(now)
        return out


HIDDEN = "a part you can't open"


def _on_the_object(row) -> bool:
    p = row.problem
    return (row.host_type, row.host_id) == (p.object_type, p.object_id)


def url_of(kind: Part, obj, row=None) -> str | None:
    """``row``: with the host of it, when the reader may know that."""
    if "{host}" not in kind.page:
        return kind.page.format(id=obj.pk)
    if row is None or not row.host_id:
        return None
    return kind.page.format(host=_HOST_PAGE[row.host_type].format(id=row.host_id))


def connected(user, tenant, pairs) -> dict:
    """``{(kind, id): "aalborg-sw1 Gi1/0/24"}``: the other ends of the cables of
    these objects, on devices the reader may view."""
    from django.db.models import prefetch_related_objects

    from api.port_state import (
        ALL_FAR_END_PREFETCH,
        PeerScope,
        far_end_component,
        termination_component,
    )

    ports = [(slug, o) for slug, o in pairs if PARTS[slug].cabled]
    cables = [o for slug, o in pairs if slug == "cable"]
    by_kind = defaultdict(list)
    for slug, o in ports:
        by_kind[slug].append(o)
    for objects in by_kind.values():
        prefetch_related_objects(objects, "terminations__cable", *ALL_FAR_END_PREFETCH)
    if cables:
        prefetch_related_objects(cables, *(
            p.removeprefix("terminations__cable__") for p in ALL_FAR_END_PREFETCH))
    ends = {}
    for slug, o in ports:
        ends[slug, o.pk] = [far_end_component(t) for t in o.terminations.all()]
    for o in cables:
        ends["cable", o.pk] = [
            termination_component(t) for t in sorted(o.terminations.all(), key=lambda t: t.end)]
    scope = PeerScope(user, tenant, [c for found in ends.values() for c in found if c])

    def said(comp) -> str:
        device = getattr(comp, "device", None)
        return " ".join(x for x in (device and device.name, comp.name) if x)

    out = {}
    for key, found in ends.items():
        out[key] = (" to " if key[0] == "cable" else ", ").join(
            said(c) for c in found if c is not None and scope.allows(c))
    return out


# ─── in a text ───────────────────────────────────────────────────────────────

#: As it comes in, ``#[interface:<id>]``, and as it is kept, ``#[<id of the row>]``.
_SENT = re.compile(r"#\[([a-z0-9]{2,32}):([0-9a-fA-F-]{36})\]")
_KEPT = re.compile(r"#\[([0-9a-f-]{36})\]")
#: In one text.
MOST = 30


class Unknown(Exception):
    """One of the parts isn't there for this person."""


def take_in(user, problem, text: str) -> str:
    """``text`` with its parts kept. Each is looked up by the right of who wrote
    it."""
    sent = {(slug, pk.lower()) for slug, pk in _SENT.findall(text)}
    if len(sent) > MOST:
        raise Unknown(f"At most {MOST} parts in one note.")
    found = {}
    for slug, pk in sent:
        got = find(user, problem.tenant, slug, pk)
        if got is None:
            raise Unknown("One of the parts can't be opened. Choose it again.")
        found[slug, pk] = keep(problem, *got, noted=True)
    return _SENT.sub(lambda m: token(found[m[1], m[2].lower()]), text)


def token(row) -> str:
    return f"#[{row.pk}]"


def pieces(text: str, sight: Sight) -> list:
    """The text in pieces: words, and ``{"part": id}`` with None for one the
    reader may not know."""
    out, at = [], 0
    for m in _KEPT.finditer(text):
        row = sight.rows.get(as_uuid(m[1]))
        if row is None:
            continue  # somebody typed it
        if m.start() > at:
            out.append(text[at:m.start()])
        out.append({"part": str(row.pk) if sight.sees(row) else None})
        at = m.end()
    if at < len(text):
        out.append(text[at:])
    return out


def plain(text: str, sight: Sight) -> str:
    """The text as this reader may read it, for a mail and for who asks the API."""
    return "".join(p if isinstance(p, str) else (
        sight.words(sight.rows[as_uuid(p["part"])]) if p["part"] else HIDDEN)
        for p in pieces(text, sight))


def sight_of(user, problem) -> Sight:
    return Sight(user, problem.tenant, problem.parts.select_related("problem"))
