"""A site's address plan: its blocks, what they are split into and for what.

``GET /api/prefixes/site-plan/?site=<id>`` answers the site page's Plan view
(docs/features/prefix-crud.md#address-plan): the site's top-level blocks - prefixes
at the site that no other prefix of the site holds - each with its direct
children, the unsplit space between them as gap rows, and per row its role,
how full it is and the largest free block.

The site map (docs/features/prefix-crud.md#site-map) draws the same answer:
``groups`` joins the blocks that touch, ``nested`` names the labels below a
block's children, ``totals`` adds the whole site up.

The Sites overview's Address space column (:func:`address_space_by_site`)
reads the same blocks for every site from one query.

A prefix with the built-in Reserved status is a marker for a later extension:
it is listed, but left out of every split share, free figure and role size,
and offers no child.

Only prefixes the reader may view are named or counted. The free space and
the gaps are computed against every prefix of the tenant and VRF
(``prefix_space.load_spaces``), so space a hidden prefix takes is never
offered as free, as on the prefix pages.
"""
from __future__ import annotations

import ipaddress
from bisect import bisect_left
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
#: Labelled prefixes below the children one site lists at most.
MAX_NESTED = 128
#: The built-in status that holds a block for later. Statuses are matched by
#: slug, as ``container`` is (prefix_space.is_container): the name is the
#: tenant's to change.
RESERVED = "reserved"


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


def _merge(nets) -> list[tuple[int, int]]:
    """The outermost of ``nets`` (one family), as sorted bounds."""
    return _outermost(_bounds(n) for n in nets)


def _outermost(bounds) -> list[tuple[int, int]]:
    """The outermost of ``bounds``, which nest or are disjoint, sorted."""
    out: list[tuple[int, int]] = []
    for s, e in sorted(bounds, key=lambda b: (b[0], -b[1])):
        if not out or s > out[-1][1]:
            out.append((s, e))
    return out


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
        self.held = defaultdict(list)  # (vrf, version) -> reserved networks
        self.count = defaultdict(int)  # visible prefixes inside a prefix
        # Plain rows first: only what is listed is read in full, and only for
        # that are spaces, address counts and permissions worked out.
        nets, vrf_of, vrf_names, items = {}, {}, {}, []
        for pk, vrf_id, vrf_name, cidr, role_id, status in (
            self.visible.filter(site=self.site).order_by()
            .values_list("pk", "vrf_id", "vrf__name", "cidr", "role_id", "status__slug")
        ):
            net = _net(cidr)
            if net is None:
                continue
            nets[pk], vrf_of[pk], vrf_names[pk] = net, vrf_id, vrf_name or ""
            items.append((pk, vrf_id, net, role_id, status == RESERVED))
        parents = nest([row[:3] for row in items])
        top = sorted(
            (pk for pk, parent in parents.items() if parent is None),
            key=lambda pk: (vrf_names[pk], str(vrf_of[pk] or ""), nets[pk].version,
                            int(nets[pk].network_address)),
        )
        shown = top[:MAX_BLOCKS]

        inside = self._inside([(vrf_of[pk], nets[pk]) for pk in shown])
        is_block = set(shown)
        holder = nest([(pk, vrf_of[pk], nets[pk]) for pk in shown]
                      + [r[:3] for r in inside if r[0] not in is_block])
        by_parent, marked = defaultdict(list), []
        for pk, vrf_id, net, role_id, reserved in inside:
            nets[pk] = net
            if reserved:
                self.held[(vrf_id, net.version)].append(net)
            up = holder.get(pk)
            if up is None:
                continue
            by_parent[up].append(pk)
            if up not in is_block and (role_id or reserved):
                marked.append(pk)
            while up is not None:
                self.count[up] += 1
                up = holder.get(up)
        for held in self.held.values():
            held.sort(key=_bounds)
        kids, left = {}, MAX_ROWS
        for pk in shown:
            found = sorted(by_parent.get(pk, []), key=lambda k: int(nets[k].network_address))
            kids[pk] = found[:min(MAX_CHILDREN, left)]
            left -= len(kids[pk])
        # The labels below the children, largest first.
        marked.sort(key=lambda k: (nets[k].prefixlen, int(nets[k].network_address)))
        below = marked[:min(MAX_NESTED, left)]

        rows = {p.pk: p for p in (
            self.visible.filter(
                pk__in=shown + [k for v in kids.values() for k in v] + below)
            .select_related("role", "vlan", "vrf", "status", "site")
            .prefetch_related(None)
        )}
        listed = list(rows.values())
        spaces = fs.load_spaces(self.tenant.pk, listed)
        ip_n = self._ip_counts(listed)
        may = self._permissions(listed)
        nested = defaultdict(list)
        for pk in below:
            up = holder[pk]
            while up not in is_block:
                up = holder[up]
            nested[up].append(pk)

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
                    if space is not None and space.root_len < space.width
                    and not block["reserved"] else [])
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
            block["nested"] = [row(k) for k in nested[pk] if k in rows]
            out.append(block)
        return {
            "site": {"id": str(self.site.pk), "name": self.site.name},
            "blocks": out,
            "blocks_more": len(top) - len(shown),
            "groups": _groups([pk for pk in shown if pk in rows], vrf_of, nets, vrf_names),
            **self._totals(items, [(pk, vrf_of[pk], nets[pk]) for pk in top], shown,
                           spaces, ip_n),
        }

    def _totals(self, items, tops, shown, spaces, ip_n) -> dict:
        """The whole site added up, blocks past the listed ones included:
        per family its size, the share split, what is free and what is
        reserved, and each role's size. Reserved space is only in
        ``reserved``."""
        if not items:
            return {"unlabelled": False, "totals": [], "roles": []}
        summary = _summary(items, _roles({r[3] for r in items if r[3]}))
        holds = [r for r in items if r[4]]
        held = {r[0] for r in holds}
        occupied, busy = {}, {pk for pk, n in ip_n.items() if n}
        if len(tops) > len(shown):
            occupied = self._occupied(tops)
            busy |= self._with_addresses([pk for pk, _v, _n in tops])
        size, split, free, reserved = (defaultdict(int) for _ in range(4))
        for pk, vrf_id, net in tops:
            whole = net.num_addresses
            if pk in held:
                reserved[net.version] += whole
                continue
            space = spaces.get(pk) or occupied_space(net, occupied.get((vrf_id, net.version)))
            room = sum(e - s + 1 for s, e in _free(space))
            hold = self._held_in(vrf_id, net)
            if pk not in spaces:  # past the listed blocks: the site's own rows
                hold = sum(e - s + 1 for s, e in _merge(
                    r[2] for r in holds if r[1] == vrf_id
                    and r[2].version == net.version and r[2] != net and r[2].subnet_of(net)))
            reserved[net.version] += hold
            size[net.version] += whole - hold
            split[net.version] += max(0, whole - room - hold)
            # An unsplit block with addresses on it is in use, not free.
            if space.occupied or (pk not in busy and net.num_addresses > 1):
                free[net.version] += room
        return {
            "unlabelled": summary["unlabelled"],
            "roles": summary["roles"],
            "totals": [{
                "family": v,
                "size": size_label(size[v], width),
                "split_pct": round(100 * split[v] / size[v], 1) if size[v] else None,
                "free": size_label(free[v], width),
                "reserved": size_label(reserved[v], width),
            } for v, width in ((4, 32), (6, 128)) if size[v] or reserved[v]],
        }

    def _occupied(self, tops) -> dict:
        """What takes space inside every block, visible or not, as sorted
        bounds per VRF and family."""
        out = defaultdict(list)
        for vrf_id, cidr in fs.prefixes_inside(
            self.tenant.pk, {v for _pk, v, _n in tops}, sorted({str(n) for _pk, _v, n in tops}),
        ).values_list("vrf_id", "cidr"):
            if (n := _net(cidr)) is not None:
                out[(vrf_id, n.version)].append(_bounds(n))
        for rows in out.values():
            rows.sort()
        return out

    def _with_addresses(self, pks) -> set:
        from .models import IPAddress

        return set(IPAddress.objects.filter(prefix_id__in=pks).order_by()
                   .values_list("prefix_id", flat=True).distinct())

    def _held_in(self, vrf_id, net) -> int:
        """Addresses the visible reserved prefixes strictly inside ``net``
        hold."""
        held = self.held.get((vrf_id, net.version))
        if not held:
            return 0
        first, last = _bounds(net)
        found = []
        for n in held[bisect_left(held, first, key=lambda h: _bounds(h)[0]):]:
            if int(n.network_address) > last:
                break
            if n.prefixlen > net.prefixlen:
                found.append(n)
        return sum(e - s + 1 for s, e in _merge(found))

    def _inside(self, blocks) -> list[tuple]:
        """``(pk, vrf_id, net, role id, reserved)`` of the visible prefixes
        strictly inside the ``(vrf_id, net)`` blocks, in their VRFs."""
        if not blocks:
            return []
        cidrs = sorted({str(n) for _v, n in blocks})
        qs = (
            self.visible.filter(fs._vrf_q({v for v, _n in blocks})).order_by()
            .annotate(_ap_in=RawSQL('"api_prefix"."cidr"::inet << ANY(%s::inet[])', (cidrs,),
                                    output_field=BooleanField()))
            .filter(_ap_in=True)
            .values_list("pk", "vrf_id", "cidr", "role_id", "status__slug")
        )
        return [(pk, vrf_id, n, role_id, status == RESERVED)
                for pk, vrf_id, cidr, role_id, status in qs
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
        from .views import _space_map_spans

        space = spaces.get(p.pk)
        reserved = bool(p.status_id and p.status.slug == RESERVED)
        used = by = largest = None
        if reserved:
            by = "reserved"
        elif space is not None and (has_children or space.occupied):
            largest = min((ln for _a, ln in _free_blocks(space)), default=None)
            largest = f"/{largest}" if largest is not None else None
        if has_children and space is not None and not reserved:
            hold = self._held_in(p.vrf_id, net)
            whole = space.hi - space.lo + 1 - hold
            free = sum(e - s + 1 for s, e in _free(space))
            used = round(100 * max(0, whole - free) / whole, 1) if whole else None
            by = "prefixes"
        if by is None:
            pct = p.utilisation_with(ip_n.get(p.pk, 0))
            if pct is not None:
                used, by = pct, "addresses"
        taken = []
        if space is not None and space.occupied:
            taken = _space_map_spans(_outermost(space.occupied), space.lo, space.hi - space.lo + 1)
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
            "used_by": None if reserved else by,
            "reserved": reserved,
            # What is in it: the prefixes the reader may view, whether nothing
            # is, and where the taken stretches sit ([start, end, share]).
            "prefixes": self.count.get(p.pk, 0),
            "empty": not taken and not ip_n.get(p.pk),
            "spans": taken,
            "largest_free": largest,
            "permissions": {
                "change": can["change"],
                "add_child": (can["add_child"] and not reserved
                              and net.prefixlen < net.max_prefixlen),
            },
        }


def occupied_space(net, bounds) -> fs.Space:
    """``net`` as a Space holding those of the sorted ``bounds`` inside it."""
    first, last = _bounds(net)
    rows = bounds or []
    found = []
    for s, e in rows[bisect_left(rows, (first, first)):]:
        if s > last:
            break
        if e <= last and (s, e) != (first, last):
            found.append((s, e))
    return fs.Space(parent=None, version=net.version, lo=first, hi=last,
                    root_len=net.prefixlen, occupied=found)


def _groups(blocks, vrf_of, nets, vrf_names) -> list[dict]:
    """Runs of ``blocks`` (in address order) that touch, in one VRF."""
    out, last = [], None
    for pk in blocks:
        net = nets[pk]
        key = (vrf_of[pk], net.version)
        start, end = _bounds(net)
        if last is None or last != (key, start - 1):
            out.append({
                "vrf": ({"id": str(vrf_of[pk]), "name": vrf_names[pk]}
                        if vrf_of[pk] else None),
                "family": net.version,
                "first": str(net.network_address),
                "blocks": [],
                "_size": 0,
            })
        group = out[-1]
        group["last"] = str(net.broadcast_address)
        group["blocks"].append(str(pk))
        group["_size"] += net.num_addresses
        last = (key, end)
    for group in out:
        group["size"] = size_label(group.pop("_size"), 32 if group["family"] == 4 else 128)
    return out


# ─── The Sites overview's Address space column ─────────────────────────────


def address_space_by_site(visible) -> dict:
    """``{site id: summary}`` from the visible prefixes at a site, one query
    for every site, plus one for the roles they carry. A summary names the
    site's top-level blocks, how much of them is split into smaller
    prefixes, each role's share and whether any space has no role."""
    rows = list(
        visible.filter(site__isnull=False).order_by()
        .values_list("pk", "site_id", "vrf_id", "cidr", "role_id", "status__slug")
    )
    by_site = defaultdict(list)
    role_ids = set()
    for pk, site_id, vrf_id, cidr, role_id, status in rows:
        n = _net(cidr)
        if n is None:
            continue
        by_site[site_id].append((pk, vrf_id, n, role_id, status == RESERVED))
        if role_id:
            role_ids.add(role_id)
    roles = _roles(role_ids)

    out = {}
    for site_id, items in by_site.items():
        out[site_id] = _summary(items, roles)
    return out


def _roles(ids) -> dict:
    from .models import PrefixRole

    if not ids:
        return {}
    return {r["id"]: r for r in PrefixRole.objects.filter(pk__in=ids)
            .values("id", "name", "color", "weight")}


def _summary(items, roles) -> dict:
    """One site's ``(pk, vrf id, network, role id, reserved)`` rows summed up.
    Reserved space is out of every figure but ``reserved``. Each VRF
    is its own address space, so every figure is worked out per VRF and
    family and then added up; the share split is IPv4's where the site has
    IPv4, since the two families do not add up."""
    groups = defaultdict(list)
    for pk, vrf_id, n, role_id, reserved in items:
        groups[(vrf_id, n.version)].append((pk, n, role_id, reserved))
    blocks = []
    whole, split, held = defaultdict(int), defaultdict(int), defaultdict(int)
    sizes = {4: defaultdict(int), 6: defaultdict(int)}
    unlabelled = False
    for (_vrf_id, version), rows in groups.items():
        parent = nest([(pk, None, n) for pk, n, _r, _h in rows])
        blocks += [(h, n) for pk, n, _r, h in rows if parent[pk] is None]
        total = sum(n.num_addresses for pk, n, _r, _h in rows if parent[pk] is None)
        out = _merge(n for _pk, n, _r, h in rows if h)
        hold = sum(e - s + 1 for s, e in out)
        held[version] += hold
        whole[version] += total - hold
        split[version] += _union(
            [_bounds(n) for pk, n, _r, _h in rows if parent[pk] is not None] + out) - hold
        # An address counts for its most specific labelled prefix only, and a
        # reserved prefix takes what it holds out of the count.
        labelled = {pk: (n, None if h else r) for pk, n, r, h in rows if r or h}
        holder = nest([(pk, None, n) for pk, (n, _r) in labelled.items()])
        in_hold = {}

        def dead(pk, labelled=labelled, holder=holder, in_hold=in_hold):
            """Is ``pk`` reserved, or inside something that is?"""
            if pk not in in_hold:
                in_hold[pk] = labelled[pk][1] is None or (
                    holder[pk] is not None and dead(holder[pk]))
            return in_hold[pk]

        covered = 0
        for pk, (n, role_id) in labelled.items():
            up = holder[pk]
            if not dead(pk):
                sizes[version][role_id] += n.num_addresses
                covered += n.num_addresses
            if up is not None and not dead(up):
                sizes[version][labelled[up][1]] -= n.num_addresses
                covered -= n.num_addresses
        unlabelled = unlabelled or covered < total - hold
    # The space in use first, then what is reserved for later.
    blocks.sort(key=lambda b: (b[0], b[1].version, int(b[1].network_address)))
    family = 4 if any(n.version == 4 for _h, n in blocks) else 6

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
        "first": str(blocks[0][1]) if blocks else None,
        "blocks": len(blocks),
        "family": family,
        "used_pct": round(100 * split[family] / whole[family], 1) if whole[family] else None,
        "roles": out_roles,
        "reserved": size_label(held[family], 32 if family == 4 else 128),
        "unlabelled": unlabelled,
    }
