"""Site map - the geographic analog of a floor plan.

One GET returns everything the map page needs: the effective tile-layer
config (deployment setting, defaulting to OpenStreetMap's standard tiles
with the attribution their usage policy requires) plus the RBAC-scoped
sites and devices that carry coordinates. Sites *without* coordinates are
included too - the edit mode lists them so they can be placed by clicking
the map.
"""
from __future__ import annotations

import uuid

from django.db.models import Prefetch
from drf_spectacular.types import OpenApiTypes
from drf_spectacular.utils import OpenApiParameter, OpenApiResponse, extend_schema
from rest_framework.decorators import api_view, permission_classes
from rest_framework.exceptions import ValidationError
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response

from auth_api import rbac
from auth_api.people_scope import current as people_now
from core.models import DeploymentSettings
from core.tags import TAGS, TAGS_ATTR, tags_of

from .models import CableRoute, Device, Site, SiteMarker
from .site_map_links import LinkFigures, include_capacity, include_dependencies
from .topology_provider import provider_circuits
from .views import _get_active_tenant

# ``?include=capacity`` on the two line endpoints (#246) - api.site_map_links.
CAPACITY_PARAMETER = OpenApiParameter(
    name="include",
    type=OpenApiTypes.STR,
    location=OpenApiParameter.QUERY,
    description=(
        "`capacity`: each line also carries `capacity` (its speed and where the "
        "figure came from, or null), `links` (the end-to-end links it carries, "
        "the first 50, each with the device, port and speed at either end) and "
        "`link_count`. `dependencies` (connections only): the response also "
        "carries `dependencies`, the device dependency lines (#450). Both: "
        "`capacity,dependencies`."
    ),
)

# The exact URL the OSM tile usage policy mandates for their servers, and the
# attribution + "report a map issue" link it requires/recommends. Only used
# when the deployment hasn't configured its own tile server.
OSM_TILE_URL = "https://tile.openstreetmap.org/{z}/{x}/{y}.png"
OSM_ATTRIBUTION = (
    '&copy; <a href="https://www.openstreetmap.org/copyright" '
    'target="_blank" rel="noreferrer">OpenStreetMap</a> contributors'
    ' &middot; <a href="https://www.openstreetmap.org/fixthemap" '
    'target="_blank" rel="noreferrer">Report a map issue</a>'
)


# Esri World Imagery - free to use with this attribution. Note {z}/{y}/{x}.
ESRI_SAT_URL = (
    "https://server.arcgisonline.com/ArcGIS/rest/services/"
    "World_Imagery/MapServer/tile/{z}/{y}/{x}"
)
ESRI_SAT_ATTRIBUTION = (
    "Tiles &copy; Esri &mdash; Source: Esri, Maxar, Earthstar Geographics, "
    "and the GIS User Community"
)


# The OpenStreetMap Foundation's vector tiles (Shortbread 1.1), the default
# vector source (#467). Same donated-service caveat as the raster tiles:
# https://operations.osmfoundation.org/policies/vector/ asks for the
# attribution and no bulk download; the browser only fetches what it shows.
OSM_VECTOR_URL = "https://vector.openstreetmap.org/shortbread_v1/tilejson.json"


def label_language(ds, user=None, tenant=None) -> str:
    """The vector basemap's label language for this user: their preference,
    else the deployment default. Always a MAP_LABEL_CHOICES key."""
    from auth_api import user_prefs

    keys = {k for k, _ in DeploymentSettings.MAP_LABEL_CHOICES}
    if user is not None:
        mine = user_prefs.get(user, "map_label_language", tenant=tenant)
        if mine in keys:
            return mine
    return ds.map_label_language if ds.map_label_language in keys else "en"


def effective_tiles(user=None, tenant=None) -> dict:
    """The basemap config the browser uses: the raster street tiles (also the
    fallback of a browser without WebGL), satellite, and the vector source
    with the user's label language when ``basemap`` is vector."""
    ds = DeploymentSettings.load()
    url = (ds.map_tile_url or "").strip()
    sat_url = (ds.map_satellite_url or "").strip()
    vec_url = (ds.map_vector_url or "").strip()
    satellite = {
        "url": sat_url or ESRI_SAT_URL,
        "attribution": (ds.map_satellite_attribution or "")
        if sat_url else ESRI_SAT_ATTRIBUTION,
    }
    vector = {
        "url": vec_url or OSM_VECTOR_URL,
        "attribution": (ds.map_vector_attribution or "") if vec_url else OSM_ATTRIBUTION,
        "osm_default": not vec_url,
    }
    out = {
        "url": url or OSM_TILE_URL,
        "attribution": (ds.map_tile_attribution or "") if url else OSM_ATTRIBUTION,
        "osm_default": not url,
        "satellite": satellite,
        "basemap": ds.map_basemap if ds.map_basemap in ("raster", "vector") else "raster",
        "vector": vector,
        "labels": label_language(ds, user, tenant),
    }
    return out


def street_attribution(tiles: dict) -> str:
    """The credit of the street basemap a capture was drawn from."""
    return tiles["vector"]["attribution"] if tiles.get("basemap") == "vector" \
        else tiles["attribution"]


@extend_schema(
    summary="Site map payload - tile config, placed sites, devices, and markers",
    tags=["site-map"],
    request=None,
    responses={
        200: OpenApiResponse(
            response=OpenApiTypes.OBJECT,
            description=(
                "Map bundle: effective tile-layer config plus RBAC-scoped "
                "sites, devices, and free markers with coordinates and health."
            ),
        )
    },
)
@api_view(["GET"])
@permission_classes([IsAuthenticated])
def site_map(request):
    tenant = _get_active_tenant(request)
    if tenant is None:
        return Response({"detail": "No active tenant."}, status=400)

    from .visible_counts import path_count_expr

    # A site's counts are of the devices and floor plans the caller may view
    # (#438, #453), as the site's own tabs list them.
    sites_qs = (
        rbac.restrict_queryset(
            Site.objects.filter(tenant=tenant),
            request.user, tenant, "site", "view",
        )
        .select_related("region")
        .annotate(_devices=path_count_expr(request, Device, "site"))
        .order_by("name")
    )
    # One editable-set query for the whole map instead of a per-row check.
    filt = rbac.row_filter(request.user, tenant, "site", "change")
    if filt is None:
        editable: set = set()
    elif filt is True:
        editable = {s.id for s in sites_qs}
    else:
        editable = set(
            Site.objects.filter(tenant=tenant).filter(filt)
            .values_list("id", flat=True)
        )
    from .models import FloorPlan

    # Worst monitoring status per site / per device - one pass over
    # CheckState, reduced with the monitoring roll-up's severity order, so a
    # site pin can wear its health (red beats amber beats green).
    from monitoring.models import CheckState
    from monitoring.rollup import worst_status

    site_checks: dict = {}
    device_checks: dict = {}
    for site_id, device_id, status in CheckState.objects.filter(
        tenant=tenant, target_ip__assigned_device__isnull=False
    ).values_list(
        "target_ip__assigned_device__site_id",
        "target_ip__assigned_device_id",
        "status",
    ):
        if site_id is not None:
            site_checks.setdefault(site_id, []).append(status)
        device_checks.setdefault(device_id, []).append(status)

    # First few floor plans per site - the popover offers them as direct
    # jump-offs (the map → floorplan drill-down, like the plugin's
    # floorplan_link tiles).
    # Plans made from the Site map keep the box they span: the map draws
    # it as the plan's footprint (api/floor_plan_geo.py).
    # The levels of an aligned floor plan (a building) share one box: they
    # make one footprint, named after the floor plan, that opens its ground
    # level. Other floors keep a footprint each.
    from .floor_plan_geo import footprint, has_anchor
    from .floor_stacks import ground_floor

    plans_by_site: dict = {}
    plan_counts: dict = {}
    plan_footprints: list = []
    buildings: dict = {}
    for fp in (
        rbac.restrict_queryset(
            FloorPlan.objects.filter(tenant=tenant),
            request.user, tenant, "floorplan", "view",
        )
        .select_related("location", "stack")
        .order_by("name")
    ):
        if has_anchor(fp):
            if fp.stack_id and fp.stack.aligned:
                if fp.stack_id not in buildings:
                    buildings[fp.stack_id] = []
                    plan_footprints.append(fp.stack_id)
                buildings[fp.stack_id].append(fp)
            else:
                plan_footprints.append(footprint(fp))
        site_id = fp.site_id or (fp.location.site_id if fp.location_id else None)
        plans_by_site.setdefault(site_id, [])
        plan_counts[site_id] = plan_counts.get(site_id, 0) + 1
        if len(plans_by_site[site_id]) < 5:
            plans_by_site[site_id].append(
                {"id": str(fp.id), "name": fp.name}
            )

    for i, entry in enumerate(plan_footprints):
        if not isinstance(entry, dict):
            levels = sorted(buildings[entry],
                            key=lambda f: (f.floor_order, f.name, str(f.pk)))
            ground = ground_floor(levels)
            plan_footprints[i] = {
                **footprint(ground),
                "name": ground.stack.name,
                "levels": [f.name for f in levels],
            }

    sites = [
        {
            "id": str(s.id),
            "name": s.name,
            "latitude": float(s.latitude) if s.latitude is not None else None,
            "longitude": float(s.longitude) if s.longitude is not None else None,
            "color": s.color,
            "icon": s.icon,
            "region": (
                {"id": str(s.region_id), "name": s.region.name}
                if s.region_id else None
            ),
            "device_count": s._devices,
            "floor_plan_count": plan_counts.get(s.id, 0),
            "floor_plans": plans_by_site.get(s.id, []),
            "check": worst_status(site_checks.get(s.id, [])),
            "can_edit": s.id in editable,
        }
        for s in sites_qs
    ]

    devices_qs = (
        rbac.restrict_queryset(
            Device.objects.filter(tenant=tenant),
            request.user, tenant, "device", "view",
        )
        .filter(latitude__isnull=False, longitude__isnull=False)
        .select_related("role", "site", "status", "device_type", "primary_ip")
        .prefetch_related(TAGS)
    )
    dev_filt = rbac.row_filter(request.user, tenant, "device", "change")
    if dev_filt is None:
        dev_editable: set = set()
    elif dev_filt is True:
        dev_editable = {d.id for d in devices_qs}
    else:
        dev_editable = set(
            Device.objects.filter(tenant=tenant).filter(dev_filt)
            .values_list("id", flat=True)
        )
    def device_info(d):
        """The display fields a device contributes to the map - shared by a
        placed device pin and a marker's linked device, so both popovers show
        the same detail set (driven by the shared floor-plan popover config)."""
        return {
            "id": str(d.id),
            "name": d.name,
            "site": {"id": str(d.site_id), "name": d.site.name}
            if d.site_id else None,
            "role": {"name": d.role.name, "color": d.role.color,
                     "icon": d.role.icon}
            if d.role_id else None,
            "status": {"name": d.status.name, "color": d.status.color}
            if d.status_id else None,
            "device_type": d.device_type.name if d.device_type_id else None,
            "numid": d.numid,
            "description": d.description or "",
            "serial_number": d.serial_number or "",
            "asset_tag": d.asset_tag or "",
            "primary_ip": {
                "id": str(d.primary_ip_id),
                "ip_address": d.primary_ip.ip_address,
                "dns_name": d.primary_ip.dns_name,
            }
            if d.primary_ip_id else None,
            "tags": [
                {"id": t.id, "name": t.name, "slug": t.slug,
                 "color": t.color, "text_color": t.text_color,
                 "automatic": getattr(t, "automatic", None)}
                for t in tags_of(d)
            ],
            "custom_fields": people_now().custom_fields(d.custom_fields or {}),
            # A same-origin path keeps a non-443 port (#557).
            "front_image": (
                d.device_type.front_image.url
                if d.device_type_id and d.device_type.front_image
                else None
            ),
            "check": worst_status(device_checks.get(d.id, [])),
        }

    devices = [
        {
            **device_info(d),
            "latitude": float(d.latitude),
            "longitude": float(d.longitude),
            "fov": {
                "direction": d.fov_direction,
                "deg": d.fov_deg,
                "distance_m": d.fov_distance_m,
                "ptz": d.fov_ptz,
            }
            if (d.fov_distance_m and (d.fov_ptz or d.fov_deg)) else None,
            "has_fov": bool(d.role_id and d.role.has_fov),
            "can_edit": d.id in dev_editable,
        }
        for d in devices_qs
    ]

    # Free markers - the ones the caller may view, as the marker list
    # narrows them. A marker's device the caller may not view is not named:
    # ``device`` null, ``device_hidden`` true (#453).
    marker_rows = list(
        rbac.restrict_queryset(
            SiteMarker.objects.filter(tenant=tenant),
            request.user, tenant, "sitemarker", "view",
        )
        .select_related(
            "tile_type", "role_type", "device",
            "device__role", "device__site", "device__status",
            "device__device_type", "device__primary_ip",
        )
        .prefetch_related(Prefetch("device__tags", to_attr=TAGS_ATTR))
    )
    marker_devices = rbac.ViewableRows(request.user, tenant)
    marker_devices.prime("device", {m.device_id for m in marker_rows})

    def marker_device_hidden(m):
        return m.device_id is not None and not marker_devices.may_view("device", m.device_id)

    markers = [
        {
            "id": str(m.id),
            "latitude": float(m.latitude),
            "longitude": float(m.longitude),
            "label": m.label,
            "description": m.description,
            "device": (
                device_info(m.device)
                if m.device_id and not marker_device_hidden(m) else None
            ),
            "device_hidden": marker_device_hidden(m),
            "type": {
                "id": str(m.type_obj.id),
                "name": m.type_obj.name,
                "color": getattr(m.type_obj, "color", "") or "",
                "icon": getattr(m.type_obj, "icon", "") or "",
                "has_fov": bool(getattr(m.type_obj, "has_fov", False)),
            } if m.type_obj else None,
            "fov": {
                "direction": m.fov_direction,
                "deg": m.fov_deg,
                "distance_m": m.fov_distance_m,
                "ptz": m.fov_ptz,
            }
            if (m.fov_distance_m and (m.fov_ptz or m.fov_deg)) else None,
        }
        for m in marker_rows
    ]

    # Region boundaries - OSM-sourced polygons shaded under the markers.
    # Regions are tenant structure (like the marker vocabulary above), so
    # tenancy is the scope; only regions that actually have a boundary ship.
    from .models import Region

    regions = [
        {
            "id": str(r.id),
            "name": r.name,
            "color": r.color,
            "boundary": r.boundary,
        }
        for r in Region.objects.filter(tenant=tenant, boundary__isnull=False)
    ]

    return Response({
        "tiles": effective_tiles(request.user, tenant),
        "sites": sites,
        "devices": devices,
        "markers": markers,
        "regions": regions,
        "plan_footprints": plan_footprints,
    })


def _viewable_links(user, tenant, links) -> list:
    """The hops of ``links`` whose cable ``user`` may view - the scope of
    ``/api/cables/`` (#453). A line, its strand walk and its figures are
    made of these only. A superuser keeps every hop without a query."""
    if getattr(user, "is_superuser", False):
        return links
    from .cable_scope import viewable_cable_ids

    ok = viewable_cable_ids(user, tenant, {hop[0].id for hop in links})
    return [hop for hop in links if hop[0].id in ok]


def _site_ref(site):
    """A placed site as a line's end names it."""
    return {
        "id": str(site.id),
        "name": site.name,
        "latitude": float(site.latitude),
        "longitude": float(site.longitude),
    }


def _termination_site_id(term):
    """Which site a tunnel end sits at, whichever kind of thing it lands on.

    A tunnel terminates on a device interface or a VM interface (#144). A VM
    need not carry a site of its own - it usually inherits one from its
    cluster, or from the host it runs on - so all three are tried before the
    end is treated as unplaceable.
    """
    iface = term.interface
    if iface is not None and iface.device is not None:
        return iface.device.site_id
    vmi = term.vm_interface
    if vmi is None or vmi.vm is None:
        return None
    vm = vmi.vm
    if vm.site_id:
        return vm.site_id
    if vm.cluster_id and vm.cluster.site_id:
        return vm.cluster.site_id
    if vm.device_id and vm.device.site_id:
        return vm.device.site_id
    return None


@extend_schema(
    summary="Derived site-to-site connection edges (circuits, tunnels, cables)",
    tags=["site-map"],
    request=None,
    parameters=[CAPACITY_PARAMETER],
    responses={
        200: OpenApiResponse(
            response=OpenApiTypes.OBJECT,
            description=(
                "Connection edges between placed sites, derived from circuits, "
                "tunnels, and cross-site cables; each independently RBAC-scoped. "
                "With `include=capacity`, each edge also carries `capacity`, "
                "`links` and `link_count`."
            ),
        )
    },
)
@api_view(["GET"])
@permission_classes([IsAuthenticated])
def site_map_connections(request):
    """Site-to-site connection edges for the map - derived, never modeled:

    - **circuits**: both A/Z terminations at placed sites - or one at a
      placed site and the other on a provider network, drawn to that
      network's marker (``provider_networks``, #466);
    - **tunnels**: terminations resolved to a site through their device
      interface, or through a VM interface's VM (its own site, else its
      cluster's, else its host's). Two distinct placed sites → one edge; a
      hub termination → a star, one edge per spoke; wider peer meshes are
      skipped in v1;
    - **cables**: physical links whose endpoint devices sit at different
      placed sites, aggregated per site pair (a bundle is one edge).

    Each kind is independently RBAC-scoped - cables to the ones
    ``/api/cables/`` lists the caller, also for the capacity walk - and the
    embedded sites are intersected with the caller's site-view set.
    ``?include=capacity`` adds
    each edge's speed and the links behind it (``api.site_map_links``).
    """
    from .models import Circuit, Tunnel
    from .site_map_cables import cables_between_sites, circuit_cables
    from .topology_views import _links_of

    tenant = _get_active_tenant(request)
    if tenant is None:
        return Response({"detail": "No active tenant."}, status=400)

    visible_sites = {
        s.id: s
        for s in rbac.restrict_queryset(
            Site.objects.filter(tenant=tenant),
            request.user, tenant, "site", "view",
        ).filter(latitude__isnull=False, longitude__isnull=False)
    }
    # Circuits from a placed site to a provider network (#466): a line from
    # each site to the network's own marker. Every other edge joins two
    # placed sites the caller can see - with fewer there is nothing else to
    # draw, and no reason to load a cable (#417).
    pn_rows = (
        provider_circuits(request.user, tenant, sites=visible_sites)
        if visible_sites else []
    )
    two_sites = len(visible_sites) >= 2
    # The Dependencies layer (#450): its own lines, asked for beside these.
    extra: dict = {}
    if include_dependencies(request):
        from .dependency_maps import site_map_lines

        extra["dependencies"] = site_map_lines(
            request.user, tenant, visible_sites, _site_ref,
        )
    if not two_sites and not pn_rows:
        return Response({"connections": [], "provider_networks": [], **extra})

    # The hops of the cables from one site to another, and with
    # ?include=capacity of those on a circuit's end and of whatever their
    # strands run on in through a panel. The cables inside a site draw nothing.
    cable_view = rbac.row_filter(request.user, tenant, "cable", "view")
    capacity = include_capacity(request)
    cable_ids: list = []
    if cable_view is not None:
        if two_sites:
            cable_ids += cables_between_sites(tenant, request.user, visible_sites)
        if capacity:
            cable_ids += circuit_cables(tenant)
    links = _links_of(tenant, cable_ids, through_panels=capacity)
    links = _viewable_links(request.user, tenant, links)
    figures = (
        LinkFigures(request.user, tenant, links, cable_view=cable_view is not None)
        if capacity else None
    )

    site_ref = _site_ref

    def status_ref(status):
        return {"name": status.name, "color": status.color} if status else None

    edges = []

    # ── circuits ─────────────────────────────────────────────────────────
    circuits = (
        rbac.restrict_queryset(
            Circuit.objects.filter(tenant=tenant),
            request.user, tenant, "circuit", "view",
        )
        .select_related("provider", "type", "status")
        .prefetch_related("terminations__site", "terminations__vm_interface__vm")
    )
    for c in circuits:
        ends = {t.term_side: t for t in c.terminations.all()}
        a, z = ends.get("A"), ends.get("Z")
        if not (a and z and a.site_id and z.site_id):
            continue
        if a.site_id == z.site_id:
            continue
        sa, sz = visible_sites.get(a.site_id), visible_sites.get(z.site_id)
        if not (sa and sz):
            continue
        edge = {
            "id": f"circuit:{c.id}",
            "kind": "circuit",
            "name": c.cid,
            "site_a": site_ref(sa),
            "site_z": site_ref(sz),
            "color": (c.type.color if c.type_id and c.type.color else "")
            or (c.status.color if c.status_id else ""),
            "status": status_ref(c.status if c.status_id else None),
            "meta": {
                "provider": c.provider.name if c.provider_id else None,
                "type": c.type.name if c.type_id else None,
                "commit_rate_kbps": c.commit_rate_kbps,
            },
        }
        if figures is not None:
            edge.update(figures.circuit(c, a, z))
        edges.append(edge)

    # ── circuits to a provider network ──────────────────────────────────
    networks = _provider_network_lines(
        pn_rows, visible_sites, site_ref, status_ref, figures, edges
    )

    # ── tunnels ──────────────────────────────────────────────────────────
    tunnels = (
        rbac.restrict_queryset(
            Tunnel.objects.filter(tenant=tenant),
            request.user, tenant, "tunnel", "view",
        )
        .select_related("status", "group")
        .prefetch_related(
            "terminations__interface__device",
            "terminations__vm_interface__vm__cluster",
            "terminations__vm_interface__vm__device",
        )
    )
    for t in tunnels:
        by_site: dict = {}
        hub_site = hub_term = None
        for term in t.terminations.all():
            sid = _termination_site_id(term)
            if sid is None or sid not in visible_sites:
                continue
            by_site.setdefault(sid, term)
            if term.role == "hub":
                hub_site, hub_term = sid, term
        sids = list(by_site)
        pairs = []
        if hub_site is not None:
            pairs = [(hub_site, s) for s in sids if s != hub_site]
        elif len(sids) == 2:
            pairs = [(sids[0], sids[1])]
        # >2 peer sites without a hub: ambiguous mesh - skipped in v1.
        for i, (sa_id, sz_id) in enumerate(pairs):
            edge = {
                "id": f"tunnel:{t.id}" + (f":{i}" if len(pairs) > 1 else ""),
                "kind": "tunnel",
                "name": t.name,
                "site_a": site_ref(visible_sites[sa_id]),
                "site_z": site_ref(visible_sites[sz_id]),
                "color": t.status.color if t.status_id else "",
                "status": status_ref(t.status if t.status_id else None),
                "meta": {
                    "encapsulation": t.encapsulation,
                    "group": t.group.name if t.group_id else None,
                },
            }
            if figures is not None:
                term_a = hub_term if sa_id == hub_site else by_site[sa_id]
                edge.update(figures.tunnel(t, term_a, by_site[sz_id], sa_id, sz_id))
            edges.append(edge)

    # ── cross-site cables, aggregated per site pair ─────────────────────
    if cable_view is not None:
        # Which geographic routes each cable follows - so a bundle can draw
        # along real geometry.
        routes_by_cable = _routes_by_cable(tenant)
        pair_cables: dict = {}
        for hop in links:
            cab, dev_a, _pa, _ka, dev_b, _pb, _kb = hop
            sa_id, sz_id = dev_a.site_id, dev_b.site_id
            if not sa_id or not sz_id or sa_id == sz_id:
                continue
            if sa_id not in visible_sites or sz_id not in visible_sites:
                continue
            key = tuple(sorted((str(sa_id), str(sz_id))))
            entry = pair_cables.setdefault(
                key, {"a": sa_id, "z": sz_id, "cables": {}, "hops": []}
            )
            entry["cables"][str(cab.id)] = cab
            entry["hops"].append(hop)
        for key, entry in pair_cables.items():
            cables = list(entry["cables"].values())
            edge = {
                "id": f"cable:{key[0]}:{key[1]}",
                "kind": "cable",
                "name": (
                    cables[0].label or cables[0].type or "cable"
                    if len(cables) == 1
                    else f"{len(cables)} cables"
                ),
                "site_a": site_ref(visible_sites[entry["a"]]),
                "site_z": site_ref(visible_sites[entry["z"]]),
                "color": cables[0].color if len(cables) == 1 else "",
                "status": None,
                "meta": {
                    "count": len(cables),
                    "cables": [
                        {
                            "id": str(c.id),
                            "label": c.label,
                            "type": c.type,
                            "route_ids": routes_by_cable.get(str(c.id), []),
                        }
                        for c in cables[:10]
                    ],
                },
            }
            if figures is not None:
                edge.update(figures.cables(entry["hops"], site_a_id=entry["a"]))
            edges.append(edge)

    return Response({"connections": edges, "provider_networks": networks, **extra})


#: How far (degrees) a provider network's marker sits off the one site it
#: serves, at the least - and how far apart two networks' markers step.
PN_OFFSET_DEG = 0.05


def _place_networks(rows, visible_sites) -> dict:
    """``{network id: (lat, lng)}``: each provider network at the centroid
    of the placed sites it serves, moved north when that lands on (or next
    to) one of them - a network serving one site, say - and east of any
    network already there. Deterministic: networks in name order."""
    import math

    served: dict = {}
    for r in rows:
        served.setdefault(r.network.id, (r.network, set()))[1].add(r.site_term.site_id)
    out: dict = {}
    taken: list = []
    for pn, sids in sorted(
        served.values(), key=lambda v: (v[0].name.lower(), str(v[0].id))
    ):
        pts = [
            (float(visible_sites[s].latitude), float(visible_sites[s].longitude))
            for s in sids
        ]
        lat = sum(p[0] for p in pts) / len(pts)
        lng = sum(p[1] for p in pts) / len(pts)
        dist = [math.hypot(lat - p[0], lng - p[1]) for p in pts]
        step = max(max(dist) * 0.25, PN_OFFSET_DEG)
        if min(dist) < step:
            lat = min(lat + step, 85.0)
        while any(math.hypot(lat - a, lng - b) < step / 2 for a, b in taken):
            lng += step
        taken.append((lat, lng))
        out[pn.id] = (round(lat, 6), round(lng, 6))
    return out


def _provider_network_lines(rows, visible_sites, site_ref, status_ref, figures,
                            edges) -> list:
    """Append a line per circuit from its site to its provider network's
    marker to ``edges``; return the markers - each network with its place,
    the sites it serves and its circuits."""
    from .topology_provider import circuit_color, network_ref

    if not rows:
        return []
    places = _place_networks(rows, visible_sites)
    networks: dict = {}
    for r in rows:
        c, pn, site = r.circuit, r.network, visible_sites[r.site_term.site_id]
        lat, lng = places[pn.id]
        entry = networks.setdefault(pn.id, {
            **network_ref(pn), "latitude": lat, "longitude": lng,
            "site_ids": [], "circuits": [],
        })
        if str(site.id) not in entry["site_ids"]:
            entry["site_ids"].append(str(site.id))
        status = status_ref(c.status if c.status_id else None)
        entry["circuits"].append({
            "id": str(c.id),
            "cid": c.cid,
            "site": {"id": str(site.id), "name": site.name},
            "type": c.type.name if c.type_id else None,
            "status": status,
            "color": circuit_color(c),
            "commit_rate_kbps": c.commit_rate_kbps,
        })
        edge = {
            "id": f"circuit:{c.id}",
            "kind": "circuit",
            "name": c.cid,
            "site_a": site_ref(site),
            # The network's marker stands in for the far site.
            "site_z": {"id": f"pn:{pn.id}", "name": pn.name,
                       "latitude": lat, "longitude": lng},
            "provider_network": {"id": str(pn.id), "name": pn.name},
            "color": circuit_color(c),
            "status": status,
            "meta": {
                "provider": c.provider.name if c.provider_id else None,
                "type": c.type.name if c.type_id else None,
                "commit_rate_kbps": c.commit_rate_kbps,
                "provider_network": pn.name,
            },
        }
        if figures is not None:
            edge.update(figures.circuit(c, r.site_term, r.pn_term))
        edges.append(edge)
    return sorted(networks.values(), key=lambda n: (n["name"].lower(), n["id"]))


def _routes_by_cable(tenant) -> dict:
    """{cable_id: [route_id, …]} for every tenant cable on a route."""
    out: dict = {}
    for cid, rid in CableRoute.cables.through.objects.filter(
        cableroute__tenant=tenant
    ).values_list("cable_id", "cableroute_id"):
        out.setdefault(str(cid), []).append(str(rid))
    return out


@extend_schema(
    summary="Cables drawable on the map, each resolved to two map points",
    tags=["site-map"],
    request=None,
    parameters=[
        CAPACITY_PARAMETER,
        OpenApiParameter("between", OpenApiTypes.STR, description=(
            "Two site ids, or one: every cable of that bundle.")),
        OpenApiParameter("cable", OpenApiTypes.STR, description="Only this cable."),
    ],
    responses={
        200: OpenApiResponse(
            response=OpenApiTypes.OBJECT,
            description=(
                "Every cable with both endpoints resolvable to a coordinate "
                "(device coords, else site coords), as a drawable segment. Many cables "
                "between the same two sites are one of `bundles` with a `count`; "
                "RBAC: cables the caller may view and both endpoint devices viewable. With "
                "`include=capacity`, each cable also carries `capacity`, `links` "
                "and `link_count`."
            ),
        )
    },
)
@api_view(["GET"])
@permission_classes([IsAuthenticated])
def site_map_cables(request):
    """Every cable with BOTH ends resolvable to a map point, as a drawable
    segment. A cable draws whether or not it's on a route - a device→device
    run between two placed devices is a line on its own; ``route_ids`` lets
    the client draw it along real geometry when it has one.

    Endpoint resolution per side: the device's own lat/lng if set, else its
    site's lat/lng (campus OSP within one site still draws). A cable is
    dropped when either side can't resolve. RBAC: the cables ``/api/cables/``
    lists the caller, both ends on devices they may view. ``?include=capacity`` adds each cable's speed and the end-to-end links
    its strands carry (``api.site_map_links``).

    More than a handful between the same two sites, or inside one, come as one
    of ``bundles`` with their number (``api.site_map_cables``).
    ``?between=<site>,<site>`` lists the cables of one, ``?cable=<id>`` a single
    cable.
    """
    from .site_map_cables import drawn_cables
    from .topology_views import _links_of

    tenant = _get_active_tenant(request)
    if tenant is None:
        return Response({"detail": "No active tenant."}, status=400)

    if rbac.row_filter(request.user, tenant, "cable", "view") is None:
        return Response({"cables": [], "bundles": []})
    between = _uuids(request, "between")
    if len(between) == 1:
        between *= 2
    elif len(between) > 2:
        raise ValidationError({"between": "One site or two."})
    asked = _uuids(request, "cable")

    # A cable is only drawn when the caller may view BOTH endpoint devices -
    # otherwise the map would leak a Site-B device (name/coords) to a Site-A
    # user via the cable line. (cable.view has no site path of its own.)
    viewable = rbac.restrict_queryset(
        Device.objects.filter(tenant=tenant), request.user, tenant, "device", "view")

    # Sites the caller may see, with coordinates - the fallback anchor.
    site_pt = {}
    for s in rbac.restrict_queryset(
        Site.objects.filter(tenant=tenant),
        request.user, tenant, "site", "view",
    ).filter(latitude__isnull=False, longitude__isnull=False):
        site_pt[s.id] = (float(s.latitude), float(s.longitude), s.name)

    def resolve(dev):
        """(lat, lng) for a device - its own coords, else its site's."""
        if dev.latitude is not None and dev.longitude is not None:
            return (float(dev.latitude), float(dev.longitude))
        sp = site_pt.get(dev.site_id)
        return (sp[0], sp[1]) if sp else None

    capacity = include_capacity(request)
    if asked:
        cable_ids, bundles = asked, []
    else:
        cable_ids, bundles = drawn_cables(
            request.user, tenant, viewable, site_pt, between=between)
    routes_by_cable = _routes_by_cable(tenant) if cable_ids else {}
    links = _links_of(tenant, cable_ids, through_panels=capacity)
    # The strand walk brings cables along that draw nothing here.
    drawn = set(cable_ids)
    links = _viewable_links(request.user, tenant, links)
    at_ends = {d for _c, a, _pa, _ka, z, _pz, _kz in links for d in (a.id, z.id)}
    viewable_devs = set(viewable.filter(pk__in=at_ends).values_list("id", flat=True))
    figures = (
        LinkFigures(request.user, tenant, links, cable_view=True, devices=viewable_devs)
        if capacity else None
    )
    out = []
    seen = set()
    for cab, dev_a, pa, ka, dev_b, pb, kb in links:
        if cab.id in seen or cab.id not in drawn:
            continue  # one segment per cable (first resolvable hop wins)
        if dev_a.id not in viewable_devs or dev_b.id not in viewable_devs:
            continue  # an endpoint outside the caller's site scope → drop
        a_pt = resolve(dev_a)
        b_pt = resolve(dev_b)
        if not a_pt or not b_pt:
            continue
        seen.add(cab.id)
        row = {
            "id": str(cab.id),
            "label": cab.label or cab.type or "cable",
            "type": cab.type,
            "color": cab.color,
            "status": (
                {"name": cab.status.name, "color": cab.status.color}
                if cab.status_id else None
            ),
            "fiber_count": cab.fiber_count,
            # site_id, because an end without its own coordinates is drawn at
            # its site's - and the map has to know which site that is to take
            # the cable off with a hidden one. The device may not be in the
            # map's device list at all (that list is placed devices only).
            "a": {
                "lat": a_pt[0], "lng": a_pt[1],
                "device_id": str(dev_a.id), "device_name": dev_a.name,
                "site_id": str(dev_a.site_id) if dev_a.site_id else None,
                "port": pa.name, "kind": ka,
            },
            "z": {
                "lat": b_pt[0], "lng": b_pt[1],
                "device_id": str(dev_b.id), "device_name": dev_b.name,
                "site_id": str(dev_b.site_id) if dev_b.site_id else None,
                "port": pb.name, "kind": kb,
            },
            "route_ids": routes_by_cable.get(str(cab.id), []),
            "same_point": a_pt == b_pt,
        }
        if figures is not None:
            row.update(figures.cable(cab.id))
        out.append(row)

    def at(site_id):
        lat, lng, name = site_pt[uuid.UUID(site_id)]
        return {"site_id": site_id, "name": name, "lat": lat, "lng": lng}

    return Response({"cables": out, "bundles": [
        {"id": f"{b.site_a}:{b.site_z}", "a": at(b.site_a), "z": at(b.site_z), "count": b.count}
        for b in bundles
    ]})


def _uuids(request, name) -> list:
    """The ids of a comma-separated parameter."""
    raw = [part for part in (request.query_params.get(name) or "").split(",") if part]
    try:
        return [uuid.UUID(part) for part in raw[:500]]
    except ValueError:
        raise ValidationError({name: "Not all of these are ids."}) from None
