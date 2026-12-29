"""Stored device configs: the API, its access rules, drift and retention."""
from __future__ import annotations

from datetime import timedelta

from django.contrib.auth import get_user_model
from django.core.files.uploadedfile import SimpleUploadedFile
from django.core.management import call_command
from django.utils import timezone
from rest_framework.test import APITestCase

from api.models import Device, DeviceType, ExportTemplate, Manufacturer, Site
from audit.models import ChangeLogEntry
from auth_api.models import ObjectPermission, UserProfile
from core.models import Organization, Tenant, TenantSettings
from integrations import stored_configs
from integrations.models import DeviceConfigState, DeviceConfigVersion


class _Base(APITestCase):
    def setUp(self):
        org = Organization.objects.create(name="O", slug="o")
        self.tenant = Tenant.objects.create(org=org, name="T", slug="t")
        self.other = Tenant.objects.create(org=org, name="T2", slug="t2")
        self.admin = get_user_model().objects.create_user(
            "su", "su@x.io", "pw", is_superuser=True
        )
        UserProfile.objects.create(user=self.admin).tenants.add(self.tenant, self.other)
        self.site_a = Site.objects.create(tenant=self.tenant, name="AMS")
        self.site_b = Site.objects.create(tenant=self.tenant, name="FRA")
        mfr = Manufacturer.objects.create(tenant=self.tenant, name="C", slug="c")
        self.dt = DeviceType.objects.create(tenant=self.tenant, manufacturer=mfr, model="X")
        self.dev = Device.objects.create(
            tenant=self.tenant, name="sw1", device_type=self.dt, site=self.site_a
        )
        self.dev_b = Device.objects.create(
            tenant=self.tenant, name="sw2", device_type=self.dt, site=self.site_b
        )

    def login(self, user=None, tenant=None):
        self.client.force_login(user or self.admin)
        sess = self.client.session
        sess["current_tenant_id"] = str((tenant or self.tenant).id)
        sess.save()

    def member(self, *grants, username="m"):
        """A tenant member holding ``grants``: (types, actions, site or None)."""
        user = get_user_model().objects.create_user(username, f"{username}@x.io", "pw")
        UserProfile.objects.create(user=user, role="custom").tenants.add(self.tenant)
        for i, (types, actions, site) in enumerate(grants):
            perm = ObjectPermission.objects.create(
                name=f"{username}-{i}", object_types=types, actions=actions
            )
            perm.users.add(user)
            perm.tenants.add(self.tenant)
            if site is not None:
                perm.sites.add(site)
        return user

    def url(self, device=None, rest=""):
        return f"/api/devices/{(device or self.dev).id}/stored-configs/{rest}"

    def store(self, text, device=None, **extra):
        return self.client.post(self.url(device), {"config": text, **extra}, format="json")


class StoreConfigTests(_Base):
    def setUp(self):
        super().setUp()
        self.login()

    def test_store_text(self):
        r = self.store("hostname sw1\n!\n", note="after the swap")
        self.assertEqual(r.status_code, 201, r.content)
        body = r.json()
        self.assertEqual(body["source"], "manual")
        self.assertEqual(body["note"], "after the swap")
        self.assertEqual(body["config"], "hostname sw1\n!\n")
        self.assertEqual(body["size"], 15)
        self.assertEqual(body["created_by_name"], "su")
        v = DeviceConfigVersion.objects.get()
        self.assertEqual((v.tenant, v.device), (self.tenant, self.dev))
        self.assertEqual(len(v.sha256), 64)

    def test_store_upload(self):
        f = SimpleUploadedFile("sw1.cfg", b"\xef\xbb\xbfhostname sw1\n", "text/plain")
        r = self.client.post(self.url(), {"file": f, "note": "n"}, format="multipart")
        self.assertEqual(r.status_code, 201, r.content)
        self.assertEqual(r.json()["source"], "upload")
        self.assertEqual(r.json()["file_name"], "sw1.cfg")
        # The byte-order mark is not part of the config.
        self.assertEqual(DeviceConfigVersion.objects.get().config, "hostname sw1\n")

    def test_binary_upload_refused(self):
        f = SimpleUploadedFile("fw.bin", b"\x7fELF\x00\x01\x02", "application/octet-stream")
        r = self.client.post(self.url(), {"file": f}, format="multipart")
        self.assertEqual(r.status_code, 400)
        self.assertIn("binary", r.json()["config"])
        self.assertFalse(DeviceConfigVersion.objects.exists())

    def test_non_utf8_refused(self):
        f = SimpleUploadedFile("sw1.cfg", "hostname s\xe9\n".encode("latin-1"), "text/plain")
        r = self.client.post(self.url(), {"file": f}, format="multipart")
        self.assertEqual(r.status_code, 400)
        self.assertIn("UTF-8", r.json()["config"])

    def test_size_limit(self):
        big = "x" * (stored_configs.MAX_CONFIG_BYTES + 1)
        r = self.store(big)
        self.assertEqual(r.status_code, 400)
        self.assertIn("MB", r.json()["config"])
        f = SimpleUploadedFile("big.cfg", big.encode(), "text/plain")
        r = self.client.post(self.url(), {"file": f}, format="multipart")
        self.assertEqual(r.status_code, 400)
        self.assertFalse(DeviceConfigVersion.objects.exists())

    def test_empty_refused(self):
        self.assertEqual(self.store("  \n").status_code, 400)

    def test_versions_list_and_read(self):
        first = self.store("a\n").json()
        second = self.store("a\nb\n").json()
        r = self.client.get(self.url())
        self.assertEqual(r.status_code, 200)
        rows = r.json()["results"]
        self.assertEqual([row["id"] for row in rows], [second["id"], first["id"]])
        self.assertNotIn("config", rows[0])
        r = self.client.get(self.url(rest=f"{first['id']}/"))
        self.assertEqual(r.json()["config"], "a\n")

    def test_diff(self):
        first = self.store("a\nb\n").json()
        second = self.store("a\nc\n").json()
        r = self.client.get(self.url(rest=f"diff/?from={first['id']}&to={second['id']}"))
        self.assertEqual(r.status_code, 200)
        body = r.json()
        self.assertEqual((body["added"], body["removed"]), (1, 1))
        self.assertIn("-b", body["diff"])
        self.assertIn("+c", body["diff"])
        bad = self.client.get(self.url(rest=f"diff/?from=x&to={second['id']}"))
        self.assertEqual(bad.status_code, 400)

    def test_another_devices_version_is_not_found(self):
        v = self.store("a\n").json()
        r = self.client.get(self.url(self.dev_b, f"{v['id']}/"))
        self.assertEqual(r.status_code, 404)

    def test_change_log_records_without_the_text(self):
        self.store("snmp-server community s3cret RO\n")
        entry = ChangeLogEntry.objects.get(object_type="integrations.deviceconfigversion")
        self.assertEqual(entry.action, "create")
        self.assertEqual(entry.post_change["config"], "•••")
        self.assertNotIn("s3cret", str(entry.post_change))


class AccessTests(_Base):
    def test_viewer_cannot_add(self):
        self.login(self.member((["device"], ["view", "view_config"], None)))
        self.assertEqual(self.client.get(self.url()).status_code, 200)
        self.assertEqual(self.store("a\n").status_code, 403)
        self.assertFalse(DeviceConfigVersion.objects.exists())

    def test_reading_needs_view_config(self):
        DeviceConfigVersion.objects.create(tenant=self.tenant, device=self.dev, config="a")
        self.login(self.member((["device"], ["view", "change"], None)))
        self.assertEqual(self.client.get(self.url()).status_code, 403)
        self.assertEqual(self.store("a\n").status_code, 403)

    def test_editor_with_view_config_can_add(self):
        self.login(self.member((["device"], ["view", "change", "view_config"], None)))
        self.assertEqual(self.store("a\n").status_code, 201)

    def test_site_scoped_change(self):
        user = self.member(
            (["device"], ["view", "view_config"], None),
            (["device"], ["change"], self.site_a),
        )
        self.login(user)
        self.assertEqual(self.store("a\n").status_code, 201)
        self.assertEqual(self.store("a\n", device=self.dev_b).status_code, 403)

    def test_hidden_device_is_not_found(self):
        self.login(self.member((["device"], ["view", "view_config", "change"], self.site_a)))
        self.assertEqual(self.client.get(self.url(self.dev_b)).status_code, 404)

    def test_other_tenant_refused(self):
        self.login(tenant=self.other)
        self.assertEqual(self.client.get(self.url()).status_code, 404)
        self.assertEqual(self.store("a\n").status_code, 404)
        self.assertFalse(DeviceConfigVersion.objects.exists())

    def test_anonymous_refused(self):
        self.assertIn(self.client.get(self.url()).status_code, (401, 403))


class DriftTests(_Base):
    def setUp(self):
        super().setUp()
        self.login()

    def test_no_template_and_no_report_leaves_drift_alone(self):
        self.store("hostname sw1\n")
        self.assertFalse(DeviceConfigState.objects.exists())

    def test_bound_template_compares(self):
        tmpl = ExportTemplate.objects.create(
            tenant=self.tenant, name="base", object_type="device",
            template_code="hostname {{ device.name }}",
        )
        self.dev.config_template = tmpl
        self.dev.save()
        self.store("hostname sw1\n")
        state = DeviceConfigState.objects.get(device=self.dev)
        self.assertEqual((state.status, state.source), ("in_sync", "manual"))
        self.assertEqual(state.template, tmpl)
        self.store("hostname other\n")
        state.refresh_from_db()
        self.assertEqual(state.status, "drift")
        self.assertIn("+hostname other", state.diff)
        self.assertEqual(state.actual_config, "hostname other\n")

    def test_existing_report_keeps_its_intended(self):
        DeviceConfigState.objects.create(
            tenant=self.tenant, device=self.dev, status="in_sync",
            intended_config="ntp 1.1.1.1", actual_config="ntp 1.1.1.1", source="ansible",
        )
        self.store("ntp 9.9.9.9\n")
        state = DeviceConfigState.objects.get(device=self.dev)
        self.assertEqual((state.status, state.source), ("drift", "manual"))
        self.assertEqual(state.intended_config, "ntp 1.1.1.1")


class ConfigTextGateTests(_Base):
    """The drift state and history carry config text: view_config, as the
    stored versions themselves."""

    def setUp(self):
        super().setUp()
        DeviceConfigState.objects.create(
            tenant=self.tenant, device=self.dev, status="drift",
            intended_config="ntp 1.1.1.1", actual_config="enable secret s3cret",
            diff="-ntp 1.1.1.1\n+enable secret s3cret", source="manual",
        )
        from integrations.models import DeviceConfigSnapshot
        DeviceConfigSnapshot.objects.create(tenant=self.tenant, device=self.dev,
                                            status="drift", diff="+enable secret s3cret")

    def state(self):
        return self.client.get(f"/api/devices/{self.dev.id}/config-state/").json()

    def history(self):
        return self.client.get("/api/config-snapshots/", {"device": str(self.dev.id)}).json()

    def test_a_report_gets_no_config_back_without_view_config(self):
        tmpl = ExportTemplate.objects.create(
            tenant=self.tenant, name="t", object_type="device",
            template_code="snmp-server community rendered-s3cret")
        body = {"actual_config": "hostname x", "template": str(tmpl.id)}
        url = f"/api/devices/{self.dev.id}/config-state/"
        self.login(self.member((["device"], ["view", "change"], None)))
        got = self.client.post(url, body, format="json")
        self.assertEqual((got.status_code, got.json()["status"]), (200, "drift"))
        self.assertNotIn("s3cret", got.content.decode())
        self.assertTrue(got.json()["config_hidden"])
        # With view_config it is all there.
        get_user_model().objects.update(is_superuser=True)
        self.assertIn("rendered-s3cret", self.client.post(url, body, format="json").json()["diff"])

    def test_without_view_config_only_the_status_shows(self):
        self.login(self.member((["device"], ["view"], None),
                               (["deviceconfigsnapshot"], ["view"], None)))
        body = self.state()
        self.assertEqual(body["status"], "drift")
        self.assertTrue(body["config_hidden"])
        self.assertEqual((body["actual_config"], body["intended_config"], body["diff"]),
                         ("", "", ""))
        rows = self.history()["results"]
        self.assertEqual(rows[0]["diff"], "")
        self.assertTrue(rows[0]["config_hidden"])

    def test_with_view_config_the_text_shows(self):
        self.login(self.member((["device"], ["view", "view_config"], None),
                               (["deviceconfigsnapshot"], ["view"], None)))
        body = self.state()
        self.assertEqual(body["actual_config"], "enable secret s3cret")
        self.assertNotIn("config_hidden", body)
        self.assertIn("s3cret", self.history()["results"][0]["diff"])


class ConfigTextExportTests(ConfigTextGateTests):
    """The drift history's export reads the same rule: no diff text in a file
    for a reader without view_config."""

    def test_the_export_leaves_the_diff_out(self):
        self.login(self.member((["device"], ["view"], None),
                               (["deviceconfigsnapshot"], ["view"], None)))
        r = self.client.get("/api/io/deviceconfigsnapshot/export/?fmt=csv")
        body = b"".join(r.streaming_content) if r.streaming else r.content
        self.assertEqual(r.status_code, 200, body[:300])
        self.assertNotIn(b"s3cret", body)


class UnchangedTests(_Base):
    def test_the_same_text_again_adds_no_version(self):
        self.login()
        first = self.store("hostname sw1\n")
        self.assertEqual(first.status_code, 201)
        again = self.store("hostname sw1\n", note="again")
        self.assertEqual(again.status_code, 200)
        self.assertTrue(again.json()["unchanged"])
        self.assertEqual(again.json()["id"], first.json()["id"])
        self.assertEqual(DeviceConfigVersion.objects.filter(device=self.dev).count(), 1)
        self.assertEqual(self.store("hostname sw2\n").status_code, 201)


class RetentionTests(_Base):
    def make(self, device, ages_days):
        """Versions ``ages_days`` old, oldest first in the list given."""
        now = timezone.now()
        out = []
        for age in ages_days:
            v = DeviceConfigVersion.objects.create(
                tenant=device.tenant, device=device, config=f"age {age}"
            )
            DeviceConfigVersion.objects.filter(pk=v.pk).update(
                created_at=now - timedelta(days=age)
            )
            out.append(v.pk)
        return out

    def settings(self, days=None, keep=None, tenant=None):
        TenantSettings.objects.update_or_create(
            tenant=tenant or self.tenant,
            defaults={"config_retention_days": days, "config_retention_versions": keep},
        )

    def left(self, device):
        return set(DeviceConfigVersion.objects.filter(device=device).values_list("pk", flat=True))

    def test_default_keeps_everything(self):
        ids = self.make(self.dev, [400, 200, 1])
        self.assertEqual(stored_configs.prune()["deleted"], 0)
        self.assertEqual(self.left(self.dev), set(ids))

    def test_by_age(self):
        old, mid, new = self.make(self.dev, [100, 40, 1])
        self.settings(days=30)
        self.assertEqual(stored_configs.prune()["deleted"], 2)
        self.assertEqual(self.left(self.dev), {new})

    def test_by_count(self):
        a, b, c, d = self.make(self.dev, [4, 3, 2, 1])
        self.settings(keep=2)
        stored_configs.prune()
        self.assertEqual(self.left(self.dev), {c, d})

    def test_both(self):
        a, b, c, d = self.make(self.dev, [90, 50, 10, 1])
        # Count keeps three; age then drops the 50-day one as well.
        self.settings(days=30, keep=3)
        stored_configs.prune()
        self.assertEqual(self.left(self.dev), {c, d})

    def test_newest_is_never_deleted(self):
        (only,) = self.make(self.dev, [500])
        old, new = self.make(self.dev_b, [600, 400])
        self.settings(days=1, keep=1)
        stored_configs.prune()
        self.assertEqual(self.left(self.dev), {only})
        self.assertEqual(self.left(self.dev_b), {new})

    def test_other_tenants_follow_their_own_rules(self):
        mfr = Manufacturer.objects.create(tenant=self.other, name="C", slug="c")
        dt = DeviceType.objects.create(tenant=self.other, manufacturer=mfr, model="X")
        site = Site.objects.create(tenant=self.other, name="OSL")
        theirs = Device.objects.create(tenant=self.other, name="r1", device_type=dt, site=site)
        their_ids = self.make(theirs, [100, 50, 1])
        self.make(self.dev, [100, 50, 1])
        self.settings(days=30)
        stored_configs.prune()
        self.assertEqual(self.left(theirs), set(their_ids))
        self.assertEqual(len(self.left(self.dev)), 1)

    def test_deletions_are_audited(self):
        old, new = self.make(self.dev, [100, 1])
        self.settings(days=30)
        call_command("prune_stored_configs", stdout=open("/dev/null", "w"))
        entry = ChangeLogEntry.objects.get(
            object_type="integrations.deviceconfigversion", action="delete"
        )
        self.assertEqual(entry.object_id, str(old))
        self.assertEqual(entry.cause, "Stored config retention")
        self.assertEqual(entry.pre_change["config"], "•••")


class TenantSettingTests(_Base):
    def test_setting_round_trips_and_validates(self):
        self.login()
        r = self.client.put(
            "/api/tenant-settings/",
            {"config_retention_days": 90, "config_retention_versions": 20},
            format="json",
        )
        self.assertEqual(r.status_code, 200, r.content)
        self.assertEqual(
            (r.json()["config_retention_days"], r.json()["config_retention_versions"]),
            (90, 20),
        )
        r = self.client.put(
            "/api/tenant-settings/", {"config_retention_days": 0}, format="json"
        )
        self.assertEqual(r.status_code, 400)
        r = self.client.put(
            "/api/tenant-settings/",
            {"config_retention_days": None, "config_retention_versions": None},
            format="json",
        )
        self.assertEqual(r.status_code, 200)
        self.assertIsNone(r.json()["config_retention_days"])
