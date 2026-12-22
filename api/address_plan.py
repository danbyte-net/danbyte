"""A site's address plan: its blocks, what they are split into and for what.

``GET /api/prefixes/site-plan/?site=<id>`` answers the site page's Plan view
(docs/features/prefix-crud.md#address-plan): the site's top-level blocks - prefixes
at the site that no other prefix of the site holds - each with its direct
children, the unsplit space between them as gap rows, and per row its role,
how full it is and the largest free block.

The Sites overview's Address space column (:func:`address_space_by_site`)
reads the same blocks for every site from one query.

Only prefixes the reader may view are named or counted. The free space and
the gaps are computed against every prefix of the tenant and VRF
(``prefix_space.load_spaces``), so space a hidden prefix takes is never
offered as free, as on the prefix pages.
"""
from __future__ import annotations

import ipaddress
from collections import defaultdict

from django.db.models import BooleanField, Count
from django.db.models.expressions import RawSQL

from . import prefix_space as fs

#: Top-level blocks one site lists at most; the rest are counted.
MAX_BLOCKS = 100
#: Gap rows one block lists at most; the rest are counted.
MAX_GAPS = 32
#: Children one block lists at most; the rest are counted.
MAX_CHILDREN = 512
#: Children all the blocks of one site list together at most.
MAX_ROWS = 1024


def _net(cidr):
    try:
        return ipaddress.ip_network(cidr, strict=False)
    except (TypeError, ValueError):
        return None


def _bounds(net) -> tuple[int, int]:
    return int(net.network_address), int(net.broadcast_address)


def nest(rows):
    """``rows`` - ``(key, vrf_id, net)`` - as ``{key: parent key | None}``:
    each row's nearest container among the others of its VRF and family.
    Equal networks never hold each other."""
    out = {}
    groups = defaultdict(list)
    for key, vrf_id, net in rows:
        groups[(vrf_id, net.version)].append((key, net))
    for items in groups.values():
        items.sort(key=lambda r: (int(r[1].network_address), r[1].prefixlen))
        stack: list[tuple] = []
        for key, net in items:
            s, e = _bounds(net)
            while stack and not (stack[-1][1] <= s and e <= stack[-1][2]
                                 and stack[-1][3] < net.prefixlen):
                stack.pop()
            out[key] = stack[-1][0] if stack else None
            stack.append((key, s, e, net.prefixlen))
    return out


def size_label(size: int, width: int) -> str:
    """An address count as prefix lengths: ``/19``, ``/19 + /20``, or the
    nearest length as ``≈/18`` - a /19 less a /24 reads ``≈/19``."""
    if size <= 0:
        return ""
    bits = [b for b in range(size.bit_length() - 1, -1, -1) if size >> b & 1]
    if len(bits) <= 2:
        return " + ".join(f"/{width - b}" for b in bits)
    top = bits[0]
    if 2 * size >= 3 << top:  # nearer the next length up
        top += 1
    return f"≈/{width - top}"


def _union(intervals) -> int:
    total = 0
    cur_s = cur_e = None
    for s, e in sorted(intervals):
        if cur_e is None or s > cur_e + 1:
            if cur_e is not None:
                total += cur_e - cur_s + 1
            cur_s, cur_e = s, e
        elif e > cur_e:
            cur_e = e
    if cur_e is not None:
        total += cur_e - cur_s + 1
    return total


def _free(space) -> list[tuple[int, int]]:
    """The free stretches of ``space``. Used space rounds out to whole /64s
    only above a /64: a /64 holding one /127 is not full."""
    if space.version == 6 and space.root_len == fs.V6_FLOOR:
        return list(fs.gaps(space.lo, space.hi, space.occupied))
    return space.free()


def _free_blocks(space) -> list[tuple[int, int]]:
    """The free space as ``(address, length)`` blocks, lowest first."""
    return [b for s, e in _free(space) for b in fs.aligned_blocks(s, e, space.width)]


# ─── The site page's Plan view ─────────────────────────────────────────────


class SitePlan:
    def __init__(self, request, tenant, visible, site):
        self.request = request
        self.tenant = tenant
        self.visible = visible
        self.site = site

    def build(self) -> dict:
        from .serializers import PrefixRoleMiniSerializer

        self.role_data = PrefixRoleMiniSerializer
        # Plain rows first: only what is listed is read in full, and only for
        # that are spaces, address counts and permissions worked out.
        nets, vrf_of, vrf_names, items = {}, {}, {}, []
        for pk, vrf_id, vrf_name, cidr, role_id in (
            self.visible.filter(site=self.site).order_by()
            .values_list("pk", "vrf_id", "vrf__name", "cidr", "role_id")
        ):
            net = _net(cidr)
            if net is None:
                continue
            nets[pk], vrf_of[pk], vrf_names[pk] = net, vrf_id, vrf_name or ""
            items.append((pk, vrf_id, net, role_id))
        parents = nest([(pk, vrf_id, n) for pk, vrf_id, n, _r in items])
        top = sorted(
            (pk for pk, parent in parents.items() if parent is None),
            key=lambda pk: (vrf_names[pk], nets[pk].version,
                            int(nets[pk].network_address)),
        )
        shown = top[:MAX_BLOCKS]

        inside = self._inside([(vrf_of[pk], nets[pk]) for pk in shown])
        holder = nest([(pk, vrf_of[pk], nets[pk]) for pk in shown]
                      + [r for r in inside if r[0] not in set(shown)])
        by_parent = defaultdict(list)
        for pk, _vrf_id, net in inside:
            nets[pk] = net
            if holder.get(pk) is not None:
                by_parent[holder[pk]].append(pk)
        kids, left = {}, MAX_ROWS
        for pk in shown:
            found = sorted(by_parent.get(pk, []), key=lambda k: int(nets[k].network_address))
            kids[pk] = found[:min(MAX_CHILDREN, left)]
            left -= len(kids[pk])

        rows = {p.pk: p for p in (
            self.visible.filter(pk__in=shown + [k for v in kids.values() for k in v])
            .select_related("role", "vlan", "vrf", "status", "site")
            .prefetch_related(None)
        )}
        listed = list(rows.values())
        spaces = fs.load_spaces(self.tenant.pk, listed)
        ip_n = self._ip_counts(listed)
        may = self._permissions(listed)

        def row(pk):
            return self._row(rows[pk], nets[pk], spaces, ip_n, may, pk in by_parent)

        out = []
        for pk in shown:
            if pk not in rows:
                continue  # deleted since the first read
            block = row(pk)
            children = [row(k) for k in kids[pk] if k in rows]
            space = spaces.get(pk)
            # A host prefix has nothing to split.
            gaps = (_free_blocks(space)
                    if space is not None and space.root_len < space.width else [])
            children += [{
                "kind": "gap",
                "cidr": fs.cidr_of(a, ln, space.version),
                "prefixlen": ln,
                "family": space.version,
                "whole": ln == space.root_len,
            } for a, ln in gaps[:MAX_GAPS]]
            children.sort(key=lambda r: int(_net(r["cidr"]).network_address))
            block["children"] = children
            block["children_more"] = len(by_parent.get(pk, [])) - len(kids[pk])
            block["gaps_more"] = max(0, len(gaps) - MAX_GAPS)
            out.append(block)
        return {
            "site": {"id": str(self.site.pk), "name": self.site.name},
            "blocks": out,
            "blocks_more": len(top) - len(shown),
            "unlabelled": bool(items) and _summary(items, {})["unlabelled"],
        }

    def _inside(self, blocks) -> list[tuple]:
        """``(pk, vrf_id, net)`` of the visible prefixes strictly inside the
        ``(vrf_id, net)`` blocks, in their VRFs."""
        if not blocks:
            return []
        cidrs = sorted({str(n) for _v, n in blocks})
        qs = (
            self.visible.filter(fs._vrf_q({v for v, _n in blocks})).order_by()
            .annotate(_ap_in=RawSQL('"api_prefix"."cidr"::inet << ANY(%s::inet[])', (cidrs,),
                                    output_field=BooleanField()))
            .filter(_ap_in=True)
            .values_list("pk", "vrf_id", "cidr")
        )
        return [(pk, vrf_id, n) for pk, vrf_id, cidr in qs
                if (n := _net(cidr)) is not None]

    def _ip_counts(self, rows) -> dict:
        from .models import IPAddress

        if not rows:
            return {}
        return dict(
            IPAddress.objects.filter(prefix_id__in=[p.pk for p in rows]).order_by()
            .values("prefix_id").annotate(n=Count("*")).values_list("prefix_id", "n")
        )

    def _permissions(self, rows) -> dict:
        """``{pk: {change, add_child}}`` for the reader, in a query or two."""
        from auth_api import rbac

        from .models import Prefix
        from .serializers import PrefixSerializer

        user = self.request.user
        pks = [p.pk for p in rows]
        out = {pk: {"change": False, "add_child": False} for pk in pks}
        if not pks:
            return out
        if user.is_superuser:
            for v in out.values():
                v.update(change=True, add_child=True)
            return out
        filt = rbac.row_filter(user, self.tenant, "prefix", "change")
        if filt is True:
            changeable = set(pks)
        elif filt is None:
            changeable = set()
        else:
            changeable = set(Prefix.objects.filter(pk__in=pks).filter(filt)
                             .values_list("pk", flat=True))
        sites = rbac.site_scope(user, self.tenant, "prefix", "add")
        if sites is None:
            addable = set(pks)
        elif not sites:
            addable = set()
        else:
            blocked = PrefixSerializer._blocked_parents(self.tenant, rows, sites)
            addable = set(pks) - blocked
        for pk in pks:
            out[pk] = {"change": pk in changeable, "add_child": pk in addable}
        return out

    def _row(self, p, net, spaces, ip_n, may, has_children) -> dict:
        space = spaces.get(p.pk)
        used = by = largest = None
        if space is not None and (has_children or space.occupied):
            largest = min((ln for _a, ln in _free_blocks(space)), default=None)
            largest = f"/{largest}" if largest is not None else None
        if has_children and space is not None:
            whole = space.hi - space.lo + 1
            free = sum(e - s + 1 for s, e in _free(space))
            used = round(100 * (whole - free) / whole, 1)
            by = "prefixes"
        if by is None:
            pct = p.utilisation_with(ip_n.get(p.pk, 0))
            if pct is not None:
                used, by = pct, "addresses"
        can = may.get(p.pk, {"change": False, "add_child": False})
        return {
            "kind": "prefix",
            "id": str(p.pk),
            "cidr": p.cidr,
            "family": net.version,
            "prefixlen": net.prefixlen,
            "vrf": {"id": str(p.vrf_id), "name": p.vrf.name} if p.vrf_id else None,
            "site": ({"id": str(p.site_id), "name": p.site.name}
                     if p.site_id and p.site_id != self.site.pk else None),
            "site_id": str(p.site_id) if p.site_id else None,
            "role": self.role_data(p.role).data if p.role_id else None,
            "status": ({"id": str(p.status_id), "name": p.status.name,
                        "color": p.status.color} if p.status_id else None),
            "vlan": ({"id": str(p.vlan_id), "vlan_id": p.vlan.vlan_id, "name": p.vlan.name}
                     if p.vlan_id else None),
            "description": p.description,
            "used_pct": used,
            "used_by": by,
            "largest_free": largest,
            "permissions": {
                "change": can["change"],
                "add_child": can["add_child"] and net.prefixlen < net.max_prefixlen,
            },
        }


# ─── The Sites overview's Address space column ─────────────────────────────


def address_space_by_site(visible) -> dict:
    """``{site id: summary}`` from the visible prefixes at a site, one query
    for every site, plus one for the roles they carry. A summary names the
    site's top-level blocks, how much of them is split into smaller
    prefixes, each role's share and whether any space has no role."""
    from .models import PrefixRole

    rows = list(
        visible.filter(site__isnull=False).order_by()
        .values_list("pk", "site_id", "vrf_id", "cidr", "role_id")
    )
    by_site = defaultdict(list)
    role_ids = set()
    for pk, site_id, vrf_id, cidr, role_id in rows:
        n = _net(cidr)
        if n is None:
            continue
        by_site[site_id].append((pk, vrf_id, n, role_id))
        if role_id:
            role_ids.add(role_id)
    roles = {
        r["id"]: r for r in PrefixRole.objects.filter(pk__in=role_ids)
        .values("id", "name", "color", "weight")
    } if role_ids else {}

    out = {}
    for site_id, items in by_site.items():
        out[site_id] = _summary(items, roles)
    return out


def _summary(items, roles) -> dict:
    """One site's ``(pk, vrf id, network, role id)`` rows summed up. Each VRF
    is its own address space, so every figure is worked out per VRF and
    family and then added up; the share split is IPv4's where the site has
    IPv4, since the two families do not add up."""
    groups = defaultdict(list)
    for pk, vrf_id, n, role_id in items:
        groups[(vrf_id, n.version)].append((pk, n, role_id))
    blocks = []
    whole, split = defaultdict(int), defaultdict(int)
    sizes = {4: defaultdict(int), 6: defaultdict(int)}
    unlabelled = False
    for (_vrf_id, version), rows in groups.items():
        parent = nest([(pk, None, n) for pk, n, _r in rows])
        tops = [n for pk, n, _r in rows if parent[pk] is None]
        blocks += tops
        total = sum(n.num_addresses for n in tops)
        whole[version] += total
        split[version] += _union(_bounds(n) for pk, n, _r in rows if parent[pk] is not None)
        # An address counts for its most specific labelled prefix only.
        labelled = {pk: (n, r) for pk, n, r in rows if r}
        holder = nest([(pk, None, n) for pk, (n, _r) in labelled.items()])
        covered = 0
        for pk, (n, role_id) in labelled.items():
            sizes[version][role_id] += n.num_addresses
            up = holder[pk]
            if up is None:
                covered += n.num_addresses
            else:
                sizes[version][labelled[up][1]] -= n.num_addresses
        unlabelled = unlabelled or covered < total
    blocks.sort(key=lambda n: (n.version, int(n.network_address)))
    family = 4 if whole[4] else 6

    out_roles = []
    for version, width in ((4, 32), (6, 128)):
        for rid, size in sizes[version].items():
            r = roles.get(rid)
            if r is None or size <= 0 or (version == 6 and sizes[4].get(rid, 0) > 0):
                continue
            out_roles.append({
                "id": str(rid), "name": r["name"], "color": r["color"],
                "size": size_label(size, width),
                "_sort": (version, -size, r["weight"], r["name"]),
            })
    out_roles.sort(key=lambda r: r.pop("_sort"))
    return {
        "first": str(blocks[0]) if blocks else None,
        "blocks": len(blocks),
        "family": family,
        "used_pct": round(100 * split[family] / whole[family], 1) if whole[family] else None,
        "roles": out_roles,
        "unlabelled": unlabelled,
    }
