"""What a change set takes, and why it doesn't take the rest.

Every endpoint that creates, edits or deletes a record is in one of the three
groups here; ``planning/tests_change_set_types.py`` fails for one that is not.
The web app reads them (``GET /api/change-sets/types/``) to say so before
anybody fills in a form.

Before a type goes into :data:`TAKEN`, look at what its viewset and signals do
besides writing rows. A review does the changes for real and undoes them, and
that undoes the database only: a call to another system, a mail, a queued job
or a file must wait for ``transaction.on_commit``. :mod:`core.trial` stops what
slips through.
"""
from __future__ import annotations

from core.trial import KeptLocal

TAKEN: frozenset[str] = frozenset({
    # Places
    "api.region", "api.site", "api.location", "api.locationtype", "api.room", "api.zone",
    "api.areatype", "api.buildingmaterial", "api.sitemarker", "api.sitemapoutline",
    # Racks and devices
    "api.rack", "api.rackrole", "api.racktype", "api.racktypeaccessory", "api.cabinet",
    "api.cabinetrole", "api.cabinettype", "api.device", "api.devicerole", "api.devicetype",
    "api.manufacturer", "api.platform", "api.platformgroup",
    "api.platformversion", "api.platformtarget", "api.module",
    "api.moduletype", "api.virtualchassis", "api.station", "api.iosystem", "api.iodevice",
    "api.devicedependency", "api.dependencymedium", "api.devicetypeservice",
    # Ports, parts and cables
    "api.interface", "api.frontport", "api.rearport", "api.consoleport",
    "api.consoleserverport", "api.powerport", "api.poweroutlet", "api.auxport",
    "api.antenna", "api.devicebay", "api.modulebay",
    "api.inventoryitem", "api.macaddress", "api.cable", "api.cabletype", "api.traytype",
    "api.portreservation",
    "api.cableroute", "api.rackpathway", "api.cableway",
    # What a device or module type brings
    "api.interfacetemplate", "api.frontporttemplate", "api.rearporttemplate",
    "api.consoleporttemplate", "api.consoleserverporttemplate", "api.powerporttemplate",
    "api.poweroutlettemplate", "api.auxporttemplate", "api.antennatemplate",
    "api.coolingintaketemplate", "api.coolingoutflowtemplate", "api.devicebaytemplate",
    "api.modulebaytemplate", "api.inventoryitemtemplate", "api.moduleinterfacetemplate",
    "api.modulefrontporttemplate", "api.modulerearporttemplate",
    "api.modulepowerporttemplate",
    # Power and cooling
    "api.powerpanel", "api.powerfeed", "api.coolingsource", "api.coolingfeed",
    "api.coolingintake", "api.coolingoutflow",
    # Addressing
    "api.prefix", "api.ipaddress", "api.iprange", "api.aggregate", "api.rir",
    "api.asn", "api.vlan", "api.vlangroup", "api.vrf", "api.routetarget",
    "api.fhrpgroup", "api.fhrpgroupassignment", "api.iprole", "api.prefixrole",
    "api.service", "api.servicetemplate", "api.natrule",
    # DHCP and DNS kept in Danbyte; see :func:`on_a_server` for the others
    "integrations.dhcpscope", "integrations.dhcpreservation",
    "integrations.dnszone", "integrations.dnsrecord",
    # Circuits, tunnels, wireless
    "api.provider", "api.providernetwork", "api.circuit", "api.circuittype",
    "api.circuittermination", "api.tunnel", "api.tunnelgroup",
    "api.tunneltermination", "api.ipsecprofile", "api.wirelesslan",
    "api.wirelesslangroup", "api.l2vpn", "api.l2vpntermination",
    # Virtual machines
    "api.cluster", "api.clustergroup", "api.clustertype", "api.virtualmachine",
    "api.virtualmachinegroup", "api.vminterface", "api.virtualdisk", "api.virtualswitch",
    # Applications and software
    "api.application", "api.applicationgroup", "api.applicationgroupassignment",
    "api.applicationflow", "api.applicationflowrequirement", "api.installedsoftware",
    # Contacts, support, catalogs, templates
    "api.contact", "api.contactgroup", "api.contactrole", "api.contactassignment",
    "api.status", "api.sensitivitylabel", "api.documentcategory",
    "api.supportcontract", "api.supportcoverage", "api.configcontext", "api.configbundle",
    "api.exporttemplate", "api.labeltemplate",
    # Tags, custom fields, compliance
    "core.tag", "customization.customfield", "customization.customfieldgroup",
    "compliance.compliancerule", "compliance.eolproduct",
    # Routing
    "routing.prefixlist", "routing.prefixlistrule", "routing.community",
    "routing.communitylist", "routing.communitylistrule",
    "routing.aspathlist", "routing.aspathlistrule", "routing.routingpolicy",
    "routing.routingpolicyrule", "routing.policyrule", "routing.bfdprofile",
    "routing.staticroute", "routing.redistribution", "routing.bgpinstance",
    "routing.bgpaddressfamily", "routing.bgppeergroup", "routing.bgpsession",
    "routing.bgpneighboraf", "routing.ospfarea",
    "routing.ospfinstance", "routing.ospfinterface", "routing.isisinstance",
    "routing.isisinterface", "routing.eigrpinstance", "routing.eigrpinterface",
    "routing.ldpinstance", "routing.vtep", "routing.vtepmembership",
    "routing.ethernetsegment", "routing.ethernetsegmentmember",
    "routing.roa", "routing.rpkicache",
})


def _group(reason, *names) -> dict[str, str]:
    return dict.fromkeys(names, reason)


#: Not by design: waiting in a set would be wrong or unsafe. An endpoint
#: without a model of its own goes by its viewset's name.
NEVER: dict[str, str] = {
    **_group("Accounts and permissions are saved right away",
             "auth.user", "auth.group", "auth_api.objectpermission",
             "auth_api.identityprovider", "auth_api.ldapgroupmapping",
             "auth_api.ssogroupmapping", "ApiTokenViewSet"),
    **_group("Passwords and keys can't wait in a change set, where others could read them",
             "integrations.windowsserverconnection", "integrations.virtualizationsource",
             "integrations.catalystconnection", "integrations.servicenowconnection",
             "integrations.automationtarget", "integrations.webhook",
             "prtg.prtgconnection", "prtg.prtgcredential", "zabbix.zabbixconnection",
             "oxidized.oxidizedconnection", "monitoring.sharedcredential",
             "monitoring.devicecredential", "monitoring.snmpprofile",
             "monitoring.sshhostkey", "monitoring.issuer", "monitoring.certificate",
             "monitoring.certificaterequest", "monitoring.notificationchannel",
             "routing.routingkeychain", "backups.backuptarget"),
    **_group("Settings are saved right away", "FiberSettingsViewSet", "planning.approvalrule"),
    **_group("This is only yours, so it is saved right away",
             "BookmarkViewSet", "BookmarkFolderViewSet", "SavedFilterViewSet",
             "DashboardViewSet", "api.topologyview", "monitoring.notificationsubscription"),
    **_group("This comes from a sync and is settled with the other system right away",
             "integrations.catalystchange", "integrations.catalystlink",
             "integrations.dnsdrift", "integrations.servicenowchange",
             "integrations.servicenowlink", "integrations.virtchange",
             "integrations.virtnetwork", "integrations.virtplacementrule",
             "oxidized.oxidizednodelink", "prtg.prtgchange", "prtg.prtgdevicelink",
             "prtg.prtgsensorpin", "prtg.prtgadoptionrule", "prtg.prtgretirerule",
             "prtg.prtgpolicy", "prtg.prtgsensorprofile", "zabbix.zabbixchange",
             "zabbix.zabbixhostlink", "zabbix.zabbixadoptionrule",
             "zabbix.zabbixprovisionrule"),
    **_group("This starts work right away",
             "integrations.deployrun", "integrations.deploypipeline",
             "integrations.deploypipelinerun", "backups.backup", "backups.backupschedule",
             "scripting.script", "compliance.tagrule"),
    **_group("This is about the work itself, not about your network",
             "planning.board", "planning.changeset", "planning.milestone",
             "planning.plannedchange", "planning.task", "planning.tasklabel",
             "planning.tasklink", "planning.taskstatus"),
    **_group("Who is on call is saved right away",
             "oncall.oncallteam", "oncall.oncallrotation", "oncall.oncallshift",
             "oncall.oncallabsence"),
    **_group("Who is responsible for what is saved right away", "problems.problemrule"),
    **_group("This is set for the whole installation, not for one tenant",
             "core.tenant", "core.tenantgroup", "MonitoringEngineViewSet",
             "monitoring.outpostrelease", "OuiRangeViewSet", "api.modelpack"),
}

#: Could be taken once somebody sees to what the reason names.
LATER: dict[str, str] = {
    # Drawn with many small saves, and its drawings are files.
    **_group("Floor plans can't go into a change set yet",
             "api.floorplan", "api.floorplanarea", "api.floorplanlabel",
             "api.floorplanraisedfloorarea", "api.floorplanstack", "api.floorplantile",
             "api.floorplantray", "api.floorplanwall", "api.floortiletype",
             "api.traylaneset"),
    # A file is stored when it is sent, and a rollback leaves it behind.
    **_group("Files can't go into a change set yet",
             "api.document", "api.accessorytype", "api.rackkit"),
    # Checks and alerts start from these rows, in processes that read them
    # whenever they like.
    **_group("Monitoring settings can't go into a change set yet",
             "monitoring.alertrule", "monitoring.certificateassignment",
             "monitoring.checkassignment", "monitoring.checktemplate",
             "monitoring.connectprotocol", "monitoring.eventimpact",
             "monitoring.holidaycalendar", "monitoring.maintenanceevent",
             "monitoring.monitoringdenysubnet", "monitoring.monitoringpolicy",
             "monitoring.monitoringprofile", "monitoring.portutilizationrule",
             "monitoring.silence", "monitoring.slaagreement", "monitoring.slacheckgroup",
             "monitoring.slaexclusion", "monitoring.slaincidentcause",
             "monitoring.slaincidentfollowup", "monitoring.slamember",
             "monitoring.slareportschedule", "monitoring.slatemplate",
             "monitoring.snmpsensor", "monitoring.watchedendpoint",
             "discovery.inventoryprofile"),
    # Not written through the main router's viewsets, which collecting needs.
    **_group("This can't go into a change set yet",
             "blueprints.blueprint", "deliveries.delivery", "profiles.deviceprofile",
             "profiles.deviceprofileassignment", "vulnerabilities.vulnerabilityexception",
             "ProductMappingViewSet", "JournalEntryViewSet", "PanelLayoutViewSet"),
}


def why_not(name: str) -> str:
    """Why a type (or viewset) can't go into a set, in a sentence."""
    return NEVER.get(name) or LATER.get(name) or "This can't go into a change set yet"


# ─── DHCP and DNS on a server ────────────────────────────────────────────────

#: DHCP is written to the server as it is saved. A DNS zone or record of a
#: server is not (yet), but the sync with that server owns it all the same.
ON_A_SERVER = {
    "dhcp": "The DHCP server is changed at once, so this can't wait in a change set. "
            "Leave the change set to save it live.",
    "dns": "It belongs to a synced DNS server, so it can't wait in a change set. "
           "Leave the change set to save it live.",
    "azure": "It is read from Azure, so it can't wait in a change set. "
             "Leave the change set to save it live.",
}

#: Per type: the key that names what it hangs under, and that type.
_UNDER = {
    "integrations.dhcpscope": ("connection", None),
    "integrations.dhcpreservation": ("scope", "integrations.dhcpscope"),
    "integrations.dnszone": ("connection", None),
    "integrations.dnsrecord": ("zone", "integrations.dnszone"),
}


def on_a_server(label, payload=None, obj=None) -> str:
    """The key that puts this record on a DHCP or DNS server, or "". Asked
    before its viewset is: that one talks to the server as it saves, and a
    review can't take that back."""
    from django.apps import apps
    from django.core.exceptions import ValidationError

    if label not in _UNDER:
        return ""
    key, parent = _UNDER[label]
    if obj is not None:
        top = obj if parent is None else getattr(obj, key)
        if top.connection_id is not None or getattr(top, "source_id", None) is not None:
            return key
    named = (payload or {}).get(key)
    if not named:
        return ""
    if parent is None:
        return key
    try:
        found = apps.get_model(parent).objects.filter(pk=named).first()
    except (ValidationError, ValueError, TypeError):
        return ""  # not an id: its own form says so
    return key if found is not None and (
        found.connection_id or getattr(found, "source_id", None)) else ""


def _in_azure(label, payload, obj) -> bool:
    from integrations.models import DnsZone

    if label == "integrations.dnsrecord":
        named = (payload or {}).get("zone")
        obj = DnsZone.objects.filter(pk=named).first() if named else getattr(obj, "zone", None)
    return bool(getattr(obj, "source_id", None))


def refuse_server(label, payload=None, obj=None) -> None:
    key = on_a_server(label, payload, obj)
    if key:
        said = ON_A_SERVER["dhcp" if label.startswith("integrations.dhcp") else (
            "azure" if _in_azure(label, payload, obj) else "dns")]
        raise KeptLocal({key: said} if payload else {"detail": said})
