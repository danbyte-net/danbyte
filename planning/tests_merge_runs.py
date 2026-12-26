"""A large change set merges as a background run: the same all or nothing."""
from __future__ import annotations

from unittest import mock

from django.contrib.auth import get_user_model
from django.db.models import F

from api.models import Cable, Device, Site
from audit.models import ChangeLogEntry
from core.models import Notification, TenantSettings
from jobs import runs
from jobs.models import BackgroundRun

from . import change_sets as engine
from . import merge_runs
from .models import ApprovalRule, ChangeSet
from .tests_change_sets import _Sets


class Killed(BaseException):
    pass


class MergeRunTests(_Sets):
    def setUp(self):
        super().setUp()
        for ctx in (mock.patch.object(merge_runs, "LARGE", 2),
                    mock.patch.object(runs, "queue_up", return_value=True),
                    mock.patch.object(runs, "nudge", return_value=True),
                    # The test's rows are not there yet for a second connection.
                    mock.patch.object(runs._Pulse, "SECONDS", 3600)):
            ctx.__enter__()
            self.addCleanup(ctx.__exit__, None, None, None)

    def start(self, token=None, status=202):
        r = self.client.post(
            f"/api/change-sets/{self.set.pk}/merge/",
            {"token": token or self.review()["review"]["token"], "background": True},
            format="json")
        self.assertEqual(r.status_code, status, r.content)
        return r.json()["run"]["id"] if status == 202 else r.json()

    def run_of(self, run_id):
        return self.client.get(f"/api/background-runs/{run_id}/").json()

    def test_all_of_it_goes_live(self):
        self.office()
        run_id = self.start()
        self.assertEqual(Site.objects.filter(name="Utrecht").count(), 0)
        self.assertEqual(runs.work(run_id), "done")
        run = self.run_of(run_id)
        self.assertEqual((run["kind"], run["state"], run["done"], run["counts"]),
                         ("merge", "done", 5, {"merged": 5}))
        self.set.refresh_from_db()
        self.assertEqual((self.set.state, self.set.merged_by), ("merged", self.admin))
        self.assertEqual((Device.objects.count(), Cable.objects.count()), (2, 1))
        entry = ChangeLogEntry.objects.get(object_type="api.site", object_repr="Utrecht")
        self.assertEqual(entry.user, self.admin)
        self.assertIn("Office Utrecht", entry.cause)
        note = Notification.objects.get()
        self.assertEqual((note.title, note.url),
                         ("Office Utrecht: merged", f"/change-sets/{self.set.pk}"))

    def test_a_large_undo_runs_the_same_way(self):
        self.office()
        self.assertEqual(runs.work(self.start()), "done")
        r = self.client.post(f"/api/change-sets/{self.set.pk}/undo/")
        self.assertEqual(r.status_code, 201, r.content)
        undo = r.json()["id"]
        url = f"/api/change-sets/{undo}"

        def look():
            return self.client.get(f"{url}/changes/").json()

        # Its review runs too, and asking again finds that one.
        got = look()
        self.assertEqual((got["review"], got["run"]["approves"], got["run"]["total"]),
                         (None, False, 5))
        r = self.client.post(f"{url}/review/", {"background": True}, format="json")
        self.assertEqual((r.status_code, r.json()["run"]["id"]), (202, got["run"]["id"]))
        self.client.post(f"/api/change-sets/{self.set.pk}/undo/")
        self.assertEqual(BackgroundRun.objects.filter(kind="review").count(), 1)
        self.assertEqual(runs.work(got["run"]["id"]), "done")
        self.assertEqual(Device.objects.count(), 2)
        self.assertIsNone(look()["run"])
        token = look()["review"]["token"]
        r = self.client.post(f"/api/change-sets/{undo}/merge/",
                             {"token": token, "background": True}, format="json")
        self.assertEqual(r.status_code, 202, r.content)
        self.assertEqual(Device.objects.count(), 2)
        self.assertEqual(runs.work(r.json()["run"]["id"]), "done")
        self.assertEqual((Device.objects.count(), Cable.objects.count(),
                          Site.objects.filter(name="Utrecht").count()), (0, 0, 0))
        self.assertEqual(self.client.get(
            f"/api/change-sets/{self.set.pk}/").json()["state"], "undone")

    def ask(self, step="review", status=202, **body):
        r = self.client.post(f"/api/change-sets/{self.set.pk}/{step}/",
                             {"background": True, **body}, format="json")
        self.assertEqual(r.status_code, status, r.content)
        return r.json()

    def test_a_large_set_is_reviewed_as_a_run(self):
        self.office()
        run = self.ask()["run"]["id"]
        # The page can be left: coming back finds it, and asking again too.
        got = self.rows()
        self.assertEqual((got["run"]["id"], got["run"]["approves"], got["run"]["total"],
                          got["review"], got["outdated"]), (run, False, 5, None, None))
        self.assertEqual(self.ask()["run"]["id"], run)
        self.assertEqual(runs.work(run), "done")
        got = self.rows()
        self.assertTrue(got["review"]["ok"])
        self.assertIsNone(got["run"])
        self.assertEqual(Site.objects.filter(name="Utrecht").count(), 0)
        self.assertEqual(Notification.objects.get().title, "Office Utrecht: reviewed")

    def test_a_change_meanwhile_is_said(self):
        self.office()
        run = self.ask()["run"]["id"]
        after = engine._keep

        def keep(cs, user, report, revision):
            after(cs, user, report, revision)
            ChangeSet.objects.filter(pk=cs.pk).update(revision=F("revision") + 1)

        with mock.patch.object(engine, "_keep", keep):
            self.assertEqual(runs.work(run), "stopped")
        self.assertIn("changed while it was reviewed", self.run_of(run)["detail"])
        got = self.rows()
        self.assertIsNone(got["review"])
        self.assertEqual(got["outdated"]["by"], "admin")

    def test_what_turns_out_too_much_for_a_request_becomes_a_run(self):
        self.office()
        with mock.patch.object(merge_runs, "LARGE", 100):
            with mock.patch.object(engine, "review", side_effect=engine.TooLong) as tried:
                self.assertIn("run", self.ask())
            self.assertEqual(tried.call_args.kwargs["seconds"], merge_runs.TRY_SECONDS)
            BackgroundRun.objects.all().delete()
            # A caller that takes no run is told how to get one.
            with mock.patch.object(engine, "review", side_effect=engine.TooLong):
                r = self.client.post(f"/api/change-sets/{self.set.pk}/review/")
            self.assertEqual((r.status_code, r.json()["code"]), (409, "too_long"))
            self.assertIn("background", r.json()["detail"])

    def test_without_a_queue_it_is_tried_in_the_request(self):
        self.office()
        with mock.patch.object(merge_runs, "create", side_effect=runs.QueueDown):
            self.assertTrue(self.ask(status=200)["review"]["ok"])

    def test_a_large_set_is_approved_as_a_run_with_its_comment(self):
        row = TenantSettings.for_tenant(self.tenant)
        row.change_sets_need_approval = True
        row.save()
        self.office()
        self.assertEqual(runs.work(self.ask()["run"]["id"]), "done")
        self.client.post(f"/api/change-sets/{self.set.pk}/submit/")
        token = self.rows()["review"]["token"]
        self.as_user(get_user_model().objects.create_superuser("bob", "b@a.c", "pw"))
        run = self.ask("approve", token=token, comment="Fine by me")["run"]["id"]
        self.assertTrue(self.rows()["run"]["approves"])
        self.assertEqual(runs.work(run), "done")
        self.set.refresh_from_db()
        self.assertEqual(self.set.state, "approved")
        self.assertEqual(self.set.approvals.get().comment, "Fine by me")

    def test_a_large_undo_is_approved_the_same_way(self):
        self.office()
        self.assertEqual(runs.work(self.start()), "done")
        row = TenantSettings.for_tenant(self.tenant)
        row.change_sets_need_approval = True
        row.save()
        undo = ChangeSet.objects.get(
            pk=self.client.post(f"/api/change-sets/{self.set.pk}/undo/").json()["id"])
        self.assertEqual(runs.work(BackgroundRun.objects.get(kind="review").pk), "done")
        url = f"/api/change-sets/{undo.pk}"
        self.assertEqual(self.client.post(f"{url}/submit/").status_code, 200)
        token = self.client.get(f"{url}/changes/").json()["review"]["token"]

        def approve(user):
            self.as_user(user)
            r = self.client.post(f"{url}/approve/", {"token": token, "background": True},
                                 format="json")
            self.assertEqual(r.status_code, 202, r.content)
            got = runs.work(r.json()["run"]["id"])
            undo.refresh_from_db()
            return got, undo.state

        # In the background it is still nobody's own work.
        self.assertEqual(approve(self.admin), ("stopped", "submitted"))
        bob = get_user_model().objects.create_superuser("bob", "b@a.c", "pw")
        self.assertEqual(approve(bob), ("done", "approved"))
        self.assertEqual(undo.approved_by, bob)

    def test_the_undo_of_a_large_merge_is_large(self):
        self.office()
        self.assertEqual(runs.work(self.start()), "done")
        undo = ChangeSet.objects.get(
            pk=self.client.post(f"/api/change-sets/{self.set.pk}/undo/").json()["id"])
        # A merge that took long, or many rows along: its undo is large too,
        # however few its changes.
        with mock.patch.object(merge_runs, "LARGE", 100):
            self.assertFalse(merge_runs.is_large(undo))
            ChangeSet.objects.filter(pk=self.set.pk).update(review={"seconds": 30})
            self.assertTrue(merge_runs.is_large(ChangeSet.objects.get(pk=undo.pk)))
        with mock.patch.object(merge_runs, "LARGE", 1):
            self.assertTrue(merge_runs.is_large(ChangeSet.objects.get(pk=undo.pk)))

    def test_a_small_set_merges_directly(self):
        with mock.patch.object(merge_runs, "LARGE", 100):
            self.office()
            self.assertEqual(self.start(status=200)["state"], "merged")
        self.assertFalse(BackgroundRun.objects.exists())

    def test_nothing_goes_live_when_it_is_cancelled_or_changed(self):
        self.office()
        token = self.review()["review"]["token"]
        run_id = self.start(token)
        real = engine._run_all

        def cancelled(run, cs, deadline, watch=None, tick=None, keep=None):
            def stop(n):
                if n == 3:
                    raise runs._Cancelled
                tick(n)
            return real(run, cs, deadline, watch, stop, keep)

        with mock.patch.object(engine, "_run_all", cancelled):
            self.assertEqual(runs.work(run_id), "cancelled")
        self.assertFalse(Site.objects.filter(name="Utrecht").exists())
        self.set.refresh_from_db()
        self.assertEqual(self.set.state, "open")

        run_id = self.start(token)
        self.post("/api/sites/", {"name": "Late"})
        self.assertEqual(runs.work(run_id), "stopped")
        self.assertIn("Review it again", self.run_of(run_id)["detail"])
        self.assertFalse(Site.objects.filter(name="Utrecht").exists())

    def test_a_worker_that_dies_after_the_merge_is_no_failure(self):
        self.office()
        run_id = self.start()
        with mock.patch.object(runs, "_end", side_effect=Killed), self.assertRaises(Killed):
            runs.work(run_id)
        BackgroundRun.objects.filter(pk=run_id).update(holder=None)
        self.assertEqual(runs.work(run_id), "done")
        self.assertEqual(Site.objects.filter(name="Utrecht").count(), 1)

    def test_a_missing_approval_stops_it(self):
        self.office()
        run_id = self.start()
        ApprovalRule.objects.create(tenant=self.tenant, technical=1)
        self.assertEqual(runs.work(run_id), "stopped")
        self.assertTrue(self.run_of(run_id)["detail"])
        self.assertFalse(Site.objects.filter(name="Utrecht").exists())

    def test_a_right_taken_away_stops_it(self):
        user = self.member("ann", ["changeset", "site"], ["view", "add", "change", "merge"])
        self.as_user(user)
        self.set = self._new_set("Mine")
        for n in range(3):
            self.post("/api/sites/", {"name": f"s{n}", "gateway_policy": "first"})
        run_id = self.start()
        user.object_permissions.all().delete()
        self.assertEqual(runs.work(run_id), "stopped")
        self.assertFalse(Site.objects.filter(name="s0").exists())
