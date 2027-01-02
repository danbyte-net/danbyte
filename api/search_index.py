"""The global search index (#89): what gets indexed, how each object is
flattened into a :class:`~api.models.SearchEntry`, and the hooks that keep
the table current.

One spec per navigable type. Titles and bodies are built generically from
the fields a model has (name, description, comments, custom-field values,
the short id, …) with a handful of per-type overrides; facets are the
lower-cased name and slug of the object's site, role, status, platform,
type, VRF, cluster, provider, manufacturer, group and tags, so a
``site:esbjerg`` token is a JSON containment test on the row.
"""
from __future__ import annotations

import contextlib
import contextvars
import logging
import re
import unicodedata
import uuid
from dataclasses import dataclass
from functools import cache

from django.apps import apps
from django.db import connection, transaction

from core.tags import tags_of
from core.tenant_delete import going

logger = logging.getLogger(__name__)

# Body text is capped so a wall of comments cannot swamp the trigram index.
_BODY_MAX = 4000


_LIGATURES = str.maketrans({"æ": "ae", "Æ": "AE", "ø": "o", "Ø": "O", "ß": "ss", "œ": "oe", "Œ": "OE"})


def fold(value) -> str:
    """Python twin of the SQL ``danbyte_fold``: lowercase, accents stripped
    the way ``unaccent`` does it, and the Danish "aa" collapsed to "a" so
    ``aarhus``, ``arhus`` and ``Århus`` are the same key."""
    text = unicodedata.normalize("NFKD", str(value or "")).translate(_LIGATURES)
    text = "".join(c for c in text if not unicodedata.combining(c)).lower().strip()
    return text.replace("aa", "a")


@dataclass(frozen=True)
class IndexSpec:
    model: str                      # "app_label.ModelName"
    url: str                        # "/devices/{id}"
    tenant: str = "tenant"          # attribute path to the tenant
    site: str | None = "site"       # attribute path to the site (None = no site)
    weight: int = 5                 # 0-10, added to the score as weight/10
    title: str | None = None        # attribute path, or None for the generic pick
    subtitle: str | None = None     # attribute path shown under the title
    body: tuple[str, ...] = ()      # extra attribute paths folded into the body
    facets: tuple[str, ...] = ()    # extra facet attribute paths (key = last segment)


# Ordered by the weight a hit should carry when everything else is equal:
# the things people navigate to most rank above catalog rows.
SPECS: dict[str, IndexSpec] = {
    "device": IndexSpec("api.Device", "/devices/{id}", weight=10, subtitle="device_type.model",
                        body=("device_type.model", "device_type.manufacturer.name",
                              "primary_ip.ip_address", "platform.name", "rack.name",
                              "cabinet.name", "station.name", "role.name"),
                        facets=("role", "status", "platform", "device_type", "cluster", "rack",
                                "cabinet")),
    "prefix": IndexSpec("api.Prefix", "/prefixes/{id}", weight=10, title="cidr",
                        subtitle="description", body=("vrf.name",), facets=("status", "role", "vrf")),
    "ipaddress": IndexSpec("api.IPAddress", "/ips/{id}", weight=9, title="ip_address",
                           subtitle="dns_name", body=("dns_name", "reservation_note",
                                                      "assigned_device.name", "mac_address",
                                                      "role.name"),
                           facets=("status", "role", "vrf")),
    "site": IndexSpec("api.Site", "/sites/{id}", weight=10, site=None,
                      subtitle="description", body=("code", "location", "region.name"),
                      facets=("status", "region")),
    "vlan": IndexSpec("api.VLAN", "/vlans/{id}", weight=9, subtitle="description",
                      facets=("status", "role", "group")),
    "virtualmachine": IndexSpec("api.VirtualMachine", "/virtual-machines/{id}", weight=9,
                                subtitle="cluster.name",
                                body=("primary_ip.ip_address", "platform.name", "role.name"),
                                facets=("role", "status", "platform", "cluster")),
    "rack": IndexSpec("api.Rack", "/racks/{id}", weight=8, subtitle="site.name",
                      body=("role.name",), facets=("status", "role")),
    "rackpathway": IndexSpec("api.RackPathway", "/racks/{rack_id}/pathways/{pathway_key}",
                             weight=5, site="rack.site", title="search_title",
                             subtitle="rack.name", body=("accessory_type.name",)),
    "cabinet": IndexSpec("api.Cabinet", "/cabinets/{id}", weight=8, subtitle="site.name",
                         body=("role.name",), facets=("status", "role")),
    "location": IndexSpec("api.Location", "/locations/{id}", weight=7, subtitle="site.name",
                          body=("code", "location_type.name")),
    "room": IndexSpec("api.Room", "/rooms/{id}", weight=7, site="location.site",
                      subtitle="location.name", body=("code", "location.site.name"),
                      facets=("status",)),
    "region": IndexSpec("api.Region", "/regions/{id}", weight=6, site=None),
    "tenant": IndexSpec("core.Tenant", "/tenants/{id}", tenant="", site=None, weight=6),
    "interface": IndexSpec("api.Interface", "/interfaces/{id}", weight=6, tenant="device.tenant",
                           site="device.site", subtitle="device.name",
                           body=("device.name", "mac_address", "dns_name"), facets=("status", "vlan")),
    "macaddress": IndexSpec("api.MACAddress", "/macs/{mac_address}", weight=6, site=None,
                            title="mac_address", subtitle="assigned_interface.device.name"),
    "iprange": IndexSpec("api.IPRange", "/ip-ranges/{id}", weight=8, subtitle="description",
                         body=("role.name",), facets=("status", "role")),
    "aggregate": IndexSpec("api.Aggregate", "/aggregates/{id}", weight=7, site=None, title="prefix",
                           subtitle="description", facets=("rir",)),
    "asn": IndexSpec("api.ASN", "/asns/{id}", weight=6, site=None, title="asn", subtitle="description",
                     facets=("rir",)),
    "vrf": IndexSpec("api.VRF", "/vrfs/{id}", weight=8, site=None, subtitle="rd", body=("rd",)),
    "routetarget": IndexSpec("api.RouteTarget", "/route-targets/{id}", weight=5, site=None),
    "vlangroup": IndexSpec("api.VLANGroup", "/vlan-groups/{id}", weight=5),
    "zone": IndexSpec("api.Zone", "/zones/{id}", weight=5, site=None),
    "fhrpgroup": IndexSpec("api.FHRPGroup", "/fhrp-groups/{id}", weight=5, site=None),
    "natrule": IndexSpec("api.NATRule", "/nat-rules/{id}", weight=6,
                         site="device.site", subtitle="device.name",
                         body=("external_ports", "internal_ports",
                               "external_ip.ip_address",
                               "internal_ip.ip_address"),
                         facets=("status", "device")),
    "staticroute": IndexSpec("routing.StaticRoute", "/static-routes/{id}", weight=6,
                             site="owner.site", subtitle="owner_name",
                             body=("prefix", "next_hop", "vrf.name", "description"),
                             facets=("status", "device", "virtual_machine", "vrf")),
    "bgpsession": IndexSpec("routing.BGPSession", "/bgp-sessions/{id}", weight=7,
                            site="instance.owner.site", subtitle="instance.owner_name",
                            body=("remote_address", "interface.name", "remote_asn",
                                  "peer_group.name", "description", "instance.asn.asn"),
                            facets=("status", "instance.device", "peer_group")),
    "bgppeergroup": IndexSpec("routing.BGPPeerGroup", "/bgp-peer-groups/{id}",
                              weight=5, site=None, subtitle="description",
                              body=("remote_asn",)),
    "bgpinstance": IndexSpec("routing.BGPInstance", "{owner_page}?tab=routing",
                             weight=5, site="owner.site", subtitle="owner_name",
                             body=("asn.asn", "router_id", "vrf.name")),
    "ospfarea": IndexSpec("routing.OSPFArea", "/ospf-areas/{id}", weight=5, site=None,
                          subtitle="area_id", body=("area_id", "description")),
    "ospfinstance": IndexSpec("routing.OSPFInstance", "{owner_page}?tab=routing",
                              weight=5, site="owner.site", subtitle="owner_name",
                              body=("process_id", "router_id", "vrf.name")),
    "isisinstance": IndexSpec("routing.ISISInstance", "{owner_page}?tab=routing",
                              weight=5, site="owner.site", subtitle="owner_name",
                              body=("process", "net")),
    "eigrpinstance": IndexSpec("routing.EIGRPInstance", "{owner_page}?tab=routing",
                               weight=5, site="owner.site", subtitle="owner_name",
                               body=("asn", "name", "router_id", "vrf.name")),
    "vtep": IndexSpec("routing.VTEP", "/devices/{device_id}?tab=routing", weight=5,
                      site="device.site", subtitle="device.name",
                      body=("source_ip.ip_address", "anycast_ip.ip_address", "description")),
    "ldpinstance": IndexSpec("routing.LDPInstance", "/devices/{device_id}?tab=routing",
                             weight=5, site="device.site", subtitle="device.name",
                             body=("router_id", "transport_address", "description")),
    "ethernetsegment": IndexSpec("routing.EthernetSegment", "/ethernet-segments/{id}",
                                 weight=5, site=None,
                                 body=("esi", "sys_mac", "description")),
    "routingpolicy": IndexSpec("routing.RoutingPolicy", "/routing-policies/{id}",
                               weight=5, site=None, subtitle="description"),
    "prefixlist": IndexSpec("routing.PrefixList", "/prefix-lists/{id}", weight=5,
                            site=None, subtitle="description"),
    "communitylist": IndexSpec("routing.CommunityList", "/community-lists/{id}",
                               weight=5, site=None, subtitle="description"),
    "aspathlist": IndexSpec("routing.ASPathList", "/as-path-lists/{id}", weight=5,
                            site=None, subtitle="description"),
    "community": IndexSpec("routing.Community", "/communities/{id}", weight=5,
                           site=None, title="value", subtitle="name", body=("name",)),
    "routingkeychain": IndexSpec("routing.RoutingKeychain", "/routing-keychains/{id}",
                                 weight=4, site=None, subtitle="description"),
    "bfdprofile": IndexSpec("routing.BFDProfile", "/bfd-profiles/{id}", weight=5, site=None,
                            subtitle="description", body=("description",)),
    "rpkicache": IndexSpec("routing.RPKICache", "/rpki-caches/{id}", weight=5, site=None,
                           subtitle="address", body=("address", "description")),
    "roa": IndexSpec("routing.ROA", "/roas/{id}", weight=5, site=None, title="prefix",
                     subtitle="description", body=("origin_asn.asn", "description")),
    "service":IndexSpec("api.Service", "/services/{id}", weight=6, site="device.site",
                         subtitle="device.name", body=("device.name",)),
    "servicetemplate": IndexSpec("api.ServiceTemplate", "/service-templates/{id}", weight=4, site=None),
    "iprole": IndexSpec("api.IPRole", "/ip-roles/{id}", weight=4, site=None),
    "prefixrole": IndexSpec("api.PrefixRole", "/prefix-roles/{id}", weight=4, site=None),
    "rir": IndexSpec("api.RIR", "/rirs/{id}", weight=4, site=None),
    "circuit": IndexSpec("api.Circuit", "/circuits/{id}", weight=8, site=None, title="cid",
                         subtitle="provider.name", body=("provider.name", "type.name"),
                         facets=("status", "provider", "type")),
    "provider": IndexSpec("api.Provider", "/providers/{id}", weight=6, site=None),
    "supportcontract": IndexSpec("api.SupportContract", "/support-contracts/{id}", weight=6,
                                 site=None, title="contract_number",
                                 subtitle="manufacturer.name",
                                 body=("service_level", "reseller", "renewal_notes"),
                                 facets=("manufacturer",)),
    "providernetwork": IndexSpec("api.ProviderNetwork", "/provider-networks/{id}", weight=5, site=None,
                                 subtitle="provider.name", facets=("provider",)),
    "circuittype": IndexSpec("api.CircuitType", "/circuit-types/{id}", weight=4, site=None),
    "powerpanel": IndexSpec("api.PowerPanel", "/power-panels/{id}", weight=6, subtitle="site.name"),
    "powerfeed": IndexSpec("api.PowerFeed", "/power-feeds/{id}", weight=6, site="power_panel.site",
                           subtitle="power_panel.name", facets=("status",)),
    "coolingsource": IndexSpec("api.CoolingSource", "/cooling-sources/{id}", weight=6,
                               subtitle="site.name", facets=("status",)),
    "coolingfeed": IndexSpec("api.CoolingFeed", "/cooling-feeds/{id}", weight=6,
                             site="source.site", subtitle="source.name", facets=("status",)),
    "wirelesslan": IndexSpec("api.WirelessLAN", "/wireless-lans/{id}", weight=7, site=None,
                             title="ssid", facets=("status", "group")),
    "wirelesslangroup": IndexSpec("api.WirelessLANGroup", "/wireless-lan-groups/{id}", weight=4, site=None),
    "tunnel": IndexSpec("api.Tunnel", "/tunnels/{id}", weight=7, site=None, facets=("status", "group")),
    "tunnelgroup": IndexSpec("api.TunnelGroup", "/tunnel-groups/{id}", weight=4, site=None),
    "ipsecprofile": IndexSpec("api.IPSecProfile", "/ipsec-profiles/{id}", weight=4, site=None),
    "l2vpn": IndexSpec("api.L2VPN", "/l2vpns/{id}", weight=7, site=None, facets=("status",)),
    "devicetype": IndexSpec("api.DeviceType", "/device-types/{id}", weight=6, site=None,
                            subtitle="manufacturer.name", body=("model", "part_number"),
                            facets=("manufacturer",)),
    "moduletype": IndexSpec("api.ModuleType", "/module-types/{id}", weight=5, site=None,
                            subtitle="manufacturer.name", body=("part_number",), facets=("manufacturer",)),
    "manufacturer": IndexSpec("api.Manufacturer", "/manufacturers/{id}", weight=5, site=None),
    "devicerole": IndexSpec("api.DeviceRole", "/device-roles/{id}", weight=4, site=None),
    "platform": IndexSpec("api.Platform", "/platforms/{id}", weight=5, site=None,
                          subtitle="manufacturer.name"),
    "application": IndexSpec("api.Application", "/applications/{id}", weight=5, site=None,
                             subtitle="manufacturer.name", facets=("manufacturer",)),
    "applicationgroup": IndexSpec("api.ApplicationGroup", "/application-groups/{id}", weight=4,
                                  site=None, subtitle="description"),
    # A flow is read on its application's page (#163).
    "applicationflow": IndexSpec("api.ApplicationFlow", "/applications/{application_id}",
                                 weight=4, site=None, subtitle="application.name",
                                 facets=("status",)),
    "platformgroup": IndexSpec("api.PlatformGroup", "/platform-groups/{id}", weight=4, site=None),
    "rackrole": IndexSpec("api.RackRole", "/rack-roles/{id}", weight=4, site=None),
    "locationtype": IndexSpec("api.LocationType", "/location-types/{id}", weight=4, site=None),
    "areatype": IndexSpec("api.AreaType", "/area-types/{id}", weight=4, site=None),
    "buildingmaterial": IndexSpec("api.BuildingMaterial", "/building-materials/{id}",
                                  weight=4, site=None),
    "racktype": IndexSpec("api.RackType", "/rack-types/{id}", weight=4, site=None),
    "cabinetrole": IndexSpec("api.CabinetRole", "/cabinet-roles/{id}", weight=4, site=None),
    "cabinettype": IndexSpec("api.CabinetType", "/cabinet-types/{id}", weight=4, site=None),
    "cabletype": IndexSpec("api.CableType", "/cable-types/{id}", weight=5, site=None,
                           subtitle="manufacturer.name", body=("part_numbers",),
                           facets=("manufacturer",)),
    "traytype": IndexSpec("api.TrayType", "/tray-types/{id}", weight=5, site=None,
                          subtitle="kind", body=("description",)),
    "cable": IndexSpec("api.Cable", "/cables/{id}", weight=5, site=None, title="label",
                       facets=("status",)),
    "virtualchassis": IndexSpec("api.VirtualChassis", "/virtual-chassis/{id}", weight=8,
                                site="master.site", subtitle="master.name", body=("domain",)),
    "station": IndexSpec("api.Station", "/stations/{id}", weight=8,
                         subtitle="controller.name",
                         body=("description",)),
    "iosystem": IndexSpec("api.IoSystem", "/io-systems/{id}", weight=6,
                          subtitle="controller.name",
                          body=("description",)),
    "floorplanstack": IndexSpec("api.FloorPlanStack", "/floorplans/stacks/{id}", weight=6,
                                site="site", subtitle="location.name",
                                body=("description", "site.name")),
    "floorplan": IndexSpec("api.FloorPlan", "/floorplans/{id}", weight=5, site="site",
                           subtitle="stack.name", body=("location.name", "site.name")),
    "floorplantray": IndexSpec("api.FloorPlanTray", "/cable-trays/{id}", weight=5,
                               site="floor_plan.site", subtitle="floor_plan.name",
                               body=("kind", "description")),
    "cluster": IndexSpec("api.Cluster", "/clusters/{id}", weight=7, subtitle="type.name",
                         body=("type.name",), facets=("type", "group")),
    "clustertype": IndexSpec("api.ClusterType", "/cluster-types/{id}", weight=4, site=None),
    "clustergroup": IndexSpec("api.ClusterGroup", "/cluster-groups/{id}", weight=4, site=None),
    "virtualmachinegroup": IndexSpec("api.VirtualMachineGroup", "/vm-groups/{id}", weight=5,
                                     site="cluster.site", subtitle="cluster.name"),
    "virtualswitch": IndexSpec("api.VirtualSwitch", "/virtual-switches/{id}", weight=5, site=None),
    "contact": IndexSpec("api.Contact", "/contacts/{id}", weight=6, site=None, subtitle="title",
                         body=("title", "email", "phone")),
    "contactgroup": IndexSpec("api.ContactGroup", "/contact-groups/{id}", weight=4, site=None),
    "contactrole": IndexSpec("api.ContactRole", "/contact-roles/{id}", weight=3, site=None),
    "oncallteam": IndexSpec("oncall.OnCallTeam", "/on-call/{id}", weight=4, site=None),
    "certificaterequest": IndexSpec("monitoring.CertificateRequest", "/certificate-requests/{id}",
                                    weight=5, site=None, title="common_name"),
    "compliancerule": IndexSpec("compliance.ComplianceRule", "/compliance-rules/{id}", weight=4, site=None),
    "configcontext": IndexSpec("api.ConfigContext", "/config-contexts/{id}", weight=4, site=None),
    "exporttemplate": IndexSpec("api.ExportTemplate", "/export-templates/{id}", weight=3, site=None),
    "status": IndexSpec("api.Status", "/statuses/{id}", weight=3, site=None),
    "sensitivitylabel": IndexSpec(
        "api.SensitivityLabel", "/sensitivity-labels/{id}", weight=3, site=None
    ),
    "tag": IndexSpec("core.Tag", "/tags/{id}", weight=4, site=None),
    "dnszone": IndexSpec("integrations.DnsZone", "/dns-zones/{id}", weight=6, site=None),
    "dnsrecord": IndexSpec("integrations.DnsRecord", "/dns-records/{id}", weight=5, site=None,
                           tenant="zone.tenant", subtitle="zone.name", body=("zone.name", "value")),
    "windowsserverconnection": IndexSpec("integrations.WindowsServerConnection", "/windows-servers/{id}",
                                         weight=4, site=None, body=("host",)),
    "virtualizationsource": IndexSpec("integrations.VirtualizationSource", "/virtualization-sources/{id}",
                                      weight=4, site=None, body=("host",)),
    "servicenowconnection": IndexSpec("integrations.ServiceNowConnection", "/servicenow/{id}",
                                      weight=4, site=None, body=("instance",)),
    "catalystconnection": IndexSpec("integrations.CatalystConnection", "/catalyst/{id}",
                                    weight=4, site=None, body=("address",)),
    "automationtarget": IndexSpec("integrations.AutomationTarget", "/automation-targets/{id}",
                                  weight=3, site=None),
}

# Where the generic title comes from, first hit wins.
_TITLE_CANDIDATES = ("name", "ssid", "cid", "cidr", "prefix", "ip_address", "mac_address",
                     "asn", "common_name", "label")
# Generic body contributors.
_BODY_CANDIDATES = ("description", "comments", "slug", "model", "part_number", "serial_number",
                    "asset_tag", "order_ref", "dns_name", "rd", "domain", "host", "reservation_note", "email",
                    "phone", "title")
# Generic facet relations (key = attribute name; device_type is exposed as "type").
_FACET_RELATIONS = ("site", "role", "status", "platform", "device_type", "vrf", "cluster",
                    "provider", "manufacturer", "group", "type", "rir", "region", "rack", "vlan",
                    "cabinet")
_FACET_KEYS = {"device_type": "type"}


def _path(obj, path: str):
    """Follow ``a.b.c`` through related objects; None when any hop is missing."""
    cur = obj
    for part in path.split("."):
        if cur is None:
            return None
        try:
            cur = getattr(cur, part)
        except Exception:  # noqa: BLE001 - a missing relation is "no value"
            return None
    return cur


def _has_field(obj, name: str) -> bool:
    try:
        obj._meta.get_field(name)
    except Exception:  # noqa: BLE001
        return False
    return True


def _facet_values(rel) -> list[str]:
    if rel is None:
        return []
    out = []
    for attr in ("name", "slug", "model", "cid"):
        v = getattr(rel, attr, None)
        if v:
            f = fold(v)
            if f and f not in out:
                out.append(f)
    return out


def _title(obj, spec: IndexSpec) -> str:
    if spec.title:
        v = _path(obj, spec.title)
        if v not in (None, ""):
            return str(v)
    model_name = obj._meta.model_name
    if model_name == "vlan":
        return f"{obj.vlan_id} · {obj.name}"
    if model_name == "iprange":
        return f"{obj.start_address}-{obj.end_address}"
    if model_name == "cable":
        return obj.label or f"Cable #{getattr(obj, 'numid', '') or ''}".rstrip("# ")
    for attr in _TITLE_CANDIDATES:
        if _has_field(obj, attr):
            v = getattr(obj, attr, None)
            if v not in (None, ""):
                return str(v)
    return str(obj)


def _custom_values(obj) -> str:
    values = getattr(obj, "custom_fields", None)
    values = values if isinstance(values, dict) else {}
    bits = []
    for v in values.values():
        if isinstance(v, dict):
            v = v.get("name") or v.get("label") or ""
        elif isinstance(v, list):
            v = " ".join(str(x) for x in v)
        if v not in (None, "", False):
            bits.append(str(v))
    return " ".join(bits)


def _body(obj, spec: IndexSpec, skip=frozenset()) -> str:
    """The searchable text of ``obj``. ``skip`` leaves out some of the
    spec's related paths - search re-checks a hit without the names of
    related rows its reader may not view (#413)."""
    bits: list[str] = []
    for attr in _BODY_CANDIDATES:
        if _has_field(obj, attr):
            v = getattr(obj, attr, None)
            if v not in (None, ""):
                bits.append(str(v))
    for path in spec.body:
        if path in skip:
            continue
        v = _path(obj, path)
        if v not in (None, ""):
            bits.append(str(v))
    numid = getattr(obj, "numid", None)
    if numid is not None:
        bits.append(f"#{numid}")
    mac = getattr(obj, "mac_address", None)
    if mac:
        bits.append(re.sub(r"[^0-9a-f]", "", mac.lower()))
    if obj._meta.model_name == "vlan":
        bits.append(str(obj.vlan_id))
    bits.append(_custom_values(obj))
    text = " ".join(b for b in bits if b)
    return text[:_BODY_MAX]


def related_body_paths(model, spec: IndexSpec) -> list[tuple[str, str, str]]:
    """``(path, fk attname, related model)`` for each of the spec's body
    paths that names a related row - the first hop is a foreign key."""
    out = []
    for path in spec.body:
        head, dot, _rest = path.partition(".")
        if not dot:
            continue
        try:
            f = model._meta.get_field(head)
        except Exception:  # noqa: BLE001 - not a field of this model
            continue
        if f.is_relation and f.concrete and (f.many_to_one or f.one_to_one):
            out.append((path, f.attname, f.related_model))
    return out


def _facets(obj, spec: IndexSpec) -> dict:
    out: dict = {}
    for attr in (*_FACET_RELATIONS, *spec.facets):
        if not _has_field(obj, attr):
            continue
        try:
            rel = getattr(obj, attr, None)
        except Exception:  # noqa: BLE001
            continue
        if rel is None or isinstance(rel, (str, int)):
            continue
        vals = _facet_values(rel)
        if vals:
            out[_FACET_KEYS.get(attr, attr)] = vals
    if hasattr(obj, "tags") and _has_field(obj, "tags"):
        try:
            rows = list(tags_of(obj))
            tags = [fold(t.name) for t in rows] + [fold(t.slug) for t in rows]
        except Exception:  # noqa: BLE001
            tags = []
        tags = [t for t in dict.fromkeys(tags) if t]
        if tags:
            out["tag"] = tags
    return out


# Relations shown on a result row, in this order. Value is the related
# object's display name; status carries its colour so it renders as a pill.
_CONTEXT_RELATIONS = (
    ("status", "status"), ("site", "site"), ("location", "location"),
    ("region", "region"), ("rack", "rack"), ("cabinet", "cabinet"), ("station", "station"),
    ("role", "role"),
    ("device", "device"),
    ("vm", "vm"), ("device_type", "type"), ("platform", "platform"),
    ("cluster", "cluster"), ("vrf", "vrf"), ("vlan", "vlan"), ("provider", "provider"),
    ("manufacturer", "manufacturer"), ("group", "group"), ("rir", "rir"),
    ("prefix", "prefix"), ("assigned_device", "device"), ("assigned_interface", "interface"),
    ("primary_ip", "ip"), ("master", "master"), ("zone", "zone"),
)


def _display(rel) -> str:
    for attr in ("name", "model", "cid", "ssid", "cidr", "ip_address", "prefix", "label"):
        v = getattr(rel, attr, None)
        if v:
            if attr == "cidr" or attr == "ip_address" or attr == "prefix":
                return str(v)
            return str(v)
    return str(rel)


def _context(obj, spec: IndexSpec) -> dict:
    out: dict = {}
    for attr, key in _CONTEXT_RELATIONS:
        if key in out or not _has_field(obj, attr):
            continue
        try:
            rel = getattr(obj, attr, None)
        except Exception:  # noqa: BLE001
            continue
        if rel is None or isinstance(rel, (str, int)):
            continue
        if key == "status":
            out["status"] = {
                "name": rel.name,
                "color": getattr(rel, "color", "") or "",
                "text_color": getattr(rel, "text_color", "") or "",
            }
            continue
        if key == "vlan" and getattr(rel, "vlan_id", None) is not None:
            out["vlan"] = f"{rel.vlan_id} · {rel.name}"
            continue
        if key == "rack":
            pos = getattr(obj, "position", None)
            out["rack"] = f"{rel.name} · U{pos}" if pos else rel.name
            continue
        if key == "station":
            slot = getattr(obj, "station_slot", None)
            out["station"] = f"{rel.name} · slot {slot}" if slot is not None else rel.name
            continue
        if key == "cabinet":
            from .din import mm

            rail = getattr(obj, "din_rail", None)
            out["cabinet"] = (f"{rel.name} · {rail.label} @ {mm(obj.din_offset_mm)} mm"
                              if rail is not None else rel.name)
            continue
        out[key] = _display(rel)
    # Things worth reading off the row that aren't relations.
    for attr, key in (("dns_name", "dns"), ("serial_number", "serial"),
                      ("asset_tag", "asset"), ("part_number", "part")):
        if _has_field(obj, attr):
            v = getattr(obj, attr, None)
            if v:
                out[key] = str(v)
    if obj._meta.model_name == "interface" and getattr(obj, "device_id", None):
        site = getattr(obj.device, "site", None)
        if site is not None:
            out.setdefault("site", site.name)
    if obj._meta.model_name == "virtualmachine":
        vc = getattr(obj, "vcpus", None)
        mem = getattr(obj, "memory_mb", None)
        if vc or mem:
            out["size"] = " · ".join(
                b for b in (f"{vc} vCPU" if vc else "", f"{mem // 1024} GB" if mem and mem % 1024 == 0
                            else f"{mem} MB" if mem else "") if b
            )
    return out


def _owner_page(obj) -> str:
    """The page of the device or VM a routing row runs on (#217)."""
    if getattr(obj, "virtual_machine_id", None):
        return f"/virtual-machines/{obj.virtual_machine_id}"
    return f"/devices/{getattr(obj, 'device_id', '')}"


def entry_values(obj, spec: IndexSpec | None = None) -> dict | None:
    """The SearchEntry field values for ``obj``, or None when it must not be
    indexed (no tenant to scope it to)."""
    slug = obj._meta.model_name
    spec = spec or SPECS.get(slug)
    if spec is None:
        return None
    if spec.tenant == "":
        tenant = obj  # the tenant row itself
    else:
        tenant = _path(obj, spec.tenant)
    if tenant is None and slug != "tag":
        return None
    if slug == "rackpathway" and not obj.search_title:
        return None
    site = _path(obj, spec.site) if spec.site else None
    subtitle = _path(obj, spec.subtitle) if spec.subtitle else None
    numid = getattr(obj, "numid", None)
    return {
        "object_type": slug,
        "object_id": obj.pk,
        "tenant_id": getattr(tenant, "pk", None),
        "site_id": getattr(site, "pk", None) if site is not None and slug != "site" else None,
        "numid": int(numid) if isinstance(numid, int) else None,
        "title": _title(obj, spec)[:255],
        "subtitle": (str(subtitle) if subtitle not in (None, "") else "")[:255],
        "body": _body(obj, spec),
        "facets": _facets(obj, spec),
        "context": _context(obj, spec),
        "url": spec.url.format(
            id=obj.pk, mac_address=getattr(obj, "mac_address", ""),
            # Rows that live on another object's page (a BGP instance on its
            # device's Routing tab) link there.
            device_id=getattr(obj, "device_id", ""),
            application_id=getattr(obj, "application_id", ""),
            rack_id=getattr(obj, "rack_id", ""),
            pathway_key=getattr(obj, "resolved_key", ""),
            owner_page=_owner_page(obj),
        ),
        "weight": spec.weight,
    }


def index_object(obj) -> None:
    """Upsert one object's row. Never raises - the index must not break a save."""
    from .models import SearchEntry

    try:
        values = entry_values(obj)
        if values is None:
            SearchEntry.objects.filter(object_type=obj._meta.model_name, object_id=obj.pk).delete()
            return
        SearchEntry.objects.update_or_create(
            object_type=values["object_type"], object_id=values["object_id"], defaults=values
        )
    except Exception:  # noqa: BLE001
        logger.exception("search index: failed to index %s %s", obj._meta.model_name, obj.pk)


def unindex(model, pk) -> None:
    from .models import SearchEntry

    try:
        SearchEntry.objects.filter(object_type=model._meta.model_name, object_id=pk).delete()
    except Exception:  # noqa: BLE001
        logger.exception("search index: failed to drop %s %s", model._meta.model_name, pk)


def unindex_rows(model, pks) -> None:
    """:func:`unindex` for many rows at once. A row whose delete was undone
    keeps its entry."""
    from .models import SearchEntry

    try:
        with transaction.atomic():
            back = model._default_manager.filter(pk__in=pks).values_list("pk", flat=True)
            SearchEntry.objects.filter(
                object_type=model._meta.model_name, object_id__in=set(pks) - set(back)).delete()
    except Exception:  # noqa: BLE001
        logger.exception("search index: failed to drop %s rows", model._meta.model_name)


def indexed_models() -> list:
    out = []
    for spec in SPECS.values():
        try:
            out.append(apps.get_model(spec.model))
        except LookupError:
            continue
    return out


# Rows read and written per round trip of a rebuild.
_CHUNK = 1000

# Properties a spec path may name that read a foreign key underneath: a
# routing row's ``owner`` is its device or its virtual machine.
_PATH_ALIASES = {"owner": ("device", "virtual_machine"),
                 "owner_name": ("device", "virtual_machine")}


def _related_paths(model, path: str) -> set[str]:
    """``a.b.c`` as the ``select_related`` paths that cover it: the forward
    foreign-key and one-to-one hops it follows, through the aliases above."""
    out: set[str] = set()

    def walk(cur, parts, hops):
        if not parts:
            if hops:
                out.add("__".join(hops))
            return
        head, rest = parts[0], parts[1:]
        try:
            f = cur._meta.get_field(head)
        except Exception:  # noqa: BLE001 - a property, not a field
            f = None
        if f is not None and f.is_relation and f.concrete and (f.many_to_one or f.one_to_one):
            walk(f.related_model, rest, [*hops, head])
            return
        if f is None and head in _PATH_ALIASES:
            for alias in _PATH_ALIASES[head]:
                try:
                    af = cur._meta.get_field(alias)
                except Exception:  # noqa: BLE001
                    continue
                if af.is_relation and af.concrete:
                    walk(af.related_model, rest, [*hops, alias])
        if hops:
            out.add("__".join(hops))

    walk(model, path.split("."), [])
    return out


def rebuild_queryset(model, spec: IndexSpec):
    """``model``'s rows with every relation :func:`entry_values` reads joined
    in and the tags prefetched, so a row costs no query of its own (#567)."""
    from core.tags import TAGS

    paths = [spec.tenant, spec.site, spec.title, spec.subtitle, *spec.body, *spec.facets,
             *_FACET_RELATIONS, *(attr for attr, _key in _CONTEXT_RELATIONS),
             "din_rail", "device.site"]
    related: set[str] = set()
    for path in paths:
        if path:
            related |= _related_paths(model, path)
    # Drop prefixes: ``device__site`` already joins ``device``.
    keep = sorted(p for p in related if not any(q.startswith(p + "__") for q in related))
    qs = model.objects.all()
    if keep:
        qs = qs.select_related(*keep)
    try:
        tags = model._meta.get_field("tags")
    except Exception:  # noqa: BLE001
        tags = None
    if tags is not None and tags.many_to_many:
        qs = qs.prefetch_related(TAGS)
    return qs


_UPDATE_FIELDS = ("tenant", "site", "numid", "title", "subtitle", "body", "facets", "context",
                  "url", "weight", "updated_at")


def _reindex(slug: str, spec: IndexSpec, model, **filters) -> int:
    """Rewrite the rows of ``model`` (narrowed by ``filters``) ``_CHUNK`` at
    a time; the number of rows written."""
    from .models import SearchEntry

    qs = rebuild_queryset(model, spec).filter(**filters).order_by("pk")
    total = 0
    last = None
    while True:
        page = qs.filter(pk__gt=last) if last is not None else qs
        objs = list(page[:_CHUNK])
        if not objs:
            break
        last = objs[-1].pk
        rows, skipped = [], []
        for obj in objs:
            values = entry_values(obj, spec)
            if values is None:
                skipped.append(obj.pk)
            else:
                rows.append(SearchEntry(**values))
        with transaction.atomic():
            if rows:
                SearchEntry.objects.bulk_create(
                    rows, update_conflicts=True,
                    unique_fields=["object_type", "object_id"],
                    update_fields=list(_UPDATE_FIELDS),
                )
            if skipped:
                SearchEntry.objects.filter(object_type=slug, object_id__in=skipped).delete()
        total += len(rows)
    return total


def reindex_rows(model, pks) -> None:
    """Rewrite the entries of rows a bulk write changed without a save. Never
    raises, like ``index_object``, nor spoils the transaction it runs in."""
    pks = list(pks)
    slug = model._meta.model_name
    if not pks or slug not in SPECS:
        return
    try:
        # A savepoint when a transaction is open; the chunks commit one by one
        # when none is.
        with transaction.atomic() if connection.in_atomic_block else contextlib.nullcontext():
            _reindex(slug, SPECS[slug], model, pk__in=pks)
    except Exception:  # noqa: BLE001 - the index must not break a save
        logger.exception("search index: failed to rewrite %s rows", slug)


def rebuild(slugs=None, *, log=None) -> dict[str, int]:
    """Rebuild the index for every spec (or the given slugs).

    Each type is read in primary-key order, ``_CHUNK`` rows at a time with
    its relations joined in, and every chunk is upserted on its own, so
    memory stays bounded and no transaction is held for long. Rows are
    replaced in place, never deleted first: search keeps answering from the
    rows that are there while a rebuild runs, each old until it is rewritten.
    Rows of objects that are gone, or no longer indexable, are dropped."""
    from django.db.models import Exists, OuterRef

    from .models import SearchEntry

    counts: dict[str, int] = {}
    for slug, spec in SPECS.items():
        if slugs and slug not in slugs:
            continue
        try:
            model = apps.get_model(spec.model)
        except LookupError:
            continue
        total = _reindex(slug, spec, model)
        gone = SearchEntry.objects.filter(object_type=slug)
        if model._meta.pk.get_internal_type() == "UUIDField":
            gone = gone.exclude(Exists(model.objects.filter(pk=OuterRef("object_id"))))
        else:
            # An integer key (tags) is stored as UUID(int=pk), so it can't be
            # joined; such types are small, so compare the ids directly.
            gone = gone.exclude(object_id__in=[
                uuid.UUID(int=pk) for pk in model.objects.values_list("pk", flat=True)])
        gone.delete()
        counts[slug] = total
        if log:
            log(f"{slug}: {total}")
    return counts


# ─── signals ───────────────────────────────────────────────────────────────

# While a bulk operation runs, saves are collected here instead of indexed
# one by one; the collector indexes each object once at the end (#197).
_deferred: contextvars.ContextVar[dict | None] = contextvars.ContextVar(
    "search_index_deferred", default=None
)


@contextlib.contextmanager
def deferred(flush: bool = True):
    """Collect every save inside the block and index each object once when
    it ends - a row saved three times during an import costs one index
    write, and a dry run (``flush=False``) indexes nothing it rolled back."""
    pending: dict = {}
    token = _deferred.set(pending)
    try:
        yield pending
    finally:
        _deferred.reset(token)
        if flush:
            write_deferred(pending)


def write_deferred(pending: dict) -> None:
    """Write the collected entries, one read and one write per type. The rows
    are read back, so one whose save was undone gets no entry."""
    by_model: dict = {}
    gone: dict = {}
    for item in pending.values():
        if isinstance(item, _Gone):
            gone.setdefault(item.model, []).append(item.pk)
        elif not isinstance(item, _Renamed):
            by_model.setdefault(type(item), []).append(item.pk)
    for model, pks in gone.items():
        unindex_rows(model, pks)
    for model, pks in by_model.items():
        reindex_rows(model, pks)
    renamed: dict = {}
    for item in pending.values():
        if isinstance(item, _Renamed):
            renamed.setdefault(item.label, []).append(item.pk)
    for label, pks in renamed.items():
        # After the commit: the dependents can be thousands, and a queued
        # rewrite must read the new name.
        transaction.on_commit(lambda label=label, pks=pks: _cascade(label, pks))


def _on_save(sender, instance, **kwargs):
    if kwargs.get("raw"):
        return
    pending = _deferred.get()
    if pending is not None:
        pending[(instance._meta.label_lower, str(instance.pk))] = instance
        return
    index_object(instance)


def _on_delete(sender, instance, **kwargs):
    if going():
        return
    pending = _deferred.get()
    if pending is not None:
        pending.pop((instance._meta.label_lower, str(instance.pk)), None)
        # The instance loses its pk once the delete is through.
        pending[("gone", instance._meta.label_lower, str(instance.pk))] = _Gone(
            sender, instance.pk)
        return
    unindex(sender, instance.pk)


@dataclass(frozen=True)
class _Gone:
    """A row that was deleted while entries were being collected."""

    model: type
    pk: object


@dataclass(frozen=True)
class _Renamed:
    """A row whose name changed: what points at it is to be rewritten."""

    label: str
    pk: object


# ─── renames ───────────────────────────────────────────────────────────────
#
# A row's entry carries the names of related rows - a device's role and
# platform, an interface's device - in its body, facets and context. When
# one of those is renamed, the rows that point at it are rewritten: a
# handful inline, a large fan-out on the low queue. The nightly rebuild
# still catches what a bulk update() bypasses.

# The attributes an entry reads off a related row (see _facet_values, _display).
_NAME_ATTRS = ("name", "slug", "model", "cid", "ssid", "cidr", "prefix", "ip_address", "label")
# Above this many dependent rows the rewrite is queued instead of run inline.
_CASCADE_INLINE = 2000

_links_cache: dict | None = None


def _cascade_links() -> dict:
    """``{related model: [(spec slug, fk attname), ...]}`` - every one-hop
    foreign key whose target's name an entry shows or matches on."""
    global _links_cache
    if _links_cache is not None:
        return _links_cache
    out: dict = {}
    for slug, spec in SPECS.items():
        try:
            model = apps.get_model(spec.model)
        except LookupError:
            continue
        heads = {p.split(".")[0] for p in (*spec.body, *spec.facets, spec.subtitle or "")
                 if "." in p}
        heads |= {p for p in spec.facets if "." not in p}
        heads |= set(_FACET_RELATIONS) | {attr for attr, _key in _CONTEXT_RELATIONS}
        tenant_head = (spec.tenant or "").split(".")[0]
        for head in sorted(heads):
            if not head or head == tenant_head:
                continue
            try:
                f = model._meta.get_field(head)
            except Exception:  # noqa: BLE001 - a property, not a field
                continue
            if not (f.is_relation and f.concrete and (f.many_to_one or f.one_to_one)):
                continue
            links = out.setdefault(f.related_model, [])
            if (slug, f.attname) not in links:
                links.append((slug, f.attname))
    _links_cache = out
    return out


@cache
def _name_attrs(model) -> tuple[str, ...]:
    names = []
    for attr in _NAME_ATTRS:
        try:
            f = model._meta.get_field(attr)
        except Exception:  # noqa: BLE001
            continue
        if f.concrete and not f.is_relation:
            names.append(f.attname)
    return tuple(names)


def _names_of(model, values) -> tuple:
    """Name values in the form the database gives them, so an address set as
    text equals the same one read back."""
    out = []
    for attr, value in zip(_name_attrs(model), values, strict=True):
        try:
            value = model._meta.get_field(attr).to_python(value)
        except Exception:  # noqa: BLE001 - compared as it is
            pass
        out.append(None if value is None else str(value))
    return tuple(out)


def _on_related_pre_save(sender, instance, raw=False, using=None, update_fields=None, **kwargs):
    """Read the stored names before a save that may change them. Only a save
    pays for this: a hook on loading slowed every query (#576)."""
    instance._search_names = None
    if raw or instance.pk is None or instance._state.adding:
        return
    attrs = _name_attrs(sender)
    if update_fields is not None and not set(attrs) & set(update_fields):
        return
    row = sender._base_manager.using(using).filter(pk=instance.pk).values_list(*attrs).first()
    if row is not None:
        instance._search_names = _names_of(sender, row)


def reindex_dependents(label: str, pks, *, inline_max: int | None = None) -> int:
    """Rewrite the entries of every row pointing at one of ``label``/``pks`` (or
    a single key); the number of rows written. Fan-outs above ``inline_max``
    go to the queue."""
    if not isinstance(pks, (list, tuple)):
        pks = [pks]
    if len(pks) > _CHUNK:
        return sum(reindex_dependents(label, pks[i:i + _CHUNK], inline_max=inline_max)
                   for i in range(0, len(pks), _CHUNK))
    try:
        related = apps.get_model(label)
    except LookupError:
        return 0
    # Most rows have none of most kinds, and reading those with all that an
    # entry needs costs far more than asking whether there are any.
    there = []
    for slug, attname in _cascade_links().get(related, []):
        model = apps.get_model(SPECS[slug].model)
        rows = model._default_manager.filter(**{f"{attname}__in": pks})
        found = rows[: (inline_max or 0) + 1].count()
        if inline_max is not None and found > inline_max:
            _enqueue_dependents(label, pks)
            return 0
        if found:
            there.append((slug, model, attname))
    return sum(_reindex(slug, SPECS[slug], model, **{f"{attname}__in": pks})
               for slug, model, attname in there)


def _enqueue_dependents(label: str, pks) -> None:
    def go():
        try:
            import django_rq

            django_rq.get_queue("low").enqueue(reindex_dependents, label, [str(p) for p in pks],
                                               job_timeout=3600)
        except Exception:  # noqa: BLE001 - the nightly rebuild catches up
            logger.warning("search index: could not queue the rewrite after a rename",
                           exc_info=True)

    transaction.on_commit(go)


def _cascade(label: str, pks) -> None:
    try:
        reindex_dependents(label, pks, inline_max=_CASCADE_INLINE)
    except Exception:  # noqa: BLE001 - the index must not break a save
        logger.exception("search index: failed to rewrite the rows of %s %s", label, pks[:5])


def _on_related_save(sender, instance, created=False, **kwargs):
    if kwargs.get("raw"):
        return
    before = instance.__dict__.pop("_search_names", None)
    if created or before is None:
        return
    attrs = _name_attrs(sender)
    # A deferred name was not saved, so it did not change.
    now = _names_of(sender, (instance.__dict__.get(a, b) for a, b in zip(attrs, before, strict=True)))
    if before == now:
        return
    label = instance._meta.label_lower
    pending = _deferred.get()
    if pending is not None:
        pending[("cascade", label, str(instance.pk))] = _Renamed(label, instance.pk)
        return
    _cascade(label, [instance.pk])


def connect_signals() -> None:
    from django.db.models.signals import post_delete, post_save, pre_save

    for model in indexed_models():
        key = model._meta.label_lower
        post_save.connect(_on_save, sender=model, dispatch_uid=f"search:save:{key}", weak=False)
        post_delete.connect(_on_delete, sender=model, dispatch_uid=f"search:delete:{key}", weak=False)
    for model in _cascade_links():
        if not _name_attrs(model):
            continue
        key = model._meta.label_lower
        pre_save.connect(_on_related_pre_save, sender=model,
                         dispatch_uid=f"search:names:{key}", weak=False)
        post_save.connect(_on_related_save, sender=model,
                          dispatch_uid=f"search:rename:{key}", weak=False)
