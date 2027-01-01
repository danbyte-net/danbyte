"""Object-type → ORM path to its Site, for site-scoped ObjectPermissions.

A permission with a non-empty ``sites`` set narrows each object type's queryset
by filtering ``<path>__in=<site ids>`` (for the *view* action, rows whose site
is NULL are also visible - shared context - but never writable; see
``rbac._perm_q``). Types absent from this map have no site and therefore IGNORE
site scope (the grant applies tenant-wide for them) - e.g. VRFs, tags, catalog
objects. A registered type that links to a site-bound row must be in SITE_PATHS
or in SITE_PATH_EXEMPT with its reason (auth_api.tests_site_paths_registry).

Keep keys as the RBAC object-type slugs (model ``_meta.model_name``).
"""
from __future__ import annotations

SITE_PATHS: dict[str, str] = {
    # Direct site FK.
    "device": "site",
    "prefix": "site",
    "vlan": "site",           # nullable: site VLAN = local, NULL = shared/global

    # An address's own site, else its prefix's: the site is only copied onto
    # the address when the prefix auto-assigns it, and an address inside
    # another site's prefix is that site's, not shared (#413). An explicit
    # site on the address wins (first set alternative, see site_in_q).
    "ipaddress": "site|prefix__site",
    "rack": "site",
    # A rack's pathways are its site's; a rack type's (rack NULL) are shared.
    "rackpathway": "rack__site",
    # A cable's way through a rack is that rack's site's.
    "cableway": "rack__site",
    "cabinet": "site",
    "cluster": "site",
    "virtualmachine": "site",
    # A group belongs to exactly one cluster, so it inherits that cluster's site.
    "virtualmachinegroup": "cluster__site",
    "powerpanel": "site",
    "coolingsource": "site",
    "location": "site",
    # A building outline on the site map belongs to the site it is drawn at.
    "sitemapoutline": "site",
    # A room's site is its location's (floor plans P1b).
    "room": "location__site",
    # Indirect (one hop).
    "powerfeed": "power_panel__site",
    "coolingfeed": "source__site",
    "interface": "device__site",
    "frontport": "device__site",
    "rearport": "device__site",
    "consoleport": "device__site",
    "consoleserverport": "device__site",
    "powerport": "device__site",
    "poweroutlet": "device__site",
    "coolingintake": "device__site",
    "coolingoutflow": "device__site",
    "auxport": "device__site",
    "antenna": "device__site",
    # Denormalized on the row (its port could be any of nine kinds).
    "portreservation": "site",
    # A part on a device is its device's site's; a part in stock is its
    # stock site's (docs/dcim/stock.md) - it has one or the other.
    "inventoryitem": "device__site|site",
    "devicebay": "device__site",
    "modulebay": "device__site",
    "module": "device__site",
    "macaddress": "assigned_interface__device__site",
    # A host key or a credential belongs to a device or (#451) a VM.
    "sshhostkey": "device__site|virtual_machine__site|ip_address__site|ip_address__prefix__site",
    "devicecredential": "device__site|virtual_machine__site",
    "vminterface": "vm__site",
    # Its own site, else the VM it lands on (#432) - an end at a provider
    # network bound to a VM interface belongs to that VM's site.
    "circuittermination": "site|vm_interface__vm__site",
    # A floor plan's own site (site-wide plans have no location). The
    # location's site is the fallback only for a row a process still on the
    # release before api 0231 wrote during an upgrade, with no site set.
    "floorplan": "site|location__site",
    # A floor plan stack (its floors) - its API follows the floorplan grant.
    "floorplanstack": "site|location__site",
    "floorplantile": "floor_plan__site|floor_plan__location__site",
    "floorplandrawing": "floor_plan__site|floor_plan__location__site",
    "floorplantray": "floor_plan__site|floor_plan__location__site",
    # The lanes of its trays.
    "traylaneset": "site",
    "floorplanraisedfloorarea": "floor_plan__site|floor_plan__location__site",
    "floorplanwall": "floor_plan__site|floor_plan__location__site",
    "floorplanarea": "floor_plan__site|floor_plan__location__site",
    "floorplanlabel": "floor_plan__site|floor_plan__location__site",
    "floorplancablepath": "floor_plan__site|floor_plan__location__site",
    # A site's own scope is itself.
    "site": "id",
    # Per-site settings rows - a change grant scoped to sites=[X] makes its
    # holders "site admins" of X (see core.site_settings).
    "sitesettings": "site",
    # Routing rows hang off their device or VM (#217); the catalogs they reference
    # (policies, prefix lists, keychains) are tenant-wide.
    "staticroute": "device__site|virtual_machine__site",
    "policyrule": "device__site|virtual_machine__site",
    "bgpinstance": "device__site|virtual_machine__site",
    "bgpaddressfamily": "instance__device__site|instance__virtual_machine__site",
    "bgpsession": "instance__device__site|instance__virtual_machine__site",
    # A session's families follow its box; a peer group's are catalog rows
    # (no site), as the group is.
    "bgpneighboraf": (
        "session__instance__device__site|session__instance__virtual_machine__site"
    ),
    "ospfinstance": "device__site|virtual_machine__site",
    "ospfinterface": "instance__device__site|instance__virtual_machine__site",
    "isisinstance": "device__site|virtual_machine__site",
    "isisinterface": "instance__device__site|instance__virtual_machine__site",
    "eigrpinstance": "device__site|virtual_machine__site",
    "eigrpinterface": "instance__device__site|instance__virtual_machine__site",
    "vtep": "device__site",
    "ldpinstance": "device__site",
    "vtepmembership": "vtep__device__site",
    # A segment is a tenant-wide catalog; each member port is its leaf's.
    "ethernetsegmentmember": "interface__device__site",
    # An Oxidized node link follows the device or VM it backs (#386).
    "oxidizednodelink": "device__site|virtual_machine__site",
    # Rows that belong to a site through their device, VM, prefix, address or
    # cluster (#414). tests_site_paths_registry fails when a registered type
    # with such a link is neither here nor in SITE_PATH_EXEMPT.
    "service": (
        "device__site|virtual_machine__site|ip_address__site|ip_address__prefix__site"
    ),
    "natrule": "device__site",
    "vlangroup": "site|cluster__site",
    "iprange": "prefix__site",
    "virtualchassis": "master__site",
    # A PLC station and an I/O system are at their controller's site, stored
    # so it outlives the controller; their devices share it.
    "station": "site",
    "iosystem": "site",
    "fhrpgroupassignment": "interface__device__site|vm_interface__vm__site",
    "l2vpntermination": "interface__device__site|vm_interface__vm__site|vlan__site",
    "tunneltermination": "interface__device__site|vm_interface__vm__site",
    "sitemarker": "device__site",
    "virtualdisk": "vm__site",
    "virtualswitch": "cluster__site",
    "redistribution": (
        "bgp_af__instance__device__site|bgp_af__instance__virtual_machine__site"
        "|ospf_instance__device__site|ospf_instance__virtual_machine__site"
        "|isis_instance__device__site|isis_instance__virtual_machine__site"
        "|eigrp_instance__device__site|eigrp_instance__virtual_machine__site"
    ),
    "deviceconfigsnapshot": "device__site",
    "deviceconfigstate": "device__site",
    "redfishendpoint": "device__site",
    "portutilizationrule": "device__site",
    "zabbixhostlink": "device__site",
    "zabbixchange": "device__site",
    "prtgdevicelink": "device__site|virtual_machine__site",
    "prtgsensor": "device__site|virtual_machine__site",
    "prtgchange": "device__site|virtual_machine__site",
    "prtghostfacts": "device__site|virtual_machine__site",
    "prtgsensoroverride": "device__site|virtual_machine__site",
    # A pin follows the object it sits on: the sensor's device or VM, or the
    # address, interface or service the sensor watches.
    "prtgsensorpin": (
        "device__site|virtual_machine__site|ip_address__site|ip_address__prefix__site"
        "|interface__device__site|vm_interface__vm__site|service__device__site"
        "|service__virtual_machine__site|service__ip_address__site"
        "|service__ip_address__prefix__site"
    ),
    "dhcpscope": "prefix__site",
    "dhcpreservation": "scope__prefix__site",
    "dhcplease": "scope__prefix__site",
    "dnsrecord": "ip_address__site|ip_address__prefix__site",
    "dnsdrift": "ip_address__site|ip_address__prefix__site",
    "virtchange": "vm__site|device__site",
    "servicenowlink": "device__site",
    # A change to a device follows it; a new device, the site it would get.
    "servicenowchange": "device__site|site",
    "catalystlink": "device__site",
    "catalystchange": "device__site|site",
    "certificatebinding": "target_ip__site|target_ip__prefix__site",
    # A covered device's row follows the device (#421); the contract itself
    # is tenant-wide.
    "supportcoverage": "device__site",
    # Installed software follows its device or VM (#436); the application
    # catalog itself is tenant-wide, like platforms.
    "installedsoftware": "device__site|virtual_machine__site",
    # A vulnerability exception follows its host (#451); one for a platform,
    # an application or the whole tenant has no site, so a site role reads
    # it as shared and never writes it.
    "vulnerabilityexception": "device__site|virtual_machine__site",
    # An application group follows its host the same way (#436); the group
    # and its members are a tenant-wide catalog.
    "applicationgroupassignment": "device__site|virtual_machine__site",
    # A device profile follows its device or VM the same way; the profile
    # itself is a tenant-wide catalog.
    "deviceprofileassignment": "device__site|virtual_machine__site",
    # An application flow belongs to the site of its first end that has one
    # (#163): the source address (its own site, else its prefix's, as an
    # address's site reads), then the destination address, then the
    # prefixes, then the ranges (a range's site is its prefix's). A flow
    # between two "any" ends is shared.
    "applicationflow": (
        "source_ip__site|source_ip__prefix__site"
        "|destination_ip__site|destination_ip__prefix__site"
        "|source_prefix__site|destination_prefix__site"
        "|source_range__prefix__site|destination_range__prefix__site"
    ),
    # A device dependency belongs to its downstream's site - the device that
    # is affected - else its upstream's (#450).
    "devicedependency": "downstream__site|upstream__site",
    # A delivery is both its sites' (docs/features/deliveries.md): "+" joins
    # paths of which ANY may match, where "|" takes the first that is set.
    # Which side may do what is the delivery's own rule (deliveries.access).
    "delivery": "destination+origin",
    # The record of a blueprint deployed at a site (#542).
    "blueprintdeployment": "site",
    # Where the object of a reported problem was then.
    "problem": "site",
}

# Site-bound types the one-click site roles do NOT grant (auth_api.api.
# assemble_site_role). Site scope still narrows them for any grant that names
# them; the roles just leave them to an explicit grant. Integration records
# synced from an outside system, and device configuration history - that
# holds secrets, and device view never implies it (``view_config``).
SITE_ROLE_EXCLUDED: frozenset[str] = frozenset({
    "site",            # its own view-only grant (#415); never change/delete
    "sitesettings",    # the site-admin surface (core.site_settings)
    "deviceconfigsnapshot",
    "deviceconfigstate",
    "redfishendpoint",
    "portutilizationrule",
    "zabbixhostlink",
    "zabbixchange",
    "dhcpscope",
    "dhcpreservation",
    "dhcplease",
    "dnsrecord",
    "dnsdrift",
    "virtchange",
    "servicenowlink",
    "servicenowchange",
    "catalystlink",
    "catalystchange",
    "certificatebinding",
    "problem",         # what people wrote; the people of a team need no right
})

# Registered types that reference a site, device, VM, prefix, address or other
# site-bound row but are NOT site-scoped through SITE_PATHS, each with the
# reason. tests_site_paths_registry requires every such type to be in one map
# or the other, so a new model can't silently ignore site scope.
SITE_PATH_EXEMPT: dict[str, str] = {
    # Scoped by their viewset (monitoring _TargetScopedConfigurationMixin):
    # polymorphic targets with no single ORM path.
    "checkassignment": "scoped by its viewset through its target",
    "monitoringpolicy": "scoped by its viewset through its target",
    "alertrule": "scoped by its viewset through its target",
    "silence": "scoped by its viewset through its target",
    # Tenant-wide objects whose link is a filter or a member, not an owner.
    "notificationchannel": "tenant-wide; match_* fields are alert filters",
    "fhrpgroup": "tenant-wide; spans the interfaces of several devices",
    "wirelesslan": "tenant-wide; its VLAN is a reference",
    "prefixlistrule": "child of a tenant-wide prefix list; prefix is a reference",
    "virtnetwork": "tenant-wide integration record; its VLAN is a reference",
    # Scoped by its viewset (api.platform_software_api).
    "platformtarget": "part of its platform; site says which devices it is for",
    # Scoped by its viewset through its terminations (api.cable_scope).
    "cable": "scoped through its ends; auto_chassis names the stack that made it",
    # Integration configuration naming a site as a target, managed tenant-wide.
    "virtplacementrule": "integration config; the site is where it places VMs",
    "virtualizationsource": "integration config; the site is where it places servers",
    "zabbixadoptionrule": "integration config; the site is where it adopts hosts",
    "zabbixconnection": "integration config; adopt_site is a default",
    "prtgadoptionrule": "integration config; the site is where it adopts devices",
    "prtgconnection": "integration config; adopt_site is a default",
    "prtgpolicy": "integration config; site and location are what it applies to",
}

#: Tenant-wide types a site-limited grant reads but never writes, each with
#: the reason. A site limit can't narrow them, and changing them reaches past
#: the holder's sites: the tenant row (deleting it cascades through every
#: site) and the integration configuration that acts on the whole tenant.
#: Other types with no site path keep their own scoping (generic links,
#: viewset scopes) or stay tenant-wide by design (catalogs with separation
#: off, tenant-wide inventory).
SITE_LIMIT_READ_ONLY: dict[str, str] = {
    "tenant": "the tenant itself; a delete cascades through every site",
    "exporttemplate": "automation templates are administration",
    "prtgconnection": "integration configuration; holds the API key",
    "zabbixconnection": "integration configuration; holds the API token",
    "virtualizationsource": "integration configuration; holds credentials",
    "servicenowconnection": "integration configuration; holds credentials",
    "catalystconnection": "integration configuration; holds credentials",
    "windowsserverconnection": "integration configuration; holds credentials",
    "webhook": "sends the tenant's changes to an outside URL",
    "modelpack": "installs device types for the whole tenant",
    "oncallabsence": "takes a person out of every team, also those of other sites",
}

#: Organisation-wide types: a grant limited to some tenants reads them but
#: writes none of them - a tenant group spans tenants, and a new tenant is
#: by definition outside the grant's tenants. ``"tenant"`` here covers
#: ``add`` only: a tenant's own admin may still rename it.
ORG_WIDE_WRITES: dict[str, frozenset[str]] = {
    "tenantgroup": frozenset({"add", "change", "delete"}),
    "tenant": frozenset({"add"}),
}


# Tenant-wide catalogs that link to a site-bound row and that the site roles
# still read, each with the reason. Their site links are references a reader
# who can't view them sees as Hidden (#453, core.hidden_fields). Unlike
# SITE_PATH_EXEMPT, site_role_catalog_types derives them like any catalog.
SITE_PATH_EXEMPT_CATALOGS: dict[str, str] = {
    # A requirement is a catalog like its application; the flows it
    # generates are site-scoped as every flow is.
    "applicationflowrequirement": "tenant-wide catalog; fixed ends are references",
}

# Compliance triage (``compliancetriage``) is tenant-wide and in neither map:
# a row names its object as a generic (object_type, object_id) pair with no
# foreign key to follow, so no ORM path reaches a site. The triage endpoint
# checks instead that the caller may view every object it touches, under that
# object's own site scope (auth_api.tests_site_paths_registry pins this).

# Catalog types that can be "local to a site" (owning_site FK, NULL = global
# to the tenant). Unlike SITE_PATHS these are only site-scoped while the
# tenant's ENHANCED SITE SEPARATION flag is on - with it off, catalogs behave
# tenant-wide exactly as before. VLAN is absent on purpose: its `site` FK is
# already its locality and lives in SITE_PATHS unconditionally.
CATALOG_SITE_PATHS: dict[str, str] = {
    "tag": "owning_site",
    "devicetype": "owning_site",
    "manufacturer": "owning_site",
    "status": "owning_site",
    "iprole": "owning_site",
    # What a site's address blocks are for (IT, OT, ...).
    "prefixrole": "owning_site",
    "vrf": "owning_site",
    "routetarget": "owning_site",
    "customfield": "owning_site",
    "customfieldgroup": "owning_site",
    "zone": "owning_site",
    "dependencymedium": "owning_site",
    # Blueprints (#542): global, or local to the site they deploy at.
    "blueprint": "owning_site",
    # An on-call team (#245), with its rotations and shifts.
    "oncallteam": "owning_site",
    # A local rule reaches the objects of its site only (problems.rules).
    "problemrule": "owning_site",
    # Component templates inherit the locality of their owning DeviceType.
    "interfacetemplate": "device_type__owning_site",
    "consoleporttemplate": "device_type__owning_site",
    "consoleserverporttemplate": "device_type__owning_site",
    "powerporttemplate": "device_type__owning_site",
    "poweroutlettemplate": "device_type__owning_site",
    "coolingintaketemplate": "device_type__owning_site",
    "coolingoutflowtemplate": "device_type__owning_site",
    "rearporttemplate": "device_type__owning_site",
    "frontporttemplate": "device_type__owning_site",
    "auxporttemplate": "device_type__owning_site",
    "antennatemplate": "device_type__owning_site",
    "devicebaytemplate": "device_type__owning_site",
    "modulebaytemplate": "device_type__owning_site",
    "inventoryitemtemplate": "device_type__owning_site",
    "devicetypeservice": "device_type__owning_site",
    # Module types are local or global like device types (#559); their
    # templates follow the module type.
    "moduletype": "owning_site",
    "moduleinterfacetemplate": "module_type__owning_site",
    "modulepowerporttemplate": "module_type__owning_site",
    "modulerearporttemplate": "module_type__owning_site",
    "modulefrontporttemplate": "module_type__owning_site",
    # Cable types (#644); a type's "Sold in" rows are written with it.
    "cabletype": "owning_site",
    "traytype": "owning_site",
    # 0.22: device roles, platforms, device profiles and label templates are
    # local or global too (auth_api 0066). A profile's sections are written
    # with the profile; a label template only renders as its reader.
    "devicerole": "owning_site",
    "platform": "owning_site",
    "deviceprofile": "owning_site",
    "labeltemplate": "owning_site",
}


# Tenant-wide catalogs the site roles read although no site type points at
# them, each with the reason.
SITE_ROLE_EXTRA_CATALOGS: dict[str, str] = {
    "sensitivitylabel": "a site role's reports are marked with the tenant's labels",
}


def site_role_types() -> list[str]:
    """The site-bound types a site role manages at its sites: SITE_PATHS less
    SITE_ROLE_EXCLUDED. Also the set ``rbac.editable_sites`` reads, so a
    grant on an integration record never makes its holder a site editor."""
    return sorted(set(SITE_PATHS) - SITE_ROLE_EXCLUDED)


#: Types with no site of their own that a site role still holds: their rows
#: are kept to the role's sites by their own code. Planned changes: by the
#: site of the object they change (``planning.access``). Cables: by every
#: end (``api.cable_scope``), so a site editor cables inside their sites and
#: proposes a cable to another site. Not part of ``site_role_types``, which
#: ``rbac.editable_sites`` reads.
SITE_ROLE_SITE_FENCED: tuple[str, ...] = ("cable", "plannedchange")


# Registered types a site role's types point at that are NOT catalogs, each
# with the reason. Everything else a role type references - and is neither
# site-bound (SITE_PATHS) nor a tenant-wide object with site links
# (SITE_PATH_EXEMPT) - is a catalog the role reads (#425).
# tests_site_paths_registry fails when a reference is in neither list.
SITE_ROLE_REFERENCE_EXCLUDED: dict[str, str] = {
    "tenant": "the row's own tenant, set by the server",
    "user": "accounts are administration",
    "group": "groups are administration; delivery picks are checked by the recipients list",
    "cable": "inventory scoped by its ends (SITE_ROLE_SITE_FENCED), not a catalog",
    "circuit": "inventory that spans sites, not a catalog",
    "providernetwork": "circuit inventory, read with the circuits",
    "l2vpn": "inventory that spans sites, not a catalog",
    "tunnel": "inventory that spans sites, not a catalog",
    "exporttemplate": "automation templates are administration",
    "oxidizedconnection": "integration configuration",
    "prtgconnection": "integration configuration; holds the API key",
}


#: The value for a model whose routed viewsets cut every action to the rows
#: whose object the caller may view (``audit.api.scope_generic_links``).
GENERIC_LINK_SCOPED = "viewset: audit.api.scope_generic_links"

# Models that name their object generically - ``object_id`` plus a type or
# scope column - so no foreign key carries site scope and SITE_PATHS cannot
# see them. Each says how a site-limited caller is kept to the rows of
# objects they may view, with separation on or off. tests_site_paths_registry
# fails when a model with an ``object_id`` is missing here, and checks that
# every GENERIC_LINK_SCOPED model's viewsets run the scope on each action.
GENERIC_LINK_SCOPING: dict[str, str] = {
    "api.document": GENERIC_LINK_SCOPED,
    "api.contactassignment": GENERIC_LINK_SCOPED,
    "monitoring.certificateassignment": GENERIC_LINK_SCOPED,
    "monitoring.eventimpact": GENERIC_LINK_SCOPED,
    "planning.tasklink": GENERIC_LINK_SCOPED,
    "planning.plannedchange": GENERIC_LINK_SCOPED,
    "zabbix.zabbixprovisionrule": GENERIC_LINK_SCOPED,
    "audit.journalentry": "stored object_site_id, filtered by audit.api._visibility_q",
    "audit.changelogentry": "stored object_site_id, filtered by audit.api._visibility_q",
    "monitoring.slamember": "the SLA viewsets keep members the caller may view (_visible_keys)",
    "api.imageattachment": "served only nested under its parent's own detail endpoint",
    "api.searchentry": "search re-checks every hit with rbac.restrict_queryset",
    "compliance.complianceresult": "a rule's results list the objects the caller may view",
    "compliance.configread": "no API; read with the results of a rule, object by object",
    "compliance.tagcheckdue": "no API; a queue of hosts the tag rules look at next",
    "compliance.compliancetriage": "written by the triage endpoint, which checks each object",
    "monitoring.monitoringenginebinding": "binding endpoint checks the bound object's scope",
    "monitoring.snmpprofilebinding": "binding endpoint checks the target's scope",
    "monitoring.snmpvrfbinding": "binding endpoint checks the target's scope",
    "prtg.prtggrouplink": "no API; written by the PRTG writer for its own layout",
    "problems.problem": "problems.access.problems_of runs scope_generic_links, or the team's own",
    "problems.problempart": "problems.parts.Sight names only parts the reader may view",
    "problems.problemreport": "read with its problem, or by who wrote it",
    "problems.problemrulepick": "the rule names only picks of objects the reader may view",
    "profiles.deviceprofileitemlink": "no API; read through its device profile",
    "blueprints.blueprintdeploymentobject": (
        "no API of its own; listed by its deployment, each object checked with ViewableRows"
    ),
    "core.taggeditem": "read through the tagged object; tag usage counts what the reader may view",
    "taggit.taggeditem": "the library's own through model; Danbyte tags use core.taggeditem",
    "admin.logentry": "Django admin history, superusers only",
}


def site_role_catalog_types() -> list[str]:
    """The catalog types the site roles read (#425): every registered type a
    site role type points at by foreign key or many-to-many - device types,
    roles, platforms, statuses, tags, VRFs, … - plus the custom-field
    definitions when a role type carries custom fields. Derived from the
    models, so a new catalog reference on a site type is read with it."""
    from core.models import CustomFieldsMixin

    from .object_types import _registry

    registry = _registry()
    skip = set(SITE_PATHS) | set(SITE_PATH_EXEMPT) | set(SITE_ROLE_REFERENCE_EXCLUDED)
    out: set[str] = set(SITE_ROLE_EXTRA_CATALOGS)
    for slug in site_role_types():
        model = registry[slug]["model"]
        if issubclass(model, CustomFieldsMixin):
            out |= {"customfield", "customfieldgroup"}
        for f in model._meta.get_fields():
            if f.auto_created or not f.is_relation or f.related_model is None:
                continue
            if not (f.many_to_one or f.one_to_one or f.many_to_many):
                continue
            target = f.related_model._meta.model_name
            if target in registry and target not in skip:
                out.add(target)
    return sorted(out)


# A path may list alternatives with "|": a routing row belongs to a device OR
# a virtual machine, so its site is the device's or the VM's (#217). The row's
# site is the FIRST alternative that is set: an address's own site wins over
# its prefix's (#413), as in audit.site_capture. The helpers below are the
# only way a path becomes a query - use them rather than formatting
# ``f"{path}__in"`` yourself, or an alternative is lost.


#
# "+" joins paths of which any may match: a delivery is its destination's and
# its origin's. ``alternatives`` lists the paths either way; a stored site
# (audit.site_capture) is the first that is set.


def alternatives(path: str) -> list[str]:
    return path.replace("+", "|").split("|")


def any_of(path: str) -> bool:
    """Whether ``path`` joins its paths with "+" (any may match)."""
    return "+" in path


def _first_set(path: str, lookup: str, value):
    """Rows whose first set alternative matches ``<alt>__<lookup>=value``;
    for a "+" path, rows any of whose paths matches."""
    from django.db.models import Q

    if any_of(path):
        q = Q()
        for p in alternatives(path):
            q |= Q(**{f"{p}__{lookup}": value})
        return q
    q = Q()
    earlier_null = Q()
    for p in alternatives(path):
        q |= earlier_null & Q(**{f"{p}__{lookup}": value})
        earlier_null &= Q(**{f"{p}__isnull": True})
    return q


def site_in_q(path: str, site_ids):
    """Rows whose site - the first alternative that is set - is one of
    ``site_ids``."""
    return _first_set(path, "in", site_ids)


def site_null_q(path: str):
    """Rows with no site by any alternative - shared, not one site's."""
    from django.db.models import Q

    q = Q()
    for p in alternatives(path):
        q &= Q(**{f"{p}__isnull": True})
    return q


def site_tenant_q(path: str, tenant):
    """Rows whose site - the first alternative that is set - belongs to
    ``tenant``."""
    return _first_set(path, "tenant", tenant)


def site_path_for(slug: str, tenant) -> str | None:
    """The ORM path that scopes ``slug`` by site, or ``None``.

    ``SITE_PATHS`` always applies; ``CATALOG_SITE_PATHS`` only when the
    tenant's enhanced-site-separation flag is on. Every RBAC consumer
    (restrict_queryset / row_filter / site_scope / the write guards) resolves
    through here so the flag flips the whole catalog ruleset at once.
    """
    path = SITE_PATHS.get(slug)
    if path is not None:
        return path
    path = CATALOG_SITE_PATHS.get(slug)
    if path is None:
        return None
    from core.effective_settings import separation_enabled

    return path if separation_enabled(tenant) else None
