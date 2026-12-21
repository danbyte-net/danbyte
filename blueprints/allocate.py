"""Next-free prefixes, addresses and VLAN IDs for a blueprint
(docs/features/blueprints.md).

Nothing new is invented here. A prefix comes from the free-space code the
prefix ``allocate`` endpoint uses (api.prefix_space), under the same
allocation lock (``lock_holders``: the parent and every prefix above it).
An address comes from the prefix's own next-available rule
(``_next_available_ips``: allocation ranges, the host rule, the VRF), with
the prefix row locked the same way. A VID is the lowest one free in the
VLAN's namespace - its group, else the site - with that group or site row
locked.

Each function returns ``(value, error)``. ``override`` is a value the
person deploying typed instead of the pick: it is checked to be inside and
free, the same way, never trusted.
"""
from __future__ import annotations

import ipaddress

#: Lowest and highest VID.
VID_MIN, VID_MAX = 1, 4094


def next_prefix(parent, length: int, override: str | None = None):
    """``(cidr, error)``: the lowest free ``/length`` in ``parent``."""
    from api import prefix_space as fs
    from api.prefix_space_views import lock_holders

    lock_holders(parent.tenant_id, parent.vrf_id, parent.cidr)
    space = fs.load_spaces(parent.tenant_id, [parent]).get(parent.pk)
    if space is None:
        return None, f"{parent.cidr} is not a network."
    if override:
        try:
            net = ipaddress.ip_network(str(override).strip(), strict=True)
        except ValueError:
            return None, f"{override} is not a network like 10.0.0.0/24."
        if length and net.prefixlen != int(length):
            return None, f"{net} is not a /{length}; this step makes a /{length}."
        if net.version != space.version or not space.is_free(
                int(net.network_address), net.prefixlen) or net.prefixlen <= space.root_len:
            return None, f"{net} is not free in {parent.cidr}."
        return str(net), None
    try:
        fs.check_length(space, length)
    except fs.SpaceError as exc:
        return None, exc.message
    if length == space.root_len:
        return None, f"A /{length} is the whole of {parent.cidr}."
    addr = next(iter(space.candidates(length, "first")), None)
    if addr is None:
        return None, fs.no_room(space, length)
    return fs.cidr_of(addr, length, space.version), None


def next_address(prefix, override: str | None = None):
    """``(address/len, error)``: the next available address in ``prefix``."""
    from api.models import IPAddress, non_host_addresses
    from api.prefix_space_views import lock_holders
    from api.views import _next_available_ips

    lock_holders(prefix.tenant_id, prefix.vrf_id, prefix.cidr)
    net = prefix.network
    if net is None:
        return None, f"{prefix.cidr} is not a network."
    if override:
        text = str(override).strip().split("/")[0]
        try:
            addr = ipaddress.ip_address(text)
        except ValueError:
            return None, f"{override} is not an address."
        taken = IPAddress.objects.filter(tenant_id=prefix.tenant_id, vrf_id=prefix.vrf_id,
                                         ip_address=str(addr)).exists()
        if (addr not in net or addr in set(non_host_addresses(net)) or taken
                or (prefix.allocate_from_ranges and not prefix.in_allocation(str(addr)))):
            return None, f"{addr} is not free in {prefix.cidr}."
        return f"{addr}/{net.prefixlen}", None
    found = _next_available_ips(prefix, count=1)
    if not found:
        return None, f"No free address left in {prefix.cidr}."
    return f"{found[0]}/{net.prefixlen}", None


def next_vid(tenant, site, group, lo: int | None = None, hi: int | None = None,
             override=None):
    """``(vid, error)``: the lowest VID free in ``group`` (within its range),
    or among the site's VLANs without a group, inside ``lo``-``hi``."""
    from api.models import VLAN, Site, VLANGroup

    if group is not None:
        VLANGroup.objects.select_for_update().filter(pk=group.pk).first()
        used = VLAN.objects.filter(tenant=tenant, group=group)
        lo = max(lo or VID_MIN, group.min_vid)
        hi = min(hi or VID_MAX, group.max_vid)
        where = f"group {group.name}"
    else:
        Site.objects.select_for_update().filter(pk=site.pk).first()
        used = VLAN.objects.filter(tenant=tenant, site=site, group__isnull=True)
        lo, hi = lo or VID_MIN, hi or VID_MAX
        where = site.name
    taken = set(used.filter(vlan_id__gte=lo, vlan_id__lte=hi)
                .values_list("vlan_id", flat=True))
    if override not in (None, ""):
        try:
            vid = int(str(override).strip())
        except ValueError:
            return None, f"{override} is not a VID."
        if not lo <= vid <= hi or vid in taken:
            return None, f"VID {vid} is not free in {lo}-{hi} at {where}."
        return vid, None
    for vid in range(lo, hi + 1):
        if vid not in taken:
            return vid, None
    return None, f"No free VID in {lo}-{hi} at {where}."


__all__ = ["next_address", "next_prefix", "next_vid"]
