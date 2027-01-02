import ipaddress
import os
import re
import uuid
from decimal import Decimal

from django.contrib.contenttypes.fields import GenericForeignKey
from django.contrib.postgres.indexes import GinIndex, GistIndex, OpClass
from django.core.validators import MaxValueValidator, MinValueValidator
from django.db import models, transaction
from django.db.models.functions import Cast, Greatest, Least, Lower, Trim, Upper
from django.utils import timezone

from core import numbers
from core.batch_memo import remember
from core.models import (
    CustomFieldsMixin,
    TaggableMixin,
    Tenant,
    SettingsRow,
    TimestampedModel,
    validate_hex_color,
)
from core.reserved_ids import stamp

from .config_context import validate_context_object
from .dcim_choices import (
    AIRFLOW_CHOICES,
    ANTENNA_BAND_CHOICES,
    ANTENNA_POLARIZATION_CHOICES,
    ANTENNA_TYPE_CHOICES,
    AUX_PORT_TYPE_CHOICES,
    CABLE_TYPE_CHOICES,
    CONSOLE_PORT_TYPE_CHOICES,
    COOLING_CAPABILITY_CHOICES,
    COOLING_CONNECTOR_CHOICES,
    COOLING_DEFAULT,
    COOLING_FEED_TYPE_CHOICES,
    COOLING_FLUID_CHOICES,
    COOLING_METHOD_CHOICES,
    COOLING_SOURCE_TYPE_CHOICES,
    INTERFACE_TYPE_CHOICES,
    PLUGGABLE_INTERFACE_TYPES,
    POWER_OUTLET_TYPE_CHOICES,
    POWER_PORT_TYPE_CHOICES,
    RF_CONNECTOR_CHOICES,
    TRANSCEIVER_CONNECTOR_CHOICES,
    VIRTUAL_INTERFACE_TYPES,
)
from .fields import HostAddressField, split_host_mask
from .led_state import validate_model_leds
from .natural import natural
from .package_ids import validate_cpe, validate_purl
from .pve_vnet import validate_pve_vnet
from .rack_look import (
    BASE_CHOICES,
    DOOR_CHOICES,
    FRAME_CHOICES,
    HINGE_CHOICES,
    TOP_CHOICES,
    validate_rack_colour,
)
from .rack_pathways import FACE_CHOICES as PATHWAY_FACE_CHOICES
from .rack_pathways import KIND_CHOICES as PATHWAY_KIND_CHOICES
from .rack_pathways import SIDE_CHOICES as PATHWAY_SIDE_CHOICES
from .rack_pathways import SUBKIND_CHOICES as PATHWAY_SUBKIND_CHOICES
from .rack_pathways import SURFACE_CHOICES as PATHWAY_SURFACE_CHOICES
from .rack_pathways import LID_CHOICES as PATHWAY_LID_CHOICES
from .rack_pathways import WAY_OUT_CHOICES as PATHWAY_WAY_OUT_CHOICES
from .software_files import (
    checksum_type,
    clean_checksum,
    validate_checksum,
    validate_file_address,
    validate_notes_url,
)
from .software_versions import validate_version_pattern
from .spdx import validate_license_expression
from .speed import normalize_speed

# ─── Human-readable per-tenant object numbers (numid) ──────────────────────
#
# Every object keeps its UUID PK (load-bearing - FKs + tenant isolation depend
# on it). ``numid`` is a *separate*, human-facing sequential number assigned on
# create, namespaced per (tenant, object-type): tenant A's cable #30 and tenant
# B's cable #30 are different objects, and each tenant counts from 1. This is
# the NetBox-migration affordance - a cable physically tagged "27" can map to
# cable #27 - see issue #82.

#: How far below the lowest unit a side-mounted strip may start, in mm.
MOUNT_OFFSET_MIN_MM = -200


class NumIdSequence(models.Model):
    """Per-(tenant, model) monotonic counter backing ``NumIdMixin``.

    One row per (tenant, ``app.model``); ``next_value`` increments it under a
    row lock so concurrent creates never collide. This is the allocator that
    makes numid unique within a tenant without a UUID-style global space.
    """

    tenant = models.ForeignKey(
        Tenant, on_delete=models.CASCADE, related_name="numid_sequences"
    )
    model_label = models.CharField(max_length=100)
    last_value = models.PositiveIntegerField(default=0)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["tenant", "model_label"], name="uniq_numidseq_tenant_model"
            )
        ]

    def __str__(self) -> str:
        return f"{self.model_label} @ {self.tenant_id}: {self.last_value}"

    @classmethod
    def next_value(cls, tenant_id, model_label: str) -> int:
        """Allocate and return the next numid for ``(tenant_id, model_label)``.
        A trial, or a run that took its numbers beforehand, answers from
        memory (:mod:`core.numbers`)."""
        first = numbers.ask(tenant_id, model_label)
        return cls.take(tenant_id, model_label, 1) if first is None else first

    @classmethod
    def take(cls, tenant_id, model_label: str, n: int) -> int:
        """The first of ``n`` numbers in a row, from the counter itself."""
        with transaction.atomic(savepoint=False):
            # Lock the counter row for the read-modify-write. The first number
            # of a type has none yet: make it (get_or_create swallows the race
            # on a concurrent first create), then lock it.
            rows = cls.objects.select_for_update().filter(
                tenant_id=tenant_id, model_label=model_label)
            row = rows.first()
            if row is None:
                cls.objects.get_or_create(tenant_id=tenant_id, model_label=model_label)
                row = rows.get()
            first = (row.last_value or 0) + 1
            row.last_value = first + n - 1
            row.save(update_fields=["last_value"])
            return first


class NumIdMixin(models.Model):
    """Adds a per-tenant ``numid`` to a tenant-scoped model.

    The field is nullable: it's assigned on first save once a tenant is set, and
    pre-existing rows are backfilled by ``manage.py assign_numids``. Uniqueness
    per (tenant, object-type) is guaranteed by ``NumIdSequence`` (the allocator),
    not a DB constraint - so this mixin contributes only a field and inherits
    cleanly even when the concrete model defines its own ``Meta``.

    Bulk paths that bypass ``save()`` (``bulk_create``) leave numid null until
    the next ``assign_numids`` run - intentional, to keep bulk inserts cheap.
    """

    numid = models.PositiveIntegerField(
        null=True, blank=True, editable=False, db_index=True,
        help_text="Per-tenant human-readable number (see NumIdSequence).",
    )

    class Meta:
        abstract = True

    def save(self, *args, **kwargs):
        if self.numid is None and getattr(self, "tenant_id", None) is not None:
            self.numid = NumIdSequence.next_value(self.tenant_id, self._meta.label_lower)
            # A caller that scoped the write with update_fields (e.g.
            # ip.save(update_fields=["role"])) on a still-null row would otherwise
            # burn the sequence value without persisting numid - leaving it NULL
            # and advancing the counter on every such edit. Persist it too.
            update_fields = kwargs.get("update_fields")
            if update_fields is not None:
                kwargs["update_fields"] = {*update_fields, "numid"}
        super().save(*args, **kwargs)


# Largest network whose individual hosts we'll enumerate (next-available list,
# "show available" rows, ICMP discovery sweep). Family-agnostic: a /116 v6
# (4096 addrs) is enumerable, a /64 is not. Single source so the cap can't
# drift between the API, the frontend gate, and the discovery worker.
ENUMERABLE_HOST_CAP = 4096


def is_enumerable(net, cap: int = ENUMERABLE_HOST_CAP) -> bool:
    """Whether ``net`` (an ``ipaddress`` network) is small enough to enumerate
    host-by-host. ``None`` → False."""
    return net is not None and net.num_addresses <= cap


# Assignable host addresses of a network - one rule for utilisation, next
# available, discovery and the subnet details card, so they can't disagree
# (#382). It is exactly what ``net.hosts()`` yields:
#
# * IPv4 /30 and shorter: the network and broadcast addresses are not hosts.
# * IPv4 /31 (RFC 3021, point-to-point) and /32: every address is a host.
# * IPv6 /126 and shorter: IPv6 has no broadcast; only the Subnet-Router
#   anycast address (the all-zero host, RFC 4291 2.6.1) is not a host, so a
#   /126 has three hosts, ::1 to ::3.
# * IPv6 /127 (RFC 6164, point-to-point) and /128: every address is a host.


def non_host_addresses(net) -> set:
    """The addresses of ``net`` that are not assignable hosts (see above)."""
    if net is None:
        return set()
    if net.version == 4:
        if net.prefixlen <= 30:
            return {net.network_address, net.broadcast_address}
        return set()
    if net.prefixlen <= 126:
        return {net.network_address}
    return set()


def usable_host_count(net) -> int:
    """How many addresses ``net.hosts()`` yields, without walking them."""
    if net is None:
        return 0
    return net.num_addresses - len(non_host_addresses(net))


def usable_host_bounds(net):
    """``(first, last)`` assignable host of ``net``, or ``None``."""
    if net is None or usable_host_count(net) == 0:
        return None
    skip = non_host_addresses(net)
    first = net.network_address
    last = net.broadcast_address
    if first in skip:
        first += 1
    if last in skip:
        last -= 1
    return first, last


def normalise_ip_term(term: str) -> str:
    """A search term that is an IP address, in the stored (compressed,
    lower-case) form; any other term unchanged. ``2001:0db8::1`` and the
    fully expanded form both find ``2001:db8::1`` (#382)."""
    raw = (term or "").strip()
    try:
        return ipaddress.ip_address(raw).compressed
    except ValueError:
        return term


def merge_spans(spans) -> list[tuple[int, int]]:
    """Sorted, non-overlapping ``(start, end)`` integer spans: overlapping
    or adjacent spans are joined, so an address is never counted twice."""
    out: list[list[int]] = []
    for s, e in sorted(spans):
        if out and s <= out[-1][1] + 1:
            out[-1][1] = max(out[-1][1], e)
        else:
            out.append([s, e])
    return [(s, e) for s, e in out]


# ─── VRF (Virtual Routing and Forwarding) ─────────────────────────────────


class RouteTarget(NumIdMixin, TimestampedModel, CustomFieldsMixin, TaggableMixin):
    """A BGP MPLS-VPN route target (RT) - used to control which VRFs import
    and export each other's prefixes.

    Names look like ``65000:100`` (ASN:value) and are tenant-unique. VRFs
    refer to them via the ``import_targets`` and ``export_targets`` M2Ms; a
    typical VPN has one RT exported by each VRF in the topology, with each
    importing the others'.
    """

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    tenant = models.ForeignKey(
        Tenant, on_delete=models.CASCADE, related_name="route_targets"
    )
    name = models.CharField(
        max_length=21,
        help_text="ASN:value, e.g. 65000:100 or 192.0.2.1:42.",
    )
    description = models.TextField(blank=True)
    owning_site = models.ForeignKey(
        "Site", on_delete=models.SET_NULL, null=True, blank=True,
        related_name="+",
        help_text="Set = local to that site (enhanced site separation); "
        "empty = global to the tenant.",
    )

    class Meta:
        ordering = ["name"]
        constraints = [
            models.UniqueConstraint(
                fields=["tenant", "name"], name="uniq_rt_tenant_name"
            )
        ]

    def __str__(self) -> str:
        return self.name


class VRF(NumIdMixin, TimestampedModel, CustomFieldsMixin, TaggableMixin):
    """A routing context inside a tenant.

    Two prefixes with identical CIDR in different VRFs are valid and distinct
    - that's the whole point of L3VPN-style separation. The conventional
    "Global" VRF is modelled as ``vrf=NULL`` on Prefix/IPAddress so we don't
    need a special seeded row.
    """

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    tenant = models.ForeignKey(
        Tenant, on_delete=models.CASCADE, related_name="vrfs"
    )
    name = models.CharField(max_length=100)
    rd = models.CharField(
        max_length=21, blank=True, default="", help_text="Route Distinguisher, e.g. 65001:100"
    )
    description = models.TextField(blank=True)
    enforce_unique = models.BooleanField(
        default=True,
        help_text="Reject overlapping child prefixes within this VRF.",
    )
    color = models.CharField(
        max_length=7, blank=True, default="",
        help_text="Optional 7-char hex used as the section header accent.",
    )
    import_targets = models.ManyToManyField(
        RouteTarget,
        related_name="importing_vrfs",
        blank=True,
        help_text=("Route targets this VRF accepts routes from. "
                   "In a hub-and-spoke VPN the hub imports each spoke's RT."),
    )
    export_targets = models.ManyToManyField(
        RouteTarget,
        related_name="exporting_vrfs",
        blank=True,
        help_text=("Route targets this VRF tags its own routes with. "
                   "Other VRFs importing this RT will receive those routes."),
    )
    owning_site = models.ForeignKey(
        "Site", on_delete=models.SET_NULL, null=True, blank=True,
        related_name="+",
        help_text="Set = local to that site (enhanced site separation); "
        "empty = global to the tenant.",
    )

    class Meta:
        ordering = ["name"]
        unique_together = ("tenant", "name")

    def __str__(self) -> str:
        return self.name


# ─── Sites / device types / VLANs ─────────────────────────────────────────


class Site(NumIdMixin, TimestampedModel, CustomFieldsMixin, TaggableMixin):
    """Data center, branch office, or other physical location."""

    GATEWAY_POLICY_CHOICES = [
        ("first", "First usable address"),
        ("last", "Last usable address"),
        ("none", "No automatic gateway"),
    ]

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    tenant = models.ForeignKey(
        Tenant, on_delete=models.CASCADE, related_name="sites"
    )
    name = models.CharField(max_length=255)
    # Short name ("KBH") that generated names (blueprints, labels) use in
    # place of the full name. Unique per tenant when set.
    code = models.CharField(
        max_length=32, blank=True, default="", db_default="",
        help_text="Short name the site is known by (e.g. KBH).",
    )
    region = models.ForeignKey(
        "Region", on_delete=models.SET_NULL, null=True, blank=True,
        related_name="sites",
        help_text="Structured geographic/organisational region this site sits in.",
    )
    # Free-text address line (legacy). The structured within-site hierarchy is
    # the separate Location model.
    location = models.CharField(max_length=255, blank=True)
    # IANA tz name (e.g. "Europe/Copenhagen"); blank = unset. Free text on
    # purpose - no fixed choice list to maintain - validated against the
    # standard zoneinfo set at the serializer. Lets an operator read the local
    # time difference between sites, the way NetBox surfaces it.
    time_zone = models.CharField(max_length=63, blank=True, default="")
    # Where the site sits on the world map (the Site map page). Set by
    # dragging/placing the marker there, or typed into the site form.
    latitude = models.DecimalField(
        max_digits=9, decimal_places=6, null=True, blank=True,
        help_text="GPS latitude (decimal degrees).",
    )
    longitude = models.DecimalField(
        max_digits=9, decimal_places=6, null=True, blank=True,
        help_text="GPS longitude (decimal degrees).",
    )
    # Marker appearance on the site map. Blank = theme default.
    color = models.CharField(max_length=7, blank=True, default="")
    icon = models.CharField(
        max_length=48,
        blank=True,
        default="",
        help_text="Lucide icon name (e.g. building-2, factory, warehouse).",
    )
    description = models.TextField(blank=True)
    gateway_policy = models.CharField(
        max_length=8,
        choices=GATEWAY_POLICY_CHOICES,
        default="first",
        help_text=(
            "When a new prefix is created at this site, automatically register "
            "an IP with role=gateway at the first or last usable address."
        ),
    )
    default_prefix = models.ForeignKey(
        "Prefix",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="default_for_sites",
        help_text=(
            "The prefix new addresses at this site come from by default - so "
            "staff working at one site don't have to hunt for the right subnet. "
            "A hint, not a constraint: the picker still offers every prefix."
        ),
    )
    vrfs = models.ManyToManyField(
        VRF,
        blank=True,
        related_name="sites",
        help_text="Which VRFs operate at this site. Documentation only - not enforced.",
    )

    class Meta:
        unique_together = ("tenant", "name")
        ordering = ["name"]
        constraints = [
            models.UniqueConstraint(
                fields=["tenant", "code"],
                condition=~models.Q(code=""),
                name="uniq_site_tenant_code",
            ),
        ]

    def __str__(self) -> str:
        return self.name

    @property
    def short_name(self) -> str:
        """The name generated names use: the short name, else the name."""
        return self.code or self.name


class Manufacturer(NumIdMixin, TimestampedModel, TaggableMixin):
    """Maker of a device (Dell, Cisco, Juniper, …)."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    tenant = models.ForeignKey(
        Tenant, on_delete=models.CASCADE, related_name="manufacturers"
    )
    name = models.CharField(max_length=128)
    slug = models.SlugField(max_length=128)
    url = models.URLField(blank=True, default="")
    description = models.TextField(blank=True)
    owning_site = models.ForeignKey(
        "Site", on_delete=models.SET_NULL, null=True, blank=True,
        related_name="+",
        help_text="Set = local to that site (enhanced site separation); "
        "empty = global to the tenant.",
    )

    class Meta:
        ordering = ["name"]
        constraints = [
            models.UniqueConstraint(fields=["tenant", "slug"],
                                    name="uniq_mfr_tenant_slug"),
        ]

    def __str__(self) -> str:
        return self.name


class LifecycleMixin(models.Model):
    """Vendor lifecycle window for a catalog item (hardware type, OS
    platform). All dates are user-entered - nothing ships pre-filled - and
    everything renders from them: the lifetime progress bar runs
    ``release_date`` → ``end_of_support``, and ``lifecycle_state`` is the
    most severe passed milestone."""

    release_date = models.DateField(
        null=True, blank=True,
        help_text="GA / first-ship date - the start of the lifetime bar.",
    )
    end_of_sale = models.DateField(
        null=True, blank=True,
        help_text="Vendor stops selling it (EoS).",
    )
    end_of_security_updates = models.DateField(
        null=True, blank=True,
        help_text="Last security / vulnerability fixes.",
    )
    end_of_support = models.DateField(
        null=True, blank=True,
        help_text="End of life - vendor support and maintenance ends.",
    )
    lifecycle_url = models.URLField(
        blank=True, default="",
        help_text="Vendor end-of-life notice.",
    )

    class Meta:
        abstract = True

    @property
    def lifecycle_state(self) -> str:
        """'' (no dates) · supported · eos · security_ended · eol -
        the most severe milestone that has passed wins."""
        today = timezone.localdate()
        if self.end_of_support and self.end_of_support <= today:
            return "eol"
        if (self.end_of_security_updates
                and self.end_of_security_updates <= today):
            return "security_ended"
        if self.end_of_sale and self.end_of_sale <= today:
            return "eos"
        if any((self.release_date, self.end_of_sale,
                self.end_of_security_updates, self.end_of_support)):
            return "supported"
        return ""


#: How the topology Diagram sizes a device's photo: as wide as a 19-inch
#: device (half that for a half-width type), or at the photo's own size - the
#: size its layout saved for every surface (Use this size everywhere), else its
#: upload size. Blank inherits: the device, then its type, then its role;
#: nothing set is rack width.
TOPOLOGY_PHOTO_SIZE_CHOICES = [("rack", "Rack width"), ("own", "Own size")]


def device_model_path(instance, filename):
    """``device-models/<random>.glb``: a 3D model never sits in a public
    media folder (api.media_views serves nothing from here) and a replaced
    model never reuses the old one's URL."""
    return f"device-models/{uuid.uuid4().hex}.glb"


#: How the 3D room sizes an uploaded model: fitted to the hardware's size
#: (the type's width, height and depth where known, else the rack box), or at
#: its own size in metres.
MODEL_3D_FIT_CHOICES = [("auto", "Fit to size"), ("native", "Own size")]
#: The model's up axis: glTF is Y-up, many CAD exports are Z-up.
MODEL_3D_UP_CHOICES = [("y", "Y up"), ("z", "Z up")]
#: Which way the model's front faces once it stands upright.
MODEL_3D_FRONT_CHOICES = [("+z", "+Z"), ("-z", "-Z"), ("+x", "+X"), ("-x", "-X")]


class Model3DMixin(models.Model):
    """An optional uploaded 3D model (binary glTF) and how to place it. On a
    device type it draws every device of the type in the 3D room; on a
    device it overrides the type's."""

    model_3d = models.FileField(
        upload_to=device_model_path, blank=True, null=True, max_length=255,
        help_text="3D model (binary glTF, .glb) drawn in the 3D room.",
    )
    model_3d_fit = models.CharField(
        max_length=8, choices=MODEL_3D_FIT_CHOICES, default="auto", db_default="auto",
        help_text="Fit the model to the hardware's size, or use its own size in metres.",
    )
    model_3d_up = models.CharField(
        max_length=2, choices=MODEL_3D_UP_CHOICES, default="y", db_default="y",
        help_text="The model's up axis.",
    )
    model_3d_front = models.CharField(
        max_length=2, choices=MODEL_3D_FRONT_CHOICES, default="+z", db_default="+z",
        help_text="The axis the model's front faces.",
    )
    # Ports mapped onto the model (api.model_ports): {bounds, ports: [{kind,
    # name, p, n}]}, positions 0..1 in the upright bounding box. On a device
    # null inherits its type's mapping while it draws the type's model.
    model_ports = models.JSONField(
        null=True, blank=True, default=None,
        help_text="Port positions on the 3D model, normalised to its upright "
        "bounding box. Null = none mapped (a device inherits its type's).",
    )
    # A low-detail copy of the model for long distances (api.model_3d). Only
    # drawn alongside the full model it was made for.
    model_3d_far = models.FileField(
        upload_to=device_model_path, blank=True, null=True, max_length=255,
        help_text="Far-distance 3D model (binary glTF, .glb), optional.",
    )
    # The named nodes found in the model (api.model_anchors): module bays,
    # their empty covers, ports and LEDs, with node indices and positions.
    # Filled by scanning the uploaded file; null = not scanned / no model.
    model_anchors = models.JSONField(
        null=True, blank=True, default=None, editable=False,
        help_text="Named anchors found in the 3D model (bays, covers, ports, LEDs).",
    )
    # LED id (or glob, ``port:*``) -> {source[, bays][, only]}, from a model
    # pack's ``model3d: leds:`` block (api.led_state.validate_bindings).
    model_leds = models.JSONField(
        null=True, blank=True, default=None, editable=False,
        validators=[validate_model_leds],
        help_text="Status light bindings for the 3D model's LEDs.",
    )

    class Meta:
        abstract = True


class DeviceType(NumIdMixin, TimestampedModel, CustomFieldsMixin, TaggableMixin,
                 LifecycleMixin, Model3DMixin):
    """User-defined device type / template (e.g. ``Dell R650``, ``Cisco C9300``).

    DeviceType is the *template* - manufacturer + model + part number + slot
    counts. Concrete ``Device`` instances inherit from this template.
    """

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    tenant = models.ForeignKey(
        Tenant, on_delete=models.CASCADE, related_name="device_types"
    )
    name = models.CharField(max_length=255)
    manufacturer = models.ForeignKey(
        Manufacturer,
        on_delete=models.PROTECT,
        related_name="device_types",
        null=True, blank=True,
    )
    model = models.CharField(max_length=255, blank=True,
                             help_text="Vendor part / model identifier.")
    part_number = models.CharField(max_length=128, blank=True)
    platform = models.ForeignKey(
        "Platform", on_delete=models.SET_NULL, null=True, blank=True,
        related_name="device_types",
        help_text="Default OS platform for devices of this type. A device "
        "without its own platform inherits it (its effective platform).",
    )
    u_height = models.PositiveSmallIntegerField(
        default=1,
        help_text="Height in rack units. 0 for non-rack devices.",
    )
    RACK_WIDTH_CHOICES = [("full", "Full width"), ("half", "Half width")]
    rack_width = models.CharField(
        max_length=4, choices=RACK_WIDTH_CHOICES, default="full",
        help_text=("Horizontal footprint in the rack. Half-width gear (e.g. a "
                   "half-U ToR switch like the Mellanox SN2010) mounts two "
                   "side-by-side in the same U."),
    )
    # Opt-in: draw a 3D model generated from the templates when the type has
    # no uploaded model (api.model_generated). Off by default - not every
    # device is something to draw.
    model_3d_generate = models.BooleanField(
        "generate 3D model", default=False,
        db_default=models.Value(False),
        help_text="Draw a 3D model built from the type's ports and bays while it has none.",
    )
    topology_photo_size = models.CharField(
        max_length=4, choices=TOPOLOGY_PHOTO_SIZE_CHOICES, blank=True,
        default="", db_default="",
        help_text="How wide the topology Diagram draws photos of this type. "
                  "Blank inherits.",
    )
    icon = models.CharField(
        max_length=48, blank=True, default="", db_default="",
        help_text="Lucide icon name (e.g. router, server, cctv) for devices of "
                  "this type on maps and floor plans. Blank uses the role's.",
    )
    front_image = models.ImageField(
        upload_to="device-type-images/", blank=True, null=True,
        help_text="Front rack-face image, rendered in rack elevations.",
    )
    rear_image = models.ImageField(
        upload_to="device-type-images/", blank=True, null=True,
        help_text="Rear rack-face image, rendered in rack elevations.",
    )
    faceplate = models.JSONField(
        null=True, blank=True, default=None,
        help_text=("Saved front-panel layout (v1 doc: groups of port slots "
                   "referencing component-template names). Null = automatic "
                   "layout computed from the device's interfaces."),
    )
    image_ports = models.JSONField(
        null=True, blank=True, default=None,
        help_text=("Port markers anchored on the front/rear photo: "
                   "{front:[{kind,name,x,y,w,h}], rear:[...]} with x/y/w/h "
                   "normalized 0..1 (center-anchored). Rendered over the image "
                   "in 2D and on the device face in 3D. Null = none placed."),
    )
    # Generated from the 3D model (api.model_studio): a three-quarter view,
    # the LEDs projected onto the faces like image_ports, the modules the
    # generated images show, and which images came from which model state.
    iso_image = models.ImageField(
        upload_to="device-type-images/", blank=True, null=True,
        help_text="Three-quarter view of the hardware, rendered from its 3D model.",
    )
    image_leds = models.JSONField(
        null=True, blank=True, default=None, editable=False,
        help_text=("Status lights on the front/rear images, like image_ports: "
                   "{front:[{kind:'led',name,bay,source,x,y,w,h}], rear:[...]}. "
                   "Generated from the 3D model's led: nodes."),
    )
    model_reference = models.JSONField(
        null=True, blank=True, default=None,
        help_text=("Modules the generated images show: {module bay name: "
                   "module type id}. Bays left out show their cover."),
    )
    images_generated = models.JSONField(
        null=True, blank=True, default=None, editable=False,
        help_text=("Which of front/rear/iso/image_ports/image_leds were "
                   "generated, each keyed to the model state it came from."),
    )
    pack_import = models.JSONField(
        null=True, blank=True, default=None, editable=False,
        help_text=("What the last model-pack import set: {pack: {name, version}, "
                   "reference: {bay: module type id}, images: {model_sha256, "
                   "model_version, frame_mm, modules: {bay: part number}, stale, note}}."),
    )
    # What the last model-pack import said (api.model_pack_update): its
    # templates by name, lifecycle, links and meta block. A field that still
    # equals it is the pack's to update; one that differs was edited here.
    pack_state = models.JSONField(
        null=True, blank=True, default=None, editable=False,
        help_text="The last model-pack import's templates, lifecycle, links and meta.",
    )
    is_full_depth = models.BooleanField(
        default=True,
        help_text=("Occupies both the front and rear rack faces. Full-depth "
                   "devices show hatched on the opposite face in elevations."),
    )
    airflow = models.CharField(
        max_length=50, choices=AIRFLOW_CHOICES, blank=True, default="",
        help_text="Default cooling airflow direction for this hardware.",
    )
    # How the hardware is cooled, and the heat it gives off where that is
    # not its allocated draw (#434). A device without its own method takes
    # this one; nothing set anywhere is air.
    cooling_method = models.CharField(
        max_length=16, choices=COOLING_METHOD_CHOICES, blank=True,
        default="", db_default="",
        help_text="How this hardware is cooled. Blank reads as air.",
    )
    heat_output_w = models.PositiveIntegerField(
        null=True, blank=True,
        help_text="Heat this hardware gives off, in watts, where that is not "
        "its allocated draw. Blank counts its draw.",
    )
    WEIGHT_UNIT_CHOICES = [
        ("kg", "kg"), ("g", "g"), ("lb", "lb"), ("oz", "oz"),
    ]
    SUBDEVICE_ROLE_CHOICES = [("parent", "Parent"), ("child", "Child")]
    subdevice_role = models.CharField(
        max_length=8, choices=SUBDEVICE_ROLE_CHOICES, blank=True, default="",
        help_text="Parent = chassis with device bays; child = installs into "
        "a parent's bay (blade / FEX). Blank for ordinary hardware.",
    )
    exclude_from_utilization = models.BooleanField(
        default=False,
        help_text="Don't count devices of this type toward rack space "
        "utilisation (blanking panels, cable management).",
    )
    weight = models.DecimalField(
        max_digits=8, decimal_places=2, null=True, blank=True,
        help_text="Chassis weight (see weight_unit).",
    )
    weight_unit = models.CharField(
        max_length=8, choices=WEIGHT_UNIT_CHOICES, blank=True, default="",
    )
    # The body's true size in tenths of a millimetre: what DIN-rail gear is
    # placed by in a cabinet (#277), and what drawings scale it by.
    width_mm = models.DecimalField(
        "width (mm)", max_digits=6, decimal_places=1, null=True, blank=True,
        validators=[MinValueValidator(1), MaxValueValidator(5000)],
    )
    height_mm = models.DecimalField(
        "height (mm)", max_digits=6, decimal_places=1, null=True, blank=True,
        validators=[MinValueValidator(1), MaxValueValidator(5000)],
    )
    depth_mm = models.DecimalField(
        "depth (mm)", max_digits=6, decimal_places=1, null=True, blank=True,
        validators=[MinValueValidator(1), MaxValueValidator(5000)],
    )
    din_profiles = models.JSONField(
        "DIN rail profiles", default=list, db_default=models.Value([], models.JSONField()),
        blank=True,
        help_text="The rail profiles the type mounts on (ts35, ts15, g32, s7-1500, "
        "s7-300); "
        "empty = not DIN-rail mounted.",
    )
    din_rail_mm = models.DecimalField(
        "rail position (mm)", max_digits=6, decimal_places=1, null=True, blank=True,
        validators=[MinValueValidator(0), MaxValueValidator(5000)],
        help_text="The rail's centreline below the body's top edge; empty = the middle.",
    )
    # What a PLC module brings (#570): {di, dq, ai, aq, voltage}, drawn on
    # a station's schematic as "16 DI 24 V DC". Null takes a pack's
    # meta.io (pack_state), else shows nothing.
    io = models.JSONField(
        "I/O", null=True, blank=True, default=None,
        help_text="Channels of a PLC module: digital and analog inputs and "
                  "outputs, and their voltage.",
    )
    # A UPS or a battery cabinet, and what its maker says about it (api.ups).
    ups = models.JSONField(
        "UPS", null=True, blank=True, default=None,
        help_text="A UPS's rating, battery and runtime table, or a battery "
                  "cabinet's battery.",
    )
    # How it sits on a rack's rails (api.rack_mount, the export spec §8):
    # {ears, ears_loose, positions: {front|mid|rear: mm}, default, rails}. Null = not
    # recorded: ears in front, flush with the faceplate.
    rack_mount = models.JSONField(
        null=True, blank=True, default=None,
        help_text="Rack ears and where they fit: the faceplate's distance in "
        "front of the ear plane per position, in mm.",
    )
    # A camera's lenses (api.cameras): {lenses: [{name, fov_h, fov_v}]}.
    # Null: not a camera, or not recorded.
    camera = models.JSONField(
        null=True, blank=True, default=None,
        help_text="A camera's lenses and their field of view across and "
        "up/down, in degrees.",
    )
    description = models.TextField(blank=True)
    owning_site = models.ForeignKey(
        "Site", on_delete=models.SET_NULL, null=True, blank=True,
        related_name="+",
        help_text="Set = local to that site (enhanced site separation); "
        "empty = global to the tenant.",
    )
    # A site's local copy of a global type (api.type_copies): the type it was
    # copied from, and that type as it was then (fields and templates), so
    # the copy's page can tell what it changed from what its origin changed.
    copied_from = models.ForeignKey(
        "self", on_delete=models.SET_NULL, null=True, blank=True,
        related_name="local_copies", editable=False,
        help_text="The global type this local copy was made from.",
    )
    copy_base = models.JSONField(
        null=True, blank=True, default=None, editable=False,
        help_text="The origin's fields and templates when the copy was made.",
    )
    copied_at = models.DateTimeField(null=True, blank=True, editable=False)

    class Meta:
        unique_together = ("tenant", "name")
        ordering = ["name"]

    def __str__(self) -> str:
        return self.name


# ─── Device-type component templates ─────────────────────────────────────────
#
# A DeviceType owns a set of component *templates* - the ports the hardware
# ships with. Creating a Device of that type materialises every template into
# a concrete component (Interface, ConsolePort, …) on the device, so a
# "C9300-48P" stamps out its 48 interfaces + console + 2 PSU inlets each time.
# Matches the community devicetype-library's *template semantics,
# so imported device types carry their components over. Templates hold no
# per-device state - they're part of the type definition, and per the
# zero-pre-filled-data rule none ship by default.

class _ComponentTemplate(TimestampedModel):
    """Shared shape for per-device-type component templates. Tenant scope is
    inherited via device_type."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    name = models.CharField(max_length=64)
    description = models.CharField(max_length=255, blank=True, default="")

    class Meta:
        abstract = True

    def __str__(self) -> str:
        return f"{self.device_type.name}:{self.name}"

    def save(self, *args, **kwargs):
        # Photo markers and faceplate slots reference templates by NAME, so a
        # rename must follow into them or the placed port silently orphans.
        old = None
        if self.pk:
            old = (
                type(self)._default_manager.filter(pk=self.pk)
                .values_list("name", flat=True)
                .first()
            )
        super().save(*args, **kwargs)
        kind = _TEMPLATE_MARKER_KIND.get(type(self).__name__)
        if kind and old and old != self.name and self.device_type_id:
            rename_marker_refs(self.device_type, kind, old, self.name)


class InterfaceTemplate(_ComponentTemplate):
    device_type = models.ForeignKey(
        DeviceType, on_delete=models.CASCADE, related_name="interface_templates"
    )
    type = models.CharField(
        max_length=64, blank=True, default="", choices=INTERFACE_TYPE_CHOICES,
        help_text="Physical/logical media type, e.g. 10gbase-x-sfpp.",
    )
    enabled = models.BooleanField(default=True)
    poe_mode = models.CharField(max_length=8, blank=True, default="")
    poe_type = models.CharField(max_length=32, blank=True, default="")
    mgmt_only = models.BooleanField(
        default=False, help_text="A dedicated management interface."
    )
    combo_group = models.CharField(
        max_length=64, blank=True, default="",
        help_text="Combo/shared port group - materialised onto each device so "
                  "its alternate connectors stay mutually exclusive.",
    )
    stack_port = models.BooleanField(
        default=False, db_default=False,
        help_text="A data port the switch stacks over - copied to each device.",
    )

    class Meta:
        unique_together = ("device_type", "name")
        ordering = [natural("name")]


class ConsolePortTemplate(_ComponentTemplate):
    device_type = models.ForeignKey(
        DeviceType, on_delete=models.CASCADE,
        related_name="console_port_templates",
    )
    type = models.CharField(
        max_length=32, blank=True, default="", choices=CONSOLE_PORT_TYPE_CHOICES
    )

    class Meta:
        unique_together = ("device_type", "name")
        ordering = [natural("name")]


class ConsoleServerPortTemplate(_ComponentTemplate):
    device_type = models.ForeignKey(
        DeviceType, on_delete=models.CASCADE,
        related_name="console_server_port_templates",
    )
    type = models.CharField(
        max_length=32, blank=True, default="", choices=CONSOLE_PORT_TYPE_CHOICES
    )

    class Meta:
        unique_together = ("device_type", "name")
        ordering = [natural("name")]


class AuxPortTemplate(_ComponentTemplate):
    """Template for an aux port - USB / video / card slot / grounding, the
    connectors no other component type models."""

    device_type = models.ForeignKey(
        DeviceType, on_delete=models.CASCADE,
        related_name="aux_port_templates",
    )
    type = models.CharField(
        max_length=32, blank=True, default="", choices=AUX_PORT_TYPE_CHOICES
    )

    class Meta:
        unique_together = ("device_type", "name")
        ordering = [natural("name")]


def validate_antenna_bands(value):
    """The band list holds validated slugs only - a future coverage
    calculator must never meet free text here (#111)."""
    from django.core.exceptions import ValidationError

    valid = {slug for slug, _ in ANTENNA_BAND_CHOICES}
    if not isinstance(value, list):
        raise ValidationError("Bands are a list of band slugs.")
    bad = [b for b in value if not isinstance(b, str) or b not in valid]
    if bad:
        raise ValidationError(
            f"Unknown band(s): {', '.join(map(str, bad))}. "
            f"Valid: {', '.join(sorted(valid))}."
        )


class AntennaTemplate(_ComponentTemplate):
    """Template for an antenna (#111), so the device library can seed an AP's
    integrated elements onto every device built from the type."""

    device_type = models.ForeignKey(
        DeviceType, on_delete=models.CASCADE,
        related_name="antenna_templates",
    )
    antenna_type = models.CharField(
        max_length=16, blank=True, default="", choices=ANTENNA_TYPE_CHOICES
    )
    gain_dbi = models.DecimalField(
        max_digits=5, decimal_places=2, null=True, blank=True
    )
    bands = models.JSONField(
        default=list, blank=True, validators=[validate_antenna_bands]
    )
    polarization = models.CharField(
        max_length=16, blank=True, default="",
        choices=ANTENNA_POLARIZATION_CHOICES,
    )
    connector = models.CharField(
        max_length=16, blank=True, default="", choices=RF_CONNECTOR_CHOICES
    )
    direct_mount = models.BooleanField(default=False)

    class Meta:
        unique_together = ("device_type", "name")
        ordering = [natural("name")]


class PowerPortTemplate(_ComponentTemplate):
    device_type = models.ForeignKey(
        DeviceType, on_delete=models.CASCADE,
        related_name="power_port_templates",
    )
    type = models.CharField(
        max_length=32, blank=True, default="", choices=POWER_PORT_TYPE_CHOICES
    )
    maximum_draw = models.PositiveIntegerField(
        null=True, blank=True, help_text="Maximum draw, watts."
    )
    allocated_draw = models.PositiveIntegerField(
        null=True, blank=True, help_text="Allocated draw, watts."
    )

    class Meta:
        unique_together = ("device_type", "name")
        ordering = [natural("name")]


class PowerOutletTemplate(_ComponentTemplate):
    FEED_LEG_CHOICES = [("A", "A"), ("B", "B"), ("C", "C")]

    device_type = models.ForeignKey(
        DeviceType, on_delete=models.CASCADE,
        related_name="power_outlet_templates",
    )
    type = models.CharField(
        max_length=32, blank=True, default="", choices=POWER_OUTLET_TYPE_CHOICES
    )
    power_port_template = models.ForeignKey(
        PowerPortTemplate, on_delete=models.SET_NULL, null=True, blank=True,
        related_name="outlet_templates",
        help_text="The inlet on this type that feeds the outlet (same type).",
    )
    feed_leg = models.CharField(
        max_length=1, choices=FEED_LEG_CHOICES, blank=True, default="",
        help_text="Which phase leg feeds this outlet, on three-phase gear.",
    )

    class Meta:
        unique_together = ("device_type", "name")
        ordering = [natural("name")]

class _CoolingTemplateFields(_ComponentTemplate):
    """What a cooling intake or outflow template carries (#434): the hose's
    connector, its bore and the flow it is rated for."""

    connector = models.CharField(
        max_length=16, blank=True, default="", db_default="",
        choices=COOLING_CONNECTOR_CHOICES,
    )
    diameter_mm = models.PositiveSmallIntegerField(null=True, blank=True)
    max_flow_lpm = models.DecimalField(
        max_digits=6, decimal_places=1, null=True, blank=True,
        validators=[MinValueValidator(0)], help_text="Litres per minute.",
    )
    description = models.CharField(max_length=255, blank=True, default="", db_default="")

    class Meta:
        abstract = True


class CoolingIntakeTemplate(_CoolingTemplateFields):
    """Where coolant enters hardware of this type (#434)."""

    device_type = models.ForeignKey(
        DeviceType, on_delete=models.CASCADE,
        related_name="cooling_intake_templates",
    )

    class Meta:
        unique_together = ("device_type", "name")
        ordering = [natural("name")]


class CoolingOutflowTemplate(_CoolingTemplateFields):
    """Where coolant leaves hardware of this type (#434) - a CDU's
    secondary ports. ``intake_template`` names the intake that feeds it."""

    device_type = models.ForeignKey(
        DeviceType, on_delete=models.CASCADE,
        related_name="cooling_outflow_templates",
    )
    intake_template = models.ForeignKey(
        CoolingIntakeTemplate, on_delete=models.SET_NULL, null=True, blank=True,
        related_name="outflow_templates",
        help_text="The intake on this type that feeds the outflow (same type).",
    )

    class Meta:
        unique_together = ("device_type", "name")
        ordering = [natural("name")]


class RearPortTemplate(_ComponentTemplate):
    device_type = models.ForeignKey(
        DeviceType, on_delete=models.CASCADE,
        related_name="rear_port_templates",
    )
    type = models.CharField(max_length=64, blank=True, default="")
    positions = models.PositiveSmallIntegerField(
        default=1, help_text="Number of strands / front-port positions."
    )
    is_splitter = models.BooleanField(
        default=False,
        help_text="Optical splitter: every front port fans out from "
        "position 1 and carries the same signal (PON). Requires positions=1.",
    )

    class Meta:
        unique_together = ("device_type", "name")
        ordering = [natural("name")]


class FrontPortTemplate(_ComponentTemplate):
    device_type = models.ForeignKey(
        DeviceType, on_delete=models.CASCADE,
        related_name="front_port_templates",
    )
    type = models.CharField(max_length=64, blank=True, default="")
    rear_port_template = models.ForeignKey(
        RearPortTemplate, on_delete=models.CASCADE,
        related_name="front_port_templates",
    )
    rear_port_position = models.PositiveSmallIntegerField(default=1)
    positions = models.PositiveSmallIntegerField(
        default=1, help_text="Fibre strands the connector carries."
    )

    class Meta:
        unique_together = ("device_type", "name")
        ordering = [natural("name")]
        # A connector spans a range of positions; overlap isn't a DB constraint.


class ModuleBayTemplate(_ComponentTemplate):
    """A slot the hardware ships with (e.g. a C9300's "Network Module") that
    accepts a pluggable :class:`ModuleType`. ``position`` is the value the
    installed module's ``{module}`` port-name token resolves to."""

    device_type = models.ForeignKey(
        DeviceType, on_delete=models.CASCADE,
        related_name="module_bay_templates",
    )
    label = models.CharField(
        max_length=64, blank=True, default="", db_default="",
        help_text="What the hardware prints on the bay (a drive slot's number).",
    )
    position = models.CharField(
        max_length=32, blank=True, default="",
        help_text="Value {module} resolves to in installed port names (e.g. 1).",
    )
    group = models.CharField(
        max_length=64, blank=True, default="", db_default="",
        help_text="Bays that only count together, such as one battery string.",
    )
    default_module_type = models.ForeignKey(
        "ModuleType", on_delete=models.SET_NULL, null=True, blank=True,
        related_name="default_in_bay_templates",
        help_text="Pre-install a module of this type when the bay is stamped "
        "onto a new device, and into an empty matching bay on sync-from-type. "
        "Fully replaceable afterwards - this only decides what's pre-seated.",
    )
    # Part numbers of the module types known to fit the bay (a pack's
    # ``module-bays: - modules: [...]``). The install picker offers the
    # tenant's module types with these part numbers first; a device's bay
    # reads them through its type's template (api.module_suggestions).
    suggested_modules = models.JSONField(
        default=list, blank=True, db_default=models.Value([], models.JSONField()),
        help_text="Part numbers of the module types that fit this bay.",
    )

    class Meta:
        unique_together = ("device_type", "name")
        ordering = [natural("name")]


class DeviceBayTemplate(_ComponentTemplate):
    """A slot in a parent chassis that holds a whole child Device (blade
    server, FEX) - unlike a module bay, whose occupant is not an independent
    device."""

    device_type = models.ForeignKey(
        DeviceType, on_delete=models.CASCADE,
        related_name="device_bay_templates",
    )

    class Meta:
        unique_together = ("device_type", "name")
        ordering = [natural("name")]


# Hardware kind of an inventory item/template - what the part IS. "other"
# keeps pre-existing rows meaningful; new kinds may be added here (kept as
# hardcoded protocol constants, like connector types).
INVENTORY_ITEM_KINDS = [
    ("other", "Other"),
    ("disk", "Disk"),
    ("cpu", "CPU"),
    ("ram", "RAM"),
    ("psu", "PSU"),
    ("fan", "Fan"),
    ("gpu", "GPU"),
    ("controller", "Controller"),
    ("transceiver", "Transceiver"),
    # A module (line card, PSU sled, fan tray) taken out of its bay and kept
    # in inventory; ``module_type`` remembers what it is (api.stock).
    ("module", "Module"),
]

# Storage media/protocol for kind=disk ("" for non-disks).
INVENTORY_MEDIA_TYPES = [
    ("", "-"),
    ("nvme", "NVMe"),
    ("ssd", "SSD (SATA/SAS)"),
    ("hdd", "HDD"),
    ("tape", "Tape"),
]


class InventoryItemTemplate(_ComponentTemplate):
    """A physical part the hardware ships with that isn't a connectable
    component - PSU, fan tray, CPU, disk bay, factory-fitted transceiver."""

    device_type = models.ForeignKey(
        DeviceType, on_delete=models.CASCADE,
        related_name="inventory_item_templates",
    )
    manufacturer = models.ForeignKey(
        Manufacturer, on_delete=models.SET_NULL, null=True, blank=True,
        related_name="inventory_item_templates",
    )
    part_id = models.CharField(max_length=128, blank=True, default="")
    kind = models.CharField(
        max_length=16, choices=INVENTORY_ITEM_KINDS, default="other"
    )
    media = models.CharField(
        max_length=16, choices=INVENTORY_MEDIA_TYPES, blank=True, default=""
    )
    capacity_bytes = models.PositiveBigIntegerField(
        null=True, blank=True,
        help_text="Capacity in BYTES (unit-agnostic: KB floppies to PB "
                  "arrays; the UI converts).",
    )
    speed = models.CharField(
        max_length=64, blank=True, default="",
        help_text='Free-form: "7.2K RPM", "PCIe 4.0 x4", "3200 MT/s".',
    )

    class Meta:
        unique_together = ("device_type", "name")
        ordering = [natural("name")]


# ─── Module types (pluggable line cards / network modules) ───────────────────

class ModuleType(NumIdMixin, TimestampedModel, CustomFieldsMixin, TaggableMixin,
                 Model3DMixin):
    """A pluggable hardware model - line card, uplink module, PSU sled. Like a
    DeviceType but installed *into* a device's module bay rather than a rack.
    Carries its own interface and power port templates whose names may use
    ``{module}``."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    tenant = models.ForeignKey(
        Tenant, on_delete=models.CASCADE, related_name="module_types"
    )
    manufacturer = models.ForeignKey(
        Manufacturer, on_delete=models.SET_NULL, null=True, blank=True,
        related_name="module_types",
    )
    name = models.CharField(max_length=255)
    part_number = models.CharField(max_length=128, blank=True, default="")
    description = models.TextField(blank=True)
    faceplate = models.JSONField(
        null=True, blank=True,
        help_text="Saved faceplate layout for this module (FaceplateDoc v1); "
        "null → automatic layout. Composed into the host device's render at "
        "the bay it's installed in.",
    )
    # How the module is cooled (#434): its host device's rack must take it
    # (#469, api.cooling.module_placement_error).
    cooling_method = models.CharField(
        max_length=16, choices=COOLING_METHOD_CHOICES, blank=True,
        default="", db_default="",
        help_text="How this module is cooled.",
    )
    # Beside its own bay it covers the next ones of the series (api.bay_cover).
    bay_width = models.PositiveSmallIntegerField(
        default=1, db_default=1, validators=[MinValueValidator(1), MaxValueValidator(16)],
        help_text="How many bays the module fills, counting its own.",
    )
    # A power or battery module of a UPS (api.ups).
    ups = models.JSONField(
        "UPS", null=True, blank=True, default=None,
        help_text="A UPS power module's rating, or a battery module's energy "
                  "and life.",
    )
    # As DeviceType.pack_state (api.model_pack_update).
    pack_state = models.JSONField(
        null=True, blank=True, default=None, editable=False,
        help_text="The last model-pack import's templates and meta.",
    )
    # Local or global under enhanced site separation, as on DeviceType (#559).
    owning_site = models.ForeignKey(
        "Site", on_delete=models.SET_NULL, null=True, blank=True,
        related_name="+",
        help_text="Set = local to that site (enhanced site separation); "
        "empty = global to the tenant.",
    )
    # A site's local copy of a global type (api.type_copies): the type it was
    # copied from, and that type as it was then (fields and templates), so
    # the copy's page can tell what it changed from what its origin changed.
    copied_from = models.ForeignKey(
        "self", on_delete=models.SET_NULL, null=True, blank=True,
        related_name="local_copies", editable=False,
        help_text="The global type this local copy was made from.",
    )
    copy_base = models.JSONField(
        null=True, blank=True, default=None, editable=False,
        help_text="The origin's fields and templates when the copy was made.",
    )
    copied_at = models.DateTimeField(null=True, blank=True, editable=False)

    class Meta:
        unique_together = ("tenant", "name")
        ordering = ["name"]

    def __str__(self) -> str:
        return self.name


class ModuleInterfaceTemplate(_ComponentTemplate):
    """Interface a module type contributes to its host device when installed.
    Names may carry ``{module}`` (→ the bay's position) and ``{position}``
    (→ the device's stack member)."""

    module_type = models.ForeignKey(
        ModuleType, on_delete=models.CASCADE,
        related_name="interface_templates",
    )
    type = models.CharField(
        max_length=64, blank=True, default="", choices=INTERFACE_TYPE_CHOICES,
        help_text="Media type slug, e.g. 10gbase-x-sfpp.",
    )
    enabled = models.BooleanField(default=True)
    poe_mode = models.CharField(max_length=8, blank=True, default="")
    poe_type = models.CharField(max_length=32, blank=True, default="")
    mgmt_only = models.BooleanField(default=False)

    class Meta:
        unique_together = ("module_type", "name")
        ordering = [natural("name")]

    def __str__(self) -> str:
        return f"{self.module_type.name}:{self.name}"


class ModulePowerPortTemplate(_ComponentTemplate):
    """Power inlet a module type (a PSU) contributes to its host device when
    installed, so the device's power can be cabled through it. Names may
    carry ``{module}`` and ``{position}`` as interface templates do."""

    module_type = models.ForeignKey(
        ModuleType, on_delete=models.CASCADE,
        related_name="power_port_templates",
    )
    type = models.CharField(
        max_length=32, blank=True, default="", choices=POWER_PORT_TYPE_CHOICES
    )
    maximum_draw = models.PositiveIntegerField(
        null=True, blank=True, help_text="Maximum draw, watts."
    )
    allocated_draw = models.PositiveIntegerField(
        null=True, blank=True, help_text="Allocated draw, watts."
    )

    class Meta:
        unique_together = ("module_type", "name")
        ordering = [natural("name")]

    def __str__(self) -> str:
        return f"{self.module_type.name}:{self.name}"


class ModuleRearPortTemplate(_ComponentTemplate):
    """Rear port a module type contributes to its host device when
    installed - a patch-panel insert's trunk side (a cassette's MPO, an LC
    insert's rear row, a keystone's back). Names may carry ``{module}`` and
    ``{position}`` as interface templates do (#544)."""

    module_type = models.ForeignKey(
        ModuleType, on_delete=models.CASCADE,
        related_name="rear_port_templates",
    )
    type = models.CharField(max_length=64, blank=True, default="")
    positions = models.PositiveSmallIntegerField(
        default=1, help_text="Number of strands / front-port positions."
    )
    is_splitter = models.BooleanField(
        default=False,
        help_text="Optical splitter: every front port fans out from "
        "position 1 and carries the same signal (PON). Requires positions=1.",
    )

    class Meta:
        unique_together = ("module_type", "name")
        ordering = [natural("name")]

    def __str__(self) -> str:
        return f"{self.module_type.name}:{self.name}"


class ModuleFrontPortTemplate(_ComponentTemplate):
    """Front port a module type contributes to its host device when
    installed, mapped onto one of the SAME module type's rear ports - so the
    installed front port lands on the rear port its own module stamped
    (#544)."""

    module_type = models.ForeignKey(
        ModuleType, on_delete=models.CASCADE,
        related_name="front_port_templates",
    )
    type = models.CharField(max_length=64, blank=True, default="")
    rear_port_template = models.ForeignKey(
        ModuleRearPortTemplate, on_delete=models.CASCADE,
        related_name="front_port_templates",
    )
    rear_port_position = models.PositiveSmallIntegerField(default=1)
    positions = models.PositiveSmallIntegerField(
        default=1, help_text="Fibre strands the connector carries."
    )

    class Meta:
        unique_together = ("module_type", "name")
        ordering = [natural("name")]

    def __str__(self) -> str:
        return f"{self.module_type.name}:{self.name}"


# ─── Position-aware component names ─────────────────────────────────────────
#
# Template names may carry a ``{position}`` token that resolves to the
# device's stack member number (``Device.vc_position``) when components are
# stamped - so a "Catalyst 9300-24P" template named
# ``GigabitEthernet{position}/0/1`` materialises as ``…1/0/1`` on member 1 and
# ``…2/0/1`` on member 2. Standalone devices resolve the token to 1; vendors
# that count from 0 (Juniper ``ge-0/0/0``) write ``{position:0}`` to set the
# standalone default. The token can sit anywhere in the name, so any vendor
# prefix style works: ``ge-{position}/0/0``, ``{position}/1/1``, ….

POSITION_TOKEN_RE = re.compile(r"\{position(?::(\d+))?\}")


def render_component_name(name: str, position: int | None) -> str:
    """Resolve ``{position}`` / ``{position:N}`` in a template name. Uses the
    device's stack position when it has one, else the token's standalone
    default (``N``, or 1)."""

    def _sub(m: re.Match) -> str:
        default = int(m.group(1)) if m.group(1) is not None else 1
        return str(position if position is not None else default)

    return POSITION_TOKEN_RE.sub(_sub, name)


# ``{module}`` resolves to the module BAY's position when a module's
# interfaces are stamped onto the host device (``Te1/{module}/1`` in bay
# position "1" → ``Te1/1/1``). No standalone default: an unresolved token is
# left literal so the gap is visible rather than silently renamed.
MODULE_TOKEN_RE = re.compile(r"\{module\}")


def render_module_name(name: str, module_position: str) -> str:
    if not module_position:
        return name
    return MODULE_TOKEN_RE.sub(module_position, name)


def member_token(names) -> str | None:
    """The stack-member token ``names`` lead with - ``{position}`` or
    ``{position:N}`` as the name's first number (``Gi{position}/0/1``), the
    most common one when they differ - or None when none does."""
    from collections import Counter

    from .anchor_names import LEADING_POSITION_RE

    seen: Counter = Counter()
    for n in names:
        m = LEADING_POSITION_RE.match(n)
        if m is not None:
            seen["{position}" if m.group(2) is None else f"{{position:{m.group(2)}}}"] += 1
    return seen.most_common(1)[0][0] if seen else None


def positionize_member(name: str, token: str) -> str:
    """``name`` with its leading member number written as ``token`` when
    that is the token ``positionize`` gives it (``TenGigabitEthernet1/1/1``
    → ``TenGigabitEthernet{position}/1/1``); else ``name`` as it is - a
    ``Gi0/0`` management port under ``{position}`` stays."""
    from .devicetype_import import positionize

    new = positionize(name)
    return new if new != name and member_token([new]) == token else name


def device_member_token(device) -> str | None:
    """The stack-member token of ``device``'s type (its interface
    templates'), cached on the instance; None when the type names no
    member number."""
    cache = device.__dict__
    if "_member_token" not in cache:
        cache["_member_token"] = member_token(
            InterfaceTemplate.objects.filter(
                device_type_id=device.device_type_id, name__contains="{position"
            ).values_list("name", flat=True)
        ) if device.device_type_id else None
    return cache["_member_token"]


def prime_member_tokens(devices) -> None:
    """:func:`device_member_token` for many devices in one query."""
    devices = [d for d in devices if "_member_token" not in d.__dict__]
    names: dict = {}
    for dt_id, name in InterfaceTemplate.objects.filter(
        device_type_id__in={d.device_type_id for d in devices if d.device_type_id},
        name__contains="{position",
    ).values_list("device_type_id", "name") if devices else ():
        names.setdefault(dt_id, []).append(name)
    for d in devices:
        d.__dict__["_member_token"] = member_token(names.get(d.device_type_id, ()))


def render_module_component(name: str, bay_position: str, vc_position,
                            token: str | None = None) -> str:
    """A module template's name as it lands on its device: ``{module}`` →
    the bay's position; then, in a device whose type is a stack member
    (``token``, :func:`device_member_token`), the leading member number the
    device library writes as ``1`` becomes ``token`` - a module type is
    authored for member 1 like everything else - and ``{position}`` → the
    device's member number. Member 2's ``TenGigabitEthernet1/{module}/1``
    in bay "1" is ``TenGigabitEthernet2/1/1``; its ``StackPort{module}``
    in bay "1/1" is ``StackPort2/1``."""
    name = render_module_name(name, bay_position)
    if token and "{position" not in name:
        name = positionize_member(name, token)
    return render_component_name(name, vc_position)


def sync_positional_interface_names(device, old_position, new_position) -> int:
    """Rename this device's interfaces after a stack-membership change.

    For every interface template of the device's type that carries a
    ``{position}`` token, the template is rendered at the *old* effective
    position to find the interface, then renamed to the *new* rendering -
    so joining, moving within, or leaving a stack keeps port names truthful
    (``2/0/24`` really is member 2). Name clashes are skipped, never
    clobbered. Returns how many interfaces were renamed."""

    dt = device.device_type
    if dt is None or old_position == new_position:
        return 0
    token = device_member_token(device)
    rows: dict = {Interface: [], PowerPort: []}
    rows.update({k.model: [] for k in _module_kinds() if k.model not in rows})
    for model, rel in ((Interface, "interface_templates"), (PowerPort, "power_port_templates")):
        for t in getattr(dt, rel).all():
            if POSITION_TOKEN_RE.search(t.name):
                rows[model].append((None, render_component_name(t.name, old_position),
                                    render_component_name(t.name, new_position)))
    # Installed modules' ports follow their device's member number too.
    for module in device.modules.select_related("module_bay", "module_type"):
        pos = module.module_bay.position
        for kind in _module_kinds():
            for t in getattr(module.module_type, kind.templates).all():
                rows[kind.model].append((
                    module.pk,
                    render_module_component(t.name, pos, old_position, token),
                    render_module_component(t.name, pos, new_position, token)))
    from django.db import transaction as _tx

    with _tx.atomic():
        done = {model: rename_components(device, model, r)[0] for model, r in rows.items()}
    return done[Interface]


def rename_components(device, model, rows) -> tuple[int, list[str]]:
    """Rename ``device``'s ``model`` components per ``rows`` - ``(owner,
    old name, new name)``, ``owner`` None for the device's own component
    (no module) or the module id that owns it. Per-row ``save()`` (change
    log, search, stack cables). Never clobbers: a new name another
    component holds is skipped. Returns ``(renamed, [skipped old names])``."""
    comps = {c.name: c for c in model.objects.filter(device=device)}
    pending: dict = {}
    for owner, old, new in rows:
        c = comps.get(old)
        if old == new or c is None or c.module_id != owner or c.pk in pending:
            continue
        pending[c.pk] = (c, new)
    held = set(comps)
    keyed = any(f.name == "marker_key" for f in model._meta.concrete_fields)
    done = 0
    while pending:
        # A rename frees the name it leaves for the next pass.
        ready = [pk for pk, (_c, new) in pending.items() if new not in held]
        if not ready:
            break
        for pk in ready:
            c, new = pending.pop(pk)
            fields = ["name", "updated_at"]
            if keyed and c.marker_key == c.name:
                # The frozen marker identity was the stamped name: it follows.
                c.marker_key = new
                fields.append("marker_key")
            held.discard(c.name)
            held.add(new)
            c.name = new
            c.save(update_fields=fields)
            done += 1
    return done, sorted(c.name for c, _new in pending.values())


class _LazyNames:
    """The names a device's components of one kind have, read on first use."""

    def __init__(self, manager):
        self.manager = manager
        self.names = None

    def __contains__(self, name) -> bool:
        if self.names is None:
            self.names = set(self.manager.values_list("name", flat=True))
        return name in self.names


@transaction.atomic
def materialize_device_components(device) -> dict[str, int]:
    """Stamp a device's components out of its device type's templates -
    called when a Device is created with a device_type. Skips any name the
    device already has (idempotent, and safe for imports that pre-create
    ports). Returns {component_kind: created_count} for reporting.

    Ordering matters: rear ports before front ports, power ports before
    outlets - the latter FK the former."""

    dt = device.device_type
    if dt is None:
        return {}
    created: dict[str, int] = {}

    def _names(manager):
        # Read when first asked: a type without templates of a kind asks not.
        return _LazyNames(manager)

    def templates(name, *related) -> list:
        # Many devices of one type in a row share one read of its templates.
        manager = getattr(dt, name)
        return remember(
            ("type templates", name, dt.pk), [manager.model],
            lambda: list(manager.select_related(*related) if related else manager.all()))

    pos = device.vc_position

    have = _names(device.interfaces)
    # bulk_create skips Interface.save(), so the virtual-type rule is
    # applied here (and in install_module) by hand.
    made = [
        Interface(device=device, name=n, marker_key=n, type=t.type,
                  virtual=t.type in VIRTUAL_INTERFACE_TYPES,
                  enabled=t.enabled,
                  mgmt_only=t.mgmt_only, combo_group=t.combo_group,
                  stack_port=t.stack_port,
                  poe_mode=t.poe_mode, poe_type=t.poe_type,
                  description=t.description)
        for t in templates("interface_templates")
        if (n := render_component_name(t.name, pos)) not in have
    ]
    Interface.objects.bulk_create(stamp(made))
    created["interfaces"] = len(made)

    have = _names(device.console_ports)
    made = [
        ConsolePort(device=device, name=n, type=t.type,
                    description=t.description)
        for t in templates("console_port_templates")
        if (n := render_component_name(t.name, pos)) not in have
    ]
    ConsolePort.objects.bulk_create(stamp(made))
    created["console_ports"] = len(made)

    have = _names(device.console_server_ports)
    made = [
        ConsoleServerPort(device=device, name=n, type=t.type,
                          description=t.description)
        for t in templates("console_server_port_templates")
        if (n := render_component_name(t.name, pos)) not in have
    ]
    ConsoleServerPort.objects.bulk_create(stamp(made))
    created["console_server_ports"] = len(made)

    have = _names(device.power_ports)
    made = [
        PowerPort(device=device, name=n, type=t.type,
                  maximum_draw=t.maximum_draw, allocated_draw=t.allocated_draw,
                  description=t.description)
        for t in templates("power_port_templates")
        if (n := render_component_name(t.name, pos)) not in have
    ]
    PowerPort.objects.bulk_create(stamp(made))
    created["power_ports"] = len(made)

    # Outlets after ports: resolve each outlet's feeding inlet by name.
    ports_by_name = {p.name: p for p in device.power_ports.all()} if templates(
        "power_outlet_templates", "power_port_template") else {}
    have = _names(device.power_outlets)
    made = [
        PowerOutlet(
            device=device, name=n, type=t.type, feed_leg=t.feed_leg,
            power_port=(
                ports_by_name.get(
                    render_component_name(t.power_port_template.name, pos)
                )
                if t.power_port_template_id else None
            ),
            description=t.description,
        )
        for t in templates("power_outlet_templates", "power_port_template")
        if (n := render_component_name(t.name, pos)) not in have
    ]
    PowerOutlet.objects.bulk_create(stamp(made))
    created["power_outlets"] = len(made)

    # Cooling intakes before outflows: an outflow names its intake by name.
    have = _names(device.cooling_intakes)
    made = [
        CoolingIntake(
            device=device, name=n, connector=t.connector,
            diameter_mm=t.diameter_mm, max_flow_lpm=t.max_flow_lpm,
            description=t.description,
        )
        for t in templates("cooling_intake_templates")
        if (n := render_component_name(t.name, pos)) not in have
    ]
    CoolingIntake.objects.bulk_create(stamp(made))
    created["cooling_intakes"] = len(made)

    intakes_by_name = {i.name: i for i in device.cooling_intakes.all()} if templates(
        "cooling_outflow_templates", "intake_template") else {}
    have = _names(device.cooling_outflows)
    made = [
        CoolingOutflow(
            device=device, name=n, connector=t.connector,
            diameter_mm=t.diameter_mm, max_flow_lpm=t.max_flow_lpm,
            intake=(
                intakes_by_name.get(render_component_name(t.intake_template.name, pos))
                if t.intake_template_id else None
            ),
            description=t.description,
        )
        for t in templates("cooling_outflow_templates", "intake_template")
        if (n := render_component_name(t.name, pos)) not in have
    ]
    CoolingOutflow.objects.bulk_create(stamp(made))
    created["cooling_outflows"] = len(made)

    # Rear ports before front ports (front ports map onto rear positions).
    have = _names(device.rear_ports)
    made = [
        RearPort(device=device, name=n, marker_key=n, type=t.type,
                 positions=t.positions,
                 is_splitter=t.is_splitter, description=t.description)
        for t in templates("rear_port_templates")
        if (n := render_component_name(t.name, pos)) not in have
    ]
    RearPort.objects.bulk_create(stamp(made))
    created["rear_ports"] = len(made)

    rears_by_name = {r.name: r for r in device.rear_ports.all()} if templates(
        "front_port_templates", "rear_port_template") else {}
    have = _names(device.front_ports)
    made = [
        FrontPort(
            device=device, name=n, marker_key=n, type=t.type,
            rear_port=rears_by_name[
                render_component_name(t.rear_port_template.name, pos)
            ],
            rear_port_position=t.rear_port_position,
            positions=t.positions,
            description=t.description,
        )
        for t in templates("front_port_templates", "rear_port_template")
        if (n := render_component_name(t.name, pos)) not in have
        and render_component_name(t.rear_port_template.name, pos) in rears_by_name
    ]
    FrontPort.objects.bulk_create(stamp(made))
    created["front_ports"] = len(made)

    have = _names(device.aux_ports)
    made = [
        AuxPort(device=device, name=n, type=t.type, description=t.description)
        for t in templates("aux_port_templates")
        if (n := render_component_name(t.name, pos)) not in have
    ]
    AuxPort.objects.bulk_create(stamp(made))
    created["aux_ports"] = len(made)

    have = _names(device.antennas)
    made = [
        Antenna(
            device=device, name=n, antenna_type=t.antenna_type,
            gain_dbi=t.gain_dbi, bands=list(t.bands or []),
            polarization=t.polarization, connector=t.connector,
            direct_mount=t.direct_mount, description=t.description,
        )
        for t in templates("antenna_templates")
        if (n := render_component_name(t.name, pos)) not in have
    ]
    Antenna.objects.bulk_create(stamp(made))
    created["antennas"] = len(made)

    have = _names(device.inventory_items)
    made = [
        InventoryItem(
            device=device, name=n, manufacturer=t.manufacturer,
            part_id=t.part_id, description=t.description,
            kind=t.kind, media=t.media, capacity_bytes=t.capacity_bytes,
            speed=t.speed,
        )
        for t in templates("inventory_item_templates", "manufacturer")
        if (n := render_component_name(t.name, pos)) not in have
    ]
    InventoryItem.objects.bulk_create(stamp(made))
    created["inventory_items"] = len(made)

    have = _names(device.device_bays)
    made = [
        DeviceBay(device=device, name=n, description=t.description)
        for t in templates("device_bay_templates")
        if (n := render_component_name(t.name, pos)) not in have
    ]
    DeviceBay.objects.bulk_create(stamp(made))
    created["device_bays"] = len(made)

    have = _names(device.module_bays)
    made = [
        ModuleBay(device=device, name=n, label=t.label, position=t.position, group=t.group,
                  description=t.description)
        for t in templates("module_bay_templates")
        if (n := render_component_name(t.name, pos)) not in have
    ]
    ModuleBay.objects.bulk_create(stamp(made))
    created["module_bays"] = len(made)

    # Seat each bay template's default module into a matching *empty* bay - the
    # ones just stamped, and any pre-existing empty ones (so sync-from-type fills
    # them on existing devices too). Idempotent: occupied bays are left alone.
    seated = (_seat_default_modules(device, pos)
              if templates("module_bay_templates") else 0)
    if seated:
        created["modules"] = seated

    # Services aren't positional - plain name, carries protocol/ports/monitored.
    have = _names(device.services)
    made = [
        Service(tenant=device.tenant, device=device, name=t.name,
                protocol=t.protocol, ports=list(t.ports or []),
                protocol_ports=dict(t.protocol_ports or {}),
                monitored=t.monitor, description=t.description)
        for t in templates("service_templates")
        if t.name not in have
    ]
    # bulk_create skips save(), so mirror the legacy pair here - a template
    # that speaks several protocols must materialise as one service, not lose
    # every block but the first.
    for svc in made:
        svc._mirror_protocol_ports()
    Service.objects.bulk_create(stamp(made))
    created["services"] = len(made)
    # Wire up any monitored ones. No-ops on a fresh device with no IP yet; the
    # checks activate when a primary IP appears (DeviceViewSet.perform_update).
    if made:
        from monitoring.service_checks import sync_service_checks

        for svc in made:
            if svc.monitored:
                sync_service_checks(svc)

    _ports_changed(device)
    return created


def _ports_changed(device, *more_ids) -> None:
    """Components were stamped out in bulk (no save signals): the device's
    stored port counts follow (#535), and so do the auto cables of the
    stack it is in (api.stack_cables) - a stack kit's ports arrive here.
    One reconcile per stack when the transaction commits."""
    from .port_stats import touch
    from .stack_cables import schedule

    touch(device.tenant_id, [device.pk, *more_ids])
    if device.virtual_chassis_id is not None:
        schedule(vc_id=device.virtual_chassis_id)


#: Marker/slot kind → the device relation it references, for the sync-from-type
#: diff. Front ports are deliberately absent: a marker cannot express the
#: rear-port mapping a FrontPort requires, so a front-port marker with no
#: template stays a ghost on the render rather than a half-made component.
# Which marker kind each template model's names appear under - the rename
# hook on _ComponentTemplate.save uses this to follow renames into the
# type's photo markers and faceplate slots.
_TEMPLATE_MARKER_KIND = {
    "InterfaceTemplate": "interface",
    "FrontPortTemplate": "front-port",
    "ConsolePortTemplate": "console-port",
    "ConsoleServerPortTemplate": "console-server-port",
    "PowerPortTemplate": "power-port",
    "PowerOutletTemplate": "power-outlet",
    "RearPortTemplate": "rear-port",
    "AuxPortTemplate": "aux-port",
    "AntennaTemplate": "antenna",
    "InventoryItemTemplate": "inventory-item",
    "ModuleBayTemplate": "module-bay",
}


def rename_marker_refs(device_type, kind: str, old: str, new: str) -> bool:
    """Follow a component-template rename into the type's photo markers
    (``image_ports``) and custom faceplate slots - both reference components
    by (kind, name), so a rename otherwise orphans the placed port. Returns
    True when anything was rewritten."""
    return rename_marker_refs_many(device_type, kind, {old: new})


def rename_marker_refs_many(device_type, kind: str, renames: dict,
                            *, marker_keys: bool = True) -> bool:
    """:func:`rename_marker_refs` for several renames ``{old: new}`` with
    one save of the type. ``marker_keys`` False leaves the devices' frozen
    marker identities to the caller."""
    fields = []
    ip = device_type.image_ports
    ip_changed = False
    if isinstance(ip, dict):
        for side in ("front", "rear"):
            for marker in ip.get(side) or []:
                if (
                    isinstance(marker, dict)
                    and marker.get("kind", "interface") == kind
                    and marker.get("name") in renames
                ):
                    marker["name"] = renames[marker["name"]]
                    ip_changed = True
    if ip_changed:
        fields.append("image_ports")
    fp = device_type.faceplate
    fp_changed = False
    if isinstance(fp, dict):
        for side in ("front", "rear"):
            for group in fp.get(side) or []:
                if not isinstance(group, dict):
                    continue
                for slot in group.get("slots") or []:
                    if (
                        isinstance(slot, dict)
                        and slot.get("t") == "port"
                        and slot.get("kind", "interface") == kind
                        and slot.get("name") in renames
                    ):
                        slot["name"] = renames[slot["name"]]
                        fp_changed = True
    if fp_changed:
        fields.append("faceplate")
    if fields:
        device_type.save(update_fields=fields)
    # Child devices' components carry the OLD name as their frozen marker
    # identity - follow the rename there too, or every placed port on every
    # existing device of this type orphans at once.
    _KEY_MODELS = {
        "interface": Interface,
        "front-port": FrontPort,
        "rear-port": RearPort,
    }
    model = _KEY_MODELS.get(kind)
    if model is not None and marker_keys:
        for old, new in renames.items():
            model.objects.filter(
                device__device_type=device_type, marker_key=old
            ).update(marker_key=new)
    return bool(fields)


# NOTE: no "front-port" entry on purpose - a bare front port can't be
# stamped (it needs a rear-port mapping), so front-port markers are excluded
# from the create/diff paths. They still RESOLVE (face_ports.FACE_PORT_KINDS)
# and template renames still follow (_TEMPLATE_MARKER_KIND).
_MARKER_KIND_RELS = {
    "interface": "interfaces",
    "console-port": "console_ports",
    "console-server-port": "console_server_ports",
    "power-port": "power_ports",
    "power-outlet": "power_outlets",
    "rear-port": "rear_ports",
    "aux-port": "aux_ports",
    "antenna": "antennas",
    "inventory-item": "inventory_items",
    "module-bay": "module_bays",
}


def marker_referenced_names(device_type, image_ports=None) -> dict[str, set[str]]:
    """Component names the type's faceplate slots and photo markers point at,
    keyed by device relation.

    A layout is often drawn before (or instead of) filling in component
    templates, so a marker can reference a component no template defines. Those
    names are still part of what the type *says* a device looks like - the
    sync-from-type diff counts them as expected, and applying the sync stamps
    them as bare components (type/kind "other") the operator can refine."""
    out: dict[str, set[str]] = {}

    def note(kind, name):
        rel = _MARKER_KIND_RELS.get(kind)
        if rel and isinstance(name, str) and name:
            out.setdefault(rel, set()).add(name)

    for side in ("front", "rear"):
        for group in (device_type.faceplate or {}).get(side, []) or []:
            if not isinstance(group, dict):
                continue
            for slot in group.get("slots", []) or []:
                if isinstance(slot, dict) and slot.get("t") == "port":
                    note(slot.get("kind", "interface"), slot.get("name"))
        doc = image_ports if image_ports is not None else device_type.image_ports
        for marker in (doc or {}).get(side, []) or []:
            if isinstance(marker, dict):
                note(marker.get("kind", "interface"), marker.get("name"))
    return out


def stamp_marker_components(device) -> dict[str, int]:
    """Create bare components for marker-referenced names the device lacks
    (see :func:`marker_referenced_names`). Idempotent; returns counts."""
    dt = device.device_type
    if dt is None:
        return {}
    # A device-level photo-port override names components on THIS device.
    wanted = marker_referenced_names(dt, image_ports=device.image_ports)
    if not wanted:
        return {}
    pos = device.vc_position
    # Relation → (model, extra field defaults). "other" is a real value in
    # every port taxonomy, so a stamped component is valid, just unspecific.
    factories = {
        "interfaces": (Interface, {"type": "other"}),
        "console_ports": (ConsolePort, {"type": "other"}),
        "console_server_ports": (ConsoleServerPort, {"type": "other"}),
        "power_ports": (PowerPort, {"type": "other"}),
        "power_outlets": (PowerOutlet, {"type": "other"}),
        "rear_ports": (RearPort, {}),
        "aux_ports": (AuxPort, {"type": "other"}),
        "antennas": (Antenna, {}),
        "inventory_items": (InventoryItem, {}),
        "module_bays": (ModuleBay, {}),
    }
    created: dict[str, int] = {}
    for rel, names in wanted.items():
        if rel not in factories:
            # Front ports need a rear-port mapping - they can't be stamped
            # bare; the marker resolves once the real port exists.
            continue
        model, extra = factories[rel]
        have = set(getattr(device, rel).values_list("name", flat=True))
        keyed = model in (Interface, FrontPort, RearPort)
        made = [
            model(
                device=device, name=n,
                **({"marker_key": n} if keyed else {}),
                **extra,
            )
            for raw in sorted(names)
            if (n := render_component_name(raw, pos)) not in have
        ]
        if made:
            model.objects.bulk_create(made)
            created[rel] = len(made)
    if created:
        _ports_changed(device)
    return created


# Component kinds that a device inherits from its type, for the "sync from
# type" diff/apply. (device manager attr, device-type template relation,
# positional?). Front/rear + outlet/inlet ordering is handled on removal.
_SYNC_KINDS = [
    ("interfaces", "interface_templates", True),
    ("console_ports", "console_port_templates", True),
    ("console_server_ports", "console_server_port_templates", True),
    ("power_ports", "power_port_templates", True),
    ("power_outlets", "power_outlet_templates", True),
    ("cooling_intakes", "cooling_intake_templates", True),
    ("cooling_outflows", "cooling_outflow_templates", True),
    ("rear_ports", "rear_port_templates", True),
    ("front_ports", "front_port_templates", True),
    ("aux_ports", "aux_port_templates", True),
    ("antennas", "antenna_templates", True),
    ("inventory_items", "inventory_item_templates", True),
    ("device_bays", "device_bay_templates", True),
    ("module_bays", "module_bay_templates", True),
    ("services", "service_templates", False),
]


def diff_device_components(device) -> dict[str, dict[str, list[str]]]:
    """Name-level diff of a device's components against what its type's
    templates would produce now. Returns ``{kind: {"add": [...], "extra":
    [...]}}`` - *add* = template names the device is missing, *extra* = device
    components with no matching template (candidates for removal). Only kinds
    with a difference are included. Empty dict if the device has no type."""
    dt = device.device_type
    if dt is None:
        return {}
    from .component_diff import diffs

    return next(diffs([device], dt))[1]


def sync_device_components(device, *, remove_extra: bool = False) -> dict:
    """Bring a device in line with its type's current templates. Always
    *adds* missing components (via ``materialize_device_components`` - idempotent
    and relational-aware). When ``remove_extra`` is set, also **deletes**
    components the type no longer defines (cascading their cabling / IP links -
    destructive, hence opt-in). Returns ``{"added": {...}, "removed": {...}}``.
    """
    diff = diff_device_components(device)
    added = materialize_device_components(device)
    # Then the marker-referenced names no template covers (bare components).
    for rel, n in stamp_marker_components(device).items():
        added[rel] = added.get(rel, 0) + n
    removed: dict[str, int] = {}
    if remove_extra:
        # Dependents before their targets: front ports FK rear ports, outlets
        # FK inlets - remove the referencing side first to avoid FK errors.
        order = [
            "front_ports", "power_outlets", "cooling_outflows", "services",
            "interfaces", "console_ports", "console_server_ports", "aux_ports",
            "antennas", "inventory_items", "device_bays", "module_bays",
            "rear_ports", "power_ports", "cooling_intakes",
        ]
        for dev_rel in order:
            names = diff.get(dev_rel, {}).get("extra", [])
            if names:
                qs = getattr(device, dev_rel).filter(name__in=names)
                if dev_rel in ("interfaces", "power_ports", "rear_ports", "front_ports"):
                    qs = qs.filter(module__isnull=True)
                qs.delete()
                removed[dev_rel] = len(names)
    return {"added": {k: v for k, v in added.items() if v}, "removed": removed}


# Fields a rack inherits from its type - its dimensions and budgets, the ones
# the rack form pre-fills, and therefore the ones that can drift from the model.
_RACK_TYPE_DIMS = (
    "width", "u_height", "starting_unit", "desc_units",
    "outer_width_mm", "outer_depth_mm", "max_weight", "max_weight_unit",
    "max_power_w", "cooling_capability", "cooling_capacity_w",
)


def diff_rack_from_type(rack) -> dict:
    """How this rack differs from its rack type, right now.

    Two halves, because a rack inherits two different things from its model:

    * ``dims`` - ``{field: {"rack": v, "type": v}}`` for every dimension that
      drifted. Picking a type pre-fills these and then lets you edit them, so
      drift is legitimate; this only reports it.
    * ``accessories`` - ``{"add": [...], "update": [...], "extra": [...]}``.
      *add* = accessories on the type with no side-mounted device carrying
      that label; *update* = a strip that EXISTS but no longer matches its
      accessory (the type's device type was swapped, the rail moved, a
      channel was set); *extra* = side-mounted devices whose name looks
      stamped (``{rack}-{label}``) but matches no current accessory.

    Matching on the label alone is what makes *update* necessary: presence
    is not agreement, and a first pass that only asked "is a strip with this
    label here?" answered "nothing to apply" after the model's PDU had been
    changed to a different device type entirely.

    Empty dict when the rack has no type.
    """
    rt = rack.rack_type
    if rt is None:
        return {}
    dims = {}
    for f in _RACK_TYPE_DIMS:
        have, want = getattr(rack, f), getattr(rt, f)
        if have != want:
            dims[f] = {"rack": have, "type": want}

    accessories = list(rt.accessories.select_related("device_type"))
    # A stamped strip is named "{rack}-{label}"; match on that suffix so a
    # renamed rack (or a hand-added strip) doesn't read as a missing one.
    prefix = f"{rack.name}-"
    mounted = [d for d in rack.devices.select_related("device_type") if d.mount]
    by_label: dict[str, object] = {}
    for d in mounted:
        if d.name.startswith(prefix):
            by_label.setdefault(d.name[len(prefix):], d)
    want_labels = {a.label for a in accessories}

    add = sorted(want_labels - set(by_label))
    update = []
    for acc in accessories:
        d = by_label.get(acc.label)
        if d is None:
            continue
        changes: dict = {}
        if d.device_type_id != acc.device_type_id:
            changes["device_type"] = {
                "device": d.device_type.name if d.device_type else None,
                "type": acc.device_type.name,
            }
        for f in ("mount", "face", "mount_offset_mm", "mount_span_u"):
            have, want = getattr(d, f), getattr(acc, f)
            if have != want:
                changes[f] = {"device": have, "type": want}
        if changes:
            update.append(
                {"name": d.name, "label": acc.label, "changes": changes}
            )
    extra = sorted(
        label for label in by_label if label not in want_labels
    )

    out: dict = {}
    if dims:
        out["dims"] = dims
    if add or update or extra:
        out["accessories"] = {
            "add": add,
            "update": update,
            "extra": [f"{prefix}{label}" for label in extra],
        }
    return out


@transaction.atomic
def sync_rack_from_type(rack, *, dims: bool = True, accessories: bool = True):
    """Bring a rack back in line with its type.

    ``dims`` copies the model's dimensions onto the rack. ``accessories``
    stamps the strips the type defines that this rack is missing AND brings
    existing strips back in line with their accessory - the same naming and
    component materialisation the create-time stamp uses, so a type that
    gains a PDU (or swaps to a different one) can be rolled out to racks
    already built from it.

    NEVER deletes: an "extra" strip is somebody's real, cabled PDU, and a
    re-pointed device type keeps the components it already had (the new
    type's are added alongside - the DEVICE's own sync-from-type is where
    stale components get pruned, because only that action knows what the
    cabling depends on). The diff reports extras so a human can decide.
    Returns ``{"dims": [...], "accessories": [...], "updated": [...]}``.
    """
    from . import rack_units

    # Locked before the diff reads the units its devices are checked against.
    rack_units.lock_rack(rack)
    diff = diff_rack_from_type(rack)
    changed_dims: list[str] = []
    if dims and diff.get("dims"):
        rt = rack.rack_type
        if {"u_height", "starting_unit"} & set(diff["dims"]):
            # Never shrink a rack out from under its devices (#376).
            field = "u_height" if "u_height" in diff["dims"] else "starting_unit"
            rack_units.check_units(rack, rt.starting_unit, rt.u_height, field=field)
        for f in diff["dims"]:
            setattr(rack, f, getattr(rack.rack_type, f))
            changed_dims.append(f)
        rack.save(update_fields=changed_dims)

    updated: list[str] = []
    if accessories and diff.get("accessories", {}).get("update"):
        by_label = {a.label: a for a in rack.rack_type.accessories.all()}
        for entry in diff["accessories"]["update"]:
            acc = by_label.get(entry["label"])
            device = rack.devices.filter(name=entry["name"]).first()
            if acc is None or device is None:
                continue
            retyped = "device_type" in entry["changes"]
            device.device_type = acc.device_type
            device.mount = acc.mount
            device.face = acc.face
            device.mount_offset_mm = acc.mount_offset_mm
            device.mount_span_u = acc.mount_span_u
            device.save(update_fields=[
                "device_type", "mount", "face",
                "mount_offset_mm", "mount_span_u",
            ])
            if retyped:
                # The new type's components; the old ones stay put.
                materialize_device_components(device)
            updated.append(device.name)

    stamped: list[str] = []
    if accessories and diff.get("accessories", {}).get("add"):
        wanted = set(diff["accessories"]["add"])
        for acc in rack.rack_type.accessories.select_related("device_type"):
            if acc.label not in wanted:
                continue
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
            stamped.append(name)
    return {
        "dims": changed_dims,
        "accessories": stamped,
        "updated": updated,
    }


def _render_module_template(name: str, bay_position: str, vc_position,
                            token: str | None = None) -> str:
    return render_module_component(name, bay_position, vc_position, token)


# ─── Installed-module components ─────────────────────────────────────────────
#
# A module stamps four kinds of component onto its host device: interfaces
# (ModuleInterfaceTemplate → Interface), power inlets, a PSU's
# (ModulePowerPortTemplate → PowerPort), and a patch-panel insert's rear and
# front ports (ModuleRearPortTemplate → RearPort, ModuleFrontPortTemplate →
# FrontPort, #544). All record ``module`` and ``module_template`` and follow
# the same install, re-stamp and remove rules. Rear ports come before front
# ports: a front port lands on the rear port its own module stamped.


class _ModuleKind:
    """One component kind a module stamps onto its device."""

    def __init__(self, key, noun, model, templates, template_model, point, ip):
        self.key = key  # report key and Device relation
        self.noun = noun
        self.model = model
        self.templates = templates  # ModuleType relation
        self.template_model = template_model
        self.point = point  # CableTermination column
        self.ip = ip  # IP addresses assign to it

    def build(self, module, t, name):
        """The unsaved component ``t`` stamps as ``name``; None when it
        can't be (a front port whose rear port the module lacks)."""
        if self.model is Interface:
            return _module_interface(module, t, name)
        if self.model is RearPort:
            return RearPort(device=module.device, module=module, module_template=t,
                            name=name, type=t.type, positions=t.positions,
                            is_splitter=t.is_splitter, description=t.description)
        if self.model is FrontPort:
            rear = _module_rear_port(module, t)
            if rear is None:
                return None
            return FrontPort(device=module.device, module=module, module_template=t,
                             name=name, type=t.type, rear_port=rear,
                             rear_port_position=t.rear_port_position,
                             positions=t.positions, description=t.description)
        return PowerPort(device=module.device, module=module, module_template=t,
                         name=name, type=t.type, maximum_draw=t.maximum_draw,
                         allocated_draw=t.allocated_draw, description=t.description)

    def retype(self, t) -> dict:
        """The columns that follow a template's media type."""
        if self.model is Interface:
            return {"type": t.type, "virtual": t.type in VIRTUAL_INTERFACE_TYPES}
        return {"type": t.type}

    def relink(self, module, component, old_t, t) -> dict:
        """The columns a component re-stamped or adopted from ``t`` takes
        besides its name: a front port's rear port (the one ``module``
        stamped from ``t``'s rear port template) and mapping, and a rear
        port's positions when the template changed."""
        out = {}
        if self.model is FrontPort:
            rear = _module_rear_port(module, t)
            if rear is not None and rear.pk != component.rear_port_id:
                out["rear_port"] = rear
            for f in ("rear_port_position", "positions"):
                if getattr(component, f) != getattr(t, f):
                    out[f] = getattr(t, f)
        elif self.model is RearPort and (old_t is None or old_t.pk != t.pk):
            for f in ("positions", "is_splitter"):
                if getattr(component, f) != getattr(t, f):
                    out[f] = getattr(t, f)
        return out


def _module_rear_port(module, t):
    """The rear port ``module`` stamped (or adopted) from front port
    template ``t``'s rear port template."""
    return RearPort.objects.filter(
        module=module, module_template_id=t.rear_port_template_id
    ).first()


def _module_kinds() -> tuple:
    return (
        _ModuleKind("interfaces", "interface", Interface, "interface_templates",
                    ModuleInterfaceTemplate, "interface_id", True),
        _ModuleKind("power_ports", "power port", PowerPort, "power_port_templates",
                    ModulePowerPortTemplate, "power_port_id", False),
        _ModuleKind("rear_ports", "rear port", RearPort, "rear_port_templates",
                    ModuleRearPortTemplate, "rear_port_id", False),
        _ModuleKind("front_ports", "front port", FrontPort, "front_port_templates",
                    ModuleFrontPortTemplate, "front_port_id", False),
    )


def _module_template_names(module, kind=None) -> dict:
    """Template → the component name it renders to on the module's device,
    in template order (interfaces unless ``kind`` says otherwise)."""
    kind = kind or _module_kinds()[0]
    bay = module.module_bay
    pos = module.device.vc_position
    token = device_member_token(module.device)
    return {
        t: _render_module_template(t.name, bay.position, pos, token)
        for t in getattr(module.module_type, kind.templates).all()
    }


def _module_interface_names(module) -> list[str]:
    """The concrete interface names a module contributes to its host device -
    ``{module}`` → the bay's position, then ``{position}`` → the device's
    stack member. Used by both install and uninstall so they always agree."""
    return list(_module_template_names(module).values())


def module_component_names(module) -> dict:
    """``{kind key: [rendered names]}`` - every component the module
    contributes: interfaces, power ports, rear and front ports."""
    return {k.key: list(_module_template_names(module, k).values())
            for k in _module_kinds()}


# A component type that only holds a place: the device library gives a
# chassis's module uplinks and PSU inlets type "other" until a module fills
# them.
PLACEHOLDER_TYPES = {"", "other"}


def _adoptable(component, t) -> bool:
    """A device component a module may take over: the device's own (no
    module) and of the template's media type, or with no real type on
    either (blank or the "other" placeholder)."""
    return component.module_id is None and (
        component.type in PLACEHOLDER_TYPES
        or t.type in PLACEHOLDER_TYPES
        or component.type == t.type
    )


class ModuleInstallConflict(Exception):
    """Installing a module would create components whose names the host
    device already uses (#333). ``names`` lists them, ``adoptable`` those
    an install with ``adopt_components`` would take over; ``adopting`` says
    the install asked to adopt and ``names`` are the ones it can't."""

    def __init__(self, names, adoptable=(), *, adopting=False):
        self.names = sorted(names)
        self.adoptable = sorted(adoptable)
        one = len(self.names) == 1
        it = "it" if one else "them"
        msg = "The device already has " + ", ".join(self.names)
        if adopting:
            msg += (" - " + ("it belongs" if one else "they belong")
                    + " to another module or " + ("has" if one else "have")
                    + " another type, so rename or remove " + it + " first.")
        elif self.adoptable and len(self.adoptable) == len(self.names):
            msg += f" - rename or remove {it} first, or adopt {it} into the module."
        elif self.adoptable:
            msg += (f" - rename or remove {it} first. "
                    + ", ".join(self.adoptable) + " can be adopted into the module.")
        else:
            msg += f" - rename or remove {it} first."
        super().__init__(msg)


class ModuleBayCovered(ModuleInstallConflict):
    """The bay is covered by a wide module, or this one needs a bay that isn't
    free (api.bay_cover). The text says which."""

    def __init__(self, text):
        Exception.__init__(self, text)
        self.names, self.adoptable = [text], []


def _check_cover(module) -> None:
    from .bay_cover import refusal

    if why := refusal(module):
        raise ModuleBayCovered(why)


def _install_clashes(module, kind) -> list:
    """``(component, template)`` for each name ``kind``'s templates render to
    that the device already uses for a component the module does not own."""
    names = _module_template_names(module, kind)
    by_name = {n: t for t, n in names.items()}
    qs = kind.model.objects.filter(device=module.device, name__in=list(by_name))
    if module.pk:
        qs = qs.exclude(module_id=module.pk)
    return [(c, by_name[c.name]) for c in qs]


def module_install_conflicts(module) -> list[str]:
    """Rendered names this module would create that the device already uses
    for a component (of the same kind) the module does not own."""
    return sorted(c.name for k in _module_kinds() for c, _ in _install_clashes(module, k))


def _adopt(module, kind, component, t) -> None:
    """Hand a device component to ``module``: same row, so its cables, IPs,
    MACs, VLANs, tags and custom fields stay. A per-row save, audited."""
    updates = {"module": module, "module_template": t}
    if component.type in PLACEHOLDER_TYPES and t.type not in PLACEHOLDER_TYPES:
        updates.update(kind.retype(t))
    updates.update(kind.relink(module, component, None, t))
    for k, v in updates.items():
        setattr(component, k, v)
    component.save(update_fields=[*updates, "updated_at"])


def install_module_report(module, *, adopt=False) -> dict:
    """Stamp the module type's interfaces, power ports, rear and front ports
    onto the host device, owned by the module. Components the module already owns are
    skipped. A name the device uses for another component raises
    :class:`ModuleInstallConflict` (#333) - unless ``adopt`` and every such
    component is adoptable (:func:`_adoptable`): those are taken over
    instead. Returns ``{"created": {kind: count}, "adopted": [names]}``."""
    _check_cover(module)
    kinds = _module_kinds()
    clashes = {k.key: _install_clashes(module, k) for k in kinds}
    found = [(k, c, t) for k in kinds for c, t in clashes[k.key]]
    if found:
        able = [c.name for _k, c, t in found if _adoptable(c, t)]
        if not adopt:
            raise ModuleInstallConflict([c.name for _k, c, _t in found], able)
        if len(able) != len(found):
            raise ModuleInstallConflict(
                [c.name for _k, c, t in found if not _adoptable(c, t)], adopting=True)
    adopted = []
    created = {}
    # Kind by kind: a front port adopted or made here lands on the rear
    # port the module took over or made just before.
    for k in kinds:
        for kk, c, t in found:
            if kk is k:
                _adopt(module, k, c, t)
                adopted.append(c.name)
        have = set(k.model.objects.filter(module=module).values_list("name", flat=True))
        made = [k.build(module, t, n)
                for t, n in _module_template_names(module, k).items() if n not in have]
        made = [c for c in made if c is not None]
        k.model.objects.bulk_create(stamp(made))
        created[k.key] = len(made)
    _ports_changed(module.device)
    return {"created": created, "adopted": sorted(adopted)}


def install_module(module, *, adopt=False) -> int:
    """:func:`install_module_report`, returning the created interface count."""
    return install_module_report(module, adopt=adopt)["created"]["interfaces"]


def _module_interface(module, t, name) -> "Interface":
    # bulk_create skips Interface.save(): the virtual-type rule by hand.
    return Interface(device=module.device, module=module, module_template=t,
                     name=name, type=t.type,
                     virtual=t.type in VIRTUAL_INTERFACE_TYPES,
                     enabled=t.enabled, mgmt_only=t.mgmt_only,
                     description=t.description)


def uninstall_module(module) -> int:
    """Remove the interfaces, power ports, front and rear ports this module
    created or adopted (``module``), and nothing else - a device component
    that merely shares a rendered name is never touched. Cables and IP
    assignments follow the delete rules. Returns the deleted interface
    count."""
    FrontPort.objects.filter(module=module).delete()
    RearPort.objects.filter(module=module).delete()
    PowerPort.objects.filter(module=module).delete()
    _, per_model = Interface.objects.filter(module=module).delete()
    return per_model.get(Interface._meta.label, 0)


class ModuleRemovalUnconfirmed(Exception):
    """Re-stamping a module would delete components that carry a cable or
    an IP address (#366). ``names`` lists them with what they carry."""

    def __init__(self, names):
        self.names = names
        super().__init__(
            "This removes " + ", ".join(names) + ": cable ends on "
            + ("it" if len(names) == 1 else "them")
            + " are dropped and IP addresses unassigned. "
            "Send confirm_remove to go ahead."
        )


def _module_template_correspondence(old_tmpls, new_tmpls, same_type) -> dict:
    """Old template pk → the new template that continues it (#366).

    The same type maps every template to itself. A different type pairs
    templates with the same name pattern first (``Te1/{module}/1`` in both),
    then the rest by position in template order, where the media type
    matches. A template left unpaired has no successor."""
    if same_type:
        return {t.pk: t for t in old_tmpls}
    by_name = {t.name: t for t in new_tmpls}
    corr = {}
    for t in old_tmpls:
        nt = by_name.pop(t.name, None)
        if nt is not None:
            corr[t.pk] = nt
    rest_old = [t for t in old_tmpls if t.pk not in corr]
    rest_new = [t for t in new_tmpls if t.name in by_name]
    for t, nt in zip(rest_old, rest_new, strict=False):
        if t.type == nt.type:
            corr[t.pk] = nt
    return corr


def _restamp_plan(module, before, kind, adopt) -> dict:
    """What re-stamping does to one component kind (see
    :func:`reinstall_module`), worked out without writing anything."""
    owned = list(kind.model.objects.filter(module=module))
    new_names = _module_template_names(module, kind)
    pairs = []  # (component, old template, new template, old rendered name)
    traced: set = set()
    moved_device = before["device_id"] != module.device_id
    if not moved_device:
        old_bay = ModuleBay.objects.filter(pk=before["module_bay_id"]).first()
        old_pos = (old_bay or module.module_bay).position
        vc = module.device.vc_position
        token = device_member_token(module.device)
        old_tmpls = list(
            kind.template_model.objects.filter(module_type_id=before["module_type_id"])
        )
        old_names = {
            t.pk: _render_module_template(t.name, old_pos, vc, token) for t in old_tmpls
        }
        comp_of = {}
        for i in owned:
            if i.module_template_id in old_names:
                comp_of.setdefault(i.module_template_id, i)
        # No usable link (installed before it was recorded, or the template
        # was replaced): the rendered name identifies it.
        by_name = {
            i.name: i for i in owned
            if i.module_template_id not in old_names
        }
        for t in old_tmpls:
            if t.pk not in comp_of and old_names[t.pk] in by_name:
                comp_of[t.pk] = by_name.pop(old_names[t.pk])
        traced = {i.pk for i in comp_of.values()}
        corr = _module_template_correspondence(
            old_tmpls, list(new_names),
            before["module_type_id"] == module.module_type_id,
        )
        for t in old_tmpls:
            i, nt = comp_of.get(t.pk), corr.get(t.pk)
            if i is not None and nt is not None:
                pairs.append((i, t, nt, old_names[t.pk]))

    paired = {i.pk for i, *_ in pairs}
    removed = [
        i for i in owned
        if i.pk not in paired and (moved_device or i.pk in traced)
    ]
    untouched = [
        i for i in owned
        if not moved_device and i.pk not in paired and i.pk not in traced
    ]
    successors = {nt.pk for *_, nt, _ in pairs}
    created = [(t, n) for t, n in new_names.items() if t.pk not in successors]
    # A component keeps an operator's own name; one still carrying its
    # template's rendering follows the template.
    plan = [
        (i, t, nt, new_names[nt] if i.name == old_name else i.name)
        for i, t, nt, old_name in pairs
    ]

    final = [target for *_, target in plan]
    final += [i.name for i in untouched] + [n for _, n in created]
    dup = {n for n in final if final.count(n) > 1}
    creating = {n: t for t, n in created}
    clash, able, adopted = set(dup), [], []
    held = (kind.model.objects.filter(device=module.device, name__in=final)
            .exclude(module=module))
    for c in held:
        t = creating.get(c.name)
        if t is not None and c.name not in dup and _adoptable(c, t):
            able.append(c.name)
            if adopt:
                adopted.append((c, t))
                continue
        clash.add(c.name)
    taken = {c.name for c, _ in adopted}
    return {
        "kind": kind, "plan": plan, "removed": removed,
        "created": [(t, n) for t, n in created if n not in taken],
        "adopted": adopted, "clash": clash, "able": able,
    }


def _plan_report(p) -> dict:
    plan = p["plan"]
    return {
        "kept": sorted(r[0].name for r in plan if r[3] == r[0].name),
        "renamed": sorted(
            ({"from": r[0].name, "to": r[3]} for r in plan if r[3] != r[0].name),
            key=lambda r: r["from"],
        ),
        "created": sorted(n for _, n in p["created"]),
        "removed": sorted(i.name for i in p["removed"]),
    }


@transaction.atomic
def reinstall_module(module, before=None, *, confirm_remove=False, adopt=False) -> dict:
    """Re-stamp a module after its type, bay or device changed (#366).

    ``before`` holds the module's previous ``module_type_id``,
    ``module_bay_id`` and ``device_id``. For interfaces and power ports
    alike: on the same device, each owned component is traced to the old
    template it was stamped from (the recorded ``module_template``, else its
    rendered name); where that template continues in the new type (see
    :func:`_module_template_correspondence`) the component is kept - same
    row, so cables, IPs, VLANs, LAG, MACs, tags and custom fields stay -
    and renamed to the new rendering unless an operator had renamed it.
    Components whose template has no successor are deleted; the new type's
    other templates are created. An owned component that traces to no old
    template is left as it is. A move to another device re-creates all.

    Atomic. A name clash raises :class:`ModuleInstallConflict` - with
    ``adopt``, a device component a new template's name lands on is adopted
    instead where :func:`_adoptable`; deleting a component with a cable or
    IP raises :class:`ModuleRemovalUnconfirmed` unless ``confirm_remove``.
    Returns the interfaces' ``{"kept", "renamed", "created", "removed"}``
    (names; renamed as ``{"from", "to"}``), the same for ``power_ports``,
    and ``adopted`` (names)."""
    if before is None:
        before = {
            "module_type_id": module.module_type_id,
            "module_bay_id": module.module_bay_id,
            "device_id": module.device_id,
        }
    elif any(str(before[k]) != str(getattr(module, k)) for k in before):
        _check_cover(module)
    plans = [_restamp_plan(module, before, k, adopt) for k in _module_kinds()]
    by_key = {p["kind"].key: p for p in plans}
    _front_ports_follow_rear(by_key["rear_ports"], by_key["front_ports"], module)
    clash = set().union(*(p["clash"] for p in plans))
    if clash:
        if adopt:
            raise ModuleInstallConflict(clash, adopting=True)
        raise ModuleInstallConflict(clash, [n for p in plans for n in p["able"]])

    if not confirm_remove:
        busy = []
        for p in plans:
            kind, removed = p["kind"], p["removed"]
            if not removed:
                continue
            ids = [i.pk for i in removed]
            cabled = set(
                CableTermination.objects.filter(**{f"{kind.point}__in": ids})
                .values_list(kind.point, flat=True)
            )
            with_ip = set(
                IPAddress.objects.filter(assigned_interface_id__in=ids)
                .values_list("assigned_interface_id", flat=True)
            ) if kind.ip else set()
            for i in removed:
                what = [w for w, s in (("cable", cabled), ("IP", with_ip)) if i.pk in s]
                if what:
                    busy.append(f"{i.name} ({', '.join(what)})")
        if busy:
            raise ModuleRemovalUnconfirmed(sorted(busy))

    report = _plan_report(by_key["interfaces"])
    for key in ("power_ports", "rear_ports", "front_ports"):
        report[key] = _plan_report(by_key[key])
    report["adopted"] = sorted(c.name for p in plans for c, _ in p["adopted"])
    for p in plans:
        kind = p["kind"]
        if p["removed"]:
            kind.model.objects.filter(pk__in=[i.pk for i in p["removed"]]).delete()
        _apply_module_renames(p["plan"], kind, module)
        for c, t in p["adopted"]:
            _adopt(module, kind, c, t)
        made = [kind.build(module, t, n) for t, n in p["created"]]
        kind.model.objects.bulk_create([c for c in made if c is not None])
    _ports_changed(module.device, before.get("device_id"))
    return report


def _front_ports_follow_rear(rear, front, module) -> None:
    """A kept front port whose rear port the re-stamp deletes would go with
    it (the rear port cascades): it is removed and made again instead, on
    the rear port that replaces it."""
    gone = {i.pk for i in rear["removed"]}
    if not gone:
        return
    names = _module_template_names(module, front["kind"])
    keep = []
    for row in front["plan"]:
        i, _t, nt, _target = row
        if i.rear_port_id in gone:
            front["removed"].append(i)
            front["created"].append((nt, names[nt]))
        else:
            keep.append(row)
    front["plan"] = keep


def _apply_module_renames(plan, kind=None, module=None) -> None:
    """Rename and re-link kept module components with a per-row ``save()``,
    so the change log, search index and other save signals see each one.
    (device, name) is unique, so a rename waits until no other pending
    rename still holds its target; a cycle parks one row on a temporary
    name first."""
    kind = kind or _module_kinds()[0]
    pending = {}
    for i, t, nt, target in plan:
        updates = {"module_template": nt}
        if target != i.name:
            updates["name"] = target
        if nt.type != t.type:
            updates.update(kind.retype(nt))
        if module is not None:
            updates.update(kind.relink(module, i, t, nt))
        pending[i.pk] = (i, updates)
    while pending:
        # Recomputed each pass: a saved rename frees the name it left.
        held = {i.name for i, _ in pending.values()}
        ready = [
            pk for pk, (i, u) in pending.items()
            if u.get("name", i.name) == i.name or u["name"] not in held
        ]
        if not ready:
            pk = next(iter(pending))
            i = pending[pk][0]
            i.name = f"__mv_{i.pk}"[:64]
            kind.model.objects.filter(pk=i.pk).update(name=i.name)
            continue
        for pk in ready:
            i, updates = pending.pop(pk)
            for k, v in updates.items():
                setattr(i, k, v)
            # Only these columns: deleting the removed interfaces may have
            # nulled this row's lag/parent/bridge in the database.
            i.save(update_fields=[*updates, "updated_at"])


def _seat_default_modules(device, pos) -> int:
    """Install each module bay template's ``default_module_type`` into the
    device's matching bay, but only where that bay is currently empty. Runs from
    ``materialize_device_components`` - i.e. on device creation and on
    sync-from-type - so the default is pre-seated on new devices and fills empty
    bays on existing ones, while never overwriting a module an operator placed or
    deliberately left out until the next sync. Returns the count installed."""
    dt = device.device_type
    wanted = {  # rendered bay name → module type to seat
        n: t.default_module_type_id
        for t in dt.module_bay_templates.all()
        if t.default_module_type_id
        and (n := render_component_name(t.name, pos))
    }
    if not wanted:
        return 0
    # A default the device's rack cannot cool is left out (#469), as an
    # operator's install of it would be refused.
    from .bay_cover import refusal
    from .cooling import cooling_rack, refused

    rack = cooling_rack(device)
    bad = refused(rack.cooling_capability) if rack is not None else []
    if bad:
        uncooled = set(
            ModuleType.objects.filter(
                pk__in=set(wanted.values()), cooling_method__in=bad
            ).values_list("pk", flat=True)
        )
        wanted = {n: t for n, t in wanted.items() if t not in uncooled}
    count = 0
    bays = device.module_bays.filter(name__in=wanted).select_related("module")
    for bay in bays:
        if hasattr(bay, "module"):  # occupied - leave it be
            continue
        module = Module(
            device=device, module_bay=bay, module_type_id=wanted[bay.name],
        )
        # A default whose ports would collide with interfaces the device
        # already has is left out rather than adopting them (#333).
        if module_install_conflicts(module):
            continue
        # Nor one that a wide module leaves no room for.
        if refusal(module):
            continue
        module.save()
        install_module(module)
        count += 1
    return count



# Where a device's or VM's software_version came from (#451). A manual or
# imported value is the operator's: no automatic source overwrites it.
SOFTWARE_VERSION_SOURCES = (
    ("manual", "Manual"),
    ("snmp", "SNMP"),
    ("virtualization", "Virtualization"),
    ("oxidized", "Oxidized"),
    ("import", "Import"),
    ("discovery", "Discovery"),
    ("catalyst", "Catalyst Center"),
)


#: Whether PRTG should monitor a device or VM, decided on the object itself.
#: ``inherit`` follows the PRTG policies and the connection's "register all";
#: ``always`` and ``never`` overrule both (never wins over everything).
PRTG_SYNC_CHOICES = [
    ("inherit", "Follow policies"),
    ("always", "Monitor in PRTG"),
    ("never", "Exclude from PRTG"),
]


class Device(NumIdMixin, TimestampedModel, CustomFieldsMixin, TaggableMixin, Model3DMixin):
    """A physical device.

    IPs are linked back to a Device via the ``IPAddress.assigned_device``
    foreign key, so ``device.ip_addresses.all()`` returns everything bound
    to this device without needing an Interface model in between (we'll
    add Interfaces in a later phase for L1 / port-level detail).
    """


    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    tenant = models.ForeignKey(
        Tenant, on_delete=models.CASCADE, related_name="devices"
    )
    name = models.CharField(max_length=255)
    device_type = models.ForeignKey(
        DeviceType, on_delete=models.SET_NULL, null=True, blank=True
    )
    role = models.ForeignKey(
        "DeviceRole", on_delete=models.SET_NULL, null=True, blank=True,
        related_name="devices",
    )
    platform = models.ForeignKey(
        "Platform", on_delete=models.SET_NULL, null=True, blank=True,
        related_name="devices",
    )
    site = models.ForeignKey(
        Site, on_delete=models.SET_NULL, null=True, blank=True
    )
    # ── Rack placement ───────────────────────────────────────────────────
    FACE_CHOICES = [("front", "Front"), ("rear", "Rear")]
    rack = models.ForeignKey(
        "Rack", on_delete=models.SET_NULL, null=True, blank=True,
        related_name="devices",
    )
    position = models.PositiveSmallIntegerField(
        null=True, blank=True,
        help_text="Lowest rack unit (U) this device occupies.",
    )
    face = models.CharField(
        max_length=5, choices=FACE_CHOICES, blank=True, default="",
    )
    SIDE_CHOICES = [("left", "Left"), ("right", "Right")]
    # Per-device photo-port override (#special-devices): same doc shape as
    # DeviceType.image_ports. Null = inherit the type's layout; a set doc
    # replaces it entirely for THIS device (face-ports, 2D and 3D renders).
    image_ports = models.JSONField(null=True, blank=True, default=None)
    rack_side = models.CharField(
        max_length=5, choices=SIDE_CHOICES, blank=True, default="",
        help_text=("Which half of the U a half-width device occupies (the "
                   "device type's rack_width must be 'half'). Blank for "
                   "full-width devices."),
    )
    # ── Zero-U side mounting (vertical PDU strips and the like) ─────────
    MOUNT_CHOICES = [("side_left", "Left rail"), ("side_right", "Right rail")]
    mount = models.CharField(
        max_length=12, choices=MOUNT_CHOICES, blank=True, default="",
        help_text=("Zero-U side mounting: the rack rail this device bolts "
                   "to instead of occupying units. Requires a rack and a 0U "
                   "device type, and no U position or half-width side. "
                   "``face`` stays meaningful - it says which channel "
                   "(front/rear) the strip lives in; blank shows it on both."),
    )
    mount_offset_mm = models.SmallIntegerField(
        null=True, blank=True,
        validators=[MinValueValidator(MOUNT_OFFSET_MIN_MM)],
        help_text=("Bottom of the side-mounted strip above the lower edge of "
                   "the lowest unit; negative when it starts below it."),
    )
    mount_span_u = models.PositiveSmallIntegerField(
        null=True, blank=True,
        validators=[MinValueValidator(1), MaxValueValidator(60)],
        help_text=("Vertical extent of the side-mounted strip, in U. Blank "
                   "draws ~three quarters of the rack."),
    )
    # The rack's 0U channel it sits in (api.rack_pathways); null: placed by
    # ``mount`` and ``face`` alone.
    mount_pathway = models.ForeignKey(
        "RackPathway", on_delete=models.SET_NULL, null=True, blank=True,
        related_name="mounted_devices",
        help_text="The rack's 0U channel a side-mounted device sits in.",
    )
    # Which of its type's ear positions it is fitted at (api.rack_mount);
    # blank takes the type's default.
    EAR_POSITION_CHOICES = [("front", "Front"), ("mid", "Mid"), ("rear", "Rear"),
                            ("reversed", "Reversed"), ("none", "No brackets")]
    ear_position = models.CharField(
        max_length=8, choices=EAR_POSITION_CHOICES, blank=True, default="",
        db_default="",
        help_text="Where its rack ears are fitted. Blank takes the type's default.",
    )
    # A DIN-rail cabinet instead of a rack (#277): the device is in the
    # cabinet, and on one of its rails at an offset from the rail's left end.
    cabinet = models.ForeignKey(
        "Cabinet", on_delete=models.SET_NULL, null=True, blank=True,
        related_name="devices",
    )
    din_rail = models.ForeignKey(
        "DinRail", on_delete=models.PROTECT, null=True, blank=True,
        related_name="devices",
    )
    din_offset_mm = models.DecimalField(
        "offset on the rail (mm)", max_digits=6, decimal_places=1, null=True, blank=True,
        validators=[MinValueValidator(0), MaxValueValidator(5000)],
    )
    status = models.ForeignKey(
        "Status", on_delete=models.PROTECT, null=True, blank=True,
        related_name="devices",
    )
    serial_number = models.CharField(max_length=255, blank=True)
    asset_tag = models.CharField(max_length=128, blank=True)
    # The software version running (#395), compared with the platform's
    # target_version. Typed by hand or filled by an integration; seen_at is
    # set only by an integration, so a hand-typed value is never overwritten.
    # The source says which one wrote it (#451).
    software_version = models.CharField(max_length=64, blank=True, default="", db_default="")
    software_version_seen_at = models.DateTimeField(null=True, blank=True, editable=False)
    software_version_source = models.CharField(
        max_length=16, choices=SOFTWARE_VERSION_SOURCES, blank=True, default="",
        db_default="", editable=False,
    )
    #: Never contacted by built-in discovery (#451 decision 9), whatever a
    #: profile's scope says. Deny subnets apply on top.
    scan_exempt = models.BooleanField(
        "exempt from discovery", default=False, db_default=False,
        help_text="Built-in discovery never contacts it.",
    )
    # The locate beacon (api.led_state): lit while ``locate_until`` is in the
    # future, drawn as the model's blue BEACON LED. Set by the ``locate/``
    # action only, which writes its own change-log entry.
    locate_until = models.DateTimeField(null=True, blank=True, editable=False)
    locate_at = models.DateTimeField(null=True, blank=True, editable=False)
    locate_by = models.CharField(
        max_length=150, blank=True, default="", db_default="", editable=False)
    # Hardware warranty of this unit, for coverage without a support contract
    # (#421). The last covered day; blank = no warranty on record.
    warranty_end = models.DateField(
        null=True, blank=True,
        help_text="Last day of the hardware warranty.",
    )
    expected_on = models.DateField(
        "expected on", null=True, blank=True,
        help_text="When it should arrive, while its status is a planned one.",
    )
    order_ref = models.CharField(
        "order reference", max_length=128, blank=True, default="", db_default="",
        help_text="The purchase order or order number it came on.",
    )
    description = models.TextField(blank=True)
    primary_ip = models.ForeignKey(
        "IPAddress",
        on_delete=models.SET_NULL,
        related_name="primary_for",
        null=True, blank=True,
        help_text=("The IP used to reach this device for management. Pick from "
                   "IPs already assigned to this device."),
    )
    secondary_ip = models.ForeignKey(
        "IPAddress",
        on_delete=models.SET_NULL,
        related_name="secondary_for",
        null=True, blank=True,
        help_text=("Secondary IP for this device. Pick from IPs already "
                   "assigned to this device."),
    )
    oob_ip = models.ForeignKey(
        "IPAddress",
        on_delete=models.SET_NULL,
        related_name="oob_for",
        null=True, blank=True,
        help_text=("Out-of-band / management IP for this device. Pick from "
                   "IPs already assigned to this device."),
    )
    # ── Placement / context ──────────────────────────────────────────────
    location = models.ForeignKey(
        "Location", on_delete=models.SET_NULL, null=True, blank=True,
        related_name="devices",
        help_text="Physical location within the site (building / floor / room).",
    )
    # The room it stands in, inside its location; never set from placement.
    room = models.ForeignKey(
        "Room", on_delete=models.SET_NULL, null=True, blank=True,
        related_name="devices",
    )
    cluster = models.ForeignKey(
        "Cluster", on_delete=models.SET_NULL, null=True, blank=True,
        related_name="devices",
        help_text="Compute / virtualisation cluster this device belongs to.",
    )
    # ── Virtual chassis (switch-stack) membership ────────────────────────
    virtual_chassis = models.ForeignKey(
        "VirtualChassis", on_delete=models.SET_NULL, null=True, blank=True,
        related_name="members",
        help_text="The switch stack this device is a member of.",
    )
    vc_position = models.PositiveSmallIntegerField(
        null=True, blank=True,
        help_text="Member id within the stack (0–255, unique per chassis).",
    )
    vc_priority = models.PositiveSmallIntegerField(
        null=True, blank=True,
        help_text="Master-election priority within the stack.",
    )
    # ── OT station (PLC) membership (#570) ───────────────────────────────
    # A module in a PLC station: its slot, numbered as its vendor numbers
    # them. Unlike a stack member it is no network device of its own.
    station = models.ForeignKey(
        "Station", on_delete=models.SET_NULL, null=True, blank=True,
        related_name="members",
        help_text="The PLC station this device is a module of.",
    )
    station_slot = models.PositiveSmallIntegerField(
        null=True, blank=True, validators=[MaxValueValidator(999)],
        help_text="Its slot in the station, unique per station.",
    )
    # ── Intended-config rendering ────────────────────────────────────────
    config_template = models.ForeignKey(
        "ExportTemplate", on_delete=models.SET_NULL, null=True, blank=True,
        related_name="+",
        help_text="Config template for this device. Falls back to the "
                  "role's, then the platform's, when unset.",
    )
    # Per-device config-context data, merged over every matching
    # ConfigContext (api.config_context) so it wins on conflicting keys.
    local_context_data = models.JSONField(
        null=True, blank=True, default=None,
        validators=[validate_context_object],
        help_text="Config-context data for this device only, merged last over "
                  "every matching config context.",
    )
    # ── Physical attributes ──────────────────────────────────────────────
    # Kept as a class attribute for backwards references; the list itself
    # lives in api.dcim_choices (shared with DeviceType and the importer).
    AIRFLOW_CHOICES = AIRFLOW_CHOICES
    airflow = models.CharField(
        max_length=50, choices=AIRFLOW_CHOICES, blank=True, default="",
        help_text="Direction of cooling airflow through the chassis.",
    )
    # Blank inherits the type's (effective_cooling_method, #434).
    cooling_method = models.CharField(
        max_length=16, choices=COOLING_METHOD_CHOICES, blank=True,
        default="", db_default="",
        help_text="How this device is cooled. Blank inherits its type's.",
    )
    # This unit's own body size, over its type's (DeviceType.width_mm…):
    # what a floor-plan tile and the 3D room size it by. Blank inherits.
    width_mm = models.DecimalField(
        "width (mm)", max_digits=6, decimal_places=1, null=True, blank=True,
        validators=[MinValueValidator(1), MaxValueValidator(5000)],
    )
    height_mm = models.DecimalField(
        "height (mm)", max_digits=6, decimal_places=1, null=True, blank=True,
        validators=[MinValueValidator(1), MaxValueValidator(5000)],
    )
    depth_mm = models.DecimalField(
        "depth (mm)", max_digits=6, decimal_places=1, null=True, blank=True,
        validators=[MinValueValidator(1), MaxValueValidator(5000)],
    )
    # Port labels on this device's faceplate renders: inherit the deployment
    # setting, or force them shown / hidden here (a patch panel wants them,
    # a 48-port access switch may not).
    PORT_LABEL_CHOICES = [("", "Inherit"), ("on", "Shown"), ("off", "Hidden")]
    port_labels = models.CharField(
        max_length=8, choices=PORT_LABEL_CHOICES, blank=True, default="", db_default="",
        help_text="Port labels on faceplate renders: inherit the deployment "
                  "setting, or force them shown or hidden on this device.",
    )
    # The lines this device's topology Diagram card shows under its name
    # (core.deployment.TOPOLOGY_CARD_FIELDS). Null inherits the saved view,
    # role, tenant or deployment list; a list replaces it; [] = name only.
    topology_card = models.JSONField(
        null=True, blank=True, default=None,
        help_text="Topology card lines for this device. Null inherits; an "
                  "empty list shows the name only.",
    )
    topology_photo_size = models.CharField(
        max_length=4, choices=TOPOLOGY_PHOTO_SIZE_CHOICES, blank=True,
        default="", db_default="",
        help_text="How wide the topology Diagram draws this device's photo. "
                  "Blank inherits.",
    )
    # Which field the topology prints a port by on this device's card (#541);
    # blank inherits the map's choice. A port whose field is empty prints its
    # name.
    TOPOLOGY_PORT_NAME_CHOICES = [
        ("name", "Name"), ("label", "Label"), ("description", "Description"),
    ]
    topology_port_name = models.CharField(
        max_length=16, choices=TOPOLOGY_PORT_NAME_CHOICES, blank=True,
        default="", db_default="",
        help_text="What the topology prints this device's ports by: name, "
                  "label or description. Blank inherits the map's choice.",
    )
    icon = models.CharField(
        max_length=48, blank=True, default="", db_default="",
        help_text="Lucide icon name for this device on maps and floor plans. "
                  "Blank uses its type's, then its role's.",
    )
    # ── Geolocation ──────────────────────────────────────────────────────
    latitude = models.DecimalField(
        max_digits=9, decimal_places=6, null=True, blank=True,
        help_text="GPS latitude (decimal degrees).",
    )
    longitude = models.DecimalField(
        max_digits=9, decimal_places=6, null=True, blank=True,
        help_text="GPS longitude (decimal degrees).",
    )
    # Geographic camera coverage (the Site map's analog of a floor-plan
    # tile's cone). Stored regardless of role; the UI offers the editor only
    # when the device's role has ``has_fov``. Distance in meters.
    fov_direction = models.PositiveSmallIntegerField(null=True, blank=True)
    fov_deg = models.PositiveSmallIntegerField(null=True, blank=True)
    fov_distance_m = models.PositiveIntegerField(null=True, blank=True)
    fov_ptz = models.BooleanField(default=False)
    comments = models.TextField(
        blank=True, default="",
        help_text="Long-form notes (separate from the short description).",
    )
    #: PRTG registration for this device (see ``PRTG_SYNC_CHOICES``).
    prtg_sync = models.CharField(
        max_length=8, choices=PRTG_SYNC_CHOICES, default="inherit", db_default="inherit",
    )
    #: What PRTG polls instead of the primary address: an IP or a DNS name.
    #: Used when Danbyte creates the PRTG device and when it matches one.
    prtg_host = models.CharField(max_length=255, blank=True, default="", db_default="")

    class Meta:
        unique_together = ("tenant", "name")
        ordering = ["name"]
        indexes = [
            models.Index(fields=["tenant", "name"]),
            models.Index(fields=["tenant", "device_type"]),
            # The dashboard's newest devices, read in index order.
            models.Index(fields=["tenant", "-created_at"], name="device_tenant_created_idx"),
            # The list's natural name order within a tenant: a page reads its
            # rows in index order instead of sorting the whole tenant (#480).
            models.Index("tenant", natural("name"), name="device_tenant_natname_idx"),
        ]
        constraints = [
            models.UniqueConstraint(
                fields=["virtual_chassis", "vc_position"],
                condition=models.Q(virtual_chassis__isnull=False,
                                   vc_position__isnull=False),
                name="uniq_device_vc_position",
            ),
            models.UniqueConstraint(
                fields=["station", "station_slot"],
                condition=models.Q(station__isnull=False),
                name="uniq_device_station_slot",
            ),
            # A slot is a place in a station: both or neither.
            models.CheckConstraint(
                condition=(
                    models.Q(station__isnull=True, station_slot__isnull=True)
                    | models.Q(station__isnull=False, station_slot__isnull=False)
                ),
                name="device_station_slot",
            ),
            models.CheckConstraint(
                condition=models.Q(rack__isnull=True) | models.Q(cabinet__isnull=True),
                name="device_rack_or_cabinet",
            ),
            models.CheckConstraint(
                condition=(
                    models.Q(din_rail__isnull=True, din_offset_mm__isnull=True)
                    | models.Q(din_rail__isnull=False, din_offset_mm__isnull=False,
                               cabinet__isnull=False)
                ),
                name="device_din_rail_offset",
            ),
        ]

    @property
    def effective_airflow(self) -> str:
        """The device's own airflow when set, else its type's default, else
        "". Derived like ``effective_platform`` - the stored field stays
        untouched, so clearing the override falls back to the hardware's."""
        return self.airflow or (self.device_type.airflow if self.device_type else "")

    @property
    def effective_cooling_method(self) -> str:
        """The device's own cooling method when set, else its type's, else
        air (#434) - what rack placement checks against the rack's
        capability. Derived like ``effective_airflow``."""
        return (
            self.cooling_method
            or (self.device_type.cooling_method if self.device_type else "")
            or COOLING_DEFAULT
        )

    def _effective_mm(self, field: str):
        own = getattr(self, field)
        if own is not None:
            return own
        return getattr(self.device_type, field) if self.device_type_id else None

    @property
    def effective_width_mm(self):
        """Its own width, else its type's, else None."""
        return self._effective_mm("width_mm")

    @property
    def effective_height_mm(self):
        """Its own height, else its type's, else None."""
        return self._effective_mm("height_mm")

    @property
    def effective_depth_mm(self):
        """Its own depth, else its type's, else None."""
        return self._effective_mm("depth_mm")

    @property
    def size_mm(self) -> dict | None:
        """The effective body size as floats - ``{width_mm, height_mm,
        depth_mm}``, each None where unknown - or None when nothing is
        known. What floor-plan tiles and the 3D room size the device by."""
        out = {
            f: (float(v) if v is not None else None)
            for f in ("width_mm", "height_mm", "depth_mm")
            for v in (self._effective_mm(f),)
        }
        return out if any(v is not None for v in out.values()) else None

    @property
    def own_icon(self) -> str:
        """Its own icon, else its type's: what wins over a floor tile's type
        and the role."""
        return self.icon or (self.device_type.icon if self.device_type_id else "")

    @property
    def display_icon(self) -> str:
        """The icon this device draws with: its own, else its type's, else
        its role's; "" leaves the default (by kind) to the client."""
        return self.own_icon or (self.role.icon if self.role_id else "")

    def __str__(self) -> str:
        return self.name

    def clean(self):
        from .rooms import clean_room

        clean_room(self)


class ImageAttachment(TimestampedModel):
    """A user-uploaded image pinned to any object that makes sense to
    photograph - devices, racks, sites, locations.

    Generic-FK so one model + one upload flow covers every object type. Scoped
    to the parent's tenant, so the same tenant isolation applies; managed
    through each parent's own ``images`` nested endpoint (writes map to
    "change <parent>" via RBAC, so no separate image resource/permission).
    ``object_id`` is a UUID because every attachable model uses a UUID pk."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    tenant = models.ForeignKey(
        Tenant, on_delete=models.CASCADE, related_name="image_attachments"
    )
    content_type = models.ForeignKey(
        "contenttypes.ContentType", on_delete=models.CASCADE
    )
    object_id = models.UUIDField()
    parent = GenericForeignKey("content_type", "object_id")
    image = models.ImageField(upload_to="image-attachments/")
    #: Small JPEG generated at upload so galleries don't download originals
    #: (issue #60). Blank on rows from before the field existed - readers
    #: fall back to the full image.
    thumbnail = models.ImageField(
        upload_to="image-attachments/thumbs/", blank=True, null=True
    )
    name = models.CharField(
        max_length=128, blank=True, default="",
        help_text="Optional caption shown under the image.",
    )
    sort_order = models.PositiveSmallIntegerField(
        default=0, help_text="Display order; lower sorts first."
    )
    #: Recorded at upload so the image list can show dimensions and size
    #: without opening every file on every request. Null on rows written
    #: before the fields existed, and on files PIL cannot parse.
    width = models.PositiveIntegerField(null=True, blank=True)
    height = models.PositiveIntegerField(null=True, blank=True)
    size = models.PositiveBigIntegerField(null=True, blank=True)

    class Meta:
        ordering = ["sort_order", "created_at"]
        indexes = [
            models.Index(fields=["content_type", "object_id", "sort_order"]),
        ]

    def save(self, *args, **kwargs):
        if self.image and not self.thumbnail:
            self._make_thumbnail()
        elif self.image and self.size is None:
            self._read_metadata()
        super().save(*args, **kwargs)

    def _read_metadata(self) -> None:
        """Dimensions + byte size, best-effort (a file PIL can't parse keeps
        nulls and the list simply shows a dash)."""
        import io

        try:
            from PIL import Image as PilImage

            self.image.seek(0)
            data = self.image.read()
            self.image.seek(0)
            self.width, self.height = PilImage.open(io.BytesIO(data)).size
            self.size = len(data)
        except Exception:  # noqa: BLE001 - metadata is a nicety, not a gate
            pass

    def _make_thumbnail(self, size: int = 640) -> None:
        """A bounded JPEG beside the original. Best-effort: an image PIL
        can't parse still uploads fine, it just has no thumb (readers fall
        back to the full file)."""
        import io

        from django.core.files.base import ContentFile

        try:
            from PIL import Image as PilImage

            # Read fully first: PIL's lazy load over the FieldFile wrapper
            # chokes on chunked/partial streams ("broken data stream").
            self.image.seek(0)
            data = self.image.read()
            self.image.seek(0)
            img = PilImage.open(io.BytesIO(data))
            self.width, self.height = img.size
            self.size = len(data)
            img = img.convert("RGB")
            img.thumbnail((size, size))
            buf = io.BytesIO()
            img.save(buf, format="JPEG", quality=82)
            self.thumbnail = ContentFile(
                buf.getvalue(), name=f"{uuid.uuid4().hex}.jpg"
            )
        except Exception:  # noqa: BLE001 - thumbs are an optimisation only
            self.thumbnail = None

    def __str__(self) -> str:
        return self.name or f"Image {self.pk}"


class DocumentCategory(TimestampedModel):
    """An editable, per-tenant catalog of document categories (e.g. "Warranty",
    "Runbook", "Diagram", "Datasheet").

    Ships EMPTY - categories are user-defined (customization-first, zero seed).
    Attaching a category to a :class:`Document` is optional; deleting a category
    nulls its documents' ``category`` rather than removing the documents."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    tenant = models.ForeignKey(
        Tenant, on_delete=models.CASCADE, related_name="document_categories"
    )
    name = models.CharField(max_length=128)
    slug = models.SlugField(max_length=140, blank=True, default="")
    color = models.CharField(
        max_length=7, blank=True, default="",
        help_text="Optional hex swatch (e.g. #2563eb) for the category badge.",
    )

    class Meta:
        ordering = ["name"]
        verbose_name_plural = "document categories"
        constraints = [
            models.UniqueConstraint(
                fields=["tenant", "name"], name="uniq_documentcategory_tenant_name"
            )
        ]

    def __str__(self) -> str:
        return self.name


def _document_path(instance, filename):
    """``documents/<random>/<original name>``. The download keeps the name;
    the random folder means a guessed name reaches nothing (#227)."""
    return f"documents/{uuid.uuid4().hex}/{filename}"


class Document(TimestampedModel):
    """A file OR an external link attached to ANY object (device, rack, site,
    circuit, prefix, …).

    Generic reference by ``object_type`` label (``app.model`` lower, e.g.
    ``api.device``) + ``object_id`` - the same string-label mechanism as
    :class:`audit.models.JournalEntry`, so one model + one flow covers every
    object type without a per-type table. Exactly one of ``file`` / ``url`` is
    set (DB ``CheckConstraint``).

    Files are served **privately** through ``DocumentViewSet.download`` - an auth
    + row/site check runs on every fetch - never a raw ``/media`` URL. External
    links are SSRF-validated on write and swept by the ``document_linkcheck``
    dead-link job.

    ``object_site_id`` is stamped from the target at write time (JournalEntry
    pattern) so row/site RBAC works on this generic table without assuming the
    target has a ``site`` field. ``supersedes`` chains versions: the new upload
    points at the one it replaces."""

    class LinkStatus(models.TextChoices):
        UNKNOWN = "unknown", "Unknown"
        OK = "ok", "OK"
        BROKEN = "broken", "Broken"

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    tenant = models.ForeignKey(
        Tenant, on_delete=models.CASCADE, related_name="documents"
    )
    object_type = models.CharField(
        max_length=64, help_text="Model label, e.g. api.device."
    )
    object_id = models.UUIDField()
    # Site of the target object at write time - row/site RBAC on this generic
    # table without re-fetching the (possibly deleted) object. NULL = no site.
    object_site_id = models.UUIDField(null=True, blank=True, db_index=True)

    name = models.CharField(max_length=255, help_text="Document title.")
    description = models.TextField(blank=True, default="")
    category = models.ForeignKey(
        DocumentCategory, on_delete=models.SET_NULL, null=True, blank=True,
        related_name="documents",
    )
    file = models.FileField(upload_to=_document_path, blank=True, null=True)
    url = models.URLField(max_length=2048, blank=True, default="")
    supersedes = models.ForeignKey(
        "self", on_delete=models.SET_NULL, null=True, blank=True,
        related_name="superseded_by",
    )
    sort_order = models.PositiveIntegerField(default=0)

    # Dead-link tracking, maintained by the document_linkcheck job (URL rows).
    link_status = models.CharField(
        max_length=8, choices=LinkStatus.choices, default=LinkStatus.UNKNOWN
    )
    link_checked_at = models.DateTimeField(null=True, blank=True)
    link_status_code = models.PositiveIntegerField(null=True, blank=True)

    class Meta:
        ordering = ["sort_order", "-created_at"]
        indexes = [
            models.Index(fields=["object_type", "object_id", "sort_order"]),
        ]
        constraints = [
            models.CheckConstraint(
                name="document_exactly_one_of_file_or_url",
                # Exactly one of file / url is set. A cleared FileField can land
                # as NULL or "" depending on how it was unset, so treat both as
                # "no file".
                check=(
                    (
                        models.Q(file__isnull=False)
                        & ~models.Q(file="")
                        & models.Q(url="")
                    )
                    | (
                        ~models.Q(url="")
                        & (models.Q(file__isnull=True) | models.Q(file=""))
                    )
                ),
            ),
        ]

    def __str__(self) -> str:
        return self.name


class VirtualChassis(NumIdMixin, TimestampedModel, CustomFieldsMixin, TaggableMixin):
    """A switch stack (Cisco StackWise, Juniper VC, Aruba VSF, …): several
    physical devices acting as one logical chassis. Each member stays an
    individual Device (own serial, rack position, interfaces) and points back
    here via ``Device.virtual_chassis`` + ``vc_position``/``vc_priority``;
    deleting the chassis nulls the memberships, never the devices."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    tenant = models.ForeignKey(
        Tenant, on_delete=models.CASCADE, related_name="virtual_chassis"
    )
    name = models.CharField(max_length=128)
    domain = models.CharField(
        max_length=64, blank=True, default="",
        help_text="Stack/VC domain identifier, where the platform has one.",
    )
    master = models.ForeignKey(
        Device, on_delete=models.SET_NULL, null=True, blank=True,
        related_name="+",
        help_text="The member acting as stack master, if designated.",
    )
    STACK_TOPOLOGY_CHOICES = [("ring", "Ring"), ("chain", "Chain")]
    stack_topology = models.CharField(
        max_length=8, choices=STACK_TOPOLOGY_CHOICES, default="ring",
        db_default="ring",
        help_text="How the members are cabled: a ring closes back from the last "
                  "member to the first, a chain does not.",
    )
    # Auto-connect (api.stack_cables): Danbyte records the ring derived from
    # member order as real cables and keeps them in step with the members.
    auto_connect_stack = models.BooleanField(
        default=False, db_default=False,
        help_text="Record the stack ports' ring as cables and keep it in sync.",
    )
    auto_connect_power = models.BooleanField(
        default=False, db_default=False,
        help_text="Record the StackPower ports' rings as cables and keep them in sync.",
    )
    description = models.CharField(max_length=255, blank=True, default="")
    comments = models.TextField(blank=True, default="")

    class Meta:
        ordering = ["name"]
        verbose_name_plural = "virtual chassis"
        constraints = [
            models.UniqueConstraint(
                fields=["tenant", "name"], name="uniq_virtualchassis_tenant_name"
            )
        ]

    def __str__(self) -> str:
        return self.name


class AtControllersSite(models.Model):
    """A row that is where its controller is (#570). The site is kept on the
    row, so one whose controller was deleted is still that site's: its own
    people see and repair it, and no other site does. Every save takes the
    controller's; ``api.controller_site`` follows the controller when it
    moves."""

    site = models.ForeignKey(
        Site, on_delete=models.SET_NULL, null=True, blank=True, editable=False,
        related_name="+",
        help_text="The controller's site, kept when the controller is deleted.",
    )

    class Meta:
        abstract = True

    def save(self, *args, **kwargs):
        if self.controller_id is not None:
            self.site_id = self.controller.site_id
            fields = kwargs.get("update_fields")
            if fields is not None and "controller" in fields:
                kwargs["update_fields"] = {*fields, "site"}
        super().save(*args, **kwargs)


class Station(AtControllersSite, NumIdMixin, TimestampedModel, CustomFieldsMixin, TaggableMixin):
    """A PLC station (#570): one controller and the modules beside it in
    slot order - power supply, CPU or interface module, I/O and
    communication modules. Each module stays a Device of its own (serial,
    firmware, placement) and points back here via ``Device.station`` +
    ``station_slot``. Unlike a virtual chassis the modules are no network
    devices: nothing here polls, cables or renames them.

    The station is its controller's: it is at the controller's site, and
    every member is at that site too. Deleting the station releases its
    members; deleting the controller leaves the station without one, at the
    site it was at."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    tenant = models.ForeignKey(
        Tenant, on_delete=models.CASCADE, related_name="stations"
    )
    name = models.CharField(max_length=128)
    controller = models.ForeignKey(
        Device, on_delete=models.SET_NULL, null=True, blank=True,
        related_name="controlled_stations",
        help_text="The CPU or interface module the station is built round.",
    )
    FIRST_SLOT_CHOICES = [(0, "0"), (1, "1")]
    first_slot = models.PositiveSmallIntegerField(
        choices=FIRST_SLOT_CHOICES, default=0, db_default=0,
        help_text="The number of the leftmost slot, as the vendor counts.",
    )
    description = models.CharField(max_length=255, blank=True, default="")
    comments = models.TextField(blank=True, default="")

    class Meta:
        ordering = ["name"]
        constraints = [
            models.UniqueConstraint(
                fields=["tenant", "name"], name="uniq_station_tenant_name"
            )
        ]

    def __str__(self) -> str:
        return self.name


class IoSystem(AtControllersSite, NumIdMixin, TimestampedModel, CustomFieldsMixin, TaggableMixin):
    """The I/O devices one controller talks to over one bus (#570): a
    PROFINET IO system, a PROFIBUS DP master system, an EtherNet/IP or
    Modbus TCP scan list.

    Like a station it is its controller's: it is at the controller's site,
    and so is every I/O device in it. Deleting the controller leaves the
    system, and its device list, at its site without one."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    tenant = models.ForeignKey(
        Tenant, on_delete=models.CASCADE, related_name="io_systems"
    )
    name = models.CharField(max_length=128)
    controller = models.ForeignKey(
        Device, on_delete=models.SET_NULL, null=True, blank=True,
        related_name="io_systems",
        help_text="The CPU or interface module that runs the I/O system.",
    )

    class Protocol(models.TextChoices):
        PROFINET = "profinet", "PROFINET"
        PROFIBUS = "profibus", "PROFIBUS"
        ETHERNET_IP = "ethernet_ip", "EtherNet/IP"
        MODBUS_TCP = "modbus_tcp", "Modbus TCP"
        OTHER = "other", "Other"

    protocol = models.CharField(
        max_length=16, choices=Protocol.choices, default=Protocol.PROFINET,
    )
    number = models.PositiveIntegerField(
        null=True, blank=True,
        help_text="The I/O system's number in the PLC project.",
    )
    description = models.CharField(max_length=255, blank=True, default="")

    class Meta:
        ordering = ["name"]
        verbose_name = "I/O system"

    def __str__(self) -> str:
        return self.name


class IoDevice(TimestampedModel):
    """A device in an I/O system (#570), with the number and the name its
    controller knows it by: the PROFINET device number and name, or the
    PROFIBUS address. A remote station joins by its interface module.

    Read and written with its I/O system's permission; each change is in
    the I/O system's change log (api.signals)."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    io_system = models.ForeignKey(
        IoSystem, on_delete=models.CASCADE, related_name="devices"
    )
    device = models.ForeignKey(
        Device, on_delete=models.CASCADE, related_name="io_memberships"
    )
    device_number = models.PositiveIntegerField(
        null=True, blank=True,
        help_text="PROFINET device number or PROFIBUS address, unique per I/O system.",
    )
    device_name = models.CharField(
        max_length=240, blank=True, default="",
        help_text="PROFINET device name, unique per I/O system.",
    )
    description = models.CharField(max_length=255, blank=True, default="")

    class Meta:
        ordering = ["io_system", "device_number", "device_name"]
        verbose_name = "I/O device"
        constraints = [
            models.UniqueConstraint(
                fields=["io_system", "device"], name="uniq_iodevice_system_device"
            ),
            models.UniqueConstraint(
                fields=["io_system", "device_number"], name="uniq_iodevice_system_number"
            ),
            models.UniqueConstraint(
                "io_system", Lower("device_name"),
                condition=~models.Q(device_name=""),
                name="uniq_iodevice_system_name",
            ),
        ]

    def __str__(self) -> str:
        return f"{self.device} in {self.io_system}"


class VLAN(NumIdMixin, TimestampedModel, CustomFieldsMixin, TaggableMixin):
    """User-defined VLAN. Not VRF-scoped - VLAN IDs are an L2 namespace."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    tenant = models.ForeignKey(
        Tenant, on_delete=models.CASCADE, related_name="vlans"
    )
    # 1-4094 at the API boundary (the serializer picks these validators up);
    # drift reconciliation and scope rules skip anything outside it.
    vlan_id = models.IntegerField(
        validators=[MinValueValidator(1), MaxValueValidator(4094)]
    )
    name = models.CharField(max_length=255)
    site = models.ForeignKey(
        Site, on_delete=models.SET_NULL, null=True, blank=True
    )
    group = models.ForeignKey(
        "VLANGroup",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="vlans",
        help_text="Optional VLAN group - scopes VID uniqueness.",
    )
    zone = models.ForeignKey(
        "Zone",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="vlans",
        help_text="Security zone this segment belongs to (zone-based firewalling).",
    )
    # The VLAN's own display colour (badges, topology rails). Optional - zones
    # stay firewall semantics, never a colour requirement.
    # Active / Reserved / Deprecated, or the tenant's own (#172).
    status = models.ForeignKey(
        "Status", on_delete=models.PROTECT, null=True, blank=True,
        related_name="vlans",
    )
    color = models.CharField(max_length=7, blank=True, default="")
    # The routing table the VLAN's SVI lives in - documentation of the L3
    # side, so a VLAN says which VRF it belongs to before any prefix does.
    vrf = models.ForeignKey(
        VRF, on_delete=models.SET_NULL, null=True, blank=True, related_name="vlans",
        help_text="Optional: the VRF this VLAN's SVI belongs to.",
    )
    description = models.TextField(blank=True)

    class Meta:
        ordering = ["vlan_id"]
        constraints = [
            # A VLAN ID is an L2 namespace, and the namespace is either a
            # group or a site - never the whole tenant. Kyiv VLAN 105 and
            # Warsaw VLAN 105 are different broadcast domains that happen to
            # share a number, and refusing the second one was wrong (#159).
            #
            # Grouped: the group is the namespace, across every site it
            # spans - that is what a group is for.
            models.UniqueConstraint(
                fields=["tenant", "group", "vlan_id"],
                condition=models.Q(group__isnull=False),
                name="uniq_vlan_group_vid",
            ),
            # Ungrouped: the site is the namespace. nulls_distinct=False
            # makes the site-less bucket behave like a real value, so VLANs
            # with no site at all stay unique per tenant.
            models.UniqueConstraint(
                fields=["tenant", "site", "vlan_id"],
                condition=models.Q(group__isnull=True),
                nulls_distinct=False,
                name="uniq_vlan_site_vid",
            ),
        ]

    def __str__(self) -> str:
        return f"VLAN {self.vlan_id}: {self.name}"


# ─── Prefix / IPAddress (VRF-scoped) ──────────────────────────────────────


_UNSET = object()  # "we didn't look" - distinct from a real NULL vrf


def _include_update_field(kwargs: dict, field: str) -> None:
    """Make a field a ``save()`` derives survive a scoped write.

    ``save(update_fields=[...])`` writes *only* the listed columns, so a value a
    ``save()`` override computes is silently dropped unless the override adds
    itself to the list. Callers can't be expected to know which columns are
    derived, so the override owns that. A save with no ``update_fields`` writes
    everything and needs nothing done.
    """
    fields = kwargs.get("update_fields")
    if fields is None:
        return
    fields = set(fields)
    fields.add(field)
    kwargs["update_fields"] = fields


class Prefix(NumIdMixin, TimestampedModel, CustomFieldsMixin, TaggableMixin):
    """An IP prefix (CIDR), scoped to a (tenant, VRF) pair.

    Same CIDR is allowed in different VRFs - that's the whole point. The
    unique constraint uses ``nulls_distinct=False`` so a NULL vrf (= Global)
    behaves like a real value for uniqueness, not as "anything goes".
    """


    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    tenant = models.ForeignKey(
        Tenant, on_delete=models.CASCADE, related_name="prefixes"
    )
    vrf = models.ForeignKey(
        VRF,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="prefixes",
        help_text="Routing context. NULL = Global VRF.",
    )
    cidr = models.CharField(
        max_length=43, help_text="e.g. 10.0.10.0/24 or 2001:db8:1::/64"
    )
    status = models.ForeignKey(
        "Status", on_delete=models.PROTECT, null=True, blank=True,
        related_name="prefixes",
    )
    gateway = models.GenericIPAddressField(blank=True, null=True)
    vlan = models.ForeignKey(
        VLAN, on_delete=models.SET_NULL, null=True, blank=True, related_name="prefixes"
    )
    site = models.ForeignKey(
        Site, on_delete=models.SET_NULL, null=True, blank=True, related_name="prefixes"
    )
    role = models.ForeignKey(
        "PrefixRole", on_delete=models.SET_NULL, null=True, blank=True,
        related_name="prefixes",
        help_text="What the block is for (IT, OT, ...). Global, or local to "
        "the prefix's own site.",
    )
    location = models.ForeignKey(
        "Location", on_delete=models.SET_NULL, null=True, blank=True,
        related_name="prefixes",
        help_text="Location this range belongs to. Sets the prefix's site to the "
        "location's site automatically.",
    )
    auto_assign_site = models.BooleanField(
        default=False,
        help_text="When on, IPs created in this prefix inherit the prefix's site "
        "(so site-scoped users/filters pick them up).",
    )
    description = models.TextField(blank=True)
    allocate_from_ranges = models.BooleanField(
        default=False,
        help_text="Only the IP ranges inside this prefix are allocatable: next "
        "available, free rows, pools and utilisation come from them, and a new "
        "address outside every range is refused. For a provider handing out a "
        "slice of a subnet that isn't yours.",
    )
    auto_gateway = models.BooleanField(
        default=True, db_default=True,
        help_text="Let the site's gateway policy create a gateway address in "
        "this prefix when it is created. Off for loopback blocks, point-to-point "
        "links and other prefixes that have no gateway.",
    )
    auto_discover = models.BooleanField(
        default=False,
        help_text="Opt in to periodic ICMP discovery - responders not yet "
        "recorded are auto-created as IPs (see monitoring settings).",
    )
    #: Never contacted by built-in discovery (#451 decision 9), for every address
    #: inside it, whatever a profile's scope says. Deny subnets apply on top.
    scan_exempt = models.BooleanField(
        "exempt from discovery", default=False, db_default=False,
        help_text="Built-in discovery never contacts it.",
    )
    last_discovered_at = models.DateTimeField(
        null=True, blank=True,
        help_text="Last time discovery swept this prefix. Engine-set; gates the "
        "discovery interval.",
    )

    class Meta:
        ordering = ["cidr"]
        constraints = [
            models.UniqueConstraint(
                fields=["tenant", "vrf", "cidr"],
                nulls_distinct=False,
                name="uniq_prefix_tenant_vrf_cidr",
            )
        ]
        indexes = [
            models.Index(fields=["tenant", "status"]),
            models.Index(fields=["tenant", "site"]),
            models.Index(fields=["tenant", "vrf"]),
            # Containment (``cidr::inet <<= x``, ``>>=``): the aggregate
            # list's coverage, contained_in, the space map and search (#484).
            # The expression is the queries' ``cidr::inet`` cast exactly
            # (OpClass is an index wrapper - see ApiConfig.ready).
            GistIndex(
                OpClass(Cast("cidr", models.GenericIPAddressField()), name="inet_ops"),
                name="prefix_cidr_inet_gist",
            ),
        ]

    def __str__(self) -> str:
        return self.cidr

    def clean(self):
        # Model-level so every full_clean() path is covered - the CSV bulk
        # importer deliberately bypasses DRF serializers, and without this a
        # spreadsheet with a maskless address recreated the #47 ghost prefix.
        # The serializer keeps its richer, field-specific messages for the API.
        super().clean()
        from django.core.exceptions import ValidationError

        raw = (self.cidr or "").strip()
        if "/" not in raw:
            raise ValidationError(
                {"cidr": "Include a prefix length in CIDR notation, "
                         "e.g. 10.0.10.0/24 or 2001:db8:1::/64."}
            )
        try:
            self.cidr = str(ipaddress.ip_network(raw, strict=True))
        except ValueError as exc:
            raise ValidationError({"cidr": f"Not a valid prefix: {exc}."}) from None
        if self.role_id:
            err = prefix_role_error(
                self.role, self.tenant_id, final_prefix_site(self.location, self.site_id))
            if err:
                raise ValidationError({"role": err})

    def save(self, *args, **kwargs):
        # A location implies its site - keep the prefix's site in sync so
        # site-scoped queries (and auto_assign_site) have a single source.
        self.site_id = final_prefix_site(self.location, self.site_id)
        # Every checked write refuses another site's local role. A save that
        # checks nothing (the NetBox import, or a location that moved under
        # the prefix) drops it rather than carry it to the wrong site.
        if self.role_id and self.role.owning_site_id not in (None, self.site_id):
            self.role = None
            if kwargs.get("update_fields") is not None:
                kwargs["update_fields"] = {*kwargs["update_fields"], "role"}
        # The prefix owns the routing context, and its addresses and ranges
        # denormalise it. Those rows only re-derive it on their own save, so
        # moving a prefix between VRFs would otherwise strand every child in
        # the old one - invisible, and wrong for every VRF-filtered query.
        previous_vrf_id = _UNSET
        if not self._state.adding:
            was = Prefix.objects.filter(pk=self.pk).values("vrf_id").first()
            if was is not None:
                previous_vrf_id = was["vrf_id"]
        super().save(*args, **kwargs)
        if previous_vrf_id is not _UNSET and previous_vrf_id != self.vrf_id:
            # Bulk, deliberately: this is a derived column following its parent,
            # not an edit of its own. The prefix's change log records the move.
            self.ip_addresses.update(vrf_id=self.vrf_id)
            self.ip_ranges.update(vrf_id=self.vrf_id)

    @property
    def network(self):
        try:
            return ipaddress.ip_network(self.cidr, strict=False)
        except (ValueError, TypeError):
            return None

    @property
    def family(self):
        n = self.network
        return n.version if n else None

    @property
    def is_enumerable(self) -> bool:
        """Cheap+meaningful to enumerate this prefix's hosts (≤ the cap)."""
        return is_enumerable(self.network)

    @property
    def utilisation_pct(self):
        return self.utilisation_with(None)

    def utilisation_with(self, used):
        """Utilisation with the address count supplied (a list page annotates
        it once for the page); ``None`` counts it here."""
        # ``status`` is a Status FK (post-0047), not the old enum string - compare
        # the slug. The bare ``== "container"`` here was always False after the
        # migration, so container prefixes reported a bogus utilisation %.
        if self.status_id and self.status.slug == "container":
            return None
        n = self.network
        if n is None:
            return None
        # Allocating from ranges: the ranges are the managed space, whatever
        # the network's size - a /64 with a four-address range reports it
        # (#382), the same figures as the allocation block.
        if self.allocate_from_ranges:
            summary = self.allocation_summary()
            if not summary or summary["size"] == 0:
                return None
            return min(100, int(round(100 * summary["used"] / summary["size"])))
        # IPv6 % is only meaningful for small (enumerable) prefixes - a /64 is
        # forever ~0%, which is noise, so leave it blank (UI shows nothing).
        if n.version == 6 and not is_enumerable(n):
            return None
        # The same host count next available walks (#382).
        capacity = usable_host_count(n)
        if capacity == 0:
            return None
        if used is None:
            used = self.ip_addresses.count()
        return min(100, int(round(100 * used / capacity)))

    # ── Allocation from ranges ────────────────────────────────────────────
    # A provider hands out .61-.67 of a /24 that isn't yours. With
    # ``allocate_from_ranges`` on, the ranges under the prefix ARE its
    # allocatable space: next available, free rows, pools and utilisation come
    # from them, and the IP serializer refuses an address outside every range.
    # DHCP exclusions are carved OUT of a pool, so they never count as one.

    def allocation_ranges(self):
        """The ranges this prefix allocates from, in address order."""
        return (
            self.ip_ranges.filter(dhcp_exclusions__isnull=True)
            .order_by("start_address")
        )

    def allocation_spans(self, ranges=None) -> list[tuple[int, int]]:
        """``[(start, end)]`` as ints for every well-formed allocation range
        of this prefix's family. Empty when the option is off. ``ranges``:
        its allocation ranges, when they are read already.

        Ranges are clipped to the prefix and merged where they overlap
        (#379): new ranges can't do either, but rows saved before that check
        must not make next available offer an address twice, or one the
        prefix can't hold."""
        if not self.allocate_from_ranges:
            return []
        net = self.network
        lo = int(net.network_address) if net is not None else None
        hi = int(net.broadcast_address) if net is not None else None
        out: list[tuple[int, int]] = []
        for rng in self.allocation_ranges() if ranges is None else ranges:
            s, e = rng._start_ip, rng._end_ip
            if s is None or e is None or s.version != e.version or int(e) < int(s):
                continue
            start, end = int(s), int(e)
            if net is not None:
                if s.version != net.version:
                    continue
                start, end = max(start, lo), min(end, hi)
                if end < start:
                    continue
            out.append((start, end))
        return merge_spans(out)

    def in_allocation(self, address: str) -> bool:
        """Whether ``address`` falls inside one of the allocation ranges."""
        try:
            n = int(ipaddress.ip_address(address))
        except ValueError:
            return False
        return any(s <= n <= e for s, e in self.allocation_spans())

    def allocation_summary(self) -> dict | None:
        """``{size, used, free, ranges}`` for the allocation ranges, or
        ``None`` when the prefix allocates from its whole network. ``used``
        counts this prefix's IPs that sit inside a range."""
        if not self.allocate_from_ranges:
            return None
        spans = self.allocation_spans()
        size = sum(e - s + 1 for s, e in spans)
        used = 0
        if spans:
            for raw in self.ip_addresses.values_list("ip_address", flat=True):
                try:
                    n = int(ipaddress.ip_address(raw))
                except ValueError:
                    continue
                if any(s <= n <= e for s, e in spans):
                    used += 1
        return {
            "size": size,
            "used": used,
            "free": max(0, size - used),
            "ranges": [
                {
                    "id": str(r.id),
                    "start_address": r.start_address,
                    "end_address": r.end_address,
                }
                for r in self.allocation_ranges()
            ],
        }


class IPAddress(NumIdMixin, TimestampedModel, CustomFieldsMixin, TaggableMixin):
    """An individual IP address.

    ``vrf`` is denormalised from the parent prefix so the unique constraint
    can be enforced at the DB level: same IP can exist in different VRFs.

    ``status`` and ``role`` are tenant-managed catalogs - see Status and
    IPRole. Gateway semantics use ``role.is_gateway`` so users can rename
    the role to match their org's vocabulary without losing behaviour.
    """

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    tenant = models.ForeignKey(
        Tenant, on_delete=models.CASCADE, related_name="ip_addresses"
    )
    vrf = models.ForeignKey(
        VRF,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="ip_addresses",
    )
    # A bare host address, never ``address/length``: the length lives in
    # mask_length (or the prefix). HostAddressField drops a mask on every write.
    ip_address = HostAddressField()
    prefix = models.ForeignKey(
        Prefix, on_delete=models.CASCADE, related_name="ip_addresses"
    )
    site = models.ForeignKey(
        Site, on_delete=models.SET_NULL, null=True, blank=True,
        related_name="ip_addresses",
        help_text="Site this IP belongs to. Auto-filled from the prefix when the "
        "prefix has 'assign IPs to site' on; otherwise set/cleared by hand.",
    )
    status = models.ForeignKey(
        "Status",
        on_delete=models.PROTECT,
        related_name="ips",
        null=True,
        blank=False,
        help_text="Operational status - pick from your tenant's status catalog.",
    )
    role = models.ForeignKey(
        "IPRole",
        on_delete=models.SET_NULL,
        related_name="ips",
        null=True,
        blank=True,
        help_text="Optional functional role (gateway, VIP, loopback, …).",
    )
    description = models.TextField(blank=True)
    reservation_note = models.CharField(
        max_length=200,
        blank=True,
        default="",
        help_text=("Short free-text note shown on hover. Statuses with "
                   "``requires_note=True`` (e.g. Reserved) demand this."),
    )
    assigned_device = models.ForeignKey(
        "Device",
        on_delete=models.SET_NULL,
        related_name="ip_addresses",
        null=True, blank=True,
        help_text=("Device this IP lives on. Setting it makes the IP show up "
                   "on the device detail page and lets the device pick this "
                   "IP as its primary management address."),
    )
    assigned_interface = models.ForeignKey(
        "Interface",
        on_delete=models.SET_NULL,
        related_name="ip_addresses",
        null=True, blank=True,
        help_text=("Specific interface this IP is bound to. Setting it also "
                   "keeps assigned_device in sync with the interface's device."),
    )
    # Virtual-machine assignment - the VM analogue of assigned_device/interface.
    assigned_vm = models.ForeignKey(
        "VirtualMachine",
        on_delete=models.SET_NULL,
        related_name="ip_addresses",
        null=True, blank=True,
    )
    assigned_vm_interface = models.ForeignKey(
        "VMInterface",
        on_delete=models.SET_NULL,
        related_name="ip_addresses",
        null=True, blank=True,
        help_text="Specific VM interface this IP is bound to.",
    )
    # ─── L2 edge (access switch/port this IP is reached THROUGH) ──────────
    # Distinct from assigned_device/interface (the IP's own L3 host port). This
    # records which access switch + physical port the host sits behind - set
    # manually, via API, or accepted from an SNMP ARP+MAC-table suggestion.
    switch = models.ForeignKey(
        "Device",
        on_delete=models.SET_NULL,
        related_name="+",
        null=True, blank=True,
        help_text=("Access switch this IP is reached through (the device that "
                   "owns the switch port). Its virtual chassis, if any, is "
                   "derived from the device."),
    )
    switch_interface = models.ForeignKey(
        "Interface",
        on_delete=models.SET_NULL,
        related_name="+",
        null=True, blank=True,
        help_text=("Physical switch port this IP is behind. Setting it keeps "
                   "`switch` in sync with the port's device."),
    )
    mac_address = models.CharField(
        max_length=17, blank=True,
        help_text=("Hardware address paired with this IP - e.g. a DHCP "
                   "reservation. Independent of the interface's own MAC."),
    )
    dns_name = models.CharField(
        max_length=255, blank=True, default="",
        help_text=("Hostname / DNS name for this address (its PTR record). "
                   "Auto-filled by reverse-DNS monitoring when enabled."),
    )
    mask_length = models.PositiveSmallIntegerField(
        null=True, blank=True,
        help_text=("Prefix length the address is configured with on its "
                   "interface when it differs from the containing prefix - a "
                   "/31 link inside an aggregate. Empty = the prefix's length."),
    )
    last_seen = models.DateTimeField(
        null=True, blank=True,
        help_text=("Last time monitoring observed this IP reachable (up or "
                   "degraded). Set by the check engine; read-only in the UI."),
    )
    discovered = models.BooleanField(
        default=False,
        help_text=("Auto-created by subnet discovery (vs. entered by a user). "
                   "Only discovered IPs are eligible for stale auto-cleanup."),
    )
    flap_exclude = models.BooleanField(
        default=False,
        help_text=("Exclude this IP from the flapping monitor - for a known "
                   "noisy host you don't want flagged."),
    )
    # Monitoring exclusion and the availability reset. Written only through
    # their monitoring endpoints (monitoring.exclusion / monitoring.counting),
    # which park the checks, write the change log and journal, and refresh
    # SLA figures - a plain PATCH could do none of that. The *_by fields keep
    # the username, like ChangeLogEntry.user_name: it survives the user.
    # The NOT NULL columns also carry a database default (api 0184): a
    # process still on the release before 0183 inserts addresses without
    # naming them, and must not fail while an upgrade is in flight.
    #: Never contacted by built-in discovery (#451 decision 9), whatever a
    #: profile's scope says. Deny subnets apply on top.
    scan_exempt = models.BooleanField(
        "exempt from discovery", default=False, db_default=False,
        help_text="Built-in discovery never contacts it.",
    )
    monitoring_excluded = models.BooleanField(
        "excluded from monitoring", default=False, db_default=False,
        help_text=("Every check on this address is parked: nothing runs, no "
                   "alerts, and the time off is not counted as availability."),
    )
    monitoring_excluded_at = models.DateTimeField(null=True, blank=True)
    monitoring_excluded_by = models.CharField(
        max_length=150, blank=True, default="", db_default="")
    monitoring_excluded_reason = models.CharField(
        max_length=200, blank=True, default="", db_default="")
    availability_since = models.DateTimeField(
        "availability counts from", null=True, blank=True,
        help_text=("Uptime, SLA and availability for this address count from "
                   "here. Earlier history is kept but not counted."),
    )
    availability_reset_at = models.DateTimeField(null=True, blank=True)
    availability_reset_by = models.CharField(
        max_length=150, blank=True, default="", db_default="")
    availability_reset_reason = models.CharField(
        max_length=200, blank=True, default="", db_default="")

    class Meta:
        ordering = ["ip_address"]
        constraints = [
            models.UniqueConstraint(
                fields=["tenant", "vrf", "ip_address"],
                nulls_distinct=False,
                name="uniq_ip_tenant_vrf_addr",
            )
        ]
        # The list filters (status, role, site) and the case-insensitive
        # DNS-name lookup each walked the whole table at a few hundred
        # thousand addresses (#186). The Upper index matches ``iexact``.
        indexes = [
            # The MAC list's key (#527): its summary rows are matched to
            # the rows carrying a MAC by it.
            models.Index(Lower(Trim("mac_address")), condition=~models.Q(mac_address=""),
                         name="ip_mac_key_idx"),
            models.Index(fields=["tenant", "status"], name="ip_tenant_status_idx"),
            models.Index(fields=["tenant", "role"], name="ip_tenant_role_idx"),
            models.Index(fields=["tenant", "site"], name="ip_tenant_site_idx"),
            # The list's default order within a tenant: a page reads 50 rows
            # in index order instead of sorting the whole tenant (#339).
            models.Index(fields=["tenant", "ip_address"], name="ip_tenant_addr_idx"),
            # The dashboard's newest addresses: eight rows from the index,
            # not a sort of every address in the tenant.
            models.Index(fields=["tenant", "-created_at"], name="ip_tenant_created_idx"),
            models.Index(
                "tenant", Upper("dns_name"), name="ip_tenant_dns_upper_idx"
            ),
            # Both sets are tiny next to the table; the figures and counts
            # that leave them out read them on every request.
            models.Index(
                fields=["tenant", "availability_since"],
                condition=models.Q(availability_since__isnull=False),
                name="ip_counted_from_idx",
            ),
            models.Index(
                fields=["tenant"], condition=models.Q(monitoring_excluded=True),
                name="ip_mon_excluded_idx",
            ),
        ]

    def __str__(self) -> str:
        return self.ip_address

    @property
    def prefix_length(self) -> int | None:
        """The length the address is configured with: its own ``mask_length``
        when set, else the containing prefix's. None outside any prefix."""
        if self.mask_length is not None:
            return self.mask_length
        if self.prefix_id:
            return int(str(self.prefix.cidr).split("/")[-1])
        return None

    @property
    def cidr(self) -> str | None:
        """``address/length`` as it goes on an interface, or None."""
        n = self.prefix_length
        return f"{self.ip_address}/{n}" if n is not None else None

    def save(self, *args, **kwargs):
        # An address written as ``10.0.0.1/31`` (a shell, a trusted script, a
        # sync) stores the bare host - the field drops the mask anyway - and
        # its length becomes mask_length when it differs from the prefix's;
        # one equal to the prefix's leaves it empty. A mask_length given on
        # create wins. On an update the address's length replaces the stored
        # one: a loaded value can't be told from one set for this save.
        fields = kwargs.get("update_fields")
        if fields is None or "ip_address" in fields:
            host, length = split_host_mask(self.ip_address)
            if length is not None:
                self.ip_address = host
                if not (self._state.adding and self.mask_length is not None):
                    net = self.prefix.network if self.prefix_id else None
                    same = net is not None and length == net.prefixlen
                    self.mask_length = None if same else length
                    _include_update_field(kwargs, "mask_length")
        # Always keep vrf in sync with the parent prefix - including on a
        # scoped save(update_fields=…), which would otherwise drop it.
        if self.prefix_id and self.vrf_id != self.prefix.vrf_id:
            self.vrf_id = self.prefix.vrf_id
            _include_update_field(kwargs, "vrf")
        if self.prefix_id and self.tenant_id != self.prefix.tenant_id:
            self.tenant_id = self.prefix.tenant_id
        # Binding to an interface implies its device.
        if self.assigned_interface_id:
            self.assigned_device_id = self.assigned_interface.device_id
        # A switch port implies the switch (the port's device).
        if self.switch_interface_id:
            self.switch_id = self.switch_interface.device_id
        # Auto-assign site from the prefix when the prefix opts in and the IP
        # doesn't already carry an explicit site.
        if (
            self.site_id is None
            and self.prefix_id
            and self.prefix.auto_assign_site
            and self.prefix.site_id
        ):
            self.site_id = self.prefix.site_id
        super().save(*args, **kwargs)


# ─── IP roles + statuses (user-managed, tenant-scoped) ───────────────────


class _LabeledChoice(TimestampedModel):
    """Shared base for tenant-managed labelled-choice catalogs.

    IPRole and Status both follow the same shape - an operator-defined
    list of values per tenant, each with a color + ordering weight. The
    class is abstract so each child gets its own table + uniqueness scope.

    Honouring CLAUDE.md's "zero pre-filled data" rule: Danbyte ships these
    *tables* but populates them per-tenant in the migration with only the
    rows that tenant's existing IPs were actually using.
    """

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    tenant = models.ForeignKey(Tenant, on_delete=models.CASCADE)
    name = models.CharField(max_length=64)
    slug = models.SlugField(max_length=80)
    color = models.CharField(max_length=7, blank=True, default="")
    description = models.TextField(blank=True)
    weight = models.PositiveIntegerField(
        default=100,
        help_text="Lower weights sort first in dropdowns and lists.",
    )
    owning_site = models.ForeignKey(
        "Site", on_delete=models.SET_NULL, null=True, blank=True,
        related_name="+",
        help_text="Set = local to that site (enhanced site separation); "
        "empty = global to the tenant.",
    )

    class Meta:
        abstract = True
        ordering = ["weight", "name"]

    def __str__(self) -> str:
        return self.name

    @property
    def text_color(self) -> str:
        """Black or white text picked from sRGB luminance - same helper Tag uses."""
        if not self.color:
            return ""
        h = self.color.lstrip("#")
        if len(h) != 6:
            return "#fff"
        try:
            r, g, b = int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16)
        except ValueError:
            return "#fff"
        luminance = (0.299 * r + 0.587 * g + 0.114 * b) / 255
        return "#000" if luminance > 0.6 else "#fff"


class IPRole(_LabeledChoice):
    """User-defined functional role for an IPAddress.

    ``is_gateway`` flags the role that drives the prefix gateway autospawn
    flow. At most one role per tenant should be flagged.

    ``is_virtual`` flags VIPs / shared addresses (HSRP / VRRP standby groups,
    anycast). The pattern: 2 physical interface IPs (real, often coloured
    amber) + 1 shared VIP (virtual, often coloured emerald). Marking a role
    virtual lets the UI hint at this triplet visually.
    """

    is_gateway = models.BooleanField(
        default=False,
        help_text=("Mark IPs with this role as the parent prefix's gateway, "
                   "and use it for the gateway autospawn flow on prefix create."),
    )
    is_virtual = models.BooleanField(
        default=False,
        help_text=("Flag this role as a virtual / shared address "
                   "(HSRP / VRRP VIP, anycast). UI hints distinguish virtual "
                   "VIPs from physical interface IPs."),
    )
    icon = models.CharField(
        max_length=64,
        blank=True,
        default="",
        help_text=("Lucide-style icon name shown inside the role chip. "
                   "Pick from the registry (crown, router, shield-check, …); "
                   "unknown names are silently ignored."),
    )

    class Meta(_LabeledChoice.Meta):
        constraints = [
            models.UniqueConstraint(fields=["tenant", "slug"],
                                    name="uniq_iprole_tenant_slug"),
        ]


class PrefixRole(_LabeledChoice):
    """What a block of address space is for at a site (IT, OT, Management,
    Guest, ...): the label of a site's address plan.

    Global to the tenant, or local to one site (``owning_site``, enhanced
    site separation). A prefix may only carry a global role or one local to
    its own site (``Prefix.clean``). No rows are seeded.
    """

    class Meta(_LabeledChoice.Meta):
        constraints = [
            models.UniqueConstraint(fields=["tenant", "slug"],
                                    name="uniq_prefixrole_tenant_slug"),
        ]


def final_prefix_site(location, site_id):
    """The site a prefix ends up at: its location's, else its own."""
    if location is not None and location.site_id:
        return location.site_id
    return site_id


def location_move_error(location, site_id) -> str | None:
    """Why ``location`` may not move to ``site_id``, or None. Its prefixes
    follow it to the new site, where another site's local role is not
    allowed."""
    if location.pk is None or site_id is None:
        return None
    was = Location.objects.filter(pk=location.pk).values_list("site_id", flat=True).first()
    if was is None or was == site_id:
        return None
    stuck = (
        Prefix.objects.filter(location_id=location.pk, role__owning_site__isnull=False)
        .exclude(role__owning_site_id=site_id).exists()
    )
    return "Prefixes here carry a role local to another site." if stuck else None


def prefix_role_error(role, tenant_id, site_id) -> str | None:
    """Why ``role`` may not label a prefix of ``tenant_id`` at ``site_id``,
    or None: a role must be the tenant's, and global or local to the
    prefix's own site."""
    if role is None:
        return None
    if role.tenant_id != tenant_id:
        return "Not a prefix role of this tenant."
    if role.owning_site_id is not None and role.owning_site_id != site_id:
        return f"{role.name} is local to another site."
    return None


class Status(_LabeledChoice):
    """User-defined operational status, shared across object types.

    One catalog of coloured statuses per tenant. ``available_to`` lists the
    object-type slugs a status can be used on (validated against
    ``STATUSABLE_MODEL_VALUES``), and ``default_for`` lists the slugs for which
    this status is the default applied on create (≤1 default per type). So a
    single "Active" row can serve IPs, devices, prefixes, … with one colour.

    IP-specific flags: ``is_available`` counts the status as "free to assign"
    in per-prefix utilisation accounting; ``requires_note`` makes the IP form
    force a ``reservation_note`` when picked. They're harmless on other types.
    """

    available_to = models.JSONField(
        default=list,
        blank=True,
        help_text="Object-type slugs this status can be used on (see STATUSABLE_MODELS).",
    )
    default_for = models.JSONField(
        default=list,
        blank=True,
        help_text="Object-type slugs for which this status is the default (≤1 per type).",
    )
    is_available = models.BooleanField(
        default=False,
        help_text=("Counts this status as 'free' in utilisation maths and the "
                   "Show-available toggle (IP addresses)."),
    )
    requires_note = models.BooleanField(
        default=False,
        help_text=("Picking this status on an IP forces the operator to fill "
                   "in the reservation_note field - used so e.g. 'Reserved' "
                   "always carries the who/why on hover."),
    )
    suppresses_alerts = models.BooleanField(
        default=False,
        help_text=("While a maintenance/outage event carries this status, "
                   "monitoring alerts for its impacted devices are silenced "
                   "(maintenance & outage events)."),
    )
    is_closed = models.BooleanField(
        default=False,
        help_text=("Marks the workflow as finished - a closed maintenance/"
                   "outage event leaves the open list, the calendar's open "
                   "count, and releases its silence."),
    )
    is_planned = models.BooleanField(
        default=False,
        db_default=False,
        help_text=("Marks the status as planned work, not yet built - a cable "
                   "in it draws as a planned run (long dash) on floor plans."),
    )
    pauses_checks = models.BooleanField(
        default=False,
        db_default=False,
        help_text=("A planned status whose devices are not monitored: checks "
                   "on their addresses are skipped and raise no alerts, as "
                   "for equipment on its way (docs/features/deliveries.md)."),
    )
    excludes_capacity = models.BooleanField(
        default=False,
        help_text=("Ports carrying this status don't count as capacity in "
                   "port utilization - the hardware isn't there (interface "
                   "'Not present' / 'Decommissioning')."),
    )
    monitoring_state = models.CharField(
        max_length=8,
        blank=True,
        default="",
        help_text=(
            "The monitoring check state this status speaks for - blank means "
            "it is not a monitoring status. Set, and the status replaces that "
            "state's shipped name and colour wherever monitoring is shown, and "
            "becomes pickable where a check state is (a Zabbix severity map, "
            "say). A check still records one of the six states, so at most one "
            "status per tenant may claim each."
        ),
    )

    class Meta(_LabeledChoice.Meta):
        verbose_name_plural = "statuses"
        constraints = [
            models.UniqueConstraint(fields=["tenant", "slug"],
                                    name="uniq_status_tenant_slug"),
            # One status per check state: a CheckState stores the state, not
            # the status, so two claimants would be indistinguishable after
            # ingest and the badge would have to guess.
            models.UniqueConstraint(
                fields=["tenant", "monitoring_state"],
                condition=~models.Q(monitoring_state=""),
                name="uniq_status_tenant_monitoring_state",
            ),
        ]

    def clean(self):
        super().clean()
        from django.core.exceptions import ValidationError

        from .status_registry import STATUSABLE_MODEL_VALUES

        bad = [m for m in (self.available_to or []) if m not in STATUSABLE_MODEL_VALUES]
        if bad:
            raise ValidationError(
                {"available_to": f"Unknown object type(s): {', '.join(bad)}"}
            )
        not_in = [m for m in (self.default_for or []) if m not in (self.available_to or [])]
        if not_in:
            raise ValidationError(
                {"default_for": f"Must be a subset of available_to: {', '.join(not_in)}"}
            )
        if self.monitoring_state:
            from .status_registry import MONITORING_STATE_VALUES

            if self.monitoring_state not in MONITORING_STATE_VALUES:
                raise ValidationError(
                    {"monitoring_state": f"Unknown check state: {self.monitoring_state}"}
                )


class SensitivityLabel(NumIdMixin, TimestampedModel):
    """A sensitivity label (Public, Internal, Confidential…): an editable
    tenant catalog a PDF report can be marked with, shown on its cover and in
    every page's header and footer. Coloured like a status, with an optional
    Lucide icon. ``is_default`` names the label a new report starts with; at
    most one per tenant. A small starter set is seeded once per tenant
    (``api/sensitivity.py``); every row is the tenant's to edit or delete."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    tenant = models.ForeignKey(
        Tenant, on_delete=models.CASCADE, related_name="sensitivity_labels"
    )
    name = models.CharField(max_length=64)
    slug = models.SlugField(max_length=80)
    color = models.CharField(max_length=7, blank=True, default="")
    icon = models.CharField(
        max_length=64,
        blank=True,
        default="",
        help_text="Lucide icon name (e.g. shield, lock, eye-off).",
    )
    description = models.TextField(blank=True, default="")
    weight = models.PositiveIntegerField(
        default=100,
        db_default=100,
        help_text="Lower weights sort first in dropdowns and lists.",
    )
    is_default = models.BooleanField(
        default=False,
        db_default=False,
        help_text="New reports start with this label. At most one per tenant.",
    )

    class Meta:
        ordering = ["weight", "name"]
        constraints = [
            models.UniqueConstraint(
                fields=["tenant", "slug"], name="uniq_sensitivitylabel_tenant_slug"
            ),
            models.UniqueConstraint(
                fields=["tenant"],
                condition=models.Q(is_default=True),
                name="uniq_sensitivitylabel_tenant_default",
            ),
        ]

    def __str__(self) -> str:
        return self.name

    @property
    def text_color(self) -> str:
        """Black or white text on the label's colour, as statuses pick it."""
        return _LabeledChoice.text_color.fget(self)


class Zone(_LabeledChoice, CustomFieldsMixin, TaggableMixin):
    """A security zone - models zone-based firewalling (Palo Alto style).

    User-defined per tenant, zero pre-filled. A VLAN may link to a zone
    (``VLAN.zone``) so "which zone is this segment in?" is answerable from the
    VLAN itself; firewall policy modelling can build on the same rows later.
    Inherits name/slug/color/weight (+ owning_site for enhanced site
    separation) from the labelled-choice base.
    """

    class Meta(_LabeledChoice.Meta):
        constraints = [
            models.UniqueConstraint(fields=["tenant", "slug"],
                                    name="uniq_zone_tenant_slug"),
        ]


# ─── Interface / Cable (not VRF-scoped) ───────────────────────────────────


class Interface(TimestampedModel, CustomFieldsMixin, TaggableMixin):
    """A network interface on a device. Tenant scope is inherited via device."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    device = models.ForeignKey(
        Device, on_delete=models.CASCADE, related_name="interfaces"
    )
    # The installed module that created this interface (#333). Null for the
    # device's own interfaces. Removing the module - directly, through its
    # bay, or by changing its type - removes exactly these.
    # Set only by install/reinstall: not editable through forms or imports,
    # and never carried into a clone (#367).
    module = models.ForeignKey(
        "Module", on_delete=models.CASCADE, null=True, blank=True,
        related_name="interfaces", editable=False,
        help_text="Installed module that created this interface; null for "
                  "the device's own interfaces.",
    )
    # The module interface template this interface was stamped from, so a
    # bay move or type change can follow it even after a rename (#366).
    module_template = models.ForeignKey(
        "ModuleInterfaceTemplate", on_delete=models.SET_NULL, null=True,
        blank=True, related_name="+", editable=False,
    )
    name = models.CharField(max_length=64)
    # The real-world name when it differs from the (template-matching) name -
    # a panel keeps generic "Port 1..N" ports so photo markers resolve, and
    # the label carries what's actually printed on it ("X1-P1").
    label = models.CharField(max_length=64, blank=True, default="")
    # Stable marker identity (#photo-ports): frozen from the template name
    # at materialization, matched FIRST by photo markers - so the visible
    # name can be renamed freely and placed ports keep resolving.
    marker_key = models.CharField(max_length=64, blank=True, default="")
    snmp_name = models.CharField(
        max_length=128, blank=True, default="",
        help_text="What the agent calls this interface over SNMP (ifName / "
        "ifDescr) when it differs from the label - e.g. the port silkscreened "
        "'Ethernet 1' reporting as 'eth0'. Set it and discovery stops "
        "reporting the pair as both new and missing.",
    )
    snmp_ignore = models.BooleanField(
        default=False,
        help_text="Exclude this interface from SNMP drift. For ports the "
        "polled agent can never report - silkscreened ports a BMC doesn't "
        "see, out-of-band jacks - which would otherwise flag as 'not seen "
        "on device' after every poll, forever.",
    )
    is_uplink = models.BooleanField(
        default=False,
        help_text="This port faces other network infrastructure. It never "
        "gets switch-link suggestions - the MACs it learns belong to hosts "
        "behind it, not on it. The escape hatch when the automatic uplink "
        "detection misreads a topology.",
    )
    # Uplink: Automatic (both off) / Always (is_uplink) / Never (this). Two
    # booleans rather than one choice keep is_uplink's API meaning; the
    # serializer refuses both at once (#284).
    never_uplink = models.BooleanField(
        default=False, db_default=False,
        help_text="Never treat this port as an uplink, whatever the automatic "
        "detection says - a server bond, or a phone that announces itself as "
        "a bridge. Its learned MACs are located here.",
    )
    #: ``evpn mh uplink``: a fabric-facing port on an EVPN multihomed leaf.
    #: FRR tracks these to decide whether the leaf is isolated from the
    #: fabric and should stop being a designated forwarder.
    evpn_mh_uplink = models.BooleanField(default=False, db_default=False)
    type = models.CharField(
        max_length=64, blank=True, default="", choices=INTERFACE_TYPE_CHOICES,
        help_text="Physical/logical media type, e.g. 10gbase-x-sfpp.",
    )
    speed = models.CharField(max_length=64, blank=True)
    mtu = models.IntegerField(blank=True, null=True)
    enabled = models.BooleanField(default=True)
    # Lifecycle, distinct from ``enabled`` (the admin flag the device
    # reports): a port can be enabled in config yet Not present in the rack
    # (a pre-allocated stack port), or disabled by an operator while very
    # much installed. Null reads as Active (#105).
    status = models.ForeignKey(
        "Status", on_delete=models.PROTECT, null=True, blank=True,
        related_name="interfaces",
    )
    poe_mode = models.CharField(max_length=8, blank=True, default="")
    poe_type = models.CharField(max_length=32, blank=True, default="")
    mgmt_only = models.BooleanField(
        default=False, help_text="Out-of-band management interface."
    )
    mark_connected = models.BooleanField(
        default=False,
        help_text="There is a cable in this port, it just isn't documented "
                  "yet. Counts as connected in port utilization; cleared "
                  "automatically when a real cable is attached.",
    )
    stack_port = models.BooleanField(
        default=False, db_default=False,
        help_text="A data port the switch stacks over: drawn as a stack port "
                  "in 3D, whatever its media type.",
    )
    hide_label = models.BooleanField(
        default=False, db_default=False,
        help_text="Leave this port's marker blank on faceplate renders even "
                  "when port labels are on.",
    )
    label_color = models.CharField(
        max_length=7, blank=True, default="", db_default="",
        help_text="Text colour of this port's label on faceplate renders "
                  "(#rrggbb); blank uses the deployment's colour.",
    )
    combo_group = models.CharField(
        max_length=64, blank=True, default="",
        help_text="Combo/shared port: interfaces on this device with the same "
                  "group are alternate connectors for one logical port - "
                  "enabling one disables the others.",
    )
    DUPLEX_CHOICES = [("half", "Half"), ("full", "Full"), ("auto", "Auto")]
    duplex = models.CharField(
        max_length=8, choices=DUPLEX_CHOICES, blank=True, default=""
    )
    POE_MODE_CHOICES = [("pd", "PD (powered device)"), ("pse", "PSE (supplying)")]
    poe_mode = models.CharField(
        max_length=8, choices=POE_MODE_CHOICES, blank=True, default=""
    )
    poe_type = models.CharField(
        max_length=32, blank=True, default="",
        help_text="IEEE standard / passive type, e.g. type2-ieee802.3at.",
    )
    wwn = models.CharField(
        max_length=32, blank=True, default="",
        help_text="World Wide Name (Fibre Channel), colon-separated hex.",
    )
    mac_address = models.CharField(
        max_length=17, blank=True,
        help_text="Layer-2 hardware address, e.g. 00:1b:44:11:3a:b7.",
    )
    description = models.CharField(max_length=255, blank=True, default="")
    # ─── L2: 802.1Q switching ────────────────────────────────────────────
    # `vlan` is the **untagged / access (native)** VLAN. `mode` says how the
    # port behaves; `tagged_vlans` are the trunk VLANs when tagged.
    vlan = models.ForeignKey(
        VLAN, on_delete=models.SET_NULL, null=True, blank=True,
        help_text="Untagged / access (native) VLAN.",
    )
    mode = models.CharField(
        max_length=16, blank=True, default="",
        choices=[
            ("access", "Access"),
            ("tagged", "Tagged (trunk)"),
            ("tagged-all", "Tagged (all VLANs)"),
        ],
        help_text="802.1Q mode. Access = untagged only; Tagged = a trunk "
                  "carrying tagged_vlans (+ the untagged native VLAN).",
    )
    tagged_vlans = models.ManyToManyField(
        VLAN, blank=True, related_name="tagged_interfaces",
        help_text="Tagged VLANs carried on a trunk (mode = tagged).",
    )
    # ─── L3: routing context ─────────────────────────────────────────────
    vrf = models.ForeignKey(
        "VRF", on_delete=models.SET_NULL, null=True, blank=True,
        related_name="interfaces",
        help_text="The VRF this interface routes in. Lets the same IP exist on "
                  "interfaces in different VRFs without colliding.",
    )
    # ─── Virtual / sub-interfaces ────────────────────────────────────────
    virtual = models.BooleanField(
        default=False,
        help_text="A logical interface with no physical port - sub-interface, "
                  "LAG/aggregate, loopback, tunnel, VLAN interface.",
    )
    parent = models.ForeignKey(
        "self", on_delete=models.SET_NULL, null=True, blank=True,
        related_name="children",
        help_text="The interface this one nests under (e.g. a sub-interface "
                  "ae1.100 → ae1). Same device or virtual chassis.",
    )
    # LAG / aggregation: members point `lag` at the aggregate
    # interface. The aggregate is whatever interface is referenced here.
    lag = models.ForeignKey(
        "self", on_delete=models.SET_NULL, null=True, blank=True,
        related_name="lag_members",
        help_text="The link-aggregation (LAG/aggregate) interface this one is a "
                  "member of, e.g. a physical port → ae1. Same device or "
                  "virtual chassis.",
    )
    # Bridge group: members point `bridge` at the bridge.
    bridge = models.ForeignKey(
        "self", on_delete=models.SET_NULL, null=True, blank=True,
        related_name="bridge_members",
        help_text="The bridge interface this one belongs to. Same device or "
                  "virtual chassis.",
    )
    # Bundle settings - meaningful on the aggregate (type "lag") only. The
    # port-channel / ae / bond IS the logical link; LACP (or PAgP, or nothing
    # for a static "on" bundle) is the protocol negotiating it, so the
    # protocol lives here and members just point `lag` at this row.
    LAG_PROTOCOL_CHOICES = [("lacp", "LACP (802.3ad)"), ("pagp", "PAgP")]
    LACP_MODE_CHOICES = [("active", "Active"), ("passive", "Passive")]
    LACP_RATE_CHOICES = [("slow", "Slow (30 s)"), ("fast", "Fast (1 s)")]
    lag_protocol = models.CharField(
        max_length=8, blank=True, default="", choices=LAG_PROTOCOL_CHOICES,
        help_text="Bundling protocol. Blank = static aggregate (no negotiation).",
    )
    lacp_mode = models.CharField(
        max_length=8, blank=True, default="", choices=LACP_MODE_CHOICES,
    )
    lacp_rate = models.CharField(
        max_length=8, blank=True, default="", choices=LACP_RATE_CHOICES,
    )
    lag_min_links = models.PositiveSmallIntegerField(
        null=True, blank=True,
        help_text="Members that must be up for the bundle to count as up.",
    )
    # Linux bond settings (``bond-mode``, ``bond-xmit-hash-policy``,
    # ``bond-miimon``), on the aggregate only. 802.3ad is LACP; every other
    # mode is a static bundle.
    LAG_MODE_CHOICES = [
        ("balance-rr", "balance-rr"),
        ("active-backup", "active-backup"),
        ("balance-xor", "balance-xor"),
        ("broadcast", "broadcast"),
        ("802.3ad", "802.3ad (LACP)"),
        ("balance-tlb", "balance-tlb"),
        ("balance-alb", "balance-alb"),
    ]
    LAG_HASH_POLICY_CHOICES = [
        ("layer2", "layer2"),
        ("layer2+3", "layer2+3"),
        ("layer3+4", "layer3+4"),
        ("encap2+3", "encap2+3"),
        ("encap3+4", "encap3+4"),
        ("vlan+srcmac", "vlan+srcmac"),
    ]
    lag_mode = models.CharField(
        max_length=16, blank=True, default="", db_default="", choices=LAG_MODE_CHOICES,
    )
    lag_hash_policy = models.CharField(
        max_length=16, blank=True, default="", db_default="",
        choices=LAG_HASH_POLICY_CHOICES,
    )
    lag_miimon = models.PositiveIntegerField(
        null=True, blank=True, help_text="MII link-monitor interval, in ms.",
    )
    # ─── MACsec (802.1AE, keyed by MKA) ──────────────────────────────────
    # The CKN/CAK live in a routing keychain's secret, never on the row: the
    # same contract as the BGP / OSPF / IS-IS keychain references. The
    # cipher, keychain and replay window only mean something while enabled
    # and are cleared on save otherwise.
    MACSEC_CIPHER_CHOICES = [
        ("gcm-aes-128", "GCM-AES-128"),
        ("gcm-aes-256", "GCM-AES-256"),
        ("gcm-aes-xpn-128", "GCM-AES-XPN-128"),
        ("gcm-aes-xpn-256", "GCM-AES-XPN-256"),
    ]
    macsec_enabled = models.BooleanField(
        default=False, db_default=False, verbose_name="MACsec",
        help_text="802.1AE link encryption on this port, keyed by MKA.",
    )
    macsec_cipher = models.CharField(
        max_length=16, blank=True, default="", db_default="",
        choices=MACSEC_CIPHER_CHOICES, verbose_name="MACsec cipher",
        help_text="Cipher suite; blank uses the device's default.",
    )
    macsec_keychain = models.ForeignKey(
        "routing.RoutingKeychain", on_delete=models.SET_NULL, null=True,
        blank=True, related_name="macsec_interfaces",
        verbose_name="MACsec keychain",
        help_text="Keychain holding the MKA CAK. The key never passes through "
        "the interface.",
    )
    macsec_replay_window = models.PositiveIntegerField(
        null=True, blank=True, verbose_name="MACsec replay window",
        help_text="Replay protection window, in packets; 0 is strict ordering.",
    )

    class Meta:
        unique_together = ("device", "name")
        ordering = [natural("name")]
        indexes = [
            # The MAC list's key (#527): its summary rows are matched to
            # the rows carrying a MAC by it.
            models.Index(Lower(Trim("mac_address")), condition=~models.Q(mac_address=""),
                         name="iface_mac_key_idx"),
        ]

    def save(self, *args, **kwargs):
        # A virtual, bridge or aggregate type has no physical port, and LACP
        # knobs mean nothing without LACP. Normalised here (not only in the
        # serializer) so bulk edits, imports and shell writes land in the
        # same shape - and port utilization agrees with the faceplate.
        if self.type in VIRTUAL_INTERFACE_TYPES:
            self.virtual = True
        if self.type != "lag":
            self.lag_mode = ""
            self.lag_hash_policy = ""
            self.lag_miimon = None
        elif self.lag_mode == "802.3ad":
            # 802.3ad is LACP: set it rather than refuse.
            self.lag_protocol = "lacp"
        if self.lag_protocol != "lacp":
            self.lacp_mode = ""
            self.lacp_rate = ""
        if not self.macsec_enabled:
            self.macsec_cipher = ""
            self.macsec_keychain = None
            self.macsec_replay_window = None
        # A bare kbps number (what a switch scraper sends) reads as "1G".
        self.speed = normalize_speed(self.speed)
        super().save(*args, **kwargs)
        # Combo/shared port: only one connector in a group is live at a time.
        # Enabling one disables its siblings on the same device. A queryset
        # update (not .save()) on the siblings avoids re-entering this method.
        if self.enabled and self.combo_group and self.device_id:
            Interface.objects.filter(
                device_id=self.device_id, combo_group=self.combo_group
            ).exclude(pk=self.pk).filter(enabled=True).update(enabled=False)

    def __str__(self) -> str:
        return f"{self.device.name}:{self.name}"


class MACAddress(NumIdMixin, TimestampedModel, CustomFieldsMixin, TaggableMixin):
    """A first-class MAC address. Assigned to an interface, it carries its own
    description / tags / custom fields and a stable identity - so a MAC is a real
    object you can click, annotate, and track across interfaces, not just a
    string. An interface's ``mac_addresses`` are all the MACs it bears; the one
    matching ``Interface.mac_address`` is its primary.
    """

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    tenant = models.ForeignKey(
        Tenant, on_delete=models.CASCADE, related_name="mac_addresses"
    )
    mac_address = models.CharField(
        max_length=17, help_text="48-bit MAC, colon-separated lowercase."
    )
    assigned_interface = models.ForeignKey(
        "Interface", on_delete=models.SET_NULL, null=True, blank=True,
        related_name="mac_addresses",
        help_text="The interface that bears this MAC, if known.",
    )
    description = models.CharField(max_length=255, blank=True)
    # Blank = resolve the vendor from the OUI table; set for hardware whose
    # prefix is missing, wrong, or locally administered.
    vendor_override = models.CharField(max_length=255, blank=True, default="")

    class Meta:
        ordering = ["mac_address"]
        constraints = [
            models.UniqueConstraint(
                fields=["tenant", "mac_address", "assigned_interface"],
                name="uniq_macaddress_tenant_addr_iface",
                nulls_distinct=False,
            )
        ]
        indexes = [
            # The MAC list's key (#527): its summary rows are matched to
            # the rows carrying a MAC by it.
            models.Index(Lower(Trim("mac_address")), condition=~models.Q(mac_address=""),
                         name="macaddr_mac_key_idx"),
        ]

    def save(self, *args, **kwargs):
        if self.mac_address:
            self.mac_address = self.mac_address.strip().lower()
        super().save(*args, **kwargs)

    def __str__(self) -> str:
        return self.mac_address



class OuiPrefix(TimestampedModel):
    """A MAC prefix → vendor row (#141).

    ``tenant`` NULL is the deployment-wide IEEE registry, filled only by the
    OUI import (never edited by hand). A tenant row is a **custom range** an
    organisation owns - e.g. a locally-administered block a VM cluster hands
    out - and it beats the registry at the same prefix length. ``prefix`` is
    lowercase hex with no separators; ``bits`` is its length in bits.
    """

    SOURCE_CHOICES = [("ieee", "IEEE registry"), ("custom", "Custom range")]

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    tenant = models.ForeignKey(
        Tenant, on_delete=models.CASCADE, related_name="oui_prefixes",
        null=True, blank=True,
    )
    prefix = models.CharField(max_length=11, db_index=True)
    bits = models.PositiveSmallIntegerField()
    vendor = models.CharField(max_length=255)
    source = models.CharField(max_length=8, choices=SOURCE_CHOICES, default="custom")
    description = models.CharField(max_length=255, blank=True, default="")

    class Meta:
        ordering = ["prefix"]
        constraints = [
            models.UniqueConstraint(
                fields=["tenant", "prefix"],
                name="uniq_ouiprefix_tenant_prefix",
                nulls_distinct=False,
            )
        ]

    def __str__(self) -> str:
        return f"{self.display_prefix} {self.vendor}"

    @property
    def display_prefix(self) -> str:
        p = self.prefix
        return ":".join(p[i : i + 2] for i in range(0, len(p), 2))

    def save(self, *args, **kwargs):
        self.prefix = self.prefix.strip().lower()
        self.bits = len(self.prefix) * 4
        super().save(*args, **kwargs)


class OuiImport(TimestampedModel):
    """One run of the IEEE registry import - deployment-wide, pulled off the
    RQ ``low`` queue so the settings card can poll it."""

    STATUS_CHOICES = [
        ("queued", "Queued"),
        ("running", "Running"),
        ("success", "Success"),
        ("failed", "Failed"),
    ]
    SOURCE_CHOICES = [("upload", "Uploaded CSV"), ("url", "Fetched from URL")]

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    source = models.CharField(max_length=8, choices=SOURCE_CHOICES, default="upload")
    source_url = models.CharField(max_length=512, blank=True, default="")
    file = models.FileField(upload_to="oui-imports/", blank=True)
    status = models.CharField(max_length=16, choices=STATUS_CHOICES, default="queued")
    #: {"done": n, "total": n, "created": n, "updated": n, "removed": n}
    progress = models.JSONField(default=dict, blank=True)
    error = models.TextField(blank=True, default="")
    created_by = models.ForeignKey(
        "auth.User", on_delete=models.SET_NULL, null=True, blank=True, related_name="+"
    )
    started_at = models.DateTimeField(null=True, blank=True)
    finished_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["-created_at"]

    def __str__(self) -> str:
        return f"OUI import {self.status} ({self.created_at:%Y-%m-%d})"

class RearPort(TimestampedModel, CustomFieldsMixin, TaggableMixin):
    """The trunk side of a patch panel - ``positions`` strands, each one a
    position a FrontPort maps onto. Tenant scope inherited via device."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    device = models.ForeignKey(
        Device, on_delete=models.CASCADE, related_name="rear_ports"
    )
    # The installed module (a patch-panel insert) that created or adopted
    # this port; null for the device's own. Set only by install/reinstall,
    # as on Interface (#544).
    module = models.ForeignKey(
        "Module", on_delete=models.CASCADE, null=True, blank=True,
        related_name="rear_ports", editable=False,
        help_text="Installed module that created this rear port; null for "
                  "the device's own rear ports.",
    )
    module_template = models.ForeignKey(
        "ModuleRearPortTemplate", on_delete=models.SET_NULL, null=True,
        blank=True, related_name="+", editable=False,
    )
    name = models.CharField(max_length=64)
    # The real-world name when it differs from the (template-matching) name -
    # a panel keeps generic "Port 1..N" ports so photo markers resolve, and
    # the label carries what's actually printed on it ("X1-P1").
    label = models.CharField(max_length=64, blank=True, default="")
    # Stable marker identity (#photo-ports): frozen from the template name
    # at materialization, matched FIRST by photo markers - so the visible
    # name can be renamed freely and placed ports keep resolving.
    marker_key = models.CharField(max_length=64, blank=True, default="")
    positions = models.PositiveSmallIntegerField(
        default=1, help_text="Number of strands / front-port positions."
    )
    is_splitter = models.BooleanField(
        default=False,
        help_text="Optical splitter: every front port fans out from "
        "position 1 and carries the same signal (PON). Requires positions=1.",
    )
    type = models.CharField(max_length=64, blank=True)
    mark_connected = models.BooleanField(
        default=False,
        help_text="There is a cable in this port, it just isn't documented "
                  "yet. Counts as connected in port utilization; cleared "
                  "automatically when a real cable is attached.",
    )
    description = models.CharField(max_length=255, blank=True, default="")

    class Meta:
        unique_together = ("device", "name")
        ordering = [natural("name")]

    def clean(self):
        """A splitter broadcasts one input to all outputs - the front→rear
        direction stays deterministic only with a single input position."""
        from django.core.exceptions import ValidationError

        if self.is_splitter and (self.positions or 1) != 1:
            raise ValidationError(
                {"positions": "A splitter has exactly 1 input position - "
                 "its front ports are the outputs."}
            )

    def __str__(self) -> str:
        return f"{self.device.name}:{self.name}"


class FrontPort(TimestampedModel, CustomFieldsMixin, TaggableMixin):
    """The front jack of a patch panel, mapped to one position of a RearPort.
    A cable on the front passes through to that rear strand (and onward)."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    device = models.ForeignKey(
        Device, on_delete=models.CASCADE, related_name="front_ports"
    )
    # The installed module (a patch-panel insert) that created or adopted
    # this port; null for the device's own. Set only by install/reinstall,
    # as on Interface (#544).
    module = models.ForeignKey(
        "Module", on_delete=models.CASCADE, null=True, blank=True,
        related_name="front_ports", editable=False,
        help_text="Installed module that created this front port; null for "
                  "the device's own front ports.",
    )
    module_template = models.ForeignKey(
        "ModuleFrontPortTemplate", on_delete=models.SET_NULL, null=True,
        blank=True, related_name="+", editable=False,
    )
    name = models.CharField(max_length=64)
    # The real-world name when it differs from the (template-matching) name -
    # a panel keeps generic "Port 1..N" ports so photo markers resolve, and
    # the label carries what's actually printed on it ("X1-P1").
    label = models.CharField(max_length=64, blank=True, default="")
    # Stable marker identity (#photo-ports): frozen from the template name
    # at materialization, matched FIRST by photo markers - so the visible
    # name can be renamed freely and placed ports keep resolving.
    marker_key = models.CharField(max_length=64, blank=True, default="")
    rear_port = models.ForeignKey(
        RearPort, on_delete=models.CASCADE, related_name="front_ports"
    )
    rear_port_position = models.PositiveSmallIntegerField(
        default=1, help_text="First rear-port position (strand) this maps onto."
    )
    positions = models.PositiveSmallIntegerField(
        default=1,
        help_text="Fibre strands this connector carries "
        "(LC=1, LC-duplex=2, MPO=8–24). Claims that many consecutive "
        "rear-port positions from the start.",
    )
    type = models.CharField(max_length=64, blank=True)
    mark_connected = models.BooleanField(
        default=False,
        help_text="There is a cable in this port, it just isn't documented "
                  "yet. Counts as connected in port utilization; cleared "
                  "automatically when a real cable is attached.",
    )
    description = models.CharField(max_length=255, blank=True, default="")

    class Meta:
        ordering = [natural("name")]
        constraints = [
            models.UniqueConstraint(
                fields=["device", "name"], name="uniq_frontport_device_name"
            ),
            # No (rear_port, rear_port_position) unique constraint: a connector
            # spans a RANGE of positions now, so overlap is checked in clean().
        ]

    def clean(self):
        """A front port occupies rear positions [start … start+positions−1];
        the range must fit the rear port and not overlap a sibling."""
        from django.core.exceptions import ValidationError

        lo = self.rear_port_position or 1
        hi = lo + (self.positions or 1) - 1
        if lo < 1:
            raise ValidationError(
                {"rear_port_position": "Start position must be ≥ 1."}
            )
        if self.rear_port_id and hi > self.rear_port.positions:
            raise ValidationError(
                {"positions": f"Positions {lo}–{hi} exceed the rear port's "
                 f"{self.rear_port.positions} positions."}
            )
        if self.rear_port_id and self.rear_port.is_splitter:
            # Splitter outputs all share position 1 by design - no overlap
            # check; the range-fit check above already pinned lo=hi=1.
            return
        if self.rear_port_id:
            siblings = FrontPort.objects.filter(
                rear_port_id=self.rear_port_id
            ).exclude(pk=self.pk)
            for s in siblings:
                slo = s.rear_port_position or 1
                shi = slo + (s.positions or 1) - 1
                if lo <= shi and slo <= hi:
                    raise ValidationError(
                        {"rear_port_position": f"Positions {lo}–{hi} overlap "
                         f"{s.name} (positions {slo}–{shi})."}
                    )

    def __str__(self) -> str:
        return f"{self.device.name}:{self.name}"


class ConsolePort(TimestampedModel, CustomFieldsMixin, TaggableMixin):
    """A device's serial/management console jack - the out-of-band path.
    Cable-terminable (usually to a ConsoleServerPort). Tenant scope inherited
    via device."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    device = models.ForeignKey(
        Device, on_delete=models.CASCADE, related_name="console_ports"
    )
    name = models.CharField(max_length=64)
    type = models.CharField(
        max_length=32, blank=True, default="", choices=CONSOLE_PORT_TYPE_CHOICES
    )
    speed = models.PositiveIntegerField(
        null=True, blank=True, help_text="Port speed in baud (e.g. 9600, 115200)."
    )
    description = models.CharField(max_length=255, blank=True, default="")

    class Meta:
        unique_together = ("device", "name")
        ordering = [natural("name")]

    def __str__(self) -> str:
        return f"{self.device.name}:{self.name}"


class ConsoleServerPort(TimestampedModel, CustomFieldsMixin, TaggableMixin):
    """One port on a console/terminal server - the far end a ConsolePort
    patches into. Tenant scope inherited via device."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    device = models.ForeignKey(
        Device, on_delete=models.CASCADE, related_name="console_server_ports"
    )
    name = models.CharField(max_length=64)
    type = models.CharField(
        max_length=32, blank=True, default="", choices=CONSOLE_PORT_TYPE_CHOICES
    )
    speed = models.PositiveIntegerField(
        null=True, blank=True, help_text="Port speed in baud (e.g. 9600, 115200)."
    )
    description = models.CharField(max_length=255, blank=True, default="")

    class Meta:
        unique_together = ("device", "name")
        ordering = [natural("name")]

    def __str__(self) -> str:
        return f"{self.device.name}:{self.name}"


class InventoryItem(TimestampedModel, CustomFieldsMixin, TaggableMixin):
    """A serial-tracked physical part - disk, CPU, RAM, PSU, fan, discrete
    SFP, a module out of its bay. Self-nesting (a card can contain
    sub-parts). Roles are tags, per the zero-pre-filled-data rule.

    It has exactly one home (docs/dcim/stock.md): a ``device`` (seated in one
    of its ports or loose on it), or a stock place - a ``site`` and,
    optionally, a ``location`` there. Tenant scope is the device's, else the
    site's; so is the site that scopes RBAC (``device__site|site``).

    ``kind``/``media``/``capacity_bytes``/``speed`` describe the hardware;
    ``status`` carries its lifecycle/health (active / planned / failed /
    spare / in stock / RMA / scrapped - user-extensible via the Status
    catalog)."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    device = models.ForeignKey(
        Device, on_delete=models.CASCADE, related_name="inventory_items",
        null=True, blank=True,
    )
    # The stock place, for an item that is on no device. Deleting the site
    # takes its stock with it, as deleting a device takes its parts.
    site = models.ForeignKey(
        "Site", on_delete=models.CASCADE, null=True, blank=True,
        related_name="stock_items",
    )
    location = models.ForeignKey(
        "Location", on_delete=models.SET_NULL, null=True, blank=True,
        related_name="stock_items",
    )
    # What a module kept in inventory is, so installing it from stock makes
    # the same module again (api.stock). PROTECT, as on Module.
    module_type = models.ForeignKey(
        "ModuleType", on_delete=models.PROTECT, null=True, blank=True,
        related_name="stock_items",
    )
    parent = models.ForeignKey(
        "self", on_delete=models.CASCADE, null=True, blank=True,
        related_name="children",
    )
    name = models.CharField(max_length=128)
    manufacturer = models.ForeignKey(
        Manufacturer, on_delete=models.SET_NULL, null=True, blank=True,
        related_name="inventory_items",
    )
    part_id = models.CharField(max_length=128, blank=True, default="")
    serial_number = models.CharField(max_length=255, blank=True, default="")
    asset_tag = models.CharField(max_length=128, blank=True, default="")
    description = models.CharField(max_length=255, blank=True, default="")
    kind = models.CharField(
        max_length=16, choices=INVENTORY_ITEM_KINDS, default="other"
    )
    media = models.CharField(
        max_length=16, choices=INVENTORY_MEDIA_TYPES, blank=True, default=""
    )
    capacity_bytes = models.PositiveBigIntegerField(
        null=True, blank=True,
        help_text="Capacity in BYTES (unit-agnostic: KB floppies to PB "
                  "arrays; the UI converts).",
    )
    speed = models.CharField(
        max_length=64, blank=True, default="",
        help_text='Free-form: "7.2K RPM", "PCIe 4.0 x4", "3200 MT/s".',
    )
    slot = models.CharField(
        max_length=32, blank=True, default="", db_default="",
        help_text='Where it sits: "Socket 1", "DIMM A1", "Bay 3".',
    )
    cores = models.PositiveSmallIntegerField(
        null=True, blank=True, help_text="CPU cores (kind=cpu)."
    )
    status = models.ForeignKey(
        "Status", on_delete=models.SET_NULL, null=True, blank=True,
        related_name="inventory_items",
    )
    # A transceiver's port (docs/dcim/inventory.md → Transceivers): one per
    # interface, on the item's own device (a module's interface counts).
    # Deleting the interface - or the module that stamped it - keeps the
    # item and clears the link: the optic was pulled, it didn't vanish.
    interface = models.OneToOneField(
        "Interface", on_delete=models.SET_NULL, null=True, blank=True,
        related_name="transceiver",
    )
    standard = models.CharField(
        max_length=64, blank=True, default="", db_default="",
        help_text='The IEEE / MSA name: "10GBASE-SR", "100GBASE-SR4".',
    )
    wavelength_nm = models.PositiveIntegerField(null=True, blank=True)
    reach_m = models.PositiveIntegerField(null=True, blank=True)
    connector = models.CharField(
        max_length=16, choices=TRANSCEIVER_CONNECTOR_CHOICES, blank=True,
        default="", db_default="",
    )
    # The 3D part to draw in the port, set by hand; else the accessory type
    # whose ``parts`` names ``part_id`` (api.port_plugs).
    accessory_type = models.ForeignKey(
        "AccessoryType", on_delete=models.SET_NULL, null=True, blank=True,
        related_name="inventory_items",
    )
    expected_on = models.DateField(
        "expected on", null=True, blank=True,
        help_text="When it should arrive, while its status is a planned one.",
    )
    order_ref = models.CharField(
        "order reference", max_length=128, blank=True, default="", db_default="",
        help_text="The purchase order or order number it came on.",
    )

    class Meta:
        unique_together = ("device", "name")
        ordering = [natural("name")]
        constraints = [
            # Exactly one home: a device, or a stock place (a site, maybe a
            # location there) - never both, never neither.
            models.CheckConstraint(
                condition=(
                    models.Q(device__isnull=False, site__isnull=True,
                             location__isnull=True)
                    | models.Q(device__isnull=True, site__isnull=False)
                ),
                name="inventoryitem_one_home",
            ),
        ]

    def __str__(self) -> str:
        if self.device_id:
            return f"{self.device.name}:{self.name}"
        if self.site_id:
            return f"{self.site.name}:{self.name}"
        return self.name

    @property
    def owner_tenant_id(self):
        """The tenant the item belongs to: its device's, else its site's."""
        if self.device_id:
            return self.device.tenant_id
        if self.site_id:
            return self.site.tenant_id
        return None

    @property
    def in_stock(self) -> bool:
        return self.device_id is None

    def clean(self):
        from django.core.exceptions import ValidationError

        super().clean()
        errors = home_errors(self)
        errors.update(transceiver_link_errors(self))
        if errors:
            raise ValidationError(errors)


def home_errors(item) -> dict[str, str]:
    """Why ``item`` has no valid home (``{field: message}``, empty when it
    has one): a device, or a site with maybe a location of that site."""
    errors: dict[str, str] = {}
    if item.device_id and (item.site_id or item.location_id):
        errors["site"] = "An item on a device has no stock place."
    elif not item.device_id and not item.site_id:
        errors["site"] = "Pick a device, or a site to keep it in stock."
    elif item.location_id and item.location.site_id != item.site_id:
        errors["location"] = "Pick a location at this site."
    if not item.device_id and item.interface_id:
        errors["interface"] = "An item in stock sits in no port."
    if item.parent_id:
        parent = item.parent
        same = (parent.device_id == item.device_id if item.device_id
                else parent.device_id is None and parent.site_id == item.site_id
                and parent.location_id == item.location_id)
        if not same:
            errors["parent"] = ("Pick a part on the same device." if item.device_id
                                else "Pick a part in the same place.")
    return errors


def transceiver_link_errors(item) -> dict[str, str]:
    """Why ``item`` can't sit in its ``interface`` / take its
    ``accessory_type`` (``{field: message}``, empty when it can). Shared by
    the API serializer and ``clean()`` (imports)."""
    errors: dict[str, str] = {}
    iface = item.interface if item.interface_id else None
    if iface is not None:
        if item.kind != "transceiver":
            errors["interface"] = "Only a transceiver sits in a port."
        elif item.device_id is None or iface.device_id != item.device_id:
            errors["interface"] = "Pick a port on the same device."
        elif iface.type not in PLUGGABLE_INTERFACE_TYPES:
            errors["interface"] = "This port takes no transceiver."
        else:
            held = InventoryItem.objects.filter(interface_id=iface.pk)
            if item.pk is not None:
                held = held.exclude(pk=item.pk)
            other = held.only("name").first()
            if other is not None:
                errors["interface"] = f"{other.name} already sits in this port."
    if item.accessory_type_id:
        acc = item.accessory_type
        tenant_id = item.owner_tenant_id
        if acc.tenant_id != tenant_id:
            errors["accessory_type"] = "Pick a part in the current tenant."
    return errors


class DeviceBay(TimestampedModel, CustomFieldsMixin, TaggableMixin):
    """A concrete chassis slot on a parent device; holds at most one whole
    child Device. Tenant scope inherited via device."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    device = models.ForeignKey(
        Device, on_delete=models.CASCADE, related_name="device_bays"
    )
    name = models.CharField(max_length=64)
    installed_device = models.OneToOneField(
        Device, on_delete=models.SET_NULL, null=True, blank=True,
        related_name="parent_bay",
    )
    description = models.CharField(max_length=255, blank=True, default="")

    class Meta:
        unique_together = ("device", "name")
        ordering = [natural("name")]

    def __str__(self) -> str:
        return f"{self.device.name}:{self.name}"


class ModuleBay(TimestampedModel, CustomFieldsMixin, TaggableMixin):
    """A concrete module slot on a device, stamped from the type's
    ModuleBayTemplates. Holds at most one installed Module. Tenant scope
    inherited via device."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    device = models.ForeignKey(
        Device, on_delete=models.CASCADE, related_name="module_bays"
    )
    name = models.CharField(max_length=64)
    label = models.CharField(
        max_length=64, blank=True, default="", db_default="",
        help_text="What the hardware prints on the bay (a drive slot's number).",
    )
    position = models.CharField(
        max_length=32, blank=True, default="",
        help_text="Value {module} resolves to in installed port names.",
    )
    group = models.CharField(
        max_length=64, blank=True, default="", db_default="",
        help_text="Bays that only count together, such as one battery string.",
    )
    description = models.CharField(max_length=255, blank=True, default="")

    class Meta:
        unique_together = ("device", "name")
        ordering = [natural("name")]

    def __str__(self) -> str:
        return f"{self.device.name}:{self.name}"


class Module(TimestampedModel, CustomFieldsMixin, TaggableMixin):
    """A module type installed in a device's bay. Creating one stamps the
    module type's interfaces and power ports onto the host device ({module}
    → bay position); deleting it removes them again. Tenant scope inherited
    via device."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    device = models.ForeignKey(
        Device, on_delete=models.CASCADE, related_name="modules"
    )
    module_bay = models.OneToOneField(
        ModuleBay, on_delete=models.CASCADE, related_name="module"
    )
    module_type = models.ForeignKey(
        ModuleType, on_delete=models.PROTECT, related_name="modules"
    )
    # Lifecycle and health of this unit (active, failed, …); drives the
    # module's status LEDs (api.led_state). Null reads as its device's.
    status = models.ForeignKey(
        "Status", on_delete=models.PROTECT, null=True, blank=True,
        related_name="modules",
    )
    serial_number = models.CharField(max_length=255, blank=True, default="")
    asset_tag = models.CharField(max_length=128, blank=True, default="")
    installed_on = models.DateField(
        null=True, blank=True, help_text="When this unit was fitted.",
    )
    replace_by = models.DateField(
        null=True, blank=True,
        help_text="When this unit is due to be replaced. A battery module with "
                  "an installed date gets it from its type's life.",
    )
    description = models.CharField(max_length=255, blank=True, default="")

    class Meta:
        ordering = [natural("module_bay__name")]

    def __str__(self) -> str:
        return f"{self.device.name}:{self.module_bay.name} ({self.module_type.name})"


class AuxPort(TimestampedModel, CustomFieldsMixin, TaggableMixin):
    """An auxiliary physical connector on a device - USB data ports, video
    outputs (HDMI/VGA/DP), card slots, grounding lugs: everything no other
    component type models. Cable-terminable (a POINT_FIELDS member) since the
    port-reservation work. Tenant scope inherited via device."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    device = models.ForeignKey(
        Device, on_delete=models.CASCADE, related_name="aux_ports"
    )
    name = models.CharField(max_length=64)
    type = models.CharField(
        max_length=32, blank=True, default="", choices=AUX_PORT_TYPE_CHOICES
    )
    description = models.CharField(max_length=255, blank=True, default="")

    class Meta:
        unique_together = ("device", "name")
        ordering = [natural("name")]

    def __str__(self) -> str:
        return f"{self.device.name}:{self.name}"


class Antenna(TimestampedModel, CustomFieldsMixin, TaggableMixin):
    """A radiating element on a device (#111) - pure L1 inventory.

    An indoor AP's four internal omnis are documented as components here;
    an external sector on a mast is a small *device* of its own whose Antenna
    component describes the element and whose RF aux port takes the coax.
    Deliberately NOT cable-terminable: the coax run terminates on an aux port
    with an RF connector type - the antenna is what hangs off it.
    """

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    device = models.ForeignKey(
        Device, on_delete=models.CASCADE, related_name="antennas"
    )
    name = models.CharField(max_length=64)
    antenna_type = models.CharField(
        max_length=16, blank=True, default="", choices=ANTENNA_TYPE_CHOICES
    )
    #: Numeric on purpose - "5 dBi" as text is useless to a calculator.
    gain_dbi = models.DecimalField(
        max_digits=5, decimal_places=2, null=True, blank=True,
        help_text="Peak gain in dBi.",
    )
    #: Multi-band = several entries; "multi" is not itself a band.
    bands = models.JSONField(
        default=list, blank=True, validators=[validate_antenna_bands],
        help_text="Band slugs, e.g. [\"2.4ghz\", \"5ghz\"].",
    )
    polarization = models.CharField(
        max_length=16, blank=True, default="",
        choices=ANTENNA_POLARIZATION_CHOICES,
    )
    connector = models.CharField(
        max_length=16, blank=True, default="", choices=RF_CONNECTOR_CHOICES,
        help_text="RF connector, for external elements. Blank for internal.",
    )
    #: Screwed straight onto the device's connector - no coax run to document
    #: (deku-m's edge case, so it doesn't fall between internal and external).
    direct_mount = models.BooleanField(
        default=False,
        help_text="Mounted directly on the device connector, no cable.",
    )
    description = models.CharField(max_length=255, blank=True, default="")

    class Meta:
        unique_together = ("device", "name")
        ordering = [natural("name")]

    def __str__(self) -> str:
        return f"{self.device.name}:{self.name}"


class PowerPort(TimestampedModel, CustomFieldsMixin, TaggableMixin):
    """A device's power **inlet** - where the device draws power. Completes
    the chain PowerPanel → PowerFeed → (PDU) PowerOutlet → PowerPort. A rack
    PDU is a Device whose PowerPort cables to a PowerFeed and whose
    PowerOutlets feed downstream PowerPorts. Tenant scope inherited via
    device."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    device = models.ForeignKey(
        Device, on_delete=models.CASCADE, related_name="power_ports"
    )
    # The installed module (a PSU) that created or adopted this inlet; null
    # for the device's own. Set only by install/reinstall, as on Interface.
    module = models.ForeignKey(
        "Module", on_delete=models.CASCADE, null=True, blank=True,
        related_name="power_ports", editable=False,
        help_text="Installed module that created this power port; null for "
                  "the device's own power ports.",
    )
    module_template = models.ForeignKey(
        "ModulePowerPortTemplate", on_delete=models.SET_NULL, null=True,
        blank=True, related_name="+", editable=False,
    )
    name = models.CharField(max_length=64)
    type = models.CharField(
        max_length=32, blank=True, default="", choices=POWER_PORT_TYPE_CHOICES
    )
    maximum_draw = models.PositiveIntegerField(
        null=True, blank=True, help_text="Maximum draw, watts."
    )
    allocated_draw = models.PositiveIntegerField(
        null=True, blank=True, help_text="Allocated draw, watts."
    )
    description = models.CharField(max_length=255, blank=True, default="")

    class Meta:
        unique_together = ("device", "name")
        ordering = [natural("name")]

    def __str__(self) -> str:
        return f"{self.device.name}:{self.name}"


class PowerOutlet(TimestampedModel, CustomFieldsMixin, TaggableMixin):
    """A power **outlet** on a device (a PDU's sockets) that downstream power
    ports plug into. `power_port` names the inlet on the same device that
    feeds it, so per-inlet load can roll up. Tenant scope inherited via
    device."""

    FEED_LEG_CHOICES = [("A", "A"), ("B", "B"), ("C", "C")]

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    device = models.ForeignKey(
        Device, on_delete=models.CASCADE, related_name="power_outlets"
    )
    name = models.CharField(max_length=64)
    type = models.CharField(
        max_length=32, blank=True, default="", choices=POWER_OUTLET_TYPE_CHOICES
    )
    power_port = models.ForeignKey(
        PowerPort, on_delete=models.SET_NULL, null=True, blank=True,
        related_name="outlets",
        help_text="The inlet on this device that feeds the outlet.",
    )
    feed_leg = models.CharField(
        max_length=1, choices=FEED_LEG_CHOICES, blank=True, default="",
        help_text="Which phase leg feeds this outlet, on three-phase gear.",
    )
    description = models.CharField(max_length=255, blank=True, default="")

    class Meta:
        unique_together = ("device", "name")
        ordering = [natural("name")]

    def __str__(self) -> str:
        return f"{self.device.name}:{self.name}"


CABLE_LENGTH_UNITS = [
    ("m", "Meters"), ("cm", "Centimeters"), ("ft", "Feet"), ("in", "Inches"),
]
CABLE_DIAMETER_MM = [MinValueValidator(0.1), MaxValueValidator(300)]
CABLE_BEND_MM = [MinValueValidator(0.1), MaxValueValidator(5000)]


class CableType(NumIdMixin, TimestampedModel, CustomFieldsMixin, TaggableMixin):
    """A cable model: its maker, medium and sizes, and the lengths and
    colors it is sold in (:class:`CableTypePart`). A cable of the type takes
    its medium from it and reads its diameter and bend radius when it has
    none of its own; color, length and fibres are the cable's own."""

    PROFILES = [("round", "Round"), ("zipcord", "Zip cord"), ("ribbon", "Ribbon")]

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    tenant = models.ForeignKey(
        Tenant, on_delete=models.CASCADE, related_name="cable_types"
    )
    manufacturer = models.ForeignKey(
        Manufacturer, on_delete=models.SET_NULL, null=True, blank=True,
        related_name="cable_types",
    )
    name = models.CharField(max_length=255)
    medium = models.CharField(
        max_length=64, choices=CABLE_TYPE_CHOICES,
        help_text="Cable medium, e.g. cat6 / dac-passive / smf-os2 / mmf-om4.",
    )
    outer_diameter_mm = models.FloatField(
        "outer diameter (mm)", null=True, blank=True, validators=CABLE_DIAMETER_MM,
        help_text="Outer diameter of the jacket in millimetres.",
    )
    min_bend_mm = models.FloatField(
        "minimum bend radius (mm)", null=True, blank=True, validators=CABLE_BEND_MM,
        help_text="The tightest curve the installed cable may have, in millimetres.",
    )
    fiber_count = models.PositiveSmallIntegerField(
        null=True, blank=True, validators=[MinValueValidator(1), MaxValueValidator(2048)],
        help_text="Number of fibres, for a fibre cable.",
    )
    profile = models.CharField(
        max_length=16, choices=PROFILES, blank=True, default="",
        help_text="The shape across the cable. Empty: as usual for its medium.",
    )
    count = models.PositiveSmallIntegerField(
        "jackets", null=True, blank=True,
        validators=[MinValueValidator(2), MaxValueValidator(32)],
        help_text="How many jackets a ribbon has side by side.",
    )
    pitch_mm = models.FloatField(
        "pitch (mm)", null=True, blank=True, validators=CABLE_DIAMETER_MM,
        help_text="From the middle of one jacket to the next, for a zip cord or ribbon.",
    )
    description = models.TextField(blank=True)
    # Local or global under enhanced site separation, as on ModuleType.
    owning_site = models.ForeignKey(
        "Site", on_delete=models.SET_NULL, null=True, blank=True,
        related_name="+",
        help_text="Set = local to that site (enhanced site separation); "
        "empty = global to the tenant.",
    )

    class Meta:
        unique_together = ("tenant", "name")
        ordering = ["name"]

    def __str__(self) -> str:
        return self.name

    @property
    def part_numbers(self) -> str:
        """Its rows' part numbers, for the search index."""
        return " ".join(p.part_number for p in self.parts.all() if p.part_number)


class CableTypePart(TimestampedModel):
    """One "Sold in" row of a cable type: a length and a color it can be
    bought in, with its part number. Written as a list through the type."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    cable_type = models.ForeignKey(
        CableType, on_delete=models.CASCADE, related_name="parts"
    )
    part_number = models.CharField(max_length=128, blank=True, default="")
    length = models.DecimalField(
        max_digits=8, decimal_places=2, null=True, blank=True,
        validators=[MinValueValidator(Decimal("0.01"))],
    )
    length_unit = models.CharField(
        max_length=2, choices=CABLE_LENGTH_UNITS, default="m"
    )
    color = models.CharField(
        max_length=7, blank=True, default="", validators=[validate_hex_color],
        help_text="Optional 7-char hex - the cable's color.",
    )

    class Meta:
        ordering = ["created_at", "id"]

    def __str__(self) -> str:
        length = f"{self.length.normalize():f} {self.length_unit}" if self.length else ""
        return " ".join(x for x in (self.part_number, length, self.color) if x)


class Cable(NumIdMixin, TimestampedModel, CustomFieldsMixin, TaggableMixin):
    """A physical cable. It terminates on a set of ports per end (A / B) via
    CableTermination, so it models 1:1, breakout 1:N, and M:N links."""

    LENGTH_UNITS = CABLE_LENGTH_UNITS

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    tenant = models.ForeignKey(
        Tenant, on_delete=models.CASCADE, related_name="cables"
    )
    # Its medium (``type``) is the type's while this is set.
    cable_type = models.ForeignKey(
        CableType, on_delete=models.PROTECT, null=True, blank=True,
        related_name="cables",
        help_text="The cable model. It gives the medium, and the diameter and "
        "bend radius when the cable has none of its own.",
    )
    type = models.CharField(
        max_length=64, blank=True, choices=CABLE_TYPE_CHOICES,
        help_text="Cable medium, e.g. cat6 / dac-passive / smf-os2 / mmf-om4.",
    )
    status = models.ForeignKey(
        "Status", on_delete=models.PROTECT, null=True, blank=True,
        related_name="cables",
    )
    length = models.DecimalField(
        max_digits=8, decimal_places=2, null=True, blank=True
    )
    length_unit = models.CharField(
        max_length=2, choices=LENGTH_UNITS, default="m", blank=True
    )
    # Where ``length`` came from: "" is a length a person entered (or
    # imported), "computed" one a floor-plan route worked out. A route only
    # fills a blank or computed length unless asked to replace it, and an
    # edit of the length through the API or a form makes it "" again.
    LENGTH_SOURCES = [("", "Entered"), ("computed", "Computed")]
    length_source = models.CharField(
        max_length=16, choices=LENGTH_SOURCES, blank=True, default="",
        db_default="",
    )
    color = models.CharField(
        max_length=7, blank=True, default="",
        help_text="Optional 7-char hex - the physical cable's color.",
    )
    outer_diameter_mm = models.FloatField(
        "outer diameter (mm)", null=True, blank=True, validators=CABLE_DIAMETER_MM,
        help_text="Outer diameter in millimetres. Empty: the cable type's.",
    )
    min_bend_mm = models.FloatField(
        "minimum bend radius (mm)", null=True, blank=True, validators=CABLE_BEND_MM,
        help_text="The tightest curve the installed cable may have, in millimetres. "
        "Empty: the cable type's.",
    )
    label = models.CharField(
        max_length=255, blank=True, default="",
        help_text="Free-form physical label (matches NetBox's cable label) - "
        "what's printed on the cable's tag.",
    )
    description = models.TextField(blank=True)
    # ── Optical fibre strands (only meaningful for smf/mmf types) ──────────
    fiber_count = models.PositiveSmallIntegerField(
        null=True, blank=True,
        help_text="Number of fibre strands in the cable (2, 12, 24, 48…).",
    )
    # Sparse per-strand annotations, keyed by 1-based position (as a string):
    # {"7": {"label": "Cust-A pri", "status": "in-use"}}. Colours are DERIVED
    # from position + the tenant's palette, never stored. No entry = un-annotated.
    strands = models.JSONField(default=dict, blank=True)
    #: The Proxmox SDN VNet this cable is, for a cable between two VM-backed
    #: devices: at most 8 characters, a lowercase letter then letters and
    #: digits. Read by a source's network plan; Danbyte never creates it.
    pve_vnet = models.CharField(
        max_length=8, blank=True, default="", db_default="",
        validators=[validate_pve_vnet],
        help_text="Proxmox SDN VNet id, e.g. c0042.",
    )
    #: A cable a stack's auto-connect made and manages (api.stack_cables):
    #: ``stack`` (the data ring) or ``stack-power``, with the stack. Any edit
    #: through the API clears both - the cable is then an ordinary one.
    AUTO_SOURCES = [("", "None"), ("stack", "Stack ring"), ("stack-power", "StackPower ring")]
    auto_source = models.CharField(
        max_length=16, blank=True, default="", db_default="", choices=AUTO_SOURCES,
    )
    auto_chassis = models.ForeignKey(
        "VirtualChassis", on_delete=models.SET_NULL, null=True, blank=True,
        related_name="auto_cables",
    )

    class Meta:
        ordering = ["-created_at"]

    def __str__(self) -> str:
        # Prefer the human label, then the per-tenant number, then the UUID -
        # so a cable never renders as a bare UUID in the UI / logs.
        if self.label:
            return self.label
        if self.numid:
            return f"Cable #{self.numid}"
        return f"Cable {self.id}"


class CableTermination(TimestampedModel):
    """One endpoint of a cable, on the A side or B side. Exactly one of the
    point FKs (interface / front_port / rear_port / console_port /
    console_server_port / power_port / power_outlet / power_feed) is set;
    a port is cabled at most once."""

    END_CHOICES = [("A", "A"), ("B", "B")]

    # Every terminable endpoint type, in `point` resolution order. The check
    # constraint, the per-point unique rules, and the serializer's kind map
    # are all derived from this one list.
    POINT_FIELDS = [
        "interface", "front_port", "rear_port", "console_port",
        "console_server_port", "power_port", "power_outlet", "power_feed",
        "aux_port", "circuit_termination",
    ]

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    cable = models.ForeignKey(
        Cable, on_delete=models.CASCADE, related_name="terminations"
    )
    end = models.CharField(max_length=1, choices=END_CHOICES)
    interface = models.ForeignKey(
        Interface, on_delete=models.CASCADE, null=True, blank=True,
        related_name="terminations",
    )
    front_port = models.ForeignKey(
        FrontPort, on_delete=models.CASCADE, null=True, blank=True,
        related_name="terminations",
    )
    rear_port = models.ForeignKey(
        RearPort, on_delete=models.CASCADE, null=True, blank=True,
        related_name="terminations",
    )
    console_port = models.ForeignKey(
        ConsolePort, on_delete=models.CASCADE, null=True, blank=True,
        related_name="terminations",
    )
    console_server_port = models.ForeignKey(
        ConsoleServerPort, on_delete=models.CASCADE, null=True, blank=True,
        related_name="terminations",
    )
    power_port = models.ForeignKey(
        PowerPort, on_delete=models.CASCADE, null=True, blank=True,
        related_name="terminations",
    )
    power_outlet = models.ForeignKey(
        PowerOutlet, on_delete=models.CASCADE, null=True, blank=True,
        related_name="terminations",
    )
    # Site-level power: a feed cables straight into a (PDU) power port.
    power_feed = models.ForeignKey(
        "PowerFeed", on_delete=models.CASCADE, null=True, blank=True,
        related_name="terminations",
    )
    aux_port = models.ForeignKey(
        AuxPort, on_delete=models.CASCADE, null=True, blank=True,
        related_name="terminations",
    )
    # A circuit's end is a cable endpoint like any port: the provider's
    # handoff lands on a real switch port, and until this existed you could
    # only record it as free text in pp_info (#118).
    circuit_termination = models.ForeignKey(
        "CircuitTermination", on_delete=models.CASCADE, null=True, blank=True,
        related_name="terminations",
    )

    class Meta:
        ordering = ["end"]
        constraints = [
            models.CheckConstraint(
                name="cabletermination_exactly_one_point",
                # Exactly one point FK set: one Q arm per field, each requiring
                # that field non-null and every other field null.
                check=models.Q(
                    *[
                        models.Q(**{
                            f"{set_field}__isnull": False,
                            **{
                                f"{other}__isnull": True
                                for other in [
                                    "interface", "front_port", "rear_port",
                                    "console_port", "console_server_port",
                                    "power_port", "power_outlet", "power_feed",
                                    "aux_port", "circuit_termination",
                                ]
                                if other != set_field
                            },
                        })
                        for set_field in [
                            "interface", "front_port", "rear_port",
                            "console_port", "console_server_port",
                            "power_port", "power_outlet", "power_feed",
                            "aux_port", "circuit_termination",
                        ]
                    ],
                    _connector=models.Q.OR,
                ),
            ),
            models.UniqueConstraint(
                fields=["interface"], condition=models.Q(interface__isnull=False),
                name="uniq_termination_interface",
            ),
            models.UniqueConstraint(
                fields=["circuit_termination"],
                condition=models.Q(circuit_termination__isnull=False),
                name="uniq_termination_circuit_termination",
            ),
            models.UniqueConstraint(
                fields=["front_port"], condition=models.Q(front_port__isnull=False),
                name="uniq_termination_front_port",
            ),
            models.UniqueConstraint(
                fields=["rear_port"], condition=models.Q(rear_port__isnull=False),
                name="uniq_termination_rear_port",
            ),
            models.UniqueConstraint(
                fields=["console_port"],
                condition=models.Q(console_port__isnull=False),
                name="uniq_termination_console_port",
            ),
            models.UniqueConstraint(
                fields=["console_server_port"],
                condition=models.Q(console_server_port__isnull=False),
                name="uniq_termination_console_server_port",
            ),
            models.UniqueConstraint(
                fields=["power_port"],
                condition=models.Q(power_port__isnull=False),
                name="uniq_termination_power_port",
            ),
            models.UniqueConstraint(
                fields=["power_outlet"],
                condition=models.Q(power_outlet__isnull=False),
                name="uniq_termination_power_outlet",
            ),
            models.UniqueConstraint(
                fields=["power_feed"],
                condition=models.Q(power_feed__isnull=False),
                name="uniq_termination_power_feed",
            ),
            models.UniqueConstraint(
                fields=["aux_port"],
                condition=models.Q(aux_port__isnull=False),
                name="uniq_termination_aux_port",
            ),
        ]
        indexes = [models.Index(fields=["cable", "end"])]

    def save(self, *args, **kwargs):
        creating = self._state.adding
        super().save(*args, **kwargs)
        if creating:
            retire_port_placeholders([self])

    @property
    def point(self):
        for f in self.POINT_FIELDS:
            obj = getattr(self, f)
            if obj is not None:
                return obj
        return None

    def __str__(self) -> str:
        return f"{self.cable_id}/{self.end}: {self.point}"


def release_reservations_for(model, pks) -> int:
    """Drop any hold on these ports - used when they are marked connected.
    A port can't be both "a cable is already in here" and "keep this free
    for me"; leaving both set hid every row action that could undo either."""
    field = {
        "interface": "interface",
        "frontport": "front_port",
        "rearport": "rear_port",
        "consoleport": "console_port",
        "consoleserverport": "console_server_port",
        "powerport": "power_port",
        "poweroutlet": "power_outlet",
        "powerfeed": "power_feed",
        "auxport": "aux_port",
    }.get(model._meta.model_name)
    if not field or not pks:
        return 0
    deleted, _ = PortReservation.objects.filter(
        **{f"{field}__in": list(pks)}
    ).delete()
    return deleted


def _is_planned(termination) -> bool:
    """The cable this termination belongs to is merely planned."""
    cable = getattr(termination, "cable", None)
    status = getattr(cable, "status", None) if cable is not None else None
    return getattr(status, "slug", None) == "planned"


def retire_port_placeholders(terminations) -> None:
    """A documented cable retires the port's stand-ins: ``mark_connected``
    (the flag that said "there IS a cable here, undocumented") and any
    PortReservation (the hold existed to keep the port free for exactly
    this cable).

    A **planned** cable only fulfils the reservation. It is by definition
    not patched yet, so clearing ``mark_connected`` - a fact the operator
    typed, with no undo and no restore when the planned cable is deleted -
    would silently destroy documentation.

    Call this from EVERY path that creates terminations. It cannot live in
    ``save()`` alone: the API writes terminations with ``bulk_create``,
    which never calls ``save()`` - so a cable made through the UI left the
    reservation in place, invisible behind the cable until the cable was
    deleted and the hold reappeared.
    """
    from django.db.models import Q

    ports_by_field: dict[str, list] = {}
    ports_with_terms: dict[str, list] = {}
    for t in terminations:
        for f in CableTermination.POINT_FIELDS:
            port = getattr(t, f, None)
            if port is not None:
                ports_by_field.setdefault(f, []).append(port)
                ports_with_terms.setdefault(f, []).append((port, t))

    for field, ports in ports_by_field.items():
        ids = [p.pk for p in ports]
        model = type(ports[0])
        clearable = [
            p.pk for p, t in ports_with_terms[field] if not _is_planned(t)
        ]
        if clearable and any(
            f.name == "mark_connected" for f in model._meta.fields
        ):
            model.objects.filter(pk__in=clearable, mark_connected=True).update(
                mark_connected=False
            )
            for p in ports:
                if p.pk in set(clearable):
                    p.mark_connected = False
        # Only device-side ports can be reserved - a circuit end has no
        # reservation column to filter on.
        if field in PortReservation.POINT_FIELDS:
            PortReservation.objects.filter(
                Q(**{f"{field}__in": ids})
            ).delete()


# The device-side cable points only: you reserve a port on a box, not the
# circuit end that lands on it (and PortReservation has no FK for one).
_RESERVABLE_POINTS = [
    f for f in CableTermination.POINT_FIELDS if f != "circuit_termination"
]


class PortReservation(TimestampedModel):
    """A hold on a single uncabled port - "user B will need this one" before
    the far end is even known. Complements planned cables (which need both
    ends picked): a reservation names exactly one port. Released automatically
    when a cable termination lands on the port."""

    POINT_FIELDS = _RESERVABLE_POINTS

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    tenant = models.ForeignKey(
        Tenant, on_delete=models.CASCADE, related_name="port_reservations"
    )
    interface = models.ForeignKey(
        Interface, on_delete=models.CASCADE, null=True, blank=True,
        related_name="reservations",
    )
    front_port = models.ForeignKey(
        FrontPort, on_delete=models.CASCADE, null=True, blank=True,
        related_name="reservations",
    )
    rear_port = models.ForeignKey(
        RearPort, on_delete=models.CASCADE, null=True, blank=True,
        related_name="reservations",
    )
    console_port = models.ForeignKey(
        ConsolePort, on_delete=models.CASCADE, null=True, blank=True,
        related_name="reservations",
    )
    console_server_port = models.ForeignKey(
        ConsoleServerPort, on_delete=models.CASCADE, null=True, blank=True,
        related_name="reservations",
    )
    power_port = models.ForeignKey(
        PowerPort, on_delete=models.CASCADE, null=True, blank=True,
        related_name="reservations",
    )
    power_outlet = models.ForeignKey(
        PowerOutlet, on_delete=models.CASCADE, null=True, blank=True,
        related_name="reservations",
    )
    power_feed = models.ForeignKey(
        "PowerFeed", on_delete=models.CASCADE, null=True, blank=True,
        related_name="reservations",
    )
    aux_port = models.ForeignKey(
        AuxPort, on_delete=models.CASCADE, null=True, blank=True,
        related_name="reservations",
    )
    claimed_by = models.ForeignKey(
        "auth.User", on_delete=models.SET_NULL, null=True, blank=True,
        related_name="port_reservations",
    )
    note = models.CharField(max_length=200, blank=True, default="")
    # Denormalized from the held port, kept fresh in save(). Site-scoped
    # ObjectPermissions filter on ONE ORM path per type, and a reservation's
    # site hides behind whichever of the nine point FKs is set - so without
    # this column the type had no site path at all, and a site-scoped
    # operator could read, create and delete other sites' holds.
    site = models.ForeignKey(
        "Site", on_delete=models.CASCADE, null=True, blank=True,
        related_name="port_reservations",
    )

    class Meta:
        ordering = ["-created_at"]
        constraints = [
            models.CheckConstraint(
                name="portreservation_exactly_one_point",
                check=models.Q(
                    *[
                        models.Q(**{
                            f"{set_field}__isnull": False,
                            **{
                                f"{other}__isnull": True
                                for other in _RESERVABLE_POINTS
                                if other != set_field
                            },
                        })
                        for set_field in _RESERVABLE_POINTS
                    ],
                    _connector=models.Q.OR,
                ),
            ),
            *[
                models.UniqueConstraint(
                    fields=[f], condition=models.Q(**{f"{f}__isnull": False}),
                    name=f"uniq_reservation_{f}",
                )
                for f in _RESERVABLE_POINTS
            ],
        ]

    @property
    def point(self):
        for f in self.POINT_FIELDS:
            obj = getattr(self, f)
            if obj is not None:
                return obj
        return None

    def site_of_point(self):
        """The Site the held port sits in - through its device, or through
        the power panel for a site-level feed."""
        p = self.point
        if p is None:
            return None
        panel = getattr(p, "power_panel", None)
        if panel is not None:
            return panel.site
        device = getattr(p, "device", None)
        return getattr(device, "site", None) if device is not None else None

    def save(self, *args, **kwargs):
        # Recomputed on every save so a device moving site can't strand the
        # hold outside its own site scope.
        self.site = self.site_of_point()
        if "update_fields" in kwargs and kwargs["update_fields"] is not None:
            kwargs["update_fields"] = {*kwargs["update_fields"], "site"}
        super().save(*args, **kwargs)

    def __str__(self) -> str:
        return f"reservation: {self.point}"


class FiberSettings(SettingsRow):
    """Per-tenant fibre-strand colour palette. One row per tenant, created on
    demand with the TIA-598-C default (see ``api/fiber_colors.py``). Editable on
    the Fibre settings page - a tenant can reorder / recolour the 12 entries."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    tenant = models.OneToOneField(
        Tenant, on_delete=models.CASCADE, related_name="fiber_settings"
    )
    # List of {"name": str, "hex": "#RRGGBB"} in strand-position order.
    colors = models.JSONField(default=list, blank=True)
    # How deeply this tenant models fibres - drives how much fibre UI appears.
    #   off      - a cable is just a cable; no fibre prompts.
    #   count    - fibre_count + coloured/labelled strands (straight-through).
    #   accurate - multi-fibre connectors + per-termination strand maps.
    STRAND_MODELLING = [
        ("off", "Off"),
        ("count", "Count + colours"),
        ("accurate", "Strand-accurate"),
    ]
    strand_modelling = models.CharField(
        max_length=8, choices=STRAND_MODELLING, default="count"
    )

    class Meta:
        verbose_name = "fibre settings"
        verbose_name_plural = "fibre settings"

    def __str__(self) -> str:
        return f"Fibre settings ({self.tenant_id})"

    @classmethod
    def for_tenant(cls, tenant):
        from .fiber_colors import TIA_598C

        obj, _ = cls.objects.get_or_create(
            tenant=tenant, defaults={"colors": TIA_598C}
        )
        if not obj.colors:
            obj.colors = TIA_598C
            obj.save(update_fields=["colors"])
        return obj


# ─── Virtualization ──────────────────────────────────────────────────────────
class ClusterType(NumIdMixin, TimestampedModel):
    """Virtualization platform of a cluster (VMware vSphere, Proxmox, …)."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    tenant = models.ForeignKey(
        Tenant, on_delete=models.CASCADE, related_name="cluster_types"
    )
    name = models.CharField(max_length=128)
    slug = models.SlugField(max_length=128)
    description = models.TextField(blank=True)

    class Meta:
        ordering = ["name"]
        constraints = [
            models.UniqueConstraint(
                fields=["tenant", "slug"], name="uniq_clustertype_tenant_slug"
            )
        ]

    def __str__(self) -> str:
        return self.name


class ClusterGroup(NumIdMixin, TimestampedModel):
    """Optional organisational grouping of clusters (region, BU, …)."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    tenant = models.ForeignKey(
        Tenant, on_delete=models.CASCADE, related_name="cluster_groups"
    )
    name = models.CharField(max_length=128)
    slug = models.SlugField(max_length=128)
    description = models.TextField(blank=True)

    class Meta:
        ordering = ["name"]
        constraints = [
            models.UniqueConstraint(
                fields=["tenant", "slug"], name="uniq_clustergroup_tenant_slug"
            )
        ]

    def __str__(self) -> str:
        return self.name


class Cluster(NumIdMixin, TimestampedModel, CustomFieldsMixin, TaggableMixin):
    """A group of hosts that run virtual machines."""


    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    tenant = models.ForeignKey(
        Tenant, on_delete=models.CASCADE, related_name="clusters"
    )
    name = models.CharField(max_length=255)
    type = models.ForeignKey(
        ClusterType, on_delete=models.PROTECT, related_name="clusters"
    )
    group = models.ForeignKey(
        ClusterGroup,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="clusters",
    )
    site = models.ForeignKey(
        Site,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="clusters",
    )
    # Opt-in: a cluster's site describes the cluster, not its workloads - a
    # central cluster often runs VMs that belong to branch offices. Tick this
    # where the two really are the same place and the site is blank-filled onto
    # the cluster's VMs (never overwriting one an operator set).
    apply_site_to_vms = models.BooleanField(
        default=False,
        help_text="Give VMs on this cluster its site when they have none.",
    )
    status = models.ForeignKey(
        "Status", on_delete=models.PROTECT, null=True, blank=True,
        related_name="clusters",
    )
    description = models.TextField(blank=True)

    class Meta:
        ordering = ["name"]
        constraints = [
            models.UniqueConstraint(
                fields=["tenant", "name"], name="uniq_cluster_tenant_name"
            )
        ]

    def __str__(self) -> str:
        return self.name


class VirtualMachineGroup(NumIdMixin, TimestampedModel, CustomFieldsMixin,
                          TaggableMixin):
    """A named set of VMs below a cluster - a vCloud vApp, a Proxmox pool, a
    vCenter folder.

    The hypervisor owns the membership; Danbyte holds the name so a VM list
    reads the way the operator's own console groups it. Cloud Director in
    particular has no flat VM list at all - everything lives in a vApp - so
    without this a synced estate loses the only structure it had.

    ``kind`` says which of those three a row came from, because the word on
    screen should match the console the operator is comparing against.
    """

    KIND_CHOICES = [
        ("vapp", "vApp"),
        ("pool", "Resource pool"),
        ("folder", "Folder"),
        ("other", "Group"),
    ]

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    tenant = models.ForeignKey(
        Tenant, on_delete=models.CASCADE, related_name="vm_groups"
    )
    cluster = models.ForeignKey(
        Cluster, on_delete=models.PROTECT, related_name="vm_groups"
    )
    name = models.CharField(max_length=200)
    kind = models.CharField(max_length=8, choices=KIND_CHOICES, default="other")
    description = models.TextField(blank=True)

    class Meta:
        ordering = ["name"]
        constraints = [
            models.UniqueConstraint(
                fields=["tenant", "cluster", "name"],
                name="uniq_vmgroup_tenant_cluster_name",
            )
        ]

    def __str__(self) -> str:
        return self.name


class VirtualMachine(NumIdMixin, TimestampedModel, CustomFieldsMixin, TaggableMixin):
    """A virtual machine running on a cluster (optionally pinned to a host
    device). Gets IPs from IPAM and can be swept by the monitoring engine."""


    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    tenant = models.ForeignKey(
        Tenant, on_delete=models.CASCADE, related_name="virtual_machines"
    )
    name = models.CharField(max_length=255)
    cluster = models.ForeignKey(
        Cluster, on_delete=models.PROTECT, related_name="virtual_machines"
    )
    #: Optional grouping within the cluster. SET_NULL because losing the vApp
    #: name must never take the VM with it.
    group = models.ForeignKey(
        VirtualMachineGroup,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="virtual_machines",
    )
    role = models.ForeignKey(
        "DeviceRole", on_delete=models.SET_NULL, null=True, blank=True,
        related_name="virtual_machines",
    )
    platform = models.ForeignKey(
        "Platform", on_delete=models.SET_NULL, null=True, blank=True,
        related_name="virtual_machines",
    )
    # Optional physical host within the cluster.
    device = models.ForeignKey(
        Device,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="virtual_machines",
    )
    site = models.ForeignKey(
        Site,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="virtual_machines",
    )
    status = models.ForeignKey(
        "Status", on_delete=models.PROTECT, null=True, blank=True,
        related_name="virtual_machines",
    )
    vcpus = models.PositiveSmallIntegerField(null=True, blank=True)
    memory_mb = models.PositiveIntegerField(
        null=True, blank=True, help_text="Memory in MB."
    )
    disk_gb = models.PositiveIntegerField(
        null=True, blank=True, help_text="Disk in GB."
    )
    # The software version running (#395), compared with the platform's
    # target_version. Typed by hand or filled by an integration; seen_at is
    # set only by an integration, so a hand-typed value is never overwritten.
    # The source says which one wrote it (#451).
    software_version = models.CharField(max_length=64, blank=True, default="", db_default="")
    software_version_seen_at = models.DateTimeField(null=True, blank=True, editable=False)
    software_version_source = models.CharField(
        max_length=16, choices=SOFTWARE_VERSION_SOURCES, blank=True, default="",
        db_default="", editable=False,
    )
    #: Never contacted by built-in discovery (#451 decision 9), whatever a
    #: profile's scope says. Deny subnets apply on top.
    scan_exempt = models.BooleanField(
        "exempt from discovery", default=False, db_default=False,
        help_text="Built-in discovery never contacts it.",
    )
    primary_ip = models.ForeignKey(
        IPAddress,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="primary_ip_for_vms",
    )
    description = models.TextField(blank=True)
    #: PRTG registration for this VM (see ``PRTG_SYNC_CHOICES``).
    prtg_sync = models.CharField(
        max_length=8, choices=PRTG_SYNC_CHOICES, default="inherit", db_default="inherit",
    )
    #: What PRTG polls instead of the primary address (see Device.prtg_host).
    prtg_host = models.CharField(max_length=255, blank=True, default="", db_default="")

    # ─── Intent: the VM as Danbyte wants it built ────────────────────────
    #: Danbyte holds the intent for this VM. Virtualization sync then diffs
    #: the hypervisor against it and queues drift, but never overwrites these
    #: fields, never deletes the VM and never prunes its NICs or disks - see
    #: integrations/virt_sync.py. A rebuild script reads it from the API.
    intended = models.BooleanField(default=False, db_default=False)
    #: The Device this VM *is* (a virtual router modelled as a Device), as
    #: opposed to ``device``, the host it runs on. Same tenant, never the
    #: VM's own host; one VM per device.
    represents_device = models.OneToOneField(
        Device, on_delete=models.SET_NULL, null=True, blank=True,
        related_name="backing_vm",
    )
    #: The hypervisor id to build it with (Proxmox VMID). Unique per cluster.
    vmid = models.PositiveIntegerField(null=True, blank=True)
    #: ``host``, ``x86-64-v2-AES``, … - passed to the runner as written.
    cpu_type = models.CharField(max_length=64, blank=True, default="", db_default="")
    #: Optional; ``vcpus`` stays the total.
    sockets = models.PositiveSmallIntegerField(null=True, blank=True)
    #: A template VMID or name, or a cloud-image volume. Free text: the
    #: runner interprets it.
    image = models.CharField(max_length=255, blank=True, default="", db_default="")
    #: Default storage for disks that name none.
    storage = models.CharField(max_length=128, blank=True, default="", db_default="")
    #: The long tail (machine, bios, agent, onboot). Passed through, never
    #: diffed.
    hypervisor_options = models.JSONField(default=dict, blank=True, db_default={})
    # Per-VM config-context data, merged last (see Device.local_context_data).
    local_context_data = models.JSONField(
        null=True, blank=True, default=None,
        validators=[validate_context_object],
        help_text="Config-context data for this virtual machine only, merged "
                  "last over every matching config context.",
    )

    class Meta:
        ordering = ["name"]
        constraints = [
            models.UniqueConstraint(
                fields=["tenant", "name"], name="uniq_vm_tenant_name"
            ),
            models.UniqueConstraint(
                fields=["cluster", "vmid"], condition=models.Q(vmid__isnull=False),
                name="uniq_vm_cluster_vmid",
            ),
        ]
        # The list's natural name order within a tenant, as on devices (#480).
        indexes = [models.Index("tenant", natural("name"), name="vm_tenant_natname_idx")]

    def __str__(self) -> str:
        return self.name


class VMInterface(TimestampedModel, CustomFieldsMixin, TaggableMixin):
    """A virtual network interface on a VM - the VM analogue of Interface.
    IPs attach to it via ``IPAddress.assigned_vm_interface``. Carries the same
    L2 (802.1Q) and L3 (VRF) context as a device Interface, so VLAN-trunked /
    VRF-scoped VM NICs import from NetBox without data loss."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    vm = models.ForeignKey(
        VirtualMachine, on_delete=models.CASCADE, related_name="interfaces"
    )
    name = models.CharField(max_length=64)
    enabled = models.BooleanField(default=True)
    # What the interface IS (#140): a regular virtual NIC (blank), or a
    # software construct - a tunnel (wg/gre/vxlan/tun), bridge, or loopback -
    # which carries no meaningful MAC or link speed.
    KIND_CHOICES = [
        ("", "Virtual"),
        ("bridge", "Bridge"),
        ("loopback", "Loopback"),
        ("tunnel", "Tunnel"),
    ]
    kind = models.CharField(
        max_length=16, blank=True, default="", choices=KIND_CHOICES,
    )
    # Nesting: the interface this one rides on - wg0 over eth0, eth0.100
    # under eth0, a bridge member under br0. Same-VM only; the serializer
    # refuses self/cycles. SET_NULL: deleting eth0 must not take wg0's row.
    parent = models.ForeignKey(
        "self", on_delete=models.SET_NULL, null=True, blank=True,
        related_name="children",
    )
    #: Virtualization sync must not record this NIC's guest-reported IPs
    #: (e.g. a Docker bridge that asserts a new address per container).
    sync_ignore_ips = models.BooleanField(default=False)
    #: What the guest calls this NIC over SNMP (``ether1``) when it differs
    #: from the hypervisor's name (``nic0``), so the SNMP interfaces a
    #: virtual router reports can be read against the NICs Danbyte holds.
    snmp_name = models.CharField(max_length=128, blank=True, default="", db_default="")
    mac_address = models.CharField(max_length=17, blank=True)
    mtu = models.IntegerField(null=True, blank=True)
    # Virtual NICs have a real link speed: a VMXNET3 negotiates 10G where an
    # emulated E1000 caps at 1G. Free-form like the physical Interface.speed.
    speed = models.CharField(max_length=64, blank=True, default="")

    def save(self, *args, **kwargs):
        self.speed = normalize_speed(self.speed)
        super().save(*args, **kwargs)
    # ─── Build: how the hypervisor attaches the NIC ──────────────────────
    MODEL_CHOICES = [
        ("virtio", "VirtIO"), ("e1000", "E1000"), ("e1000e", "E1000E"),
        ("vmxnet3", "VMXNET3"), ("rtl8139", "RTL8139"),
    ]
    #: Proxmox ``netN``: the NIC's slot. Unique per VM when set.
    index = models.PositiveSmallIntegerField(null=True, blank=True)
    model = models.CharField(
        max_length=16, blank=True, default="", db_default="", choices=MODEL_CHOICES,
    )
    #: The SDN VNet or Linux bridge. Free text: VirtNetwork rows are sync-owned.
    bridge = models.CharField(max_length=128, blank=True, default="", db_default="")
    #: The hypervisor firewall flag; null = not stated.
    firewall = models.BooleanField(null=True, blank=True)
    #: Created by a hypervisor sync, mirroring VirtualDisk.created_disk. Without
    #: it the sync cannot tell its own rows from the operator's, so it could
    #: never remove a stale NIC without risking one somebody added by hand.
    created_interface = models.BooleanField(default=False)
    # ─── L2: 802.1Q switching (mirrors Interface) ────────────────────────
    vlan = models.ForeignKey(
        VLAN, on_delete=models.SET_NULL, null=True, blank=True,
        related_name="vm_interfaces",
        help_text="Untagged / access (native) VLAN.",
    )
    mode = models.CharField(
        max_length=16, blank=True, default="",
        choices=[
            ("access", "Access"),
            ("tagged", "Tagged (trunk)"),
            ("tagged-all", "Tagged (all VLANs)"),
        ],
        help_text="802.1Q mode. Access = untagged only; Tagged = a trunk "
                  "carrying tagged_vlans (+ the untagged native VLAN).",
    )
    tagged_vlans = models.ManyToManyField(
        VLAN, blank=True, related_name="tagged_vm_interfaces",
        help_text="Tagged VLANs carried on a trunk (mode = tagged).",
    )
    # ─── L3: routing context (mirrors Interface) ─────────────────────────
    vrf = models.ForeignKey(
        "VRF", on_delete=models.SET_NULL, null=True, blank=True,
        related_name="vm_interfaces",
        help_text="The VRF this interface routes in.",
    )
    description = models.TextField(blank=True)

    class Meta:
        ordering = [natural("name")]
        constraints = [
            models.UniqueConstraint(
                fields=["vm", "name"], name="uniq_vminterface_vm_name"
            ),
            models.UniqueConstraint(
                fields=["vm", "index"], condition=models.Q(index__isnull=False),
                name="uniq_vminterface_vm_index",
            ),
        ]
        indexes = [
            # The MAC list's key (#527): its summary rows are matched to
            # the rows carrying a MAC by it.
            models.Index(Lower(Trim("mac_address")), condition=~models.Q(mac_address=""),
                         name="vmiface_mac_key_idx"),
        ]

    def __str__(self) -> str:
        return f"{self.vm.name}/{self.name}"


class VirtualDisk(TimestampedModel):
    """One virtual disk attached to a VM. Sync-filled from the hypervisor
    (Proxmox ``scsi0``/``virtio0``…, vCenter disk devices); ``created_disk``
    marks rows the sync minted, so only those are pruned when the disk
    disappears - operator-added rows are never deleted by sync. The VM's
    aggregate ``disk_gb`` stays the sum of these. Scopes through ``vm`` (no
    own tenant FK), exactly like :class:`VMInterface`."""

    CONTROLLER_CHOICES = [
        ("scsi", "SCSI"), ("virtio", "VirtIO"), ("ide", "IDE"),
        ("sata", "SATA"), ("nvme", "NVMe"),
    ]

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    vm = models.ForeignKey(
        VirtualMachine, on_delete=models.CASCADE, related_name="disks"
    )
    # Stable per-VM key: Proxmox bus+index ("scsi0"), vCenter disk key/label.
    key = models.CharField(max_length=64)
    name = models.CharField(max_length=128, blank=True, default="")
    size_gb = models.PositiveIntegerField(null=True, blank=True)
    # Datastore / storage pool the disk lives on.
    storage = models.CharField(max_length=128, blank=True, default="")
    controller = models.CharField(
        max_length=16, blank=True, default="", choices=CONTROLLER_CHOICES
    )
    # raw / qcow2 / vmdk … - free-form, hypervisor-reported.
    disk_format = models.CharField(max_length=16, blank=True, default="")
    created_disk = models.BooleanField(default=False)
    description = models.TextField(blank=True)

    class Meta:
        ordering = [natural("key")]
        constraints = [
            models.UniqueConstraint(
                fields=["vm", "key"], name="uniq_virtualdisk_vm_key"
            )
        ]

    def __str__(self) -> str:
        return f"{self.vm.name}/{self.name or self.key}"


class VirtualSwitch(TimestampedModel):
    """A hypervisor virtual switch (vCenter standard/distributed switch,
    Proxmox Linux bridge / OVS / bond). Sync-filled infrastructure that VM
    networks (port-groups / bridges → VLANs) attach to; drawn as a layer in the
    virtual network topology. Tenant-scoped; optionally pinned to a cluster."""

    KIND_CHOICES = [
        ("standard", "Standard switch"),
        ("distributed", "Distributed switch"),
        ("linux-bridge", "Linux bridge"),
        ("ovs", "Open vSwitch"),
        ("bond", "Bond"),
        ("sdn-zone", "SDN zone"),
    ]

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    tenant = models.ForeignKey(
        Tenant, on_delete=models.CASCADE, related_name="virtual_switches"
    )
    cluster = models.ForeignKey(
        Cluster, on_delete=models.SET_NULL, null=True, blank=True,
        related_name="virtual_switches",
    )
    name = models.CharField(max_length=128)
    kind = models.CharField(max_length=16, blank=True, default="", choices=KIND_CHOICES)
    # Comma-separated physical uplink NAMES as the hypervisor reports them
    # (vmnicN / bridge_ports) - the raw list, even when a name doesn't resolve
    # to a modelled interface.
    uplinks = models.CharField(max_length=255, blank=True, default="")
    # The real physical NICs (on the hypervisor host Device) that carry this
    # switch - the "Physical Adapters" of the vCenter picture. Links the switch
    # to actual device I/O, so an uplink traces through to its cabled port.
    uplink_interfaces = models.ManyToManyField(
        "Interface", blank=True, related_name="uplink_switches",
    )
    mtu = models.IntegerField(null=True, blank=True)
    # Routing context for addresses discovered on this switch's networks - the
    # switch-wide default, which a network on it can override. NULL means "no
    # opinion": placement falls through to the source's own policy, not to
    # Global. See ``api.vrf_placement``.
    vrf = models.ForeignKey(
        "VRF", on_delete=models.PROTECT, null=True, blank=True,
        related_name="virtual_switches",
        help_text="Default routing context for addresses on this switch's "
                  "networks. Leave empty to follow the sync source.",
    )
    created_switch = models.BooleanField(default=False)
    description = models.TextField(blank=True)

    class Meta:
        ordering = ["name"]
        constraints = [
            models.UniqueConstraint(
                fields=["tenant", "cluster", "name"],
                name="uniq_virtualswitch_tenant_cluster_name",
            )
        ]

    def __str__(self) -> str:
        return self.name


# ─── Racks ───────────────────────────────────────────────────────────────────
class RackRole(NumIdMixin, TimestampedModel):
    """Functional role of a rack (compute, network, storage, …). Coloured."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    tenant = models.ForeignKey(
        Tenant, on_delete=models.CASCADE, related_name="rack_roles"
    )
    name = models.CharField(max_length=128)
    slug = models.SlugField(max_length=128)
    color = models.CharField(max_length=7, blank=True, default="")
    description = models.TextField(blank=True)

    class Meta:
        ordering = ["name"]
        constraints = [
            models.UniqueConstraint(
                fields=["tenant", "slug"], name="uniq_rackrole_tenant_slug"
            )
        ]

    def __str__(self) -> str:
        return self.name


class DeviceTypeImportRun(TimestampedModel):
    """A background bulk import from the NetBox devicetype-library - one folder
    (e.g. a whole manufacturer, or the entire device-types dir) pulled off the
    RQ ``low`` queue so the UI can poll its progress. The synchronous
    import-yaml endpoint handles small pastes; this handles the thousands.

    ``kind`` distinguishes the two jobs sharing this machinery: ``library``
    (the original YAML import - creates types) and ``image_reimport``
    (re-downloading elevation images for EXISTING types after media loss -
    touches only the two image fields)."""

    STATUS_CHOICES = [
        ("queued", "Queued"),
        ("running", "Running"),
        ("success", "Success"),
        ("failed", "Failed"),
    ]
    KIND_CHOICES = [
        ("library", "Library import"),
        ("image_reimport", "Image reimport"),
        ("component_sync", "Component sync"),
    ]

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    tenant = models.ForeignKey(
        Tenant, on_delete=models.CASCADE, related_name="devicetype_imports"
    )
    kind = models.CharField(
        max_length=16, choices=KIND_CHOICES, default="library"
    )
    #: library: the github.com /tree/ folder URL being imported.
    #: image_reimport: the normalised elevation-images base URL.
    #: component_sync: blank - it pushes a local type at its own devices.
    source_url = models.CharField(max_length=512, blank=True, default="")
    stack_positions = models.BooleanField(default=False)
    #: Kind-specific knobs. image_reimport: {"overwrite": bool, "dry_run": bool}.
    #: component_sync: {"device_type": "<uuid>", "remove_extra": bool}.
    options = models.JSONField(default=dict, blank=True)
    status = models.CharField(
        max_length=16, choices=STATUS_CHOICES, default="queued"
    )
    #: Live progress: {"done": n, "total": n, "created": n, "failed": n}.
    progress = models.JSONField(default=dict, blank=True)
    #: Per-file failures once finished: [{"name": …, "error": …}, …] (capped).
    failures = models.JSONField(default=list, blank=True)
    error = models.TextField(blank=True, default="")
    #: The site imported types are scoped to under enhanced site separation.
    owning_site = models.ForeignKey(
        "Site", on_delete=models.SET_NULL, null=True, blank=True,
        related_name="+",
    )
    created_by = models.ForeignKey(
        "auth.User", on_delete=models.SET_NULL, null=True,
        blank=True, related_name="+",
    )
    started_at = models.DateTimeField(null=True, blank=True)
    finished_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["-created_at"]
        indexes = [models.Index(fields=["tenant", "-created_at"])]

    def __str__(self) -> str:
        return f"{self.source_url} ({self.status})"


class ModelPack(TimestampedModel):
    """A 3D model pack brought in through DCIM → Device library
    (api.model_pack_install, docs/dcim/model-packs.md).

    One row per upload or download: it is checked (the pack checker plus a
    dry-run import) and only then installed, both off the RQ ``low`` queue.
    The row is the run and, once installed, the record of what the pack
    changed. Installing a newer copy of the same pack marks the older row
    ``replaced``; the device and module types stay with the tenant either
    way, so forgetting a pack removes only this record.

    A bundle (api.model_pack_bundle) is one row of ``kind`` bundle for the
    run; each pack installed from it gets its own pack row, with the bundle
    it came from in ``bundle`` and ``bundle_*``."""

    STATUS_CHOICES = [
        ("checking", "Checking"),
        ("checked", "Checked"),
        ("refused", "Refused"),
        ("installing", "Installing"),
        ("installed", "Installed"),
        ("failed", "Failed"),
        ("replaced", "Replaced"),
    ]
    SOURCE_CHOICES = [("upload", "Upload"), ("url", "URL")]
    KIND_CHOICES = [("pack", "Pack"), ("bundle", "Bundle")]

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    tenant = models.ForeignKey(Tenant, on_delete=models.CASCADE, related_name="model_packs")
    #: A pack, or a bundle of packs (its run: check, install, report).
    kind = models.CharField(max_length=8, choices=KIND_CHOICES, default="pack",
                            db_default="pack")
    #: pack.yaml ``id``, ``name``, ``version``, ``license`` and ``author``.
    slug = models.CharField(max_length=100, blank=True, default="")
    name = models.CharField(max_length=200, blank=True, default="")
    version = models.CharField(max_length=50, blank=True, default="")
    license = models.CharField(max_length=100, blank=True, default="")
    author = models.CharField(max_length=200, blank=True, default="")
    source = models.CharField(max_length=8, choices=SOURCE_CHOICES, default="upload")
    source_url = models.CharField(max_length=1024, blank=True, default="")
    filename = models.CharField(max_length=255, blank=True, default="")
    #: SHA-256 of the archive as received, and its size in bytes.
    sha256 = models.CharField(max_length=64, blank=True, default="")
    size = models.BigIntegerField(default=0)
    #: The archive's files: [{"path": …, "size": n}, …].
    files = models.JSONField(default=list, blank=True)
    status = models.CharField(max_length=12, choices=STATUS_CHOICES, default="checking")
    #: Live progress of the current step: {"phase": …, "done": n, "total": n}.
    progress = models.JSONField(default=dict, blank=True)
    #: The check: {"check": <pack checker report>, "import": <dry run>}.
    report = models.JSONField(default=dict, blank=True)
    #: The install: {"created": n, "matched": n, "errors": n, "types": [...]}.
    result = models.JSONField(default=dict, blank=True)
    replace_photos = models.BooleanField(default=False)
    #: Update from pack: the pack's templates and lifecycle replace what was
    #: changed here (api.model_pack_update).
    overwrite = models.BooleanField(default=False, db_default=False)
    #: Install by itself once the check finds nothing to review (the setup
    #: wizard's packs, api.model_pack_install.auto_review).
    auto_install = models.BooleanField(default=False, db_default=False)
    #: pack.yaml ``requires``: the ids of the packs this one needs.
    requires = models.JSONField(default=list, blank=True, db_default=[])
    #: A pack installed from a bundle: the bundle's run, and its
    #: bundle.yaml ``id``, ``name`` and ``version`` (kept when the run is
    #: forgotten).
    bundle = models.ForeignKey(
        "self", on_delete=models.SET_NULL, null=True, blank=True, related_name="bundle_packs",
    )
    bundle_slug = models.CharField(max_length=100, blank=True, default="", db_default="")
    bundle_name = models.CharField(max_length=200, blank=True, default="", db_default="")
    bundle_version = models.CharField(max_length=50, blank=True, default="", db_default="")
    error = models.TextField(blank=True, default="")
    created_by = models.ForeignKey(
        "auth.User", on_delete=models.SET_NULL, null=True, blank=True, related_name="+",
    )
    installed_at = models.DateTimeField(null=True, blank=True)
    installed_by = models.ForeignKey(
        "auth.User", on_delete=models.SET_NULL, null=True, blank=True, related_name="+",
    )

    class Meta:
        ordering = ["-created_at"]
        indexes = [models.Index(fields=["tenant", "slug", "-created_at"])]

    def __str__(self) -> str:
        label = self.name or self.slug or self.filename or str(self.id)
        return f"{label} {self.version}".strip()


#: What an accessory is (export spec §13): a cable plug, a transceiver
#: (with its connector seated) or a power cord's plug.
ACCESSORY_KIND_CHOICES = [
    ("plug", "Plug"), ("transceiver", "Transceiver"), ("cord", "Cord"),
    ("blanking", "Blanking panel"), ("cable-manager", "Cable manager"),
    ("shelf", "Shelf"),
]


class AccessoryType(TimestampedModel):
    """A part Danbyte seats in a cabled port on a 3D model - an RJ45 plug,
    an SFP with its LC connector, a DAC head, a power cord (api.port_plugs,
    docs/dcim/model-packs.md → Accessory types). Comes with a model pack
    (``accessory-types/<Vendor>/<NAME>.yaml``) and is tenant-wide like
    module types; a port takes the part whose ``fits`` names its type."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    tenant = models.ForeignKey(
        Tenant, on_delete=models.CASCADE, related_name="accessory_types"
    )
    vendor = models.CharField(max_length=100, blank=True, default="")
    name = models.CharField(max_length=100)
    kind = models.CharField(max_length=16, choices=ACCESSORY_KIND_CHOICES, default="plug")
    connector = models.CharField(
        max_length=32, blank=True, default="",
        help_text="The connector it ends in: rj45, lc, mpo, dac, iec-c13, usb-mini-b…",
    )
    fits = models.JSONField(
        default=list, blank=True,
        help_text="The interface, console port and power port type slugs it plugs into.",
    )
    # A real transceiver's vendor part numbers (``parts:`` in the pack), its
    # standard and wavelength (export spec §13). A recorded transceiver
    # whose part ID one of these names draws this part (api.port_plugs).
    parts = models.JSONField(
        default=list, blank=True, db_default=models.Value([], models.JSONField()),
        help_text="The vendor part numbers this model stands for.",
    )
    standard = models.CharField(max_length=64, blank=True, default="", db_default="")
    wavelength_nm = models.PositiveIntegerField(null=True, blank=True)
    reach_m = models.PositiveIntegerField(null=True, blank=True)
    # A cord's run (``cable:`` in the pack, export spec §13 v1.9):
    # {profile: zipcord | round, jacket_mm, pitch_mm, min_bend_mm}, or null.
    # Danbyte draws the cable from the part's ``cable`` empty with it.
    cable = models.JSONField(null=True, blank=True, default=None)
    # A rack part's height (blanking panels, cable managers, shelves; the
    # export spec §14).
    u_height = models.PositiveSmallIntegerField(
        null=True, blank=True, validators=[MinValueValidator(1), MaxValueValidator(10)],
    )
    # A cable manager's inner channel ({kind, inner_w_mm, inner_d_mm}) from
    # its model's ``path`` empty (api.rack_pathways.manager_pathway); a 0U
    # one (no ``u_height``) is a vertical manager a rack's pathway can be.
    pathway = models.JSONField(null=True, blank=True, default=None)
    model_3d = models.FileField(
        upload_to=device_model_path, blank=True, null=True, max_length=255,
        help_text="The part's 3D model (binary glTF, .glb).",
    )
    # A rack part's faces, drawn in the rack elevation (``model3d.renders``).
    front_image = models.ImageField(upload_to="device-type-images/", blank=True, null=True)
    rear_image = models.ImageField(upload_to="device-type-images/", blank=True, null=True)
    # The pack that brought it: {name, version}.
    pack_import = models.JSONField(null=True, blank=True, default=None, editable=False)
    # The fields changed by hand since (``fits``, ``parts``, ``standard``,
    # ``wavelength_nm``, ``reach_m``, ``cable``, ``model``): a pack re-import
    # keeps them (api.port_plugs.apply_accessory).
    hand_edited = models.JSONField(
        default=list, blank=True, db_default=models.Value([], models.JSONField()),
    )

    class Meta:
        ordering = ["vendor", "name"]
        constraints = [
            models.UniqueConstraint(fields=["tenant", "vendor", "name"],
                                    name="api_accessorytype_unique_name"),
        ]

    def __str__(self) -> str:
        return f"{self.vendor} {self.name}".strip()


class PortPart(TimestampedModel):
    """A port as a 3D part - an RJ45 jack, an SFP cage, an LC adapter, an
    IEC inlet - that generated models place at every port of the types it
    stands for (api.port_parts, docs/dcim/model-packs.md → Port parts).
    Comes with a model pack (``port-parts/index.yaml``) and is tenant-wide
    like accessory types; matched by name on re-import."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    tenant = models.ForeignKey(Tenant, on_delete=models.CASCADE, related_name="port_parts")
    name = models.CharField(max_length=64)
    # The cut-out the face needs, [w, h] mm; how deep it runs behind the
    # face; the usual centre-to-centre spacing when ganged, [x, y] mm.
    opening_mm = models.JSONField(default=list)
    depth_mm = models.FloatField(default=0.0)
    pitch_mm = models.JSONField(default=list)
    # Where a plug or transceiver seats, [z, y] mm from the opening's centre
    # (z out of the face), or null: on the face plane.
    seat_mm = models.JSONField(null=True, blank=True, default=None)
    # The interface, console, power and patch port type slugs it stands for.
    port_types = models.JSONField(default=list, blank=True)
    # Its ``led:`` node names and its ``cover:`` nodes (a fibre adapter's
    # dust caps, hidden while a plug is seated).
    leds = models.JSONField(default=list, blank=True)
    covers = models.JSONField(default=list, blank=True)
    comments = models.TextField(blank=True, default="")
    sha256 = models.CharField(max_length=64, blank=True, default="")
    triangles = models.PositiveIntegerField(default=0)
    # Its model's bounding box in its own frame, [[x, y, z], [x, y, z]] m.
    box = models.JSONField(null=True, blank=True, default=None)
    model_3d = models.FileField(
        upload_to=device_model_path, blank=True, null=True, max_length=255,
        help_text="The part's 3D model (binary glTF, .glb).",
    )
    # The pack that brought it: {pack: {name, version, id}, file}.
    pack_import = models.JSONField(null=True, blank=True, default=None, editable=False)

    class Meta:
        ordering = ["name"]
        constraints = [
            models.UniqueConstraint(fields=["tenant", "name"],
                                    name="api_portpart_unique_name"),
        ]

    def __str__(self) -> str:
        return self.name


class TopologyView(NumIdMixin, TimestampedModel):
    """A saved topology-map view: the filter set plus hand-tuned node
    positions, so a curated diagram survives reloads and re-layouts."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    tenant = models.ForeignKey(
        Tenant, on_delete=models.CASCADE, related_name="topology_views"
    )
    name = models.CharField(max_length=128)
    # {"filters": {site, role, status, tag, collapse, color_mode, …},
    #  "positions": {"dev:<uuid>": [x, y], …}}
    state = models.JSONField(default=dict, blank=True)

    class Meta:
        unique_together = ("tenant", "name")
        ordering = ["name"]

    def __str__(self) -> str:
        return self.name


# Device-type weights are stored in vendor units; budgets compare in kg.
WEIGHT_TO_KG = {"kg": 1, "g": 0.001, "lb": 0.45359237, "oz": 0.028349523125}


def weight_kg(value, unit) -> float | None:
    if value is None or unit not in WEIGHT_TO_KG:
        return None
    return float(value) * WEIGHT_TO_KG[unit]


class RackKit(TimestampedModel):
    """A kit of parts the 3D room builds racks from (api.rack_kits, the
    export spec §14): posts repeated per unit, beams and panels stretched to
    the rack's size, doors, roof and base variants. Comes with a model pack
    (``rack-kits/<Vendor>/<NAME>/kit.yaml``) and is tenant-wide like
    accessory types; rack types and racks point at one by ``kit``."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    tenant = models.ForeignKey(Tenant, on_delete=models.CASCADE, related_name="rack_kits")
    vendor = models.CharField(max_length=100, blank=True, default="")
    name = models.CharField(max_length=100)
    frame = models.CharField(max_length=16, choices=FRAME_CHOICES, default="cabinet")
    widths_mm = models.JSONField(default=list, blank=True)
    depths_mm = models.JSONField(default=list, blank=True)
    # {name: "#rrggbb"}: the base colours the FRAME material may take.
    colours = models.JSONField(default=dict, blank=True)
    # What the kit's model holds, read at import: {name: {stretch, ref_mm}}.
    parts = models.JSONField(default=dict, blank=True)
    # Its pathways, entries and 0U channels (api.rack_pathways.scan_pathways),
    # read at import; null for a kit imported before Danbyte read them.
    pathways = models.JSONField(null=True, blank=True, default=None)
    model_3d = models.FileField(
        upload_to=device_model_path, blank=True, null=True, max_length=255,
        help_text="Every part of the kit, as named objects (.glb).",
    )
    model_3d_far = models.FileField(
        upload_to=device_model_path, blank=True, null=True, max_length=255,
        help_text="The far-off box (.glb).",
    )
    # The pack that brought it: {pack: {name, version}, file, far, triangles}.
    pack_import = models.JSONField(null=True, blank=True, default=None, editable=False)

    class Meta:
        ordering = ["vendor", "name"]
        constraints = [
            models.UniqueConstraint(fields=["tenant", "vendor", "name"],
                                    name="api_rackkit_unique_name"),
        ]

    def __str__(self) -> str:
        return f"{self.vendor} {self.name}".strip()


class Rack(NumIdMixin, TimestampedModel, CustomFieldsMixin, TaggableMixin):
    """A physical equipment rack at a site. Devices occupy unit positions."""

    WIDTH_CHOICES = [(10, '10"'), (19, '19"'), (21, '21"'), (23, '23"')]

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    tenant = models.ForeignKey(
        Tenant, on_delete=models.CASCADE, related_name="racks"
    )
    name = models.CharField(max_length=128)
    facility_id = models.CharField(
        max_length=64, blank=True, default="",
        help_text="The rack's ID in the facility (e.g. row/position label).",
    )
    site = models.ForeignKey(
        Site, on_delete=models.PROTECT, related_name="racks"
    )
    role = models.ForeignKey(
        RackRole, on_delete=models.SET_NULL, null=True, blank=True,
        related_name="racks",
    )
    rack_type = models.ForeignKey(
        "RackType", on_delete=models.SET_NULL, null=True, blank=True,
        related_name="racks",
        help_text="The cabinet model this rack is an instance of.",
    )
    status = models.ForeignKey(
        "Status", on_delete=models.PROTECT, null=True, blank=True,
        related_name="racks",
    )
    location = models.ForeignKey(
        "Location", on_delete=models.SET_NULL, null=True, blank=True,
        related_name="racks",
        help_text="Physical location within the site (building / floor / room).",
    )
    room = models.ForeignKey(
        "Room", on_delete=models.SET_NULL, null=True, blank=True,
        related_name="racks",
    )
    width = models.PositiveSmallIntegerField(
        choices=WIDTH_CHOICES, default=19, help_text="Rail-to-rail width, inches."
    )
    max_weight = models.DecimalField(
        max_digits=8, decimal_places=2, null=True, blank=True,
        help_text="Load budget (see max_weight_unit) - what the rack/floor is "
        "rated to carry. Devices sum against it via their type's weight.",
    )
    max_weight_unit = models.CharField(
        max_length=8, choices=DeviceType.WEIGHT_UNIT_CHOICES,
        blank=True, default="",
    )
    # A power budget: what the rack may draw (a cooling or contract limit),
    # whatever its feeds could deliver. When set, rack capacity measures
    # demand against it (api.capacity.rack_power).
    max_power_w = models.PositiveIntegerField(
        null=True, blank=True,
        help_text="Power budget in watts. When set, demand is measured "
        "against it instead of the feeds.",
    )
    # What the rack's cooling takes and how much heat it removes (#434): the
    # capability decides which hardware may be placed in it (api.cooling),
    # the capacity is what its heat load is measured against
    # (api.capacity.rack_cooling).
    cooling_capability = models.CharField(
        max_length=16, choices=COOLING_CAPABILITY_CHOICES, blank=True,
        default="", db_default="",
        help_text="What the rack's cooling takes. Blank: not recorded, so "
        "nothing is checked.",
    )
    cooling_capacity_w = models.PositiveIntegerField(
        null=True, blank=True,
        help_text="Heat the rack's cooling removes, in watts.",
    )
    u_height = models.PositiveSmallIntegerField(
        default=42, help_text="Height in rack units (U)."
    )
    starting_unit = models.PositiveSmallIntegerField(
        default=1, help_text="Number of the bottom unit."
    )
    desc_units = models.BooleanField(
        default=False, help_text="Number units top-to-bottom instead of bottom-up.",
    )
    # Cabinet outer dimensions - the physical footprint (frame included), used
    # by the 3D room view and scaled drawings. Blank = plausible render
    # defaults (depth 1000 mm; width = rail width + 150 mm frame).
    outer_width_mm = models.PositiveSmallIntegerField(
        null=True, blank=True,
        validators=[MinValueValidator(100), MaxValueValidator(2000)],
        help_text="Cabinet outer width in millimetres (blank = derived).",
    )
    outer_depth_mm = models.PositiveSmallIntegerField(
        null=True, blank=True,
        validators=[MinValueValidator(100), MaxValueValidator(3000)],
        help_text="Cabinet outer depth in millimetres (blank = 1000).",
    )
    # The Look (api.rack_look): null takes the rack type's.
    frame = models.CharField(max_length=16, choices=FRAME_CHOICES, null=True, blank=True)
    rail_front_mm = models.PositiveSmallIntegerField(
        null=True, blank=True,
        validators=[MaxValueValidator(1000)],
        help_text="Front of the rack to the front rail in millimetres.",
    )
    rail_depth_mm = models.PositiveSmallIntegerField(
        null=True, blank=True,
        validators=[MinValueValidator(100), MaxValueValidator(2000)],
        help_text="Front to rear rail distance in millimetres.",
    )
    front_door = models.CharField(max_length=16, choices=DOOR_CHOICES, null=True, blank=True)
    rear_door = models.CharField(max_length=16, choices=DOOR_CHOICES, null=True, blank=True)
    hinge = models.CharField(max_length=5, choices=HINGE_CHOICES, null=True, blank=True)
    side_panels = models.BooleanField(null=True, blank=True)
    top = models.CharField(max_length=8, choices=TOP_CHOICES, null=True, blank=True)
    base = models.CharField(max_length=8, choices=BASE_CHOICES, null=True, blank=True)
    colour = models.CharField(max_length=16, null=True, blank=True,
                              validators=[validate_rack_colour])
    kit = models.ForeignKey(
        "RackKit", on_delete=models.SET_NULL, null=True, blank=True,
        related_name="racks",
    )
    blanking_fill = models.BooleanField(
        null=True, blank=True,
        help_text="Draw blanking panels in empty units (3D only, never counted).",
    )
    description = models.TextField(blank=True)

    class Meta:
        ordering = [natural("site__name"), natural("name")]
        constraints = [
            models.UniqueConstraint(
                fields=["site", "name"], name="uniq_rack_site_name"
            )
        ]

    def __str__(self) -> str:
        return self.name

    def clean(self):
        from .rooms import clean_room

        clean_room(self)


class RackType(NumIdMixin, TimestampedModel, TaggableMixin):
    """A reusable rack profile - manufacturer/model plus the physical
    dimensions a cabinet of that model always has. Picking one on a rack
    pre-fills the dims (client-side; the rack stays the source of truth),
    and its accessories can stamp side-mounted 0U gear onto new racks."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    tenant = models.ForeignKey(
        Tenant, on_delete=models.CASCADE, related_name="rack_types"
    )
    manufacturer = models.ForeignKey(
        Manufacturer, on_delete=models.SET_NULL, null=True, blank=True,
        related_name="rack_types",
    )
    name = models.CharField(max_length=128)
    width = models.PositiveSmallIntegerField(
        choices=Rack.WIDTH_CHOICES, default=19,
        help_text="Rail-to-rail width, inches.",
    )
    u_height = models.PositiveSmallIntegerField(
        default=42, help_text="Height in rack units (U)."
    )
    starting_unit = models.PositiveSmallIntegerField(
        default=1, help_text="Number of the bottom unit."
    )
    desc_units = models.BooleanField(
        default=False,
        help_text="Number units top-to-bottom instead of bottom-up.",
    )
    outer_width_mm = models.PositiveSmallIntegerField(
        null=True, blank=True,
        validators=[MinValueValidator(100), MaxValueValidator(2000)],
        help_text="Cabinet outer width in millimetres (blank = derived).",
    )
    outer_depth_mm = models.PositiveSmallIntegerField(
        null=True, blank=True,
        validators=[MinValueValidator(100), MaxValueValidator(3000)],
        help_text="Cabinet outer depth in millimetres (blank = 1000).",
    )
    max_weight = models.DecimalField(
        max_digits=8, decimal_places=2, null=True, blank=True,
        help_text="Load budget this cabinet model is rated for.",
    )
    max_weight_unit = models.CharField(
        max_length=8, choices=DeviceType.WEIGHT_UNIT_CHOICES,
        blank=True, default="",
    )
    # The power budget and cooling a rack of this model starts with
    # (Rack.max_power_w, Rack.cooling_capability, Rack.cooling_capacity_w).
    max_power_w = models.PositiveIntegerField(
        null=True, blank=True,
        help_text="Power budget in watts a rack of this model starts with.",
    )
    cooling_capability = models.CharField(
        max_length=16, choices=COOLING_CAPABILITY_CHOICES, blank=True,
        default="", db_default="",
        help_text="What the cooling of this model takes.",
    )
    cooling_capacity_w = models.PositiveIntegerField(
        null=True, blank=True,
        help_text="Heat the cooling of this model removes, in watts.",
    )
    # The Look (api.rack_look): what a rack of this model is drawn as.
    frame = models.CharField(max_length=16, choices=FRAME_CHOICES, default="cabinet",
                             db_default="cabinet")
    rail_front_mm = models.PositiveSmallIntegerField(
        null=True, blank=True,
        validators=[MaxValueValidator(1000)],
        help_text="Front of the rack to the front rail in millimetres (blank = the kit's).",
    )
    rail_depth_mm = models.PositiveSmallIntegerField(
        null=True, blank=True,
        validators=[MinValueValidator(100), MaxValueValidator(2000)],
        help_text="Front to rear rail distance in millimetres (blank = derived).",
    )
    rail_limits = models.JSONField(
        default=dict, blank=True, db_default=models.Value({}, models.JSONField()),
        help_text="How far the rails can be moved: front_min, front_max, depth_min, depth_max.",
    )
    front_door = models.CharField(max_length=16, choices=DOOR_CHOICES,
                                  default="perforated", db_default="perforated")
    rear_door = models.CharField(max_length=16, choices=DOOR_CHOICES,
                                 default="split-perforated", db_default="split-perforated")
    hinge = models.CharField(max_length=5, choices=HINGE_CHOICES, default="left",
                             db_default="left")
    side_panels = models.BooleanField(default=True, db_default=True)
    top = models.CharField(max_length=8, choices=TOP_CHOICES, default="vented",
                           db_default="vented")
    base = models.CharField(max_length=8, choices=BASE_CHOICES, default="plinth",
                            db_default="plinth")
    colour = models.CharField(max_length=16, default="black", db_default="black",
                              validators=[validate_rack_colour])
    kit = models.ForeignKey(
        "RackKit", on_delete=models.SET_NULL, null=True, blank=True,
        related_name="rack_types",
    )
    blanking_fill = models.BooleanField(
        default=False, db_default=False,
        help_text="Draw blanking panels in empty units (3D only, never counted).",
    )
    description = models.TextField(blank=True)
    # The last model-pack import's meta block and the description it set
    # (api.model_pack_update).
    pack_state = models.JSONField(null=True, blank=True, default=None, editable=False)

    class Meta:
        ordering = ["name"]
        constraints = [
            models.UniqueConstraint(
                fields=["tenant", "name"], name="uniq_racktype_tenant_name"
            )
        ]

    def __str__(self) -> str:
        return self.name


class RackTypeAccessory(TimestampedModel):
    """Factory-fitted 0U gear on a rack model - typically vertical PDU
    strips. On rack creation the accessories can (opt-in) stamp one
    side-mounted device each, named ``{rack}-{label}``."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    rack_type = models.ForeignKey(
        RackType, on_delete=models.CASCADE, related_name="accessories"
    )
    device_type = models.ForeignKey(
        DeviceType, on_delete=models.PROTECT, related_name="+",
        help_text="Must be a 0U device type (vertical strips side-mount).",
    )
    label = models.CharField(
        max_length=64, help_text="Suffix for stamped devices (e.g. PDU-A)."
    )
    mount = models.CharField(max_length=12, choices=Device.MOUNT_CHOICES)
    face = models.CharField(
        max_length=5, choices=Device.FACE_CHOICES, blank=True, default="",
        help_text=("Which channel the strip bolts into. Blank draws it on "
                   "both elevations, which is rarely what a real PDU does."),
    )
    mount_offset_mm = models.SmallIntegerField(
        null=True, blank=True, validators=[MinValueValidator(MOUNT_OFFSET_MIN_MM)],
    )
    mount_span_u = models.PositiveSmallIntegerField(
        null=True, blank=True,
        validators=[MinValueValidator(1), MaxValueValidator(60)],
    )
    order = models.PositiveSmallIntegerField(default=0)

    class Meta:
        ordering = ["order", "label"]
        constraints = [
            models.UniqueConstraint(
                fields=["rack_type", "label"],
                name="uniq_racktypeaccessory_type_label",
            )
        ]

    def __str__(self) -> str:
        return f"{self.rack_type.name}:{self.label}"

    @property
    def tenant_id(self):
        """Owning tenant through the parent type. The audit trail stamps
        ``instance.tenant_id`` on every entry; without this the accessory
        (tenant-less AND site-less) would log NULL/NULL and fail closed out
        of its own tenant's history."""
        from django.core.exceptions import ObjectDoesNotExist

        try:
            return self.rack_type.tenant_id
        except ObjectDoesNotExist:
            return None


class RackPathway(TimestampedModel):
    """A cable pathway of a rack or a rack type (api.rack_pathways,
    docs/dcim/racks.md → Pathways): a vertical manager or channel, a
    horizontal manager, a cable entry or a 0U channel.

    With a ``key`` it overlays the pathway of that key the rack inherits
    (from its kit, its frame's defaults or its type): its set fields replace
    the inherited ones, blank and null inherit, and ``hidden`` hides or
    shows it. Without one it is a pathway of its own. Exactly one of
    ``rack`` and ``rack_type`` is set."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    tenant = models.ForeignKey(Tenant, on_delete=models.CASCADE, related_name="rack_pathways")
    rack = models.ForeignKey(
        "Rack", on_delete=models.CASCADE, null=True, blank=True, related_name="pathways",
    )
    rack_type = models.ForeignKey(
        RackType, on_delete=models.CASCADE, null=True, blank=True, related_name="pathways",
    )
    key = models.CharField(
        max_length=100, blank=True, default="",
        help_text="The inherited pathway this row changes; blank for one of its own.",
    )
    kind = models.CharField(max_length=12, choices=PATHWAY_KIND_CHOICES, blank=True, default="")
    subkind = models.CharField(max_length=8, choices=PATHWAY_SUBKIND_CHOICES, blank=True,
                               default="")
    side = models.CharField(max_length=5, choices=PATHWAY_SIDE_CHOICES, blank=True, default="")
    face = models.CharField(max_length=5, choices=PATHWAY_FACE_CHOICES, blank=True, default="")
    surface = models.CharField(max_length=6, choices=PATHWAY_SURFACE_CHOICES, blank=True,
                               default="", help_text="Where an entry is.")
    u_from = models.PositiveSmallIntegerField(null=True, blank=True)
    u_to = models.PositiveSmallIntegerField(null=True, blank=True)
    offset_mm = models.PositiveSmallIntegerField(
        null=True, blank=True, validators=[MaxValueValidator(500)],
        help_text="A 0U channel's lower end above its first unit.",
    )
    depth_mm = models.PositiveSmallIntegerField(
        null=True, blank=True, validators=[MaxValueValidator(3000)],
        help_text="A 0U channel's distance behind the front rail.",
    )
    x_mm = models.SmallIntegerField(
        null=True, blank=True, validators=[MinValueValidator(-1500), MaxValueValidator(1500)],
        help_text="An entry's centre right of the rack's centre, seen from the front.",
    )
    y_mm = models.PositiveSmallIntegerField(
        null=True, blank=True, validators=[MaxValueValidator(3000)],
        help_text="An entry's centre behind the rack's front.",
    )
    inner_w_mm = models.PositiveSmallIntegerField(
        null=True, blank=True, validators=[MinValueValidator(1), MaxValueValidator(2000)],
        help_text="Inner width, or an entry's opening width.",
    )
    inner_d_mm = models.PositiveSmallIntegerField(
        null=True, blank=True, validators=[MinValueValidator(1), MaxValueValidator(2000)],
        help_text="Inner depth, or an entry's opening height.",
    )
    fill_limit_pct = models.PositiveSmallIntegerField(
        null=True, blank=True, validators=[MinValueValidator(1), MaxValueValidator(100)],
        help_text="The usable share of the cross-section. Blank: 40 %.",
    )
    way_out = models.CharField(
        max_length=5, choices=PATHWAY_WAY_OUT_CHOICES, blank=True, default="", db_default="",
        help_text="The side cables leave a horizontal manager by; rear: through its brush.",
    )
    lid = models.CharField(
        max_length=4, choices=PATHWAY_LID_CHOICES, blank=True, default="", db_default="",
        help_text="Whether a manager's lid is on. Auto: on, and off while the 3D views show "
                  "cables.",
    )
    arrangement = models.JSONField(
        null=True, blank=True,
        help_text="What was chosen for the cables in a horizontal manager "
                  "(api.manager_cables); null: all automatic.",
    )
    accessory_type = models.ForeignKey(
        AccessoryType, on_delete=models.SET_NULL, null=True, blank=True, related_name="+",
        help_text="The cable manager model it is.",
    )
    device = models.ForeignKey(
        "Device", on_delete=models.SET_NULL, null=True, blank=True, related_name="+",
        help_text="A horizontal manager's device in its units.",
    )
    name = models.CharField(max_length=64, blank=True, default="")
    description = models.TextField(blank=True, default="")
    hidden = models.BooleanField(
        null=True, blank=True,
        help_text="Hide (true) or show (false) the inherited pathway; null inherits.",
    )

    class Meta:
        ordering = ["created_at", "id"]
        constraints = [
            models.CheckConstraint(
                condition=(models.Q(rack__isnull=False, rack_type__isnull=True)
                           | models.Q(rack__isnull=True, rack_type__isnull=False)),
                name="rackpathway_one_owner",
            ),
            models.UniqueConstraint(
                fields=["rack", "key"], condition=~models.Q(key=""),
                name="rackpathway_rack_key",
            ),
            models.UniqueConstraint(
                fields=["rack_type", "key"], condition=~models.Q(key=""),
                name="rackpathway_type_key",
            ),
            models.CheckConstraint(
                condition=(models.Q(u_from__isnull=True) | models.Q(u_to__isnull=True)
                           | models.Q(u_to__gte=models.F("u_from"))),
                name="rackpathway_units_order",
            ),
        ]

    def __str__(self) -> str:
        owner = self.rack if self.rack_id else self.rack_type
        return f"{owner}: {self.name or self.key or self.kind}"

    @property
    def resolved_key(self) -> str:
        """Its key in the rack's list (api.rack_pathways)."""
        return self.key or f"manual:{self.pk}"

    @property
    def search_title(self) -> str:
        """What search finds it by: a name, or a cable manager's model and
        unit. Blank for a rack type's, a hidden one, and one that only
        changes or pins what its rack inherits."""
        if not self.rack_id or self.hidden:
            return ""
        if self.name:
            return self.name
        if self.key or self.kind not in ("vertical", "horizontal") or not self.accessory_type_id:
            return ""
        unit = f" U{self.u_from}" if self.kind == "horizontal" and self.u_from else ""
        return f"{self.accessory_type.name}{unit}"


class CableWay(TimestampedModel):
    """A cable's way through one rack (api.cable_ways, docs/dcim/racks.md →
    Cable ways): the ordered pathway hops from its port to the rack's entry
    (``exit`` top / bottom / side) or, for both ends in one rack, to the far
    port (``exit`` port). One per cable and rack.

    ``hops`` is ``[{"pathway": <RackPathway id>, "key", "kind", "enter_u",
    "leave_u"}]``: every hop names a real row of the rack (``pin`` makes one
    for an inherited pathway), and its key, so a reset overlay still
    resolves. ``points`` is the way's polyline in the rack's own millimetres
    (x right of centre seen from the front, y behind the front, z above the
    floor) and ``length_mm`` its in-rack length.

    ``state``: *proposed* (worked out, not yet accepted; never counted),
    *recorded*, or *dismissed* (no way here, don't propose one). ``source``:
    *auto* (from the proposal engine) or *manual* (someone set the hops);
    an auto way is replaced when the cable's ends change, a manual one
    never is."""

    END_CHOICES = [("A", "A"), ("B", "B"), ("AB", "Both")]
    STATE_CHOICES = [("proposed", "Proposed"), ("recorded", "Recorded"),
                     ("dismissed", "Dismissed")]
    SOURCE_CHOICES = [("auto", "Automatic"), ("manual", "Manual")]
    EXIT_CHOICES = [("port", "Far port"), ("top", "Roof"), ("bottom", "Floor"),
                    ("side", "Side panel")]

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    tenant = models.ForeignKey(Tenant, on_delete=models.CASCADE, related_name="cable_ways")
    cable = models.ForeignKey(Cable, on_delete=models.CASCADE, related_name="ways")
    rack = models.ForeignKey("Rack", on_delete=models.CASCADE, related_name="cable_ways")
    end = models.CharField(max_length=2, choices=END_CHOICES)
    state = models.CharField(max_length=10, choices=STATE_CHOICES, default="recorded")
    source = models.CharField(max_length=6, choices=SOURCE_CHOICES, default="manual")
    exit = models.CharField(max_length=6, choices=EXIT_CHOICES, blank=True, default="")
    hops = models.JSONField(default=list, blank=True)
    points = models.JSONField(default=list, blank=True)
    length_mm = models.PositiveIntegerField(null=True, blank=True)
    reasons = models.JSONField(default=list, blank=True)

    class Meta:
        ordering = ["cable", "end", "created_at"]
        constraints = [
            models.UniqueConstraint(fields=["cable", "rack"], name="cableway_one_per_rack"),
        ]
        indexes = [models.Index(fields=["rack", "state"])]

    def __str__(self) -> str:
        try:
            return f"{self.cable} in {self.rack.name}"[:255]
        except Exception:  # noqa: BLE001 - a row mid-cascade
            return f"Cable way {self.pk}"


# ─── Cabinets (DIN-rail enclosures, #277) ────────────────────────────────────
class CabinetRole(NumIdMixin, TimestampedModel):
    """What a cabinet is for (distribution, control, metering, …). Coloured."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    tenant = models.ForeignKey(
        Tenant, on_delete=models.CASCADE, related_name="cabinet_roles"
    )
    name = models.CharField(max_length=128)
    slug = models.SlugField(max_length=128)
    color = models.CharField(max_length=7, blank=True, default="")
    description = models.TextField(blank=True)

    class Meta:
        ordering = ["name"]
        constraints = [
            models.UniqueConstraint(
                fields=["tenant", "slug"], name="uniq_cabinetrole_tenant_slug"
            )
        ]

    def __str__(self) -> str:
        return self.name


# A cabinet's sizes in whole millimetres, as enclosure datasheets give them:
# the mounting plate the rails sit on (inner) and the box around it (outer).
CABINET_SIZE_FIELDS = (
    "inner_width_mm", "inner_height_mm",
    "outer_width_mm", "outer_height_mm", "outer_depth_mm",
)
_CABINET_MM = [MinValueValidator(50), MaxValueValidator(5000)]
_CABINET_DEPTH_MM = [MinValueValidator(20), MaxValueValidator(3000)]


class CabinetType(NumIdMixin, TimestampedModel, TaggableMixin):
    """An enclosure model - manufacturer/model plus its plate and box sizes.
    A cabinet created from it copies the sizes; the cabinet stays the source
    of truth."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    tenant = models.ForeignKey(
        Tenant, on_delete=models.CASCADE, related_name="cabinet_types"
    )
    manufacturer = models.ForeignKey(
        Manufacturer, on_delete=models.SET_NULL, null=True, blank=True,
        related_name="cabinet_types",
    )
    name = models.CharField(max_length=128)
    inner_width_mm = models.PositiveSmallIntegerField(
        "plate width (mm)", validators=_CABINET_MM,
        help_text="Mounting plate width in millimetres.",
    )
    inner_height_mm = models.PositiveSmallIntegerField(
        "plate height (mm)", validators=_CABINET_MM,
        help_text="Mounting plate height in millimetres.",
    )
    outer_width_mm = models.PositiveSmallIntegerField(
        "outer width (mm)", null=True, blank=True, validators=_CABINET_MM,
        help_text="Enclosure outer width in millimetres.",
    )
    outer_height_mm = models.PositiveSmallIntegerField(
        "outer height (mm)", null=True, blank=True, validators=_CABINET_MM,
        help_text="Enclosure outer height in millimetres.",
    )
    outer_depth_mm = models.PositiveSmallIntegerField(
        "outer depth (mm)", null=True, blank=True, validators=_CABINET_DEPTH_MM,
        help_text="Enclosure outer depth in millimetres.",
    )
    description = models.TextField(blank=True)

    class Meta:
        ordering = ["name"]
        constraints = [
            models.UniqueConstraint(
                fields=["tenant", "name"], name="uniq_cabinettype_tenant_name"
            )
        ]

    def __str__(self) -> str:
        return self.name


class Cabinet(NumIdMixin, TimestampedModel, CustomFieldsMixin, TaggableMixin):
    """An enclosure at a site whose gear mounts on DIN rails, placed in
    millimetres rather than rack units."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    tenant = models.ForeignKey(
        Tenant, on_delete=models.CASCADE, related_name="cabinets"
    )
    name = models.CharField(max_length=128)
    facility_id = models.CharField(
        max_length=64, blank=True, default="",
        help_text="The cabinet's ID in the facility (e.g. a panel label).",
    )
    site = models.ForeignKey(
        Site, on_delete=models.PROTECT, related_name="cabinets"
    )
    location = models.ForeignKey(
        "Location", on_delete=models.SET_NULL, null=True, blank=True,
        related_name="cabinets",
    )
    room = models.ForeignKey(
        "Room", on_delete=models.SET_NULL, null=True, blank=True,
        related_name="cabinets",
    )
    role = models.ForeignKey(
        CabinetRole, on_delete=models.SET_NULL, null=True, blank=True,
        related_name="cabinets",
    )
    cabinet_type = models.ForeignKey(
        CabinetType, on_delete=models.SET_NULL, null=True, blank=True,
        related_name="cabinets",
    )
    status = models.ForeignKey(
        "Status", on_delete=models.PROTECT, null=True, blank=True,
        related_name="cabinets",
    )
    inner_width_mm = models.PositiveSmallIntegerField(
        "plate width (mm)", validators=_CABINET_MM,
        help_text="Mounting plate width in millimetres.",
    )
    inner_height_mm = models.PositiveSmallIntegerField(
        "plate height (mm)", validators=_CABINET_MM,
        help_text="Mounting plate height in millimetres.",
    )
    outer_width_mm = models.PositiveSmallIntegerField(
        "outer width (mm)", null=True, blank=True, validators=_CABINET_MM,
        help_text="Enclosure outer width in millimetres.",
    )
    outer_height_mm = models.PositiveSmallIntegerField(
        "outer height (mm)", null=True, blank=True, validators=_CABINET_MM,
        help_text="Enclosure outer height in millimetres.",
    )
    outer_depth_mm = models.PositiveSmallIntegerField(
        "outer depth (mm)", null=True, blank=True, validators=_CABINET_DEPTH_MM,
        help_text="Enclosure outer depth in millimetres.",
    )
    description = models.TextField(blank=True)

    class Meta:
        ordering = [natural("site__name"), natural("name")]
        constraints = [
            models.UniqueConstraint(
                fields=["site", "name"], name="uniq_cabinet_site_name"
            )
        ]

    def __str__(self) -> str:
        return self.name

    def clean(self):
        from .rooms import clean_room

        clean_room(self)


#: The DIN rail profiles, in the order lists show them. s7-1500 and s7-300 are
#: the Siemens SIMATIC mounting rails (6ES7590-1A..., 6ES7390-1A...).
DIN_PROFILE_CHOICES = [
    ("ts35", "TS 35"), ("ts15", "TS 15"), ("g32", "G 32"),
    ("s7-1500", "S7-1500"), ("s7-300", "S7-300"),
]
_RAIL_MM = [MinValueValidator(0), MaxValueValidator(5000)]


class _DinRailFields(models.Model):
    """A rail on a mounting plate: its left end and centreline, from the
    plate's top-left corner, and its length - in tenths of a millimetre.
    Written as a set through the parent and checked there (``api.din``)."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    label = models.CharField(max_length=32)
    profile = models.CharField(max_length=8, choices=DIN_PROFILE_CHOICES, default="ts35")
    x_mm = models.DecimalField(
        "left end (mm)", max_digits=6, decimal_places=1, validators=_RAIL_MM,
    )
    y_mm = models.DecimalField(
        "centreline (mm)", max_digits=6, decimal_places=1, validators=_RAIL_MM,
    )
    length_mm = models.DecimalField(
        "length (mm)", max_digits=6, decimal_places=1,
        validators=[MinValueValidator(10), MaxValueValidator(5000)],
    )

    class Meta:
        abstract = True

    def __str__(self) -> str:
        return self.label


class DinRail(TimestampedModel, _DinRailFields):
    cabinet = models.ForeignKey(Cabinet, on_delete=models.CASCADE, related_name="rails")

    class Meta:
        ordering = ["y_mm", "x_mm", "label"]
        constraints = [
            models.UniqueConstraint(
                fields=["cabinet", "label"], name="uniq_dinrail_cabinet_label"
            )
        ]

    @property
    def tenant_id(self):
        """The cabinet's, for anything that stamps a row's tenant."""
        return self.cabinet.tenant_id


class DinRailTemplate(TimestampedModel, _DinRailFields):
    """A rail every cabinet of the type starts with."""

    cabinet_type = models.ForeignKey(
        CabinetType, on_delete=models.CASCADE, related_name="rail_templates"
    )

    class Meta:
        ordering = ["y_mm", "x_mm", "label"]
        constraints = [
            models.UniqueConstraint(
                fields=["cabinet_type", "label"], name="uniq_dinrailtemplate_type_label"
            )
        ]

    @property
    def tenant_id(self):
        return self.cabinet_type.tenant_id


#: Which way a wiring duct runs on the plate.
DUCT_ORIENTATION_CHOICES = [("horizontal", "Horizontal"), ("vertical", "Vertical")]
_DUCT_MM = [MinValueValidator(10), MaxValueValidator(500)]


class _WiringDuctFields(models.Model):
    """A wiring duct on a mounting plate: its top-left corner, from the
    plate's top-left corner, its length along ``orientation`` and its width
    across it - in tenths of a millimetre. Written as a set through the parent
    and checked there (``api.cabinet_ducts``)."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    label = models.CharField(max_length=32)
    orientation = models.CharField(
        max_length=10, choices=DUCT_ORIENTATION_CHOICES, default="horizontal",
        help_text="Which way the duct runs on the plate.",
    )
    x_mm = models.DecimalField(
        "left edge (mm)", max_digits=6, decimal_places=1, validators=_RAIL_MM,
    )
    y_mm = models.DecimalField(
        "top edge (mm)", max_digits=6, decimal_places=1, validators=_RAIL_MM,
    )
    length_mm = models.DecimalField(
        "length (mm)", max_digits=6, decimal_places=1,
        validators=[MinValueValidator(10), MaxValueValidator(5000)],
    )
    width_mm = models.DecimalField(
        "width (mm)", max_digits=5, decimal_places=1, default=40, validators=_DUCT_MM,
        help_text="Across the duct, on the plate.",
    )
    depth_mm = models.DecimalField(
        "depth (mm)", max_digits=5, decimal_places=1, default=60, validators=_DUCT_MM,
        help_text="How far the duct stands out from the plate.",
    )
    slotted = models.BooleanField(
        default=True, help_text="Slots in the side walls; off for solid walls.",
    )
    lid = models.BooleanField(default=True, help_text="The duct has a lid.")

    class Meta:
        abstract = True

    def __str__(self) -> str:
        return self.label


class CabinetDuct(TimestampedModel, _WiringDuctFields):
    cabinet = models.ForeignKey(Cabinet, on_delete=models.CASCADE, related_name="ducts")

    class Meta:
        ordering = ["y_mm", "x_mm", "label"]
        constraints = [
            models.UniqueConstraint(
                fields=["cabinet", "label"], name="uniq_cabinetduct_cabinet_label"
            )
        ]

    @property
    def tenant_id(self):
        """The cabinet's, for anything that stamps a row's tenant."""
        return self.cabinet.tenant_id


class CabinetDuctTemplate(TimestampedModel, _WiringDuctFields):
    """A wiring duct every cabinet of the type starts with."""

    cabinet_type = models.ForeignKey(
        CabinetType, on_delete=models.CASCADE, related_name="duct_templates"
    )

    class Meta:
        ordering = ["y_mm", "x_mm", "label"]
        constraints = [
            models.UniqueConstraint(
                fields=["cabinet_type", "label"], name="uniq_cabinetducttemplate_type_label"
            )
        ]

    @property
    def tenant_id(self):
        return self.cabinet_type.tenant_id


#: The sides of a cabinet a cable hole can be in; the door has none.
HOLE_SIDE_CHOICES = [
    ("top", "Top"), ("bottom", "Bottom"), ("left", "Left"), ("right", "Right"),
    ("rear", "Rear"),
]
HOLE_SHAPE_CHOICES = [("round", "Round"), ("rectangular", "Rectangular")]
_HOLE_MM = [MinValueValidator(1), MaxValueValidator(5000)]


class _CableHoleFields(models.Model):
    """A hole for cables in a side of a cabinet, placed by its middle, in
    tenths of a millimetre. Written as a set through the parent and checked
    there (``api.cabinet_holes``)."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    label = models.CharField(max_length=32)
    side = models.CharField(max_length=8, choices=HOLE_SIDE_CHOICES, default="top")
    shape = models.CharField(max_length=12, choices=HOLE_SHAPE_CHOICES, default="round")
    along_mm = models.DecimalField(
        "along the side (mm)", max_digits=6, decimal_places=1, validators=_RAIL_MM,
        help_text="The middle of the hole: from the left at the top, bottom and rear, "
                  "from the top on the left and right.",
    )
    across_mm = models.DecimalField(
        "across the side (mm)", max_digits=6, decimal_places=1, validators=_RAIL_MM,
        help_text="The middle of the hole: from the back of the cabinet, or from the top "
                  "at the rear.",
    )
    width_mm = models.DecimalField(
        "width (mm)", max_digits=6, decimal_places=1, default=25, validators=_HOLE_MM,
        help_text="Along the side; the diameter of a round hole.",
    )
    height_mm = models.DecimalField(
        "height (mm)", max_digits=6, decimal_places=1, null=True, blank=True,
        validators=_HOLE_MM, help_text="Across the side; empty for a round hole.",
    )

    class Meta:
        abstract = True

    def __str__(self) -> str:
        return self.label


class CabinetHole(TimestampedModel, _CableHoleFields):
    cabinet = models.ForeignKey(Cabinet, on_delete=models.CASCADE, related_name="holes")

    class Meta:
        ordering = ["side", "along_mm", "across_mm", "label"]
        constraints = [
            models.UniqueConstraint(
                fields=["cabinet", "label"], name="uniq_cabinethole_cabinet_label"
            )
        ]

    @property
    def tenant_id(self):
        """The cabinet's, for anything that stamps a row's tenant."""
        return self.cabinet.tenant_id


class CabinetHoleTemplate(TimestampedModel, _CableHoleFields):
    """A cable hole every cabinet of the type starts with."""

    cabinet_type = models.ForeignKey(
        CabinetType, on_delete=models.CASCADE, related_name="hole_templates"
    )

    class Meta:
        ordering = ["side", "along_mm", "across_mm", "label"]
        constraints = [
            models.UniqueConstraint(
                fields=["cabinet_type", "label"], name="uniq_cabinetholetemplate_type_label"
            )
        ]

    @property
    def tenant_id(self):
        return self.cabinet_type.tenant_id


# ─── Device roles + platforms (shared by Device + VirtualMachine) ────────────

#: The mountings a role or tile type may suggest for a new floor-plan tile
#: (a tray is always picked by hand).
DEFAULT_MOUNT_CHOICES = [("wall", "Wall"), ("ceiling", "Ceiling")]


class DeviceRole(NumIdMixin, TimestampedModel, CustomFieldsMixin, TaggableMixin):
    """Functional role of a device or VM (core switch, hypervisor, …). Coloured."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    tenant = models.ForeignKey(
        Tenant, on_delete=models.CASCADE, related_name="device_roles"
    )
    name = models.CharField(max_length=128)
    slug = models.SlugField(max_length=128)
    color = models.CharField(max_length=7, blank=True, default="")
    icon = models.CharField(
        max_length=48,
        blank=True,
        default="",
        help_text="Lucide icon name (e.g. server, router, cctv) - shown in "
                  "the role's badge on maps and floor plans.",
    )
    has_fov = models.BooleanField(
        default=False,
        help_text="Floor-plan tiles typed by this role get camera "
                  "field-of-view controls (e.g. a CCTV role).",
    )
    default_mount = models.CharField(
        max_length=8, choices=DEFAULT_MOUNT_CHOICES, blank=True, default="", db_default="",
        help_text="How a device with this role is mounted when it is put on a floor "
                  "plan. Blank: on the floor.",
    )
    is_patch_panel = models.BooleanField(
        default=False,
        help_text="Devices with this role are passive patch panels - hidden "
        "in topology by default and kept out of the level tiers.",
    )
    topology_photo_size = models.CharField(
        max_length=4, choices=TOPOLOGY_PHOTO_SIZE_CHOICES, blank=True,
        default="", db_default="",
        help_text="How wide the topology Diagram draws the photos of this role's devices. "
                  "Blank inherits.",
    )
    config_template = models.ForeignKey(
        "ExportTemplate", on_delete=models.SET_NULL, null=True, blank=True,
        related_name="+",
        help_text="Default config template for devices with this role.",
    )
    # Local to a site or global under enhanced site separation
    # (docs/access/site-separation.md#local-vs-global-catalog-entries).
    owning_site = models.ForeignKey(
        "Site", on_delete=models.SET_NULL, null=True, blank=True,
        related_name="+",
        help_text="Set = local to that site (enhanced site separation); "
        "empty = global to the tenant.",
    )
    description = models.TextField(blank=True)

    class Meta:
        ordering = ["name"]
        constraints = [
            models.UniqueConstraint(
                fields=["tenant", "slug"], name="uniq_devicerole_tenant_slug"
            )
        ]

    def __str__(self) -> str:
        return self.name


class PlatformGroup(NumIdMixin, TimestampedModel):
    """A grouping of platforms (Windows, Linux, network NOS, …).
    Self-nesting, so OS families can carry sub-families."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    tenant = models.ForeignKey(
        Tenant, on_delete=models.CASCADE, related_name="platform_groups"
    )
    name = models.CharField(max_length=128)
    slug = models.SlugField(max_length=128)
    parent = models.ForeignKey(
        "self", on_delete=models.SET_NULL, null=True, blank=True,
        related_name="children",
    )
    description = models.TextField(blank=True)

    class Meta:
        ordering = ["name"]
        constraints = [
            models.UniqueConstraint(
                fields=["tenant", "slug"], name="uniq_platformgroup_tenant_slug"
            )
        ]

    def clean(self):
        # Cycle guard - a group can't be its own ancestor.
        seen, node = {self.pk}, self.parent
        while node is not None:
            if node.pk in seen:
                from django.core.exceptions import ValidationError

                raise ValidationError({"parent": "This would create a cycle."})
            seen.add(node.pk)
            node = node.parent

    def __str__(self) -> str:
        return self.name


class Platform(NumIdMixin, TimestampedModel, LifecycleMixin, TaggableMixin):
    """An OS / software platform (Cisco IOS-XE, Ubuntu 22.04, VMware ESXi)."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    tenant = models.ForeignKey(
        Tenant, on_delete=models.CASCADE, related_name="platforms"
    )
    name = models.CharField(max_length=128)
    slug = models.SlugField(max_length=128)
    group = models.ForeignKey(
        PlatformGroup, on_delete=models.SET_NULL, null=True, blank=True,
        related_name="platforms",
    )
    manufacturer = models.ForeignKey(
        Manufacturer, on_delete=models.SET_NULL, null=True, blank=True,
        related_name="platforms",
    )
    config_template = models.ForeignKey(
        "ExportTemplate", on_delete=models.SET_NULL, null=True, blank=True,
        related_name="+",
        help_text="Default config template for devices on this platform.",
    )
    # The version operators want running (#395); devices and VMs on this
    # platform whose software_version differs are off target.
    target_version = models.CharField(max_length=64, blank=True, default="", db_default="")
    # A regex that reads the running version out of SNMP sysDescr (#451),
    # tried before the built-in extractors.
    version_pattern = models.CharField(
        max_length=255, blank=True, default="", db_default="",
        validators=[validate_version_pattern],
    )
    #: The OS's SPDX licence expression, for the SBOM (``api.sbom``).
    license = models.CharField(
        max_length=255, blank=True, default="", db_default="",
        validators=[validate_license_expression],
    )
    #: Package URL and CPE 2.3 templates for the SBOM ({version},
    #: {os_version}; ``api.package_ids``); blank = none.
    purl_template = models.CharField(
        max_length=255, blank=True, default="", db_default="", validators=[validate_purl],
    )
    cpe_template = models.CharField(
        max_length=255, blank=True, default="", db_default="", validators=[validate_cpe],
    )
    # Local to a site or global under enhanced site separation
    # (docs/access/site-separation.md#local-vs-global-catalog-entries).
    owning_site = models.ForeignKey(
        "Site", on_delete=models.SET_NULL, null=True, blank=True,
        related_name="+",
        help_text="Set = local to that site (enhanced site separation); "
        "empty = global to the tenant.",
    )
    description = models.TextField(blank=True)

    class Meta:
        ordering = ["name"]
        constraints = [
            models.UniqueConstraint(
                fields=["tenant", "slug"], name="uniq_platform_tenant_slug"
            )
        ]

    def __str__(self) -> str:
        return self.name


class PlatformVersion(TimestampedModel):
    """A software version of a platform (#395): whether it is approved, and
    where its file is. Danbyte keeps the address as text and never opens it."""

    APPROVED = "approved"
    NOT_APPROVED = "not_approved"
    STATUS_CHOICES = [(APPROVED, "Approved"), (NOT_APPROVED, "Not approved")]

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    tenant = models.ForeignKey(
        Tenant, on_delete=models.CASCADE, related_name="platform_versions"
    )
    platform = models.ForeignKey(
        Platform, on_delete=models.CASCADE, related_name="versions"
    )
    version = models.CharField(max_length=64)
    status = models.CharField(max_length=16, choices=STATUS_CHOICES, default=NOT_APPROVED)
    checksum = models.CharField(max_length=128, blank=True, default="",
                                validators=[validate_checksum])
    file_address = models.CharField(max_length=1000, blank=True, default="",
                                    validators=[validate_file_address])
    release_notes_url = models.URLField(max_length=500, blank=True, default="",
                                        validators=[validate_notes_url])
    note = models.TextField(blank=True, default="")

    class Meta:
        ordering = ["version"]
        constraints = [
            models.UniqueConstraint(
                fields=["platform", "version"], name="uniq_platformversion_platform_version"
            )
        ]

    @property
    def checksum_type(self) -> str:
        return checksum_type(self.checksum)

    def save(self, *args, **kwargs):
        self.checksum = clean_checksum(self.checksum)
        super().save(*args, **kwargs)

    def __str__(self) -> str:
        return f"{self.platform} {self.version}"


class PlatformTarget(TimestampedModel):
    """The version some of a platform's devices should run (#395), instead of
    the platform's own ``target_version``: those of a device type, a role, a
    site, or where all the given ones fit. ``api.software_target`` says which
    one counts.

    A target goes with its site, role or type. Emptying the field instead
    would make it count for more devices than somebody chose."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    tenant = models.ForeignKey(
        Tenant, on_delete=models.CASCADE, related_name="platform_targets"
    )
    platform = models.ForeignKey(
        Platform, on_delete=models.CASCADE, related_name="targets"
    )
    device_type = models.ForeignKey(
        "DeviceType", on_delete=models.CASCADE, null=True, blank=True, related_name="+",
    )
    role = models.ForeignKey(
        "DeviceRole", on_delete=models.CASCADE, null=True, blank=True, related_name="+",
    )
    site = models.ForeignKey(
        "Site", on_delete=models.CASCADE, null=True, blank=True, related_name="+",
    )
    version = models.CharField(max_length=64)

    class Meta:
        ordering = ["version"]
        constraints = [
            models.UniqueConstraint(
                fields=["platform", "device_type", "role", "site"],
                name="uniq_platformtarget_match", nulls_distinct=False,
            ),
            models.CheckConstraint(
                condition=models.Q(device_type__isnull=False)
                | models.Q(role__isnull=False) | models.Q(site__isnull=False),
                name="platformtarget_not_empty",
            ),
        ]

    def __str__(self) -> str:
        fits = [str(o) for o in (self.device_type, self.role, self.site) if o]
        return f"{self.platform} {self.version} ({', '.join(fits)})"


# ─── Applications and installed software (#436) ─────────────────────────────


class Application(NumIdMixin, TimestampedModel, CustomFieldsMixin, TaggableMixin):
    """Software a tenant runs - PostgreSQL, nginx, a Java runtime, an in-house
    app. A catalog like Platform; ``parent`` nests entries into a domain →
    process → application tree. The optional end-of-life product names the
    catalog entry; each install's version picks the cycle."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    tenant = models.ForeignKey(
        Tenant, on_delete=models.CASCADE, related_name="applications"
    )
    name = models.CharField(max_length=128)
    slug = models.SlugField(max_length=128)
    parent = models.ForeignKey(
        "self", on_delete=models.SET_NULL, null=True, blank=True,
        related_name="children",
    )
    manufacturer = models.ForeignKey(
        Manufacturer, on_delete=models.SET_NULL, null=True, blank=True,
        related_name="applications",
    )
    #: The end-of-life source and product (``compliance.eol_sources``);
    #: blank = not mapped. The cycles come from the installs' versions.
    eol_source = models.CharField(max_length=32, blank=True, default="", db_default="")
    eol_product = models.CharField(max_length=128, blank=True, default="", db_default="")
    #: The SPDX licence expression every install inherits unless it sets its
    #: own (``InstalledSoftware.license``); blank = unknown.
    license = models.CharField(
        max_length=255, blank=True, default="", db_default="",
        validators=[validate_license_expression],
    )
    #: Package URL and CPE 2.3 templates for the SBOM ({version},
    #: {os_version}; ``api.package_ids``); blank = none.
    purl_template = models.CharField(
        max_length=255, blank=True, default="", db_default="", validators=[validate_purl],
    )
    cpe_template = models.CharField(
        max_length=255, blank=True, default="", db_default="", validators=[validate_cpe],
    )
    #: Package names discovery links to this application (#451):
    #: ``"deb:nginx"``, ``"rpm:nginx"``, ``"deb:postgresql-*"``; a bare name
    #: means every Linux package type. Exact names or a ``*`` glob, never a
    #: regex (``api.package_names``).
    package_names = models.JSONField(default=list, blank=True, db_default=[])
    description = models.TextField(blank=True, default="", db_default="")

    class Meta:
        ordering = ["name"]
        constraints = [
            models.UniqueConstraint(
                fields=["tenant", "slug"], name="uniq_application_tenant_slug"
            )
        ]

    def __str__(self) -> str:
        return self.name

    def path_names(self) -> list[str]:
        """The names from the root down to this application."""
        names, node, seen = [], self, set()
        while node is not None and node.pk not in seen:
            seen.add(node.pk)
            names.append(node.name)
            node = node.parent
        return names[::-1]


class InstalledSoftware(NumIdMixin, TimestampedModel, CustomFieldsMixin, TaggableMixin):
    """One application at one version on one device or virtual machine.

    ``cycle`` is the end-of-life release cycle of the version: derived from
    the application's product on save unless someone set it
    (``cycle_manual``). ``eol_mapping`` is the shared (application, cycle)
    mapping the Lifecycle page and the ``eol_status`` check read.
    ``source`` and ``last_seen`` are kept for discovery."""

    SOURCE_CHOICES = [
        ("manual", "Manual"),
        ("import", "Import"),
        ("discovery", "Discovery"),
        ("group", "Group"),
    ]

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    tenant = models.ForeignKey(
        Tenant, on_delete=models.CASCADE, related_name="installed_software"
    )
    application = models.ForeignKey(
        Application, on_delete=models.PROTECT, related_name="installs"
    )
    device = models.ForeignKey(
        "Device", on_delete=models.CASCADE, null=True, blank=True,
        related_name="installed_software",
    )
    virtual_machine = models.ForeignKey(
        "VirtualMachine", on_delete=models.CASCADE, null=True, blank=True,
        related_name="installed_software",
    )
    version = models.CharField(max_length=64, blank=True, default="", db_default="")
    cycle = models.CharField(max_length=64, blank=True, default="", db_default="")
    cycle_manual = models.BooleanField(default=False, db_default=False)
    #: What it answers on: nginx on 80 and 443. All on its own device or VM.
    services = models.ManyToManyField("Service", blank=True, related_name="software")
    #: The first of ``services`` (``api.software_services``), for scripts and
    #: imports from before there could be several. Goes in a later release.
    service = models.ForeignKey(
        "Service", on_delete=models.SET_NULL, null=True, blank=True,
        related_name="installed_software",
    )
    #: Dates someone entered; each wins over the mapping's.
    release_date = models.DateField(null=True, blank=True)
    end_of_support = models.DateField(null=True, blank=True)
    source = models.CharField(max_length=10, choices=SOURCE_CHOICES, default="manual",
                              db_default="manual")
    last_seen = models.DateTimeField(null=True, blank=True)
    #: ``banner``: the version is what the program says on its port, so what a
    #: distribution fixed since does not show (``vulnerabilities.matching``).
    #: ``outpost``: what the Outpost on the host says (``discovery.outpost_findings``).
    #: Blank once somebody sets the version.
    version_source = models.CharField(max_length=8, blank=True, default="", db_default="",
                                      editable=False)
    #: The version discovery's package inventory reads for this install
    #: (#451): kept current on every read, never written over ``version``
    #: of an install a person made. Blank when no linked package is there.
    observed_version = models.CharField(max_length=64, blank=True, default="",
                                        db_default="", editable=False)
    eol_mapping = models.ForeignKey(
        "compliance.EolMapping", on_delete=models.SET_NULL, null=True, blank=True,
        related_name="installs", editable=False,
    )
    #: The application group whose assignment made this install
    #: (``source="group"``); cleared when the install stays after the group
    #: goes (``api.applications.release_installs``).
    group = models.ForeignKey(
        "ApplicationGroup", on_delete=models.SET_NULL, null=True, blank=True,
        related_name="installs",
    )
    #: An SPDX licence expression for this install only (a dual-licensed
    #: product under its commercial licence); blank = the application's.
    license = models.CharField(
        max_length=255, blank=True, default="", db_default="",
        validators=[validate_license_expression],
    )
    #: This install's own package URL and CPE, over the application's
    #: templates; blank = the application's.
    purl = models.CharField(
        max_length=255, blank=True, default="", db_default="", validators=[validate_purl],
    )
    cpe = models.CharField(
        max_length=255, blank=True, default="", db_default="", validators=[validate_cpe],
    )
    description = models.TextField(blank=True, default="", db_default="")

    class Meta:
        ordering = ["application__name", "version"]
        verbose_name_plural = "installed software"
        constraints = [
            models.CheckConstraint(
                condition=(
                    models.Q(device__isnull=False, virtual_machine__isnull=True)
                    | models.Q(device__isnull=True, virtual_machine__isnull=False)
                ),
                name="installedsoftware_one_parent",
            ),
            models.UniqueConstraint(
                fields=["application", "device", "virtual_machine", "version"],
                name="uniq_installedsoftware_app_parent_version",
                nulls_distinct=False,
            ),
        ]

    def __str__(self) -> str:
        return f"{self.application} {self.version}".strip()

    @property
    def parent(self):
        return self.device if self.device_id else self.virtual_machine

    @property
    def effective_license(self) -> str:
        """The install's own licence, else its application's."""
        return self.license or self.application.license

    def _package_id(self, own: str, template: str, render) -> str:
        parent = self.parent
        os_version = getattr(parent, "software_version", "") or ""
        return render(own or template, version=self.version, os_version=os_version)

    @property
    def effective_purl(self) -> str:
        """The install's package URL, else its application's template
        filled in; "" when none resolves (``api.package_ids``)."""
        from .package_ids import render_purl

        return self._package_id(self.purl, self.application.purl_template, render_purl)

    @property
    def effective_cpe(self) -> str:
        """The install's CPE, else its application's template filled in."""
        from .package_ids import render_cpe

        return self._package_id(self.cpe, self.application.cpe_template, render_cpe)

    #: Set by the scan that writes a new version from the banner.
    from_banner = False

    def save(self, *args, **kwargs):
        """Derive the cycle and point at the (application, cycle) mapping;
        a mapping no install uses any more goes."""
        from .applications import drop_unused_mappings, sync_install

        with transaction.atomic():
            before = service = None
            if not self._state.adding:
                before, version, source, service = (
                    type(self).objects.filter(pk=self.pk)
                    .values_list("eol_mapping_id", "version", "version_source", "service_id")
                    .first() or (None, "", "", None)
                )
                if source and source == self.version_source and version != self.version \
                        and not self.from_banner:
                    self.version_source = ""
                    if kwargs.get("update_fields") is not None:
                        kwargs["update_fields"] = {*kwargs["update_fields"], "version_source"}
            sync_install(self)
            if kwargs.get("update_fields") is not None:
                kwargs["update_fields"] = {
                    *kwargs["update_fields"], "cycle", "eol_mapping"}
            super().save(*args, **kwargs)
            if self.service_id != service and (
                    kwargs.get("update_fields") is None or "service" in kwargs["update_fields"]
                    or "service_id" in kwargs["update_fields"]):
                self.services.set([self.service_id] if self.service_id else [])
            if before and before != self.eol_mapping_id:
                drop_unused_mappings([before])

    def set_services(self, services) -> None:
        """Exactly these, in the change log as one change of the list."""
        from audit.bulk import log_field_change

        was = sorted(str(s) for s in self.services.all())
        self.services.set(services)
        log_field_change(self, "services", was, sorted(str(s) for s in services))

    def add_service(self, service) -> None:
        self.set_services([*self.services.all(), service])


class ApplicationGroup(NumIdMixin, TimestampedModel, CustomFieldsMixin, TaggableMixin):
    """A named set of applications - "RDS", "SCADA" - assigned to a device
    or VM in one step. Assigning it records one install per member
    (``api.applications.assign_group``); the inventory export names the
    groups so automation can set the host up. A tenant catalog like
    Application."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    tenant = models.ForeignKey(
        Tenant, on_delete=models.CASCADE, related_name="application_groups"
    )
    name = models.CharField(max_length=128)
    slug = models.SlugField(max_length=128)
    description = models.TextField(blank=True, default="", db_default="")

    class Meta:
        ordering = ["name"]
        constraints = [
            models.UniqueConstraint(
                fields=["tenant", "slug"], name="uniq_applicationgroup_tenant_slug"
            )
        ]

    def __str__(self) -> str:
        return self.name


class ApplicationGroupMember(models.Model):
    """One application of a group, with the version its installs start at
    and its place in the group's order."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    tenant = models.ForeignKey(
        Tenant, on_delete=models.CASCADE, related_name="+"
    )
    group = models.ForeignKey(
        ApplicationGroup, on_delete=models.CASCADE, related_name="members"
    )
    application = models.ForeignKey(
        Application, on_delete=models.CASCADE, related_name="group_memberships"
    )
    version = models.CharField(max_length=64, blank=True, default="", db_default="")
    position = models.PositiveIntegerField(default=0, db_default=0)

    class Meta:
        ordering = ["position", "application__name"]
        constraints = [
            models.UniqueConstraint(
                fields=["group", "application"], name="uniq_applicationgroupmember"
            )
        ]

    def __str__(self) -> str:
        return f"{self.group} - {self.application}"


class ApplicationGroupAssignment(models.Model):
    """An application group on exactly one device or virtual machine. A plain
    row - no tags, no custom fields - so it follows its host's site without
    being a rack-move subject."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    tenant = models.ForeignKey(
        Tenant, on_delete=models.CASCADE, related_name="+"
    )
    group = models.ForeignKey(
        ApplicationGroup, on_delete=models.CASCADE, related_name="assignments"
    )
    device = models.ForeignKey(
        "Device", on_delete=models.CASCADE, null=True, blank=True,
        related_name="application_group_assignments",
    )
    virtual_machine = models.ForeignKey(
        "VirtualMachine", on_delete=models.CASCADE, null=True, blank=True,
        related_name="application_group_assignments",
    )
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["group__name"]
        constraints = [
            models.CheckConstraint(
                condition=(
                    models.Q(device__isnull=False, virtual_machine__isnull=True)
                    | models.Q(device__isnull=True, virtual_machine__isnull=False)
                ),
                name="applicationgroupassignment_one_parent",
            ),
            models.UniqueConstraint(
                fields=["group", "device", "virtual_machine"],
                name="uniq_applicationgroupassignment",
                nulls_distinct=False,
            ),
        ]

    def __str__(self) -> str:
        host = self.device if self.device_id else self.virtual_machine
        return f"{self.group} on {host}"

    @property
    def parent(self):
        return self.device if self.device_id else self.virtual_machine


class ProtocolPortsMixin(models.Model):
    """A service's ports, per protocol.

    ``protocol`` + ``ports`` describe a service that speaks ONE protocol, which
    is most of them. A DNS server does not: it answers on TCP 53 *and* UDP 53,
    and forcing that into two records splits one service in two. So a service
    may instead carry ``protocol_ports`` - ``{"tcp": [53, 443], "udp": [53]}``.

    ``protocol``/``ports`` stay in step with it (they mirror the first block),
    so every existing reader, filter and export keeps working; ``port_map()``
    is the one accessor everything else should use.
    """

    protocol_ports = models.JSONField(
        default=dict, blank=True,
        help_text='Ports per protocol, e.g. {"tcp": [53, 443], "udp": [53]}. '
                  "Empty means the single protocol/ports pair applies.",
    )

    class Meta:
        abstract = True

    def port_map(self) -> dict:
        """``{protocol: [ports]}`` - the one shape callers should read."""
        pm = self.protocol_ports or {}
        if pm:
            return {k: list(v or []) for k, v in pm.items() if v}
        return {self.protocol: list(self.ports or [])} if self.ports else {}

    def _mirror_protocol_ports(self) -> None:
        """Keep the single-protocol pair pointing at the first block, so a
        reader that predates protocol_ports still sees a coherent service."""
        pm = {k: list(v or []) for k, v in (self.protocol_ports or {}).items() if v}
        if not pm:
            return
        first = next(
            (p for p, _ in self.PROTOCOL_CHOICES if p in pm), next(iter(pm))
        )
        self.protocol = first
        self.ports = pm[first]

    def save(self, *args, **kwargs):
        self._mirror_protocol_ports()
        super().save(*args, **kwargs)


class Service(ProtocolPortsMixin, NumIdMixin, TimestampedModel, CustomFieldsMixin, TaggableMixin):
    """A network service exposed by a device or VM - a name + protocol + one or
    more ports. Can spawn a monitoring check on its port (the Danbyte twist)."""

    PROTOCOL_CHOICES = [("tcp", "TCP"), ("udp", "UDP")]

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    tenant = models.ForeignKey(
        Tenant, on_delete=models.CASCADE, related_name="services"
    )
    name = models.CharField(max_length=128)
    protocol = models.CharField(
        max_length=4, choices=PROTOCOL_CHOICES, default="tcp"
    )
    ports = models.JSONField(default=list, help_text="List of port numbers.")
    device = models.ForeignKey(
        "Device", on_delete=models.CASCADE, null=True, blank=True,
        related_name="services",
    )
    virtual_machine = models.ForeignKey(
        "VirtualMachine", on_delete=models.CASCADE, null=True, blank=True,
        related_name="services",
    )
    # Optional specific IP the service answers on; defaults to the parent's
    # primary IP for the monitoring hook.
    ip_address = models.ForeignKey(
        "IPAddress", on_delete=models.SET_NULL, null=True, blank=True,
        related_name="services",
    )
    monitored = models.BooleanField(
        default=False,
        help_text="When on, each port is watched by a TCP/UDP check against the "
        "service's target IP (its own IP, else the parent's primary IP). "
        "Reconciled by monitoring.service_checks.sync_service_checks.",
    )
    description = models.TextField(blank=True)

    class Meta:
        ordering = ["name"]

    def __str__(self) -> str:
        return f"{self.name} ({self.protocol}/{','.join(map(str, self.ports or []))})"


class ServiceTemplate(ProtocolPortsMixin, NumIdMixin, TimestampedModel, CustomFieldsMixin, TaggableMixin):
    """A reusable service definition (e.g. "HTTPS - TCP 443"). Define a
    name + protocol + ports once, then reuse it when creating Services."""

    PROTOCOL_CHOICES = Service.PROTOCOL_CHOICES

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    tenant = models.ForeignKey(
        Tenant, on_delete=models.CASCADE, related_name="service_templates"
    )
    name = models.CharField(max_length=128)
    slug = models.SlugField(max_length=128)
    protocol = models.CharField(
        max_length=4, choices=PROTOCOL_CHOICES, default="tcp"
    )
    ports = models.JSONField(default=list, help_text="List of port numbers.")
    # The software behind the service (#436).
    application = models.ForeignKey(
        "Application", on_delete=models.SET_NULL, null=True, blank=True,
        related_name="service_templates",
    )
    description = models.TextField(blank=True)

    class Meta:
        ordering = ["name"]
        constraints = [
            models.UniqueConstraint(
                fields=["tenant", "slug"], name="uniq_servicetemplate_tenant_slug"
            )
        ]

    def __str__(self) -> str:
        return self.name


class NATRule(NumIdMixin, TimestampedModel, CustomFieldsMixin, TaggableMixin):
    """A NAT mapping - a port forward, a 1:1, a source NAT (#151).

    Documentation, not configuration: Danbyte records what the firewall is
    doing so the next person can answer "what is 203.0.113.10:443?" without
    reading a rule base they may not have access to. Nothing here is pushed
    anywhere.

    Both ends point at real :class:`IPAddress` rows wherever they exist, so a
    public address's page can show what it forwards to and an internal
    server's page can show what reaches it. Either end may be blank: the
    outside address of a masquerade rule is the firewall's own, and an
    address you have not recorded yet should not stop you writing the rule
    down.
    """

    KIND_CHOICES = [
        ("dnat", "Destination NAT (port forward)"),
        ("snat", "Source NAT"),
        ("static", "Static (1:1) NAT"),
        ("masquerade", "Masquerade"),
    ]
    #: "any" and "tcp-udp" are both real firewall choices and mean different
    #: things - one rule for every protocol, versus one for the two that
    #: carry ports.
    PROTOCOL_CHOICES = [
        ("tcp", "TCP"),
        ("udp", "UDP"),
        ("tcp-udp", "TCP/UDP"),
        ("icmp", "ICMP"),
        ("any", "Any"),
    ]

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    tenant = models.ForeignKey(
        Tenant, on_delete=models.CASCADE, related_name="nat_rules"
    )
    name = models.CharField(max_length=128)
    #: The firewall or router enforcing it. SET_NULL, not CASCADE: replacing
    #: the box does not mean the mapping stopped existing.
    device = models.ForeignKey(
        "Device", on_delete=models.SET_NULL, null=True, blank=True,
        related_name="nat_rules",
    )
    kind = models.CharField(max_length=12, choices=KIND_CHOICES, default="dnat")
    protocol = models.CharField(
        max_length=8, choices=PROTOCOL_CHOICES, default="tcp"
    )

    # ── outside ────────────────────────────────────────────────────────
    external_ip = models.ForeignKey(
        "IPAddress", on_delete=models.SET_NULL, null=True, blank=True,
        related_name="nat_external",
        help_text="The address reached from outside. Blank for masquerade, "
                  "which uses whatever the firewall's egress address is.",
    )
    #: A single port or an inclusive range - "443", "8000-8100", or blank for
    #: a protocol that has none. Text rather than a list because the two ends
    #: have to line up, and two lists of different lengths cannot.
    external_ports = models.CharField(max_length=32, blank=True, default="")

    # ── inside ─────────────────────────────────────────────────────────
    internal_ip = models.ForeignKey(
        "IPAddress", on_delete=models.SET_NULL, null=True, blank=True,
        related_name="nat_internal",
        help_text="The address traffic is translated to.",
    )
    internal_ports = models.CharField(max_length=32, blank=True, default="")

    # ── optional source restriction ────────────────────────────────────
    #: Who the rule applies to. A prefix for "our office only", an address
    #: for one peer; both blank means anyone.
    source_prefix = models.ForeignKey(
        "Prefix", on_delete=models.SET_NULL, null=True, blank=True,
        related_name="nat_rules",
    )
    source_ip = models.ForeignKey(
        "IPAddress", on_delete=models.SET_NULL, null=True, blank=True,
        related_name="nat_source",
    )
    #: The egress port a rule applies on - "masquerade on mgmt0". On the
    #: rule's device.
    out_interface = models.ForeignKey(
        "Interface", on_delete=models.SET_NULL, null=True, blank=True,
        related_name="nat_rules_out",
    )

    status = models.ForeignKey(
        "Status", on_delete=models.PROTECT, null=True, blank=True,
        related_name="nat_rules",
    )
    description = models.TextField(blank=True)

    class Meta:
        ordering = ["name"]

    def __str__(self) -> str:
        return self.name


# ─── Application flows (#163) ────────────────────────────────────────────────


def _flow_one_end(side: str) -> models.Q:
    """Exactly one of the side's address, range, prefix or "any" is set."""
    ip, rng, pfx, any_ = (f"{side}_ip", f"{side}_range", f"{side}_prefix", f"{side}_any")
    return (
        models.Q(**{f"{ip}__isnull": False, f"{rng}__isnull": True,
                    f"{pfx}__isnull": True, any_: False})
        | models.Q(**{f"{ip}__isnull": True, f"{rng}__isnull": False,
                      f"{pfx}__isnull": True, any_: False})
        | models.Q(**{f"{ip}__isnull": True, f"{rng}__isnull": True,
                      f"{pfx}__isnull": False, any_: False})
        | models.Q(**{f"{ip}__isnull": True, f"{rng}__isnull": True,
                      f"{pfx}__isnull": True, any_: True})
    )


class ApplicationFlow(NumIdMixin, TimestampedModel, CustomFieldsMixin, TaggableMixin):
    """Traffic an application needs: from one end to another, on a protocol
    and ports (#163). Documentation, like a NAT rule - nothing is pushed.

    Each end is exactly one of an address, a range, a prefix, or "any".
    Deleting the address, range or prefix an end names deletes the flow: a
    flow with a missing end describes nothing. ``service`` is the
    destination's service, when one is recorded."""

    PROTOCOL_CHOICES = NATRule.PROTOCOL_CHOICES
    DIRECTION_CHOICES = [
        ("one-way", "One way"),
        ("both", "Both ways"),
    ]

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    tenant = models.ForeignKey(
        Tenant, on_delete=models.CASCADE, related_name="application_flows"
    )
    application = models.ForeignKey(
        Application, on_delete=models.PROTECT, related_name="flows"
    )
    name = models.CharField(max_length=128)
    description = models.TextField(blank=True, default="", db_default="")

    source_ip = models.ForeignKey(
        "IPAddress", on_delete=models.CASCADE, null=True, blank=True,
        related_name="flows_from",
    )
    source_range = models.ForeignKey(
        "IPRange", on_delete=models.CASCADE, null=True, blank=True,
        related_name="flows_from",
    )
    source_prefix = models.ForeignKey(
        "Prefix", on_delete=models.CASCADE, null=True, blank=True,
        related_name="flows_from",
    )
    source_any = models.BooleanField(default=False, db_default=False)

    destination_ip = models.ForeignKey(
        "IPAddress", on_delete=models.CASCADE, null=True, blank=True,
        related_name="flows_to",
    )
    destination_range = models.ForeignKey(
        "IPRange", on_delete=models.CASCADE, null=True, blank=True,
        related_name="flows_to",
    )
    destination_prefix = models.ForeignKey(
        "Prefix", on_delete=models.CASCADE, null=True, blank=True,
        related_name="flows_to",
    )
    destination_any = models.BooleanField(default=False, db_default=False)

    protocol = models.CharField(
        max_length=8, choices=PROTOCOL_CHOICES, default="tcp", db_default="tcp"
    )
    #: Ports and inclusive ranges, comma-separated: "443", "80, 443",
    #: "8000-8100". Blank for ICMP and "any", or for every port.
    ports = models.CharField(max_length=128, blank=True, default="", db_default="")
    direction = models.CharField(
        max_length=8, choices=DIRECTION_CHOICES, default="one-way", db_default="one-way"
    )
    status = models.ForeignKey(
        "Status", on_delete=models.PROTECT, null=True, blank=True,
        related_name="application_flows",
    )
    service = models.ForeignKey(
        "Service", on_delete=models.SET_NULL, null=True, blank=True,
        related_name="application_flows",
    )

    # ── generated by a requirement ─────────────────────────────────────
    #: The requirement that made the row (``api.flow_requirements``). Null
    #: on a hand-made flow, and on one detached or kept after its
    #: requirement stopped applying.
    requirement = models.ForeignKey(
        "ApplicationFlowRequirement", on_delete=models.SET_NULL, null=True, blank=True,
        related_name="flows",
    )
    generated = models.BooleanField(default=False, db_default=False)
    #: The name was made by a requirement and names the hosts at its ends.
    #: It outlives a detach or release, so the name stays masked for a
    #: reader who may not view an end (``api.flow_names``); renaming the
    #: flow clears it.
    name_generated = models.BooleanField(default=False, db_default=False)
    #: Which pair of ends the row stands for, deterministic per requirement:
    #: ``<source end>|<destination end>``.
    binding_key = models.CharField(max_length=255, blank=True, default="", db_default="")
    #: The installs that put each host end there.
    source_install = models.ForeignKey(
        "InstalledSoftware", on_delete=models.SET_NULL, null=True, blank=True,
        related_name="flows_from",
    )
    destination_install = models.ForeignKey(
        "InstalledSoftware", on_delete=models.SET_NULL, null=True, blank=True,
        related_name="flows_to",
    )
    #: Fields someone changed on a generated row; the resolver leaves them.
    overridden_fields = models.JSONField(
        default=list, blank=True, db_default=models.Value([], models.JSONField()),
    )

    class Meta:
        ordering = ["application__name", "name"]
        constraints = [
            models.CheckConstraint(
                condition=_flow_one_end("source"), name="applicationflow_one_source",
            ),
            models.CheckConstraint(
                condition=_flow_one_end("destination"),
                name="applicationflow_one_destination",
            ),
            models.UniqueConstraint(
                fields=["application", "name"], name="uniq_applicationflow_app_name",
            ),
            models.UniqueConstraint(
                fields=["requirement", "binding_key"],
                condition=models.Q(requirement__isnull=False),
                name="uniq_applicationflow_requirement_key",
            ),
        ]
        indexes = [
            models.Index(fields=["tenant", "requirement"], name="appflow_tenant_req_idx"),
        ]

    def __str__(self) -> str:
        return self.name

    def end(self, side: str):
        """``(kind, object)`` of one end - ``("ip", IPAddress)`` or
        ``("any", None)``. ``side`` is ``source`` or ``destination``."""
        for kind in ("ip", "range", "prefix"):
            if getattr(self, f"{side}_{kind}_id"):
                return kind, getattr(self, f"{side}_{kind}")
        return "any", None


def _requirement_one_end(side: str) -> models.Q:
    """The side's kind names exactly the reference it uses: ``ip`` an
    address, ``app`` an application, and so on; ``self`` and ``any`` none."""
    refs = {"ip": f"{side}_ip", "range": f"{side}_range", "prefix": f"{side}_prefix",
            "app": f"{side}_application"}
    q = models.Q()
    for kind in ("self", "app", "ip", "range", "prefix", "any"):
        cond = models.Q(**{f"{side}_kind": kind})
        for k, field in refs.items():
            cond &= models.Q(**{f"{field}__isnull": k != kind})
        q |= cond
    return q


class ApplicationFlowRequirement(TimestampedModel, CustomFieldsMixin, TaggableMixin):
    """A flow an application needs, with ends that may be "the hosts of an
    application" instead of fixed addresses. The resolver
    (``api.flow_requirements``) documents it as one ``ApplicationFlow`` per
    pair of addresses, and keeps those rows in step as installs and
    addresses change. A tenant-wide catalog like ``Application``."""

    END_KINDS = [
        ("self", "This application"),
        ("app", "Hosts of an application"),
        ("ip", "Address"),
        ("range", "Range"),
        ("prefix", "Prefix"),
        ("any", "Any"),
    ]
    HOST_KINDS = ("self", "app")
    ADDRESS_CHOICES = [
        ("primary", "Primary address"),
        ("service", "Service address"),
        ("role", "Addresses with a role"),
        ("all", "Every address"),
    ]
    FAMILY_CHOICES = [("any", "Any"), ("ipv4", "IPv4"), ("ipv6", "IPv6")]
    PAIRING_CHOICES = [("all", "Every host"), ("same_site", "Same site")]
    STATE_CHOICES = [
        ("pending", "Pending"),
        ("resolved", "Resolved"),
        ("partial", "Partial"),
        ("unresolved", "Unresolved"),
        ("idle", "Idle"),
    ]

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    tenant = models.ForeignKey(
        Tenant, on_delete=models.CASCADE, related_name="application_flow_requirements"
    )
    application = models.ForeignKey(
        Application, on_delete=models.PROTECT, related_name="flow_requirements"
    )
    name = models.CharField(max_length=96)
    description = models.TextField(blank=True, default="", db_default="")

    source_kind = models.CharField(max_length=8, choices=END_KINDS, default="self")
    source_application = models.ForeignKey(
        Application, on_delete=models.PROTECT, null=True, blank=True,
        related_name="required_as_source",
    )
    source_ip = models.ForeignKey(
        "IPAddress", on_delete=models.CASCADE, null=True, blank=True, related_name="+",
    )
    source_range = models.ForeignKey(
        "IPRange", on_delete=models.CASCADE, null=True, blank=True, related_name="+",
    )
    source_prefix = models.ForeignKey(
        "Prefix", on_delete=models.CASCADE, null=True, blank=True, related_name="+",
    )
    source_address = models.CharField(
        max_length=8, choices=ADDRESS_CHOICES, blank=True, default="",
    )
    source_address_role = models.ForeignKey(
        "IPRole", on_delete=models.SET_NULL, null=True, blank=True, related_name="+",
    )

    destination_kind = models.CharField(max_length=8, choices=END_KINDS, default="app")
    destination_application = models.ForeignKey(
        Application, on_delete=models.PROTECT, null=True, blank=True,
        related_name="required_as_destination",
    )
    destination_ip = models.ForeignKey(
        "IPAddress", on_delete=models.CASCADE, null=True, blank=True, related_name="+",
    )
    destination_range = models.ForeignKey(
        "IPRange", on_delete=models.CASCADE, null=True, blank=True, related_name="+",
    )
    destination_prefix = models.ForeignKey(
        "Prefix", on_delete=models.CASCADE, null=True, blank=True, related_name="+",
    )
    destination_address = models.CharField(
        max_length=8, choices=ADDRESS_CHOICES, blank=True, default="",
    )
    destination_address_role = models.ForeignKey(
        "IPRole", on_delete=models.SET_NULL, null=True, blank=True, related_name="+",
    )

    family = models.CharField(max_length=4, choices=FAMILY_CHOICES, default="any")
    pairing = models.CharField(max_length=9, choices=PAIRING_CHOICES, default="all")
    protocol = models.CharField(
        max_length=8, choices=ApplicationFlow.PROTOCOL_CHOICES, default="tcp",
    )
    ports = models.CharField(max_length=128, blank=True, default="")
    direction = models.CharField(
        max_length=8, choices=ApplicationFlow.DIRECTION_CHOICES, default="one-way",
    )
    #: The status the generated flows carry (the application flow statuses).
    status = models.ForeignKey(
        "Status", on_delete=models.PROTECT, null=True, blank=True, related_name="+",
    )

    # Written by the resolver only.
    state = models.CharField(max_length=10, choices=STATE_CHOICES, default="pending")
    state_detail = models.CharField(max_length=255, blank=True, default="")
    generated_count = models.PositiveIntegerField(default=0)
    gap_count = models.PositiveIntegerField(default=0)
    resolved_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["application__name", "name"]
        constraints = [
            models.CheckConstraint(
                condition=_requirement_one_end("source"),
                name="appflowrequirement_one_source",
            ),
            models.CheckConstraint(
                condition=_requirement_one_end("destination"),
                name="appflowrequirement_one_destination",
            ),
            models.UniqueConstraint(
                fields=["application", "name"], name="uniq_appflowrequirement_app_name",
            ),
        ]

    def __str__(self) -> str:
        return self.name


class ApplicationFlowRequirementExclusion(models.Model):
    """A pair of ends someone removed from a requirement on purpose - by
    deleting or detaching its generated flow. The resolver skips it until
    the exclusion goes (Restore)."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    tenant = models.ForeignKey(Tenant, on_delete=models.CASCADE, related_name="+")
    requirement = models.ForeignKey(
        ApplicationFlowRequirement, on_delete=models.CASCADE, related_name="exclusions",
    )
    binding_key = models.CharField(max_length=255)
    label = models.CharField(max_length=255, blank=True, default="")
    created_by = models.ForeignKey(
        "auth.User", on_delete=models.SET_NULL, null=True, blank=True, related_name="+",
    )
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created_at"]
        constraints = [
            models.UniqueConstraint(
                fields=["requirement", "binding_key"], name="uniq_appflowreq_exclusion",
            ),
        ]

    def __str__(self) -> str:
        return self.label or self.binding_key


class DeviceTypeService(ProtocolPortsMixin, _ComponentTemplate):
    """A service template on a device type - like an interface/port template,
    but for a network service. Materialises a ``Service`` onto every new device
    of the type (see ``materialize_device_components``). ``monitor`` carries
    through to the materialised service's ``monitored`` flag so a whole fleet is
    watched from one place. Tenant scope is inherited via ``device_type``."""

    PROTOCOL_CHOICES = Service.PROTOCOL_CHOICES

    device_type = models.ForeignKey(
        DeviceType, on_delete=models.CASCADE, related_name="service_templates"
    )
    protocol = models.CharField(
        max_length=4, choices=PROTOCOL_CHOICES, default="tcp"
    )
    ports = models.JSONField(default=list, help_text="List of port numbers.")
    monitor = models.BooleanField(
        default=False,
        help_text="Materialised services start monitored.",
    )

    class Meta:
        unique_together = ("device_type", "name")
        ordering = [natural("name")]


# ─── IP ranges (a contiguous span of addresses, VRF-scoped) ──────────────────
class IPRange(NumIdMixin, TimestampedModel, CustomFieldsMixin, TaggableMixin):
    """A contiguous range of IP addresses ``start_address``…``end_address``.

    Unlike a Prefix (a CIDR block), a range is an arbitrary inclusive span -
    handy for DHCP pools or carve-outs that don't align to a subnet boundary.
    VRF-scoped like Prefix/IPAddress so the same span can exist per routing
    context. ``role`` reuses the tenant's IPRole catalog.
    """


    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    tenant = models.ForeignKey(
        Tenant, on_delete=models.CASCADE, related_name="ip_ranges"
    )
    vrf = models.ForeignKey(
        VRF,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="ip_ranges",
        help_text="Routing context. NULL = Global VRF.",
    )
    prefix = models.ForeignKey(
        Prefix,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="ip_ranges",
        help_text="Optional parent prefix this range carves out of.",
    )
    start_address = models.GenericIPAddressField()
    end_address = models.GenericIPAddressField()
    status = models.ForeignKey(
        "Status", on_delete=models.PROTECT, null=True, blank=True,
        related_name="ip_ranges",
    )
    role = models.ForeignKey(
        "IPRole",
        on_delete=models.SET_NULL,
        related_name="ip_ranges",
        null=True,
        blank=True,
        help_text="Optional functional role (DHCP pool, NAT, …).",
    )
    description = models.TextField(blank=True)

    class Meta:
        ordering = ["start_address"]
        indexes = [
            models.Index(fields=["tenant", "status"]),
            models.Index(fields=["tenant", "vrf"]),
        ]

    def __str__(self) -> str:
        return f"{self.start_address}–{self.end_address}"

    def save(self, *args, **kwargs):
        # A range under a prefix lives in that prefix's VRF - the same
        # denormalisation IPAddress does, and the rule IPRangeSerializer already
        # applies. Enforcing it here covers the ORM paths the serializer never
        # sees (the DHCP sync creates exclusion ranges directly). A range with
        # no prefix keeps whatever VRF it was given.
        if self.prefix_id and self.vrf_id != self.prefix.vrf_id:
            self.vrf_id = self.prefix.vrf_id
            _include_update_field(kwargs, "vrf")
        super().save(*args, **kwargs)

    @property
    def _start_ip(self):
        try:
            return ipaddress.ip_address(self.start_address)
        except (ValueError, TypeError):
            return None

    @property
    def _end_ip(self):
        try:
            return ipaddress.ip_address(self.end_address)
        except (ValueError, TypeError):
            return None

    @property
    def family(self):
        ip = self._start_ip
        return ip.version if ip else None

    @property
    def size(self):
        """Inclusive count of addresses in the span, or None if malformed."""
        s, e = self._start_ip, self._end_ip
        if s is None or e is None or s.version != e.version or int(e) < int(s):
            return None
        return int(e) - int(s) + 1

    def placement_errors(self, tenant_id=None) -> dict:
        """``{field: message}`` when the span is not inside its prefix, or
        overlaps another range in the same tenant and VRF (#379). Empty
        when it is fine, or when the addresses don't parse (the field
        validation reports those).

        DHCP exclusion ranges are carved out of a pool on purpose, so they
        are never checked against, and never checked themselves."""
        s, e = self._start_ip, self._end_ip
        if s is None or e is None or s.version != e.version or int(e) < int(s):
            return {}
        if self.prefix_id:
            net = self.prefix.network
            if net is not None and (
                s.version != net.version or s not in net or e not in net
            ):
                return {"start_address": (
                    f"{self.start_address}–{self.end_address} is not inside "
                    f"the prefix {self.prefix.cidr}."
                )}
        if not self._state.adding and self.dhcp_exclusions.exists():
            return {}
        tenant_id = tenant_id or self.tenant_id
        if tenant_id is None:
            return {}
        vrf_id = self.prefix.vrf_id if self.prefix_id else self.vrf_id
        others = IPRange.objects.filter(
            tenant_id=tenant_id, dhcp_exclusions__isnull=True,
        )
        others = (
            others.filter(vrf_id=vrf_id) if vrf_id else others.filter(vrf__isnull=True)
        )
        if not self._state.adding:
            others = others.exclude(pk=self.pk)
        for other in others.only("start_address", "end_address"):
            os_, oe = other._start_ip, other._end_ip
            if os_ is None or oe is None or os_.version != s.version:
                continue
            if int(s) <= int(oe) and int(e) >= int(os_):
                return {"start_address": (
                    f"{self.start_address}–{self.end_address} overlaps the range "
                    f"{other.start_address}–{other.end_address} in this VRF."
                )}
        return {}

    def clean(self):
        # Model-level too: the CSV bulk importer runs full_clean, not the
        # serializer. A row whose span and prefix are unchanged keeps saving,
        # so a range stored before the check can still be edited.
        super().clean()
        if not self._state.adding:
            was = (
                IPRange.objects.filter(pk=self.pk)
                .values("start_address", "end_address", "prefix_id", "vrf_id")
                .first()
            )
            if was == {
                "start_address": self.start_address, "end_address": self.end_address,
                "prefix_id": self.prefix_id, "vrf_id": self.vrf_id,
            }:
                return
        errors = self.placement_errors()
        if errors:
            from django.core.exceptions import ValidationError

            raise ValidationError(errors)


# ─── RIRs + Aggregates (top of the IP-space hierarchy) ───────────────────────
class RIR(NumIdMixin, TimestampedModel):
    """A Regional Internet Registry (or RFC1918/private space). Aggregates
    declare which RIR allocated them. ``is_private`` flags non-globally-routed
    space (RFC1918, ULA, …) so the UI can separate public from private."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    tenant = models.ForeignKey(
        Tenant, on_delete=models.CASCADE, related_name="rirs"
    )
    name = models.CharField(max_length=128)
    slug = models.SlugField(max_length=128)
    is_private = models.BooleanField(
        default=False,
        help_text="Private / non-globally-routed space (RFC1918, ULA, …).",
    )
    description = models.TextField(blank=True)

    class Meta:
        ordering = ["name"]
        constraints = [
            models.UniqueConstraint(
                fields=["tenant", "slug"], name="uniq_rir_tenant_slug"
            )
        ]

    def __str__(self) -> str:
        return self.name


class Aggregate(NumIdMixin, TimestampedModel, CustomFieldsMixin, TaggableMixin):
    """A top-level block of IP space allocated from a RIR. Prefixes live
    *under* aggregates; utilisation rolls up the child prefixes' coverage."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    tenant = models.ForeignKey(
        Tenant, on_delete=models.CASCADE, related_name="aggregates"
    )
    prefix = models.CharField(
        max_length=43, help_text="e.g. 10.0.0.0/8 or 2001:db8::/32"
    )
    rir = models.ForeignKey(
        RIR, on_delete=models.PROTECT, related_name="aggregates"
    )
    date_added = models.DateField(null=True, blank=True)
    description = models.TextField(blank=True)

    class Meta:
        ordering = ["prefix"]
        constraints = [
            models.UniqueConstraint(
                fields=["tenant", "prefix"], name="uniq_aggregate_tenant_prefix"
            )
        ]
        indexes = [models.Index(fields=["tenant", "rir"])]

    def __str__(self) -> str:
        return self.prefix

    @staticmethod
    def normalise_prefix(value) -> str:
        """The canonical form an aggregate is stored in (#381): host bits
        cleared, IPv6 compressed and lower case. ``2001:DB8::/32`` becomes
        ``2001:db8::/32``, ``10.1.2.3/8`` becomes ``10.0.0.0/8``. Raises
        ``ValueError`` for anything that isn't a network."""
        return str(ipaddress.ip_network(str(value or "").strip(), strict=False))

    def duplicate_of(self, tenant_id=None):
        """Another aggregate of the tenant covering the same network, in
        whatever form it was stored, or ``None``."""
        net = self.network
        tenant_id = tenant_id or self.tenant_id
        if net is None or tenant_id is None:
            return None
        others = Aggregate.objects.filter(tenant_id=tenant_id).only("prefix")
        if self.pk:
            others = others.exclude(pk=self.pk)
        for other in others:
            if other.network == net:
                return other
        return None

    def clean(self):
        # Model-level so the CSV importer, which runs full_clean rather than
        # the serializer, stores the same canonical form.
        # A stored prefix that isn't being changed is left as it is: a
        # pre-normalisation duplicate (see check_aggregates) stays editable.
        super().clean()
        from django.core.exceptions import ValidationError

        if not self._state.adding and (
            Aggregate.objects.filter(pk=self.pk, prefix=self.prefix).exists()
        ):
            return
        try:
            self.prefix = self.normalise_prefix(self.prefix)
        except ValueError:
            raise ValidationError({"prefix": "Enter a valid CIDR prefix."}) from None
        other = self.duplicate_of()
        if other is not None:
            raise ValidationError(
                {"prefix": f"{self.prefix} already exists as the aggregate {other.prefix}."}
            )

    @property
    def network(self):
        try:
            return ipaddress.ip_network(self.prefix, strict=False)
        except (ValueError, TypeError):
            return None

    @property
    def family(self):
        n = self.network
        return n.version if n else None

    @property
    def utilisation_pct(self):
        """Share of the aggregate's space covered by child prefixes (those that
        are subnets of it, same tenant). IPv4 only - IPv6 spaces are too large
        to express as a meaningful percentage."""
        return self.utilisation_with(None)

    def utilisation_with(self, covered):
        """Utilisation with the covered address count supplied (the list page
        sums it in SQL, once per page); ``None`` walks the prefixes here.

        Covered space is the union of the prefixes inside the aggregate, in
        every VRF: the same /25 in two VRFs, or a /25 inside a /24, covers
        its addresses once (#381)."""
        net = self.network
        if net is None or net.version == 6:
            return None
        total = net.num_addresses
        if total == 0:
            return None
        if covered is not None:
            return min(100, int(round(100 * int(covered) / total)))
        inside = []
        for p in (
            Prefix.objects.filter(tenant_id=self.tenant_id).only("cidr")
        ):
            pn = p.network
            if pn is None or pn.version != 4:
                continue
            try:
                if pn.subnet_of(net):
                    inside.append(pn)
            except (TypeError, ValueError):
                continue
        covered = sum(n.num_addresses for n in ipaddress.collapse_addresses(inside))
        return min(100, int(round(100 * covered / total)))


# ─── ASNs (Autonomous System Numbers) ────────────────────────────────────────
class ASN(NumIdMixin, TimestampedModel, CustomFieldsMixin, TaggableMixin):
    """An Autonomous System Number. 32-bit (1…4294967295); can be tied to a RIR
    and associated with one or more sites."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    tenant = models.ForeignKey(
        Tenant, on_delete=models.CASCADE, related_name="asns"
    )
    asn = models.PositiveBigIntegerField(help_text="1…4294967295 (32-bit).")
    rir = models.ForeignKey(
        RIR, on_delete=models.SET_NULL, null=True, blank=True,
        related_name="asns",
    )
    sites = models.ManyToManyField(Site, blank=True, related_name="asns")
    description = models.TextField(blank=True)

    class Meta:
        ordering = ["asn"]
        constraints = [
            models.UniqueConstraint(
                fields=["tenant", "asn"], name="uniq_asn_tenant_asn"
            )
        ]

    def __str__(self) -> str:
        return f"AS{self.asn}"


# ─── VLAN groups ─────────────────────────────────────────────────────────────
class VLANGroup(NumIdMixin, TimestampedModel):
    """A named grouping of VLANs that scopes VID uniqueness, optionally bound to
    a site or cluster and constrained to a VID range."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    tenant = models.ForeignKey(
        Tenant, on_delete=models.CASCADE, related_name="vlan_groups"
    )
    name = models.CharField(max_length=128)
    slug = models.SlugField(max_length=128)
    # Optional scope - a group usually belongs to a site or a cluster.
    site = models.ForeignKey(
        Site, on_delete=models.SET_NULL, null=True, blank=True,
        related_name="vlan_groups",
    )
    cluster = models.ForeignKey(
        "Cluster", on_delete=models.SET_NULL, null=True, blank=True,
        related_name="vlan_groups",
    )
    min_vid = models.PositiveSmallIntegerField(
        default=1, help_text="Lowest VID allowed in this group (1–4094)."
    )
    max_vid = models.PositiveSmallIntegerField(
        default=4094, help_text="Highest VID allowed in this group (1–4094)."
    )
    description = models.TextField(blank=True)

    class Meta:
        ordering = ["name"]
        constraints = [
            models.UniqueConstraint(
                fields=["tenant", "slug"], name="uniq_vlangroup_tenant_slug"
            )
        ]

    def __str__(self) -> str:
        return self.name


class SecretBackedPSK(models.Model):
    """A pre-shared key that lives in the deployment's secret store, never in
    the row (#68, #168). The model holds only a reference; ``store_psk`` /
    ``resolve_psk`` / ``clear_psk`` move the value in and out, and the reveal
    is an audited action on the viewset. A key is a credential, and
    credentials do not sit in a documentation database in plaintext - the
    same arrangement DeviceCredential uses. Subclasses set ``psk_secret_prefix``
    (the folder the key is filed under in the store).
    """

    psk_secret_prefix = ""

    psk_secret_provider = models.CharField(
        max_length=8, blank=True, default="",
        help_text="Which secret store holds the PSK, stamped at write-time.",
    )
    psk_secret_path = models.CharField(
        max_length=255, blank=True, default="",
        help_text="Reference to the PSK inside that store. Empty: no PSK set.",
    )

    class Meta:
        abstract = True

    @property
    def psk_set(self) -> bool:
        return bool(self.psk_secret_path)

    def store_psk(self, value: str) -> None:
        """Write the PSK into the active store under ``<prefix>/<id>``,
        stamping which provider took it. Fail-closed: raises
        :class:`SecretStoreDisabled` when no store is configured, because the
        alternative is a key sitting in the database in the clear."""
        self._store_key("psk", self.psk_secret_prefix, value)

    def resolve_psk(self) -> str:
        """Read the PSK back at use-time, from the store stamped on the row
        while it is configured (#511). Only the reveal action calls this -
        never list or detail serialization."""
        return self._resolve_key("psk")

    def clear_psk(self) -> None:
        """Forget the PSK, removing it from the store as well as the reference.

        Best-effort on the store side: if it is unreachable the reference still
        goes, because leaving a row pointing at a key nobody can read is worse
        than an orphaned entry an operator can prune. An external store's key
        goes when the transaction commits (``monitoring.secret_refs``)."""
        self._clear_key("psk")

    # One key per ``<name>_secret_path`` / ``<name>_secret_provider`` pair, so
    # a subclass with a second key (an IPsec profile's PPK) shares the code.
    def _store_key(self, name: str, prefix: str, value: str) -> None:
        from monitoring.secret_store import write_managed

        # Always re-derived: a path on the row, however it got there, never
        # decides where the key is written (#315).
        ref = f"{prefix}/{self.id}"
        stored = getattr(self, f"{name}_secret_path") == ref
        before = getattr(self, f"{name}_secret_provider") if stored else ""
        provider = write_managed(before, self.tenant_id, ref, {name: value})
        setattr(self, f"{name}_secret_provider", provider)
        setattr(self, f"{name}_secret_path", ref)

    def _resolve_key(self, name: str) -> str:
        from monitoring.secret_store import (
            SecretStoreError,
            read_managed,
            require_secret_store,
        )

        path = getattr(self, f"{name}_secret_path")
        if not path:
            raise SecretStoreError(f"No {name.upper()} is set.")
        require_secret_store()
        value = read_managed(getattr(self, f"{name}_secret_provider"), self.tenant_id, path)
        if value is None:
            raise SecretStoreError(
                f"No secret found at '{path}' in the configured store."
            )
        return value.get(name, "")

    def _clear_key(self, name: str) -> None:
        path = getattr(self, f"{name}_secret_path")
        provider = getattr(self, f"{name}_secret_provider")
        setattr(self, f"{name}_secret_path", "")
        setattr(self, f"{name}_secret_provider", "")
        from monitoring.secret_refs import discard_secret

        discard_secret(self.tenant_id, path, provider)


# ─── FHRP groups (VRRP / HSRP / GLBP / CARP) ─────────────────────────────────
class FHRPGroup(SecretBackedPSK, NumIdMixin, TimestampedModel, CustomFieldsMixin, TaggableMixin):
    """A First-Hop Redundancy Protocol group - VRRP/HSRP/GLBP/CARP - that shares
    a virtual IP across the interfaces assigned to it. Its authentication key
    lives in the secret store (#383), like an SSID's PSK; the API calls it
    ``auth_key``."""

    psk_secret_prefix = "fhrp-groups"

    # Redeclared with a database default: the columns are new on an existing
    # table, and the previous release's code inserts rows without them.
    psk_secret_provider = models.CharField(
        max_length=8, blank=True, default="", db_default="",
        help_text="Which secret store holds the PSK, stamped at write-time.",
    )
    psk_secret_path = models.CharField(
        max_length=255, blank=True, default="", db_default="",
        help_text="Reference to the PSK inside that store. Empty: no PSK set.",
    )

    PROTOCOL_CHOICES = [
        ("vrrp2", "VRRPv2"),
        ("vrrp3", "VRRPv3"),
        ("hsrp", "HSRP"),
        ("glbp", "GLBP"),
        ("carp", "CARP"),
        # The EVPN distributed anycast gateway: the same address on every
        # leaf's SVI, no election.
        ("anycast", "EVPN anycast gateway"),
    ]
    AUTH_CHOICES = [
        ("", "None"),
        ("plaintext", "Plaintext"),
        ("md5", "MD5"),
    ]

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    tenant = models.ForeignKey(
        Tenant, on_delete=models.CASCADE, related_name="fhrp_groups"
    )
    name = models.CharField(max_length=128, blank=True, default="")
    protocol = models.CharField(max_length=8, choices=PROTOCOL_CHOICES)
    group_id = models.PositiveSmallIntegerField(
        help_text="Group / VRID number (0–255 for VRRP/HSRP)."
    )
    auth_type = models.CharField(
        max_length=16, choices=AUTH_CHOICES, blank=True, default=""
    )
    virtual_ip = models.ForeignKey(
        IPAddress,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="fhrp_groups",
        help_text="The shared virtual IP this group answers on.",
    )
    # An anycast gateway's IPv6 neighbour discovery: whether the SVI sends
    # router advertisements (FRR: ``no ipv6 nd suppress-ra``) and how often.
    nd_ra = models.BooleanField(
        default=False, db_default=False, help_text="Send IPv6 router advertisements from the gateway SVI."
    )
    nd_ra_interval = models.PositiveSmallIntegerField(
        null=True, blank=True, help_text="Router advertisement interval, seconds."
    )
    description = models.TextField(blank=True)

    class Meta:
        ordering = ["protocol", "group_id"]

    def __str__(self) -> str:
        return f"{self.get_protocol_display()} {self.group_id}"


class FHRPGroupAssignment(TimestampedModel):
    """Binds an FHRP group to a device interface (or VM interface) with a
    priority - the per-member election weight."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    fhrp_group = models.ForeignKey(
        FHRPGroup, on_delete=models.CASCADE, related_name="assignments"
    )
    interface = models.ForeignKey(
        Interface, on_delete=models.CASCADE, null=True, blank=True,
        related_name="fhrp_assignments",
    )
    vm_interface = models.ForeignKey(
        VMInterface, on_delete=models.CASCADE, null=True, blank=True,
        related_name="fhrp_assignments",
    )
    priority = models.PositiveSmallIntegerField(
        default=100, help_text="Election priority (higher wins)."
    )

    class Meta:
        ordering = ["-priority"]
        constraints = [
            models.CheckConstraint(
                name="fhrp_assignment_exactly_one_target",
                check=(
                    models.Q(interface__isnull=False, vm_interface__isnull=True)
                    | models.Q(interface__isnull=True, vm_interface__isnull=False)
                ),
            ),
            models.UniqueConstraint(
                fields=["fhrp_group", "interface"],
                name="uniq_fhrp_group_interface",
            ),
            models.UniqueConstraint(
                fields=["fhrp_group", "vm_interface"],
                name="uniq_fhrp_group_vm_interface",
            ),
        ]

    def __str__(self) -> str:
        return f"{self.fhrp_group} → {self.interface or self.vm_interface}"


# ─── Contacts (people / teams attachable to any object) ──────────────────────
# Object types a contact can be assigned to. Uses the same ``app.model`` label
# convention as journals/changelog so the detail-page panels share one key.
CONTACTABLE_TYPES = {
    "api.site": "Site",
    "api.device": "Device",
    "api.virtualmachine": "Virtual machine",
    "api.cluster": "Cluster",
    "api.rack": "Rack",
    "api.cabinet": "Cabinet",
    "api.prefix": "Prefix",
    "api.circuit": "Circuit",
    "core.tenant": "Tenant",
}


class ContactGroup(NumIdMixin, TimestampedModel):
    """An organisational grouping of contacts (a team, a department, …).
    Self-nesting, so NetBox contact-group trees import losslessly."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    tenant = models.ForeignKey(
        Tenant, on_delete=models.CASCADE, related_name="contact_groups"
    )
    name = models.CharField(max_length=128)
    slug = models.SlugField(max_length=128)
    parent = models.ForeignKey(
        "self", on_delete=models.SET_NULL, null=True, blank=True,
        related_name="children",
    )
    description = models.TextField(blank=True)

    class Meta:
        ordering = ["name"]
        constraints = [
            models.UniqueConstraint(
                fields=["tenant", "slug"], name="uniq_contactgroup_tenant_slug"
            )
        ]

    def clean(self):
        # Cycle guard - a group can't be its own ancestor.
        seen, node = {self.pk}, self.parent
        while node is not None:
            if node.pk in seen:
                from django.core.exceptions import ValidationError

                raise ValidationError({"parent": "This would create a cycle."})
            seen.add(node.pk)
            node = node.parent

    def __str__(self) -> str:
        return self.name


class ContactRole(NumIdMixin, TimestampedModel):
    """The capacity a contact acts in for an assignment (technical, billing …)."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    tenant = models.ForeignKey(
        Tenant, on_delete=models.CASCADE, related_name="contact_roles"
    )
    name = models.CharField(max_length=128)
    slug = models.SlugField(max_length=128)
    description = models.TextField(blank=True)

    class Meta:
        ordering = ["name"]
        constraints = [
            models.UniqueConstraint(
                fields=["tenant", "slug"], name="uniq_contactrole_tenant_slug"
            )
        ]

    def __str__(self) -> str:
        return self.name


class Contact(NumIdMixin, TimestampedModel, CustomFieldsMixin, TaggableMixin):
    """A person or team. Attached to objects via ContactAssignment."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    tenant = models.ForeignKey(
        Tenant, on_delete=models.CASCADE, related_name="contacts"
    )
    group = models.ForeignKey(
        ContactGroup, on_delete=models.SET_NULL, null=True, blank=True,
        related_name="contacts",
    )
    name = models.CharField(max_length=128)
    title = models.CharField(max_length=128, blank=True, default="")
    phone = models.CharField(max_length=64, blank=True, default="")
    email = models.EmailField(blank=True, default="")
    address = models.TextField(blank=True, default="")
    link = models.URLField(blank=True, default="")
    # When this contact is actually reachable (#66) - see api.business_hours
    # for the shape. Empty means "unknown", which reads differently from
    # "closed" when you are deciding who to escalate to at 02:00.
    business_hours = models.JSONField(
        default=dict, blank=True,
        help_text="Weekly working hours, keyed 0 (Mon) to 6 (Sun).",
    )
    business_hours_tz = models.CharField(
        max_length=63, blank=True, default="",
        help_text="IANA zone the working hours are stated in.",
    )
    comments = models.TextField(blank=True, default="")
    # A Danbyte account this contact is (api.contact_people). Its name and
    # email follow the account; the other fields stay the contact's own. Set
    # only by the attach picker's People tab, never by a form or a file, and
    # cleared when the account is deactivated or deleted, which leaves a
    # plain contact behind.
    user = models.ForeignKey(
        "auth.User", on_delete=models.SET_NULL, null=True, blank=True,
        editable=False, related_name="linked_contacts",
    )
    # The id of the account it was, once ``user`` is cleared: whoever could
    # not see that person's name still can't (auth_api.people_scope). A number,
    # not a link, so it outlives a deleted account.
    account_was = models.BigIntegerField(null=True, blank=True, editable=False)

    #: Columns the round-trip export/import leaves out (api.bulk_import).
    IO_SKIP_FIELDS = ("user", "account_was")

    @property
    def account_off(self) -> bool:
        """Was an account that is turned off or deleted."""
        return self.user_id is None and self.account_was is not None

    class Meta:
        ordering = ["name"]
        constraints = [
            models.UniqueConstraint(
                fields=["tenant", "name"], name="uniq_contact_tenant_name"
            ),
            # One linked contact per person per tenant. NULLs stay distinct,
            # so any number of plain contacts.
            models.UniqueConstraint(
                fields=["tenant", "user"], name="uniq_contact_tenant_user"
            ),
        ]

    def __str__(self) -> str:
        return self.name


class ContactAssignment(NumIdMixin, TimestampedModel):
    """Binds a contact to any object (by ``object_type`` label + ``object_id``),
    in a role, at a priority. Mirrors the journal/changelog generic-ref shape."""

    PRIORITY_CHOICES = [
        ("primary", "Primary"),
        ("secondary", "Secondary"),
        ("tertiary", "Tertiary"),
        ("inactive", "Inactive"),
    ]

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    tenant = models.ForeignKey(
        Tenant, on_delete=models.CASCADE, related_name="contact_assignments"
    )
    contact = models.ForeignKey(
        Contact, on_delete=models.CASCADE, related_name="assignments"
    )
    role = models.ForeignKey(
        ContactRole, on_delete=models.SET_NULL, null=True, blank=True,
        related_name="assignments",
    )
    object_type = models.CharField(
        max_length=64, help_text="e.g. api.device, api.site, core.tenant."
    )
    object_id = models.CharField(max_length=64)
    priority = models.CharField(
        max_length=16, choices=PRIORITY_CHOICES, default="primary"
    )

    class Meta:
        ordering = ["priority", "contact__name"]
        constraints = [
            models.UniqueConstraint(
                fields=["object_type", "object_id", "contact", "role"],
                name="uniq_contact_assignment",
            )
        ]
        indexes = [models.Index(fields=["object_type", "object_id"])]

    def __str__(self) -> str:
        return f"{self.contact} ({self.priority}) → {self.object_type} {self.object_id}"


# ─── Circuits ────────────────────────────────────────────────────────────────
class Provider(NumIdMixin, TimestampedModel, CustomFieldsMixin, TaggableMixin):
    """A telecommunications/transit provider that supplies circuits (an ISP,
    transit provider, dark-fibre vendor, …)."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    tenant = models.ForeignKey(
        Tenant, on_delete=models.CASCADE, related_name="providers"
    )
    name = models.CharField(max_length=128)
    slug = models.SlugField(max_length=128)
    account = models.CharField(
        max_length=64, blank=True, default="",
        help_text="Account number with this provider.",
    )
    # Paints the provider's networks on the maps (#540); a network may set
    # its own. Blank draws them neutral.
    color = models.CharField(max_length=7, blank=True, default="", db_default="")
    portal_url = models.URLField(blank=True, default="")
    noc_email = models.EmailField(blank=True, default="")
    noc_phone = models.CharField(max_length=64, blank=True, default="")
    # What you need in hand to open a ticket (#67). `account` above is the
    # billing relationship; this is the support one - with the same provider
    # they are routinely different references.
    support_contract = models.CharField(
        max_length=128, blank=True, default="",
        help_text="Contract/reference quoted when opening a support case.",
    )
    support_phone = models.CharField(max_length=64, blank=True, default="")
    # Same shape as Contact.business_hours - see api.business_hours.
    business_hours = models.JSONField(
        default=dict, blank=True,
        help_text="Weekly support hours, keyed 0 (Mon) to 6 (Sun).",
    )
    business_hours_tz = models.CharField(
        max_length=63, blank=True, default="",
        help_text="IANA zone the support hours are stated in.",
    )
    # A real Contact where one exists, so the person's own phone, email and
    # hours come along; the free-text name is the fallback for a vendor rep
    # nobody has made a record for.
    account_manager = models.ForeignKey(
        "Contact", on_delete=models.SET_NULL, null=True, blank=True,
        related_name="account_manager_for",
    )
    account_manager_name = models.CharField(
        max_length=128, blank=True, default="",
        help_text="Used when the account manager has no Contact record.",
    )
    comments = models.TextField(blank=True, default="")

    class Meta:
        ordering = ["name"]
        constraints = [
            models.UniqueConstraint(
                fields=["tenant", "slug"], name="uniq_provider_tenant_slug"
            )
        ]

    def __str__(self) -> str:
        return self.name


class ProviderNetwork(NumIdMixin, TimestampedModel, CustomFieldsMixin, TaggableMixin):
    """The far side of a circuit that isn't one of your own sites - a
    provider's cloud, an internet exchange fabric, another carrier's network.
    Exists so a CircuitTermination has something to point at when the Z end
    isn't a Site."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    tenant = models.ForeignKey(
        Tenant, on_delete=models.CASCADE, related_name="provider_networks"
    )
    provider = models.ForeignKey(
        Provider, on_delete=models.PROTECT, related_name="networks"
    )
    name = models.CharField(max_length=128)
    service_id = models.CharField(
        max_length=128, blank=True, default="",
        help_text="The provider's identifier for this network/service.",
    )
    description = models.CharField(max_length=255, blank=True, default="")
    # Its own colour on the maps (#540); blank takes its provider's.
    color = models.CharField(max_length=7, blank=True, default="", db_default="")
    comments = models.TextField(blank=True, default="")

    class Meta:
        ordering = ["name"]
        constraints = [
            models.UniqueConstraint(
                fields=["tenant", "provider", "name"],
                name="uniq_providernetwork_tenant_provider_name",
            )
        ]

    def __str__(self) -> str:
        return self.name

    @property
    def effective_color(self) -> str:
        """The colour the maps paint it: its own, else its provider's."""
        if self.color:
            return self.color
        return self.provider.color if self.provider_id else ""


class CircuitType(NumIdMixin, TimestampedModel):
    """A user-defined classification for circuits (Internet, Transit, MPLS,
    Dark Fibre, …). Zero pre-filled data - operators create their own."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    tenant = models.ForeignKey(
        Tenant, on_delete=models.CASCADE, related_name="circuit_types"
    )
    name = models.CharField(max_length=128)
    slug = models.SlugField(max_length=128)
    color = models.CharField(max_length=7, blank=True, default="")
    description = models.TextField(blank=True, default="")

    class Meta:
        ordering = ["name"]
        constraints = [
            models.UniqueConstraint(
                fields=["tenant", "slug"], name="uniq_circuittype_tenant_slug"
            )
        ]

    def __str__(self) -> str:
        return self.name


class Circuit(NumIdMixin, TimestampedModel, CustomFieldsMixin, TaggableMixin):
    """A data circuit leased from a provider, optionally terminated at sites on
    its A and Z ends."""


    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    tenant = models.ForeignKey(
        Tenant, on_delete=models.CASCADE, related_name="circuits"
    )
    cid = models.CharField(max_length=128, help_text="Circuit ID from the provider.")
    provider = models.ForeignKey(
        Provider, on_delete=models.PROTECT, related_name="circuits"
    )
    type = models.ForeignKey(
        CircuitType, on_delete=models.PROTECT, null=True, blank=True,
        related_name="circuits",
    )
    status = models.ForeignKey(
        "Status", on_delete=models.PROTECT, null=True, blank=True,
        related_name="circuits",
    )
    install_date = models.DateField(null=True, blank=True)
    termination_date = models.DateField(null=True, blank=True)
    commit_rate_kbps = models.PositiveIntegerField(
        null=True, blank=True, help_text="Committed information rate, in kbps."
    )
    # A/Z endpoints live in CircuitTermination rows (circuit.terminations) -
    # each end carries its own speeds / xconnect / patch-panel info and can
    # land on a Site or a ProviderNetwork.
    description = models.CharField(max_length=255, blank=True, default="")
    comments = models.TextField(blank=True, default="")

    class Meta:
        ordering = ["cid"]
        constraints = [
            models.UniqueConstraint(
                fields=["tenant", "provider", "cid"],
                name="uniq_circuit_tenant_provider_cid",
            )
        ]

    def __str__(self) -> str:
        return self.cid


class CircuitTermination(TimestampedModel):
    """One end (A or Z) of a circuit. Lands on **either** one of your sites or
    a provider network (exactly one), and carries the per-side physical
    details - speeds, cross-connect ID, patch-panel info. On your side it is
    cabled to a device port or bound to a VM interface (#432), at most one of
    the two. Tenant scope is inherited via circuit."""

    SIDE_CHOICES = [("A", "A"), ("Z", "Z")]

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    circuit = models.ForeignKey(
        Circuit, on_delete=models.CASCADE, related_name="terminations"
    )
    term_side = models.CharField(max_length=1, choices=SIDE_CHOICES)
    site = models.ForeignKey(
        Site, on_delete=models.PROTECT, null=True, blank=True,
        related_name="circuit_terminations",
    )
    provider_network = models.ForeignKey(
        ProviderNetwork, on_delete=models.PROTECT, null=True, blank=True,
        related_name="circuit_terminations",
    )
    # The VM interface the handoff lands on (#432) - a cloud router such as
    # a CHR or pfSense whose virtual NIC takes the provider's link. A VM
    # interface is never cabled, so this stands where the cable to a device
    # port would: an end has one or the other, never both (the termination
    # and cable serializers refuse the mix). SET_NULL: deleting the VM must
    # not take the circuit's end with it.
    vm_interface = models.ForeignKey(
        VMInterface, on_delete=models.SET_NULL, null=True, blank=True,
        related_name="circuit_terminations",
    )
    port_speed_kbps = models.PositiveIntegerField(
        null=True, blank=True, help_text="Physical port speed, in kbps."
    )
    upstream_speed_kbps = models.PositiveIntegerField(
        null=True, blank=True,
        help_text="Upstream speed if asymmetric (e.g. DOCSIS/DSL), in kbps.",
    )
    xconnect_id = models.CharField(
        max_length=128, blank=True, default="",
        help_text="Cross-connect ID at the facility.",
    )
    pp_info = models.CharField(
        max_length=128, blank=True, default="",
        help_text="Patch-panel / port assignment details.",
    )
    description = models.CharField(max_length=255, blank=True, default="")

    class Meta:
        ordering = ["term_side"]
        constraints = [
            models.UniqueConstraint(
                fields=["circuit", "term_side"],
                name="uniq_circuittermination_circuit_side",
            ),
            # One circuit end per VM interface, as a device port takes one
            # cable.
            models.UniqueConstraint(
                fields=["vm_interface"],
                condition=models.Q(vm_interface__isnull=False),
                name="uniq_circuittermination_vm_interface",
            ),
            models.CheckConstraint(
                name="circuittermination_exactly_one_endpoint",
                check=(
                    models.Q(site__isnull=False, provider_network__isnull=True)
                    | models.Q(site__isnull=True, provider_network__isnull=False)
                ),
            ),
        ]

    @property
    def endpoint(self):
        return self.site or self.provider_network

    def __str__(self) -> str:
        return f"{self.circuit.cid}/{self.term_side}: {self.endpoint}"


# ─── Support & warranty coverage (#421) ──────────────────────────────────────
# A vendor support contract covers devices; each device's coverage status is
# derived at read time from the best of its contracts and its own hardware
# warranty (api.support_coverage). Nothing ships pre-filled.


class SupportContract(NumIdMixin, TimestampedModel, CustomFieldsMixin, TaggableMixin):
    """A support or maintenance contract with a manufacturer (or through a
    reseller) that covers a set of devices until its end date.

    Tenant-wide: a contract often spans sites. Its coverage rows
    (:class:`SupportCoverage`) belong to each device's site."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    tenant = models.ForeignKey(
        Tenant, on_delete=models.CASCADE, related_name="support_contracts"
    )
    manufacturer = models.ForeignKey(
        Manufacturer, on_delete=models.PROTECT, related_name="support_contracts"
    )
    contract_number = models.CharField(max_length=128)
    # Free text: service levels are vendor vocabulary (8x5xNBD, 24x7x4, SNT,
    # P1 …) that drives no logic, so a catalog would only add a step.
    service_level = models.CharField(max_length=64, blank=True, default="", db_default="")
    start_date = models.DateField(null=True, blank=True)
    end_date = models.DateField(
        null=True, blank=True,
        help_text="Last covered day. Blank = open-ended.",
    )
    reseller = models.CharField(max_length=128, blank=True, default="", db_default="")
    cost = models.DecimalField(max_digits=12, decimal_places=2, null=True, blank=True)
    currency = models.CharField(max_length=3, blank=True, default="", db_default="")
    portal_url = models.URLField(max_length=500, blank=True, default="", db_default="")
    renewal_notes = models.TextField(blank=True, default="", db_default="")
    description = models.CharField(max_length=255, blank=True, default="", db_default="")
    #: Where "entering the warning window" and "expired" are announced.
    notify_channels = models.ManyToManyField(
        "monitoring.NotificationChannel", blank=True, related_name="support_contracts"
    )
    #: The last state announced to the channels ("" · expiring · expired), so
    #: each change is sent once. Bookkeeping, never written by the API.
    notified_state = models.CharField(max_length=8, blank=True, default="", db_default="")

    class Meta:
        ordering = ["end_date", "contract_number"]
        constraints = [
            models.UniqueConstraint(
                fields=["tenant", "manufacturer", "contract_number"],
                name="uniq_supportcontract_tenant_mfr_number",
            )
        ]
        indexes = [models.Index(fields=["tenant", "end_date"])]

    def __str__(self) -> str:
        return self.contract_number


class SupportCoverage(TimestampedModel):
    """One device covered by one support contract."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    tenant = models.ForeignKey(
        Tenant, on_delete=models.CASCADE, related_name="support_coverage"
    )
    contract = models.ForeignKey(
        SupportContract, on_delete=models.CASCADE, related_name="coverage"
    )
    device = models.ForeignKey(
        "Device", on_delete=models.CASCADE, related_name="support_coverage"
    )

    class Meta:
        ordering = ["contract", "device"]
        verbose_name_plural = "support coverage"
        constraints = [
            models.UniqueConstraint(
                fields=["contract", "device"], name="uniq_supportcoverage_contract_device"
            )
        ]

    def __str__(self) -> str:
        # The device alone: this is the change log's title for the row, and a
        # site user who may see the coverage may not see the contract.
        return f"Coverage of {self.device}"


# ─── Power ───────────────────────────────────────────────────────────────────
class PowerPanel(NumIdMixin, TimestampedModel, CustomFieldsMixin, TaggableMixin):
    """An electrical distribution panel within a site - the source that power
    feeds draw from."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    tenant = models.ForeignKey(
        Tenant, on_delete=models.CASCADE, related_name="power_panels"
    )
    site = models.ForeignKey(
        Site, on_delete=models.PROTECT, related_name="power_panels"
    )
    location = models.ForeignKey(
        "Location", on_delete=models.SET_NULL, null=True, blank=True,
        related_name="power_panels",
        help_text="Where in the site the panel is (building / floor / room).",
    )
    ups = models.ForeignKey(
        Device, on_delete=models.SET_NULL, null=True, blank=True,
        related_name="supplied_panels",
        help_text="The UPS the panel is supplied from.",
    )
    name = models.CharField(max_length=128)
    comments = models.TextField(blank=True, default="")

    class Meta:
        ordering = ["name"]
        constraints = [
            models.UniqueConstraint(
                fields=["tenant", "site", "name"],
                name="uniq_powerpanel_tenant_site_name",
            )
        ]

    def __str__(self) -> str:
        return self.name


class PowerFeed(NumIdMixin, TimestampedModel, CustomFieldsMixin, TaggableMixin):
    """A power feed from a panel, optionally delivered to a rack - carries the
    electrical characteristics and a utilisation ceiling."""

    TYPE_CHOICES = [("primary", "Primary"), ("redundant", "Redundant")]
    SUPPLY_CHOICES = [("ac", "AC"), ("dc", "DC")]
    PHASE_CHOICES = [("single", "Single phase"), ("three", "Three phase")]
    SIDE_CHOICES = [("A", "A"), ("B", "B")]

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    tenant = models.ForeignKey(
        Tenant, on_delete=models.CASCADE, related_name="power_feeds"
    )
    power_panel = models.ForeignKey(
        PowerPanel, on_delete=models.PROTECT, related_name="power_feeds"
    )
    rack = models.ForeignKey(
        Rack, on_delete=models.SET_NULL, null=True, blank=True,
        related_name="power_feeds",
    )
    name = models.CharField(max_length=128)
    status = models.ForeignKey(
        "Status", on_delete=models.PROTECT, null=True, blank=True,
        related_name="power_feeds",
    )
    type = models.CharField(max_length=16, choices=TYPE_CHOICES, default="primary")
    supply = models.CharField(max_length=4, choices=SUPPLY_CHOICES, default="ac")
    phase = models.CharField(
        max_length=8, choices=PHASE_CHOICES, default="single"
    )
    # Which half of a redundant supply it belongs to. Not an outlet's feed leg,
    # which is the phase.
    side = models.CharField(
        max_length=1, choices=SIDE_CHOICES, blank=True, default="", db_default="",
        help_text="The A or B side of a redundant supply. Blank = not recorded.",
    )
    voltage = models.IntegerField(null=True, blank=True, help_text="Volts.")
    amperage = models.PositiveIntegerField(null=True, blank=True, help_text="Amps.")
    max_utilization = models.PositiveSmallIntegerField(
        default=80, help_text="Maximum draw before over-utilised, as a percent."
    )
    comments = models.TextField(blank=True, default="")

    class Meta:
        ordering = ["name"]
        constraints = [
            models.UniqueConstraint(
                fields=["tenant", "power_panel", "name"],
                name="uniq_powerfeed_tenant_panel_name",
            )
        ]

    def __str__(self) -> str:
        return self.name


# ─── Cooling ─────────────────────────────────────────────────────────────────
class CoolingSource(NumIdMixin, TimestampedModel, CustomFieldsMixin, TaggableMixin):
    """A cooling unit or plant within a site - a chiller, a CRAH, an in-row
    unit - the source that cooling feeds run from (#434). Mirrors
    :class:`PowerPanel`."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    tenant = models.ForeignKey(
        Tenant, on_delete=models.CASCADE, related_name="cooling_sources"
    )
    site = models.ForeignKey(
        Site, on_delete=models.PROTECT, related_name="cooling_sources"
    )
    location = models.ForeignKey(
        "Location", on_delete=models.SET_NULL, null=True, blank=True,
        related_name="cooling_sources",
        help_text="Where in the site the unit is (building / floor / room).",
    )
    name = models.CharField(max_length=128)
    type = models.CharField(
        max_length=16, choices=COOLING_SOURCE_TYPE_CHOICES, default="other"
    )
    status = models.ForeignKey(
        "Status", on_delete=models.PROTECT, null=True, blank=True,
        related_name="cooling_sources",
    )
    fluid = models.CharField(
        max_length=16, choices=COOLING_FLUID_CHOICES, blank=True, default=""
    )
    rated_capacity_w = models.PositiveIntegerField(
        null=True, blank=True, help_text="Heat the unit removes, in watts."
    )
    redundancy_group = models.CharField(
        max_length=64, blank=True, default="",
        help_text="Units that back each other up share a group (N+1, A/B).",
    )
    device = models.ForeignKey(
        Device, on_delete=models.SET_NULL, null=True, blank=True,
        related_name="cooling_sources",
        help_text="The device that monitors or is the unit.",
    )
    comments = models.TextField(blank=True, default="")

    class Meta:
        ordering = ["name"]
        constraints = [
            models.UniqueConstraint(
                fields=["tenant", "site", "name"],
                name="uniq_coolingsource_tenant_site_name",
            )
        ]

    def __str__(self) -> str:
        return self.name


class CoolingFeed(NumIdMixin, TimestampedModel, CustomFieldsMixin, TaggableMixin):
    """A cooling loop from a source to a rack - one feed is the loop's supply
    and return. Carries the loop's capacity and a utilisation ceiling, like a
    :class:`PowerFeed`; its site is its source's."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    tenant = models.ForeignKey(
        Tenant, on_delete=models.CASCADE, related_name="cooling_feeds"
    )
    source = models.ForeignKey(
        CoolingSource, on_delete=models.PROTECT, related_name="cooling_feeds"
    )
    rack = models.ForeignKey(
        Rack, on_delete=models.SET_NULL, null=True, blank=True,
        related_name="cooling_feeds",
    )
    name = models.CharField(max_length=128)
    status = models.ForeignKey(
        "Status", on_delete=models.PROTECT, null=True, blank=True,
        related_name="cooling_feeds",
    )
    type = models.CharField(
        max_length=16, choices=COOLING_FEED_TYPE_CHOICES, default="primary"
    )
    rated_capacity_w = models.PositiveIntegerField(
        null=True, blank=True, help_text="Heat the loop carries away, in watts."
    )
    flow_rate_lpm = models.DecimalField(
        max_digits=6, decimal_places=1, null=True, blank=True,
        help_text="Litres per minute.",
    )
    supply_temp_c = models.DecimalField(
        max_digits=4, decimal_places=1, null=True, blank=True, help_text="°C."
    )
    return_temp_c = models.DecimalField(
        max_digits=4, decimal_places=1, null=True, blank=True, help_text="°C."
    )
    connector = models.CharField(max_length=64, blank=True, default="")
    max_utilization = models.PositiveSmallIntegerField(
        default=80, validators=[MinValueValidator(1), MaxValueValidator(100)],
        help_text="Share of the rated capacity a rack may load, as a percent.",
    )
    comments = models.TextField(blank=True, default="")

    class Meta:
        ordering = ["name"]
        constraints = [
            models.UniqueConstraint(
                fields=["tenant", "source", "name"],
                name="uniq_coolingfeed_tenant_source_name",
            )
        ]

    def __str__(self) -> str:
        return self.name

class _CoolingComponent(TimestampedModel, CustomFieldsMixin, TaggableMixin):
    """What a device's cooling intake and outflow share (#434). A hose is a
    reference between them, not a cable: the cable model stays for signal
    and power. Tenant scope inherited via device."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    name = models.CharField(max_length=64)
    label = models.CharField(max_length=64, blank=True, default="", db_default="")
    connector = models.CharField(
        max_length=16, blank=True, default="", db_default="",
        choices=COOLING_CONNECTOR_CHOICES,
    )
    diameter_mm = models.PositiveSmallIntegerField(null=True, blank=True)
    max_flow_lpm = models.DecimalField(
        max_digits=6, decimal_places=1, null=True, blank=True,
        validators=[MinValueValidator(0)], help_text="Litres per minute.",
    )
    description = models.CharField(max_length=255, blank=True, default="", db_default="")

    class Meta:
        abstract = True

    def __str__(self) -> str:
        return f"{self.device.name}:{self.name}"


class CoolingIntake(_CoolingComponent):
    """Where coolant enters a device (#434). Fed by a cooling feed, or by an
    outflow on another device (a CDU) - one or the other, never both."""

    device = models.ForeignKey(
        Device, on_delete=models.CASCADE, related_name="cooling_intakes"
    )
    cooling_feed = models.ForeignKey(
        CoolingFeed, on_delete=models.SET_NULL, null=True, blank=True,
        related_name="intakes",
    )
    outflow = models.ForeignKey(
        "CoolingOutflow", on_delete=models.SET_NULL, null=True, blank=True,
        related_name="intakes",
        help_text="An outflow on another device - a CDU - that feeds this intake.",
    )

    class Meta:
        unique_together = ("device", "name")
        ordering = [natural("name")]


class CoolingOutflow(_CoolingComponent):
    """Where coolant leaves a device (#434) - a CDU's secondary ports.
    ``intake`` names the intake on the same device that feeds it."""

    device = models.ForeignKey(
        Device, on_delete=models.CASCADE, related_name="cooling_outflows"
    )
    intake = models.ForeignKey(
        CoolingIntake, on_delete=models.SET_NULL, null=True, blank=True,
        related_name="outflows",
        help_text="The intake on this device that feeds the outflow.",
    )

    class Meta:
        unique_together = ("device", "name")
        ordering = [natural("name")]


# ─── Wireless ────────────────────────────────────────────────────────────────
class WirelessLANGroup(NumIdMixin, TimestampedModel):
    """An organisational grouping of wireless LANs (a campus, a tenant-zone…).
    Zero pre-filled data - operators create their own."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    tenant = models.ForeignKey(
        Tenant, on_delete=models.CASCADE, related_name="wireless_lan_groups"
    )
    name = models.CharField(max_length=128)
    slug = models.SlugField(max_length=128)
    description = models.TextField(blank=True, default="")

    class Meta:
        ordering = ["name"]
        constraints = [
            models.UniqueConstraint(
                fields=["tenant", "slug"], name="uniq_wlangroup_tenant_slug"
            )
        ]

    def __str__(self) -> str:
        return self.name


class WirelessLAN(SecretBackedPSK, NumIdMixin, TimestampedModel, CustomFieldsMixin, TaggableMixin):
    """A wireless network (SSID), optionally grouped and bridged to a VLAN."""

    # The security mode (#177). What each allows is in api/wifi_security.py;
    # "WPA Personal/Enterprise" are the older, WPA-or-WPA2 values.
    AUTH_TYPE_CHOICES = [
        ("open", "Open"),
        ("owe", "Enhanced Open (OWE)"),
        ("wep", "WEP (legacy)"),
        ("wpa2-personal", "WPA2-Personal"),
        ("wpa3-personal", "WPA3-Personal (SAE)"),
        ("wpa2-wpa3-personal", "WPA2/WPA3-Personal"),
        ("wpa2-enterprise", "WPA2-Enterprise"),
        ("wpa3-enterprise", "WPA3-Enterprise"),
        ("wpa2-wpa3-enterprise", "WPA2/WPA3-Enterprise"),
        ("wpa-personal", "WPA Personal (PSK)"),
        ("wpa-enterprise", "WPA Enterprise"),
    ]
    AUTH_CIPHER_CHOICES = [
        ("auto", "Auto"),
        ("aes", "AES-CCMP"),
        ("gcmp-256", "GCMP-256"),
        ("tkip", "TKIP (legacy)"),
    ]
    PMF_CHOICES = [
        ("disabled", "Disabled"),
        ("optional", "Optional"),
        ("required", "Required"),
    ]

    psk_secret_prefix = "wireless-lans"

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    tenant = models.ForeignKey(
        Tenant, on_delete=models.CASCADE, related_name="wireless_lans"
    )
    ssid = models.CharField(max_length=64)
    group = models.ForeignKey(
        WirelessLANGroup, on_delete=models.SET_NULL, null=True, blank=True,
        related_name="wireless_lans",
    )
    status = models.ForeignKey(
        "Status", on_delete=models.PROTECT, null=True, blank=True,
        related_name="wireless_lans",
    )
    vlan = models.ForeignKey(
        VLAN, on_delete=models.SET_NULL, null=True, blank=True,
        related_name="wireless_lans",
    )
    auth_type = models.CharField(
        max_length=24, choices=AUTH_TYPE_CHOICES, blank=True, default=""
    )
    auth_cipher = models.CharField(
        max_length=8, choices=AUTH_CIPHER_CHOICES, blank=True, default=""
    )
    #: Protected Management Frames: required by WPA3 and OWE.
    pmf = models.CharField(
        max_length=8, choices=PMF_CHOICES, blank=True, default="", db_default=""
    )
    description = models.CharField(max_length=255, blank=True, default="")
    comments = models.TextField(blank=True, default="")

    class Meta:
        ordering = ["ssid"]

    def __str__(self) -> str:
        return self.ssid


# ─── VPN ─────────────────────────────────────────────────────────────────────
class TunnelGroup(NumIdMixin, TimestampedModel):
    """An organisational grouping of VPN tunnels. Zero pre-filled data."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    tenant = models.ForeignKey(
        Tenant, on_delete=models.CASCADE, related_name="tunnel_groups"
    )
    name = models.CharField(max_length=128)
    slug = models.SlugField(max_length=128)
    description = models.TextField(blank=True, default="")

    class Meta:
        ordering = ["name"]
        constraints = [
            models.UniqueConstraint(
                fields=["tenant", "slug"], name="uniq_tunnelgroup_tenant_slug"
            )
        ]

    def __str__(self) -> str:
        return self.name


class IPSecProfile(SecretBackedPSK, NumIdMixin, TimestampedModel):
    """A reusable IKE/IPSec crypto profile that tunnels reference - flattens the
    common IKE + IPSec policy parameters into one named record. Its pre-shared
    key (#168) lives in the secret store, like an SSID's."""

    psk_secret_prefix = "ipsec-profiles"
    ppk_secret_prefix = "ipsec-ppks"

    IKE_VERSION_CHOICES = [(1, "IKEv1"), (2, "IKEv2")]
    ENCRYPTION_CHOICES = [
        ("aes-128-cbc", "AES-128-CBC"),
        ("aes-192-cbc", "AES-192-CBC"),
        ("aes-256-cbc", "AES-256-CBC"),
        ("aes-128-gcm", "AES-128-GCM"),
        ("aes-256-gcm", "AES-256-GCM"),
        ("3des-cbc", "3DES-CBC"),
    ]
    AUTH_CHOICES = [
        ("hmac-sha1", "HMAC-SHA1"),
        ("hmac-sha256", "HMAC-SHA256"),
        ("hmac-sha384", "HMAC-SHA384"),
        ("hmac-sha512", "HMAC-SHA512"),
        ("hmac-md5", "HMAC-MD5"),
    ]
    KEY_POLICY_CHOICES = [("required", "Required"), ("optional", "Optional")]

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    tenant = models.ForeignKey(
        Tenant, on_delete=models.CASCADE, related_name="ipsec_profiles"
    )
    name = models.CharField(max_length=128)
    ike_version = models.PositiveSmallIntegerField(
        choices=IKE_VERSION_CHOICES, default=2
    )
    encryption = models.CharField(
        max_length=16, choices=ENCRYPTION_CHOICES, default="aes-256-cbc"
    )
    authentication = models.CharField(
        max_length=16, choices=AUTH_CHOICES, default="hmac-sha256"
    )
    dh_group = models.PositiveSmallIntegerField(
        default=14, help_text="Diffie-Hellman group number (e.g. 14, 19, 20)."
    )
    pfs_group = models.PositiveSmallIntegerField(
        null=True, blank=True,
        help_text="Perfect-forward-secrecy DH group; blank to disable.",
    )
    sa_lifetime = models.PositiveIntegerField(
        null=True, blank=True, help_text="Security-association lifetime, seconds."
    )
    # ── IPsec (phase 2), where it differs from IKE. Empty means "same as
    # IKE", which is what every profile from before 0.22 meant (#583). The
    # PFS group above is already phase 2 only.
    ipsec_encryption = models.CharField(
        max_length=16, choices=ENCRYPTION_CHOICES, blank=True, default="", db_default="",
        help_text="IPsec encryption; empty = same as IKE.",
    )
    ipsec_authentication = models.CharField(
        max_length=16, choices=AUTH_CHOICES, blank=True, default="", db_default="",
        help_text="IPsec authentication; empty = same as IKE.",
    )
    ipsec_lifetime = models.PositiveIntegerField(
        null=True, blank=True, help_text="IPsec SA lifetime, seconds; empty = same as IKE.",
    )
    # ── Post-quantum, IKEv2 only (the rules are in ``api.key_exchange``).
    #: Done after the DH group, in this order (RFC 9370): ``["ml-kem-768"]``.
    additional_key_exchanges = models.JSONField(
        default=list, blank=True, db_default=models.Value([], models.JSONField()),
        help_text="Additional key exchanges in order: ml-kem-512, ml-kem-768, ml-kem-1024.",
    )
    kem_policy = models.CharField(
        max_length=8, choices=KEY_POLICY_CHOICES, blank=True, default="", db_default="",
        help_text="Whether the additional key exchanges are required or optional.",
    )
    #: Post-quantum pre-shared key (RFC 8784); empty = off. The key itself is
    #: in the secret store, like the PSK.
    ppk_policy = models.CharField(
        max_length=8, choices=KEY_POLICY_CHOICES, blank=True, default="", db_default="",
        help_text="Post-quantum pre-shared key: required, optional, or empty for off.",
    )
    ppk_id = models.CharField(
        max_length=255, blank=True, default="", db_default="",
        help_text="The ID both ends know the post-quantum pre-shared key by.",
    )
    ppk_secret_provider = models.CharField(
        max_length=8, blank=True, default="", db_default="",
        help_text="Which secret store holds the PPK, stamped at write-time.",
    )
    ppk_secret_path = models.CharField(
        max_length=255, blank=True, default="", db_default="",
        help_text="Reference to the PPK inside that store. Empty: no PPK set.",
    )
    description = models.TextField(blank=True, default="")

    class Meta:
        ordering = ["name"]
        constraints = [
            models.UniqueConstraint(
                fields=["tenant", "name"], name="uniq_ipsecprofile_tenant_name"
            )
        ]

    def __str__(self) -> str:
        return self.name

    @property
    def ppk_set(self) -> bool:
        return bool(self.ppk_secret_path)

    def store_ppk(self, value: str) -> None:
        self._store_key("ppk", self.ppk_secret_prefix, value)

    def resolve_ppk(self) -> str:
        return self._resolve_key("ppk")

    def clear_ppk(self) -> None:
        self._clear_key("ppk")

    def clean(self):
        """The groups and post-quantum settings go together. What a stored
        profile already said keeps saving (#583)."""
        from django.core.exceptions import ValidationError

        from .key_exchange import normalise, problems

        before = None
        if not self._state.adding:
            before = type(self)._default_manager.filter(pk=self.pk).first()
        self.ppk_id = (self.ppk_id or "").strip()
        normalise(self, before)
        errors = problems(self, before)
        if errors:
            raise ValidationError(errors)


class Tunnel(NumIdMixin, TimestampedModel, CustomFieldsMixin, TaggableMixin):
    """A VPN tunnel, optionally grouped and secured by an IPSec profile."""

    ENCAP_CHOICES = [
        ("ipsec-tunnel", "IPSec - Tunnel"),
        ("ipsec-transport", "IPSec - Transport"),
        ("gre", "GRE"),
        ("ip-ip", "IP-in-IP"),
        ("wireguard", "WireGuard"),
    ]

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    tenant = models.ForeignKey(
        Tenant, on_delete=models.CASCADE, related_name="tunnels"
    )
    name = models.CharField(max_length=128)
    status = models.ForeignKey(
        "Status", on_delete=models.PROTECT, null=True, blank=True,
        related_name="tunnels",
    )
    encapsulation = models.CharField(
        max_length=20, choices=ENCAP_CHOICES, default="ipsec-tunnel"
    )
    tunnel_id = models.PositiveIntegerField(null=True, blank=True)
    group = models.ForeignKey(
        TunnelGroup, on_delete=models.SET_NULL, null=True, blank=True,
        related_name="tunnels",
    )
    ipsec_profile = models.ForeignKey(
        IPSecProfile, on_delete=models.SET_NULL, null=True, blank=True,
        related_name="tunnels",
    )
    description = models.CharField(max_length=255, blank=True, default="")
    comments = models.TextField(blank=True, default="")
    # The tunnel's own figure for the site map (#246): nothing derives it in
    # 0.17, and a hub tunnel's spokes all show it.
    capacity_kbps = models.PositiveBigIntegerField(
        "capacity (kbps)", null=True, blank=True,
        help_text="How fast the tunnel's path is; empty = unknown.",
    )

    class Meta:
        ordering = ["name"]
        constraints = [
            models.UniqueConstraint(
                fields=["tenant", "name"], name="uniq_tunnel_tenant_name"
            )
        ]

    def __str__(self) -> str:
        return self.name


class TunnelTermination(TimestampedModel):
    """One end of a tunnel, bound to a device interface **or** a VM interface
    (exactly one - same explicit-FK pattern as CableTermination). ``role``
    says what this end is in the topology; ``outside_ip`` is the underlay /
    public address the tunnel rides on. The tunnel's *inside* IPs attach to
    the terminating interface normally. Tenant scope inherited via tunnel."""

    ROLE_CHOICES = [("peer", "Peer"), ("hub", "Hub"), ("spoke", "Spoke")]

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    tunnel = models.ForeignKey(
        Tunnel, on_delete=models.CASCADE, related_name="terminations"
    )
    role = models.CharField(max_length=8, choices=ROLE_CHOICES, default="peer")
    interface = models.ForeignKey(
        Interface, on_delete=models.CASCADE, null=True, blank=True,
        related_name="tunnel_terminations",
    )
    vm_interface = models.ForeignKey(
        VMInterface, on_delete=models.CASCADE, null=True, blank=True,
        related_name="tunnel_terminations",
    )
    outside_ip = models.ForeignKey(
        IPAddress, on_delete=models.SET_NULL, null=True, blank=True,
        related_name="tunnel_terminations",
        help_text="The underlay / public IP this tunnel end rides on.",
    )
    # ── WireGuard: meaningful on a ``wireguard`` tunnel only. The private key
    # never enters Danbyte; ``private_key_ref`` names where it lives (a
    # ``<keychain:NAME>`` placeholder or a path on the box).
    listen_port = models.PositiveIntegerField(
        null=True, blank=True,
        validators=[MinValueValidator(1), MaxValueValidator(65535)],
    )
    public_key = models.CharField(max_length=44, blank=True, default="", db_default="")
    private_key_ref = models.CharField(
        max_length=255, blank=True, default="", db_default="",
    )
    #: The addresses behind this end, as CIDRs. Every other end prints them
    #: in its peer block for this end (WireGuard's own meaning).
    allowed_ips = models.JSONField(
        default=list, blank=True, db_default=models.Value([], models.JSONField()),
    )
    #: The port the far end dials to reach this end, when NAT makes it differ
    #: from ``listen_port``. Null = ``listen_port``.
    endpoint_port = models.PositiveIntegerField(
        null=True, blank=True,
        validators=[MinValueValidator(1), MaxValueValidator(65535)],
    )
    persistent_keepalive = models.PositiveSmallIntegerField(
        null=True, blank=True,
    )

    WIREGUARD_FIELDS = (
        "listen_port", "public_key", "private_key_ref", "allowed_ips",
        "endpoint_port", "persistent_keepalive",
    )

    class Meta:
        ordering = ["created_at"]
        constraints = [
            models.CheckConstraint(
                name="tunneltermination_exactly_one_interface",
                check=(
                    models.Q(interface__isnull=False, vm_interface__isnull=True)
                    | models.Q(interface__isnull=True, vm_interface__isnull=False)
                ),
            ),
        ]

    @property
    def point(self):
        return self.interface or self.vm_interface

    def __str__(self) -> str:
        return f"{self.tunnel.name}: {self.point}"

    def has_wireguard(self) -> bool:
        return bool(
            self.listen_port or self.public_key or self.private_key_ref
            or self.allowed_ips or self.endpoint_port or self.persistent_keepalive
        )

    def clean(self):
        """WireGuard values: only on a WireGuard tunnel, keys in their shape,
        and never a private key in ``private_key_ref``."""
        from django.core.exceptions import ValidationError

        from .wireguard import (
            normalize_allowed_ips,
            validate_private_key_ref,
            validate_public_key,
        )

        self.public_key = (self.public_key or "").strip()
        self.private_key_ref = (self.private_key_ref or "").strip()
        self.allowed_ips = normalize_allowed_ips(self.allowed_ips)
        if self.has_wireguard() and self.tunnel_id and (
            self.tunnel.encapsulation != "wireguard"
        ):
            raise ValidationError(
                {"public_key": "WireGuard settings need a WireGuard tunnel."}
            )
        if self.public_key:
            validate_public_key(self.public_key)
        if self.private_key_ref:
            validate_private_key_ref(
                self.private_key_ref,
                tenant_id=self.tunnel.tenant_id if self.tunnel_id else None,
            )


class L2VPN(NumIdMixin, TimestampedModel, CustomFieldsMixin, TaggableMixin):
    """An L2 overlay service (EVPN / VXLAN / VPWS / VPLS …) riding the
    network. Carries the overlay identifier (VNI / VC-ID) and BGP import /
    export route targets; terminations attach it to VLANs and interfaces."""

    TYPE_CHOICES = [
        ("vxlan", "VXLAN"),
        ("vxlan-evpn", "VXLAN-EVPN"),
        ("mpls-evpn", "MPLS-EVPN"),
        ("pbb-evpn", "PBB-EVPN"),
        ("vpws", "VPWS"),
        ("vpls", "VPLS"),
        ("epl", "EPL"),
        ("evpl", "EVPL"),
        ("spb", "SPB"),
        ("trill", "TRILL"),
    ]

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    tenant = models.ForeignKey(
        Tenant, on_delete=models.CASCADE, related_name="l2vpns"
    )
    name = models.CharField(max_length=128)
    slug = models.SlugField(max_length=128)
    type = models.CharField(max_length=16, choices=TYPE_CHOICES)
    identifier = models.BigIntegerField(
        null=True, blank=True, help_text="Overlay identifier - VNI / VC-ID."
    )
    #: An EVPN overlay carrying a table - the VRF's L3VNI. Only on the EVPN
    #: types; a VXLAN L2VPN with terminations to VLANs is an L2VNI.
    vrf = models.ForeignKey(
        "VRF", on_delete=models.SET_NULL, null=True, blank=True,
        related_name="l3vnis",
    )
    status = models.ForeignKey(
        "Status", on_delete=models.PROTECT, null=True, blank=True,
        related_name="l2vpns",
    )
    import_targets = models.ManyToManyField(
        RouteTarget, blank=True, related_name="importing_l2vpns"
    )
    export_targets = models.ManyToManyField(
        RouteTarget, blank=True, related_name="exporting_l2vpns"
    )
    description = models.CharField(max_length=255, blank=True, default="")
    comments = models.TextField(blank=True, default="")

    class Meta:
        ordering = ["name"]
        verbose_name = "L2VPN"
        constraints = [
            models.UniqueConstraint(
                fields=["tenant", "slug"], name="uniq_l2vpn_tenant_slug"
            ),
            # Two VXLAN overlays cannot claim one VNI; VC-IDs on the other
            # types are per circuit and may repeat.
            models.UniqueConstraint(
                fields=["tenant", "identifier"],
                condition=models.Q(type__in=["vxlan", "vxlan-evpn"], identifier__isnull=False),
                name="uniq_l2vpn_vxlan_vni",
            ),
        ]

    #: Types where a VRF makes the overlay an L3VNI.
    EVPN_TYPES = ("vxlan-evpn", "mpls-evpn")
    VXLAN_TYPES = ("vxlan", "vxlan-evpn")

    def __str__(self) -> str:
        return self.name

    def clean(self):
        from django.core.exceptions import ValidationError

        if self.vrf_id and self.type not in self.EVPN_TYPES:
            raise ValidationError(
                {"vrf": "Only an EVPN overlay carries a table (an L3VNI)."}
            )


class L2VPNTermination(TimestampedModel):
    """Attaches an L2VPN to the thing carrying its traffic - a VLAN, a device
    interface, or a VM interface. Exactly one endpoint per termination; an
    endpoint terminates at most one L2VPN. Tenant scope inherited via the
    l2vpn."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    l2vpn = models.ForeignKey(
        L2VPN, on_delete=models.CASCADE, related_name="terminations"
    )
    vlan = models.ForeignKey(
        VLAN, on_delete=models.CASCADE, null=True, blank=True,
        related_name="l2vpn_terminations",
    )
    interface = models.ForeignKey(
        Interface, on_delete=models.CASCADE, null=True, blank=True,
        related_name="l2vpn_terminations",
    )
    vm_interface = models.ForeignKey(
        VMInterface, on_delete=models.CASCADE, null=True, blank=True,
        related_name="l2vpn_terminations",
    )

    class Meta:
        ordering = ["-created_at"]
        constraints = [
            models.CheckConstraint(
                name="l2vpntermination_exactly_one_endpoint",
                check=(
                    models.Q(vlan__isnull=False, interface__isnull=True, vm_interface__isnull=True)
                    | models.Q(vlan__isnull=True, interface__isnull=False, vm_interface__isnull=True)
                    | models.Q(vlan__isnull=True, interface__isnull=True, vm_interface__isnull=False)
                ),
            ),
            models.UniqueConstraint(
                fields=["vlan"], condition=models.Q(vlan__isnull=False),
                name="uniq_l2vpntermination_vlan",
            ),
            models.UniqueConstraint(
                fields=["interface"], condition=models.Q(interface__isnull=False),
                name="uniq_l2vpntermination_interface",
            ),
            models.UniqueConstraint(
                fields=["vm_interface"],
                condition=models.Q(vm_interface__isnull=False),
                name="uniq_l2vpntermination_vm_interface",
            ),
        ]

    @property
    def endpoint(self):
        return self.vlan or self.interface or self.vm_interface

    def __str__(self) -> str:
        return f"{self.l2vpn}: {self.endpoint}"


# ─── Regions & Locations (org-tree nesting) ──────────────────────────────────
class Region(NumIdMixin, TimestampedModel):
    """A geographic/organisational region - a self-nesting tree above sites
    (e.g. Europe → Netherlands → Amsterdam). Zero pre-filled data."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    tenant = models.ForeignKey(
        Tenant, on_delete=models.CASCADE, related_name="regions"
    )
    parent = models.ForeignKey(
        "self", on_delete=models.SET_NULL, null=True, blank=True,
        related_name="children",
    )
    name = models.CharField(max_length=128)
    slug = models.SlugField(max_length=128)
    description = models.TextField(blank=True, default="")
    # Map appearance. Boundary is a GeoJSON Polygon/MultiPolygon geometry,
    # looked up from OpenStreetMap (Nominatim) at the operator's click and
    # cached here - © OpenStreetMap contributors, ODbL. Simplified at fetch
    # time and size-capped at the serializer, so payloads stay sane.
    color = models.CharField(max_length=7, blank=True, default="")
    boundary = models.JSONField(null=True, blank=True)
    # Provenance label for the boundary (the Nominatim display name).
    boundary_label = models.CharField(max_length=255, blank=True, default="")

    class Meta:
        ordering = ["name"]
        constraints = [
            models.UniqueConstraint(
                fields=["tenant", "slug"], name="uniq_region_tenant_slug"
            )
        ]

    def __str__(self) -> str:
        return self.name

    def clean(self):
        # Guard against parent cycles.
        from django.core.exceptions import ValidationError

        node = self.parent
        while node is not None:
            if node.pk == self.pk:
                raise ValidationError({"parent": "A region can't be its own ancestor."})
            node = node.parent


class LocationType(NumIdMixin, TimestampedModel):
    """What kind of place a location is ("Building", "Floor", "Hall",
    "Manhole"…). An editable tenant catalog - nothing is seeded; behaviour
    never keys off a type, it only names and colours locations."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    tenant = models.ForeignKey(
        Tenant, on_delete=models.CASCADE, related_name="location_types"
    )
    name = models.CharField(max_length=64)
    slug = models.SlugField(max_length=64)
    color = models.CharField(max_length=7, blank=True, default="")
    icon = models.CharField(
        max_length=48,
        blank=True,
        default="",
        help_text="Lucide icon name (e.g. building, layers, door-closed).",
    )
    description = models.TextField(blank=True, default="")

    class Meta:
        ordering = ["name"]
        constraints = [
            models.UniqueConstraint(
                fields=["tenant", "slug"], name="uniq_locationtype_tenant_slug"
            )
        ]

    def __str__(self) -> str:
        return self.name


class Location(NumIdMixin, TimestampedModel):
    """A physical location *within a site* - a self-nesting tree (e.g.
    Building A → Floor 2 → Room 210). Racks/devices can hang off these."""


    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    tenant = models.ForeignKey(
        Tenant, on_delete=models.CASCADE, related_name="locations"
    )
    site = models.ForeignKey(
        Site, on_delete=models.CASCADE, related_name="locations"
    )
    parent = models.ForeignKey(
        "self", on_delete=models.SET_NULL, null=True, blank=True,
        related_name="children",
    )
    name = models.CharField(max_length=128)
    slug = models.SlugField(max_length=128)
    status = models.ForeignKey(
        "Status", on_delete=models.PROTECT, null=True, blank=True,
        related_name="locations",
    )
    # Visual identity (badges now, topology grouping later). Blank = default.
    color = models.CharField(max_length=7, blank=True, default="")
    icon = models.CharField(
        max_length=48,
        blank=True,
        default="",
        help_text="Lucide icon name (e.g. building, layers, door-closed).",
    )
    description = models.TextField(blank=True, default="")
    location_type = models.ForeignKey(
        LocationType, on_delete=models.SET_NULL, null=True, blank=True,
        related_name="locations",
    )
    code = models.CharField(
        max_length=32, blank=True, default="", db_default="",
        help_text="Short code the location is known by (e.g. A1, B2).",
    )

    class Meta:
        ordering = [natural("site__name"), natural("name")]
        constraints = [
            models.UniqueConstraint(
                fields=["tenant", "site", "slug"],
                name="uniq_location_tenant_site_slug",
            )
        ]

    def __str__(self) -> str:
        return self.name

    @property
    def short_name(self) -> str:
        """The name generated names use: the short name, else the name."""
        return self.code or self.name

    @property
    def display_color(self) -> str:
        """The colour a location is drawn in: its own, else its type's."""
        if self.color:
            return self.color
        return self.location_type.color if self.location_type_id else ""

    @property
    def display_icon(self) -> str:
        """The icon a location is drawn with: its own, else its type's."""
        if self.icon:
            return self.icon
        return self.location_type.icon if self.location_type_id else ""

    def clean(self):
        from django.core.exceptions import ValidationError

        if self.parent and self.parent.site_id != self.site_id:
            raise ValidationError(
                {"parent": "Parent location must be in the same site."}
            )
        err = location_move_error(self, self.site_id)
        if err:
            raise ValidationError({"site": err})
        node = self.parent
        while node is not None:
            if node.pk == self.pk:
                raise ValidationError(
                    {"parent": "A location can't be its own ancestor."}
                )
            node = node.parent


class Room(NumIdMixin, TimestampedModel, CustomFieldsMixin, TaggableMixin):
    """A room inside a location (Region → Site → Location → Room). Devices,
    racks and cabinets name the room they stand in; the room's site is its
    location's. Locations nested as rooms before this existed stay as they
    are."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    tenant = models.ForeignKey(
        Tenant, on_delete=models.CASCADE, related_name="rooms"
    )
    location = models.ForeignKey(
        Location, on_delete=models.PROTECT, related_name="rooms"
    )
    name = models.CharField(max_length=128)
    # Derived from the name when left blank (the API suffixes a clash).
    slug = models.SlugField(max_length=128, blank=True)
    code = models.CharField(
        max_length=32, blank=True, default="", db_default="",
        help_text="The room's number or code on the door (e.g. 210, B1-07).",
    )
    status = models.ForeignKey(
        "Status", on_delete=models.PROTECT, null=True, blank=True,
        related_name="rooms",
    )
    color = models.CharField(max_length=7, blank=True, default="", db_default="")
    description = models.TextField(blank=True, default="", db_default="")

    class Meta:
        ordering = [natural("location__name"), natural("name")]
        constraints = [
            models.UniqueConstraint(
                fields=["tenant", "location", "slug"],
                name="uniq_room_tenant_location_slug",
            ),
            models.UniqueConstraint(
                fields=["tenant", "location", "name"],
                name="uniq_room_tenant_location_name",
            ),
        ]

    def __str__(self) -> str:
        return self.name

    def clean(self):
        if not self.slug:
            from django.utils.text import slugify

            self.slug = slugify(self.name)[:128]


# ─── Config Contexts (layered JSON merged onto devices/VMs) ──────────────────
class ConfigContext(NumIdMixin, TimestampedModel):
    """A named blob of JSON data that is merged onto devices/VMs whose
    attributes match this context's criteria. Higher ``weight`` wins on
    conflicting keys. Empty criteria for a dimension = matches everything.
    A device/VM's own ``local_context_data`` is merged after every context."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    tenant = models.ForeignKey(
        Tenant, on_delete=models.CASCADE, related_name="config_contexts"
    )
    name = models.CharField(max_length=128)
    weight = models.PositiveIntegerField(
        default=1000, help_text="Merge order - higher weight wins on conflicts."
    )
    is_active = models.BooleanField(default=True)
    description = models.TextField(blank=True, default="")
    data = models.JSONField(default=dict, blank=True)

    # Assignment criteria (AND across dimensions, OR within one).
    regions = models.ManyToManyField(
        "Region", blank=True, related_name="config_contexts"
    )
    sites = models.ManyToManyField(
        Site, blank=True, related_name="config_contexts"
    )
    device_roles = models.ManyToManyField(
        "DeviceRole", blank=True, related_name="config_contexts"
    )
    platforms = models.ManyToManyField(
        "Platform", blank=True, related_name="config_contexts"
    )
    # The context's tenant's own tags only (never deployment-global ones);
    # a device/VM matches when it carries any of them.
    tags = models.ManyToManyField(
        "core.Tag", blank=True, related_name="config_contexts"
    )

    class Meta:
        ordering = ["weight", "name"]
        constraints = [
            models.UniqueConstraint(
                fields=["tenant", "name"], name="uniq_configcontext_tenant_name"
            )
        ]

    def __str__(self) -> str:
        return self.name


# ─── Export templates (user-defined rendered exports) ────────────────────────
class ExportTemplate(NumIdMixin, TimestampedModel):
    """A Jinja2 template that renders all objects of one type to a text file
    (CSV, device config, a report, …). Rendered in a sandbox."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    tenant = models.ForeignKey(
        Tenant, on_delete=models.CASCADE, related_name="export_templates"
    )
    name = models.CharField(max_length=128)
    object_type = models.CharField(
        max_length=64,
        help_text="Object-type slug this renders (see the RBAC registry).",
    )
    description = models.TextField(blank=True, default="")
    template_code = models.TextField(
        help_text="Jinja2 source. Context: `objects` (and `queryset`) - the "
                  "objects of this type in the active tenant.",
    )
    mime_type = models.CharField(max_length=64, blank=True, default="text/plain")
    file_extension = models.CharField(max_length=16, blank=True, default="txt")
    as_attachment = models.BooleanField(default=True)
    #: Where the rendered file lands on the device (``/etc/frr/frr.conf``).
    #: What a bundle keys its files by; blank falls back to the template's
    #: name and extension. Ending in ``/`` makes it a directory: the template
    #: writes one file per ``{% file "name" %}`` block, each at ``<dir><name>``.
    target_path = models.CharField(max_length=255, blank=True, default="", db_default="")
    #: The CLI check on a render (#465, ``api.cli_lint``): ``""`` picks the
    #: family from the platforms using this template, ``off`` skips it.
    lint_family = models.CharField(
        max_length=16, blank=True, default="", db_default="",
        choices=[("", "Auto"), ("off", "Off"), ("ios", "Cisco IOS / IOS-XE")],
    )
    #: Rendered lines the CLI check leaves alone: ``fnmatch`` patterns, or a
    #: plain prefix (the commands its vocabulary does not know).
    ignore_lint_patterns = models.JSONField(
        default=list, blank=True, db_default=models.Value([], models.JSONField()),
    )

    class Meta:
        ordering = ["name"]
        constraints = [
            models.UniqueConstraint(
                fields=["tenant", "name"], name="uniq_exporttemplate_tenant_name"
            )
        ]

    @property
    def bundle_path(self) -> str:
        """The path this file is keyed by in a bundle render."""
        return self.target_path or f"{self.name}.{self.file_extension or 'txt'}"

    @property
    def is_directory(self) -> bool:
        """A target path ending in ``/``: this template renders several files."""
        return (self.target_path or "").endswith("/")

    def __str__(self) -> str:
        return self.name


class LabelTemplate(NumIdMixin, TimestampedModel):
    """A printable label for one object of ``object_type`` - a Jinja2 HTML body
    sized in millimetres, optionally carrying a QR code. Rendered per object in a
    sandbox (see :mod:`api.label_templates`) and laid out on a print sheet by the
    frontend. Same shape as :class:`ExportTemplate`, but per-object + physical."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    tenant = models.ForeignKey(
        Tenant, on_delete=models.CASCADE, related_name="label_templates"
    )
    name = models.CharField(max_length=128)
    object_type = models.CharField(
        max_length=64,
        help_text="Object-type slug this labels (see the RBAC registry).",
    )
    description = models.TextField(blank=True, default="")
    # Physical label geometry, in millimetres.
    width_mm = models.FloatField(default=62.0)
    height_mm = models.FloatField(default=29.0)
    margin_mm = models.FloatField(default=2.0)
    template_html = models.TextField(
        blank=True,
        default="",
        help_text="Jinja2 HTML. Context: the object under its type name "
                  "(e.g. `device`), plus `obj`, `url`, `qr`, and common relations.",
    )
    css = models.TextField(blank=True, default="")
    qr_enabled = models.BooleanField(default=True)
    qr_content = models.CharField(
        max_length=512,
        blank=True,
        default="",
        help_text="Jinja2 expression for what the QR encodes. Blank = the "
                  "object's absolute URL.",
    )
    qr_size_mm = models.FloatField(default=18.0)
    is_default = models.BooleanField(
        default=False,
        help_text="Preselected when printing labels for this object type.",
    )
    # Optional targeting (device/VM labels): restrict which objects a template
    # applies to. Empty = applies to every object of the type. A device matches
    # when its device_type is in `device_types` (if any are set) AND its role is
    # in `roles` (if any are set); a VM matches on `roles` only. Several
    # templates can match one object, so a device can carry more than one label.
    device_types = models.ManyToManyField(
        "DeviceType", blank=True, related_name="label_templates"
    )
    roles = models.ManyToManyField(
        "DeviceRole", blank=True, related_name="label_templates"
    )
    # Local to a site or global under enhanced site separation
    # (docs/access/site-separation.md#local-vs-global-catalog-entries).
    owning_site = models.ForeignKey(
        "Site", on_delete=models.SET_NULL, null=True, blank=True,
        related_name="+",
        help_text="Set = local to that site (enhanced site separation); "
        "empty = global to the tenant.",
    )
    created_by = models.ForeignKey(
        "auth.User", on_delete=models.SET_NULL, null=True, blank=True,
        related_name="+",
    )

    class Meta:
        ordering = ["name"]
        constraints = [
            models.UniqueConstraint(
                fields=["tenant", "name"], name="uniq_labeltemplate_tenant_name"
            )
        ]

    def __str__(self) -> str:
        return self.name

    def applies_to(self, obj) -> bool:
        """Whether this template targets ``obj`` given its device-type/role
        restrictions. Restrictions only constrain objects that actually have the
        attribute; an unset restriction never excludes anything."""
        dt_ids = set(self.device_types.values_list("pk", flat=True))
        role_ids = set(self.roles.values_list("pk", flat=True))
        if dt_ids:
            obj_dt = getattr(obj, "device_type_id", None)
            if obj_dt is None or obj_dt not in dt_ids:
                return False
        if role_ids:
            obj_role = getattr(obj, "role_id", None)
            if obj_role is None or obj_role not in role_ids:
                return False
        return True

    def save(self, *args, **kwargs):
        super().save(*args, **kwargs)
        # One default per (tenant, object_type) and scope: marking this default
        # demotes a sibling of the same scope - a global template demotes the
        # global default, a site's local one that site's local default - so a
        # site never changes a global row or another site's by this.
        if self.is_default:
            LabelTemplate.objects.filter(
                tenant=self.tenant, object_type=self.object_type, is_default=True,
                owning_site_id=self.owning_site_id,
            ).exclude(pk=self.pk).update(is_default=False)


class ConfigBundle(NumIdMixin, TimestampedModel):
    """The set of files a device needs, rendered together.

    FRR is one of several files a router runs on - ``frr.conf``,
    ``/etc/network/interfaces``, a systemd ``.link`` unit, ``nft.conf``, a
    WireGuard config. A bundle names the templates that produce them, and
    the device roles it applies to, so "push from Danbyte" is one call that
    returns every file with its path.
    """

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    tenant = models.ForeignKey(
        Tenant, on_delete=models.CASCADE, related_name="config_bundles"
    )
    name = models.CharField(max_length=128)
    description = models.TextField(blank=True, default="")
    templates = models.ManyToManyField(
        ExportTemplate, blank=True, related_name="bundles"
    )
    #: The roles this bundle renders for. ``?bundle=role`` on a device picks
    #: the bundle bound to its role.
    roles = models.ManyToManyField(
        "DeviceRole", blank=True, related_name="config_bundles"
    )

    class Meta:
        ordering = ["name"]
        constraints = [
            models.UniqueConstraint(
                fields=["tenant", "name"], name="uniq_configbundle_tenant_name"
            )
        ]

    def __str__(self) -> str:
        return self.name


def resolve_config_template(device):
    """The config template that renders this device's intended config -
    device's own, else its role's, else its platform's. None when nothing is
    bound anywhere."""
    if device.config_template_id:
        return device.config_template
    if device.role_id and device.role.config_template_id:
        return device.role.config_template
    if device.platform_id and device.platform.config_template_id:
        return device.platform.config_template
    return None


class FloorTileType(NumIdMixin, TimestampedModel):
    """A user-created floor-plan tile kind ("Rack", "Wall", "Cooling"…).

    The whole tile vocabulary is tenant data - there are no built-in kinds
    (zero-pre-filled-data). Behaviour never keys off the type; it derives
    from what a tile *links to*, so these stay purely visual/semantic."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    tenant = models.ForeignKey(
        Tenant, on_delete=models.CASCADE, related_name="floor_tile_types"
    )
    name = models.CharField(max_length=64)
    slug = models.SlugField(max_length=64)
    color = models.CharField(max_length=7, blank=True, default="")
    icon = models.CharField(
        max_length=48,
        blank=True,
        default="",
        help_text="Lucide icon name (e.g. server, door-closed, wind, cctv).",
    )
    default_width = models.PositiveSmallIntegerField(
        default=1, validators=[MinValueValidator(1), MaxValueValidator(512)]
    )
    default_height = models.PositiveSmallIntegerField(
        default=1, validators=[MinValueValidator(1), MaxValueValidator(512)]
    )
    is_zone = models.BooleanField(
        default=False,
        help_text="Zone tiles paint the grid background (hot/cold aisles, "
                  "security areas) - they render under normal tiles and other "
                  "tiles may sit on top of them.",
    )
    has_fov = models.BooleanField(
        default=False,
        help_text="Tiles of this type get camera field-of-view controls "
                  "(direction / angle / distance cone).",
    )
    perforated = models.BooleanField(
        default=False,
        help_text="Zone tiles of this type render as perforated/grate floor "
                  "in the 3D room - the cold-aisle supply-tile read.",
    )
    default_mount = models.CharField(
        max_length=8, choices=DEFAULT_MOUNT_CHOICES, blank=True, default="", db_default="",
        help_text="How a new tile of this type is mounted. Blank: on the floor.",
    )
    description = models.TextField(blank=True, default="")

    class Meta:
        ordering = ["name"]
        constraints = [
            models.UniqueConstraint(
                fields=["tenant", "slug"], name="uniq_floortiletype_tenant_slug"
            )
        ]

    def __str__(self) -> str:
        return self.name


#: The most cells a floor plan's grid has a side: 1.2 km at the default
#: 600 mm cell, a site at 1 m cells. Drawing and routing scale with what is
#: on a plan, not with its cells (docs/features/floor-plans.md).
FLOOR_PLAN_MAX_GRID = 2048


class FloorPlanStack(TimestampedModel, TaggableMixin):
    """A floor plan as an operator sees it: one building or hall and its
    floors, in order. Each floor is a ``FloorPlan`` (the canvas); the stack
    only groups and orders them. Shown in the UI as "Floor plan"."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    tenant = models.ForeignKey(
        Tenant, on_delete=models.CASCADE, related_name="floor_plan_stacks"
    )
    # The site the floor plan maps. Every floor plan has one; its location
    # is optional - a site-wide floor plan (a campus map with many buildings)
    # has none. A set location belongs to this site. Required by the API and
    # set by save(); nullable in the database only so a process still on the
    # previous release can insert during an upgrade (api 0231).
    site = models.ForeignKey(
        Site, on_delete=models.CASCADE, null=True, related_name="floor_plan_stacks"
    )
    location = models.ForeignKey(
        Location, on_delete=models.CASCADE, null=True, blank=True,
        related_name="floor_plan_stacks",
    )
    name = models.CharField(max_length=128)
    description = models.TextField(blank=True, default="", db_default="")
    # Aligned floors (building levels): the floors share one footprint and
    # coordinate frame (each nudged by its ``align_*`` offset), sit at real
    # heights (``elevation_mm``, else computed from the floors below) and
    # render together as one building in 3D. Off: floors are independent
    # canvases, as they always were.
    aligned = models.BooleanField(default=False, db_default=False)

    class Meta:
        ordering = [natural("name")]
        constraints = [
            models.UniqueConstraint(
                fields=["tenant", "location", "name"],
                name="uniq_floorplanstack_tenant_location_name",
            ),
            # Site-wide floor plans: unique by name per site.
            models.UniqueConstraint(
                fields=["tenant", "site", "name"],
                condition=models.Q(location__isnull=True),
                name="uniq_floorplanstack_tenant_site_name_sitewide",
            ),
        ]

    def __str__(self) -> str:
        return self.name

    def save(self, *args, **kwargs):
        # Callers that name only a location (older scripts, imports) get its
        # site.
        if self.site_id is None and self.location_id is not None:
            self.site_id = self.location.site_id
        super().save(*args, **kwargs)


def _map_upload_to(instance, filename: str) -> str:
    """Map snapshots live in ``floor-plans/maps/`` under a random name: a
    new render never reuses a cached URL."""
    ext = os.path.splitext(filename)[1].lower()[:8] or ".png"
    return f"floor-plans/maps/{uuid.uuid4().hex}{ext}"


class FloorPlanMap(TimestampedModel):
    """A Site map snapshot under one or more floors: the base layer
    (api/floor_plan_layers.py). The floors of one building (the levels of an
    aligned floor plan) share one row, so the picture is stored once and
    belongs to the building, not to whichever level is the ground; a
    single floor has its own. ``bbox`` is the box rendered, the box of the
    geo anchor of every floor that shows it. The floor's own picture or CAD
    drawing is drawn over it."""

    BASEMAPS = [("map", "Map"), ("sat", "Satellite")]

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    tenant = models.ForeignKey(
        Tenant, on_delete=models.CASCADE, related_name="floor_plan_maps"
    )
    site = models.ForeignKey(
        Site, on_delete=models.CASCADE, related_name="floor_plan_maps"
    )
    image = models.ImageField(upload_to=_map_upload_to, max_length=255)
    # [south, west, north, east] in degrees.
    bbox = models.JSONField(null=True, blank=True)
    zoom = models.PositiveSmallIntegerField(null=True, blank=True)
    basemap = models.CharField(max_length=8, choices=BASEMAPS, default="map")
    attribution = models.CharField(max_length=512, blank=True, default="")
    captured_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["-captured_at"]

    def __str__(self) -> str:
        return f"Map of {self.site}" if self.site_id else "Map"


class BuildingMaterial(NumIdMixin, TimestampedModel):
    """What a wall or a ceiling is made of ("Concrete", "Glass"): an editable
    tenant list with a texture, a colour and a usual thickness. Every tenant
    starts with a few (api/building_material_seeds.py). The textures are drawn
    by the floor plan itself; behaviour never keys off a material's name."""

    TEXTURES = [
        ("plain", "Plain"),
        ("concrete", "Concrete"),
        ("brick", "Brick"),
        ("blocks", "Blocks"),
        ("drywall", "Drywall"),
        ("wood", "Wood"),
        ("metal", "Metal"),
        ("glass", "Glass"),
        ("ceiling_tiles", "Ceiling tiles"),
    ]

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    tenant = models.ForeignKey(
        Tenant, on_delete=models.CASCADE, related_name="building_materials"
    )
    name = models.CharField(max_length=64)
    slug = models.SlugField(max_length=64)
    texture = models.CharField(max_length=16, choices=TEXTURES, default="plain")
    color = models.CharField(max_length=7, blank=True, default="")
    thickness_mm = models.PositiveSmallIntegerField(
        null=True, blank=True,
        validators=[MinValueValidator(5), MaxValueValidator(5000)],
        help_text="How thick a wall or ceiling of it is when it has no thickness of its own.",
    )
    description = models.TextField(blank=True, default="")

    class Meta:
        ordering = ["name"]
        constraints = [
            models.UniqueConstraint(
                fields=["tenant", "slug"], name="uniq_buildingmaterial_tenant_slug"
            )
        ]

    def __str__(self) -> str:
        return self.name


class FloorPlan(NumIdMixin, TimestampedModel, CustomFieldsMixin, TaggableMixin):
    """One floor of a floor plan: the physical layout of a Location as a grid
    of placed tiles, optionally over an uploaded blueprint image. ``stack``
    is the floor plan it is a floor of; ``name`` is the floor's own name
    ("B1", "Ground", "2")."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    tenant = models.ForeignKey(
        Tenant, on_delete=models.CASCADE, related_name="floor_plans"
    )
    # Always its floor plan's (stack's) site. ``location`` is null on a
    # site-wide floor: its area links, pickers and placement span the site.
    site = models.ForeignKey(
        Site, on_delete=models.CASCADE, null=True, related_name="floor_plans"
    )
    location = models.ForeignKey(
        Location, on_delete=models.CASCADE, null=True, blank=True,
        related_name="floor_plans",
    )
    name = models.CharField(max_length=128)
    grid_width = models.PositiveSmallIntegerField(
        default=24,
        validators=[MinValueValidator(1), MaxValueValidator(FLOOR_PLAN_MAX_GRID)],
    )
    grid_height = models.PositiveSmallIntegerField(
        default=16,
        validators=[MinValueValidator(1), MaxValueValidator(FLOOR_PLAN_MAX_GRID)],
    )

    background_image = models.ImageField(
        upload_to="floor-plans/",
        blank=True,
        null=True,
        help_text="Blueprint/photo scaled under the grid.",
    )
    background_opacity = models.PositiveSmallIntegerField(
        default=60, validators=[MaxValueValidator(100)], help_text="Percent."
    )
    # Real-world scale. The grid itself is abstract; these give it physical
    # meaning for the 3D room view, route-length estimation, and drawing scale
    # bars. Defaults are deliberately plausible (600 mm = a standard raised
    # floor tile) so existing plans render sensibly with zero data entry.
    cell_mm = models.PositiveSmallIntegerField(
        default=600, validators=[MinValueValidator(50), MaxValueValidator(5000)],
        help_text="Physical size of one grid cell, in millimetres.",
    )
    ceiling_mm = models.PositiveSmallIntegerField(
        default=3000,
        validators=[MinValueValidator(1000), MaxValueValidator(20000)],
        help_text="Room ceiling height, in millimetres.",
    )
    # What the walls are made of when a wall names no material of its own.
    wall_material = models.ForeignKey(
        BuildingMaterial, on_delete=models.SET_NULL, null=True, blank=True, related_name="+",
    )
    ceiling_material = models.ForeignKey(
        BuildingMaterial, on_delete=models.SET_NULL, null=True, blank=True, related_name="+",
    )
    ceiling_color = models.CharField(max_length=7, blank=True, default="", db_default="")
    # Measured up from ``ceiling_mm``. It moves no floor: the level above
    # stands on its own ``slab_mm``.
    ceiling_thickness_mm = models.PositiveSmallIntegerField(
        null=True, blank=True,
        validators=[MinValueValidator(5), MaxValueValidator(5000)],
        help_text="Blank = the material's.",
    )
    # View prefs (default zoom/pan, overlay mode, grid on/off) - free schema,
    # same trick as TopologyView.state, so it evolves without migrations.
    state = models.JSONField(default=dict, blank=True)
    description = models.TextField(blank=True, default="")
    # The floor plan this is a floor of. RESTRICT: a stack goes only with its
    # floors (the stack endpoint deletes them first; a location or tenant
    # delete takes both). Null only for a plan outside any stack.
    stack = models.ForeignKey(
        FloorPlanStack, on_delete=models.RESTRICT, null=True, blank=True,
        related_name="floors",
    )
    # Sort key inside the stack, lowest first (negative for basements is fine).
    floor_order = models.SmallIntegerField(default=0, db_default=0)
    # Height of the floor (its finished floor level) above the site's
    # reference level. Null on a floor of an aligned stack: computed from the
    # floors below (api/floor_stacks.stack_elevations).
    elevation_mm = models.IntegerField(null=True, blank=True)
    # The slab under this floor: a storey is the floor below's ceiling plus
    # this floor's slab.
    slab_mm = models.PositiveSmallIntegerField(
        default=300, db_default=300, validators=[MaxValueValidator(5000)],
    )
    # On an aligned stack: this floor's offset against the stack's frame, in
    # its own cells (dx, dy) and degrees (rotation about the grid's centre).
    align_dx = models.FloatField(default=0, db_default=0)
    align_dy = models.FloatField(default=0, db_default=0)
    align_rot = models.FloatField(default=0, db_default=0)
    # "grid": tiles on whole cells at quarter turns, never stacked (the plan
    # as it always was). "free": any position, size and angle, objects may
    # overlap. Back to grid only through snap-all.
    LAYOUT_MODES = [("grid", "Grid"), ("free", "Free")]
    layout_mode = models.CharField(
        max_length=8, choices=LAYOUT_MODES, default="grid", db_default="grid"
    )
    # Snapshots (api/floor_plan_snapshots.py). "plan": a canvas holding its
    # own objects. "view": a live view of ``crop`` of ``source`` - it holds
    # nothing; its contents are the source's objects inside the crop, and an
    # edit made through it is an edit of those. A copy is a "plan" whose
    # ``source`` is provenance only. The API refuses to delete a plan that
    # views still show; SET_NULL covers the cascades that bypass it.
    KINDS = [("plan", "Plan"), ("view", "View")]
    kind = models.CharField(max_length=8, choices=KINDS, default="plan", db_default="plan")
    source = models.ForeignKey(
        "self", on_delete=models.SET_NULL, null=True, blank=True,
        related_name="snapshots",
    )
    # {"x", "y", "w", "h"} in whole cells of the source.
    crop = models.JSONField(null=True, blank=True)
    snapshot_at = models.DateTimeField(null=True, blank=True)
    # A live view made from a room, location or area drawn on its source
    # follows it: its crop is the area's bounding box in whole cells plus
    # ``source_margin`` cells, worked out on every read. Deleting the area
    # freezes ``crop`` where it last was (floor_plan_snapshots).
    source_area = models.ForeignKey(
        "FloorPlanArea", on_delete=models.SET_NULL, null=True, blank=True,
        related_name="views",
    )
    source_margin = models.PositiveSmallIntegerField(default=0, db_default=0)
    # The geo anchor of a plan made from the Site map
    # (api/floor_plan_geo.py): the box of the map its grid spans,
    # [south, west, north, east] in degrees, linear in Web Mercator across
    # the grid; the metres one cell is there; the basemap and tile zoom of
    # the background rendered for it, and when that was captured (null: no
    # map background). Null ``geo_bbox``: a plan with no tie to the map.
    geo_bbox = models.JSONField(null=True, blank=True)
    geo_mpc = models.FloatField(null=True, blank=True)
    geo_zoom = models.PositiveSmallIntegerField(null=True, blank=True)
    geo_basemap = models.CharField(
        max_length=8, blank=True, default="", db_default="",
        choices=[("", "None"), ("map", "Map"), ("sat", "Satellite")],
    )
    geo_captured_at = models.DateTimeField(null=True, blank=True)
    # Two background layers, drawn in this order: the base map (a Site map
    # snapshot, shared by the levels of one building) and the floor's own
    # picture (``background_image``) or CAD drawing over it. ``map_shown``
    # null is the default: shown, except on a basement (a level below
    # ground of an aligned floor plan); True or False is set by hand.
    base_map = models.ForeignKey(
        FloorPlanMap, on_delete=models.SET_NULL, null=True, blank=True,
        related_name="floors",
    )
    map_opacity = models.PositiveSmallIntegerField(
        default=60, db_default=60, validators=[MaxValueValidator(100)],
        help_text="Percent.",
    )
    map_shown = models.BooleanField(null=True, blank=True)
    background_shown = models.BooleanField(default=True, db_default=True)

    class Meta:
        ordering = ["name"]
        constraints = [
            # A floor name is unique inside its floor plan, so two buildings
            # under one location can each have a "1".
            models.UniqueConstraint(
                fields=["stack", "name"],
                condition=models.Q(stack__isnull=False),
                name="uniq_floorplan_stack_name",
            ),
            models.UniqueConstraint(
                fields=["tenant", "location", "name"],
                condition=models.Q(stack__isnull=True),
                name="uniq_floorplan_unstacked_location_name",
            ),
            models.UniqueConstraint(
                fields=["tenant", "site", "name"],
                condition=models.Q(stack__isnull=True, location__isnull=True),
                name="uniq_floorplan_unstacked_site_name",
            ),
        ]

    def __str__(self) -> str:
        return self.name

    def save(self, *args, **kwargs):
        # The site follows the stack, else the location (callers that name
        # only a location keep working).
        if self.site_id is None:
            if self.stack_id is not None:
                self.site_id = self.stack.site_id
            elif self.location_id is not None:
                self.site_id = self.location.site_id
        # Every new plan is a floor of some floor plan: one created without a
        # stack (an import, an older script) gets a stack of its own, named
        # after it.
        if self._state.adding and self.stack_id is None and self.tenant_id \
                and self.site_id:
            self.stack = FloorPlanStack.objects.create(
                tenant_id=self.tenant_id, site_id=self.site_id,
                location_id=self.location_id,
                name=unique_stack_name(
                    self.tenant_id, self.location_id, self.name, site_id=self.site_id
                ),
            )
        super().save(*args, **kwargs)


def unique_stack_name(tenant_id, location_id, base: str, exclude=None, *,
                      site_id=None) -> str:
    """``base``, or ``base 2``, ``base 3``… - the first name no floor plan
    (stack) at that location has yet; with no location, no site-wide floor
    plan of ``site_id``."""
    maxlen = FloorPlanStack._meta.get_field("name").max_length
    base = (base or "Floor plan")[:maxlen]
    if location_id is not None:
        taken = FloorPlanStack.objects.filter(tenant_id=tenant_id, location_id=location_id)
    else:
        taken = FloorPlanStack.objects.filter(
            tenant_id=tenant_id, site_id=site_id, location__isnull=True
        )
    if exclude is not None:
        taken = taken.exclude(pk=exclude)
    names = set(taken.values_list("name", flat=True))
    name, n = base, 2
    while name in names:
        suffix = f" {n}"
        name = base[: maxlen - len(suffix)] + suffix
        n += 1
    return name


def _cad_upload_to(instance, filename: str) -> str:
    """Every file of a plan's drawing lives in ``floor-plans/cad/<plan id>/``,
    under a random name: the media view finds the plan from the folder, and a
    new upload never reuses a cached URL."""
    ext = os.path.splitext(filename)[1].lower()[:8]
    return f"floor-plans/cad/{instance.floor_plan_id}/{uuid.uuid4().hex}{ext}"


class FloorPlanDrawing(TimestampedModel):
    """A CAD drawing (DXF, or DWG through a converter) as a floor plan's
    background. One per plan. The upload is processed by an RQ job
    (``api/cad_render.py``) into a sanitised, layered SVG plus the drawing's
    units, extents and layers; ``placement`` holds how the plan shows it."""

    SOURCE_KINDS = [("dxf", "DXF"), ("dwg", "DWG")]
    STATUS_CHOICES = [("queued", "Queued"), ("ready", "Ready"), ("failed", "Failed")]
    SCALE_SOURCES = [
        ("units", "Drawing units"), ("calibration", "Calibration"),
        ("override", "Units override"), ("assumed", "Assumed"),
    ]
    # The units an operator may say the drawing is in, when the file's
    # $INSUNITS is wrong or missing: cad_engine's names and their scale.
    UNITS_OVERRIDES = {"mm": 1.0, "cm": 10.0, "m": 1000.0, "in": 25.4, "ft": 304.8}

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    tenant = models.ForeignKey(
        Tenant, on_delete=models.CASCADE, related_name="floor_plan_drawings"
    )
    floor_plan = models.OneToOneField(
        FloorPlan, on_delete=models.CASCADE, related_name="drawing"
    )
    source = models.FileField(upload_to=_cad_upload_to, max_length=255)
    source_name = models.CharField(max_length=255, blank=True, default="")
    source_kind = models.CharField(max_length=8, choices=SOURCE_KINDS)
    source_bytes = models.PositiveBigIntegerField(default=0)
    status = models.CharField(max_length=16, choices=STATUS_CHOICES, default="queued")
    error = models.TextField(blank=True, default="")
    # $INSUNITS as read ("mm", "in", ... or "unitless") and the scale it gives.
    units = models.CharField(max_length=16, blank=True, default="")
    units_mm_per_unit = models.FloatField(null=True, blank=True)
    # The units the operator says the drawing is in ("" = trust the file);
    # wins over the file's units, loses to a calibration.
    units_override = models.CharField(
        max_length=8, blank=True, default="", db_default="",
        choices=[(k, k) for k in UNITS_OVERRIDES],
    )
    # Two points in drawing units and the real distance between them; wins
    # over the units when set. {"a": [x, y], "b": [x, y], "distance_mm": n}.
    calibration = models.JSONField(null=True, blank=True)
    # {"min_x", "min_y", "max_x", "max_y"} in drawing units.
    extents = models.JSONField(null=True, blank=True)
    # [{"name", "color", "on", "frozen", "entity_count", "kinds"}]
    layers = models.JSONField(default=list, blank=True)
    rendered = models.FileField(upload_to=_cad_upload_to, max_length=255, blank=True)
    rendered_bytes = models.PositiveIntegerField(default=0)
    rendered_elements = models.PositiveIntegerField(default=0)
    # The simplification steps the render needed to fit the caps, in order.
    simplified = models.JSONField(default=list, blank=True)
    # What was left out: {"external": n, "infinite": n}.
    skipped = models.JSONField(default=dict, blank=True)
    # {"x_mm", "y_mm", "rotation", "opacity", "hidden_layers", "hide_text"}
    placement = models.JSONField(default=dict, blank=True)
    # Server renders with a set of layers left out, by key (the large-drawing
    # path): {key: {"status", "file", "bytes", "elements", "error", ...}}.
    variants = models.JSONField(default=dict, blank=True)
    # {"min_x", "min_y", "max_x", "max_y"} in drawing units: a snapshot's copy
    # renders only this part of the file (cad_engine --clip).
    clip = models.JSONField(null=True, blank=True)
    processed_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["floor_plan"]

    def __str__(self) -> str:
        return f"{self.floor_plan} drawing"

    @property
    def mm_per_unit(self) -> float:
        """The scale in effect: calibration, else the units override, else
        the file's units, else 1 (the drawing is assumed to be in
        millimetres until told otherwise)."""
        cal = self.calibration if isinstance(self.calibration, dict) else None
        if cal and cal.get("mm_per_unit"):
            return float(cal["mm_per_unit"])
        if self.units_override in self.UNITS_OVERRIDES:
            return self.UNITS_OVERRIDES[self.units_override]
        return float(self.units_mm_per_unit or 1.0)

    @property
    def scale_source(self) -> str:
        cal = self.calibration if isinstance(self.calibration, dict) else None
        if cal and cal.get("mm_per_unit"):
            return "calibration"
        if self.units_override in self.UNITS_OVERRIDES:
            return "override"
        return "units" if self.units_mm_per_unit else "assumed"


def DELETE_BARE_TILE_ELSE_SET_NULL(collector, field, sub_objs, using):
    """``on_delete`` for a floor-plan tile's link FKs (#573).

    A tile with no tile type and no role draws from its link alone, so it
    goes with the linked object (``floorplantile_type_or_link`` forbids a
    tile with neither). A typed tile stays on the plan with its link
    nulled. Part of the delete collector, so it holds on every path - a
    single or bulk delete, admin, a site or tenant cascade - and each
    removed tile is logged by the audit ``post_delete`` like any delete.
    """
    bare = sub_objs.filter(tile_type__isnull=True, role_type__isnull=True)
    typed = sub_objs.exclude(tile_type__isnull=True, role_type__isnull=True)
    models.CASCADE(collector, field, bare, using)
    models.SET_NULL(collector, field, typed, using)


class FloorPlanTile(TimestampedModel):
    """One tile placed on a floor plan's grid.

    No ``NumIdMixin``: tiles carry no tenant FK (they scope through their
    plan), so a per-tenant numid could never be assigned - and canvas cells
    aren't objects an operator refers to by number anyway.

    Its *type* (colour + icon) is exactly one of: a user-created
    FloorTileType, or a DeviceRole (roles double as tile types, reusing
    their colour). Its *behaviour* comes from its optional link - a tile
    linked to a rack gets the rack overlays whatever its type is called."""

    STATUS_CHOICES = [
        ("active", "Active"),
        ("planned", "Planned"),
        ("reserved", "Reserved"),
        ("decommissioning", "Decommissioning"),
    ]
    # link_kind → FK field name; exactly the reference-kind approach the
    # topology map + CableSerializer use.
    LINK_FIELDS = {
        "rack": "rack",
        "cabinet": "cabinet",
        "device": "device",
        "powerpanel": "power_panel",
        "powerfeed": "power_feed",
        "coolingsource": "cooling_source",
        "floorplan": "linked_floor_plan",
    }

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    floor_plan = models.ForeignKey(
        FloorPlan, on_delete=models.CASCADE, related_name="tiles"
    )
    # Cell units. Whole cells on a grid plan; any value on a free one.
    x = models.FloatField(validators=[MinValueValidator(0)])
    y = models.FloatField(validators=[MinValueValidator(0)])
    width = models.FloatField(
        default=1, validators=[MinValueValidator(0.01), MaxValueValidator(512)]
    )
    height = models.FloatField(
        default=1, validators=[MinValueValidator(0.01), MaxValueValidator(512)]
    )
    tile_type = models.ForeignKey(
        FloorTileType,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="tiles",
    )
    role_type = models.ForeignKey(
        DeviceRole,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="floor_tiles",
    )
    # Degrees. Quarter turns on a grid plan; any whole degree on a free one.
    orientation = models.PositiveSmallIntegerField(
        default=0, validators=[MaxValueValidator(359)]
    )
    label = models.CharField(max_length=64, blank=True, default="")
    color = models.CharField(max_length=7, blank=True, default="")
    status = models.CharField(
        max_length=16, choices=STATUS_CHOICES, blank=True, default=""
    )
    link_kind = models.CharField(max_length=16, blank=True, default="")
    rack = models.ForeignKey(
        Rack,
        on_delete=DELETE_BARE_TILE_ELSE_SET_NULL,
        null=True,
        blank=True,
        related_name="floor_tiles",
    )
    cabinet = models.ForeignKey(
        "Cabinet",
        on_delete=DELETE_BARE_TILE_ELSE_SET_NULL,
        null=True,
        blank=True,
        related_name="floor_tiles",
    )
    device = models.ForeignKey(
        Device,
        on_delete=DELETE_BARE_TILE_ELSE_SET_NULL,
        null=True,
        blank=True,
        related_name="floor_tiles",
    )
    power_panel = models.ForeignKey(
        PowerPanel,
        on_delete=DELETE_BARE_TILE_ELSE_SET_NULL,
        null=True,
        blank=True,
        related_name="floor_tiles",
    )
    power_feed = models.ForeignKey(
        PowerFeed,
        on_delete=DELETE_BARE_TILE_ELSE_SET_NULL,
        null=True,
        blank=True,
        related_name="floor_tiles",
    )
    cooling_source = models.ForeignKey(
        CoolingSource,
        on_delete=DELETE_BARE_TILE_ELSE_SET_NULL,
        null=True,
        blank=True,
        related_name="floor_tiles",
    )
    linked_floor_plan = models.ForeignKey(
        FloorPlan,
        on_delete=DELETE_BARE_TILE_ELSE_SET_NULL,
        null=True,
        blank=True,
        related_name="linked_from_tiles",
        help_text="Nested plan: clicking this tile navigates into it.",
    )
    # Camera field-of-view cone; any tile may carry these.
    FOV_ANCHOR_CHOICES = [
        ("", "Center"),
        ("tl", "Top left"),
        ("tr", "Top right"),
        ("bl", "Bottom left"),
        ("br", "Bottom right"),
    ]
    fov_deg = models.PositiveSmallIntegerField(null=True, blank=True)
    fov_distance = models.PositiveSmallIntegerField(null=True, blank=True)
    fov_direction = models.PositiveSmallIntegerField(null=True, blank=True)
    fov_anchor = models.CharField(
        max_length=2,
        blank=True,
        default="",
        choices=FOV_ANCHOR_CHOICES,
        help_text="Where on the tile the cone emits from ('' = center).",
    )
    fov_ptz = models.BooleanField(
        default=False,
        help_text="Pan-tilt-zoom: coverage renders as a full 360° ring "
                  "(radius = reach) instead of a fixed cone.",
    )
    DISPLAY_CHOICES = [("icon", "Icon"), ("photo", "Photo")]
    # How a device or rack tile draws: its coloured box, or its photo (the
    # object's first image, else its device type's front image). A tile
    # without a photo draws as an icon whatever this says.
    display = models.CharField(
        max_length=8, choices=DISPLAY_CHOICES, default="icon", db_default="icon"
    )
    # Stacking order on a free plan, where tiles may overlap.
    z = models.SmallIntegerField(default=0, db_default=0)
    # A riser: where cables leave this floor for another (a shaft, a sleeve
    # through the slab). It pairs with one riser tile on another floor of
    # the site - ``riser_to`` on either side names the other - and a cable
    # with an end on each floor is routed to it on both (api/cable_routing).
    riser = models.BooleanField(default=False, db_default=False)
    riser_to = models.ForeignKey(
        "self", on_delete=models.SET_NULL, null=True, blank=True,
        related_name="riser_from",
    )
    # The vertical run between the two floors. Blank: from the floors'
    # elevations, else their ceiling heights (cable_routing.riser_vertical_mm).
    riser_height_mm = models.PositiveIntegerField(
        null=True, blank=True, validators=[MaxValueValidator(200000)],
    )
    # Where a device hangs (api/mounting.py): on the floor, on a wall at
    # ``mount_height_mm``, or under the ceiling or a tray, on a pole of
    # ``mount_drop_mm`` (blank or 0: directly against it). The drop is
    # stored, not a height, so the device follows its ceiling or tray. The
    # place along the tray is the point of it nearest the tile's centre.
    MOUNT_CHOICES = [
        ("floor", "Floor"), ("wall", "Wall"), ("ceiling", "Ceiling"), ("tray", "Tray"),
    ]
    # Left and right are as seen along the tray's points, first to last.
    MOUNT_SIDE_CHOICES = [("under", "Under"), ("left", "Left side"), ("right", "Right side")]
    mount = models.CharField(
        max_length=8, choices=MOUNT_CHOICES, default="floor", db_default="floor"
    )
    mount_height_mm = models.PositiveIntegerField(
        null=True, blank=True, validators=[MaxValueValidator(20000)],
        help_text="On a wall: millimetres above the finished floor. Blank: 2400.",
    )
    mount_drop_mm = models.PositiveIntegerField(
        null=True, blank=True, validators=[MaxValueValidator(20000)],
        help_text="Under a ceiling or a tray: the length of the pole in millimetres. "
                  "Blank or 0: directly against it.",
    )
    # A deleted tray turns its devices into ceiling-mounted ones at the
    # height they had (mounting.release_tray).
    mount_tray = models.ForeignKey(
        "FloorPlanTray", on_delete=models.SET_NULL, null=True, blank=True,
        related_name="mounted_tiles",
    )
    mount_side = models.CharField(
        max_length=8, choices=MOUNT_SIDE_CHOICES, default="under", db_default="under"
    )
    # The whole device turned at its mounting - not a lens in its housing.
    mount_tilt = models.PositiveSmallIntegerField(
        default=0, db_default=0, validators=[MaxValueValidator(90)],
        help_text="Degrees the whole device is turned down at its mounting. "
                  "0: as mounted.",
    )
    # The joints of a camera's 3D model (api.cameras).
    aim_pan = models.FloatField(
        null=True, blank=True,
        help_text="Degrees a camera is turned in its housing. Blank: as the model rests.",
    )
    aim_tilt = models.FloatField(
        null=True, blank=True,
        help_text="Degrees a camera is tilted in its housing. Blank: as the model rests.",
    )
    aim_roll = models.FloatField(
        null=True, blank=True,
        help_text="Degrees a camera's picture is rotated. Blank: as the model rests.",
    )

    class Meta:
        ordering = ["y", "x"]
        indexes = [models.Index(fields=["floor_plan"])]
        constraints = [
            models.CheckConstraint(
                name="floorplantile_type_or_link",
                # Exactly one of tile_type / role_type - or neither on a tile
                # linked to an object, which draws from that object.
                check=(
                    models.Q(tile_type__isnull=False, role_type__isnull=True)
                    | models.Q(tile_type__isnull=True, role_type__isnull=False)
                    | models.Q(
                        models.Q(tile_type__isnull=True, role_type__isnull=True),
                        models.Q(rack__isnull=False)
                        | models.Q(cabinet__isnull=False)
                        | models.Q(device__isnull=False)
                        | models.Q(power_panel__isnull=False)
                        | models.Q(power_feed__isnull=False)
                        | models.Q(cooling_source__isnull=False)
                        | models.Q(linked_floor_plan__isnull=False),
                    )
                ),
            ),
            models.CheckConstraint(
                name="floorplantile_at_most_one_link",
                # At most one link FK set: all null, or one Q arm per field
                # requiring that field non-null and every other field null.
                check=models.Q(
                    models.Q(
                        **{
                            f"{f}__isnull": True
                            for f in [
                                "rack",
                                "cabinet",
                                "device",
                                "power_panel",
                                "power_feed",
                                "cooling_source",
                                "linked_floor_plan",
                            ]
                        }
                    ),
                    *[
                        models.Q(
                            **{
                                f"{set_field}__isnull": False,
                                **{
                                    f"{other}__isnull": True
                                    for other in [
                                        "rack",
                                        "cabinet",
                                        "device",
                                        "power_panel",
                                        "power_feed",
                                        "cooling_source",
                                        "linked_floor_plan",
                                    ]
                                    if other != set_field
                                },
                            }
                        )
                        for set_field in [
                            "rack",
                            "cabinet",
                            "device",
                            "power_panel",
                            "power_feed",
                            "cooling_source",
                            "linked_floor_plan",
                        ]
                    ],
                    _connector=models.Q.OR,
                ),
            ),
        ]

    @property
    def linked_object(self):
        for field in self.LINK_FIELDS.values():
            obj = getattr(self, field)
            if obj is not None:
                return obj
        return None

    def __str__(self) -> str:
        return self.label or f"tile @ ({self.x},{self.y})"


class SiteMarker(TimestampedModel):
    """A free-standing marker on the geographic Site map - the world-map
    analog of an unlinked floor-plan tile. Its type is exactly one of a
    user-created FloorTileType or a DeviceRole (reusing their color/icon),
    so the marker vocabulary stays tenant data (zero pre-filled). Camera-ish
    types (``has_fov``) get a geographic coverage cone."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    tenant = models.ForeignKey(
        Tenant, on_delete=models.CASCADE, related_name="site_markers"
    )
    latitude = models.DecimalField(max_digits=9, decimal_places=6)
    longitude = models.DecimalField(max_digits=9, decimal_places=6)
    tile_type = models.ForeignKey(
        FloorTileType,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="site_markers",
    )
    role_type = models.ForeignKey(
        DeviceRole,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="site_markers",
    )
    # Optional link to a real device - a free marker can stand in for a
    # camera/AP that isn't itself placed, and the popover then offers a
    # jump-off to it.
    device = models.ForeignKey(
        "Device",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="site_markers",
    )
    label = models.CharField(max_length=64, blank=True, default="")
    description = models.CharField(max_length=255, blank=True, default="")
    # Same geographic cone as Device (meters).
    fov_direction = models.PositiveSmallIntegerField(null=True, blank=True)
    fov_deg = models.PositiveSmallIntegerField(null=True, blank=True)
    fov_distance_m = models.PositiveIntegerField(null=True, blank=True)
    fov_ptz = models.BooleanField(default=False)

    class Meta:
        ordering = ["label"]
        constraints = [
            models.CheckConstraint(
                name="sitemarker_exactly_one_type",
                check=(
                    models.Q(tile_type__isnull=False, role_type__isnull=True)
                    | models.Q(tile_type__isnull=True, role_type__isnull=False)
                ),
            ),
        ]

    @property
    def type_obj(self):
        return self.tile_type or self.role_type

    def __str__(self) -> str:
        return self.label or f"marker @ ({self.latitude},{self.longitude})"


TRAY_LEVELS = [
    ("overhead", "Overhead"),
    ("underfloor", "Underfloor"),
    ("floor", "Floor level"),
]


class TrayType(NumIdMixin, TimestampedModel, CustomFieldsMixin, TaggableMixin):
    """A cable tray as it is bought and set up again and again: its kind,
    level, size and lanes. A tray of the type gets a copy of them
    (``api/tray_types.py``); changing the type changes no tray by itself."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    tenant = models.ForeignKey(
        Tenant, on_delete=models.CASCADE, related_name="tray_types"
    )
    name = models.CharField(max_length=255)
    kind = models.CharField(max_length=32, blank=True, default="")
    color = models.CharField(
        max_length=7, blank=True, default="", validators=[validate_hex_color],
    )
    level = models.CharField(max_length=16, choices=TRAY_LEVELS, default="overhead")
    width_mm = models.PositiveSmallIntegerField(
        "width (mm)", null=True, blank=True,
        validators=[MinValueValidator(20), MaxValueValidator(3000)],
        help_text="Between its sides, in millimetres. Blank: not known.",
    )
    side_height_mm = models.PositiveSmallIntegerField(
        "side height (mm)", null=True, blank=True,
        validators=[MinValueValidator(10), MaxValueValidator(1000)],
        help_text="How high its sides are, in millimetres. Blank: not known.",
    )
    capacity = models.PositiveIntegerField(
        null=True, blank=True,
        help_text="How many cables it holds. Blank: no limit is known.",
    )
    # As ``TrayLaneSet.lanes``, without bundles. Empty: it says nothing
    # about lanes, and a tray that gets the type keeps those it has.
    lanes = models.JSONField(default=list, blank=True)
    is_default = models.BooleanField(
        "default", default=False,
        help_text="New trays get this type: at its site, or without one at every "
        "site that has no default of its own.",
    )
    description = models.TextField(blank=True, default="")
    # Local or global under enhanced site separation, as on ModuleType.
    owning_site = models.ForeignKey(
        "Site", on_delete=models.SET_NULL, null=True, blank=True,
        related_name="+",
        help_text="Set = local to that site (enhanced site separation); "
        "empty = global to the tenant.",
    )

    class Meta:
        unique_together = ("tenant", "name")
        ordering = ["name"]
        constraints = [
            models.UniqueConstraint(
                fields=["tenant", "owning_site"], condition=models.Q(is_default=True),
                nulls_distinct=False, name="traytype_one_default",
            ),
        ]

    def __str__(self) -> str:
        return self.name

    def save(self, *args, **kwargs):
        """The default takes the place of the one before it."""
        with transaction.atomic():
            if self.is_default:
                for other in TrayType.objects.filter(
                    tenant_id=self.tenant_id, owning_site_id=self.owning_site_id, is_default=True,
                ).exclude(pk=self.pk):
                    other.is_default = False
                    other.save(update_fields=["is_default", "updated_at"])
            super().save(*args, **kwargs)


class FloorPlanTray(TimestampedModel):
    """A cable tray / conduit run drawn on a floor plan: a named polyline of
    grid points that physical cables are assigned to follow. This is the
    buildable wiring layer - the thing you print and hand to contractors.

    Cables are assigned manually or by the auto-router (``api/pathfinding.py``
    via ``POST /api/cables/{id}/auto-route/``), which picks the best path
    along the tray graph and estimates the physical length."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    floor_plan = models.ForeignKey(
        FloorPlan, on_delete=models.CASCADE, related_name="trays"
    )
    name = models.CharField(max_length=64)
    # Free text on purpose (zero-pre-filled-data): "tray", "conduit",
    # "ladder", "underfloor"… whatever the shop calls it.
    kind = models.CharField(max_length=32, blank=True, default="")
    color = models.CharField(max_length=7, blank=True, default="")
    # Vertical placement - where the run physically lives. Drives the 3D
    # render height and the vertical-drop term in route-length estimation.
    LEVEL_CHOICES = TRAY_LEVELS
    level = models.CharField(
        max_length=16, choices=LEVEL_CHOICES, default="overhead"
    )
    elevation_mm = models.IntegerField(
        null=True, blank=True,
        validators=[MinValueValidator(-2000), MaxValueValidator(20000)],
        help_text="Height above finished floor in millimetres (negative = "
        "below the raised floor). Blank derives from the level: overhead → "
        "ceiling − 300, underfloor → the plenum of the raised-floor area "
        "beneath the run (default 300), floor → 0.",
    )
    # [[x, y], …] in cell-corner coordinates (integers along grid lines).
    points = models.JSONField(default=list)
    description = models.TextField(blank=True, default="")
    cables = models.ManyToManyField(
        Cable, blank=True, related_name="trays",
        help_text="The physical cables routed through this tray.",
    )
    capacity = models.PositiveIntegerField(
        null=True, blank=True,
        help_text="How many cables the run holds. Blank: no limit is known.",
    )
    width_mm = models.PositiveSmallIntegerField(
        "width (mm)", null=True, blank=True,
        validators=[MinValueValidator(20), MaxValueValidator(3000)],
        help_text="Between its sides, in millimetres. Blank: not known, drawn as 200.",
    )
    side_height_mm = models.PositiveSmallIntegerField(
        "side height (mm)", null=True, blank=True,
        validators=[MinValueValidator(10), MaxValueValidator(1000)],
        help_text="How high its sides are, in millimetres. Blank: not known, drawn as 80.",
    )
    # The lanes across it (api/tray_lanes.py). They belong to the whole run of
    # joined trays; ``lanes`` lists the ones this tray has, with their width
    # here, where that is not simply all of them: [{"id", "width_mm"}, ...].
    lane_set = models.ForeignKey(
        "TrayLaneSet", on_delete=models.SET_NULL, null=True, blank=True,
        related_name="trays",
    )
    lanes = models.JSONField(
        default=list, blank=True, db_default=models.Value([], models.JSONField()),
    )
    # Drawn against the way its run is followed: left and right are the
    # other way round (api/tray_runs.py). Set when it gets its lanes.
    lanes_reversed = models.BooleanField(default=False, db_default=False)
    tray_type = models.ForeignKey(
        "TrayType", on_delete=models.SET_NULL, null=True, blank=True,
        related_name="trays",
        help_text="The type it got its kind, color, level, size, capacity and lanes from.",
    )
    # What the type gave when it was last used on the tray, so that a change
    # made on the tray since can be told (api/tray_types.py).
    type_values = models.JSONField(null=True, blank=True, editable=False)

    class Meta:
        ordering = ["name"]
        indexes = [models.Index(fields=["floor_plan"])]

    def __str__(self) -> str:
        return self.name


class TrayLaneSet(TimestampedModel):
    """The lanes of a run of cable trays, from left to right, and the cables
    somebody put in one by hand. One set serves every tray of the run
    (``FloorPlanTray.lane_set``), so a cable keeps its lane along all of it.
    ``api/tray_lanes.py`` reads and writes both lists; their shapes are at
    the top of ``api/tray_lay.py``."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    tenant = models.ForeignKey(
        Tenant, on_delete=models.CASCADE, related_name="tray_lane_sets"
    )
    site = models.ForeignKey(
        Site, on_delete=models.CASCADE, null=True, blank=True,
        related_name="tray_lane_sets",
    )
    name = models.CharField(max_length=128)
    lanes = models.JSONField(default=list, blank=True)
    # [{"cable", "tray" (null: the whole run), "lane" (null: by itself),
    #   "bundle"}, ...]
    placed = models.JSONField(default=list, blank=True)

    class Meta:
        ordering = [natural("name"), "created_at"]
        indexes = [models.Index(fields=["tenant", "site"])]

    def __str__(self) -> str:
        return self.name


class FloorPlanRaisedFloorArea(TimestampedModel):
    """A raised-floor region of a plan standing on pedestals with a cable
    plenum underneath: a rectangle of grid cells, or - when ``points`` is
    set - a polygon in cell units (a hall turned on the plan, an L-shaped
    pad). Rooms are rarely uniformly raised - the DC pad is, the adjoining
    corridor isn't - so the raised floor is per-area. A polygon's
    ``x``/``y``/``width``/``height`` are the whole cells it covers, kept for
    readers that only need a box.

    The plenum depth drives two things: how deep underfloor trays/cables sit
    (in the 3D room and in route-length estimation's vertical-drop term), and
    the plenum volume the 3D view draws below the finished floor. Areas may
    not overlap, so the plenum under any point is unambiguous."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    floor_plan = models.ForeignKey(
        FloorPlan, on_delete=models.CASCADE, related_name="raised_floor_areas"
    )
    x = models.PositiveSmallIntegerField()
    y = models.PositiveSmallIntegerField()
    width = models.PositiveSmallIntegerField(
        validators=[MinValueValidator(1)]
    )
    height = models.PositiveSmallIntegerField(
        validators=[MinValueValidator(1)]
    )
    plenum_mm = models.PositiveSmallIntegerField(
        default=300,
        validators=[MinValueValidator(50), MaxValueValidator(2000)],
        help_text="Void depth under the finished floor - how far below 0 the "
        "structural slab sits here.",
    )
    # [[x, y], ...] in cell units, rounded to 0.001 cell; empty = the
    # rectangle above.
    points = models.JSONField(default=list, blank=True, db_default=[])
    label = models.CharField(max_length=64, blank=True, default="")
    color = models.CharField(max_length=7, blank=True, default="")

    class Meta:
        ordering = ["y", "x"]
        indexes = [models.Index(fields=["floor_plan"])]

    def __str__(self) -> str:
        return self.label or f"raised floor @ ({self.x},{self.y})"


class FloorPlanWall(TimestampedModel):
    """A wall drawn on a floor plan: a polyline in cell units. Drawn by hand
    its points sit on the half-cell lattice trays use, so a wall can run
    along the boundary BETWEEN two tiles or down the centreline OF a tile;
    a wall made from an area's outline follows that outline exactly (any
    point within the grid, to 0.001 cell). ``source_area`` is the area it
    was made from while the two stay linked: the area carries its walls
    when it moves, and the editor offers to rebuild them when it is
    reshaped. ``openings`` are door/passage spans along the
    polyline's segments; v1 doors are pure geometry (no per-door metadata),
    so they live as JSON on the wall - one PATCH keeps wall + doors atomic,
    exactly how a tray keeps its whole geometry in ``points``.

    v1 walls are documentation geometry: they render in 2D and 3D but do NOT
    constrain cable auto-routing, which follows the tray graph."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    floor_plan = models.ForeignKey(
        FloorPlan, on_delete=models.CASCADE, related_name="walls"
    )
    label = models.CharField(max_length=64, blank=True, default="")
    # [[x, y], …] in cell units, rounded to 0.001 cell.
    points = models.JSONField(default=list)
    source_area = models.ForeignKey(
        "FloorPlanArea", on_delete=models.SET_NULL, null=True, blank=True,
        related_name="linked_walls",
        help_text="The area this wall was made from, while linked to it.",
    )
    height_mm = models.PositiveSmallIntegerField(
        null=True, blank=True,
        validators=[MinValueValidator(200), MaxValueValidator(20000)],
        help_text="Blank = full height (the plan's ceiling).",
    )
    thickness_mm = models.PositiveSmallIntegerField(
        null=True, blank=True,
        validators=[MinValueValidator(20), MaxValueValidator(2000)],
        help_text="Blank = the material's, else 100 mm.",
    )
    material = models.ForeignKey(
        BuildingMaterial, on_delete=models.SET_NULL, null=True, blank=True,
        related_name="walls", help_text="Blank = the plan's wall material.",
    )
    color = models.CharField(max_length=7, blank=True, default="")
    # [{"seg": int, "from": float, "to": float, "height_mm": int|null,
    #   "hinge"?: "start"|"end", "side"?: "left"|"right"}, …] - spans along
    # segment ``seg`` measured in cell units from its start vertex; null
    # height renders a standard 2100 mm door. ``hinge`` and ``side`` give a
    # door its leaf and swing; without them it is a plain opening.
    openings = models.JSONField(default=list, blank=True)
    # An outer wall of the building: what "Copy outer walls" takes to a new
    # level and what outlines the slab in the 3D building.
    exterior = models.BooleanField(default=False, db_default=False)

    class Meta:
        ordering = ["label"]
        indexes = [models.Index(fields=["floor_plan"])]

    def __str__(self) -> str:
        return self.label or f"wall ({len(self.points or [])} pts)"


class AreaType(NumIdMixin, TimestampedModel):
    """What a plain floor-plan area is ("Parking", "Fence", "Road",
    "Gate"…): an editable tenant catalog with a colour, a fill pattern and
    an icon. Nothing is seeded; behaviour never keys off a type, it only
    names and draws the areas. A type applies to areas linked to neither a
    room nor a location - those wear their room's or location's colour."""

    PATTERNS = [
        ("solid", "Solid"),
        ("hatched", "Hatched"),
        ("crosshatched", "Cross-hatched"),
        ("dotted", "Dotted"),
    ]

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    tenant = models.ForeignKey(
        Tenant, on_delete=models.CASCADE, related_name="area_types"
    )
    name = models.CharField(max_length=64)
    slug = models.SlugField(max_length=64)
    color = models.CharField(max_length=7, blank=True, default="")
    pattern = models.CharField(max_length=16, choices=PATTERNS, default="solid")
    icon = models.CharField(
        max_length=48,
        blank=True,
        default="",
        help_text="Lucide icon name (e.g. car, fence, trees).",
    )
    description = models.TextField(blank=True, default="")

    class Meta:
        ordering = ["name"]
        constraints = [
            models.UniqueConstraint(
                fields=["tenant", "slug"], name="uniq_areatype_tenant_slug"
            )
        ]

    def __str__(self) -> str:
        return self.name


class FloorPlanArea(TimestampedModel):
    """A room, a location or a plain area drawn on one floor: a rectangle
    (turned about its centre) or a polygon, in cell units. Its colour is the
    linked room's or location's, else its own, else its area type's (plain
    areas only). Drawn under the tiles, over the background and zone tiles;
    areas may overlap (a cage in a hall)."""

    SHAPES = [("rect", "Rectangle"), ("polygon", "Polygon")]
    BORDERS = [("solid", "Solid"), ("dashed", "Dashed"), ("none", "None")]

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    floor_plan = models.ForeignKey(
        FloorPlan, on_delete=models.CASCADE, related_name="areas"
    )
    shape = models.CharField(max_length=8, choices=SHAPES, default="rect")
    # The rectangle's box (top-left, unturned); a polygon's bounding box.
    x = models.FloatField(default=0)
    y = models.FloatField(default=0)
    width = models.FloatField(default=1)
    height = models.FloatField(default=1)
    rotation = models.FloatField(
        default=0, help_text="Degrees about the centre (rectangles only)."
    )
    # [[x, y], ...] in cell units (polygons only).
    points = models.JSONField(default=list, blank=True)
    room = models.ForeignKey(
        Room, on_delete=models.SET_NULL, null=True, blank=True,
        related_name="floor_plan_areas",
    )
    location = models.ForeignKey(
        Location, on_delete=models.SET_NULL, null=True, blank=True,
        related_name="floor_plan_areas",
    )
    label = models.CharField(
        max_length=64, blank=True, default="",
        help_text="Shown in place of the linked room's or location's name.",
    )
    # What a plain area is (parking, fence…); never set while a room or a
    # location is linked - those wear the linked object's colour.
    area_type = models.ForeignKey(
        AreaType, on_delete=models.SET_NULL, null=True, blank=True,
        related_name="areas",
    )
    color = models.CharField(max_length=7, blank=True, default="")
    fill_opacity = models.PositiveSmallIntegerField(
        default=15, validators=[MaxValueValidator(100)], help_text="Percent."
    )
    border = models.CharField(max_length=8, choices=BORDERS, default="solid")
    show_name = models.BooleanField(default=True)
    # How the name is drawn, over the plan's default (state.area_names):
    # {"position", "size", "color", "plate"}, each optional - a key left
    # out inherits. Validated by the serializer (api.serializers.area_name_style).
    name_style = models.JSONField(default=dict, blank=True, db_default={})
    z = models.SmallIntegerField(default=0, help_text="Draw order among areas.")
    locked = models.BooleanField(default=False)
    # The floor plan a click on the area opens in View (any floor, snapshot
    # or live view the writer may view); a reader who may not view it reads
    # null and ``opens_hidden``.
    opens = models.ForeignKey(
        FloorPlan, on_delete=models.SET_NULL, null=True, blank=True,
        related_name="opened_by_areas",
    )

    class Meta:
        ordering = ["z", "created_at"]
        indexes = [models.Index(fields=["floor_plan"])]
        constraints = [
            models.CheckConstraint(
                name="floorplanarea_room_or_location",
                check=models.Q(room__isnull=True) | models.Q(location__isnull=True),
            ),
        ]

    def __str__(self) -> str:
        return self.label or (str(self.room) if self.room_id else "") or (
            str(self.location) if self.location_id else ""
        ) or (self.area_type.name if self.area_type_id else "") or "Area"


class FloorPlanLabel(TimestampedModel):
    """Free text on a floor ("North side", "Loading dock"). Its size is the
    text height on the floor in millimetres, so it scales with the plan."""

    WEIGHTS = [("normal", "Normal"), ("bold", "Bold")]
    ALIGNS = [("left", "Left"), ("center", "Center"), ("right", "Right")]
    # Palette tokens the client maps to theme colours; blank = the ink.
    COLORS = [
        ("", "Default"), ("muted", "Muted"), ("red", "Red"), ("amber", "Amber"),
        ("green", "Green"), ("blue", "Blue"), ("violet", "Violet"),
    ]

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    floor_plan = models.ForeignKey(
        FloorPlan, on_delete=models.CASCADE, related_name="labels"
    )
    text = models.TextField()
    x = models.FloatField(default=0)
    y = models.FloatField(default=0)
    # Null = sized to the text.
    width = models.FloatField(null=True, blank=True)
    height = models.FloatField(null=True, blank=True)
    rotation = models.FloatField(default=0)
    font_mm = models.PositiveSmallIntegerField(
        default=300, validators=[MinValueValidator(20), MaxValueValidator(5000)],
        help_text="Text height on the floor, in millimetres.",
    )
    weight = models.CharField(max_length=8, choices=WEIGHTS, default="normal")
    align = models.CharField(max_length=8, choices=ALIGNS, default="left")
    color = models.CharField(max_length=16, choices=COLORS, blank=True, default="")
    plate = models.BooleanField(default=False)
    # The plate's fill, from the same palette; blank = the theme's
    # background. The text reads over it unless its own colour is set.
    plate_color = models.CharField(
        max_length=16, choices=COLORS, blank=True, default="", db_default=""
    )
    z = models.SmallIntegerField(default=0)
    locked = models.BooleanField(default=False)
    # The floor plan a click on the label opens in View (see FloorPlanArea).
    opens = models.ForeignKey(
        FloorPlan, on_delete=models.SET_NULL, null=True, blank=True,
        related_name="opened_by_labels",
    )
    # A back label: the id of the area or label (on another plan) whose
    # Back button made it. It opens that shape's plan; turning the button
    # off deletes it. Copies and clones drop it.
    pair_id = models.UUIDField(null=True, blank=True, db_index=True)
    # Shown only in this live view of the plan: a back label made for a
    # view lives on the view's source inside its crop, but is the view's
    # own button, so neither the source nor its other views draw it.
    shown_in = models.ForeignKey(
        FloorPlan, on_delete=models.CASCADE, null=True, blank=True,
        related_name="view_only_labels",
    )

    class Meta:
        ordering = ["z", "created_at"]
        indexes = [models.Index(fields=["floor_plan"])]

    def __str__(self) -> str:
        return (self.text or "").splitlines()[0][:64] if self.text else "Label"


class FloorPlanCablePath(TimestampedModel):
    """Where one cable runs on one floor plan: its stored, documented route.

    One row per cable per plan. ``legs`` holds the geometry in the plan's
    cell units, one leg per far tile (a breakout cable has several)::

        [{"from": {"end": "A", "tile": id, "device": id, "at": [x, y]},
          "to":   {"end": "B", "tile": id, "device": id, "at": [x, y]},
          "points": [[x, y], ...],                  # the centreline
          "trays": [{"id": id, "entry": [x, y], "exit": [x, y],
                     "elevation_mm": 2700}, ...],   # in travel order
          "waypoints": [[x, y], ...]}]              # free points, untrayed

    ``from``/``to`` record the tile each end was routed from and its centre
    then: a tile moved since, or a device now in another rack, makes the
    path out of date. ``stale`` is also set when a tray it rides changes.
    The length breakdown is in millimetres; ``length_mm`` is the total the
    tenant's length rules give (slack, service loops, round-up step).

    Scoped through its plan: ``tenant`` is the plan's (and the cable's).
    Tray membership (``FloorPlanTray.cables``) stays the record of what is
    in a tray; ``api/cable_routing.py`` keeps the two in step."""

    KIND_CHOICES = [
        ("trays", "Through trays"),
        ("manual", "Manual"),
        ("direct", "Direct"),
    ]

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    tenant = models.ForeignKey(Tenant, on_delete=models.CASCADE, related_name="+")
    floor_plan = models.ForeignKey(
        FloorPlan, on_delete=models.CASCADE, related_name="cable_paths"
    )
    cable = models.ForeignKey(
        Cable, on_delete=models.CASCADE, related_name="floor_plan_paths"
    )
    kind = models.CharField(max_length=16, choices=KIND_CHOICES, default="trays")
    legs = models.JSONField(default=list, blank=True)
    # Tray ids in the order the cable travels them, every leg together.
    tray_order = models.JSONField(default=list, blank=True)
    # The tiles the ends were routed from - what a tile's move or removal
    # looks its paths up by.
    tile_ids = models.JSONField(default=list, blank=True)
    run_mm = models.PositiveIntegerField(default=0)
    drop_a_mm = models.PositiveIntegerField(default=0)
    drop_b_mm = models.PositiveIntegerField(default=0)
    # Level changes between trays, and the service loops.
    extra_mm = models.PositiveIntegerField(default=0)
    slack_mm = models.PositiveIntegerField(default=0)
    length_mm = models.PositiveIntegerField(default=0)
    computed_at = models.DateTimeField(null=True, blank=True)
    stale = models.BooleanField(default=False, db_default=False)
    # A cable between floors: this floor's part runs from its end here to
    # ``riser`` (a riser tile of this plan), and the far floor's row to the
    # riser paired with it. ``riser_mm`` is the vertical run between them;
    # both rows carry the cable's whole length, slack and service loops.
    riser = models.ForeignKey(
        FloorPlanTile, on_delete=models.SET_NULL, null=True, blank=True,
        related_name="riser_paths",
    )
    riser_mm = models.PositiveIntegerField(default=0, db_default=0)

    class Meta:
        ordering = ["floor_plan", "created_at"]
        constraints = [
            models.UniqueConstraint(
                fields=["floor_plan", "cable"], name="floorplancablepath_one_per_plan"
            ),
        ]
        indexes = [models.Index(fields=["cable"])]

    def __str__(self) -> str:
        try:
            return f"{self.cable} on {self.floor_plan.name}"[:255]
        except Exception:  # noqa: BLE001 - a row mid-cascade
            return f"Cable path {self.pk}"


class CableRoute(TimestampedModel):
    """A geographic cable run drawn on the site map: a named polyline of
    lat/lng waypoints that physical cables are assigned to follow - ducts,
    aerial spans, direct-bury trenches. The outside-plant sibling of
    FloorPlanTray; routing is manual in v1 (a cable belongs to the routes
    it runs through)."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    tenant = models.ForeignKey(
        Tenant, on_delete=models.CASCADE, related_name="cable_routes"
    )
    name = models.CharField(max_length=64)
    # Free text on purpose (zero-pre-filled-data): "duct", "aerial",
    # "direct-bury", "submarine"… whatever the plant records call it.
    kind = models.CharField(max_length=32, blank=True, default="")
    color = models.CharField(max_length=7, blank=True, default="")
    # [[lat, lng], …] decimal degrees, 6 dp.
    waypoints = models.JSONField(default=list)
    description = models.TextField(blank=True, default="")
    cables = models.ManyToManyField(
        Cable, blank=True, related_name="routes",
        help_text="The physical cables routed along this run.",
    )

    class Meta:
        ordering = ["name"]
        indexes = [models.Index(fields=["tenant"])]

    def __str__(self) -> str:
        return self.name


class SiteMapOutline(TimestampedModel):
    """A building (or any location) drawn on the geographic Site map: a
    polygon of [lat, lng] points, usually linked to the Location it outlines.
    Its colour is its own override, else the location type's, else the
    location's; its label its own, else the location's code, else its name."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    tenant = models.ForeignKey(
        Tenant, on_delete=models.CASCADE, related_name="site_map_outlines"
    )
    site = models.ForeignKey(
        Site, on_delete=models.CASCADE, related_name="map_outlines"
    )
    location = models.ForeignKey(
        Location, on_delete=models.SET_NULL, null=True, blank=True,
        related_name="map_outlines",
    )
    # [[lat, lng], …] decimal degrees, 6 dp; 3 to 500 points, a simple ring.
    points = models.JSONField(default=list)
    label = models.CharField(
        max_length=64, blank=True, default="",
        help_text="Shown in place of the location's code or name.",
    )
    color = models.CharField(max_length=7, blank=True, default="")
    z = models.SmallIntegerField(default=0, help_text="Draw order among outlines.")
    locked = models.BooleanField(default=False)
    # The floor plan "Open floor plan" opens, in place of the location's
    # first floor.
    opens = models.ForeignKey(
        "FloorPlan", on_delete=models.SET_NULL, null=True, blank=True,
        related_name="opened_by_outlines",
    )

    class Meta:
        ordering = ["z", "created_at"]
        indexes = [models.Index(fields=["tenant", "site"])]

    def __str__(self) -> str:
        return self.display_label or "Outline"

    @property
    def display_color(self) -> str:
        """Its own colour, else its location type's, else its location's."""
        if self.color:
            return self.color
        loc = self.location if self.location_id else None
        if loc is None:
            return ""
        if loc.location_type_id and loc.location_type.color:
            return loc.location_type.color
        return loc.color or ""

    @property
    def display_label(self) -> str:
        """Its own label, else its location's code, else its name."""
        if self.label:
            return self.label
        loc = self.location if self.location_id else None
        if loc is None:
            return ""
        return loc.code or loc.name


class SearchEntry(models.Model):
    """One row per searchable object - the global search index (#89).

    Denormalised on purpose: one table answers every search with one ranked
    query instead of a fan-out per type. Kept current by save/delete signals
    for every indexed model, a nightly rebuild for bulk paths that bypass
    signals, and ``manage.py rebuild_search_index`` after upgrades. Text is
    matched on its ``danbyte_fold()`` form (lowercase, accents stripped),
    stored with trigram indexes, so ``aarhus`` finds ``Århus DC`` and a typo
    still lands.

    ``facets`` holds lowercase name and slug lists per key (``site``, ``role``,
    ``status``, ``tag``, …) so ``site:esbjerg`` is a JSON containment test.
    ``tenant`` NULL is only used by deployment-global tags.
    """

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    object_type = models.CharField(max_length=64)
    object_id = models.UUIDField()
    tenant = models.ForeignKey(
        Tenant, on_delete=models.CASCADE, related_name="search_entries",
        null=True, blank=True,
    )
    site = models.ForeignKey(
        "Site", on_delete=models.SET_NULL, null=True, blank=True, related_name="+"
    )
    numid = models.IntegerField(null=True, blank=True)
    title = models.CharField(max_length=255)
    subtitle = models.CharField(max_length=255, blank=True, default="")
    body = models.TextField(blank=True, default="")
    facets = models.JSONField(default=dict, blank=True)
    # Display values for the result row (site, status with colour, role,
    # device, VRF, rack, …) - facets hold the folded forms for matching.
    context = models.JSONField(default=dict, blank=True)
    url = models.CharField(max_length=255)
    weight = models.PositiveSmallIntegerField(default=5)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["object_type", "object_id"], name="uniq_searchentry_object"
            )
        ]
        indexes = [
            models.Index(fields=["tenant", "object_type"], name="searchentry_tenant_type"),
            models.Index(fields=["tenant", "numid"], name="searchentry_tenant_numid"),
            # title_f / body_f, danbyte_fold() of title / body as stored
            # generated columns, and their trigram indexes are created by
            # migration 0195 in SQL and are not fields: only the search SQL
            # reads them and PostgreSQL computes them on every write (#300).
            # Changing the type of title or body means dropping them first;
            # redefining danbyte_fold() means rewriting every row, which
            # rebuild_search_index does.
            GinIndex(fields=["facets"], name="searchentry_facets_gin"),
        ]

    def __str__(self) -> str:
        return f"{self.object_type}:{self.title}"


class PanelLayout(TimestampedModel):
    """What a floor plan's detail panel shows for a device, rack or cabinet:
    an ordered list of sections and fields (``api.panel_layouts``).

    A layout applies to one scope: a device type, device role or device
    profile; a rack type or rack role; a cabinet type or cabinet role; or
    ``default`` - the tenant's own default for that kind. The most specific
    match wins (type, then role, then profile, then the default); with no
    row at all the panel uses the built-in default in code. ``scope_id``
    names the scoped object (null for ``default``).

    ``items`` is ``[{"section": "Label"} | {"field": "key"}, ...]`` - a
    field key is a built-in attribute, a computed block (``monitoring``,
    ``ports``, ``ips``, ``cables``, ``devices``) or ``cf:<custom field
    key>``.

    ``callout`` is the at most three field keys a callout on the 2D plan
    adds under the object's name when its plain name will not sit cleanly
    by its tile (``api.panel_layouts.CALLOUT_FIELDS``)."""

    KIND_CHOICES = [("device", "Device"), ("rack", "Rack"), ("cabinet", "Cabinet")]
    SCOPE_CHOICES = [
        ("default", "Default"),
        ("device_type", "Device type"),
        ("device_role", "Device role"),
        ("profile", "Device profile"),
        ("rack_type", "Rack type"),
        ("rack_role", "Rack role"),
        ("cabinet_type", "Cabinet type"),
        ("cabinet_role", "Cabinet role"),
    ]

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    tenant = models.ForeignKey(
        Tenant, on_delete=models.CASCADE, related_name="panel_layouts"
    )
    object_kind = models.CharField(max_length=16, choices=KIND_CHOICES)
    scope = models.CharField(max_length=16, choices=SCOPE_CHOICES, default="default")
    scope_id = models.UUIDField(null=True, blank=True)
    items = models.JSONField(default=list, blank=True)
    callout = models.JSONField(
        default=list, blank=True, db_default=models.Value([], models.JSONField())
    )

    class Meta:
        ordering = ["object_kind", "scope", "created_at"]
        constraints = [
            models.UniqueConstraint(
                fields=["tenant", "object_kind", "scope", "scope_id"],
                name="uniq_panellayout_tenant_kind_scope",
                nulls_distinct=False,
            ),
        ]

    def __str__(self) -> str:
        return f"{self.get_object_kind_display()} panel · {self.get_scope_display()}"


# ─── Device dependencies (#450) ─────────────────────────────────────────────


class DependencyMedium(_LabeledChoice):
    """What a dependency runs over - Ethernet, fibre, radio, a VPN (#450).

    An editable per-tenant catalog seeded with six rows
    (``api.dependency_media_seeds``) so a new tenant can record dependencies
    straight away; each row can be renamed, recoloured or deleted. ``icon``
    and ``line_style`` style the dependency on the maps. A medium in use is
    not deleted (``PROTECT``): the user moves its dependencies first."""

    LINE_STYLE_CHOICES = [
        ("solid", "Solid"),
        ("dashed", "Dashed"),
        ("dotted", "Dotted"),
    ]

    icon = models.CharField(max_length=64, blank=True, default="", db_default="")
    line_style = models.CharField(
        max_length=8, choices=LINE_STYLE_CHOICES, default="solid", db_default="solid",
    )

    class Meta(_LabeledChoice.Meta):
        verbose_name = "dependency medium"
        verbose_name_plural = "dependency media"
        constraints = [
            models.UniqueConstraint(fields=["tenant", "slug"],
                                    name="uniq_dependencymedium_tenant_slug"),
        ]


class DeviceDependency(NumIdMixin, TimestampedModel, CustomFieldsMixin, TaggableMixin):
    """The downstream device depends on the upstream one (#450).

    ``kind="peer"`` records a link between equals instead: drawn and listed,
    never followed by the impact walk. A peer is stored with the lower UUID
    as ``upstream`` so the pair reads the same whichever way it was entered.

    Dependencies of one downstream that share a non-empty
    ``redundancy_group`` back each other: the downstream is down only when
    the whole group is. An ungrouped dependency is a group of its own.

    The database refuses a self-reference, a second relation between the
    same two devices in either direction (which also refuses a two-node
    cycle and a peer beside a dependency), and a grouped peer. Longer cycles
    are refused by ``api.dependencies.save_dependency``."""

    KIND_DEPENDENCY = "dependency"
    KIND_PEER = "peer"
    KIND_CHOICES = [
        (KIND_DEPENDENCY, "Dependency"),
        (KIND_PEER, "Peer"),
    ]

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    tenant = models.ForeignKey(
        Tenant, on_delete=models.CASCADE, related_name="device_dependencies"
    )
    upstream = models.ForeignKey(
        "Device", on_delete=models.CASCADE, related_name="dependents"
    )
    downstream = models.ForeignKey(
        "Device", on_delete=models.CASCADE, related_name="dependencies"
    )
    kind = models.CharField(
        max_length=16, choices=KIND_CHOICES, default=KIND_DEPENDENCY,
        db_default=KIND_DEPENDENCY,
    )
    medium = models.ForeignKey(
        DependencyMedium, on_delete=models.PROTECT, null=True, blank=True,
        related_name="dependencies",
    )
    #: Dependencies of one downstream sharing a group back each other.
    redundancy_group = models.CharField(max_length=64, blank=True, default="", db_default="")
    description = models.CharField(max_length=200, blank=True, default="", db_default="")
    comments = models.TextField(blank=True, default="", db_default="")

    class Meta:
        ordering = ["downstream__name", "upstream__name"]
        verbose_name = "device dependency"
        verbose_name_plural = "device dependencies"
        constraints = [
            models.CheckConstraint(
                condition=~models.Q(upstream=models.F("downstream")),
                name="devdep_no_self",
            ),
            models.UniqueConstraint(
                Least("upstream", "downstream"),
                Greatest("upstream", "downstream"),
                "tenant",
                name="devdep_one_per_pair",
            ),
            models.CheckConstraint(
                condition=~models.Q(kind="peer") | models.Q(redundancy_group=""),
                name="devdep_peer_no_group",
            ),
        ]
        indexes = [
            models.Index(fields=["tenant", "upstream"], name="devdep_tenant_up_idx"),
            models.Index(fields=["tenant", "downstream"], name="devdep_tenant_down_idx"),
            models.Index(fields=["tenant", "kind"], name="devdep_tenant_kind_idx"),
        ]

    def __str__(self) -> str:
        arrow = "↔" if self.kind == self.KIND_PEER else "→"
        up = getattr(self.upstream, "name", "?") if self.upstream_id else "?"
        down = getattr(self.downstream, "name", "?") if self.downstream_id else "?"
        return f"{up} {arrow} {down}"

    def normalise(self) -> None:
        """A peer keeps the lower UUID upstream and no group."""
        if self.kind != self.KIND_PEER:
            return
        self.redundancy_group = ""
        if (self.upstream_id and self.downstream_id
                and str(self.upstream_id) > str(self.downstream_id)):
            up, down = self.upstream, self.downstream
            self.upstream, self.downstream = down, up


# ─── Stored list summaries (#527, #535) ──────────────────────────────────────
#
# Derived data the big lists page, filter, facet and sort on in SQL - what was
# worked out per row in Python before. Each is rebuilt from its sources, never
# adjusted by deltas (api.list_summaries); never edited, never change-logged.


class ListSummaryDirty(models.Model):
    """One summary row to rebuild: a MAC key (``kind="mac"``) or a device id
    (``kind="port"``) whose sources changed. Written in the same transaction
    as the change, so a rolled-back write leaves no mark and a committed one
    is never lost; worked off by the background job and by the list itself
    before it reads."""

    id = models.BigAutoField(primary_key=True)
    tenant = models.ForeignKey(Tenant, on_delete=models.CASCADE, related_name="+")
    kind = models.CharField(max_length=16)
    key = models.CharField(max_length=64)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["tenant", "kind", "key"], name="list_summary_dirty_uniq"
            ),
        ]

    def __str__(self) -> str:
        return f"{self.kind} {self.key}"


class ListSummaryState(models.Model):
    """Where a tenant's summary of one kind stands: ``built_at`` once a full
    build has finished (until then the list says it is still building), and
    the build's ``cursor`` so an interrupted one resumes where it stopped."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    tenant = models.ForeignKey(Tenant, on_delete=models.CASCADE, related_name="+")
    kind = models.CharField(max_length=16)
    built_at = models.DateTimeField(null=True, blank=True)
    started_at = models.DateTimeField(null=True, blank=True)
    cursor = models.CharField(max_length=64, blank=True, default="")

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["tenant", "kind"], name="list_summary_state_uniq"),
        ]

    def __str__(self) -> str:
        return f"{self.kind} summary of {self.tenant_id}"


class MacSummary(models.Model):
    """One row of the MAC list (#527): a MAC value Danbyte records in a
    tenant - on a device or VM interface, paired with an IP, or as a MAC
    object - keyed as the list groups them (trimmed, lower case). Holds what
    the list filters, counts and sorts on: how many rows of each source
    carry it, its vendor (an object's override, the OUI resolution) and
    where the network learned it. What a row shows is read live for the
    page (api.mac_views)."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    tenant = models.ForeignKey(Tenant, on_delete=models.CASCADE, related_name="+")
    key = models.CharField(max_length=64)
    #: The key's 12 hex digits when it is a whole MAC, else blank - what the
    #: learned sightings are matched by.
    hex = models.CharField(max_length=12, blank=True, default="")
    interfaces = models.PositiveIntegerField(default=0)
    vm_interfaces = models.PositiveIntegerField(default=0)
    ips = models.PositiveIntegerField(default=0)
    mac_objects = models.PositiveIntegerField(default=0)
    #: The first MAC object's vendor override (by number), else blank.
    vendor_override = models.CharField(max_length=255, blank=True, default="")
    #: The OUI resolution (api.oui.vendors_for), blank when nothing matches.
    oui_vendor = models.CharField(max_length=255, blank=True, default="")
    oui_source = models.CharField(max_length=16, blank=True, default="")
    #: Where the network learned it (monitoring.mac_location.locate).
    learned_device = models.ForeignKey(
        "Device", on_delete=models.SET_NULL, null=True, blank=True, related_name="+"
    )
    learned_interface = models.ForeignKey(
        "Interface", on_delete=models.SET_NULL, null=True, blank=True, related_name="+"
    )
    learned_port = models.CharField(max_length=128, blank=True, default="")
    refreshed_at = models.DateTimeField(auto_now=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["tenant", "key"], name="mac_summary_tenant_key"),
        ]
        indexes = [
            models.Index(fields=["tenant", "hex"], name="mac_summary_tenant_hex"),
        ]

    def __str__(self) -> str:
        return self.key



class DevicePortStat(models.Model):
    """A device's port counts by kind and state (#535) - what
    ``api.port_utilization.port_kinds`` counts, stored so the Port
    utilization list sorts and pages on them. Connected includes marked, as
    there. The headline (with or without virtual interfaces, by the
    setting) is summed at read. No row: the device has no counted port."""

    device = models.OneToOneField(
        "Device", on_delete=models.CASCADE, primary_key=True, related_name="port_stat"
    )
    tenant = models.ForeignKey(Tenant, on_delete=models.CASCADE, related_name="+")
    if_total = models.PositiveIntegerField(default=0)
    if_connected = models.PositiveIntegerField(default=0)
    if_reserved = models.PositiveIntegerField(default=0)
    if_marked = models.PositiveIntegerField(default=0)
    virt_total = models.PositiveIntegerField(default=0)
    virt_connected = models.PositiveIntegerField(default=0)
    virt_reserved = models.PositiveIntegerField(default=0)
    virt_marked = models.PositiveIntegerField(default=0)
    fp_total = models.PositiveIntegerField(default=0)
    fp_connected = models.PositiveIntegerField(default=0)
    fp_reserved = models.PositiveIntegerField(default=0)
    fp_marked = models.PositiveIntegerField(default=0)
    refreshed_at = models.DateTimeField(auto_now=True)

    class Meta:
        indexes = [models.Index(fields=["tenant"], name="device_port_stat_tenant")]

    def __str__(self) -> str:
        return f"Ports of {self.device_id}"



class LifecycleEntry(models.Model):
    """One row of the Lifecycle page (#436, #535): a device's hardware, OS
    or support coverage, a VM's OS, or an installed application. A database
    view (``api_lifecycle_entry``, ``api.lifecycle_view``) over the devices,
    VMs and installs, each value picked from its source's own tables - never
    stale, nothing to keep up. The effective dates, days left, window and
    status are worked out at read (``api.lifecycle_list``)."""

    id = models.CharField(max_length=64, primary_key=True)
    tenant = models.ForeignKey(Tenant, on_delete=models.DO_NOTHING, related_name="+")
    kind = models.CharField(max_length=16)
    source = models.CharField(max_length=16)
    device = models.ForeignKey("Device", on_delete=models.DO_NOTHING, null=True,
                               related_name="+")
    virtual_machine = models.ForeignKey("VirtualMachine", on_delete=models.DO_NOTHING,
                                        null=True, related_name="+")
    install = models.ForeignKey("InstalledSoftware", on_delete=models.DO_NOTHING, null=True,
                                related_name="+")
    #: The device's or VM's name, site and role.
    name = models.CharField(max_length=255)
    site = models.ForeignKey("Site", on_delete=models.DO_NOTHING, null=True, related_name="+")
    role = models.ForeignKey("DeviceRole", on_delete=models.DO_NOTHING, null=True,
                             related_name="+")
    #: The device type's manufacturer (every row of a device), or the
    #: application's (a software row).
    manufacturer = models.ForeignKey("Manufacturer", on_delete=models.DO_NOTHING, null=True,
                                     related_name="+")
    #: The device type, platform or application, and its name (an
    #: application's with the version).
    item_id = models.UUIDField(null=True)
    item_name = models.CharField(max_length=255, null=True)
    application = models.ForeignKey("Application", on_delete=models.DO_NOTHING, null=True,
                                    related_name="+")
    version = models.CharField(max_length=255, blank=True)
    #: The dates someone entered, and the mapping that fills what is blank.
    entered_start = models.DateField(null=True)
    entered_end = models.DateField(null=True)
    mapping = models.ForeignKey("compliance.EolMapping", on_delete=models.DO_NOTHING,
                                null=True, related_name="+")
    #: Coverage rows: the warranty, the device's latest contract end
    #: (9999-12-31 for an open-ended one) and the contract with it.
    warranty_end = models.DateField(null=True)
    cov_contract_end = models.DateField(null=True)
    cov_contract = models.ForeignKey("SupportContract", on_delete=models.DO_NOTHING, null=True,
                                     related_name="+")

    class Meta:
        managed = False
        db_table = "api_lifecycle_entry"

    def __str__(self) -> str:
        return self.id


class InventoryEntry(models.Model):
    """One row of the Inventory page (docs/dcim/stock.md): an inventory item
    (in a port, loose on a device, or in stock) or an installed module. A
    database view (``api_inventory_entry``, ``api.inventory_view``) over the
    two tables - never stale, nothing to keep up. A module and the stock
    item it becomes share one id (``api.stock``), so a unit is one row."""

    id = models.UUIDField(primary_key=True)
    #: ``item`` (an InventoryItem) or ``module`` (an installed Module).
    source = models.CharField(max_length=16)
    tenant = models.ForeignKey(Tenant, on_delete=models.DO_NOTHING, related_name="+")
    #: ``port``, ``bay``, ``device`` or ``stock``.
    home = models.CharField(max_length=16)
    device = models.ForeignKey("Device", on_delete=models.DO_NOTHING, null=True,
                               related_name="+")
    site = models.ForeignKey("Site", on_delete=models.DO_NOTHING, null=True, related_name="+")
    location = models.ForeignKey("Location", on_delete=models.DO_NOTHING, null=True,
                                 related_name="+")
    interface = models.ForeignKey("Interface", on_delete=models.DO_NOTHING, null=True,
                                  related_name="+")
    module_bay = models.ForeignKey("ModuleBay", on_delete=models.DO_NOTHING, null=True,
                                   related_name="+")
    module_type = models.ForeignKey("ModuleType", on_delete=models.DO_NOTHING, null=True,
                                    related_name="+")
    name = models.CharField(max_length=255)
    kind = models.CharField(max_length=16)
    manufacturer = models.ForeignKey("Manufacturer", on_delete=models.DO_NOTHING, null=True,
                                     related_name="+")
    part_id = models.CharField(max_length=128)
    serial_number = models.CharField(max_length=255)
    asset_tag = models.CharField(max_length=128)
    status = models.ForeignKey("Status", on_delete=models.DO_NOTHING, null=True,
                               related_name="+")
    description = models.CharField(max_length=255)
    created_at = models.DateTimeField()
    updated_at = models.DateTimeField()
    #: An item's arrival (a module in a bay has none).
    expected_on = models.DateField(null=True)
    order_ref = models.CharField(max_length=128, default="", db_default="")

    class Meta:
        managed = False
        db_table = "api_inventory_entry"

    def __str__(self) -> str:
        return self.name
