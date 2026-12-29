"""First-time setup wizard and the getting-started list (core/setup.py,
core/setup_checklist.py, docs/features/onboarding.md)."""
from __future__ import annotations

import importlib

from django.contrib.auth import get_user_model
from django.test import TestCase, override_settings

from api.models import Device, FloorPlan, ModelPack, Prefix, Rack, Site
from auth_api.models import ObjectPermission, UserProfile
from core.models import DeploymentSettings, Organization, Tenant, TenantSettings

User = get_user_model()

ADMIN_TYPES = ["user", "site", "prefix", "device", "floorplan", "checkassignment",
               "devicetype", "moduletype"]


class _Base(TestCase):
    def setUp(self):
        org = Organization.objects.create(name="O", slug="o")
        self.tenant = Tenant.objects.create(org=org, name="T", slug="t")
        self.other = Tenant.objects.create(org=org, name="U", slug="u")
        self.root = User.objects.create_superuser("root", "r@x", "x")
        UserProfile.objects.create(user=self.root, role="admin").tenants.add(
            self.tenant, self.other)
        # A tenant admin: change on user, granted in this tenant only.
        self.tadmin = self.member("tadmin", ADMIN_TYPES, ["view", "add", "change", "delete"])
        # A plain member: may view sites, nothing else.
        self.plain = self.member("plain", ["site"], ["view"])
        # Another tenant's admin.
        self.oadmin = self.member("oadmin", ADMIN_TYPES, ["view", "add", "change"],
                                  tenant=self.other)

    def member(self, name, types, actions, tenant=None):
        tenant = tenant or self.tenant
        u = User.objects.create_user(name, f"{name}@x", "x")
        UserProfile.objects.create(user=u, role="operator").tenants.add(tenant)
        grant = ObjectPermission.objects.create(name=name, object_types=types,
                                                actions=actions)
        grant.users.add(u)
        grant.tenants.add(tenant)
        return u

    def login(self, user, tenant=None):
        self.client.force_login(user)
        s = self.client.session
        s["current_tenant_id"] = str((tenant or self.tenant).id)
        s.save()

    def get(self):
        r = self.client.get("/api/setup/")
        self.assertEqual(r.status_code, 200, r.content)
        return r.json()

    def post(self, body, path="/api/setup/"):
        return self.client.post(path, body, content_type="application/json")


class SetupStateTests(_Base):
    def test_anonymous_is_refused(self):
        self.assertIn(self.client.get("/api/setup/").status_code, (401, 403))
        self.assertIn(self.post({}).status_code, (401, 403))
        self.assertIn(self.client.get("/api/setup/checklist/").status_code, (401, 403))

    def test_deployment_admin_sees_every_step(self):
        self.login(self.root)
        body = self.get()
        self.assertEqual(body["auto_open"], "deployment")
        self.assertEqual(body["steps"], ["welcome", "connectivity", "use", "site", "access",
                                         "library", "integrations", "done"])
        self.assertEqual(body["deployment"], {"completed_at": None, "online": True,
                                              "auto_update_enabled": False,
                                              "default_theme": "system",
                                              "default_menu_style": "standard"})
        self.assertEqual(body["tenant"]["interests"], [])

    def test_tenant_admin_sees_tenant_steps_only(self):
        self.login(self.tadmin)
        body = self.get()
        self.assertEqual(body["auto_open"], "tenant")
        self.assertIsNone(body["deployment"])
        self.assertNotIn("connectivity", body["steps"])
        self.assertIn("use", body["steps"])
        self.assertIn("site", body["steps"])

    def test_plain_member_sees_nothing_to_edit(self):
        self.login(self.plain)
        body = self.get()
        self.assertIsNone(body["auto_open"])
        self.assertIsNone(body["deployment"])
        self.assertIsNone(body["tenant"])
        self.assertEqual(body["steps"], ["welcome", "done"])

    def test_plain_member_may_not_save(self):
        self.login(self.plain)
        self.assertEqual(self.post({"interests": ["ipam"]}).status_code, 403)
        self.assertEqual(self.post({"online": False}).status_code, 403)
        self.assertFalse(DeploymentSettings.load().disable_update_check)

    def test_tenant_admin_may_not_change_the_deployment(self):
        self.login(self.tadmin)
        r = self.post({"online": False})
        self.assertEqual(r.status_code, 403, r.content)
        self.assertFalse(DeploymentSettings.load().disable_update_check)
        # A mixed body is refused whole.
        r = self.post({"online": False, "interests": ["ipam"]})
        self.assertEqual(r.status_code, 403)
        self.assertEqual(TenantSettings.for_tenant(self.tenant).onboarding_state, {})

    def test_tenant_admin_saves_interests_in_their_tenant_only(self):
        self.login(self.tadmin)
        r = self.post({"interests": ["monitoring", "ipam"], "netbox_import": True})
        self.assertEqual(r.status_code, 200, r.content)
        # Stored in the catalog order, whatever order they came in.
        self.assertEqual(r.json()["tenant"]["interests"], ["ipam", "monitoring"])
        self.assertTrue(r.json()["tenant"]["netbox_import"])
        self.assertEqual(TenantSettings.for_tenant(self.other).onboarding_state, {})
        # The other tenant's admin can't reach this tenant at all.
        self.login(self.oadmin, self.other)
        self.assertEqual(self.get()["tenant"]["interests"], [])

    def test_other_tenants_admin_cannot_write_here(self):
        # A session pointing at a tenant the user has no access to falls back
        # to their own tenant: the write lands there, never here.
        self.login(self.oadmin, self.tenant)
        self.post({"interests": ["racks"]})
        self.assertEqual(TenantSettings.for_tenant(self.tenant).onboarding_state, {})

    def look(self, user):
        self.login(user)
        r = self.client.get("/api/me/prefs/").json()
        return r["values"]["menu_style"], r["defaults"]["menu_style"], \
            self.client.get("/api/me/").json()["default_theme"]

    def test_the_look_picked_here_is_for_users_who_picked_none(self):
        self.login(self.plain)
        self.client.put("/api/me/prefs/", {"menu_style": "standard"},
                        content_type="application/json")
        self.login(self.root)
        r = self.post({"default_theme": "dark", "default_menu_style": "side"})
        self.assertEqual(r.status_code, 200, r.content)
        self.assertEqual(self.look(self.tadmin), ("side", "side", "dark"))
        self.assertEqual(self.look(self.plain), ("standard", "side", "dark"))
        self.client.logout()
        # The sign-in page has it too.
        self.assertEqual(self.client.get("/api/me/").json()["default_theme"], "dark")

    def test_only_a_deployment_admin_sets_the_look_and_only_to_a_choice(self):
        self.login(self.tadmin)
        self.assertEqual(self.post({"default_theme": "dark"}).status_code, 403)
        self.login(self.root)
        for bad in ({"default_theme": "pink"}, {"default_menu_style": None},
                    {"default_menu_style": ["side"]}):
            self.assertEqual(self.post(bad).status_code, 400, bad)
        self.assertEqual(DeploymentSettings.load().default_theme, "system")

    def test_strict_validation(self):
        self.login(self.root)
        cases = [
            ({"interests": "ipam"}, "interests"),
            ({"interests": ["ipam", "nope"]}, "interests"),
            ({"interests": [1]}, "interests"),
            ({"netbox_import": "yes"}, "netbox_import"),
            ({"online": 1}, "online"),
            ({"auto_update_enabled": "true"}, "auto_update_enabled"),
            ({"smtp_password": "x"}, "smtp_password"),
            ({"disable_update_check": True}, "disable_update_check"),
        ]
        for body, key in cases:
            r = self.post(body)
            self.assertEqual(r.status_code, 400, body)
            self.assertIn(key, r.json(), body)
        self.assertEqual(self.post([1]).status_code, 400)
        # A bad tenant field keeps the good deployment field from saving too.
        r = self.post({"online": False, "interests": ["nope"]})
        self.assertEqual(r.status_code, 400)
        self.assertFalse(DeploymentSettings.load().disable_update_check)

    def test_offline_sets_the_airgap_switch_and_stops_auto_updates(self):
        self.login(self.root)
        ds = DeploymentSettings.load()
        ds.auto_update_enabled = True
        ds.save()
        r = self.post({"online": False})
        self.assertEqual(r.status_code, 200, r.content)
        ds.refresh_from_db()
        self.assertTrue(ds.disable_update_check)
        self.assertFalse(ds.auto_update_enabled)
        r = self.post({"auto_update_enabled": True})
        self.assertEqual(r.status_code, 400)
        self.assertIn("auto_update_enabled", r.json())
        r = self.post({"online": True, "auto_update_enabled": True})
        self.assertEqual(r.status_code, 200, r.content)
        ds.refresh_from_db()
        self.assertEqual((ds.disable_update_check, ds.auto_update_enabled), (False, True))
        self.assertEqual(r.json()["deployment"]["online"], True)

    def test_changes_are_in_the_change_log(self):
        from audit.models import ChangeLogEntry

        self.login(self.root)
        before = set(ChangeLogEntry.objects.values_list("id", flat=True))
        self.post({"online": False, "interests": ["ipam"]})
        types = set(ChangeLogEntry.objects.exclude(id__in=before)
                    .values_list("object_type", flat=True))
        self.assertIn("core.deploymentsettings", types)
        self.assertIn("core.tenantsettings", types)

    def test_no_secret_in_the_payload(self):
        self.login(self.root)
        body = self.get()
        flat = str(body)
        for word in ("password", "token", "secret"):
            self.assertNotIn(word, flat)


class AutoOpenTests(_Base):
    def test_completing_closes_it_for_the_deployment_and_the_tenant(self):
        self.login(self.root)
        r = self.post({}, "/api/setup/complete/")
        self.assertEqual(r.status_code, 200, r.content)
        self.assertIsNotNone(DeploymentSettings.load().setup_completed_at)
        self.assertTrue(TenantSettings.for_tenant(self.tenant).onboarding_dismissed)
        self.assertIsNone(self.get()["auto_open"])
        # The other tenant is still fresh: its admin gets the tenant steps.
        self.login(self.oadmin, self.other)
        self.assertEqual(self.get()["auto_open"], "tenant")

    def test_deployment_wizard_opens_until_completed_even_with_sites(self):
        Site.objects.create(tenant=self.tenant, name="S")
        self.login(self.root)
        self.assertEqual(self.get()["auto_open"], "deployment")

    def test_a_tenant_with_a_site_does_not_open(self):
        Site.objects.create(tenant=self.tenant, name="S")
        self.login(self.tadmin)
        self.assertIsNone(self.get()["auto_open"])

    def test_a_dismissed_tenant_does_not_open(self):
        self.login(self.tadmin)
        r = self.post({}, "/api/setup/complete/")
        self.assertEqual(r.status_code, 200)
        self.assertIsNone(r.json()["auto_open"])
        # A tenant admin completes the tenant, not the deployment.
        self.assertIsNone(DeploymentSettings.load().setup_completed_at)

    def test_a_tenant_admin_who_cannot_add_sites_does_not_get_it(self):
        u = self.member("noadd", ["user"], ["view", "change"])
        self.login(u)
        body = self.get()
        self.assertIsNone(body["auto_open"])
        self.assertNotIn("site", body["steps"])

    def test_the_old_onboarding_endpoint_still_works(self):
        self.login(self.plain)
        self.assertEqual(self.client.get("/api/onboarding/").json(),
                         {"dismissed": False, "has_sites": False})
        self.assertTrue(self.client.post("/api/onboarding/").json()["dismissed"])
        self.assertTrue(self.client.get("/api/me/").json()["onboarding_dismissed"])

    def test_me_says_whether_setup_is_complete(self):
        self.login(self.root)
        self.assertFalse(self.client.get("/api/me/").json()["setup_completed"])
        self.post({}, "/api/setup/complete/")
        self.assertTrue(self.client.get("/api/me/").json()["setup_completed"])


class ChecklistTests(_Base):
    def items(self, user=None, tenant=None):
        self.login(user or self.root, tenant)
        r = self.client.get("/api/setup/checklist/")
        self.assertEqual(r.status_code, 200, r.content)
        return {i["id"]: i for i in r.json()["items"]}

    def done(self, item_id, **kw):
        return self.items(**kw)[item_id]["done"]

    def integrations(self, **flags):
        from integrations.models import IntegrationSettings

        IntegrationSettings.objects.update_or_create(tenant=self.tenant, defaults=flags)

    def test_order_and_shape(self):
        body = self.items()
        self.assertEqual(list(body)[:4], ["site", "packs", "prefix", "discover"])
        for item in body.values():
            self.assertEqual(set(item), {"id", "title", "detail", "to", "docs", "done"})
            self.assertTrue(item["to"].startswith("/"))

    def test_counts(self):
        self.login(self.root)
        Site.objects.create(tenant=self.tenant, name="S")
        body = self.client.get("/api/setup/checklist/").json()
        self.assertEqual(body["total"], len(body["items"]))
        self.assertEqual(body["done"], sum(1 for i in body["items"] if i["done"]))
        self.assertGreaterEqual(body["done"], 1)

    def test_plain_member_has_nothing_to_do(self):
        self.assertEqual(self.items(self.plain), {})

    def test_tenant_admin_does_not_see_deployment_items(self):
        ids = set(self.items(self.tadmin))
        self.assertIn("site", ids)
        self.assertIn("email", ids)
        self.assertNotIn("backups", ids)
        self.assertNotIn("updates", ids)

    def test_probes_are_tenant_scoped(self):
        site = Site.objects.create(tenant=self.other, name="S")
        Prefix.objects.create(tenant=self.other, cidr="10.0.0.0/24", site=site)
        body = self.items()
        self.assertFalse(body["site"]["done"])
        self.assertFalse(body["prefix"]["done"])
        self.assertTrue(self.done("site", tenant=self.other))

    def test_site_prefix_discover(self):
        self.assertFalse(self.done("site"))
        site = Site.objects.create(tenant=self.tenant, name="S")
        self.assertTrue(self.done("site"))
        self.assertFalse(self.done("prefix"))
        p = Prefix.objects.create(tenant=self.tenant, cidr="10.0.0.0/24", site=site)
        self.assertTrue(self.done("prefix"))
        self.assertFalse(self.done("discover"))
        Prefix.objects.filter(pk=p.pk).update(auto_discover=True)
        self.assertTrue(self.done("discover"))

    def test_packs(self):
        self.assertFalse(self.done("packs"))
        ModelPack.objects.create(tenant=self.tenant, status="checked")
        self.assertFalse(self.done("packs"))
        ModelPack.objects.create(tenant=self.tenant, status="installed")
        self.assertTrue(self.done("packs"))

    def test_racked_devices_and_floor_plans(self):
        site = Site.objects.create(tenant=self.tenant, name="S")
        Device.objects.create(tenant=self.tenant, name="loose", site=site)
        self.assertFalse(self.done("rack"))
        rack = Rack.objects.create(tenant=self.tenant, site=site, name="R1")
        Device.objects.create(tenant=self.tenant, name="racked", site=site, rack=rack)
        self.assertTrue(self.done("rack"))
        self.assertFalse(self.done("floorplan"))
        FloorPlan.objects.create(tenant=self.tenant, site=site, name="F")
        self.assertTrue(self.done("floorplan"))

    def test_data_quality(self):
        from compliance.models import ComplianceRule

        self.assertEqual(self.items()["compliance"]["to"], "/compliance")
        ComplianceRule.objects.create(tenant=self.other, name="r", object_type="device",
                                      check_type="required", field="name")
        self.assertFalse(self.done("compliance"))
        ComplianceRule.objects.create(tenant=self.tenant, name="r", object_type="device",
                                      check_type="required", field="name")
        self.assertTrue(self.done("compliance"))

    def test_monitoring_on_a_prefix(self):
        from monitoring.models import CheckAssignment, CheckKind, CheckTemplate

        self.assertFalse(self.done("monitor"))
        tmpl = CheckTemplate.objects.create(tenant=self.tenant, name="Ping", slug="ping",
                                            kind=CheckKind.ICMP, interval_seconds=300)
        p = Prefix.objects.create(tenant=self.tenant, cidr="10.1.0.0/24")
        CheckAssignment.objects.create(tenant=self.tenant, template=tmpl, prefix=p)
        self.assertTrue(self.done("monitor"))

    def test_email(self):
        self.assertFalse(self.done("email"))
        ds = DeploymentSettings.load()
        ds.email_enabled, ds.smtp_host = True, "smtp.example.com"
        ds.save()
        self.assertTrue(self.done("email"))
        # A tenant override without a host is not set up.
        TenantSettings.objects.update_or_create(
            tenant=self.tenant, defaults={"override_email": True, "email_enabled": True})
        with override_settings(EMAIL_BACKEND="django.core.mail.backends.console.EmailBackend"):
            self.assertFalse(self.done("email"))
        # Deployment admins are sent to the deployment page, tenant admins to theirs.
        self.assertEqual(self.items()["email"]["to"], "/settings/email")
        self.assertEqual(self.items(self.tadmin)["email"]["to"], "/settings/email")

    def test_address(self):
        self.assertFalse(self.done("address"))
        self.assertEqual(self.items()["address"]["to"], "/settings/network")
        ds = DeploymentSettings.load()
        ds.public_base_url = "danbyte.example.com"  # nothing a link can start with
        ds.save()
        self.assertFalse(self.done("address"))
        ds.public_base_url = "https://danbyte.example.com"
        ds.save()
        self.assertTrue(self.done("address"))
        self.assertNotIn("address", self.items(self.tadmin))

    def test_backups(self):
        from backups.models import BackupSchedule
        from backups.seeds import default_target

        target = default_target()
        self.assertFalse(self.done("backups"))
        BackupSchedule.objects.create(name="daily", components=["config"], target=target)
        self.assertTrue(self.done("backups"))

    def test_people(self):
        self.assertTrue(self.done("people"))  # tadmin and plain share the tenant
        lone = Tenant.objects.create(org=self.tenant.org, name="L", slug="l")
        UserProfile.objects.get(user=self.root).tenants.add(lone)
        self.assertFalse(self.done("people", tenant=lone))
        ds = DeploymentSettings.load()
        ds.ldap_enabled = True
        ds.save()
        self.assertTrue(self.done("people", tenant=lone))

    def test_updates(self):
        self.assertFalse(self.done("updates"))
        ds = DeploymentSettings.load()
        ds.disable_update_check = True
        ds.save()
        self.assertTrue(self.done("updates"))

    def test_netbox_replaces_the_prefix_item(self):
        from integrations.models import NetBoxImportRun

        self.login(self.root)
        self.post({"netbox_import": True})
        body = self.items()
        self.assertIn("netbox", body)
        self.assertNotIn("prefix", body)
        self.assertFalse(body["netbox"]["done"])
        NetBoxImportRun.objects.create(tenant=self.tenant, url="https://nb.example.com",
                                       status="success")
        self.assertTrue(self.done("netbox"))

    def test_interests_tailor_the_list(self):
        self.login(self.root)
        self.post({"interests": ["racks"]})
        ids = set(self.items())
        self.assertIn("rack", ids)
        self.assertNotIn("prefix", ids)
        self.assertNotIn("monitor", ids)
        self.assertIn("site", ids)  # not tied to an interest

    def test_integration_items_follow_the_switches(self):
        from integrations.models import (
            ServiceNowConnection,
            VirtualizationSource,
            WindowsServerConnection,
        )
        from oxidized.models import OxidizedConnection
        from prtg.models import PrtgConnection
        from zabbix.models import ZabbixConnection

        self.assertFalse([i for i in self.items() if i.startswith("int-")])
        self.integrations(virt_proxmox_enabled=True, virt_vcenter_enabled=True,
                          virt_vcloud_enabled=True, dhcp_sync_enabled=True,
                          dns_sync_enabled=True, zabbix_enabled=True, prtg_enabled=True,
                          oxidized_enabled=True, ai_access_enabled=True,
                          ai_chat_enabled=True, servicenow_enabled=True)
        body = self.items()
        for k in ("int-proxmox", "int-vcenter", "int-vcloud", "int-dhcp", "int-dns",
                  "int-zabbix", "int-prtg", "int-oxidized", "int-servicenow",
                  "int-agents", "int-chat"):
            self.assertIn(k, body)
            self.assertFalse(body[k]["done"], k)
        VirtualizationSource.objects.create(tenant=self.tenant, name="pve", host="pve",
                                            kind="proxmox")
        WindowsServerConnection.objects.create(tenant=self.tenant, name="w", host="w",
                                               username="u", dhcp_enabled=True)
        ZabbixConnection.objects.create(tenant=self.tenant, name="z",
                                        url="https://z.example.com")
        PrtgConnection.objects.create(tenant=self.tenant, name="p",
                                      url="https://p.example.com")
        OxidizedConnection.objects.create(tenant=self.tenant, name="o",
                                          url="https://o.example.com")
        ServiceNowConnection.objects.create(tenant=self.tenant, name="s",
                                            instance="s.service-now.com")
        from auth_api.models import ApiToken

        ApiToken.objects.create(user=self.root, tenant=self.tenant, name="t",
                                key_hash="h" * 64, prefix="x")
        ds = DeploymentSettings.load()
        ds.ai_provider = "local"
        ds.save()
        body = self.items()
        for k in ("int-proxmox", "int-dhcp", "int-zabbix", "int-prtg", "int-oxidized",
                  "int-servicenow", "int-agents", "int-chat"):
            self.assertTrue(body[k]["done"], k)
        for k in ("int-vcenter", "int-vcloud", "int-dns"):
            self.assertFalse(body[k]["done"], k)
        # The chat's model is a deployment setting: tenant admins aren't sent there.
        self.assertNotIn("int-chat", self.items(self.tadmin))

    @override_settings(DISCOVERY_ENABLED=None)
    def test_discovery_profile(self):
        from django.utils import timezone

        from discovery.models import InventoryProfile

        self.integrations(discovery_enabled=True)
        ds = DeploymentSettings.load()
        ds.discovery_enabled = True
        ds.save()
        self.assertFalse(self.done("int-discovery"))
        InventoryProfile.objects.create(tenant=self.tenant, name="p",
                                        authorisation="Change 1",
                                        authorised_at=timezone.now(),
                                        authorised_by_name="root")
        self.assertTrue(self.done("int-discovery"))

    def test_dismiss_and_restore_per_user(self):
        self.login(self.root)
        r = self.post({}, "/api/setup/checklist/dismiss/")
        self.assertEqual(r.status_code, 200, r.content)
        self.assertTrue(r.json()["dismissed"])
        self.assertTrue(self.client.get("/api/setup/checklist/").json()["dismissed"])
        # Another admin of the same tenant still has it.
        self.login(self.tadmin)
        self.assertFalse(self.client.get("/api/setup/checklist/").json()["dismissed"])
        self.login(self.root)
        r = self.post({"dismissed": False}, "/api/setup/checklist/dismiss/")
        self.assertFalse(r.json()["dismissed"])
        for bad in ({"dismissed": "no"}, {"other": True}):
            self.assertEqual(self.post(bad, "/api/setup/checklist/dismiss/").status_code, 400)


class MigrationTests(TestCase):
    """core 0073 marks installs that already hold data as set up."""

    def run_it(self):
        from django.apps import apps
        from django.db import connection

        mod = importlib.import_module("core.migrations.0073_setup_wizard")
        with connection.schema_editor() as editor:
            mod.mark_existing_installs_complete(apps, editor)

    def test_fresh_database_is_left_for_the_wizard(self):
        DeploymentSettings.objects.all().delete()
        self.run_it()
        self.assertFalse(DeploymentSettings.objects.exists())
        self.assertIsNone(DeploymentSettings.load().setup_completed_at)

    def test_fresh_database_with_a_settings_row(self):
        DeploymentSettings.load()
        self.run_it()
        self.assertIsNone(DeploymentSettings.load().setup_completed_at)

    def test_an_upgrade_with_sites_is_complete(self):
        org = Organization.objects.create(name="O", slug="o")
        t = Tenant.objects.create(org=org, name="T", slug="t")
        Site.objects.create(tenant=t, name="S")
        DeploymentSettings.load()
        self.run_it()
        self.assertIsNotNone(DeploymentSettings.load().setup_completed_at)

    def test_an_upgrade_without_a_settings_row_gets_one(self):
        org = Organization.objects.create(name="O", slug="o")
        t = Tenant.objects.create(org=org, name="T", slug="t")
        TenantSettings.objects.create(tenant=t, onboarding_dismissed=True)
        self.run_it()
        self.assertIsNotNone(DeploymentSettings.objects.get(pk=1).setup_completed_at)

    def test_is_idempotent_and_keeps_an_earlier_date(self):
        org = Organization.objects.create(name="O", slug="o")
        Site.objects.create(tenant=Tenant.objects.create(org=org, name="T", slug="t"),
                            name="S")
        self.run_it()
        first = DeploymentSettings.load().setup_completed_at
        self.run_it()
        self.assertEqual(DeploymentSettings.load().setup_completed_at, first)
