"""Getting started: the recommended next steps after first-time setup
(docs/features/onboarding.md#getting-started).

One registry, in the order the list shows. Each :class:`Item` says who may
act on it (``visible``) and whether it is done (``done``), both worked out
from real data in the active tenant - never from a click. ``done`` is one
cheap query (an ``exists()``), run only for items the user may see.

An item is shown only to a user the server lets do what it links to: the
RBAC helpers decide, not the page. ``interests`` ties an item to the setup
wizard's Use step; an item with interests is listed when the tenant picked
none of them yet (no answer = the full list) or picked one of them. The
integration items are listed while their switch is on.
"""
from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field

INTERESTS = [
    ("ipam", "IP address management"),
    ("racks", "Racks and cabling"),
    ("monitoring", "Monitoring"),
    ("floorplans", "Floor plans and 3D"),
    ("virtualization", "Virtualization"),
    ("automation", "Automation"),
]
INTEREST_IDS = [i for i, _ in INTERESTS]


class Ctx:
    """The user and tenant one checklist is worked out for, with the
    lookups several items share read once."""

    def __init__(self, user, tenant):
        self.user = user
        self.tenant = tenant
        self._memo: dict = {}

    def _get(self, key, fn):
        if key not in self._memo:
            self._memo[key] = fn()
        return self._memo[key]

    def can(self, slug: str, action: str) -> bool:
        from auth_api import rbac

        return self._get(("can", slug, action),
                         lambda: rbac.has_action(self.user, self.tenant, slug, action))

    @property
    def tenant_admin(self) -> bool:
        from auth_api.permissions import can_manage_admin

        return self._get("tadmin", lambda: can_manage_admin(self.user, self.tenant))

    @property
    def deployment_admin(self) -> bool:
        from auth_api.permissions import can_manage_deployment

        return self._get("dadmin", lambda: can_manage_deployment(self.user))

    @property
    def may_install_packs(self) -> bool:
        from api.model_pack_install import may_install

        return self._get("packs", lambda: may_install(self.user, self.tenant))

    @property
    def state(self) -> dict:
        from .models import TenantSettings

        def read():
            raw = (TenantSettings.objects.filter(tenant=self.tenant)
                   .values_list("onboarding_state", flat=True).first())
            return raw if isinstance(raw, dict) else {}

        return self._get("state", read)

    @property
    def interests(self) -> set[str]:
        raw = self.state.get("interests")
        return {i for i in raw if i in INTEREST_IDS} if isinstance(raw, list) else set()

    @property
    def deployment(self):
        from .models import DeploymentSettings

        return self._get("dep", DeploymentSettings.load)

    def integration(self, key: str) -> bool:
        from integrations.toggles import integration_enabled

        return self._get(("int", key), lambda: integration_enabled(self.tenant, key))


@dataclass(frozen=True)
class Item:
    id: str
    title: str
    detail: str
    to: str
    docs: str
    visible: Callable[[Ctx], bool]
    done: Callable[[Ctx], bool]
    interests: tuple[str, ...] = field(default=())
    #: An integration toggle key (integrations.toggles.KEYS) the item needs on.
    integration: str = ""
    hash: str = ""

    def listed(self, ctx: Ctx) -> bool:
        if self.integration and not ctx.integration(self.integration):
            return False
        if self.interests and ctx.interests and not (ctx.interests & set(self.interests)):
            return False
        return self.visible(ctx)


# ── probes ──────────────────────────────────────────────────────────────────

def _site(ctx):
    from api.models import Site

    return Site.objects.filter(tenant=ctx.tenant).exists()


def _packs(ctx):
    from api.models import ModelPack

    return ModelPack.objects.filter(tenant=ctx.tenant, status="installed").exists()


def _prefix(ctx):
    from api.models import Prefix

    return Prefix.objects.filter(tenant=ctx.tenant).exists()


def _netbox(ctx):
    from integrations.models import NetBoxImportRun

    return NetBoxImportRun.objects.filter(tenant=ctx.tenant, status="success").exists()


def _discovered(ctx):
    from django.db.models import Q

    from api.models import Prefix

    return Prefix.objects.filter(
        Q(last_discovered_at__isnull=False) | Q(auto_discover=True), tenant=ctx.tenant
    ).exists()


def _racked(ctx):
    from api.models import Device

    return Device.objects.filter(tenant=ctx.tenant, rack__isnull=False).exists()


def _monitored(ctx):
    from monitoring.models import CheckAssignment

    return CheckAssignment.objects.filter(tenant=ctx.tenant, prefix__isnull=False).exists()


def _compliance(ctx):
    from compliance.models import ComplianceRule

    return ComplianceRule.objects.filter(tenant=ctx.tenant).exists()


def _floorplan(ctx):
    from api.models import FloorPlan

    return FloorPlan.objects.filter(tenant=ctx.tenant).exists()


def _email(ctx):
    from .effective_settings import effective_email

    row = effective_email(ctx.tenant)
    return bool(row.email_enabled and (row.smtp_host or "").strip())


def _address(ctx):
    from .public_url import public_url

    return bool(public_url())


def _backups(ctx):
    from backups.models import BackupSchedule

    return BackupSchedule.objects.filter(enabled=True).exists()


def _people(ctx):
    from django.db.models import Q

    from auth_api.models import IdentityProvider, UserProfile

    from .models import TenantSettings

    dep = ctx.deployment
    if dep.ldap_enabled:
        return True
    if TenantSettings.objects.filter(tenant=ctx.tenant, override_ldap=True,
                                     ldap_enabled=True).exists():
        return True
    if IdentityProvider.objects.filter(Q(tenant__isnull=True) | Q(tenant=ctx.tenant),
                                       enabled=True).exists():
        return True
    return UserProfile.objects.filter(tenants=ctx.tenant).count() > 1


def _empty_site_groups(ctx) -> bool:
    from auth_api.site_access import may_set_up, memberless

    return may_set_up(ctx.user, ctx.tenant) and memberless(ctx.tenant)


def _updates(ctx):
    dep = ctx.deployment
    return bool(dep.disable_update_check or dep.auto_update_enabled
                or dep.setup_completed_at)


def _virt(kind):
    def probe(ctx):
        from integrations.models import VirtualizationSource

        return VirtualizationSource.objects.filter(tenant=ctx.tenant, kind=kind).exists()
    return probe


def _windows(flag):
    def probe(ctx):
        from integrations.models import WindowsServerConnection

        return WindowsServerConnection.objects.filter(tenant=ctx.tenant, **{flag: True}).exists()
    return probe


def _zabbix(ctx):
    from zabbix.models import ZabbixConnection

    return ZabbixConnection.objects.filter(tenant=ctx.tenant).exists()


def _prtg(ctx):
    from prtg.models import PrtgConnection

    return PrtgConnection.objects.filter(tenant=ctx.tenant).exists()


def _oxidized(ctx):
    from oxidized.models import OxidizedConnection

    return OxidizedConnection.objects.filter(tenant=ctx.tenant).exists()


def _catalyst(ctx):
    from integrations.models import CatalystConnection

    return CatalystConnection.objects.filter(tenant=ctx.tenant).exists()


def _servicenow(ctx):
    from integrations.models import ServiceNowConnection

    return ServiceNowConnection.objects.filter(tenant=ctx.tenant).exists()


def _discovery(ctx):
    from discovery.models import InventoryProfile

    return InventoryProfile.objects.filter(tenant=ctx.tenant).exists()


def _tokens(ctx):
    from auth_api.models import ApiToken

    return ApiToken.objects.filter(tenant=ctx.tenant).exists()


def _chat(ctx):
    return bool((ctx.deployment.ai_provider or "").strip())


def _netbox_wanted(ctx) -> bool:
    return bool(ctx.state.get("netbox_import"))


# ── the registry, in list order ─────────────────────────────────────────────

ITEMS: list[Item] = [
    Item("site", "Add your first site", "A datacenter, office or rack room.",
         "/sites/new", "organization/",
         visible=lambda c: c.can("site", "add"), done=_site),
    Item("packs", "Install device library packs", "Device types with photos and 3D models.",
         "/device-library", "dcim/model-packs/",
         visible=lambda c: c.may_install_packs, done=_packs),
    Item("netbox", "Import from NetBox", "Bring sites, prefixes and devices across.",
         "/import/netbox", "features/netbox-import/",
         visible=lambda c: _netbox_wanted(c) and c.tenant_admin, done=_netbox),
    Item("prefix", "Add your first prefix", "An IP range to plan addresses in.",
         "/prefixes/new", "ipam/",
         visible=lambda c: not _netbox_wanted(c) and c.can("prefix", "add"), done=_prefix,
         interests=("ipam", "monitoring")),
    Item("discover", "Discover the network", "Sweep a prefix for live addresses.",
         "/prefixes", "monitoring/",
         visible=lambda c: c.can("prefix", "change"), done=_discovered,
         interests=("ipam", "monitoring")),
    Item("rack", "Add and rack devices", "Put a device in a rack to see it in elevations.",
         "/devices/new", "dcim/racks/",
         visible=lambda c: c.can("device", "add"), done=_racked,
         interests=("racks", "floorplans")),
    Item("floorplan", "Draw a floor plan", "Rooms, racks and cable routes, in 2D and 3D.",
         "/floorplans/new", "features/floor-plans/",
         visible=lambda c: c.can("floorplan", "add"), done=_floorplan,
         interests=("floorplans",)),
    Item("monitor", "Monitor a prefix", "Assign a check to a prefix and its addresses.",
         "/monitoring/checks", "monitoring/",
         visible=lambda c: c.can("checkassignment", "add"), done=_monitored,
         interests=("monitoring",)),
    Item("compliance", "Check your data quality",
         "Find missing sites, serial numbers and gateways.",
         "/compliance", "features/compliance/",
         visible=lambda c: c.can("compliancerule", "add"), done=_compliance),
    Item("email", "Set up email delivery", "Alerts, digests and password resets.",
         "/settings/email", "features/email/",
         visible=lambda c: c.tenant_admin, done=_email),
    Item("address", "Set the address of Danbyte", "Without the address, emails and messages have no links.",
         "/settings/network", "features/email/#address-of-danbyte",
         visible=lambda c: c.deployment_admin, done=_address),
    Item("backups", "Schedule backups", "Regular archives of the database and media.",
         "/settings/backups", "getting-started/backup-restore/",
         visible=lambda c: c.deployment_admin, done=_backups),
    Item("people", "Invite people or connect a directory", "Users, LDAP or single sign-on.",
         "/users", "features/permissions/",
         visible=lambda c: c.tenant_admin, done=_people),
    # Listed only while there is something to do, so it is never "done".
    Item("site-groups", "Add people to your site groups", "Give each site's IT its group.",
         "/users", "access/local-it/",
         visible=_empty_site_groups, done=lambda c: False),
    Item("updates", "Choose how updates arrive", "Checks, automatic updates or offline.",
         "/settings/updates", "getting-started/upgrading/",
         visible=lambda c: c.deployment_admin, done=_updates),
    # One per integration that is switched on: its connection.
    Item("int-proxmox", "Connect Proxmox VE", "Add a source to sync VMs from.",
         "/virtualization-sources", "features/external-sync/",
         visible=lambda c: c.tenant_admin, done=_virt("proxmox"),
         integration="virt_proxmox"),
    Item("int-vcenter", "Connect vCenter", "Add a source to sync VMs from.",
         "/virtualization-sources", "features/external-sync/",
         visible=lambda c: c.tenant_admin, done=_virt("vcenter"),
         integration="virt_vcenter"),
    Item("int-vcloud", "Connect Cloud Director", "Add a source to sync VMs from.",
         "/virtualization-sources", "features/external-sync/",
         visible=lambda c: c.tenant_admin, done=_virt("vcloud"),
         integration="virt_vcloud"),
    Item("int-datalix", "Connect Datalix", "Add a source to read your servers from.",
         "/virtualization-sources", "features/virt-datalix/",
         visible=lambda c: c.tenant_admin, done=_virt("datalix"),
         integration="virt_datalix"),
    Item("int-azure", "Connect Azure", "Add a source to read your virtual networks from.",
         "/virtualization-sources", "features/virt-azure/",
         visible=lambda c: c.tenant_admin, done=_virt("azure"),
         integration="virt_azure"),
    Item("int-dhcp", "Connect a DHCP server", "Add a Windows server to sync scopes from.",
         "/windows-servers", "features/external-sync/",
         visible=lambda c: c.tenant_admin, done=_windows("dhcp_enabled"),
         integration="dhcp"),
    Item("int-dns", "Connect a DNS server", "Add a Windows server to read zones from.",
         "/windows-servers", "features/external-sync/",
         visible=lambda c: c.tenant_admin, done=_windows("dns_enabled"),
         integration="dns"),
    Item("int-zabbix", "Connect Zabbix", "The server and API token to read from.",
         "/zabbix", "monitoring/zabbix/",
         visible=lambda c: c.tenant_admin, done=_zabbix, integration="zabbix"),
    Item("int-prtg", "Connect PRTG", "The core server and API key to read from.",
         "/prtg", "monitoring/",
         visible=lambda c: c.tenant_admin, done=_prtg, integration="prtg"),
    Item("int-oxidized", "Connect Oxidized", "The oxidized-web address to read configs from.",
         "/oxidized", "features/oxidized/",
         visible=lambda c: c.tenant_admin, done=_oxidized, integration="oxidized"),
    Item("int-servicenow", "Connect ServiceNow", "The instance and login to read from.",
         "/servicenow", "features/servicenow/",
         visible=lambda c: c.tenant_admin, done=_servicenow, integration="servicenow"),
    Item("int-catalyst", "Connect Catalyst Center", "The controller and login to read from.",
         "/catalyst", "features/catalyst-center/",
         visible=lambda c: c.tenant_admin, done=_catalyst, integration="catalyst"),
    Item("int-discovery", "Create a discovery profile", "What to read, where, and how often.",
         "/discovery", "features/discovery-getting-started/",
         visible=lambda c: c.tenant_admin, done=_discovery, integration="discovery"),
    Item("int-agents", "Create a token for an agent", "An API token for your assistant.",
         "/agent-access", "features/agent-access/",
         visible=lambda c: c.tenant_admin, done=_tokens, integration="ai"),
    Item("int-chat", "Choose the assistant's model", "The provider the chat talks to.",
         "/settings/integrations#assistant-model", "features/assistant/",
         visible=lambda c: c.deployment_admin, done=_chat, integration="ai_chat"),
]


def checklist(user, tenant) -> list[dict]:
    """The items ``user`` may act on in ``tenant``, in order, each with
    whether it is done."""
    if tenant is None:
        return []
    ctx = Ctx(user, tenant)
    out = []
    for item in ITEMS:
        if not item.listed(ctx):
            continue
        to = item.to
        if item.id == "email" and ctx.deployment_admin:
            to = "/settings/email"
        out.append({"id": item.id, "title": item.title, "detail": item.detail, "to": to,
                    "docs": item.docs, "done": bool(item.done(ctx))})
    return out


def dismissed_by(user, tenant) -> bool:
    from .models import TenantSettings

    raw = (TenantSettings.objects.filter(tenant=tenant)
           .values_list("onboarding_state", flat=True).first()) if tenant else None
    ids = (raw or {}).get("checklist_dismissed") if isinstance(raw, dict) else None
    return isinstance(ids, list) and user.pk in ids
