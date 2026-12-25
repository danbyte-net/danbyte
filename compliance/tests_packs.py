"""Rule packs (#580): the data quality pack, its copies and their updates; the
fields it judges on; rules with nothing to judge on; an acknowledgement's end
date; and checks that judge every row."""
from __future__ import annotations

import dataclasses
from datetime import timedelta
from unittest import mock

from django.contrib.auth.models import User
from django.utils import timezone
from rest_framework.test import APITestCase

from api.models import (
    VLAN,
    Cluster,
    ClusterType,
    Device,
    DeviceRole,
    DeviceType,
    FHRPGroup,
    Interface,
    IPAddress,
    IPRole,
    Manufacturer,
    Platform,
    PowerOutlet,
    Prefix,
    Site,
    Status,
    VirtualChassis,
    VirtualMachine,
)
from api.role_seeds import seed_builtin_roles
from api.status_registry import seed_builtin_statuses
from audit.models import ChangeLogEntry
from auth_api.models import ObjectPermission, UserProfile
from core.models import Organization, Tag, Tenant

from . import packs
from .engine import evaluate, evaluate_for_object
from .models import (
    CompliancePack,
    CompliancePlace,
    ComplianceRule,
    ComplianceTriage,
    EolMapping,
    EolSettings,
)

URL = "/api/compliance/packs/data-quality/"
PACK = packs.DATA_QUALITY
ALL = [r.key for r in PACK.rules]


class _Base(APITestCase):
    def setUp(self):
        self.org = Organization.objects.create(name="O", slug="o")
        self.tenant = self.new_tenant("t")
        self.status = {s.slug: s for s in Status.objects.filter(tenant=self.tenant)}
        self.ip_role = {r.slug: r for r in IPRole.objects.filter(tenant=self.tenant)}
        self.ams = Site.objects.create(tenant=self.tenant, name="AMS")
        self.lon = Site.objects.create(tenant=self.tenant, name="LON")
        mfr = Manufacturer.objects.create(tenant=self.tenant, name="C", slug="c")
        self.dt = DeviceType.objects.create(tenant=self.tenant, manufacturer=mfr, model="X")
        self.access = DeviceRole.objects.create(tenant=self.tenant, name="Access", slug="access")
        self.panel = DeviceRole.objects.create(
            tenant=self.tenant, name="Panel", slug="panel", is_patch_panel=True)
        self.user = self.login("ops", ["compliancerule", "device", "prefix",
                                       "virtualmachine", "compliancetriage"],
                               ["view", "add", "change", "delete"])

    def new_tenant(self, slug):
        tenant = Tenant.objects.create(org=self.org, name=slug.upper(), slug=slug)
        seed_builtin_statuses(tenant)
        seed_builtin_roles(tenant)
        return tenant

    def login(self, name, types, actions, sites=(), tenant=None):
        tenant = tenant or self.tenant
        user = User.objects.create_user(name, password="x")
        UserProfile.objects.create(user=user).tenants.add(tenant)
        perm = ObjectPermission.objects.create(name=name, object_types=types, actions=actions)
        perm.users.add(user)
        perm.tenants.add(tenant)
        if sites:
            perm.sites.set(sites)
        self.client.force_login(user)
        s = self.client.session
        s["current_tenant_id"] = str(tenant.id)
        s.save()
        return user

    def device(self, name, ports=1, **kw):
        kw = {"status": self.status["active"], "site": self.ams, "role": self.access,
              "device_type": self.dt, **kw}
        d = Device.objects.create(tenant=self.tenant, name=name, **kw)
        for i in range(ports):
            Interface.objects.create(device=d, name=f"eth{i}")
        return d

    def prefix(self, cidr, address=None, role=None, **kw):
        kw = {"status": self.status["active"], "site": self.ams, **kw}
        p = Prefix.objects.create(tenant=self.tenant, cidr=cidr, **kw)
        if address:
            self.ip(p, address, role)
        return p

    def ip(self, prefix, address, role=None):
        return IPAddress.objects.create(
            tenant=self.tenant, prefix=prefix, ip_address=address,
            status=self.status["active"], role=self.ip_role[role] if role else None)

    def rule(self, key, tenant=None):
        return ComplianceRule.objects.get(tenant=tenant or self.tenant, pack_rule=key)

    def say(self, access, uplink):
        """The tenant's answer to which roles are which."""
        for key, role in (("access-switches", access), ("uplink-switches", uplink)):
            CompliancePlace.objects.create(tenant=self.tenant, place=key, chosen=[str(role.pk)])

    def add(self, keys=ALL, **extra):
        r = self.client.post(URL, {"add": keys, **extra}, format="json")
        self.assertEqual(r.status_code, 200, r.content)
        return r.json()

    def failing(self, key):
        """The names a pack's rule fails, by the list and one object at a time."""
        rule = self.rule(key)
        res = evaluate(self.tenant, rules=[rule], triage={})
        self.assertIsNone(res["rules"][0]["error"], key)
        names = sorted(v["object_repr"] for v in res["violations"])
        for model, object_type in ((Device, "device"), (Prefix, "prefix"),
                                   (VirtualMachine, "virtualmachine")):
            if object_type not in rule.types:
                continue
            for obj in model.objects.filter(tenant=self.tenant):
                alone = rule in evaluate_for_object(self.tenant, object_type, obj)
                self.assertEqual(alone, str(obj) in names, f"{key}: {obj}")
        return names


class PackRulesTests(_Base):
    def test_devices(self):
        self.device("ok", serial_number="1", primary_ip=self.ip(
            self.prefix("10.9.0.0/24"), "10.9.0.5"))
        self.device("bare", site=None, role=None, device_type=None)
        self.device("no-status", status=None, site=None, role=None)
        self.device("planned", status=self.status["planned"], site=None, role=None)
        self.device("retired", status=self.status["decommissioning"], site=None, role=None)
        # Passive gear: no serial, no address, but a site and a role.
        self.device("panel", role=self.panel, ports=4)
        pdu = self.device("pdu")
        PowerOutlet.objects.create(device=pdu, name="1")
        self.device("shelf", ports=0)
        self.add()
        self.assertEqual(self.failing("device-status"), ["no-status"])
        for key in ("device-site", "device-role", "device-type", "device-management-ip",
                    "device-serial"):
            with self.subTest(key=key):
                self.assertEqual(self.failing(key), ["bare"])

    def test_management_ip_of_a_stack_and_out_of_band(self):
        vc = VirtualChassis.objects.create(tenant=self.tenant, name="s")
        master = self.device("s-1", virtual_chassis=vc, vc_position=1)
        self.device("s-2", virtual_chassis=vc, vc_position=2)
        oob = self.device("oob", oob_ip=self.ip(self.prefix("10.9.0.0/24"), "10.9.0.5"))
        self.add()
        self.assertEqual(self.failing("device-management-ip"), [])  # no master named
        vc.master = master
        vc.save()
        self.assertEqual(self.failing("device-management-ip"), ["s-1"])
        oob.oob_ip = None
        oob.save()
        self.assertEqual(self.failing("device-management-ip"), ["oob", "s-1"])

    def test_prefix_gateway(self):
        self.prefix("10.0.0.0/24", "10.0.0.10")
        self.prefix("10.0.1.0/24")  # nothing in it yet
        self.prefix("10.0.2.0/24", "10.0.2.10", gateway="10.0.2.1")
        self.prefix("10.0.3.0/24", "10.0.3.1", "gateway")
        fhrp = self.prefix("10.0.4.0/24")
        FHRPGroup.objects.create(tenant=self.tenant, protocol="vrrp3", group_id=1,
                                 virtual_ip=self.ip(fhrp, "10.0.4.1"))
        self.prefix("10.0.5.0/24", "10.0.5.10", auto_gateway=False)
        self.prefix("10.0.6.0/24", "10.0.6.10", status=self.status["container"])
        self.prefix("10.0.7.0/24", "10.0.7.1", "loopback")
        self.prefix("10.0.8.0/31", "10.0.8.0")
        self.prefix("10.0.8.4/30", "10.0.8.5")
        self.prefix("10.0.9.1/32", "10.0.9.1")
        self.prefix("2001:db8::/64", "2001:db8::10")
        self.prefix("2001:db8:1::/127", "2001:db8:1::")
        self.prefix("2001:db9::/32", "2001:db9::1", "gateway")
        self.add()
        self.assertEqual(self.failing("prefix-gateway"), ["10.0.0.0/24", "2001:db8::/64"])

    def test_prefix_site_and_purpose(self):
        self.prefix("10.0.0.0/24", "10.0.0.10", site=None)
        self.prefix("10.0.1.0/24", site=None, description="spare")
        role = VLAN.objects.create(tenant=self.tenant, vlan_id=10, name="users")
        self.prefix("10.0.2.0/24", vlan=role)
        self.add()
        self.assertEqual(self.failing("prefix-site"), ["10.0.0.0/24"])
        self.assertEqual(self.failing("prefix-purpose"), ["10.0.0.0/24"])

    def test_vlan_at_another_site(self):
        def vlan(vid, site):
            return VLAN.objects.create(tenant=self.tenant, vlan_id=vid, name=str(vid),
                                       site=site)

        self.prefix("10.0.0.0/24", vlan=vlan(1, self.ams))
        self.prefix("10.0.1.0/24", vlan=vlan(2, self.lon))
        self.prefix("10.0.2.0/24", vlan=vlan(3, None))
        self.prefix("10.0.3.0/24", vlan=vlan(4, self.lon), site=None)
        self.prefix("10.0.4.0/24")
        self.add()
        self.assertEqual(self.failing("prefix-vlan-site"), ["10.0.1.0/24"])

    def test_virtual_machines(self):
        kind = ClusterType.objects.create(tenant=self.tenant, name="V", slug="v")
        cluster = Cluster.objects.create(tenant=self.tenant, name="c", type=kind)
        for name, status in (("vm", "active"), ("off", "offline")):
            VirtualMachine.objects.create(tenant=self.tenant, name=name, cluster=cluster,
                                          status=self.status[status])
        self.add()
        self.assertEqual(self.failing("vm-primary-ip"), ["vm"])

    def test_support_fails_only_what_lapsed(self):
        self.device("never")
        self.add()
        res = evaluate(self.tenant, rules=[self.rule("device-support")])
        self.assertEqual(res["rules"][0]["not_checked"],
                         "No support contracts or warranties yet")
        today = timezone.localdate()
        self.device("ended", warranty_end=today - timedelta(days=1))
        self.device("covered", warranty_end=today + timedelta(days=400))
        self.assertEqual(self.failing("device-support"), ["ended"])

    def test_every_rule_passes_the_forms_checks(self):
        """A copy can be opened and saved: the serializer takes it as it is."""
        core = DeviceRole.objects.create(tenant=self.tenant, name="Core", slug="core")
        self.say(self.access, core)
        self.add()
        rules = self.client.get("/api/compliance-rules/?page_size=100").json()["results"]
        self.assertEqual(len(rules), len(ALL))
        for rule in rules:
            with self.subTest(rule=rule["name"]):
                self.assertEqual(rule["pack"], {
                    "key": "data-quality", "name": "Data quality", "edited": []})
                keep = {k: v for k, v in rule.items() if k not in (
                    "id", "refs", "pack", "created_at", "updated_at", "object_type_label",
                    "check_type_display")}
                r = self.client.patch(f"/api/compliance-rules/{rule['id']}/", keep,
                                      format="json")
                self.assertEqual(r.status_code, 200, r.content)
                self.assertEqual(r.json()["pack"]["edited"], [])


class PackApiTests(_Base):
    def test_nothing_is_added_by_itself(self):
        self.assertFalse(ComplianceRule.objects.exists())
        body = self.client.get("/api/compliance/packs/").json()["packs"]
        self.assertEqual(body, [{
            "key": "data-quality", "name": "Data quality",
            "description": PACK.description, "rules": len(ALL), "added": 0, "updates": 0}])

    def test_preview_counts_and_saves_nothing(self):
        self.device("a", site=None)
        self.device("b")
        r = self.client.get(URL)
        self.assertEqual(r.status_code, 200, r.content)
        rows = {x["key"]: x for x in r.json()["rules"]}
        self.assertEqual((rows["device-site"]["in_scope"], rows["device-site"]["failing"]),
                         (2, 1))
        self.assertEqual(rows["device-eol"]["not_checked"], "End-of-life data is off")
        self.assertEqual(rows["device-kev"]["not_checked"], "Vulnerability data is off")
        self.assertEqual({x["state"] for x in rows.values()}, {"new"})
        self.assertFalse(ComplianceRule.objects.exists())
        self.assertFalse(CompliancePack.objects.exists())

    def test_preview_counts_only_what_the_caller_may_view(self):
        self.device("a", site=self.ams, role=None)
        self.device("b", site=self.lon, role=None)
        user = self.login("ams", ["device"], ["view"], sites=[self.ams])
        perm = ObjectPermission.objects.create(
            name="rules", object_types=["compliancerule"], actions=["view", "add"])
        perm.users.add(user)
        perm.tenants.add(self.tenant)
        rows = {x["key"]: x for x in self.client.get(URL).json()["rules"]}
        self.assertEqual((rows["device-role"]["in_scope"], rows["device-role"]["failing"]),
                         (1, 1))
        self.assertEqual(rows["prefix-purpose"]["in_scope"], 0)

    def test_needs_the_rules_grants(self):
        self.login("viewer", ["compliancerule", "device"], ["view"])
        self.assertEqual(self.client.get("/api/compliance/packs/").status_code, 200)
        self.assertEqual(self.client.get(URL).status_code, 403)
        self.assertEqual(self.client.post(URL, {"add": ALL}, format="json").status_code, 403)
        self.login("editor", ["compliancerule"], ["view", "change"])
        self.assertEqual(self.client.get(URL).status_code, 200)
        self.assertEqual(self.client.post(URL, {"add": ALL}, format="json").status_code, 403)
        self.login("adder", ["compliancerule"], ["view", "add"])
        self.assertEqual(
            self.client.post(URL, {"update": True}, format="json").status_code, 403)
        self.login("nobody", ["device"], ["view"])
        self.assertEqual(self.client.get("/api/compliance/packs/").status_code, 403)
        self.assertFalse(ComplianceRule.objects.exists())

    def test_adds_what_is_picked_once_in_this_tenant(self):
        other = self.new_tenant("other")
        self.assertEqual(self.add(["device-site", "device-role"])["added"], 2)
        self.assertEqual(self.add(["device-site"])["added"], 0)
        self.assertEqual(ComplianceRule.objects.filter(tenant=self.tenant).count(), 2)
        self.assertFalse(ComplianceRule.objects.filter(tenant=other).exists())
        self.assertFalse(CompliancePack.objects.filter(tenant=other).exists())
        states = {x["key"]: x["state"] for x in self.client.get(URL).json()["rules"]}
        self.assertEqual(states["device-site"], "added")
        self.assertEqual(states["device-type"], "skipped")
        self.assertEqual(ChangeLogEntry.objects.filter(
            object_type="compliance.compliancerule", action="create").count(), 2)
        # The status in the scope is this tenant's own.
        self.assertEqual(self.rule("device-site").scope["values"],
                         [str(self.status["active"].pk)])

    def test_unknown_rule_and_pack(self):
        r = self.client.post(URL, {"add": ["nope"]}, format="json")
        self.assertEqual(r.status_code, 400)
        self.assertEqual(self.client.get("/api/compliance/packs/nope/").status_code, 404)

    def test_a_tenant_without_an_active_status(self):
        Status.objects.filter(tenant=self.tenant, slug="active").update(
            slug="production", name="Production")
        self.device("a", site=None)
        self.add(["device-site"])
        self.assertEqual(self.failing("device-site"), ["a"])  # the default status
        Status.objects.filter(tenant=self.tenant).update(default_for=[])
        rows = {x["key"]: x for x in self.client.get(URL).json()["rules"]}
        self.assertEqual(rows["device-role"]["error"], "No Active status")
        res = self.add(["device-role", "device-status"])
        self.assertEqual(res["added"], 1)
        self.assertEqual(res["skipped"], [{"key": "device-role", "reason": "No Active status"}])


class PackUpdateTests(_Base):
    def newer(self, **changes):
        """The pack as a later release has it: ``{key: {field: value}}``, a
        key it lacks being a new rule."""
        rules = [dataclasses.replace(r, **changes.pop(r.key.replace("-", "_"), {}))
                 for r in PACK.rules]
        for key, fields in changes.items():
            rules.append(dataclasses.replace(
                PACK.rule("device-site"), key=key.replace("_", "-"), **fields))
        pack = dataclasses.replace(PACK, rules=tuple(rules))
        patch = mock.patch.dict(packs.PACKS, {PACK.key: pack})
        patch.start()
        self.addCleanup(patch.stop)

    def updates(self):
        return self.client.get("/api/compliance/packs/").json()["packs"][0]["updates"]

    def row(self, key):
        return next(x for x in self.client.get(URL).json()["rules"] if x["key"] == key)

    def test_takes_what_was_left_alone_and_keeps_edits(self):
        self.add()
        rule = self.rule("device-site")
        rule.severity = "critical"
        rule.save()
        self.assertEqual(self.updates(), 0)
        self.newer(device_site={"severity": "info", "name": "Every device has a site"})
        self.assertEqual(self.updates(), 1)
        self.assertEqual(self.row("device-site")["update"],
                         {"take": ["Name"], "keep": ["Severity"]})
        res = self.add([], update=True)
        self.assertEqual((res["added"], res["updated"], res["kept"]), (0, 1, 1))
        rule = self.rule("device-site")
        self.assertEqual((rule.name, rule.severity), ("Every device has a site", "critical"))
        self.assertEqual(self.updates(), 0)
        self.assertEqual(packs.edited_units(rule), ["Severity"])

    def test_an_edit_the_update_is_not_about_is_not_mentioned(self):
        self.add()
        ComplianceRule.objects.filter(pack_rule="device-site").update(severity="critical")
        self.newer(device_site={"name": "New"})
        self.assertEqual(self.row("device-site")["update"], {"take": ["Name"], "keep": []})

    def test_scope_edit_is_kept(self):
        self.add()
        rule = self.rule("device-serial")
        rule.scope["terms"].append(
            {"kind": "cmp", "field": "site", "cmp": "in", "values": [str(self.ams.pk)]})
        rule.save()
        mine = rule.scope
        self.newer(device_serial={"scope": packs.ACTIVE, "description": "d"})
        self.add([], update=True)
        rule = self.rule("device-serial")
        self.assertEqual((rule.scope, rule.description), (mine, "d"))

    def test_parts_that_no_longer_fit_together_are_kept_together(self):
        self.add()
        rule = self.rule("device-serial")
        rule.object_types = ["prefix"]
        rule.scope = None
        rule.save()
        # The new check names a field prefixes lack.
        self.newer(device_serial={"types": ("device", "virtualmachine"),
                                  "condition": packs._set("asset_tag")})
        self.assertEqual(self.row("device-serial")["update"],
                         {"take": [], "keep": ["Applies to", "Check"]})

    def test_a_deleted_rule_stays_deleted(self):
        self.add()
        self.rule("device-site").delete()
        self.newer(device_site={"name": "New"})
        self.assertEqual(self.updates(), 0)
        self.add([], update=True)
        self.assertFalse(ComplianceRule.objects.filter(pack_rule="device-site").exists())
        self.assertEqual(self.row("device-site")["state"], "removed")
        # Only by name.
        self.add(["device-site"])
        self.assertEqual(self.rule("device-site").name, "New")

    def test_a_new_rule_is_offered_once(self):
        self.add(["device-site"])
        self.newer(device_new={"name": "Later"})
        self.assertEqual(self.updates(), 1)
        self.assertEqual(self.row("device-new")["state"], "new")
        self.add([], update=True)  # left out
        self.assertEqual(self.updates(), 0)
        self.assertEqual(self.row("device-new")["state"], "skipped")
        self.assertFalse(ComplianceRule.objects.filter(pack_rule="device-new").exists())

    def test_switched_off_stays_off(self):
        self.add()
        ComplianceRule.objects.filter(pack_rule="device-site").update(enabled=False)
        self.newer(device_site={"name": "New"})
        self.add([], update=True)
        rule = self.rule("device-site")
        self.assertEqual((rule.name, rule.enabled), ("New", False))

    def test_pack_fields_are_read_only(self):
        self.add(["device-site"])
        rule = self.rule("device-site")
        self.client.patch(f"/api/compliance-rules/{rule.pk}/",
                          {"pack": None, "pack_state": None, "name": "Mine"}, format="json")
        rule.refresh_from_db()
        self.assertEqual((rule.pack, rule.name), ("data-quality", "Mine"))
        self.assertEqual(rule.pack_state["values"]["name"], "Active devices have a site")


class NotCheckedTests(_Base):
    def setUp(self):
        super().setUp()
        self.platform = Platform.objects.create(tenant=self.tenant, name="OS", slug="os")
        self.dev = self.device("d", platform=self.platform)
        self.add(["device-eol", "device-site"])
        self.eol = self.rule("device-eol")

    def summary(self):
        body = self.client.get("/api/compliance/summary/").json()
        return body["totals"], {r["name"]: r for r in body["rules"]}[self.eol.name]

    def test_reasons_and_totals(self):
        totals, row = self.summary()
        self.assertEqual(row["not_checked"], "End-of-life data is off")
        self.assertEqual((totals["passing"], totals["not_checked"], totals["failing"]),
                         (1, 1, 0))
        EolSettings.objects.update_or_create(pk=1, defaults={"enabled": True})
        self.assertEqual(self.summary()[1]["not_checked"],
                         "No platform has end-of-life data yet")
        EolMapping.objects.create(
            tenant=self.tenant, platform=self.platform, source="s", product="p", cycle="1",
            eol_date=timezone.localdate() - timedelta(days=1), synced_at=timezone.now())
        totals, row = self.summary()
        self.assertIsNone(row["not_checked"])
        self.assertEqual((row["violations"], totals["not_checked"]), (1, 0))

    def test_a_broken_rule_is_not_passing(self):
        ComplianceRule.objects.create(
            tenant=self.tenant, name="b", object_types=["device"], check_type="expression",
            condition={"kind": "cmp", "field": "site", "cmp": "in",
                       "values": ["00000000-0000-0000-0000-000000000000"]})
        totals, _row = self.summary()
        self.assertEqual((totals["broken"], totals["passing"]), (1, 1))

    def test_keeps_acknowledgements(self):
        """Turning the data off says nothing about the objects."""
        ComplianceTriage.objects.create(
            tenant=self.tenant, rule=self.eol, object_type="device", object_id=self.dev.pk,
            acknowledged_at=timezone.now(), acknowledged_by=self.user)
        self.summary()
        self.assertTrue(ComplianceTriage.objects.exists())

    def test_device_page_and_preview_say_so(self):
        body = self.client.get(f"/api/compliance/devices/{self.dev.pk}/").json()
        self.assertTrue(body["all_clear"])
        self.assertEqual(body["not_checked"], [{
            "rule_id": str(self.eol.pk), "rule_name": self.eol.name,
            "reason": "End-of-life data is off"}])
        r = self.client.post("/api/compliance-rules/preview/", {
            "object_types": ["device"], "check_type": "eol_status", "eol_fail_on": "eol",
        }, format="json").json()
        self.assertEqual(r["not_checked"], "End-of-life data is off")
        self.assertEqual(r["by_type"]["device"]["in_scope"], 1)


class AcknowledgeUntilTests(_Base):
    def setUp(self):
        super().setUp()
        self.dev = self.device("d", site=None)
        self.add(["device-site"])

    def triage(self, action="acknowledge", **extra):
        return self.client.post("/api/compliance/triage/", {
            "action": action, "items": [
                {"rule_id": str(self.rule("device-site").pk), "object_id": str(self.dev.pk)}],
            **extra}, format="json")

    def violation(self):
        return self.client.get("/api/compliance/evaluate/").json()["violations"][0]

    def test_ends_on_its_date(self):
        until = timezone.now() + timedelta(days=30)
        self.assertEqual(self.triage(until=until.isoformat()).status_code, 200)
        v = self.violation()
        self.assertEqual((v["state"], v["acknowledged_by"]), ("acknowledged", "ops"))
        self.assertEqual(v["acknowledged_until"], until.isoformat())
        ComplianceTriage.objects.update(acknowledged_until=timezone.now() - timedelta(1))
        v = self.violation()
        self.assertEqual((v["state"], v["acknowledged_at"], v["acknowledged_until"]),
                         ("open", None, None))
        # Again, this time for good.
        self.triage()
        v = self.violation()
        self.assertEqual((v["state"], v["acknowledged_until"]), ("acknowledged", None))

    def test_refuses_a_past_or_far_date(self):
        for days in (-1, 3000):
            with self.subTest(days=days):
                r = self.triage(until=(timezone.now() + timedelta(days=days)).isoformat())
                self.assertEqual(r.status_code, 400)
                self.assertIn("until", r.json())


class EveryRowTests(_Base):
    """No check stops at a number of rows."""

    def test_past_the_old_cap(self):
        """Every kind of check over more rows than a run lists, one rule each
        that fails every other device."""
        tag = Tag.objects.create(tenant=self.tenant, name="x", slug="x")
        today = timezone.localdate()
        n = 5200
        Device.objects.bulk_create([
            Device(tenant=self.tenant, name=f"d{i:05}", status=self.status["active"],
                   serial_number="" if i % 2 else "S",
                   custom_fields={} if i % 2 else {"owner": "me"},
                   warranty_end=today + timedelta(days=-1 if i % 2 else 900))
            for i in range(n)
        ])
        through = Device.tags.through
        from django.contrib.contenttypes.models import ContentType

        ct = ContentType.objects.get_for_model(Device)
        through.objects.bulk_create([
            through(tag=tag, content_type=ct, object_id=pk)
            for pk in Device.objects.filter(serial_number="S").values_list("pk", flat=True)
        ])

        def rule(check, **kw):
            return ComplianceRule.objects.create(
                tenant=self.tenant, name=check, object_type="device", check_type=check, **kw)

        rules = [
            rule("required", field="serial_number"),
            rule("forbidden", field="serial_number"),
            rule("regex", field="serial_number", pattern="^X"),
            rule("required_tag", tag="x"),
            rule("required_cf", cf_key="owner"),
            rule("coverage", coverage_fail_on="expired"),
        ]
        res = evaluate(self.tenant, rules=rules)
        self.assertEqual({r["name"]: r["violations"] for r in res["rules"]},
                         {r.name: n // 2 for r in rules})
        self.assertEqual({r["judged"] for r in res["rules"]}, {None})
        self.assertEqual(len(res["violations"]), 5000)

    def test_a_computed_property_says_where_it_stopped(self):
        for i in range(3):
            self.device(f"d{i}", ports=0)
        rule = ComplianceRule.objects.create(
            tenant=self.tenant, name="p", object_type="device", check_type="required",
            field="not_a_column")
        with mock.patch("compliance.engine.OBJECT_CAP", 2):
            row = evaluate(self.tenant, rules=[rule])["rules"][0]
        self.assertEqual((row["violations"], row["judged"]), (2, 2))
        row = evaluate(self.tenant, rules=[rule])["rules"][0]
        self.assertEqual((row["violations"], row["judged"]), (3, None))

    def test_a_relation_is_read_by_name_only_for_a_pattern(self):
        self.device("a", ports=0)
        self.device("b", ports=0, site=None)
        made = [ComplianceRule.objects.create(
            tenant=self.tenant, name=c, object_type="device", check_type=c, field="site",
            pattern="^AMS") for c in ("required", "forbidden", "regex")]
        res = evaluate(self.tenant, rules=made)
        self.assertEqual({r["name"]: r["violations"] for r in res["rules"]},
                         {"required": 1, "forbidden": 1, "regex": 0})


class CopyTests(_Base):
    """The list of rules copies one by sending back what it read."""

    def test_every_kind_of_check_can_be_sent_back_as_a_new_rule(self):
        kinds = [
            {"check_type": "expression", "condition": {
                "kind": "empty", "field": "serial_number", "negated": True}},
            {"check_type": "eol_status", "eol_fail_on": "ending", "include_software": True},
            {"check_type": "coverage", "coverage_fail_on": "expired"},
            {"check_type": "software_target", "fail_on_unknown": True},
            {"check_type": "vulnerabilities", "vuln_fail_on": "cvss", "cvss_min": "7.5"},
            {"check_type": "uplinks", "min_count": 2, "count_members": True,
             "uplink_roles": [str(self.access.pk)]},
            {"check_type": "power_feeds"},
            {"check_type": "single_point", "object_types": ["site"]},
        ]
        url = "/api/compliance-rules/"
        for n, kind in enumerate(kinds):
            with self.subTest(kind["check_type"]):
                made = self.client.post(url, {
                    "name": f"r{n}", "object_types": ["device"], "severity": "warning",
                    **kind}, format="json")
                self.assertEqual(made.status_code, 201, made.content)
                read = made.json()
                copy = self.client.post(url, {
                    **read, "name": f"r{n} (copy)", "enabled": False, "fail_tag_ids": [],
                    "pass_tag_ids": []}, format="json")
                self.assertEqual(copy.status_code, 201, copy.content)
                same = {k: v for k, v in copy.json().items() if k not in (
                    "id", "name", "enabled", "created_at", "updated_at")}
                self.assertEqual(same, {k: read[k] for k in same})
                self.assertFalse(copy.json()["enabled"])
