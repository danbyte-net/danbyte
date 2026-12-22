"""The second person on a change set: submit, approve, send back, and what may
and may not get past it (planning.approval)."""
from __future__ import annotations

from datetime import timedelta
from io import StringIO

from django.core import mail
from django.utils import timezone

from api.models import Rack, Site
from audit.models import ChangeLogEntry
from core.models import DeploymentSettings, Notification, TenantSettings

from . import approval
from .models import ChangeSet
from .tests_change_sets import _Sets

ALL = ["view", "add", "change", "delete"]


class _Approval(_Sets):
    TYPES = ("site", "rack", "device", "changeset")

    def setUp(self):
        super().setUp()
        self.set.delete()
        row = TenantSettings.for_tenant(self.tenant)
        row.change_sets_need_approval = True
        row.save()
        self.anna = self.member("anna", self.TYPES, [*ALL, "merge"])
        self.bob = self.member("bob", self.TYPES, [*ALL, "merge", "approve"])
        self.as_user(self.anna)
        self.set = self._new_set("Office")
        self.site = self.post("/api/sites/", {"name": "Utrecht"})["id"]

    def step(self, path, body=None, status=200, user=None):
        if user is not None:
            self.as_user(user)
        with self.captureOnCommitCallbacks(execute=True):
            r = self.client.post(f"/api/change-sets/{self.set.pk}/{path}/", body or {},
                                 format="json")
        self.assertEqual(r.status_code, status, r.content)
        return r.json()

    def token(self):
        return self.rows()["review"]["token"]

    def submitted(self):
        self.review()
        return self.step("submit")

    def approved(self):
        self.submitted()
        self.as_user(self.bob)
        return self.step("approve", {"token": self.token()})

    def told(self, user):
        return list(Notification.objects.filter(user=user).values_list("kind", flat=True))


class RoundTests(_Approval):
    def test_submit_approve_merge(self):
        self.review()
        self.assertEqual(self.step("merge", {"token": self.token()}, 409)["code"],
                         "not_approved")
        self.assertEqual(self.step("submit")["state"], "submitted")
        self.assertEqual(self.told(self.bob), ["change_set_submitted"])
        self.as_user(self.bob)
        got = self.step("approve", {"token": self.token()})
        self.assertEqual((got["state"], got["approved_by_username"]), ("approved", "bob"))
        self.assertEqual(self.told(self.anna), ["change_set_approved"])
        self.step("merge", {"token": self.token()}, user=self.anna)
        entry = ChangeLogEntry.objects.get(object_type="api.site", object_id=self.site)
        self.assertEqual(entry.cause, "Change set Office, prepared by anna, approved by bob")
        got = self.rows()
        self.assertEqual([e["kind"] for e in got["events"]], ["merged", "approved", "submitted"])

    def test_a_set_with_problems_is_not_submitted(self):
        self.assertIn("Review it first", str(self.step("submit", status=400)))
        Site.objects.create(tenant=self.tenant, name="Utrecht")
        self.review()
        self.assertIn("Review it first", str(self.step("submit", status=400)))

    def test_sent_back_with_a_comment(self):
        self.submitted()
        self.as_user(self.bob)
        self.assertIn("comment", self.step("send-back", {"comment": " "}, 400))
        self.assertEqual(self.step("send-back", {"comment": "Wrong name"})["state"], "open")
        self.assertEqual(self.told(self.anna), ["change_set_sent_back"])
        event = self.rows()["events"][0]
        self.assertEqual((event["kind"], event["comment"], event["by"]),
                         ("sent_back", "Wrong name", "bob"))

    def test_off_by_default_and_then_nothing_is_asked(self):
        TenantSettings.objects.filter(tenant=self.tenant).update(change_sets_need_approval=False)
        self.review()
        self.assertFalse(self.rows()["approval"]["required"])
        self.step("submit", status=400)
        self.step("merge", {"token": self.token()})
        self.assertTrue(Site.objects.filter(pk=self.site).exists())

    def test_mail_follows_the_preference(self):
        DeploymentSettings.objects.update_or_create(
            pk=DeploymentSettings.load().pk, defaults={"email_enabled": True,
                                                       "public_base_url": "https://d.example"})
        self.submitted()
        self.assertEqual([m.to for m in mail.outbox], [["bob@x.com"]])
        self.assertIn(f"https://d.example/change-sets/{self.set.pk}", mail.outbox[0].body)


class WhoTests(_Approval):
    def test_nobody_who_changed_something_approves(self):
        """Also when they only took something out, or are a superuser."""
        extra = self.post("/api/sites/", {"name": "Extra"})["id"]
        self.as_user(self.bob)
        self.delete(f"/api/sites/{extra}/")
        self.submitted()
        token = self.token()
        self.assertIn("somebody else must approve",
                      str(self.step("approve", {"token": token}, 403)))
        self.assertIn("somebody else", self.rows()["approval"]["blocked"])
        self.assertNotIn(self.bob, approval.approvers(self.set))
        self.as_user(self.admin)
        self.patch(f"/api/sites/{self.site}/", {"name": "Utrecht 2"})
        self.submitted()
        self.step("approve", {"token": self.token()}, 403)

    def test_the_author_does_not_approve_an_untouched_part(self):
        self.grant(self.anna, ["changeset"], ["approve"])
        self.submitted()
        self.step("approve", {"token": self.token()}, 403)

    def test_approving_needs_the_right_on_every_object(self):
        weak = self.member("weak", ["changeset", "site"], ["view", "approve"])
        self.submitted()
        self.as_user(weak)
        self.assertIn("You can't approve this. Utrecht:",
                      str(self.step("approve", {"token": self.token()}, 400)))
        # What they lack is not written down as the set's review.
        self.assertTrue(self.rows()["review"]["ok"])
        self.set.refresh_from_db()
        self.assertEqual(self.set.state, "submitted")

    def test_a_site_limited_approver(self):
        here = Site.objects.create(tenant=self.tenant, name="Here")
        there = Site.objects.create(tenant=self.tenant, name="There")
        local = self.member("local", ["changeset", "site", "rack"],
                            [*ALL, "approve"], sites=[here])
        self.set = self._new_set("Racks")
        self.post("/api/racks/", {"name": "R1", "site_id": str(here.pk)})
        self.submitted()
        self.assertIn(local, approval.approvers(self.set))
        self.as_user(local)
        self.step("approve", {"token": self.token()})
        self.as_user(self.anna)
        self.post("/api/racks/", {"name": "R2", "site_id": str(there.pk)})
        self.submitted()
        self.assertNotIn(local, approval.approvers(self.set))
        self.as_user(local)
        self.step("approve", {"token": "x"}, 403)

    def test_another_tenant(self):
        self.submitted()
        out = self.member("out", ["*"], [*ALL, "approve", "merge"], tenant=self.other)
        self.client.force_login(out)
        for path in ("submit", "approve", "send-back", "merge"):
            self.step(path, {"token": "x", "comment": "x"}, 404)
        self.assertNotIn(out, approval.approvers(self.set))

    def test_merging_is_its_own_right(self):
        eng = self.member("eng", self.TYPES, ALL)
        self.approved()
        self.step("merge", {"token": self.token()}, 403, user=eng)


class WithdrawnTests(_Approval):
    def test_any_change_withdraws_the_approval(self):
        self.approved()
        got = self.patch(f"/api/sites/{self.site}/", {"name": "Utrecht 2"})
        self.assertEqual(got["change_set"]["withdrawn"], "approved")
        got = self.rows()
        self.assertEqual(got["events"][0]["kind"], "withdrawn")
        self.assertIn("after bob approved it", got["events"][0]["comment"])
        self.set.refresh_from_db()
        self.assertEqual((self.set.state, self.set.approved_by, self.set.approved_token),
                         ("open", None, ""))
        self.as_user(self.anna)
        self.review()
        self.step("merge", {"token": self.token()}, 409)
        # Bob changed it, so he is out.
        self.step("submit")
        self.as_user(self.bob)
        self.step("approve", {"token": self.token()}, 403)

    def test_taking_out_and_settling_withdraw_it_too(self):
        dev = self._device()
        self.patch(f"/api/devices/{dev.pk}/", {"description": "x", "serial_number": "y"})
        rows = {r["name"]: r["id"] for r in self.rows()["changes"]}
        self.approved()
        self.step(f"changes/{rows[dev.name]}/settle",
                  {"field": "description", "keep": "live"}, user=self.anna)
        self.set.refresh_from_db()
        self.assertEqual(self.set.state, "open")
        self.submitted()
        self.step(f"changes/{rows['Utrecht']}/remove")
        self.set.refresh_from_db()
        self.assertEqual(self.set.state, "open")

    def test_live_data_that_moved_needs_a_new_approval(self):
        from api.models import InterfaceTemplate

        self.as_user(self.admin)
        self.post("/api/devices/", {
            "name": "sw", "site_id": self.site, "device_type_id": str(self.dtype.pk),
            "role_id": str(self.role.pk)})
        self.as_user(self.anna)
        self.submitted()
        carl = self.member("carl", ["*"], [*ALL, "approve"])
        self.as_user(carl)
        self.step("approve", {"token": self.token()})
        InterfaceTemplate.objects.create(device_type=self.dtype, name="Gi9", type="1000base-t")
        self.as_user(self.admin)
        self.review()
        self.assertEqual(self.step("merge", {"token": self.token()}, 409)["code"],
                         "approval_outdated")
        self.assertFalse(Site.objects.filter(pk=self.site).exists())
        self.assertEqual(self.rows()["events"][0]["kind"], "withdrawn")


class WithoutApprovalTests(_Approval):
    def test_it_needs_its_own_right_and_a_reason_and_is_told(self):
        self.review()
        token = self.token()
        self.step("merge", {"token": token, "reason": "Site is down"}, 403)
        every = self.member("every", ["*"], [*ALL, "approve", "merge", "merge_unapproved"])
        self.as_user(every)
        self.step("merge", {"token": token, "reason": "Site is down"}, 403)
        self.assertFalse(Site.objects.filter(pk=self.site).exists())
        self.grant(self.anna, ["changeset"], ["merge_unapproved"])
        self.as_user(self.anna)
        self.assertEqual(self.step("merge", {"token": token, "reason": "  "}, 409)["code"],
                         "not_approved")
        got = self.step("merge", {"token": token, "reason": "Site is down"})
        self.assertEqual(got["merge_reason"], "Site is down")
        entry = ChangeLogEntry.objects.get(object_type="api.site", object_id=self.site)
        self.assertEqual(entry.cause, "Change set Office, prepared by anna, merged without "
                                      "approval: Site is down")
        log = ChangeLogEntry.objects.filter(object_type="planning.changeset").latest("timestamp")
        self.assertIn("Site is down", str(log.changes))
        self.assertEqual(self.rows()["events"][0]["kind"], "merged_unapproved")
        self.assertEqual(self.told(self.bob), ["change_set_unapproved"])

    def test_a_failed_one_changes_nothing_and_tells_nobody(self):
        self.grant(self.anna, ["changeset"], ["merge_unapproved"])
        self.review()
        token = self.token()
        Site.objects.create(tenant=self.tenant, name="Utrecht")
        self.step("merge", {"token": token, "reason": "Now"}, 409)
        self.assertEqual(self.told(self.bob), [])
        self.assertEqual(Rack.objects.count(), 0)


class QuietTests(_Approval):
    def test_told_once_per_quiet_stretch(self):
        now = timezone.now()
        self.assertEqual(approval.tell_quiet(now), 0)
        later = now + timedelta(days=31)
        self.assertEqual(approval.tell_quiet(later), 1)
        self.assertEqual(self.told(self.anna), ["change_set_quiet"])
        self.assertEqual(approval.tell_quiet(later + timedelta(days=5)), 0)
        ChangeSet.objects.filter(pk=self.set.pk).update(updated_at=later + timedelta(days=6))
        self.assertEqual(approval.tell_quiet(later + timedelta(days=40)), 1)

    def test_closed_ones_are_left_alone(self):
        self.step("close")
        self.assertEqual(approval.tell_quiet(timezone.now() + timedelta(days=31)), 0)

    def test_the_daily_job_runs_it(self):
        from django.core.management import call_command

        ChangeSet.objects.filter(pk=self.set.pk).update(
            updated_at=timezone.now() - timedelta(days=31))
        call_command("send_task_reminders", stdout=StringIO())
        self.assertEqual(self.told(self.anna), ["change_set_quiet"])
