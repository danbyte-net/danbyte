"""Which types an assistant or an MCP client may write.

The generic write tools reach every routed type, and what they are told to do
may come from text in a record. So the types that decide who has access, that
run code, or that hold a stored password or say where Danbyte sends something
are written by a person in the app, whatever the person's own rights are. This
holds for a write that would go into a change set too. Reading isn't touched.

A type in neither list is refused as well, and ``agents.tests_write_types``
fails until somebody has put it in one of them.
"""
from __future__ import annotations


def _of(what: str, where: str, *slugs: str) -> dict[str, tuple[str, str]]:
    return dict.fromkeys(slugs, (what, where))


#: Type -> what it is, and where a person does it.
BY_HAND: dict[str, tuple[str, str]] = {
    # Who has access
    **_of("Users", "/users", "user"),
    **_of("Groups", "/groups", "group"),
    **_of("Permissions", "/permissions", "objectpermission"),
    **_of("Sign-in providers", "/settings/sso", "identityprovider", "ssogroupmapping"),
    **_of("Directory groups", "/settings/ldap", "ldapgroupmapping"),
    **_of("Tenants", "/tenants", "tenant"),
    # What runs code or starts work elsewhere
    **_of("Scripts", "/scripts", "script", "scriptrun"),
    **_of("Automation targets", "/automation-targets", "automationtarget"),
    **_of("Deployments", "/deploy-runs", "deployrun"),
    **_of("Pipelines", "/pipelines", "deploypipeline", "deploypipelinerun"),
    **_of("Outpost releases", "/monitoring-engines", "outpostrelease"),
    **_of("Model packs", "/settings/device-library", "modelpack"),
    **_of("Backups", "/settings/backups",
          "backup", "backupschedule", "backuptarget", "restorerun"),
    # Stored passwords and keys, and the addresses they are sent to
    **_of("Virtualization sources", "/virtualization-sources", "virtualizationsource"),
    **_of("Windows server connections", "/windows-servers", "windowsserverconnection"),
    **_of("Catalyst Center connections", "/catalyst", "catalystconnection"),
    **_of("ServiceNow connections", "/servicenow", "servicenowconnection"),
    **_of("Shared credentials", "/settings/credentials", "sharedcredential"),
    **_of("Device credentials", "the page of the device", "devicecredential"),
    **_of("SSH host keys", "the page of the device", "sshhostkey"),
    **_of("Ways to connect", "/settings/connect", "connectprotocol"),
    **_of("SNMP profiles", "/monitoring/snmp", "snmpprofile"),
    **_of("Check templates", "/monitoring/checks", "checktemplate"),
    **_of("Certificate issuers", "/certificate-issuers", "issuer", "acmeorder"),
    **_of("Certificate requests", "/certificate-requests", "certificaterequest"),
    # Where Danbyte sends things by itself
    **_of("Webhooks", "/webhooks", "webhook"),
    **_of("Notification channels", "/alerts?tab=channels", "notificationchannel"),
    # Whom an alert reaches
    **_of("On-call teams", "/on-call",
          "oncallteam", "oncallrotation", "oncallshift", "oncallabsence"),
    **_of("Problems and their rules", "/problems", "problem", "problemrule"),
    **_of("SLA report schedules", "/monitoring/sla", "slareportschedule"),
}

#: One field of a type that is open otherwise.
FIELDS_BY_HAND: dict[str, dict[str, tuple[str, str]]] = {
    "slaagreement": {
        "report_recipients": ("The people an SLA report is sent to", "/monitoring/sla")},
}

#: Records of the network, and the catalogs and rules around them.
OPEN: frozenset[str] = frozenset("""
accessorytype aggregate alertrule antenna antennatemplate application applicationflow
applicationflowrequirement applicationgroup applicationgroupassignment areatype asn aspathlist
aspathlistrule auxport auxporttemplate bfdprofile bgpaddressfamily bgpinstance bgpneighboraf
bgppeergroup bgpsession blueprint blueprintdeployment board buildingmaterial cabinet cabinetrole cabinettype
cable cableroute cabletype cableway catalystchange catalystlink certificate certificateassignment
certificatebinding changelogentry checkassignment circuit circuittermination circuittype cluster
clustergroup clustertype community communitylist communitylistrule compliancerule configbundle
configcontext consoleport consoleporttemplate consoleserverport consoleserverporttemplate
contact contactassignment contactgroup contactrole coolingfeed coolingintake
coolingintaketemplate coolingoutflow coolingoutflowtemplate coolingsource customfield
customfieldgroup dependencymedium device devicebay devicebaytemplate deviceconfigsnapshot
deviceconfigstate devicedependency devicerole devicetype devicetypeservice dhcplease
dhcpreservation dhcpscope dnsdrift dnsrecord dnszone document documentcategory eigrpinstance
eigrpinterface eolproduct ethernetsegment ethernetsegmentmember eventimpact exporttemplate
fhrpgroup fhrpgroupassignment floorplan floorplanarea floorplanlabel floorplanraisedfloorarea
floorplanstack floorplantile floorplantray floorplanwall floortiletype frontport
frontporttemplate holidaycalendar installedsoftware interface interfacetemplate inventoryitem
inventoryitemtemplate iodevice iosystem ipaddress iprange iprole ipsecprofile isisinstance
isisinterface l2vpn l2vpntermination labeltemplate ldpinstance location locationtype macaddress
maintenanceevent manufacturer milestone module modulebay modulebaytemplate
modulefrontporttemplate moduleinterfacetemplate modulepowerporttemplate modulerearporttemplate
moduletype monitoringdenysubnet monitoringpolicy monitoringprofile natrule
notificationsubscription ospfarea ospfinstance ospfinterface plannedchange platform
platformgroup platformtarget platformversion policyrule portpart portreservation portutilizationrule powerfeed poweroutlet
poweroutlettemplate powerpanel powerport powerporttemplate prefix prefixlist prefixlistrule
prefixrole provider providernetwork rack rackkit rackpathway rackrole racktype racktypeaccessory
rearport rearporttemplate redistribution region rir roa room routetarget routingkeychain
routingpolicy routingpolicyrule rpkicache sensitivitylabel service servicenowchange
servicenowlink servicetemplate silence site sitemapoutline sitemarker slaagreement slacheckgroup
slaexclusion slaincidentcause slaincidentfollowup slamember slatemplate snmpsensor staticroute
station status supportcontract supportcoverage tag tagrule task tasklabel tasklink taskstatus
tenantgroup topologyview traylaneset traytype tunnel tunnelgroup tunneltermination virtchange virtnetwork
virtplacementrule virtualchassis virtualdisk virtualmachine virtualmachinegroup virtualswitch
vlan vlangroup vminterface vrf vtep vtepmembership watchedendpoint wirelesslan wirelesslangroup
zone
""".split())


def why_not(slug: str, payload=None) -> str:
    """Why an assistant can't write this, in one sentence, or an empty string."""
    found = BY_HAND.get(slug)
    if found is None and slug not in OPEN:
        found = ("Objects of this type", "their own page")
    if found is None and isinstance(payload, dict):
        fields = FIELDS_BY_HAND.get(slug, {})
        found = next((fields[k] for k in payload if k in fields), None)
    if found is None and slug == "plannedchange" and isinstance(payload, dict):
        # A change planned for somebody to apply is a write of what it changes.
        inner = str(payload.get("object_type") or "").rsplit(".", 1)[-1].strip().lower()
        return why_not(inner, payload.get("payload")) if inner else ""
    if found is None:
        return ""
    return "{} can only be changed by a person, not by an assistant or an agent: do it in " \
           "Danbyte on {}.".format(*found)
