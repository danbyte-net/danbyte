"""Registries that make custom fields model-aware - both are extensible at
runtime so a future plugin can join with one call from its AppConfig.ready().

1. **Customizable models** - what a custom field can attach to
   (``applies_to``). Auto-derived: every installed model that mixes in
   :class:`core.models.CustomFieldsMixin` qualifies, labelled by its
   ``verbose_name_plural``. Plugins that keep their JSONB elsewhere can
   still opt in via :func:`register_customizable_model`.

2. **Reference models** - what an *object-reference* custom field can point
   at (the "dropbox of users / groups / devices"). Each entry names the
   model, its list endpoint, and how to label an instance. Plugins add
   theirs via :func:`register_reference_model`.
"""
from __future__ import annotations

from dataclasses import dataclass
from functools import lru_cache

from django.apps import apps
from django.core.exceptions import ValidationError

# ─── Customizable models (applies_to) ────────────────────────────────────────

# Plugin-registered extras: slug → label.
_EXTRA_CUSTOMIZABLE: dict[str, str] = {}


def register_customizable_model(slug: str, label: str) -> None:
    """Let a plugin's model appear in the custom-field ``applies_to`` list."""
    _EXTRA_CUSTOMIZABLE[slug] = label
    customizable_models.cache_clear()


@lru_cache(maxsize=1)
def customizable_models() -> list[tuple[str, str]]:
    """(slug, label) for every model carrying CustomFieldsMixin, plus
    registered extras. Lazy - the app registry isn't ready at import time."""
    from core.models import CustomFieldsMixin

    out: dict[str, str] = {}
    for model in apps.get_models():
        if issubclass(model, CustomFieldsMixin) and not model._meta.abstract:
            out[model._meta.model_name] = str(
                model._meta.verbose_name_plural
            ).capitalize()
    out.update(_EXTRA_CUSTOMIZABLE)
    return sorted(out.items(), key=lambda kv: kv[1].lower())


def customizable_model_values() -> set[str]:
    return {slug for slug, _ in customizable_models()}


# ─── Reference models (object-type custom fields) ───────────────────────────

@dataclass(frozen=True)
class ReferenceModel:
    slug: str
    label: str
    app_model: str          # "api.Device" - resolved lazily via apps registry
    endpoint: str           # SPA list endpoint
    # The attribute holding the display label. None → the model's own __str__,
    # for models whose bare field is ambiguous (an interface name is unique only
    # per device, so "Gi2/1" needs its device to mean anything).
    label_field: str | None = "name"
    picker: bool = True     # endpoint supports ?picker=1
    # ORM lookup from this model to its Tenant. A *lookup path* is allowed, not
    # just a local field: models with indirect tenancy (Interface and friends
    # have no tenant FK) say "device__tenant". None → global (users, groups) and
    # skips tenant filtering entirely, so never use it to paper over a bad path.
    tenant_field: str | None = "tenant"
    route: str | None = None  # SPA detail route template ("/devices/$id")
    # Joins resolve_labels should follow - needed when the label comes from
    # __str__ and reaches through a relation, or a 200-id batch is an N+1.
    select_related: tuple[str, ...] = ()

    @property
    def model(self):
        return apps.get_model(self.app_model)


_REFERENCE: dict[str, ReferenceModel] = {}


def register_reference_model(entry: ReferenceModel) -> None:
    """Make a model referenceable by object custom fields. Plugins call this
    from AppConfig.ready() with their own entry."""
    _REFERENCE[entry.slug] = entry


def reference_models() -> dict[str, ReferenceModel]:
    return dict(_REFERENCE)


def reference_model(slug: str) -> ReferenceModel | None:
    return _REFERENCE.get(slug)


for _e in [
    # People pick from the tenant-member endpoints, not /api/users/ and
    # /api/groups/: those are user administration and need a grant on users.
    ReferenceModel("user", "Users", "auth.User", "/api/people/",
                   label_field="username", picker=False, tenant_field=None,
                   route=None),
    ReferenceModel("group", "Groups", "auth.Group", "/api/people/groups/",
                   picker=False, tenant_field=None, route=None),
    ReferenceModel("device", "Devices", "api.Device", "/api/devices/",
                   route="/devices/$id"),
    ReferenceModel("devicetype", "Device types", "api.DeviceType",
                   "/api/device-types/", route="/device-types/$id"),
    ReferenceModel("devicerole", "Device roles", "api.DeviceRole",
                   "/api/device-roles/", route="/device-roles/$id"),
    ReferenceModel("platform", "Platforms", "api.Platform",
                   "/api/platforms/", route="/platforms/$id"),
    ReferenceModel("application", "Applications", "api.Application",
                   "/api/applications/", route="/applications/$id"),
    ReferenceModel("applicationgroup", "Application groups", "api.ApplicationGroup",
                   "/api/application-groups/", route="/application-groups/$id"),
    ReferenceModel("deviceprofile", "Device profiles", "profiles.DeviceProfile",
                   "/api/device-profiles/", route="/device-profiles/$id"),
    # A flow has no page of its own; it is read on its application's.
    ReferenceModel("applicationflow", "Application flows", "api.ApplicationFlow",
                   "/api/application-flows/", route=None),
    # A dependency has no page of its own; it is read on its devices'.
    ReferenceModel("devicedependency", "Device dependencies", "api.DeviceDependency",
                   "/api/device-dependencies/", label_field=None, picker=False,
                   route=None, select_related=("upstream", "downstream")),
    ReferenceModel("dependencymedium", "Dependency media", "api.DependencyMedium",
                   "/api/dependency-media/", route="/dependency-media/$id"),
    ReferenceModel("manufacturer", "Manufacturers", "api.Manufacturer",
                   "/api/manufacturers/", route="/manufacturers/$id"),
    ReferenceModel("moduletype", "Module types", "api.ModuleType",
                   "/api/module-types/", route="/module-types/$id"),
    ReferenceModel("rack", "Racks", "api.Rack", "/api/racks/",
                   route="/racks/$id"),
    ReferenceModel("cabinet", "Cabinets", "api.Cabinet", "/api/cabinets/",
                   route="/cabinets/$id"),
    ReferenceModel("station", "Stations", "api.Station", "/api/stations/",
                   route="/stations/$id"),
    ReferenceModel("iosystem", "I/O systems", "api.IoSystem", "/api/io-systems/",
                   route="/io-systems/$id"),
    ReferenceModel("site", "Sites", "api.Site", "/api/sites/",
                   route="/sites/$id"),
    ReferenceModel("location", "Locations", "api.Location",
                   "/api/locations/", route="/locations/$id"),
    ReferenceModel("room", "Rooms", "api.Room", "/api/rooms/",
                   route="/rooms/$id"),
    ReferenceModel("region", "Regions", "api.Region", "/api/regions/",
                   route="/regions/$id"),
    ReferenceModel("tenant", "Tenants", "core.Tenant", "/api/tenants/",
                   tenant_field=None, route="/tenants/$id"),
    ReferenceModel("vlan", "VLANs", "api.VLAN", "/api/vlans/",
                   route="/vlans/$id"),
    ReferenceModel("vrf", "VRFs", "api.VRF", "/api/vrfs/",
                   route="/vrfs/$id"),
    ReferenceModel("prefix", "Prefixes", "api.Prefix", "/api/prefixes/",
                   label_field="cidr", picker=False, route="/prefixes/$id"),
    ReferenceModel("ipaddress", "IP addresses", "api.IPAddress", "/api/ips/",
                   label_field="ip_address", picker=False, route="/ips/$id"),
    # Interfaces carry no tenant FK - scope through the device, exactly as
    # InterfaceViewSet does. The label is the device-qualified __str__ because
    # "Gi2/1" alone doesn't identify anything (unique_together device+name).
    ReferenceModel("interface", "Interfaces", "api.Interface",
                   "/api/interfaces/", label_field=None,
                   tenant_field="device__tenant", select_related=("device",),
                   route="/interfaces/$id"),
    ReferenceModel("cluster", "Clusters", "api.Cluster", "/api/clusters/",
                   route="/clusters/$id"),
    ReferenceModel("virtualmachine", "Virtual machines", "api.VirtualMachine",
                   "/api/virtual-machines/", route="/virtual-machines/$id"),
    ReferenceModel("contact", "Contacts", "api.Contact", "/api/contacts/",
                   route="/contacts/$id"),
    ReferenceModel("provider", "Providers", "api.Provider", "/api/providers/",
                   route="/providers/$id"),
    ReferenceModel("circuit", "Circuits", "api.Circuit", "/api/circuits/",
                   label_field="cid", route="/circuits/$id"),
    # Power and cooling plant (#434): what maintenance on a panel or a
    # cooling unit marks as impacted.
    ReferenceModel("powerpanel", "Power panels", "api.PowerPanel",
                   "/api/power-panels/", route="/power-panels/$id"),
    ReferenceModel("powerfeed", "Power feeds", "api.PowerFeed",
                   "/api/power-feeds/", picker=False, route="/power-feeds/$id"),
    ReferenceModel("coolingsource", "Cooling sources", "api.CoolingSource",
                   "/api/cooling-sources/", route="/cooling-sources/$id"),
    ReferenceModel("coolingfeed", "Cooling feeds", "api.CoolingFeed",
                   "/api/cooling-feeds/", picker=False, route="/cooling-feeds/$id"),
]:
    register_reference_model(_e)


def _member_labels(ref: ReferenceModel, qs, tenant, user):
    """``qs`` cut to the tenant's active members (users) or the groups they
    are in, for a caller with no grant on users or groups; ``None`` for any
    other model."""
    from django.contrib.auth import get_user_model
    from django.contrib.auth.models import Group

    if tenant is None:
        return None
    if ref.model is get_user_model():
        from auth_api.people_api import tenant_members

        return qs.filter(pk__in=tenant_members(tenant, user).values("pk"))
    if ref.model is Group:
        from auth_api.people_api import tenant_groups

        return qs.filter(pk__in=tenant_groups(tenant, user).values("pk"))
    return None


def _hidden_people(ids, shown, tenant, user) -> list[dict]:
    """The members among ``ids`` whose names ``user`` may not see."""
    from auth_api.people_api import tenant_members
    from auth_api.people_scope import ANOTHER, for_viewer

    if tenant is None or for_viewer(user, tenant).everyone:
        return []
    left = set(ids) - {u.pk for u in shown}
    return [{"id": str(pk), "label": ANOTHER, "route": None, "hidden": True}
            for pk in tenant_members(tenant).filter(pk__in=left).values_list("pk", flat=True)]


def resolve_labels(slug: str, ids: list[str], tenant=None, user=None) -> list[dict]:
    """Bulk id → {id, label, route} for display of object-field values.
    Unknown ids are silently dropped (the caller shows the raw id).

    With ``user`` (a request's caller), a label is served only for an object
    that user may view: an RBAC-controlled type needs its view grant, cut to
    the rows that grant reaches - a label names the object, so it is read
    access like any other. Users and groups are the exception: without a
    grant on them the caller still gets the names of the tenant's active
    members and of the groups they are in, the same names the tenant's
    pickers, journal and task board already show."""
    ref = reference_model(slug)
    if ref is None or not ids:
        return []
    # A malformed stored value (not a UUID, not a number) would make the
    # whole batch's query fail; it is only an unknown id.
    pk = ref.model._meta.pk
    valid = []
    for i in ids:
        try:
            valid.append(pk.to_python(i))
        except (ValidationError, TypeError, ValueError):
            continue
    if not valid:
        return []
    qs = ref.model.objects.filter(pk__in=valid)
    if ref.select_related:
        qs = qs.select_related(*ref.select_related)
    if ref.tenant_field and tenant is not None:
        qs = qs.filter(**{ref.tenant_field: tenant})
    if user is not None:
        from auth_api import rbac
        from auth_api.object_types import is_registered

        rbac_slug = ref.model._meta.model_name
        if is_registered(rbac_slug):
            if rbac.has_action(user, tenant, rbac_slug, "view"):
                qs = rbac.restrict_queryset(qs, user, tenant, rbac_slug, "view")
            else:
                qs = _member_labels(ref, qs, tenant, user)
                if qs is None:
                    return []
    rows = list(qs)
    hidden = [] if user is None or ref.model._meta.label_lower != "auth.user" else (
        _hidden_people(valid, rows, tenant, user))
    # A name built from related rows reads as the caller may read it - a
    # generated flow's with an end they may not view as Hidden (#453).
    masker = None
    if user is not None:
        from core.hidden_fields import name_masker

        masker = name_masker(ref.model._meta.label_lower, user, tenant)
        if masker is not None:
            masker.prime(rows)
    out = []
    for obj in rows:
        label = getattr(obj, ref.label_field, None) if ref.label_field else None
        label = label or str(obj)
        if masker is not None and masker.masks(obj):
            label = masker.name(obj)
        out.append({
            "id": str(obj.pk),
            "label": str(label),
            "route": ref.route.replace("$id", str(obj.pk)) if ref.route else None,
        })
    return out + hidden
