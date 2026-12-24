"""Which cables the site map draws one by one, and which it counts.

A device without coordinates of its own is drawn at its site, so every cable
between two of those is the same line as the next one: a large install drew
thousands on top of each other. PostgreSQL sorts them out here, and only the
cables that are drawn are loaded. A handful between two sites is still drawn
cable by cable; more is one line with a number, whose cables are loaded when
somebody opens it (``?between=``).
"""
from __future__ import annotations

from dataclasses import dataclass

from django.core.exceptions import EmptyResultSet
from django.db import connection
from django.db.models import Exists, OuterRef
from django.db.models.functions import Coalesce

from .cable_scope import restrict_cables
from .models import Cable, CableRoute, CableTermination
from .topology_views import _DEVICE_POINT_ATTRS

#: Cables between the same two sites (or inside one) are drawn one by one up
#: to this many.
EACH_UP_TO = 10


@dataclass
class Bundle:
    """The cables between two sites, or inside one."""

    site_a: object
    site_z: object
    count: int


def _sql(qs) -> tuple[str, tuple]:
    try:
        return qs.query.sql_with_params()
    except EmptyResultSet:
        return "", ()


def drawn_cables(user, tenant, devices, sites, between=None) -> tuple[list, list[Bundle]]:
    """``(cable ids to draw one by one, bundles)``. ``devices`` are the ones the
    caller may view, ``sites`` the ids of the placed sites they may view.
    ``between``: every cable of that one pair of sites, and no bundle."""
    sites = list(sites)
    if not sites and not devices.filter(
            latitude__isnull=False, longitude__isnull=False).exists():
        return [], []
    ends = CableTermination.objects.filter(
        cable__in=restrict_cables(Cable.objects.filter(tenant=tenant), user, tenant, "view"),
    ).annotate(
        device=Coalesce(*(f"{point}__device_id" for point in _DEVICE_POINT_ATTRS)),
        routed=Exists(CableRoute.cables.through.objects.filter(cable_id=OuterRef("cable_id"))),
    ).order_by().values_list("cable_id", "end", "device", "routed")
    ends_sql, ends_params = _sql(ends)
    devices_sql, devices_params = _sql(devices.order_by().values_list(
        "pk", "site_id", "latitude", "longitude"))
    if not ends_sql or not devices_sql:
        return [], []
    # A cable is drawn when both ends have a device with a place. It can be
    # counted when nothing sets it apart: every end at one site's own point.
    with connection.cursor() as cursor:
        cursor.execute(f"""
            WITH ends (cable, side, device, routed) AS ({ends_sql}),
            devices (id, site, lat, lng) AS ({devices_sql}),
            placed AS (
                SELECT ends.*, devices.site,
                       lat IS NOT NULL AND lng IS NOT NULL AS own,
                       devices.id IS NOT NULL AND ((lat IS NOT NULL AND lng IS NOT NULL)
                           OR devices.site = ANY(%s)) AS placed
                FROM ends LEFT JOIN devices ON devices.id = ends.device),
            cables AS (
                SELECT cable,
                       bool_and(placed AND NOT own AND NOT routed)
                           AND count(DISTINCT site) FILTER (WHERE side = 'A') = 1
                           AND count(DISTINCT site) FILTER (WHERE side = 'B') = 1 AS alike,
                       least(min(site::text) FILTER (WHERE side = 'A'),
                             min(site::text) FILTER (WHERE side = 'B')) AS a,
                       greatest(min(site::text) FILTER (WHERE side = 'A'),
                                min(site::text) FILTER (WHERE side = 'B')) AS z
                FROM placed GROUP BY cable
                HAVING bool_or(placed) FILTER (WHERE side = 'A')
                   AND bool_or(placed) FILTER (WHERE side = 'B'))
            SELECT alike, CASE WHEN alike THEN a END, CASE WHEN alike THEN z END, count(*),
                   CASE WHEN NOT alike OR count(*) <= %s THEN array_agg(cable) END
            FROM cables {"WHERE alike AND a = %s AND z = %s" if between else ""}
            GROUP BY 1, 2, 3
        """, [*ends_params, *devices_params, sites,
              2_000_000_000 if between else EACH_UP_TO,
              *(sorted(map(str, between)) if between else ())])
        rows = cursor.fetchall()
    each: list = []
    bundles = []
    for _alike, a, z, count, ids in rows:
        if ids is None:
            bundles.append(Bundle(a, z, count))
        else:
            each += ids
    return each, sorted(bundles, key=lambda b: (b.site_a, b.site_z))


def cables_between_sites(tenant, user, sites) -> list:
    """The ids of the cables with ends at two or more of ``sites``."""
    ends = CableTermination.objects.filter(
        cable__in=restrict_cables(Cable.objects.filter(tenant=tenant), user, tenant, "view"),
    ).annotate(site=Coalesce(*(f"{point}__device__site_id" for point in _DEVICE_POINT_ATTRS)))
    ends_sql, params = _sql(ends.order_by().values_list("cable_id", "site"))
    if not ends_sql:
        return []
    with connection.cursor() as cursor:
        cursor.execute(f"""
            SELECT cable FROM ({ends_sql}) ends (cable, site)
            WHERE site = ANY(%s) GROUP BY cable HAVING count(DISTINCT site) > 1
        """, [*params, list(sites)])
        return [cable for (cable,) in cursor.fetchall()]


def circuit_cables(tenant) -> list:
    """The ids of the cables on a circuit's end."""
    return list(CableTermination.objects.filter(
        cable__tenant=tenant, circuit_termination__isnull=False)
        .values_list("cable_id", flat=True).distinct())
