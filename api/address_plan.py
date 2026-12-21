"""A site's address plan: its blocks, what they are split into and for what.

``GET /api/prefixes/site-plan/?site=<id>`` answers the site page's Plan view
(docs/ipam/prefixes.md#address-plan): the site's top-level blocks - prefixes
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

#: Gap rows one block lists at most; the rest are counted.
MAX_GAPS = 32
#: Children one block lists at most; the rest are counted.
MAX_CHILDREN = 512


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
    nearest length below it as ``≈/18``."""
    if size <= 0:
        return ""
    bits = [b for b in range(size.bit_length() - 1, -1, -1) if size >> b & 1]
    if len(bits) <= 2:
        return " + ".join(f"/{width - b}" for b in bits)
    return f"≈/{width - bits[0]}"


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
        at_site = list(
            self.visible.filter(site=self.site)
            .select_related("role", "vlan", "vrf", "status")
        )
        nets = {p.pk: _net(p.cidr) for p in at_site}
        at_site = [p for p in at_site if nets[p.pk] is not None]
        parents = nest([(p.pk, p.vrf_id, nets[p.pk]) for p in at_site])
        blocks = [p for p in at_site if parents[p.pk] is None]
        blocks.sort(key=lambda p: (p.vrf.name if p.vrf_id else "", nets[p.pk].version,
                                   int(nets[p.pk].network_address)))

        inside = self._inside(blocks)
        rows = [(b.pk, b.vrf_id, nets[b.pk]) for b in blocks]
        rows += [(p.pk, p.vrf_id, n) for p, n in inside]
        holder = nest(rows)
        by_parent = defaultdict(list)
        for p, n in inside:
            parent = holder.get(p.pk)
            if parent is not None:
                by_parent[parent].append((p, n))
        children = {b.pk: sorted(by_parent.get(b.pk, []),
                                 key=lambda r: int(r[1].network_address))
                    for b in blocks}
        listed = blocks + [p for b in blocks for p, _n in children[b.pk]]
        spaces = fs.load_spaces(self.tenant.pk, listed)
        ip_n = self._ip_counts(listed)
        may = self._permissions(listed)
        nested = {p.pk for p, _n in inside} | {b.pk for b in blocks}
        has_kids = {holder[k] for k in nested if holder.get(k) is not None}

        out = []
        unlabelled = False
        for b in blocks:
            row = self._row(b, nets[b.pk], spaces, ip_n, may, b.pk in has_kids)
            kids = children[b.pk]
            items = [self._row(p, n, spaces, ip_n, may, p.pk in has_kids)
                     for p, n in kids[:MAX_CHILDREN]]
            space = spaces.get(b.pk)
            gaps = space.blocks() if space is not None else []
            items += [{
                "kind": "gap",
                "cidr": fs.cidr_of(a, ln, space.version),
                "prefixlen": ln,
                "family": space.version,
                "whole": ln == space.root_len,
            } for a, ln in gaps[:MAX_GAPS]]
            items.sort(key=lambda r: int(_net(r["cidr"]).network_address))
            row["children"] = items
            row["children_more"] = max(0, len(kids) - MAX_CHILDREN)
            row["gaps_more"] = max(0, len(gaps) - MAX_GAPS)
            if b.role_id is None and (gaps or any(r["role"] is None for r in items
                                                  if r["kind"] == "prefix")):
                unlabelled = True
            out.append(row)
        return {
            "site": {"id": str(self.site.pk), "name": self.site.name},
            "blocks": out,
            "unlabelled": unlabelled,
        }

    def _inside(self, blocks):
        """The visible prefixes strictly inside the blocks, in their VRFs."""
        if not blocks:
            return []
        cidrs = sorted({b.cidr for b in blocks})
        vrfs = {b.vrf_id for b in blocks}
        qs = (
            self.visible.filter(fs._vrf_q(vrfs))
            .annotate(_ap_in=RawSQL('"api_prefix"."cidr"::inet << ANY(%s::inet[])', (cidrs,),
                                    output_field=BooleanField()))
            .filter(_ap_in=True)
            .select_related("role", "vlan", "vrf", "status", "site")
        )
        out = []
        for p in qs:
            n = _net(p.cidr)
            if n is not None:
                out.append((p, n))
        return out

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
        if has_children and space is not None:
            whole = space.hi - space.lo + 1
            free = sum(e - s + 1 for s, e in space.free())
            used = round(100 * (whole - free) / whole, 1) if whole else None
            by = "prefixes"
            got = space.largest()
            largest = f"/{got}" if got is not None else None
        elif space is not None and space.occupied:
            got = space.largest()
            largest = f"/{got}" if got is not None else None
        if by is None:
            pct = p.utilisation_with(ip_n.get(p.pk, 0))
            if pct is not None:
                used, by = pct, "addresses"
        return {
            "kind": "prefix",
            "id": str(p.pk),
            "cidr": p.cidr,
            "family": net.version,
            "prefixlen": net.prefixlen,
            "vrf": {"id": str(p.vrf_id), "name": p.vrf.name} if p.vrf_id else None,
            "site": ({"id": str(p.site_id), "name": p.site.name}
                     if p.site_id and p.site_id != self.site.pk else None),
            "role": self.role_data(p.role).data if p.role_id else None,
            "status": ({"id": str(p.status_id), "name": p.status.name,
                        "color": p.status.color} if p.status_id else None),
            "vlan": ({"id": str(p.vlan_id), "vlan_id": p.vlan.vlan_id, "name": p.vlan.name}
                     if p.vlan_id else None),
            "description": p.description,
            "used_pct": used,
            "used_by": by,
            "largest_free": largest,
            "permissions": may.get(p.pk, {"change": False, "add_child": False}),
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
    parent = nest([(pk, vrf_id, n) for pk, vrf_id, n, _r in items])
    blocks = sorted(
        (n for pk, _v, n, _r in items if parent[pk] is None),
        key=lambda n: (n.version, int(n.network_address)),
    )
    family = 4 if any(n.version == 4 for n in blocks) else 6
    width = 32 if family == 4 else 128
    fam = [(pk, n, r) for pk, _v, n, r in items if n.version == family]
    whole = sum(n.num_addresses for n in blocks if n.version == family)
    split = _union(_bounds(n) for pk, n, _r in fam if parent[pk] is not None)
    labelled = _union(_bounds(n) for _pk, n, r in fam if r)
    per_role = defaultdict(list)
    for _pk, n, r in fam:
        if r:
            per_role[r].append(_bounds(n))
    out_roles = []
    for rid, spans in per_role.items():
        r = roles.get(rid)
        if r is None:
            continue
        size = _union(spans)
        out_roles.append({
            "id": str(rid), "name": r["name"], "color": r["color"],
            "size": size_label(size, width), "_sort": (-size, r["weight"], r["name"]),
        })
    out_roles.sort(key=lambda r: r.pop("_sort"))
    blocks_family = [str(n) for n in blocks]
    return {
        "first": blocks_family[0] if blocks_family else None,
        "blocks": len(blocks),
        "family": family,
        "used_pct": round(100 * split / whole, 1) if whole else None,
        "roles": out_roles,
        "unlabelled": labelled < whole,
    }

