"""The fields a compliance rule can name, per object type.

A rule's scope and conditions (``core.expressions``) name logical keys, never
model attributes: each type lists what it offers here, with the ORM path and
the kind that decides the operators and the value control. Anything not
listed - JSON blobs, layout fields, credentials - cannot be reached.

One key means one field: wherever two types share a key, the kind and the
referenced catalog agree (``tests_expressions`` pins this). A device role and
an IP role are different catalogs, so they are ``role`` and ``ip_role``.
"""
from __future__ import annotations

import re
from dataclasses import dataclass

from django.db.models import CharField, Exists, IntegerField, OuterRef, Q, Transform

from core.expressions import FieldDef

from .models import OBJECT_TYPES
from .os_support import Platforms
from .os_support import fields as os_support


@dataclass(frozen=True)
class RefModel:
    model: str
    #: List endpoint the builder's value picker reads (its own RBAC applies).
    api: str
    #: How a value draws: "status" (StatusBadge), "color" (ColorBadge with the
    #: row's colour), "" (a neutral pill).
    badge: str
    noun: str
    #: Deployment-global rows (tenant NULL) count as the tenant's (tags).
    shared_null_tenant: bool = False


REF_MODELS: dict[str, RefModel] = {
    "status": RefModel("api.Status", "/api/statuses/?picker=1", "status", "status"),
    "devicerole": RefModel("api.DeviceRole", "/api/device-roles/", "color", "device role"),
    "platform": RefModel("api.Platform", "/api/platforms/", "", "platform"),
    "site": RefModel("api.Site", "/api/sites/?picker=1", "color", "site"),
    "region": RefModel("api.Region", "/api/regions/", "color", "region"),
    "location": RefModel("api.Location", "/api/locations/", "color", "location"),
    "rack": RefModel("api.Rack", "/api/racks/", "", "rack"),
    "cluster": RefModel("api.Cluster", "/api/clusters/", "", "cluster"),
    "devicetype": RefModel("api.DeviceType", "/api/device-types/", "", "device type"),
    "manufacturer": RefModel("api.Manufacturer", "/api/manufacturers/", "", "manufacturer"),
    "deviceprofile": RefModel("profiles.DeviceProfile", "/api/device-profiles/", "color",
                              "device profile"),
    "tag": RefModel("core.Tag", "/api/tags/?picker=1", "color", "tag", shared_null_tenant=True),
    "vrf": RefModel("api.VRF", "/api/vrfs/?picker=1", "color", "VRF"),
    "vlangroup": RefModel("api.VLANGroup", "/api/vlan-groups/", "", "VLAN group"),
    "vlan": RefModel("api.VLAN", "/api/vlans/?picker=1", "", "VLAN"),
    "zone": RefModel("api.Zone", "/api/zones/?picker=1", "color", "zone"),
    "iprole": RefModel("api.IPRole", "/api/ip-roles/?picker=1", "color", "IP role"),
    "prefixrole": RefModel("api.PrefixRole", "/api/prefix-roles/?picker=1", "color",
                           "prefix role"),
    "virtualmachinegroup": RefModel("api.VirtualMachineGroup", "/api/vm-groups/", "",
                                    "VM group"),
    "device": RefModel("api.Device", "/api/devices/?picker=1", "", "device"),
    "application": RefModel("api.Application", "/api/applications/?picker=1", "", "application"),
    "applicationgroup": RefModel("api.ApplicationGroup", "/api/application-groups/?picker=1", "",
                                 "application group"),
}

_PROFILE_STATES = (
    ("ok", "In step"), ("missing", "Missing items"), ("edited", "Edited items"),
    ("pending", "Pending"),
)

#: Custom-field type → expression kind. Object references are matched on
#: presence only: their value is an id of some other catalog.
_CF_KINDS = {
    "text": "string", "textarea": "string", "url": "string", "integer": "number",
    "decimal": "number", "boolean": "bool", "date": "date", "select": "choice",
    "multiselect": "choice", "object": "ref",
}
_CF_KEY = re.compile(r"^[A-Za-z0-9_-]+$")
_PRESENCE = ("empty", "not_empty")




@CharField.register_lookup
class MaskLen(Transform):
    """``cidr__masklen``: the prefix length of a CIDR text column."""

    lookup_name = "masklen"
    template = "masklen((%(expressions)s)::inet)"
    output_field = IntegerField()


def model_for(object_type: str):
    from .engine import _models

    return _models()[object_type]


def ref_model(ref: str):
    from django.apps import apps

    return apps.get_model(REF_MODELS[ref].model)


def _s(key, label, path=None, **kw):
    return FieldDef(key=key, label=label, kind="string", path=path or key, **kw)


def _ref(key, label, ref, path=None):
    return FieldDef(key=key, label=label, kind="ref", path=path or key, ref=ref)


def _tags(model) -> FieldDef:
    def holders(values):
        from django.contrib.contenttypes.models import ContentType

        from core.models import TaggedItem

        qs = TaggedItem.objects.filter(content_type=ContentType.objects.get_for_model(model))
        if values is not None:
            qs = qs.filter(tag_id__in=values)
        return qs.values("object_id")

    return FieldDef(key="tags", label="Tags", kind="tags", ref="tag", holders=holders)


def _profiles(fk: str) -> list[FieldDef]:
    def assignments():
        from profiles.models import DeviceProfileAssignment

        return DeviceProfileAssignment.objects.filter(**{f"{fk}__isnull": False})

    def by_profile(values):
        qs = assignments()
        if values is not None:
            qs = qs.filter(profile_id__in=values)
        return qs.values(fk)

    def by_state(values):
        qs = assignments()
        if values is not None:
            qs = qs.filter(state__in=values)
        return qs.values(fk)

    return [
        FieldDef(key="profile", label="Device profile", kind="ref", ref="deviceprofile",
                 holders=by_profile),
        FieldDef(key="profile_state", label="Profile state", kind="choice",
                 choices=_PROFILE_STATES, holders=by_state),
    ]


def _number(key, label):
    return FieldDef(key=key, label=label, kind="number", path=key, text=False)


def _presence(key, label, path=None):
    return FieldDef(key=key, label=label, kind="ref", path=path or key, ops=_PRESENCE)


def _computed(key, label, rows):
    """A yes/no field worked out from related rows: ``rows()`` is a queryset
    of the rows it is true for."""
    return FieldDef(key=key, label=label, kind="bool", ops=("=", "!="), text=False,
                    holders=lambda _values: rows().values("pk"))


def _passive_devices():
    """Gear with no network presence of its own: a patch panel (by its role),
    a power strip or UPS (it has outlets), and anything without an interface
    - a shelf, a blanking panel, a cable manager."""
    from api.models import Device, Interface, PowerOutlet

    return Device.objects.filter(
        Q(role__is_patch_panel=True)
        | Exists(PowerOutlet.objects.filter(device=OuterRef("pk")))
        | ~Exists(Interface.objects.filter(device=OuterRef("pk")))
    )


def _stack_members():
    """Members of a stack other than its master: the stack is reached at the
    master's address. In a stack with no master named, all of them."""
    from django.db.models import F

    from api.models import Device

    return Device.objects.filter(virtual_chassis__isnull=False).exclude(
        virtual_chassis__master=F("pk")
    )


def _dual_supply():
    """Devices with two or more power supplies."""
    from django.db.models import Count

    from api.models import Device, PowerPort

    return Device.objects.filter(pk__in=PowerPort.objects.order_by().values("device")
                                 .annotate(n=Count("pk")).filter(n__gte=2).values("device"))


def _links():
    """Prefixes no host subnet fits in: a host route or a point-to-point link
    (/30 and longer in IPv4, /126 and longer in IPv6)."""
    from api.models import Prefix

    v6 = Q(cidr__contains=":")
    return Prefix.objects.filter(
        (~v6 & Q(cidr__masklen__gte=30)) | (v6 & Q(cidr__masklen__gte=126))
    )


def _prefix_gateway(_values=None):
    """Prefixes with a gateway: the prefix's own field, an address in it
    whose role is a gateway, or a first-hop redundancy group's virtual IP."""
    from api.models import FHRPGroup, IPAddress, Prefix

    return Prefix.objects.filter(
        Q(gateway__isnull=False)
        | Exists(IPAddress.objects.filter(prefix=OuterRef("pk"), role__is_gateway=True))
        | Exists(FHRPGroup.objects.filter(virtual_ip__prefix=OuterRef("pk")))
    ).values("pk")


def _prefix_addresses(_values=None):
    from api.models import IPAddress

    return IPAddress.objects.values("prefix")


def _prefix_address_roles(values):
    from api.models import IPAddress

    qs = IPAddress.objects.filter(role__isnull=False)
    if values is not None:
        qs = qs.filter(role_id__in=values)
    return qs.values("prefix")


_VLAN_SITES = (("same", "Same site"), ("other", "Another site"))


def _prefix_vlan_site(values):
    """Prefixes whose VLAN is at the same or at another site. A VLAN or a
    prefix without a site has neither."""
    from django.db.models import F

    from api.models import Prefix

    qs = Prefix.objects.filter(vlan__site__isnull=False, site__isnull=False)
    if values is not None and set(values) != {"same", "other"}:
        same = Q(vlan__site=F("site"))
        qs = qs.filter(same) if "same" in values else qs.exclude(same)
    return qs.values("pk")


_SOFTWARE_VERSION = _s("software_version", "Software version",
                       help="The version number alone, such as 10.0.19045. For the name of the "
                            "operating system use Platform name.")
#: One system is many platforms, a release each: "contains Windows 10" is all of them.
_PLATFORM_NAME = _s("platform_name", "Platform name", "platform__name",
                    help="The name of the operating system. Contains Windows 10 finds every "
                         "platform with that in its name. Long-term releases have LTSC in "
                         "it.")


def _installed(tenant, object_type: str) -> list[FieldDef]:
    """What a host has (:mod:`compliance.subjects`)."""
    from .subjects import fields

    return fields(tenant, object_type) if object_type in ("device", "virtualmachine") else []


def _static_fields(object_type: str) -> list[FieldDef]:
    """The type's own fields, custom fields aside."""
    model = model_for(object_type)
    status = _ref("status", "Status", "status")
    site = _ref("site", "Site", "site")
    region = _ref("region", "Region", "region", "site__region")
    tags = _tags(model)
    if object_type == "device":
        return [
            _s("name", "Name"), _s("description", "Description"),
            _SOFTWARE_VERSION,
            _s("serial_number", "Serial number"), _s("asset_tag", "Asset tag"),
            status, _ref("role", "Device role", "devicerole"),
            _ref("platform", "Platform", "platform"), _PLATFORM_NAME, site, region,
            _ref("location", "Location", "location"), _ref("rack", "Rack", "rack"),
            _ref("cluster", "Cluster", "cluster"),
            _ref("device_type", "Device type", "devicetype"),
            _ref("manufacturer", "Manufacturer", "manufacturer", "device_type__manufacturer"),
            _presence("primary_ip", "Primary IP"),
            _presence("oob_ip", "Out-of-band IP"),
            _computed("passive", "Passive gear", _passive_devices),
            _computed("stack_member", "Stack member", _stack_members),
            _computed("dual_supply", "Two power supplies", _dual_supply),
            FieldDef(key="warranty_end", label="Warranty end", kind="date",
                     path="warranty_end", text=False),
            FieldDef(key="expected_on", label="Expected on", kind="date",
                     path="expected_on", text=False),
            _s("order_ref", "Order reference"),
            tags, *_profiles("device"),
        ]
    if object_type == "virtualmachine":
        return [
            _s("name", "Name"), _s("description", "Description"),
            _SOFTWARE_VERSION,
            status, _ref("role", "Device role", "devicerole"),
            _ref("platform", "Platform", "platform"), _PLATFORM_NAME, site, region,
            _ref("cluster", "Cluster", "cluster"),
            _ref("vm_group", "VM group", "virtualmachinegroup", "group"),
            _ref("host", "Host device", "device", "device"),
            _number("vcpus", "vCPUs"), _number("memory_mb", "Memory (MB)"),
            _number("disk_gb", "Disk (GB)"),
            _presence("primary_ip", "Primary IP"),
            tags, *_profiles("virtual_machine"),
        ]
    if object_type == "prefix":
        return [
            _s("prefix", "Prefix", "cidr"), _s("description", "Description"), status,
            _ref("prefix_role", "Prefix role", "prefixrole", "role"),
            site, region, _ref("location", "Location", "location"),
            _ref("vrf", "VRF", "vrf"), _presence("vlan", "VLAN"),
            FieldDef(key="vlan_site", label="VLAN's site", kind="choice",
                     choices=_VLAN_SITES, holders=_prefix_vlan_site),
            FieldDef(key="gateway", label="Gateway", kind="ref", ops=_PRESENCE,
                     holders=_prefix_gateway),
            FieldDef(key="auto_gateway", label="Automatic gateway", kind="bool",
                     path="auto_gateway", text=False),
            FieldDef(key="prefix_length", label="Prefix length", kind="number",
                     path="cidr__masklen", text=False),
            _computed("point_to_point", "Point-to-point or host route", _links),
            FieldDef(key="addresses", label="IP addresses", kind="ref", ops=_PRESENCE,
                     holders=_prefix_addresses),
            FieldDef(key="address_roles", label="IP roles in it", kind="ref", ref="iprole",
                     holders=_prefix_address_roles),
            tags,
        ]
    if object_type == "ipaddress":
        return [
            _s("address", "Address", "ip_address", text=False),
            _s("dns_name", "DNS name"), _s("description", "Description"),
            _s("mac_address", "MAC address"), status,
            _ref("ip_role", "IP role", "iprole", "role"), site, region,
            _ref("vrf", "VRF", "vrf"),
            _presence("assigned_device", "Assigned device"),
            FieldDef(key="discovered", label="Discovered", kind="bool", path="discovered",
                     text=False),
            FieldDef(key="monitoring_excluded", label="Monitoring excluded", kind="bool",
                     path="monitoring_excluded", text=False),
            tags,
        ]
    if object_type == "vlan":
        return [
            _s("name", "Name"),
            FieldDef(key="vid", label="VLAN ID", kind="number", path="vlan_id", text=False),
            _s("description", "Description"), status, site, region,
            _ref("vlan_group", "VLAN group", "vlangroup", "group"),
            _ref("zone", "Zone", "zone"), _ref("vrf", "VRF", "vrf"), tags,
        ]
    if object_type == "vrf":
        return [_s("name", "Name"), _s("rd", "Route distinguisher"),
                _s("description", "Description"), tags]
    if object_type == "site":
        return [
            _s("name", "Name"), _s("description", "Description"),
            _ref("region", "Region", "region"), _s("time_zone", "Time zone"), tags,
        ]
    return []


def _cf_fields(tenant, object_type: str, cf_rows=None) -> list[FieldDef]:
    from customization.models import CustomField

    rows = cf_rows if cf_rows is not None else list(
        CustomField.objects.filter(tenant=tenant).only(
            "key", "label", "type", "applies_to", "choices"
        )
    )
    out = []
    for cf in rows:
        if object_type not in (cf.applies_to or []):
            continue
        if not _CF_KEY.match(cf.key or "") or "__" in cf.key:
            continue
        kind = _CF_KINDS.get(cf.type, "string")
        choices = tuple((str(c), str(c)) for c in (cf.choices or [])) if kind == "choice" else ()
        out.append(FieldDef(
            key=f"cf.{cf.key}", label=cf.label or cf.key, kind=kind,
            path=f"custom_fields__{cf.key}", json=True,
            json_list=cf.type == "multiselect", choices=choices,
            ops=_PRESENCE if cf.type == "object" else None,
            text=kind == "string",
        ))
    return out


class Registry:
    """The fields of each object type in one tenant, read once per use."""

    def __init__(self, tenant):
        self.tenant = tenant
        self._by_type: dict[str, dict[str, FieldDef]] = {}
        self._cf_rows = None
        self._platforms = Platforms(tenant)

    def _cfs(self):
        if self._cf_rows is None:
            from customization.models import CustomField

            self._cf_rows = list(
                CustomField.objects.filter(tenant=self.tenant).only(
                    "key", "label", "type", "applies_to", "choices"
                )
            ) if self.tenant is not None else []
        return self._cf_rows

    def of(self, object_type: str) -> dict[str, FieldDef]:
        if object_type not in self._by_type:
            fields = (
                _static_fields(object_type) + os_support(self._platforms, object_type)
                + _installed(self.tenant, object_type)
                + _cf_fields(self.tenant, object_type, self._cfs())
            )
            self._by_type[object_type] = {f.key: f for f in fields}
        return self._by_type[object_type]

    def field_on(self, object_type: str):
        own = self.of(object_type)
        return own.get

    def union(self, types: list[str]) -> dict[str, tuple[FieldDef, list[str]]]:
        """``key → (field, the chosen types that have it)``, in a stable order,
        plus the ``type`` pseudo-field."""
        out: dict[str, tuple[FieldDef, list[str]]] = {
            "type": (type_field(types), list(types)),
        }
        for t in types:
            for key, f in self.of(t).items():
                if key in out:
                    first, have = out[key]
                    if first.shape() == f.shape():
                        have.append(t)
                    continue
                out[key] = (f, [t])
        return out

    def field_for(self, types: list[str]):
        """The lookup ``core.expressions.validate`` takes for these types."""
        u = self.union(types)

        def get(key):
            hit = u.get(key)
            return hit[0] if hit else None

        return get


def type_field(types: list[str]) -> FieldDef:
    return FieldDef(
        key="type", label="Object type", kind="type",
        choices=tuple((t, OBJECT_TYPES[t]) for t in types if t in OBJECT_TYPES),
    )


def _has_payload(key: str, types: list[str]) -> dict:
    """What the form asks of a ``has`` field."""
    from . import interfaces
    from .subjects import SUBJECTS
    from .version_match import CMPS

    s = SUBJECTS[key]
    parts = []
    # A host has many interfaces: a number of them can be asked for, or every one.
    many = key == interfaces.FIELD
    for p in s.parts:
        if many and "virtualmachine" in types and p.key in interfaces.DEVICE_ONLY:
            continue
        part = {"key": p.key, "label": p.label, "kind": p.kind, "ref": None,
                "choices": [{"value": v, "label": label} for v, label in p.choices]}
        if p.kind == "version":
            part["choices"] = [{"value": v, "label": label} for v, label in CMPS.items()]
        if p.ref:
            r = REF_MODELS[p.ref]
            part["ref"] = {"model": p.ref, "api": r.api, "badge": r.badge, "noun": r.noun}
        parts.append(part)
    return {"op_labels": {"has": s.has, "has_none": s.has_none}, "parts": parts,
            "many": many}


def payload(registry: Registry, types: list[str]) -> list[dict]:
    """The fields endpoint's rows: names and shapes only, never data."""
    out = []
    for key, (f, have) in registry.union(types).items():
        row = {
            "key": key,
            "label": f.label,
            "kind": f.kind,
            "types": have,
            "ops": list(f.allowed_ops),
            "ref": None,
            "choices": [{"value": v, "label": label} for v, label in f.choices],
            "help": f.help,
        }
        if f.kind == "has":
            row |= _has_payload(key, types)
        if f.ref:
            r = REF_MODELS[f.ref]
            row["ref"] = {"model": f.ref, "api": r.api, "badge": r.badge, "noun": r.noun}
        out.append(row)
    return out


def refs_of(node: dict, field: FieldDef) -> list[tuple[str, str, str]]:
    """``(ref model, id, path under the leaf)`` of every catalog row a leaf names."""
    if node.get("kind") == "has":
        from .subjects import SUBJECTS

        return [(ref, v, "match") for ref, v in SUBJECTS[field.key].refs(node["match"])]
    if field.ref and node.get("cmp") in ("in", "not_in"):
        return [(field.ref, v, f"values.{i}") for i, v in enumerate(node.get("values") or ())]
    return []
