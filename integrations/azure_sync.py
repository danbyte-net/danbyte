"""Azure subscriptions → inventory: virtual networks become prefixes, virtual
machines VMs with their interfaces, disks and addresses, public addresses IP
addresses with a 1:1 NAT rule.

Another kind of virtualization source. The virtual machines go through the
shared pass (:func:`integrations.virt_sync._run_pass`), with its modes, change
list and field ownership. This module adds what a cloud has and a hypervisor
doesn't: networks that exist by themselves.

Two virtual networks may use the same range. So every range is linked to its
prefix (:class:`integrations.models.VirtPrefixLink`), and an address goes into
the prefix of its subnet, never into whichever prefix happens to hold it. A
network doesn't enter a VRF where its range meets another virtual network's:
it gets one of its own. Where it meets something a person made, the change list
asks, in every mode.

What is gone in Azure is marked and never deleted, in any mode.
"""
from __future__ import annotations

import bisect
import ipaddress
import logging
from collections import defaultdict
from functools import partial

from django.db import IntegrityError, transaction
from django.utils import timezone

from api import vrf_placement
from audit.context import cause
from auth_api import rbac
from core import sync_lanes

from . import datalix_sync, placement, sync_changes
from .azure_client import AzureClient, key_of
from .azure_diagnostics import keep_log
from .azure_regions import region_name
from .datalix_sync import _accept_gone as _accept_gone_vm
from .datalix_sync import _started, _still_free, chosen_ids, remember_services
from .servicenow_apply import Gone, Refused, _require
from .virt_client import VirtAPIError
from .virt_sync import (
    _apply_placement,
    _cluster_for,
    _intended,
    _link_group,
    _platform_known,
    _run_pass,
    _sync_vcloud_interfaces,
    _upsert_disk,
    apply_change,
)

logger = logging.getLogger("danbyte.virt_sync")

CAUSE = "Azure sync"
MB = 1024 * 1024
GB = 1024 * MB
#: The row that public addresses are linked to. They are in no virtual network.
PUBLIC = "public"
PUBLIC_NAME = "Public addresses"
#: Addresses looked up with one query.
CHUNK = 2000


# ─── The subscriptions ───────────────────────────────────────────────────────


def remember_subscriptions(source_id, listed: list[dict]) -> list[dict]:
    return remember_services(source_id, [
        {"id": s["id"], "name": s["name"], "product": s["state"], "kind": "subscription",
         "expires": 0} for s in listed])


def choose_subscriptions(source, chosen: set[str], seen: set[str] | None = None) -> list[dict]:
    """Say which subscriptions are read. One source each: two would record
    every network and machine twice."""
    from .models import VirtualizationSource

    for other in VirtualizationSource.objects.filter(
            tenant=source.tenant, kind="azure").exclude(pk=source.pk):
        both = chosen & chosen_ids(other)
        if both:
            name = next(s["name"] for s in other.services if s["id"] in both)
            raise Refused(f"{name} is already read by the source «{other.name}».")
    return datalix_sync.choose_services(source.pk, chosen, seen)


def subscription_rows(source, *, user) -> list[dict]:
    """The subscriptions, with how much of each is in Danbyte. Only what
    ``user`` may see is counted."""
    from api.models import VirtualMachine

    from .models import VirtGuest, VirtNetwork

    vms = rbac.restrict_queryset(
        VirtualMachine.objects.filter(tenant=source.tenant, virt_guests__source=source),
        user, source.tenant, "virtualmachine", "view").values("pk")
    machines: dict = defaultdict(int)
    for subscription in VirtGuest.objects.filter(source=source, vm__in=vms).values_list(
            "facts__subscription_id", flat=True):
        machines[subscription] += 1
    networks: dict = defaultdict(int)
    for key in VirtNetwork.objects.filter(
            source=source, prefix_links__isnull=False).distinct().values_list(
            "ext_key", flat=True):
        networks[key.partition("/")[0]] += 1
    # The state is what Azure said last: without access nobody knows it now.
    return [{"id": s["id"], "name": s["name"], "state": "" if s["gone"] else s["product"],
             "gone": s["gone"], "chosen": s["chosen"],
             "networks": networks[s["id"]], "machines": machines[s["id"]]}
            for s in source.services]


def _labels(source) -> dict[str, str]:
    """``{id: name}`` of the chosen subscriptions, told apart when two have
    the same name."""
    chosen = [s for s in source.services if s.get("chosen")]
    names = [s["name"].casefold() for s in chosen]
    return {s["id"]: s["name"] if names.count(s["name"].casefold()) == 1
            else f"{s['name']} ({s['id'][:8]})" for s in chosen}


# ─── The tenant's prefixes ───────────────────────────────────────────────────


class Space:
    """The tenant's prefixes and which virtual network each belongs to, read
    once and kept up to date while a pass writes."""

    def __init__(self, source):
        from api.models import Prefix

        from .models import VirtPrefixLink

        self.source, self.tenant = source, source.tenant
        #: ``{(vrf, version): [(start, length, prefix)]}``, sorted.
        self.rows: dict = defaultdict(list)
        self.exact: dict = {}
        self.lengths: dict = defaultdict(set)
        for prefix in Prefix.objects.filter(tenant=self.tenant).select_related("status"):
            self._add(prefix)
        for rows in self.rows.values():
            rows.sort(key=lambda r: r[:2])
        #: ``{prefix: {network: name}}`` over every source of the tenant.
        self.owners: dict = defaultdict(dict)
        self.links: dict = defaultdict(dict)
        for link in VirtPrefixLink.objects.filter(
                network__source__tenant=self.tenant).select_related(
                "network", "prefix__vrf", "address"):
            if link.network.ext_key != PUBLIC:
                self.owners[link.prefix_id][link.network_id] = link.network.name
            if link.network.source_id == source.pk:
                self.links[link.network_id][link.ext_key] = link

    def _add(self, prefix, sort=False) -> None:
        try:
            net = ipaddress.ip_network(prefix.cidr, strict=False)
        except ValueError:
            return
        where = (prefix.vrf_id, net.version)
        row = (int(net.network_address), net.prefixlen, prefix)
        if sort:
            rows = self.rows[where]
            rows.insert(bisect.bisect_left(rows, row[:2], key=lambda r: r[:2]), row)
        else:
            self.rows[where].append(row)
        self.exact[(*where, *row[:2])] = prefix
        self.lengths[where].add(net.prefixlen)

    def get(self, vrf_id, cidr: str):
        net = ipaddress.ip_network(cidr)
        return self.exact.get((vrf_id, net.version, int(net.network_address), net.prefixlen))

    def above(self, vrf_id, net) -> list:
        """The prefixes that hold ``net``, itself included, nearest first."""
        where, start, out = (vrf_id, net.version), int(net.network_address), []
        for length in sorted(self.lengths[where], reverse=True):
            if length <= net.prefixlen:
                mask = net.max_prefixlen - length
                prefix = self.exact.get((*where, (start >> mask) << mask, length))
                if prefix is not None:
                    out.append(prefix)
        return out

    def inside(self, vrf_id, net) -> list:
        """The prefixes in ``net``, itself included."""
        rows = self.rows[vrf_id, net.version]
        first = bisect.bisect_left(rows, int(net.network_address), key=lambda r: r[0])
        last = bisect.bisect_right(rows, int(net.broadcast_address), key=lambda r: r[0])
        return [r[2] for r in rows[first:last] if r[1] >= net.prefixlen]

    def link(self, network, item: dict, prefix, *, created: bool, address=None):
        from .models import VirtPrefixLink

        link, _ = VirtPrefixLink.objects.update_or_create(
            network=network, ext_key=item["key"], defaults={
                "prefix": prefix, "created_prefix": created, "address": address})
        self.links[network.pk][item["key"]] = link
        if network.ext_key != PUBLIC:
            self.owners[prefix.pk][network.pk] = network.name
        return link

    def unlink(self, network, key: str) -> None:
        link = self.links[network.pk].pop(key)
        prefix = link.prefix_id
        link.delete()
        if not any(row.prefix_id == prefix for row in self.links[network.pk].values()):
            self.owners[prefix].pop(network.pk, None)


# ─── Which VRF ───────────────────────────────────────────────────────────────


def _taken(space: Space, network, vrf_id, ranges, planned=()) -> tuple[str, str] | None:
    """``(range, name)`` of the first of ``ranges`` that meets another virtual
    network's in this VRF. ``planned`` are ranges proposed but not yet made."""
    for cidr in ranges:
        net = ipaddress.ip_network(cidr)
        for prefix in (*space.above(vrf_id, net), *space.inside(vrf_id, net)):
            for owner, name in space.owners.get(prefix.pk, {}).items():
                if owner != network.pk:
                    return cidr, name
        for where, other, name in planned:
            if where == vrf_id and other.version == net.version and other.overlaps(net):
                return cidr, name
    return None


def _recorded(space: Space, network, vrf_id, ranges) -> str:
    """The first prefix or address that somebody else recorded in ``ranges``
    in this VRF, or "". What is inside a range that is known to be this network's
    is its own."""
    from api.models import IPAddress

    mine = [ipaddress.ip_network(link.prefix.cidr) for link in space.links[network.pk].values()
            if link.prefix.vrf_id == vrf_id]
    for net in sorted(map(ipaddress.ip_network, ranges), key=lambda n: n.prefixlen):
        if any(m.version == net.version and net.subnet_of(m) for m in mine):
            continue
        if found := space.inside(vrf_id, net):
            return str(found[0].cidr)
        address = IPAddress.objects.filter(
            tenant=space.tenant, vrf_id=vrf_id, ip_address__gte=str(net.network_address),
            ip_address__lte=str(net.broadcast_address)).order_by("ip_address").first()
        if address is not None:
            return str(address.ip_address)
        mine.append(net)  # what is inside needs no second look
    return ""


def _home(space: Space, network, ranges=()):
    """The VRF a network is in already: ``(True, vrf)``, else ``(False, None)``.
    Its linked prefixes decide, so a person can move them: the one around the
    first of ``ranges``, else the address space."""
    links = sorted(space.links[network.pk].items(), key=lambda i: (not i[0].startswith("|"), i[0]))
    if not links:
        return False, None
    for net in map(ipaddress.ip_network, ranges):
        for _key, link in links:
            outer = ipaddress.ip_network(link.prefix.cidr)
            if outer.version == net.version and net.subnet_of(outer):
                return True, link.prefix.vrf
    return True, links[0][1].prefix.vrf


def _local_problem(vrf, site) -> str:
    """A VRF that is local to a site is for that site only."""
    if vrf is not None and vrf.owning_site_id and vrf.owning_site_id != getattr(site, "pk", None):
        return f"The VRF {vrf.name} is local to a site, and this isn't there."
    return ""


def _vrf_name(tenant, network) -> str:
    """A free name for the network's own VRF. One that has its name already
    may be something else, so it isn't used."""
    from api.models import VRF

    name = network.name[:60]
    options = [name, f"{name} ({network.facts.get('subscription_name', '')[:30]})"]
    options += [f"{name} ({n})" for n in range(2, 1000)]
    taken = set(VRF.objects.filter(tenant=tenant, name__startswith=name).values_list(
        "name", flat=True))
    return next(o for o in options if o not in taken)


def _own_vrf(source, network, user=None):
    from api.models import VRF

    vrf = VRF.objects.create(
        tenant=source.tenant, name=_vrf_name(source.tenant, network),
        description=f"Azure virtual network {network.name}, synced from «{source.name}»")
    _require(user, source.tenant, "vrf", "add", vrf, "You may not add VRFs.")
    logger.info("created VRF %r", vrf.name)
    return vrf


# ─── Networks ────────────────────────────────────────────────────────────────


def _path(region: str, group: str = "", cluster: str = "", more=()) -> placement.PlacementPath:
    """Where something is, for placement rules. The code of the region is its
    key; a rule or site may have its name too. ``more`` are other names a rule
    for the subscription may have."""
    names = [name] if (name := region_name(region)) != region else []
    return placement.PlacementPath(
        datacenter=region, cluster=cluster, folders=[group] if group else [],
        also={"datacenter": names, "cluster": list(more)}, site_names=names)


def _place(source, region: str, group: str = "", more=()) -> placement.Placement:
    """Where a region is: a rule, the source's site, or a site of its name."""
    from api.models import Site

    path = _path(region, group, more=more)
    rules = [r for r in source.placement_rules.select_related("site", "location")
             if r.site.tenant_id == source.tenant_id]
    by_name = {} if source.site_id else {
        s.name.lower(): s for s in Site.objects.filter(tenant=source.tenant)}
    found = placement.resolve(path, rules, site_by_name=by_name)
    if not found.ok and source.site_id and source.site.tenant_id == source.tenant_id:
        return placement.Placement(source.site, None, "")
    return found


def _description(source, network, item: dict) -> str:
    name = f"{network.name} / {item['subnet']}" if item.get("subnet") else network.name
    return f"{name}, synced from «{source.name}»"


def _add_ranges(space: Space, network, items, vrf, place, user=None) -> int:
    """Link each of ``items`` to its prefix in ``vrf``, and make those that
    aren't there. A prefix that is there stays as it is."""
    from api.models import Prefix
    from api.status_registry import resolve_status

    source, made = space.source, 0
    subnets = {i["cidr"] for i in items if i.get("subnet")}
    subnets |= {str(row.prefix.cidr) for key, row in space.links[network.pk].items()
                if not key.startswith("|")}
    vrf_id = getattr(vrf, "pk", None)
    for item in sorted(items, key=lambda i: bool(i.get("subnet"))):
        prefix = space.get(vrf_id, item["cidr"])
        if prefix is not None:
            _require(user, source.tenant, "prefix", "change", prefix,
                     f"You may not change the prefix {prefix.cidr}.")
            ours = any(row.prefix_id == prefix.pk and row.created_prefix
                       for row in space.links[network.pk].values())
            space.link(network, item, prefix, created=ours)
            continue
        problem = _local_problem(vrf, place.site)
        if problem:
            raise Refused(problem)
        net, leaf = ipaddress.ip_network(item["cidr"]), item["cidr"] in subnets
        prefix = Prefix.objects.create(
            tenant=source.tenant, vrf=vrf, cidr=item["cidr"], site=place.site,
            location=place.location,
            status=resolve_status(source.tenant, "active" if leaf else "container", "prefix"),
            description=_description(source, network, item),
            # Azure always takes the first address of a subnet for itself, as
            # the gateway. The site's own policy has no say.
            gateway=str(net[1]) if leaf and net.version == 4 and net.prefixlen < 31 else None,
            auto_gateway=False)
        _require(user, source.tenant, "prefix", "add", prefix,
                 f"You may not add the prefix {prefix.cidr}.")
        logger.info("created prefix %s for %s", prefix.cidr, network.name)
        space._add(prefix, sort=True)
        space.link(network, item, prefix, created=True)
        made += 1
    return made


def _say_gone(network, detail: dict, before: dict) -> None:
    """The line in the sync log, once: these rows aren't in the change log."""
    if detail["whole"]:
        if not before.get("whole"):
            sync_changes.say(network.name, "virtual network is no longer in Azure")
        return
    told = {p["cidr"] for p in before.get("prefixes", ())}
    for prefix in detail["prefixes"]:
        if prefix["cidr"] not in told:
            sync_changes.say(prefix["cidr"], "no longer in Azure")


def _queue(network, kind: str, detail: dict, now, fresh_changes) -> None:
    """A change about a network. An ignored one comes back when it says
    something else."""
    from .models import VirtChange

    row, created = VirtChange.objects.get_or_create(network=network, kind=kind, defaults={
        "source_id": network.source_id, "detail": detail, "last_seen_at": now})
    if kind == "gone":
        _say_gone(network, detail, {} if created else row.detail)
    if not created:
        if row.detail != detail:
            row.detail, row.ignored = detail, False
        row.last_seen_at = now
        row.save(update_fields=["detail", "ignored", "last_seen_at"])
    fresh_changes.add((network.pk, kind))


def _networks(space: Space, account, now, *, labels, warnings, counts, fresh_changes,
              nowhere) -> dict:
    """Bring the virtual networks in. Returns ``{resource id: VirtNetwork}``.
    ``nowhere`` counts those without a site, per place."""
    from .models import VirtNetwork

    source, auto = space.source, space.source.sync_mode == "auto"
    known = {n.ext_key: n for n in VirtNetwork.objects.filter(source=source).select_related("vrf")}
    out, planned, places = {}, [], {}
    # The oldest first, so that a proposal doesn't change with a new network.
    order = sorted(account["networks"], key=lambda n: (
        known[n["key"]].created_at if n["key"] in known else now, n["id"]))
    for net in order:
        counts["networks"] += 1
        network = known.pop(net["key"], None) or VirtNetwork(source=source, ext_key=net["key"])
        if network.missing_since is not None:
            sync_changes.say(net["name"], "virtual network is in Azure again")
        network.name, network.last_seen_at, network.missing_since = net["name"], now, None
        network.facts = {
            "region": net["region"], "subscription": net["subscription"],
            "subscription_name": labels.get(net["subscription"], ""), "group": net["group"],
            "spaces": [r["cidr"] for r in net["ranges"] if not r["subnet"]],
            "peers": net["peers"], "dns_key": net["dns_key"]}
        network.save()
        out[net["id"]] = network
        warnings.extend(f"{net['name']}: {odd} could not be read" for odd in net["odd"])
        where = (net["region"], net["group"], network.facts["subscription_name"])
        if where not in places:
            places[where] = _place(source, where[0], where[1], (where[2], source.name))
        try:
            with transaction.atomic():
                _one_network(space, network, net["ranges"], places[where], auto, now, planned,
                             counts=counts, fresh_changes=fresh_changes, nowhere=nowhere)
        except Refused as exc:
            space.__init__(source)  # without what was just rolled back
            warnings.append(f"{net['name']}: {exc}")
    public = known.pop(PUBLIC, None)
    chosen = chosen_ids(source)
    for network in known.values():
        links = space.links[network.pk]
        if network.ext_key.partition("/")[0] not in chosen or not links:
            network.delete()  # and its links; the prefixes stay
            continue
        if network.missing_since is None:
            network.missing_since = now
            network.save(update_fields=["missing_since"])
        _queue(network, "gone", {"whole": True, "prefixes": _shown(links)}, now, fresh_changes)
        counts["networks_missing"] += 1
    if public is not None:
        out[PUBLIC] = public
    return out


def _shown(links: dict) -> list[dict]:
    """What a proposal says about ``links``."""
    return [{"key": key, "cidr": str(link.prefix.cidr)} for key, link in sorted(links.items())]


def _one_network(space, network, ranges, place, auto, now, planned, *, counts, fresh_changes,
                 nowhere) -> None:
    source, links = space.source, space.links[network.pk]
    wanted = {r["key"]: r for r in ranges}
    _same_range(space, network, [r for key, r in wanted.items() if key not in links])
    missing = [r for key, r in wanted.items() if key not in links]
    cidrs = [m["cidr"] for m in missing]
    settled, vrf = _home(space, network, cidrs)
    if missing:
        own = not settled and source.vrf_per_network
        if not settled:
            vrf = source.vrf
        vrf_id = getattr(vrf, "pk", None)
        reason, ask, same = "", False, False
        if not own:
            hit = _taken(space, network, vrf_id, cidrs, planned)
            label = vrf_placement.vrf_label(vrf)
            if hit:
                reason = f"{hit[0]} is used by {hit[1]} in {label}"
                own, ask = not settled, settled
            elif found := _recorded(space, network, vrf_id, cidrs):
                reason, ask, same = f"{found} is in {label} already", True, True
        detail = {
            "name": network.name, "region": network.facts["region"], "prefixes": missing,
            "vrf": {"id": None, "name": _vrf_name(source.tenant, network), "new": True} if own
            else {"id": str(vrf_id) if vrf_id else None, "name": vrf_placement.vrf_label(vrf),
                  "new": False}}
        if reason:
            detail["reason"] = reason
        if same:
            detail["same"] = True  # it may be the network that is recorded there
        if ask:
            _queue(network, "match_prefix", detail, now, fresh_changes)
        elif auto:
            if own:
                vrf = _own_vrf(source, network)
            counts["prefixes"] += _add_ranges(space, network, missing, vrf, place)
        else:
            _queue(network, "new_prefix", detail, now, fresh_changes)
            if not own:
                planned += [(vrf_id, ipaddress.ip_network(m["cidr"]), network.name)
                            for m in missing]
    still = {row.prefix_id for key, row in links.items() if key in wanted}
    gone = {key: row for key, row in links.items() if key not in wanted}
    for key in [k for k, row in gone.items() if row.prefix_id in still]:
        gone.pop(key)  # the same range under another name
        space.unlink(network, key)
    if gone:
        _queue(network, "gone", {"whole": False, "prefixes": _shown(gone)}, now, fresh_changes)
    _keep_up(space, network, place, nowhere)


def _same_range(space, network, items) -> None:
    """Link a range that is this network's already: a subnet with a new name,
    or one that takes the whole address space."""
    for item in items:
        row = next((row for row in space.links[network.pk].values()
                    if row.prefix.cidr == item["cidr"]), None)
        if row is None:
            continue
        prefix = row.prefix
        space.link(network, item, prefix, created=row.created_prefix)
        if (item["subnet"] and row.created_prefix and prefix.status_id
                and prefix.status.slug == "container"):
            from api.status_registry import resolve_status

            prefix.status = resolve_status(space.tenant, "active", "prefix")
            prefix.save(update_fields=["status"])


def _keep_up(space, network, place, nowhere) -> None:
    """What the sync still fills in on prefixes it made: a site, once somebody
    has said where the region is."""
    links = list(space.links[network.pk].values())
    mine = [row.prefix for row in links if row.created_prefix and row.prefix.site_id is None]
    if place.ok:
        for prefix in {p.pk: p for p in mine}.values():
            if _local_problem(prefix.vrf, place.site):
                continue
            prefix.site, prefix.location = place.site, place.location
            prefix.save(update_fields=["site", "location"])
    elif mine or not links:
        nowhere["datacenter", network.facts["region"]] += 1
    _settled, vrf = _home(space, network)
    if network.vrf_id != getattr(vrf, "pk", None):
        network.vrf = vrf
        network.save(update_fields=["vrf"])


# ─── Addresses ───────────────────────────────────────────────────────────────


def _address_rows(tenant, addresses) -> dict:
    """``{(vrf, address): row}`` for the addresses that are recorded."""
    from api.models import IPAddress

    wanted, out = sorted(set(addresses)), {}
    for start in range(0, len(wanted), CHUNK):
        for row in IPAddress.objects.filter(
                tenant=tenant, ip_address__in=wanted[start:start + CHUNK]).select_related("prefix"):
            out[row.vrf_id, str(ipaddress.ip_address(row.ip_address))] = row
    return out


def _new_address(space, ip: str, prefix, **values):
    from api.models import IPAddress
    from api.status_registry import resolve_status

    try:
        with transaction.atomic():
            return IPAddress.objects.create(
                tenant=space.tenant, ip_address=ip, prefix=prefix,
                status=resolve_status(space.tenant, "active", "ipaddress"), **values)
    except IntegrityError:
        return None  # somebody added it this moment; the next run finds it


def _subnet_link(space, networks, address: dict):
    """The link of the prefix that ``address`` goes into, or None."""
    network = networks.get(address["network"])
    if network is None:
        return None
    ip = ipaddress.ip_address(address["ip"])
    start = f"{address['subnet']}|"
    for key, link in space.links[network.pk].items():
        if key.startswith(start) and ip in ipaddress.ip_network(link.prefix.cidr):
            return link
    return None


def _cards_of(machine: dict, cards: dict) -> list[dict]:
    """What a machine's row keeps of its cards, so that accepting a change
    needs no new read."""
    out = []
    for card_id in machine["cards"]:
        card = cards.get(card_id)
        if card is None:
            continue
        ips = []
        for ip in card["ips"]:
            network, _, subnet = ip["subnet"].partition("/subnets/")
            ips.append({"key": ip["key"], "ip": ip["ip"], "network": key_of(network),
                        "subnet": subnet, "public": key_of(ip["public"]) if ip["public"] else ""})
        out.append({"name": card["name"], "mac": card["mac"], "ips": ips})
    return out


def _put_addresses(space, guests, warnings, user=None) -> dict:
    """Record the private addresses of ``guests`` that are in Danbyte, each in
    the prefix of its subnet. Returns ``{"ips", "ips_waiting"}``."""
    from api.models import VMInterface

    from .models import VirtNetwork

    guests = [g for g in guests if g.vm_id]
    networks = {n.ext_key: n for n in VirtNetwork.objects.filter(source=space.source)}
    interfaces: dict = defaultdict(dict)
    vm_ids = [g.vm_id for g in guests]
    for start in range(0, len(vm_ids), CHUNK):
        for iface in VMInterface.objects.filter(vm__in=vm_ids[start:start + CHUNK]):
            interfaces[iface.vm_id][iface.name] = iface
            if iface.mac_address:
                interfaces[iface.vm_id][iface.mac_address.lower()] = iface
    rows = _address_rows(
        space.tenant, [ip["ip"] for g in guests for nic in g.nics for ip in nic["ips"]])
    counts, touched, on = {"ips": 0, "ips_waiting": 0}, [], set()
    for guest in guests:
        first = []
        for nic in guest.nics:
            mine = interfaces[guest.vm_id]
            iface = mine.get(nic["mac"]) or mine.get(nic["name"])
            for address in nic["ips"]:
                network = networks.get(address["network"])
                if network is None:
                    warnings.append(f"{guest.vm.name}: {address['ip']} is in a virtual network "
                                    "of a subscription that isn't chosen")
                    continue
                if iface is not None:
                    on.add((network.pk, iface.pk))
                if iface is not None and iface.sync_ignore_ips:
                    continue
                link = _subnet_link(space, networks, address)
                if link is None:
                    counts["ips_waiting"] += 1  # for the network, in the change list
                    continue
                row = _put(space, guest, iface, nic, address["ip"], link.prefix, rows, warnings,
                           touched)
                if row is not None:
                    counts["ips"] += 1
                    first.append(row)
        if first and guest.vm.primary_ip_id is None:
            v4 = [r for r in first if ":" not in str(r.ip_address)]
            guest.vm.primary_ip = (v4 or first)[0]
            guest.vm.save(update_fields=["primary_ip"])
    for row, action in touched:
        if user is not None and not rbac.can_act_on(
                user, space.tenant, "ipaddress", action, row):
            raise Refused(f"You may not assign the address {row.ip_address}.")
    counts["on"] = on
    return counts


def _put(space, guest, iface, nic, ip, prefix, rows, warnings, touched):
    """One address on one machine; None when it is something else's."""
    where = (prefix.vrf_id, ip)
    row = rows.get(where)
    if row is None:
        # A smaller prefix a person made in the subnet comes first.
        nearest = space.above(prefix.vrf_id, ipaddress.ip_network(ip))
        row = _new_address(
            space, ip, nearest[0] if nearest else prefix, assigned_vm=guest.vm,
            assigned_vm_interface=iface, mac_address=nic["mac"],
            description=f"Synced from «{space.source.name}»")
        if row is not None:
            rows[where] = row
            touched.append((row, "add"))
        return row
    if row.assigned_vm_id == guest.vm_id:
        return row
    if row.assigned_vm_id or row.assigned_device_id or row.assigned_interface_id:
        warnings.append(f"{guest.vm.name}: {ip} belongs to something else in Danbyte")
        return None
    row.assigned_vm, row.assigned_vm_interface = guest.vm, iface
    changed = ["assigned_vm", "assigned_vm_interface"]
    if nic["mac"] and not row.mac_address:
        row.mac_address = nic["mac"]
        changed.append("mac_address")
    row.save(update_fields=changed)
    touched.append((row, "change"))
    return row


def _connect(source, on: set) -> None:
    """Which interface is on which virtual network."""
    from .models import VirtNetworkLink

    have = {(row.network_id, row.vm_interface_id): row.pk
            for row in VirtNetworkLink.objects.filter(network__source=source)}
    VirtNetworkLink.objects.filter(pk__in=[
        pk for key, pk in have.items() if key not in on]).delete()
    VirtNetworkLink.objects.bulk_create([
        VirtNetworkLink(network_id=n, vm_interface_id=i) for n, i in sorted(on - set(have))],
        batch_size=1000)


# ─── Public addresses and NAT ────────────────────────────────────────────────


def _public_prefix(space, ip: str):
    """The prefix that holds a public address. ``False`` when that is a virtual
    network's: public ranges can be used inside one, and mean something else."""
    found = space.above(space.source.vrf_id, ipaddress.ip_network(ip))
    if any(space.owners.get(p.pk) for p in found):
        return False
    return found[0] if found else None


def _add_public(space, network, items, rows, warnings, user=None) -> int:
    from api.models import Prefix
    from api.status_registry import resolve_status

    source, made, names = space.source, 0, {}
    for item in items:
        ip = item["cidr"].partition("/")[0]
        if (source.vrf_id, ip) in rows:
            continue
        prefix = _public_prefix(space, ip)
        if prefix is False:
            warnings.append(f"{ip} is in the range of a virtual network now")
            continue
        created = prefix is None
        if created:
            place = _place(source, item.get("region", ""))
            if problem := _local_problem(source.vrf, place.site):
                raise Refused(problem)
            prefix = Prefix.objects.create(
                tenant=source.tenant, vrf=source.vrf, cidr=item["cidr"], site=place.site,
                status=resolve_status(source.tenant, "active", "prefix"), auto_gateway=False,
                description=f"{item['name']}, public address, synced from «{source.name}»")
            _require(user, source.tenant, "prefix", "add", prefix,
                     f"You may not add the prefix {prefix.cidr}.")
            space._add(prefix, sort=True)
        row = _new_address(space, ip, prefix, dns_name=item.get("fqdn", ""),
                           description=f"{item['name']}, synced from «{source.name}»")
        if row is None:
            continue
        _require(user, source.tenant, "ipaddress", "add", row, f"You may not add {ip}.")
        rows[source.vrf_id, ip] = row
        space.link(network, item, prefix, created=created, address=row)
        if row.dns_name:
            names[str(row.pk)] = row.dns_name
        made += 1
    if names:
        _remember_names(network, {**_set_names(network), **names})
    return made


def _set_names(network) -> dict[str, str]:
    """The DNS names the sync set, ``{address id: name}``. Locked, since
    somebody may accept addresses while a sync runs."""
    from .models import VirtNetwork

    return VirtNetwork.objects.select_for_update().values_list(
        "dns_names", flat=True).get(pk=network.pk)


def _remember_names(network, names: dict[str, str]) -> None:
    from .models import VirtNetwork

    VirtNetwork.objects.filter(pk=network.pk).update(dns_names=names)


def _same_name(one: str, other: str) -> bool:
    return one.rstrip(".").casefold() == other.rstrip(".").casefold()


def _follow_names(space, network, items, rows) -> None:
    """Keep the DNS name of public addresses as it is in Azure.

    An empty one is filled in, and one the sync set follows Azure, also to
    nothing. Any other belongs to a person, a DNS server or a DNS check, and
    stays. So does a name that was emptied here after the sync set it: a DNS
    check can clear names, and the two would undo each other at every run."""
    from api.models import IPAddress

    before = _set_names(network)
    names = dict(before)
    for item in items:
        row = rows.get((space.source.vrf_id, item["cidr"].partition("/")[0]))
        if row is None:
            continue
        key, wanted, now = str(row.pk), item["fqdn"], row.dns_name
        last = names.get(key, "")
        if now and not _same_name(now, last):
            names.pop(key, None)  # somebody else's by now
            continue
        if not now and last and _same_name(wanted, last):
            continue
        if not _same_name(now, wanted):
            # As it is this moment: it may have been changed since it was read.
            fresh = IPAddress.objects.select_for_update().filter(
                pk=row.pk, dns_name=now).first()
            if fresh is None:
                continue
            fresh.dns_name = row.dns_name = wanted
            fresh.save(update_fields=["dns_name"])
        if wanted:
            names[key] = wanted
        else:
            names.pop(key, None)
    if old := set(names) - {str(r.pk) for r in rows.values()}:
        kept = IPAddress.objects.filter(tenant=space.tenant, pk__in=old).values_list(
            "pk", flat=True)
        for key in old - {str(pk) for pk in kept}:
            del names[key]
    if names != before:
        _remember_names(network, names)


def _public(space, account, network, now, *, warnings, counts, fresh_changes) -> dict:
    """The public addresses, attached or not. Returns ``{key: row}``."""
    from .models import VirtNetwork

    source, found = space.source, account["addresses"]
    # With the address in the key: a new one on the same resource is another.
    items = [{"key": f"{a['key']}|{a['ip']}", "cidr": str(ipaddress.ip_network(a["ip"])), "name": a["name"],
              "region": a["region"], "fqdn": a["fqdn"]} for a in found]
    for item in [i for i in items if _public_prefix(space, i["cidr"].partition("/")[0]) is False]:
        items.remove(item)
        warnings.append(
            f"{item['name']}: {item['cidr'].partition('/')[0]} is in the range of a virtual "
            f"network in {vrf_placement.vrf_label(source.vrf)}, so it was left out")
    if network is None:
        if not items:
            return {}
        network, _ = VirtNetwork.objects.get_or_create(
            source=source, ext_key=PUBLIC, defaults={"name": PUBLIC_NAME})
    rows = _address_rows(source.tenant, [a["ip"] for a in found])
    counts["public_ips"] = len(items)
    missing = [i for i in items if (source.vrf_id, i["cidr"].partition("/")[0]) not in rows]
    if missing and source.sync_mode == "auto":
        try:
            with transaction.atomic():
                _add_public(space, network, missing, rows, warnings)
        except Refused as exc:
            warnings.append(f"{PUBLIC_NAME}: {exc}")
            space.__init__(source)  # without what was just rolled back
            rows = _address_rows(source.tenant, [a["ip"] for a in found])
    elif missing:
        _queue(network, "new_prefix", {
            "name": PUBLIC_NAME, "prefixes": missing, "vrf": {
                "id": str(source.vrf_id) if source.vrf_id else None,
                "name": vrf_placement.vrf_label(source.vrf), "new": False}}, now, fresh_changes)
    _follow_names(space, network, items, rows)
    links, here = space.links[network.pk], {i["key"] for i in items}
    chosen, gone = chosen_ids(source), {}
    for key in list(links):
        address = links[key].address
        if key.partition("/")[0] not in chosen or address is None:
            space.unlink(network, key)
        elif key not in here:
            gone[key] = links[key]
    if gone:
        _queue(network, "gone", {"whole": False, "prefixes": [
            {"key": k, "cidr": str(row.address.ip_address)} for k, row in sorted(gone.items())]},
            now, fresh_changes)
    return {a["key"]: rows.get((source.vrf_id, a["ip"])) for a in found}


def _nat(space, guests, publics: dict, now) -> int:
    """A 1:1 rule for each card with a public address. As for Cloud Director:
    one the sync made follows Azure and goes with the address."""
    from api.models import NATRule

    from .models import VirtNatLink, VirtNetwork

    source = space.source
    networks = {n.ext_key: n for n in VirtNetwork.objects.filter(source=source)}
    have = {row.ext_key: row for row in VirtNatLink.objects.filter(
        source=source).select_related("rule")}
    inside = _address_rows(source.tenant, [
        ip["ip"] for g in guests for nic in g.nics for ip in nic["ips"] if ip["public"]])
    made, current = 0, set()
    for guest in guests:
        for nic in guest.nics:
            for address in (a for a in nic["ips"] if a["public"] in publics):
                key = f"{guest.ext_id}:{address['key']}"
                current.add(key)
                external = publics[address["public"]]
                link = _subnet_link(space, networks, address)
                internal = link and inside.get((link.prefix.vrf_id, address["ip"]))
                if external is None or not internal or not guest.vm_id:
                    continue
                row = have.get(key)
                if row is None:
                    rule = NATRule.objects.create(
                        tenant=source.tenant, name=f"{guest.vm.name} ({nic['name']})"[:128],
                        kind="static", protocol="any", external_ip=external, internal_ip=internal,
                        description=f"Synced from «{source.name}»")
                    VirtNatLink.objects.create(
                        source=source, ext_key=key, rule=rule, created_rule=True, last_seen_at=now)
                    made += 1
                elif row.created_rule:
                    rule, changed = row.rule, []
                    for field, value in (("external_ip", external), ("internal_ip", internal)):
                        if getattr(rule, f"{field}_id") != value.pk:
                            setattr(rule, field, value)
                            changed.append(field)
                    if changed:
                        rule.save(update_fields=changed)
    for key, row in have.items():
        if key not in current:
            (row.rule if row.created_rule else row).delete()
    return made


# ─── The pass ────────────────────────────────────────────────────────────────


def _keep_os(machine: dict, was: dict) -> None:
    """The name and version of the system from the last read, ``was``, while
    Azure gives neither: it only does for a VM that runs. Not when the VM has
    another image, type of system or system disk since: then it was rebuilt.
    What an older read didn't note can't differ."""
    if machine["os_named"] or not was.get("ostype"):
        return
    if was.get("image", "") == machine["image"] and all(
            was.get(key, machine[key]) == machine[key] for key in ("os_type", "os_disk")):
        machine["os"] = was["ostype"]


def _clusters(source, machines: list[dict], labels: dict) -> dict:
    """``{(subscription, region): (its cluster, the other names it may have)}``.

    A cluster is found by its name. The first version named it after the code
    of the region, so one with that name is used as it is and never made twice.
    A rule may be written for either name."""
    from api.models import Cluster

    names = {}
    for where in {(m["subscription"], m["region"]) for m in machines}:
        label = labels.get(where[0], "")
        names[where] = f"{label} / {where[1]}", f"{label} / {region_name(where[1])}"
    here = set(Cluster.objects.filter(
        tenant=source.tenant, name__in=[old for old, _new in names.values()]).values_list(
        "name", flat=True))
    return {where: (old, [new]) if old in here else (new, [old])
            for where, (old, new) in names.items()}


def _resource(source, machine: dict, labels: dict, cards: dict, clusters: dict) -> dict:
    """A virtual machine as the shared pass wants it."""
    ips = [ip["ip"] for c in machine["cards"] if c in cards for ip in cards[c]["ips"]]
    subscription = labels.get(machine["subscription"], "")
    cluster, other_names = clusters[machine["subscription"], machine["region"]]
    sizes = [d["size"] for d in machine["disks"]]
    facts = {
        "size": machine["size"], "region": machine["region"], "group": machine["group"],
        "subscription": subscription, "subscription_id": machine["subscription"],
        "ostype": machine["os"], "os_type": machine["os_type"], "os_disk": machine["os_disk"],
        "image": machine["image"], "tags": machine["tags"]}
    return {
        "ext_id": machine["key"], "name": machine["name"], "kind": "azure", "node": "",
        "status": machine["power"], "maxcpu": machine["vcpus"],
        "maxmem": machine["memory_mb"] * MB,
        # One size that isn't known makes the sum wrong.
        "maxdisk": sum(sizes) * GB if sizes and all(sizes) else 0,
        "path": _path(machine["region"], machine["group"], cluster,
                      [subscription, source.name, *other_names]),
        "facts": {k: v for k, v in facts.items() if v}, "cluster": cluster,
        "cluster_group": subscription, "group": machine["group"], "group_kind": "other",
        "os_name": machine["os"],
        "detail": {"cluster_group": subscription, "region": machine["region"],
                   "group": machine["group"], "ostype": machine["os"], "ips": ips},
    }


def _interfaces(guest, found, warnings=None) -> tuple[int, list]:
    """``found`` is ``{"cards", "whole"}``. When a card is still missing in the
    answer, nothing here says that its interface is gone."""
    made, seen = _sync_vcloud_interfaces(guest, found["cards"], warnings)
    return made, seen if found["whole"] else []


def _no_ips(*args, **kwargs) -> tuple[int, int]:
    """Addresses need their networks first: :func:`_after_guests`."""
    return 0, 0


def _disks(guest, disks) -> int:
    from api.models import VirtualDisk

    for disk in disks:
        _upsert_disk(guest.vm, disk["key"], name=disk["name"], size_gb=disk["size"] or None,
                     storage=disk["sku"])
    if disks and not _intended(guest.vm):
        VirtualDisk.objects.filter(vm=guest.vm, created_disk=True).exclude(
            key__in=[d["key"] for d in disks]).delete()
    return len(disks)


def _settle(source) -> None:
    """Let go of the machines of subscriptions that are no longer chosen. What
    they are in Danbyte stays."""
    from .models import VirtGuest

    chosen = chosen_ids(source)
    drop = [pk for pk, subscription in VirtGuest.objects.filter(source=source).values_list(
        "pk", "facts__subscription_id") if subscription not in chosen]
    VirtGuest.objects.filter(pk__in=drop).delete()


def _after_guests(source, account, machines, labels, dns, now, *, warnings, counts,
                  fresh_changes, unplaced, unplaced_networks, **_pass) -> None:
    from . import azure_dns
    from .models import VirtGuest

    _settle(source)
    space = Space(source)
    networks = _networks(space, account, now, labels=labels, warnings=warnings, counts=counts,
                         fresh_changes=fresh_changes, nowhere=unplaced_networks)
    unplaced.update(unplaced_networks)
    publics = _public(space, account, networks.pop(PUBLIC, None), now, warnings=warnings,
                      counts=counts, fresh_changes=fresh_changes)
    by_key = {m["key"]: m for m in machines}
    guests = list(VirtGuest.objects.filter(
        source=source, ext_id__in=by_key).select_related("vm__status"))
    changed = []
    for guest in guests:
        cards = _cards_of(by_key[guest.ext_id], account["cards"])
        if guest.nics != cards:
            guest.nics = cards
            changed.append(guest)
        if guest.vm_id:
            if guest.created_vm and guest.vm.status_id is None:
                guest.vm.save(update_fields=_started(guest.vm))
            _fill_platform(guest)
    VirtGuest.objects.bulk_update(changed, ["nics"], batch_size=500)
    done = _put_addresses(space, guests, warnings)
    _connect(source, done.pop("on"))
    counts.update(done)
    if source.sync_nat:
        counts["nat_rules"] = _nat(space, guests, publics, now)
    # After the addresses and their names from Azure: a name in a zone never
    # replaces one of those, it is a difference for a person.
    azure_dns.bring_in(space, dns, now, warnings=warnings, counts=counts)


def _fill_platform(guest) -> None:
    """The platform, when somebody made one for this system and none is set."""
    name = guest.facts.get("ostype", "")
    if name and guest.vm.platform_id is None:
        platform = _platform_known(guest.vm.tenant, name)
        if platform is not None:
            guest.vm.platform = platform
            guest.vm.save(update_fields=["platform"])


def sync_azure(source) -> dict:
    """Read the chosen subscriptions, then bring the inventory in line."""
    from . import azure_dns
    from .models import VirtGuest

    with AzureClient(source, patient=True) as client:
        try:
            listed = client.subscriptions()
            remember_subscriptions(source.pk, listed)
            source.refresh_from_db()
            labels = _labels(source)
            here = {s["id"] for s in listed}
            lost = [name for ext_id, name in labels.items() if ext_id not in here]
            if lost:
                raise VirtAPIError(
                    f"Azure no longer shows {', '.join(sorted(lost)[:5])}. Nothing was changed. "
                    "Give the application its role back, or turn the subscription off here.")
            account = client.read(labels, sync_lanes.progress)
            dns = azure_dns.read(client, source, labels)
        finally:
            keep_log(source, "run", client.log)
    # Reading can take minutes: use the source, and the choice, as it is now.
    source.refresh_from_db()
    if not source.enabled:
        return {"skipped": "gone-or-disabled"}
    if source.vrf_id and source.vrf.tenant_id != source.tenant_id:
        raise VirtAPIError("The Address VRF belongs to another tenant. Choose another one.")
    chosen = chosen_ids(source)
    account["networks"] = [n for n in account["networks"] if n["subscription"] in chosen]
    account["addresses"] = [a for a in account["addresses"] if a["subscription"] in chosen]
    # Machines a scale set makes come and go by themselves. One that is in
    # Danbyte already stays read, or it would look gone.
    tracked, known = set(), {}
    for key, vm_id, facts in VirtGuest.objects.filter(source=source).values_list(
            "ext_id", "vm_id", "facts"):
        known[key] = facts
        if vm_id:
            tracked.add(key)
    here = [m for m in account["machines"] if m["subscription"] in chosen]
    for machine in here:
        _keep_os(machine, known.get(machine["key"]) or {})
    machines = [m for m in here if not m["in_scale_set"] or m["key"] in tracked]
    logger.info("read %d virtual networks, %d virtual machines, %d public addresses",
                len(account["networks"]), len(here), len(account["addresses"]))
    now = timezone.now()
    counts = {"nodes": 0, "vms": 0, "vms_created": 0, "hosts": 0, "interfaces": 0, "ips": 0,
              "ips_skipped": 0, "ips_waiting": 0, "prefixes": 0, "disks": 0, "networks": 0,
              "networks_missing": 0, "public_ips": 0, "pending": 0,
              "scale_sets": account["scale_sets"], "scale_set_vms": len(here) - len(machines),
              "address_blocks": sum(c["blocks"] for c in account["cards"].values())}
    cards = account["cards"]
    details = {m["key"]: {
        "ifaces": {"cards": [cards[c] for c in m["cards"] if c in cards],
                   "whole": all(c in cards for c in m["cards"])},
        # Read by placement rules on an address.
        "ips": [{"mac": cards[c]["mac"], "ips": [i["ip"] for i in cards[c]["ips"]]}
                for c in m["cards"] if c in cards],
        "disks": m["disks"],
    } for m in machines}
    clusters = _clusters(source, machines, labels)
    resources = [_resource(source, m, labels, cards, clusters) for m in machines]
    with cause(CAUSE):
        return _run_pass(
            source, source.name, resources, details, now, counts, _interfaces, _no_ips,
            sync_disks_fn=_disks, extra_warnings=account["warnings"],
            post_fn=partial(_after_guests, source, account, machines, labels, dns, now), label="azure")


# ─── Accepting a change ──────────────────────────────────────────────────────


def _accept_vm(change, user, choice) -> list[str]:
    from api.models import VirtualMachine

    source, guest, detail = change.source, change.guest, change.detail
    _still_free(VirtualMachine, source.tenant, detail.get("name"))
    cluster = _cluster_for(
        source, detail.get("cluster") or source.name, group_name=detail.get("cluster_group", ""))
    apply_change(change)
    vm = guest.vm
    changed = _started(vm)
    place = _place(source, detail.get("region", ""), detail.get("group", ""),
                   (detail.get("cluster_group", ""), source.name))
    _apply_placement(vm, place, changed)
    vm.save(update_fields=changed)
    if source.sync_vm_groups:
        _link_group(source, lambda: cluster, vm, detail.get("group", ""))
    _require(user, source.tenant, "virtualmachine", "add", vm,
             "The virtual machine would be outside your permission scope.")
    _sync_vcloud_interfaces(guest, guest.nics)
    _fill_platform(guest)
    notes: list[str] = []
    done = _put_addresses(Space(source), [guest], notes, user)
    if done["ips_waiting"]:
        notes.append("Its addresses follow when their virtual network is in Danbyte.")
    return notes


def _accept_network(change, user, choice) -> list[str]:
    """``choice`` is None for what was proposed, ``("own", None)`` for a new
    VRF, or ``("vrf", vrf)``, where None is Global."""
    source, network, detail = change.source, change.network, change.detail
    space, notes = Space(source), []
    items = detail["prefixes"]
    if network.ext_key == PUBLIC:
        rows = _address_rows(source.tenant, [i["cidr"].partition("/")[0] for i in items])
        _add_public(space, network, items, rows, notes, user)
        change.delete()
        return notes
    if choice is None:
        if change.kind == "match_prefix":
            raise Refused("Say which VRF this network is in.")
        proposed = detail["vrf"]
        choice = ("own", None) if proposed["new"] else (
            "vrf", _vrf_now(source.tenant, proposed["id"]))
    own, vrf = choice[0] == "own", choice[1]
    cidrs = [i["cidr"] for i in items]
    if own:
        vrf = _own_vrf(source, network, user)
    else:
        hit = _taken(space, network, getattr(vrf, "pk", None), cidrs)
        label = vrf_placement.vrf_label(vrf)
        if hit:
            raise Refused(f"{hit[0]} is used by the virtual network {hit[1]} in {label}. "
                          "Choose another VRF.")
        # What a person made meanwhile isn't taken without asking.
        if change.kind == "new_prefix" and (
                found := _recorded(space, network, getattr(vrf, "pk", None), cidrs)):
            raise Refused(f"{found} is in {label} already. Sync again, then choose the VRF.")
    facts = network.facts
    place = _place(source, facts.get("region", ""), facts.get("group", ""),
                   (facts.get("subscription_name", ""), source.name))
    have = space.links[network.pk]
    _add_ranges(space, network, [i for i in items if i["key"] not in have], vrf, place, user)
    network.vrf = _home(space, network)[1]
    network.save(update_fields=["vrf"])
    change.delete()
    waiting = [g for g in source.guests.filter(vm__isnull=False).select_related("vm")
               if any(ip["network"] == network.ext_key for nic in g.nics for ip in nic["ips"])]
    _put_addresses(space, waiting, notes, user)
    return notes


def _vrf_now(tenant, pk):
    from api.models import VRF

    if pk is None:
        return None
    vrf = VRF.objects.filter(tenant=tenant, pk=pk).first()
    if vrf is None:
        raise Refused("The VRF it was meant for is gone. Sync again.")
    return vrf


def _accept_gone(change, user, choice) -> list[str]:
    """Mark what the sync made as deprecated and let go of it all. Nothing is
    deleted."""
    if change.network_id is None:
        return _accept_gone_vm(change, user, None)
    from api.status_registry import resolve_status

    network, tenant = change.network, change.source.tenant
    keys = [p["key"] for p in change.detail["prefixes"]]
    kept = set(network.prefix_links.exclude(ext_key__in=keys).values_list("prefix_id", flat=True))
    for link in network.prefix_links.filter(ext_key__in=keys).select_related("prefix", "address"):
        marks = [("prefix", link.prefix)] if (
            link.created_prefix and link.prefix_id not in kept) else []
        if link.address is not None:
            marks.append(("ipaddress", link.address))
        for slug, row in marks:
            status = resolve_status(tenant, "deprecated", slug)
            if status is not None and status.slug == "deprecated" and row.status_id != status.pk:
                row.status = status
                row.save(update_fields=["status"])
            _require(user, tenant, slug, "change", row, f"You may not change {row}.")
        link.delete()
    if change.detail.get("whole"):
        network.delete()  # and with it the change
    else:
        change.delete()
    return []


_ACCEPT = {"new_guest": _accept_vm, "new_prefix": _accept_network,
           "match_prefix": _accept_network, "gone": _accept_gone}


def accept(change_id, *, tenant, user=None, choice=None) -> list[str]:
    """Apply one change of an Azure source, with the rights of ``user``.
    Returns what could not be recorded."""
    from .models import VirtChange

    try:
        with cause(CAUSE), transaction.atomic():
            change = VirtChange.objects.select_for_update(of=("self",)).filter(
                pk=change_id, source__tenant=tenant).select_related(
                "source__tenant", "source__vrf", "source__site", "guest", "network").first()
            if change is None:
                raise Gone("This change was already handled.")
            handler = _ACCEPT.get(change.kind)
            if handler is None:  # specs and names: as for every other source
                if change.vm is not None:
                    _require(user, tenant, "virtualmachine", "change", change.vm,
                             "You may not change this virtual machine.")
                apply_change(change)
                return []
            return handler(change, user, choice)
    except IntegrityError:
        raise Refused("Another object took this name meanwhile. Sync again.") from None
