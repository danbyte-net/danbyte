"""Versions and targets of a platform (#395): which target counts, the counts
on the platform's page, and who may write what."""
from __future__ import annotations

from itertools import product

from django.contrib.auth import get_user_model
from django.db import connection
from django.test.utils import CaptureQueriesContext
from rest_framework.test import APITestCase

from api import software_target
from api.models import (
    Cluster,
    ClusterType,
    Device,
    DeviceRole,
    DeviceType,
    Platform,
    PlatformTarget,
    PlatformVersion,
    Site,
    VirtualMachine,
)
from audit.models import ChangeLogEntry
from auth_api.models import ObjectPermission, UserProfile
from compliance.engine import evaluate, evaluate_for_object
from compliance.models import ComplianceRule
from core.models import Organization, Tenant

SHA256 = "a" * 64


class Base(APITestCase):
    def setUp(self):
        org = Organization.objects.create(name="Acme", slug="acme")
        self.tenant = Tenant.objects.create(org=org, name="Acme", slug="acme")
        self.other = Tenant.objects.create(org=org, name="Other", slug="other")
        self.ios = Platform.objects.create(
            tenant=self.tenant, name="IOS-XE", slug="ios-xe", target_version="1")
        self.type = DeviceType.objects.create(
            tenant=self.tenant, name="C9300", model="C9300", platform=self.ios)
        self.role = DeviceRole.objects.create(tenant=self.tenant, name="Access", slug="access")
        self.site = Site.objects.create(tenant=self.tenant, name="AMS")
        self.far = Site.objects.create(tenant=self.tenant, name="OSL")
        self.admin = get_user_model().objects.create_superuser("admin", "a@b.c", "pw")
        self.sign_in(self.admin)

    def sign_in(self, user):
        self.client.force_login(user)
        session = self.client.session
        session["current_tenant_id"] = str(self.tenant.id)
        session.save()

    def person(self, name, *grants):
        """``grants``: ``(object type, actions, site or None)``."""
        user = get_user_model().objects.create_user(name, password="pw")
        UserProfile.objects.create(user=user, role="custom").tenants.add(self.tenant)
        for model, actions, site in grants:
            perm = ObjectPermission.objects.create(
                name=f"{name} {model.__name__}", actions=actions,
                object_types=[model._meta.model_name])
            perm.users.add(user)
            perm.tenants.add(self.tenant)
            if site:
                perm.sites.add(site)
        return user

    def device(self, name, version="", **kw):
        kw = {"platform": self.ios, **kw}
        return Device.objects.create(
            tenant=self.tenant, name=name, software_version=version, **kw)

    def target(self, version, platform=None, **kw):
        return PlatformTarget.objects.create(
            tenant=self.tenant, platform=platform or self.ios, version=version, **kw)

    def names(self, url):
        r = self.client.get(url)
        self.assertEqual(r.status_code, 200, r.content)
        return sorted(row["name"] for row in r.json()["results"])

    def post(self, path, status=201, **data):
        r = self.client.post(f"/api/{path}/", data, format="json")
        self.assertEqual(r.status_code, status, r.content)
        return r.json()


class WhichTargetCountsTests(Base):
    def both(self, obj):
        """The database's answer and the page's, which must be the same."""
        obj = type(obj).objects.get(pk=obj.pk)
        sql = software_target.annotate(type(obj).objects.filter(pk=obj.pk)).get()._software_target
        found = software_target.Targets(tenant_id=obj.tenant_id).of(obj)
        self.assertEqual(sql, found.version if found else "")
        self.assertEqual(sql, software_target.target_of(obj))
        return sql

    def test_type_before_role_before_site_before_platform(self):
        d = self.device("sw1", device_type=self.type, role=self.role, site=self.site)
        whats = {"device_type": self.type, "role": self.role, "site": self.site}
        # From the weakest to the strongest: each new one takes over.
        order = [("site",), ("role",), ("role", "site"), ("device_type",),
                 ("device_type", "site"), ("device_type", "role"),
                 ("device_type", "role", "site")]
        self.assertEqual(self.both(d), "1")
        for i, names in enumerate(order, start=2):
            self.target(str(i), **{n: whats[n] for n in names})
            self.assertEqual(self.both(d), str(i), names)

    def test_both_ways_agree_for_every_device(self):
        whats = {"device_type": self.type, "role": self.role, "site": self.site}
        n = 0
        for some in product((True, False), repeat=3):
            if any(some):
                n += 1
                self.target(f"t{n}", **{k: v for (k, v), s in zip(
                    whats.items(), some, strict=True) if s})
        for i, (t, r, s, p) in enumerate(product(
                (self.type, None), (self.role, None), (self.site, self.far, None),
                (self.ios, None))):
            self.both(self.device(f"d{i}", device_type=t, role=r, site=s, platform=p))

    def test_all_fields_must_fit(self):
        self.target("9", role=self.role, site=self.far)
        self.assertEqual(self.both(self.device("a", role=self.role, site=self.site)), "1")
        self.assertEqual(self.both(self.device("b", role=self.role)), "1")

    def test_the_type_s_platform_and_the_device_s_own(self):
        linux = Platform.objects.create(tenant=self.tenant, name="Linux", slug="linux")
        self.target("9", role=self.role)
        self.assertEqual(self.both(self.device(
            "a", platform=None, device_type=self.type, role=self.role)), "9")
        # Its own platform has no target: the type's doesn't step in.
        self.assertEqual(self.both(self.device(
            "b", platform=linux, device_type=self.type, role=self.role)), "")

    def test_a_vm_follows_role_and_site(self):
        ct = ClusterType.objects.create(tenant=self.tenant, name="ESXi", slug="esxi")
        cl = Cluster.objects.create(tenant=self.tenant, name="cl", type=ct)
        vm = VirtualMachine.objects.create(
            tenant=self.tenant, name="vm", cluster=cl, platform=self.ios,
            role=self.role, site=self.site)
        self.target("7", device_type=self.type)
        self.assertEqual(self.both(vm), "1")
        self.target("8", role=self.role)
        self.assertEqual(self.both(vm), "8")
        r = self.client.get(f"/api/virtual-machines/{vm.id}/").json()
        self.assertEqual(r["software_target"]["version"], "8")

    def test_a_target_goes_with_what_it_names(self):
        self.target("9", role=self.role, site=self.far)
        self.far.delete()
        self.assertFalse(PlatformTarget.objects.exists())


class WhereItShowsTests(Base):
    def setUp(self):
        super().setUp()
        self.target("2", role=self.role)
        self.device("on", "1")
        self.device("off", "2")
        self.device("role-on", "2", role=self.role)
        self.device("role-off", "1", role=self.role)
        self.device("blank")
        self.device("typed-off", "0", platform=None, device_type=self.type)

    def test_device_says_which_target_counts(self):
        def of(name):
            pk = Device.objects.get(name=name).pk
            return self.client.get(f"/api/devices/{pk}/").json()["software_target"]

        platform = {"id": str(self.ios.pk), "name": "IOS-XE"}
        self.assertEqual(of("role-off"), {
            "version": "2", "state": "off", "platform": platform, "matches": ["role"]})
        self.assertEqual(of("on"), {
            "version": "1", "state": "on", "platform": platform, "matches": []})
        self.assertEqual(of("blank")["state"], "unknown")

    def test_filter_and_facet(self):
        base = "/api/devices/?software_target="
        self.assertEqual(self.names(base + "on"), ["on", "role-on"])
        self.assertEqual(self.names(base + "off"), ["off", "role-off", "typed-off"])
        self.assertEqual(self.names(base + "unknown"), ["blank"])
        self.assertEqual(
            software_target.count_states(Device.objects.all()), {"on": 2, "off": 3, "unknown": 1})
        self.assertEqual(
            len(self.names(f"/api/devices/?effective_platform={self.ios.pk}")), 6)

    def test_platform_page_counts(self):
        linux = Platform.objects.create(tenant=self.tenant, name="Linux", slug="linux")
        self.device("lx", "6.8", platform=linux)
        self.device("lx2", platform=linux)
        r = self.client.get(f"/api/platforms/{self.ios.pk}/software/").json()
        self.assertEqual(r["devices"], {"on": 2, "off": 3, "unknown": 1, "no_target": 0})
        self.assertIn({"version": "1", "devices": 2, "virtual_machines": 0}, r["running"])
        r = self.client.get(f"/api/platforms/{linux.pk}/software/").json()
        self.assertEqual(r["devices"], {"on": 0, "off": 0, "unknown": 1, "no_target": 1})

    def test_lifecycle_versions_count_both(self):
        rows = self.client.get("/api/lifecycle/versions/").json()["results"]
        one = next(r for r in rows if r["version"] == "1")
        self.assertEqual((one["on_target_count"], one["off_target_count"]), (1, 1))
        self.assertIs(one["on_target"], False)

    def test_compliance_uses_the_same_target(self):
        rule = ComplianceRule.objects.create(
            tenant=self.tenant, name="r", object_type="device", check_type="software_target")
        out = evaluate(self.tenant, rules=[rule])["violations"]
        self.assertEqual(sorted((v["object_repr"], v["detail"]) for v in out), [
            ("off", "Running 2, target 1"), ("role-off", "Running 1, target 2"),
            ("typed-off", "Running 0, target 1")])
        d = Device.objects.get(name="role-on")
        self.assertEqual(evaluate_for_object(self.tenant, "device", d), [])

    def test_a_list_costs_the_same_however_long(self):
        def cost():
            with CaptureQueriesContext(connection) as q:
                self.assertEqual(self.client.get("/api/devices/?page_size=200").status_code, 200)
            return len([x for x in q if "api_platformtarget" in x["sql"]])

        self.assertEqual(cost(), 1)
        for i in range(20):
            self.device(f"more{i}", "1", role=self.role)
        self.assertEqual(cost(), 1)


class VersionsApiTests(Base):
    def test_crud(self):
        got = self.post("platform-versions", platform_id=str(self.ios.pk), version="17.9.5",
                        checksum=f" {SHA256.upper()} ",
                        file_address="sftp://user@files.example.com/ios.bin",
                        release_notes_url="https://example.com/notes", note="Pilot first")
        self.assertEqual(got["status"], "not_approved")
        self.assertEqual((got["checksum"], got["checksum_type"]), (SHA256, "sha256"))
        url = f"/api/platform-versions/{got['id']}/"
        r = self.client.patch(url, {"status": "approved"}, format="json")
        self.assertEqual(r.json()["status"], "approved")
        self.assertTrue(ChangeLogEntry.objects.filter(
            object_type="api.platformversion", object_id=got["id"]).exists())
        rows = self.client.get(f"/api/platform-versions/?platform={self.ios.pk}").json()
        self.assertEqual(rows["count"], 1)
        self.assertEqual(self.client.delete(url).status_code, 204)

    def test_a_version_once_per_platform(self):
        data = {"platform_id": str(self.ios.pk), "version": "17.9.5"}
        self.post("platform-versions", **data)
        self.assertIn("version", self.post("platform-versions", 400, **data))

    def test_an_address_with_a_login_is_refused(self):
        for bad in (
            "ftp://user:hunter2@files.example.com/a.bin",
            "scp://user:hun/ter2@files.example.com/a.bin",
            "https://files.example.com/a.bin?X-Amz-Signature=hunter2",
            "https://files.example.com/a.bin?sig=hunter2",
            "https://files.example.com/a.bin#access_token=hunter2",
            "user:hunter2@files.example.com:/a.bin",
            "javascript:alert(1)", "file:///etc/passwd", "https://", "http://a b",
        ):
            got = self.post("platform-versions", 400, platform_id=str(self.ios.pk),
                            version="1", file_address=bad)
            self.assertIn("file_address", got, bad)
            self.assertNotIn("hunter2", str(got))
        got = self.post("platform-versions", 400, platform_id=str(self.ios.pk), version="1",
                        release_notes_url="https://u:hunter2@example.com/")
        self.assertIn("release_notes_url", got)
        self.assertFalse(PlatformVersion.objects.exists())

    def test_a_wrong_checksum_is_refused(self):
        for bad in ("abc", "g" * 64):
            self.assertIn("checksum", self.post(
                "platform-versions", 400, platform_id=str(self.ios.pk), version="1", checksum=bad))


class TargetsApiTests(Base):
    def test_crud(self):
        got = self.post("platform-targets", platform_id=str(self.ios.pk), version="2",
                        role_id=str(self.role.pk), site_id=str(self.site.pk))
        self.assertEqual((got["role"]["name"], got["site"]["name"]), ("Access", "AMS"))
        self.assertIsNone(got["device_type"])
        url = f"/api/platform-targets/{got['id']}/"
        r = self.client.patch(url, {"site_id": None, "version": "3"}, format="json")
        self.assertEqual((r.json()["site"], r.json()["version"]), (None, "3"))
        self.assertEqual(
            self.client.patch(url, {"role_id": None}, format="json").status_code, 400)
        self.assertEqual(self.client.delete(url).status_code, 204)

    def test_one_per_choice_and_never_empty(self):
        data = {"platform_id": str(self.ios.pk), "version": "2", "role_id": str(self.role.pk)}
        self.post("platform-targets", **data)
        self.post("platform-targets", 400, **data)
        self.post("platform-targets", 400, platform_id=str(self.ios.pk), version="2")

    def test_it_stays_with_its_platform(self):
        linux = Platform.objects.create(tenant=self.tenant, name="Linux", slug="linux")
        t = self.target("2", role=self.role)
        r = self.client.patch(f"/api/platform-targets/{t.pk}/",
                              {"platform_id": str(linux.pk)}, format="json")
        self.assertEqual(r.status_code, 400)


class WhoMayTests(Base):
    def test_another_tenant(self):
        theirs = Platform.objects.create(tenant=self.other, name="IOS", slug="ios")
        role = DeviceRole.objects.create(tenant=self.other, name="R", slug="r")
        v = PlatformVersion.objects.create(tenant=self.other, platform=theirs, version="1")
        t = PlatformTarget.objects.create(
            tenant=self.other, platform=theirs, version="1", role=role)
        for path, pk in (("platform-versions", v.pk), ("platform-targets", t.pk)):
            self.assertEqual(self.client.get(f"/api/{path}/").json()["count"], 0)
            self.assertEqual(self.client.get(f"/api/{path}/{pk}/").status_code, 404)
            self.assertEqual(self.client.delete(f"/api/{path}/{pk}/").status_code, 404)
        self.assertEqual(self.client.get(f"/api/platforms/{theirs.pk}/software/").status_code, 404)
        self.post("platform-versions", 400, platform_id=str(theirs.pk), version="2")
        self.post("platform-targets", 400, platform_id=str(self.ios.pk), version="2",
                  role_id=str(role.pk))

    def test_reading_the_platform_reads_and_changing_it_writes(self):
        v = PlatformVersion.objects.create(tenant=self.tenant, platform=self.ios, version="1")
        data = {"platform_id": str(self.ios.pk), "version": "2"}
        self.sign_in(self.person("nobody", (Device, ["view"], None)))
        self.assertEqual(self.client.get("/api/platform-versions/").status_code, 403)
        self.sign_in(self.person("reader", (Platform, ["view"], None)))
        self.assertEqual(self.client.get("/api/platform-versions/").json()["count"], 1)
        self.post("platform-versions", 403, **data)
        self.assertEqual(self.client.delete(f"/api/platform-versions/{v.pk}/").status_code, 403)
        self.sign_in(self.person("editor", (Platform, ["view", "change"], None)))
        self.post("platform-versions", **data)
        self.assertEqual(self.client.delete(f"/api/platform-versions/{v.pk}/").status_code, 204)

    def test_a_site_s_reader_sees_that_site_only(self):
        near = self.target("2", site=self.site)
        far = self.target("3", site=self.far)
        everywhere = self.target("4", role=self.role)
        self.device("near", "1", site=self.site)
        self.device("far", "1", site=self.far)
        self.sign_in(self.person(
            "ams", (Platform, ["view", "change"], None), (Site, ["view"], self.site),
            (Device, ["view"], self.site)))
        got = {r["id"] for r in self.client.get("/api/platform-targets/").json()["results"]}
        self.assertEqual(got, {str(near.pk), str(everywhere.pk)})
        self.assertEqual(self.client.delete(f"/api/platform-targets/{far.pk}/").status_code, 404)
        got = self.post("platform-targets", 400, platform_id=str(self.ios.pk), version="9",
                        site_id=str(self.far.pk), role_id=str(self.role.pk))
        self.assertNotIn("OSL", str(got))
        r = self.client.get(f"/api/platforms/{self.ios.pk}/software/").json()
        self.assertEqual(r["devices"]["off"], 1)
        self.assertEqual(r["virtual_machines"]["off"], 0)
