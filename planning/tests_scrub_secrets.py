"""Keys leave stored plans, change sets, their log and their notes, and the
plan still applies."""
from __future__ import annotations

import importlib

from django.contrib.auth import get_user_model
from django.db import connection
from django.db.migrations.loader import MigrationLoader
from rest_framework.test import APITestCase

from api.models import FHRPGroup, IPSecProfile, WirelessLAN
from audit.models import ChangeLogEntry, JournalEntry
from core.models import DeploymentSettings, Organization, Tenant
from core.upgrade_notes import NOTES
from integrations.models import Webhook

from .diffing import LEFT_OUT, strip_secrets
from .models import ChangeSet, PlannedChange

MIGRATION = importlib.import_module("planning.migrations.0016_scrub_planned_secrets")
KEY = "correct horse battery"


class _Case(APITestCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        # The migration's own models: their manager sees change sets too.
        cls.old = MigrationLoader(connection).project_state(
            ("planning", "0016_scrub_planned_secrets")).apps

    def setUp(self):
        org = Organization.objects.create(name="Acme", slug="acme")
        self.tenant = Tenant.objects.create(org=org, name="Acme", slug="acme")
        self.other = Tenant.objects.create(org=org, name="Other", slug="other")
        self.user = get_user_model().objects.create_superuser("root", "r@a.c", "pw")
        self.client.force_login(self.user)
        s = self.client.session
        s["current_tenant_id"] = str(self.tenant.id)
        s.save()
        ds = DeploymentSettings.load()
        ds.secrets_provider = "local"
        ds.save(update_fields=["secrets_provider"])

    def scrub(self):
        MIGRATION.scrub(self.old, None)

    def plan(self, object_type="api.wirelesslan", field="psk", tenant=None, **kw):
        kw.setdefault("payload", {"ssid": "corp", field: KEY})
        kw.setdefault("display", [
            {"field": "ssid", "label": "SSID", "from": "", "to": "corp"},
            {"field": field, "label": "PSK", "from": "", "to": KEY},
        ])
        return PlannedChange._base_manager.create(
            tenant=tenant or self.tenant, object_type=object_type,
            kind=kw.pop("kind", "create"), **kw)

    def everything(self) -> str:
        return str([
            list(m._base_manager.values())
            for m in (PlannedChange, ChangeSet, ChangeLogEntry, JournalEntry)
        ])


class ScrubTests(_Case):
    def test_nothing_to_do_does_nothing(self):
        self.scrub()
        pc = self.plan(payload={"ssid": "x"}, display=[])
        before = PlannedChange.objects.filter(pk=pc.pk).values().get()
        self.scrub()
        self.assertEqual(PlannedChange.objects.filter(pk=pc.pk).values().get(), before)

    def test_every_state_and_tenant_is_cleaned(self):
        plans = [self.plan(state=s, tenant=t) for s in ("planned", "applied", "cancelled")
                 for t in (self.tenant, self.other)]
        self.assertIn(KEY, self.everything())
        self.scrub()
        self.assertNotIn(KEY, self.everything())
        for pc in plans:
            stamp = pc.updated_at
            pc.refresh_from_db()
            self.assertEqual(pc.payload, {"ssid": "corp"})
            self.assertEqual(pc.updated_at, stamp)
            self.assertEqual(pc.display[0]["to"], "corp")
            self.assertEqual(
                pc.display[1]["to"], "Hidden" if pc.state == "applied" else LEFT_OUT)

    def test_a_display_alone_is_cleaned_too(self):
        self.plan(payload={"ssid": "corp"})
        self.scrub()
        self.assertNotIn(KEY, self.everything())

    def test_running_it_twice_changes_nothing_more(self):
        self.plan()
        self.scrub()
        first = self.everything()
        self.scrub()
        self.assertEqual(self.everything(), first)

    def test_every_name_the_filter_drops_is_cleaned(self):
        from django.apps import apps

        from api.editable_fields import serializer_for

        dropped = set()
        for model in apps.get_models():
            cls = serializer_for(model)
            if cls is None:
                continue
            names = {n: "x" for n, f in cls().fields.items() if f.write_only}
            dropped |= set(names) - set(strip_secrets(model, names))
        self.assertIn("additional_headers", dropped)
        self.assertLessEqual(dropped, set(MIGRATION.SECRETS))

    def test_an_edit_loses_the_value_it_had_before(self):
        pc = self.plan(
            "api.fhrpgroup", "auth_key", kind="update",
            payload={"auth_key": KEY, "name": "b"}, before={"auth_key": "old key", "name": "a"},
            display=[{"field": "auth_key", "label": "Key", "from": "old key", "to": KEY}])
        self.scrub()
        pc.refresh_from_db()
        self.assertEqual((pc.payload, pc.before), ({"name": "b"}, {"name": "a"}))
        self.assertNotIn("old key", self.everything())

    def test_a_change_set_and_its_review_are_cleaned(self):
        for state in ("open", "merged"):
            cs = ChangeSet.objects.create(
                tenant=self.tenant, name=state, state=state, review={"ok": True, "rows": [{
                    "display": [{"field": "psk", "label": "PSK", "from": "", "to": KEY}],
                    "conflicts": [{"field": "psk", "label": "PSK", "was": KEY,
                                   "live": KEY, "yours": KEY}]}]})
            self.plan(change_set=cs, position=1)
        self.scrub()
        self.assertNotIn(KEY, self.everything())
        told = {pc.change_set.name: pc.display[1]["to"] for pc in PlannedChange.in_sets.all()}
        self.assertEqual(told, {"open": LEFT_OUT, "merged": "Hidden"})

    def test_the_log_and_the_note_of_an_applied_plan_are_cleaned(self):
        """The plan went with its task: only its log and the note are left."""
        lan = WirelessLAN.objects.create(tenant=self.tenant, ssid="corp")
        pc = self.plan(state="applied", object_id=lan.pk)
        pc.delete()
        note = JournalEntry.objects.create(
            tenant=self.tenant, object_type="api.wirelesslan", object_id=str(lan.pk),
            comments=f"Applied planned change «x»: SSID: - → corp; PSK: - → {KEY}")
        self.assertIn(KEY, self.everything())
        self.scrub()
        self.assertNotIn(KEY, self.everything())
        note.refresh_from_db()
        self.assertEqual(
            note.comments, "Applied planned change «x»: SSID: - → corp; PSK: •••")

    def test_the_upgrade_note_shows_only_when_a_key_was_found(self):
        check = next(n for n in NOTES if n.id == "0.22.0-planned-secrets").check
        self.plan(payload={"ssid": "x"}, display=[])
        self.scrub()
        self.assertTrue(check())
        self.plan()
        self.scrub()
        self.assertFalse(check())


class StaysUsableTests(_Case):
    def test_a_cleaned_edit_applies_and_leaves_the_stored_key(self):
        pk = self.client.post("/api/ipsec-profiles/", {"name": "hq", "psk": "stored"},
                              format="json").json()["id"]
        pc = self.plan(
            "api.ipsecprofile", kind="update", object_id=pk,
            payload={"description": "new", "psk": KEY}, before={"description": ""},
            display=[{"field": "psk", "label": "PSK", "from": "", "to": KEY}])
        self.scrub()
        r = self.client.post(f"/api/planning/planned-changes/{pc.pk}/apply/", {}, format="json")
        self.assertEqual(r.status_code, 200, r.content)
        profile = IPSecProfile.objects.get(pk=pk)
        self.assertEqual((profile.description, profile.resolve_psk()), ("new", "stored"))

    def test_a_cleaned_change_set_reviews_and_merges_and_says_so(self):
        cs = self.client.post("/api/change-sets/", {"name": "PQ"}, format="json").json()["id"]
        r = self.client.post("/api/wireless-lans/", {"ssid": "corp"}, format="json",
                             HTTP_X_DANBYTE_CHANGE_SET=cs)
        self.assertEqual(r.status_code, 202, r.content)
        pc = PlannedChange.in_sets.get()
        pc.payload["psk"] = KEY
        pc.display.append({"field": "psk", "label": "PSK", "from": "", "to": KEY})
        pc.save()
        self.scrub()
        review = self.client.post(f"/api/change-sets/{cs}/review/").json()["review"]
        rows = self.client.get(f"/api/change-sets/{cs}/changes/").json()["changes"]
        self.assertIn(LEFT_OUT, [d["to"] for d in rows[0]["display"]])
        r = self.client.post(f"/api/change-sets/{cs}/merge/", {"token": review["token"]},
                             format="json")
        self.assertEqual(r.status_code, 200, r.content)
        self.assertFalse(WirelessLAN.objects.get(ssid="corp").psk_set)

    def test_a_new_plan_says_what_it_left_out(self):
        r = self.client.post("/api/planning/planned-changes/", {
            "kind": "create", "object_type": "api.fhrpgroup",
            "payload": {"name": "g", "protocol": "vrrp2", "group_id": 1,
                        "auth_type": "plaintext", "auth_key": KEY}}, format="json")
        self.assertEqual(r.status_code, 201, r.content)
        self.assertNotIn(KEY, self.everything())
        row = next(d for d in r.json()["display"] if d["field"] == "auth_key")
        self.assertEqual(row["to"], LEFT_OUT)
        self.assertFalse(FHRPGroup.objects.exists())

    def test_a_webhook_s_headers_stay_out_of_a_plan(self):
        kept = strip_secrets(Webhook, {"name": "x", "additional_headers": "Authorization: a"})
        self.assertEqual(kept, {"name": "x"})
