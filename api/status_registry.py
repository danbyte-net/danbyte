"""Registry of object types that carry a user-definable ``Status``.

Mirrors ``customization.CUSTOMIZABLE_MODELS`` (the custom-field ``applies_to``
pattern): a status's ``available_to`` / ``default_for`` lists are validated
against ``STATUSABLE_MODEL_VALUES``. The migration seeds built-in statuses per
tenant from the values each model historically used, colouring them from
``BUILTIN_STATUS_COLORS`` so "Active" reads the same everywhere.
"""
from __future__ import annotations

# slug → human label. Keep in sync with the models whose ``status`` FKs Status
# and with the frontend STATUSABLE_MODELS list.
STATUSABLE_MODELS = [
    ("ipaddress", "IP addresses"),
    ("device", "Devices"),
    ("prefix", "Prefixes"),
    ("iprange", "IP ranges"),
    ("rack", "Racks"),
    ("cabinet", "Cabinets"),
    ("cluster", "Clusters"),
    ("virtualmachine", "Virtual machines"),
    ("cable", "Cables"),
    ("interface", "Interfaces"),
    ("circuit", "Circuits"),
    ("powerfeed", "Power feeds"),
    ("coolingsource", "Cooling sources"),
    ("coolingfeed", "Cooling feeds"),
    ("wirelesslan", "Wireless LANs"),
    ("tunnel", "Tunnels"),
    ("l2vpn", "L2VPNs"),
    ("location", "Locations"),
    ("room", "Rooms"),
    ("inventoryitem", "Inventory items"),
    ("module", "Modules"),
    ("maintenanceevent", "Maintenance & outage events"),
    ("natrule", "NAT rules"),
    ("applicationflow", "Application flows"),
    ("staticroute", "Static routes"),
    ("bgpsession", "BGP sessions"),
    # One scope shared by the BGP, OSPF and IS-IS instance models.
    ("routinginstance", "Routing instances"),
    ("vtep", "VTEPs"),
    ("vlan", "VLANs"),
]
STATUSABLE_MODEL_VALUES = {m[0] for m in STATUSABLE_MODELS}


def status_label(model) -> str:
    """How a message names ``model``'s rows: "devices", "IP addresses",
    "VLANs" - the registry's label, lower-cased unless it opens with an
    acronym."""
    label = dict(STATUSABLE_MODELS).get(model._meta.model_name) or str(
        model._meta.verbose_name_plural
    )
    return label if label[:2].isupper() else label[0].lower() + label[1:]


def status_offered(status, model) -> bool:
    """Whether ``status`` may be put on a ``model`` row: its ``available_to``
    lists the model's slug. A model the registry doesn't list passes."""
    slug = model._meta.model_name
    return slug not in STATUSABLE_MODEL_VALUES or slug in (status.available_to or [])

# The states a monitoring check can end in - the machine's vocabulary, and the
# names Danbyte ships for them. A tenant may relabel and recolour any one of
# them with a Status row (``Status.monitoring_state``); the stored state never
# changes, so alert rules, escalation and the Outpost protocol are untouched.
# Mirrors ``monitoring.models.CheckStatus``, which lives in an app ``api`` must
# not import - ``monitoring.tests_status_labels`` asserts the two agree.
MONITORING_STATES = [
    ("up", "Up"),
    ("degraded", "Degraded"),
    ("down", "Down"),
    ("unknown", "Unknown"),
    ("stale", "Stale"),
    ("skipped", "Skipped"),
]
MONITORING_STATE_VALUES = {s[0] for s in MONITORING_STATES}

# Built-in status value → swatch hex, grouped by meaning (emerald = healthy,
# amber = transitional, red = bad, neutral zinc = inactive/none).
BUILTIN_STATUS_COLORS = {
    "active": "#10b981",
    "connected": "#10b981",
    "available": "#10b981",
    "reserved": "#f59e0b",
    "planned": "#f59e0b",
    "on_the_way": "#0ea5e9",
    "staged": "#f59e0b",
    "staging": "#f59e0b",
    "provisioning": "#f59e0b",
    "deprovisioning": "#f59e0b",
    "decommissioning": "#f59e0b",
    "offline": "#ef4444",
    "failed": "#ef4444",
    "deprecated": "#ef4444",
    "inventory": "#a1a1aa",
    "container": "#a1a1aa",
    "disabled": "#a1a1aa",
    "spare": "#a1a1aa",
    # Inventory parts off a device (docs/dcim/stock.md): kept, sent back to
    # the vendor, or written off.
    "in_stock": "#a1a1aa",
    "rma": "#f59e0b",
    "scrapped": "#71717a",
    "empty": "#71717a",
    "not_connected": "#71717a",
    "decommissioned": "#71717a",
    # Hardware the device reports as absent (SNMP notPresent) - not a fault,
    # just nothing installed behind the connector.
    "not_present": "#71717a",
    "retired": "#71717a",
    # Maintenance & outage workflows (issue #20).
    "tentative": "#a1a1aa",
    "confirmed": "#f59e0b",
    "in_progress": "#f59e0b",
    "rescheduled": "#a1a1aa",
    "completed": "#10b981",
    "cancelled": "#71717a",
    "reported": "#ef4444",
    "investigating": "#ef4444",
    "identified": "#f59e0b",
    "monitoring": "#f59e0b",
    "resolved": "#10b981",
}

# (model slug, ModelName, default status value) - drives the data migration's
# per-tenant seeding + backfill. ModelName resolved via apps.get_model("api", …).
STATUS_MODEL_SEEDS = [
    ("ipaddress", "IPAddress", None),  # already FKs Status; seeding handled separately
    ("device", "Device", "active"),
    ("prefix", "Prefix", "active"),
    ("iprange", "IPRange", "active"),
    ("rack", "Rack", "active"),
    ("cabinet", "Cabinet", "active"),
    ("cluster", "Cluster", "active"),
    ("virtualmachine", "VirtualMachine", "active"),
    ("cable", "Cable", "connected"),
    ("interface", "Interface", "active"),
    ("circuit", "Circuit", "active"),
    ("powerfeed", "PowerFeed", "active"),
    ("coolingsource", "CoolingSource", "active"),
    ("coolingfeed", "CoolingFeed", "active"),
    ("wirelesslan", "WirelessLAN", "active"),
    ("tunnel", "Tunnel", "active"),
    ("location", "Location", "active"),
    ("room", "Room", "active"),
    ("inventoryitem", "InventoryItem", "active"),
    ("module", "Module", "active"),
    ("vlan", "VLAN", "active"),
    ("applicationflow", "ApplicationFlow", "active"),
]

# Built-in status values per object type, mirroring the historical per-model
# enums (the ``STATUS_CHOICES`` constants that 0047 replaced with a Status FK).
# This is the source of truth for the built-in catalog that every tenant should
# start with - see ``seed_builtin_statuses``. The default for each type comes
# from ``STATUS_MODEL_SEEDS``.
STATUS_MODEL_VALUES = {
    "ipaddress": ["active", "reserved", "deprecated"],
    "device": ["active", "planned", "on_the_way", "staged", "offline", "inventory",
               "decommissioning"],
    "prefix": ["container", "active", "reserved", "deprecated"],
    "iprange": ["active", "reserved", "deprecated"],
    "rack": ["active", "planned", "reserved", "available", "deprecated"],
    "cabinet": ["active", "planned", "reserved", "available", "deprecated"],
    "cluster": ["active", "planned", "staging", "offline", "decommissioning"],
    "virtualmachine": ["active", "offline", "planned", "staged", "decommissioning"],
    "cable": ["connected", "planned", "not_connected", "decommissioning"],
    # Interfaces (#105): lifecycle, NOT the admin flag - ``enabled`` stays the
    # device-reported admin state. "not_present" is a pre-allocated stack port
    # or empty slot the agent reports; it and "decommissioning" are stamped
    # ``excludes_capacity`` so port utilization doesn't count phantom ports.
    "interface": ["active", "disabled", "planned", "not_present", "decommissioning"],
    "circuit": ["planned", "provisioning", "active", "offline", "deprovisioning", "decommissioned"],
    "powerfeed": ["planned", "active", "offline", "failed"],
    # The cooling plant (#434) takes the power feed's vocabulary.
    "coolingsource": ["planned", "active", "offline", "failed"],
    "coolingfeed": ["planned", "active", "offline", "failed"],
    "wirelesslan": ["active", "reserved", "disabled", "deprecated"],
    "tunnel": ["planned", "active", "disabled"],
    "l2vpn": ["planned", "active", "disabled"],
    # NAT rules (#151): a mapping is on, on its way, or written down but not
    # in force. Nothing here means "broken" - a rule that stopped working is
    # a device problem, not a state of the record.
    "natrule": ["active", "planned", "disabled"],
    # Application flows (#163): in use, on the way, or kept for the record.
    "applicationflow": ["active", "planned", "retired"],
    # Static routes: in the table, on the way, or written down and off.
    "staticroute": ["active", "planned", "disabled"],
    "bgpsession": ["active", "planned", "disabled"],
    "routinginstance": ["active", "planned", "disabled"],
    "vtep": ["active", "planned", "disabled"],
    # VLANs (#172): in use, held for a rollout, or on the way out.
    "vlan": ["active", "reserved", "deprecated"],
    "location": ["active", "planned", "decommissioning", "retired"],
    # Rooms (floor plans P1b) take the location vocabulary.
    "room": ["active", "planned", "decommissioning", "retired"],
    # Hardware parts: health/lifecycle - "failed" lights the faceplate red,
    # "empty" is a bay a chassis template stamped that holds nothing.
    # "in_stock", "rma" and "scrapped" are where a part off a device stands
    # (docs/dcim/stock.md); "active" is a part in service on its device.
    "inventoryitem": ["active", "planned", "on_the_way", "failed", "spare", "empty",
                      "in_stock", "rma", "scrapped"],
    # Installed modules (PSUs, fans, line cards): the unit's lifecycle and
    # health; the colour drives its status LEDs (api.led_state).
    "module": ["active", "planned", "staged", "offline", "failed", "decommissioning"],
    # Maintenance & outage events (issue #20): the maintenance workflow
    # (tentative → confirmed → in_progress → completed/cancelled/rescheduled)
    # and the outage workflow (reported → investigating → identified →
    # monitoring → resolved) share the catalog; the semantic flags below say
    # which rows suppress alerts and which close the event.
    "maintenanceevent": [
        "tentative", "confirmed", "in_progress", "completed", "cancelled",
        "rescheduled", "reported", "investigating", "identified",
        "monitoring", "resolved",
    ],
}

# A built-in whose name is not its slug in title case.
BUILTIN_STATUS_NAMES = {"rma": "RMA", "on_the_way": "On the way"}

# Semantic flags stamped onto seeded rows so renaming a status never loses
# its machine meaning (mirrors ``is_available`` for IPs). Applied on create
# only - users own the flags afterwards.
STATUS_SEMANTIC_FLAGS = {
    "confirmed": {"suppresses_alerts": True},
    "in_progress": {"suppresses_alerts": True},
    "reported": {"suppresses_alerts": True},
    "investigating": {"suppresses_alerts": True},
    "identified": {"suppresses_alerts": True},
    "monitoring": {"suppresses_alerts": True},
    "completed": {"is_closed": True},
    "cancelled": {"is_closed": True},
    "rescheduled": {"is_closed": True},
    "resolved": {"is_closed": True},
    # Interface lifecycle (#105): these ports aren't capacity - the hardware
    # is absent or on its way out.
    "not_present": {"excludes_capacity": True},
    # Equipment in a delivery (docs/features/deliveries.md): arriving, and
    # not monitored until it is.
    "on_the_way": {"is_planned": True, "pauses_checks": True},
    "decommissioning": {"excludes_capacity": True},
}

# model slug → default status value (None for ipaddress → fall back to "active").
_STATUS_DEFAULTS = {slug: (default or "active") for slug, _mn, default in STATUS_MODEL_SEEDS}
_STATUS_DEFAULTS["maintenanceevent"] = "tentative"


def seed_builtin_statuses(tenant, *, Status=None):
    """Idempotently create the missing built-in ``Status`` rows for ``tenant``.

    Safe to call repeatedly - on tenant creation
    (``TenantViewSet.perform_create``), from ``manage.py
    seed_builtin_statuses`` / ``manage.py bootstrap`` (every container start
    and upgrade), and from the data migrations that introduce a new object
    type. Returns the number of new ``Status`` rows created.

    The tenant owns the scopes of everything it already has (#361). Seeding:

    - creates a built-in row whose slug the tenant lacks, scoped to every
      object type that uses that value;
    - scopes an object type the tenant has never seen (no status lists it in
      ``available_to`` or ``default_for``: a type new in this release, or a
      fresh tenant) onto its built-in rows, existing or new, and makes the
      built-in default its default;
    - never adds a type to an existing row's ``available_to`` or to any
      row's ``default_for`` once the tenant has that type, so an
      availability or default the operator removed stays removed.

    A built-in value added later to a type the tenant already has reaches
    tenants only where the row is new; a migration that needs more must
    extend the scope itself.
    """
    if Status is None:
        from api.models import Status  # local import: keeps this module Django-free

    cache = {s.slug: s for s in Status.objects.filter(tenant=tenant)}
    known_types = set()
    for s in cache.values():
        known_types.update(s.available_to or [])
        known_types.update(s.default_for or [])
    # Older data migrations replay this with a historical Status that predates
    # the semantic-flag columns - only pass the flags the model actually has.
    model_fields = {f.name for f in Status._meta.get_fields()}
    created = 0
    created_slugs = set()
    for model_slug, values in STATUS_MODEL_VALUES.items():
        default_value = _STATUS_DEFAULTS.get(model_slug, "active")
        new_type = model_slug not in known_types
        for value in values:
            s = cache.get(value)
            if s is None:
                flags = {
                    k: v
                    for k, v in STATUS_SEMANTIC_FLAGS.get(value, {}).items()
                    if k in model_fields
                }
                s = Status.objects.create(
                    tenant=tenant,
                    name=BUILTIN_STATUS_NAMES.get(value) or value.replace("_", " ").title(),
                    slug=value,
                    color=BUILTIN_STATUS_COLORS.get(value, ""),
                    available_to=[],
                    default_for=[],
                    **flags,
                )
                cache[value] = s
                created += 1
                created_slugs.add(value)
            if not new_type and value not in created_slugs:
                continue
            changed = False
            if model_slug not in (s.available_to or []):
                s.available_to = (s.available_to or []) + [model_slug]
                changed = True
            if (
                new_type
                and value == default_value
                and not any(model_slug in (o.default_for or []) for o in cache.values())
            ):
                s.default_for = (s.default_for or []) + [model_slug]
                changed = True
            if changed:
                s.save(update_fields=["available_to", "default_for"])
    return created


def resolve_status(tenant, value, model_slug=None, *, Status=None):
    """The tenant's ``Status`` for a value given as a **slug or human name**,
    matched case-insensitively (``"container"``, ``"Active"``, ``"in use"`` all
    resolve). Assumes the built-in catalog is seeded - call
    ``seed_builtin_statuses(tenant)`` first. Falls back to the object type's
    default, then to ``active``/any, so seeders always get a usable FK; returns
    ``None`` only when the tenant has no statuses at all.
    """
    if Status is None:
        from api.models import Status  # local import - keep this module Django-free

    raw = (value or "").strip()
    slug = raw.lower().replace(" ", "-").replace("_", "-")
    qs = Status.objects.filter(tenant=tenant)
    s = qs.filter(slug=slug).first() or qs.filter(name__iexact=raw).first()
    if s is None and model_slug:
        s = qs.filter(default_for__contains=[model_slug]).first()
    if s is None:
        s = qs.filter(slug="active").first() or qs.first()
    return s
