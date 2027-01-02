"""What the Devices, Interfaces, Cables, Virtual machines, Prefixes, VLANs,
Circuits and Racks tables sort, filter and show when they page on the server
(#482, #487, #549) - one :class:`api.list_table.TableSpec` per list.

Facet and column ids are the SPA's (``frontend/src/components/columns``):
a facet's bucket key is exactly what the column's ``facet.get`` returns for
a row, so a badge clicked in a cell and a value ticked in the rail filter
alike. ``fields`` is the slim row: what the page's columns, its row actions
and its custom columns read - nothing a detail view or an API client needs is
taken from the default response, which stays the full serializer.
"""
from __future__ import annotations

import uuid
from collections import Counter

from django.contrib.contenttypes.models import ContentType
from django.db.models import (
    Case,
    CharField,
    Count,
    DateField,
    Exists,
    F,
    Func,
    IntegerField,
    JSONField,
    OuterRef,
    Prefetch,
    Q,
    Subquery,
    TextField,
    Value,
    When,
)
from django.db.models.functions import Cast, Coalesce, Least, NullIf

from core.models import TaggedItem

from . import arrival, ip_usage, listed, software_target, support_coverage
from .list_table import TAGS_FACET, Facet, Sort, TableSpec, by, fk, nat, value
from .models import TRAY_LEVELS
from .natural import natural

# ─── Shared pieces ───────────────────────────────────────────────────────────

def _tags_sort() -> Sort:
    """The client sorts a tags cell by its names: the first name (natural)
    stands for the row, untagged rows last."""

    def prepare(qs, request):
        ct = ContentType.objects.get_for_model(qs.model)
        items = TaggedItem.objects.filter(content_type=ct)
        first = (
            items.filter(object_id=OuterRef("pk"))
            .order_by(natural("tag__name")).values("tag__name")[:1]
        )
        # Most rows carry no tag. Asking one hashed list of tagged ids first
        # keeps the per-row lookup to the rows that have one (#532).
        return qs.annotate(_sort_tags=Case(
            When(pk__in=items.values("object_id"), then=Subquery(first)),
            default=Value(None), output_field=CharField(),
        ))

    return Sort((natural("_sort_tags"),), prepare)


def _profiles_sort(fk_name: str) -> Sort:
    def prepare(qs, request):
        from profiles.models import DeviceProfileAssignment

        first = (
            DeviceProfileAssignment.objects.filter(**{fk_name: OuterRef("pk")})
            .order_by("position", "created_at").values("profile__name")[:1]
        )
        return qs.annotate(_sort_profiles=Subquery(first))

    return Sort((natural("_sort_profiles"),), prepare)


def _eol_cfg(request):
    from compliance.eol import config_for

    return config_for(request)


def _eol_buckets(prefix: str):
    """``eol`` facet buckets - empty while end-of-life data is off (the
    column does not exist then)."""

    def buckets(request):
        from compliance.eol import STATUSES, status_q

        cfg = _eol_cfg(request)
        if not cfg.enabled:
            return {}
        return {s: status_q(s, cfg, prefix) for s in STATUSES}

    return buckets


#: The EoL column's rank (eol-cell.tsx): worst first.
_EOL_RANK = {"eol": 0, "ending": 1, "supported": 2, "unknown": 3}


def _eol_sort(prefix: str) -> Sort:
    def prepare(qs, request):
        from compliance.eol import status_q

        cfg = _eol_cfg(request)
        whens = [When(status_q(s, cfg, prefix), then=Value(rank))
                 for s, rank in _EOL_RANK.items() if s != "unknown"]
        return qs.annotate(_sort_eol=Case(*whens, default=Value(3),
                                          output_field=IntegerField()))

    return Sort(("_sort_eol",), prepare)


#: The Coverage column's rank (coverage-cell.tsx): worst first.
_COVERAGE_RANK = {"expired": 0, "none": 1, "expiring": 2, "covered": 3}


def _coverage_buckets(request):
    days = support_coverage.warning_days_for(request)
    return {s: support_coverage.status_q(s, days) for s in support_coverage.STATUSES}


def _coverage_prepare(qs, request):
    return support_coverage.annotate_devices(qs)


def _coverage_counter(qs, request) -> dict:
    """The coverage facet counted by each device's latest covered day, from
    one join over the coverage rows grouped per device, rather than a
    subquery per device in every bucket's FILTER (#525)."""
    from django.db.models import Max
    from django.db.models.functions import Greatest
    from django.utils import timezone

    from .list_table import group_count

    days = support_coverage.warning_days_for(request)
    today = timezone.localdate()
    end = Coalesce("support_coverage__contract__end_date",
                   Value(support_coverage.OPEN_ENDED), output_field=DateField())
    per_device = (
        qs.order_by().values("pk", "warranty_end")
        .annotate(_m=Max(end, filter=Q(support_coverage__isnull=False)))
        .annotate(_e=Greatest("_m", "warranty_end", output_field=DateField()))
        .values("pk", "_e")
    )
    out: dict[str, int] = {}
    for day, n in group_count(per_device, "_e"):
        status = support_coverage.status_of_end(day, days, today)
        out[status] = out.get(status, 0) + n
    return out


def _coverage_sort() -> Sort:
    def prepare(qs, request):
        qs = support_coverage.annotate_devices(qs)
        days = support_coverage.warning_days_for(request)
        whens = [When(support_coverage.status_q(s, days), then=Value(rank))
                 for s, rank in _COVERAGE_RANK.items()]
        return qs.annotate(_sort_coverage=Case(*whens, default=Value(1),
                                               output_field=IntegerField()))

    return Sort(("_sort_coverage",), prepare)


def _platform_end(request, prefix="platform__"):
    """A platform's effective end (compliance.eol.effective_dates): its own
    end of support, else the synced mapping's end-of-life date while the
    feature is on."""
    own = F(f"{prefix}end_of_support")
    if not _eol_cfg(request).enabled:
        return own
    mapped = Case(
        When(**{f"{prefix}eol_mapping__synced_at__isnull": False},
             then=F(f"{prefix}eol_mapping__eol_date")),
        output_field=DateField(),
    )
    return Coalesce(own, mapped, output_field=DateField())


def _lifecycle_sort(device: bool) -> Sort:
    """The Next end of life column: the soonest dated end across the sources
    ``api.serializers._lifecycle_next`` reads. Postgres' LEAST skips NULLs."""

    def prepare(qs, request):
        software = "software_end_any" if _eol_cfg(request).enabled else "software_end_entered"
        terms = [_platform_end(request), F(software)]
        if device:
            qs = support_coverage.annotate_devices(qs)
            terms += [
                F("device_type__end_of_support"),
                NullIf("coverage_end_annotated", Value(support_coverage.OPEN_ENDED)),
            ]
        return qs.annotate(_sort_lifecycle=Least(*terms, output_field=DateField()))

    return Sort(("_sort_lifecycle",), prepare)


def _software_target_buckets(request):
    return {s: software_target.state_q(s) for s in software_target.STATES}


def _software_target_prepare(qs, request):
    return software_target.annotate(qs)


def _address_range(kind: str):
    """The IPs range: rows using between ``lo`` and ``hi`` addresses."""

    def between(qs, request, lo, hi):
        counts = ip_usage.address_counts(kind, qs)
        ids = qs.order_by().values_list("pk", flat=True)
        keep = [
            pk for pk in ids
            if (lo is None or counts.get(pk, 0) >= lo)
            and (hi is None or counts.get(pk, 0) <= hi)
        ]
        return qs.filter(pk__in=keep)

    return between


def _address_sort(kind: str) -> Sort:
    """By the number of addresses a row uses: counted once for the filtered
    list, then looked up per row from the one parameter that holds the
    counts."""

    def prepare(qs, request):
        if "_sort_ips" in qs.query.annotations:
            return qs
        counts = {str(pk): n for pk, n in ip_usage.address_counts(kind, qs).items()}
        found = Func(
            Value(counts, output_field=JSONField()), Cast("pk", TextField()),
            template="((%(expressions)s)::integer)", arg_joiner=" ->> ",
            output_field=IntegerField(),
        )
        return qs.annotate(_sort_ips=Coalesce(found, Value(0)))

    return Sort(("_sort_ips",), prepare)


def _problem_facet(kind: str) -> Facet:
    """Reported or taken: the open problem of a row, as far as the reader may
    know of it (``problems.known``), so the counts say no more than the badge."""
    def states(request, qs=None) -> dict:
        from problems import known

        from .views import _get_active_tenant

        tenant = _get_active_tenant(request)
        if tenant is None:
            return {}
        ids = None if qs is None else qs.order_by().values("pk")
        return {pk: rows[0].state
                for pk, rows in known.open_problems(request, tenant, kind, ids).items()}

    def filter_fn(qs, request, wanted):
        return qs.filter(pk__in=[pk for pk, state in states(request).items() if state in wanted])

    def count_fn(qs, request, selected):
        n = Counter(states(request, qs).values())
        return [{"value": v, "label": None, "count": n[v]}
                for v in ("reported", "taken") if n[v] or v in selected]

    return Facet(kind="custom", filter_fn=filter_fn, count_fn=count_fn)


def _ports_prepare(qs, request):
    """The stored port counts (api.port_stats), built first where a tenant
    has none yet."""
    from . import list_summaries, port_stats
    from .port_utilization_list import _count_virtual
    from .views import _get_active_tenant

    tenant = _get_active_tenant(request)
    if tenant is not None:
        list_summaries.ensure(port_stats.KIND, tenant)
    return port_stats.annotate(qs, _count_virtual(request))


def _ports_between(qs, request, lo, hi):
    """The Ports range: devices whose ports are used between ``lo`` and
    ``hi`` percent. A device without counted ports has no percentage."""
    qs = _ports_prepare(qs, request).filter(pu_pct__isnull=False)
    if lo is not None:
        qs = qs.filter(pu_pct__gte=lo)
    if hi is not None:
        qs = qs.filter(pu_pct__lte=hi)
    return qs


def _cooling_prepare(qs, request):
    from .cooling import annotate_devices

    if "cooling_effective" in qs.query.annotations:
        return qs
    return annotate_devices(qs)


def _vuln_facets(kind: str) -> dict:
    """The Vulnerabilities column's facets (#451): the worst open priority
    and the KEV flag - empty while vulnerability data is off."""
    from vulnerabilities import host_columns as vh

    return {
        "vulnerabilities": Facet(kind="buckets", prepare=vh.prepare(kind),
                                 buckets=vh.priority_buckets, labels=vh.LABELS,
                                 counter=vh.priority_counter(kind)),
        "vuln_kev": Facet(kind="buckets", prepare=vh.prepare(kind), buckets=vh.kev_buckets,
                          labels={"yes": "Known exploited", "no": "Not in KEV"},
                          classify=vh.kev_classify),
    }


def _os_updated() -> Facet:
    """The day of the newest update on the host (``discovery.host_updates``)."""
    from discovery import host_updates

    return Facet(kind="buckets", buckets=host_updates.buckets, labels=host_updates.LABELS)


def _vuln_sort(kind: str) -> Sort:
    from vulnerabilities import host_columns as vh

    return Sort(("_sort_vuln",), vh.sort_prepare(kind))


def _vuln_score_sort(kind: str) -> Sort:
    from vulnerabilities import host_columns as vh

    return Sort(("_sort_vuln_score",), vh.score_sort_prepare(kind))


# ─── Devices ─────────────────────────────────────────────────────────────────

def device_table_rows():
    """The device list's base for the slim row: the joins and prefetches its
    columns read - the config template, room, DIN rail and the per-row
    counts only the full row (or the detail page) carries are left out."""
    from .applications import software_end_annotations
    from .models import Device

    return (
        Device.objects.select_related(
            "device_type", "device_type__platform", "device_type__manufacturer",
            "site", "site__region", "primary_ip",
            "role", "rack", "status", "platform", "platform__eol_mapping",
        )
        .prefetch_related(
            # TAGS: the shared to_attr prefetch (core.tags).
            *_device_prefetches(),
        )
        .annotate(
            **support_coverage.device_annotations(),
            **software_end_annotations("device"),
        )
        .order_by(natural("name"))
    )


def _device_prefetches():
    from core.tags import TAGS
    from profiles.models import DeviceProfileAssignment

    return (TAGS, "secondary_ip", "oob_ip", "cabinet", "station",
            _profiles_prefetch(DeviceProfileAssignment))


def _profiles_prefetch(model):
    """A device's or VM's profile assignments as a plain list (#483)."""
    return listed.prefetch("device_profile_assignments",
                           model.objects.select_related("profile"))


def _device_config_template(qs):
    from .models import ExportTemplate

    return qs.prefetch_related(*(
        Prefetch(f"{path}config_template",
                 queryset=ExportTemplate.objects.defer("template_code", "description"))
        for path in ("", "role__", "platform__")
    ))


def _device_count(name, model_name):
    def need(qs):
        from . import models as m
        from .viewsets import _count_of

        return qs.annotate(**{f"{name}_annotated": _count_of(getattr(m, model_name), "device")})

    return need


DEVICE_TABLE = TableSpec(
    facets={
        "problem": _problem_facet("device"),
        "status": fk("status", color="color", none_label="No status", text=True),
        "role": fk("role", color="color", none_label="No role"),
        "platform": fk("platform", none_label="No platform"),
        "eol": Facet(kind="buckets", buckets=_eol_buckets("platform__eol_mapping__")),
        "coverage": Facet(kind="buckets", prepare=_coverage_prepare, buckets=_coverage_buckets,
                          counter=_coverage_counter),
        "type": fk("device_type", none_label="No type"),
        "manufacturer": value("device_type__manufacturer__name"),
        "cooling": value("cooling_effective", prepare=_cooling_prepare),
        "site": fk("site", none_label="No site"),
        "station": fk("station", none_label="No station"),
        "software_version": value("software_version"),
        "software_target": Facet(kind="buckets", prepare=_software_target_prepare,
                                 buckets=_software_target_buckets,
                                 counter=software_target.count_states),
        "expected_on": Facet(kind="buckets", buckets=arrival.buckets, labels=arrival.LABELS),
        "ips": Facet(kind="range", between=_address_range("device")),
        "ports": Facet(kind="range", between=_ports_between),
        "os_updated": _os_updated(),
        **_vuln_facets("device"),
        "tags": TAGS_FACET,
    },
    sorts={
        "name": nat("name"),
        "status": nat("status__name"),
        "role": nat("role__name"),
        "platform": nat("platform__name"),
        "eol": _eol_sort("platform__eol_mapping__"),
        "coverage": _coverage_sort(),
        "lifecycle_next": _lifecycle_sort(device=True),
        "type": nat("device_type__name"),
        "manufacturer": nat("device_type__manufacturer__name"),
        "cooling": Sort(("cooling_effective",), _cooling_prepare),
        "site": nat("site__name"),
        "rack": nat("rack__name"),
        "cabinet": nat("cabinet__name"),
        "station": nat("station__name"),
        "station_slot": by("station_slot"),
        # Rows without one last, both ways.
        "serial": Sort((NullIf("serial_number", Value("")),)),
        "ips": _address_sort("device"),
        "ports": Sort(("pu_pct",), _ports_prepare),
        "software_version": nat("software_version"),
        "software_target": Sort(("_software_target",), _software_target_prepare),
        "device_profiles": _profiles_sort("device"),
        "os_updated": by("os_fact__last_updated_on"),
        "vulnerabilities": _vuln_sort("device"),
        "vuln_score": _vuln_score_sort("device"),
        "expected_on": by("expected_on"),
        "tags": _tags_sort(),
        "updated": by("updated_at"),
    },
    fields=(
        "id", "numid", "name", "permissions", "status", "role", "platform",
        "effective_platform", "coverage", "lifecycle_next", "device_type",
        "cooling_method", "effective_cooling_method", "site", "rack", "cabinet",
        "station", "station_slot", "serial_number", "software_version",
        "software_target", "ip_count", "primary_ip",
        "secondary_ip", "oob_ip", "description", "device_profiles", "tags",
        "custom_fields", "created_at", "updated_at", "vulnerabilities",
        "vulnerability_summary", "expected_on", "arrival", "os_updated_on",
    ),
    cheap={
        # On the slim base already, or a join of it.
        "asset_tag": None, "comments": None, "airflow": None, "effective_airflow": None,
        "warranty_end": None, "order_ref": None, "software_version_seen_at": None,
        "software_version_source": None, "position": None, "face": None,
        "rack_side": None, "u_height": None, "rack_width": None, "latitude": None,
        "longitude": None, "icon": None, "vc_position": None, "vc_priority": None,
        "width_mm": None, "height_mm": None, "depth_mm": None,
        "effective_width_mm": None, "effective_height_mm": None,
        "effective_depth_mm": None, "din_offset_mm": None,
        "location": lambda qs: qs.select_related("location"),
        "cluster": lambda qs: qs.select_related("cluster"),
        "room": lambda qs: qs.prefetch_related("room"),
        "din_rail": lambda qs: qs.prefetch_related("din_rail"),
        "config_template": _device_config_template,
        "interface_count": _device_count("interface_count", "Interface"),
        "install_count": _device_count("install_count", "InstalledSoftware"),
    },
)


# ─── Interfaces ──────────────────────────────────────────────────────────────

def interface_table_rows():
    """The interface list's base for the slim row: no far end, no addresses,
    no MAC objects, parents, bundles or children - the full row's eight
    reverse prefetches that the table never reads (#483, #487)."""
    from core.tags import TAGS

    from .models import VLAN, CableTermination, Interface, PortReservation, TunnelTermination

    return (
        Interface.objects.select_related("device", "vlan", "vlan__zone", "vrf", "status")
        .prefetch_related(
            TAGS,
            listed.prefetch(
                "terminations", CableTermination.objects.select_related("cable__status"),
            ),
            listed.prefetch(
                "reservations", PortReservation.objects.select_related("claimed_by"),
            ),
            listed.prefetch("tagged_vlans", VLAN.objects.select_related("zone")),
            listed.prefetch(
                "tunnel_terminations", TunnelTermination.objects.select_related("tunnel"),
            ),
        )
        .order_by(natural("device__name"), natural("name"))
    )


INTERFACE_TABLE = TableSpec(
    facets={
        "device": fk("device"),
        # Null is Active - how an interface's status reads everywhere, and
        # the key the list's links have always used.
        "status": fk("status", color="color", none_label="Active", none_key="none",
                     text=True),
        "tags": TAGS_FACET,
    },
    sorts={
        "device": Sort((natural("device__name"), natural("name"))),
        "name": Sort((natural("name"), natural("device__name"))),
        "status": nat("status__name"),
        "vlan": by("vlan__vlan_id"),
        "vrf": nat("vrf__name"),
        "type": nat("type"),
        "tags": _tags_sort(),
        "updated": by("updated_at"),
    },
    fields=(
        "id", "device", "name", "label", "type", "virtual", "mgmt_only",
        "combo_group", "snmp_name", "snmp_ignore", "tunnel_terminations",
        "enabled", "status", "speed", "mtu", "mode", "vlan", "tagged_vlans",
        "cable", "cable_count", "reservation", "mark_connected", "tags",
        "description", "custom_fields", "created_at", "updated_at",
    ),
    cheap={
        "is_uplink": None, "never_uplink": None, "evpn_mh_uplink": None,
        "duplex": None, "poe_mode": None, "poe_type": None, "wwn": None,
        "mac_address": None, "hide_label": None, "label_color": None,
        "lag_protocol": None, "lacp_mode": None, "lacp_rate": None,
        "lag_min_links": None, "lag_mode": None, "lag_hash_policy": None,
        "lag_miimon": None, "macsec_enabled": None, "macsec_cipher": None,
        "macsec_replay_window": None, "module_id": None, "vrf": None,
        "macsec_keychain": lambda qs: qs.select_related("macsec_keychain"),
        "transceiver": lambda qs: qs.prefetch_related("transceiver"),
    },
)


# ─── Cables ──────────────────────────────────────────────────────────────────

def _cable_type_labels():
    from .models import Cable

    return {k: str(v) for k, v in Cable._meta.get_field("type").flatchoices}


def _tray_plan_facet() -> Facet:
    """The floor plans of the trays; one the reader may not view has no name
    in the rows and none here."""
    plain = fk("floor_plan")

    def count_fn(qs, request, selected):
        from auth_api.rbac import ViewableRows

        from .views import _get_active_tenant

        found = plain.count(qs, request, selected)
        plans = ViewableRows(request.user, _get_active_tenant(request))
        plans.prime("floorplan", _uuids(b["value"] for b in found))
        return [b for b in found if plans.may_view("floorplan", uuid.UUID(str(b["value"])))]

    return Facet(kind="custom", count_fn=count_fn,
                 filter_fn=lambda qs, request, values: qs.filter(
                     floor_plan_id__in=_uuids(values)))


def _uuids(values) -> list:
    out = []
    for v in values:
        try:
            out.append(uuid.UUID(str(v)))
        except ValueError:
            continue
    return out


TRAY_TABLE = TableSpec(
    facets={
        "tray_type": fk("tray_type", none_label="No type"),
        "floor_plan": _tray_plan_facet(),
        "site": fk("floor_plan__site", none_label="No site"),
        "level": value("level", labels=dict(TRAY_LEVELS)),
        "kind": value("kind", none_label="No kind"),
    },
    sorts={
        "name": nat("name"),
        "tray_type": nat("tray_type__name"),
        "floor_plan": nat("floor_plan__name"),
        "site": nat("floor_plan__site__name"),
        "level": by("level"),
        "kind": nat("kind"),
        "size": by("width_mm", "side_height_mm"),
        "updated": by("updated_at"),
    },
    fields=(
        "id", "name", "kind", "color", "tray_type", "floor_plan", "site", "level",
        "level_display", "elevation_mm", "width_mm", "side_height_mm", "capacity", "lane_names",
        "cable_count", "hidden_cable_count", "description", "permissions",
        "created_at", "updated_at",
    ),
)


CABLE_MANAGER_TABLE = TableSpec(
    facets={
        "accessory_type": fk("accessory_type", none_label="No model"),
        "kind": value("manager_kind", labels={"horizontal": "Horizontal", "vertical": "Vertical"}),
        "site": fk("rack__site", none_label="No site"),
    },
    sorts={
        "rack": nat("rack__name"),
        "site": nat("rack__site__name"),
        "units": by("u_from"),
        "kind": by("manager_kind"),
        "accessory_type": nat("accessory_type__name"),
    },
)


CABLE_TABLE = TableSpec(
    facets={
        "cable_type": fk("cable_type", none_label="No cable type"),
        "type": Facet(field="type", blank=True, labels=_cable_type_labels),
        "status": fk("status", color="color", none_label="No status", text=True),
        "tags": TAGS_FACET,
    },
    sorts={
        "status": nat("status__name"),
        "label": nat("label"),
        "cable_type": nat("cable_type__name"),
        "type": nat("type"),
        "tags": _tags_sort(),
        "updated": by("updated_at"),
    },
    fields=(
        "id", "numid", "label", "cable_type", "type", "type_display", "status", "description",
        "fiber_count", "strands", "is_fiber", "a_terminations", "b_terminations",
        "tags", "custom_fields", "created_at", "updated_at",
    ),
    cheap={"length": None, "length_unit": None, "length_source": None, "color": None,
           "outer_diameter_mm": None, "min_bend_mm": None, "pve_vnet": None},
)


# ─── Virtual machines ────────────────────────────────────────────────────────

VM_TABLE = TableSpec(
    facets={
        "problem": _problem_facet("virtualmachine"),
        "cluster": value("cluster__name"),
        "group": value("group__name"),
        "status": fk("status", color="color", none_label="No status", text=True),
        "power": value("power_state"),
        "synced_from": value("synced_from"),
        "site": fk("site", none_label="No site"),
        "role": fk("role", color="color", none_label="No role"),
        "platform": fk("platform", none_label="No platform"),
        "eol": Facet(kind="buckets", buckets=_eol_buckets("platform__eol_mapping__")),
        "software_version": value("software_version"),
        "software_target": Facet(kind="buckets", prepare=_software_target_prepare,
                                 buckets=_software_target_buckets,
                                 counter=software_target.count_states),
        "os_updated": _os_updated(),
        **_vuln_facets("virtual_machine"),
        "tags": TAGS_FACET,
    },
    sorts={
        "name": nat("name"),
        "cluster": nat("cluster__name"),
        "group": nat("group__name"),
        "status": nat("status__name"),
        "power": by("power_state"),
        "synced_from": nat("synced_from"),
        "vcpus": by("vcpus"),
        "memory": by("memory_mb"),
        "disk": by("disk_gb"),
        "site": nat("site__name"),
        "role": nat("role__name"),
        "platform": nat("platform__name"),
        "eol": _eol_sort("platform__eol_mapping__"),
        "lifecycle_next": _lifecycle_sort(device=False),
        "software_version": nat("software_version"),
        "software_target": Sort(("_software_target",), _software_target_prepare),
        "device_profiles": _profiles_sort("virtual_machine"),
        "os_updated": by("os_fact__last_updated_on"),
        "vulnerabilities": _vuln_sort("virtual_machine"),
        "vuln_score": _vuln_score_sort("virtual_machine"),
        "tags": _tags_sort(),
        "updated": by("updated_at"),
    },
    fields=(
        "id", "numid", "name", "cluster", "group", "status",
        "power_state", "power_state_at", "missing_since", "synced_from", "synced_from_id", "vcpus",
        "memory_mb", "disk_gb", "primary_ip", "site", "role", "platform",
        "lifecycle_next", "software_version", "software_target", "device_profiles", "tags",
        "description", "custom_fields", "created_at", "updated_at", "vulnerabilities",
        "vulnerability_summary", "os_updated_on",
    ),
    cheap={
        "device": None, "represents_device": None, "intended": None, "vmid": None,
        "cpu_type": None, "sockets": None, "image": None, "storage": None,
        "software_version_seen_at": None,
        "software_version_source": None, "hypervisor_options": None,
    },
)


# ─── Prefixes, VLANs, Circuits, Racks (#549) ─────────────────────────────────
#
# These four read the whole row (no ``fields``): their pages are the plain
# list's rows, one page at a time.

def _dhcp_buckets(request):
    from .models import Prefix

    scopes = Prefix._meta.get_field("dhcp_scopes").related_model.objects.filter(
        prefix_id=OuterRef("pk"))
    return {"scope": Q(Exists(scopes)), "__none__": ~Q(Exists(scopes))}


def _prefix_family(qs, request):
    from django.db.models.expressions import RawSQL

    if "_family" in qs.query.annotations:
        return qs
    return qs.annotate(_family=RawSQL('family("api_prefix"."cidr"::inet)', (),
                                      output_field=IntegerField()))


def _vlan_label(qs, request):
    """``<vid> · <name>``, the VLAN column's wording."""
    from django.db.models import CharField
    from django.db.models.functions import Cast, Concat

    if "_vlan_label" in qs.query.annotations:
        return qs
    return qs.annotate(_vlan_label=Concat(
        Cast("vlan__vlan_id", CharField()), Value(" · "), "vlan__name",
        output_field=CharField()))


#: Assignable hosts of the prefix - ``usable_host_count`` (api.models): an
#: IPv4 /30 or shorter less its network and broadcast, /31 two, /32 one; an
#: enumerable IPv6 prefix (4,096 addresses at most) less its anycast, /127
#: two, /128 one; NULL for a larger IPv6 prefix, which has no utilisation.
_HOSTS_SQL = """CASE
  WHEN family("api_prefix"."cidr"::inet) = 4 THEN CASE
    WHEN masklen("api_prefix"."cidr"::inet) <= 30
      THEN power(2, 32 - masklen("api_prefix"."cidr"::inet)) - 2
    WHEN masklen("api_prefix"."cidr"::inet) = 31 THEN 2 ELSE 1 END
  WHEN masklen("api_prefix"."cidr"::inet) >= 116 THEN CASE
    WHEN masklen("api_prefix"."cidr"::inet) <= 126
      THEN power(2, 128 - masklen("api_prefix"."cidr"::inet)) - 1
    WHEN masklen("api_prefix"."cidr"::inet) = 127 THEN 2 ELSE 1 END
END"""


def _prefix_util(qs, request):
    """``_util``: the Utilisation column's percentage in SQL - the page's
    ``utilisation_pct`` from the list's own ``ip_n``. None for a container
    and a large IPv6 prefix. A prefix that allocates from its ranges reads
    its ranges' fill on the page; here it sorts and filters by its network's
    (``Prefix.utilisation_with``)."""
    from django.db.models import ExpressionWrapper, FloatField
    from django.db.models.expressions import RawSQL
    from django.db.models.functions import Round

    if "_util" in qs.query.annotations:
        return qs
    hosts = RawSQL(_HOSTS_SQL, (), output_field=FloatField())
    # NULL hosts leave the figure NULL: LEAST() would skip a NULL.
    qs = qs.annotate(_util_raw=Round(ExpressionWrapper(
        F("ip_n") * Value(100.0) / hosts, output_field=FloatField())))
    return qs.annotate(_util=Case(
        When(status__slug="container", then=Value(None)),
        When(_util_raw__gt=100, then=Value(100.0)),
        default=F("_util_raw"), output_field=FloatField(),
    ))


def _prefix_util_between(qs, request, lo, hi):
    qs = _prefix_util(qs, request)
    if lo is not None:
        qs = qs.filter(_util__gte=lo)
    if hi is not None:
        qs = qs.filter(_util__lte=hi)
    return qs


PREFIX_TABLE = TableSpec(
    facets={
        "family": value("_family", prepare=_prefix_family),
        "status": fk("status", color="color", none_label="No status", text=True),
        "role": fk("role", color="color", none_label="No role", text=True),
        "dhcp": Facet(kind="buckets", buckets=_dhcp_buckets,
                      labels={"scope": "DHCP scope", "__none__": "-"}),
        "vlan": Facet(field="vlan_id", label="_vlan_label", prepare=_vlan_label,
                      none_label="No VLAN", uuid=True),
        "zone": fk("vlan__zone", none_label="No zone"),
        "site": fk("site", none_label="No site"),
        "utilisation": Facet(kind="range", between=_prefix_util_between),
        "vrfName": fk("vrf", color="color", none_key="__global__", none_label="Global"),
        "tags": TAGS_FACET,
    },
    sorts={
        "cidr": by("_net"),
        "status": nat("status__name"),
        "role": nat("role__name"),
        "dhcp": by("dhcp_scope_n"),
        "vlan": Sort(("vlan__vlan_id", natural("vlan__name"))),
        "zone": nat("vlan__zone__name"),
        "site": nat("site__name"),
        "utilisation": Sort(("_util",), _prefix_util),
        "vrf": nat("vrf__name"),
        "vrfName": nat("vrf__name"),
        "tags": _tags_sort(),
        "updated": by("updated_at"),
        # The page grouped by site: each site by name, the prefixes without
        # one last, and in a site the page's own order.
        "by_site": Sort((
            Case(When(site__isnull=True, then=Value(1)), default=Value(0),
                 output_field=IntegerField()),
            natural("site__name"), "site_id",
            Case(When(vrf__isnull=True, then=Value(0)), default=Value(1),
                 output_field=IntegerField()),
            natural("vrf__name"),
            "_net",
        )),
    },
    custom_facets=True,
    # The page groups by VRF and nests each VRF's prefixes by address: the
    # global table first, then each VRF by name, each in address order.
    default_sort=Sort((
        Case(When(vrf__isnull=True, then=Value(0)), default=Value(1),
             output_field=IntegerField()),
        natural("vrf__name"),
        "_net",
    )),
)


def _vlan_id_between(qs, request, lo, hi):
    if lo is not None:
        qs = qs.filter(vlan_id__gte=lo)
    if hi is not None:
        qs = qs.filter(vlan_id__lte=hi)
    return qs


VLAN_TABLE = TableSpec(
    facets={
        "status": fk("status", color="color", none_label="No status", text=True),
        "vlan_id": Facet(kind="range", between=_vlan_id_between),
        "site": fk("site", none_label="No site"),
        "vrf": fk("vrf", color="color", none_key="__global__", none_label="-"),
        "zone": fk("zone", none_label="No zone"),
        "tags": TAGS_FACET,
    },
    sorts={
        "status": nat("status__name"),
        "vlan_id": by("vlan_id"),
        "name": nat("name"),
        "site": nat("site__name"),
        "group": nat("group__name"),
        "vrf": nat("vrf__name"),
        "zone": nat("zone__name"),
        # The list's own visible-prefix count subquery (#448).
        "prefixes": by("prefix_n"),
        "tags": _tags_sort(),
        "updated": by("updated_at"),
    },
)


CIRCUIT_TABLE = TableSpec(
    facets={
        "problem": _problem_facet("circuit"),
        "provider": fk("provider", color="color", none_label="None"),
        "type": fk("type", color="color", none_label="None"),
        "status": fk("status", color="color", none_label="No status", text=True),
        "tags": TAGS_FACET,
    },
    sorts={
        "cid": nat("cid"),
        "provider": nat("provider__name"),
        "type": nat("type__name"),
        "status": nat("status__name"),
        "commit": by("commit_rate_kbps"),
        "tags": _tags_sort(),
        "updated": by("updated_at"),
    },
)


def _rack_devices(qs, request):
    from .models import Device

    n = (Device.objects.filter(rack_id=OuterRef("pk")).order_by()
         .values("rack_id").annotate(n=Count("pk")).values("n"))
    return qs.annotate(_device_n=Coalesce(Subquery(n, output_field=IntegerField()), 0))


#: Distinct units the rack's devices occupy - ``capacity.used_units``: a
#: placed device of a type that counts, its type's height from its position
#: (no type: one unit; a 0U type: none).
_USED_UNITS_SQL = """(
  SELECT COUNT(DISTINCT u) FROM "api_device" d
  LEFT JOIN "api_devicetype" t ON t."id" = d."device_type_id"
  CROSS JOIN LATERAL generate_series(
    d."position", d."position" + COALESCE(t."u_height", 1) - 1) AS u
  WHERE d."rack_id" = "api_rack"."id" AND d."position" IS NOT NULL
    AND NOT COALESCE(t."exclude_from_utilization", false)
    AND COALESCE(t."u_height", 1) > 0
)"""


def _rack_used(qs, request):
    """``_used``: units used over the rack's height, the Used column's bar."""
    from django.db.models import FloatField
    from django.db.models.expressions import RawSQL

    if "_used" in qs.query.annotations:
        return qs
    return qs.annotate(_used=RawSQL(
        f'{_USED_UNITS_SQL}::float / NULLIF("api_rack"."u_height", 0)', (),
        output_field=FloatField()))


def _cooling_labels():
    from .dcim_choices import COOLING_CAPABILITY_CHOICES

    return {k: str(v) for k, v in COOLING_CAPABILITY_CHOICES}


RACK_TABLE = TableSpec(
    facets={
        "site": fk("site", none_label="No site"),
        "role": fk("role", color="color", none_label="No role"),
        "status": fk("status", color="color", none_label="No status", text=True),
        "cooling": Facet(field="cooling_capability", blank=True, labels=_cooling_labels,
                         none_label="Not recorded"),
        "tags": TAGS_FACET,
    },
    sorts={
        "name": nat("name"),
        "site": Sort((natural("site__name"), natural("name"))),
        "role": nat("role__name"),
        "status": nat("status__name"),
        "height": by("u_height"),
        "devices": Sort(("_device_n",), _rack_devices),
        "utilisation": Sort(("_used",), _rack_used),
        "tags": _tags_sort(),
        "updated": by("updated_at"),
    },
)


__all__ = ["CABLE_TABLE", "CIRCUIT_TABLE", "DEVICE_TABLE", "INTERFACE_TABLE",
           "PREFIX_TABLE", "RACK_TABLE", "VLAN_TABLE", "VM_TABLE",
           "device_table_rows", "interface_table_rows"]
