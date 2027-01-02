"""DRF serializers - thin JSON projections of the domain models for the v2
React frontend. Kept narrow on purpose: each serializer ships what the
matching list / detail page actually renders, no kitchen-sink output.
"""
from __future__ import annotations

import copy
import functools
import ipaddress
import math
import os
import re

from django.core.exceptions import FieldDoesNotExist
from django.core.exceptions import ValidationError as DjangoValidationError
from django.db import transaction
from django.db.models import FloatField as ModelFloatField
from django.db.models import Q, QuerySet
from django.utils.text import slugify
from rest_framework.exceptions import APIException
from rest_framework.fields import empty
from drf_spectacular.types import OpenApiTypes
from drf_spectacular.utils import extend_schema_field, inline_serializer
from rest_framework import serializers

from core.hidden_fields import PermissionHiddenFieldsMixin, hidden_related_spec
from core.json_fields import JSONTextsField
from core.models import Tag, Tenant, TenantGroup
from core.tags import tags_of
from auth_api.people_scope import ANOTHER as ANOTHER_USER
from auth_api.people_scope import MasksCustomFields, keep_hidden
from auth_api.people_scope import current as people_now
from .listed import ListedManySerializer, listed
from .list_table import TableSerializerMixin
from customization.models import (
    CustomField, CustomFieldGroup, customizable_model_values,
)
from routing.models import RoutingKeychain
from . import raised_floor_geometry as rfg
from .real_size import reach_mm, size_mm
from .rooms import reconcile_room
from .dcim_choices import PLUGGABLE_INTERFACE_TYPES
from .key_exchange import BY_KEY as KEY_EXCHANGES
from .key_exchange import assess_profile, assess_tunnel, group_judgement, group_label
from .models import (
    RackKit,
    Antenna, AntennaTemplate, Application,
    Aggregate, ASN, AuxPort, AuxPortTemplate,
    CABINET_SIZE_FIELDS, DIN_PROFILE_CHOICES, FLOOR_PLAN_MAX_GRID, Cabinet, CabinetDuct, CabinetDuctTemplate, CabinetHole, CabinetHoleTemplate, CabinetRole, CabinetType, DinRail,
    DinRailTemplate, device_member_token,
    Cable, CableRoute, CableTermination, CableType, CableTypePart, Circuit, CircuitTermination,
    CircuitType, Cluster, ClusterGroup, ClusterType,
    VirtualMachineGroup,
    ConsolePort, ConsolePortTemplate, ConsoleServerPort,
    ConsoleServerPortTemplate,
    Contact, ContactAssignment, ContactGroup, ContactRole,
    Device, DeviceRole, DeviceType, FHRPGroup, FHRPGroupAssignment,
    ImageAttachment,
    Document, DocumentCategory,
    FiberSettings,
    FloorPlan, FloorPlanDrawing, FloorPlanRaisedFloorArea, FloorPlanStack, FloorPlanTile,
    FloorPlanTray,
    TrayLaneSet,
    TrayType,
    AreaType, BuildingMaterial, FloorPlanArea, FloorPlanLabel, FloorPlanWall, FloorTileType, FrontPort,
    SensitivityLabel,
    FrontPortTemplate, InterfaceTemplate,
    IPAddress, IPRange, IPRole, PrefixRole, Status, Interface, MACAddress, Manufacturer,
    AccessoryType,
    DeviceBay, DeviceBayTemplate, InventoryItem, InventoryItemTemplate,
    TopologyView,
    Module,
    ModuleBay, ModuleBayTemplate, ModuleInterfaceTemplate, ModulePowerPortTemplate,
    ModuleFrontPortTemplate, ModuleRearPortTemplate,
    ModuleType,
    NATRule,
    NumIdMixin, Platform, PlatformGroup, PortReservation,
    release_reservations_for, retire_port_placeholders, weight_kg,
    ConfigBundle, ConfigContext, CoolingFeed, CoolingSource, ExportTemplate, Location,
    LocationType,
    CoolingIntake, CoolingIntakeTemplate, CoolingOutflow, CoolingOutflowTemplate,
    PowerFeed, PowerOutlet,
    PowerOutletTemplate, PowerPanel, PowerPort, PowerPortTemplate,
    Prefix, Provider, ProviderNetwork, Rack, RackRole, RackType, Room,
    RackPathway, RackTypeAccessory, RearPort,
    RearPortTemplate, Region, RIR, RouteTarget, Service, ServiceTemplate,
    SiteMarker,
    DeviceTypeService, Site,
    VirtualMachine, VirtualDisk, VirtualSwitch, VMInterface, VLAN, VLANGroup,
    VRF, Zone,
    WirelessLAN, WirelessLANGroup,
    Tunnel, TunnelGroup, TunnelTermination, IPSecProfile,
    L2VPN, L2VPNTermination, Station, VirtualChassis,
    materialize_device_components,
)
from .capacity import (
    cooling_feed_capacity,
    cooling_feed_flow,
    cooling_source_capacity,
    rack_cooling,
    rack_power,
    used_units,
)
from .detail_counts import annotated
from .document_files import (
    DOCUMENT_MAX_BYTES,
    allowed_extensions,
    extension_of,
    holds_private_key,
)
# The far-end helpers moved to api.port_state (#248); re-exported here for
# the imports that predate the move.
from .port_state import (
    _TERMINATION_COMPONENTS as _TERMINATION_COMPONENTS,
    FAR_END_PREFETCH as FAR_END_PREFETCH,
    far_end as far_end,
    module_interfaces,
    scoped_far_end,
    termination_component as termination_component,
    visible_device_ids,
)
from .visible_counts import path_count, related_count, tagged_count, tenant_count, view_filter


def _visible_count(serializer, obj, rel_name: str) -> int:
    """Count of ``obj``'s ``rel_name`` rows the reader may view (#438): the
    number the related list shows them, not every site's rows."""
    return related_count(serializer.context.get("request"), obj, rel_name)


class ViewableListSerializer(serializers.ListSerializer):
    """A parent's nested child list cut to the rows the reader may view as
    ``rbac_slug`` - a tenant-wide circuit, tunnel or L2VPN lists only the
    ends inside the reader's site scope (#426)."""

    def __init__(self, *args, rbac_slug, tenant_path, **kwargs):
        self.rbac_slug = rbac_slug
        self.tenant_path = tenant_path
        super().__init__(*args, **kwargs)

    def to_representation(self, data):
        from .visible_ips import visible_children

        rows = visible_children(data, self.context, self.rbac_slug, self.tenant_path)
        return super().to_representation(rows)


def _device_profiles(serializer, obj) -> list[dict]:
    """A device's or VM's device profiles in order, each with its assignment
    state - the list column and the Overview's Profiles card. Served from the
    viewset's prefetch; empty for a reader who may not view assignments."""
    ctx = serializer.context
    if "_device_profiles_ok" not in ctx:
        request = ctx.get("request")
        ok = False
        if request is not None:
            from api.views import _get_active_tenant
            from auth_api import rbac

            ok = rbac.has_action(request.user, _get_active_tenant(request),
                                 "deviceprofileassignment", "view")
        ctx["_device_profiles_ok"] = ok
    if not ctx["_device_profiles_ok"]:
        return []
    return [
        {"id": str(a.profile_id), "assignment_id": str(a.pk), "name": a.profile.name,
         "slug": a.profile.slug, "color": a.profile.color, "state": a.state}
        for a in listed(obj, "device_profile_assignments")
    ]


def _transceiver_visible(serializer, item) -> bool:
    """Whether the reader may view the transceiver ``item`` an interface row
    names: the grant resolved once per request, a site- or constraint-scoped
    one for the whole page in one query."""
    ctx = serializer.context
    request = ctx.get("request")
    if request is None:
        return False
    if "_transceiver_filter" not in ctx:
        from api.views import _get_active_tenant
        from auth_api import rbac

        ctx["_transceiver_filter"] = rbac.row_filter(
            request.user, _get_active_tenant(request), "inventoryitem", "view")
    filt = ctx["_transceiver_filter"]
    if filt is None or filt is True:
        return filt is True
    seen = ctx.setdefault("_transceiver_seen", {})
    if item.pk not in seen:
        parent = getattr(serializer, "parent", None)
        rows = getattr(parent, "instance", None) if parent is not None else None
        ids = {item.pk}
        if rows is not None:
            for r in rows:
                t = r._state.fields_cache.get("transceiver")
                if t is not None:
                    ids.add(t.pk)
        ok = set(InventoryItem.objects.filter(filt, pk__in=ids).values_list("pk", flat=True))
        seen.update({i: i in ok for i in ids})
    return seen[item.pk]


def detail_only(default=None):
    """Mark a ``get_*`` method field as detail-page only.

    On a list action the wrapped getter is skipped and ``default`` (copied, so a
    ``{}`` or ``[]`` is never shared between rows) is returned instead - these
    are the per-object tab counts and blobs the detail page renders and a list
    page must not pay a query per row for. The ``detail_only`` flag on the
    wrapper is what ``api.list_fields`` reads to keep such a field out of the
    list-column catalog, where it would only ever read 0 or empty.

    Off the list, a ``<field>_annotated`` value on the row wins over the
    getter: the detail reads annotate their tab counts (api.detail_counts),
    so the getter's own query only runs for a row read without them.
    """

    def decorate(fn):
        attr = f"{fn.__name__.removeprefix('get_')}_annotated"

        @functools.wraps(fn)
        def wrapper(self, obj):
            view = self.context.get("view")
            if view is not None and getattr(view, "action", None) == "list":
                return copy.copy(default)
            value = getattr(obj, attr, None)
            if value is not None:
                return value
            return fn(self, obj)

        wrapper.detail_only = True
        return wrapper

    return decorate


class DocumentCountSerializerMixin(serializers.Serializer):
    """A detail-only ``document_count``: the documents attached to the object
    (#545), superseded versions included, as the Documents tab lists them.

    Counted only on a single-object read or write - these serializers also
    render many rows from nested actions (a device's IPs, a cluster's VMs),
    where a query per row would cost more than the tab count is worth. Any
    other read uses a ``document_count_annotated`` value or reads 0."""

    _DOCUMENT_COUNT_ACTIONS = frozenset({"retrieve", "create", "update", "partial_update"})

    document_count = serializers.SerializerMethodField()

    def get_document_count(self, obj) -> int:
        n = getattr(obj, "document_count_annotated", None)
        if n is not None:
            return n
        view = self.context.get("view")
        if getattr(view, "action", None) not in self._DOCUMENT_COUNT_ACTIONS:
            return 0
        return Document.objects.filter(
            object_type=obj._meta.label_lower, object_id=obj.pk
        ).count()

    get_document_count.detail_only = True  # kept out of the list-column catalog


def _changes(instance, attrs, *fields, norm=None) -> bool:
    """Whether a write changes any of ``fields`` (#389). A create sets them
    all; an update counts a field only when it is sent with a value that
    differs from the stored one, so an edit form sending a record back
    unchanged does not re-judge a rule the record predates. ``norm`` maps
    both sides to a comparable form (an address spelling, a set)."""
    if instance is None:
        return True
    for f in fields:
        if f not in attrs:
            continue
        new, old = attrs[f], getattr(instance, f, None)
        if norm is not None:
            new, old = norm(new), norm(old)
        if new != old:
            return True
    return False


def _ip_norm(value):
    """An address in one spelling, for ``_changes``; anything unparsable as is."""
    try:
        return ipaddress.ip_address(str(value).strip())
    except ValueError:
        return value


class LocalEntriesMixin:
    """Keeps a row to the catalog entries its site may use (api.local_use),
    for every serializer that writes one. In ``run_validation``, as many
    serializers override ``validate`` without calling super."""

    def run_validation(self, data=empty):
        attrs = super().run_validation(data)
        if isinstance(attrs, dict):
            self._check_local_entries(attrs)
        return attrs

    def _check_local_entries(self, attrs) -> None:
        from api import local_use
        from api.views import _get_active_tenant

        model = getattr(getattr(self, "Meta", None), "model", None)
        request = self.context.get("request")
        top = self.parent is None or isinstance(self.parent, serializers.ListSerializer)
        if model is None or request is None or not top or local_use.uses_of(model) is None:
            return
        instance = self.instance if isinstance(self.instance, model) else None
        tenant = _get_active_tenant(request)
        user = getattr(request, "user", None)
        only = getattr(request, "_rbac_editable_sites", None)
        errors = local_use.check_row(
            model, attrs, instance, user, tenant,
            editable=next(iter(only)) if isinstance(only, set) and len(only) == 1 else None)
        site = attrs.get("owning_site")
        if (not errors and site is not None and instance is not None
                and model in local_use.catalogs() and site.pk != instance.owning_site_id
                and local_use.applies(tenant)):
            said = local_use.elsewhere_message(
                instance, local_use.used_elsewhere(instance, site, user, tenant))
            if said:
                errors = {"owning_site": said}
        if errors:
            names = {f.source: name for name, f in self.fields.items() if not f.read_only}
            raise serializers.ValidationError(
                {names.get(k, k): [v] for k, v in errors.items()})


class FiniteFloatField(serializers.FloatField):
    """A float that is a number: ``float()`` also reads "nan" and "inf", and
    "nan" passes every minimum and maximum."""

    def to_internal_value(self, data):
        value = super().to_internal_value(data)
        if not math.isfinite(value):
            self.fail("invalid")
        return value


_FIELD_MAPPING = {**serializers.ModelSerializer.serializer_field_mapping,
                  ModelFloatField: FiniteFloatField}


class NumIdModelSerializer(LocalEntriesMixin, serializers.ModelSerializer):
    """``ModelSerializer`` that auto-exposes a read-only ``numid`` for any model
    that carries it (``NumIdMixin``), so every object surfaces its per-tenant
    human-readable number without each serializer re-listing the field (#82).

    The field is injected into ``get_field_names``; because the model column is
    ``editable=False``, DRF builds it read-only. Models without numid are
    untouched, so swapping this in for ``serializers.ModelSerializer`` is a no-op
    for them.
    """

    serializer_field_mapping = _FIELD_MAPPING

    def get_field_names(self, declared_fields, info):
        names = super().get_field_names(declared_fields, info)
        model = getattr(getattr(self, "Meta", None), "model", None)
        if (
            model is not None
            and isinstance(model, type)
            and issubclass(model, NumIdMixin)
            and "numid" not in names
        ):
            names = ["numid", *names]
        return names

    def run_validation(self, data=empty):
        """Validate, then fill a blank slug from the object's name.

        36 models carry a UNIQUE slug and their serializers accept a blank
        one, but nothing ever generated it - so every row created without an
        explicit slug stored "". The first was fine; the second hit the
        unique constraint and the API answered 409 (#104 - Locations, whose
        form has no slug field at all, so it was every second one).

        This sits in ``run_validation`` rather than ``validate`` on purpose:
        27 serializers override ``validate`` without calling super, and a
        fix they can silently skip is not a fix.
        """
        attrs = super().run_validation(data)
        return self._fill_blank_slug(attrs)

    # Catalogs treat the slug as identity, so two rows with the same name
    # SHOULD collide - that rejection is the feature ("you already have a
    # Cooling unit"). Serializers whose names legitimately repeat opt in to a
    # numeric suffix instead; Locations do, since a campus site can hold a
    # "Rack room" in each building.
    slug_autofill_unique = False
    # The fields a suffixed slug is unique within, where the model has them.
    slug_autofill_scope = ("tenant", "site")

    def _fill_blank_slug(self, attrs):
        """Derive a slug from the name when the caller left it blank. A
        caller-supplied slug is left exactly as sent."""
        model = getattr(getattr(self, "Meta", None), "model", None)
        if (
            model is None
            or not isinstance(attrs, dict)
            or not any(f.name == "slug" for f in model._meta.concrete_fields)
        ):
            return attrs
        if attrs.get("slug"):
            return attrs
        if self.instance is not None and getattr(self.instance, "slug", ""):
            # An emptied slug field keeps the slug it had.
            attrs.pop("slug", None)
            return attrs
        source = (
            attrs.get("name")
            or getattr(self.instance, "name", "")
            or attrs.get("cid")
            or ""
        )
        base = slugify(source)[:100] or "item"
        scope = {}
        for field in self.slug_autofill_scope:
            if any(f.name == field for f in model._meta.concrete_fields):
                value = attrs.get(field) or getattr(self.instance, field, None)
                if value is None and field == "tenant":
                    from api.views import _get_active_tenant

                    request = self.context.get("request")
                    value = (
                        _get_active_tenant(request) if request is not None else None
                    )
                if value is not None:
                    scope[field] = value
        if not self.slug_autofill_unique:
            attrs["slug"] = base
            return attrs
        taken = model._default_manager.filter(**scope)
        if self.instance is not None:
            taken = taken.exclude(pk=self.instance.pk)
        used = set(taken.values_list("slug", flat=True))
        candidate, n = base, 1
        while candidate in used:
            n += 1
            candidate = f"{base[:96]}-{n}"
        attrs["slug"] = candidate
        return attrs

    def _reject_nested_relation_inputs(self):
        """Guard against the common client mistake of sending a relation's
        *label* key (the nested read-only projection, e.g. ``device_type``,
        ``role``, ``site``, ``status``) instead of its write key
        (``device_type_id`` …).

        DRF silently drops input it has no writable field for, so such a
        payload would otherwise create a half-empty object and return 201 -
        exactly how real, structurally-invalid devices got created. We compare
        the raw input against each writable ``*_id`` field's relation source and
        raise a 400 that names the right key. Callers that already use the
        ``*_id`` convention (the frontend forms, the OpenAPI-typed clients) are
        untouched; only the mistaken label keys are flagged.

        Call from ``validate()`` on the big write serializers. It is a no-op
        for reads (no ``initial_data``) and for nested serializers.
        """
        raw = getattr(self, "initial_data", None)
        if not isinstance(raw, dict):
            return
        writable = {name for name, f in self.fields.items() if not f.read_only}
        errors = {}
        for name, field in self.fields.items():
            if field.read_only:
                continue
            source = field.source
            # Only ``*_id``-style aliases (source differs from the field name)
            # have a distinct label key a client could mistakenly send.
            if not source or source == "*" or source == name:
                continue
            # The label key is present, and isn't itself a writable field.
            if source in raw and source not in writable:
                errors[source] = (
                    f"'{source}' is a read-only field; send '{name}' with the "
                    f"object id instead."
                )
        if errors:
            raise serializers.ValidationError(errors)


# Models that carry no ``tenant`` column but ARE tenant-scoped through a parent
# relation - the lookup path used to scope them. Without this, the scoped field
# would pass such models through UNFILTERED, letting a client reference another
# tenant's Interface/VMInterface by id (cross-tenant FK smuggling, issue #59+).
# Tenant-scoped models whose tenant column is NULLABLE and where NULL means
# "legacy / global to the deployment" (pre-scoping tags). NULL rows remain
# referenceable by every tenant; they're just not writable by tenant users.
_NULLABLE_TENANT_MODELS = {"Tag"}

_PARENT_TENANT_PATH = {
    "Interface": "device__tenant",
    "VMInterface": "vm__tenant",
    "VirtualDisk": "vm__tenant",
    "FrontPort": "device__tenant",
    "RearPort": "device__tenant",
    "ConsolePort": "device__tenant",
    "ConsoleServerPort": "device__tenant",
    "PowerPort": "device__tenant",
    "PowerOutlet": "device__tenant",
    "CoolingIntake": "device__tenant",
    "CoolingOutflow": "device__tenant",
    "CoolingIntakeTemplate": "device_type__tenant",
    "PowerPortTemplate": "device_type__tenant",
    "RearPortTemplate": "device_type__tenant",
    "ModuleRearPortTemplate": "module_type__tenant",
    "AuxPort": "device__tenant",
    "DinRail": "cabinet__tenant",
    "CabinetDuct": "cabinet__tenant",
    "CabinetHole": "cabinet__tenant",
    "FloorPlanArea": "floor_plan__tenant",
    "FloorPlanTray": "floor_plan__tenant",
    "ModuleBay": "device__tenant",
    "Module": "device__tenant",
    "InventoryItem": "device__tenant",
    "DeviceBay": "device__tenant",
    "Antenna": "device__tenant",
}

# Models whose ownership is not one lookup path: the Q a row of the tenant
# matches. A synced DHCP scope or DNS zone rides its connection's tenant (its
# own tenant column stays NULL); a local one carries the tenant itself.
def _bimodal_tenant_q(tenant):
    return Q(connection__tenant=tenant) | Q(connection__isnull=True, tenant=tenant)


def _inventory_tenant_q(tenant):
    # A part on a device is its device's; a part in stock its site's.
    return Q(device__tenant=tenant) | Q(device__isnull=True, site__tenant=tenant)


_TENANT_Q = {
    "DhcpScope": _bimodal_tenant_q,
    "DnsZone": _bimodal_tenant_q,
    "InventoryItem": _inventory_tenant_q,
}


class TenantScopedPrimaryKeyRelatedField(serializers.PrimaryKeyRelatedField):
    """A ``PrimaryKeyRelatedField`` whose lookup queryset is scoped to the
    request's active tenant, so tenant A can't reference tenant B's objects by
    posting a foreign ``*_id``. Models with a ``tenant`` field scope on it;
    models that are tenant-scoped through a parent (Interface→device,
    VMInterface→vm, …) scope via ``_PARENT_TENANT_PATH``; genuinely global
    models pass through. With no request context (shell/tests) it passes through
    so internal callers aren't blocked.

    Under **enhanced site separation** the lookup is additionally narrowed for
    site-scoped users (their write grants all carry sites): Site targets to
    their own sites, site-bearing targets to those sites **or NULL-site
    (shared) rows**. Foreign-site FKs then fail at 400 validation instead of
    only at the post-save 403 guard - which stays authoritative either way.
    """

    def get_queryset(self):
        qs = super().get_queryset()
        request = self.context.get("request") if self.context else None
        if request is None or qs is None:
            return qs
        model = qs.model
        if any(f.name == "tenant" for f in model._meta.fields):
            path = "tenant"
        else:
            path = _PARENT_TENANT_PATH.get(model.__name__)
            if path is None:
                return qs  # genuinely global
        from api.views import _get_active_tenant

        tenant = _get_active_tenant(request)
        if tenant is None:
            return qs.none()
        if model.__name__ in _TENANT_Q:
            scoped = qs.filter(_TENANT_Q[model.__name__](tenant))
        elif model.__name__ in _NULLABLE_TENANT_MODELS:
            # Legacy/deployment-global rows (tenant NULL) stay referenceable.
            scoped = qs.filter(Q(**{path: tenant}) | Q(**{f"{path}__isnull": True}))
        else:
            scoped = qs.filter(**{path: tenant})
        return _site_fence(scoped, request, tenant)

    def to_internal_value(self, data):
        """The row's own value may always be sent back unchanged, also one
        its reader could not pick: a form sends every field, and a device
        with another site's local role was not to be saved at all (#610)."""
        try:
            return super().to_internal_value(data)
        except serializers.ValidationError:
            kept = self._value_kept(data)
            if kept is None:
                raise
            return kept

    def _value_kept(self, data):
        from django.db.models import Model

        many = isinstance(self.parent, serializers.ManyRelatedField)
        field = self.parent if many else self
        instance = getattr(field.parent, "instance", None)
        attrs = getattr(field, "source_attrs", None) or []
        if not isinstance(instance, Model) or len(attrs) != 1 or not data:
            return None
        current = getattr(instance, attrs[0], None)
        if many:
            current = next((o for o in current.all() if str(o.pk) == str(data)), None) if (
                hasattr(current, "all")) else None
        elif not isinstance(current, Model) or str(current.pk) != str(data):
            return None
        return current


class TenantScopedModelSerializer(LocalEntriesMixin, serializers.ModelSerializer):
    """A ``ModelSerializer`` whose generated relation fields are
    :class:`TenantScopedPrimaryKeyRelatedField`, so every FK/M2M taken from
    ``Meta.fields`` resolves only inside the active tenant (and, under site
    separation, the caller's sites). A foreign or unknown id is a 400 on that
    field. Explicitly declared relation fields still pick their own class."""

    serializer_field_mapping = _FIELD_MAPPING

    serializer_related_field = TenantScopedPrimaryKeyRelatedField


def _site_fence(qs, request, tenant):
    """Narrow an FK lookup queryset for site-scoped users when enhanced site
    separation is ON. No-op otherwise. ``editable_sites`` is memoised on the
    request - this field is instantiated many times per serializer."""
    from core.effective_settings import separation_enabled

    user = getattr(request, "user", None)
    if user is None or not getattr(user, "is_authenticated", False) or user.is_superuser:
        return qs
    if not separation_enabled(tenant):
        return qs
    if not hasattr(request, "_rbac_editable_sites"):
        from auth_api import rbac

        request._rbac_editable_sites = rbac.editable_sites(user, tenant)
    editable = request._rbac_editable_sites
    if editable is None:
        return qs  # edits any site → no fence
    from api.models import Site
    from auth_api.site_paths import CATALOG_SITE_PATHS, SITE_PATHS

    model = qs.model
    if model is Site:
        return qs.filter(pk__in=editable)
    # Placement types AND local/global catalogs (a site-1 device must not be
    # built on site-2's local device type). NULL = shared/global → offerable.
    slug = model._meta.model_name
    site_path = SITE_PATHS.get(slug) or CATALOG_SITE_PATHS.get(slug)
    if site_path and site_path != "id":
        from auth_api.site_paths import site_in_q, site_null_q

        return qs.filter(site_in_q(site_path, editable) | site_null_q(site_path))
    return qs


class OwningSiteSerializerMixin(serializers.Serializer):
    """Local/global catalog fields (enhanced site separation).

    Read: ``owning_site`` = ``{id, name} | null`` - null renders as "Global".
    Write: ``owning_site_id`` - tenant-scoped, and under separation a
    site-scoped user may only pick their own sites (the shared field fence).
    Include both names in ``Meta.fields``.
    """

    owning_site = serializers.SerializerMethodField()
    owning_site_id = TenantScopedPrimaryKeyRelatedField(
        queryset=Site.objects.all(),
        source="owning_site",
        write_only=True,
        required=False,
        allow_null=True,
    )

    def get_owning_site(self, obj) -> dict | None:
        s = getattr(obj, "owning_site", None)
        return {"id": str(s.id), "name": s.name} if s else None


class CopyOriginSerializerMixin(serializers.Serializer):
    """A local copy's origin (api.type_copies): ``copied_from`` =
    ``{id, name} | null``, ``copied_at``. Read only."""

    copied_from = serializers.SerializerMethodField()
    copied_at = serializers.DateTimeField(read_only=True)

    def get_copied_from(self, obj) -> dict | None:
        if getattr(obj, "copied_from_id", None) is None:
            return None
        name = getattr(obj, "copied_from_name", None)
        if name is None:
            name = obj.copied_from.name
        return {"id": str(obj.copied_from_id), "name": name}


class ObjectPermsSerializerMixin(serializers.Serializer):
    """Adds a read-only ``permissions`` field - ``{"change": bool, "delete":
    bool}`` for the *current user on this specific object*, in the active tenant.

    Unlike the frontend's type-level ``canDo`` map, this is **constraint-aware**:
    a grant restricted to certain rows (e.g. only ``status=active`` prefixes)
    reports ``change: false`` for an object outside that set, so the UI can hide
    an Edit button that would only 403. The API still enforces independently;
    this is presentation, not the boundary.

    The per-action constraint decision is resolved once per request and cached,
    so serializing a list stays cheap: superuser / ungranted / unconstrained
    rows never hit the DB; only a genuinely constrained grant runs one indexed
    ``pk`` lookup per row.

    Set ``rbac_object_type`` on the serializer to override the slug; it defaults
    to the model's ``model_name``.
    """

    rbac_object_type: str | None = None
    # Extra verbs a type wants reported per row (scripts: run, trust).
    rbac_extra_actions: tuple[str, ...] = ()

    permissions = serializers.SerializerMethodField()

    def _rbac_slug(self) -> str:
        return self.rbac_object_type or self.Meta.model._meta.model_name

    def get_permissions(self, obj) -> dict[str, bool]:
        from auth_api import rbac

        actions = ("change", "delete", *self.rbac_extra_actions)
        request = self.context.get("request")
        if request is None:
            return dict.fromkeys(actions, False)
        user = getattr(request, "user", None)
        if not getattr(user, "is_authenticated", False):
            return dict.fromkeys(actions, False)
        if getattr(user, "is_superuser", False):
            return dict.fromkeys(actions, True)

        from api.views import _get_active_tenant

        slug = self._rbac_slug()
        tenant = _get_active_tenant(request)
        # Per-request memo of the row-filter (constraints + site scope) so a
        # 50-row list resolves the grant once per action, not once per row.
        cache = getattr(request, "_rbac_rowfilter_cache", None)
        if cache is None:
            cache = request._rbac_rowfilter_cache = {}

        out: dict[str, bool] = {}
        for action in actions:
            key = (slug, action)
            if key not in cache:
                cache[key] = rbac.row_filter(user, tenant, slug, action)
            filt = cache[key]
            if filt is None:
                out[action] = False  # not granted
            elif filt is True:
                out[action] = True  # granted, no constraints/site → all rows
            else:
                # Site- and constraint-aware. Resolved for the whole page at
                # once: a site-scoped grant always yields a Q, so this branch
                # is the normal case for exactly the users it used to cost two
                # queries per row (#218).
                out[action] = obj.pk in self._rbac_allowed_pks(
                    request, obj, action, filt
                )
        return out

    def _rbac_allowed_pks(self, request, obj, action, filt) -> set:
        """The pks on this page that ``filt`` admits for ``action``.

        One ``pk__in`` query per page per action, cached on the request and
        keyed by the list being serialised. A detail view has no parent list,
        so it still costs the single lookup it always did.
        """
        model = type(obj)
        cache = getattr(request, "_rbac_allowed_pks_cache", None)
        if cache is None:
            cache = request._rbac_allowed_pks_cache = {}
        parent = getattr(self, "parent", None)
        rows = getattr(parent, "instance", None) if parent is not None else None
        # Look the page up before building it: this runs once per row per
        # action, and listing + collecting the whole page's pks on every call
        # made a list of N rows cost O(N^2) before the cache was consulted.
        key = (
            (model._meta.label_lower, action, None, obj.pk) if rows is None
            else (model._meta.label_lower, action, id(parent), id(rows))
        )
        # The entry keeps the page alive: an id() is only unique while its
        # object lives, and a freed list's id can come back for another list
        # later in the same request.
        hit = cache.get(key)
        if hit is not None and hit[0] is rows:
            return hit[1]
        if rows is None:
            page = [obj]
        else:
            try:
                page = list(rows)
            except TypeError:  # a single instance, not a list
                page = [rows]
        pks = [r.pk for r in page if isinstance(r, model)] or [obj.pk]
        allowed = set(
            model._default_manager.filter(pk__in=pks)
            .filter(filt)
            .values_list("pk", flat=True)
        )
        cache[key] = (rows, allowed)
        return allowed


class TaggableSerializerMixin(MasksCustomFields):
    """Persist ``tags`` for serializers backed by django-taggit's
    ``TaggableManager``. Without this, DRF's default ``create()`` /
    ``update()`` silently drops the value because ``tags`` isn't a real
    M2M field on the model - it's a custom manager descriptor.

    Used together with::

        tag_ids = PrimaryKeyRelatedField(source="tags", many=True,
                                         queryset=Tag.objects.all(), ...)

    Semantics:
    - POST / PUT with ``tag_ids`` → tags replaced with that list (empty list clears).
    - PATCH without ``tag_ids`` → tags untouched.
    """

    def create(self, validated_data):
        tags = validated_data.pop("tags", None)
        instance = super().create(validated_data)
        if tags is not None:
            # TaggableManager.set() expects Tag instances or strings, NOT
            # pks - PrimaryKeyRelatedField already resolved them to objects.
            instance.tags.set(tags)
        return instance

    def update(self, instance, validated_data):
        had_tags = "tags" in validated_data
        tags = validated_data.pop("tags", None)
        old_tags = (
            set(instance.tags.values_list("name", flat=True)) if had_tags else set()
        )
        instance = super().update(instance, validated_data)
        if had_tags:
            instance.tags.set(tags or [])
            new_tags = set(instance.tags.values_list("name", flat=True))
            if new_tags != old_tags:
                from audit.bulk import log_tag_change

                log_tag_change(
                    instance,
                    added=new_tags - old_tags,
                    removed=old_tags - new_tags,
                )
        return instance


def resolve_tag_ids(request, value, field: str = "tag_ids") -> list:
    """Tag ids from a raw payload resolved to the Tag rows the request may use.

    For the hand-written write paths (bulk create, bulk update) that skip a
    serializer: the same ``TenantScopedPrimaryKeyRelatedField`` the
    ``tag_ids`` field uses, so the same rules apply - ids only, the active
    tenant's tags plus the global ones, site-local tags fenced for site-scoped
    users - and the same 400 field errors. Never creates a tag: the tag
    manager would take a string as a new tag's name."""
    from rest_framework.exceptions import ValidationError

    class _Tags(serializers.Serializer):
        tag_ids = TenantScopedPrimaryKeyRelatedField(
            queryset=Tag.objects.all(), many=True, allow_empty=True,
        )

    ser = _Tags(data={"tag_ids": value}, context={"request": request})
    if not ser.is_valid():
        raise ValidationError({field: ser.errors["tag_ids"]})
    return ser.validated_data["tag_ids"]


class CustomFieldsSerializerMixin(MasksCustomFields):
    """Field-level validation of ``custom_fields`` against the active tenant's
    custom-field definitions. Subclasses set ``cf_model`` to the model slug
    (e.g. ``"prefix"``) and include ``custom_fields`` in ``Meta.fields``.

    The validator only runs when ``custom_fields`` is in the payload, so a
    PATCH that doesn't touch it leaves stored values alone.
    """

    cf_model: str | None = None

    def validate_custom_fields(self, value):
        from api.views import _get_active_tenant
        from customization.cf_validation import clean_custom_fields

        request = self.context.get("request")
        tenant = _get_active_tenant(request) if request is not None else None
        if tenant is None or not self.cf_model:
            return value
        cleaned, errors = clean_custom_fields(tenant, self.cf_model, value)
        if errors:
            raise serializers.ValidationError(errors)
        return cleaned


class TenantGroupMiniSerializer(serializers.ModelSerializer):
    class Meta:
        model = TenantGroup
        fields = ["id", "name", "slug"]


class TenantGroupSerializer(serializers.ModelSerializer):
    """Org-scoped, self-nesting tenant grouping; NetBox ``tenantgroup``
    hierarchies import losslessly."""

    slug = serializers.SlugField(required=False, allow_blank=True)
    parent = TenantGroupMiniSerializer(read_only=True)
    parent_id = serializers.PrimaryKeyRelatedField(
        source="parent", queryset=TenantGroup.objects.all(),
        write_only=True, required=False, allow_null=True,
    )
    tenant_count = serializers.SerializerMethodField()
    child_count = serializers.SerializerMethodField()

    def get_tenant_count(self, obj) -> int:
        n = getattr(obj, "tenant_n", None)
        if n is not None:
            return n
        # The tenants the Tenants list shows the reader (#448).
        request = self.context.get("request")
        user = getattr(request, "user", None)
        if request is None or getattr(user, "is_superuser", False):
            return obj.tenants.count()
        from auth_api.permissions import user_tenants

        return obj.tenants.filter(pk__in=user_tenants(user).values("pk")).count()

    def get_child_count(self, obj) -> int:
        n = getattr(obj, "child_n", None)
        return n if n is not None else obj.children.count()

    def validate(self, attrs):
        """Fill a blank slug from the name, and say which field clashes.

        A name in Cyrillic, Greek or CJK slugifies to nothing, and an empty
        slug is unique per organisation, so the second such group used to fail
        with a bare 409 (#568)."""
        attrs = super().validate(attrs)
        from django.utils.text import slugify

        from core.models import Organization

        slug = (attrs.get("slug") or "").strip()
        if self.instance is not None and not slug:
            attrs.pop("slug", None)  # blank on edit keeps the current slug
            return attrs
        org = self.instance.org if self.instance is not None else Organization.objects.first()
        taken = TenantGroup.objects.filter(org=org)
        if self.instance is not None:
            taken = taken.exclude(pk=self.instance.pk)
        if slug:
            if taken.filter(slug=slug).exists():
                raise serializers.ValidationError(
                    {"slug": "A group with this slug already exists."})
            attrs["slug"] = slug
            return attrs
        name = attrs.get("name") or (self.instance.name if self.instance else "")
        base = slugify(name)[:120] or "group"
        used = set(taken.filter(slug__startswith=base).values_list("slug", flat=True))
        slug, n = base, 2
        while slug in used:
            slug, n = f"{base}-{n}", n + 1
        attrs["slug"] = slug
        return attrs

    def validate_parent_id(self, value):
        if value and self.instance:
            node = value
            while node is not None:
                if node.pk == self.instance.pk:
                    raise serializers.ValidationError(
                        "This would create a cycle."
                    )
                node = node.parent
        return value

    class Meta:
        model = TenantGroup
        fields = ["id", "name", "slug", "parent", "parent_id", "description",
                  "tenant_count", "child_count", "created_at", "updated_at"]
        read_only_fields = ["id", "tenant_count", "child_count",
                            "created_at", "updated_at"]


class TenantPictureMixin(serializers.Serializer):
    picture = serializers.SerializerMethodField(help_text=(
        "``{url, ground}``, or null. ``ground`` is ``light`` or ``dark``: what it reads on."))

    def get_picture(self, obj) -> dict | None:
        return {"url": obj.picture.url, "ground": obj.picture_ground} if obj.picture else None


class TenantSerializer(TenantPictureMixin, DocumentCountSerializerMixin, NumIdModelSerializer):
    """Full read+write tenant. Stat counts come back so the list page can
    show rollups without an extra round trip."""

    group = TenantGroupMiniSerializer(read_only=True)
    group_id = serializers.PrimaryKeyRelatedField(
        source="group", queryset=TenantGroup.objects.all(),
        write_only=True, required=False, allow_null=True,
    )
    site_count = serializers.SerializerMethodField()
    prefix_count = serializers.SerializerMethodField()
    vlan_count = serializers.SerializerMethodField()
    ip_count = serializers.SerializerMethodField()
    #: A background run is deleting it: nobody can work in it.
    deleting = serializers.SerializerMethodField()
    permissions = serializers.SerializerMethodField(help_text=(
        "``{change, delete}``: what you may do with this tenant, by your rights in it."))

    def get_deleting(self, obj) -> bool:
        return obj.deleting_at is not None

    def get_permissions(self, obj) -> dict[str, bool]:
        from auth_api import rbac

        request = self.context.get("request")
        user = getattr(request, "user", None)
        if not getattr(user, "is_authenticated", False):
            return {"change": False, "delete": False}
        if not hasattr(self, "_writable"):
            self._writable = {}
        if obj.pk not in self._writable.get("asked", ()):
            # Asked once for the whole page.
            page = getattr(self.parent, "instance", None)
            page = page if isinstance(page, (list, tuple)) and obj in page else [obj]
            self._writable = {"asked": {t.pk for t in page}, **{
                action: rbac.writable_tenants(user, page, action, request.auth)
                for action in ("change", "delete")}}
        return {action: obj.pk in self._writable[action] for action in ("change", "delete")}

    # The list annotates the four counts (``*_n``); a single tenant counts.
    # Either way only the rows the reader may view in that tenant (#448).
    def _count(self, obj, annotated: str, rel_name: str) -> int:
        n = getattr(obj, annotated, None)
        return n if n is not None else tenant_count(self.context.get("request"), obj, rel_name)

    def get_site_count(self, obj) -> int:
        return self._count(obj, "site_n", "sites")

    def get_prefix_count(self, obj) -> int:
        return self._count(obj, "prefix_n", "prefixes")

    def get_vlan_count(self, obj) -> int:
        return self._count(obj, "vlan_n", "vlans")

    def get_ip_count(self, obj) -> int:
        return self._count(obj, "ip_n", "ip_addresses")

    class Meta:
        model = Tenant
        fields = [
            "id", "name", "slug", "color", "picture", "description", "is_active",
            "deleting", "permissions",
            "group", "group_id",
            "site_count", "prefix_count", "vlan_count", "ip_count",
            "created_at", "updated_at", "document_count",
        ]
        read_only_fields = ["id", "created_at", "updated_at"]


class TenantPickerSerializer(TenantPictureMixin, NumIdModelSerializer):
    """Light tenant shape - used by the topbar switcher and combo pickers."""

    class Meta:
        model = Tenant
        fields = ["id", "name", "slug", "color", "picture", "is_active"]


class TagListSerializer(serializers.ListSerializer):
    """``TagSerializer(many=True)`` on a ``tags`` field: reads the list a
    ``core.tags.TAGS`` prefetch left on the row instead of a per-row taggit
    queryset (#296); an object loaded without it still queries."""

    def get_attribute(self, instance):
        if self.source == "tags":
            return tags_of(instance)
        return super().get_attribute(instance)


class TagSerializer(NumIdModelSerializer):
    # Kept minimal on purpose: this is embedded read-only in every taggable
    # object's serializer (Prefix, IP, VRF, …). Do NOT add a usage count here
    # - it would fire one COUNT per tag per row on every list page.
    automatic = serializers.SerializerMethodField(help_text=(
        "Set by a rule: ``{since, rules: [{id, name, kind}]}``, kind ``tag_rule`` or "
        "``compliance_rule``. null = set by hand."))

    def get_automatic(self, obj) -> dict | None:
        # Read with the object's tags (core.tag_manager); a tag on its own has none.
        return getattr(obj, "automatic", None)

    class Meta:
        model = Tag
        fields = ["id", "name", "slug", "color", "text_color", "automatic"]
        list_serializer_class = TagListSerializer


class TagManageSerializer(OwningSiteSerializerMixin, ObjectPermsSerializerMixin, NumIdModelSerializer):
    """Read+write Tag for the Tags management page. Adds ``usage_count``, the
    tagged objects the reader may view (#438).

    The list viewset annotates ``usage_count_annotated`` (one subquery) so the
    method field is cheap there; on a single create/update response it falls
    back to a single COUNT.
    """

    usage_count = serializers.SerializerMethodField()
    is_global = serializers.BooleanField(read_only=True)

    def get_usage_count(self, obj) -> int:
        v = getattr(obj, "usage_count_annotated", None)
        return v if v is not None else tagged_count(self.context.get("request"), obj)

    def validate(self, attrs):
        """A name may exist once among the tags a tenant sees: its own (site-
        local ones included) and the deployment-global ones; a global tag's
        name, once across every tenant. Trimmed, case ignored."""
        attrs = super().validate(attrs)
        if "name" in attrs:
            attrs["name"] = (attrs["name"] or "").strip()
            from core.tags import tag_clash_message, tag_name_clash

            if self.instance is not None:
                tenant = self.instance.tenant
            else:
                from api.views import _get_active_tenant

                request = self.context.get("request")
                tenant = _get_active_tenant(request) if request is not None else None
            # No active tenant on a create: the view refuses it anyway, and a
            # NULL tenant here would wrongly mean "global".
            clash = None if (self.instance is None and tenant is None) else tag_name_clash(
                attrs["name"], tenant=tenant,
                exclude_pk=getattr(self.instance, "pk", None),
            )
            if clash is not None:
                raise serializers.ValidationError({"name": tag_clash_message(clash)})
        return attrs

    class Meta:
        model = Tag
        fields = [
            "owning_site", "owning_site_id", "permissions", "id", "name", "slug", "color",
            "text_color", "usage_count", "is_global"]
        read_only_fields = ["id", "slug", "text_color", "usage_count", "is_global"]


class SiteMiniSerializer(NumIdModelSerializer):
    class Meta:
        model = Site
        fields = ["id", "name"]


class RegionMiniSerializer(NumIdModelSerializer):
    class Meta:
        model = Region
        fields = ["id", "name", "slug"]


class SiteRegionMiniSerializer(SiteMiniSerializer):
    """A site plus its region, for the lists whose rows are placed at a site
    (devices, racks, VMs) - "which region is this in" is a column there. The
    plain SiteMiniSerializer stays two fields: a dozen other serializers embed
    it and their viewsets do not join the region. Callers must
    ``select_related("site__region")``."""

    region = RegionMiniSerializer(read_only=True)

    class Meta(SiteMiniSerializer.Meta):
        fields = ["id", "name", "region"]


class VLANMiniSerializer(NumIdModelSerializer):
    # zone rides along so tables embedding a VLAN (prefixes, interfaces) can
    # render its zone chip without a second fetch. Callers embedding this in
    # list endpoints should select_related("vlan__zone").
    zone = serializers.SerializerMethodField()

    class Meta:
        model = VLAN
        fields = ["id", "vlan_id", "name", "color", "zone"]

    @extend_schema_field(OpenApiTypes.OBJECT)
    def get_zone(self, obj):
        z = obj.zone
        if not z:
            return None
        return {
            "id": str(z.id), "name": z.name,
            "color": z.color, "text_color": z.text_color,
        }


class StatusMiniSerializer(NumIdModelSerializer):
    text_color = serializers.CharField(read_only=True)

    class Meta:
        model = Status
        # slug: lets clients key behavior (e.g. "planned" = reserved port)
        # without matching on the editable display name.
        fields = ["id", "name", "slug", "color", "text_color"]


class ArrivalSerializerMixin(serializers.Serializer):
    """``arrival``: ``due`` or ``late`` while the status is a planned one,
    else null (api.arrival)."""

    arrival = serializers.SerializerMethodField()

    def get_arrival(self, obj) -> str | None:
        from .arrival import arrival

        return arrival(obj)


def offered_status(value, model, instance):
    """``value`` when the catalog offers it to ``model`` - the pickers show
    only those, and the API holds to it too. An object already wearing
    another keeps it through an edit that leaves the status alone."""
    from .status_registry import status_label, status_offered

    if value is None or status_offered(value, model):
        return value
    if instance is not None and getattr(instance, "status_id", None) == value.id:
        return value
    raise serializers.ValidationError(
        f"“{value.name}” isn't a status for {status_label(model)}."
    )


class StatusSerializerMixin(serializers.Serializer):
    """Shared status fields for any model with a ``Status`` FK: a nested
    read-only ``status`` ({id,name,color,text_color}) + a write-only
    ``status_id``. Mix in before ``ModelSerializer``; add ``status_id`` to
    ``Meta.fields`` (``status`` is already there)."""

    status = StatusMiniSerializer(read_only=True)
    status_id = TenantScopedPrimaryKeyRelatedField(
        source="status",
        queryset=Status.objects.all(),
        write_only=True,
        required=False,
        allow_null=True,
    )

    def validate_status_id(self, value):
        return offered_status(value, self.Meta.model, self.instance)


class VLANSerializer(DocumentCountSerializerMixin, StatusSerializerMixin, CustomFieldsSerializerMixin, TaggableSerializerMixin, NumIdModelSerializer):
    """Read+write VLAN. Mirror PrefixSerializer's flat write payload."""

    cf_model = "vlan"
    site = SiteMiniSerializer(read_only=True)
    group = serializers.SerializerMethodField()
    vrf = serializers.SerializerMethodField()
    vrf_id = TenantScopedPrimaryKeyRelatedField(
        source="vrf", queryset=VRF.objects.all(),
        write_only=True, required=False, allow_null=True,
    )
    tags = TagSerializer(many=True, read_only=True)
    prefix_count = serializers.SerializerMethodField()
    l2vpn_count = serializers.SerializerMethodField()

    site_id = TenantScopedPrimaryKeyRelatedField(
        source="site", queryset=Site.objects.all(),
        write_only=True, required=False, allow_null=True,
    )
    group_id = TenantScopedPrimaryKeyRelatedField(
        source="group", queryset=VLANGroup.objects.all(),
        write_only=True, required=False, allow_null=True,
    )
    zone = serializers.SerializerMethodField()
    zone_id = TenantScopedPrimaryKeyRelatedField(
        source="zone", queryset=Zone.objects.all(),
        write_only=True, required=False, allow_null=True,
    )
    tag_ids = TenantScopedPrimaryKeyRelatedField(
        source="tags", queryset=Tag.objects.all(),
        write_only=True, required=False, many=True,
    )

    def get_prefix_count(self, obj) -> int:
        # The prefixes the reader may view (#448).
        n = getattr(obj, "prefix_n", None)
        return n if n is not None else _visible_count(self, obj, "prefixes")

    @detail_only(0)
    def get_l2vpn_count(self, obj) -> int:
        """L2VPNs terminating on this VLAN - the detail page's tab count."""
        return obj.l2vpn_terminations.count()

    @extend_schema_field(OpenApiTypes.OBJECT)
    def get_group(self, obj):
        g = obj.group
        return {"id": str(g.id), "name": g.name} if g else None

    @extend_schema_field(OpenApiTypes.OBJECT)
    def get_vrf(self, obj):
        return (
            {"id": str(obj.vrf_id), "name": obj.vrf.name, "rd": obj.vrf.rd or "",
             "color": obj.vrf.color or ""}
            if obj.vrf_id else None
        )

    @extend_schema_field(OpenApiTypes.OBJECT)
    def get_zone(self, obj):
        z = obj.zone
        if not z:
            return None
        return {
            "id": str(z.id), "name": z.name,
            "color": z.color, "text_color": z.text_color,
        }

    def validate_color(self, value):
        import re

        if value and not re.fullmatch(r"#[0-9a-fA-F]{6}", value):
            raise serializers.ValidationError(
                "Enter a 7-char hex color like #10b981, or leave it empty."
            )
        return value.lower()

    def validate(self, attrs):
        attrs = super().validate(attrs)
        group = attrs.get("group", getattr(self.instance, "group", None))
        site = attrs.get("site", getattr(self.instance, "site", None))
        vid = attrs.get("vlan_id", getattr(self.instance, "vlan_id", None))
        # The range is checked when the VID or the group changes: a VLAN left
        # outside a range narrowed before that was refused still takes other
        # edits, from its form too (#380, #389).
        placed = _changes(self.instance, attrs, "vlan_id", "group")
        if group is not None and vid is not None and placed:
            if not (group.min_vid <= vid <= group.max_vid):
                raise serializers.ValidationError(
                    {"vlan_id": f"VID must be within the group's range "
                                f"({group.min_vid}–{group.max_vid})."}
                )
        if vid is not None:
            self._check_vid_free(vid, group, site)
        return attrs

    def _check_vid_free(self, vid, group, site):
        """The VID's namespace is its group, else its site (#159).

        The database says the same thing in two constraints; this says it in
        a sentence, naming the scope that is actually taken - "already at
        Warsaw" is a fix someone can act on, an IntegrityError is not.
        """
        from api.views import _get_active_tenant

        request = self.context.get("request")
        tenant = (
            getattr(self.instance, "tenant", None)
            or (_get_active_tenant(request) if request is not None else None)
        )
        if tenant is None:
            return
        taken = VLAN.objects.filter(tenant=tenant, vlan_id=vid)
        if group is not None:
            taken = taken.filter(group=group)
            where = f"in {group.name}"
        else:
            taken = taken.filter(group__isnull=True, site=site)
            where = f"at {site.name}" if site is not None else "with no site"
        if self.instance is not None:
            taken = taken.exclude(pk=self.instance.pk)
        if taken.exists():
            raise serializers.ValidationError(
                {"vlan_id": f"VLAN {vid} already exists {where}."}
            )

    class Meta:
        model = VLAN
        fields = [
            "id", "vlan_id", "name", "color",
            "status", "status_id",
            "site", "site_id",
            "group", "group_id",
            "zone", "zone_id",
            "vrf", "vrf_id",
            "description",
            "tags", "tag_ids",
            "prefix_count", "l2vpn_count",
            "custom_fields",
            "created_at", "updated_at", "document_count",
        ]
        read_only_fields = ["id", "created_at", "updated_at"]


class VRFMiniSerializer(NumIdModelSerializer):
    class Meta:
        model = VRF
        fields = ["id", "name", "rd", "color"]


class SiteSerializer(CustomFieldsSerializerMixin, TaggableSerializerMixin, NumIdModelSerializer):
    """Read+write Site. Tags + VRF M2M + relation counts."""

    cf_model = "site"
    tags = TagSerializer(many=True, read_only=True)
    vrfs = VRFMiniSerializer(many=True, read_only=True)
    region = serializers.SerializerMethodField()
    prefix_count = serializers.SerializerMethodField()
    vlan_count = serializers.SerializerMethodField()
    # `location` on Site is a free-text postal address (not the Location
    # object). The UI calls it "Address"; `address` is a read+write alias so
    # API clients can use either name - `location` stays for backward
    # compatibility. Both map to the same model field.
    address = serializers.CharField(
        source="location", required=False, allow_blank=True
    )

    region_id = TenantScopedPrimaryKeyRelatedField(
        source="region", queryset=Region.objects.all(),
        write_only=True, required=False, allow_null=True,
    )
    tag_ids = TenantScopedPrimaryKeyRelatedField(
        source="tags", queryset=Tag.objects.all(),
        write_only=True, required=False, many=True,
    )
    vrf_ids = TenantScopedPrimaryKeyRelatedField(
        source="vrfs", queryset=VRF.objects.all(),
        write_only=True, required=False, many=True,
    )
    default_prefix = serializers.SerializerMethodField()
    default_prefix_id = TenantScopedPrimaryKeyRelatedField(
        source="default_prefix", queryset=Prefix.objects.all(),
        write_only=True, required=False, allow_null=True,
    )

    @extend_schema_field(OpenApiTypes.OBJECT)
    def get_region(self, obj):
        return (
            {"id": str(obj.region_id), "name": obj.region.name}
            if obj.region_id else None
        )

    @extend_schema_field(OpenApiTypes.OBJECT)
    def get_default_prefix(self, obj):
        return (
            {"id": str(obj.default_prefix_id), "cidr": obj.default_prefix.cidr}
            if obj.default_prefix_id else None
        )

    def validate_default_prefix_id(self, value):
        # A site's default must be a prefix that actually applies there: its own,
        # or a shared/container one with no site. Anything else would hand staff
        # a default from someone else's site.
        if value is not None and value.site_id:
            site_id = self.instance.id if self.instance else None
            if str(value.site_id) != str(site_id):
                raise serializers.ValidationError(
                    "Pick a prefix at this site, or a shared one with no site."
                )
        return value

    device_count = serializers.SerializerMethodField()
    vm_count = serializers.SerializerMethodField()
    rack_count = serializers.SerializerMethodField()
    cabinet_count = serializers.SerializerMethodField()
    contact_count = serializers.SerializerMethodField()
    circuit_count = serializers.SerializerMethodField()
    location_count = serializers.SerializerMethodField()
    document_count = serializers.SerializerMethodField()

    # The tab counts marked @detail_only are for the site page; the list
    # renders four counts, annotated once per page by the viewset (#180).

    def get_prefix_count(self, obj) -> int:
        n = getattr(obj, "prefix_n", None)
        return n if n is not None else obj.prefixes.count()

    def get_vlan_count(self, obj) -> int:
        n = getattr(obj, "vlan_n", None)
        return n if n is not None else obj.vlan_set.count()

    def get_device_count(self, obj) -> int:
        n = getattr(obj, "device_n", None)
        return n if n is not None else obj.device_set.count()

    def get_vm_count(self, obj) -> int:
        n = getattr(obj, "vm_n", None)
        return n if n is not None else obj.virtual_machines.count()

    @detail_only(0)
    def get_rack_count(self, obj) -> int:
        return obj.racks.count()

    @detail_only(0)
    def get_cabinet_count(self, obj) -> int:
        return obj.cabinets.count()

    @detail_only(0)
    def get_contact_count(self, obj) -> int:
        # ContactAssignment binds by a "app.model" label + object_id string,
        # not a ContentType FK.
        return ContactAssignment.objects.filter(
            object_type="api.site", object_id=str(obj.id)
        ).count()

    @detail_only(0)
    def get_circuit_count(self, obj) -> int:
        # Distinct circuits landing here, not raw terminations - a circuit with
        # both ends at one site still counts once.
        return obj.circuit_terminations.values("circuit").distinct().count()

    @detail_only(0)
    def get_location_count(self, obj) -> int:
        # Every location at the site, whatever its depth in the tree.
        return obj.locations.count()

    @detail_only(0)
    def get_document_count(self, obj) -> int:
        # Document binds by "app.model" label + object_id, like contacts.
        # Own rows only - a superseded version is still a row on the tab.
        return Document.objects.filter(
            object_type="api.site", object_id=obj.id
        ).count()

    def validate_code(self, value):
        value = (value or "").strip()
        if not value:
            return ""
        if self.instance is not None:
            tenant = self.instance.tenant
        else:
            from api.views import _get_active_tenant

            request = self.context.get("request")
            tenant = _get_active_tenant(request) if request else None
        qs = Site.objects.filter(tenant=tenant, code__iexact=value)
        if self.instance:
            qs = qs.exclude(pk=self.instance.pk)
        if tenant is not None and qs.exists():
            raise serializers.ValidationError("Another site already uses this short name.")
        return value

    def validate_time_zone(self, value):
        if not value:
            return value
        from zoneinfo import ZoneInfo, available_timezones

        if value not in available_timezones():
            try:
                ZoneInfo(value)
            except Exception:
                raise serializers.ValidationError(
                    "Unknown time zone - use an IANA name like "
                    "'Europe/Copenhagen'."
                )
        return value

    class Meta:
        model = Site
        fields = [
            "id", "name", "code", "region", "region_id", "location", "address",
            "description",
            "time_zone",
            "latitude", "longitude",
            "color", "icon",
            "gateway_policy",
            "default_prefix", "default_prefix_id",
            "vrfs", "vrf_ids",
            "tags", "tag_ids",
            "prefix_count", "vlan_count",
            "device_count", "vm_count", "rack_count", "cabinet_count", "contact_count",
            "circuit_count", "location_count", "document_count",
            "custom_fields",
            "created_at", "updated_at",
        ]
        read_only_fields = ["id", "created_at", "updated_at"]


class RouteTargetMiniSerializer(NumIdModelSerializer):
    class Meta:
        model = RouteTarget
        fields = ["id", "name"]


class RouteTargetSerializer(OwningSiteSerializerMixin, ObjectPermsSerializerMixin, CustomFieldsSerializerMixin, TaggableSerializerMixin, NumIdModelSerializer):
    """Read+write Route Target with vrf-usage counts for the list view."""

    cf_model = "routetarget"
    import_vrf_count = serializers.SerializerMethodField()
    export_vrf_count = serializers.SerializerMethodField()
    vrf_count = serializers.SerializerMethodField()
    tags = TagSerializer(many=True, read_only=True)
    tag_ids = TenantScopedPrimaryKeyRelatedField(
        source="tags", queryset=Tag.objects.all(),
        write_only=True, required=False, many=True,
    )

    def _vrfs(self, obj, rel: str) -> list:
        """The VRFs importing or exporting the target that the reader may
        view (#448): the viewset prefetches only those; a lone instance
        reads them."""
        if rel in getattr(obj, "_prefetched_objects_cache", {}):
            return list(getattr(obj, rel).all())
        f = view_filter(self.context.get("request"), VRF)
        return [] if f is None else list(getattr(obj, rel).filter(f))

    def get_import_vrf_count(self, obj) -> int:
        return len(self._vrfs(obj, "importing_vrfs"))

    def get_export_vrf_count(self, obj) -> int:
        return len(self._vrfs(obj, "exporting_vrfs"))

    def get_vrf_count(self, obj) -> int:
        # Distinct VRFs importing OR exporting this target - the VRFs tab's
        # ``?rt=`` filter. A VRF doing both counts once, so the two counts
        # above can't simply be summed. Read through the viewset's prefetch
        # so the list costs no extra query per row.
        return len(
            {v.pk for v in self._vrfs(obj, "importing_vrfs")}
            | {v.pk for v in self._vrfs(obj, "exporting_vrfs")}
        )

    class Meta:
        model = RouteTarget
        fields = [
            "owning_site", "owning_site_id", "permissions",
            "id", "name", "description",
            "import_vrf_count", "export_vrf_count", "vrf_count",
            "tags", "tag_ids",
            "custom_fields",
            "created_at", "updated_at",
        ]
        read_only_fields = ["id", "created_at", "updated_at"]


class VRFSerializer(DocumentCountSerializerMixin, OwningSiteSerializerMixin, ObjectPermsSerializerMixin, CustomFieldsSerializerMixin, TaggableSerializerMixin, NumIdModelSerializer):
    """Read+write VRF. Same flat-write pattern as PrefixSerializer."""

    cf_model = "vrf"
    import_targets = RouteTargetMiniSerializer(many=True, read_only=True)
    export_targets = RouteTargetMiniSerializer(many=True, read_only=True)
    prefix_count = serializers.SerializerMethodField()
    ip_count = serializers.SerializerMethodField()
    vlan_count = serializers.SerializerMethodField()
    static_route_count = serializers.SerializerMethodField()
    bgp_session_count = serializers.SerializerMethodField()
    tags = TagSerializer(many=True, read_only=True)

    import_target_ids = TenantScopedPrimaryKeyRelatedField(
        source="import_targets", queryset=RouteTarget.objects.all(),
        write_only=True, required=False, many=True,
    )
    export_target_ids = TenantScopedPrimaryKeyRelatedField(
        source="export_targets", queryset=RouteTarget.objects.all(),
        write_only=True, required=False, many=True,
    )
    tag_ids = TenantScopedPrimaryKeyRelatedField(
        source="tags", queryset=Tag.objects.all(),
        write_only=True, required=False, many=True,
    )

    enforce_unique = serializers.BooleanField(
        required=False,
        help_text="Has no effect: a prefix or address is always unique in its VRF. "
                  "Kept for existing scripts.",
    )

    # The list viewset annotates these once per page (#196); a lone instance
    # (create/update responses) falls back to a live count. Either way only
    # the rows the reader may view: a VRF spans sites (#448).
    def get_prefix_count(self, obj) -> int:
        n = getattr(obj, "prefix_n", None)
        return n if n is not None else _visible_count(self, obj, "prefixes")

    def get_vlan_count(self, obj) -> int:
        n = getattr(obj, "vlan_n", None)
        return n if n is not None else _visible_count(self, obj, "vlans")

    def get_ip_count(self, obj) -> int:
        n = getattr(obj, "ip_n", None)
        return n if n is not None else _visible_count(self, obj, "ip_addresses")

    # The routing tab counts are for the VRF's own page; the list never
    # renders them and they are a query per row.
    @detail_only(0)
    def get_static_route_count(self, obj) -> int:
        return obj.static_routes.count()

    @detail_only(0)
    def get_bgp_session_count(self, obj) -> int:
        return sum(i.sessions.count() for i in obj.bgpinstances.all())

    class Meta:
        model = VRF
        fields = [
            "owning_site", "owning_site_id", "permissions",
            "id", "name", "rd", "color", "description", "enforce_unique",
            "import_targets", "import_target_ids",
            "export_targets", "export_target_ids",
            "tags", "tag_ids",
            "prefix_count", "ip_count", "vlan_count", "static_route_count",
            "bgp_session_count",
            "custom_fields",
            "created_at", "updated_at", "document_count",
        ]
        read_only_fields = ["id", "created_at", "updated_at"]


def prefix_descendant_counts(prefixes, request=None) -> dict:
    """``{prefix id: number of other prefixes inside it}`` for ``prefixes``,
    counted within the same tenant and VRF - what Postgres ``cidr::inet <<=``
    gives, ids other than the prefix's own. With a ``request``, only the
    prefixes its reader may view count (#448); without one, all do.

    One query for the given rows alone: each row's children are found
    through the ``prefix_cidr_inet_gist`` index, so a page costs its own
    rows whatever the tenant holds (#533). The pass over every prefix of
    the tenant this replaced (#337) grew with the tenant."""
    from django.db import connection

    rows = [p for p in prefixes]
    if not rows:
        return {}
    out = {p.id: 0 for p in rows}
    visible = view_filter(request, Prefix)
    if visible is None:
        return out
    page = [p for p in rows if p.network is not None]
    if not page:
        return out
    children = (
        Prefix.objects.filter(visible)
        .filter(tenant_id__in={p.tenant_id for p in page})
        .order_by()
        .values("id", "tenant_id", "vrf_id", "cidr")
    )
    sql, params = children.query.sql_with_params()
    with connection.cursor() as cur:
        cur.execute(
            "SELECT p.id, COUNT(c.id) FROM unnest(%s::uuid[], %s::uuid[], %s::uuid[],"
            " %s::inet[]) AS p(id, tenant_id, vrf_id, net)"
            f" JOIN ({sql}) c ON c.tenant_id = p.tenant_id"
            " AND c.vrf_id IS NOT DISTINCT FROM p.vrf_id AND c.id <> p.id"
            " AND c.cidr::inet <<= p.net GROUP BY p.id",
            [
                [str(p.id) for p in page],
                [str(p.tenant_id) for p in page],
                [str(p.vrf_id) if p.vrf_id else None for p in page],
                [str(p.network) for p in page],
                *params,
            ],
        )
        for pk, n in cur.fetchall():
            out[pk] = n
    return out


class PrefixRoleMiniSerializer(NumIdModelSerializer):
    text_color = serializers.CharField(read_only=True)

    class Meta:
        model = PrefixRole
        fields = ["id", "name", "slug", "color", "text_color"]


class PrefixSerializer(DocumentCountSerializerMixin, StatusSerializerMixin, ObjectPermsSerializerMixin, CustomFieldsSerializerMixin, TaggableSerializerMixin, NumIdModelSerializer):
    """Read+write shape for the /prefixes list page in v2.

    Nested mini-serializers on read so the React table can render names
    and colors without a second round-trip. Write side uses
    ``*_id`` fields (UUIDs) - keeps the form payload flat and avoids the
    nested-write headaches DRF is famous for.
    """

    cf_model = "prefix"
    # Not columns (see api.list_fields): flags the page reads to draw a row,
    # the allocation figures the prefix page charts, and tab counts that are
    # computed for a single prefix only and read 0 on a list.
    list_columns_exclude = (
        "family", "is_enumerable", "has_descendants", "vlan_vrf_mismatch",
        "allocation", "dns_record_count", "static_route_count",
    )

    # ── read-only nested projections ────────────────────────────────────
    site = SiteMiniSerializer(read_only=True)
    vlan = VLANMiniSerializer(read_only=True)
    role = PrefixRoleMiniSerializer(read_only=True)
    # The VLAN says one VRF, the prefix sits in another: worth a warning on
    # the page rather than a silent disagreement.
    vlan_vrf_mismatch = serializers.SerializerMethodField()
    vrf = VRFMiniSerializer(read_only=True)
    tags = TagSerializer(many=True, read_only=True)
    family = serializers.IntegerField(read_only=True)
    utilisation_pct = serializers.SerializerMethodField()
    is_enumerable = serializers.BooleanField(read_only=True)
    allocation = serializers.SerializerMethodField()
    ip_count = serializers.SerializerMethodField()
    child_count = serializers.SerializerMethodField()
    has_descendants = serializers.SerializerMethodField()
    monitoring_engine = serializers.SerializerMethodField()
    dhcp = serializers.SerializerMethodField()
    dns_record_count = serializers.SerializerMethodField()
    static_route_count = serializers.SerializerMethodField()

    def get_permissions(self, obj) -> dict[str, bool]:
        """``change``/``delete`` as for any row, plus ``add_child``: may the
        reader create a prefix inside this one? A site-limited creator may
        not when this prefix or one holding it is shared or another site's:
        the create would be refused (PrefixViewSet._assert_write_in_site_scope,
        allocate and plan). The UI hides Create under such a parent."""
        out = super().get_permissions(obj)
        out["add_child"] = self._can_add_child(obj)
        return out

    def _can_add_child(self, obj) -> bool:
        request = self.context.get("request")
        user = getattr(request, "user", None)
        if request is None or not getattr(user, "is_authenticated", False):
            return False
        if getattr(user, "is_superuser", False):
            return True
        from api.views import _get_active_tenant
        from auth_api import rbac

        tenant = _get_active_tenant(request)
        memo = getattr(request, "_prefix_add_child_memo", None)
        if memo is None:
            memo = request._prefix_add_child_memo = {
                "sites": rbac.site_scope(user, tenant, "prefix", "add"), "pages": {}}
        sites = memo["sites"]
        if sites is None:
            return True
        if not sites:
            return False
        parent = getattr(self, "parent", None)
        rows = getattr(parent, "instance", None) if parent is not None else None
        key = id(rows) if rows is not None else ("one", obj.pk)
        hit = memo["pages"].get(key)
        if hit is None or hit[0] is not rows:
            try:
                page = [r for r in rows if isinstance(r, Prefix)] if rows is not None else []
            except TypeError:
                page = []
            page = page or [obj]
            hit = memo["pages"][key] = (rows, self._blocked_parents(tenant, page, sites))
        return obj.pk not in hit[1]

    @staticmethod
    def _blocked_parents(tenant, page, sites) -> set:
        """The prefixes on ``page`` that are, or sit inside, a prefix outside
        ``sites`` (shared or another site's). One query for the page."""
        import ipaddress

        from django.db.models import BooleanField, Q
        from django.db.models.expressions import RawSQL

        nets = {}
        for p in page:
            try:
                nets[p.pk] = (p.vrf_id, ipaddress.ip_network(p.cidr, strict=False))
            except (TypeError, ValueError):
                continue
        if not nets:
            return set()
        foreign = (
            Prefix.objects.filter(tenant=tenant)
            .filter(Q(site__isnull=True) | ~Q(site_id__in=sites))
            .annotate(_holds=RawSQL(
                '"api_prefix"."cidr"::inet >>= ANY(%s::inet[])',
                (sorted({str(n) for _v, n in nets.values()}),),
                output_field=BooleanField(),
            ))
            .filter(_holds=True)
            .values_list("vrf_id", "cidr")
        )
        holders = []
        for vrf_id, cidr in foreign:
            try:
                holders.append((vrf_id, ipaddress.ip_network(cidr, strict=False)))
            except (TypeError, ValueError):
                continue
        return {
            pk for pk, (vrf_id, net) in nets.items()
            if any(hv == vrf_id and hn.version == net.version and net.subnet_of(hn)
                   for hv, hn in holders)
        }

    def get_static_route_count(self, obj) -> int:
        # Static routes whose destination is this prefix - the page's tab.
        # Detail only, like the DNS count.
        if not isinstance(self.instance, Prefix):
            return 0
        return _visible_count(self, obj, "static_routes")

    def validate_cidr(self, value):
        """A prefix must be real CIDR - the model field is a plain CharField,
        so without this a bare `10.0.0.1` saved fine and then haunted the
        install: invisible in the tree (which parses CIDRs) but counted by
        the dashboard (#47).
        """
        raw = (value or "").strip()
        if "/" not in raw:
            raise serializers.ValidationError(
                "Include a prefix length in CIDR notation, "
                "e.g. 10.0.10.0/24 or 2001:db8:1::/64."
            )
        if "%" in raw:
            raise serializers.ValidationError("A prefix takes no zone id (%…).")
        try:
            net = ipaddress.ip_network(raw, strict=True)
        except ValueError as exc:
            msg = str(exc)
            if "has host bits set" in msg:
                addr = raw.split("/", 1)[0]
                length = raw.split("/", 1)[1]
                try:
                    fixed = ipaddress.ip_network(raw, strict=False)
                    raise serializers.ValidationError(
                        f"{addr}/{length} has host bits set - the network "
                        f"is {fixed}."
                    ) from None
                except ValueError:
                    pass
            raise serializers.ValidationError(
                f"Not a valid prefix: {msg}."
            ) from None
        return str(net)  # normalised (compressed IPv6, canonical form)

    @extend_schema_field(OpenApiTypes.OBJECT)
    def get_allocation(self, obj):
        """``{size, used, free, ranges}`` when the prefix allocates only from
        its ranges; ``None`` when it allocates from the whole network."""
        return obj.allocation_summary()

    def get_dhcp(self, obj) -> bool:
        """This prefix backs a DHCP scope (annotated by the viewset)."""
        return getattr(obj, "dhcp_scope_n", 0) > 0

    @extend_schema_field(OpenApiTypes.INT)
    def get_utilisation_pct(self, obj):
        return obj.utilisation_with(getattr(obj, "ip_n", None))

    def get_ip_count(self, obj) -> int:
        # The addresses the reader may view (#448). ``ip_n`` - every address,
        # the fill - is that number only for a reader no scope narrows.
        n = getattr(obj, "ip_visible_n", None)
        if n is not None:
            return n
        n = getattr(obj, "ip_n", None)
        if n is not None:
            f = view_filter(self.context.get("request"), IPAddress)
            if f is not None and not f:  # Q(): every address
                return n
        return _visible_count(self, obj, "ip_addresses")

    def get_child_count(self, obj) -> int:
        return self._descendant_count(obj)

    def get_has_descendants(self, obj) -> bool:
        return self._descendant_count(obj) > 0

    def get_monitoring_engine(self, obj) -> dict | None:
        # Resolved once for the whole page (the list serializer's rows), not
        # a three-query walk per row (#179).
        cache = getattr(self.root, "_engine_cache", None)
        if cache is None:
            inst = self.root.instance
            rows = (
                list(inst) if isinstance(inst, (list, tuple)) else
                [inst] if isinstance(inst, Prefix) else []
            )
            try:
                from monitoring.engines import engines_for_prefixes
                cache = engines_for_prefixes(rows)
            except Exception:
                cache = {}
            self.root._engine_cache = cache
        engine = cache.get(obj.id)
        if engine is None:
            try:
                from monitoring.engines import engine_for_prefix
                engine = engine_for_prefix(obj)
            except Exception:
                return None
        return {
            "id": str(engine.id),
            "name": engine.name,
            "is_local": engine.is_local,
        }

    def get_dns_record_count(self, obj) -> int:
        # DNS records whose address sits in this prefix - the DNS tab's
        # ``?prefix=`` filter. Detail page only (a single instance): the
        # list never renders it, and this is a cross-app join per row.
        # ``integrations`` imports ``api``, never the reverse, so the import
        # stays local.
        if not isinstance(self.instance, Prefix):
            return 0
        from integrations.models import DnsRecord

        return path_count(self.context.get("request"), DnsRecord, "ip_address__prefix", obj.pk)

    def _descendant_count(self, obj) -> int:
        # Counted once for every row the serializer renders - the list's page
        # or a single detail - so child_count and has_descendants share the
        # work and a page costs one query (#179, #337).
        cache = getattr(self.root, "_descendant_cache", None)
        if cache is None or obj.id not in cache:
            inst = self.root.instance
            rows = (
                list(inst) if isinstance(inst, (list, tuple, QuerySet)) else []
            )
            if not any(r is obj for r in rows):
                rows = [obj]
            # Only the prefixes the reader may view count (#448).
            counts = prefix_descendant_counts(rows, self.context.get("request"))
            cache = {**(cache or {}), **counts}
            self.root._descendant_cache = cache
        return cache.get(obj.id, 0)

    # ── write-only id pointers ──────────────────────────────────────────
    # The frontend posts ``{vrf_id, site_id, vlan_id, tag_ids: [...]}``.
    # source="vrf" wires each one back onto the FK, so DRF's default
    # create/update keeps working.
    vrf_id = TenantScopedPrimaryKeyRelatedField(
        source="vrf", queryset=VRF.objects.all(),
        write_only=True, required=False, allow_null=True,
    )
    site_id = TenantScopedPrimaryKeyRelatedField(
        source="site", queryset=Site.objects.all(),
        write_only=True, required=False, allow_null=True,
    )
    vlan_id = TenantScopedPrimaryKeyRelatedField(
        source="vlan", queryset=VLAN.objects.all(),
        write_only=True, required=False, allow_null=True,
    )
    location = serializers.SerializerMethodField()
    location_id = TenantScopedPrimaryKeyRelatedField(
        source="location", queryset=Location.objects.all(),
        write_only=True, required=False, allow_null=True,
    )
    role_id = TenantScopedPrimaryKeyRelatedField(
        source="role", queryset=PrefixRole.objects.all(),
        write_only=True, required=False, allow_null=True,
    )
    tag_ids = TenantScopedPrimaryKeyRelatedField(
        source="tags", queryset=Tag.objects.all(),
        write_only=True, required=False, many=True,
    )

    def get_location(self, obj) -> dict | None:
        if not obj.location_id:
            return None
        return {"id": str(obj.location_id), "name": obj.location.name}

    def validate(self, attrs):
        """Pre-save IPAM checks so a bad CIDR is a clean 400, never a DB 500.

        An exact duplicate `(tenant, vrf, cidr)`: the DB unique constraint
        would otherwise raise an uncaught IntegrityError.
        """
        attrs = super().validate(attrs)
        import ipaddress

        from django.db.models import BooleanField
        from django.db.models.expressions import RawSQL

        if self.instance is not None and "cidr" in attrs:
            self._refuse_stranding(attrs["cidr"])
        self._check_role(attrs)

        request = self.context.get("request")
        if request is None:
            return attrs
        from api.views import _get_active_tenant

        tenant = _get_active_tenant(request)
        if tenant is None:
            return attrs

        # cidr/vrf may be absent on a PATCH - fall back to the instance.
        cidr = attrs.get("cidr", getattr(self.instance, "cidr", None))
        vrf = attrs.get("vrf", getattr(self.instance, "vrf", None))
        if not cidr:
            return attrs
        try:
            net = ipaddress.ip_network(cidr, strict=False)
        except (ValueError, TypeError):
            raise serializers.ValidationError({"cidr": f"'{cidr}' is not a valid network."})

        # The same network however it is stored (an old row can hold host
        # bits): each contains the other. Two networks nest or are apart, so
        # nothing else can collide, with ``enforce_unique`` or without.
        siblings = Prefix.objects.filter(tenant=tenant, vrf=vrf).annotate(
            _same=RawSQL(
                '"api_prefix"."cidr"::inet >>= %s::inet '
                'AND "api_prefix"."cidr"::inet <<= %s::inet',
                (str(net), str(net)), output_field=BooleanField(),
            )
        ).filter(_same=True)
        if self.instance is not None:
            siblings = siblings.exclude(pk=self.instance.pk)
        if siblings.exists():
            vrf_label = vrf.name if vrf else "the Global VRF"
            raise serializers.ValidationError(
                {"cidr": f"{cidr} already exists in {vrf_label}."}
            )
        return attrs

    def _check_role(self, attrs):
        """A role is global or local to the prefix's own site (the site the
        write leaves it at: a location brings its site)."""
        from .models import final_prefix_site, prefix_role_error

        if not {"role", "site", "location"} & set(attrs):
            return
        inst = self.instance
        role = attrs["role"] if "role" in attrs else getattr(inst, "role", None)
        if role is None:
            return
        site = attrs["site"] if "site" in attrs else getattr(inst, "site", None)
        location = (attrs["location"] if "location" in attrs
                    else getattr(inst, "location", None))
        site_id = final_prefix_site(location, site.pk if site is not None else None)
        tenant_id = role.tenant_id
        if inst is not None:
            tenant_id = inst.tenant_id
        else:
            request = self.context.get("request")
            if request is not None:
                from api.views import _get_active_tenant

                tenant = _get_active_tenant(request)
                tenant_id = tenant.pk if tenant is not None else None
        err = prefix_role_error(role, tenant_id, site_id)
        if err:
            key = ("role_id" if "role" in attrs
                   else "site_id" if "site" in attrs else "location_id")
            raise serializers.ValidationError({key: err})

    def _refuse_stranding(self, cidr):
        """A new CIDR must still hold every address and range on the prefix
        (#380): narrowing or moving it would leave them attached to a
        network they are no longer in. The error names what is outside."""
        try:
            net = ipaddress.ip_network(cidr, strict=False)
        except (ValueError, TypeError):
            return
        old = self.instance.network
        if old is not None and old == net:
            return

        def outside(addr) -> bool:
            try:
                a = ipaddress.ip_address(addr)
            except (ValueError, TypeError):
                return False
            return a.version != net.version or a not in net

        ips = sorted(
            (
                a for a in self.instance.ip_addresses.values_list("ip_address", flat=True)
                if outside(a)
            ),
            key=lambda a: (ipaddress.ip_address(a).version, int(ipaddress.ip_address(a))),
        )
        ranges = [
            f"{s}–{e}"
            for s, e in self.instance.ip_ranges.order_by("start_address")
            .values_list("start_address", "end_address")
            if outside(s) or outside(e)
        ]
        if not ips and not ranges:
            return
        parts = []
        if ips:
            shown = ", ".join(ips[:5]) + (f" and {len(ips) - 5} more" if len(ips) > 5 else "")
            parts.append(f"{len(ips)} address{'es' if len(ips) != 1 else ''} ({shown})")
        if ranges:
            shown = ", ".join(ranges[:5]) + (
                f" and {len(ranges) - 5} more" if len(ranges) > 5 else ""
            )
            parts.append(f"{len(ranges)} range{'s' if len(ranges) != 1 else ''} ({shown})")
        raise serializers.ValidationError({
            "cidr": f"{net} would leave {' and '.join(parts)} outside the prefix. "
                    "Move or delete them first."
        })

    def get_vlan_vrf_mismatch(self, obj) -> bool:
        return bool(obj.vlan_id and obj.vlan.vrf_id and obj.vlan.vrf_id != obj.vrf_id)

    class Meta:
        model = Prefix
        fields = [
            "id", "numid", "cidr", "status", "status_id",
            "family", "utilisation_pct", "is_enumerable",
            "ip_count", "child_count", "has_descendants", "dhcp",
            "dns_record_count", "static_route_count",
            "site", "vlan", "vlan_vrf_mismatch", "vrf", "location", "role",
            "vrf_id", "site_id", "vlan_id", "location_id", "role_id", "tag_ids",
            "gateway", "description", "auto_discover", "auto_assign_site",
            "allocate_from_ranges", "allocation", "auto_gateway",
            "monitoring_engine", "scan_exempt",
            "tags",
            "custom_fields",
            "permissions",
            "created_at", "updated_at", "document_count"]
        # scan_exempt: set through /api/discovery/exempt/ (#451).
        read_only_fields = ["id", "numid", "scan_exempt", "created_at", "updated_at"]


# ─── Picker payloads ────────────────────────────────────────────────────
#
# Light list endpoints for combobox pickers on the React forms. They reuse
# the *MiniSerializer fields but live as separate names so the URL routes
# stay intention-revealing (``/api/vrfs/`` returns "the VRF picker shape").

class VRFPickerSerializer(VRFMiniSerializer):
    pass


class SitePickerSerializer(SiteMiniSerializer):
    class Meta(SiteMiniSerializer.Meta):
        fields = [*SiteMiniSerializer.Meta.fields, "code"]


class VLANPickerSerializer(VLANMiniSerializer):
    # Several sites have a VLAN 10 of the same name.
    site = SiteMiniSerializer(read_only=True)

    class Meta(VLANMiniSerializer.Meta):
        fields = [*VLANMiniSerializer.Meta.fields, "site"]


class TagPickerSerializer(TagSerializer):
    # ``is_global``: deployment-global (no tenant) - pickers mark it so a
    # global tag and a tenant tag of the same name stay distinguishable.
    is_global = serializers.BooleanField(read_only=True)

    class Meta(TagSerializer.Meta):
        fields = [*TagSerializer.Meta.fields, "is_global"]


class RouteTargetPickerSerializer(RouteTargetMiniSerializer):
    pass


# ─── IP Address (table row + write payload) ────────────────────────────

class IPRoleMiniSerializer(NumIdModelSerializer):
    text_color = serializers.CharField(read_only=True)

    class Meta:
        model = IPRole
        fields = ["id", "name", "color", "text_color", "icon", "is_gateway", "is_virtual"]


class DeviceMiniSerializer(NumIdModelSerializer):
    class Meta:
        model = Device
        fields = ["id", "name"]


class PrefixMiniSerializer(NumIdModelSerializer):
    """Light prefix shape attached to nested objects (IPs, etc).

    Includes the related VRF / Site / VLAN / gateway so consumer pages
    can render network context for an IP without a second round trip.
    """

    vrf = VRFMiniSerializer(read_only=True)
    site = SiteMiniSerializer(read_only=True)
    vlan = VLANMiniSerializer(read_only=True)

    class Meta:
        model = Prefix
        fields = ["id", "cidr", "vrf", "site", "vlan", "gateway"]


class _HiddenRelatedListSerializer(serializers.ListSerializer):
    """Answers a page's related-row visibility in one query per type before
    the rows render (see ``HiddenRelatedFieldsMixin``)."""

    def to_representation(self, data):
        from django.db.models.manager import BaseManager

        rows = data.all() if isinstance(data, BaseManager) else data
        rows = list(rows)
        self.child.prime_related(rows)
        return super().to_representation(rows)


class _AddressCountListSerializer(serializers.ListSerializer):
    """A device or VM page's ``ip_count`` in one query for the page (#455),
    instead of a correlated count per row (see ``api.ip_usage``). A response
    that leaves the field out does not count."""

    kind = ""

    def to_representation(self, data):
        from django.db.models.manager import BaseManager

        from .ip_usage import attach_address_counts

        rows = list(data.all() if isinstance(data, BaseManager) else data)
        if "ip_count" in self.child.fields:
            attach_address_counts(self.kind, rows)
        return super().to_representation(rows)


class _DeviceListSerializer(_AddressCountListSerializer):
    kind = "device"


class _VMListSerializer(_AddressCountListSerializer):
    kind = "vm"


class HiddenRelatedFieldsMixin(PermissionHiddenFieldsMixin):
    """A row that names related rows the caller may not view shows those
    fields as ``null`` - in the API and in the spreadsheet export (#413).
    Set ``Meta.list_serializer_class = _HiddenRelatedListSerializer`` so a
    list answers its page in one query per related type.

    ``hidden_related`` lists ``(field, object-type slug, fk attname)``. The
    check is the related type's own view scope (``rbac.ViewableRows``), so a
    site viewer never learns the device, interface or prefix of another site
    through an address that is itself visible (a shared one, or one placed at
    their site inside another site's prefix)."""

    hidden_as_null = True
    hidden_related: tuple[tuple[str, str, str], ...] = ()

    def _viewable(self):
        cached = getattr(self, "_viewable_rows", None)
        if cached is not None:
            return cached
        request = self.context.get("request")
        user = getattr(request, "user", None)
        if user is None or not getattr(user, "is_authenticated", False) or user.is_superuser:
            self._viewable_rows = False
            return False
        from api.views import _get_active_tenant
        from auth_api.rbac import ViewableRows

        self._viewable_rows = ViewableRows(user, _get_active_tenant(request))
        return self._viewable_rows

    def prime_related(self, rows) -> None:
        viewable = self._viewable()
        if not viewable:
            return
        by_slug: dict[str, set] = {}
        for _field, slug, attname in self.hidden_related:
            by_slug.setdefault(slug, set()).update(
                getattr(obj, attname, None) for obj in rows
            )
        for slug, pks in by_slug.items():
            viewable.prime(slug, pks)

    def hidden_fields(self, obj) -> set[str]:
        out = set(super().hidden_fields(obj))
        viewable = self._viewable()
        if not viewable:
            return out
        for field, slug, attname in self.hidden_related:
            if not viewable.may_view(slug, getattr(obj, attname, None)):
                out.add(field)
        return out


class IPAddressSerializer(DocumentCountSerializerMixin, HiddenRelatedFieldsMixin, ObjectPermsSerializerMixin, CustomFieldsSerializerMixin, TaggableSerializerMixin, NumIdModelSerializer):
    cf_model = "ipaddress"
    # The rows an address names: each only when the caller may view it (#413).
    # The table lives in core.hidden_fields, which templates read too.
    hidden_related = hidden_related_spec("api.ipaddress")
    # Not columns (see api.list_fields): the role flags the address cell
    # already draws as a badge, and a tab count computed for a single
    # address only - it reads 0 on a list.
    list_columns_exclude = (
        "is_primary_for_device", "is_primary_for_vm", "is_secondary_for_device",
        "is_oob_for_device", "certificate_count", "service_count",
    )
    status = StatusMiniSerializer(read_only=True)
    role = IPRoleMiniSerializer(read_only=True)
    assigned_device = DeviceMiniSerializer(read_only=True)
    assigned_interface = serializers.SerializerMethodField()
    switch = DeviceMiniSerializer(read_only=True)
    switch_interface = serializers.SerializerMethodField()
    dhcp = serializers.SerializerMethodField()
    # The mask the address carries on its interface. Stored only when it
    # differs from the containing prefix (a /31 link inside an aggregate);
    # ``cidr`` is always the effective ``address/length``. An address may be
    # written as ``10.0.0.1/31`` - the length lands in ``mask_length``, or
    # leaves it empty when it is the prefix's, as IPAddress.save() does. A
    # mask_length sent alongside wins and is stored as given.
    mask_length = serializers.IntegerField(
        required=False, allow_null=True, min_value=0, max_value=128
    )
    cidr = serializers.CharField(read_only=True)
    # Discovery (#451): set through /api/discovery/exempt/, never by a PATCH.
    scan_exempt = serializers.BooleanField(read_only=True)
    scan_exempt_via = serializers.SerializerMethodField()

    @extend_schema_field(OpenApiTypes.OBJECT)
    @detail_only(None)
    def get_scan_exempt_via(self, obj):
        """The exempt prefix that keeps discovery off this address, when one
        does (``{id, cidr}``, or ``{id: null, cidr: null}`` for a prefix the
        caller may not view); None otherwise. Only the record itself carries
        it: the nested IP tabs (a device's, an interface's, a prefix's) render
        many rows and must not pay this lookup per row."""
        from discovery.exempt import exempt_through

        if isinstance(self.parent, serializers.ListSerializer):
            return None
        request = self.context.get("request")
        return exempt_through(obj, getattr(request, "user", None))

    def to_internal_value(self, data):
        raw = data.get("ip_address") if hasattr(data, "get") else None
        from_address = False
        if isinstance(raw, str) and "/" in raw:
            addr, _, length = raw.strip().partition("/")
            data = data.copy()
            data["ip_address"] = addr
            if length and data.get("mask_length") in (None, ""):
                data["mask_length"] = length
                from_address = True
        attrs = super().to_internal_value(data)
        if from_address:
            prefix = attrs.get("prefix", getattr(self.instance, "prefix", None))
            net = prefix.network if prefix is not None else None
            if net is not None and attrs.get("mask_length") == net.prefixlen:
                attrs["mask_length"] = None
        return attrs

    @extend_schema_field(OpenApiTypes.STR)
    def get_dhcp(self, obj) -> str | None:
        """DHCP state of the address (all counts are viewset-annotated):

        * ``"leased"`` - held right now, by a reservation or an active lease.
        * ``"exclusion"`` - inside a scope's exclusion range: carved out of the
          pool for static use, DHCP never hands it out.
        * ``"scope"`` - inside a DHCP scope's pool range but not currently
          leased (DHCP-managed space, not necessarily handed out).
        * ``None`` - nothing to do with DHCP.

        The states are drawn distinctly so the operator can tell "the pool
        lives here", "this is actually in use", and "this is a carved-out hole"
        apart at a glance.
        """
        if getattr(obj, "dhcp_resv_n", 0) > 0 or getattr(obj, "dhcp_lease_n", 0) > 0:
            return "leased"
        if getattr(obj, "dhcp_excl_n", 0) > 0:
            return "exclusion"
        if getattr(obj, "dhcp_pool_n", 0) > 0:
            return "scope"
        return None
    prefix = PrefixMiniSerializer(read_only=True)
    tags = TagSerializer(many=True, read_only=True)
    is_primary_for_device = serializers.SerializerMethodField()
    # A VM's primary IP is the same idea one level up (#122): the address the
    # VM answers on. VMs carry no secondary/OOB - those are hardware notions.
    is_primary_for_vm = serializers.SerializerMethodField()
    is_secondary_for_device = serializers.SerializerMethodField()
    is_oob_for_device = serializers.SerializerMethodField()
    scope = serializers.SerializerMethodField()
    # Detail-only tab count. The IP list is the largest table in the product
    # and is also serialised many=True from device/prefix/interface actions,
    # so the gate is "one instance", not the view action.
    certificate_count = serializers.SerializerMethodField()

    def get_certificate_count(self, obj) -> int:
        if not isinstance(self.instance, IPAddress):
            return 0
        from monitoring.models import CertificateAssignment

        return CertificateAssignment.objects.filter(
            object_type="api.ipaddress", object_id=str(obj.id)
        ).count()

    #: For the Services tab; 0 on a list, like the certificates.
    service_count = serializers.SerializerMethodField()

    def get_service_count(self, obj) -> int:
        if not isinstance(self.instance, IPAddress):
            return 0
        return obj.services.count()

    # Write-side ids - same pattern as PrefixSerializer.
    status_id = TenantScopedPrimaryKeyRelatedField(
        source="status", queryset=Status.objects.all(),
        write_only=True, required=False, allow_null=True,
    )
    role_id = TenantScopedPrimaryKeyRelatedField(
        source="role", queryset=IPRole.objects.all(),
        write_only=True, required=False, allow_null=True,
    )
    assigned_device_id = TenantScopedPrimaryKeyRelatedField(
        source="assigned_device", queryset=Device.objects.all(),
        write_only=True, required=False, allow_null=True,
    )
    assigned_interface_id = TenantScopedPrimaryKeyRelatedField(
        source="assigned_interface", queryset=Interface.objects.all(),
        write_only=True, required=False, allow_null=True,
    )
    switch_id = TenantScopedPrimaryKeyRelatedField(
        source="switch", queryset=Device.objects.all(),
        write_only=True, required=False, allow_null=True,
    )
    switch_interface_id = TenantScopedPrimaryKeyRelatedField(
        source="switch_interface", queryset=Interface.objects.all(),
        write_only=True, required=False, allow_null=True,
    )
    assigned_vm = serializers.SerializerMethodField()
    assigned_vm_interface = serializers.SerializerMethodField()
    assigned_vm_id = TenantScopedPrimaryKeyRelatedField(
        source="assigned_vm", queryset=VirtualMachine.objects.all(),
        write_only=True, required=False, allow_null=True,
    )
    assigned_vm_interface_id = TenantScopedPrimaryKeyRelatedField(
        source="assigned_vm_interface", queryset=VMInterface.objects.all(),
        write_only=True, required=False, allow_null=True,
    )
    prefix_id = TenantScopedPrimaryKeyRelatedField(
        source="prefix", queryset=Prefix.objects.all(),
        write_only=True, required=False,
    )
    tag_ids = TenantScopedPrimaryKeyRelatedField(
        source="tags", queryset=Tag.objects.all(),
        write_only=True, required=False, many=True,
    )

    def validate_status_id(self, value):
        return offered_status(value, IPAddress, self.instance)

    def validate(self, attrs):
        attrs = super().validate(attrs)
        self._reject_nested_relation_inputs()
        self._reject_monitoring_writes()
        import ipaddress as _ipa

        ip_str = attrs.get("ip_address", getattr(self.instance, "ip_address", None))
        prefix = attrs.get("prefix", getattr(self.instance, "prefix", None))
        # Judged when the address or its prefix changes: an address stranded
        # outside its prefix before the checks still saves from its form
        # (#389).
        placed = _changes(self.instance, attrs, "ip_address", norm=_ip_norm) or _changes(
            self.instance, attrs, "prefix")
        if ip_str and prefix is not None and (
            placed or _changes(self.instance, attrs, "mask_length")
        ):
            try:
                addr = _ipa.ip_address(ip_str)
            except ValueError:
                raise serializers.ValidationError(
                    {"ip_address": f"{ip_str} is not a valid IP address."}
                )
            net = prefix.network  # ipaddress network, or None for a bad CIDR
            if net is None:
                raise serializers.ValidationError(
                    {"prefix": f"Prefix {prefix.cidr} is not a valid network."}
                )
            if placed and (addr.version != net.version or addr not in net):
                raise serializers.ValidationError(
                    {"ip_address": f"{ip_str} is not inside the prefix {prefix.cidr}."}
                )
            mask = attrs.get("mask_length", getattr(self.instance, "mask_length", None))
            if mask is not None and mask > addr.max_prefixlen:
                raise serializers.ValidationError(
                    {"mask_length": f"An IPv{addr.version} address takes at most /{addr.max_prefixlen}."}
                )
            # A prefix that allocates only from its ranges refuses an address
            # outside every range - but only when the address or prefix
            # changes; renaming a legacy IP still saves.
            if (
                placed
                and prefix.allocate_from_ranges
                and not prefix.in_allocation(ip_str)
            ):
                spans = ", ".join(
                    f"{r['start_address']}–{r['end_address']}"
                    for r in (prefix.allocation_summary() or {}).get("ranges", [])
                ) or "none defined yet"
                raise serializers.ValidationError({
                    "ip_address": (
                        f"{prefix.cidr} allocates only from its ranges ({spans}). "
                        "Add a range covering this address, or turn off "
                        "Allocate only from ranges on the prefix."
                    )
                })
        return attrs

    def _reject_monitoring_writes(self):
        """Exclusion and the availability reset park checks, write the change
        log and refresh SLA figures - a field write would silently do none of
        it. A value sent back unchanged (a form echoing the record) passes."""
        data = getattr(self, "initial_data", None)
        if not hasattr(data, "get"):
            return
        where = {
            "monitoring_excluded": "/api/monitoring/ips/<id>/exclude/",
            "availability_since": "/api/monitoring/ips/<id>/reset-availability/",
        }
        errors = {}
        for field, endpoint in where.items():
            if field not in data:
                continue
            current = getattr(self.instance, field, None) if self.instance else None
            sent = data.get(field)
            if field == "monitoring_excluded":
                truthy = ("true", "1") if current else ("false", "0", "", "none")
                same = str(sent).lower() in truthy
            elif sent in (None, ""):
                same = current is None
            else:
                # As a moment: the API renders it in the viewer's offset,
                # with microseconds - a string compare refused a GET echoed.
                try:
                    same = current is not None and (
                        serializers.DateTimeField().to_internal_value(sent) == current
                    )
                except serializers.ValidationError:
                    same = False
            if not same:
                errors[field] = f"Read-only here. Use POST {endpoint}."
        if errors:
            raise serializers.ValidationError(errors)

    def get_is_primary_for_device(self, obj) -> bool:
        dev = obj.assigned_device
        return bool(dev and dev.primary_ip_id == obj.id)

    def get_is_primary_for_vm(self, obj) -> bool:
        vm = obj.assigned_vm
        return bool(vm and vm.primary_ip_id == obj.id)

    def get_is_secondary_for_device(self, obj) -> bool:
        dev = obj.assigned_device
        return bool(dev and dev.secondary_ip_id == obj.id)

    def get_is_oob_for_device(self, obj) -> bool:
        dev = obj.assigned_device
        return bool(dev and dev.oob_ip_id == obj.id)

    @extend_schema_field(OpenApiTypes.STR)
    def get_scope(self, obj) -> str | None:
        # Reachability bucket derived from the address alone
        # (public/private/cgnat/special). Reuse the dashboard's classifier so
        # the facet, the ``?scope=`` server filter, and the dashboard counts all
        # agree. Imported lazily: dashboard_views imports api.views, which
        # imports this module, so a top-level import would be circular.
        from api.dashboard_views import _classify_ip_scope

        bucket = _classify_ip_scope(obj.ip_address)
        return bucket.lower() if bucket else None

    @extend_schema_field(OpenApiTypes.OBJECT)
    def get_assigned_interface(self, obj):
        i = obj.assigned_interface
        if i is None:
            return None
        return {
            "id": str(i.id),
            "name": i.name,
            "device": {"id": str(i.device_id), "name": i.device.name},
        }

    @extend_schema_field(OpenApiTypes.OBJECT)
    def get_switch_interface(self, obj):
        i = obj.switch_interface
        if i is None:
            return None
        dev = i.device
        vc = getattr(dev, "virtual_chassis", None)
        return {
            "id": str(i.id),
            "name": i.name,
            "device": {"id": str(i.device_id), "name": dev.name},
            "virtual_chassis": (
                {"id": str(vc.id), "name": vc.name} if vc else None
            ),
        }

    @extend_schema_field(OpenApiTypes.OBJECT)
    def get_assigned_vm(self, obj):
        vm = obj.assigned_vm
        if vm is None:
            return None
        return {"id": str(vm.id), "name": vm.name,
                "status": vm.status.name if vm.status_id else None}

    @extend_schema_field(OpenApiTypes.OBJECT)
    def get_assigned_vm_interface(self, obj):
        i = obj.assigned_vm_interface
        if i is None:
            return None
        return {
            "id": str(i.id),
            "name": i.name,
            "vm": {"id": str(i.vm_id), "name": i.vm.name},
        }

    # Read-only: site is auto-filled from the prefix (when the prefix opts in)
    # or set on the model directly; it isn't edited from the IP form.
    site = SiteMiniSerializer(read_only=True)

    class Meta:
        model = IPAddress
        fields = [
            "id", "numid", "ip_address", "mask_length", "cidr", "dhcp",
            "prefix", "prefix_id",
            "site",
            "status", "status_id",
            "role", "role_id",
            "assigned_device", "assigned_device_id",
            "assigned_interface", "assigned_interface_id",
            "switch", "switch_id",
            "switch_interface", "switch_interface_id",
            "assigned_vm", "assigned_vm_id",
            "assigned_vm_interface", "assigned_vm_interface_id",
            "mac_address",
            "dns_name",
            "last_seen",
            "discovered",
            "flap_exclude",
            "monitoring_excluded", "availability_since",
            "scan_exempt", "scan_exempt_via",
            "is_primary_for_device",
            "is_primary_for_vm",
            "is_secondary_for_device",
            "is_oob_for_device",
            "scope",
            "certificate_count", "service_count",
            "description", "reservation_note",
            "custom_fields",
            "tags", "tag_ids",
            "permissions",
            "created_at", "updated_at", "document_count",
        ]
        read_only_fields = [
            "id", "numid", "last_seen", "discovered", "created_at", "updated_at",
            # Set through their monitoring endpoints, which do the rest.
            "monitoring_excluded", "availability_since",
        ]
        list_serializer_class = _HiddenRelatedListSerializer


# ─── IP picker serializers ─────────────────────────────────────────────

class StatusSerializer(OwningSiteSerializerMixin, ObjectPermsSerializerMixin, NumIdModelSerializer):
    """Full read+write Status for the catalog management page."""

    json_texts = ("available_to", "default_for")

    text_color = serializers.CharField(read_only=True)
    slug = serializers.SlugField(required=False, allow_blank=True)
    usage_count = serializers.SerializerMethodField()
    ip_count = serializers.SerializerMethodField()

    # Reverse relation names for every model whose status FKs Status.
    _USAGE_RELS = [
        "ips", "devices", "prefixes", "ip_ranges", "racks", "cabinets", "clusters",
        "virtual_machines", "cables", "circuits", "power_feeds",
        "cooling_sources", "cooling_feeds",
        "wireless_lans", "tunnels", "locations", "maintenance_events", "vlans",
    ]

    def get_usage_count(self, obj) -> int:
        v = getattr(obj, "usage_count_annotated", None)
        if v is not None:
            return v
        return sum(_visible_count(self, obj, rn) for rn in self._USAGE_RELS)

    @detail_only(0)
    def get_ip_count(self, obj) -> int:
        """The status page's IPs tab: addresses only, not every object."""
        return _visible_count(self, obj, "ips")

    def validate(self, attrs):
        attrs = super().validate(attrs)
        inst = self.instance
        planned = attrs.get("is_planned", inst.is_planned if inst is not None else False)
        pauses = attrs.get("pauses_checks", inst.pauses_checks if inst is not None else False)
        if pauses and not planned:
            if "pauses_checks" in attrs:
                raise serializers.ValidationError(
                    {"pauses_checks": "Only a planned status pauses checks."})
            # Unticking Planned unticks it too.
            attrs["pauses_checks"] = False
        return attrs

    def validate_monitoring_state(self, value):
        """A check state may be claimed by at most one status per tenant.

        The DB constraint says the same, but an IntegrityError reaches the
        operator as a 500 - this says which status already has it.
        """
        from api.status_registry import MONITORING_STATE_VALUES
        from api.views import _get_active_tenant

        value = (value or "").strip()
        if not value:
            return ""
        if value not in MONITORING_STATE_VALUES:
            raise serializers.ValidationError("Not a monitoring check state.")
        request = self.context.get("request")
        tenant = (
            self.instance.tenant if self.instance is not None
            else (_get_active_tenant(request) if request is not None else None)
        )
        if tenant is None:
            return value
        clash = (
            Status.objects.filter(tenant=tenant, monitoring_state=value)
            .exclude(pk=self.instance.pk if self.instance is not None else None)
            .first()
        )
        if clash is not None:
            raise serializers.ValidationError(
                f"{clash.name} already speaks for this check state."
            )
        return value

    class Meta:
        model = Status
        fields = [
            "owning_site", "owning_site_id", "permissions", "id", "name", "slug", "color", "text_color", "description",
                  "weight", "available_to", "default_for",
                  "is_available", "requires_note",
                  "suppresses_alerts", "is_closed", "is_planned", "pauses_checks",
                  "monitoring_state", "usage_count", "ip_count", "created_at", "updated_at"]
        read_only_fields = ["id", "text_color", "usage_count", "ip_count", "created_at",
                            "updated_at"]


class IPRoleSerializer(OwningSiteSerializerMixin, ObjectPermsSerializerMixin, NumIdModelSerializer):
    """Full read+write IPRole for the catalog management page."""

    text_color = serializers.CharField(read_only=True)
    slug = serializers.SlugField(required=False, allow_blank=True)
    usage_count = serializers.SerializerMethodField()

    def get_usage_count(self, obj) -> int:
        v = getattr(obj, "usage_count_annotated", None)
        return v if v is not None else _visible_count(self, obj, "ips")

    class Meta:
        model = IPRole
        fields = [
            "owning_site", "owning_site_id", "permissions", "id", "name", "slug", "color", "text_color", "description",
                  "weight", "is_gateway", "is_virtual", "icon",
                  "usage_count", "created_at", "updated_at"]
        read_only_fields = ["id", "text_color", "usage_count", "created_at", "updated_at"]


class PrefixRoleSerializer(OwningSiteSerializerMixin, ObjectPermsSerializerMixin, NumIdModelSerializer):
    """Full read+write PrefixRole for the catalog page."""

    text_color = serializers.CharField(read_only=True)
    slug = serializers.SlugField(required=False, allow_blank=True)
    usage_count = serializers.SerializerMethodField()

    def get_usage_count(self, obj) -> int:
        v = getattr(obj, "usage_count_annotated", None)
        return v if v is not None else _visible_count(self, obj, "prefixes")

    class Meta:
        model = PrefixRole
        fields = [
            "owning_site", "owning_site_id", "permissions", "id", "name", "slug", "color",
            "text_color", "description", "weight", "usage_count", "created_at", "updated_at"]
        read_only_fields = ["id", "text_color", "usage_count", "created_at", "updated_at"]


class PrefixRolePickerSerializer(NumIdModelSerializer):
    text_color = serializers.CharField(read_only=True)
    owning_site_id = serializers.UUIDField(read_only=True, allow_null=True)

    class Meta:
        model = PrefixRole
        fields = ["id", "name", "slug", "color", "text_color", "weight", "owning_site_id"]


class StatusPickerSerializer(NumIdModelSerializer):
    text_color = serializers.CharField(read_only=True)

    class Meta:
        model = Status
        fields = ["id", "name", "slug", "color", "text_color",
                  "available_to", "default_for", "is_available",
                  "requires_note", "suppresses_alerts", "is_closed",
                  "is_planned", "pauses_checks", "monitoring_state", "weight"]


class IPRolePickerSerializer(NumIdModelSerializer):
    text_color = serializers.CharField(read_only=True)

    class Meta:
        model = IPRole
        fields = ["id", "name", "slug", "color", "text_color", "icon",
                  "is_gateway", "is_virtual", "weight"]


class ZoneSerializer(
    OwningSiteSerializerMixin,
    ObjectPermsSerializerMixin,
    CustomFieldsSerializerMixin,
    TaggableSerializerMixin,
    NumIdModelSerializer,
):
    """Read+write security Zone (zone-based firewalling catalog)."""

    cf_model = "zone"
    text_color = serializers.CharField(read_only=True)
    slug = serializers.SlugField(required=False, allow_blank=True)
    usage_count = serializers.SerializerMethodField()
    tags = TagSerializer(many=True, read_only=True)
    tag_ids = TenantScopedPrimaryKeyRelatedField(
        source="tags", many=True, queryset=Tag.objects.all(),
        write_only=True, required=False,
    )

    def get_usage_count(self, obj) -> int:
        v = getattr(obj, "usage_count_annotated", None)
        return v if v is not None else _visible_count(self, obj, "vlans")

    class Meta:
        model = Zone
        fields = [
            "id", "name", "slug", "color", "text_color", "description",
            "weight", "usage_count", "owning_site", "owning_site_id",
            "permissions", "tags", "tag_ids", "custom_fields",
            "created_at", "updated_at",
        ]
        read_only_fields = [
            "id", "text_color", "usage_count", "created_at", "updated_at",
        ]


class ZonePickerSerializer(NumIdModelSerializer):
    text_color = serializers.CharField(read_only=True)

    class Meta:
        model = Zone
        fields = ["id", "name", "slug", "color", "text_color", "weight"]


class DevicePickerSerializer(NumIdModelSerializer):
    class Meta:
        model = Device
        fields = ["id", "name"]


class DeviceVcPickerSerializer(DevicePickerSerializer):
    """Picker shape (?picker=1&with_vc=1) that also carries the device's current
    virtual chassis, so a picker can "ghost" switches already in a stack."""

    virtual_chassis = serializers.SerializerMethodField()

    class Meta(DevicePickerSerializer.Meta):
        fields = DevicePickerSerializer.Meta.fields + ["virtual_chassis"]

    @extend_schema_field(OpenApiTypes.OBJECT)
    def get_virtual_chassis(self, obj):
        vc = obj.virtual_chassis
        return {"id": str(vc.id), "name": vc.name} if vc else None


def _id_name(obj):
    return {"id": str(obj.id), "name": obj.name} if obj is not None else None


class DevicePaletteSerializer(NumIdModelSerializer):
    """``?picker=palette``: the diagram builder's device palette - what it
    groups (role), filters on (type, place, status) and whether the type has
    a front photo to draw. Reads only what ``DeviceViewSet.palette_queryset``
    joins, so the list costs the same few queries at any size."""

    role = serializers.SerializerMethodField()
    device_type = serializers.SerializerMethodField()
    site = serializers.SerializerMethodField()
    location = serializers.SerializerMethodField()
    rack = serializers.SerializerMethodField()
    status = StatusMiniSerializer(read_only=True)
    has_photo = serializers.SerializerMethodField()

    class Meta:
        model = Device
        fields = [
            "id", "name", "role", "device_type", "site", "location", "rack",
            "status", "has_photo",
        ]

    @extend_schema_field(OpenApiTypes.OBJECT)
    def get_role(self, obj):
        r = obj.role
        if r is None:
            return None
        return {
            "id": str(r.id), "name": r.name, "slug": r.slug, "color": r.color,
            "icon": r.icon, "is_patch_panel": r.is_patch_panel,
        }

    @extend_schema_field(OpenApiTypes.OBJECT)
    def get_device_type(self, obj):
        dt = obj.device_type
        if dt is None:
            return None
        return {
            "id": str(dt.id), "name": dt.name, "model": dt.model,
            "manufacturer": _id_name(dt.manufacturer),
        }

    @extend_schema_field(OpenApiTypes.OBJECT)
    def get_site(self, obj):
        return _id_name(obj.site)

    @extend_schema_field(OpenApiTypes.OBJECT)
    def get_location(self, obj):
        return _id_name(obj.location)

    @extend_schema_field(OpenApiTypes.OBJECT)
    def get_rack(self, obj):
        return _id_name(obj.rack)

    def get_has_photo(self, obj) -> bool:
        return bool(obj.device_type is not None and obj.device_type.front_image)


class InterfacePickerSerializer(NumIdModelSerializer):
    device_id = TenantScopedPrimaryKeyRelatedField(source="device", read_only=True)

    class Meta:
        model = Interface
        fields = ["id", "name", "device_id"]


# ─── DCIM (manufacturers / device types / devices) ──────────────────────────

class ManufacturerMiniSerializer(NumIdModelSerializer):
    class Meta:
        model = Manufacturer
        fields = ["id", "name"]


class ManufacturerSerializer(TaggableSerializerMixin, OwningSiteSerializerMixin, ObjectPermsSerializerMixin, NumIdModelSerializer):
    slug = serializers.SlugField(required=False, allow_blank=True)
    device_type_count = serializers.SerializerMethodField()
    module_type_count = serializers.SerializerMethodField()
    tags = TagSerializer(many=True, read_only=True)
    tag_ids = TenantScopedPrimaryKeyRelatedField(
        source="tags", queryset=Tag.objects.all(),
        write_only=True, required=False, many=True,
    )

    def get_device_type_count(self, obj) -> int:
        v = getattr(obj, "device_type_count_annotated", None)
        return v if v is not None else _visible_count(self, obj, "device_types")

    def get_module_type_count(self, obj) -> int:
        v = getattr(obj, "module_type_count_annotated", None)
        return v if v is not None else _visible_count(self, obj, "module_types")

    class Meta:
        model = Manufacturer
        fields = [
            "owning_site", "owning_site_id", "permissions", "id", "name", "slug", "url", "description",
                  "tags", "tag_ids",
                  "device_type_count", "module_type_count", "created_at", "updated_at"]
        read_only_fields = [
            "id", "device_type_count", "module_type_count", "created_at", "updated_at"
        ]


def _img_url(serializer, f):
    """Same-origin URL (/media/…) for an uploaded image field, or None.

    Deliberately relative: absolute URLs bake in whatever Host the proxy sent
    (localhost:8000 behind Vite), which breaks from any other origin. The
    browser resolves /media/… against the page origin, and the Vite proxy /
    nginx route it to Django."""
    if not f:
        return None
    try:
        return f.url
    except ValueError:
        return None


def _eol_config(context):
    """The end-of-life settings, read once per request - or once per
    serializer when there is no request (an export, a job)."""
    from compliance.eol import config_for

    context = context if context is not None else {}
    request = context.get("request")
    if request is not None:
        return config_for(request)
    cfg = context.get("_eol_config")
    if cfg is None:
        cfg = config_for(None)
        context["_eol_config"] = cfg
    return cfg


def _eol_payload(platform, context) -> dict | None:
    """A platform's end-of-life block (#8), or None while the feature is off.
    The setting is read once per request; lists join ``eol_mapping`` so the
    rows cost no extra query."""
    from compliance.eol import payload

    return payload(platform, _eol_config(context))


def _platform_lifecycle(platform, context) -> dict:
    """The OS lifecycle a nested platform carries: the entered window, its
    state, the end-of-life block and the effective dates the OS support bar
    reads (entered wins, else the mapping while the feature is on)."""
    from compliance.eol import effective_payload, payload

    cfg = _eol_config(context)
    return {
        "release_date": platform.release_date,
        "end_of_support": platform.end_of_support,
        "lifecycle_state": platform.lifecycle_state,
        # The version operators want running (#395); "" = no target.
        "target_version": platform.target_version,
        # End-of-life data (#8): null while the feature is off.
        "eol": payload(platform, cfg),
        **effective_payload(platform, cfg),
    }


#: The ``software_target`` shape on devices and VMs (#395).
SOFTWARE_TARGET_SCHEMA = inline_serializer("SoftwareTarget", {
    "version": serializers.CharField(),
    "state": serializers.ChoiceField(choices=["on", "off", "unknown"]),
    "platform": inline_serializer("SoftwareTargetPlatform", {
        "id": serializers.UUIDField(), "name": serializers.CharField(),
    }),
    "matches": serializers.ListField(
        child=serializers.ChoiceField(choices=["device_type", "role", "site"])),
}, allow_null=True)


def _software_target(serializer, obj) -> dict | None:
    from .software_target import payload

    return payload(obj, serializer.context)


#: The ``vulnerabilities`` shape on device and VM table rows (#451).
VULNERABILITIES_SCHEMA = inline_serializer("HostVulnerabilities", {
    "open": serializers.IntegerField(),
    "priority": serializers.CharField(),
    "kev": serializers.BooleanField(),
})


def _host_vulnerabilities(obj):
    from vulnerabilities.host_columns import payload

    return payload(obj)


#: ``vulnerability_summary`` on device and VM table rows and detail reads:
#: open matches no exception covers, the worst severity and top score among
#: them, and how many are fix first or in KEV (#451).
VULNERABILITY_SUMMARY_SCHEMA = inline_serializer("HostVulnerabilitySummary", {
    "open": serializers.IntegerField(),
    "worst_severity": serializers.CharField(),
    "max_cvss": serializers.FloatField(allow_null=True),
    "fix_first": serializers.IntegerField(),
    "kev": serializers.IntegerField(),
}, allow_null=True)


def _host_vulnerability_summary(obj):
    from vulnerabilities.host_columns import summary_payload

    return summary_payload(obj)


#: The ``lifecycle_next`` shape on device and VM rows.
LIFECYCLE_NEXT_SCHEMA = inline_serializer("LifecycleNext", {
    "source": serializers.ChoiceField(choices=["hardware", "os", "coverage", "software"]),
    "end": serializers.DateField(),
    "start": serializers.DateField(allow_null=True),
}, allow_null=True)


def _lifecycle_next(serializer, obj, *, device: bool) -> dict | None:
    """The soonest dated end across an object's lifecycle sources (#436) - a
    device's type's end of support, its platform's effective end of life and
    its coverage end; a VM's platform - for the lists' Next end of life
    column. Read from the joins and the coverage annotation the list already
    has, so a page costs no extra query. A tie goes to the hardware, then the
    OS. Coverage carries no start: the governing contract is not read here."""
    from compliance.eol import effective_of

    found = []
    dt = obj.device_type if device else None
    if dt is not None and dt.end_of_support:
        found.append((dt.end_of_support, 0, "hardware", dt.release_date))
    p = obj.platform
    if p is not None:
        e = effective_of(p, _eol_config(serializer.context))
        if e.end:
            found.append((e.end, 1, "os", e.start))
    if device:
        from .support_coverage import OPEN_ENDED, device_end

        view = serializer.context.get("view")
        if getattr(view, "action", None) in ("create", "update", "partial_update"):
            # A write response: the row was read before the save.
            obj.__dict__.pop("coverage_end_annotated", None)
        end = device_end(obj)
        if end is not None and end != OPEN_ENDED:
            found.append((end, 2, "coverage", None))
    # Installed software (#436): the list's annotation, entered dates alone
    # while end-of-life data is off. A row without it (a write) skips it.
    sw = getattr(obj, "software_end_any" if _eol_config(serializer.context).enabled
                 else "software_end_entered", None)
    if sw is not None:
        found.append((sw, 3, "software", None))
    if not found:
        return None
    end, _rank, source, start = min(found, key=lambda f: (f[0], f[1]))
    return {"source": source, "end": end, "start": start}


# User-entered vendor lifecycle window + the derived state - shared by
# DeviceType (hardware) and Platform (OS). `lifecycle_state` is a model
# property, so ReadOnlyField picks it up on any LifecycleMixin serializer.
LIFECYCLE_FIELDS = [
    "release_date", "end_of_sale", "end_of_security_updates",
    "end_of_support", "lifecycle_url", "lifecycle_state",
]


class DeviceTypeMiniSerializer(NumIdModelSerializer):
    front_image = serializers.SerializerMethodField()
    rear_image = serializers.SerializerMethodField()
    iso_image = serializers.SerializerMethodField()
    front_cal = serializers.SerializerMethodField()
    lifecycle_state = serializers.ReadOnlyField()
    # Manufacturer NAME (not the nested object) - enough to drive the device
    # list's Manufacturer facet, which deep-links from the dashboard by name.
    # `manufacturer_id` rides alongside so the list can link the name to the
    # manufacturer page without inflating the payload with the nested object.
    manufacturer = serializers.SerializerMethodField()
    manufacturer_id = serializers.ReadOnlyField()

    def get_front_image(self, obj) -> str | None:
        return _img_url(self, obj.front_image)

    def get_rear_image(self, obj) -> str | None:
        return _img_url(self, obj.rear_image)

    def get_iso_image(self, obj) -> str | None:
        return _img_url(self, obj.iso_image)

    @extend_schema_field(OpenApiTypes.OBJECT)
    def get_front_cal(self, obj):
        from .face_ports import calibration

        return calibration(obj.image_ports, "front")

    @extend_schema_field(OpenApiTypes.STR)
    def get_manufacturer(self, obj) -> str | None:
        return obj.manufacturer.name if obj.manufacturer_id else None

    class Meta:
        model = DeviceType
        fields = ["id", "name", "manufacturer", "manufacturer_id", "icon",
                  "u_height", "rack_width", "is_full_depth",
                  "width_mm", "height_mm", "depth_mm", "din_profiles", "din_rail_mm",
                  "rack_mount",
                  "front_image", "rear_image", "iso_image", "front_cal",
                  "release_date", "end_of_support", "lifecycle_state"]
        extra_kwargs = {f: {"coerce_to_string": False}
                        for f in ("width_mm", "height_mm", "depth_mm", "din_rail_mm")}


class DeviceTypeTableSerializer(NumIdModelSerializer):
    """A device's type in the device table's slim row (#487): what the Type
    and Manufacturer columns print - not the images, calibration and sizes
    the rack and 3D views read."""

    lifecycle_state = serializers.ReadOnlyField()
    manufacturer = serializers.SerializerMethodField()
    manufacturer_id = serializers.ReadOnlyField()

    @extend_schema_field(OpenApiTypes.STR)
    def get_manufacturer(self, obj) -> str | None:
        return obj.manufacturer.name if obj.manufacturer_id else None

    class Meta:
        model = DeviceType
        fields = ["id", "name", "manufacturer", "manufacturer_id", "icon", "lifecycle_state"]


class DeviceTypeSerializer(CopyOriginSerializerMixin, OwningSiteSerializerMixin, ObjectPermsSerializerMixin, CustomFieldsSerializerMixin, TaggableSerializerMixin, NumIdModelSerializer):
    cf_model = "devicetype"
    # A PLC module's channels (#570): its own, written as {di, dq, ai, aq,
    # voltage}; io_effective adds the model pack's meta.io where it has none.
    io = serializers.JSONField(required=False, allow_null=True)
    io_effective = serializers.SerializerMethodField()

    @extend_schema_field(OpenApiTypes.OBJECT)
    def get_io_effective(self, obj):
        from .stations import io_of, io_summary

        io = io_of(obj)
        return {**io, "summary": io_summary(io)} if io else None

    # The 3D model's placement settings are render plumbing, not columns.
    list_columns_exclude = ("model_3d", "model_3d_fit", "model_3d_up", "model_3d_front",
                            "model_ports", "model_3d_far", "model_3d_scan",
                            "model_3d_generated", "model_3d_views", "camera", "ups")
    manufacturer = ManufacturerMiniSerializer(read_only=True)
    manufacturer_id = TenantScopedPrimaryKeyRelatedField(
        source="manufacturer", queryset=Manufacturer.objects.all(),
        write_only=True, required=False, allow_null=True,
    )
    platform = serializers.SerializerMethodField()
    platform_id = TenantScopedPrimaryKeyRelatedField(
        source="platform", queryset=Platform.objects.all(),
        write_only=True, required=False, allow_null=True,
    )
    tags = TagSerializer(many=True, read_only=True)
    tag_ids = TenantScopedPrimaryKeyRelatedField(
        source="tags", queryset=Tag.objects.all(),
        write_only=True, required=False, many=True,
    )
    device_count = serializers.SerializerMethodField()
    component_count = serializers.SerializerMethodField()
    component_counts = serializers.SerializerMethodField()
    sensor_count = serializers.SerializerMethodField()
    document_count = serializers.SerializerMethodField()
    front_image = serializers.SerializerMethodField()
    rear_image = serializers.SerializerMethodField()
    iso_image = serializers.SerializerMethodField()
    images_pending = serializers.SerializerMethodField()
    images_source = serializers.SerializerMethodField()
    # The 3D model's download URL (never its stored path); set through the
    # ``model/`` action.
    model_3d = serializers.SerializerMethodField()
    # Its far-distance copy (``model-far/``) and what the model's named
    # anchors hold (api.model_anchors).
    model_3d_far = serializers.SerializerMethodField()
    model_3d_scan = serializers.SerializerMethodField()
    model_3d_generated = serializers.SerializerMethodField()
    model_3d_views = serializers.SerializerMethodField()

    def get_model_3d(self, obj) -> str | None:
        from .model_3d import type_url

        return type_url(obj)

    def get_model_3d_far(self, obj) -> str | None:
        from .model_3d import far_type_url

        return far_type_url(obj)

    @extend_schema_field(OpenApiTypes.OBJECT)
    @detail_only(None)
    def get_model_3d_scan(self, obj):
        from .model_anchors import report_for

        return report_for(obj)

    @extend_schema_field(serializers.ListField(child=serializers.DictField()))
    @detail_only([])
    def get_model_3d_views(self, obj):
        """The model's views with moving parts (api.model_views)."""
        from .model_views import offered

        return offered(obj.model_anchors) if obj.model_3d else []

    @extend_schema_field(OpenApiTypes.OBJECT)
    @detail_only(None)
    def get_model_3d_generated(self, obj):
        """The model Danbyte generates while the type has none (#544):
        ``{url, bays, model_ports}``, or null."""
        from .model_anchors import port_doc
        from .model_generated import GeneratedOwner, generated, generates, type_url

        if not generates(obj):
            return None
        built = generated(obj)
        return {"url": type_url(obj), "bays": len(built["doc"]["bays"]),
                "model_ports": port_doc(GeneratedOwner(obj, built), [])}

    @extend_schema_field(OpenApiTypes.OBJECT)
    def get_platform(self, obj):
        p = obj.platform
        return {"id": str(p.id), "name": p.name} if p else None

    def get_device_count(self, obj) -> int:
        v = getattr(obj, "device_count_annotated", None)
        return v if v is not None else _visible_count(self, obj, "device")

    @detail_only(0)
    def get_sensor_count(self, obj) -> int:
        # SNMP sensors bound to this type only (the Sensors tab's
        # ``device_type_only`` filter; all-types sensors are not its rows).
        # Detail page only, like component_count.
        return obj.snmp_sensors.count()

    @detail_only(0)
    def get_document_count(self, obj) -> int:
        return Document.objects.filter(
            object_type="api.devicetype", object_id=obj.id
        ).count()

    #: Overview-card breakdown: keys are the Components tab's sub-tab slugs,
    #: so each row can deep-link straight to its section.
    _COMPONENT_COUNT_RELS = [
        ("interface", "interface_templates"),
        ("console-port", "console_port_templates"),
        ("console-server-port", "console_server_port_templates"),
        ("power-port", "power_port_templates"),
        ("power-outlet", "power_outlet_templates"),
        ("cooling-intake", "cooling_intake_templates"),
        ("cooling-outflow", "cooling_outflow_templates"),
        ("rear-port", "rear_port_templates"),
        ("front-port", "front_port_templates"),
        ("device-bay", "device_bay_templates"),
        ("module-bay", "module_bay_templates"),
        ("inventory-item", "inventory_item_templates"),
        ("aux-port", "aux_port_templates"),
        ("antenna", "antenna_templates"),
    ]

    @extend_schema_field(OpenApiTypes.OBJECT)
    @detail_only({})
    def get_component_counts(self, obj):
        return {
            slug: n
            for slug, rel in self._COMPONENT_COUNT_RELS
            if (n := getattr(obj, rel).count())
        }

    @detail_only(0)
    def get_component_count(self, obj) -> int:
        # The Components tab's total - every template kind summed. Detail
        # page only: eleven counts per row would be an N+1 on the list, and
        # the list never renders it.
        return (
            obj.interface_templates.count()
            + obj.console_port_templates.count()
            + obj.console_server_port_templates.count()
            + obj.power_port_templates.count()
            + obj.power_outlet_templates.count()
            + obj.cooling_intake_templates.count()
            + obj.cooling_outflow_templates.count()
            + obj.front_port_templates.count()
            + obj.rear_port_templates.count()
            + obj.aux_port_templates.count()
            + obj.antenna_templates.count()
            + obj.device_bay_templates.count()
            + obj.module_bay_templates.count()
            + obj.inventory_item_templates.count()
        )

    def get_front_image(self, obj) -> str | None:
        return _img_url(self, obj.front_image)

    def get_rear_image(self, obj) -> str | None:
        return _img_url(self, obj.rear_image)

    def get_iso_image(self, obj) -> str | None:
        return _img_url(self, obj.iso_image)

    @detail_only(False)
    def get_images_pending(self, obj) -> bool:
        # The model has images to (re)generate (api.model_studio.pending).
        from .model_studio import pending

        return pending(obj)

    @detail_only(None)
    def get_images_source(self, obj) -> dict | None:
        # Where each face came from: a model pack, a browser render or a
        # hand upload (api.model_studio.images_source).
        from .model_studio import images_source

        return images_source(obj)

    def validate_model_reference(self, value):
        from .model_studio import validate_reference

        if self.instance is None:
            if value:
                raise serializers.ValidationError("Save the type and its module bays first.")
            return None
        request = self.context.get("request")
        user = getattr(request, "user", None)
        from api.views import _get_active_tenant

        return validate_reference(self.instance, value, user,
                                  _get_active_tenant(request) if request else None)

    # Faceplate layout doc - v1 envelope, port slots reference component-
    # template names. Shape-checked here (mirrors Service.validate_ports);
    # names are NOT cross-checked against templates (they may be renamed
    # later - the renderer degrades those slots to ghosts).
    _FACEPLATE_SLOT_KINDS = {
        "interface", "console-port", "console-server-port", "power-port",
        "power-outlet", "front-port", "rear-port", "aux-port",
    }

    # Photo markers place the port kinds PLUS the physical things that are not
    # ports: hardware parts (disk bays, PSUs) and module bays (line-card
    # slots). Those two are photo-only - the schematic faceplate stays
    # port-only, and a module bay appears there as a group's `bay` placeholder
    # instead.
    _PHOTO_MARKER_KINDS = _FACEPLATE_SLOT_KINDS | {
        "inventory-item", "module-bay", "antenna",
    }

    def validate_faceplate(self, value):
        if value is None:
            return None
        if not isinstance(value, dict) or value.get("v") != 1:
            raise serializers.ValidationError(
                'Faceplate must be a {"v": 1, "front": [...], "rear": [...]} '
                "document.")
        if not isinstance(value.get("full", False), bool):
            raise serializers.ValidationError("full must be a boolean.")
        groups = []
        for s in ("front", "rear"):
            side = value.get(s)
            if not isinstance(side, list):
                raise serializers.ValidationError(f"{s} must be a list of groups.")
            groups.extend(side)
        if len(groups) > 64:
            raise serializers.ValidationError("Too many groups (max 64).")
        seen: set[tuple[str, str]] = set()
        total = 0
        for g in groups:
            if not isinstance(g, dict) or not isinstance(g.get("id"), str):
                raise serializers.ValidationError("Each group needs a string id.")
            if g.get("rows") not in (1, 2, 3, 4):
                raise serializers.ValidationError("Group rows must be 1–4.")
            bank = g.get("bank")
            if not isinstance(bank, int) or not (0 <= bank <= 48):
                raise serializers.ValidationError("Group bank must be 0–48.")
            u = g.get("u", 1)
            if not isinstance(u, int) or not (1 <= u <= 48):
                raise serializers.ValidationError("Group u must be 1–48.")
            bay = g.get("bay")
            if bay is not None and (not isinstance(bay, str) or len(bay) > 64):
                raise serializers.ValidationError(
                    "Group bay must be a name (≤64 chars).")
            slots = g.get("slots")
            if not isinstance(slots, list):
                raise serializers.ValidationError("Each group needs a slots list.")
            total += len(slots)
            for s in slots:
                if not isinstance(s, dict):
                    raise serializers.ValidationError("Each slot must be an object.")
                t = s.get("t")
                if t == "port":
                    kind = s.get("kind", "interface")
                    name = s.get("name")
                    if kind not in self._FACEPLATE_SLOT_KINDS:
                        raise serializers.ValidationError(
                            f"Unknown slot kind {kind!r}.")
                    if not isinstance(name, str) or not name or len(name) > 64:
                        raise serializers.ValidationError(
                            "Port slots need a name (≤64 chars).")
                    key = (kind, name.lower())
                    if key in seen:
                        raise serializers.ValidationError(
                            f"Duplicate port slot: {name}.")
                    seen.add(key)
                elif t == "blank":
                    pass  # optional family is advisory; renderer defaults it
                elif t == "label":
                    text = s.get("text")
                    if not isinstance(text, str) or len(text) > 64:
                        raise serializers.ValidationError(
                            "Label slots need text (≤64 chars).")
                else:
                    raise serializers.ValidationError(
                        "Slot t must be port, blank, or label.")
        if total > 1024:
            raise serializers.ValidationError("Too many slots (max 1024).")
        return value

    # Port markers anchored on the front/rear photo. Shape-checked like the
    # faceplate; names are NOT cross-checked against templates (renamed later →
    # the renderer just drops the marker).
    def validate_image_ports(self, value):
        from .face_ports import validate_image_ports_doc

        return validate_image_ports_doc(value)

    # Ports mapped onto the 3D model (api.model_ports); the editor saves
    # through the model-ports/ action, which checks the version.
    def validate_model_ports(self, value):
        from .model_ports import validate_model_ports_doc

        return validate_model_ports_doc(value)

    def update(self, instance, validated_data):
        from .model_ports import carry_type_frame, frame_of
        from .model_studio import forget, markers_changed

        old = frame_of(instance)
        # Markers moved by hand: generating again asks before replacing them.
        if "image_ports" in validated_data and markers_changed(
                instance.image_ports, validated_data["image_ports"]):
            forget(instance, "image_ports")
        instance = super().update(instance, validated_data)
        carry_type_frame(instance, old)
        return instance

    lifecycle_state = serializers.ReadOnlyField()
    width_mm = serializers.DecimalField(max_digits=6, decimal_places=1, min_value=1,
                                        max_value=5000, coerce_to_string=False,
                                        required=False, allow_null=True)
    height_mm = serializers.DecimalField(max_digits=6, decimal_places=1, min_value=1,
                                         max_value=5000, coerce_to_string=False,
                                         required=False, allow_null=True)
    depth_mm = serializers.DecimalField(max_digits=6, decimal_places=1, min_value=1,
                                        max_value=5000, coerce_to_string=False,
                                        required=False, allow_null=True)
    din_rail_mm = serializers.DecimalField(max_digits=6, decimal_places=1, min_value=0,
                                           max_value=5000, coerce_to_string=False,
                                           required=False, allow_null=True)
    din_profiles = serializers.ListField(
        child=serializers.ChoiceField(choices=DIN_PROFILE_CHOICES), required=False,
    )
    rack_mount = serializers.JSONField(required=False, allow_null=True)
    camera = serializers.JSONField(
        required=False, allow_null=True,
        help_text="A camera's lenses, in degrees: {lenses: [{name, fov_h, fov_v, "
        "fov_h_tele, fov_v_tele}]}. The tele pair is for a zoom lens.",
    )

    def validate_camera(self, value):
        from django.core.exceptions import ValidationError as DjangoValidationError

        from .cameras import normalise

        try:
            return normalise(value)
        except DjangoValidationError as exc:
            raise serializers.ValidationError(exc.messages) from exc

    ups = serializers.JSONField(
        required=False, allow_null=True,
        help_text="A UPS or a battery cabinet, as its maker rates it "
        "(docs/reference/api/device-catalog.md).",
    )

    def validate_ups(self, value):
        from django.core.exceptions import ValidationError as DjangoValidationError

        from .ups import normalise

        try:
            return normalise(value, "device")
        except DjangoValidationError as exc:
            raise serializers.ValidationError(exc.messages) from exc

    def validate_rack_mount(self, value):
        from types import SimpleNamespace

        from django.core.exceptions import ValidationError as DjangoValidationError

        from .rack_mount import normalise, positions_of

        try:
            block = normalise(value)
        except DjangoValidationError as exc:
            detail = exc.message_dict if hasattr(exc, "error_dict") else {"": exc.messages}
            raise serializers.ValidationError(
                [f"{k}: {' '.join(v)}" if k else " ".join(v) for k, v in detail.items()]
            ) from exc
        inst = self.instance
        if inst is not None:
            # Devices fitted at a position the type stops offering.
            offered = set(positions_of(SimpleNamespace(rack_mount=block)))
            gone = (inst.device_set.exclude(ear_position="")
                    .exclude(ear_position__in=offered).count())
            if gone:
                raise serializers.ValidationError(
                    f"{gone} device{'s are' if gone != 1 else ' is'} fitted at a "
                    "position this drops - change them first.")
        return block

    def validate(self, attrs):
        """DIN-rail gear (#277): a type that mounts on rails has a width and a
        height, its rail sits on its body, and devices of it already on rails
        must survive a new width or profile list."""
        from . import din

        attrs = super().validate(attrs)
        from .model_ports import follow_frame_change
        from .stations import clean_io

        if "io" in attrs:
            try:
                attrs["io"] = clean_io(attrs["io"])
            except serializers.ValidationError as exc:
                raise serializers.ValidationError({"io": exc.detail}) from exc

        follow_frame_change(self.instance, attrs)

        def get(f):
            return attrs.get(f, getattr(self.instance, f, None))

        if "din_profiles" in attrs:
            attrs["din_profiles"] = [p for p, _ in DIN_PROFILE_CHOICES
                                     if p in attrs["din_profiles"]]
        profiles = get("din_profiles") or []
        if profiles:
            missing = {f: "A DIN-rail type needs its body size."
                       for f in ("width_mm", "height_mm") if get(f) is None}
            if missing:
                raise serializers.ValidationError(missing)
        rail_at, height = get("din_rail_mm"), get("height_mm")
        if _changes(self.instance, attrs, "u_height", "height_mm", "din_profiles"):
            # A rack-mounted body fits its units (#560); DIN-rail gear is not
            # racked by its units.
            from .rack_units import body_height_error

            too_tall = body_height_error(get("u_height"), height, profiles)
            if too_tall:
                raise serializers.ValidationError({"height_mm": too_tall})
        if rail_at is not None and height is not None and rail_at > height:
            raise serializers.ValidationError(
                {"din_rail_mm": f"Below the body ({din.mm(height)} mm tall)."})
        inst = self.instance
        if inst is not None and (
            _changes(inst, attrs, "width_mm")
            or _changes(inst, attrs, "din_profiles", norm=lambda v: set(v or []))
        ):
            din.check_type_change(inst, get("width_mm"), profiles)
        if inst is not None and _changes(inst, attrs, "width_mm", "height_mm", "din_rail_mm"):
            from . import cabinet_ducts

            cabinet_ducts.check_type_change(
                inst, {f: get(f) for f in ("width_mm", "height_mm", "din_rail_mm")})
        if inst is not None and _changes(inst, attrs, "u_height", "is_full_depth", "rack_width"):
            # Its racked devices keep the rack rules (#390).
            from . import rack_units

            rack_units.check_type_change(
                inst, get("u_height"), get("is_full_depth"), get("rack_width"))
        return attrs

    class Meta:
        model = DeviceType
        fields = [
            "owning_site", "owning_site_id", "copied_from", "copied_at",
            "permissions", "id", "name", "manufacturer", "manufacturer_id", "model",
                  "part_number", "platform", "platform_id",
                  "u_height", "rack_width", "description",
                  "front_image", "rear_image", "faceplate", "image_ports",
                  "iso_image", "image_leds", "model_reference", "images_pending",
                  "images_source",
                  "topology_photo_size", "icon",
                  "is_full_depth", "airflow", "cooling_method", "heat_output_w",
                  "weight", "weight_unit",
                  "subdevice_role", "exclude_from_utilization",
                  "width_mm", "height_mm", "depth_mm", "din_profiles", "din_rail_mm",
                  "rack_mount", "camera", "ups", "io", "io_effective",
                  "model_3d", "model_3d_fit", "model_3d_up", "model_3d_front",
                  "model_ports", "model_3d_far", "model_3d_scan", "model_3d_generated",
                  "model_3d_generate", "model_3d_views",
                  "custom_fields",
                  *LIFECYCLE_FIELDS,
                  "tags", "tag_ids", "device_count", "component_count", "component_counts",
                  "sensor_count", "document_count",
                  "created_at", "updated_at"]
        read_only_fields = ["id", "device_count", "component_count",
                  "sensor_count", "document_count",
                  "front_image", "rear_image", "model_3d", "model_3d_far", "model_3d_scan",
                  "model_3d_generated", "model_3d_views",
                  "iso_image", "image_leds", "images_pending", "images_source",
                            "lifecycle_state", "created_at", "updated_at"]


class ImageAttachmentSerializer(serializers.ModelSerializer):
    """An uploaded image pinned to an object. ``image`` is a same-origin
    /media/ URL on read; the file itself is set through the parent's ``images``
    upload action, not this serializer (write is limited to caption +
    ordering)."""

    image = serializers.SerializerMethodField()
    thumbnail = serializers.SerializerMethodField()

    def get_image(self, obj) -> str | None:
        return _img_url(self, obj.image)

    filename = serializers.SerializerMethodField()
    extension = serializers.SerializerMethodField()

    def get_thumbnail(self, obj) -> str | None:
        # Null for pre-thumbnail rows - the gallery falls back to `image`.
        return _img_url(self, obj.thumbnail) if obj.thumbnail else None

    def get_filename(self, obj) -> str:
        return os.path.basename(obj.image.name) if obj.image else ""

    def get_extension(self, obj) -> str:
        """Lower-case extension without the dot ("png"), for the list's Type
        column. Read from the stored name, so it survives a rename."""
        name = obj.image.name if obj.image else ""
        _, _, ext = name.rpartition(".")
        return ext.lower() if ext and ext != name else ""

    class Meta:
        model = ImageAttachment
        fields = ["id", "image", "thumbnail", "name", "sort_order",
                  "filename", "extension", "width", "height", "size",
                  "created_at", "updated_at"]
        read_only_fields = ["id", "image", "thumbnail", "filename", "extension",
                            "width", "height", "size",
                            "created_at", "updated_at"]


class DocumentCategorySerializer(serializers.ModelSerializer):
    """An editable per-tenant document category catalog (ships empty)."""

    class Meta:
        model = DocumentCategory
        fields = ["id", "name", "slug", "color", "created_at", "updated_at"]
        read_only_fields = ["id", "created_at", "updated_at"]


class DocumentSerializer(serializers.ModelSerializer):
    """A file OR external-link document attached to any object.

    Never exposes the raw ``/media`` path - ``file`` is write-only and the read
    side returns ``download_url`` (the auth-checked private download route) plus
    the basename. ``object_type`` is an ``app.model`` label (JournalEntry style);
    the viewset's create gate checks the caller can view the target object."""

    category_detail = serializers.SerializerMethodField()
    file_name = serializers.SerializerMethodField()
    download_url = serializers.SerializerMethodField()
    supersedes = TenantScopedPrimaryKeyRelatedField(
        queryset=Document.objects.all(), required=False, allow_null=True,
    )
    category = TenantScopedPrimaryKeyRelatedField(
        queryset=DocumentCategory.objects.all(), required=False, allow_null=True,
    )

    class Meta:
        model = Document
        fields = [
            "id", "object_type", "object_id", "name", "description",
            "category", "category_detail", "file", "file_name", "url",
            "download_url", "supersedes", "sort_order",
            "link_status", "link_checked_at", "link_status_code",
            "created_at", "updated_at",
        ]
        read_only_fields = [
            "id", "file_name", "download_url", "category_detail",
            "link_status", "link_checked_at", "link_status_code",
            "created_at", "updated_at",
        ]
        extra_kwargs = {"file": {"write_only": True, "required": False}}

    def get_category_detail(self, obj) -> dict | None:
        c = obj.category
        if c is None:
            return None
        return {"id": str(c.pk), "name": c.name, "color": c.color}

    @extend_schema_field(OpenApiTypes.STR)
    def get_file_name(self, obj) -> str | None:
        import os

        return os.path.basename(obj.file.name) if obj.file else None

    @extend_schema_field(OpenApiTypes.STR)
    def get_download_url(self, obj) -> str | None:
        # Relative, same-origin - the browser resolves it against the page
        # origin, and the proxy routes /api to Django (see _img_url rationale).
        # Points at the private download action, NOT the raw /media file.
        return f"/api/documents/{obj.pk}/download/" if obj.file else None

    def validate_object_type(self, value):
        # Normalise to the `app.model` label the view-permission gate expects,
        # accepting either that or the bare RBAC slug (e.g. "device"). Reject
        # anything not in the RBAC registry so object_type can't target an
        # arbitrary/unregistered model.
        from auth_api.object_types import label_for

        label = label_for(value)
        if label is None:
            raise serializers.ValidationError("Unknown object type.")
        return label

    def validate_file(self, value):
        if value is None:
            return value
        if value.size > DOCUMENT_MAX_BYTES:
            mb = DOCUMENT_MAX_BYTES // (1024 * 1024)
            raise serializers.ValidationError(f"File exceeds the {mb} MB limit.")
        # Built in plus the active tenant's own list, never a refused type.
        ext = extension_of(value.name)
        request = self.context.get("request")
        tenant = None
        if request is not None:
            from api.views import _get_active_tenant

            tenant = _get_active_tenant(request)
        if ext not in allowed_extensions(tenant):
            raise serializers.ValidationError(
                f"File type '.{ext or '?'}' is not allowed."
            )
        if holds_private_key(value):
            raise serializers.ValidationError(
                "This file holds a private key. Upload the certificate only."
            )
        return value

    def validate(self, attrs):
        attrs = super().validate(attrs)
        # Exactly one of file / url - mirrors the DB CheckConstraint, but as an
        # actionable field error instead of an IntegrityError.
        has_file = attrs.get("file") if "file" in attrs else (
            bool(self.instance and self.instance.file)
        )
        url = attrs.get("url") if "url" in attrs else (
            self.instance.url if self.instance else ""
        )
        has_url = bool((url or "").strip())
        if bool(has_file) == has_url:
            raise serializers.ValidationError(
                "Provide exactly one of a file or an external URL."
            )
        if has_url:
            from core.ssrf import SSRFError, assert_public_url

            try:
                assert_public_url(url)
            except SSRFError as exc:
                raise serializers.ValidationError({"url": str(exc)}) from exc
        return attrs


@extend_schema_field(
    serializers.ListField(child=serializers.CharField(), allow_null=True)
)
class TopologyCardField(serializers.JSONField):
    """``Device.topology_card``: null inherits, a list of card-line keys
    replaces the inherited lines, ``[]`` shows the name only. Writes refuse
    unknown keys and lists over the cap (a field error); reads drop keys the
    vocabulary no longer knows, so a round-trip never trips over them."""

    def to_internal_value(self, data):
        from core.deployment import validate_topology_card_list

        return validate_topology_card_list(super().to_internal_value(data))

    def to_representation(self, value):
        from core.deployment import topology_card_list

        return topology_card_list(value)


_HOSTNAME = re.compile(
    r"^(?=.{1,253}$)([a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?)(\.[a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?)*$",
    re.I,
)


def clean_prtg_host(value: str) -> str:
    """The PRTG host override: an IP address or a DNS name, or blank."""
    value = (value or "").strip().rstrip(".")
    if not value:
        return ""
    try:
        return str(ipaddress.ip_address(value.strip("[]")))
    except ValueError:
        pass
    if not _HOSTNAME.match(value):
        raise serializers.ValidationError("An IP address or a DNS name.")
    return value.lower()


def _local_context_data(value):
    """A device's/VM's own context data: a JSON object, or null for none (an
    empty object is stored as null)."""
    if value is None:
        return None
    if not isinstance(value, dict):
        raise serializers.ValidationError("Local context data must be a JSON object.")
    return value or None


class DeviceSerializer(ArrivalSerializerMixin, TableSerializerMixin, StatusSerializerMixin, ObjectPermsSerializerMixin, CustomFieldsSerializerMixin, TaggableSerializerMixin, NumIdModelSerializer):
    cf_model = "device"
    # Render settings and write-back plumbing: real fields, but not columns
    # anyone reads a device list for (see api.list_fields).
    list_columns_exclude = (
        "arrival", "vc_renamed_interfaces", "image_ports", "port_labels", "topology_card",
        "topology_photo_size", "topology_port_name",
        "model_3d", "model_3d_fit", "model_3d_up", "model_3d_front", "model_3d_effective",
        "floor_pose", "model_ports", "model_3d_far", "model_3d_scan", "local_context_data",
        "fov_direction", "fov_deg", "fov_distance_m", "fov_ptz",
        "mount_offset_mm", "mount_span_u", "mount_pathway",
        # Placement in the rack: the 3D room reads it (api.rack_mount).
        "rack_mount",
        # Its own column, Next end of life (device-columns.tsx).
        "lifecycle_next",
        # Set in the form; the PRTG column shows what PRTG has.
        "prtg_sync", "prtg_plan", "prtg_host",
        # Its own column, Profiles (device-columns.tsx).
        "device_profiles",
        # Its own column, Vulnerabilities (device-columns.tsx, #451).
        "vulnerabilities", "vulnerability_summary",
        # Its own column, OS last updated.
        "os_updated_on",
        # The locate beacon: the device page's Locate toggle.
        "locate",
    )
    topology_card = TopologyCardField(required=False, allow_null=True)
    # The locate beacon while it is on ({until, at, by}), else null.
    locate = serializers.SerializerMethodField()
    device_type = DeviceTypeMiniSerializer(read_only=True)
    # The slim table row's type (api.list_table, #487).
    table_nested = {"device_type": lambda: DeviceTypeTableSerializer(read_only=True)}
    # The device's own 3D model (a URL, never its stored path), and what the
    # 3D room draws for it - its own, else its type's.
    model_3d = serializers.SerializerMethodField()
    model_3d_effective = serializers.SerializerMethodField()
    floor_pose = serializers.SerializerMethodField()
    model_3d_far = serializers.SerializerMethodField()
    model_3d_scan = serializers.SerializerMethodField()

    def get_model_3d(self, obj) -> str | None:
        from .model_3d import version_of

        if not obj.model_3d:
            return None
        return f"/api/devices/{obj.pk}/model/?v={version_of(obj.model_3d)}"

    def get_model_3d_far(self, obj) -> str | None:
        from .model_3d import version_of

        if not obj.model_3d or not obj.model_3d_far:
            return None
        return f"/api/devices/{obj.pk}/model-far/?v={version_of(obj.model_3d_far)}"

    @extend_schema_field(OpenApiTypes.OBJECT)
    @detail_only(None)
    def get_model_3d_scan(self, obj):
        from .model_anchors import report_for

        return report_for(obj)

    @extend_schema_field(OpenApiTypes.OBJECT)
    def get_model_3d_effective(self, obj):
        from .model_3d import effective

        # Its bays only where the view loaded them (DeviceViewSet.get_object,
        # scoped to the reader): never a module query per listed row.
        return effective(obj, load_parts=False, generate=False) or self._generated_model(obj)

    @extend_schema_field(OpenApiTypes.OBJECT)
    @detail_only(None)
    def get_floor_pose(self, obj):
        """How it hangs and is aimed on its floor plan, for its 3D model
        (api.mounting.pose_on_plan); null when it is on none the reader may
        see."""
        from api.views import _get_active_tenant

        from .mounting import pose_on_plan

        request = self.context.get("request")
        if request is None:
            return None
        return pose_on_plan(obj, request.user, _get_active_tenant(request))

    @detail_only(None)
    def _generated_model(self, obj):
        """The generated model a device without one draws (#544,
        api.model_generated) - off the list, which never pays for it."""
        from .model_3d import effective

        return effective(obj, load_parts=False)
    site = SiteRegionMiniSerializer(read_only=True)
    primary_ip = serializers.SerializerMethodField()
    secondary_ip = serializers.SerializerMethodField()
    oob_ip = serializers.SerializerMethodField()
    interface_count = serializers.SerializerMethodField()
    ip_count = serializers.SerializerMethodField()
    hardware_count = serializers.SerializerMethodField()
    console_count = serializers.SerializerMethodField()
    power_count = serializers.SerializerMethodField()
    cooling_count = serializers.SerializerMethodField()
    has_ups = serializers.SerializerMethodField()
    front_port_count = serializers.SerializerMethodField()
    rear_port_count = serializers.SerializerMethodField()
    service_count = serializers.SerializerMethodField()
    routing_count = serializers.SerializerMethodField()
    image_count = serializers.SerializerMethodField()
    certificate_count = serializers.SerializerMethodField()
    contact_count = serializers.SerializerMethodField()
    document_count = serializers.SerializerMethodField()
    install_count = serializers.SerializerMethodField()
    # Device profiles in order, with their state.
    device_profiles = serializers.SerializerMethodField()
    # Support & warranty coverage (#421): {status, end, contracts}, from the
    # list queryset's annotations - no query per row.
    coverage = serializers.SerializerMethodField()
    # The soonest end across hardware, OS and coverage (#436).
    lifecycle_next = serializers.SerializerMethodField()
    # Open vulnerability records (#451): on the table row while the
    # feature is on (vulnerabilities.host_columns), else null.
    vulnerabilities = serializers.SerializerMethodField()
    # The open-match summary: table row and detail read, else null.
    vulnerability_summary = serializers.SerializerMethodField()
    # The day of the newest update on it, annotated by the viewset.
    os_updated_on = serializers.DateField(read_only=True, default=None)
    tags = TagSerializer(many=True, read_only=True)
    rack = serializers.SerializerMethodField()
    u_height = serializers.SerializerMethodField()
    rack_width = serializers.SerializerMethodField()
    rack_mount = serializers.SerializerMethodField()
    role = serializers.SerializerMethodField()
    platform = serializers.SerializerMethodField()
    effective_platform = serializers.SerializerMethodField()
    # The version it should run, whether it does, and which target says so.
    software_target = serializers.SerializerMethodField()
    # Model property: the device's own airflow, else its type's default.
    effective_airflow = serializers.CharField(read_only=True)
    # Model property: the device's own cooling method, else its type's, else
    # air (#434).
    effective_cooling_method = serializers.CharField(read_only=True)
    # The body size: its own (blank inherits), and its own else its type's.
    width_mm = serializers.DecimalField(max_digits=6, decimal_places=1, min_value=1,
                                        max_value=5000, coerce_to_string=False,
                                        required=False, allow_null=True)
    height_mm = serializers.DecimalField(max_digits=6, decimal_places=1, min_value=1,
                                         max_value=5000, coerce_to_string=False,
                                         required=False, allow_null=True)
    depth_mm = serializers.DecimalField(max_digits=6, decimal_places=1, min_value=1,
                                        max_value=5000, coerce_to_string=False,
                                        required=False, allow_null=True)
    effective_width_mm = serializers.FloatField(read_only=True)
    effective_height_mm = serializers.FloatField(read_only=True)
    effective_depth_mm = serializers.FloatField(read_only=True)
    location = serializers.SerializerMethodField()
    cluster = serializers.SerializerMethodField()

    device_type_id = TenantScopedPrimaryKeyRelatedField(
        source="device_type", queryset=DeviceType.objects.all(),
        write_only=True, required=False, allow_null=True,
    )
    role_id = TenantScopedPrimaryKeyRelatedField(
        source="role", queryset=DeviceRole.objects.all(),
        write_only=True, required=False, allow_null=True,
    )
    platform_id = TenantScopedPrimaryKeyRelatedField(
        source="platform", queryset=Platform.objects.all(),
        write_only=True, required=False, allow_null=True,
    )
    site_id = TenantScopedPrimaryKeyRelatedField(
        source="site", queryset=Site.objects.all(),
        write_only=True, required=False, allow_null=True,
    )
    rack_id = TenantScopedPrimaryKeyRelatedField(
        source="rack", queryset=Rack.objects.all(),
        write_only=True, required=False, allow_null=True,
    )
    # The rack's 0U channel a side-mounted device sits in (api.rack_pathways).
    mount_pathway = serializers.UUIDField(source="mount_pathway_id", read_only=True,
                                          allow_null=True)
    mount_pathway_id = TenantScopedPrimaryKeyRelatedField(
        source="mount_pathway", queryset=RackPathway.objects.all(),
        write_only=True, required=False, allow_null=True,
    )
    # The same by the channel's key in its rack, an inherited one included:
    # its row is made (pinned) when there is none. Blank clears it.
    mount_pathway_key = serializers.CharField(
        write_only=True, required=False, allow_blank=True, max_length=100,
    )
    cabinet = serializers.SerializerMethodField()
    cabinet_id = TenantScopedPrimaryKeyRelatedField(
        source="cabinet", queryset=Cabinet.objects.all(),
        write_only=True, required=False, allow_null=True,
    )
    din_rail = serializers.SerializerMethodField()
    din_rail_id = TenantScopedPrimaryKeyRelatedField(
        source="din_rail", queryset=DinRail.objects.all(),
        write_only=True, required=False, allow_null=True,
    )
    din_offset_mm = serializers.DecimalField(
        max_digits=6, decimal_places=1, min_value=0, max_value=5000,
        coerce_to_string=False, required=False, allow_null=True,
    )
    tag_ids = TenantScopedPrimaryKeyRelatedField(
        source="tags", queryset=Tag.objects.all(),
        write_only=True, required=False, many=True,
    )
    primary_ip_id = TenantScopedPrimaryKeyRelatedField(
        source="primary_ip", queryset=IPAddress.objects.all(),
        write_only=True, required=False, allow_null=True,
    )
    secondary_ip_id = TenantScopedPrimaryKeyRelatedField(
        source="secondary_ip", queryset=IPAddress.objects.all(),
        write_only=True, required=False, allow_null=True,
    )
    oob_ip_id = TenantScopedPrimaryKeyRelatedField(
        source="oob_ip", queryset=IPAddress.objects.all(),
        write_only=True, required=False, allow_null=True,
    )
    location_id = TenantScopedPrimaryKeyRelatedField(
        source="location", queryset=Location.objects.all(),
        write_only=True, required=False, allow_null=True,
    )
    room = serializers.SerializerMethodField()
    room_id = TenantScopedPrimaryKeyRelatedField(
        source="room", queryset=Room.objects.all(),
        write_only=True, required=False, allow_null=True,
    )
    cluster_id = TenantScopedPrimaryKeyRelatedField(
        source="cluster", queryset=Cluster.objects.all(),
        write_only=True, required=False, allow_null=True,
    )
    virtual_chassis = serializers.SerializerMethodField()
    vc_renamed_interfaces = serializers.SerializerMethodField()
    virtual_chassis_id = TenantScopedPrimaryKeyRelatedField(
        source="virtual_chassis", queryset=VirtualChassis.objects.all(),
        write_only=True, required=False, allow_null=True,
    )
    # The PLC station it is a module of (#570): {id, name, slot,
    # is_controller}; the slot rides beside it as station_slot.
    station = serializers.SerializerMethodField()
    station_id = TenantScopedPrimaryKeyRelatedField(
        source="station", queryset=Station.objects.all(),
        write_only=True, required=False, allow_null=True,
    )
    station_slot = serializers.IntegerField(
        min_value=0, max_value=999, required=False, allow_null=True,
    )
    config_template = serializers.SerializerMethodField()
    config_template_id = TenantScopedPrimaryKeyRelatedField(
        source="config_template", queryset=ExportTemplate.objects.all(),
        write_only=True, required=False, allow_null=True,
    )

    @staticmethod
    def _ip_mini(ip):
        if not ip:
            return None
        return {
            "id": str(ip.id),
            "ip_address": ip.ip_address,
            "dns_name": ip.dns_name,
        }

    @extend_schema_field(OpenApiTypes.OBJECT)
    def get_primary_ip(self, obj):
        return self._ip_mini(obj.primary_ip)

    @extend_schema_field(OpenApiTypes.OBJECT)
    def get_secondary_ip(self, obj):
        return self._ip_mini(obj.secondary_ip)

    @extend_schema_field(OpenApiTypes.OBJECT)
    def get_oob_ip(self, obj):
        return self._ip_mini(obj.oob_ip)

    @extend_schema_field(OpenApiTypes.OBJECT)
    def get_rack(self, obj):
        r = obj.rack
        if r is None:
            return None
        return {
            "id": str(r.id), "name": r.name, "u_height": r.u_height,
            "starting_unit": r.starting_unit, "desc_units": r.desc_units,
        }

    @extend_schema_field(OpenApiTypes.OBJECT)
    def get_cabinet(self, obj):
        c = obj.cabinet
        return {"id": str(c.id), "name": c.name} if c else None

    @extend_schema_field(OpenApiTypes.OBJECT)
    def get_din_rail(self, obj):
        r = obj.din_rail
        return {"id": str(r.id), "label": r.label, "profile": r.profile} if r else None

    def get_u_height(self, obj) -> int:
        return (obj.device_type.u_height if obj.device_type else 1) or 1

    def get_rack_width(self, obj) -> str:
        return (obj.device_type.rack_width if obj.device_type else "") or "full"

    @extend_schema_field(OpenApiTypes.OBJECT)
    def get_rack_mount(self, obj):
        """How it sits on the rails (api.rack_mount.device_mount): ``{ears,
        position, offset_mm, rails}``."""
        from .rack_mount import device_mount

        return device_mount(obj)

    @extend_schema_field(OpenApiTypes.OBJECT)
    def get_role(self, obj):
        r = obj.role
        return {"id": str(r.id), "name": r.name, "slug": r.slug,
                "color": r.color, "icon": r.icon} if r else None

    @extend_schema_field(OpenApiTypes.OBJECT)
    def get_platform(self, obj):
        p = obj.platform
        if not p:
            return None
        # Carries the OS lifecycle window so device pages can render the
        # "OS support" bar without a second fetch.
        return {"id": str(p.id), "name": p.name, "slug": p.slug,
                **_platform_lifecycle(p, self.context)}

    @extend_schema_field(inline_serializer("DeviceCoverageBrief", {
        "status": serializers.ChoiceField(choices=["covered", "expiring", "expired", "none"]),
        "end": serializers.DateField(allow_null=True),
        "contracts": serializers.IntegerField(),
    }))
    def get_coverage(self, obj):
        from .support_coverage import device_payload

        view = self.context.get("view")
        fresh = getattr(view, "action", None) in ("create", "update", "partial_update")
        return device_payload(obj, self.context.get("request"), fresh=fresh)

    @extend_schema_field(LIFECYCLE_NEXT_SCHEMA)
    def get_lifecycle_next(self, obj):
        return _lifecycle_next(self, obj, device=True)

    @extend_schema_field(VULNERABILITIES_SCHEMA)
    def get_vulnerabilities(self, obj):
        return _host_vulnerabilities(obj)

    @extend_schema_field(VULNERABILITY_SUMMARY_SCHEMA)
    def get_vulnerability_summary(self, obj):
        return _host_vulnerability_summary(obj)

    @extend_schema_field(OpenApiTypes.OBJECT)
    def get_locate(self, obj):
        from django.utils import timezone

        from .led_state import locate_state

        return locate_state(obj, timezone.now())

    @extend_schema_field(SOFTWARE_TARGET_SCHEMA)
    def get_software_target(self, obj):
        return _software_target(self, obj)

    @extend_schema_field(OpenApiTypes.OBJECT)
    def get_effective_platform(self, obj):
        # The device's own platform wins; otherwise fall back to its type's
        # default. Read-only and derived - the stored field is untouched.
        p = obj.platform or (obj.device_type.platform if obj.device_type else None)
        return ({"id": str(p.id), "name": p.name, "target_version": p.target_version}
                if p else None)

    @extend_schema_field(OpenApiTypes.OBJECT)
    def get_location(self, obj):
        loc = obj.location
        return {"id": str(loc.id), "name": loc.name} if loc else None

    @extend_schema_field(OpenApiTypes.OBJECT)
    def get_room(self, obj):
        return room_ref(obj.room)

    @extend_schema_field(OpenApiTypes.OBJECT)
    def get_cluster(self, obj):
        c = obj.cluster
        return {"id": str(c.id), "name": c.name} if c else None

    def get_unique_together_validators(self):
        # DRF 3.16 maps the conditional (virtual_chassis, vc_position) DB
        # constraint to a UniqueTogetherValidator, which would make both
        # fields required on every device write. The clash is checked in
        # validate() instead (with a friendlier message), so drop it.
        return [
            v for v in super().get_unique_together_validators()
            if "vc_position" not in getattr(v, "fields", ())
            and "station_slot" not in getattr(v, "fields", ())
        ]

    prtg_plan = serializers.SerializerMethodField()

    def validate_prtg_host(self, value):
        return clean_prtg_host(value)

    def validate_name(self, value):
        # A new name never keeps range brackets: "sw-[1-4]" is four devices,
        # made by POST bulk-create/ (api.name_range).
        from .name_range import NAME_RANGE_RE

        if self.instance is None and NAME_RANGE_RE.search(value or ""):
            raise serializers.ValidationError(
                "A name range creates several devices: post it to bulk-create.")
        return value

    @extend_schema_field(OpenApiTypes.OBJECT)
    def get_prtg_plan(self, obj):
        # Set by the viewset when a save changed prtg_sync: what the PRTG
        # plan made of it (prtg.provision.plan_after_save); null otherwise.
        return getattr(obj, "_prtg_plan", None)

    @extend_schema_field(serializers.ListField())
    def get_vc_renamed_interfaces(self, obj):
        # Set by DeviceViewSet.perform_update when a stack-membership change
        # renamed {position}-templated interfaces; null on ordinary reads.
        return getattr(obj, "_vc_renamed_interfaces", None)

    @extend_schema_field(OpenApiTypes.OBJECT)
    @detail_only(None)
    def get_virtual_chassis(self, obj):
        # Detail-only - the list table doesn't render it, so skip the FK lookup
        # and the members COUNT on list rows.
        vc = obj.virtual_chassis
        if vc is None:
            return None
        # The row's own count is of every member (api.detail_counts), so it is
        # for a reader who sees every device.
        everything = not view_filter(self.context.get("request"), Device)
        members = annotated(obj, "vc_member_count") if everything else None
        return {
            "id": str(vc.id), "name": vc.name,
            "is_master": vc.master_id == obj.pk,
            "member_count": members if members is not None else _visible_count(
                self, vc, "members"),
        }

    @extend_schema_field(OpenApiTypes.OBJECT)
    def get_station(self, obj):
        st = obj.station
        if st is None:
            return None
        return {"id": str(st.id), "name": st.name, "slot": obj.station_slot,
                "is_controller": st.controller_id == obj.pk}

    @extend_schema_field(OpenApiTypes.OBJECT)
    def get_config_template(self, obj):
        from .models import resolve_config_template

        own = obj.config_template
        resolved = resolve_config_template(obj)
        return {
            "own": {"id": str(own.id), "name": own.name} if own else None,
            "resolved": (
                {"id": str(resolved.id), "name": resolved.name}
                if resolved else None
            ),
        }

    def _check_stack_rewire(self, attrs):
        """Joining, leaving or moving within a stack that auto-connects makes
        and deletes its cables (api.stack_cables.reconcile, run as the
        system): the caller needs cable add and delete reaching every member
        of the stacks involved and this device, as switching auto-connect on
        does (VirtualChassisSerializer._check_auto_connect)."""
        request = self.context.get("request")
        if request is None:
            return
        old_vc = getattr(self.instance, "virtual_chassis", None)
        new_vc = attrs.get("virtual_chassis", old_vc)
        old_pos = getattr(self.instance, "vc_position", None)
        new_pos = attrs.get("vc_position", old_pos)
        if self.instance is not None and new_vc == old_vc and new_pos == old_pos:
            return
        stacks = [vc for vc in {old_vc, new_vc} if vc is not None and (
            vc.auto_connect_stack or vc.auto_connect_power)]
        if not stacks:
            return
        from auth_api import rbac

        from .cable_scope import may_cable_between
        from .views import _get_active_tenant

        user = request.user
        tenant = _get_active_tenant(request)
        sites = set(Device.objects.filter(virtual_chassis__in=stacks)
                    .values_list("site_id", flat=True))
        site = attrs.get("site", getattr(self.instance, "site", None))
        sites.add(getattr(site, "pk", None))
        if self.instance is not None:
            sites.add(self.instance.site_id)
        for action in ("add", "delete"):
            if not (rbac.has_action(user, tenant, "cable", action)
                    and may_cable_between(user, tenant, action, sites)):
                raise serializers.ValidationError({"virtual_chassis_id": (
                    f"This stack connects its members by itself: needs cable "
                    f"{action} rights at the stack's sites.")})

    def validate(self, attrs):
        attrs = super().validate(attrs)
        self._reject_nested_relation_inputs()
        from .model_ports import follow_frame_change
        from .software_target import mark_manual

        follow_frame_change(self.instance, attrs)

        mark_manual(attrs, self.instance)
        self._check_stack_rewire(attrs)

        vc = attrs.get(
            "virtual_chassis", getattr(self.instance, "virtual_chassis", None)
        )
        pos = attrs.get(
            "vc_position", getattr(self.instance, "vc_position", None)
        )
        if vc is not None and pos is not None:
            clash = vc.members.filter(vc_position=pos).exclude(
                pk=getattr(self.instance, "pk", None)
            ).first()
            if clash is not None:
                raise serializers.ValidationError(
                    {"vc_position": f"Position {pos} is taken by {clash.name}."}
                )

        # An IP designated as primary/secondary/oob must already be assigned to
        # this device. ``None`` clears the designation and is always allowed.
        ip_fields = {
            "primary_ip": "primary_ip_id",
            "secondary_ip": "secondary_ip_id",
            "oob_ip": "oob_ip_id",
        }
        for attr, field in ip_fields.items():
            if attr not in attrs:
                continue
            ip = attrs[attr]
            if ip is None:
                continue
            # On create there's no device yet, so no IP can be assigned to it.
            if self.instance is None or ip.assigned_device_id != self.instance.pk:
                raise serializers.ValidationError(
                    {field: "Pick an IP assigned to this device."}
                )

        inst = self.instance
        # The room first: a room alone gives the device its location.
        reconcile_room(attrs, inst, self.context.get("request"))

        def changed(*fields):
            # A create sets everything; an update counts a field only when it
            # differs, so a form that sends unchanged values back does not
            # re-judge a row stored before a rule existed.
            return inst is None or any(
                f in attrs and attrs[f] != getattr(inst, f) for f in fields
            )

        eff_type = attrs.get("device_type", getattr(inst, "device_type", None))
        # A side counts only on a half-width type; a full-width one drops it.
        sided = bool(eff_type and eff_type.rack_width == "half")
        placement_changed = changed(
            "rack", "position", "face", "device_type", "mount",
            *(("rack_side",) if sided else ()),
        )
        site_changed = changed("rack", "site", "location", "cabinet")

        self._validate_cabinet(attrs)

        if changed("ear_position", "device_type"):
            # One of its type's ear positions (api.rack_mount); blank takes
            # the type's default.
            from .rack_mount import check_ear_position

            why = check_ear_position(
                eff_type, attrs.get("ear_position", getattr(inst, "ear_position", "")))
            if why:
                raise serializers.ValidationError({"ear_position": why})

        rack = attrs.get("rack", getattr(self.instance, "rack", None))
        if rack is not None and (placement_changed or site_changed):
            # Held until the request commits: a rack shrinking or moving
            # site meanwhile waits for this placement, or this one for it.
            from . import rack_units

            if placement_changed:
                # The type first, as a type change takes it (#390): one being
                # changed meanwhile is waited for and its new size read.
                rack_units.share_type(eff_type)
            rack = rack_units.lock_rack(rack)
        if site_changed:
            self._validate_site(attrs, rack)
        self._validate_station(attrs)
        if inst is not None and _changes(inst, attrs, "site"):
            from .io_systems import check_device_site
            from .visible_ips import named

            check_device_site(inst, attrs["site"], lambda row, slug, fallback: named(
                row, self.context, slug, fallback))
        if rack is not None and changed("rack", "device_type", "cooling_method"):
            # The rack's cooling takes the device (#434). Judged when the
            # placement, the type or the device's own method changes, so a
            # rack made stricter later keeps its devices editable.
            from .cooling import placement_error

            message = placement_error(
                rack, eff_type, attrs.get("cooling_method", getattr(inst, "cooling_method", "")),
            )
            if message:
                field = (
                    "rack_id" if changed("rack")
                    else "device_type_id" if changed("device_type")
                    else "cooling_method"
                )
                raise serializers.ValidationError({field: message})
        if rack is not None and inst is not None and changed("rack"):
            # What the device carries comes into the rack with it (#469):
            # its modules, and the blades in its bays with no rack of their
            # own, judged as their own placement would be.
            from .cooling import contents_error

            message = contents_error(rack, inst)
            if message:
                raise serializers.ValidationError({"rack_id": message})
        if rack is None and inst is not None and changed("rack", "device_type", "cooling_method"):
            # A blade with no rack of its own is judged by its chassis' rack
            # (#469), with its modules, when it is re-typed or re-marked there.
            from .cooling import chassis_rack, installed_error

            parent_rack = chassis_rack(inst)
            if parent_rack is not None:
                probe = Device(
                    pk=inst.pk, device_type=eff_type,
                    cooling_method=attrs.get("cooling_method", inst.cooling_method),
                )
                probe._state.adding = False
                message = installed_error(parent_rack, probe)
                if message:
                    field = (
                        "device_type_id" if changed("device_type")
                        else "cooling_method" if changed("cooling_method")
                        else "rack_id"
                    )
                    raise serializers.ValidationError({field: message})
        position = attrs.get("position", getattr(self.instance, "position", None))
        face = attrs.get("face", getattr(self.instance, "face", ""))
        dt = attrs.get("device_type", getattr(self.instance, "device_type", None))
        width = (dt.rack_width if dt else "") or "full"
        side = attrs.get("rack_side", getattr(self.instance, "rack_side", ""))
        if width != "half":
            # Full-width devices never carry a side - keep stale values out.
            side = ""
            attrs["rack_side"] = ""

        # ── Zero-U side mounting (vertical PDU strips) ───────────────────
        mount = attrs.get("mount", getattr(self.instance, "mount", ""))
        if mount:
            if rack is None:
                raise serializers.ValidationError(
                    {"mount": "Side mounting needs a rack to bolt to."}
                )
            if dt is not None and dt.u_height > 0:
                raise serializers.ValidationError(
                    {"mount": "Only 0U device types side-mount - this type "
                              f"is {dt.u_height}U and takes a U position."}
                )
            if position is not None:
                raise serializers.ValidationError(
                    {"position": "A side-mounted device hangs on a rail - "
                                 "it can't also occupy a U position."}
                )
            if side:
                raise serializers.ValidationError(
                    {"rack_side": "Half-width sides are for gear in a U - a "
                                  "side-mounted strip hangs on the rail."}
                )
            # `face` is NOT excluded: on a 0U strip it means which CHANNEL the
            # thing bolts into (a vertical PDU usually lives in the rear), and
            # the elevation draws it only on that face. Blank = visible from
            # both, which is what everything mounted before this existed is.
            span = attrs.get(
                "mount_span_u", getattr(self.instance, "mount_span_u", None)
            )
            if span is not None and span > rack.u_height:
                raise serializers.ValidationError(
                    {"mount_span_u": f"Longer than the rack ({rack.u_height}U)."}
                )
        else:
            # No mount → the mount extras must not linger.
            if attrs.get("mount_offset_mm") or attrs.get("mount_span_u"):
                raise serializers.ValidationError(
                    {"mount": "Set a mount side before offset/span."}
                )

        self._validate_mount_pathway(attrs, rack, mount, face, changed)

        if rack is None or position is None or not placement_changed:
            return attrs
        if width == "half" and not side:
            raise serializers.ValidationError(
                {"rack_side": "This device type is half-width - pick which "
                              "half of the U it sits in (left or right)."}
            )
        from .rack_units import full_depth
        from .rack_units import height as unit_height

        height = unit_height(dt)
        top = rack.starting_unit + rack.u_height - 1
        if position < rack.starting_unit or position + height - 1 > top:
            raise serializers.ValidationError(
                {"position": f"Device doesn't fit at U{position} in a "
                             f"{rack.u_height}U rack."}
            )
        my_units = set(range(position, position + height))
        my_full = full_depth(dt)
        others = rack.devices.select_related("device_type").exclude(
            pk=getattr(self.instance, "pk", None)
        )
        for d in others:
            if d.position is None:
                continue
            # Same face conflicts, and so does a device with no face set. On
            # opposite faces two devices share a U only when neither is full
            # depth (#375).
            d_full = full_depth(d.device_type)
            across = bool(face and d.face and d.face != face)
            if across and not (my_full or d_full):
                continue
            # Two half-width devices coexist in the same U on opposite sides.
            d_width = (d.device_type.rack_width if d.device_type else "") or "full"
            if (width == "half" and d_width == "half"
                    and side and d.rack_side and d.rack_side != side):
                continue
            if my_units & set(range(d.position, d.position + unit_height(d.device_type))):
                if not across:
                    msg = f"Overlaps {d.name} at U{d.position}."
                elif d_full:
                    msg = f"Overlaps {d.name} at U{d.position}, which is full depth."
                else:
                    msg = (f"Overlaps {d.name} at U{d.position} on the {d.face}; "
                           "this device is full depth.")
                raise serializers.ValidationError({"position": msg})
        return attrs

    def _validate_site(self, attrs, rack) -> None:
        """A racked device is at its rack's site, and a device's location is
        in its site (#377). A device with no site takes its rack's."""
        inst = self.instance
        site = attrs.get("site", getattr(inst, "site", None))
        if rack is not None:
            if site is None:
                site = attrs["site"] = rack.site
            elif site.pk != rack.site_id:
                field = "site_id" if "site" in attrs and "rack" not in attrs else "rack_id"
                raise serializers.ValidationError(
                    {field: "Pick a rack in the device's site."})
        location = attrs.get("location", getattr(inst, "location", None))
        if location is not None and site is not None and location.site_id != site.pk:
            field = "site_id" if "site" in attrs and "location" not in attrs else "location_id"
            raise serializers.ValidationError(
                {field: "Pick a location within the device's site."})

    def validate_image_ports(self, value):
        from .face_ports import validate_image_ports_doc

        return validate_image_ports_doc(value)

    def validate_model_ports(self, value):
        from .model_ports import validate_model_ports_doc

        return validate_model_ports_doc(value)

    def validate_local_context_data(self, value):
        return _local_context_data(value)

    def _validate_mount_pathway(self, attrs, rack, mount, face, changed) -> None:
        """A side-mounted device's 0U channel (api.rack_pathways): one of its
        rack's channels, on its rail's side and, with a face, at that face.
        One left behind - the device moved to another rack, or no longer
        side-mounts - is cleared rather than refused."""
        inst = self.instance
        key = attrs.pop("mount_pathway_key", None)
        if key is not None and "mount_pathway" not in attrs:
            attrs["mount_pathway"] = self._pin_channel(key, rack, mount)
        given = "mount_pathway" in attrs
        pw = attrs.get("mount_pathway") if given else (
            inst.mount_pathway if inst is not None and inst.mount_pathway_id else None)
        if pw is None:
            return
        if not mount or rack is None or pw.rack_id != rack.pk:
            if given:
                raise serializers.ValidationError({"mount_pathway_id": (
                    "Not a 0U channel of this device's rack." if mount and rack is not None
                    else "Side-mount the device first.")})
            attrs["mount_pathway"] = None
            return
        if not (given or changed("mount", "face")):
            return
        from .rack_pathways import resolve_rack

        item = next((i for i in resolve_rack(rack) if i["id"] == str(pw.pk)), None)
        if item is None or item["kind"] != "channel":
            raise serializers.ValidationError(
                {"mount_pathway_id": "Not a 0U channel of this rack."})
        if item["side"] and f"side_{item['side']}" != mount:
            raise serializers.ValidationError({"mount_pathway_id": (
                f"That channel is on the {item['side']}; mount the device on that rail.")})
        if face and item["face"] and item["face"] != face:
            raise serializers.ValidationError({"mount_pathway_id": (
                f"That channel is at the {item['face']}; the device faces {face}.")})

    @staticmethod
    def _pin_channel(key: str, rack, mount):
        """The row of ``rack``'s 0U channel ``key``, pinned when it is
        inherited; None for a blank key."""
        from .rack_pathways import pin, resolve_rack

        key = key.strip()
        if not key:
            return None
        if rack is None or not mount:
            raise serializers.ValidationError(
                {"mount_pathway_key": "Side-mount the device first."})
        item = next((i for i in resolve_rack(rack) if i["key"] == key and not i["orphan"]), None)
        if item is None or item["kind"] != "channel":
            raise serializers.ValidationError(
                {"mount_pathway_key": "Not a 0U channel of this rack."})
        return pin(rack, key, tenant=rack.tenant)

    def _validate_station(self, attrs) -> None:
        """A module of a PLC station (#570): in one slot of it, unique there,
        at the station controller's site. Leaving the station clears the
        slot; joining without one takes the next free slot. The controller
        stays in its station, and moves site only on its own."""
        from . import stations
        from .visible_ips import may_name, named

        inst = self.instance

        def call(st):
            return named(st, self.context, "station", "the station")

        def get(f):
            return attrs.get(f, getattr(inst, f, None))

        if "station" not in attrs and "station_slot" not in attrs and not _changes(
                inst, attrs, "site"):
            return
        station = get("station")
        if inst is not None and inst.station_id and (
                station is None or station.pk != inst.station_id):
            old = inst.station
            if old.controller_id == inst.pk:
                raise serializers.ValidationError({"station_id": (
                    f"{inst.name} is the controller of {call(old)}: give the station "
                    "another controller first.")})
        if station is None:
            if get("station_slot") is not None:
                if "station_slot" in attrs and "station" not in attrs:
                    raise serializers.ValidationError(
                        {"station_slot": "A slot needs a station."})
            attrs["station_slot"] = None
            return
        slot = get("station_slot")
        joining = inst is None or inst.station_id != station.pk
        if joining and not may_name(station, self.context, "station"):
            raise serializers.ValidationError({"station_id": (
                f'Invalid pk "{station.pk}" - object does not exist.')})
        if slot is None or (joining and "station_slot" not in attrs):
            slot = attrs["station_slot"] = stations.next_slot(
                station, exclude=getattr(inst, "pk", None))
        if slot < station.first_slot:
            raise serializers.ValidationError(
                {"station_slot": f"{call(station)}'s slots start at {station.first_slot}."})
        if slot > stations.MAX_SLOT:
            raise serializers.ValidationError(
                {"station_slot": f"At most {stations.MAX_SLOT}."})
        clash = station.members.filter(station_slot=slot).exclude(
            pk=getattr(inst, "pk", None)).first()
        if clash is not None:
            raise serializers.ValidationError({"station_slot": (
                f"Slot {slot} is taken by "
                f"{named(clash, self.context, 'device', 'another device')}; the next free one is "
                f"{stations.next_slot(station)}.")})
        controller = station.controller
        site = get("site")
        if controller is not None and inst is not None and controller.pk == inst.pk:
            others = station.members.exclude(pk=inst.pk)
            site_id = site.pk if site else None
            if others.exclude(site_id=site_id).exists():
                raise serializers.ValidationError({"site_id": (
                    f"{inst.name} is the controller of {call(station)} and its modules "
                    "stay at their site: move them with it, or take them out first.")})
            return
        # The station's site is its controller's, or where it was when its
        # controller was deleted.
        home = controller.site if controller is not None else station.site
        if controller is None and home is None:
            return
        if (site.pk if site else None) != (home.pk if home else None):
            if site is None and home is not None and "site" not in attrs:
                attrs["site"] = home
            else:
                where = home.name if home else "no site"
                field = "site_id" if "site" in attrs and "station" not in attrs \
                    else "station_id"
                raise serializers.ValidationError({field: (
                    f"{call(station)[:1].upper()}{call(station)[1:]} is at {where}; "
                    "its modules must be too.")})

    def _validate_cabinet(self, attrs) -> None:
        """A device in a DIN-rail cabinet (#277): never in a rack as well, at
        the cabinet's site, and on one of its rails at an offset where its
        type's width fits. A rail names its cabinet; leaving or changing the
        cabinet takes the device off its rail; a rail without an offset takes
        the first gap the device fits in."""
        from . import din

        inst = self.instance

        def get(f):
            return attrs.get(f, getattr(inst, f, None))

        if attrs.get("din_rail") is not None and "cabinet" not in attrs:
            attrs["cabinet"] = attrs["din_rail"].cabinet
        if "cabinet" in attrs and "din_rail" not in attrs and inst is not None \
                and inst.din_rail_id and attrs["cabinet"] != inst.cabinet:
            attrs["din_rail"] = None
        if "din_rail" in attrs and "din_offset_mm" not in attrs and (
                attrs["din_rail"] is None or inst is None
                or attrs["din_rail"].pk != inst.din_rail_id):
            attrs["din_offset_mm"] = None
        cabinet, rail, offset = get("cabinet"), get("din_rail"), get("din_offset_mm")
        if cabinet is None and rail is None and offset is None:
            return
        if cabinet is not None and get("rack") is not None:
            raise serializers.ValidationError(
                {"cabinet_id": "A device sits in a rack or a cabinet, not both."})
        if rail is not None and (cabinet is None or rail.cabinet_id != cabinet.pk):
            raise serializers.ValidationError(
                {"din_rail_id": "Pick a rail in the device's cabinet."})
        if offset is not None and rail is None:
            raise serializers.ValidationError({"din_offset_mm": "An offset needs a rail."})
        if cabinet is not None:
            site = get("site")
            if site is None:
                attrs["site"] = cabinet.site
            elif site.pk != cabinet.site_id:
                field = "site_id" if "site" in attrs else "cabinet_id"
                raise serializers.ValidationError(
                    {field: f"{cabinet.name} is at {cabinet.site.name}; the device must be too."})
            if "cabinet" in attrs and get("location") is None \
                    and cabinet.location_id is not None:
                attrs["location"] = cabinet.location
        # Placed again only when a value it depends on changes, so devices
        # stored overlapping before the rule still save from their form (#389).
        moved = _changes(inst, attrs, "cabinet", "din_rail", "din_offset_mm", "device_type")
        if rail is not None and moved:
            attrs["din_offset_mm"] = din.place(
                rail, get("device_type"), offset, exclude=getattr(inst, "pk", None))

    def get_interface_count(self, obj) -> int:
        # Served from a list annotation when present (avoids a COUNT per row);
        # falls back to a query on the detail path. Never a bare 0 - a raw API
        # consumer paginating the list would otherwise read wrong values.
        v = getattr(obj, "interface_count_annotated", None)
        return v if v is not None else obj.interfaces.count()

    def get_install_count(self, obj) -> int:
        """Installed software rows (#436), for the Software tab. Served from
        the viewset's annotation; a query only where the row came without it."""
        v = getattr(obj, "install_count_annotated", None)
        return v if v is not None else obj.installed_software.count()

    @extend_schema_field(OpenApiTypes.OBJECT)
    def get_device_profiles(self, obj) -> list:
        return _device_profiles(self, obj)

    def get_ip_count(self, obj) -> int:
        # The list renders this, so it can't be skipped; served from a queryset
        # annotation when present (DeviceViewSet), else a direct count.
        # Every address the device uses (api/ip_usage.py), as its IPs tab.
        annotated = getattr(obj, "ip_count_annotated", None)
        if annotated is not None:
            return annotated
        from .ip_usage import address_total

        return address_total("device", obj)

    # The @detail_only per-tab counts are only for the device detail page;
    # the list doesn't render them, so it skips their queries (no N+1).

    @detail_only(0)
    def get_hardware_count(self, obj) -> int:
        # Everything on the Hardware tab: bays, modules, inventory, antennas.
        # Front and rear ports have tabs of their own (#345).
        return (
            obj.device_bays.count() + obj.module_bays.count()
            + obj.modules.count() + obj.inventory_items.count()
            + obj.antennas.count()
        )

    @detail_only(0)
    def get_front_port_count(self, obj) -> int:
        return obj.front_ports.count()

    @detail_only(0)
    def get_rear_port_count(self, obj) -> int:
        return obj.rear_ports.count()

    @detail_only(0)
    def get_console_count(self, obj) -> int:
        return obj.console_ports.count() + obj.console_server_ports.count()

    @detail_only(0)
    def get_power_count(self, obj) -> int:
        return obj.power_ports.count() + obj.power_outlets.count()

    @detail_only(0)
    def get_cooling_count(self, obj) -> int:
        return obj.cooling_intakes.count() + obj.cooling_outflows.count()

    @detail_only(False)
    def get_has_ups(self, obj) -> bool:
        """Whether its type is a UPS or a battery cabinet (api.ups)."""
        return bool(obj.device_type_id and obj.device_type.ups)

    @detail_only(0)
    def get_service_count(self, obj) -> int:
        return obj.services.count()

    @detail_only(0)
    def get_routing_count(self, obj) -> int:
        """The Routing tab's count: static routes, protocol instances and
        sessions, the VTEP. The routing app owns the rows; this reads the
        reverse relations it hangs on Device."""
        return (
            obj.static_routes.count() + obj.bgpinstances.count()
            + sum(i.sessions.count() for i in obj.bgpinstances.all())
            + obj.ospfinstances.count() + obj.isisinstances.count()
            + obj.eigrpinstances.count()
            + (1 if hasattr(obj, "vtep") else 0)
        )

    @detail_only(0)
    def get_image_count(self, obj) -> int:
        # ImageAttachment is a real GenericFK (content_type + object_id) with
        # no reverse accessor on Device.
        from django.contrib.contenttypes.models import ContentType

        return ImageAttachment.objects.filter(
            content_type=ContentType.objects.get_for_model(Device),
            object_id=obj.pk,
        ).count()

    @detail_only(0)
    def get_certificate_count(self, obj) -> int:
        # Everything on the "Certificates & keys" tab: certificate
        # assignments plus the device's SSH host keys. ``monitoring`` imports
        # ``api``, never the reverse, so the import stays local.
        from monitoring.models import CertificateAssignment

        return (
            CertificateAssignment.objects.filter(
                object_type="api.device", object_id=str(obj.id)
            ).count()
            + obj.ssh_host_keys.count()
        )

    @detail_only(0)
    def get_contact_count(self, obj) -> int:
        # Same label-keyed lookup as SiteSerializer.get_contact_count.
        return ContactAssignment.objects.filter(
            object_type="api.device", object_id=str(obj.id)
        ).count()

    @detail_only(0)
    def get_document_count(self, obj) -> int:
        # Own rows only; the documents inherited from the device type are
        # listed read-only under their own heading on the tab.
        return Document.objects.filter(
            object_type="api.device", object_id=obj.id
        ).count()

    # The VM this device runs as (a virtual router), when the caller may
    # view it. Detail only: a list would pay a lookup per row.
    backing_vm = serializers.SerializerMethodField()

    @extend_schema_field(OpenApiTypes.OBJECT)
    @detail_only(None)
    def get_backing_vm(self, obj):
        # Joined on the detail read (_device_rows counts=True); a query
        # otherwise.
        try:
            vm = obj.backing_vm
        except VirtualMachine.DoesNotExist:
            return None
        from .visible_ips import visible_children

        if not visible_children([vm], self.context, "virtualmachine", "tenant"):
            return None
        return {"id": str(vm.id), "name": vm.name, "intended": vm.intended}

    class Meta:
        model = Device
        list_serializer_class = _DeviceListSerializer
        fields = ["id", "numid", "name", "device_type", "device_type_id", "site", "site_id",
                  "role", "role_id", "platform", "platform_id",
                  "effective_platform",
                  "rack", "rack_id", "position", "face", "rack_side",
                  "mount", "mount_offset_mm", "mount_span_u", "mount_pathway",
                  "mount_pathway_id", "mount_pathway_key", "ear_position", "rack_mount",
                  "u_height", "rack_width",
                  "cabinet", "cabinet_id", "din_rail", "din_rail_id", "din_offset_mm",
                  "location", "location_id", "room", "room_id", "cluster", "cluster_id",
                  "virtual_chassis", "virtual_chassis_id",
                  "vc_position", "vc_priority", "vc_renamed_interfaces",
                  "station", "station_id", "station_slot",
                  "image_ports",
                  "config_template", "config_template_id", "local_context_data",
                  "status", "status_id",  "serial_number", "asset_tag",
                  "software_version", "software_target", "software_version_seen_at",
                  "software_version_source",
                  "warranty_end", "expected_on", "arrival", "order_ref",
                  "coverage", "lifecycle_next", "vulnerabilities",
                  "vulnerability_summary", "os_updated_on", "locate",
                  "description", "comments", "airflow", "effective_airflow",
                  "cooling_method", "effective_cooling_method",
                  "width_mm", "height_mm", "depth_mm",
                  "effective_width_mm", "effective_height_mm", "effective_depth_mm",
                  "port_labels", "topology_card", "topology_photo_size",
                  "topology_port_name", "icon",
                  "model_3d", "model_3d_fit", "model_3d_up", "model_3d_front",
                  "model_3d_effective", "model_ports", "model_3d_far", "model_3d_scan",
                  "floor_pose",
                  "latitude", "longitude",
                  "fov_direction", "fov_deg", "fov_distance_m", "fov_ptz",
                  "primary_ip", "primary_ip_id",
                  "secondary_ip", "secondary_ip_id",
                  "oob_ip", "oob_ip_id",
                  "tags", "tag_ids", "custom_fields", "prtg_sync", "prtg_plan", "prtg_host",
                  "interface_count", "ip_count",
                  "hardware_count", "console_count", "power_count", "cooling_count",
                  "has_ups",
                  "front_port_count", "rear_port_count",
                  "service_count", "routing_count", "image_count", "certificate_count",
                  "contact_count", "document_count", "install_count", "device_profiles",
                  "backing_vm", "scan_exempt",
                  "permissions", "created_at", "updated_at"]
        # scan_exempt: set through /api/discovery/exempt/ (#451).
        read_only_fields = ["id", "numid", "u_height", "rack_width", "scan_exempt",
                            "model_3d", "model_3d_effective", "model_3d_far",
                            "model_3d_scan", "software_version_seen_at", "software_version_source",
                            "created_at", "updated_at"]


# ─── Cabling: terminations, ports, cables ──────────────────────────────────
# A CableTermination points at exactly one of the kinds in
# CableTermination.POINT_FIELDS (interfaces, patch-panel ports, console
# ports, device power ports/outlets, or a site power feed). These helpers
# give a uniform read shape + the "what cable is this port on" lookup (a port
# is cabled at most once, so it's a single cable).

def _point_kind(t) -> str:
    for field in CableTermination.POINT_FIELDS:
        if getattr(t, f"{field}_id") is not None:
            return field
    return ""


def _kind_label(kind: str, article: bool = False) -> str:
    """``power_outlet`` → "Power outlet" ("A power outlet" with ``article``)."""
    words = kind.replace("_", " ")
    if article:
        words = ("an " if words[0] in "aeiou" else "a ") + words
    return words[0].upper() + words[1:]


def _point_of(t):
    return t.point


def _termination_repr(t) -> dict:
    p = _point_of(t)
    # A power feed hangs off a panel, not a device - surface the panel under
    # the same "device" key so the cable UI renders one consistent shape.
    if isinstance(p, CircuitTermination):
        # A circuit end belongs to a circuit, not a device: show the circuit
        # as the "device" and the side (A/Z) as the port.
        return {
            "kind": _point_kind(t),
            "id": str(p.id),
            "name": f"Side {p.term_side}",
            "device": {"id": str(p.circuit_id), "name": p.circuit.cid},
        }
    if isinstance(p, PowerFeed):
        parent = {"id": str(p.power_panel_id), "name": p.power_panel.name}
    else:
        parent = {"id": str(p.device_id), "name": p.device.name}
    return {
        "kind": _point_kind(t),
        "id": str(p.id),
        "name": p.name,
        "device": parent,
    }


class CableMiniSerializer(NumIdModelSerializer):
    status = StatusMiniSerializer(read_only=True)

    class Meta:
        model = Cable
        fields = ["id", "label", "type", "color", "status"]


_CHOICE_LABELS: dict = {}


def _choice_label(obj, field: str):
    """``obj.get_<field>_display()`` without Django rebuilding the whole choices
    dict on every call (216 interface types, once per row of a list)."""
    key = (type(obj), field)
    labels = _CHOICE_LABELS.get(key)
    if labels is None:
        f = type(obj)._meta.get_field(field)
        labels = _CHOICE_LABELS[key] = {k: str(v) for k, v in f.flatchoices}
    value = getattr(obj, field)
    return labels.get(value, value)


class ChoiceLabelField(serializers.CharField):
    """A model field's choice label, read-only - ``get_<field>_display()``
    as :func:`_choice_label` reads it. A ``source="get_<field>_display"``
    field paid DRF's per-row ``inspect.signature`` of the bound method plus
    Django's rebuild of the choices on every row of a list (#447)."""

    def __init__(self, field: str, **kwargs):
        self.choice_field = field
        kwargs["read_only"] = True
        super().__init__(source="*", **kwargs)

    def to_representation(self, instance):
        return _choice_label(instance, self.choice_field)


def _point_cable(point, context=None):
    # ≤1 due to the per-port unique rule. Read the prefetch directly: .first()
    # clones and re-slices the queryset on every row of a component list.
    t = next(iter(listed(point, "terminations")), None)
    if t is None:
        return None
    if context is None:
        return CableMiniSerializer(t.cable).data
    # One serializer per request: building a ModelSerializer's fields per
    # cabled row was most of a large component list's time.
    ser = context.get("_cable_mini_serializer")
    if ser is None:
        ser = context["_cable_mini_serializer"] = CableMiniSerializer()
    return ser.to_representation(t.cable)


def _point_far_end(point, context=None):
    """The far end of ``point``'s cable, named only when the caller may view
    its device (#473). The visible device ids are read once per request and
    kept in the serializer context."""
    term = next(iter(listed(point, "terminations")), None)
    request = (context or {}).get("request")
    user = getattr(request, "user", None)
    if user is None:
        return far_end(term)
    if "_peer_visible_devices" not in context:
        from api.views import _get_active_tenant

        context["_peer_visible_devices"] = visible_device_ids(
            user, _get_active_tenant(request)
        )
    return scoped_far_end(term, context["_peer_visible_devices"])


def _point_reservation(point):
    r = next(iter(listed(point, "reservations")), None)  # ≤1 (per-port unique rule)
    if r is None:
        return None
    return {
        "id": str(r.id),
        "claimed_by": people_now().username(r.claimed_by) or "",
        "note": r.note,
        "created_at": r.created_at.isoformat(),
    }


class InterfaceSerializer(TableSerializerMixin, StatusSerializerMixin, CustomFieldsSerializerMixin, TaggableSerializerMixin, NumIdModelSerializer):
    cf_model = "interface"

    def update(self, instance, validated_data):
        obj = super().update(instance, validated_data)
        # A port marked connected can't also be held for later - the mark
        # says a cable is already in it, which fulfils the hold.
        if validated_data.get("mark_connected"):
            release_reservations_for(type(obj), [obj.pk])
        return obj

    device = DeviceMiniSerializer(read_only=True)
    # The installed module that created this interface; null for the
    # device's own (#333). Set by module install only.
    module_id = serializers.UUIDField(read_only=True, allow_null=True)
    vlan = VLANMiniSerializer(read_only=True)
    tagged_vlans = ListedManySerializer(child=VLANMiniSerializer(), read_only=True)
    vrf = VRFMiniSerializer(read_only=True)
    mode_display = ChoiceLabelField("mode")
    mac_addresses = serializers.SerializerMethodField()
    tags = TagSerializer(many=True, read_only=True)
    cable = serializers.SerializerMethodField()

    @extend_schema_field(OpenApiTypes.OBJECT)
    def get_transceiver(self, obj):
        try:
            item = obj.transceiver
        except InventoryItem.DoesNotExist:
            return None
        if item is None or not _transceiver_visible(self, item):
            return None
        return {"id": str(item.pk), "name": item.name, "part_id": item.part_id,
                "serial_number": item.serial_number, "standard": item.standard}

    @extend_schema_field(serializers.ListField())
    def get_mac_addresses(self, obj):
        primary = (obj.mac_address or "").lower()
        return [
            {"id": str(m.id), "mac_address": m.mac_address,
             "is_primary": m.mac_address == primary}
            for m in listed(obj, "mac_addresses")
        ]
    cable_count = serializers.SerializerMethodField()
    # The transceiver recorded in the port (InventoryItem.interface), for a
    # reader who may view it; else null.
    transceiver = serializers.SerializerMethodField()
    parent = serializers.SerializerMethodField()
    child_count = serializers.SerializerMethodField()
    lag = serializers.SerializerMethodField()
    bridge = serializers.SerializerMethodField()
    lag_member_count = serializers.SerializerMethodField()
    lag_protocol_display = ChoiceLabelField("lag_protocol")
    lag_mode_display = ChoiceLabelField("lag_mode")
    lag_hash_policy_display = ChoiceLabelField("lag_hash_policy")
    # Lenient (CharField, not the model's ChoiceField) so legacy/custom values
    # round-trip; the UI offers the standard dropdown via dcim_choices.
    type = serializers.CharField(required=False, allow_blank=True)
    type_display = serializers.SerializerMethodField()

    device_id = TenantScopedPrimaryKeyRelatedField(
        source="device", queryset=Device.objects.all(), write_only=True,
    )
    vlan_id = TenantScopedPrimaryKeyRelatedField(
        source="vlan", queryset=VLAN.objects.all(),
        write_only=True, required=False, allow_null=True,
    )
    tagged_vlan_ids = TenantScopedPrimaryKeyRelatedField(
        source="tagged_vlans", queryset=VLAN.objects.all(),
        write_only=True, required=False, many=True,
    )
    vrf_id = TenantScopedPrimaryKeyRelatedField(
        source="vrf", queryset=VRF.objects.all(),
        write_only=True, required=False, allow_null=True,
    )
    parent_id = TenantScopedPrimaryKeyRelatedField(
        source="parent", queryset=Interface.objects.all(),
        write_only=True, required=False, allow_null=True,
    )
    lag_id = TenantScopedPrimaryKeyRelatedField(
        source="lag", queryset=Interface.objects.all(),
        write_only=True, required=False, allow_null=True,
    )
    bridge_id = TenantScopedPrimaryKeyRelatedField(
        source="bridge", queryset=Interface.objects.all(),
        write_only=True, required=False, allow_null=True,
    )
    tag_ids = TenantScopedPrimaryKeyRelatedField(
        source="tags", queryset=Tag.objects.all(),
        write_only=True, required=False, many=True,
    )
    # The keychain by id and name only - the key never passes through here.
    macsec_keychain = serializers.SerializerMethodField()
    macsec_keychain_id = TenantScopedPrimaryKeyRelatedField(
        source="macsec_keychain", queryset=RoutingKeychain.objects.all(),
        write_only=True, required=False, allow_null=True,
    )
    macsec_cipher_display = ChoiceLabelField("macsec_cipher")

    @extend_schema_field(OpenApiTypes.OBJECT)
    def get_macsec_keychain(self, obj):
        k = obj.macsec_keychain
        if k is None:
            return None
        return {"id": str(k.id), "name": k.name, "algorithm": k.algorithm}

    ip_addresses = serializers.SerializerMethodField()
    tunnel_terminations = serializers.SerializerMethodField()

    @staticmethod
    def _mini(rel):
        # The owning device rides along so a relation on another stack member
        # can be labelled "member-2: ae1" rather than a bare name.
        if rel is None:
            return None
        return {
            "id": str(rel.id),
            "name": rel.name,
            "device": {"id": str(rel.device_id), "name": rel.device.name},
        }

    @extend_schema_field(OpenApiTypes.OBJECT)
    def get_cable(self, obj):
        return _point_cable(obj, self.context)

    # What the cable reaches: the far end's device and port, for the port
    # labels a faceplate can print ("far-end device"), the same names the
    # cable row shows.
    link_peer = serializers.SerializerMethodField()

    @extend_schema_field(OpenApiTypes.OBJECT)
    def get_link_peer(self, obj):
        return _point_far_end(obj, self.context)

    reservation = serializers.SerializerMethodField()

    @extend_schema_field(OpenApiTypes.OBJECT)
    def get_reservation(self, obj):
        return _point_reservation(obj)

    def get_cable_count(self, obj) -> int:
        return len(listed(obj, "terminations"))

    @extend_schema_field(OpenApiTypes.OBJECT)
    def get_parent(self, obj):
        return self._mini(obj.parent)

    @extend_schema_field(OpenApiTypes.OBJECT)
    def get_lag(self, obj):
        # The bundle's protocol rides along so a member's page can say
        # "Member of Po1 · LACP active" without a second request.
        d = self._mini(obj.lag)
        if d:
            d["lag_protocol"] = obj.lag.lag_protocol
            d["lacp_mode"] = obj.lag.lacp_mode
            d["lag_mode"] = obj.lag.lag_mode
            d["lag_hash_policy"] = obj.lag.lag_hash_policy
        return d

    @extend_schema_field(OpenApiTypes.OBJECT)
    def get_bridge(self, obj):
        return self._mini(obj.bridge)

    def get_child_count(self, obj) -> int:
        # Prefetched via `children` on the viewset querysets - no N+1.
        return len(listed(obj, "children"))

    def get_lag_member_count(self, obj) -> int:
        return len(listed(obj, "lag_members"))

    def get_type_display(self, obj) -> str:
        return _choice_label(obj, "type")

    @extend_schema_field(serializers.ListField())
    def get_ip_addresses(self, obj):
        # Only the addresses the caller may view in the device's tenant; the
        # viewset querysets prefetch them per page - no N+1.
        from .visible_ips import assigned_ips

        return [
            {"id": str(ip.id), "ip_address": ip.ip_address}
            for ip in assigned_ips(
                obj, self.context, "assigned_interface", obj.device.tenant_id
            )
        ]

    @extend_schema_field(serializers.ListField())
    def get_tunnel_terminations(self, obj):
        # Tunnel ends this interface terminates - the frontend's "in a tunnel"
        # indicator. Prefetched via `tunnel_terminations__tunnel` on the
        # viewset querysets - no N+1. Defensive tenant filter: a termination's
        # tunnel must live in the interface's own tenant (cross-tenant links
        # are rejected on write, but never trust stored relations).
        return [
            {"id": str(t.id), "role": t.role,
             "role_display": t.get_role_display(),
             "tunnel": {"id": str(t.tunnel_id), "name": t.tunnel.name}}
            for t in listed(obj, "tunnel_terminations")
            if t.tunnel.tenant_id == obj.device.tenant_id
        ]

    def to_internal_value(self, data):
        # "static" is how a bond without negotiation is often called; it is
        # stored as the blank protocol, the one spelling filters and
        # templates use.
        if hasattr(data, "get") and str(data.get("lag_protocol", "")).lower() == "static":
            data = data.copy()
            data["lag_protocol"] = ""
        return super().to_internal_value(data)

    def validate(self, attrs):
        attrs = super().validate(attrs)
        self._reject_nested_relation_inputs()
        device = attrs.get("device", getattr(self.instance, "device", None))
        self_pk = getattr(self.instance, "pk", None)

        # Re-homing an interface is only a "move to member" inside one stack
        # (#148): cables, IPs and MAC objects follow the row, so anything wider
        # would silently rewire another chassis.
        if (
            self.instance is not None
            and "device" in attrs
            and attrs["device"].id != self.instance.device_id
        ):
            old_vc = self.instance.device.virtual_chassis_id
            if not old_vc or attrs["device"].virtual_chassis_id != old_vc:
                raise serializers.ValidationError(
                    {"device_id": "An interface can only move between members of "
                                  "the same virtual chassis."}
                )

        # A seated transceiver needs a pluggable port on its own device.
        seated = self.instance is not None and InventoryItem.objects.filter(
            interface_id=self.instance.pk).exists()
        if seated and attrs.get("type", self.instance.type) not in PLUGGABLE_INTERFACE_TYPES:
            raise serializers.ValidationError(
                {"type": "This port holds a transceiver: remove it first, or keep a "
                         "pluggable type."})
        if seated and "device" in attrs and attrs["device"].id != self.instance.device_id:
            raise serializers.ValidationError(
                {"device_id": "This port holds a transceiver: remove it first."})

        # All three self-relations must point at an interface on the same device
        # - or on another member of the same virtual chassis, where the
        # aggregate lives on the master and member ports across the stack join
        # it (#145) - and never at the interface itself.
        vc_id = getattr(device, "virtual_chassis_id", None)
        for field in ("parent", "lag", "bridge"):
            rel = attrs.get(field, getattr(self.instance, field, None))
            if rel is None:
                continue
            if device is not None and rel.device_id != device.id and not (
                vc_id and rel.device.virtual_chassis_id == vc_id
            ):
                raise serializers.ValidationError(
                    {f"{field}_id": f"{field.capitalize()} must be an interface "
                                    "on the same device or virtual chassis."}
                )
            if self_pk is not None and rel.pk == self_pk:
                raise serializers.ValidationError(
                    {f"{field}_id": f"An interface can't be its own {field}."}
                )

        # `parent` additionally must not form a cycle (sub-interface chains).
        parent = attrs.get("parent", getattr(self.instance, "parent", None))
        if parent is not None and self_pk is not None:
            node, seen = parent, set()
            while node is not None and node.pk not in seen:
                if node.pk == self_pk:
                    raise serializers.ValidationError(
                        {"parent_id": "An interface can't be its own ancestor."}
                    )
                seen.add(node.pk)
                node = node.parent

        # Bundles: the aggregate is an interface of type "lag"; members point
        # at it. Only a membership being SET is checked against the target's
        # type, so a legacy member (aggregate typed as physical media) still
        # saves on an unrelated edit - re-picking the LAG is what asks for the
        # fix.
        eff_type = attrs.get("type", getattr(self.instance, "type", "") or "")
        lag_rel = attrs.get("lag", getattr(self.instance, "lag", None))
        if attrs.get("lag") is not None and attrs["lag"].type != "lag":
            raise serializers.ValidationError(
                {"lag_id": "LAG must be an interface of type LAG (Link "
                           "Aggregation Group). Set that interface's type first."}
            )
        if eff_type == "lag" and lag_rel is not None:
            raise serializers.ValidationError(
                {"lag_id": "An aggregate can't be a member of another LAG."}
            )
        if (
            self.instance is not None
            and self.instance.type == "lag"
            and eff_type != "lag"
            and self.instance.lag_members.exists()
        ):
            raise serializers.ValidationError(
                {"type": "This interface has LAG members. Remove them before "
                         "changing its type."}
            )
        if eff_type != "lag":
            for f in ("lag_protocol", "lacp_mode", "lacp_rate", "lag_min_links",
                      "lag_mode", "lag_hash_policy", "lag_miimon"):
                if attrs.get(f):
                    raise serializers.ValidationError(
                        {f: "Only an interface of type LAG has bundle settings."}
                    )
        if attrs.get("lag_min_links") == 0:
            raise serializers.ValidationError(
                {"lag_min_links": "Min links must be at least 1."}
            )
        protocol = attrs.get(
            "lag_protocol", getattr(self.instance, "lag_protocol", "") or ""
        )
        mode = attrs.get("lag_mode", getattr(self.instance, "lag_mode", "") or "")
        if mode == "802.3ad":
            # 802.3ad is LACP: set it rather than refuse.
            protocol = attrs["lag_protocol"] = "lacp"
        elif mode and protocol == "lacp":
            raise serializers.ValidationError(
                {"lag_mode": "LACP runs in 802.3ad mode. Pick 802.3ad, or clear "
                             "the protocol for a static bond."}
            )
        if protocol != "lacp":
            attrs["lacp_mode"] = ""
            attrs["lacp_rate"] = ""
        # Uplink is Automatic (neither), Always (is_uplink) or Never
        # (never_uplink) - never both (#284).
        if attrs.get("is_uplink", getattr(self.instance, "is_uplink", False)) and attrs.get(
            "never_uplink", getattr(self.instance, "never_uplink", False)
        ):
            raise serializers.ValidationError(
                {"never_uplink": "A port can't be both always and never an uplink."}
            )
        # MACsec: the cipher, keychain and replay window only mean something
        # while it is on. Setting one on a port with MACsec off is refused;
        # turning it off clears them (Interface.save does the same).
        if not attrs.get(
            "macsec_enabled", getattr(self.instance, "macsec_enabled", False)
        ):
            for f, key in (("macsec_cipher", "macsec_cipher"),
                           ("macsec_keychain", "macsec_keychain_id"),
                           ("macsec_replay_window", "macsec_replay_window")):
                if attrs.get(f) not in (None, ""):
                    raise serializers.ValidationError(
                        {key: "Turn MACsec on to set this."}
                    )
            attrs["macsec_cipher"] = ""
            attrs["macsec_keychain"] = None
            attrs["macsec_replay_window"] = None
        return attrs

    class Meta:
        model = Interface
        fields = ["id", "device", "device_id", "module_id", "name", "label", "snmp_name", "snmp_ignore", "is_uplink",
                  "never_uplink",
                  "evpn_mh_uplink", "type",
                  "type_display",
                  "speed", "mtu",
                  "enabled", "status", "status_id", "mgmt_only", "combo_group", "mark_connected", "stack_port", "custom_fields",
                  "duplex", "poe_mode",
                  "poe_type",
                  "wwn", "mac_address", "mac_addresses", "description",
                  "mode", "mode_display", "vlan", "vlan_id",
                  "tagged_vlans", "tagged_vlan_ids", "vrf", "vrf_id",
                  "tags", "tag_ids",
                  "cable", "cable_count", "reservation", "link_peer", "hide_label", "label_color",
                  "ip_addresses", "tunnel_terminations", "transceiver",
                  "virtual", "parent", "parent_id", "child_count",
                  "lag", "lag_id", "lag_member_count", "bridge", "bridge_id",
                  "lag_protocol", "lag_protocol_display", "lacp_mode", "lacp_rate",
                  "lag_min_links", "lag_mode", "lag_mode_display", "lag_hash_policy",
                  "lag_hash_policy_display", "lag_miimon",
                  "macsec_enabled", "macsec_cipher", "macsec_cipher_display",
                  "macsec_keychain", "macsec_keychain_id", "macsec_replay_window",
                  "created_at", "updated_at"]
        read_only_fields = ["id", "tunnel_terminations", "created_at", "updated_at"]


class InterfaceMiniSerializer(NumIdModelSerializer):
    """Interface with its device - for cable endpoints + pickers that need
    to render ``device:interface``."""

    device = DeviceMiniSerializer(read_only=True)

    class Meta:
        model = Interface
        fields = ["id", "name", "device"]


class MACAddressSerializer(
    CustomFieldsSerializerMixin, TaggableSerializerMixin, NumIdModelSerializer
):
    """Read+write MAC address object. Assigned to an interface (optional) and
    carrying its own description / tags / custom fields."""

    cf_model = "macaddress"
    assigned_interface = InterfaceMiniSerializer(read_only=True)
    tags = TagSerializer(many=True, read_only=True)
    # Resolved from the OUI table, or the override when one is set (#141).
    vendor = serializers.SerializerMethodField()

    def get_vendor(self, obj) -> dict | None:
        from .oui import vendor_of_object, vendors_of_objects

        # Resolved once for the whole page, not one OUI query per row (#340).
        cache = getattr(self.root, "_vendor_cache", None)
        if cache is None:
            inst = self.root.instance
            cache = vendors_of_objects(inst) if isinstance(inst, (list, tuple)) else {}
            self.root._vendor_cache = cache
        if obj.pk in cache:
            return cache[obj.pk]
        return vendor_of_object(obj)

    # Where the network learned the MAC - the MAC page's Location (#344).
    location = serializers.SerializerMethodField()

    @extend_schema_field(OpenApiTypes.OBJECT)
    def get_location(self, obj) -> dict | None:
        from monitoring.mac_location import location_cells
        from monitoring.mac_tables import canon_mac

        request = self.context.get("request")
        user = getattr(request, "user", None)
        if user is None or not user.is_authenticated:
            # Sightings are cut to the caller's device scope: no caller, no
            # Location rather than the tenant's whole view.
            return None
        # Resolved once for the whole page, like the vendor (#340).
        cache = getattr(self.root, "_location_cache", None)
        if cache is None or obj.tenant_id not in cache:
            inst = self.root.instance
            objs = list(inst) if isinstance(inst, (list, tuple)) else [obj]
            by_tenant: dict = {}
            for o in objs:
                by_tenant.setdefault(o.tenant_id, set()).add(canon_mac(o.mac_address))
            by_tenant.setdefault(obj.tenant_id, set()).add(canon_mac(obj.mac_address))
            tenants = Tenant.objects.in_bulk(list(by_tenant))
            cache = {
                tid: location_cells(tenants[tid], macs - {None}, user)
                for tid, macs in by_tenant.items() if tid in tenants
            }
            self.root._location_cache = cache
        return (cache.get(obj.tenant_id) or {}).get(canon_mac(obj.mac_address))

    assigned_interface_id = TenantScopedPrimaryKeyRelatedField(
        source="assigned_interface", queryset=Interface.objects.all(),
        write_only=True, required=False, allow_null=True,
    )
    tag_ids = TenantScopedPrimaryKeyRelatedField(
        source="tags", queryset=Tag.objects.all(),
        write_only=True, required=False, many=True,
    )

    class Meta:
        model = MACAddress
        fields = ["id", "numid", "mac_address", "assigned_interface",
                  "assigned_interface_id", "description", "vendor_override",
                  "vendor", "location", "tags", "tag_ids", "custom_fields",
                  "created_at", "updated_at"]
        read_only_fields = ["id", "numid", "vendor", "location", "created_at", "updated_at"]


class MACAddressMiniSerializer(serializers.ModelSerializer):
    """The MAC objects an interface bears, with which one is its primary."""

    is_primary = serializers.SerializerMethodField()
    vendor = serializers.SerializerMethodField()

    def get_is_primary(self, obj) -> bool:
        iface = obj.assigned_interface
        return bool(iface and obj.mac_address == (iface.mac_address or "").lower())

    def get_vendor(self, obj) -> str | None:
        from .oui import vendor_of_object

        hit = vendor_of_object(obj)
        return hit["name"] if hit else None

    class Meta:
        model = MACAddress
        fields = ["id", "mac_address", "is_primary", "vendor"]


class RearPortMiniSerializer(NumIdModelSerializer):
    device = DeviceMiniSerializer(read_only=True)

    class Meta:
        model = RearPort
        fields = ["id", "name", "device", "positions"]


def _refuse_unmapping(fronts, positions) -> None:
    """A rear port (or template) can't shrink below the highest position a
    front port still maps onto (#334) - the strands would point nowhere."""
    used = max(
        ((f.rear_port_position or 1) + (f.positions or 1) - 1 for f in fronts),
        default=0,
    )
    if (positions or 1) < used:
        raise serializers.ValidationError(
            {"positions": f"Front ports use positions up to {used}. "
             "Remap or remove them first."}
        )


def check_front_port_mapping(device, rear_port, start, positions, pk=None) -> None:
    """A front port maps onto a rear port of its OWN device, and its range
    [start … start+positions−1] must fit and not overlap a sibling (#334).
    Shared by the serializer and each row of a ranged create."""
    from django.core.exceptions import ValidationError as DjangoError

    if rear_port is not None and device is not None and rear_port.device_id != device.id:
        raise serializers.ValidationError(
            {"rear_port_id": "Pick a rear port on the same device."}
        )
    inst = FrontPort(
        rear_port=rear_port, rear_port_position=start, positions=positions,
    )
    if pk is not None:
        inst.pk = pk
    try:
        inst.clean()
    except DjangoError as e:
        raise serializers.ValidationError(e.message_dict)


def check_front_port_template_mapping(rear_template, start, positions, pk=None) -> None:
    """Template twin of :func:`check_front_port_mapping`: the range must fit
    the rear-port template and not overlap a sibling template unless the rear
    is a splitter. Templates become real ports, so they follow the same rule."""
    if rear_template is None:
        return
    lo = start or 1
    hi = lo + (positions or 1) - 1
    if lo < 1:
        raise serializers.ValidationError(
            {"rear_port_position": "Start position must be ≥ 1."}
        )
    if hi > rear_template.positions:
        raise serializers.ValidationError(
            {"positions": f"Positions {lo}–{hi} exceed the rear port's "
             f"{rear_template.positions} positions."}
        )
    if rear_template.is_splitter:
        return
    # Device-type and module-type rear port templates both name their front
    # port templates ``front_port_templates``.
    siblings = rear_template.front_port_templates.all()
    if pk is not None:
        siblings = siblings.exclude(pk=pk)
    for sib in siblings:
        slo = sib.rear_port_position or 1
        shi = slo + (sib.positions or 1) - 1
        if lo <= shi and slo <= hi:
            raise serializers.ValidationError(
                {"rear_port_position": f"Positions {lo}–{hi} overlap "
                 f"{sib.name} (positions {slo}–{shi})."}
            )


class RearPortSerializer(CustomFieldsSerializerMixin, TaggableSerializerMixin, NumIdModelSerializer):
    def update(self, instance, validated_data):
        obj = super().update(instance, validated_data)
        # A port marked connected can't also be held for later - the mark
        # says a cable is already in it, which fulfils the hold.
        if validated_data.get("mark_connected"):
            release_reservations_for(type(obj), [obj.pk])
        return obj

    device = DeviceMiniSerializer(read_only=True)
    # The installed module (a patch-panel insert) that created this port;
    # null for the device's own (#544). Set by module install only.
    module_id = serializers.UUIDField(read_only=True, allow_null=True)
    tags = TagSerializer(many=True, read_only=True)
    cable = serializers.SerializerMethodField()
    reservation = serializers.SerializerMethodField()
    front_port_count = serializers.SerializerMethodField()

    @extend_schema_field(OpenApiTypes.OBJECT)
    def get_reservation(self, obj):
        return _point_reservation(obj)

    device_id = TenantScopedPrimaryKeyRelatedField(
        source="device", queryset=Device.objects.all(), write_only=True,
    )
    tag_ids = TenantScopedPrimaryKeyRelatedField(
        source="tags", queryset=Tag.objects.all(),
        write_only=True, required=False, many=True,
    )

    @extend_schema_field(OpenApiTypes.OBJECT)
    def get_cable(self, obj):
        return _point_cable(obj, self.context)

    def get_front_port_count(self, obj) -> int:
        return obj.front_ports.count()

    def validate(self, attrs):
        attrs = super().validate(attrs)
        splitter = attrs.get(
            "is_splitter",
            self.instance.is_splitter if self.instance else False,
        )
        positions = attrs.get(
            "positions", self.instance.positions if self.instance else 1
        )
        if splitter and (positions or 1) != 1:
            raise serializers.ValidationError(
                {"positions": "A splitter has exactly 1 input position - "
                 "its front ports are the outputs."}
            )
        # Clearing the flag would strand overlapping front ports that the
        # normal one-front-port-per-position rule forbids.
        if (
            self.instance
            and self.instance.is_splitter
            and not splitter
            and self.instance.front_ports.count() > 1
        ):
            raise serializers.ValidationError(
                {"is_splitter": "Remove the extra front ports first - a "
                 "non-splitter rear port allows one front port per position."}
            )
        if self.instance is not None and "positions" in attrs:
            _refuse_unmapping(self.instance.front_ports.all(), positions)
        return attrs

    cf_model = "rearport"

    class Meta:
        model = RearPort
        fields = ["id", "device", "device_id", "module_id", "name", "label", "positions",
                  "is_splitter", "type", "mark_connected", "description",
                  "tags", "tag_ids", "cable", "reservation",
                  "front_port_count", "custom_fields",
                  "created_at", "updated_at"]
        read_only_fields = ["id", "created_at", "updated_at"]


class FrontPortSerializer(CustomFieldsSerializerMixin, TaggableSerializerMixin, NumIdModelSerializer):
    def update(self, instance, validated_data):
        obj = super().update(instance, validated_data)
        # A port marked connected can't also be held for later - the mark
        # says a cable is already in it, which fulfils the hold.
        if validated_data.get("mark_connected"):
            release_reservations_for(type(obj), [obj.pk])
        return obj

    device = DeviceMiniSerializer(read_only=True)
    rear_port = RearPortMiniSerializer(read_only=True)
    tags = TagSerializer(many=True, read_only=True)
    cable = serializers.SerializerMethodField()
    reservation = serializers.SerializerMethodField()

    @extend_schema_field(OpenApiTypes.OBJECT)
    def get_reservation(self, obj):
        return _point_reservation(obj)

    device_id = TenantScopedPrimaryKeyRelatedField(
        source="device", queryset=Device.objects.all(), write_only=True,
    )
    rear_port_id = TenantScopedPrimaryKeyRelatedField(
        source="rear_port", queryset=RearPort.objects.all(), write_only=True,
    )
    tag_ids = TenantScopedPrimaryKeyRelatedField(
        source="tags", queryset=Tag.objects.all(),
        write_only=True, required=False, many=True,
    )

    @extend_schema_field(OpenApiTypes.OBJECT)
    def get_cable(self, obj):
        return _point_cable(obj, self.context)

    def validate(self, attrs):
        attrs = super().validate(attrs)
        # Run the model's range/overlap check (DRF doesn't call clean()).

        def val(field, default=None):
            if field in attrs:
                return attrs[field]
            return getattr(self.instance, field, default) if self.instance else default

        check_front_port_mapping(
            val("device"), val("rear_port"),
            val("rear_port_position", 1), val("positions", 1),
            pk=self.instance.pk if self.instance is not None else None,
        )
        return attrs

    cf_model = "frontport"

    class Meta:
        model = FrontPort
        fields = ["id", "device", "device_id", "module_id", "name", "label", "rear_port",
                  "rear_port_id", "rear_port_position", "positions", "type",
                  "mark_connected",
                  "description", "tags", "tag_ids", "cable", "reservation",
                  "custom_fields",
                  "created_at", "updated_at"]
        read_only_fields = ["id", "created_at", "updated_at"]


class _DevicePortSerializer(CustomFieldsSerializerMixin, TaggableSerializerMixin, NumIdModelSerializer):
    """Shared shape for console/power components - device mini + cable lookup
    + lenient `type` (free-form values round-trip; the UI offers the standard
    dropdown via /api/dcim/choices/)."""

    device = DeviceMiniSerializer(read_only=True)
    tags = TagSerializer(many=True, read_only=True)
    cable = serializers.SerializerMethodField()
    type = serializers.CharField(required=False, allow_blank=True)
    type_display = serializers.SerializerMethodField()

    device_id = TenantScopedPrimaryKeyRelatedField(
        source="device", queryset=Device.objects.all(), write_only=True,
    )
    tag_ids = TenantScopedPrimaryKeyRelatedField(
        source="tags", queryset=Tag.objects.all(),
        write_only=True, required=False, many=True,
    )

    reservation = serializers.SerializerMethodField()

    @extend_schema_field(OpenApiTypes.OBJECT)
    def get_cable(self, obj):
        return _point_cable(obj, self.context)

    @extend_schema_field(OpenApiTypes.OBJECT)
    def get_reservation(self, obj):
        return _point_reservation(obj)

    def get_type_display(self, obj) -> str:
        return _choice_label(obj, "type") if obj.type else ""


class ConsolePortSerializer(_DevicePortSerializer):
    cf_model = "consoleport"

    class Meta:
        model = ConsolePort
        fields = ["id", "device", "device_id", "name", "type", "type_display",
                  "speed", "description", "tags", "tag_ids", "cable", "reservation",
                  "custom_fields",
                  "created_at", "updated_at"]
        read_only_fields = ["id", "created_at", "updated_at"]


class AuxPortSerializer(_DevicePortSerializer):
    cf_model = "auxport"

    class Meta:
        model = AuxPort
        fields = ["id", "device", "device_id", "name", "type", "type_display",
                  "description", "tags", "tag_ids", "cable", "reservation",
                  "custom_fields",
                  "created_at", "updated_at"]
        read_only_fields = ["id", "created_at", "updated_at"]


class ConsoleServerPortSerializer(_DevicePortSerializer):
    cf_model = "consoleserverport"

    class Meta:
        model = ConsoleServerPort
        fields = ["id", "device", "device_id", "name", "type", "type_display",
                  "speed", "description", "tags", "tag_ids", "cable", "reservation",
                  "custom_fields",
                  "created_at", "updated_at"]
        read_only_fields = ["id", "created_at", "updated_at"]


class PowerPortSerializer(_DevicePortSerializer):
    # The installed module (a PSU) that owns this inlet; null for the
    # device's own. Set by module install only.
    module_id = serializers.UUIDField(read_only=True, allow_null=True)
    outlet_count = serializers.SerializerMethodField()

    def get_outlet_count(self, obj) -> int:
        return obj.outlets.count()

    cf_model = "powerport"

    class Meta:
        model = PowerPort
        fields = ["id", "device", "device_id", "module_id", "name", "type", "type_display",
                  "maximum_draw", "allocated_draw", "description",
                  "outlet_count", "tags", "tag_ids", "cable", "reservation",
                  "custom_fields",
                  "created_at", "updated_at"]
        read_only_fields = ["id", "created_at", "updated_at"]


class PowerPortMiniSerializer(NumIdModelSerializer):
    class Meta:
        model = PowerPort
        fields = ["id", "name"]


class PowerOutletSerializer(_DevicePortSerializer):
    power_port = PowerPortMiniSerializer(read_only=True)
    power_port_id = TenantScopedPrimaryKeyRelatedField(
        source="power_port", queryset=PowerPort.objects.all(),
        write_only=True, required=False, allow_null=True,
    )

    cf_model = "poweroutlet"

    class Meta:
        model = PowerOutlet
        fields = ["id", "device", "device_id", "name", "type", "type_display",
                  "power_port", "power_port_id", "feed_leg", "description",
                  "tags", "tag_ids", "cable", "reservation", "custom_fields",
                  "created_at", "updated_at"]
        read_only_fields = ["id", "created_at", "updated_at"]


class ModuleTypeMiniSerializer(NumIdModelSerializer):
    class Meta:
        model = ModuleType
        fields = ["id", "name", "part_number"]


# ─── Device-type component templates ────────────────────────────────────────
# Same lenient-`type` treatment as the concrete components. All are scoped by
# ?device_type= and materialise onto new devices of the type.

class _ComponentTemplateSerializer(serializers.ModelSerializer):
    type = serializers.CharField(required=False, allow_blank=True)
    device_type_id = TenantScopedPrimaryKeyRelatedField(
        source="device_type", queryset=DeviceType.objects.all(), write_only=True,
    )

    class Meta:
        fields = ["id", "device_type_id", "name", "type", "description",
                  "created_at", "updated_at"]
        read_only_fields = ["id", "created_at", "updated_at"]

    def get_fields(self):
        # Bays, inventory items, antennas and cooling templates have no
        # `type` column; accepting one would reach Model.objects.create() and
        # 500 (#513), and reading it would raise AttributeError.
        fields = super().get_fields()
        model = getattr(self.Meta, "model", None)
        if model is not None and "type" in fields:
            try:
                model._meta.get_field("type")
            except FieldDoesNotExist:
                fields.pop("type")
        return fields


class InterfaceTemplateSerializer(_ComponentTemplateSerializer):
    class Meta(_ComponentTemplateSerializer.Meta):
        model = InterfaceTemplate
        fields = _ComponentTemplateSerializer.Meta.fields + ["enabled", "mgmt_only", "combo_group", "stack_port", "poe_mode", "poe_type",]


class ConsolePortTemplateSerializer(_ComponentTemplateSerializer):
    class Meta(_ComponentTemplateSerializer.Meta):
        model = ConsolePortTemplate


class AuxPortTemplateSerializer(_ComponentTemplateSerializer):
    class Meta(_ComponentTemplateSerializer.Meta):
        model = AuxPortTemplate


class AntennaSerializer(CustomFieldsSerializerMixin, TaggableSerializerMixin,
                        serializers.ModelSerializer):
    """A device's radiating elements (#111). Not a port: nothing to cable,
    so no cable/reservation fields - the coax terminates on an RF aux port."""

    json_texts = ("bands",)

    cf_model = "antenna"
    device = serializers.SerializerMethodField()
    device_id = TenantScopedPrimaryKeyRelatedField(
        source="device", queryset=Device.objects.all(), write_only=True,
    )
    tags = TagSerializer(many=True, read_only=True)
    tag_ids = TenantScopedPrimaryKeyRelatedField(
        source="tags", queryset=Tag.objects.all(),
        write_only=True, required=False, many=True,
    )

    @extend_schema_field(OpenApiTypes.OBJECT)
    def get_device(self, obj):
        return {"id": str(obj.device_id), "name": obj.device.name}

    class Meta:
        model = Antenna
        fields = ["id", "device", "device_id", "name", "antenna_type",
                  "gain_dbi", "bands", "polarization", "connector",
                  "direct_mount", "description", "tags", "tag_ids",
                  "custom_fields", "created_at", "updated_at"]
        read_only_fields = ["id", "created_at", "updated_at"]


class AntennaTemplateSerializer(_ComponentTemplateSerializer):
    json_texts = ("bands",)

    # The base declares a `type` CharField for the port templates; an antenna
    # template has `antenna_type` instead. None removes the inherited field.
    type = None

    class Meta(_ComponentTemplateSerializer.Meta):
        model = AntennaTemplate
        fields = [
            f for f in _ComponentTemplateSerializer.Meta.fields if f != "type"
        ] + [
            "antenna_type", "gain_dbi", "bands", "polarization",
            "connector", "direct_mount",
        ]


class DeviceBayTemplateSerializer(_ComponentTemplateSerializer):
    class Meta(_ComponentTemplateSerializer.Meta):
        model = DeviceBayTemplate


class InventoryItemTemplateSerializer(_ComponentTemplateSerializer):
    manufacturer = ManufacturerMiniSerializer(read_only=True)
    manufacturer_id = TenantScopedPrimaryKeyRelatedField(
        source="manufacturer", queryset=Manufacturer.objects.all(),
        write_only=True, required=False, allow_null=True,
    )
    part_id = serializers.CharField(required=False, allow_blank=True)

    class Meta(_ComponentTemplateSerializer.Meta):
        model = InventoryItemTemplate
        fields = _ComponentTemplateSerializer.Meta.fields + [
            "manufacturer", "manufacturer_id", "part_id",
            "kind", "media", "capacity_bytes", "speed",
        ]


class ModuleBayTemplateSerializer(_ComponentTemplateSerializer):
    label = serializers.CharField(required=False, allow_blank=True, max_length=64)
    position = serializers.CharField(required=False, allow_blank=True)
    group = serializers.CharField(required=False, allow_blank=True, max_length=64)
    default_module_type = ModuleTypeMiniSerializer(read_only=True)
    default_module_type_id = TenantScopedPrimaryKeyRelatedField(
        source="default_module_type", queryset=ModuleType.objects.all(),
        write_only=True, required=False, allow_null=True,
    )
    suggested_modules = serializers.JSONField(required=False)

    def validate_suggested_modules(self, value):
        from .module_suggestions import clean

        try:
            return clean(value)
        except ValueError as exc:
            raise serializers.ValidationError(str(exc)) from exc

    class Meta(_ComponentTemplateSerializer.Meta):
        model = ModuleBayTemplate
        fields = _ComponentTemplateSerializer.Meta.fields + [
            "label", "position", "group", "default_module_type", "default_module_type_id",
            "suggested_modules",
        ]


# ─── Modules (pluggable line cards) ──────────────────────────────────────────

class StaleTopologyViewError(APIException):
    """A save based on a copy of the view that is no longer the latest."""

    status_code = 409
    default_detail = "This view was saved by someone else since you opened it."
    default_code = "stale_view"


_UUID_TEXT = r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}"
_UUID_RE = re.compile(rf"^{_UUID_TEXT}$")
_DEVICE_PAIR_RE = re.compile(rf"^({_UUID_TEXT})\|({_UUID_TEXT})$")


class TopologyViewSerializer(NumIdModelSerializer):
    state = serializers.JSONField(required=False)
    #: The ``updated_at`` of the copy these edits started from. When given,
    #: a save over a view somebody saved since is refused with 409 instead of
    #: silently dropping their work.
    base_updated_at = serializers.DateTimeField(
        write_only=True, required=False, allow_null=True
    )

    # The map's cards are sized differently in each view style, so a view
    # keeps one arrangement per style. Each is bounded like the single map
    # this grew out of.
    POSITION_STYLES = ("stencil", "hierarchy", "flat", "diagram", "routing")

    # ── Diagram-tab keys ─────────────────────────────────────────────────
    # Only these (added in 0.17) are checked in depth; the older keys keep
    # the lenient checks views have always been saved under.

    #: A zone or band colour: a #rrggbb hex (the UI offers six quick swatches
    #: and Danbyte's colour presets).
    REGION_COLOR_RE = re.compile(r"^#[0-9a-f]{6}$")
    REGION_KINDS = ("zone", "band")
    #: A band is a row (``h``) or a side band (``v``).
    BAND_ORIENTS = ("h", "v")
    BAND_RULE_BY = ("role", "device_type")
    MAX_BAND_RULE_IDS = 100
    #: A row of several layers: a sub-row per layer, or one mixed row.
    BAND_LAYOUTS = ("stack", "row")
    # How a band lines up its cards across its width; absent = Auto.
    BAND_ALIGNS = ("left", "center", "right")
    # A band's cards per row: 1 up to this (a view holds at most 200 zones'
    # worth of cards on a line); absent is Auto.
    MAX_BAND_PER_ROW = 200
    DIAGRAM_MODES = ("simple", "detailed")
    DIAGRAM_FACES = ("card", "photo")
    #: Where cables meet a photo: on its ports, or spread along its edge.
    PHOTO_ANCHORS = ("ports", "edge")
    LINE_TYPES = ("straight", "elbow", "bendy", "cyclical")
    LINK_LABELS = ("subnet", "ip", "port")
    #: The field the map prints a port by (#541).
    PORT_NAMES = ("name", "label", "description")
    #: Per-link overrides, keyed by the sorted device pair.
    MAX_LINKS = 20_000
    #: Per-card overrides (face, anchor, line), keyed by device id.
    MAX_NODE_OVERRIDES = 10_000
    MAX_NOTES = 500
    MAX_NOTE_TEXT = 200
    NOTE_KINDS = ("text", "icon")
    NOTE_ICONS = ("cloud", "globe", "building")
    NOTE_SIZES = ("s", "m", "l")
    #: A coordinate further out than this is a bug, not a layout.
    MAX_COORD = 10_000_000

    #: Nodes one arrangement or one hidden group may hold. The real bound is
    #: MAX_STATE_BYTES; this only keeps a single list sane. It used to be
    #: 5,000, which a large map passed on its own (the save failed with "max
    #: 5000").
    MAX_NODES = 50_000
    #: A saved view, serialised. Big enough for every style's arrangement of
    #: a very large map, small enough that loading a view stays instant.
    MAX_STATE_BYTES = 8 * 1024 * 1024
    #: The groups the map's eye toggles hide by (topology/hidden.ts);
    #: ``edges`` holds single lines hidden from their right-click menu.
    HIDDEN_GROUPS = ("sites", "locations", "roles", "kinds", "devices", "edges")

    def _ids(self, value, label):
        if not isinstance(value, list) or len(value) > self.MAX_NODES:
            raise serializers.ValidationError(
                f"{label} must be a list of at most {self.MAX_NODES} names"
            )
        if any(not isinstance(x, str) for x in value):
            raise serializers.ValidationError(f"{label} must be a list of names")

    def validate_state(self, v):
        import json

        if not isinstance(v, dict):
            raise serializers.ValidationError("state must be an object")
        size = len(json.dumps(v, separators=(",", ":")))
        if size > self.MAX_STATE_BYTES:
            raise serializers.ValidationError(
                f"This view is {size // (1024 * 1024)} MB; a saved view can be "
                f"at most {self.MAX_STATE_BYTES // (1024 * 1024)} MB. Re-layout "
                f"a style you do not use to drop its arrangement."
            )
        pos = v.get("positions", {})
        if not isinstance(pos, dict) or len(pos) > self.MAX_NODES:
            raise serializers.ValidationError(
                f"positions must be an object (at most {self.MAX_NODES} nodes)"
            )
        by_style = v.get("positions_by_style", {})
        if not isinstance(by_style, dict):
            raise serializers.ValidationError(
                "positions_by_style must be an object"
            )
        for style, entry in by_style.items():
            if style not in self.POSITION_STYLES:
                raise serializers.ValidationError(
                    f"positions_by_style: unknown view style '{style}'"
                )
            if not isinstance(entry, dict) or len(entry) > self.MAX_NODES:
                raise serializers.ValidationError(
                    f"positions_by_style.{style} must be an object "
                    f"(at most {self.MAX_NODES} nodes)"
                )
        # Labelled backdrop boxes, per style like the arrangements. Bounded so
        # a view can never become a payload nobody can load.
        zones = v.get("zones_by_style", {})
        if not isinstance(zones, dict):
            raise serializers.ValidationError("zones_by_style must be an object")
        for style, entry in zones.items():
            if style not in self.POSITION_STYLES:
                raise serializers.ValidationError(
                    f"zones_by_style: unknown view style '{style}'"
                )
            if not isinstance(entry, list) or len(entry) > 200:
                raise serializers.ValidationError(
                    f"zones_by_style.{style} must be a list (≤200 zones)"
                )
        # What the author took off this map: since 0.16.0 an object of groups
        # (sites, roles, link families, single cards); before, a flat list of
        # node ids. The server only accepted the list, so every view saved
        # with the grouped form was refused as "hidden must be a list".
        hidden = v.get("hidden", [])
        if isinstance(hidden, dict):
            unknown = sorted(set(hidden) - set(self.HIDDEN_GROUPS))
            if unknown:
                raise serializers.ValidationError(
                    f"hidden: unknown group(s) {', '.join(unknown)}"
                )
            for group, names in hidden.items():
                self._ids(names, f"hidden.{group}")
        else:
            self._ids(hidden, "hidden")
        # The Diagram tab's keys.
        if "diagram" in zones:
            self._diagram_regions(zones["diagram"])
        filters = v.get("filters")
        if isinstance(filters, dict) and "diagram" in filters:
            self._diagram_display(filters["diagram"])
        # What the map prints a port by (#541): absent is the port's name.
        if isinstance(filters, dict):
            self._choice(
                filters.get("portName"), self.PORT_NAMES, "filters.portName"
            )
        if "links" in v:
            self._link_overrides(v["links"])
        if "nodes" in v:
            self._node_overrides(v["nodes"])
        if "notes" in v:
            self._notes(v["notes"])
        # Virtual chassis stacks and a band's cable sides.
        from .topology_view_extras import validate_view_extras

        validate_view_extras(v)
        return v

    @staticmethod
    def _choice(value, allowed, label):
        """``value`` is absent (None) or one of ``allowed``."""
        if value is not None and value not in allowed:
            raise serializers.ValidationError(
                f"{label} must be one of {', '.join(allowed)}"
            )

    def _coord(self, value, label):
        if (
            isinstance(value, bool)
            or not isinstance(value, (int, float))
            or not math.isfinite(value)
            or abs(value) > self.MAX_COORD
        ):
            raise serializers.ValidationError(f"{label} must be a number")

    def _diagram_regions(self, regions):
        """Zones and bands on the Diagram tab. The list itself is bounded by
        the per-style check above."""
        for i, region in enumerate(regions):
            where = f"zones_by_style.diagram[{i}]"
            if not isinstance(region, dict):
                raise serializers.ValidationError(f"{where} must be an object")
            self._choice(region.get("kind"), self.REGION_KINDS, f"{where}.kind")
            self._choice(
                region.get("orient"), self.BAND_ORIENTS, f"{where}.orient"
            )
            self._choice(
                region.get("layout"), self.BAND_LAYOUTS, f"{where}.layout"
            )
            # A #rrggbb color, or neutral. Anything else a string can hold
            # saves as neutral rather than refusing the whole view.
            color = region.get("color")
            if color not in (None, ""):
                if not isinstance(color, str):
                    raise serializers.ValidationError(
                        f"{where}.color must be a #rrggbb color or null"
                    )
                color = color.lower()
                region["color"] = color if self.REGION_COLOR_RE.match(color) else None
            # Cards per row: a count, or absent (None) for Auto.
            per_row = region.get("per_row")
            if per_row is not None and (
                isinstance(per_row, bool)
                or not isinstance(per_row, int)
                or not 1 <= per_row <= self.MAX_BAND_PER_ROW
            ):
                raise serializers.ValidationError(
                    f"{where}.per_row must be a whole number from 1 to "
                    f"{self.MAX_BAND_PER_ROW}, or absent for Auto"
                )
            # Card alignment: left, center or right, or absent for Auto.
            align = region.get("align")
            if align is not None and (
                not isinstance(align, str) or align not in self.BAND_ALIGNS
            ):
                raise serializers.ValidationError(
                    f"{where}.align must be one of {', '.join(self.BAND_ALIGNS)}, "
                    "or absent for Auto"
                )
            # The line its cards' cables take: a line type, or absent.
            self._choice(region.get("line"), self.LINE_TYPES, f"{where}.line")
            rule = region.get("rule")
            if rule is None:
                continue
            if not isinstance(rule, dict):
                raise serializers.ValidationError(f"{where}.rule must be an object")
            if rule.get("by") not in self.BAND_RULE_BY:
                raise serializers.ValidationError(
                    f"{where}.rule.by must be one of {', '.join(self.BAND_RULE_BY)}"
                )
            ids = rule.get("ids")
            if (
                not isinstance(ids, list)
                or len(ids) > self.MAX_BAND_RULE_IDS
                or not all(isinstance(x, str) and _UUID_RE.match(x) for x in ids)
            ):
                raise serializers.ValidationError(
                    f"{where}.rule.ids must be a list of at most "
                    f"{self.MAX_BAND_RULE_IDS} ids"
                )
            # A band's layers, in the order its sub-rows stack: each once.
            rule["ids"] = list(dict.fromkeys(ids))

    def _diagram_display(self, display):
        """``filters.diagram``: the Diagram tab's display settings."""
        from core.deployment import validate_topology_card_list

        if not isinstance(display, dict):
            raise serializers.ValidationError("filters.diagram must be an object")
        self._choice(display.get("mode"), self.DIAGRAM_MODES, "filters.diagram.mode")
        self._choice(display.get("face"), self.DIAGRAM_FACES, "filters.diagram.face")
        self._choice(display.get("line"), self.LINE_TYPES, "filters.diagram.line")
        self._choice(
            display.get("photo_anchor"), self.PHOTO_ANCHORS,
            "filters.diagram.photo_anchor",
        )
        if "labels" in display:
            labels = display["labels"]
            if not isinstance(labels, list) or not all(
                x in self.LINK_LABELS for x in labels
            ):
                raise serializers.ValidationError(
                    "filters.diagram.labels must be a list of "
                    f"{', '.join(self.LINK_LABELS)}"
                )
            display["labels"] = list(dict.fromkeys(labels))
        # The view's own card lines: absent (or null) inherits, [] = name only.
        if display.get("fields") is not None:
            try:
                display["fields"] = validate_topology_card_list(display["fields"])
            except serializers.ValidationError as exc:
                raise serializers.ValidationError(
                    f"filters.diagram.fields: {' '.join(map(str, exc.detail))}"
                ) from None

    def _link_overrides(self, links):
        if not isinstance(links, dict) or len(links) > self.MAX_LINKS:
            raise serializers.ValidationError(
                f"links must be an object (at most {self.MAX_LINKS:,} links)"
            )
        for key, override in links.items():
            m = _DEVICE_PAIR_RE.match(key)
            if not m or m.group(1) >= m.group(2):
                raise serializers.ValidationError(
                    f"links: '{key[:100]}' is not a sorted "
                    "'<device id>|<device id>' pair"
                )
            if not isinstance(override, dict):
                raise serializers.ValidationError(f"links.{key} must be an object")
            self._choice(override.get("line"), self.LINE_TYPES, f"links.{key}.line")
            flip = override.get("flip")
            if flip is not None and (type(flip) is not int or flip not in (1, -1)):
                raise serializers.ValidationError(
                    f"links.{key}.flip must be 1 or -1"
                )

    def _node_overrides(self, nodes):
        if not isinstance(nodes, dict) or len(nodes) > self.MAX_NODE_OVERRIDES:
            raise serializers.ValidationError(
                f"nodes must be an object (at most {self.MAX_NODE_OVERRIDES:,} "
                "devices)"
            )
        for key, override in nodes.items():
            if not _UUID_RE.match(key):
                raise serializers.ValidationError(
                    f"nodes: '{key[:100]}' is not a device id"
                )
            if not isinstance(override, dict):
                raise serializers.ValidationError(f"nodes.{key} must be an object")
            self._choice(
                override.get("face"), self.DIAGRAM_FACES, f"nodes.{key}.face"
            )
            self._choice(
                override.get("anchor"), self.PHOTO_ANCHORS, f"nodes.{key}.anchor"
            )
            self._choice(
                override.get("line"), self.LINE_TYPES, f"nodes.{key}.line"
            )

    def _notes(self, notes):
        if not isinstance(notes, list) or len(notes) > self.MAX_NOTES:
            raise serializers.ValidationError(
                f"notes must be a list (at most {self.MAX_NOTES} notes)"
            )
        seen = set()
        for i, note in enumerate(notes):
            where = f"notes[{i}]"
            if not isinstance(note, dict):
                raise serializers.ValidationError(f"{where} must be an object")
            nid = note.get("id")
            if not isinstance(nid, str) or not 0 < len(nid) <= 64 or nid in seen:
                raise serializers.ValidationError(
                    f"{where}.id must be a unique name of at most 64 characters"
                )
            seen.add(nid)
            self._coord(note.get("x"), f"{where}.x")
            self._coord(note.get("y"), f"{where}.y")
            text = note.get("text")
            if text is not None and (
                not isinstance(text, str) or len(text) > self.MAX_NOTE_TEXT
            ):
                raise serializers.ValidationError(
                    f"{where}.text must be at most {self.MAX_NOTE_TEXT} characters"
                )
            self._choice(note.get("kind"), self.NOTE_KINDS, f"{where}.kind")
            self._choice(note.get("icon"), self.NOTE_ICONS, f"{where}.icon")
            self._choice(note.get("size"), self.NOTE_SIZES, f"{where}.size")
            outline = note.get("outline")
            if outline is not None and not isinstance(outline, bool):
                raise serializers.ValidationError(
                    f"{where}.outline must be true or false"
                )

    def create(self, validated_data):
        validated_data.pop("base_updated_at", None)
        return super().create(validated_data)

    def update(self, instance, validated_data):
        base = validated_data.pop("base_updated_at", None)
        if base is None:
            return super().update(instance, validated_data)
        # Lock the row so two saves from the same copy can't both pass.
        with transaction.atomic():
            current = (
                TopologyView.objects.select_for_update()
                .filter(pk=instance.pk)
                .values_list("updated_at", flat=True)
                .first()
            )
            if current != base:
                raise StaleTopologyViewError()
            return super().update(instance, validated_data)

    class Meta:
        model = TopologyView
        fields = ["id", "numid", "name", "state", "base_updated_at",
                  "created_at", "updated_at"]
        read_only_fields = ["id", "numid", "created_at", "updated_at"]


class TopologyViewSummarySerializer(NumIdModelSerializer):
    """A saved view without its ``state`` (``?picker=1``): the views select
    needs names, and one view's state can run to megabytes."""

    class Meta:
        model = TopologyView
        fields = ["id", "numid", "name", "updated_at"]
        read_only_fields = fields


class TopologyViewListSerializer(NumIdModelSerializer):
    """A saved view as the Topology page lists it (``?summary=1``): no
    ``state``; who made it and who changed it last, from the change log
    (blank when the log has no entry); and whether it is the tenant's
    default view."""

    created_by = serializers.SerializerMethodField()
    updated_by = serializers.SerializerMethodField()
    is_default = serializers.SerializerMethodField()

    class Meta:
        model = TopologyView
        fields = [
            "id", "numid", "name", "created_at", "updated_at",
            "created_by", "updated_by", "is_default",
        ]
        read_only_fields = fields

    def get_created_by(self, obj) -> str:
        return people_now().stored(getattr(obj, "created_by_name", None))

    def get_updated_by(self, obj) -> str:
        return people_now().stored(getattr(obj, "updated_by_name", None))

    def get_is_default(self, obj) -> bool:
        return str(obj.pk) == self.context.get("default_view")


class TopologyDefaultViewSerializer(serializers.Serializer):
    """The saved view a bare ``/topology`` opens for the tenant; null = No
    view. The body of ``/api/topology-views/default/`` both ways."""

    id = serializers.UUIDField(allow_null=True)


class ModuleTypeSerializer(CopyOriginSerializerMixin, OwningSiteSerializerMixin,
                           ObjectPermsSerializerMixin,
                           CustomFieldsSerializerMixin, TaggableSerializerMixin,
                           NumIdModelSerializer):
    cf_model = "moduletype"
    # The 3D model's placement settings are render plumbing, not columns.
    list_columns_exclude = ("model_3d", "model_3d_fit", "model_3d_up", "model_3d_front",
                            "model_3d_far", "model_3d_scan", "ups")

    ups = serializers.JSONField(
        required=False, allow_null=True,
        help_text="A UPS's power or battery module, as its maker rates it.",
    )

    def validate_ups(self, value):
        from django.core.exceptions import ValidationError as DjangoValidationError

        from .ups import normalise

        try:
            return normalise(value, "module")
        except DjangoValidationError as exc:
            raise serializers.ValidationError(exc.messages) from exc

    def validate_faceplate(self, value):
        # Same document rules as device types - one validator, two owners.
        return DeviceTypeSerializer.validate_faceplate(
            DeviceTypeSerializer(), value
        )
    manufacturer = ManufacturerMiniSerializer(read_only=True)
    manufacturer_id = TenantScopedPrimaryKeyRelatedField(
        source="manufacturer", queryset=Manufacturer.objects.all(),
        write_only=True, required=False, allow_null=True,
    )
    tags = TagSerializer(many=True, read_only=True)
    tag_ids = TenantScopedPrimaryKeyRelatedField(
        source="tags", queryset=Tag.objects.all(),
        write_only=True, required=False, many=True,
    )
    interface_template_count = serializers.SerializerMethodField()
    module_count = serializers.SerializerMethodField()

    # The list annotates both counts (#444); a bare instance counts.
    def get_interface_template_count(self, obj) -> int:
        v = getattr(obj, "interface_template_count_annotated", None)
        return v if v is not None else _visible_count(self, obj, "interface_templates")

    def get_module_count(self, obj) -> int:
        v = getattr(obj, "module_count_annotated", None)
        return v if v is not None else _visible_count(self, obj, "modules")

    document_count = serializers.SerializerMethodField()

    @detail_only(0)
    def get_document_count(self, obj) -> int:
        return Document.objects.filter(
            object_type="api.moduletype", object_id=obj.id
        ).count()

    # The 3D model's download URLs (never stored paths), set through the
    # ``model/`` and ``model-far/`` actions, and its scan (api.model_anchors).
    model_3d = serializers.SerializerMethodField()
    model_3d_far = serializers.SerializerMethodField()
    model_3d_scan = serializers.SerializerMethodField()
    model_3d_generated = serializers.SerializerMethodField()

    def get_model_3d(self, obj) -> str | None:
        from .model_3d import type_url

        return type_url(obj)

    def get_model_3d_far(self, obj) -> str | None:
        from .model_3d import far_type_url

        return far_type_url(obj)

    @extend_schema_field(OpenApiTypes.OBJECT)
    @detail_only(None)
    def get_model_3d_scan(self, obj):
        from .model_anchors import report_for

        return report_for(obj)

    @extend_schema_field(OpenApiTypes.OBJECT)
    @detail_only(None)
    def get_model_3d_generated(self, obj):
        """The model Danbyte generates while the module type has none
        (#544): ``{url}`` at its own size, or null."""
        from .model_generated import module_url

        return None if obj.model_3d else {"url": module_url(obj)}

    class Meta:
        model = ModuleType
        fields = ["id", "name", "manufacturer", "manufacturer_id",
                  "part_number", "description", "faceplate", "cooling_method", "bay_width",
                  "ups",
                  "model_3d", "model_3d_fit", "model_3d_up", "model_3d_front",
                  "model_3d_far", "model_3d_scan", "model_3d_generated",
                  "custom_fields",
                  "tags", "tag_ids", "interface_template_count",
                  "module_count", "document_count", "owning_site", "owning_site_id",
                  "copied_from", "copied_at",
                  "permissions", "created_at", "updated_at"]
        read_only_fields = ["id", "model_3d", "model_3d_far", "model_3d_scan",
                            "model_3d_generated", "document_count", "created_at",
                            "updated_at"]


class ModuleInterfaceTemplateSerializer(serializers.ModelSerializer):
    type = serializers.CharField(required=False, allow_blank=True)
    module_type_id = TenantScopedPrimaryKeyRelatedField(
        source="module_type", queryset=ModuleType.objects.all(),
        write_only=True,
    )

    def validate_name(self, value):
        from .name_range import range_error

        err = range_error(value)
        if err:
            raise serializers.ValidationError(err)
        return value

    class Meta:
        model = ModuleInterfaceTemplate
        fields = ["id", "module_type_id", "name", "type", "enabled",
                  "mgmt_only", "description", "created_at", "updated_at"]
        read_only_fields = ["id", "created_at", "updated_at"]


class ModulePowerPortTemplateSerializer(serializers.ModelSerializer):
    """A module type's power inlet (a PSU's). ``{module}`` / ``{position}``
    in the name resolve at install, as on interface templates."""

    module_type_id = TenantScopedPrimaryKeyRelatedField(
        source="module_type", queryset=ModuleType.objects.all(),
        write_only=True,
    )

    def validate_name(self, value):
        from .name_range import range_error

        err = range_error(value)
        if err:
            raise serializers.ValidationError(err)
        return value

    class Meta:
        model = ModulePowerPortTemplate
        fields = ["id", "module_type_id", "name", "type", "maximum_draw",
                  "allocated_draw", "description", "created_at", "updated_at"]
        read_only_fields = ["id", "created_at", "updated_at"]


class ModuleRearPortTemplateSerializer(ModulePowerPortTemplateSerializer):
    """A module type's rear port - a patch-panel insert's trunk side
    (#544). ``{module}`` / ``{position}`` in the name resolve at install."""

    type = serializers.CharField(required=False, allow_blank=True)

    def validate(self, attrs):
        attrs = super().validate(attrs)
        splitter = attrs.get(
            "is_splitter", self.instance.is_splitter if self.instance else False
        )
        positions = attrs.get(
            "positions", self.instance.positions if self.instance else 1
        )
        if splitter and (positions or 1) != 1:
            raise serializers.ValidationError(
                {"positions": "A splitter has exactly 1 input position - "
                 "its front ports are the outputs."}
            )
        if self.instance is not None and "positions" in attrs:
            _refuse_unmapping(self.instance.front_port_templates.all(), positions)
        return attrs

    class Meta:
        model = ModuleRearPortTemplate
        fields = ["id", "module_type_id", "name", "type", "positions",
                  "is_splitter", "description", "created_at", "updated_at"]
        read_only_fields = ["id", "created_at", "updated_at"]


class ModuleFrontPortTemplateSerializer(ModulePowerPortTemplateSerializer):
    """A module type's front port, mapped onto one of the same module
    type's rear port templates (#544)."""

    type = serializers.CharField(required=False, allow_blank=True)
    rear_port_template = serializers.SerializerMethodField()
    rear_port_template_id = TenantScopedPrimaryKeyRelatedField(
        source="rear_port_template", queryset=ModuleRearPortTemplate.objects.all(),
        write_only=True,
    )

    @extend_schema_field(OpenApiTypes.OBJECT)
    def get_rear_port_template(self, obj):
        t = obj.rear_port_template
        return {"id": str(t.id), "name": t.name}

    def validate(self, attrs):
        attrs = super().validate(attrs)
        rpt = attrs.get("rear_port_template") or (
            self.instance.rear_port_template if self.instance else None
        )
        mt = attrs.get("module_type") or (
            self.instance.module_type if self.instance else None
        )
        if rpt is not None and mt is not None and rpt.module_type_id != mt.id:
            raise serializers.ValidationError(
                {"rear_port_template_id": "Pick a rear-port template on the same module type."}
            )

        def val(field, default):
            if field in attrs:
                return attrs[field]
            return getattr(self.instance, field, default) if self.instance else default

        check_front_port_template_mapping(
            rpt, val("rear_port_position", 1), val("positions", 1),
            pk=self.instance.pk if self.instance is not None else None,
        )
        return attrs

    class Meta:
        model = ModuleFrontPortTemplate
        fields = ["id", "module_type_id", "name", "type", "rear_port_template",
                  "rear_port_template_id", "rear_port_position", "positions",
                  "description", "created_at", "updated_at"]
        read_only_fields = ["id", "created_at", "updated_at"]


class InventoryItemSerializer(
    ArrivalSerializerMixin, CustomFieldsSerializerMixin, StatusSerializerMixin,
    TaggableSerializerMixin, NumIdModelSerializer,
):
    list_columns_exclude = ("arrival",)
    device = DeviceMiniSerializer(read_only=True)
    # One home (docs/dcim/stock.md): a device, or a stock site and location.
    # Giving one clears the other.
    device_id = TenantScopedPrimaryKeyRelatedField(
        source="device", queryset=Device.objects.all(), write_only=True,
        required=False, allow_null=True,
    )
    site_id = TenantScopedPrimaryKeyRelatedField(
        source="site", queryset=Site.objects.all(), write_only=True,
        required=False, allow_null=True,
    )
    location = serializers.SerializerMethodField()
    location_id = TenantScopedPrimaryKeyRelatedField(
        source="location", queryset=Location.objects.all(), write_only=True,
        required=False, allow_null=True,
    )
    module_type = ModuleTypeMiniSerializer(read_only=True)
    module_type_id = TenantScopedPrimaryKeyRelatedField(
        source="module_type", queryset=ModuleType.objects.all(), write_only=True,
        required=False, allow_null=True,
    )
    home = serializers.SerializerMethodField()
    manufacturer = ManufacturerMiniSerializer(read_only=True)
    manufacturer_id = TenantScopedPrimaryKeyRelatedField(
        source="manufacturer", queryset=Manufacturer.objects.all(),
        write_only=True, required=False, allow_null=True,
    )
    parent = serializers.SerializerMethodField()
    parent_id = TenantScopedPrimaryKeyRelatedField(
        source="parent", queryset=InventoryItem.objects.all(),
        write_only=True, required=False, allow_null=True,
    )
    tags = TagSerializer(many=True, read_only=True)
    tag_ids = TenantScopedPrimaryKeyRelatedField(
        source="tags", queryset=Tag.objects.all(),
        write_only=True, required=False, many=True,
    )
    # A transceiver's port (docs/dcim/inventory.md → Transceivers).
    interface = serializers.SerializerMethodField()
    interface_id = TenantScopedPrimaryKeyRelatedField(
        source="interface", queryset=Interface.objects.all(),
        write_only=True, required=False, allow_null=True,
    )
    accessory_type = serializers.SerializerMethodField()
    accessory_type_id = TenantScopedPrimaryKeyRelatedField(
        source="accessory_type", queryset=AccessoryType.objects.all(),
        write_only=True, required=False, allow_null=True,
    )

    @extend_schema_field(OpenApiTypes.OBJECT)
    def get_parent(self, obj):
        return (
            {"id": str(obj.parent_id), "name": obj.parent.name}
            if obj.parent_id
            else None
        )

    site = serializers.SerializerMethodField()
    pluggable = serializers.SerializerMethodField()

    @extend_schema_field(OpenApiTypes.OBJECT)
    def get_interface(self, obj):
        if not obj.interface_id:
            return None
        out = {"id": str(obj.interface_id), "name": obj.interface.name}
        # ``cabled``: the port has a cable or is marked connected - where the
        # list annotated it.
        if hasattr(obj, "_iface_cabled"):
            out["cabled"] = obj._iface_cabled
        return out

    @extend_schema_field(OpenApiTypes.OBJECT)
    def get_accessory_type(self, obj):
        if not obj.accessory_type_id:
            return None
        acc = obj.accessory_type
        return {"id": str(acc.pk), "vendor": acc.vendor, "name": acc.name}

    @extend_schema_field(OpenApiTypes.OBJECT)
    def get_site(self, obj):
        """The device's site for a part on a device, else its stock site."""
        site = obj.device.site if obj.device_id else obj.site
        return {"id": str(site.pk), "name": site.name} if site is not None else None

    @extend_schema_field(OpenApiTypes.OBJECT)
    def get_location(self, obj):
        """The stock location (a part on a device has none of its own)."""
        loc = obj.location if obj.location_id else None
        return {"id": str(loc.pk), "name": loc.name} if loc is not None else None

    @extend_schema_field(OpenApiTypes.STR)
    def get_home(self, obj) -> str:
        """``port``, ``device`` or ``stock``."""
        if obj.device_id is None:
            return "stock"
        return "port" if obj.interface_id else "device"

    @extend_schema_field(OpenApiTypes.OBJECT)
    def get_pluggable(self, obj):
        """A transceiver's part on the Pluggables page: the one set by hand,
        else the one whose ``parts`` lists its part ID (api.port_plugs) -
        the tenant's parts read once per response."""
        if obj.kind != "transceiver":
            return None
        if obj.accessory_type_id:
            acc = obj.accessory_type
        elif not obj.part_id:
            return None
        else:
            from .port_plugs import part_key, part_maps

            cache = self.context.setdefault("_part_maps", {})
            tid = obj.owner_tenant_id
            if tid not in cache:
                cache[tid] = part_maps(list(AccessoryType.objects.filter(tenant_id=tid)
                                            .only("id", "vendor", "name", "kind", "parts")))[1]
            acc = cache[tid].get(part_key(obj.part_id))
            if acc is None:
                return None
        return {"id": str(acc.pk), "vendor": acc.vendor, "name": acc.name}

    def validate(self, attrs):
        from .models import home_errors, transceiver_link_errors

        attrs = super().validate(attrs)
        inst = self.instance
        # One home: naming a device moves the item off its stock place, and
        # naming a site moves it off its device (out of its port, away from
        # its parent there).
        if attrs.get("device") is not None and "site" not in attrs:
            attrs["site"] = None
            attrs["location"] = None
        if attrs.get("site") is not None and "device" not in attrs:
            attrs["device"] = None
            attrs.setdefault("interface", None)
            attrs.setdefault("parent", None)
        if inst is None and attrs.get("device") is None and attrs.get("site") is None:
            raise serializers.ValidationError(
                {"device_id": "Pick a device, or a site to keep it in stock."})
        if {"device", "site", "location", "parent", "interface"} & attrs.keys():
            def now(f):
                return attrs[f] if f in attrs else (getattr(inst, f) if inst else None)

            probe = InventoryItem(pk=inst.pk if inst else None, device=now("device"),
                                  site=now("site"), location=now("location"),
                                  parent=now("parent"), interface=now("interface"))
            errors = home_errors(probe)
            if errors:
                raise serializers.ValidationError({f"{k}_id": v for k, v in errors.items()})
        parent = attrs.get("parent")
        device = attrs["device"] if "device" in attrs else (inst.device if inst else None)
        if parent is not None and device is not None:
            if parent.device_id != device.id:
                raise serializers.ValidationError(
                    {"parent_id": "Pick a part on the same device."}
                )
            if self.instance and parent.id == self.instance.id:
                raise serializers.ValidationError(
                    {"parent_id": "A part can't contain itself."}
                )
        # The port and the 3D part, checked on the item as it will be.
        if {"interface", "accessory_type", "kind", "device", "site"} & attrs.keys():
            probe = InventoryItem(
                pk=self.instance.pk if self.instance else None,
                device=device,
                site=attrs["site"] if "site" in attrs else (inst.site if inst else None),
                kind=attrs.get("kind", self.instance.kind if self.instance else "other"),
                interface=attrs.get("interface", self.instance.interface
                                    if self.instance else None),
                accessory_type=attrs.get("accessory_type", self.instance.accessory_type
                                         if self.instance else None),
            )
            errors = transceiver_link_errors(probe)
            if errors:
                raise serializers.ValidationError(
                    {f"{k}_id": v for k, v in errors.items()})
        return attrs

    cf_model = "inventoryitem"

    class Meta:
        model = InventoryItem
        fields = ["id", "device", "device_id", "site_id", "location", "location_id", "home",
                  "module_type", "module_type_id",
                  "parent", "parent_id", "name",
                  "manufacturer", "manufacturer_id", "part_id",
                  "serial_number", "asset_tag", "description",
                  "expected_on", "arrival", "order_ref",
                  "kind", "media", "capacity_bytes", "speed", "slot", "cores",
                  "status", "status_id",
                  "interface", "interface_id", "standard", "wavelength_nm",
                  "reach_m", "connector", "accessory_type", "accessory_type_id",
                  "pluggable", "site",
                  "tags", "tag_ids", "custom_fields",
                  "created_at", "updated_at"]
        read_only_fields = ["id", "created_at", "updated_at"]
        # The (device, name) unique-together validator would make device_id
        # required; a part in stock has none. The viewset checks the name on
        # a device (``_check``), the database the rest.
        validators: list = []


class DeviceBaySerializer(CustomFieldsSerializerMixin, TaggableSerializerMixin, NumIdModelSerializer):
    device = DeviceMiniSerializer(read_only=True)
    device_id = TenantScopedPrimaryKeyRelatedField(
        source="device", queryset=Device.objects.all(), write_only=True,
    )
    installed_device = DeviceMiniSerializer(read_only=True)
    installed_device_id = TenantScopedPrimaryKeyRelatedField(
        source="installed_device", queryset=Device.objects.all(),
        write_only=True, required=False, allow_null=True,
    )
    tags = TagSerializer(many=True, read_only=True)
    tag_ids = TenantScopedPrimaryKeyRelatedField(
        source="tags", queryset=Tag.objects.all(),
        write_only=True, required=False, many=True,
    )

    def validate(self, attrs):
        attrs = super().validate(attrs)
        child = attrs.get("installed_device")
        parent = attrs.get("device") or (
            self.instance.device if self.instance else None
        )
        if child is not None and parent is not None:
            if child.id == parent.id:
                raise serializers.ValidationError(
                    {"installed_device_id": "A device can't install into itself."}
                )
            role = child.device_type.subdevice_role if child.device_type else ""
            if role == "parent":
                raise serializers.ValidationError(
                    {"installed_device_id":
                     f"“{child.name}” is a parent chassis - only child-class "
                     "devices install into bays."}
                )
            inst = self.instance
            installing = inst is None or (
                child.pk != inst.installed_device_id or parent.pk != inst.device_id
            )
            if installing and child.rack_id is None and parent.rack_id is not None:
                # The parent's rack cools a blade with no rack of its own
                # (#469): its cooling, and its modules', must suit that rack.
                from .cooling import installed_error

                message = installed_error(parent.rack, child)
                if message:
                    raise serializers.ValidationError({"installed_device_id": message})
        return attrs

    cf_model = "devicebay"

    class Meta:
        model = DeviceBay
        fields = ["id", "device", "device_id", "name", "installed_device",
                  "installed_device_id", "description", "tags", "tag_ids",
                  "custom_fields",
                  "created_at", "updated_at"]
        read_only_fields = ["id", "created_at", "updated_at"]


class ModuleBaySerializer(CustomFieldsSerializerMixin, TaggableSerializerMixin, NumIdModelSerializer):
    device = DeviceMiniSerializer(read_only=True)
    device_id = TenantScopedPrimaryKeyRelatedField(
        source="device", queryset=Device.objects.all(), write_only=True,
    )
    tags = TagSerializer(many=True, read_only=True)
    tag_ids = TenantScopedPrimaryKeyRelatedField(
        source="tags", queryset=Tag.objects.all(),
        write_only=True, required=False, many=True,
    )
    # The installed module (if any) - enough for the bays table.
    module = serializers.SerializerMethodField()

    @extend_schema_field(OpenApiTypes.OBJECT)
    def get_module(self, obj):
        m = getattr(obj, "module", None)
        if m is None:
            return None
        return {
            "id": str(m.id),
            "module_type": {
                "id": str(m.module_type_id),
                "name": m.module_type.name,
            },
            "status": StatusMiniSerializer(m.status).data if m.status_id else None,
            "serial_number": m.serial_number,
            "installed_on": m.installed_on,
            "replace_by": m.replace_by,
        }

    # The wide module in another bay that fills this one too (api.bay_cover).
    covered_by = serializers.SerializerMethodField()

    @extend_schema_field(OpenApiTypes.OBJECT)
    def get_covered_by(self, obj):
        from .bay_cover import covered

        cache = self.context.setdefault("_bay_covers", {})
        if obj.device_id not in cache:
            page = getattr(getattr(self, "parent", None), "instance", None)
            ids = {b.device_id for b in page} if isinstance(
                page, (list, tuple, QuerySet)) else set()
            ids |= {obj.device_id}
            cache.update({i: {} for i in ids})
            for (device, name), hit in covered(ids).items():
                cache[device][name] = hit
        hit = cache[obj.device_id].get(obj.name)
        return hit and {"module_id": str(hit[0]), "bay": hit[1], "module_type": hit[2]}

    # Part numbers of the module types that fit, read through the device
    # type's bay template (api.module_suggestions): the install picker
    # offers them first.
    suggested_modules = serializers.SerializerMethodField()

    @extend_schema_field({"type": "array", "items": {"type": "string"}})
    def get_suggested_modules(self, obj):
        from .module_suggestions import for_bays

        cache = self.context.setdefault("_bay_suggestions", {})
        if obj.id not in cache:
            # A list serializes a page of bays: resolve the page at once.
            page = getattr(getattr(self, "parent", None), "instance", None)
            batch = list(page) if isinstance(page, (list, tuple, QuerySet)) else []
            if obj not in batch:
                batch = [obj]
            cache.update(for_bays(batch))
        return cache.get(obj.id, [])

    # The module type only the device's own interfaces explain, on the bays of
    # one device (api.module_fit): what the Modules pane offers to install.
    suggested_type = serializers.SerializerMethodField()

    @extend_schema_field(OpenApiTypes.OBJECT)
    def get_suggested_type(self, obj):
        request = self.context.get("request")
        if request is None or request.query_params.get("device") != str(obj.device_id):
            return None
        cache = self.context.setdefault("_bay_types", {})
        if obj.device_id not in cache:
            from .module_fit import suggest_for_device

            cache[obj.device_id] = suggest_for_device(obj.device)
        found = cache[obj.device_id].get(obj.id)
        return {"id": found.id, "name": found.name} if found else None

    # The chassis' manufacturer: without suggestions, its module types are
    # offered first.
    chassis_manufacturer = serializers.SerializerMethodField()

    @extend_schema_field(OpenApiTypes.OBJECT)
    def get_chassis_manufacturer(self, obj):
        dt = obj.device.device_type
        m = dt.manufacturer if dt is not None else None
        return {"id": str(m.id), "name": m.name} if m is not None else None

    cf_model = "modulebay"

    class Meta:
        model = ModuleBay
        fields = ["id", "device", "device_id", "name", "label", "position", "group",
                  "description", "module", "covered_by", "suggested_modules", "suggested_type",
                  "chassis_manufacturer", "tags", "tag_ids",
                  "custom_fields",
                  "created_at", "updated_at"]
        read_only_fields = ["id", "created_at", "updated_at"]


class ModuleSerializer(StatusSerializerMixin, CustomFieldsSerializerMixin, TaggableSerializerMixin, NumIdModelSerializer):
    device = DeviceMiniSerializer(read_only=True)
    module_type = ModuleTypeMiniSerializer(read_only=True)
    module_bay = serializers.SerializerMethodField()
    device_id = TenantScopedPrimaryKeyRelatedField(
        source="device", queryset=Device.objects.all(), write_only=True,
    )
    module_bay_id = TenantScopedPrimaryKeyRelatedField(
        source="module_bay", queryset=ModuleBay.objects.all(), write_only=True,
    )
    module_type_id = TenantScopedPrimaryKeyRelatedField(
        source="module_type", queryset=ModuleType.objects.all(),
        write_only=True,
    )
    tags = TagSerializer(many=True, read_only=True)
    tag_ids = TenantScopedPrimaryKeyRelatedField(
        source="tags", queryset=Tag.objects.all(),
        write_only=True, required=False, many=True,
    )

    @extend_schema_field(OpenApiTypes.OBJECT)
    def get_module_bay(self, obj):
        return {"id": str(obj.module_bay_id), "name": obj.module_bay.name,
                "position": obj.module_bay.position}

    module_type_faceplate = serializers.SerializerMethodField()

    @extend_schema_field(OpenApiTypes.OBJECT)
    def get_module_type_faceplate(self, obj):
        return obj.module_type.faceplate

    module_interfaces = serializers.SerializerMethodField()

    @extend_schema_field(OpenApiTypes.OBJECT)
    def get_module_interfaces(self, obj):
        # The concrete interfaces this module contributes to the host device
        # ({module} → bay position, {position} → stack member), with their type
        # for cage sizing. Lets the device faceplate auto-lay a module into its
        # bay placeholder even when the module type has no saved faceplate.
        # The rack's port state (#248) gives the same list. The host type's
        # stack-member token once per type, not per row.
        tokens = self.context.setdefault("_member_tokens", {})
        dt_id = obj.device.device_type_id
        if dt_id in tokens:
            obj.device.__dict__.setdefault("_member_token", tokens[dt_id])
        else:
            tokens[dt_id] = device_member_token(obj.device)
        return module_interfaces(obj)

    def _date_battery(self, attrs):
        """A battery module's replace-by date follows its installed date, by
        the life its type states, until someone enters another one."""
        from .ups import replace_by

        inst = self.instance
        if attrs.get("replace_by") is not None:
            return
        if inst is not None and "replace_by" not in attrs:
            if not {"installed_on", "module_type"} & set(attrs):
                return
            if inst.replace_by not in (None, replace_by(inst.module_type, inst.installed_on)):
                return
        mtype = attrs.get("module_type", inst.module_type if inst else None)
        day = replace_by(mtype, attrs.get("installed_on", inst.installed_on if inst else None))
        if day is not None or inst is not None:
            attrs["replace_by"] = day

    def validate(self, attrs):
        attrs = super().validate(attrs)
        bay = attrs.get("module_bay") or (
            self.instance.module_bay if self.instance else None
        )
        device = attrs.get("device") or (
            self.instance.device if self.instance else None
        )
        if bay is not None and device is not None and bay.device_id != device.id:
            raise serializers.ValidationError(
                {"module_bay_id": "Pick a bay on the same device."}
            )
        moving = self.instance is None or (
            bay is not None and bay.pk != self.instance.module_bay_id
        )
        if bay is not None and moving and hasattr(bay, "module"):
            raise serializers.ValidationError(
                {"module_bay_id": f"Bay “{bay.name}” already has a module - "
                                  "remove it first."}
            )
        self._date_battery(attrs)
        inst = self.instance
        mtype = attrs.get("module_type") or (inst.module_type if inst else None)
        type_changed = inst is None or (mtype is not None and mtype.pk != inst.module_type_id)
        device_changed = inst is not None and device is not None and device.pk != inst.device_id
        if device is not None and (type_changed or device_changed):
            # The rack that cools the module's device takes the module type's
            # cooling (#469): the device's own rack, else its chassis'.
            from .cooling import cooling_rack, module_placement_error

            message = module_placement_error(cooling_rack(device), mtype)
            if message:
                field = "module_type_id" if type_changed else "device_id"
                raise serializers.ValidationError({field: message})
        return attrs

    cf_model = "module"

    class Meta:
        model = Module
        fields = ["id", "device", "device_id", "module_bay", "module_bay_id",
                  "module_type", "module_type_id", "module_type_faceplate",
                  "module_interfaces", "status", "status_id", "serial_number",
                  "asset_tag", "installed_on", "replace_by", "description", "tags", "tag_ids",
                  "custom_fields",
                  "created_at", "updated_at"]
        read_only_fields = ["id", "created_at", "updated_at"]


class ConsoleServerPortTemplateSerializer(_ComponentTemplateSerializer):
    class Meta(_ComponentTemplateSerializer.Meta):
        model = ConsoleServerPortTemplate


class PowerPortTemplateSerializer(_ComponentTemplateSerializer):
    class Meta(_ComponentTemplateSerializer.Meta):
        model = PowerPortTemplate
        fields = _ComponentTemplateSerializer.Meta.fields + [
            "maximum_draw", "allocated_draw",
        ]


class PowerOutletTemplateSerializer(_ComponentTemplateSerializer):
    power_port_template = serializers.SerializerMethodField()
    power_port_template_id = TenantScopedPrimaryKeyRelatedField(
        source="power_port_template", queryset=PowerPortTemplate.objects.all(),
        write_only=True, required=False, allow_null=True,
    )

    @extend_schema_field(OpenApiTypes.OBJECT)
    def get_power_port_template(self, obj):
        t = obj.power_port_template
        return {"id": str(t.id), "name": t.name} if t else None

    def validate(self, attrs):
        attrs = super().validate(attrs)
        ppt = attrs.get("power_port_template")
        dt = attrs.get("device_type") or (
            self.instance.device_type if self.instance else None
        )
        if ppt is not None and dt is not None and ppt.device_type_id != dt.id:
            raise serializers.ValidationError(
                {"power_port_template_id": "Pick an inlet template on the same device type."}
            )
        return attrs

    class Meta(_ComponentTemplateSerializer.Meta):
        model = PowerOutletTemplate
        fields = _ComponentTemplateSerializer.Meta.fields + [
            "power_port_template", "power_port_template_id", "feed_leg",
        ]


# ─── Cooling intakes and outflows (#434) ───────────────────────────────────
# Hoses are references, not cables: an intake names the feed or the other
# device's outflow it takes coolant from, an outflow the intake on its own
# device that feeds it. Nothing here is cable-terminable.

_COOLING_COMPONENT_FIELDS = ["connector", "connector_display", "diameter_mm", "max_flow_lpm"]


def _cooling_ref(obj, with_device=False):
    if obj is None:
        return None
    out = {"id": str(obj.pk), "name": obj.name}
    if with_device:
        out["device"] = {"id": str(obj.device_id), "name": obj.device.name}
    return out


class _CoolingComponentSerializer(CustomFieldsSerializerMixin, TaggableSerializerMixin,
                                  serializers.ModelSerializer):
    device = DeviceMiniSerializer(read_only=True)
    device_id = TenantScopedPrimaryKeyRelatedField(
        source="device", queryset=Device.objects.all(), write_only=True,
    )
    connector_display = serializers.CharField(
        source="get_connector_display", read_only=True
    )
    tags = TagSerializer(many=True, read_only=True)
    tag_ids = TenantScopedPrimaryKeyRelatedField(
        source="tags", queryset=Tag.objects.all(),
        write_only=True, required=False, many=True,
    )

    def _val(self, attrs, field):
        if field in attrs:
            return attrs[field]
        return getattr(self.instance, field, None) if self.instance else None


class CoolingIntakeSerializer(HiddenRelatedFieldsMixin, _CoolingComponentSerializer):
    """Where coolant enters a device: fed by a ``cooling_feed`` or by an
    ``outflow`` on another device (a CDU) - at most one of the two.

    A feed or outflow the caller may not view - another site's - reads
    ``null``, as does a feed's source they may not view, and
    ``upstream_hidden`` says the intake is connected to something hidden
    (#453, as #413 for addresses)."""

    cf_model = "coolingintake"
    hidden_related = hidden_related_spec("api.coolingintake")
    upstream_hidden = serializers.SerializerMethodField()
    cooling_feed = serializers.SerializerMethodField()
    cooling_feed_id = TenantScopedPrimaryKeyRelatedField(
        source="cooling_feed", queryset=CoolingFeed.objects.all(),
        write_only=True, required=False, allow_null=True,
    )
    outflow = serializers.SerializerMethodField()
    outflow_id = TenantScopedPrimaryKeyRelatedField(
        source="outflow", queryset=CoolingOutflow.objects.all(),
        write_only=True, required=False, allow_null=True,
    )

    def prime_related(self, rows) -> None:
        super().prime_related(rows)
        viewable = self._viewable()
        if not viewable:
            return
        viewable.prime("coolingsource", {
            obj.cooling_feed.source_id for obj in rows if obj.cooling_feed_id
        })
        viewable.prime("device", {obj.outflow.device_id for obj in rows if obj.outflow_id})

    def hidden_fields(self, obj) -> set[str]:
        out = super().hidden_fields(obj)
        viewable = self._viewable()
        # The outflow names its device: a device the caller may not view
        # hides it too.
        if viewable and obj.outflow_id and not viewable.may_view(
            "device", obj.outflow.device_id
        ):
            out.add("outflow")
        return out

    @extend_schema_field(OpenApiTypes.BOOL)
    def get_upstream_hidden(self, obj) -> bool:
        return bool({"cooling_feed", "outflow"} & self.hidden_fields(obj))

    @extend_schema_field(OpenApiTypes.OBJECT)
    def get_cooling_feed(self, obj):
        f = obj.cooling_feed
        if f is None:
            return None
        viewable = self._viewable()
        source = (
            {"id": str(f.source_id), "name": f.source.name}
            if not viewable or viewable.may_view("coolingsource", f.source_id) else None
        )
        return {"id": str(f.pk), "name": f.name, "source": source}

    @extend_schema_field(OpenApiTypes.OBJECT)
    def get_outflow(self, obj):
        return _cooling_ref(obj.outflow, with_device=True)

    def validate(self, attrs):
        attrs = super().validate(attrs)
        feed = self._val(attrs, "cooling_feed")
        outflow = self._val(attrs, "outflow")
        device = self._val(attrs, "device")
        if feed is not None and outflow is not None:
            # Whichever was just set names the clash.
            field = "outflow_id" if attrs.get("outflow") is not None else "cooling_feed_id"
            raise serializers.ValidationError(
                {field: "An intake takes coolant from a feed or an outflow, not both."}
            )
        if outflow is not None and device is not None and outflow.device_id == device.pk:
            raise serializers.ValidationError(
                {"outflow_id": "Pick an outflow on another device."}
            )
        return attrs

    class Meta:
        model = CoolingIntake
        fields = ["id", "device", "device_id", "name", "label",
                  *_COOLING_COMPONENT_FIELDS,
                  "cooling_feed", "cooling_feed_id", "outflow", "outflow_id",
                  "upstream_hidden",
                  "description", "tags", "tag_ids", "custom_fields",
                  "created_at", "updated_at"]
        read_only_fields = ["id", "upstream_hidden", "created_at", "updated_at"]
        list_serializer_class = _HiddenRelatedListSerializer


#: An intake an outflow serves that the caller may not view (#453).
HIDDEN_SERVED = {"id": None, "name": None, "device": None, "hidden": True}


class CoolingOutflowSerializer(HiddenRelatedFieldsMixin, _CoolingComponentSerializer):
    """Where coolant leaves a device; ``intake`` is the intake on the same
    device that feeds it, ``served`` the intakes on other devices it feeds -
    one the caller may not view (another site's) reads
    ``{"hidden": true}`` and names nothing (#453)."""

    cf_model = "coolingoutflow"
    intake = serializers.SerializerMethodField()
    intake_id = TenantScopedPrimaryKeyRelatedField(
        source="intake", queryset=CoolingIntake.objects.all(),
        write_only=True, required=False, allow_null=True,
    )
    served = serializers.SerializerMethodField()

    @extend_schema_field(OpenApiTypes.OBJECT)
    def get_intake(self, obj):
        return _cooling_ref(obj.intake)

    def prime_related(self, rows) -> None:
        viewable = self._viewable()
        if not viewable:
            return
        intakes = [i for obj in rows for i in obj.intakes.all()]
        viewable.prime("coolingintake", {i.pk for i in intakes})
        viewable.prime("device", {i.device_id for i in intakes})

    @extend_schema_field(OpenApiTypes.OBJECT)
    def get_served(self, obj):
        viewable = self._viewable()
        return [
            _cooling_ref(i, with_device=True)
            if not viewable or (viewable.may_view("coolingintake", i.pk)
                                and viewable.may_view("device", i.device_id))
            else dict(HIDDEN_SERVED)
            for i in obj.intakes.all()
        ]

    def validate(self, attrs):
        attrs = super().validate(attrs)
        intake = self._val(attrs, "intake")
        device = self._val(attrs, "device")
        if intake is not None and device is not None and intake.device_id != device.pk:
            raise serializers.ValidationError(
                {"intake_id": "Pick an intake on the same device."}
            )
        return attrs

    class Meta:
        model = CoolingOutflow
        fields = ["id", "device", "device_id", "name", "label",
                  *_COOLING_COMPONENT_FIELDS,
                  "intake", "intake_id", "served",
                  "description", "tags", "tag_ids", "custom_fields",
                  "created_at", "updated_at"]
        read_only_fields = ["id", "served", "created_at", "updated_at"]
        list_serializer_class = _HiddenRelatedListSerializer


class CoolingComponentMiniSerializer(serializers.Serializer):
    """``?picker=1`` on the intake and outflow lists: id, name, device."""

    id = serializers.UUIDField(read_only=True)
    name = serializers.CharField(read_only=True)
    device = serializers.SerializerMethodField()

    @extend_schema_field(OpenApiTypes.OBJECT)
    def get_device(self, obj):
        return {"id": str(obj.device_id), "name": obj.device.name}


class _CoolingTemplateSerializer(_ComponentTemplateSerializer):
    type = None
    connector_display = serializers.CharField(
        source="get_connector_display", read_only=True
    )

    class Meta(_ComponentTemplateSerializer.Meta):
        fields = [
            f for f in _ComponentTemplateSerializer.Meta.fields if f != "type"
        ] + _COOLING_COMPONENT_FIELDS


class CoolingIntakeTemplateSerializer(_CoolingTemplateSerializer):
    class Meta(_CoolingTemplateSerializer.Meta):
        model = CoolingIntakeTemplate


class CoolingOutflowTemplateSerializer(_CoolingTemplateSerializer):
    intake_template = serializers.SerializerMethodField()
    intake_template_id = TenantScopedPrimaryKeyRelatedField(
        source="intake_template", queryset=CoolingIntakeTemplate.objects.all(),
        write_only=True, required=False, allow_null=True,
    )

    @extend_schema_field(OpenApiTypes.OBJECT)
    def get_intake_template(self, obj):
        return _cooling_ref(obj.intake_template)

    def validate(self, attrs):
        attrs = super().validate(attrs)
        it = attrs.get("intake_template")
        dt = attrs.get("device_type") or (
            self.instance.device_type if self.instance else None
        )
        if it is not None and dt is not None and it.device_type_id != dt.id:
            raise serializers.ValidationError(
                {"intake_template_id": "Pick an intake template on the same device type."}
            )
        return attrs

    class Meta(_CoolingTemplateSerializer.Meta):
        model = CoolingOutflowTemplate
        fields = _CoolingTemplateSerializer.Meta.fields + [
            "intake_template", "intake_template_id",
        ]


class RearPortTemplateSerializer(_ComponentTemplateSerializer):
    def validate(self, attrs):
        attrs = super().validate(attrs)
        splitter = attrs.get(
            "is_splitter",
            self.instance.is_splitter if self.instance else False,
        )
        positions = attrs.get(
            "positions", self.instance.positions if self.instance else 1
        )
        if splitter and (positions or 1) != 1:
            raise serializers.ValidationError(
                {"positions": "A splitter has exactly 1 input position - "
                 "its front ports are the outputs."}
            )
        if self.instance is not None and "positions" in attrs:
            _refuse_unmapping(self.instance.front_port_templates.all(), positions)
        return attrs

    class Meta(_ComponentTemplateSerializer.Meta):
        model = RearPortTemplate
        fields = _ComponentTemplateSerializer.Meta.fields + [
            "positions", "is_splitter",
        ]


class FrontPortTemplateSerializer(_ComponentTemplateSerializer):
    rear_port_template = serializers.SerializerMethodField()
    rear_port_template_id = TenantScopedPrimaryKeyRelatedField(
        source="rear_port_template", queryset=RearPortTemplate.objects.all(),
        write_only=True,
    )

    @extend_schema_field(OpenApiTypes.OBJECT)
    def get_rear_port_template(self, obj):
        t = obj.rear_port_template
        return {"id": str(t.id), "name": t.name}

    def validate(self, attrs):
        attrs = super().validate(attrs)
        rpt = attrs.get("rear_port_template") or (
            self.instance.rear_port_template if self.instance else None
        )
        dt = attrs.get("device_type") or (
            self.instance.device_type if self.instance else None
        )
        if rpt is not None and dt is not None and rpt.device_type_id != dt.id:
            raise serializers.ValidationError(
                {"rear_port_template_id": "Pick a rear-port template on the same device type."}
            )

        def val(field, default):
            if field in attrs:
                return attrs[field]
            return getattr(self.instance, field, default) if self.instance else default

        check_front_port_template_mapping(
            rpt, val("rear_port_position", 1), val("positions", 1),
            pk=self.instance.pk if self.instance is not None else None,
        )
        return attrs

    class Meta(_ComponentTemplateSerializer.Meta):
        model = FrontPortTemplate
        fields = _ComponentTemplateSerializer.Meta.fields + [
            "rear_port_template", "rear_port_template_id", "rear_port_position",
            "positions",
        ]


class CableTypePartSerializer(serializers.ModelSerializer):
    """One "Sold in" row as its type's ``parts`` carries it. On a write,
    ``id`` names a row of the type to keep; an item without one is new."""

    id = serializers.UUIDField(required=False)
    color_name = serializers.SerializerMethodField()

    def get_color_name(self, obj) -> str:
        from .cable_types import color_name

        return color_name(obj.color)

    def validate(self, attrs):
        attrs = super().validate(attrs)
        attrs["part_number"] = (attrs.get("part_number") or "").strip()
        attrs["color"] = (attrs.get("color") or "").lower()
        if not attrs["part_number"] and not attrs["color"] and attrs.get("length") is None:
            raise serializers.ValidationError(
                {"part_number": "Give a part number, a length or a color."})
        return attrs

    class Meta:
        model = CableTypePart
        fields = ["id", "part_number", "length", "length_unit", "color", "color_name"]


class CableTypeMiniSerializer(NumIdModelSerializer):
    class Meta:
        model = CableType
        fields = ["id", "name", "medium"]


class CableTypeSerializer(OwningSiteSerializerMixin, ObjectPermsSerializerMixin,
                          CustomFieldsSerializerMixin, TaggableSerializerMixin,
                          NumIdModelSerializer):
    """A cable type with its "Sold in" rows (``parts``), written as one
    list: the rows sent are the rows it has. See :mod:`api.cable_types`."""

    cf_model = "cabletype"
    list_columns_exclude = ("parts",)

    manufacturer = ManufacturerMiniSerializer(read_only=True)
    manufacturer_id = TenantScopedPrimaryKeyRelatedField(
        source="manufacturer", queryset=Manufacturer.objects.all(),
        write_only=True, required=False, allow_null=True,
    )
    medium_display = ChoiceLabelField("medium")
    tags = TagSerializer(many=True, read_only=True)
    tag_ids = TenantScopedPrimaryKeyRelatedField(
        source="tags", queryset=Tag.objects.all(),
        write_only=True, required=False, many=True,
    )
    parts = CableTypePartSerializer(many=True, required=False)
    cable_count = serializers.SerializerMethodField()

    def get_cable_count(self, obj) -> int:
        v = getattr(obj, "cable_count_annotated", None)
        return v if v is not None else _visible_count(self, obj, "cables")

    def validate_parts(self, items):
        from .cable_types import MAX_PARTS
        from .din import by_position

        if len(items) > MAX_PARTS:
            raise serializers.ValidationError(f"Too many rows (max {MAX_PARTS}).")
        stored = {p.pk for p in self.instance.parts.all()} if self.instance else set()
        errors, seen = [{} for _ in items], {}
        for i, item in enumerate(items):
            if item.get("id") not in stored:
                if self.instance is not None and item.get("id"):
                    errors[i]["id"] = ["Not a row of this cable type."]
                item.pop("id", None)
            key = (item["part_number"].lower(), item.get("length"),
                   item.get("length_unit", "m") if item.get("length") is not None else "",
                   item["color"])
            if key in seen:
                errors[i]["part_number"] = [f"The same as row {seen[key] + 1}."]
            seen.setdefault(key, i)
        if any(errors):
            raise serializers.ValidationError(by_position(errors))
        return items

    def validate(self, attrs):
        from .cable_types import fibre_cables
        from .fiber_colors import is_fiber_type

        attrs = super().validate(attrs)

        def value(name):
            return attrs[name] if name in attrs else getattr(self.instance, name, None)

        if not is_fiber_type(value("medium")):
            if value("fiber_count") is not None:
                if "fiber_count" in attrs:
                    raise serializers.ValidationError(
                        {"fiber_count": "Only a fibre cable has fibres."})
                attrs["fiber_count"] = None
            if self.instance is not None and is_fiber_type(self.instance.medium):
                n = fibre_cables(self.instance)
                if n:
                    raise serializers.ValidationError({"medium": (
                        f"{n} cable{'s' if n != 1 else ''} of this type "
                        f"ha{'ve' if n != 1 else 's'} a number of fibres.")})
        if value("count") is not None and value("profile") != "ribbon":
            if attrs.get("count") is not None:
                raise serializers.ValidationError(
                    {"count": "Only a ribbon has a number of jackets."})
            attrs["count"] = None
        return attrs

    @transaction.atomic
    def create(self, validated_data):
        from .cable_types import save_parts

        parts = validated_data.pop("parts", None)
        cable_type = super().create(validated_data)
        if parts:
            save_parts(cable_type, parts)
        return cable_type

    @transaction.atomic
    def update(self, instance, validated_data):
        from audit.bulk import log_rail_change

        from .cable_types import part_lines, save_parts, write_medium

        parts = validated_data.pop("parts", None)
        medium = instance.medium
        instance = super().update(instance, validated_data)
        if parts is not None:
            old = part_lines(instance.parts.all())
            save_parts(instance, parts)
            log_rail_change(instance, old, part_lines(instance.parts.all()), key="sold_in")
        if instance.medium != medium:
            write_medium(instance)
        return instance

    class Meta:
        model = CableType
        fields = ["id", "numid", "name", "manufacturer", "manufacturer_id",
                  "medium", "medium_display", "outer_diameter_mm", "min_bend_mm",
                  "fiber_count", "profile", "count", "pitch_mm", "description",
                  "parts", "cable_count", "owning_site", "owning_site_id",
                  "tags", "tag_ids", "custom_fields", "permissions",
                  "created_at", "updated_at"]
        read_only_fields = ["id", "numid", "created_at", "updated_at"]


def _version_ends(cable, end: str) -> list[str]:
    ends = [(_point_kind(t), t) for t in cable.terminations.all() if t.end == end]
    return sorted(f"{kind}:{getattr(t, f'{kind}_id')}" for kind, t in ends if kind)


class CableSerializer(TableSerializerMixin, ObjectPermsSerializerMixin, CustomFieldsSerializerMixin, StatusSerializerMixin, TaggableSerializerMixin, NumIdModelSerializer):
    """Read+write cable with A/B termination sets (1:1, breakout 1:N, M:N).

    Read: ``a_terminations`` / ``b_terminations`` (lists of
    ``{kind,id,name,device}``). Write: ``a`` / ``b`` lists of ``{kind, id}``
    where kind ∈ interface|front_port|rear_port.
    """

    cf_model = "cable"
    # Its ends, for the overwrite check (api.edit_version).
    version_extra = {
        "a": lambda cable: _version_ends(cable, "A"),
        "b": lambda cable: _version_ends(cable, "B"),
    }
    version_extra_sent = {
        side: lambda ends: sorted(f"{e.get('kind')}:{e.get('id')}" for e in ends or [])
        for side in ("a", "b")
    }
    a_terminations = serializers.SerializerMethodField()
    b_terminations = serializers.SerializerMethodField()
    tags = TagSerializer(many=True, read_only=True)
    # Lenient so legacy free-form values round-trip; UI offers the dropdown.
    type = serializers.CharField(
        required=False, allow_blank=True,
        help_text="The medium, e.g. cat6a. With a cable type set it is the type's.",
    )
    type_display = ChoiceLabelField("type")
    cable_type = CableTypeMiniSerializer(read_only=True)
    cable_type_id = TenantScopedPrimaryKeyRelatedField(
        source="cable_type", queryset=CableType.objects.all(),
        write_only=True, required=False, allow_null=True,
    )
    sizes = serializers.SerializerMethodField()

    @extend_schema_field(OpenApiTypes.OBJECT)
    @detail_only(None)
    def get_sizes(self, obj):
        """The diameter and bend radius in use and where each is from:
        ``{outer_diameter_mm: {value, source}, min_bend_mm: {value,
        source}}``, ``source`` one of cable, type, cord or null."""
        from api.views import _get_active_tenant

        from .cable_types import sizes

        request = self.context.get("request")
        if request is None:
            return sizes(obj, None, None)
        return sizes(obj, request.user, _get_active_tenant(request))

    _POINT_HELP = (
        'end of the cable, as [{"kind": "interface", "id": "<uuid>"}]. kind is one of '
        "interface, front_port, rear_port, console_port, console_server_port, "
        "power_port, power_outlet, power_feed, aux_port, circuit_termination."
    )
    a = serializers.ListField(
        child=serializers.DictField(), write_only=True, required=False,
        help_text=f"The A {_POINT_HELP}",
    )
    b = serializers.ListField(
        child=serializers.DictField(), write_only=True, required=False,
        help_text=f"The B {_POINT_HELP}",
    )
    is_fiber = serializers.SerializerMethodField()
    ways = serializers.SerializerMethodField()

    def get_is_fiber(self, obj) -> bool:
        from .fiber_colors import is_fiber_type

        return is_fiber_type(obj.type)
    tag_ids = TenantScopedPrimaryKeyRelatedField(
        source="tags", queryset=Tag.objects.all(),
        write_only=True, required=False, many=True,
    )

    _POINT_MODELS = {
        "interface": Interface,
        "front_port": FrontPort,
        "rear_port": RearPort,
        "console_port": ConsolePort,
        "console_server_port": ConsoleServerPort,
        "power_port": PowerPort,
        "power_outlet": PowerOutlet,
        "power_feed": PowerFeed,
        "aux_port": AuxPort,
        "circuit_termination": CircuitTermination,
    }

    @extend_schema_field(serializers.ListField())
    def get_a_terminations(self, obj):
        return [_termination_repr(t) for t in obj.terminations.all() if t.end == "A"]

    @extend_schema_field(serializers.ListField())
    def get_b_terminations(self, obj):
        return [_termination_repr(t) for t in obj.terminations.all() if t.end == "B"]

    def _resolve(self, items, field):
        out = []
        for it in items or []:
            kind = it.get("kind")
            pid = it.get("id")
            model = self._POINT_MODELS.get(kind)
            if model is None or not pid:
                raise serializers.ValidationError({field: (
                    "Each termination needs a kind and an id, e.g. "
                    '{"kind": "interface", "id": "<uuid>"}. kind is one of '
                    + ", ".join(sorted(self._POINT_MODELS)) + "."
                )})
            obj = model.objects.filter(pk=pid).first()
            if obj is None:
                raise serializers.ValidationError({field: f"Unknown {kind} {pid}."})
            out.append((kind, obj))
        return out

    def validate(self, attrs):
        attrs = super().validate(attrs)
        from api.views import _get_active_tenant
        request = self.context.get("request")
        tenant = _get_active_tenant(request) if request is not None else None

        a = self._resolve(attrs.get("a"), "a") if "a" in attrs else None
        b = self._resolve(attrs.get("b"), "b") if "b" in attrs else None

        if self.instance is None and (not a or not b):
            raise serializers.ValidationError({"a": "Both ends need at least one port."})
        # An update may replace an end but never empty it (#378).
        for side, pts in (("a", a), ("b", b)):
            if pts is not None and not pts:
                raise serializers.ValidationError({side: "Both ends need at least one port."})

        def existing(end):
            if self.instance is None:
                return []
            return [(_point_kind(t), _point_of(t))
                    for t in self.instance.terminations.all() if t.end == end]

        eff_a = a if a is not None else existing("A")
        eff_b = b if b is not None else existing("B")
        if {(k, o.pk) for k, o in eff_a} & {(k, o.pk) for k, o in eff_b}:
            raise serializers.ValidationError({"b": "A port can't be on both ends of the same cable."})

        for side, pts in (("a", a or []), ("b", b or [])):
            for kind, obj in pts:
                # Power feeds carry their own tenant FK and circuit ends
                # inherit via the circuit; every other kind via its device.
                if kind == "power_feed":
                    obj_tenant_id = obj.tenant_id
                elif kind == "circuit_termination":
                    obj_tenant_id = obj.circuit.tenant_id
                else:
                    obj_tenant_id = obj.device.tenant_id
                if tenant is not None and obj_tenant_id != tenant.id:
                    raise serializers.ValidationError({side: "Pick a port in the current tenant."})
                # A circuit end bound to a VM interface (#432) is already
                # landed; it takes no cable as well.
                if kind == "circuit_termination" and obj.vm_interface_id is not None:
                    raise serializers.ValidationError(
                        {side: f"{obj.circuit.cid} side {obj.term_side} lands on a "
                               "VM interface and takes no cable."}
                    )
                clash = CableTermination.objects.filter(**{kind: obj})
                if self.instance is not None:
                    clash = clash.exclude(cable=self.instance)
                if clash.exists():
                    raise serializers.ValidationError({side: f"{obj} is already cabled."})

            # One END of a cable is one connector family. Several ports on a
            # side is normal - a QSFP breakout fans out to four SFPs, an MPO
            # trunk lands on twelve front ports, a Y cord feeds two inlets -
            # and those ports may sit on DIFFERENT devices (the four legs of a
            # breakout routinely land in four servers). Mixing KINDS on one
            # end is not a looser model, it's a typo: no cable is half network
            # and half power.
            kinds = {k for k, _ in pts}
            if len(kinds) > 1:
                raise serializers.ValidationError(
                    {side: "One end of a cable is one kind of port - "
                           f"got {', '.join(sorted(kinds))}."}
                )

        # The two ends plug into each other (#378): checked when an end
        # changes - its set of ports, in any order - so a stored cable from
        # before the rule still saves from its form (#389).
        def points(pts):
            return {(k, o.pk) for k, o in pts}

        ends_changed = (
            self.instance is None
            or (a is not None and points(a) != points(existing("A")))
            or (b is not None and points(b) != points(existing("B")))
        )
        if ends_changed:
            from .cable_points import compatible_ends

            from .dcim_choices import STACK_POWER_PORT_TYPES

            a_kinds = {k for k, _ in eff_a}
            b_kinds = {k for k, _ in eff_b}
            # A StackPower cable joins two power ports, both StackPower.
            stack_power = a_kinds == b_kinds == {"power_port"} and all(
                getattr(o, "type", "") in STACK_POWER_PORT_TYPES
                for _k, o in (*eff_a, *eff_b)
            )
            for ak in sorted(a_kinds):
                for bk in sorted(b_kinds):
                    if not compatible_ends(ak, bk) and not stack_power:
                        side = "b" if b is not None else "a"
                        raise serializers.ValidationError({side: (
                            f"{_kind_label(ak, article=True)} can't be cabled to "
                            f"{_kind_label(bk, article=True).lower()}."
                        )})

        self._apply_type(attrs, [*eff_a, *eff_b], ends_changed, tenant)
        self._drop_fibres(attrs)

        # ── Fibre strands ──────────────────────────────────────────────────
        eff_type = attrs.get("type", getattr(self.instance, "type", ""))
        count = attrs.get(
            "fiber_count", getattr(self.instance, "fiber_count", None)
        )
        if count is not None and count > 2048:
            raise serializers.ValidationError(
                {"fiber_count": "That's an implausible strand count."}
            )
        if "strands" in attrs:
            strands = attrs["strands"] or {}
            if not isinstance(strands, dict):
                raise serializers.ValidationError(
                    {"strands": "Expected an object keyed by strand position."}
                )
            for key in strands:
                try:
                    pos = int(key)
                except (TypeError, ValueError):
                    raise serializers.ValidationError(
                        {"strands": f"Strand key {key!r} isn't a position."}
                    )
                if pos < 1 or (count is not None and pos > count):
                    raise serializers.ValidationError(
                        {"strands": f"Strand {pos} is outside 1..{count}."}
                    )
        # Non-fibre cables carry no strands.
        from .fiber_colors import is_fiber_type

        if count is not None and not is_fiber_type(eff_type):
            raise serializers.ValidationError(
                {"fiber_count": "Only a fibre cable has strands."}
            )

        attrs["_a"] = a
        attrs["_b"] = b
        return attrs

    def _apply_type(self, attrs, ends, ends_changed, tenant) -> None:
        """What the cable's type decides: its medium, and the fibres when
        the cable has none yet."""
        from . import cable_types
        from .fiber_colors import is_fiber_type

        cable_type = attrs.get("cable_type", getattr(self.instance, "cable_type", None))
        if cable_type is None:
            return
        chosen = cable_type.pk != getattr(self.instance, "cable_type_id", None)
        if chosen or ends_changed:
            request = self.context.get("request")
            said = cable_types.local_error(
                cable_type, {cable_types.point_site(k, p) for k, p in ends},
                getattr(request, "user", None), tenant)
            if said:
                raise serializers.ValidationError({"cable_type_id": said})
        said = cable_types.medium_error(cable_type, attrs.get("type", ""))
        if said:
            raise serializers.ValidationError({"type": said})
        attrs["type"] = cable_type.medium
        if (chosen and "fiber_count" not in attrs and is_fiber_type(cable_type.medium)
                and getattr(self.instance, "fiber_count", None) is None):
            attrs["fiber_count"] = cable_type.fiber_count

    def _drop_fibres(self, attrs) -> None:
        """A fibre cable that becomes another kind loses its number of fibres
        (#671). Not when its strands have a name or a colour of their own:
        somebody wrote those."""
        from .fiber_colors import is_fiber_type

        cable = self.instance
        if cable is None or cable.fiber_count is None or "fiber_count" in attrs \
                or is_fiber_type(attrs.get("type", cable.type)):
            return
        if attrs.get("strands", cable.strands):
            raise serializers.ValidationError({
                "cable_type_id" if "cable_type" in attrs else "type":
                    "Its fibres have names or colours. Remove those first."})
        attrs["fiber_count"] = None

    def _sync(self, cable, end, points):
        rows = [
            CableTermination(cable=cable, end=end, **{kind: obj})
            for kind, obj in points
        ]
        CableTermination.objects.bulk_create(rows)
        # bulk_create skips save(), so the placeholders a cable retires
        # (mark_connected, port reservations) must be cleared explicitly,
        # and the ports' devices marked for their stored counts (#551).
        retire_port_placeholders(rows)
        from . import summary_hooks

        summary_hooks.touch_points(rows)

    @transaction.atomic
    def create(self, validated_data):
        a = validated_data.pop("_a")
        b = validated_data.pop("_b")
        validated_data.pop("a", None)
        validated_data.pop("b", None)
        tags = validated_data.pop("tags", None)
        cable = Cable.objects.create(**validated_data)
        self._sync(cable, "A", a)
        self._sync(cable, "B", b)
        if tags is not None:
            cable.tags.set(tags)
        # bulk_create sends no signals: the ways follow the ends from here.
        from .cable_ways import schedule

        schedule(cable.pk)
        return cable

    @transaction.atomic
    def update(self, instance, validated_data):
        a = validated_data.pop("_a", None)
        b = validated_data.pop("_b", None)
        validated_data.pop("a", None)
        validated_data.pop("b", None)
        tags = validated_data.pop("tags", None)
        # A length edited here is a length a person entered: a floor-plan
        # route no longer replaces it on its own.
        if ("length" in validated_data and validated_data["length"] != instance.length) or (
            "length_unit" in validated_data
            and validated_data["length_unit"] != instance.length_unit
        ):
            instance.length_source = ""
        for k, v in validated_data.items():
            setattr(instance, k, v)
        # An edit makes an auto-connect cable an ordinary one: the stack no
        # longer manages it (api.stack_cables).
        instance.auto_source = ""
        instance.auto_chassis = None
        instance.save()
        # Every rewritten end's old terminations go before any new one is
        # made: a port moving from one end to the other (a swap) would
        # otherwise meet its own old row on the unique constraint (#392). A
        # queryset delete started here is not a port going away, so the
        # empty-end signal leaves the cable alone (#378).
        rewritten = [end for end, pts in (("A", a), ("B", b)) if pts is not None]
        if rewritten:
            instance.terminations.filter(end__in=rewritten).delete()
        if a is not None:
            self._sync(instance, "A", a)
        if b is not None:
            self._sync(instance, "B", b)
        if a is not None or b is not None:
            from .cable_ways import schedule

            schedule(instance.pk)
        if tags is not None:
            instance.tags.set(tags)
        return instance

    @extend_schema_field(serializers.ListField())
    def get_ways(self, obj):
        """The cable's ways through racks (api.cable_ways), in short."""
        return [{"id": str(w.pk), "rack": {"id": str(w.rack_id), "name": w.rack.name},
                 "end": w.end, "state": w.state, "source": w.source,
                 "length_mm": w.length_mm, "hops": len(w.hops or [])}
                for w in obj.ways.all()]

    class Meta:
        model = Cable
        fields = ["id", "numid", "label", "cable_type", "cable_type_id",
                  "type", "type_display", "status", "status_id",
                  "length", "length_unit", "length_source", "color",
                  "outer_diameter_mm", "min_bend_mm", "sizes", "description",
                  "fiber_count", "strands", "is_fiber", "pve_vnet",
                  "a_terminations", "b_terminations", "a", "b",
                  "auto_source", "auto_chassis", "ways", "permissions",
                  "tags", "tag_ids", "custom_fields", "created_at", "updated_at"]
        read_only_fields = ["id", "numid", "is_fiber", "length_source",
                            "auto_source", "auto_chassis",
                            "created_at", "updated_at"]


# ─── Custom field definitions ──────────────────────────────────────────────

class PortReservationSerializer(NumIdModelSerializer):
    """A hold on one uncabled port ("I'll need this one" before the far end
    is known). Read: ``port`` = the same ``{kind,id,name,device}`` shape as
    cable terminations. Write: ``{kind, port_id, note}``; the port must be
    uncabled, unreserved, and in the active tenant."""

    port = serializers.SerializerMethodField()
    site = serializers.SerializerMethodField()
    claimed_by = serializers.SerializerMethodField()
    kind = serializers.ChoiceField(
        choices=list(PortReservation.POINT_FIELDS), write_only=True,
        required=False,
    )
    port_id = serializers.UUIDField(write_only=True, required=False)

    @extend_schema_field(OpenApiTypes.OBJECT)
    def get_port(self, obj):
        return _termination_repr(obj)

    @extend_schema_field(OpenApiTypes.OBJECT)
    def get_site(self, obj):
        p = obj.point
        site = (
            p.power_panel.site if isinstance(p, PowerFeed)
            else getattr(p.device, "site", None)
        )
        return {"id": str(site.id), "name": site.name} if site else None

    def get_claimed_by(self, obj) -> str:
        return people_now().username(obj.claimed_by) or ""

    def validate(self, attrs):
        attrs = super().validate(attrs)
        from api.views import _get_active_tenant

        if self.instance is not None:
            # Only the note is editable; the held port is identity.
            if "kind" in attrs or "port_id" in attrs:
                raise serializers.ValidationError(
                    {"kind": "A reservation can't move to another port."})
            return attrs

        kind = attrs.pop("kind", None)
        pid = attrs.pop("port_id", None)
        if not kind or not pid:
            raise serializers.ValidationError(
                {"kind": "A reservation needs a kind + port_id."})
        model = CableSerializer._POINT_MODELS[kind]
        obj = model.objects.filter(pk=pid).first()
        if obj is None:
            raise serializers.ValidationError(
                {"port_id": f"Unknown {kind} {pid}."})

        request = self.context.get("request")
        tenant = _get_active_tenant(request) if request is not None else None
        obj_tenant_id = (
            obj.tenant_id if kind == "power_feed" else obj.device.tenant_id
        )
        if tenant is not None and obj_tenant_id != tenant.id:
            raise serializers.ValidationError(
                {"port_id": "Pick a port in the current tenant."})
        if CableTermination.objects.filter(**{kind: obj}).exists():
            raise serializers.ValidationError(
                {"port_id": f"{obj} is already cabled."})
        if PortReservation.objects.filter(**{kind: obj}).exists():
            raise serializers.ValidationError(
                {"port_id": f"{obj} is already reserved."})
        attrs[kind] = obj
        return attrs

    class Meta:
        model = PortReservation
        fields = ["id", "port", "site", "claimed_by", "note",
                  "kind", "port_id", "created_at", "updated_at"]
        read_only_fields = ["id", "created_at", "updated_at"]


class CustomFieldGroupSerializer(
    OwningSiteSerializerMixin, ObjectPermsSerializerMixin, serializers.ModelSerializer
):
    slug = serializers.SlugField(required=False, allow_blank=True)
    field_count = serializers.SerializerMethodField()

    def get_field_count(self, obj) -> int:
        v = getattr(obj, "field_count_annotated", None)
        return v if v is not None else _visible_count(self, obj, "fields")

    class Meta:
        model = CustomFieldGroup
        fields = ["id", "name", "slug", "description", "weight", "collapsed",
                  "field_count", "owning_site", "owning_site_id", "permissions",
                  "created_at", "updated_at"]
        read_only_fields = ["id", "field_count", "created_at", "updated_at"]


class FiberSettingsSerializer(serializers.ModelSerializer):
    """The tenant's fibre-strand colour palette (Fibre settings page)."""

    colors = serializers.ListField(child=serializers.DictField(), required=False)

    def validate_colors(self, value):
        import re

        if value is None:
            return value
        if not (1 <= len(value) <= 24):
            raise serializers.ValidationError("Palette needs 1–24 colors.")
        cleaned = []
        for c in value:
            name = str(c.get("name", "")).strip()
            hex_ = str(c.get("hex", "")).strip()
            if not name:
                raise serializers.ValidationError("Every color needs a name.")
            if not re.match(r"^#[0-9A-Fa-f]{6}$", hex_):
                raise serializers.ValidationError(
                    f"“{hex_}” isn't a 6-digit hex color."
                )
            cleaned.append({"name": name, "hex": hex_.upper()})
        return cleaned

    class Meta:
        model = FiberSettings
        fields = ["id", "colors", "strand_modelling", "updated_at"]
        read_only_fields = ["id", "updated_at"]


class CustomFieldSerializer(
    OwningSiteSerializerMixin, ObjectPermsSerializerMixin, NumIdModelSerializer
):
    """Read+write for tenant-scoped custom-field definitions.

    Tenant + (tenant, key) uniqueness are enforced in the viewset, since the
    tenant isn't a writable field here.
    """

    json_texts = ("applies_to", "choices")

    # Write the group by id (tenant-scoped); read its name/weight/collapsed so
    # the form + detail page can render sections from the field list alone.
    group = TenantScopedPrimaryKeyRelatedField(
        queryset=CustomFieldGroup.objects.all(),
        required=False, allow_null=True,
    )
    group_name = serializers.CharField(
        source="group.name", read_only=True, default=None
    )
    group_weight = serializers.IntegerField(
        source="group.weight", read_only=True, default=None
    )
    group_collapsed = serializers.BooleanField(
        source="group.collapsed", read_only=True, default=None
    )

    class Meta:
        model = CustomField
        fields = [
            "id", "key", "label", "type", "applies_to", "choices",
            "related_model", "scope_rules",
            "required", "hidden", "default", "description", "weight",
            "group", "group_name", "group_weight", "group_collapsed",
            "owning_site", "owning_site_id", "permissions",
            "created_at", "updated_at",
        ]
        read_only_fields = ["id", "created_at", "updated_at"]

    def validate(self, attrs):
        attrs = super().validate(attrs)
        ftype = attrs.get("type", getattr(self.instance, "type", "text"))
        choices = attrs.get("choices", getattr(self.instance, "choices", None) or [])
        if ftype in ("select", "multiselect") and not choices:
            raise serializers.ValidationError(
                {"choices": "Provide at least one choice for a selection field."}
            )
        applies = attrs.get("applies_to", getattr(self.instance, "applies_to", None) or [])
        bad = [m for m in applies if m not in customizable_model_values()]
        if bad:
            raise serializers.ValidationError(
                {"applies_to": f"Unknown model(s): {', '.join(bad)}"}
            )
        if ftype == "object":
            from customization.object_registry import reference_model

            related = attrs.get(
                "related_model",
                getattr(self.instance, "related_model", "") or "",
            )
            if not related:
                raise serializers.ValidationError(
                    {"related_model": "Object fields must name a target model."}
                )
            if reference_model(related) is None:
                raise serializers.ValidationError(
                    {"related_model": f"Unknown model: {related}"}
                )
        rules = attrs.get("scope_rules", getattr(self.instance, "scope_rules", {}) or {})
        try:
            from customization.scopes import validate_scope_rules

            attrs["scope_rules"] = validate_scope_rules(rules)
        except ValueError as exc:
            raise serializers.ValidationError({"scope_rules": str(exc)})
        return attrs


# ─── Virtualization ──────────────────────────────────────────────────────────
class ClusterTypeMiniSerializer(NumIdModelSerializer):
    class Meta:
        model = ClusterType
        fields = ["id", "name", "slug"]


class ClusterTypeSerializer(NumIdModelSerializer):
    slug = serializers.SlugField(required=False, allow_blank=True)
    cluster_count = serializers.SerializerMethodField()

    def get_cluster_count(self, obj) -> int:
        v = getattr(obj, "cluster_count_annotated", None)
        return v if v is not None else _visible_count(self, obj, "clusters")

    class Meta:
        model = ClusterType
        fields = ["id", "name", "slug", "description", "cluster_count",
                  "created_at", "updated_at"]
        read_only_fields = ["id", "cluster_count", "created_at", "updated_at"]


class ClusterGroupMiniSerializer(NumIdModelSerializer):
    class Meta:
        model = ClusterGroup
        fields = ["id", "name", "slug"]


class ClusterGroupSerializer(NumIdModelSerializer):
    slug = serializers.SlugField(required=False, allow_blank=True)
    cluster_count = serializers.SerializerMethodField()

    def get_cluster_count(self, obj) -> int:
        v = getattr(obj, "cluster_count_annotated", None)
        return v if v is not None else _visible_count(self, obj, "clusters")

    class Meta:
        model = ClusterGroup
        fields = ["id", "name", "slug", "description", "cluster_count",
                  "created_at", "updated_at"]
        read_only_fields = ["id", "cluster_count", "created_at", "updated_at"]


class ClusterMiniSerializer(NumIdModelSerializer):
    status = StatusMiniSerializer(read_only=True)

    class Meta:
        model = Cluster
        fields = ["id", "name", "status"]


class ClusterSerializer(CustomFieldsSerializerMixin, DocumentCountSerializerMixin,
                        StatusSerializerMixin, TaggableSerializerMixin, NumIdModelSerializer):
    cf_model = "cluster"

    type = ClusterTypeMiniSerializer(read_only=True)
    type_id = TenantScopedPrimaryKeyRelatedField(
        source="type", queryset=ClusterType.objects.all(), write_only=True
    )
    group = ClusterGroupMiniSerializer(read_only=True)
    group_id = TenantScopedPrimaryKeyRelatedField(
        source="group", queryset=ClusterGroup.objects.all(),
        write_only=True, required=False, allow_null=True,
    )
    site = SiteMiniSerializer(read_only=True)
    site_id = TenantScopedPrimaryKeyRelatedField(
        source="site", queryset=Site.objects.all(),
        write_only=True, required=False, allow_null=True,
    )
    tags = TagSerializer(many=True, read_only=True)
    tag_ids = TenantScopedPrimaryKeyRelatedField(
        source="tags", queryset=Tag.objects.all(),
        write_only=True, required=False, many=True,
    )
    vm_count = serializers.SerializerMethodField()

    def get_vm_count(self, obj) -> int:
        # The VMs the reader may view (#438); a lone instance (a create or
        # update response) counts them.
        n = getattr(obj, "vm_count_annotated", None)
        return n if n is not None else _visible_count(self, obj, "virtual_machines")

    class Meta:
        model = Cluster
        fields = ["id", "name", "type", "type_id", "group", "group_id",
                  "site", "site_id", "apply_site_to_vms",
                  "status", "status_id",  "description",
                  "vm_count", "tags", "tag_ids", "custom_fields",
                  "created_at", "updated_at", "document_count"]
        read_only_fields = ["id", "vm_count", "created_at", "updated_at"]


class IPMiniSerializer(NumIdModelSerializer):
    class Meta:
        model = IPAddress
        fields = ["id", "ip_address", "dns_name"]


class VirtualMachineMiniSerializer(NumIdModelSerializer):
    status = StatusMiniSerializer(read_only=True)

    class Meta:
        model = VirtualMachine
        fields = ["id", "name", "status"]


class VirtualDiskSerializer(serializers.ModelSerializer):
    """A VM's virtual disk (``/api/virtual-disks/``, and nested on the VM).
    Operators author disks for an intended VM here; sync fills and prunes only
    the rows it created itself."""

    vm = VirtualMachineMiniSerializer(read_only=True)
    vm_id = TenantScopedPrimaryKeyRelatedField(
        source="vm", queryset=VirtualMachine.objects.all(), write_only=True
    )

    def validate(self, attrs):
        attrs = super().validate(attrs)
        vm = attrs.get("vm", getattr(self.instance, "vm", None))
        key = attrs.get("key", getattr(self.instance, "key", ""))
        if vm is not None and key:
            clash = VirtualDisk.objects.filter(vm=vm, key=key)
            if self.instance is not None:
                clash = clash.exclude(pk=self.instance.pk)
            if clash.exists():
                raise serializers.ValidationError(
                    {"key": f"{vm.name} already has a disk {key}."}
                )
        if self.instance is not None and "vm" in attrs and attrs["vm"].pk != self.instance.vm_id:
            raise serializers.ValidationError({"vm_id": "A disk cannot move to another VM."})
        return attrs

    class Meta:
        model = VirtualDisk
        fields = ["id", "vm", "vm_id", "key", "name", "size_gb", "storage",
                  "controller", "disk_format", "created_disk", "description",
                  "created_at", "updated_at"]
        read_only_fields = ["id", "created_disk", "created_at", "updated_at"]


class VirtualSwitchSerializer(serializers.ModelSerializer):
    """A hypervisor virtual switch. Sync-created rows are read-mostly, but an
    operator may edit/remove them."""

    cluster = ClusterMiniSerializer(read_only=True)
    cluster_id = TenantScopedPrimaryKeyRelatedField(
        source="cluster", queryset=Cluster.objects.all(),
        write_only=True, required=False, allow_null=True,
    )
    kind_display = serializers.CharField(source="get_kind_display", read_only=True)
    uplink_interfaces = serializers.SerializerMethodField()
    uplink_interface_ids = TenantScopedPrimaryKeyRelatedField(
        source="uplink_interfaces", queryset=Interface.objects.all(),
        write_only=True, required=False, many=True,
    )
    vrf = VRFMiniSerializer(read_only=True)
    vrf_id = TenantScopedPrimaryKeyRelatedField(
        source="vrf", queryset=VRF.objects.all(),
        write_only=True, required=False, allow_null=True,
    )

    @extend_schema_field(OpenApiTypes.OBJECT)
    def get_uplink_interfaces(self, obj):
        # The list prefetches them with their devices (#444).
        if "uplink_interfaces" in getattr(obj, "_prefetched_objects_cache", {}):
            rows = obj.uplink_interfaces.all()
        else:
            rows = obj.uplink_interfaces.select_related("device")
        return [
            {"id": str(i.id), "name": i.name,
             "device": {"id": str(i.device_id), "name": i.device.name}}
            for i in rows
        ]

    class Meta:
        model = VirtualSwitch
        fields = ["id", "name", "kind", "kind_display", "cluster", "cluster_id",
                  "uplinks", "uplink_interfaces", "uplink_interface_ids",
                  "mtu", "vrf", "vrf_id", "created_switch", "description",
                  "created_at", "updated_at"]
        read_only_fields = ["id", "kind_display", "created_switch",
                            "created_at", "updated_at"]


class VirtualMachineGroupMiniSerializer(NumIdModelSerializer):
    class Meta:
        model = VirtualMachineGroup
        fields = ["id", "name", "kind"]


class VirtualMachineGroupSerializer(CustomFieldsSerializerMixin, TaggableSerializerMixin,
                                    NumIdModelSerializer):
    """A vApp / resource pool / folder, as the hypervisor groups its VMs."""

    cf_model = "virtualmachinegroup"

    cluster = ClusterMiniSerializer(read_only=True)
    cluster_id = TenantScopedPrimaryKeyRelatedField(
        source="cluster", queryset=Cluster.objects.all(), write_only=True
    )
    # A group has no site of its own; it sits wherever its cluster does.
    site = SiteMiniSerializer(source="cluster.site", read_only=True)
    kind_display = serializers.CharField(
        source="get_kind_display", read_only=True
    )
    tags = TagSerializer(many=True, read_only=True)
    tag_ids = TenantScopedPrimaryKeyRelatedField(
        source="tags", queryset=Tag.objects.all(),
        write_only=True, required=False, many=True,
    )
    vm_count = serializers.SerializerMethodField()

    def get_vm_count(self, obj) -> int:
        v = getattr(obj, "vm_count_annotated", None)
        return v if v is not None else _visible_count(self, obj, "virtual_machines")

    def validate(self, attrs):
        """Name the clash on the field, rather than letting the database
        constraint surface as a generic conflict."""
        attrs = super().validate(attrs)
        cluster = attrs.get(
            "cluster", getattr(self.instance, "cluster", None)
        )
        name = attrs.get("name", getattr(self.instance, "name", ""))
        if cluster is None or not name:
            return attrs
        taken = VirtualMachineGroup.objects.filter(
            tenant=cluster.tenant, cluster=cluster, name=name
        )
        if self.instance is not None:
            taken = taken.exclude(pk=self.instance.pk)
        if taken.exists():
            raise serializers.ValidationError(
                {"name": f"{cluster.name} already has a group called {name}."}
            )
        # A group lives below one cluster. Moving it while it has members
        # would leave those VMs grouped on a cluster they do not run on.
        if self.instance is not None and cluster.pk != self.instance.cluster_id:
            stranded = self.instance.virtual_machines.exclude(cluster=cluster)
            if stranded.exists():
                raise serializers.ValidationError(
                    {"cluster_id": "Its VMs run on another cluster. Move or "
                                   "ungroup them first."}
                )
        return attrs

    class Meta:
        model = VirtualMachineGroup
        fields = ["id", "name", "kind", "kind_display", "cluster", "cluster_id",
                  "site", "description", "vm_count", "tags", "tag_ids",
                  "custom_fields", "created_at", "updated_at"]
        read_only_fields = ["id", "kind_display", "site", "vm_count",
                            "created_at", "updated_at"]


class VirtualMachineSerializer(DocumentCountSerializerMixin, TableSerializerMixin, StatusSerializerMixin, CustomFieldsSerializerMixin,
                               TaggableSerializerMixin, NumIdModelSerializer):
    cf_model = "virtualmachine"
    # Its own column, Next end of life (vm-columns.tsx).
    list_columns_exclude = ("lifecycle_next", "prtg_sync", "prtg_plan", "prtg_host",
                            "device_profiles", "local_context_data",
                            # Its own column, Vulnerabilities (#451).
                            "vulnerabilities", "vulnerability_summary",
                            # Its own column, OS last updated.
                            "os_updated_on")
    cluster = ClusterMiniSerializer(read_only=True)
    #: What the PRTG plan made of a save that changed prtg_sync; else null.
    prtg_plan = serializers.SerializerMethodField()
    software_target = serializers.SerializerMethodField()

    @extend_schema_field(SOFTWARE_TARGET_SCHEMA)
    def get_software_target(self, obj):
        return _software_target(self, obj)

    @extend_schema_field(OpenApiTypes.OBJECT)
    def get_prtg_plan(self, obj):
        return getattr(obj, "_prtg_plan", None)

    def validate_prtg_host(self, value):
        return clean_prtg_host(value)

    def validate_local_context_data(self, value):
        return _local_context_data(value)

    disks = ListedManySerializer(child=VirtualDiskSerializer(), read_only=True)
    # Detail-only tab counters (like the device page). Zero on list responses so
    # a table of VMs doesn't fire a COUNT per row.
    interface_count = serializers.SerializerMethodField()
    disk_count = serializers.SerializerMethodField()
    service_count = serializers.SerializerMethodField()
    certificate_count = serializers.SerializerMethodField()
    routing_count = serializers.SerializerMethodField()
    install_count = serializers.SerializerMethodField()
    ip_count = serializers.SerializerMethodField()
    # Device profiles in order, with their state.
    device_profiles = serializers.SerializerMethodField()

    def get_install_count(self, obj) -> int:
        """Installed software rows (#436), for the Software tab. Served from
        the viewset's annotation; a query only where the row came without it."""
        v = getattr(obj, "install_count_annotated", None)
        return v if v is not None else obj.installed_software.count()

    def get_ip_count(self, obj) -> int:
        """Every address the VM uses (api/ip_usage.py), for its IPs tab. Served
        from the viewset's annotation; a query only without it."""
        v = getattr(obj, "ip_count_annotated", None)
        if v is not None:
            return v
        from .ip_usage import address_total

        return address_total("vm", obj)

    @extend_schema_field(OpenApiTypes.OBJECT)
    def get_device_profiles(self, obj) -> list:
        return _device_profiles(self, obj)

    @detail_only(0)
    def get_routing_count(self, obj) -> int:
        """The Routing tab's count, as on the device page (#217)."""
        return (
            obj.static_routes.count() + obj.bgpinstances.count()
            + sum(i.sessions.count() for i in obj.bgpinstances.all())
            + obj.ospfinstances.count() + obj.isisinstances.count()
            + obj.eigrpinstances.count()
        )

    @detail_only(0)
    def get_interface_count(self, obj) -> int:
        return obj.interfaces.count()

    @detail_only(0)
    def get_disk_count(self, obj) -> int:
        return obj.disks.count()

    @detail_only(0)
    def get_service_count(self, obj) -> int:
        return obj.services.count()

    @detail_only(0)
    def get_certificate_count(self, obj) -> int:
        from monitoring.models import CertificateAssignment

        return CertificateAssignment.objects.filter(
            object_type="api.virtualmachine", object_id=str(obj.id)
        ).count()
    cluster_id = TenantScopedPrimaryKeyRelatedField(
        source="cluster", queryset=Cluster.objects.all(), write_only=True
    )
    group = VirtualMachineGroupMiniSerializer(read_only=True)
    group_id = TenantScopedPrimaryKeyRelatedField(
        source="group", queryset=VirtualMachineGroup.objects.all(),
        write_only=True, required=False, allow_null=True,
    )
    role = serializers.SerializerMethodField()
    platform = serializers.SerializerMethodField()
    role_id = TenantScopedPrimaryKeyRelatedField(
        source="role", queryset=DeviceRole.objects.all(),
        write_only=True, required=False, allow_null=True,
    )
    platform_id = TenantScopedPrimaryKeyRelatedField(
        source="platform", queryset=Platform.objects.all(),
        write_only=True, required=False, allow_null=True,
    )
    device = DeviceMiniSerializer(read_only=True)
    device_id = TenantScopedPrimaryKeyRelatedField(
        source="device", queryset=Device.objects.all(),
        write_only=True, required=False, allow_null=True,
    )
    site = SiteRegionMiniSerializer(read_only=True)
    site_id = TenantScopedPrimaryKeyRelatedField(
        source="site", queryset=Site.objects.all(),
        write_only=True, required=False, allow_null=True,
    )
    primary_ip = IPMiniSerializer(read_only=True)
    primary_ip_id = TenantScopedPrimaryKeyRelatedField(
        source="primary_ip", queryset=IPAddress.objects.all(),
        write_only=True, required=False, allow_null=True,
    )
    tags = TagSerializer(many=True, read_only=True)
    tag_ids = TenantScopedPrimaryKeyRelatedField(
        source="tags", queryset=Tag.objects.all(),
        write_only=True, required=False, many=True,
    )

    @extend_schema_field(OpenApiTypes.OBJECT)
    def get_role(self, obj):
        r = obj.role
        return {"id": str(r.id), "name": r.name, "slug": r.slug,
                "color": r.color, "icon": r.icon} if r else None

    @extend_schema_field(OpenApiTypes.OBJECT)
    def get_platform(self, obj):
        p = obj.platform
        if not p:
            return None
        # The OS lifecycle rides along for the overview's OS support bar,
        # as on the device's nested platform.
        return {"id": str(p.id), "name": p.name, "slug": p.slug,
                **_platform_lifecycle(p, self.context)}

    # The platform's effective end of life, for the Next end of life
    # column (#436) - the soonest end once VMs have more sources.
    lifecycle_next = serializers.SerializerMethodField()

    @extend_schema_field(LIFECYCLE_NEXT_SCHEMA)
    def get_lifecycle_next(self, obj):
        return _lifecycle_next(self, obj, device=False)

    # The day of the newest update on it, annotated by the viewset.
    os_updated_on = serializers.DateField(read_only=True, default=None)
    # Open vulnerability records (#451), as on the device row.
    vulnerabilities = serializers.SerializerMethodField()
    vulnerability_summary = serializers.SerializerMethodField()

    @extend_schema_field(VULNERABILITIES_SCHEMA)
    def get_vulnerabilities(self, obj):
        return _host_vulnerabilities(obj)

    @extend_schema_field(VULNERABILITY_SUMMARY_SCHEMA)
    def get_vulnerability_summary(self, obj):
        return _host_vulnerability_summary(obj)

    # Hypervisor-reported runtime state, annotated by the viewset. Distinct
    # from `status`, which is the operator's lifecycle field: a VM can be
    # Active and powered off at the same time. `power_state_at` ships with it
    # because a stale reading presented as live is worse than none.
    power_state = serializers.CharField(read_only=True, default=None)
    power_state_at = serializers.DateTimeField(read_only=True, default=None)
    #: Which virtualization source syncs this VM - null when nobody does.
    synced_from = serializers.CharField(read_only=True, default=None)
    synced_from_id = serializers.CharField(read_only=True, default=None)
    #: Unresolved differences between Danbyte and the hypervisor.
    drift_count = serializers.IntegerField(read_only=True, default=0)
    #: When the hypervisor stopped reporting the guest that backs this VM;
    #: null while it is present (or never synced). An intended VM keeps its
    #: tracking row, so this is how its page says "not running anywhere".
    missing_since = serializers.DateTimeField(read_only=True, default=None)

    # The Device this VM is (a virtual router), as opposed to ``device``, the
    # host it runs on. Shown only when the caller may view that device.
    represents_device = serializers.SerializerMethodField()
    represents_device_id = TenantScopedPrimaryKeyRelatedField(
        source="represents_device", queryset=Device.objects.all(),
        write_only=True, required=False, allow_null=True,
    )

    @extend_schema_field(OpenApiTypes.OBJECT)
    def get_represents_device(self, obj):
        if obj.represents_device_id is None:
            return None
        from .visible_ips import visible_children

        rows = visible_children([obj.represents_device], self.context, "device", "tenant")
        if not rows:
            return None
        d = rows[0]
        return {"id": str(d.id), "name": d.name}

    def validate_hypervisor_options(self, value):
        if value in (None, ""):
            return {}
        if not isinstance(value, dict):
            raise serializers.ValidationError("An object of option names and values.")
        return value

    def get_validators(self):
        # The conditional cluster+VMID constraint is checked in
        # _validate_intent, which names the field and the VM holding it.
        return [v for v in super().get_validators()
                if "vmid" not in (getattr(v, "fields", None) or ())]

    def _validate_intent(self, attrs):
        """The build fields' own rules: the represented device is not the
        host, is taken by one VM at most, and a VMID is unique per cluster."""
        def cur(name):
            return attrs[name] if name in attrs else getattr(self.instance, name, None)

        rep = cur("represents_device")
        if rep is not None:
            host = cur("device")
            if host is not None and host.pk == rep.pk:
                raise serializers.ValidationError(
                    {"represents_device_id": "A VM cannot be the device it runs on."}
                )
            taken = VirtualMachine.objects.filter(represents_device=rep)
            if self.instance is not None:
                taken = taken.exclude(pk=self.instance.pk)
            other = taken.first()
            if other is not None:
                raise serializers.ValidationError(
                    {"represents_device_id": f"{rep.name} is already backed by {other.name}."}
                )
        vmid, cluster = cur("vmid"), cur("cluster")
        if vmid is not None and cluster is not None:
            clash = VirtualMachine.objects.filter(cluster=cluster, vmid=vmid)
            if self.instance is not None:
                clash = clash.exclude(pk=self.instance.pk)
            other = clash.first()
            if other is not None:
                raise serializers.ValidationError(
                    {"vmid": f"{other.name} already has VMID {vmid} on {cluster.name}."}
                )

    def validate(self, attrs):
        """A VM group sits below one cluster, so a VM can only join a group on
        the cluster it runs on. Moving the VM to another cluster without
        naming a group drops the old one rather than refusing the move."""
        attrs = super().validate(attrs)
        self._validate_intent(attrs)
        from .software_target import mark_manual

        mark_manual(attrs, self.instance)
        cluster = attrs.get("cluster", getattr(self.instance, "cluster", None))
        if "group" in attrs:
            group = attrs["group"]
            if group is not None and cluster is not None \
                    and group.cluster_id != cluster.pk:
                raise serializers.ValidationError(
                    {"group_id": f"{group.name} is a group on another cluster."}
                )
        elif self.instance is not None and "cluster" in attrs:
            current = self.instance.group
            if current is not None and current.cluster_id != cluster.pk:
                attrs["group"] = None
        return attrs

    class Meta:
        model = VirtualMachine
        list_serializer_class = _VMListSerializer
        fields = ["id", "name", "cluster", "cluster_id", "group", "group_id",
                  "role", "role_id", "platform", "platform_id", "lifecycle_next",
                  "vulnerabilities", "vulnerability_summary", "os_updated_on", "device",
                  "device_id",
                  "site", "site_id", "status", "status_id",
                  "power_state", "power_state_at",
                  "synced_from", "synced_from_id", "drift_count",
                  "vcpus", "memory_mb", "disk_gb", "disks",
                  "intended", "represents_device", "represents_device_id",
                  "vmid", "cpu_type", "sockets", "image", "storage",
                  "hypervisor_options", "missing_since", "local_context_data",
                  "software_version", "software_target", "software_version_seen_at",
                  "software_version_source",
                  "interface_count", "disk_count", "service_count",
                  "certificate_count", "routing_count", "install_count",
                  "ip_count",
                  "device_profiles", "primary_ip", "primary_ip_id", "description",
                  "tags", "tag_ids", "custom_fields", "prtg_sync", "prtg_plan", "prtg_host",
                  "scan_exempt", "created_at", "updated_at", "document_count"]
        # scan_exempt: set through /api/discovery/exempt/ (#451).
        read_only_fields = ["id", "power_state", "power_state_at", "scan_exempt",
                            "synced_from", "synced_from_id", "drift_count",
                            "missing_since",
                            "software_version_seen_at", "software_version_source",
                            "created_at", "updated_at"]


class VMInterfaceSerializer(CustomFieldsSerializerMixin, TaggableSerializerMixin,
                            NumIdModelSerializer):
    cf_model = "vminterface"

    vm = VirtualMachineMiniSerializer(read_only=True)
    vm_id = TenantScopedPrimaryKeyRelatedField(
        source="vm", queryset=VirtualMachine.objects.all(), write_only=True
    )
    vlan = VLANMiniSerializer(read_only=True)
    vlan_id = TenantScopedPrimaryKeyRelatedField(
        source="vlan", queryset=VLAN.objects.all(),
        write_only=True, required=False, allow_null=True,
    )
    mode_display = serializers.CharField(source="get_mode_display", read_only=True)
    parent = serializers.SerializerMethodField()
    parent_id = TenantScopedPrimaryKeyRelatedField(
        source="parent", queryset=VMInterface.objects.all(),
        write_only=True, required=False, allow_null=True,
    )

    @extend_schema_field(OpenApiTypes.OBJECT)
    def get_parent(self, obj):
        return (
            {"id": str(obj.parent_id), "name": obj.parent.name}
            if obj.parent_id
            else None
        )

    def get_validators(self):
        # The conditional vm+index constraint is checked in validate, which
        # names the field and the NIC holding the slot.
        return [v for v in super().get_validators()
                if "index" not in (getattr(v, "fields", None) or ())]

    def validate(self, attrs):
        attrs = super().validate(attrs)
        # The hypervisor slot (netN) is one NIC's per VM.
        index = attrs["index"] if "index" in attrs else getattr(self.instance, "index", None)
        if index is not None:
            vm = attrs.get("vm", getattr(self.instance, "vm", None))
            clash = VMInterface.objects.filter(vm=vm, index=index)
            if self.instance is not None:
                clash = clash.exclude(pk=self.instance.pk)
            other = clash.first() if vm is not None else None
            if other is not None:
                raise serializers.ValidationError(
                    {"index": f"{other.name} already uses index {index}."}
                )
        # Nesting stays inside one VM and never loops: wg0 over eth0 is the
        # point; eth0 over wg0 over eth0 is a render-breaking cycle.
        parent = attrs.get("parent", getattr(self.instance, "parent", None))
        if parent is not None:
            vm = attrs.get("vm", getattr(self.instance, "vm", None))
            if vm is not None and parent.vm_id != vm.id:
                raise serializers.ValidationError(
                    {"parent_id": "Parent must be an interface on the same VM."}
                )
            if self.instance is not None:
                seen = {self.instance.pk}
                node = parent
                while node is not None:
                    if node.pk in seen:
                        raise serializers.ValidationError(
                            {"parent_id": "That would create a loop."}
                        )
                    seen.add(node.pk)
                    node = node.parent
        return attrs

    tagged_vlans = VLANMiniSerializer(many=True, read_only=True)
    tagged_vlan_ids = TenantScopedPrimaryKeyRelatedField(
        source="tagged_vlans", queryset=VLAN.objects.all(),
        write_only=True, required=False, many=True,
    )
    vrf = VRFMiniSerializer(read_only=True)
    vrf_id = TenantScopedPrimaryKeyRelatedField(
        source="vrf", queryset=VRF.objects.all(),
        write_only=True, required=False, allow_null=True,
    )
    tags = TagSerializer(many=True, read_only=True)
    tag_ids = TenantScopedPrimaryKeyRelatedField(
        source="tags", queryset=Tag.objects.all(),
        write_only=True, required=False, many=True,
    )
    ip_addresses = serializers.SerializerMethodField()
    circuit_termination = serializers.SerializerMethodField()

    @extend_schema_field(OpenApiTypes.OBJECT)
    def get_circuit_termination(self, obj):
        """The circuit end landing on this interface (#432), when the caller
        may view that end - ``{id, side, circuit: {id, cid}}`` or null."""
        from .visible_ips import visible_children

        rows = visible_children(
            obj.circuit_terminations, self.context,
            "circuittermination", "circuit__tenant",
        )
        if not rows:
            return None
        t = rows[0]
        return {"id": str(t.id), "side": t.term_side,
                "circuit": {"id": str(t.circuit_id), "cid": t.circuit.cid}}

    @extend_schema_field(serializers.ListField())
    def get_ip_addresses(self, obj):
        # Same rule as InterfaceSerializer: the caller's viewable addresses in
        # the VM's tenant, prefetched per page by the viewset.
        from .visible_ips import assigned_ips

        return [
            {"id": str(ip.id), "ip_address": ip.ip_address}
            for ip in assigned_ips(
                obj, self.context, "assigned_vm_interface", obj.vm.tenant_id
            )
        ]

    class Meta:
        model = VMInterface
        fields = ["id", "vm", "vm_id", "name", "enabled", "kind",
                  "index", "model", "bridge", "firewall",
                  "parent", "parent_id", "mac_address", "snmp_name",
                  "sync_ignore_ips",
                  "mtu", "speed", "description", "ip_addresses",
                  "circuit_termination",
                  "vlan", "vlan_id", "mode", "mode_display",
                  "tagged_vlans", "tagged_vlan_ids", "vrf", "vrf_id",
                  "tags", "tag_ids", "custom_fields",
                  "created_at", "updated_at"]
        read_only_fields = ["id", "ip_addresses", "mode_display",
                            "created_at", "updated_at"]


# ─── Racks ───────────────────────────────────────────────────────────────────
class RackRoleMiniSerializer(NumIdModelSerializer):
    class Meta:
        model = RackRole
        fields = ["id", "name", "slug", "color"]


class RackRoleSerializer(NumIdModelSerializer):
    slug = serializers.SlugField(required=False, allow_blank=True)
    rack_count = serializers.SerializerMethodField()

    def get_rack_count(self, obj) -> int:
        v = getattr(obj, "rack_count_annotated", None)
        return v if v is not None else _visible_count(self, obj, "racks")

    class Meta:
        model = RackRole
        fields = ["id", "name", "slug", "color", "description", "rack_count",
                  "created_at", "updated_at"]
        read_only_fields = ["id", "rack_count", "created_at", "updated_at"]


class RackTypeAccessorySerializer(serializers.ModelSerializer):
    """Factory-fitted 0U gear on a rack model (vertical PDU strips). The
    device type must be 0U - accessories side-mount, they never take units."""

    rack_type_id = TenantScopedPrimaryKeyRelatedField(
        source="rack_type", queryset=RackType.objects.all(), write_only=True
    )
    device_type = serializers.SerializerMethodField()
    device_type_id = TenantScopedPrimaryKeyRelatedField(
        source="device_type", queryset=DeviceType.objects.all(), write_only=True
    )

    @extend_schema_field(OpenApiTypes.OBJECT)
    def get_device_type(self, obj):
        dt = obj.device_type
        return {
            "id": str(dt.id),
            "name": dt.name,
            "manufacturer": dt.manufacturer.name if dt.manufacturer else None,
            "u_height": dt.u_height,
        }

    def validate(self, attrs):
        attrs = super().validate(attrs)
        dt = attrs.get("device_type", getattr(self.instance, "device_type", None))
        if dt is not None and dt.u_height != 0:
            raise serializers.ValidationError(
                {"device_type_id":
                 "Accessories side-mount on a rail: pick a 0U device type."}
            )
        return attrs

    class Meta:
        model = RackTypeAccessory
        fields = ["id", "rack_type_id", "device_type", "device_type_id",
                  "label", "mount", "face", "mount_offset_mm", "mount_span_u",
                  "order", "created_at", "updated_at"]
        read_only_fields = ["id", "created_at", "updated_at"]


class RackKitMiniSerializer(serializers.ModelSerializer):
    class Meta:
        model = RackKit
        fields = ["id", "vendor", "name", "frame"]


#: The Look fields a rack type and a rack carry (api.rack_look), as the
#: serializers list them.
RACK_LOOK_FIELDS = ["frame", "rail_front_mm", "rail_depth_mm", "front_door", "rear_door", "hinge",
                    "side_panels", "top", "base", "colour", "kit", "kit_id",
                    "blanking_fill"]


class RackLookSerializerMixin(serializers.Serializer):
    """The Look fields (api.rack_look): a colour named or hex, a kit of the
    active tenant's."""

    kit = RackKitMiniSerializer(read_only=True)
    kit_id = TenantScopedPrimaryKeyRelatedField(
        source="kit", queryset=RackKit.objects.all(),
        write_only=True, required=False, allow_null=True,
    )

    def validate_colour(self, value):
        from .rack_look import clean_colour

        if value in (None, ""):
            if isinstance(self.instance, RackType) or (
                    self.instance is None and self.Meta.model is RackType):
                raise serializers.ValidationError("Pick a color.")
            return None
        try:
            return clean_colour(value)
        except ValueError as exc:
            raise serializers.ValidationError(str(exc)) from exc

    def check_posts(self, attrs):
        """Where the posts stand, when this write moves them or changes what
        they are measured by: a row saved before is left alone."""
        from .rack_look import check_posts, kit_inset_mm

        inst = self.instance
        is_rack = self.Meta.model is Rack

        def now(name):
            return attrs[name] if name in attrs else getattr(inst, name, None)

        moving = ("rail_front_mm", "rail_depth_mm", "rail_limits", "rack_type")
        if not any(f in attrs and (inst is None or attrs[f] != getattr(inst, f, None))
                   for f in moving):
            return
        if is_rack and now("rail_front_mm") is None and now("rail_depth_mm") is None:
            return  # Both are the type's own.
        rt = now("rack_type") if is_rack else None

        def used(name):
            v = now(name)
            return v if v is not None or rt is None else getattr(rt, name, None)

        errors = check_posts(
            front=used("rail_front_mm"),
            depth=None if used("frame") == "2-post" else used("rail_depth_mm"),
            limits=getattr(rt, "rail_limits", None) if is_rack else now("rail_limits"),
            outer_mm=used("outer_depth_mm"), inset_mm=kit_inset_mm(used("kit")))
        if errors:
            raise serializers.ValidationError(errors)


class RackTypeMiniSerializer(NumIdModelSerializer):
    """Picker/embed shape. Carries the full dimension set so the rack form
    can pre-fill client-side - the rack stays the source of truth - and the
    Look a rack inherits from it."""

    manufacturer = serializers.SerializerMethodField()
    kit = RackKitMiniSerializer(read_only=True)

    @extend_schema_field(OpenApiTypes.OBJECT)
    def get_manufacturer(self, obj):
        m = obj.manufacturer
        return {"id": str(m.id), "name": m.name} if m else None

    class Meta:
        model = RackType
        fields = ["id", "name", "manufacturer", "width", "u_height",
                  "starting_unit", "desc_units", "outer_width_mm",
                  "outer_depth_mm", "max_weight", "max_weight_unit",
                  "max_power_w", "cooling_capability", "cooling_capacity_w",
                  *(f for f in RACK_LOOK_FIELDS if f != "kit_id"), "rail_limits"]


class RackTypeSerializer(RackLookSerializerMixin, TaggableSerializerMixin,
                         NumIdModelSerializer):
    manufacturer = ManufacturerMiniSerializer(read_only=True)
    manufacturer_id = TenantScopedPrimaryKeyRelatedField(
        source="manufacturer", queryset=Manufacturer.objects.all(),
        write_only=True, required=False, allow_null=True,
    )
    tags = TagSerializer(many=True, read_only=True)
    tag_ids = TenantScopedPrimaryKeyRelatedField(
        source="tags", queryset=Tag.objects.all(),
        write_only=True, required=False, many=True,
    )
    accessories = RackTypeAccessorySerializer(many=True, read_only=True)
    rack_count = serializers.SerializerMethodField()

    def get_rack_count(self, obj) -> int:
        v = getattr(obj, "rack_count_annotated", None)
        return v if v is not None else _visible_count(self, obj, "racks")

    def validate_rail_limits(self, value):
        from .rack_look import clean_rail_limits

        try:
            return clean_rail_limits(value)
        except ValueError as exc:
            raise serializers.ValidationError(str(exc)) from exc

    def validate(self, attrs):
        attrs = super().validate(attrs)
        self.check_posts(attrs)
        return attrs

    class Meta:
        model = RackType
        fields = ["id", "name", "manufacturer", "manufacturer_id",
                  "width", "u_height", "starting_unit", "desc_units",
                  "outer_width_mm", "outer_depth_mm",
                  "max_weight", "max_weight_unit", "max_power_w",
                  "cooling_capability", "cooling_capacity_w", "description",
                  *RACK_LOOK_FIELDS, "rail_limits",
                  "accessories", "rack_count",
                  "tags", "tag_ids", "created_at", "updated_at"]
        read_only_fields = ["id", "accessories", "rack_count",
                            "created_at", "updated_at"]


class RackMoveSerializer(serializers.Serializer):
    """Where ``POST /api/racks/<id>/move/`` takes a rack and its devices
    (#394): a site of the active tenant, and optionally a location in it."""

    site_id = TenantScopedPrimaryKeyRelatedField(source="site", queryset=Site.objects.all())
    location_id = TenantScopedPrimaryKeyRelatedField(
        source="location", queryset=Location.objects.all(),
        required=False, allow_null=True,
    )

    def validate(self, attrs):
        attrs = super().validate(attrs)
        site, location = attrs["site"], attrs.get("location")
        rack = self.context.get("rack")
        if rack is not None and site.pk == rack.site_id:
            raise serializers.ValidationError({"site_id": "The rack is already at this site."})
        if location is not None and location.site_id != site.pk:
            raise serializers.ValidationError(
                {"location_id": "Pick a location within the new site."})
        return attrs


class RackMiniSerializer(NumIdModelSerializer):
    class Meta:
        model = Rack
        fields = ["id", "name", "u_height", "starting_unit", "desc_units"]


class RackSerializer(CustomFieldsSerializerMixin, RackLookSerializerMixin, StatusSerializerMixin,
                     TaggableSerializerMixin, NumIdModelSerializer):
    cf_model = "rack"

    # The power and cooling roll-ups and the two port rows are sets of
    # figures the rack page draws, not one value a column can show;
    # max_weight_kg repeats Max weight in kg for the load bar (see
    # api.list_fields).
    list_columns_exclude = (
        "power", "cooling", "max_weight_kg", "ports", "panel_ports", "look",
        # Overrides: null reads as blank but draws the type's (``look``).
        "frame", "rail_front_mm", "rail_depth_mm", "front_door", "rear_door", "hinge",
        "side_panels", "top", "base", "colour", "kit", "blanking_fill",
    )
    site = SiteRegionMiniSerializer(read_only=True)
    site_id = TenantScopedPrimaryKeyRelatedField(
        source="site", queryset=Site.objects.all(), write_only=True
    )
    role = RackRoleMiniSerializer(read_only=True)
    role_id = TenantScopedPrimaryKeyRelatedField(
        source="role", queryset=RackRole.objects.all(),
        write_only=True, required=False, allow_null=True,
    )
    rack_type = RackTypeMiniSerializer(read_only=True)
    rack_type_id = TenantScopedPrimaryKeyRelatedField(
        source="rack_type", queryset=RackType.objects.all(),
        write_only=True, required=False, allow_null=True,
    )
    # Create-only opt-in: stamp the rack type's accessories as side-mounted
    # devices named "{rack}-{label}". Ignored on update (re-stamping an
    # existing rack would duplicate its strips).
    create_accessories = serializers.BooleanField(
        write_only=True, required=False, default=False
    )
    location = serializers.SerializerMethodField()
    location_id = TenantScopedPrimaryKeyRelatedField(
        source="location", queryset=Location.objects.all(),
        write_only=True, required=False, allow_null=True,
    )
    room = serializers.SerializerMethodField()
    room_id = TenantScopedPrimaryKeyRelatedField(
        source="room", queryset=Room.objects.all(),
        write_only=True, required=False, allow_null=True,
    )
    tags = TagSerializer(many=True, read_only=True)
    tag_ids = TenantScopedPrimaryKeyRelatedField(
        source="tags", queryset=Tag.objects.all(),
        write_only=True, required=False, many=True,
    )
    device_count = serializers.SerializerMethodField()
    used_units = serializers.SerializerMethodField()
    document_count = serializers.SerializerMethodField()
    look = serializers.SerializerMethodField()

    @extend_schema_field(OpenApiTypes.OBJECT)
    def get_look(self, obj):
        """The Look the rack is drawn with (api.rack_look.resolve): its own
        value, else its type's, else the default; ``inherited`` names the
        fields not set on the rack."""
        from .rack_look import resolve

        look = resolve(obj)
        kit = look["kit"]
        look["kit"] = RackKitMiniSerializer(kit).data if kit is not None else None
        return look

    @extend_schema_field(OpenApiTypes.OBJECT)
    def get_location(self, obj):
        l = obj.location
        return {"id": str(l.id), "name": l.name} if l else None

    @extend_schema_field(OpenApiTypes.OBJECT)
    def get_room(self, obj):
        return room_ref(obj.room)

    def validate(self, attrs):
        attrs = super().validate(attrs)
        reconcile_room(attrs, self.instance, self.context.get("request"))
        self.check_posts(attrs)
        # A rack's location must live in the rack's site.
        location = attrs.get("location", getattr(self.instance, "location", None))
        site = attrs.get("site", getattr(self.instance, "site", None))
        if location is not None and site is not None \
                and location.site_id != site.id:
            raise serializers.ValidationError(
                {"location_id": "Pick a location within the rack's site."}
            )
        inst = self.instance
        if inst is not None:
            from . import rack_units

            units = (attrs.get("starting_unit", inst.starting_unit),
                     attrs.get("u_height", inst.u_height))
            moved = site is not None and site.pk != inst.site_id
            if units != (inst.starting_unit, inst.u_height) or moved:
                # Locked like a placement locks it: a device being placed
                # meanwhile is committed and seen here, or waits (#376).
                rack_units.lock_rack(inst)
            if units != (inst.starting_unit, inst.u_height):
                field = "u_height" if units[1] != inst.u_height else "starting_unit"
                rack_units.check_units(inst, *units, field=field)
            if moved:
                # Its devices are at its site (#377): they leave before it moves.
                n = inst.devices.count()
                if n:
                    raise serializers.ValidationError({"site_id": (
                        f"{n} device{'s are' if n != 1 else ' is'} in it, at its site"
                        " - move them out first."
                    )})
        return attrs

    def create(self, validated_data):
        stamp = validated_data.pop("create_accessories", False)
        rack_type = validated_data.get("rack_type")
        if stamp and rack_type is not None:
            # Authorize BEFORE creating anything: stamping writes Devices, so
            # a caller without device-add scope at the rack's site must get a
            # clean 403 with no partial rack left behind.
            self._assert_can_stamp_devices(validated_data.get("site"))
        with transaction.atomic():
            rack = super().create(validated_data)
            if stamp and rack.rack_type_id:
                self._stamp_accessories(rack)
        return rack

    def update(self, instance, validated_data):
        validated_data.pop("create_accessories", None)
        return super().update(instance, validated_data)

    def _assert_can_stamp_devices(self, site):
        from rest_framework.exceptions import PermissionDenied

        from auth_api import rbac

        request = self.context.get("request")
        user = getattr(request, "user", None) if request else None
        if user is None or not getattr(user, "is_authenticated", False):
            raise PermissionDenied("Authentication required.")
        if user.is_superuser:
            return
        from api.views import _get_active_tenant

        tenant = _get_active_tenant(request)
        # None = unrestricted; set() = no device-add grant at all;
        # {ids} = site-scoped - the rack's site must be inside the scope.
        scope = rbac.site_scope(user, tenant, "device", "add")
        if scope is None:
            return
        if site is not None and site.pk in scope:
            return
        raise PermissionDenied(
            "Stamping accessories requires permission to add devices "
            "at the rack's site."
        )

    def _stamp_accessories(self, rack):
        """One side-mounted 0U device per accessory, named {rack}-{label}
        (deduped with -2/-3… against the tenant's device names). Components
        materialise from the type's templates - a PDU gets its outlets."""
        for acc in rack.rack_type.accessories.select_related("device_type").all():
            base = f"{rack.name}-{acc.label}"
            name, n = base, 2
            while Device.objects.filter(tenant=rack.tenant, name=name).exists():
                name = f"{base}-{n}"
                n += 1
            device = Device.objects.create(
                tenant=rack.tenant,
                name=name,
                site=rack.site,
                location=rack.location,
                rack=rack,
                device_type=acc.device_type,
                mount=acc.mount,
                face=acc.face,
                mount_offset_mm=acc.mount_offset_mm,
                mount_span_u=acc.mount_span_u,
            )
            materialize_device_components(device)

    # The list viewset prefetches ``devices`` (with their type, ports and an
    # outlet count) and annotates ``document_n``; every figure below reads
    # those so a page costs a fixed number of queries. Chaining a fresh
    # ``.select_related()`` / ``.filter()`` onto ``obj.devices`` would bypass
    # the prefetch and query per rack again (#188).
    def get_device_count(self, obj) -> int:
        return len(obj.devices.all())

    def get_document_count(self, obj) -> int:
        n = getattr(obj, "document_n", None)
        if n is not None:
            return n
        return Document.objects.filter(
            object_type="api.rack", object_id=obj.id
        ).count()

    def get_used_units(self, obj) -> int:
        # Distinct units occupied by any device (api.capacity).
        return used_units(obj.devices.all())

    total_weight_kg = serializers.SerializerMethodField()
    max_weight_kg = serializers.SerializerMethodField()

    def get_total_weight_kg(self, obj) -> float:
        # Sum of the racked devices' type weights, normalised to kg. Devices
        # whose type has no weight contribute 0 - the UI notes the count.
        total = 0.0
        for d in obj.devices.all():
            dt = d.device_type
            kg = weight_kg(dt.weight, dt.weight_unit) if dt else None
            if kg:
                total += kg
        return round(total, 2)

    def get_max_weight_kg(self, obj) -> float | None:
        return weight_kg(obj.max_weight, obj.max_weight_unit)

    power = serializers.SerializerMethodField()

    @extend_schema_field(OpenApiTypes.OBJECT)
    def get_power(self, obj):
        """Rack power rollup - supply from the primary feeds (else the PDUs'
        rating), demand from the racked devices' draws
        (api.capacity.rack_power)."""
        return rack_power(obj)

    cooling = serializers.SerializerMethodField()
    cooling_free_w = serializers.SerializerMethodField()

    @extend_schema_field(OpenApiTypes.OBJECT)
    def get_cooling(self, obj):
        """Heat load against the rack's cooling capacity, and the devices its
        capability does not take (api.capacity.rack_cooling, #434)."""
        return rack_cooling(obj)

    def get_cooling_free_w(self, obj) -> int | None:
        """Capacity less the allocated heat, in watts; null without a
        capacity - from the same figure as ``cooling``, so the two never
        disagree. ``?cooling_free_w_gte=`` filters the list on its SQL twin
        (api.capacity.cooling_free_annotation)."""
        figure = rack_cooling(obj)
        if figure["supply"] is None:
            return None
        return figure["available_w"] - figure["heat_allocated_w"]

    # ``?include=ports`` (#247): the viewset splits the page's counted ports
    # in one go (api.capacity.rack_port_split) and hands them in as the
    # ``rack_ports`` context; without it both read null.
    ports = serializers.SerializerMethodField()
    panel_ports = serializers.SerializerMethodField()

    def _port_split(self, obj):
        figures = self.context.get("rack_ports")
        return figures.get(obj.pk) if figures is not None else None

    @extend_schema_field(OpenApiTypes.OBJECT)
    def get_ports(self, obj):
        """Counted interfaces of the rack's devices that are not patch panels:
        total, connected, reserved, free, marked."""
        split = self._port_split(obj)
        return split["ports"] if split else None

    @extend_schema_field(OpenApiTypes.OBJECT)
    def get_panel_ports(self, obj):
        """Front ports, and the counted ports of patch-panel devices."""
        split = self._port_split(obj)
        return split["panel_ports"] if split else None

    class Meta:
        model = Rack
        fields = ["id", "numid", "name", "facility_id", "site", "site_id", "role",
                  "role_id", "rack_type", "rack_type_id", "create_accessories",
                  "status", "status_id", "location", "location_id", "room", "room_id",
                  "width", "u_height",
                  "outer_width_mm", "outer_depth_mm",
                  "max_weight", "max_weight_unit", "max_power_w",
                  "cooling_capability", "cooling_capacity_w",
                  "total_weight_kg", "max_weight_kg", "power",
                  "cooling", "cooling_free_w",
                  "starting_unit", "desc_units", "description",
                  *RACK_LOOK_FIELDS, "look",
                  "device_count", "used_units", "ports", "panel_ports", "document_count",
                  "tags", "tag_ids", "custom_fields", "created_at", "updated_at"]
        read_only_fields = ["id", "numid", "device_count", "used_units",
                            "document_count", "created_at", "updated_at"]


# ─── Cabinets (#277) ─────────────────────────────────────────────────────────
class CabinetRoleMiniSerializer(NumIdModelSerializer):
    class Meta:
        model = CabinetRole
        fields = ["id", "name", "slug", "color"]


class CabinetRoleSerializer(NumIdModelSerializer):
    slug = serializers.SlugField(required=False, allow_blank=True)
    cabinet_count = serializers.SerializerMethodField()

    def get_cabinet_count(self, obj) -> int:
        v = getattr(obj, "cabinet_count_annotated", None)
        return v if v is not None else _visible_count(self, obj, "cabinets")

    class Meta:
        model = CabinetRole
        fields = ["id", "name", "slug", "color", "description", "cabinet_count",
                  "created_at", "updated_at"]
        read_only_fields = ["id", "cabinet_count", "created_at", "updated_at"]


def _check_cabinet_sizes(attrs, instance) -> None:
    """The mounting plate fits in the box, where both sizes are given."""
    errors = {}
    for inner, outer, word in (("inner_width_mm", "outer_width_mm", "Narrower"),
                               ("inner_height_mm", "outer_height_mm", "Shorter")):
        i = attrs.get(inner, getattr(instance, inner, None))
        o = attrs.get(outer, getattr(instance, outer, None))
        if i is not None and o is not None and o < i:
            errors[outer] = f"{word} than the mounting plate ({i} mm)."
    if errors:
        raise serializers.ValidationError(errors)


class DinRailSerializer(serializers.ModelSerializer):
    """One rail as its parent's ``rails`` list carries it. On a write, ``id``
    names a rail of the parent to keep; an item without one is a new rail."""

    id = serializers.UUIDField(required=False)
    label = serializers.CharField(max_length=32)
    x_mm = serializers.DecimalField(max_digits=6, decimal_places=1, min_value=0,
                                    max_value=5000, coerce_to_string=False)
    y_mm = serializers.DecimalField(max_digits=6, decimal_places=1, min_value=0,
                                    max_value=5000, coerce_to_string=False)
    length_mm = serializers.DecimalField(max_digits=6, decimal_places=1, min_value=10,
                                         max_value=5000, coerce_to_string=False)

    class Meta:
        model = DinRail
        fields = ["id", "label", "profile", "x_mm", "y_mm", "length_mm"]
        # Labels are unique per parent; the whole set is checked by its parent.
        validators = []


class DinRailTemplateSerializer(DinRailSerializer):
    class Meta(DinRailSerializer.Meta):
        model = DinRailTemplate


class CabinetDuctSerializer(serializers.ModelSerializer):
    """One wiring duct as its parent's ``ducts`` list carries it, written as
    a rail is: ``id`` names a duct to keep, an item without one is new.
    ``x_mm`` and ``y_mm`` are the duct's top-left corner."""

    id = serializers.UUIDField(required=False)
    label = serializers.CharField(max_length=32)
    x_mm = serializers.DecimalField(max_digits=6, decimal_places=1, min_value=0,
                                    max_value=5000, coerce_to_string=False)
    y_mm = serializers.DecimalField(max_digits=6, decimal_places=1, min_value=0,
                                    max_value=5000, coerce_to_string=False)
    length_mm = serializers.DecimalField(max_digits=6, decimal_places=1, min_value=10,
                                         max_value=5000, coerce_to_string=False)
    width_mm = serializers.DecimalField(max_digits=5, decimal_places=1, min_value=10,
                                        max_value=500, coerce_to_string=False, required=False)
    depth_mm = serializers.DecimalField(max_digits=5, decimal_places=1, min_value=10,
                                        max_value=500, coerce_to_string=False, required=False)

    class Meta:
        model = CabinetDuct
        fields = ["id", "label", "orientation", "x_mm", "y_mm", "length_mm", "width_mm",
                  "depth_mm", "slotted", "lid"]
        # Labels are unique per parent; the whole set is checked by its parent.
        validators = []


class CabinetDuctTemplateSerializer(CabinetDuctSerializer):
    class Meta(CabinetDuctSerializer.Meta):
        model = CabinetDuctTemplate


class CabinetHoleSerializer(serializers.ModelSerializer):
    """One cable hole as its parent's ``holes`` list carries it, written as a
    rail is: ``id`` names a hole to keep, an item without one is new.
    ``along_mm`` and ``across_mm`` are the middle of the hole; a round hole
    has its diameter in ``width_mm`` and no ``height_mm``."""

    id = serializers.UUIDField(required=False)
    label = serializers.CharField(max_length=32)
    along_mm = serializers.DecimalField(max_digits=6, decimal_places=1, min_value=0,
                                        max_value=5000, coerce_to_string=False)
    across_mm = serializers.DecimalField(max_digits=6, decimal_places=1, min_value=0,
                                         max_value=5000, coerce_to_string=False)
    width_mm = serializers.DecimalField(max_digits=6, decimal_places=1, min_value=1,
                                        max_value=5000, coerce_to_string=False, required=False)
    height_mm = serializers.DecimalField(max_digits=6, decimal_places=1, min_value=1,
                                         max_value=5000, coerce_to_string=False, required=False,
                                         allow_null=True)

    class Meta:
        model = CabinetHole
        fields = ["id", "label", "side", "shape", "along_mm", "across_mm", "width_mm",
                  "height_mm"]
        # Labels are unique per parent; the whole set is checked by its parent.
        validators = []


class CabinetHoleTemplateSerializer(CabinetHoleSerializer):
    class Meta(CabinetHoleSerializer.Meta):
        model = CabinetHoleTemplate


def _own_rows(items, key, instance, stored, word, fields, defaults) -> None:
    """The ids in a sent set name rows of this parent (``stored``), once
    each; on create they name nothing and are dropped. A field an item leaves
    out keeps the row's value; a new row takes the default, or needs it (a
    PATCH lets a list's items through without their required fields)."""
    from . import din

    rows = {r.id: r for r in stored} if instance is not None else {}
    errors, seen = [{} for _ in items], set()
    for i, item in enumerate(items):
        if instance is None:
            item.pop("id", None)
        rid = item.get("id")
        if rid is not None:
            if rid not in rows:
                errors[i]["id"] = [f"Not one of these {word}s."]
            elif rid in seen:
                errors[i]["id"] = [f"This {word} is listed twice."]
            seen.add(rid)
        for f in fields:
            if f in item or errors[i].get("id"):
                continue
            if rid in rows:
                item[f] = getattr(rows[rid], f)
            elif f in defaults:
                item[f] = defaults[f]
            else:
                errors[i][f] = ["This field is required."]
    if any(errors):
        raise serializers.ValidationError({key: din.by_position(errors)})


def _check_duct_set(attrs, key, rails_key, instance) -> None:
    """Check the wiring ducts a cabinet (``ducts``) or type
    (``duct_templates``) will have after this write, against its plate, its
    rails and the devices on them - whenever one of those changes."""
    from . import cabinet_ducts, din

    def get(f):
        return attrs.get(f, getattr(instance, f, None))

    width, height = get("inner_width_mm"), get("inner_height_mm")
    if width is None or height is None:
        return
    items = attrs.get(key)
    if items is not None:
        _own_rows(items, key, instance, getattr(instance, key).all() if instance else (),
                  "duct", cabinet_ducts.DUCT_FIELDS, cabinet_ducts.DUCT_DEFAULTS)
    elif instance is None or not any(
            f in attrs for f in (rails_key, "inner_width_mm", "inner_height_mm",
                                 "outer_depth_mm")):
        return
    ducts = items if items is not None else cabinet_ducts.rows(getattr(instance, key).all())
    if not ducts:
        return
    rails = attrs.get(rails_key)
    sent_rails = rails is not None
    if rails is None:
        rails = [{"id": r.id, **din.as_dict(r)} for r in getattr(instance, rails_key).all()] \
            if instance else []
    cabinet_ducts.check(
        ducts, width, height, get("outer_depth_mm"), rails=rails,
        bodies=cabinet_ducts.bodies(instance, rails) if isinstance(instance, Cabinet) else (),
        key=key if items is not None else None, rails_key=rails_key if sent_rails else None,
    )


def _check_hole_set(attrs, key, instance) -> None:
    """Check the cable holes a cabinet (``holes``) or type
    (``hole_templates``) will have after this write, against its sides."""
    from . import cabinet_holes

    def get(f):
        return attrs.get(f, getattr(instance, f, None))

    items = attrs.get(key)
    if get("inner_width_mm") is None or get("inner_height_mm") is None:
        return
    if items is not None:
        _own_rows(items, key, instance, getattr(instance, key).all() if instance else (),
                  "hole", cabinet_holes.HOLE_FIELDS, cabinet_holes.HOLE_DEFAULTS)
    elif instance is None or not any(f in attrs for f in CABINET_SIZE_FIELDS):
        return
    holes = items if items is not None else [
        cabinet_holes.as_dict(h) for h in getattr(instance, key).all()]
    cabinet_holes.check(holes, {f: get(f) for f in CABINET_SIZE_FIELDS},
                        key=key if items is not None else None)


# A plate size that no longer fits the stored rails is the field to fix.
_PLATE_AXES = {"x": "inner_width_mm", "y": "inner_height_mm"}


def _check_rail_set(attrs, key, instance, stored, width, height) -> None:
    """Check the rails a cabinet or type will have after this write.

    ``key`` holds the sent set, if any: its ids must name the parent's rails
    (``stored``), and on create they name nothing and are dropped. Without
    a sent set, the stored rails must still fit a changed plate."""
    from . import din

    if width is None or height is None:
        return
    items = attrs.get(key)
    if items is None:
        if instance is not None and any(f in attrs for f in _PLATE_AXES.values()):
            din.check_fit([din.as_dict(r) for r in stored], width, height,
                          field_for_axis=_PLATE_AXES)
        return
    _own_rows(items, key, instance, stored, "rail", din.RAIL_FIELDS, {"profile": "ts35"})
    try:
        din.check_fit(items, width, height)
    except serializers.ValidationError as exc:
        raise serializers.ValidationError({key: exc.detail["rails"]}) from None


class CabinetTypeMiniSerializer(NumIdModelSerializer):
    """Picker/embed shape, with the sizes a new cabinet copies."""

    manufacturer = serializers.SerializerMethodField()

    @extend_schema_field(OpenApiTypes.OBJECT)
    def get_manufacturer(self, obj):
        m = obj.manufacturer
        return {"id": str(m.id), "name": m.name} if m else None

    class Meta:
        model = CabinetType
        fields = ["id", "name", "manufacturer", *CABINET_SIZE_FIELDS]


class CabinetTypeSerializer(TaggableSerializerMixin, NumIdModelSerializer):
    manufacturer = ManufacturerMiniSerializer(read_only=True)
    manufacturer_id = TenantScopedPrimaryKeyRelatedField(
        source="manufacturer", queryset=Manufacturer.objects.all(),
        write_only=True, required=False, allow_null=True,
    )
    tags = TagSerializer(many=True, read_only=True)
    tag_ids = TenantScopedPrimaryKeyRelatedField(
        source="tags", queryset=Tag.objects.all(),
        write_only=True, required=False, many=True,
    )
    cabinet_count = serializers.SerializerMethodField()
    rail_templates = DinRailTemplateSerializer(many=True, required=False)
    duct_templates = CabinetDuctTemplateSerializer(many=True, required=False)
    hole_templates = CabinetHoleTemplateSerializer(many=True, required=False)

    def get_cabinet_count(self, obj) -> int:
        v = getattr(obj, "cabinet_count_annotated", None)
        return v if v is not None else _visible_count(self, obj, "cabinets")

    def validate(self, attrs):
        attrs = super().validate(attrs)
        _check_cabinet_sizes(attrs, self.instance)
        _check_rail_set(
            attrs, "rail_templates", self.instance,
            self.instance.rail_templates.all() if self.instance else (),
            attrs.get("inner_width_mm", getattr(self.instance, "inner_width_mm", None)),
            attrs.get("inner_height_mm", getattr(self.instance, "inner_height_mm", None)),
        )
        _check_duct_set(attrs, "duct_templates", "rail_templates", self.instance)
        _check_hole_set(attrs, "hole_templates", self.instance)
        return attrs

    def create(self, validated_data):
        from . import cabinet_ducts, cabinet_holes, din

        rails = validated_data.pop("rail_templates", None)
        ducts = validated_data.pop("duct_templates", None)
        holes = validated_data.pop("hole_templates", None)
        cabinet_type = super().create(validated_data)
        if rails:
            din.save_rails(cabinet_type.rail_templates, rails)
        if ducts:
            cabinet_ducts.save(cabinet_type, "duct_templates", ducts, log=False)
        if holes:
            cabinet_holes.save(cabinet_type, "hole_templates", holes, log=False)
        return cabinet_type

    def update(self, instance, validated_data):
        from audit.bulk import log_rail_change

        from . import cabinet_ducts, cabinet_holes, din

        rails = validated_data.pop("rail_templates", None)
        ducts = validated_data.pop("duct_templates", None)
        holes = validated_data.pop("hole_templates", None)
        instance = super().update(instance, validated_data)
        if rails is not None:
            old = din.summaries(instance.rail_templates.all())
            din.save_rails(instance.rail_templates, rails)
            log_rail_change(instance, old, din.summaries(instance.rail_templates.all()))
        if ducts is not None:
            cabinet_ducts.save(instance, "duct_templates", ducts)
        if holes is not None:
            cabinet_holes.save(instance, "hole_templates", holes)
        return instance

    class Meta:
        model = CabinetType
        fields = ["id", "name", "manufacturer", "manufacturer_id",
                  *CABINET_SIZE_FIELDS, "rail_templates", "duct_templates", "hole_templates",
                  "description", "cabinet_count",
                  "tags", "tag_ids", "created_at", "updated_at"]
        read_only_fields = ["id", "cabinet_count", "created_at", "updated_at"]


class CabinetMiniSerializer(NumIdModelSerializer):
    site = serializers.SerializerMethodField()

    @extend_schema_field(OpenApiTypes.OBJECT)
    def get_site(self, obj):
        return {"id": str(obj.site_id), "name": obj.site.name}

    class Meta:
        model = Cabinet
        fields = ["id", "name", "site", *CABINET_SIZE_FIELDS]


class CabinetSerializer(StatusSerializerMixin, CustomFieldsSerializerMixin,
                        TaggableSerializerMixin, NumIdModelSerializer):
    cf_model = "cabinet"
    site = SiteRegionMiniSerializer(read_only=True)
    site_id = TenantScopedPrimaryKeyRelatedField(
        source="site", queryset=Site.objects.all(), write_only=True
    )
    location = serializers.SerializerMethodField()
    location_id = TenantScopedPrimaryKeyRelatedField(
        source="location", queryset=Location.objects.all(),
        write_only=True, required=False, allow_null=True,
    )
    room = serializers.SerializerMethodField()
    room_id = TenantScopedPrimaryKeyRelatedField(
        source="room", queryset=Room.objects.all(),
        write_only=True, required=False, allow_null=True,
    )
    role = CabinetRoleMiniSerializer(read_only=True)
    role_id = TenantScopedPrimaryKeyRelatedField(
        source="role", queryset=CabinetRole.objects.all(),
        write_only=True, required=False, allow_null=True,
    )
    cabinet_type = CabinetTypeMiniSerializer(read_only=True)
    cabinet_type_id = TenantScopedPrimaryKeyRelatedField(
        source="cabinet_type", queryset=CabinetType.objects.all(),
        write_only=True, required=False, allow_null=True,
    )
    tags = TagSerializer(many=True, read_only=True)
    tag_ids = TenantScopedPrimaryKeyRelatedField(
        source="tags", queryset=Tag.objects.all(),
        write_only=True, required=False, many=True,
    )
    document_count = serializers.SerializerMethodField()
    device_count = serializers.SerializerMethodField()
    rails = DinRailSerializer(many=True, required=False)
    ducts = CabinetDuctSerializer(many=True, required=False)
    holes = CabinetHoleSerializer(many=True, required=False)

    @extend_schema_field(OpenApiTypes.OBJECT)
    def get_location(self, obj):
        loc = obj.location
        return {"id": str(loc.id), "name": loc.name} if loc else None

    @extend_schema_field(OpenApiTypes.OBJECT)
    def get_room(self, obj):
        return room_ref(obj.room)

    def get_document_count(self, obj) -> int:
        n = getattr(obj, "document_n", None)
        if n is not None:
            return n
        return Document.objects.filter(object_type="api.cabinet", object_id=obj.id).count()

    def get_device_count(self, obj) -> int:
        n = getattr(obj, "device_n", None)
        return n if n is not None else _visible_count(self, obj, "devices")

    def validate(self, attrs):
        attrs = super().validate(attrs)
        reconcile_room(attrs, self.instance, self.context.get("request"))
        location = attrs.get("location", getattr(self.instance, "location", None))
        site = attrs.get("site", getattr(self.instance, "site", None))
        if location is not None and site is not None and location.site_id != site.id:
            raise serializers.ValidationError(
                {"location_id": "Pick a location within the cabinet's site."}
            )
        name = attrs.get("name", getattr(self.instance, "name", None))
        if site is not None and name:
            clash = Cabinet.objects.filter(site=site, name=name)
            if self.instance is not None:
                clash = clash.exclude(pk=self.instance.pk)
            if clash.exists():
                raise serializers.ValidationError(
                    {"name": "A cabinet with this name already exists at this site."}
                )
        if self.instance is None:
            # A new cabinet of a type starts with the type's sizes; sizes sent
            # with it win, a cleared one (null) included.
            cabinet_type = attrs.get("cabinet_type")
            if cabinet_type is not None:
                for f in CABINET_SIZE_FIELDS:
                    if f not in attrs:
                        attrs[f] = getattr(cabinet_type, f)
            missing = {
                f: "This field is required."
                for f in ("inner_width_mm", "inner_height_mm") if attrs.get(f) is None
            }
            if missing:
                raise serializers.ValidationError(missing)
            # ...and its rails, unless rails are sent with it.
            if cabinet_type is not None and "rails" not in attrs:
                from . import din

                templates = [din.as_dict(t) for t in cabinet_type.rail_templates.all()]
                din.check_fit(templates, attrs["inner_width_mm"], attrs["inner_height_mm"],
                              field_for_axis=_PLATE_AXES)
                attrs["rails"] = templates
        _check_cabinet_sizes(attrs, self.instance)
        _check_rail_set(
            attrs, "rails", self.instance,
            self.instance.rails.all() if self.instance else (),
            attrs.get("inner_width_mm", getattr(self.instance, "inner_width_mm", None)),
            attrs.get("inner_height_mm", getattr(self.instance, "inner_height_mm", None)),
        )
        if self.instance is not None:
            from . import din

            # Locked in the request's transaction, which saves the rails: a
            # device placed on one meanwhile is seen, or waits (#310).
            if "rails" in attrs or "ducts" in attrs:
                locked = din.lock_rails(self.instance)
                if "rails" in attrs:
                    din.check_rail_devices(attrs["rails"], locked)
            # Its devices are at its site (#277): they move out before it moves.
            site = attrs.get("site")
            if site is not None and site.pk != self.instance.site_id:
                n = self.instance.devices.count()
                if n:
                    raise serializers.ValidationError({"site_id": (
                        f"{n} device{'s are' if n != 1 else ' is'} in it, at its site"
                        " - move them out first."
                    )})
        cabinet_type = attrs.get("cabinet_type") if self.instance is None else None
        if cabinet_type is not None and "ducts" not in attrs:
            # A new cabinet starts with its type's wiring ducts too; a clash
            # is with the sizes or rails sent, not with ducts nobody sent.
            from . import cabinet_ducts

            attrs["ducts"] = [cabinet_ducts.as_dict(t) for t in cabinet_type.duct_templates.all()]
            cabinet_ducts.check(
                attrs["ducts"], attrs["inner_width_mm"], attrs["inner_height_mm"],
                attrs.get("outer_depth_mm"), rails=attrs.get("rails", []), rails_key="rails")
        else:
            _check_duct_set(attrs, "ducts", "rails", self.instance)
        if cabinet_type is not None and "holes" not in attrs:
            # And with its type's cable holes.
            from . import cabinet_holes

            attrs["holes"] = [cabinet_holes.as_dict(t) for t in cabinet_type.hole_templates.all()]
            cabinet_holes.check(attrs["holes"],
                                {f: attrs.get(f) for f in CABINET_SIZE_FIELDS})
        else:
            _check_hole_set(attrs, "holes", self.instance)
        return attrs

    def create(self, validated_data):
        from . import cabinet_ducts, cabinet_holes, din

        rails = validated_data.pop("rails", None)
        ducts = validated_data.pop("ducts", None)
        holes = validated_data.pop("holes", None)
        cabinet = super().create(validated_data)
        if rails:
            din.save_rails(cabinet.rails, rails)
        if ducts:
            cabinet_ducts.save(cabinet, "ducts", ducts, log=False)
        if holes:
            cabinet_holes.save(cabinet, "holes", holes, log=False)
        return cabinet

    def update(self, instance, validated_data):
        from audit.bulk import log_rail_change

        from . import cabinet_ducts, cabinet_holes, din

        rails = validated_data.pop("rails", None)
        ducts = validated_data.pop("ducts", None)
        holes = validated_data.pop("holes", None)
        instance = super().update(instance, validated_data)
        if rails is not None:
            old = din.summaries(instance.rails.all())
            din.save_rails(instance.rails, rails)
            log_rail_change(instance, old, din.summaries(instance.rails.all()))
        if ducts is not None:
            cabinet_ducts.save(instance, "ducts", ducts)
        if holes is not None:
            cabinet_holes.save(instance, "holes", holes)
        return instance

    class Meta:
        model = Cabinet
        fields = ["id", "name", "facility_id", "site", "site_id",
                  "location", "location_id", "room", "room_id", "role", "role_id",
                  "cabinet_type", "cabinet_type_id", "status", "status_id",
                  *CABINET_SIZE_FIELDS, "rails", "ducts", "holes", "description", "document_count",
                  "device_count",
                  "tags", "tag_ids", "custom_fields", "created_at", "updated_at"]
        read_only_fields = ["id", "document_count", "device_count", "created_at",
                            "updated_at"]
        # Filled from the cabinet type on create (see validate).
        extra_kwargs = {
            "inner_width_mm": {"required": False},
            "inner_height_mm": {"required": False},
        }
        # The name per site is checked in validate(), with a message that
        # names the clash; the constraint still guards the table.
        validators = []


# ─── Device roles + platforms ────────────────────────────────────────────────
class DeviceRoleMiniSerializer(NumIdModelSerializer):
    class Meta:
        model = DeviceRole
        fields = ["id", "name", "slug", "color", "icon", "is_patch_panel", "has_fov",
                  "default_mount"]


class DeviceRolePickerSerializer(OwningSiteSerializerMixin, DeviceRoleMiniSerializer):
    """``?picker=1``: the mini shape plus its scope, so a picker tells a
    global role from a site's local one."""

    class Meta(DeviceRoleMiniSerializer.Meta):
        fields = [*DeviceRoleMiniSerializer.Meta.fields, "owning_site"]


class DeviceRoleSerializer(OwningSiteSerializerMixin, ObjectPermsSerializerMixin,
                           TaggableSerializerMixin, CustomFieldsSerializerMixin,
                           NumIdModelSerializer):
    cf_model = "devicerole"
    slug = serializers.SlugField(required=False, allow_blank=True)
    config_template = serializers.SerializerMethodField()
    config_template_id = TenantScopedPrimaryKeyRelatedField(
        source="config_template", queryset=ExportTemplate.objects.all(),
        write_only=True, required=False, allow_null=True,
    )
    device_count = serializers.SerializerMethodField()
    vm_count = serializers.SerializerMethodField()
    tags = TagSerializer(many=True, read_only=True)
    tag_ids = TenantScopedPrimaryKeyRelatedField(
        source="tags", queryset=Tag.objects.all(),
        write_only=True, required=False, many=True,
    )

    @extend_schema_field(OpenApiTypes.OBJECT)
    def get_config_template(self, obj):
        t = obj.config_template
        return {"id": str(t.id), "name": t.name} if t else None

    # The list annotates both counts (#444); a bare instance counts.
    def get_device_count(self, obj) -> int:
        n = getattr(obj, "device_count_annotated", None)
        return n if n is not None else _visible_count(self, obj, "devices")

    def get_vm_count(self, obj) -> int:
        n = getattr(obj, "vm_count_annotated", None)
        return n if n is not None else _visible_count(self, obj, "virtual_machines")

    class Meta:
        model = DeviceRole
        fields = ["id", "name", "slug", "color", "icon", "is_patch_panel",
                  "has_fov", "default_mount", "topology_photo_size",
                  "description", "custom_fields", "tags", "tag_ids",
                  "config_template", "config_template_id",
                  "device_count", "vm_count", "owning_site", "owning_site_id",
                  "permissions", "created_at", "updated_at"]
        read_only_fields = ["id", "device_count", "vm_count",
                            "created_at", "updated_at"]


class PlatformGroupMiniSerializer(NumIdModelSerializer):
    class Meta:
        model = PlatformGroup
        fields = ["id", "name", "slug"]


class PlatformGroupSerializer(NumIdModelSerializer):
    slug = serializers.SlugField(required=False, allow_blank=True)
    parent = PlatformGroupMiniSerializer(read_only=True)
    parent_id = TenantScopedPrimaryKeyRelatedField(
        source="parent", queryset=PlatformGroup.objects.all(),
        write_only=True, required=False, allow_null=True,
    )
    platform_count = serializers.SerializerMethodField()
    child_count = serializers.SerializerMethodField()

    def get_platform_count(self, obj) -> int:
        v = getattr(obj, "platform_count_annotated", None)
        return v if v is not None else _visible_count(self, obj, "platforms")

    def get_child_count(self, obj) -> int:
        v = getattr(obj, "child_count_annotated", None)
        return v if v is not None else _visible_count(self, obj, "children")

    def validate_parent_id(self, value):
        if value and self.instance:
            node = value
            while node is not None:
                if node.pk == self.instance.pk:
                    raise serializers.ValidationError(
                        "This would create a cycle."
                    )
                node = node.parent
        return value

    class Meta:
        model = PlatformGroup
        fields = ["id", "name", "slug", "parent", "parent_id", "description",
                  "platform_count", "child_count", "created_at", "updated_at"]
        read_only_fields = ["id", "platform_count", "child_count",
                            "created_at", "updated_at"]


class PlatformMiniSerializer(OwningSiteSerializerMixin, NumIdModelSerializer):
    """The ``?picker=1`` shape, with its scope (Global or a site's local)."""

    lifecycle_state = serializers.ReadOnlyField()

    class Meta:
        model = Platform
        fields = ["id", "name", "slug",
                  "release_date", "end_of_support", "lifecycle_state", "owning_site"]


class PlatformSerializer(OwningSiteSerializerMixin, ObjectPermsSerializerMixin,
                         TaggableSerializerMixin, NumIdModelSerializer):
    slug = serializers.SlugField(required=False, allow_blank=True)
    group = PlatformGroupMiniSerializer(read_only=True)
    group_id = TenantScopedPrimaryKeyRelatedField(
        source="group", queryset=PlatformGroup.objects.all(),
        write_only=True, required=False, allow_null=True,
    )
    manufacturer = ManufacturerMiniSerializer(read_only=True)
    manufacturer_id = TenantScopedPrimaryKeyRelatedField(
        source="manufacturer", queryset=Manufacturer.objects.all(),
        write_only=True, required=False, allow_null=True,
    )
    config_template = serializers.SerializerMethodField()
    config_template_id = TenantScopedPrimaryKeyRelatedField(
        source="config_template", queryset=ExportTemplate.objects.all(),
        write_only=True, required=False, allow_null=True,
    )
    device_count = serializers.SerializerMethodField()
    tags = TagSerializer(many=True, read_only=True)
    tag_ids = TenantScopedPrimaryKeyRelatedField(
        source="tags", queryset=Tag.objects.all(),
        write_only=True, required=False, many=True,
    )

    @extend_schema_field(OpenApiTypes.OBJECT)
    def get_config_template(self, obj):
        t = obj.config_template
        return {"id": str(t.id), "name": t.name} if t else None

    # The viewset annotates both counts; a bare instance (create/update) counts.
    def get_device_count(self, obj) -> int:
        n = getattr(obj, "device_count_annotated", None)
        return n if n is not None else _visible_count(self, obj, "devices")

    vm_count = serializers.SerializerMethodField()

    def get_vm_count(self, obj) -> int:
        n = getattr(obj, "vm_count_annotated", None)
        return n if n is not None else _visible_count(self, obj, "virtual_machines")

    lifecycle_state = serializers.ReadOnlyField()
    eol = serializers.SerializerMethodField()
    # The dates the OS lifecycle bar reads: entered wins, else the
    # end-of-life mapping while the feature is on (and which one it was).
    effective_release = serializers.SerializerMethodField()
    effective_end = serializers.SerializerMethodField()
    effective_source = serializers.SerializerMethodField()
    # The OS lifecycle column already draws them.
    list_columns_exclude = ("effective_release", "effective_end", "effective_source")

    @extend_schema_field(OpenApiTypes.OBJECT)
    def get_eol(self, obj):
        return _eol_payload(obj, self.context)

    def _effective(self, obj):
        from compliance.eol import effective_of

        return effective_of(obj, _eol_config(self.context))

    @extend_schema_field(OpenApiTypes.DATE)
    def get_effective_release(self, obj):
        return self._effective(obj).start

    @extend_schema_field(OpenApiTypes.DATE)
    def get_effective_end(self, obj):
        return self._effective(obj).end

    @extend_schema_field(OpenApiTypes.STR)
    def get_effective_source(self, obj) -> str | None:
        return self._effective(obj).source

    class Meta:
        model = Platform
        fields = ["id", "name", "slug", "group", "group_id",
                  "manufacturer", "manufacturer_id",
                  "config_template", "config_template_id", "target_version",
                  "version_pattern", "license", "purl_template", "cpe_template",
                  "description", "tags", "tag_ids", *LIFECYCLE_FIELDS,
                  "eol", "effective_release", "effective_end", "effective_source",
                  "device_count", "vm_count", "owning_site", "owning_site_id",
                  "permissions", "created_at", "updated_at"]
        read_only_fields = ["id", "device_count", "vm_count", "lifecycle_state", "eol",
                            "created_at", "updated_at"]


# ─── Services ────────────────────────────────────────────────────────────────
# ─── Services ────────────────────────────────────────────────────────────────

class ProtocolPortsSerializerMixin:
    """Validation for the per-protocol port map shared by services, service
    templates and device-type services.

    ``ports`` stays required and single-protocol - that is what most services
    are, and every existing client writes it. ``protocol_ports`` is the
    optional richer form for a service that answers on more than one protocol
    (DNS on TCP 53 *and* UDP 53); when given, it wins, and the model mirrors
    its first block back onto ``protocol``/``ports``.
    """

    def _clean_ports(self, value, label="Ports"):
        if not isinstance(value, list) or not value:
            raise serializers.ValidationError(f"{label}: list at least one port.")
        out = []
        for p in value:
            if isinstance(p, bool) or not isinstance(p, int) or not (
                1 <= p <= 65535
            ):
                raise serializers.ValidationError(f"{label} must be 1-65535.")
            if p not in out:
                out.append(p)
        return out

    def validate_ports(self, value):
        return self._clean_ports(value)

    def validate_protocol_ports(self, value):
        if value in (None, ""):
            return {}
        if not isinstance(value, dict):
            raise serializers.ValidationError(
                'protocol_ports must be an object, e.g. {"tcp": [53], "udp": [53]}.'
            )
        valid = {p for p, _ in Service.PROTOCOL_CHOICES}
        out = {}
        for proto, ports in value.items():
            if proto not in valid:
                raise serializers.ValidationError(
                    f"Unknown protocol '{proto}'. Use one of: "
                    + ", ".join(sorted(valid))
                    + "."
                )
            cleaned = self._clean_ports(ports, label=f"{proto.upper()} ports")
            out[proto] = cleaned
        if not out:
            raise serializers.ValidationError("List at least one port.")
        return out


class ServiceSerializer(CustomFieldsSerializerMixin, ProtocolPortsSerializerMixin, TaggableSerializerMixin, NumIdModelSerializer):
    cf_model = "service"

    protocol_display = serializers.CharField(
        source="get_protocol_display", read_only=True
    )
    device = serializers.SerializerMethodField()
    virtual_machine = serializers.SerializerMethodField()
    ip_address = serializers.SerializerMethodField()
    device_id = TenantScopedPrimaryKeyRelatedField(
        source="device", queryset=Device.objects.all(),
        write_only=True, required=False, allow_null=True,
    )
    virtual_machine_id = TenantScopedPrimaryKeyRelatedField(
        source="virtual_machine", queryset=VirtualMachine.objects.all(),
        write_only=True, required=False, allow_null=True,
    )
    ip_address_id = TenantScopedPrimaryKeyRelatedField(
        source="ip_address", queryset=IPAddress.objects.all(),
        write_only=True, required=False, allow_null=True,
    )
    tags = TagSerializer(many=True, read_only=True)
    tag_ids = TenantScopedPrimaryKeyRelatedField(
        source="tags", queryset=Tag.objects.all(),
        write_only=True, required=False, many=True,
    )
    # Ports actually scheduled right now - 0 with monitored=True means no target
    # IP yet (set the service's IP or the parent's primary IP).
    check_count = serializers.SerializerMethodField()
    # What its checks found: the worst status, and each port. Null while it is
    # not monitored or nothing has been scheduled for it.
    check_state = serializers.SerializerMethodField()

    @extend_schema_field(OpenApiTypes.OBJECT)
    def get_check_state(self, obj):
        from monitoring.service_checks import service_states

        rows = getattr(self.parent, "instance", None) if self.parent else None
        if not isinstance(rows, (list, tuple)):
            return service_states([obj]).get(obj.id)
        # A list: asked once for the page.
        if getattr(self, "_states", None) is None:
            self._states = service_states(rows)
        return self._states.get(obj.id)

    # What answers on it, for a caller who may see installed software.
    software = serializers.SerializerMethodField()
    # Where it came from and when a scan last saw its port (discovery.seen):
    # ``source`` (manual, discovery), ``last_seen``, ``closed``.
    seen = serializers.SerializerMethodField()

    @extend_schema_field(OpenApiTypes.OBJECT)
    def get_device(self, obj):
        d = obj.device
        return {"id": str(d.id), "name": d.name} if d else None

    @extend_schema_field(OpenApiTypes.OBJECT)
    def get_virtual_machine(self, obj):
        v = obj.virtual_machine
        return {"id": str(v.id), "name": v.name} if v else None

    @extend_schema_field(OpenApiTypes.OBJECT)
    def get_ip_address(self, obj):
        ip = obj.ip_address
        return {"id": str(ip.id), "ip_address": ip.ip_address} if ip else None

    @extend_schema_field(OpenApiTypes.OBJECT)
    def get_software(self, obj):
        request = self.context.get("request")
        if request is None:
            return []
        if "_sees_software" not in self.context:
            from auth_api import rbac

            self.context["_sees_software"] = request.user.is_superuser or rbac.has_action(
                request.user, obj.tenant, "installedsoftware", "view")
        if not self.context["_sees_software"]:
            return []
        return [{"id": str(i.pk), "name": i.application.name, "version": i.version}
                for i in obj.software.all()]

    @extend_schema_field(OpenApiTypes.OBJECT)
    def get_seen(self, obj):
        # One read for the page, on its first row.
        known = self.context.setdefault("_service_seen", {})
        if obj.pk not in known:
            from discovery.seen import of_services

            page = self.parent.instance if self.parent is not None else None
            page = page if isinstance(page, list) and obj in page else [obj]
            known.update(of_services(obj.tenant, page))
        return known[obj.pk]

    def get_check_count(self, obj) -> int:
        # Prefetched in ServiceViewSet.get_queryset - len() avoids a per-row query.
        return len(obj.check_assignments.all())

    class Meta:
        model = Service
        fields = ["id", "name", "protocol", "protocol_display", "ports",
                  "protocol_ports",
                  "device", "device_id", "virtual_machine", "virtual_machine_id",
                  "ip_address", "ip_address_id", "monitored", "check_count",
                  "check_state", "software", "seen", "description",
                  "tags", "tag_ids", "custom_fields", "created_at", "updated_at"]
        read_only_fields = ["id", "check_count", "created_at", "updated_at"]


# ─── NAT rules (#151) ────────────────────────────────────────────────────────

#: "", "443" or "8000-8100". Anything else is a typo, and a typo in a port
#: range is the kind that reads fine and means nothing.
_PORT_SPEC = re.compile(r"^\d{1,5}(-\d{1,5})?$")


def _clean_port_spec(value, field):
    value = (value or "").strip()
    if not value:
        return ""
    if not _PORT_SPEC.match(value):
        raise serializers.ValidationError(
            {field: "Use a port (443) or an inclusive range (8000-8100)."}
        )
    parts = [int(p) for p in value.split("-")]
    for p in parts:
        if not 1 <= p <= 65535:
            raise serializers.ValidationError(
                {field: "Ports run from 1 to 65535."}
            )
    if len(parts) == 2 and parts[0] > parts[1]:
        raise serializers.ValidationError(
            {field: "The range starts above where it ends."}
        )
    return value


def _port_span(value):
    """How many ports a spec covers - 0 for blank."""
    if not value:
        return 0
    parts = [int(p) for p in value.split("-")]
    return 1 if len(parts) == 1 else parts[1] - parts[0] + 1


class NATRuleSerializer(
    CustomFieldsSerializerMixin, StatusSerializerMixin,
    TaggableSerializerMixin, NumIdModelSerializer,
):
    cf_model = "natrule"

    kind_display = serializers.CharField(
        source="get_kind_display", read_only=True
    )
    protocol_display = serializers.CharField(
        source="get_protocol_display", read_only=True
    )
    device = DeviceMiniSerializer(read_only=True)
    device_id = TenantScopedPrimaryKeyRelatedField(
        source="device", queryset=Device.objects.all(),
        write_only=True, required=False, allow_null=True,
    )
    external_ip = IPMiniSerializer(read_only=True)
    external_ip_id = TenantScopedPrimaryKeyRelatedField(
        source="external_ip", queryset=IPAddress.objects.all(),
        write_only=True, required=False, allow_null=True,
    )
    internal_ip = IPMiniSerializer(read_only=True)
    internal_ip_id = TenantScopedPrimaryKeyRelatedField(
        source="internal_ip", queryset=IPAddress.objects.all(),
        write_only=True, required=False, allow_null=True,
    )
    source_ip = IPMiniSerializer(read_only=True)
    source_ip_id = TenantScopedPrimaryKeyRelatedField(
        source="source_ip", queryset=IPAddress.objects.all(),
        write_only=True, required=False, allow_null=True,
    )
    source_prefix = PrefixMiniSerializer(read_only=True)
    source_prefix_id = TenantScopedPrimaryKeyRelatedField(
        source="source_prefix", queryset=Prefix.objects.all(),
        write_only=True, required=False, allow_null=True,
    )
    out_interface = serializers.SerializerMethodField()
    out_interface_id = TenantScopedPrimaryKeyRelatedField(
        source="out_interface", queryset=Interface.objects.all(),
        write_only=True, required=False, allow_null=True,
    )
    tags = TagSerializer(many=True, read_only=True)
    tag_ids = TenantScopedPrimaryKeyRelatedField(
        source="tags", queryset=Tag.objects.all(),
        write_only=True, required=False, many=True,
    )

    @extend_schema_field(OpenApiTypes.OBJECT)
    def get_out_interface(self, obj):
        i = obj.out_interface if obj.out_interface_id else None
        return {"id": str(i.id), "name": i.name} if i is not None else None

    def validate_external_ports(self, value):
        return _clean_port_spec(value, "external_ports")

    def validate_internal_ports(self, value):
        return _clean_port_spec(value, "internal_ports")

    def validate(self, attrs):
        attrs = super().validate(attrs)
        get = lambda f: attrs.get(f, getattr(self.instance, f, None))  # noqa: E731

        out = get("out_interface")
        if out is not None:
            device = get("device")
            if device is None or out.device_id != device.id:
                raise serializers.ValidationError(
                    {"out_interface_id": "Pick a port on the rule's device."}
                )

        proto = get("protocol")
        ext, internal = get("external_ports") or "", get("internal_ports") or ""
        if proto in ("icmp", "any") and (ext or internal):
            raise serializers.ValidationError(
                {"protocol": f"{proto.upper()} carries no ports - clear them "
                             "or pick TCP, UDP or TCP/UDP."}
            )
        # A range on one side and a single port on the other is a rule that
        # cannot be written on any firewall. Ranges must line up 1:1.
        if _port_span(ext) > 1 and _port_span(internal) > 1:
            if _port_span(ext) != _port_span(internal):
                raise serializers.ValidationError(
                    {"internal_ports": "The two ranges cover a different "
                                       "number of ports."}
                )
        elif _port_span(ext) > 1 and _port_span(internal) == 1:
            raise serializers.ValidationError(
                {"internal_ports": "An external range needs an internal range "
                                   "of the same size, or no internal port."}
            )
        return attrs

    class Meta:
        model = NATRule
        fields = ["id", "numid", "name", "kind", "kind_display",
                  "protocol", "protocol_display",
                  "device", "device_id",
                  "external_ip", "external_ip_id", "external_ports",
                  "internal_ip", "internal_ip_id", "internal_ports",
                  "source_ip", "source_ip_id",
                  "source_prefix", "source_prefix_id",
                  "out_interface", "out_interface_id",
                  "status", "status_id", "description",
                  "tags", "tag_ids", "custom_fields",
                  "created_at", "updated_at"]
        read_only_fields = ["id", "numid", "created_at", "updated_at"]


# ─── Service templates (reusable service definitions) ────────────────────────
class ServiceTemplateMiniSerializer(NumIdModelSerializer):
    class Meta:
        model = ServiceTemplate
        fields = ["id", "name", "protocol", "ports", "protocol_ports"]


class ServiceTemplateSerializer(CustomFieldsSerializerMixin, ProtocolPortsSerializerMixin, NumIdModelSerializer):
    cf_model = "servicetemplate"

    slug = serializers.SlugField(required=False, allow_blank=True)
    protocol_display = serializers.CharField(
        source="get_protocol_display", read_only=True
    )
    # Required so the "at least one port" rule can't be bypassed by omitting
    # the field (model default=list would otherwise let it slip through).
    ports = serializers.JSONField(required=True)
    tags = TagSerializer(many=True, read_only=True)
    tag_ids = TenantScopedPrimaryKeyRelatedField(
        source="tags", queryset=Tag.objects.all(),
        write_only=True, required=False, many=True,
    )
    # The software behind the service (#436).
    application = serializers.SerializerMethodField()
    application_id = TenantScopedPrimaryKeyRelatedField(
        source="application", queryset=Application.objects.all(),
        write_only=True, required=False, allow_null=True,
    )

    @extend_schema_field(OpenApiTypes.OBJECT)
    def get_application(self, obj):
        a = obj.application
        return {"id": str(a.id), "name": a.name} if a else None

    class Meta:
        model = ServiceTemplate
        fields = ["id", "name", "slug", "protocol", "protocol_display", "ports",
                  "protocol_ports", "application", "application_id",
                  "description", "tags", "tag_ids", "custom_fields",
                  "created_at", "updated_at"]
        read_only_fields = ["id", "created_at", "updated_at"]


class DeviceTypeServiceSerializer(ProtocolPortsSerializerMixin, NumIdModelSerializer):
    """A service defined on a device type - materialises a Service onto every
    new device of the type. ``?device_type=`` scoped, like the component
    templates."""

    protocol_display = serializers.CharField(
        source="get_protocol_display", read_only=True
    )
    ports = serializers.JSONField(required=True)
    device_type_id = TenantScopedPrimaryKeyRelatedField(
        source="device_type", queryset=DeviceType.objects.all(), write_only=True,
    )

    class Meta:
        model = DeviceTypeService
        fields = ["id", "device_type_id", "name", "protocol", "protocol_display",
                  "ports", "protocol_ports", "monitor", "description",
                  "created_at", "updated_at"]
        read_only_fields = ["id", "created_at", "updated_at"]


# ─── IP ranges ───────────────────────────────────────────────────────────────
class IPRangeSerializer(StatusSerializerMixin, CustomFieldsSerializerMixin, TaggableSerializerMixin, NumIdModelSerializer):
    cf_model = "iprange"

    vrf = VRFMiniSerializer(read_only=True)
    prefix = PrefixMiniSerializer(read_only=True)
    role = IPRoleMiniSerializer(read_only=True)
    tags = TagSerializer(many=True, read_only=True)
    family = serializers.IntegerField(read_only=True, allow_null=True)
    size = serializers.IntegerField(read_only=True, allow_null=True)

    vrf_id = TenantScopedPrimaryKeyRelatedField(
        source="vrf", queryset=VRF.objects.all(),
        write_only=True, required=False, allow_null=True,
    )
    prefix_id = TenantScopedPrimaryKeyRelatedField(
        source="prefix", queryset=Prefix.objects.all(),
        write_only=True, required=False, allow_null=True,
    )
    role_id = TenantScopedPrimaryKeyRelatedField(
        source="role", queryset=IPRole.objects.all(),
        write_only=True, required=False, allow_null=True,
    )
    tag_ids = TenantScopedPrimaryKeyRelatedField(
        source="tags", queryset=Tag.objects.all(),
        write_only=True, required=False, many=True,
    )

    def validate(self, attrs):
        attrs = super().validate(attrs)
        import ipaddress as _ip

        start = attrs.get("start_address", getattr(self.instance, "start_address", None))
        end = attrs.get("end_address", getattr(self.instance, "end_address", None))
        if start and end:
            try:
                s, e = _ip.ip_address(start), _ip.ip_address(end)
            except ValueError:
                raise serializers.ValidationError("Invalid IP address.")
            if s.version != e.version:
                raise serializers.ValidationError(
                    "Start and end must be the same IP family."
                )
            if int(e) < int(s):
                raise serializers.ValidationError(
                    "End address must not be before the start address."
                )
        # A range under a prefix lives in that prefix's VRF - keep them in sync
        # (mirrors IPAddress, which denormalises vrf from its prefix).
        prefix = attrs.get("prefix", getattr(self.instance, "prefix", None))
        if prefix is not None:
            attrs["vrf"] = prefix.vrf
        # Inside its prefix, and clear of every other range in the VRF
        # (#379). Checked when the span, prefix or VRF changes, so a range
        # saved before the check still saves from its form (#389).
        placed = _changes(
            self.instance, attrs, "start_address", "end_address", norm=_ip_norm
        ) or _changes(self.instance, attrs, "prefix", "vrf")
        if start and end and placed:
            self._check_placement(attrs, start, end, prefix)
        return attrs

    def _check_placement(self, attrs, start, end, prefix):
        from api.views import _get_active_tenant

        if self.instance is not None:
            tenant_id = self.instance.tenant_id
        else:
            request = self.context.get("request")
            tenant = _get_active_tenant(request) if request is not None else None
            tenant_id = getattr(tenant, "id", None)
        # A detached copy: the instance itself is only written by save().
        probe = IPRange(
            start_address=start, end_address=end, prefix=prefix,
            vrf=attrs.get("vrf", getattr(self.instance, "vrf", None)),
        )
        if self.instance is not None:
            probe.pk = self.instance.pk
            probe._state.adding = False
        errors = probe.placement_errors(tenant_id=tenant_id)
        if errors:
            raise serializers.ValidationError(errors)

    dhcp = serializers.SerializerMethodField()

    @extend_schema_field(OpenApiTypes.STR)
    def get_dhcp(self, obj) -> str | None:
        """``"exclusion"`` when this range backs a DHCP scope exclusion -
        space carved *out* of the pool for static use (viewset-annotated)."""
        return "exclusion" if getattr(obj, "dhcp_excl_n", 0) > 0 else None

    class Meta:
        model = IPRange
        fields = ["id", "start_address", "end_address", "status", "status_id",
                   "family", "size", "dhcp",
                  "vrf", "vrf_id", "prefix", "prefix_id", "role", "role_id",
                  "description", "tags", "tag_ids", "custom_fields",
                  "created_at", "updated_at"]
        read_only_fields = ["id", "created_at", "updated_at"]


# ─── RIRs + Aggregates ───────────────────────────────────────────────────────
class RIRMiniSerializer(NumIdModelSerializer):
    class Meta:
        model = RIR
        fields = ["id", "name", "slug", "is_private"]


class RIRSerializer(NumIdModelSerializer):
    slug = serializers.SlugField(required=False, allow_blank=True)
    aggregate_count = serializers.SerializerMethodField()

    def get_aggregate_count(self, obj) -> int:
        v = getattr(obj, "aggregate_count_annotated", None)
        return v if v is not None else _visible_count(self, obj, "aggregates")

    class Meta:
        model = RIR
        fields = ["id", "name", "slug", "is_private", "description",
                  "aggregate_count", "created_at", "updated_at"]
        read_only_fields = ["id", "aggregate_count", "created_at", "updated_at"]


class AggregateSerializer(DocumentCountSerializerMixin, CustomFieldsSerializerMixin, TaggableSerializerMixin, NumIdModelSerializer):
    cf_model = "aggregate"

    rir = RIRMiniSerializer(read_only=True)
    tags = TagSerializer(many=True, read_only=True)
    family = serializers.IntegerField(read_only=True, allow_null=True)
    utilisation_pct = serializers.SerializerMethodField()

    @extend_schema_field(OpenApiTypes.INT)
    def get_utilisation_pct(self, obj):
        return obj.utilisation_with(getattr(obj, "covered_n", None))

    rir_id = TenantScopedPrimaryKeyRelatedField(
        source="rir", queryset=RIR.objects.all(), write_only=True,
    )
    tag_ids = TenantScopedPrimaryKeyRelatedField(
        source="tags", queryset=Tag.objects.all(),
        write_only=True, required=False, many=True,
    )

    def validate_prefix(self, value):
        # Stored canonical (#381): ``2001:DB8::/32`` and ``2001:db8::/32``
        # are one block, and ``10.1.2.3/8`` is ``10.0.0.0/8``.
        try:
            value = Aggregate.normalise_prefix(value)
        except ValueError:
            raise serializers.ValidationError("Enter a valid CIDR prefix.")
        same_block = False
        if self.instance is not None:
            try:
                same_block = Aggregate.normalise_prefix(self.instance.prefix) == value
            except ValueError:
                same_block = False
        if same_block and self.instance.prefix == value:
            return value
        from api.views import _get_active_tenant

        request = self.context.get("request")
        tenant_id = getattr(self.instance, "tenant_id", None) or getattr(
            _get_active_tenant(request) if request is not None else None, "id", None
        )
        probe = Aggregate(prefix=value, tenant_id=tenant_id)
        probe.pk = getattr(self.instance, "pk", None)
        other = probe.duplicate_of()
        if other is not None and same_block:
            # Its own block in another spelling (#389): a row kept beside its
            # twin by migration 0204 is not a duplicate of itself, and keeps
            # the spelling it is stored in until the two are merged by hand.
            return self.instance.prefix
        if other is not None:
            raise serializers.ValidationError(
                f"{value} already exists as the aggregate {other.prefix}."
            )
        return value

    class Meta:
        model = Aggregate
        fields = ["id", "prefix", "family", "utilisation_pct",
                  "rir", "rir_id", "date_added", "description",
                  "tags", "tag_ids", "custom_fields",
                  "created_at", "updated_at", "document_count"]
        read_only_fields = ["id", "created_at", "updated_at"]


# ─── ASNs ────────────────────────────────────────────────────────────────────
class ASNSerializer(CustomFieldsSerializerMixin, TaggableSerializerMixin, NumIdModelSerializer):
    cf_model = "asn"

    rir = RIRMiniSerializer(read_only=True)
    # Only the sites the reader may view (#637); a save keeps the others.
    sites = ViewableListSerializer(
        child=SiteMiniSerializer(), read_only=True, rbac_slug="site", tenant_path="tenant",
    )
    tags = TagSerializer(many=True, read_only=True)

    rir_id = TenantScopedPrimaryKeyRelatedField(
        source="rir", queryset=RIR.objects.all(),
        write_only=True, required=False, allow_null=True,
    )
    site_ids = TenantScopedPrimaryKeyRelatedField(
        source="sites", queryset=Site.objects.all(),
        write_only=True, required=False, many=True,
    )
    tag_ids = TenantScopedPrimaryKeyRelatedField(
        source="tags", queryset=Tag.objects.all(),
        write_only=True, required=False, many=True,
    )

    def update(self, instance, validated_data):
        from .visible_ips import keep_hidden

        keep_hidden(instance, validated_data, self.context, {"sites": ("site", "tenant")})
        return super().update(instance, validated_data)

    def validate_asn(self, value):
        if not (1 <= value <= 4294967295):
            raise serializers.ValidationError("ASN must be 1…4294967295.")
        return value

    def validate(self, attrs):
        attrs = super().validate(attrs)
        # Tenant-scoped uniqueness (tenant isn't a serializer field, so DRF
        # can't auto-generate the validator) - return a clean 400, not a 500.
        from api.views import _get_active_tenant

        asn = attrs.get("asn", getattr(self.instance, "asn", None))
        request = self.context.get("request")
        tenant = _get_active_tenant(request) if request is not None else None
        if asn is not None and tenant is not None:
            clash = ASN.objects.filter(tenant=tenant, asn=asn)
            if self.instance is not None:
                clash = clash.exclude(pk=self.instance.pk)
            if clash.exists():
                raise serializers.ValidationError(
                    {"asn": "An ASN with this number already exists."}
                )
        return attrs

    class Meta:
        model = ASN
        fields = ["id", "asn", "rir", "rir_id", "sites", "site_ids",
                  "description", "tags", "tag_ids", "custom_fields",
                  "created_at", "updated_at"]
        read_only_fields = ["id", "created_at", "updated_at"]


# ─── VLAN groups ─────────────────────────────────────────────────────────────
class VLANGroupMiniSerializer(NumIdModelSerializer):
    class Meta:
        model = VLANGroup
        fields = ["id", "name", "slug", "min_vid", "max_vid"]


class VLANGroupSerializer(NumIdModelSerializer):
    slug = serializers.SlugField(required=False, allow_blank=True)
    site = SiteMiniSerializer(read_only=True)
    cluster = serializers.SerializerMethodField()
    vlan_count = serializers.SerializerMethodField()

    site_id = TenantScopedPrimaryKeyRelatedField(
        source="site", queryset=Site.objects.all(),
        write_only=True, required=False, allow_null=True,
    )
    cluster_id = TenantScopedPrimaryKeyRelatedField(
        source="cluster", queryset=Cluster.objects.all(),
        write_only=True, required=False, allow_null=True,
    )

    @extend_schema_field(OpenApiTypes.OBJECT)
    def get_cluster(self, obj):
        c = obj.cluster
        return {"id": str(c.id), "name": c.name} if c else None

    def get_vlan_count(self, obj) -> int:
        v = getattr(obj, "vlan_count_annotated", None)
        return v if v is not None else _visible_count(self, obj, "vlans")

    def validate(self, attrs):
        attrs = super().validate(attrs)
        lo = attrs.get("min_vid", getattr(self.instance, "min_vid", 1))
        hi = attrs.get("max_vid", getattr(self.instance, "max_vid", 4094))
        if not (1 <= lo <= 4094) or not (1 <= hi <= 4094):
            raise serializers.ValidationError("VIDs must be within 1–4094.")
        if lo > hi:
            raise serializers.ValidationError(
                {"max_vid": "Max VID must be ≥ min VID."}
            )
        # Narrowing the range must not strand the group's VLANs (#380). Judged
        # when a bound changes, and only for VLANs inside the old bounds, so a
        # group from before the rule still saves from its form (#389).
        inst = self.instance
        if inst is not None and _changes(inst, attrs, "min_vid", "max_vid"):
            out = list(
                inst.vlans.filter(vlan_id__gte=inst.min_vid, vlan_id__lte=inst.max_vid)
                .exclude(vlan_id__gte=lo, vlan_id__lte=hi)
                .order_by("vlan_id").values_list("vlan_id", flat=True)
            )
            if out:
                shown = ", ".join(str(v) for v in out[:10]) + (
                    f" and {len(out) - 10} more" if len(out) > 10 else ""
                )
                field = "min_vid" if any(v < lo for v in out) else "max_vid"
                raise serializers.ValidationError({
                    field: f"{lo}–{hi} would leave VLAN{'s' if len(out) != 1 else ''} "
                           f"{shown} outside the group. Move or renumber "
                           f"{'them' if len(out) != 1 else 'it'} first."
                })
        return attrs

    class Meta:
        model = VLANGroup
        fields = ["id", "name", "slug", "site", "site_id",
                  "cluster", "cluster_id", "min_vid", "max_vid",
                  "description", "vlan_count", "created_at", "updated_at"]
        read_only_fields = ["id", "vlan_count", "created_at", "updated_at"]


# ─── FHRP groups ─────────────────────────────────────────────────────────────
class FHRPGroupAssignmentSerializer(NumIdModelSerializer):
    interface = InterfaceMiniSerializer(read_only=True)
    vm_interface = serializers.SerializerMethodField()
    interface_id = TenantScopedPrimaryKeyRelatedField(
        source="interface", queryset=Interface.objects.all(),
        write_only=True, required=False, allow_null=True,
    )
    vm_interface_id = TenantScopedPrimaryKeyRelatedField(
        source="vm_interface", queryset=VMInterface.objects.all(),
        write_only=True, required=False, allow_null=True,
    )
    fhrp_group_id = TenantScopedPrimaryKeyRelatedField(
        source="fhrp_group", queryset=FHRPGroup.objects.all(), write_only=True,
    )

    @extend_schema_field(OpenApiTypes.OBJECT)
    def get_vm_interface(self, obj):
        vi = obj.vm_interface
        if not vi:
            return None
        return {"id": str(vi.id), "name": vi.name,
                "vm": {"id": str(vi.vm_id), "name": vi.vm.name}}

    def validate(self, attrs):
        attrs = super().validate(attrs)
        iface = attrs.get("interface", getattr(self.instance, "interface", None))
        vmi = attrs.get("vm_interface", getattr(self.instance, "vm_interface", None))
        if bool(iface) == bool(vmi):
            raise serializers.ValidationError(
                "Provide exactly one of interface_id / vm_interface_id."
            )
        return attrs

    class Meta:
        model = FHRPGroupAssignment
        fields = ["id", "fhrp_group_id", "interface", "interface_id",
                  "vm_interface", "vm_interface_id", "priority",
                  "created_at", "updated_at"]
        read_only_fields = ["id", "created_at", "updated_at"]
        # Drop DRF's auto UniqueTogetherValidators - they'd force both
        # interface_id and vm_interface_id to be supplied. Exactly-one is
        # checked in validate(); the DB UniqueConstraints still protect dupes.
        validators = []


class FHRPGroupSerializer(CustomFieldsSerializerMixin, TaggableSerializerMixin, NumIdModelSerializer):
    cf_model = "fhrpgroup"

    protocol_display = serializers.CharField(
        source="get_protocol_display", read_only=True
    )
    auth_type_display = serializers.CharField(
        source="get_auth_type_display", read_only=True
    )
    virtual_ip = IPMiniSerializer(read_only=True)
    # A group can span sites: only the interfaces the reader may view (#637).
    assignments = ViewableListSerializer(
        child=FHRPGroupAssignmentSerializer(), read_only=True,
        rbac_slug="fhrpgroupassignment", tenant_path="fhrp_group__tenant",
    )
    assignment_count = serializers.SerializerMethodField()
    tags = TagSerializer(many=True, read_only=True)

    virtual_ip_id = TenantScopedPrimaryKeyRelatedField(
        source="virtual_ip", queryset=IPAddress.objects.all(),
        write_only=True, required=False, allow_null=True,
    )
    tag_ids = TenantScopedPrimaryKeyRelatedField(
        source="tags", queryset=Tag.objects.all(),
        write_only=True, required=False, many=True,
    )

    # The key lives in the secret store (#383), as an SSID's PSK does: write
    # only, blank on edit keeps it, null clears it. The viewset's mixin moves
    # it in and out; ``reveal-psk`` reads it back under audit.
    auth_key = serializers.CharField(
        source="psk", write_only=True, required=False, allow_blank=True,
        allow_null=True, max_length=255, style={"input_type": "password"},
        help_text="Stored in the deployment's secret store, never in this row.",
    )
    auth_key_set = serializers.BooleanField(source="psk_set", read_only=True)

    def get_assignment_count(self, obj) -> int:
        from .visible_ips import visible_children

        return len(visible_children(
            obj.assignments, self.context, "fhrpgroupassignment", "fhrp_group__tenant"))

    def validate_group_id(self, value):
        if not (0 <= value <= 255):
            raise serializers.ValidationError("Group ID must be 0–255.")
        return value

    def validate_auth_key(self, value):
        return require_store_for_key(value, "an authentication key")

    def validate(self, attrs):
        """No authentication type means no key: turning it off clears the
        stored key, and a key sent with it is refused."""
        attrs = super().validate(attrs)
        auth_type = attrs.get(
            "auth_type", self.instance.auth_type if self.instance else ""
        )
        if not auth_type:
            if attrs.get("psk"):
                raise serializers.ValidationError(
                    {"auth_key": "Choose an authentication type to set a key."}
                )
            if self.instance is not None and self.instance.psk_set:
                attrs["psk"] = None
        return attrs

    class Meta:
        model = FHRPGroup
        fields = ["id", "name", "protocol", "protocol_display",
                  "group_id", "auth_type", "auth_type_display",
                  "auth_key", "auth_key_set",
                  "virtual_ip", "virtual_ip_id", "nd_ra", "nd_ra_interval",
                  "assignments", "assignment_count",
                  "description", "tags", "tag_ids", "custom_fields",
                  "created_at", "updated_at"]
        read_only_fields = ["id", "auth_key_set", "created_at", "updated_at"]


# ─── Contacts ────────────────────────────────────────────────────────────────
class ContactGroupMiniSerializer(NumIdModelSerializer):
    class Meta:
        model = ContactGroup
        fields = ["id", "name", "slug"]


class ContactGroupMiniSerializer(NumIdModelSerializer):
    class Meta:
        model = ContactGroup
        fields = ["id", "name", "slug"]


class ContactGroupSerializer(NumIdModelSerializer):
    slug = serializers.SlugField(required=False, allow_blank=True)
    parent = ContactGroupMiniSerializer(read_only=True)
    parent_id = TenantScopedPrimaryKeyRelatedField(
        source="parent", queryset=ContactGroup.objects.all(),
        write_only=True, required=False, allow_null=True,
    )
    contact_count = serializers.SerializerMethodField()
    child_count = serializers.SerializerMethodField()

    def get_contact_count(self, obj) -> int:
        v = getattr(obj, "contact_count_annotated", None)
        return v if v is not None else _visible_count(self, obj, "contacts")

    def get_child_count(self, obj) -> int:
        v = getattr(obj, "child_count_annotated", None)
        return v if v is not None else _visible_count(self, obj, "children")

    def validate_parent_id(self, value):
        if value and self.instance:
            node = value
            while node is not None:
                if node.pk == self.instance.pk:
                    raise serializers.ValidationError(
                        "This would create a cycle."
                    )
                node = node.parent
        return value

    class Meta:
        model = ContactGroup
        fields = ["id", "name", "slug", "parent", "parent_id", "description",
                  "contact_count", "child_count", "created_at", "updated_at"]
        read_only_fields = ["id", "contact_count", "child_count",
                            "created_at", "updated_at"]


class ContactRoleMiniSerializer(NumIdModelSerializer):
    class Meta:
        model = ContactRole
        fields = ["id", "name", "slug"]


class ContactRoleSerializer(NumIdModelSerializer):
    slug = serializers.SlugField(required=False, allow_blank=True)
    assignment_count = serializers.SerializerMethodField()

    def get_assignment_count(self, obj) -> int:
        v = getattr(obj, "assignment_count_annotated", None)
        return v if v is not None else _visible_count(self, obj, "assignments")

    class Meta:
        model = ContactRole
        fields = ["id", "name", "slug", "description", "assignment_count",
                  "created_at", "updated_at"]
        read_only_fields = ["id", "assignment_count", "created_at", "updated_at"]


class ContactUserSerializer(serializers.Serializer):
    """The account a contact is linked to: who, and their avatar. No
    username or address - the contact's own name and email carry those."""

    id = serializers.IntegerField(read_only=True)
    display_name = serializers.SerializerMethodField()
    avatar = serializers.SerializerMethodField()

    def get_display_name(self, obj) -> str:
        from .contact_people import display_name

        return display_name(obj)

    @extend_schema_field(serializers.DictField(allow_null=True))
    def get_avatar(self, obj):
        from auth_api.avatars import avatar_for

        return avatar_for(obj)


class ContactMiniSerializer(NumIdModelSerializer):
    user = ContactUserSerializer(read_only=True, allow_null=True)
    #: Its account was turned off or deleted (on-call says so in its pickers).
    account_off = serializers.BooleanField(read_only=True)

    def to_representation(self, obj):
        """The contact of an account the reader may not see: that there is one,
        not who."""
        data = super().to_representation(obj)
        if people_now().hides(obj):
            data = {**dict.fromkeys(data), "name": ANOTHER_USER, "hidden": True}
        return data

    class Meta:
        model = Contact
        fields = ["id", "name", "title", "email", "phone", "user", "account_off"]


class BusinessHoursSerializerMixin(serializers.Serializer):
    """Weekly opening hours on a record, plus the two derived reads that make
    the field useful in the moment: a one-line summary and whether they are
    open right now (#66, #67).

    ``open_now`` is deliberately nullable - null means "no hours recorded", and
    during an incident that is a different answer from "closed".
    """

    business_hours_display = serializers.SerializerMethodField()
    open_now = serializers.SerializerMethodField()

    BUSINESS_HOURS_FIELDS = [
        "business_hours", "business_hours_tz", "business_hours_display",
        "open_now",
    ]

    def get_business_hours_display(self, obj) -> str:
        from .business_hours import describe

        return describe(obj.business_hours, obj.business_hours_tz)

    @extend_schema_field(serializers.BooleanField(allow_null=True))
    def get_open_now(self, obj):
        from django.utils import timezone

        from .business_hours import is_open_at

        return is_open_at(
            obj.business_hours, obj.business_hours_tz, timezone.now()
        )

    def validate_business_hours(self, value):
        from .business_hours import ScheduleError, validate_schedule

        try:
            return validate_schedule(value)
        except ScheduleError as err:
            raise serializers.ValidationError(str(err)) from err

    def validate_business_hours_tz(self, value):
        if not value:
            return value
        from zoneinfo import ZoneInfo

        try:
            ZoneInfo(value)
        except Exception as err:
            raise serializers.ValidationError(
                "Unknown time zone - use an IANA name like 'Europe/Copenhagen'."
            ) from err
        return value

    def validate(self, attrs):
        attrs = super().validate(attrs)
        # Hours without a zone can never answer "are they open now" - the one
        # question the field exists for. Refuse the half-set state instead of
        # storing a schedule that reads as unknown forever.
        hours = attrs.get(
            "business_hours", getattr(self.instance, "business_hours", None)
        )
        tz = attrs.get(
            "business_hours_tz", getattr(self.instance, "business_hours_tz", "")
        )
        if hours and not tz:
            raise serializers.ValidationError(
                {"business_hours_tz": "Set the time zone these hours are in."}
            )
        return attrs


class ContactSerializer(DocumentCountSerializerMixin, 
    BusinessHoursSerializerMixin, CustomFieldsSerializerMixin,
    TaggableSerializerMixin, NumIdModelSerializer,
):
    cf_model = "contact"

    group = ContactGroupMiniSerializer(read_only=True)
    tags = TagSerializer(many=True, read_only=True)
    assignment_count = serializers.SerializerMethodField()

    group_id = TenantScopedPrimaryKeyRelatedField(
        source="group", queryset=ContactGroup.objects.all(),
        write_only=True, required=False, allow_null=True,
    )
    tag_ids = TenantScopedPrimaryKeyRelatedField(
        source="tags", queryset=Tag.objects.all(),
        write_only=True, required=False, many=True,
    )

    user = ContactUserSerializer(read_only=True, allow_null=True)

    def get_assignment_count(self, obj) -> int:
        v = getattr(obj, "assignment_count_annotated", None)
        return v if v is not None else _visible_count(self, obj, "assignments")

    def _follows_account(self, field, value):
        # A linked contact's name and email are the account's
        # (api.contact_people); resending the current value is fine.
        if self.instance is not None and self.instance.user_id and \
                value != getattr(self.instance, field):
            raise serializers.ValidationError(
                "Follows the linked user's account. Change it there."
            )
        return value

    def validate_name(self, value):
        return self._follows_account("name", value)

    def validate_email(self, value):
        return self._follows_account("email", value)

    class Meta:
        model = Contact
        fields = ["id", "name", "title", "phone", "email", "address", "link",
                  "comments", "group", "group_id", "assignment_count", "user",
                  *BusinessHoursSerializerMixin.BUSINESS_HOURS_FIELDS,
                  "tags", "tag_ids", "custom_fields", "created_at", "updated_at", "document_count"]
        read_only_fields = ["id", "assignment_count", "business_hours_display",
                            "open_now", "created_at", "updated_at"]


class ContactAssignmentSerializer(NumIdModelSerializer):
    contact = ContactMiniSerializer(read_only=True)

    role = ContactRoleMiniSerializer(read_only=True)
    priority_display = serializers.CharField(
        source="get_priority_display", read_only=True
    )

    contact_id = TenantScopedPrimaryKeyRelatedField(
        source="contact", queryset=Contact.objects.all(), write_only=True,
        required=False,
    )
    # Instead of contact_id: a person (a /api/people/ id). Their linked
    # contact is made or reused in the same request - see
    # ContactAssignmentViewSet._contact_for_person.
    user_id = serializers.IntegerField(
        write_only=True, required=False, min_value=1,
        help_text="Attach this person (a /api/people/ id) instead of a "
        "contact: their linked contact is made or reused.",
    )
    role_id = TenantScopedPrimaryKeyRelatedField(
        source="role", queryset=ContactRole.objects.all(),
        write_only=True, required=False, allow_null=True,
    )

    def validate(self, attrs):
        attrs = super().validate(attrs)
        has_contact = "contact" in attrs
        has_user = "user_id" in attrs
        if has_contact and has_user:
            raise serializers.ValidationError(
                {"user_id": "Give a contact or a person, not both."}
            )
        if self.instance is None and not has_contact and not has_user:
            raise serializers.ValidationError({"contact_id": "This field is required."})
        return attrs

    def validate_object_type(self, value):
        from .models import CONTACTABLE_TYPES

        if value not in CONTACTABLE_TYPES:
            raise serializers.ValidationError(
                f"Unknown object type. One of: {', '.join(CONTACTABLE_TYPES)}."
            )
        return value

    class Meta:
        model = ContactAssignment
        fields = ["id", "contact", "contact_id", "user_id", "role", "role_id",
                  "object_type", "object_id", "priority", "priority_display",
                  "created_at", "updated_at"]
        read_only_fields = ["id", "created_at", "updated_at"]
        # Drop DRF's auto unique-together validator (object_type/object_id/
        # contact/role) - role is optional, so a clean re-POST would otherwise
        # be wrongly required; the DB constraint still guards dupes.
        validators = []


# ─── Circuits ────────────────────────────────────────────────────────────────
class ProviderMiniSerializer(NumIdModelSerializer):
    class Meta:
        model = Provider
        fields = ["id", "name", "slug", "color"]


class ProviderSerializer(DocumentCountSerializerMixin, 
    BusinessHoursSerializerMixin, CustomFieldsSerializerMixin,
    TaggableSerializerMixin, NumIdModelSerializer,
):
    cf_model = "provider"
    slug = serializers.SlugField(required=False, allow_blank=True)
    tags = TagSerializer(many=True, read_only=True)
    tag_ids = TenantScopedPrimaryKeyRelatedField(
        source="tags", queryset=Tag.objects.all(),
        write_only=True, required=False, many=True,
    )
    circuit_count = serializers.SerializerMethodField()
    network_count = serializers.SerializerMethodField()
    account_manager = ContactMiniSerializer(read_only=True)
    account_manager_id = TenantScopedPrimaryKeyRelatedField(
        source="account_manager", queryset=Contact.objects.all(),
        write_only=True, required=False, allow_null=True,
    )

    def update(self, instance, validated_data):
        keep_hidden(instance, validated_data, "account_manager")
        return super().update(instance, validated_data)

    def get_circuit_count(self, obj) -> int:
        v = getattr(obj, "circuit_count_annotated", None)
        return v if v is not None else _visible_count(self, obj, "circuits")

    def get_network_count(self, obj) -> int:
        v = getattr(obj, "network_count_annotated", None)
        return v if v is not None else _visible_count(self, obj, "networks")

    def validate_color(self, value):
        return hex_color_or_blank(value)

    class Meta:
        model = Provider
        fields = ["id", "name", "slug", "color", "account", "portal_url", "noc_email",
                  "noc_phone", "support_contract", "support_phone",
                  "account_manager", "account_manager_id",
                  "account_manager_name",
                  *BusinessHoursSerializerMixin.BUSINESS_HOURS_FIELDS,
                  "comments", "circuit_count", "network_count",
                  "tags", "tag_ids",
                  "custom_fields", "created_at", "updated_at", "document_count"]
        read_only_fields = ["id", "circuit_count", "network_count",
                            "business_hours_display",
                            "open_now", "created_at", "updated_at"]


class CircuitTypeMiniSerializer(NumIdModelSerializer):
    class Meta:
        model = CircuitType
        fields = ["id", "name", "slug", "color"]


class CircuitTypeSerializer(NumIdModelSerializer):
    slug = serializers.SlugField(required=False, allow_blank=True)
    circuit_count = serializers.SerializerMethodField()

    def get_circuit_count(self, obj) -> int:
        v = getattr(obj, "circuit_count_annotated", None)
        return v if v is not None else _visible_count(self, obj, "circuits")

    class Meta:
        model = CircuitType
        fields = ["id", "name", "slug", "color", "description", "circuit_count",
                  "created_at", "updated_at"]
        read_only_fields = ["id", "circuit_count", "created_at", "updated_at"]


class ProviderNetworkMiniSerializer(NumIdModelSerializer):
    class Meta:
        model = ProviderNetwork
        fields = ["id", "name"]


class ProviderNetworkSerializer(DocumentCountSerializerMixin, 
    CustomFieldsSerializerMixin, TaggableSerializerMixin, NumIdModelSerializer
):
    cf_model = "providernetwork"
    # The name column already wears it (provider-networks.index.tsx).
    list_columns_exclude = ("effective_color",)
    provider = ProviderMiniSerializer(read_only=True)
    tags = TagSerializer(many=True, read_only=True)
    circuit_count = serializers.SerializerMethodField()
    # The colour the maps paint it: its own, else its provider's (#540).
    effective_color = serializers.SerializerMethodField()

    provider_id = TenantScopedPrimaryKeyRelatedField(
        source="provider", queryset=Provider.objects.all(), write_only=True,
    )
    tag_ids = TenantScopedPrimaryKeyRelatedField(
        source="tags", queryset=Tag.objects.all(),
        write_only=True, required=False, many=True,
    )

    def get_circuit_count(self, obj) -> int:
        # The circuits the reader may view that terminate on the network.
        v = getattr(obj, "circuit_count_annotated", None)
        if v is not None:
            return v
        request = self.context.get("request")
        return path_count(request, Circuit, "terminations__provider_network", obj.pk)

    def get_effective_color(self, obj) -> str:
        return obj.effective_color

    def validate_color(self, value):
        return hex_color_or_blank(value)

    class Meta:
        model = ProviderNetwork
        fields = ["id", "name", "provider", "provider_id", "service_id",
                  "description", "color", "effective_color", "comments",
                  "circuit_count", "tags", "tag_ids", "custom_fields",
                  "created_at", "updated_at", "document_count"]
        read_only_fields = ["id", "effective_color", "created_at", "updated_at"]


class CircuitMiniSerializer(NumIdModelSerializer):
    class Meta:
        model = Circuit
        fields = ["id", "cid"]


class CircuitTerminationSerializer(serializers.ModelSerializer):
    """One end (A/Z) of a circuit - exactly one of site / provider_network."""

    site = SiteMiniSerializer(read_only=True)
    provider_network = ProviderNetworkMiniSerializer(read_only=True)
    # A circuit end is a cable endpoint (#118), so it reads like a port does:
    # who owns it, and what (if anything) is already plugged into it.
    circuit = CircuitMiniSerializer(read_only=True)
    cable = serializers.SerializerMethodField()
    connected_to = serializers.SerializerMethodField()

    @extend_schema_field(CableMiniSerializer(allow_null=True))
    def get_cable(self, obj):
        return _point_cable(obj, self.context)

    @extend_schema_field(OpenApiTypes.OBJECT)
    def get_connected_to(self, obj):
        """The far end of the cable plugged into this circuit end (#118) -
        the switch port the provider handoff actually lands on. Null while
        uncabled."""
        t = obj.terminations.all().first()
        if t is None:
            return None
        far = t.cable.terminations.exclude(id=t.id).first()
        return _termination_repr(far) if far is not None else None

    circuit_id = TenantScopedPrimaryKeyRelatedField(
        source="circuit", queryset=Circuit.objects.all(), write_only=True,
    )
    site_id = TenantScopedPrimaryKeyRelatedField(
        source="site", queryset=Site.objects.all(),
        write_only=True, required=False, allow_null=True,
    )
    provider_network_id = TenantScopedPrimaryKeyRelatedField(
        source="provider_network", queryset=ProviderNetwork.objects.all(),
        write_only=True, required=False, allow_null=True,
    )

    # The VM interface the handoff lands on instead of a cabled device port
    # (#432). Tenant-scoped, and fenced to the caller's sites under site
    # separation like any other site-bound pick.
    vm_interface = serializers.SerializerMethodField()
    vm_interface_id = TenantScopedPrimaryKeyRelatedField(
        source="vm_interface", queryset=VMInterface.objects.all(),
        write_only=True, required=False, allow_null=True,
    )

    @extend_schema_field(OpenApiTypes.OBJECT)
    def get_vm_interface(self, obj):
        i = obj.vm_interface
        if i is None:
            return None
        return {"id": str(i.id), "name": i.name,
                "vm": {"id": str(i.vm_id), "name": i.vm.name}}

    def validate(self, attrs):
        attrs = super().validate(attrs)
        site = attrs.get("site", getattr(self.instance, "site", None))
        pn = attrs.get(
            "provider_network", getattr(self.instance, "provider_network", None)
        )
        vmi = attrs.get("vm_interface", getattr(self.instance, "vm_interface", None))
        vm_site = vmi.vm.site if vmi is not None else None
        # An end on a VM interface lands at the VM's site unless told
        # otherwise (#432).
        if vm_site is not None and not site and not pn:
            site = attrs["site"] = vm_site
        if bool(site) == bool(pn):
            raise serializers.ValidationError(
                "A termination lands on exactly one of a site or a provider network."
            )
        if vmi is not None:
            if site and vm_site is not None and vm_site.pk != site.pk:
                raise serializers.ValidationError({
                    "vm_interface_id": f"{vmi.vm.name} is at {vm_site.name}, "
                                       f"not {site.name}."
                })
            if (
                attrs.get("vm_interface") is not None
                and self.instance is not None
                and self.instance.terminations.exists()
            ):
                raise serializers.ValidationError({
                    "vm_interface_id": "This end is cabled to a device port. "
                                       "Remove the cable first."
                })
        return attrs

    class Meta:
        model = CircuitTermination
        fields = ["id", "circuit", "circuit_id", "term_side", "cable",
                  "connected_to",
                  "site", "site_id",
                  "provider_network", "provider_network_id",
                  "vm_interface", "vm_interface_id",
                  "port_speed_kbps", "upstream_speed_kbps", "xconnect_id",
                  "pp_info", "description", "created_at", "updated_at"]
        read_only_fields = ["id", "created_at", "updated_at"]


class CircuitSerializer(DocumentCountSerializerMixin, StatusSerializerMixin,
    CustomFieldsSerializerMixin, TaggableSerializerMixin, NumIdModelSerializer
):
    cf_model = "circuit"

    provider = ProviderMiniSerializer(read_only=True)
    type = CircuitTypeMiniSerializer(read_only=True)
    terminations = ViewableListSerializer(
        child=CircuitTerminationSerializer(), read_only=True,
        rbac_slug="circuittermination", tenant_path="circuit__tenant",
    )
    tags = TagSerializer(many=True, read_only=True)

    provider_id = TenantScopedPrimaryKeyRelatedField(
        source="provider", queryset=Provider.objects.all(), write_only=True,
    )
    type_id = TenantScopedPrimaryKeyRelatedField(
        source="type", queryset=CircuitType.objects.all(),
        write_only=True, required=False, allow_null=True,
    )
    tag_ids = TenantScopedPrimaryKeyRelatedField(
        source="tags", queryset=Tag.objects.all(),
        write_only=True, required=False, many=True,
    )

    class Meta:
        model = Circuit
        fields = ["id", "cid", "provider", "provider_id", "type", "type_id",
                  "status", "status_id",  "install_date", "termination_date",
                  "commit_rate_kbps", "terminations", "description",
                  "comments", "tags", "tag_ids", "custom_fields",
                  "created_at", "updated_at", "document_count"]
        read_only_fields = ["id",  "created_at", "updated_at"]


# ─── Power ───────────────────────────────────────────────────────────────────
class PowerPanelMiniSerializer(NumIdModelSerializer):
    class Meta:
        model = PowerPanel
        fields = ["id", "name"]


class PowerPanelSerializer(DocumentCountSerializerMixin, HiddenRelatedFieldsMixin, 
    CustomFieldsSerializerMixin, TaggableSerializerMixin, NumIdModelSerializer
):
    cf_model = "powerpanel"
    hidden_related = hidden_related_spec("api.powerpanel")
    site = SiteMiniSerializer(read_only=True)
    tags = TagSerializer(many=True, read_only=True)
    feed_count = serializers.SerializerMethodField()

    site_id = TenantScopedPrimaryKeyRelatedField(
        source="site", queryset=Site.objects.all(), write_only=True,
    )
    location = serializers.SerializerMethodField()
    location_id = TenantScopedPrimaryKeyRelatedField(
        source="location", queryset=Location.objects.all(),
        write_only=True, required=False, allow_null=True,
    )
    ups = serializers.SerializerMethodField()
    ups_id = TenantScopedPrimaryKeyRelatedField(
        source="ups", queryset=Device.objects.all(),
        write_only=True, required=False, allow_null=True,
    )
    tag_ids = TenantScopedPrimaryKeyRelatedField(
        source="tags", queryset=Tag.objects.all(),
        write_only=True, required=False, many=True,
    )

    def get_feed_count(self, obj) -> int:
        v = getattr(obj, "feed_count_annotated", None)
        return v if v is not None else obj.power_feeds.count()

    @extend_schema_field(OpenApiTypes.OBJECT)
    def get_ups(self, obj):
        return {"id": str(obj.ups.id), "name": obj.ups.name} if obj.ups else None

    @extend_schema_field(OpenApiTypes.OBJECT)
    def get_location(self, obj):
        loc = obj.location
        return {"id": str(loc.id), "name": loc.name} if loc else None

    def validate(self, attrs):
        attrs = super().validate(attrs)
        # A panel's location must live in the panel's site - judged when
        # either changes, so a panel whose location moved since still saves
        # from its form (#389).
        location = attrs.get("location", getattr(self.instance, "location", None))
        site = attrs.get("site", getattr(self.instance, "site", None))
        if (
            location is not None and site is not None and location.site_id != site.id
            and _changes(self.instance, attrs, "location", "site")
        ):
            raise serializers.ValidationError(
                {"location_id": "Pick a location within the panel's site."}
            )
        return attrs

    class Meta:
        model = PowerPanel
        list_serializer_class = _HiddenRelatedListSerializer
        fields = ["id", "name", "site", "site_id", "location", "location_id", "ups", "ups_id", "comments",
                  "feed_count", "tags", "tag_ids", "custom_fields", "created_at", "updated_at", "document_count"]
        read_only_fields = ["id", "feed_count", "created_at", "updated_at"]


class PowerFeedSerializer(DocumentCountSerializerMixin, StatusSerializerMixin, 
    CustomFieldsSerializerMixin, TaggableSerializerMixin, NumIdModelSerializer
):
    cf_model = "powerfeed"
    power_panel = PowerPanelMiniSerializer(read_only=True)
    rack = RackMiniSerializer(read_only=True)
    type_display = serializers.CharField(source="get_type_display", read_only=True)
    supply_display = serializers.CharField(source="get_supply_display", read_only=True)
    phase_display = serializers.CharField(source="get_phase_display", read_only=True)
    tags = TagSerializer(many=True, read_only=True)
    cable_count = serializers.SerializerMethodField()

    def get_cable_count(self, obj) -> int:
        # Distinct cables landing on this feed - what the Terminations tab
        # lists (``/api/cables/?power_feed=``). Served from the viewset's
        # annotation; the fallback is for a serializer built by hand.
        v = getattr(obj, "cable_count_annotated", None)
        if v is not None:
            return v
        return obj.terminations.values("cable").distinct().count()

    power_panel_id = TenantScopedPrimaryKeyRelatedField(
        source="power_panel", queryset=PowerPanel.objects.all(), write_only=True,
    )
    rack_id = TenantScopedPrimaryKeyRelatedField(
        source="rack", queryset=Rack.objects.all(),
        write_only=True, required=False, allow_null=True,
    )
    tag_ids = TenantScopedPrimaryKeyRelatedField(
        source="tags", queryset=Tag.objects.all(),
        write_only=True, required=False, many=True,
    )

    class Meta:
        model = PowerFeed
        fields = ["id", "name", "power_panel", "power_panel_id", "rack", "rack_id",
                  "status", "status_id",  "type", "type_display",
                  "supply", "supply_display", "phase", "phase_display", "side",
                  "voltage", "amperage", "max_utilization", "comments",
                  "cable_count",
                  "tags", "tag_ids", "custom_fields", "created_at", "updated_at", "document_count"]
        read_only_fields = ["id",  "type_display",
                            "supply_display", "phase_display", "cable_count",
                            "created_at", "updated_at"]


# ─── Cooling ─────────────────────────────────────────────────────────────────
class CoolingSourceMiniSerializer(NumIdModelSerializer):
    class Meta:
        model = CoolingSource
        fields = ["id", "name"]


class CoolingFeedMiniSerializer(NumIdModelSerializer):
    """``?picker=1`` on the feed list: id, name and source."""

    source = CoolingSourceMiniSerializer(read_only=True)

    class Meta:
        model = CoolingFeed
        fields = ["id", "name", "source"]


class CoolingSourceSerializer(StatusSerializerMixin,
    CustomFieldsSerializerMixin, TaggableSerializerMixin, NumIdModelSerializer
):
    """A cooling unit (#434) - shaped like ``PowerPanelSerializer``, with
    the unit's own status, rating and ``capacity``: the heat of the racks
    its feeds reach against its rating (api.capacity.cooling_source_capacity)."""

    cf_model = "coolingsource"
    site = SiteMiniSerializer(read_only=True)
    tags = TagSerializer(many=True, read_only=True)
    feed_count = serializers.SerializerMethodField()
    type_display = serializers.CharField(source="get_type_display", read_only=True)
    fluid_display = serializers.CharField(source="get_fluid_display", read_only=True)
    capacity = serializers.SerializerMethodField()

    site_id = TenantScopedPrimaryKeyRelatedField(
        source="site", queryset=Site.objects.all(), write_only=True,
    )
    location = serializers.SerializerMethodField()
    location_id = TenantScopedPrimaryKeyRelatedField(
        source="location", queryset=Location.objects.all(),
        write_only=True, required=False, allow_null=True,
    )
    device = serializers.SerializerMethodField()
    device_id = TenantScopedPrimaryKeyRelatedField(
        source="device", queryset=Device.objects.all(),
        write_only=True, required=False, allow_null=True,
    )
    tag_ids = TenantScopedPrimaryKeyRelatedField(
        source="tags", queryset=Tag.objects.all(),
        write_only=True, required=False, many=True,
    )

    def get_feed_count(self, obj) -> int:
        v = getattr(obj, "feed_count_annotated", None)
        return v if v is not None else obj.cooling_feeds.count()

    @extend_schema_field(OpenApiTypes.OBJECT)
    def get_location(self, obj):
        loc = obj.location
        return {"id": str(loc.id), "name": loc.name} if loc else None

    @extend_schema_field(OpenApiTypes.OBJECT)
    def get_device(self, obj):
        d = obj.device
        return {"id": str(d.id), "name": d.name} if d else None

    @extend_schema_field(OpenApiTypes.OBJECT)
    def get_capacity(self, obj):
        return cooling_source_capacity(obj)

    def validate(self, attrs):
        attrs = super().validate(attrs)
        # As a power panel's: the location must be in the source's site,
        # judged only when either changes (#389).
        location = attrs.get("location", getattr(self.instance, "location", None))
        site = attrs.get("site", getattr(self.instance, "site", None))
        if (
            location is not None and site is not None and location.site_id != site.id
            and _changes(self.instance, attrs, "location", "site")
        ):
            raise serializers.ValidationError(
                {"location_id": "Pick a location within the source's site."}
            )
        return attrs

    class Meta:
        model = CoolingSource
        fields = ["id", "name", "site", "site_id", "location", "location_id",
                  "type", "type_display", "status", "status_id",
                  "fluid", "fluid_display", "rated_capacity_w", "redundancy_group",
                  "device", "device_id", "comments", "feed_count", "capacity",
                  "tags", "tag_ids", "custom_fields", "created_at", "updated_at"]
        read_only_fields = ["id", "type_display", "fluid_display", "feed_count",
                            "capacity", "created_at", "updated_at"]


class CoolingFeedSerializer(StatusSerializerMixin,
    CustomFieldsSerializerMixin, TaggableSerializerMixin, NumIdModelSerializer
):
    """A cooling loop from a source to a rack (#434) - shaped like
    ``PowerFeedSerializer``. ``capacity`` is the rack's heat against what the
    feed delivers (api.capacity.cooling_feed_capacity)."""

    cf_model = "coolingfeed"
    source = CoolingSourceMiniSerializer(read_only=True)
    site = serializers.SerializerMethodField()
    rack = RackMiniSerializer(read_only=True)
    type_display = serializers.CharField(source="get_type_display", read_only=True)
    tags = TagSerializer(many=True, read_only=True)
    capacity = serializers.SerializerMethodField()
    flow = serializers.SerializerMethodField()

    source_id = TenantScopedPrimaryKeyRelatedField(
        source="source", queryset=CoolingSource.objects.all(), write_only=True,
    )
    rack_id = TenantScopedPrimaryKeyRelatedField(
        source="rack", queryset=Rack.objects.all(),
        write_only=True, required=False, allow_null=True,
    )
    tag_ids = TenantScopedPrimaryKeyRelatedField(
        source="tags", queryset=Tag.objects.all(),
        write_only=True, required=False, many=True,
    )

    @extend_schema_field(OpenApiTypes.OBJECT)
    def get_site(self, obj):
        site = obj.source.site if obj.source_id else None
        return {"id": str(site.id), "name": site.name} if site else None

    @extend_schema_field(OpenApiTypes.OBJECT)
    def get_capacity(self, obj):
        return cooling_feed_capacity(obj)

    @extend_schema_field(OpenApiTypes.OBJECT)
    def get_flow(self, obj):
        return cooling_feed_flow(obj)

    def validate(self, attrs):
        attrs = super().validate(attrs)
        # A loop runs inside its source's site: a rack elsewhere is refused
        # when either end changes, so a feed whose rack moved still saves.
        source = attrs.get("source", getattr(self.instance, "source", None))
        rack = attrs.get("rack", getattr(self.instance, "rack", None))
        if (
            source is not None and rack is not None and rack.site_id != source.site_id
            and _changes(self.instance, attrs, "source", "rack")
        ):
            raise serializers.ValidationError(
                {"rack_id": "Pick a rack within the source's site."}
            )
        return attrs

    class Meta:
        model = CoolingFeed
        fields = ["id", "name", "source", "source_id", "site", "rack", "rack_id",
                  "status", "status_id", "type", "type_display",
                  "rated_capacity_w", "flow_rate_lpm", "supply_temp_c", "return_temp_c",
                  "connector", "max_utilization", "comments", "capacity", "flow",
                  "tags", "tag_ids", "custom_fields", "created_at", "updated_at"]
        read_only_fields = ["id", "site", "type_display", "capacity", "flow",
                            "created_at", "updated_at"]


# ─── Wireless ────────────────────────────────────────────────────────────────
class WirelessLANGroupMiniSerializer(NumIdModelSerializer):
    class Meta:
        model = WirelessLANGroup
        fields = ["id", "name", "slug"]


class WirelessLANGroupSerializer(NumIdModelSerializer):
    slug = serializers.SlugField(required=False, allow_blank=True)
    wlan_count = serializers.SerializerMethodField()

    def get_wlan_count(self, obj) -> int:
        v = getattr(obj, "wlan_count_annotated", None)
        return v if v is not None else _visible_count(self, obj, "wireless_lans")

    class Meta:
        model = WirelessLANGroup
        fields = ["id", "name", "slug", "description", "wlan_count",
                  "created_at", "updated_at"]
        read_only_fields = ["id", "wlan_count", "created_at", "updated_at"]


class SecretPSKSerializerMixin(serializers.Serializer):
    """The API side of :class:`api.models.SecretBackedPSK` (#68, #168). ``psk``
    is write-only and never echoed back: blank on edit keeps the stored key,
    null clears it. The read side says only whether one exists - the value
    itself comes from the store via the viewset's ``reveal-psk`` action."""

    psk = serializers.CharField(
        write_only=True, required=False, allow_blank=True, allow_null=True,
        style={"input_type": "password"},
        help_text="Stored in the deployment's secret store, never in this row.",
    )
    psk_set = serializers.BooleanField(read_only=True)

    def validate_psk(self, value):
        return require_store_for_key(value, "a PSK")


def require_store_for_key(value, what: str):
    """Refuse a key when no secret store is enabled. Fail closed: no store
    means no safe home for the key, and Danbyte will not fall back to
    plaintext for a credential. Blank and null pass (keep / clear)."""
    if value in (None, ""):
        return value
    from monitoring.secret_store import secret_store_enabled

    if not secret_store_enabled():
        raise serializers.ValidationError(
            f"No secret store is enabled, so {what} cannot be stored safely. "
            "An administrator must enable one under Settings → Security → "
            "Secret store first."
        )
    return value


class WirelessLANSerializer(SecretPSKSerializerMixin, StatusSerializerMixin, 
    CustomFieldsSerializerMixin, TaggableSerializerMixin, NumIdModelSerializer
):
    cf_model = "wirelesslan"
    group = WirelessLANGroupMiniSerializer(read_only=True)
    vlan = VLANMiniSerializer(read_only=True)
    auth_type_display = serializers.CharField(
        source="get_auth_type_display", read_only=True
    )
    auth_cipher_display = serializers.CharField(
        source="get_auth_cipher_display", read_only=True
    )
    tags = TagSerializer(many=True, read_only=True)

    group_id = TenantScopedPrimaryKeyRelatedField(
        source="group", queryset=WirelessLANGroup.objects.all(),
        write_only=True, required=False, allow_null=True,
    )
    vlan_id = TenantScopedPrimaryKeyRelatedField(
        source="vlan", queryset=VLAN.objects.all(),
        write_only=True, required=False, allow_null=True,
    )
    tag_ids = TenantScopedPrimaryKeyRelatedField(
        source="tags", queryset=Tag.objects.all(),
        write_only=True, required=False, many=True,
    )
    class Meta:
        model = WirelessLAN
        fields = ["id", "ssid", "group", "group_id", "status", "status_id", 
                  "vlan", "vlan_id", "auth_type", "auth_type_display",
                  "auth_cipher", "auth_cipher_display", "pmf", "psk", "psk_set",
                  "description", "comments",
                  "tags", "tag_ids", "custom_fields", "created_at", "updated_at"]
        read_only_fields = ["id",  "auth_type_display", "psk_set",
                            "created_at", "updated_at"]

    def validate(self, attrs):
        """The mode, cipher, PMF and passphrase must go together (#177)."""
        from .wifi_security import problems

        attrs = super().validate(attrs)
        inst = self.instance

        def current(key):
            return attrs[key] if key in attrs else getattr(inst, key, "") if inst else ""

        # A passphrase is there if one is given, or stored and not being cleared.
        given = attrs.get("psk")
        has_psk = bool(given) or (
            inst is not None and inst.psk_set and "psk" not in attrs
        ) or (inst is not None and inst.psk_set and given == "")
        errors = problems(current("auth_type"), current("auth_cipher"), current("pmf"),
                          psk=has_psk)
        if errors:
            raise serializers.ValidationError(errors)
        return attrs


# ─── VPN ─────────────────────────────────────────────────────────────────────
class TunnelGroupMiniSerializer(NumIdModelSerializer):
    class Meta:
        model = TunnelGroup
        fields = ["id", "name", "slug"]


class TunnelGroupSerializer(NumIdModelSerializer):
    slug = serializers.SlugField(required=False, allow_blank=True)
    tunnel_count = serializers.SerializerMethodField()

    def get_tunnel_count(self, obj) -> int:
        v = getattr(obj, "tunnel_count_annotated", None)
        return v if v is not None else _visible_count(self, obj, "tunnels")

    class Meta:
        model = TunnelGroup
        fields = ["id", "name", "slug", "description", "tunnel_count",
                  "created_at", "updated_at"]
        read_only_fields = ["id", "tunnel_count", "created_at", "updated_at"]


class IPSecProfileMiniSerializer(NumIdModelSerializer):
    class Meta:
        model = IPSecProfile
        fields = ["id", "name"]


class QuantumSafetySerializer(serializers.Serializer):
    """The key exchange a profile documents, as one label (api.key_exchange).
    Worked out on read; documented, not measured."""

    value = serializers.ChoiceField(
        choices=["quantum_safe", "may_fall_back", "classical", "unknown"])
    label = serializers.CharField()
    reason = serializers.CharField()


class IPSecProfileSerializer(SecretPSKSerializerMixin, NumIdModelSerializer):
    ppk = serializers.CharField(
        write_only=True, required=False, allow_blank=True, allow_null=True,
        style={"input_type": "password"},
        help_text="The post-quantum pre-shared key. Stored in the deployment's secret "
                  "store, never in this row. Blank keeps the stored key, null clears it.",
    )
    ppk_set = serializers.BooleanField(read_only=True)
    additional_key_exchanges = JSONTextsField(
        required=False,
        help_text="Additional key exchanges in order, IKEv2 only: a list of ml-kem-512, "
                  "ml-kem-768 and ml-kem-1024.",
    )
    ipsec_encryption_display = serializers.CharField(
        source="get_ipsec_encryption_display", read_only=True
    )
    ipsec_authentication_display = serializers.CharField(
        source="get_ipsec_authentication_display", read_only=True
    )
    kem_policy_display = serializers.CharField(
        source="get_kem_policy_display", read_only=True
    )
    ppk_policy_display = serializers.CharField(
        source="get_ppk_policy_display", read_only=True
    )
    dh_group_display = serializers.SerializerMethodField()
    dh_group_judgement = serializers.SerializerMethodField()
    pfs_group_display = serializers.SerializerMethodField()
    pfs_group_judgement = serializers.SerializerMethodField()
    additional_key_exchanges_display = serializers.SerializerMethodField()
    quantum_safety = serializers.SerializerMethodField()

    def get_dh_group_display(self, obj) -> str:
        return group_label(obj.dh_group)

    def get_dh_group_judgement(self, obj) -> str:
        return group_judgement(obj.dh_group)

    def get_pfs_group_display(self, obj) -> str:
        return group_label(obj.pfs_group)

    def get_pfs_group_judgement(self, obj) -> str:
        return group_judgement(obj.pfs_group)

    def get_additional_key_exchanges_display(self, obj) -> list[str]:
        return [
            KEY_EXCHANGES[k].name if k in KEY_EXCHANGES else str(k)
            for k in obj.additional_key_exchanges
        ]

    @extend_schema_field(QuantumSafetySerializer)
    def get_quantum_safety(self, obj):
        return assess_profile(obj)

    def validate_ppk(self, value):
        return require_store_for_key(value, "a post-quantum pre-shared key")

    def validate(self, attrs):
        """The model's rules, on the profile as it would be saved. Turning
        the PPK off clears its stored key, as an FHRP group's does; a key sent
        with it off is refused."""
        attrs = super().validate(attrs)
        names = {f.name for f in IPSecProfile._meta.concrete_fields}
        values = {k: v for k, v in attrs.items() if k in names}
        probe = IPSecProfile(**{
            **({f.name: getattr(self.instance, f.attname) for f in
                IPSecProfile._meta.concrete_fields if not f.is_relation}
               if self.instance is not None else {}),
            **values,
        })
        probe._state.adding = self.instance is None
        try:
            probe.clean()
        except DjangoValidationError as exc:
            raise serializers.ValidationError(exc.message_dict) from exc
        # What clean() tidied, for a create or a change.
        for name in ("kem_policy", "ppk_id"):
            if name in attrs or getattr(self.instance, name, "") != getattr(probe, name):
                attrs[name] = getattr(probe, name)
        if not probe.ppk_policy:
            if attrs.get("ppk"):
                raise serializers.ValidationError({
                    "ppk": "Set the post-quantum pre-shared key to required or optional first."
                })
            if self.instance is not None and self.instance.ppk_set:
                attrs["ppk"] = None
        return attrs

    ike_version_display = serializers.CharField(
        source="get_ike_version_display", read_only=True
    )
    encryption_display = serializers.CharField(
        source="get_encryption_display", read_only=True
    )
    authentication_display = serializers.CharField(
        source="get_authentication_display", read_only=True
    )
    tunnel_count = serializers.SerializerMethodField()

    def get_tunnel_count(self, obj) -> int:
        v = getattr(obj, "tunnel_count_annotated", None)
        return v if v is not None else _visible_count(self, obj, "tunnels")

    class Meta:
        model = IPSecProfile
        fields = ["id", "name", "ike_version", "ike_version_display",
                  "encryption", "encryption_display", "authentication",
                  "authentication_display", "dh_group", "pfs_group",
                  "dh_group_display", "dh_group_judgement",
                  "pfs_group_display", "pfs_group_judgement",
                  "sa_lifetime", "psk", "psk_set",
                  "ipsec_encryption", "ipsec_encryption_display",
                  "ipsec_authentication", "ipsec_authentication_display",
                  "ipsec_lifetime", "additional_key_exchanges",
                  "additional_key_exchanges_display", "kem_policy",
                  "kem_policy_display", "ppk_policy", "ppk_policy_display",
                  "ppk_id", "ppk", "ppk_set", "quantum_safety", "description",
                  "tunnel_count", "created_at", "updated_at"]
        read_only_fields = ["id", "ike_version_display", "encryption_display",
                            "authentication_display", "psk_set", "tunnel_count",
                            "created_at", "updated_at"]


class TunnelTerminationSerializer(serializers.ModelSerializer):
    """One end of a tunnel - exactly one of interface / vm_interface, plus the
    underlay outside IP."""

    interface = serializers.SerializerMethodField()
    vm_interface = serializers.SerializerMethodField()
    outside_ip = serializers.SerializerMethodField()
    role_display = serializers.CharField(source="get_role_display", read_only=True)

    tunnel_id = TenantScopedPrimaryKeyRelatedField(
        source="tunnel", queryset=Tunnel.objects.all(), write_only=True,
    )
    interface_id = TenantScopedPrimaryKeyRelatedField(
        source="interface", queryset=Interface.objects.all(),
        write_only=True, required=False, allow_null=True,
    )
    vm_interface_id = TenantScopedPrimaryKeyRelatedField(
        source="vm_interface", queryset=VMInterface.objects.all(),
        write_only=True, required=False, allow_null=True,
    )
    outside_ip_id = TenantScopedPrimaryKeyRelatedField(
        source="outside_ip", queryset=IPAddress.objects.all(),
        write_only=True, required=False, allow_null=True,
    )

    @extend_schema_field(OpenApiTypes.OBJECT)
    def get_interface(self, obj):
        i = obj.interface
        if i is None:
            return None
        return {"id": str(i.id), "name": i.name,
                "device": {"id": str(i.device_id), "name": i.device.name}}

    @extend_schema_field(OpenApiTypes.OBJECT)
    def get_vm_interface(self, obj):
        i = obj.vm_interface
        if i is None:
            return None
        return {"id": str(i.id), "name": i.name,
                "vm": {"id": str(i.vm_id), "name": i.vm.name}}

    @extend_schema_field(OpenApiTypes.OBJECT)
    def get_outside_ip(self, obj):
        # An IP row: shown only when the caller may view it. The viewset
        # querysets prefetch the visible ones per page.
        from .visible_ips import outside_ip

        ip = outside_ip(obj, self.context, obj.tunnel.tenant_id)
        return {"id": str(ip.id), "ip_address": ip.ip_address} if ip else None

    allowed_ips = serializers.JSONField(required=False)
    peers = serializers.SerializerMethodField()

    @extend_schema_field(OpenApiTypes.OBJECT)
    @detail_only([])
    def get_peers(self, obj):
        """The far end(s) this end talks to, as a render sees them. Only on
        a WireGuard tunnel's detail - a list does not pay for it."""
        from .wireguard import peer_dict, peer_terminations

        if obj.tunnel.encapsulation != "wireguard":
            return []
        return [peer_dict(o) for o in peer_terminations(obj, list(obj.tunnel.terminations.all()))]

    def validate(self, attrs):
        attrs = super().validate(attrs)
        iface = attrs.get("interface", getattr(self.instance, "interface", None))
        vmi = attrs.get(
            "vm_interface", getattr(self.instance, "vm_interface", None)
        )
        if bool(iface) == bool(vmi):
            raise serializers.ValidationError(
                "A termination binds exactly one of an interface or a VM interface."
            )
        probe = TunnelTermination(**{
            k: v for k, v in attrs.items()
            if k in {f.name for f in TunnelTermination._meta.concrete_fields}
        })
        if self.instance is not None:
            for f in TunnelTermination._meta.concrete_fields:
                if f.name not in attrs:
                    setattr(probe, f.name, getattr(self.instance, f.name))
        try:
            probe.clean()
        except DjangoValidationError as exc:
            raise serializers.ValidationError(
                exc.message_dict if hasattr(exc, "message_dict") else exc.messages
            ) from exc
        for f in ("public_key", "private_key_ref", "allowed_ips"):
            if f in attrs:
                attrs[f] = getattr(probe, f)
        # One key, one end: unique among the tenant's terminations. A lookup in
        # the tenant, not a global constraint, so it never says whether a key
        # exists in another tenant.
        if probe.public_key and probe.tunnel_id:
            clash = TunnelTermination.objects.filter(
                tunnel__tenant_id=probe.tunnel.tenant_id, public_key=probe.public_key,
            )
            if self.instance is not None:
                clash = clash.exclude(pk=self.instance.pk)
            if clash.exists():
                raise serializers.ValidationError(
                    {"public_key": "Another tunnel end already has this key."}
                )
        return attrs

    class Meta:
        model = TunnelTermination
        fields = ["id", "tunnel_id", "role", "role_display",
                  "interface", "interface_id", "vm_interface",
                  "vm_interface_id", "outside_ip", "outside_ip_id",
                  "listen_port", "public_key", "private_key_ref", "allowed_ips",
                  "endpoint_port", "persistent_keepalive", "peers",
                  "created_at", "updated_at"]
        read_only_fields = ["id", "created_at", "updated_at"]


class TunnelSerializer(StatusSerializerMixin,
    CustomFieldsSerializerMixin, TaggableSerializerMixin, NumIdModelSerializer
):
    cf_model = "tunnel"
    group = TunnelGroupMiniSerializer(read_only=True)
    ipsec_profile = IPSecProfileMiniSerializer(read_only=True)
    terminations = ViewableListSerializer(
        child=TunnelTerminationSerializer(), read_only=True,
        rbac_slug="tunneltermination", tenant_path="tunnel__tenant",
    )
    encapsulation_display = serializers.CharField(
        source="get_encapsulation_display", read_only=True
    )
    quantum_safety = serializers.SerializerMethodField()
    sign_in = serializers.SerializerMethodField()
    tags = TagSerializer(many=True, read_only=True)

    @extend_schema_field(QuantumSafetySerializer)
    def get_quantum_safety(self, obj):
        return assess_tunnel(obj)

    def get_sign_in(self, obj) -> str:
        """How the two ends prove who they are: ``Pre-shared key`` when the
        profile stores one, empty when nothing says."""
        profile = obj.ipsec_profile
        return "Pre-shared key" if profile is not None and profile.psk_set else ""

    group_id = TenantScopedPrimaryKeyRelatedField(
        source="group", queryset=TunnelGroup.objects.all(),
        write_only=True, required=False, allow_null=True,
    )
    ipsec_profile_id = TenantScopedPrimaryKeyRelatedField(
        source="ipsec_profile", queryset=IPSecProfile.objects.all(),
        write_only=True, required=False, allow_null=True,
    )
    tag_ids = TenantScopedPrimaryKeyRelatedField(
        source="tags", queryset=Tag.objects.all(),
        write_only=True, required=False, many=True,
    )

    class Meta:
        model = Tunnel
        fields = ["id", "name", "status", "status_id",  "encapsulation",
                  "encapsulation_display", "tunnel_id", "group", "group_id",
                  "ipsec_profile", "ipsec_profile_id", "quantum_safety", "sign_in",
                  "terminations",
                  "capacity_kbps", "description", "comments",
                  "tags", "tag_ids", "custom_fields", "created_at", "updated_at"]
        read_only_fields = ["id",  "encapsulation_display",
                            "created_at", "updated_at"]


# ─── Regions & Locations ─────────────────────────────────────────────────────
class RegionSerializer(NumIdModelSerializer):
    slug = serializers.SlugField(required=False, allow_blank=True)
    parent = RegionMiniSerializer(read_only=True)
    parent_id = TenantScopedPrimaryKeyRelatedField(
        source="parent", queryset=Region.objects.all(),
        write_only=True, required=False, allow_null=True,
    )
    site_count = serializers.SerializerMethodField()
    child_count = serializers.SerializerMethodField()

    def get_site_count(self, obj) -> int:
        v = getattr(obj, "site_count_annotated", None)
        return v if v is not None else _visible_count(self, obj, "sites")

    def get_child_count(self, obj) -> int:
        v = getattr(obj, "child_count_annotated", None)
        return v if v is not None else _visible_count(self, obj, "children")

    def validate_parent_id(self, value):
        if value and self.instance and value.pk == self.instance.pk:
            raise serializers.ValidationError("A region can't be its own parent.")
        return value

    def validate_boundary(self, value):
        if value is None:
            return None
        import json as _json

        geom = value.get("geometry", value) if isinstance(value, dict) else None
        if not isinstance(geom, dict) or geom.get("type") not in (
            "Polygon", "MultiPolygon"
        ) or not isinstance(geom.get("coordinates"), list):
            raise serializers.ValidationError(
                "Provide a GeoJSON Polygon or MultiPolygon geometry."
            )
        if len(_json.dumps(geom)) > 400_000:
            raise serializers.ValidationError(
                "Boundary too large - fetch it with a higher simplification."
            )
        return geom

    class Meta:
        model = Region
        fields = ["id", "name", "slug", "parent", "parent_id", "description",
                  "color", "boundary", "boundary_label",
                  "site_count", "child_count", "created_at", "updated_at"]
        read_only_fields = ["id", "site_count", "child_count",
                            "created_at", "updated_at"]


class LocationTypeMiniSerializer(NumIdModelSerializer):
    class Meta:
        model = LocationType
        fields = ["id", "name", "slug", "color", "icon"]


class LocationTypeSerializer(NumIdModelSerializer):
    """A location type: the editable catalog that names and colours what kind
    of place a location is (#buildings). Nothing is seeded."""

    slug = serializers.SlugField(required=False, allow_blank=True)
    location_count = serializers.SerializerMethodField()

    def get_location_count(self, obj) -> int:
        v = getattr(obj, "location_count_annotated", None)
        return v if v is not None else _visible_count(self, obj, "locations")

    def validate_color(self, value):
        return hex_color_or_blank(value)

    class Meta:
        model = LocationType
        fields = ["id", "name", "slug", "color", "icon", "description",
                  "location_count", "created_at", "updated_at"]
        read_only_fields = ["id", "location_count", "created_at", "updated_at"]


def hex_color_or_blank(value: str) -> str:
    """A ``#rrggbb`` colour in lower case, or blank for "none"."""
    import re

    if value and not re.fullmatch(r"#[0-9a-fA-F]{6}", value):
        raise serializers.ValidationError(
            "Enter a 7-char hex color like #10b981, or leave it empty."
        )
    return (value or "").lower()


AREA_NAME_POSITIONS = (
    "top-left", "top", "top-right", "left", "center", "right",
    "bottom-left", "bottom", "bottom-right",
)
AREA_NAME_SIZES = ("s", "m", "l")


def area_name_style(value) -> dict:
    """How an area's name is drawn: ``position`` (one of nine), ``size``
    (s/m/l), ``color`` (``#rrggbb``, or blank for the theme-aware ink) and
    ``plate`` (a backplate). Every key optional - one left out inherits
    (an area from its plan's default, a plan from the built-in look)."""
    if value is None:
        return {}
    if not isinstance(value, dict):
        raise serializers.ValidationError("Must be an object.")
    unknown = set(value) - {"position", "size", "color", "plate"}
    if unknown:
        raise serializers.ValidationError(
            f"Unknown key: {', '.join(sorted(unknown))}."
        )
    out: dict = {}
    if "position" in value:
        if value["position"] not in AREA_NAME_POSITIONS:
            raise serializers.ValidationError(
                f"position must be one of {', '.join(AREA_NAME_POSITIONS)}."
            )
        out["position"] = value["position"]
    if "size" in value:
        if value["size"] not in AREA_NAME_SIZES:
            raise serializers.ValidationError("size must be s, m or l.")
        out["size"] = value["size"]
    if "color" in value:
        c = value["color"]
        if not isinstance(c, str):
            raise serializers.ValidationError("color must be a string.")
        try:
            out["color"] = hex_color_or_blank(c)
        except serializers.ValidationError:
            raise serializers.ValidationError(
                "color must be a #rrggbb color, or blank for Auto."
            ) from None
    if "plate" in value:
        if not isinstance(value["plate"], bool):
            raise serializers.ValidationError("plate must be true or false.")
        out["plate"] = value["plate"]
    return out


def location_type_ref(t) -> dict | None:
    """How a location names its type: id, name, colour and icon."""
    if t is None:
        return None
    return {"id": str(t.id), "name": t.name, "color": t.color, "icon": t.icon}


class AreaTypeMiniSerializer(NumIdModelSerializer):
    class Meta:
        model = AreaType
        fields = ["id", "name", "slug", "color", "pattern", "icon"]


class AreaTypeSerializer(NumIdModelSerializer):
    """An area type: the editable catalog that names, colours and patterns
    plain floor-plan areas (parking, fence, road…). Nothing is seeded."""

    slug = serializers.SlugField(required=False, allow_blank=True)
    area_count = serializers.SerializerMethodField()

    def get_area_count(self, obj) -> int:
        v = getattr(obj, "area_count_annotated", None)
        return v if v is not None else _visible_count(self, obj, "areas")

    def validate_color(self, value):
        return hex_color_or_blank(value)

    class Meta:
        model = AreaType
        fields = ["id", "name", "slug", "color", "pattern", "icon", "description",
                  "area_count", "created_at", "updated_at"]
        read_only_fields = ["id", "area_count", "created_at", "updated_at"]


class BuildingMaterialMiniSerializer(NumIdModelSerializer):
    class Meta:
        model = BuildingMaterial
        fields = ["id", "name", "slug", "texture", "color", "thickness_mm"]


def building_material_ref(m) -> dict | None:
    """How a wall, a ceiling or a plan names its material."""
    if m is None:
        return None
    return {"id": str(m.id), "name": m.name, "texture": m.texture, "color": m.color,
            "thickness_mm": m.thickness_mm}


class BuildingMaterialSerializer(NumIdModelSerializer):
    """What walls and ceilings are made of: a texture the floor plan draws,
    a colour and a usual thickness."""

    slug = serializers.SlugField(required=False, allow_blank=True)
    wall_count = serializers.SerializerMethodField()

    def get_wall_count(self, obj) -> int:
        """The walls that name it themselves."""
        v = getattr(obj, "wall_count_annotated", None)
        return v if v is not None else _visible_count(self, obj, "walls")

    def validate_color(self, value):
        return hex_color_or_blank(value)

    class Meta:
        model = BuildingMaterial
        fields = ["id", "numid", "name", "slug", "texture", "color", "thickness_mm",
                  "description", "wall_count", "created_at", "updated_at"]
        read_only_fields = ["id", "numid", "wall_count", "created_at", "updated_at"]


class SensitivityLabelMiniSerializer(NumIdModelSerializer):
    """A label for the report dialog's picker (``?picker=1``)."""

    text_color = serializers.CharField(read_only=True)

    class Meta:
        model = SensitivityLabel
        fields = ["id", "name", "slug", "color", "text_color", "icon", "is_default"]


class SensitivityLabelSerializer(ObjectPermsSerializerMixin, NumIdModelSerializer):
    """A sensitivity label: the editable catalog PDF reports are marked
    with (api/sensitivity.py). Setting ``is_default`` takes it from the
    tenant's other labels (the viewset)."""

    text_color = serializers.CharField(read_only=True)
    slug = serializers.SlugField(required=False, allow_blank=True)

    def validate_color(self, value):
        return hex_color_or_blank(value)

    def validate_icon(self, value):
        value = (value or "").strip()
        if value and not re.fullmatch(r"[a-z0-9-]{1,64}", value):
            raise serializers.ValidationError("A Lucide icon name, like shield or lock.")
        return value

    class Meta:
        model = SensitivityLabel
        fields = ["id", "name", "slug", "color", "text_color", "icon", "description",
                  "weight", "is_default", "permissions", "created_at", "updated_at"]
        read_only_fields = ["id", "text_color", "permissions", "created_at", "updated_at"]


def area_type_ref(t) -> dict | None:
    """How an area names its type: id, name, colour, pattern and icon."""
    if t is None:
        return None
    return {"id": str(t.id), "name": t.name, "color": t.color, "pattern": t.pattern,
            "icon": t.icon}


class LocationMiniSerializer(NumIdModelSerializer):
    class Meta:
        model = Location
        fields = ["id", "name", "slug"]


class LocationPickerSerializer(NumIdModelSerializer):
    """A location in a picker (``?picker=1``). ``color`` and ``icon`` are
    what it is drawn with: its own, else its type's."""

    color = serializers.CharField(source="display_color", read_only=True)
    icon = serializers.CharField(source="display_icon", read_only=True)
    location_type = serializers.SerializerMethodField()

    @extend_schema_field(OpenApiTypes.OBJECT)
    def get_location_type(self, obj):
        return location_type_ref(obj.location_type) if obj.location_type_id else None

    class Meta:
        model = Location
        fields = ["id", "name", "slug", "code", "color", "icon", "location_type",
                  "site_id", "parent_id"]


class LocationSerializer(StatusSerializerMixin, NumIdModelSerializer):
    # A site can hold "Rack room" in two different buildings, and the form
    # has no slug field to disambiguate with - so suffix instead of 409.
    slug_autofill_unique = True

    slug = serializers.SlugField(required=False, allow_blank=True)
    site = SiteMiniSerializer(read_only=True)
    parent = LocationMiniSerializer(read_only=True)
    location_type = serializers.SerializerMethodField()
    location_type_id = TenantScopedPrimaryKeyRelatedField(
        source="location_type", queryset=LocationType.objects.all(),
        write_only=True, required=False, allow_null=True,
    )
    child_count = serializers.SerializerMethodField()
    device_count = serializers.SerializerMethodField()
    rack_count = serializers.SerializerMethodField()
    cabinet_count = serializers.SerializerMethodField()
    room_count = serializers.SerializerMethodField()
    document_count = serializers.SerializerMethodField()

    site_id = TenantScopedPrimaryKeyRelatedField(
        source="site", queryset=Site.objects.all(), write_only=True,
    )
    parent_id = TenantScopedPrimaryKeyRelatedField(
        source="parent", queryset=Location.objects.all(),
        write_only=True, required=False, allow_null=True,
    )

    @extend_schema_field(OpenApiTypes.OBJECT)
    def get_location_type(self, obj):
        return location_type_ref(obj.location_type) if obj.location_type_id else None

    def get_child_count(self, obj) -> int:
        return obj.children.count()

    def get_device_count(self, obj) -> int:
        v = getattr(obj, "device_count_annotated", None)
        return v if v is not None else _visible_count(self, obj, "devices")

    def get_rack_count(self, obj) -> int:
        v = getattr(obj, "rack_count_annotated", None)
        return v if v is not None else _visible_count(self, obj, "racks")

    def get_cabinet_count(self, obj) -> int:
        v = getattr(obj, "cabinet_count_annotated", None)
        return v if v is not None else _visible_count(self, obj, "cabinets")

    def get_room_count(self, obj) -> int:
        v = getattr(obj, "room_count_annotated", None)
        return v if v is not None else _visible_count(self, obj, "rooms")

    def get_document_count(self, obj) -> int:
        return Document.objects.filter(
            object_type="api.location", object_id=obj.id
        ).count()

    def validate(self, attrs):
        attrs = super().validate(attrs)
        parent = attrs.get("parent", getattr(self.instance, "parent", None))
        site = attrs.get("site", getattr(self.instance, "site", None))
        if parent is not None:
            if self.instance and parent.pk == self.instance.pk:
                raise serializers.ValidationError(
                    {"parent_id": "A location can't be its own parent."}
                )
            if site is not None and parent.site_id != site.id:
                raise serializers.ValidationError(
                    {"parent_id": "Parent location must be in the same site."}
                )
        if self.instance is not None and site is not None:
            from .models import location_move_error

            err = location_move_error(self.instance, site.pk)
            if err:
                raise serializers.ValidationError({"site_id": err})
        # Short names are unique among siblings - the same site and parent -
        # on write only: two buildings may each have an "F1", and existing
        # data may already repeat one.
        code = (attrs.get("code", getattr(self.instance, "code", "")) or "").strip()
        if "code" in attrs:
            attrs["code"] = code
        code_moved = "code" in attrs or "parent" in attrs or "site" in attrs
        if code and site is not None and code_moved:
            clash = Location.objects.filter(
                site=site, parent=parent, code__iexact=code,
            )
            if self.instance is not None:
                clash = clash.exclude(pk=self.instance.pk)
            if clash.exists():
                raise serializers.ValidationError(
                    {"code": "Another location here already uses this short name."}
                )
        return attrs

    class Meta:
        model = Location
        fields = ["id", "name", "slug", "code", "site", "site_id", "parent", "parent_id",
                  "location_type", "location_type_id",
                  "status", "status_id", "color", "icon", "description",
                  "child_count",
                  "device_count", "rack_count", "cabinet_count", "room_count",
                  "document_count",
                  "created_at", "updated_at"]
        read_only_fields = ["id",  "child_count", "document_count",
                            "created_at", "updated_at"]


# ─── Rooms (Region → Site → Location → Room) ─────────────────────────────────
class RoomMiniSerializer(NumIdModelSerializer):
    class Meta:
        model = Room
        fields = ["id", "name", "slug", "code", "color", "location_id"]


def room_ref(room) -> dict | None:
    """How a device, rack or cabinet names its room: id, name, code and
    colour, for the ColorBadge."""
    if room is None:
        return None
    return {"id": str(room.id), "name": room.name, "code": room.code, "color": room.color}


class RoomSerializer(StatusSerializerMixin, CustomFieldsSerializerMixin,
                     TaggableSerializerMixin, NumIdModelSerializer):
    cf_model = "room"
    # Two buildings can each hold a "Room 210": the slug is unique per
    # location, suffixed only on a clash there.
    slug_autofill_unique = True
    slug_autofill_scope = ("tenant", "location")

    slug = serializers.SlugField(required=False, allow_blank=True)
    location = serializers.SerializerMethodField()
    site = serializers.SerializerMethodField()
    location_id = TenantScopedPrimaryKeyRelatedField(
        source="location", queryset=Location.objects.all(), write_only=True,
    )
    tags = TagSerializer(many=True, read_only=True)
    tag_ids = TenantScopedPrimaryKeyRelatedField(
        source="tags", queryset=Tag.objects.all(),
        write_only=True, required=False, many=True,
    )
    device_count = serializers.SerializerMethodField()
    rack_count = serializers.SerializerMethodField()
    cabinet_count = serializers.SerializerMethodField()

    @extend_schema_field(OpenApiTypes.OBJECT)
    def get_location(self, obj):
        loc = obj.location
        return {"id": str(loc.id), "name": loc.name, "color": loc.display_color,
                "icon": loc.display_icon}

    @extend_schema_field(OpenApiTypes.OBJECT)
    def get_site(self, obj):
        site = obj.location.site
        return {"id": str(site.id), "name": site.name}

    def get_device_count(self, obj) -> int:
        v = getattr(obj, "device_count_annotated", None)
        return v if v is not None else _visible_count(self, obj, "devices")

    def get_rack_count(self, obj) -> int:
        v = getattr(obj, "rack_count_annotated", None)
        return v if v is not None else _visible_count(self, obj, "racks")

    def get_cabinet_count(self, obj) -> int:
        v = getattr(obj, "cabinet_count_annotated", None)
        return v if v is not None else _visible_count(self, obj, "cabinets")

    def validate(self, attrs):
        attrs = super().validate(attrs)
        inst = self.instance
        location = attrs.get("location", getattr(inst, "location", None))
        name = attrs.get("name", getattr(inst, "name", None))
        if location is not None and name:
            clash = Room.objects.filter(location=location, name=name)
            if inst is not None:
                clash = clash.exclude(pk=inst.pk)
            if clash.exists():
                raise serializers.ValidationError(
                    {"name": f"{location.name} already has a room with this name."}
                )
        slug = attrs.get("slug")
        if location is not None and slug:
            clash = Room.objects.filter(location=location, slug=slug)
            if inst is not None:
                clash = clash.exclude(pk=inst.pk)
            if clash.exists():
                raise serializers.ValidationError(
                    {"slug": f"{location.name} already has a room with this slug."}
                )
        if inst is not None and "location" in attrs and attrs["location"].pk != inst.location_id:
            # What stands in it is in its location: it moves out first.
            if inst.devices.exists() or inst.racks.exists() or inst.cabinets.exists():
                raise serializers.ValidationError({"location_id": (
                    "Devices, racks or cabinets are in this room - move them out first."
                )})
        return attrs

    class Meta:
        model = Room
        fields = ["id", "name", "slug", "code", "location", "location_id", "site",
                  "status", "status_id", "color", "description",
                  "device_count", "rack_count", "cabinet_count",
                  "tags", "tag_ids", "custom_fields", "created_at", "updated_at"]
        read_only_fields = ["id", "created_at", "updated_at"]
        # Name and slug per location are checked in validate(), with a
        # message that names the clash; the constraints still guard the table.
        validators = []


# ─── Config Contexts ─────────────────────────────────────────────────────────
class ConfigContextSerializer(NumIdModelSerializer):
    regions = RegionMiniSerializer(many=True, read_only=True)
    sites = SiteMiniSerializer(many=True, read_only=True)
    device_roles = serializers.SerializerMethodField()
    platforms = serializers.SerializerMethodField()

    region_ids = TenantScopedPrimaryKeyRelatedField(
        source="regions", queryset=Region.objects.all(),
        many=True, write_only=True, required=False,
    )
    site_ids = TenantScopedPrimaryKeyRelatedField(
        source="sites", queryset=Site.objects.all(),
        many=True, write_only=True, required=False,
    )
    device_role_ids = TenantScopedPrimaryKeyRelatedField(
        source="device_roles", queryset=DeviceRole.objects.all(),
        many=True, write_only=True, required=False,
    )
    platform_ids = TenantScopedPrimaryKeyRelatedField(
        source="platforms", queryset=Platform.objects.all(),
        many=True, write_only=True, required=False,
    )
    # Match on any of these tags (the device's/VM's own tags).
    tags = TagSerializer(many=True, read_only=True)
    tag_ids = TenantScopedPrimaryKeyRelatedField(
        source="tags", queryset=Tag.objects.filter(tenant__isnull=False),
        many=True, write_only=True, required=False,
    )

    @extend_schema_field(serializers.ListField())
    def get_device_roles(self, obj):
        return [{"id": str(r.id), "name": r.name} for r in obj.device_roles.all()]

    @extend_schema_field(serializers.ListField())
    def get_platforms(self, obj):
        return [{"id": str(p.id), "name": p.name} for p in obj.platforms.all()]

    def validate_data(self, value):
        if not isinstance(value, dict):
            raise serializers.ValidationError("Data must be a JSON object.")
        return value

    def validate_tag_ids(self, value):
        """The context's own tenant's tags only: never a deployment-global tag
        (it is not the tenant's to match on) nor another tenant's."""
        from api.views import _get_active_tenant

        if self.instance is not None:
            tenant_id = self.instance.tenant_id
        else:
            request = self.context.get("request")
            tenant = _get_active_tenant(request) if request else None
            tenant_id = tenant.pk if tenant else None
        bad = [t.name for t in value if t.tenant_id is None or t.tenant_id != tenant_id]
        if bad:
            raise serializers.ValidationError(
                f"Not a tag of this tenant: {', '.join(sorted(bad))}.")
        return value

    class Meta:
        model = ConfigContext
        fields = ["id", "name", "weight", "is_active", "description", "data",
                  "regions", "region_ids", "sites", "site_ids",
                  "device_roles", "device_role_ids", "platforms", "platform_ids",
                  "tags", "tag_ids",
                  "created_at", "updated_at"]
        read_only_fields = ["id", "created_at", "updated_at"]


# ─── Export templates ────────────────────────────────────────────────────────
class ExportTemplateSerializer(NumIdModelSerializer):
    object_type_label = serializers.SerializerMethodField()
    is_directory = serializers.BooleanField(read_only=True)

    def get_object_type_label(self, obj) -> str:
        from auth_api.object_types import _registry

        entry = _registry().get(obj.object_type)
        return entry["label"] if entry else obj.object_type

    def validate_object_type(self, value):
        from auth_api.object_types import is_registered, model_for

        from .export_templates import has_secret_fields, template_subject_allowed

        if not is_registered(value):
            raise serializers.ValidationError("Unknown object type.")
        # A type with a credential field (webhooks, automation targets,
        # device credentials) is never a template's subject (#193).
        if has_secret_fields(model_for(value)):
            raise serializers.ValidationError(
                "This type carries credentials and cannot be exported by template."
            )
        # Nor are accounts, groups and grants: a template shows them by name
        # at most.
        if not template_subject_allowed(model_for(value)):
            raise serializers.ValidationError("This type cannot be exported by template.")
        return value

    def validate_template_code(self, value):
        # Compile-check the template so syntax errors surface on save, not
        # render - with the renderers' own environment, so a template using
        # the address filters compiles the way it will run.
        from jinja2 import TemplateError

        from .export_templates import _env

        try:
            _env().from_string(value or "")
        except TemplateError as exc:
            raise serializers.ValidationError(f"Template syntax error: {exc}")
        return value

    def validate_ignore_lint_patterns(self, value):
        from .cli_lint import clean_patterns

        try:
            return clean_patterns(value)
        except ValueError as exc:
            raise serializers.ValidationError(str(exc)) from exc

    def validate(self, attrs):
        """A target path ending in ``/`` is a directory: the template writes
        one file per ``{% file %}`` block. Only a device template has one, a
        directory never steps out with ``..``, and a file block needs one."""
        from jinja2 import TemplateError

        from .export_templates import _env

        attrs = super().validate(attrs)
        inst = self.instance
        target = attrs.get("target_path", inst.target_path if inst else "") or ""
        object_type = attrs.get("object_type", inst.object_type if inst else "")
        code = attrs.get("template_code", inst.template_code if inst else "") or ""
        if target.endswith("/"):
            if object_type != "device":
                raise serializers.ValidationError(
                    {"target_path": "Only a device template renders a directory of files."}
                )
            if ".." in target.split("/") or any(
                ord(c) < 32 or ord(c) == 127 for c in target
            ):
                raise serializers.ValidationError(
                    {"target_path": "A directory cannot contain .. or control characters."}
                )
        else:
            env = _env()
            try:
                env.from_string(code)
            except TemplateError:
                return attrs  # validate_template_code has said so
            if env.file_blocks:
                raise serializers.ValidationError(
                    {"target_path": "A template with file blocks needs a target path "
                                    "ending in / (the directory they land in)."}
                )
        return attrs

    class Meta:
        model = ExportTemplate
        fields = ["id", "name", "object_type", "object_type_label", "description",
                  "template_code", "mime_type", "file_extension", "as_attachment",
                  "target_path", "bundle_path", "is_directory",
                  "lint_family", "ignore_lint_patterns",
                  "created_at", "updated_at"]
        read_only_fields = ["id", "object_type_label", "bundle_path", "is_directory",
                            "created_at", "updated_at"]
        # A template body round-trips byte for byte: DRF trims a CharField by
        # default, which dropped the last newline of every saved template.
        extra_kwargs = {"template_code": {"trim_whitespace": False}}


class ExportTemplateMiniSerializer(NumIdModelSerializer):
    is_directory = serializers.BooleanField(read_only=True)

    class Meta:
        model = ExportTemplate
        fields = ["id", "name", "object_type", "target_path", "bundle_path", "is_directory"]


class ConfigBundleSerializer(NumIdModelSerializer):
    """The files a device role needs, as the templates that render them."""

    templates = ExportTemplateMiniSerializer(many=True, read_only=True)
    template_ids = TenantScopedPrimaryKeyRelatedField(
        source="templates", queryset=ExportTemplate.objects.all(),
        write_only=True, required=False, many=True,
    )
    roles = serializers.SerializerMethodField()
    role_ids = TenantScopedPrimaryKeyRelatedField(
        source="roles", queryset=DeviceRole.objects.all(),
        write_only=True, required=False, many=True,
    )

    @extend_schema_field(OpenApiTypes.OBJECT)
    def get_roles(self, obj):
        return [
            {"id": str(r.id), "name": r.name, "slug": r.slug, "color": r.color}
            for r in obj.roles.all()
        ]

    def validate_template_ids(self, value):
        wrong = [t.name for t in value if t.object_type != "device"]
        if wrong:
            raise serializers.ValidationError(
                f"Only device templates go in a bundle; not {', '.join(wrong)}."
            )
        return value

    def validate(self, attrs):
        attrs = super().validate(attrs)
        paths: dict[str, str] = {}
        for t in attrs.get("templates", []):
            # Directory templates may share a directory (.link and .network
            # files side by side); a name clash there shows at render time.
            if t.is_directory:
                continue
            if t.bundle_path in paths:
                raise serializers.ValidationError(
                    {"template_ids": f"{paths[t.bundle_path]} and {t.name} both land "
                                     f"at {t.bundle_path}; give one a target path."}
                )
            paths[t.bundle_path] = t.name
        return attrs

    class Meta:
        model = ConfigBundle
        fields = ["id", "numid", "name", "description", "templates", "template_ids",
                  "roles", "role_ids", "created_at", "updated_at"]
        read_only_fields = ["id", "numid", "created_at", "updated_at"]


class LabelTemplateSerializer(OwningSiteSerializerMixin, ObjectPermsSerializerMixin,
                              NumIdModelSerializer):
    """A printable per-object label template (Jinja2 HTML + QR, sized in mm)."""

    object_type_label = serializers.SerializerMethodField()
    # Optional device/VM targeting. Empty = applies to every object of the type;
    # several templates may match one object, so a device can carry more labels.
    device_type_ids = TenantScopedPrimaryKeyRelatedField(
        source="device_types", many=True, required=False,
        queryset=DeviceType.objects.all(),
    )
    role_ids = TenantScopedPrimaryKeyRelatedField(
        source="roles", many=True, required=False,
        queryset=DeviceRole.objects.all(),
    )
    device_types_detail = serializers.SerializerMethodField()
    roles_detail = serializers.SerializerMethodField()

    def get_device_types_detail(self, obj) -> list:
        return [{"id": str(d.pk), "name": d.model} for d in obj.device_types.all()]

    def get_roles_detail(self, obj) -> list:
        return [{"id": str(r.pk), "name": r.name} for r in obj.roles.all()]

    def get_object_type_label(self, obj) -> str:
        from auth_api.object_types import _registry

        entry = _registry().get(obj.object_type)
        return entry["label"] if entry else obj.object_type

    def validate_object_type(self, value):
        from auth_api.object_types import is_registered, model_for

        from .export_templates import has_secret_fields, template_subject_allowed

        if not is_registered(value):
            raise serializers.ValidationError("Unknown object type.")
        # A type with a credential field is never a label's subject (#205).
        if has_secret_fields(model_for(value)):
            raise serializers.ValidationError(
                "This type carries credentials and cannot be labelled by template."
            )
        if not template_subject_allowed(model_for(value)):
            raise serializers.ValidationError("This type cannot be labelled by template.")
        return value

    def _check_jinja(self, value, html=True):
        from jinja2 import TemplateError

        from .label_templates import label_env

        try:
            # What it is rendered in: compiling works out constant sums, and
            # here within the limits of a render.
            label_env(html=html).from_string(value or "")
        except TemplateError as exc:
            raise serializers.ValidationError(f"Template syntax error: {exc}") from None
        return value

    def validate_template_html(self, value):
        return self._check_jinja(value)

    def validate_qr_content(self, value):
        return self._check_jinja(value, html=False)

    def create(self, validated_data):
        request = self.context.get("request")
        if request and getattr(request.user, "is_authenticated", False):
            validated_data.setdefault("created_by", request.user)
        return super().create(validated_data)

    class Meta:
        from .models import LabelTemplate

        model = LabelTemplate
        fields = ["id", "name", "object_type", "object_type_label", "description",
                  "width_mm", "height_mm", "margin_mm", "template_html", "css",
                  "qr_enabled", "qr_content", "qr_size_mm", "is_default",
                  "device_type_ids", "role_ids",
                  "device_types_detail", "roles_detail",
                  "owning_site", "owning_site_id", "permissions",
                  "created_at", "updated_at"]
        read_only_fields = ["id", "object_type_label", "device_types_detail",
                            "roles_detail", "created_at", "updated_at"]
        # Template bodies are stored exactly as sent - see ExportTemplateSerializer.
        extra_kwargs = {f: {"trim_whitespace": False}
                        for f in ("template_html", "css", "qr_content")}


# ─── Virtual chassis (switch stacks) ─────────────────────────────────────────
class VirtualChassisMiniSerializer(NumIdModelSerializer):
    class Meta:
        model = VirtualChassis
        fields = ["id", "name", "domain"]


class VirtualChassisSerializer(
    CustomFieldsSerializerMixin, TaggableSerializerMixin, NumIdModelSerializer
):
    cf_model = "virtualchassis"
    master = DeviceMiniSerializer(read_only=True)
    master_id = TenantScopedPrimaryKeyRelatedField(
        source="master", queryset=Device.objects.all(),
        write_only=True, required=False, allow_null=True,
    )
    members = serializers.SerializerMethodField()
    member_count = serializers.SerializerMethodField()
    # The stack's management addresses come from its master device.
    primary_ip = serializers.SerializerMethodField()
    oob_ip = serializers.SerializerMethodField()
    tags = TagSerializer(many=True, read_only=True)
    tag_ids = TenantScopedPrimaryKeyRelatedField(
        source="tags", queryset=Tag.objects.all(),
        write_only=True, required=False, many=True,
    )

    @staticmethod
    def _ip_mini(ip):
        return (
            {"id": str(ip.id), "ip_address": ip.ip_address} if ip else None
        )

    @extend_schema_field(OpenApiTypes.OBJECT)
    def get_primary_ip(self, obj):
        return self._ip_mini(obj.master.primary_ip if obj.master_id else None)

    @extend_schema_field(OpenApiTypes.OBJECT)
    def get_oob_ip(self, obj):
        return self._ip_mini(obj.master.oob_ip if obj.master_id else None)

    def _members(self, obj):
        """The stack's members the reader may view (#637), by position: the
        list viewset's prefetch when it ran (same order), else one query."""
        from .visible_ips import may_name

        if "members" in getattr(obj, "_prefetched_objects_cache", {}):
            rows = obj.members.all()
        else:
            rows = obj.members.select_related("status").order_by("vc_position", "name")
        return [d for d in rows if may_name(d, self.context, "device")]

    @extend_schema_field(serializers.ListField())
    def get_members(self, obj):
        return [
            {
                "id": str(d.id), "name": d.name,
                "vc_position": d.vc_position, "vc_priority": d.vc_priority,
                "is_master": obj.master_id == d.pk,
                "serial_number": d.serial_number,
                # For the stack faceplates - saved layouts live on the type.
                "device_type_id": str(d.device_type_id) if d.device_type_id else None,
                "status": (
                    {"id": str(d.status_id), "name": d.status.name,
                     "color": d.status.color,
                     "text_color": d.status.text_color}
                    if d.status_id else None
                ),
            }
            for d in self._members(obj)
        ]

    def get_member_count(self, obj) -> int:
        return len(self._members(obj))

    def validate(self, attrs):
        attrs = super().validate(attrs)
        self._check_auto_connect(attrs)
        return attrs

    def _check_auto_connect(self, attrs):
        """Turning auto-connect on or off makes and deletes cables: the
        caller needs cable add and delete at every member's site."""
        from auth_api import rbac

        from .views import _get_active_tenant

        changed = [f for f in ("auto_connect_stack", "auto_connect_power")
                   if f in attrs and bool(attrs[f]) != bool(
                       getattr(self.instance, f, False))]
        request = self.context.get("request")
        if not changed or request is None:
            return
        from .cable_scope import may_cable_between

        user = request.user
        tenant = _get_active_tenant(request)
        sites = set()
        if self.instance is not None:
            sites = set(self.instance.members.values_list("site_id", flat=True))
            # Switching off deletes every auto cable, ones still ending on a
            # former member too: their ends' sites count as well.
            from .cable_scope import auto_cable_end_sites

            sites |= auto_cable_end_sites(self.instance)
        for action in ("add", "delete"):
            # The cables run between the members: one grant must reach
            # every member's site, as every end of a cable must be inside.
            ok = rbac.has_action(user, tenant, "cable", action) and (
                may_cable_between(user, tenant, action, sites))
            if not ok:
                raise serializers.ValidationError({changed[0]: (
                    f"Needs cable {action} rights at the stack's sites.")})

    def validate_master_id(self, value):
        # The master must be (or become) a member of this chassis.
        if value is not None and self.instance is not None:
            if value.virtual_chassis_id != self.instance.pk:
                raise serializers.ValidationError(
                    "The master must be a member of this chassis."
                )
        return value

    class Meta:
        model = VirtualChassis
        fields = ["id", "name", "domain", "master", "master_id", "stack_topology",
                  "auto_connect_stack", "auto_connect_power",
                  "members", "member_count", "primary_ip", "oob_ip",
                  "description", "comments",
                  "tags", "tag_ids", "custom_fields",
                  "created_at", "updated_at"]
        read_only_fields = ["id", "members", "member_count",
                            "created_at", "updated_at"]


# ─── PLC stations (#570) ─────────────────────────────────────────────────────
class StationMiniSerializer(NumIdModelSerializer):
    class Meta:
        model = Station
        fields = ["id", "name"]


class StationSerializer(
    CustomFieldsSerializerMixin, TaggableSerializerMixin, NumIdModelSerializer
):
    """A PLC station: its controller, its slots and how they hang. The
    members are Device rows; this lists them by slot with what the station
    page draws beside the device itself - its I/O summary and order number.

    ``controller_id`` is required on create: the controller joins the
    station in ``controller_slot`` (its first slot plus one, the slot after
    a power supply, unless given). A new controller on update joins in the
    next free slot unless it is a member already; the old one stays a
    module."""

    cf_model = "station"
    controller = serializers.SerializerMethodField()
    controller_id = TenantScopedPrimaryKeyRelatedField(
        source="controller", queryset=Device.objects.all(),
        write_only=True, required=False, allow_null=False,
    )
    controller_slot = serializers.IntegerField(
        write_only=True, required=False, min_value=0, max_value=999,
    )
    #: There is a controller, one the caller may not view.
    controller_hidden = serializers.SerializerMethodField()
    site = serializers.SerializerMethodField()
    members = serializers.SerializerMethodField()
    member_count = serializers.SerializerMethodField()
    layout = serializers.SerializerMethodField()
    tags = TagSerializer(many=True, read_only=True)
    tag_ids = TenantScopedPrimaryKeyRelatedField(
        source="tags", queryset=Tag.objects.all(),
        write_only=True, required=False, many=True,
    )

    @extend_schema_field(OpenApiTypes.OBJECT)
    def get_controller(self, obj):
        from .visible_ips import may_name

        c = obj.controller
        if not may_name(c, self.context, "device"):
            return None
        return {"id": str(c.id), "name": c.name, "slot": c.station_slot}

    def get_controller_hidden(self, obj) -> bool:
        from .visible_ips import may_name

        c = obj.controller
        return c is not None and not may_name(c, self.context, "device")

    @extend_schema_field(OpenApiTypes.OBJECT)
    def get_site(self, obj):
        site = obj.site
        return {"id": str(site.id), "name": site.name} if site else None

    def _members(self, obj):
        """The members the caller may view; ``member_count`` counts them
        all."""
        from .stations import members
        from .visible_ips import may_name

        if "members" in getattr(obj, "_prefetched_objects_cache", {}):
            rows = list(obj.members.all())
        else:
            rows = members(obj)
        return [d for d in rows if may_name(d, self.context, "device")]

    def get_member_count(self, obj) -> int:
        n = getattr(obj, "member_n", None)
        if n is not None:
            return n
        return obj.members.count()

    @extend_schema_field(serializers.ListField())
    @detail_only(None)
    def get_members(self, obj):
        from .stations import io_of, io_summary

        return [
            {
                "id": str(d.id), "name": d.name, "slot": d.station_slot,
                "is_controller": obj.controller_id == d.pk,
                "device_type": (
                    {"id": str(d.device_type_id), "name": d.device_type.name,
                     "part_number": d.device_type.part_number,
                     "width_mm": d.device_type.width_mm,
                     "io": io_of(d.device_type),
                     "io_summary": io_summary(io_of(d.device_type))}
                    if d.device_type_id else None
                ),
                "role": (
                    {"id": str(d.role_id), "name": d.role.name, "color": d.role.color}
                    if d.role_id else None
                ),
                "status": (
                    {"id": str(d.status_id), "name": d.status.name,
                     "color": d.status.color, "text_color": d.status.text_color}
                    if d.status_id else None
                ),
                "serial_number": d.serial_number,
                "software_version": d.software_version,
                "cabinet": ({"id": str(d.cabinet_id), "name": d.cabinet.name}
                            if d.cabinet_id else None),
                "din_rail": ({"id": str(d.din_rail_id), "label": d.din_rail.label}
                             if d.din_rail_id else None),
                "din_offset_mm": d.din_offset_mm,
            }
            for d in self._members(obj)
        ]

    @extend_schema_field(OpenApiTypes.OBJECT)
    @detail_only(None)
    def get_layout(self, obj):
        from .stations import layout

        return layout(self._members(obj))

    def validate_controller_id(self, value):
        from .visible_ips import may_name, named

        inst = self.instance
        if not may_name(value, self.context, "device"):
            raise serializers.ValidationError(
                f'Invalid pk "{value.pk}" - object does not exist.')
        if inst is not None and inst.controller_id not in (None, value.pk) and not may_name(
                inst.controller, self.context, "device"):
            raise serializers.ValidationError(
                "The station has a controller you may not view.")
        if inst is not None and inst.controller_id is None and inst.site_id is not None \
                and value.site_id != inst.site_id:
            raise serializers.ValidationError(
                f"The station is at {inst.site.name}: pick a controller there.")
        if value.station_id and (self.instance is None or value.station_id != self.instance.pk):
            raise serializers.ValidationError(
                f"{value.name} is in "
                f"{named(value.station, self.context, 'station', 'another station')} "
                "already: take it out there first.")
        if self.instance is not None and value.station_id != self.instance.pk:
            others = self.instance.members.exclude(site_id=value.site_id)
            if others.exists():
                raise serializers.ValidationError(
                    f"{value.name} is at another site than the station's modules.")
        return value

    def validate_name(self, value):
        from .views import _get_active_tenant

        request = self.context.get("request")
        tenant = _get_active_tenant(request) if request else None
        taken = Station.objects.filter(tenant=tenant, name=value).exclude(
            pk=getattr(self.instance, "pk", None))
        if tenant is not None and taken.exists():
            raise serializers.ValidationError(f"{value} is taken.")
        return value

    def validate(self, attrs):
        from .visible_ips import named

        attrs = super().validate(attrs)
        inst = self.instance
        if inst is None and attrs.get("controller") is None:
            raise serializers.ValidationError({"controller_id": "Pick the controller."})
        first = attrs.get("first_slot", getattr(inst, "first_slot", 0))
        if inst is not None and "first_slot" in attrs:
            low = inst.members.filter(station_slot__lt=first).order_by("station_slot").first()
            if low is not None:
                raise serializers.ValidationError({"first_slot": (
                    f"{named(low, self.context, 'device', 'A module')} is in slot {low.station_slot}: renumber it first.")})
        slot = attrs.get("controller_slot")
        if slot is not None and slot < first:
            raise serializers.ValidationError(
                {"controller_slot": f"The slots start at {first}."})
        if slot is not None and inst is not None:
            controller = attrs.get("controller", inst.controller)
            clash = inst.members.filter(station_slot=slot).exclude(
                pk=getattr(controller, "pk", None)).first()
            if clash is not None:
                raise serializers.ValidationError(
                    {"controller_slot": f"Slot {slot} is taken by "
                     f"{named(clash, self.context, 'device', 'another device')}."})
        return attrs

    def _seat_controller(self, station, slot):
        """The controller joins its station - a Device save, so its change
        log has the entry."""
        from .stations import next_slot

        c = station.controller
        if c is None:
            return
        if c.station_id == station.pk:
            if slot is None or slot == c.station_slot:
                return
        elif slot is None:
            slot = next_slot(station)
        c.station, c.station_slot = station, slot
        c.save(update_fields=["station", "station_slot", "updated_at"])

    def create(self, validated_data):
        slot = validated_data.pop("controller_slot", None)
        station = super().create(validated_data)
        if slot is None:
            # A controller sits after the power supply: S7-1500 CPU in 1.
            slot = station.first_slot + 1
        self._seat_controller(station, slot)
        return station

    def update(self, instance, validated_data):
        slot = validated_data.pop("controller_slot", None)
        station = super().update(instance, validated_data)
        self._seat_controller(station, slot)
        return station

    class Meta:
        model = Station
        fields = ["id", "numid", "name", "controller", "controller_hidden",
                  "controller_id", "controller_slot",
                  "first_slot", "site", "members", "member_count", "layout",
                  "description", "comments", "tags", "tag_ids", "custom_fields",
                  "created_at", "updated_at"]
        read_only_fields = ["id", "numid", "members", "member_count", "layout",
                            "created_at", "updated_at"]


# ─── L2VPN (EVPN / VXLAN / VPWS overlays) ────────────────────────────────────
class L2VPNMiniSerializer(NumIdModelSerializer):
    class Meta:
        model = L2VPN
        fields = ["id", "name", "slug", "type"]


class L2VPNTerminationSerializer(serializers.ModelSerializer):
    l2vpn_id = TenantScopedPrimaryKeyRelatedField(
        source="l2vpn", queryset=L2VPN.objects.all(), write_only=True,
    )
    l2vpn = L2VPNMiniSerializer(read_only=True)
    vlan = serializers.SerializerMethodField()
    interface = serializers.SerializerMethodField()
    vm_interface = serializers.SerializerMethodField()
    vlan_id = TenantScopedPrimaryKeyRelatedField(
        source="vlan", queryset=VLAN.objects.all(),
        write_only=True, required=False, allow_null=True,
    )
    interface_id = TenantScopedPrimaryKeyRelatedField(
        source="interface", queryset=Interface.objects.all(),
        write_only=True, required=False, allow_null=True,
    )
    vm_interface_id = TenantScopedPrimaryKeyRelatedField(
        source="vm_interface", queryset=VMInterface.objects.all(),
        write_only=True, required=False, allow_null=True,
    )

    @extend_schema_field(OpenApiTypes.OBJECT)
    def get_vlan(self, obj):
        v = obj.vlan
        return (
            {"id": str(v.id), "vlan_id": v.vlan_id, "name": v.name}
            if v else None
        )

    @extend_schema_field(OpenApiTypes.OBJECT)
    def get_interface(self, obj):
        i = obj.interface
        if i is None:
            return None
        return {"id": str(i.id), "name": i.name,
                "device": {"id": str(i.device_id), "name": i.device.name}}

    @extend_schema_field(OpenApiTypes.OBJECT)
    def get_vm_interface(self, obj):
        i = obj.vm_interface
        if i is None:
            return None
        return {"id": str(i.id), "name": i.name,
                "vm": {"id": str(i.vm_id), "name": i.vm.name}}

    def validate(self, attrs):
        attrs = super().validate(attrs)
        vlan = attrs.get("vlan", getattr(self.instance, "vlan", None))
        iface = attrs.get("interface", getattr(self.instance, "interface", None))
        vmi = attrs.get(
            "vm_interface", getattr(self.instance, "vm_interface", None)
        )
        if sum(1 for x in (vlan, iface, vmi) if x is not None) != 1:
            raise serializers.ValidationError(
                "A termination attaches exactly one of a VLAN, an interface, "
                "or a VM interface."
            )
        # Endpoints terminate at most one L2VPN.
        for field, obj in (("vlan", vlan), ("interface", iface),
                           ("vm_interface", vmi)):
            if obj is None:
                continue
            clash = L2VPNTermination.objects.filter(**{field: obj})
            if self.instance is not None:
                clash = clash.exclude(pk=self.instance.pk)
            if clash.exists():
                raise serializers.ValidationError(
                    {f"{field}_id": f"{obj} already terminates an L2VPN."}
                )
        return attrs

    class Meta:
        model = L2VPNTermination
        fields = ["id", "l2vpn", "l2vpn_id", "vlan", "vlan_id",
                  "interface", "interface_id",
                  "vm_interface", "vm_interface_id",
                  "created_at", "updated_at"]
        read_only_fields = ["id", "created_at", "updated_at"]


class L2VPNSerializer(StatusSerializerMixin,
    CustomFieldsSerializerMixin, TaggableSerializerMixin, NumIdModelSerializer
):
    cf_model = "l2vpn"
    slug = serializers.SlugField(required=False, allow_blank=True)
    type_display = serializers.CharField(
        source="get_type_display", read_only=True
    )
    import_targets = RouteTargetMiniSerializer(many=True, read_only=True)
    export_targets = RouteTargetMiniSerializer(many=True, read_only=True)
    import_target_ids = TenantScopedPrimaryKeyRelatedField(
        source="import_targets", queryset=RouteTarget.objects.all(),
        write_only=True, required=False, many=True,
    )
    export_target_ids = TenantScopedPrimaryKeyRelatedField(
        source="export_targets", queryset=RouteTarget.objects.all(),
        write_only=True, required=False, many=True,
    )
    terminations = ViewableListSerializer(
        child=L2VPNTerminationSerializer(), read_only=True,
        rbac_slug="l2vpntermination", tenant_path="l2vpn__tenant",
    )
    termination_count = serializers.SerializerMethodField()
    tags = TagSerializer(many=True, read_only=True)
    tag_ids = TenantScopedPrimaryKeyRelatedField(
        source="tags", queryset=Tag.objects.all(),
        write_only=True, required=False, many=True,
    )

    vrf = VRFMiniSerializer(read_only=True)
    vrf_id = TenantScopedPrimaryKeyRelatedField(
        source="vrf", queryset=VRF.objects.all(),
        write_only=True, required=False, allow_null=True,
    )
    vtep_count = serializers.SerializerMethodField()

    def get_termination_count(self, obj) -> int:
        # The ends the reader may view, as ``terminations`` lists (#448).
        n = getattr(obj, "termination_count_annotated", None)
        return n if n is not None else _visible_count(self, obj, "terminations")

    def get_vtep_count(self, obj) -> int:
        annotated = getattr(obj, "vtep_count_annotated", None)
        return annotated if annotated is not None else _visible_count(self, obj, "vtep_memberships")

    def validate(self, attrs):
        attrs = super().validate(attrs)
        get = lambda f: attrs.get(f, getattr(self.instance, f, None))  # noqa: E731
        if get("vrf") is not None and get("type") not in L2VPN.EVPN_TYPES:
            raise serializers.ValidationError(
                {"vrf_id": "Only an EVPN overlay carries a table (an L3VNI)."}
            )
        return attrs

    class Meta:
        model = L2VPN
        fields = ["id", "name", "slug", "type", "type_display", "identifier",
                  "vrf", "vrf_id", "vtep_count",
                  "status", "status_id", "import_targets", "import_target_ids",
                  "export_targets", "export_target_ids",
                  "terminations", "termination_count",
                  "description", "comments", "tags", "tag_ids",
                  "custom_fields", "created_at", "updated_at"]
        read_only_fields = ["id", "type_display", "terminations",
                            "termination_count", "created_at", "updated_at"]


# ─── Floor plans ─────────────────────────────────────────────────────────────
class FloorTileTypeMiniSerializer(NumIdModelSerializer):
    class Meta:
        model = FloorTileType
        fields = ["id", "name", "slug", "color", "icon",
                  "default_width", "default_height", "is_zone", "has_fov",
                  "default_mount"]


class SiteMarkerSerializer(serializers.ModelSerializer):
    """A free marker on the geographic Site map. ``type`` mirrors the
    floor-plan tile contract: exactly one of tile_type_id / role_type_id."""

    tile_type_id = TenantScopedPrimaryKeyRelatedField(
        source="tile_type", queryset=FloorTileType.objects.all(),
        write_only=True, required=False, allow_null=True,
    )
    role_type_id = TenantScopedPrimaryKeyRelatedField(
        source="role_type", queryset=DeviceRole.objects.all(),
        write_only=True, required=False, allow_null=True,
    )
    device_id = TenantScopedPrimaryKeyRelatedField(
        source="device", queryset=Device.objects.all(),
        write_only=True, required=False, allow_null=True,
    )
    device = serializers.SerializerMethodField()
    type = serializers.SerializerMethodField()

    @extend_schema_field(OpenApiTypes.OBJECT)
    def get_device(self, obj):
        """The marker's device; one the reader may not view reads
        ``{id: null, name: "Hidden", hidden: true}`` (#453)."""
        if obj.device_id is None:
            return None
        viewable = self._viewable_devices(obj)
        if viewable is not None and not viewable.may_view("device", obj.device_id):
            return {"id": None, "name": "Hidden", "hidden": True}
        return {"id": str(obj.device_id), "name": obj.device.name}

    def _viewable_devices(self, obj):
        """A ``ViewableRows`` for the request, primed once with the devices
        of every row a list serialises; None without a request or for a
        superuser."""
        if not hasattr(self, "_marker_devices"):
            request = self.context.get("request") if self.context else None
            user = getattr(request, "user", None)
            self._marker_devices = None
            if user is not None and not getattr(user, "is_superuser", False):
                from api.views import _get_active_tenant
                from auth_api import rbac

                self._marker_devices = rbac.ViewableRows(user, _get_active_tenant(request))
                parent = getattr(self, "parent", None)
                rows = (
                    parent.instance
                    if isinstance(parent, serializers.ListSerializer)
                    and isinstance(parent.instance, list) else [obj]
                )
                self._marker_devices.prime("device", {r.device_id for r in rows})
        return self._marker_devices

    @extend_schema_field(OpenApiTypes.OBJECT)
    def get_type(self, obj):
        t = obj.type_obj
        if t is None:
            return None
        return {
            "id": str(t.id),
            "name": t.name,
            "color": getattr(t, "color", "") or "",
            "icon": getattr(t, "icon", "") or "",
            "has_fov": bool(getattr(t, "has_fov", False)),
            "kind": "tile_type" if obj.tile_type_id else "role",
        }

    def validate(self, attrs):
        attrs = super().validate(attrs)
        tile = attrs.get("tile_type", getattr(self.instance, "tile_type", None))
        role = attrs.get("role_type", getattr(self.instance, "role_type", None))
        if bool(tile) == bool(role):
            raise serializers.ValidationError(
                {"tile_type_id": "Pick exactly one of tile type or device role."}
            )
        return attrs

    class Meta:
        model = SiteMarker
        fields = ["id", "latitude", "longitude", "tile_type_id", "role_type_id",
                  "type", "device", "device_id", "label", "description",
                  "fov_direction", "fov_deg", "fov_distance_m", "fov_ptz",
                  "created_at", "updated_at"]
        read_only_fields = ["id", "created_at", "updated_at"]


class FloorTileTypeSerializer(NumIdModelSerializer):
    slug = serializers.SlugField(required=False, allow_blank=True)
    tile_count = serializers.SerializerMethodField()

    def get_tile_count(self, obj) -> int:
        v = getattr(obj, "tile_count_annotated", None)
        return v if v is not None else _visible_count(self, obj, "tiles")

    class Meta:
        model = FloorTileType
        fields = ["id", "numid", "name", "slug", "color", "icon",
                  "default_width", "default_height", "is_zone", "has_fov",
                  "default_mount", "perforated", "description", "tile_count",
                  "created_at", "updated_at"]
        read_only_fields = ["id", "numid", "tile_count",
                            "created_at", "updated_at"]


class FloorPlanMiniSerializer(NumIdModelSerializer):
    # The floor plan a floor belongs to, so two floors named "1" in two
    # buildings can be told apart in a picker.
    stack_name = serializers.CharField(source="stack.name", read_only=True, default=None)

    class Meta:
        model = FloorPlan
        fields = ["id", "name", "stack_name", "grid_width", "grid_height", "kind", "location_id"]


class FloorPlanFloorSerializer(serializers.ModelSerializer):
    """A floor as its floor plan lists it - the switcher's row. ``view_of``
    names the plan a live view shows. ``elevation`` is the floor's height in
    mm: its ``elevation_mm``, else on an aligned floor plan worked out from
    the floors below (``floor_stacks.stack_elevations``); null otherwise."""

    view_of = serializers.SerializerMethodField()
    elevation = serializers.SerializerMethodField()

    def get_elevation(self, obj) -> int | None:
        computed = self.context.get("elevations")
        if computed is not None and obj.pk in computed:
            return computed[obj.pk]
        return int(obj.elevation_mm) if obj.elevation_mm is not None else None

    @extend_schema_field(OpenApiTypes.OBJECT)
    def get_view_of(self, obj):
        if obj.kind != "view":
            return None
        src = obj.source
        return {"id": str(src.pk), "name": src.name} if src is not None else None

    class Meta:
        model = FloorPlan
        fields = ["id", "numid", "name", "floor_order", "location_id", "kind", "view_of",
                  "elevation_mm", "elevation", "ceiling_mm", "slab_mm", "grid_width",
                  "grid_height", "cell_mm", "align_dx", "align_dy", "align_rot"]


def _floor_plan_site(obj):
    """A floor plan's (or a floor's) site: its own, else - for a row a
    process on an older release wrote during an upgrade - its location's."""
    if obj.site_id is not None:
        return obj.site
    return obj.location.site if obj.location_id is not None else None


class FloorPlanStackSerializer(TaggableSerializerMixin, serializers.ModelSerializer):
    """A floor plan (``FloorPlanStack``): a building or hall and its floors in
    order. ``site`` is required; ``location`` is optional - a floor plan with
    none is site-wide. An older client that sends only ``location_id`` gets
    that location's site. ``floors`` holds the floors the reader may view;
    writes to floors go through the floor-plan endpoints and the stack's
    ``floors/``, ``reorder/`` and ``merge/`` actions."""

    location = LocationMiniSerializer(read_only=True, allow_null=True)
    location_id = TenantScopedPrimaryKeyRelatedField(
        source="location", queryset=Location.objects.all(), write_only=True,
        required=False, allow_null=True,
    )
    site = serializers.SerializerMethodField()
    site_id = TenantScopedPrimaryKeyRelatedField(
        source="site", queryset=Site.objects.all(), write_only=True, required=False,
    )
    floors = serializers.SerializerMethodField()
    floor_count = serializers.SerializerMethodField()
    last_edited = serializers.SerializerMethodField()
    tags = TagSerializer(many=True, read_only=True)
    tag_ids = TenantScopedPrimaryKeyRelatedField(
        source="tags", queryset=Tag.objects.all(),
        write_only=True, required=False, many=True,
    )

    @extend_schema_field(OpenApiTypes.OBJECT)
    def get_site(self, obj):
        site = _floor_plan_site(obj)
        return SiteMiniSerializer(site).data if site is not None else None

    def _floors(self, obj):
        rows = getattr(obj, "visible_floors", None)
        if rows is None:
            rows = list(obj.floors.order_by("floor_order", "name", "pk"))
        return rows

    @extend_schema_field(FloorPlanFloorSerializer(many=True))
    def get_floors(self, obj):
        from .floor_stacks import ordered_floors, stack_elevations

        rows = self._floors(obj)
        elevations = None
        if obj.aligned:
            # From every floor, not only the ones the reader may view: a
            # level's height does not change with who looks at it.
            elevations = stack_elevations(ordered_floors(obj))
        return FloorPlanFloorSerializer(
            rows, many=True, context={"elevations": elevations}
        ).data

    def get_floor_count(self, obj) -> int:
        return len(self._floors(obj))

    def get_last_edited(self, obj) -> str | None:
        """The newest change to the floor plan or one of its floors."""
        times = [obj.updated_at, *(p.updated_at for p in self._floors(obj))]
        newest = max((t for t in times if t is not None), default=None)
        return newest.isoformat() if newest else None

    def validate(self, attrs):
        from .floor_stacks import clash_message, in_scope, name_clash

        attrs = super().validate(attrs)
        inst = self.instance
        location = attrs.get("location", getattr(inst, "location", None))
        old_site = _floor_plan_site(inst) if inst is not None else None
        site = attrs.get("site", old_site)
        if inst is not None and "site" in attrs and old_site is not None \
                and attrs["site"].pk != old_site.pk:
            raise serializers.ValidationError(
                {"site_id": "A floor plan stays at its site."}
            )
        if site is None:
            if location is None:
                raise serializers.ValidationError(
                    {"site_id": "Pick a site (and a location, or the whole site)."}
                )
            site = location.site
        if location is not None and location.site_id != site.pk:
            raise serializers.ValidationError(
                {"location_id": f"Pick a location at {site.name}, or the whole site."}
            )
        attrs["site"] = site
        name = attrs.get("name", getattr(inst, "name", None))
        if name and name_clash(
            site.tenant_id, site.pk, getattr(location, "pk", None), name,
            exclude=getattr(inst, "pk", None),
        ):
            raise serializers.ValidationError(
                {"name": clash_message(getattr(location, "pk", None))}
            )
        if inst is not None and "location" in attrs and location is not None \
                and location.pk != inst.location_id:
            # A floor with no location of its own (a site-wide floor) takes
            # the floor plan's location on save; one whose location is set
            # must already lie in it.
            probe = FloorPlanStack(site=site, location=location)
            if any(p.location_id is not None and not in_scope(p.location, probe)
                   for p in inst.floors.select_related("location")):
                raise serializers.ValidationError({
                    "location_id": "Every floor's location must be this location "
                                   "or inside it."
                })
        return attrs

    def update(self, instance, validated_data):
        with transaction.atomic():
            stack = super().update(instance, validated_data)
            if "location" in validated_data and stack.location_id is not None:
                # One by one, so each floor's change is in the change log.
                for floor in stack.floors.filter(location__isnull=True):
                    floor.location = stack.location
                    floor.save(update_fields=["location", "updated_at"])
        return stack

    class Meta:
        model = FloorPlanStack
        fields = ["id", "name", "description", "location", "location_id", "site",
                  "site_id", "aligned", "floors", "floor_count", "last_edited", "tags",
                  "tag_ids", "created_at", "updated_at"]
        read_only_fields = ["id", "site", "floors", "floor_count", "last_edited",
                            "created_at", "updated_at"]
        # Name uniqueness (per location, or per site when site-wide) is
        # checked in validate().
        validators = []


class FloorPlanSerializer(
    CustomFieldsSerializerMixin, ObjectPermsSerializerMixin, TaggableSerializerMixin,
    NumIdModelSerializer,
):
    cf_model = "floorplan"

    # A floor's site is its floor plan's; its location is optional (none: a
    # site-wide floor). ``site_id`` is needed on create only when neither a
    # ``stack_id`` nor a ``location_id`` gives it.
    location = LocationMiniSerializer(read_only=True, allow_null=True)
    location_id = TenantScopedPrimaryKeyRelatedField(
        source="location", queryset=Location.objects.all(), write_only=True,
        required=False, allow_null=True,
    )
    site_id = TenantScopedPrimaryKeyRelatedField(
        source="site", queryset=Site.objects.all(), write_only=True, required=False,
    )
    # The floor plan this is a floor of. Omitted on create: a new floor plan
    # of its own, named after this plan.
    stack = serializers.SerializerMethodField()
    stack_id = TenantScopedPrimaryKeyRelatedField(
        source="stack", queryset=FloorPlanStack.objects.all(), write_only=True,
        required=False,
    )
    floor_order = serializers.IntegerField(
        required=False, min_value=-32768, max_value=32767
    )
    site = serializers.SerializerMethodField()
    elevation = serializers.SerializerMethodField()
    align_dx = serializers.FloatField(required=False, min_value=-10000, max_value=10000)
    align_dy = serializers.FloatField(required=False, min_value=-10000, max_value=10000)
    align_rot = serializers.FloatField(required=False, min_value=-360, max_value=360)
    background_image = serializers.SerializerMethodField()
    tile_count = serializers.SerializerMethodField()
    drawing = serializers.SerializerMethodField()
    snapshot = serializers.SerializerMethodField()
    geo = serializers.SerializerMethodField()
    base_map = serializers.SerializerMethodField()
    map_visible = serializers.SerializerMethodField()
    map_levels = serializers.SerializerMethodField()
    frame_extent = serializers.SerializerMethodField()
    wall_material = serializers.SerializerMethodField()
    wall_material_id = TenantScopedPrimaryKeyRelatedField(
        source="wall_material", queryset=BuildingMaterial.objects.all(),
        write_only=True, required=False, allow_null=True,
    )
    ceiling_material = serializers.SerializerMethodField()
    ceiling_material_id = TenantScopedPrimaryKeyRelatedField(
        source="ceiling_material", queryset=BuildingMaterial.objects.all(),
        write_only=True, required=False, allow_null=True,
    )
    state = serializers.JSONField(required=False)
    tags = TagSerializer(many=True, read_only=True)
    tag_ids = TenantScopedPrimaryKeyRelatedField(
        source="tags", queryset=Tag.objects.all(),
        write_only=True, required=False, many=True,
    )

    @extend_schema_field(OpenApiTypes.OBJECT)
    def get_wall_material(self, obj):
        """What a wall with no material of its own is made of."""
        return building_material_ref(obj.wall_material)

    @extend_schema_field(OpenApiTypes.OBJECT)
    def get_ceiling_material(self, obj):
        return building_material_ref(obj.ceiling_material)

    def validate_ceiling_color(self, value):
        return hex_color_or_blank(value)

    @extend_schema_field(OpenApiTypes.OBJECT)
    def get_geo(self, obj):
        """The plan's geo anchor (api/floor_plan_geo.py): ``bbox`` [south,
        west, north, east], ``mpc`` (metres per cell), ``zoom``, ``basemap``
        and ``captured_at`` of the map background. Null for a plan not tied
        to the Site map, and for a live view."""
        from .floor_plan_geo import geo_data

        return geo_data(obj)

    @extend_schema_field(OpenApiTypes.OBJECT)
    def get_base_map(self, obj):
        """The base layer: a Site map snapshot (api/floor_plan_layers.py),
        shared by the levels of one building - ``{id, image, bbox, zoom,
        basemap, attribution, captured_at, floors}`` - or null."""
        from .floor_plan_layers import map_data

        # The viewset annotates the floor count, one subquery for a list.
        return map_data(obj, floors=getattr(obj, "base_map_floors", None))

    def get_map_visible(self, obj) -> bool:
        """Whether the base map is drawn: ``map_shown`` when set, else on
        every floor but a basement of an aligned floor plan."""
        from .floor_plan_layers import map_visible

        return map_visible(obj)

    def _frame_levels(self, obj):
        from .floor_plan_geo import grow_levels

        if getattr(obj, "kind", "plan") == "view":
            return None
        cache = self.context.setdefault("_frame_levels", {})
        if obj.pk not in cache:
            cache[obj.pk] = grow_levels(obj)
        return cache[obj.pk]

    @detail_only(None)
    def get_map_levels(self, obj) -> int | None:
        """The floors a new frame in From site map grows, shrinks or moves
        together: this one and, on an aligned floor plan, the levels of the
        same grid and cell size (api/floor_plan_geo.py ``grow_levels``).
        Null on a list."""
        levels = self._frame_levels(obj)
        return None if levels is None else len(levels)

    @extend_schema_field(OpenApiTypes.OBJECT)
    @detail_only(None)
    def get_frame_extent(self, obj):
        """``{x, y, w, h}``: the whole cells everything drawn on those
        levels covers - the smallest frame From site map may shrink to.
        Null when they are empty, and on a list."""
        from .floor_plan_geo import frame_extent

        levels = self._frame_levels(obj)
        return None if levels is None else frame_extent(levels)

    @extend_schema_field(OpenApiTypes.OBJECT)
    def get_site(self, obj):
        site = _floor_plan_site(obj)
        return SiteMiniSerializer(site).data if site is not None else None

    def get_background_image(self, obj) -> str | None:
        return _img_url(self, obj.background_image)

    def get_tile_count(self, obj) -> int:
        v = getattr(obj, "tile_count_annotated", None)
        return v if v is not None else _visible_count(self, obj, "tiles")

    @extend_schema_field(OpenApiTypes.OBJECT)
    def get_drawing(self, obj):
        """A summary of the plan's CAD drawing; the full record is
        ``GET /api/floor-plans/{id}/drawing/``."""
        try:
            d = obj.drawing
        except FloorPlan.drawing.RelatedObjectDoesNotExist:
            return None
        return {
            "id": str(d.id),
            "status": d.status,
            "source_kind": d.source_kind,
            "source_name": d.source_name,
            "rendered_url": _img_url(self, d.rendered) if d.status == "ready" else None,
            "updated_at": d.updated_at.isoformat() if d.updated_at else None,
        }

    def validate_state(self, v):
        """The plan's view defaults (api/floor_plan_view_defaults.py): an
        object of at most 64 KB, the Display keys of the right type."""
        from .floor_plan_view_defaults import validate_state

        return validate_state(v)

    @extend_schema_field(OpenApiTypes.OBJECT)
    def get_stack(self, obj):
        st = obj.stack
        return {"id": str(st.pk), "name": st.name, "aligned": st.aligned} \
            if st is not None else None

    def get_elevation(self, obj) -> int | None:
        from .floor_stacks import floor_elevation

        return floor_elevation(obj)

    def _source_visible(self, src) -> bool:
        from api.views import _get_active_tenant
        from auth_api import rbac

        request = self.context.get("request")
        if request is None:
            return True
        tenant = _get_active_tenant(request)
        return tenant is not None and src.tenant_id == tenant.pk and \
            rbac.restrict_queryset(
                FloorPlan.objects.filter(pk=src.pk), request.user, tenant, "floorplan", "view"
            ).exists()

    @extend_schema_field(OpenApiTypes.OBJECT)
    def get_snapshot(self, obj):
        """What a snapshot was taken of: ``kind`` (``view``: a live view;
        ``copy``: an independent copy), ``source`` (``{id, name, stack}``,
        null when it is gone or hidden from the reader), ``crop`` (in the
        source's cells), ``at``, and for a view ``source_grid`` (the source's
        grid, which its background spans). A view made from a room, location
        or area reads ``area`` (``{id, name}``, null otherwise or once the
        area is gone), ``margin`` (cells around its box), ``mask`` (its
        outline in the view's cells: what lies outside it is drawn dimmed)
        and the ``crop`` it gives now. Null for a plan made otherwise."""
        from . import floor_plan_snapshots as snaps

        if obj.kind != "view" and not obj.crop:
            return None
        src = obj.source
        shown = src is not None and self._source_visible(src)
        out = {
            "kind": "view" if obj.kind == "view" else "copy",
            "source": {
                "id": str(src.pk), "name": src.name,
                "stack": src.stack.name if src.stack_id else "",
            } if shown else None,
            "crop": obj.crop,
            "at": obj.snapshot_at.isoformat() if obj.snapshot_at else None,
        }
        if obj.kind == "view" and src is not None:
            out["source_grid"] = {"width": src.grid_width, "height": src.grid_height}
            crop = snaps.effective_crop(obj, src)
            area = snaps.following(obj, src)
            out["crop"] = crop.as_dict()
            out["area"] = {"id": str(area.pk), "name": str(area)} if area and shown else None
            out["margin"] = obj.source_margin or 0
            out["mask"] = snaps.view_mask(obj, src, crop) if area else None
        return out

    def to_representation(self, obj):
        """A live view is drawn with its source's grid at the crop's size,
        scale, layout and background, and counts the source's tiles it
        shows."""
        data = super().to_representation(obj)
        if obj.kind != "view" or obj.source_id is None:
            return data
        from . import floor_plan_snapshots as snaps
        from .floor_plan_layers import map_data, map_visible

        src, crop = snaps.resolve(obj)
        data.update({
            "grid_width": max(1, crop.w), "grid_height": max(1, crop.h),
            "cell_mm": src.cell_mm, "ceiling_mm": src.ceiling_mm,
            "wall_material": building_material_ref(src.wall_material),
            "ceiling_material": building_material_ref(src.ceiling_material),
            "ceiling_color": src.ceiling_color,
            "ceiling_thickness_mm": src.ceiling_thickness_mm,
            "layout_mode": src.layout_mode,
            "background_image": _img_url(self, src.background_image),
            "background_opacity": src.background_opacity,
            "background_shown": src.background_shown,
            "base_map": map_data(obj, source=src),
            "map_opacity": src.map_opacity,
            "map_shown": src.map_shown,
            "map_visible": map_visible(src),
            "tile_count": len(snaps.in_crop("tiles", src.tiles.all(), crop)),
            "drawing": self._view_drawing(src, crop),
        })
        return data

    def _view_drawing(self, src, crop):
        from . import floor_plan_snapshots as snaps

        try:
            d = src.drawing
        except FloorPlan.drawing.RelatedObjectDoesNotExist:
            return None
        if d.status == "ready" and snaps.drawing_clip(d, src.cell_mm, crop) is None:
            return None
        return {
            "id": str(d.id), "status": d.status, "source_kind": d.source_kind,
            "source_name": d.source_name, "rendered_url": None,
            "updated_at": d.updated_at.isoformat() if d.updated_at else None,
        }

    #: What a live view takes from its source.
    VIEW_FIXED = ("grid_width", "grid_height", "cell_mm", "ceiling_mm", "layout_mode",
                  "background_opacity", "background_shown", "map_opacity", "map_shown",
                  "wall_material", "ceiling_material", "ceiling_color",
                  "ceiling_thickness_mm")

    def validate(self, attrs):
        from .floor_stacks import clash_message, location_error, name_clash, name_taken

        attrs = super().validate(attrs)
        inst = self.instance
        if inst is not None and inst.kind == "view":
            shown = self.to_representation(inst)
            def differs(k):
                now, want = shown.get(k), attrs[k]
                if k.endswith("_material"):
                    now, want = (now or {}).get("id"), str(want.pk) if want else None
                return now != want

            fixed = [k for k in self.VIEW_FIXED if k in attrs and differs(k)]
            if fixed:
                src = inst.source.name if inst.source_id else "its source"
                raise serializers.ValidationError({
                    f"{k}_id" if k.endswith("_material") else k:
                        f"A view takes this from {src}. Change it there."
                    for k in fixed
                })
            for k in self.VIEW_FIXED:
                attrs.pop(k, None)
        stack = attrs.get("stack", getattr(inst, "stack", None))
        old_site = _floor_plan_site(inst) if inst is not None else None
        if inst is None and "location" not in attrs and stack is not None:
            # A new floor of a floor plan takes its location (none for a
            # site-wide floor plan).
            attrs["location"] = stack.location
        location = attrs.get("location", getattr(inst, "location", None))
        site = attrs.get("site", old_site)
        if inst is not None and "site" in attrs and old_site is not None \
                and attrs["site"].pk != old_site.pk:
            raise serializers.ValidationError(
                {"site_id": "A floor plan stays at its site."}
            )
        if site is None:
            if stack is not None:
                site = _floor_plan_site(stack)
            elif location is not None:
                site = location.site
            else:
                raise serializers.ValidationError(
                    {"site_id": "Pick a site (and a location, or the whole site)."}
                )
        if stack is not None and _floor_plan_site(stack).pk != site.pk:
            raise serializers.ValidationError(
                {"stack_id": f"Pick a floor plan at {site.name}."}
            )
        if location is not None and location.site_id != site.pk:
            raise serializers.ValidationError(
                {"location_id": f"Pick a location at {site.name}, or the whole site."}
            )
        attrs["site"] = site
        name = attrs.get("name", getattr(inst, "name", None))
        if (
            inst is not None
            and attrs.get("layout_mode") == "grid"
            and inst.layout_mode != "grid"
            and any(not tile_on_grid(t) for t in inst.tiles.all())
        ):
            raise serializers.ValidationError(
                {"layout_mode": "Use Snap all to bring the tiles back onto the grid."}
            )
        if stack is not None:
            err = location_error(location, stack)
            if err:
                key = "stack_id" if "stack" in attrs else "location_id"
                raise serializers.ValidationError({key: err})
            if name and name_taken(stack, name, exclude=getattr(inst, "pk", None)):
                raise serializers.ValidationError(
                    {"name": "This floor plan already has a floor with that name."}
                )
        elif inst is None and name:
            # A new floor plan of its own: its name is the stack's too.
            loc_id = getattr(location, "pk", None)
            if name_clash(site.tenant_id, site.pk, loc_id, name):
                raise serializers.ValidationError({"name": clash_message(loc_id)})
        elif inst is not None and name:
            clash = FloorPlan.objects.filter(
                tenant_id=site.tenant_id, site=site, location=location, name=name,
                stack__isnull=True,
            ).exclude(pk=inst.pk)
            if clash.exists():
                raise serializers.ValidationError(
                    {"name": "This location already has a plan with that name."}
                )
        return attrs

    def create(self, validated_data):
        from .floor_stacks import next_order

        stack = validated_data.get("stack")
        if stack is None:
            validated_data["stack"] = FloorPlanStack.objects.create(
                tenant=validated_data["tenant"], site=validated_data["site"],
                location=validated_data.get("location"),
                name=validated_data["name"],
                description=validated_data.get("description", ""),
            )
            validated_data.setdefault("floor_order", 0)
        else:
            validated_data.setdefault("floor_order", next_order(stack))
        return super().create(validated_data)

    def update(self, instance, validated_data):
        from .floor_stacks import drop_if_empty, next_order

        old = instance.stack
        new = validated_data.get("stack", old)
        moved = new is not None and (old is None or new.pk != old.pk)
        if moved and "floor_order" not in validated_data:
            validated_data["floor_order"] = next_order(new, exclude=instance.pk)
        old_w, old_h = instance.grid_width, instance.grid_height
        new_w = validated_data.get("grid_width", old_w)
        new_h = validated_data.get("grid_height", old_h)
        if (new_w, new_h) != (old_w, old_h) and instance.kind == "plan" \
                and instance.geo_bbox:
            # The geo anchor follows the grid, so the map keeps its scale
            # (api/floor_plan_geo.py resize_anchor).
            from .floor_plan_geo import resize_anchor

            with transaction.atomic():
                instance.grid_width, instance.grid_height = new_w, new_h
                resize_anchor(instance, old_w, old_h)
                instance = super().update(instance, validated_data)
        else:
            instance = super().update(instance, validated_data)
        if moved:
            drop_if_empty(old)
        return instance

    class Meta:
        model = FloorPlan
        fields = ["id", "numid", "name", "location", "location_id", "site", "site_id",
                  "stack", "stack_id", "floor_order", "elevation_mm", "elevation",
                  "slab_mm", "align_dx", "align_dy", "align_rot",
                  "grid_width", "grid_height", "cell_mm", "ceiling_mm",
                  "wall_material", "wall_material_id", "ceiling_material",
                  "ceiling_material_id", "ceiling_color", "ceiling_thickness_mm",
                  "layout_mode", "background_image",
                  "background_opacity", "background_shown", "base_map", "map_opacity",
                  "map_shown", "map_visible", "map_levels", "frame_extent", "state", "description",
                  "tile_count", "drawing", "kind", "snapshot", "geo",
                  "tags", "tag_ids", "custom_fields", "permissions",
                  "created_at", "updated_at"]
        read_only_fields = ["id", "numid", "site", "elevation", "background_image",
                            "base_map", "map_visible", "map_levels", "frame_extent",
                            "tile_count", "drawing", "kind", "snapshot", "geo",
                            "created_at", "updated_at"]
        # The floor-name constraints are checked in validate(); DRF's own
        # validator for the conditional (stack, name) one would make
        # stack_id required.
        validators = []


class FloorPlanDrawingSerializer(serializers.Serializer):
    """A plan's CAD drawing as the canvas reads it (read-only; writes go
    through the plan's ``drawing`` actions). See docs/features/floor-plans.md
    for the SVG it points at and how ``transform_mm`` places it."""

    def to_representation(self, d):
        from . import cad_render

        w, h = cad_render.size_units(d)
        cell = d.floor_plan.cell_mm
        return {
            "id": str(d.id),
            "status": d.status,
            "error": d.error,
            "source_kind": d.source_kind,
            "source_name": d.source_name,
            "source_bytes": d.source_bytes,
            "source_url": _img_url(self, d.source),
            "rendered_url": _img_url(self, d.rendered) if d.status == "ready" else None,
            "rendered_bytes": d.rendered_bytes,
            "rendered_elements": d.rendered_elements,
            "simplified": d.simplified or [],
            "skipped": d.skipped or {},
            "units": d.units,
            "units_mm_per_unit": d.units_mm_per_unit,
            "units_override": d.units_override or None,
            "mm_per_unit": d.mm_per_unit,
            "scale_source": d.scale_source,
            "calibration": d.calibration,
            "extents": d.extents,
            "size": {"width": w, "height": h},
            "size_mm": {"width": w * d.mm_per_unit, "height": h * d.mm_per_unit},
            "layers": d.layers or [],
            "placement": d.placement or {},
            "bounds_mm": cad_render.placed_box_mm(d),
            "transform_mm": cad_render.transform_mm(d),
            "fit": cad_render.fit(d, cell) if d.extents else None,
            "clip": d.clip,
            "processed_at": d.processed_at.isoformat() if d.processed_at else None,
            "created_at": d.created_at.isoformat() if d.created_at else None,
            "updated_at": d.updated_at.isoformat() if d.updated_at else None,
        }


class FloorPlanDrawingPlacementSerializer(serializers.Serializer):
    """PATCH body for a drawing's placement; every key optional."""

    x_mm = serializers.FloatField(required=False, min_value=-10_000_000, max_value=10_000_000)
    y_mm = serializers.FloatField(required=False, min_value=-10_000_000, max_value=10_000_000)
    rotation = serializers.ChoiceField(choices=[0, 90, 180, 270], required=False)
    opacity = serializers.IntegerField(required=False, min_value=0, max_value=100)
    hidden_layers = serializers.ListField(
        child=serializers.CharField(max_length=255, allow_blank=False, trim_whitespace=False),
        required=False, max_length=10_000,
    )
    hide_text = serializers.BooleanField(required=False)

    def validate_hidden_layers(self, value):
        known = {row.get("name") for row in (self.context.get("layers") or [])}
        if known:
            unknown = sorted(set(value) - known)
            if unknown:
                raise serializers.ValidationError(
                    f"Not a layer of this drawing: {', '.join(unknown[:5])}."
                )
        return sorted(set(value))


class FloorPlanDrawingUnitsSerializer(serializers.Serializer):
    """The units the drawing is really in, when the file's are wrong; null
    trusts the file again."""

    units = serializers.ChoiceField(
        choices=list(FloorPlanDrawing.UNITS_OVERRIDES), allow_null=True
    )


class FloorPlanDrawingCalibrationSerializer(serializers.Serializer):
    """Two points in the SVG's viewBox units and the real distance between
    them - the cabinet photo calibration's guides, in two dimensions."""

    a = serializers.ListField(child=serializers.FloatField(), min_length=2, max_length=2)
    b = serializers.ListField(child=serializers.FloatField(), min_length=2, max_length=2)
    distance_mm = serializers.FloatField(min_value=1, max_value=1_000_000)

    def validate(self, attrs):
        import math

        attrs = super().validate(attrs)
        ax, ay = attrs["a"]
        bx, by = attrs["b"]
        if not all(math.isfinite(v) for v in (ax, ay, bx, by)):
            raise serializers.ValidationError({"a": "Points must be finite numbers."})
        span = math.hypot(bx - ax, by - ay)
        w, h = self.context.get("size") or (0.0, 0.0)
        diag = math.hypot(w, h)
        # The guides must stand apart: 1% of the drawing, like the photo
        # calibration's 2% of its width.
        if span <= 0 or (diag and span < diag * 0.01):
            raise serializers.ValidationError(
                {"b": "The points must stand apart: at least 1% of the drawing."}
            )
        mpu = attrs["distance_mm"] / span
        if not (1e-6 <= mpu <= 1e6):
            raise serializers.ValidationError(
                {"distance_mm": "That distance gives an implausible scale for this drawing."}
            )
        attrs["mm_per_unit"] = mpu
        return attrs


def tile_on_grid(t) -> bool:
    """Whether a tile sits as a grid plan needs it: a quarter turn and whole
    cells, which a rack or cabinet need not keep to."""
    from .real_size import stands_anywhere

    return t.orientation % 90 == 0 and (
        stands_anywhere(t)
        or all(float(v).is_integer() for v in (t.x, t.y, t.width, t.height))
    )


def _plan_of(serializer, attrs):
    """The floor plan a child row is (or will be) on: the bulk endpoints'
    plan (passed in the context; it wins), else the payload's, else the
    row's."""
    return (
        serializer.context.get("floor_plan")
        or attrs.get("floor_plan")
        or (serializer.instance.floor_plan if serializer.instance is not None else None)
    )


def _r3(v: float) -> float:
    return round(float(v), 3)


class _FloorPlanTileListSerializer(serializers.ListSerializer):
    """Many tiles: their photos, and which links the reader may view, are
    looked up once for the whole list."""

    def to_representation(self, data):
        rows = list(data.all() if hasattr(data, "all") else data)
        if "tile_photos" not in self.context:
            self.context["tile_photos"] = _tile_photos_for(rows, self.context)
        links = _tile_links_for(self.context)
        if links is not None:
            links.prime(rows)
        return super().to_representation(rows)


def _tile_links_for(context):
    """The request's :class:`~api.floor_plan_placement.TileLinks`, made once
    per serialisation; None without a request (an internal read names every
    link)."""
    if "tile_links" not in context:
        from api.views import _get_active_tenant

        from .floor_plan_placement import TileLinks

        request = context.get("request")
        context["tile_links"] = (
            None if request is None
            else TileLinks(request.user, _get_active_tenant(request))
        )
    return context["tile_links"]


def _tile_photos_for(tiles, context) -> dict:
    from api.views import _get_active_tenant

    from .floor_plan_placement import tile_photos

    request = context.get("request")
    tenant = _get_active_tenant(request) if request is not None else None
    if tenant is None:
        return {}
    return tile_photos(tiles, request.user, tenant)


#: A linked device's, rack's or cabinet's type, by link kind.
_LINK_TYPE_FIELD = {"device": "device_type", "rack": "rack_type", "cabinet": "cabinet_type"}


class FloorPlanTileSerializer(NumIdModelSerializer):
    """A placed tile. The link is written as ``link_kind`` + ``link_id``
    (resolved to the right FK, tenant-checked, and to an object the writer
    may view - the CableSerializer reference-kind approach) and read back as
    a compact ``linked`` object ``{kind, id, name, route}`` for the canvas to
    render + deep-link. A link the reader may not view reads
    ``{kind, id: null, name: "Hidden", hidden: true}`` (#453); a write that
    sends the tile's ``link_kind`` with no ``link_id`` keeps its link."""

    _LINK_MODELS = {
        "rack": Rack,
        "cabinet": Cabinet,
        "device": Device,
        "powerpanel": PowerPanel,
        "powerfeed": PowerFeed,
        "coolingsource": CoolingSource,
        "floorplan": FloorPlan,
    }
    _LINK_ROUTES = {
        "rack": "/racks/{id}",
        "cabinet": "/cabinets/{id}",
        "device": "/devices/{id}",
        "powerpanel": "/power-panels/{id}",
        "powerfeed": "/power-feeds/{id}",
        "coolingsource": "/cooling-sources/{id}",
        "floorplan": "/floorplans/{id}",
    }

    floor_plan = FloorPlanMiniSerializer(read_only=True)
    floor_plan_id = TenantScopedPrimaryKeyRelatedField(
        source="floor_plan", queryset=FloorPlan.objects.exclude(kind="view"),
        write_only=True, required=False,
    )
    tile_type = FloorTileTypeMiniSerializer(read_only=True)
    tile_type_id = TenantScopedPrimaryKeyRelatedField(
        source="tile_type", queryset=FloorTileType.objects.all(),
        write_only=True, required=False, allow_null=True,
    )
    role_type = DeviceRoleMiniSerializer(read_only=True)
    role_type_id = TenantScopedPrimaryKeyRelatedField(
        source="role_type", queryset=DeviceRole.objects.all(),
        write_only=True, required=False, allow_null=True,
    )
    link_kind = serializers.CharField(required=False, allow_blank=True)
    link_id = serializers.CharField(
        write_only=True, required=False, allow_null=True, allow_blank=True
    )
    linked = serializers.SerializerMethodField()
    photo = serializers.SerializerMethodField()
    riser_to_id = serializers.CharField(
        write_only=True, required=False, allow_null=True, allow_blank=True,
        help_text="The riser tile on another floor of the site this riser pairs with.",
    )
    riser_pair = serializers.SerializerMethodField()
    # The tray it is mounted on, a tray of the same plan.
    mount_tray = serializers.PrimaryKeyRelatedField(read_only=True)
    mount_tray_id = TenantScopedPrimaryKeyRelatedField(
        source="mount_tray", queryset=FloorPlanTray.objects.all(),
        write_only=True, required=False, allow_null=True,
    )
    height_above_floor_mm = serializers.SerializerMethodField(
        help_text="Worked out from the mounting: the device's height above the "
        "finished floor, at the end of its pole. Null on the floor.",
    )

    def get_height_above_floor_mm(self, obj) -> int | None:
        from .mounting import device_height_mm

        return device_height_mm(obj, obj.floor_plan)

    @extend_schema_field(OpenApiTypes.OBJECT)
    def get_riser_pair(self, obj):
        """The riser this one pairs with: ``{id, label, floor_plan: {id,
        name}}``, or ``{id: null, hidden: true}`` on a floor the reader may
        not view; null when unpaired."""
        if not obj.riser:
            return None
        from .cable_routing import riser_partner

        pair = riser_partner(obj)
        if pair is None:
            return None
        request = self.context.get("request")
        if request is not None and not request.user.is_superuser:
            from api.views import _get_active_tenant
            from auth_api import rbac

            seen = self.context.setdefault("riser_plans_seen", {})
            plan = pair.floor_plan
            if plan.pk not in seen:
                tenant = _get_active_tenant(request)
                seen[plan.pk] = rbac.can_act_on(request.user, tenant, "floorplan", "view", plan)
            if not seen[plan.pk]:
                return {"id": None, "label": "Hidden", "floor_plan": None, "hidden": True}
        return {
            "id": str(pair.pk),
            "label": pair.label or "Riser",
            "floor_plan": {"id": str(pair.floor_plan_id), "name": pair.floor_plan.name},
        }

    @extend_schema_field(OpenApiTypes.OBJECT)
    def get_linked(self, obj):
        field = FloorPlanTile.LINK_FIELDS.get(obj.link_kind)
        if not field or getattr(obj, f"{field}_id") is None:
            return None
        links = _tile_links_for(self.context)
        if links is not None and links.hidden(obj):
            # An object the reader may not view (#453): the tile keeps its
            # place and names nothing of it - no id, name, route, room or role.
            from .floor_plan_placement import hidden_link

            return hidden_link(obj.link_kind)
        target = getattr(obj, field)
        out = {
            "kind": obj.link_kind,
            "id": str(target.pk),
            "name": str(target),
            "route": self._LINK_ROUTES[obj.link_kind].format(id=target.pk),
        }
        # The room a device, rack or cabinet names - the editor compares it
        # with the room drawn where the tile stands.
        if obj.link_kind in ("device", "rack", "cabinet"):
            out["room"] = room_ref(target.room)
            # Its role as it is now: a tile with no type of its own draws in
            # the role's colour and icon, and follows the role as it changes.
            role = target.role
            out["role"] = None if role is None else {
                "id": str(role.pk), "name": role.name, "color": role.color,
                "icon": getattr(role, "icon", "") or "",
                # A role for cameras makes its device's tile one.
                "has_fov": bool(getattr(role, "has_fov", False)),
            }
            # A device's own icon, else its type's: it wins over the tile's
            # type and the role (linked.role.icon); "" when neither has one.
            out["icon"] = target.own_icon if obj.link_kind == "device" else ""
            # What the plan's filter sorts by: the object's type, status and
            # tags (tenant-scoped, as the object is).
            kind_type = getattr(target, _LINK_TYPE_FIELD[obj.link_kind], None)
            out["type"] = None if kind_type is None else {
                "id": str(kind_type.pk), "name": kind_type.name,
            }
            status = target.status
            out["status"] = None if status is None else {
                "id": str(status.pk), "name": status.name, "color": status.color,
            }
            out["tags"] = [
                {"id": tag.pk, "name": tag.name, "slug": tag.slug, "color": tag.color}
                for tag in target.tags.all()
            ]
            # Its real size (its own, else its type's): what the plan places
            # it at and "Fit to size" resizes the tile to.
            out["size_mm"] = size_mm(obj.link_kind, target)
            # How far its cable managers stand past that on each side.
            out["reach_mm"] = reach_mm(target) if obj.link_kind == "rack" else None
            if obj.link_kind == "device":
                from .cameras import camera_of

                # Its lenses and joints (api.cameras), null when it has none.
                out["camera"] = camera_of(target)
        return out

    @extend_schema_field(OpenApiTypes.OBJECT)
    def get_photo(self, obj):
        """The photo a device or rack tile can show (``display: photo``):
        ``{url, aspect, source, width_mm}`` or null."""
        if not (obj.device_id or obj.rack_id):
            return None
        photos = self.context.get("tile_photos")
        if photos is None:
            photos = _tile_photos_for([obj], self.context)
        return photos.get(obj.pk)

    def validate(self, attrs):
        attrs = super().validate(attrs)
        from api.views import _get_active_tenant

        tile_type = attrs.get(
            "tile_type", getattr(self.instance, "tile_type", None)
        )
        role_type = attrs.get(
            "role_type", getattr(self.instance, "role_type", None)
        )
        if tile_type is not None and role_type is not None:
            raise serializers.ValidationError(
                {"tile_type_id": "Set exactly one of tile_type_id / role_type_id."}
            )
        self._check_riser(attrs)

        # A tile's own kind sent with no id keeps its link: the editor saves
        # a tile whose object the writer may not view that way (#453).
        if (
            self.instance is not None
            and not attrs.get("link_id")
            and attrs.get("link_kind")
            and attrs["link_kind"] == self.instance.link_kind
            and self.instance.linked_object is not None
        ):
            attrs.pop("link_id", None)
            attrs.pop("link_kind")
        # Resolve the link when the payload touches it.
        if "link_kind" in attrs or "link_id" in attrs:
            kind = attrs.get("link_kind") or ""
            link_id = attrs.pop("link_id", None) or ""
            for field in FloorPlanTile.LINK_FIELDS.values():
                attrs[field] = None
            attrs["link_kind"] = ""
            if kind:
                model = self._LINK_MODELS.get(kind)
                if model is None:
                    raise serializers.ValidationError(
                        {"link_kind": f"Unknown link kind {kind!r}."}
                    )
                if not link_id:
                    raise serializers.ValidationError(
                        {"link_id": "A link needs both link_kind and link_id."}
                    )
                obj = model.objects.filter(pk=link_id).first()
                if obj is None:
                    raise serializers.ValidationError(
                        {"link_id": f"Unknown {kind} {link_id}."}
                    )
                request = self.context.get("request")
                tenant = _get_active_tenant(request) if request is not None else None
                if tenant is not None and obj.tenant_id != tenant.id:
                    raise serializers.ValidationError(
                        {"link_id": "Pick an object in the current tenant."}
                    )
                # An object the writer may not view answers as unknown - but
                # the tile's own link stays, as it is.
                current = getattr(self.instance, FloorPlanTile.LINK_FIELDS[kind] + "_id", None)
                if request is not None and obj.pk != current:
                    from auth_api import rbac

                    if not rbac.can_act_on(request.user, tenant, kind, "view", obj):
                        raise serializers.ValidationError(
                            {"link_id": f"Unknown {kind} {link_id}."}
                        )
                plan = attrs.get(
                    "floor_plan", getattr(self.instance, "floor_plan", None)
                )
                if kind == "floorplan" and plan is not None and obj.pk == plan.pk:
                    raise serializers.ValidationError(
                        {"link_id": "A tile can't link to its own floor plan."}
                    )
                self._check_once_per_floor(kind, obj, attrs)
                attrs[FloorPlanTile.LINK_FIELDS[kind]] = obj
                attrs["link_kind"] = kind
        # Exactly one of tile_type / role_type - or neither on a linked tile,
        # which draws from its object (the DB constraint, with a message).
        if tile_type is None and role_type is None:
            linked = any(
                attrs.get(f, getattr(self.instance, f, None)) is not None
                for f in FloorPlanTile.LINK_FIELDS.values()
            )
            if not linked:
                raise serializers.ValidationError(
                    {"tile_type_id": "Pick a tile type or role, or link the tile to an object."}
                )
        self._check_geometry(attrs)
        self._check_mounting(attrs)
        self._check_aim(attrs)
        return attrs

    def _check_aim(self, attrs):
        """A camera's aim fits the joints of its device's model
        (api.cameras)."""
        from django.core.exceptions import ValidationError as DjangoValidationError

        from .cameras import check_aim

        inst = self.instance
        device = attrs["device"] if "device" in attrs else getattr(inst, "device", None)
        relinked = inst is not None and inst.device_id != getattr(device, "pk", None)
        try:
            check_aim(attrs, inst, device, relinked=relinked)
        except DjangoValidationError as exc:
            raise serializers.ValidationError(exc.message_dict) from exc

    #: What may stand only on the floor, by link.
    _FLOOR_ONLY = {"rack": "A rack", "cabinet": "A cabinet", "linked_floor_plan": "A floor plan"}

    def _check_mounting(self, attrs):
        """The mounting and the fields that go with it: a height on a wall, a
        drop under the ceiling or a tray, a tray of the same plan. A changed
        mounting clears the fields that no longer fit; one sent with a value
        that does not fit is refused, as is one through the floor."""
        from .mounting import anchor_height_mm

        inst = self.instance
        touched = {"mount", "mount_height_mm", "mount_drop_mm", "mount_tray",
                   "mount_side", "mount_tilt"} & set(attrs)
        moved = "floor_plan" in attrs or "tile_type" in attrs \
            or bool(set(self._FLOOR_ONLY) & set(attrs))
        mount = attrs.get("mount", inst.mount if inst is not None else "floor")
        if not touched and (not moved or mount == "floor"):
            return
        side = attrs.get("mount_side", inst.mount_side if inst is not None else "under")
        fits = {
            "mount_height_mm": mount == "wall",
            "mount_drop_mm": mount == "ceiling" or (mount == "tray" and side == "under"),
            "mount_tray": mount == "tray",
        }
        why = {
            "mount_height_mm": "A height is only for a wall.",
            "mount_drop_mm": "A drop is only for the ceiling or under a tray.",
            "mount_tray": "A tray is only for a device mounted on a tray.",
        }
        for key, ok in fits.items():
            if ok:
                continue
            if attrs.get(key):
                raise serializers.ValidationError(
                    {"mount_tray_id" if key == "mount_tray" else key: why[key]}
                )
            attrs[key] = None
        if mount != "tray":
            if attrs.get("mount_side", "under") != "under":
                raise serializers.ValidationError({"mount_side": "A side is only for a tray."})
            attrs["mount_side"] = "under"
        if mount == "floor":
            if attrs.get("mount_tilt"):
                raise serializers.ValidationError(
                    {"mount_tilt": "A device on the floor has no tilt."}
                )
            attrs["mount_tilt"] = 0
            return
        for field, what in self._FLOOR_ONLY.items():
            if attrs.get(field, getattr(inst, field, None)) is not None:
                raise serializers.ValidationError({"mount": f"{what} stands on the floor."})
        tile_type = attrs.get("tile_type", getattr(inst, "tile_type", None))
        if tile_type is not None and tile_type.is_zone:
            raise serializers.ValidationError({"mount": "A zone lies on the floor."})
        plan = _plan_of(self, attrs)
        tray = attrs.get("mount_tray", getattr(inst, "mount_tray", None))
        if mount == "tray":
            if tray is None:
                raise serializers.ValidationError({"mount_tray_id": "Pick a tray."})
            if plan is None or tray.floor_plan_id != plan.pk:
                raise serializers.ValidationError(
                    {"mount_tray_id": "Pick a tray on the same floor plan."}
                )
        if plan is None:
            return
        shown = FloorPlanTile(
            mount=mount, mount_side=side, mount_tray=tray if mount == "tray" else None,
            mount_height_mm=attrs.get("mount_height_mm", getattr(inst, "mount_height_mm", None)),
            mount_drop_mm=attrs.get("mount_drop_mm", getattr(inst, "mount_drop_mm", None)),
        )
        # A mounting as it was may always be sent back: a ceiling or tray
        # lowered since does not keep the tile from being saved.
        if inst is not None and "floor_plan" not in attrs and all(
            getattr(shown, f) == getattr(inst, f)
            for f in ("mount", "mount_side", "mount_tray_id", "mount_height_mm", "mount_drop_mm")
        ):
            return
        at = anchor_height_mm(shown, plan)
        if at < 0:
            raise serializers.ValidationError(
                {"mount_tray_id": "That tray runs under the floor."}
            )
        if shown.mount_drop_mm and shown.mount_drop_mm > at:
            raise serializers.ValidationError(
                {"mount_drop_mm": f"Goes through the floor. At most {round(at)} mm."}
            )
        if mount == "wall" and at > plan.ceiling_mm:
            raise serializers.ValidationError(
                {"mount_height_mm": f"Above the ceiling. At most {plan.ceiling_mm} mm."}
            )

    def _check_riser(self, attrs):
        """A riser pairs with one riser tile on another floor of the same
        site (``riser_to_id``; blank unpairs). Not a riser: no pair. The
        other riser must be one the writer may view and not paired with a
        third. With no ``riser_to_id`` the pair stays as it is."""
        import uuid as _uuid

        riser = attrs.get("riser", getattr(self.instance, "riser", False))
        me = self.instance.pk if self.instance is not None else None
        if "riser_to_id" not in attrs:
            if not riser and self.instance is not None and self.instance.riser:
                attrs["riser_to"] = None
                self._riser_touched = True
            return
        raw = attrs.pop("riser_to_id") or ""
        self._riser_touched = True
        if not riser or not raw:
            attrs["riser_to"] = None
            return
        unknown = serializers.ValidationError({"riser_to_id": f"Unknown riser {raw}."})
        try:
            key = _uuid.UUID(str(raw))
        except ValueError:
            raise unknown from None
        target = FloorPlanTile.objects.select_related("floor_plan").filter(pk=key).first()
        plan = _plan_of(self, attrs)
        request = self.context.get("request")
        from api.views import _get_active_tenant

        tenant = _get_active_tenant(request) if request is not None else None
        if target is None or plan is None or (
            tenant is not None and target.floor_plan.tenant_id != tenant.id
        ) or target.floor_plan.tenant_id != plan.tenant_id:
            raise unknown
        if request is not None:
            from auth_api import rbac

            if not rbac.can_act_on(request.user, tenant, "floorplan", "view", target.floor_plan):
                raise unknown
        if target.floor_plan_id == plan.pk:
            raise serializers.ValidationError(
                {"riser_to_id": "Pick a riser on another floor."}
            )
        if target.floor_plan.site_id != plan.site_id or target.floor_plan.kind != "plan":
            raise serializers.ValidationError(
                {"riser_to_id": "Pick a riser on a floor of the same site."}
            )
        if not target.riser:
            raise serializers.ValidationError({"riser_to_id": "That tile is not a riser."})
        taken = (target.riser_to_id is not None and target.riser_to_id != me) or (
            FloorPlanTile.objects.filter(riser_to=target).exclude(pk=me).exists()
        )
        if taken:
            raise serializers.ValidationError(
                {"riser_to_id": f"{target.label or 'That riser'} already pairs with another."}
            )
        attrs["riser_to"] = target

    def save(self, **kwargs):
        obj = super().save(**kwargs)
        if getattr(self, "_riser_touched", False):
            # A pair is one link: a riser unpaired, or paired anew, is no
            # longer the pair of a riser that named it.
            FloorPlanTile.objects.filter(riser_to=obj).exclude(
                pk=obj.riser_to_id
            ).update(riser_to=None)
        return obj

    def _check_once_per_floor(self, kind, obj, attrs):
        """A device, rack or cabinet stands once on a floor: a second tile
        linked to it on the same plan is refused. A tile that already links
        it keeps saving, so duplicates made before this rule stay editable."""
        if kind not in ("device", "rack", "cabinet"):
            return
        field = FloorPlanTile.LINK_FIELDS[kind]
        if self.instance is not None and getattr(self.instance, f"{field}_id") == obj.pk:
            return
        plan = _plan_of(self, attrs)
        if plan is None:
            return
        others = FloorPlanTile.objects.filter(floor_plan=plan, **{field: obj})
        if self.instance is not None:
            others = others.exclude(pk=self.instance.pk)
        if others.exists():
            raise serializers.ValidationError(
                {"link_id": f"{obj} is already on this floor."}
            )

    def _check_geometry(self, attrs):
        """A grid plan holds whole cells at quarter turns; a free plan any
        position, size and whole-degree angle (kept to 3 decimals). A rack or
        cabinet stands at its real size on a grid plan too, so it takes any
        place and size there. A value the tile has already may be sent back."""
        plan = _plan_of(self, attrs)
        free = plan is not None and plan.layout_mode == "free"
        real = any(
            attrs.get(f, getattr(self.instance, f, None)) is not None
            for f in ("rack", "cabinet")
        )
        for key in ("x", "y", "width", "height"):
            if key not in attrs:
                continue
            v = attrs[key]
            if not math.isfinite(v):
                raise serializers.ValidationError({key: "A finite number."})
            if free or real:
                attrs[key] = _r3(v)
            elif not float(v).is_integer() and v != getattr(self.instance, key, None):
                raise serializers.ValidationError({key: "Whole cells on a grid plan."})
        if "orientation" in attrs and not free and attrs["orientation"] % 90:
            raise serializers.ValidationError(
                {"orientation": "A quarter turn (0, 90, 180 or 270) on a grid plan."}
            )

    class Meta:
        model = FloorPlanTile
        fields = ["id", "floor_plan", "floor_plan_id", "x", "y", "width", "height",
                  "tile_type", "tile_type_id", "role_type", "role_type_id",
                  "orientation", "label", "color", "status",
                  "link_kind", "link_id", "linked",
                  "fov_deg", "fov_distance", "fov_direction", "fov_anchor",
                  "fov_ptz", "display", "z", "photo",
                  "riser", "riser_to_id", "riser_pair", "riser_height_mm",
                  "mount", "mount_height_mm", "mount_drop_mm", "mount_tray",
                  "mount_tray_id", "mount_side", "mount_tilt", "height_above_floor_mm",
                  "aim_pan", "aim_tilt", "aim_roll",
                  "created_at", "updated_at"]
        read_only_fields = ["id", "linked", "photo", "riser_pair", "created_at", "updated_at"]
        list_serializer_class = _FloorPlanTileListSerializer


def validate_lattice_points(v):
    """Shared geometry rule for plan polylines (trays, walls): 2–256 [x, y]
    pairs inside the grid, snapped to the half-cell lattice - twice as fine
    as the tile grid, so runs can follow tile boundaries OR centrelines."""
    if not isinstance(v, list) or not (2 <= len(v) <= 256):
        raise serializers.ValidationError(
            "points must be a list of 2–256 [x, y] pairs"
        )
    for p in v:
        if (
            not isinstance(p, (list, tuple))
            or len(p) != 2
            or not all(isinstance(n, (int, float)) for n in p)
            or not all(0 <= n <= FLOOR_PLAN_MAX_GRID for n in p)
        ):
            raise serializers.ValidationError(
                "each point must be an [x, y] pair within the grid"
            )
    return [[round(p[0] * 2) / 2, round(p[1] * 2) / 2] for p in v]


def validate_plan_points(v):
    """A wall's points: 2–256 [x, y] pairs inside the grid, at any place to
    0.001 cell - so a wall made from an area's outline (a turned
    rectangle, a polygon) follows it exactly. Drawn by hand they still land
    on the half-cell lattice; that is the editor's snap, not a rule."""
    if not isinstance(v, list) or not (2 <= len(v) <= 256):
        raise serializers.ValidationError(
            "points must be a list of 2–256 [x, y] pairs"
        )
    out = []
    for p in v:
        if (
            not isinstance(p, (list, tuple))
            or len(p) != 2
            or not all(
                isinstance(n, (int, float)) and not isinstance(n, bool)
                and math.isfinite(n) for n in p
            )
            or not all(0 <= n <= FLOOR_PLAN_MAX_GRID for n in p)
        ):
            raise serializers.ValidationError(
                "each point must be an [x, y] pair within the grid"
            )
        out.append([_r3(p[0]), _r3(p[1])])
    return out


class _ViewableCableField(TenantScopedPrimaryKeyRelatedField):
    """A cable the writer may view - one ``/api/cables/`` would list them.
    Any other id answers as if it did not exist."""

    def get_queryset(self):
        qs = super().get_queryset()
        request = self.context.get("request") if self.context else None
        user = getattr(request, "user", None)
        if request is None or qs is None or getattr(user, "is_superuser", False):
            return qs
        from api.views import _get_active_tenant

        from .cable_scope import restrict_cables

        tenant = _get_active_tenant(request)
        if tenant is None:
            return qs.none()
        return restrict_cables(qs, user, tenant, "view")


class _CableMembersMixin:
    """``cables`` / ``cable_ids`` of a row that lists physical cables - a
    floor-plan tray, a site-map cable route.

    Read: ``cables`` names only the cables the reader may view (the scope of
    ``/api/cables/``); ``hidden_cable_count`` counts the others. A list asks
    once for all its rows. Write: ``cable_ids`` is the list of cables the
    writer can see. Cables they cannot see stay as they are, and each cable
    added or removed needs cable ``change`` (a field error names it)."""

    def _cable_reader(self):
        """``(user, tenant)`` whose cable scope applies, or None to show
        every cable (a superuser, or no request)."""
        request = self.context.get("request") if self.context else None
        user = getattr(request, "user", None)
        if user is None or getattr(user, "is_superuser", False):
            return None
        from api.views import _get_active_tenant

        return user, _get_active_tenant(request)

    def _visible_cables(self, obj) -> set | None:
        reader = self._cable_reader()
        if reader is None:
            return None
        cache = getattr(self, "_visible_cable_cache", None)
        if cache is None or obj.pk not in cache["rows"]:
            from .cable_scope import viewable_cable_ids

            parent = getattr(self, "parent", None)
            rows = (
                list(parent.instance)
                if isinstance(parent, serializers.ListSerializer)
                and parent.instance is not None
                else [obj]
            )
            if obj not in rows:
                rows = [obj]
            ids = {c.pk for r in rows for c in r.cables.all()}
            cache = {
                "rows": {r.pk for r in rows},
                "visible": viewable_cable_ids(*reader, ids),
            }
            self._visible_cable_cache = cache
        return cache["visible"]

    @extend_schema_field(serializers.ListField())
    def get_cables(self, obj):
        visible = self._visible_cables(obj)
        return [
            {
                "id": str(c.id),
                "numid": c.numid,
                "label": str(c),
                "type": c.type,
                "color": c.color,
            }
            for c in obj.cables.all()
            if visible is None or c.pk in visible
        ]

    def get_hidden_cable_count(self, obj) -> int:
        visible = self._visible_cables(obj)
        if visible is None:
            return 0
        return sum(1 for c in obj.cables.all() if c.pk not in visible)

    def _merge_cable_ids(self, wanted):
        """The full member list for a ``cable_ids`` write: the cables sent
        (all viewable, see ``_ViewableCableField``) plus the members the
        writer cannot see. Refuses a change to a cable they may not change."""
        reader = self._cable_reader()
        if reader is None:
            return wanted
        from .cable_scope import restrict_cables, viewable_cable_ids

        user, tenant = reader
        current = (
            set(self.instance.cables.values_list("pk", flat=True))
            if self.instance is not None else set()
        )
        visible = viewable_cable_ids(user, tenant, current)
        wanted_ids = {c.pk for c in wanted}
        touched = (wanted_ids - current) | (visible - wanted_ids)
        if touched:
            allowed = set(restrict_cables(
                Cable.objects.filter(pk__in=touched, tenant=tenant), user, tenant, "change"
            ).values_list("pk", flat=True))
            denied = Cable.objects.filter(pk__in=touched - allowed)
            if denied:
                raise serializers.ValidationError({"cable_ids": [
                    f"You may not change cable {c}." for c in sorted(denied, key=str)
                ]})
        return [*wanted, *(current - visible)]

    def validate(self, attrs):
        attrs = super().validate(attrs)
        if "cables" in attrs:
            attrs["cables"] = self._merge_cable_ids(attrs["cables"])
        return attrs


class TrayTypeMiniSerializer(NumIdModelSerializer):
    class Meta:
        model = TrayType
        fields = ["id", "name"]


class TrayTypeSerializer(OwningSiteSerializerMixin, ObjectPermsSerializerMixin,
                         CustomFieldsSerializerMixin, TaggableSerializerMixin,
                         NumIdModelSerializer):
    """A tray type. What it leaves empty, a tray of the type keeps as it is.
    See :mod:`api.tray_types`."""

    cf_model = "traytype"
    list_columns_exclude = ("lanes",)

    level_display = ChoiceLabelField("level")
    tags = TagSerializer(many=True, read_only=True)
    tag_ids = TenantScopedPrimaryKeyRelatedField(
        source="tags", queryset=Tag.objects.all(),
        write_only=True, required=False, many=True,
    )
    lanes = serializers.JSONField(
        required=False,
        help_text="From left to right, `[{id?, name, width_mm, takes, tag, lay, bundle_size, "
        "divider}]`, as in tray-lane-sets/. Empty: the type says nothing about lanes.",
    )
    tray_count = serializers.SerializerMethodField()

    def get_tray_count(self, obj) -> int:
        v = getattr(obj, "tray_count_annotated", None)
        return v if v is not None else _visible_count(self, obj, "trays")

    def validate_lanes(self, v):
        from api.views import _get_active_tenant

        from .tray_lanes import clean_lanes
        from .tray_types import with_ids

        request = self.context.get("request")
        try:
            lanes = clean_lanes(
                with_ids(v), _get_active_tenant(request) if request else None,
                request.user if request else None,
                self.instance.lanes if self.instance is not None else ())
        except serializers.ValidationError as e:
            raise serializers.ValidationError(e.detail["lanes"]) from None
        return [{**x, "optional": False, "bundles": []} for x in lanes]

    def _take_default(self, attrs) -> None:
        """Only one type is the default of a site: the one before it lets go
        (``TrayType.save``), which needs the right to change it."""
        from auth_api import rbac

        def value(name):
            return attrs[name] if name in attrs else getattr(self.instance, name, None)

        request = self.context.get("request")
        if not value("is_default") or request is None:
            return
        site = value("owning_site")
        tenant = value("tenant")
        now = TrayType.objects.filter(tenant=tenant, owning_site=site, is_default=True).exclude(
            pk=getattr(self.instance, "pk", None)).first()
        if now is not None and not rbac.can_act_on(
                request.user, tenant, "traytype", "change", now):
            raise serializers.ValidationError(
                {"is_default": "You may not change the type that is the default now."})

    def create(self, validated_data):
        self._take_default(validated_data)
        return super().create(validated_data)

    def update(self, instance, validated_data):
        self._take_default(validated_data)
        return super().update(instance, validated_data)

    class Meta:
        model = TrayType
        fields = ["id", "numid", "name", "kind", "color", "level", "level_display",
                  "width_mm", "side_height_mm", "capacity", "lanes", "is_default",
                  "description", "tray_count", "owning_site", "owning_site_id",
                  "tags", "tag_ids", "custom_fields", "permissions",
                  "created_at", "updated_at"]
        read_only_fields = ["id", "numid", "created_at", "updated_at"]


class FloorPlanTraySerializer(_CableMembersMixin, NumIdModelSerializer):
    """A tray/conduit run on a plan. Cables are assigned manually in v1 -
    the tray lists the physical cables routed through it (the ones the reader
    may view; ``hidden_cable_count`` counts the rest)."""

    floor_plan_id = TenantScopedPrimaryKeyRelatedField(
        source="floor_plan", queryset=FloorPlan.objects.exclude(kind="view"),
        write_only=True, required=False,
    )
    points = serializers.JSONField(required=False)
    cables = serializers.SerializerMethodField()
    hidden_cable_count = serializers.SerializerMethodField()
    cable_ids = _ViewableCableField(
        source="cables", queryset=Cable.objects.all(),
        write_only=True, required=False, many=True,
    )

    # The lanes of its run, by reference: ``run/`` writes them.
    lane_set = serializers.SerializerMethodField()
    lane_set_id = TenantScopedPrimaryKeyRelatedField(
        queryset=TrayLaneSet.objects.all(), source="lane_set", write_only=True,
        required=False, allow_null=True,
    )
    lanes = serializers.JSONField(
        required=False,
        help_text="The lanes this tray has, `[{id or name, width_mm}]`, where that is not "
        "simply all lanes of its run. Empty: all of them.",
    )

    tray_type = TrayTypeMiniSerializer(read_only=True)
    tray_type_id = TenantScopedPrimaryKeyRelatedField(
        source="tray_type", queryset=TrayType.objects.all(), write_only=True,
        required=False, allow_null=True,
        help_text="Copies what the type has onto the tray, but for the values sent with it. "
        "A new tray without it gets the default type; null is no type.",
    )
    replace_lanes = serializers.BooleanField(
        write_only=True, required=False,
        help_text="With `tray_type_id`: give the run the type's lanes also when it has lanes "
        "of its own.",
    )

    @extend_schema_field(OpenApiTypes.OBJECT)
    def get_lane_set(self, obj):
        s = obj.lane_set
        return {"id": str(s.pk), "name": s.name} if s is not None else None

    def validate_points(self, v):
        # Shared with walls: same half-cell lattice, same snap.
        return validate_lattice_points(v)

    def validate(self, attrs):
        from .tray_lanes import clean_listed

        attrs = super().validate(attrs)
        if self.instance is None and self.context.get("floor_plan") is not None:
            attrs.setdefault("floor_plan", self.context["floor_plan"])
        if "lane_set" not in attrs and "lanes" not in attrs:
            return attrs
        now = self.instance.lane_set if self.instance is not None else None
        lane_set = attrs.get("lane_set", now)
        plan = attrs.get("floor_plan") or (
            self.instance.floor_plan if self.instance is not None else None
        ) or self.context.get("floor_plan")
        if lane_set is not None and plan is not None \
                and lane_set.site_id not in (None, plan.site_id):
            raise serializers.ValidationError(
                {"lane_set_id": "These lanes belong to another site."})
        if lane_set is None:
            if attrs.get("lanes"):
                raise serializers.ValidationError(
                    {"lanes": "Give the tray lanes first, with lane_set_id or run/."})
            attrs["lanes"] = []
        elif "lanes" in attrs:
            attrs["lanes"] = clean_listed(attrs["lanes"], lane_set.lanes)
        elif lane_set != now:
            attrs["lanes"] = []
        return attrs

    def create(self, validated_data):
        from . import tray_types
        from .tray_lanes import adopt

        replace = validated_data.pop("replace_lanes", False)
        asked = "tray_type" in validated_data
        if not asked:
            validated_data["tray_type"] = tray_types.default_for(validated_data["floor_plan"])
        tray_type = validated_data["tray_type"]
        if tray_type is not None:
            tray_types.fill_in(validated_data, tray_type)
        with transaction.atomic():
            tray = super().create(validated_data)
            adopt(tray)
            if tray_type is not None:
                # A tray that joins a run nobody asked about leaves it alone.
                self._give_lanes(tray, tray_type, replace=replace, alone=not asked,
                                 own={tray.pk})
        return tray

    def _give_lanes(self, tray, tray_type, **how) -> None:
        from api.views import _get_active_tenant

        from .tray_types import give_lanes

        request = self.context.get("request")
        give_lanes([tray], tray_type, getattr(request, "user", None),
                   _get_active_tenant(request) if request else tray.floor_plan.tenant, **how)
        tray.refresh_from_db(fields=["lane_set", "lanes", "lanes_reversed", "updated_at"])

    def update(self, instance, validated_data):
        """The devices mounted on the tray move with it, but the ones the
        same save places (``placed_tiles`` in the context)."""
        from .mounting import follow_tray
        from .tray_lanes import adopt
        from .tray_types import fill_in

        replace = validated_data.pop("replace_lanes", False)
        was = instance.type_values
        new_type = validated_data.get("tray_type")
        if "tray_type" in validated_data:
            if new_type is None:
                validated_data["type_values"] = None
            elif new_type.pk != instance.tray_type_id:
                fill_in(validated_data, new_type)
            elif not replace:
                new_type = None
        old = list(instance.points or [])
        before = (old, instance.level, instance.elevation_mm, instance.lane_set_id)
        with transaction.atomic():
            tray = super().update(instance, validated_data)
            if before != (tray.points, tray.level, tray.elevation_mm, tray.lane_set_id) \
                    and (tray.lane_set_id or not before[3]):
                adopt(tray)
            # A bulk edit gives the lanes once all its trays have the type.
            if new_type is not None and not self.context.get("lanes_later"):
                self._give_lanes(tray, new_type, replace=replace, was={tray.pk: was})
            follow_tray(tray, old, skip=self.context.get("placed_tiles") or ())
        return tray

    class Meta:
        model = FloorPlanTray
        fields = ["id", "floor_plan_id", "name", "kind", "color", "points",
                  "level", "elevation_mm", "capacity", "width_mm", "side_height_mm",
                  "lane_set", "lane_set_id", "lanes", "lanes_reversed",
                  "tray_type", "tray_type_id", "replace_lanes",
                  "description", "cables", "hidden_cable_count", "cable_ids",
                  "created_at", "updated_at"]
        read_only_fields = ["id", "cables", "hidden_cable_count", "lanes_reversed",
                            "created_at", "updated_at"]


class CableTraySerializer(TableSerializerMixin, ObjectPermsSerializerMixin,
                          FloorPlanTraySerializer):
    """A tray with where it is, as ``floor-plan-trays/`` lists it."""

    floor_plan = serializers.SerializerMethodField()
    site = serializers.SerializerMethodField()
    level_display = ChoiceLabelField("level")
    lane_names = serializers.SerializerMethodField()
    cable_count = serializers.SerializerMethodField()
    type_changes = serializers.SerializerMethodField()

    @extend_schema_field(OpenApiTypes.OBJECT)
    def get_floor_plan(self, obj):
        """``{id, name}``, or null when the reader may not view the plan."""
        from api.views import _get_active_tenant
        from auth_api.rbac import ViewableRows

        request = self.context.get("request")
        plan = obj.floor_plan
        if request is not None:
            seen = self.context.get("_tray_plans")
            if seen is None:
                seen = self.context["_tray_plans"] = ViewableRows(
                    request.user, _get_active_tenant(request))
                rows = getattr(self.parent, "instance", None)
                if isinstance(rows, list):
                    seen.prime("floorplan", {t.floor_plan_id for t in rows})
            if not seen.may_view("floorplan", plan.pk):
                return None
        return {"id": str(plan.pk), "name": plan.name}

    @extend_schema_field(OpenApiTypes.OBJECT)
    def get_site(self, obj):
        site = obj.floor_plan.site
        return {"id": str(site.pk), "name": site.name} if site is not None else None

    def get_lane_names(self, obj) -> list[str]:
        """The names of its lanes, from left to right."""
        from .tray_lay import lanes_on

        if obj.lane_set is None:
            return []
        return [x["name"] for x in lanes_on(obj.lane_set.lanes, obj.lanes)]

    def get_cable_count(self, obj) -> int:
        """The cables in it the reader may view."""
        visible = self._visible_cables(obj)
        return sum(1 for c in obj.cables.all() if visible is None or c.pk in visible)

    def get_type_changes(self, obj) -> list[str]:
        """What was changed on the tray since it got its type: field names,
        and ``lanes``."""
        from .tray_types import by_hand

        return by_hand(obj) if obj.tray_type_id else []

    class Meta(FloorPlanTraySerializer.Meta):
        fields = [*FloorPlanTraySerializer.Meta.fields, "floor_plan", "site", "level_display",
                  "lane_names", "cable_count", "type_changes", "permissions"]


class TrayLaneSetSerializer(NumIdModelSerializer):
    """The lanes of a run of cable trays, from left to right. ``lanes`` is
    written whole; a lane sent with its id keeps the cables in it."""

    site = SiteMiniSerializer(read_only=True, allow_null=True)
    site_id = TenantScopedPrimaryKeyRelatedField(
        source="site", queryset=Site.objects.all(), write_only=True,
        required=False, allow_null=True,
    )
    lanes = serializers.JSONField(
        required=False,
        help_text="`[{id, name, width_mm, takes, tag, lay, bundle_size, divider, optional, "
        "bundles}]`. takes: any of power, copper, fiber, others. lay: side, round or loose.",
    )
    tray_count = serializers.SerializerMethodField()

    def get_tray_count(self, obj) -> int:
        n = getattr(obj, "n_trays", None)
        return obj.trays.count() if n is None else n

    def validate_lanes(self, v):
        from .tray_lanes import clean_lanes

        request = self.context.get("request")
        from api.views import _get_active_tenant

        try:
            return clean_lanes(
                v, _get_active_tenant(request) if request else None,
                request.user if request else None,
                self.instance.lanes if self.instance is not None else ())
        except serializers.ValidationError as e:
            raise serializers.ValidationError(e.detail["lanes"]) from None

    def validate(self, attrs):
        from .tray_lanes import tidy

        attrs = super().validate(attrs)
        if self.instance is None:
            attrs.setdefault("lanes", [])
        if self.instance is not None and "lanes" in attrs:
            gone = {x["id"] for x in self.instance.lanes} - {x["id"] for x in attrs["lanes"]}
            if any(x["id"] in gone for t in self.instance.trays.all() for x in t.lanes):
                raise serializers.ValidationError(
                    {"lanes": "A tray lists a lane this would take away. Change the tray first."})
            attrs["lanes"], attrs["placed"] = tidy(attrs["lanes"], self.instance.placed)
        site = attrs.get("site", self.instance.site if self.instance is not None else None)
        if self.instance is not None and site is not None and "site" in attrs \
                and self.instance.trays.exclude(floor_plan__site=site).exists():
            raise serializers.ValidationError(
                {"site_id": "These lanes are on trays at another site."})
        return attrs

    class Meta:
        model = TrayLaneSet
        fields = ["id", "name", "site", "site_id", "lanes", "tray_count",
                  "created_at", "updated_at"]
        read_only_fields = ["id", "tray_count", "created_at", "updated_at"]


class FloorPlanWallSerializer(NumIdModelSerializer):
    """A wall polyline with door/passage ``openings``. Doors are JSON spans on
    the wall (not child rows): v1 doors carry no metadata of their own, and
    one PATCH keeps wall + doors atomic - the tray-points precedent.

    v1 walls are documentation geometry; they do not constrain routing."""

    floor_plan_id = TenantScopedPrimaryKeyRelatedField(
        source="floor_plan", queryset=FloorPlan.objects.exclude(kind="view"),
        write_only=True, required=False,
    )
    points = serializers.JSONField(required=False)
    openings = serializers.JSONField(required=False)
    # The area the wall was made from, while linked (``null`` unlinks). An
    # area of the same plan, in the writer's tenant.
    source_area = serializers.PrimaryKeyRelatedField(read_only=True)
    source_area_id = TenantScopedPrimaryKeyRelatedField(
        source="source_area", queryset=FloorPlanArea.objects.all(),
        write_only=True, required=False, allow_null=True,
    )

    material = serializers.SerializerMethodField()
    material_id = TenantScopedPrimaryKeyRelatedField(
        source="material", queryset=BuildingMaterial.objects.all(),
        write_only=True, required=False, allow_null=True,
    )

    @extend_schema_field(OpenApiTypes.OBJECT)
    def get_material(self, obj):
        """Its own material. Null: the plan's ``wall_material``."""
        return building_material_ref(obj.material)

    def validate_points(self, v):
        return validate_plan_points(v)

    def validate(self, attrs):
        attrs = super().validate(attrs)
        area = attrs.get("source_area")
        if area is not None:
            plan = attrs.get("floor_plan") or (
                self.instance.floor_plan if self.instance else None
            ) or self.context.get("floor_plan")
            if plan is None or area.floor_plan_id != plan.pk:
                raise serializers.ValidationError(
                    {"source_area_id": "An area of the wall's own plan."}
                )
        points = attrs.get(
            "points", self.instance.points if self.instance else None
        )
        openings = attrs.get(
            "openings", self.instance.openings if self.instance else []
        )
        if not openings:
            return attrs
        if not points:
            raise serializers.ValidationError(
                {"openings": "Openings need wall points to sit on."}
            )
        import math

        seg_lens = [
            math.hypot(b[0] - a[0], b[1] - a[1])
            for a, b in zip(points, points[1:])
        ]
        if not isinstance(openings, list) or len(openings) > 64:
            raise serializers.ValidationError(
                {"openings": "openings must be a list of at most 64 spans"}
            )
        wall_h = attrs.get(
            "height_mm", self.instance.height_mm if self.instance else None
        )
        by_seg: dict[int, list[tuple[float, float]]] = {}
        for o in openings:
            if not isinstance(o, dict):
                raise serializers.ValidationError(
                    {"openings": "each opening must be an object"}
                )
            seg = o.get("seg")
            start, end = o.get("from"), o.get("to")
            if (
                not isinstance(seg, int)
                or not (0 <= seg < len(seg_lens))
                or not isinstance(start, (int, float))
                or not isinstance(end, (int, float))
                or not (0 <= start < end <= seg_lens[seg] + 1e-6)
            ):
                raise serializers.ValidationError(
                    {"openings": "each opening needs seg + 0 ≤ from < to ≤ "
                     "that segment's length (cell units)"}
                )
            h = o.get("height_mm")
            if h is not None and (
                not isinstance(h, int)
                or h < 200
                or (wall_h is not None and h > wall_h)
            ):
                raise serializers.ValidationError(
                    {"openings": "opening height must be ≥200 mm and not "
                     "taller than the wall"}
                )
            if o.get("hinge") not in (None, "start", "end") or o.get("side") not in (
                None, "left", "right"
            ):
                raise serializers.ValidationError(
                    {"openings": "a door's hinge is start or end, its side "
                     "left or right"}
                )
            spans = by_seg.setdefault(seg, [])
            if any(start < e and s < end for s, e in spans):
                raise serializers.ValidationError(
                    {"openings": "openings on one segment must not overlap"}
                )
            spans.append((float(start), float(end)))
        return attrs

    class Meta:
        model = FloorPlanWall
        fields = ["id", "floor_plan_id", "label", "points", "height_mm",
                  "thickness_mm", "material", "material_id", "color", "openings",
                  "exterior", "source_area",
                  "source_area_id", "created_at", "updated_at"]
        read_only_fields = ["id", "source_area", "created_at", "updated_at"]


class FloorPlanRaisedFloorAreaSerializer(NumIdModelSerializer):
    """A raised floor on a plan: a whole-cell rectangle, or a polygon
    (``points``, cell units) whose ``x``/``y``/``width``/``height`` are then
    the cells it covers, set here. Areas may not overlap (sharing an edge is
    fine) - the plenum under any grid point must be unambiguous, because it
    drives underfloor tray depth in the 3D room and the drop term in
    route-length estimates."""

    #: Points one polygon may carry.
    POINTS_MAX = 500

    floor_plan_id = TenantScopedPrimaryKeyRelatedField(
        source="floor_plan", queryset=FloorPlan.objects.exclude(kind="view"),
        write_only=True, required=False,
    )

    def validate_points(self, value):
        if not value:
            return []
        if not isinstance(value, list) or len(value) > self.POINTS_MAX:
            raise serializers.ValidationError(
                f"A list of at most {self.POINTS_MAX} [x, y] points."
            )
        out = []
        for p in value:
            if not (
                isinstance(p, (list, tuple)) and len(p) == 2
                and all(
                    isinstance(v, (int, float)) and not isinstance(v, bool)
                    and math.isfinite(v) for v in p
                )
            ):
                raise serializers.ValidationError("Each point is [x, y] in cells.")
            q = [round(float(p[0]), 3), round(float(p[1]), 3)]
            if not out or q != out[-1]:
                out.append(q)
        if len(out) > 1 and out[0] == out[-1]:
            out.pop()
        if len(out) < 3:
            raise serializers.ValidationError("A polygon needs at least three points.")
        if abs(rfg.area_of(out)) < 1e-3:
            raise serializers.ValidationError("The polygon has no area.")
        if not polygon_is_simple(out):
            raise serializers.ValidationError("The outline must not cross itself.")
        return out

    def validate(self, attrs):
        attrs = super().validate(attrs)
        get = lambda k: attrs.get(  # noqa: E731 - tiny create-or-update getter
            k, getattr(self.instance, k, None) if self.instance else None
        )
        points = get("points") or []
        if points:
            # The polygon is the shape; its box follows it.
            bx, by, bw, bh = rfg.cell_box(points)
            if bx < 0 or by < 0:
                raise serializers.ValidationError(
                    {"points": "The area must fit inside the plan grid."}
                )
            attrs.update(x=bx, y=by, width=bw, height=bh)
        elif self.instance is None:
            missing = {
                k: "This field is required."
                for k in ("x", "y", "width", "height") if k not in attrs
            }
            if missing:
                raise serializers.ValidationError(missing)
        # A plan's bulk save names the plan in the context, not the body.
        plan = attrs.get("floor_plan") or (
            self.instance.floor_plan if self.instance else None
        ) or self.context.get("floor_plan")
        if plan is None:
            return attrs
        x, y = get("x") or 0, get("y") or 0
        w, h = get("width") or 1, get("height") or 1
        if x + w > plan.grid_width or y + h > plan.grid_height:
            raise serializers.ValidationError(
                "The area must fit inside the plan grid."
            )
        mine = rfg.outline_of({"points": points, "x": x, "y": y, "width": w, "height": h})
        siblings = plan.raised_floor_areas.all()
        if self.instance:
            siblings = siblings.exclude(pk=self.instance.pk)
        for s in siblings:
            if rfg.overlaps(mine, rfg.outline_of(s)):
                raise serializers.ValidationError(
                    f"Overlaps {s.label or 'another raised-floor area'} - "
                    "areas must not overlap so the plenum depth under any "
                    "point stays unambiguous."
                )
        return attrs

    class Meta:
        model = FloorPlanRaisedFloorArea
        fields = ["id", "floor_plan_id", "x", "y", "width", "height", "points",
                  "plenum_mm", "label", "color", "created_at", "updated_at"]
        read_only_fields = ["id", "created_at", "updated_at"]
        # A polygon's box is set from its points; a rectangle needs all four.
        extra_kwargs = {k: {"required": False} for k in ("x", "y", "width", "height")}


def _in_plan(serializer, attrs, x, y, w=0.0, h=0.0, key="x"):
    """A box (cell units) inside its plan's grid, else a field error."""
    plan = _plan_of(serializer, attrs)
    if plan is None:
        return
    eps = 1e-6
    if x < -eps or y < -eps or x + w > plan.grid_width + eps \
            or y + h > plan.grid_height + eps:
        raise serializers.ValidationError({key: "Keep it inside the plan's grid."})


def _segments_cross(a, b, c, d) -> bool:
    """Whether segments ab and cd properly intersect or touch (collinear
    overlap included)."""
    def orient(p, q, r):
        v = (q[0] - p[0]) * (r[1] - p[1]) - (q[1] - p[1]) * (r[0] - p[0])
        return 0 if abs(v) < 1e-12 else (1 if v > 0 else -1)

    def on(p, q, r):
        return min(p[0], r[0]) - 1e-12 <= q[0] <= max(p[0], r[0]) + 1e-12 and \
            min(p[1], r[1]) - 1e-12 <= q[1] <= max(p[1], r[1]) + 1e-12

    o1, o2, o3, o4 = orient(a, b, c), orient(a, b, d), orient(c, d, a), orient(c, d, b)
    if o1 != o2 and o3 != o4:
        return True
    return (o1 == 0 and on(a, c, b)) or (o2 == 0 and on(a, d, b)) or \
        (o3 == 0 and on(c, a, d)) or (o4 == 0 and on(c, b, d))


def polygon_is_simple(points) -> bool:
    """No two non-adjacent edges of the closed outline meet."""
    n = len(points)
    edges = [(points[i], points[(i + 1) % n]) for i in range(n)]
    for i in range(n):
        for j in range(i + 1, n):
            if j == i + 1 or (i == 0 and j == n - 1):
                continue
            if _segments_cross(*edges[i], *edges[j]):
                return False
    return True


def plan_access(context, plan_id, action="view") -> bool:
    """Whether the request's user may ``action`` the floor plan ``plan_id``
    of the active tenant (a view: its source too, for ``change``). Cached
    per serialisation in ``context``; True without a request."""
    request = context.get("request") if context else None
    if request is None:
        return True
    cache = context.setdefault("_plan_access", {})
    key = (str(plan_id), action)
    if key not in cache:
        from api.views import _get_active_tenant
        from auth_api import rbac

        tenant = _get_active_tenant(request)
        plan = rbac.restrict_queryset(
            FloorPlan.objects.filter(pk=plan_id, tenant=tenant),
            request.user, tenant, "floorplan", action,
        ).only("pk", "kind", "source_id").first()
        ok = plan is not None
        if ok and action != "view" and plan.kind == "view" and plan.source_id:
            ok = plan_access(context, plan.source_id, action)
        cache[key] = ok
    return cache[key]


def opens_ref(context, plan) -> dict:
    """How an area, label or outline names the floor plan it opens."""
    return {
        "id": str(plan.pk),
        "name": plan.name,
        "stack_name": plan.stack.name if plan.stack_id else None,
        "kind": plan.kind,
        "can_change": plan_access(context, plan.pk, "change"),
    }


class _OpensMixin:
    """``opens`` / ``opens_id`` / ``opens_hidden`` of a row a click opens a
    floor plan from - an area or label of a floor, a Site map outline.

    Write: ``opens_id`` is a floor plan (any floor, snapshot or live view) of
    the tenant the writer may view, never the row's own plan; a write that
    leaves it out keeps it. Read: ``opens`` ``{id, name, stack_name, kind,
    can_change}``, or null with ``opens_hidden`` when the reader may not view
    the target."""

    def get_opens(self, obj):
        if not obj.opens_id or not plan_access(self.context, obj.opens_id):
            return None
        return opens_ref(self.context, obj.opens)

    def get_opens_hidden(self, obj) -> bool:
        return bool(obj.opens_id) and not plan_access(self.context, obj.opens_id)

    def _check_opens(self, attrs, own_plan=None):
        target = attrs.get("opens")
        if target is None:
            return
        inst = getattr(self, "instance", None)
        # A save that keeps the link (moving or restyling the shape) is never
        # refused; a view's own back button lives on the view's source and
        # opens that very plan.
        if inst is not None and not isinstance(inst, (list, tuple)) and (
            getattr(inst, "opens_id", None) == target.pk
            or getattr(inst, "shown_in_id", None)
        ):
            return
        if own_plan is not None and target.pk == own_plan.pk:
            raise serializers.ValidationError(
                {"opens_id": "Pick another plan than the one it is on."}
            )
        if not plan_access(self.context, target.pk):
            raise serializers.ValidationError({"opens_id": "Pick a floor plan you can view."})


def _back_label_ref(context, obj):
    """The back label a shape's Back button made (on the plan it opens, or
    that view's source), if the reader may view its plan."""
    if not obj.opens_id:
        return None
    lb = (
        FloorPlanLabel.objects.filter(pair_id=obj.pk, floor_plan__tenant_id=obj.floor_plan.tenant_id)
        .select_related("floor_plan").first()
    )
    if lb is None or not plan_access(context, lb.floor_plan_id):
        return None
    return {"id": str(lb.pk), "floor_plan_id": str(lb.floor_plan_id),
            "floor_plan_name": lb.floor_plan.name, "text": lb.text}


class FloorPlanAreaSerializer(_OpensMixin, NumIdModelSerializer):
    """A room, a location or a plain area drawn on a floor: a rectangle
    turned about its centre, or a polygon. Linked to a room or a location of
    the floor's location (or one inside it) - of any location of the site on
    a site-wide floor - never both."""

    floor_plan_id = TenantScopedPrimaryKeyRelatedField(
        source="floor_plan", queryset=FloorPlan.objects.exclude(kind="view"),
        write_only=True, required=False,
    )
    points = serializers.JSONField(required=False)
    room = serializers.SerializerMethodField()
    room_id = TenantScopedPrimaryKeyRelatedField(
        source="room", queryset=Room.objects.all(),
        write_only=True, required=False, allow_null=True,
    )
    location = serializers.SerializerMethodField()
    location_id = TenantScopedPrimaryKeyRelatedField(
        source="location", queryset=Location.objects.all(),
        write_only=True, required=False, allow_null=True,
    )
    area_type = serializers.SerializerMethodField()
    area_type_id = TenantScopedPrimaryKeyRelatedField(
        source="area_type", queryset=AreaType.objects.all(),
        write_only=True, required=False, allow_null=True,
    )

    opens = serializers.SerializerMethodField()
    opens_hidden = serializers.SerializerMethodField()
    opens_id = TenantScopedPrimaryKeyRelatedField(
        source="opens", queryset=FloorPlan.objects.all(),
        write_only=True, required=False, allow_null=True,
    )
    back_label = serializers.SerializerMethodField()

    @extend_schema_field(OpenApiTypes.OBJECT)
    def get_back_label(self, obj):
        return _back_label_ref(self.context, obj)

    @extend_schema_field(OpenApiTypes.OBJECT)
    def get_area_type(self, obj):
        return area_type_ref(obj.area_type) if obj.area_type_id else None

    @extend_schema_field(OpenApiTypes.OBJECT)
    def get_room(self, obj):
        r = obj.room
        if r is None:
            return None
        return {"id": str(r.pk), "name": r.name, "code": r.code, "color": r.color}

    @extend_schema_field(OpenApiTypes.OBJECT)
    def get_location(self, obj):
        loc = obj.location
        if loc is None:
            return None
        return {"id": str(loc.pk), "name": loc.name, "color": loc.display_color}

    def _visible(self, model_slug, obj) -> bool:
        from api.views import _get_active_tenant
        from auth_api import rbac

        request = self.context.get("request")
        if request is None:
            return True
        tenant = _get_active_tenant(request)
        model = type(obj)
        return rbac.restrict_queryset(
            model.objects.filter(pk=obj.pk), request.user, tenant, model_slug, "view",
        ).exists()

    def validate_name_style(self, value):
        return area_name_style(value)

    def validate(self, attrs):
        from .floor_stacks import in_scope

        attrs = super().validate(attrs)
        inst = self.instance
        get = lambda k, d=None: attrs.get(k, getattr(inst, k, d) if inst else d)  # noqa: E731
        plan = _plan_of(self, attrs)
        site_wide = plan is not None and plan.location_id is None
        self._check_opens(attrs, plan)

        room, location = get("room"), get("location")
        if room is not None and location is not None:
            raise serializers.ValidationError(
                {"room_id": "Link a room or a location, not both."}
            )
        # A type is for plain areas: a linked one wears its room's or
        # location's colour. Linking an area drops the type it had.
        if room is not None or location is not None:
            if attrs.get("area_type") is not None:
                raise serializers.ValidationError({"area_type_id": (
                    "A type is for a plain area; this one stands for a "
                    + ("room." if room is not None else "location.")
                )})
            if inst is not None and inst.area_type_id:
                attrs["area_type"] = None
        if "room" in attrs and room is not None and plan is not None and (
            not in_scope(room.location, plan) or not self._visible("room", room)
        ):
            raise serializers.ValidationError({"room_id": (
                "Pick a room of this floor's site." if site_wide
                else "Pick a room of this floor's location."
            )})
        if "location" in attrs and location is not None and plan is not None and (
            not in_scope(location, plan) or not self._visible("location", location)
        ):
            raise serializers.ValidationError({"location_id": (
                "Pick a location of this floor's site." if site_wide
                else "Pick this floor's location or one inside it."
            )})

        shape = get("shape", "rect")
        if shape == "polygon":
            pts = get("points") or []
            if not isinstance(pts, list) or not 3 <= len(pts) <= 200:
                raise serializers.ValidationError(
                    {"points": "An outline of 3 to 200 [x, y] points."}
                )
            clean = []
            for p in pts:
                if not (isinstance(p, (list, tuple)) and len(p) == 2 and all(
                    isinstance(n, (int, float)) and not isinstance(n, bool)
                    and math.isfinite(n) for n in p
                )):
                    raise serializers.ValidationError(
                        {"points": "Each point is an [x, y] pair of numbers."}
                    )
                clean.append([_r3(p[0]), _r3(p[1])])
            if not polygon_is_simple(clean):
                raise serializers.ValidationError({"points": "The outline crosses itself."})
            xs = [p[0] for p in clean]
            ys = [p[1] for p in clean]
            x, y = min(xs), min(ys)
            w, h = max(xs) - x, max(ys) - y
            if w <= 0 or h <= 0:
                raise serializers.ValidationError({"points": "The outline has no area."})
            _in_plan(self, attrs, x, y, w, h, key="points")
            attrs.update(points=clean, x=x, y=y, width=_r3(w), height=_r3(h), rotation=0.0)
        else:
            vals = {}
            for k in ("x", "y", "width", "height", "rotation"):
                v = get(k, 0.0 if k in ("x", "y", "rotation") else 1.0)
                if not math.isfinite(v):
                    raise serializers.ValidationError({k: "A finite number."})
                vals[k] = v
            for k in ("width", "height"):
                if vals[k] <= 0:
                    raise serializers.ValidationError({k: "Must be more than 0."})
            _in_plan(self, attrs, vals["x"], vals["y"], vals["width"], vals["height"])
            attrs.update(
                x=_r3(vals["x"]), y=_r3(vals["y"]), width=_r3(vals["width"]),
                height=_r3(vals["height"]), rotation=_r3(vals["rotation"] % 360), points=[],
            )
        return attrs

    class Meta:
        model = FloorPlanArea
        fields = ["id", "floor_plan_id", "shape", "x", "y", "width", "height",
                  "rotation", "points", "room", "room_id", "location", "location_id",
                  "area_type", "area_type_id",
                  "label", "color", "fill_opacity", "border", "show_name", "name_style",
                  "z", "locked", "opens", "opens_id", "opens_hidden", "back_label",
                  "created_at", "updated_at"]
        read_only_fields = ["id", "room", "location", "area_type", "opens",
                            "opens_hidden", "back_label", "created_at", "updated_at"]


class FloorPlanLabelSerializer(_OpensMixin, NumIdModelSerializer):
    """Free text on a floor. ``font_mm`` is the text height on the floor in
    millimetres; ``width``/``height`` null size the box to the text."""

    floor_plan_id = TenantScopedPrimaryKeyRelatedField(
        source="floor_plan", queryset=FloorPlan.objects.exclude(kind="view"),
        write_only=True, required=False,
    )
    text = serializers.CharField(max_length=500, trim_whitespace=True)
    opens = serializers.SerializerMethodField()
    opens_hidden = serializers.SerializerMethodField()
    opens_id = TenantScopedPrimaryKeyRelatedField(
        source="opens", queryset=FloorPlan.objects.all(),
        write_only=True, required=False, allow_null=True,
    )
    back_label = serializers.SerializerMethodField()

    @extend_schema_field(OpenApiTypes.OBJECT)
    def get_back_label(self, obj):
        return _back_label_ref(self.context, obj)

    def validate_text(self, v):
        v = v.replace("\r\n", "\n").replace("\r", "\n").strip()
        if not v:
            raise serializers.ValidationError("Write some text.")
        return v

    def validate(self, attrs):
        attrs = super().validate(attrs)
        inst = self.instance
        get = lambda k, d=None: attrs.get(k, getattr(inst, k, d) if inst else d)  # noqa: E731
        for k in ("x", "y", "width", "height", "rotation"):
            v = get(k)
            if v is None:
                continue
            if not math.isfinite(v):
                raise serializers.ValidationError({k: "A finite number."})
            if k in ("width", "height") and v <= 0:
                raise serializers.ValidationError({k: "Must be more than 0."})
            if k in attrs:
                attrs[k] = _r3(v % 360 if k == "rotation" else v)
        _in_plan(self, attrs, get("x", 0.0), get("y", 0.0))
        self._check_opens(attrs, _plan_of(self, attrs))
        return attrs

    class Meta:
        model = FloorPlanLabel
        fields = ["id", "floor_plan_id", "text", "x", "y", "width", "height",
                  "rotation", "font_mm", "weight", "align", "color", "plate", "plate_color",
                  "z",
                  "locked", "opens", "opens_id", "opens_hidden", "back_label",
                  "pair_id", "created_at", "updated_at"]
        read_only_fields = ["id", "opens", "opens_hidden", "back_label", "pair_id",
                            "created_at", "updated_at"]


class CableRouteSerializer(_CableMembersMixin, NumIdModelSerializer):
    """A geographic duct/aerial/trench run on the site map. Cables are
    assigned manually in v1 - the route lists the cables that follow it
    (the ones the reader may view; ``hidden_cable_count`` counts the rest)."""

    waypoints = serializers.JSONField(required=False)
    cables = serializers.SerializerMethodField()
    hidden_cable_count = serializers.SerializerMethodField()
    cable_ids = _ViewableCableField(
        source="cables", queryset=Cable.objects.all(),
        write_only=True, required=False, many=True,
    )

    def validate_waypoints(self, v):
        if not isinstance(v, list) or not (2 <= len(v) <= 256):
            raise serializers.ValidationError(
                "waypoints must be a list of 2–256 [lat, lng] pairs"
            )
        for p in v:
            if (
                not isinstance(p, (list, tuple))
                or len(p) != 2
                or not all(isinstance(n, (int, float)) for n in p)
                or not (-90 <= p[0] <= 90)
                or not (-180 <= p[1] <= 180)
            ):
                raise serializers.ValidationError(
                    "each waypoint must be a [lat, lng] pair in range"
                )
        return [[round(p[0], 6), round(p[1], 6)] for p in v]

    class Meta:
        model = CableRoute
        fields = ["id", "name", "kind", "color", "waypoints",
                  "description", "cables", "hidden_cable_count", "cable_ids",
                  "created_at", "updated_at"]
        read_only_fields = ["id", "cables", "hidden_cable_count",
                            "created_at", "updated_at"]
