"""Accepting many Catalyst Center changes as a background run."""
from __future__ import annotations

import shutil
import tempfile
from unittest import mock

from django.contrib.auth.models import User
from django.test import override_settings
from rest_framework.test import APITestCase

from api.models import Device, Site
from audit.models import ChangeLogEntry
from core.models import Notification
from jobs import runs
from jobs.models import BackgroundRun

from . import accept_runs as accepting
from . import catalyst_sync as sync
from . import tests_catalyst_import as imports
from .models import CatalystChange, CatalystConnection, CatalystLink, CatalystRun

C = CatalystChange
ACCEPT = "/api/catalyst-changes/accept-selected/"


class _Case(imports.Setup):
    sign_in, member = imports.ApiTests.sign_in, imports.ApiTests.member

    def setUp(self):
        media = tempfile.mkdtemp(prefix="catalyst-accept-")
        self.addCleanup(shutil.rmtree, media, True)
        for ctx in (override_settings(MEDIA_ROOT=media),
                    mock.patch.object(accepting, "DIRECT", 2),
                    mock.patch.object(runs, "queue_up", return_value=True),
                    mock.patch.object(runs, "nudge", return_value=True)):
            ctx.__enter__()
            self.addCleanup(ctx.__exit__, None, None, None)
        self.make()
        self.root = User.objects.create_superuser("root", password="x")
        self.sign_in(self.root)
        self.url = f"/api/catalyst-connections/{self.conn.pk}/"

    def proposals(self, n=5, **kw):
        for i in range(n):
            self.fake.add(f"d{i}", f"S{i}", self.floor, **kw)
        self.run_sync()
        return [str(pk) for pk in C.objects.order_by("name").values_list("pk", flat=True)]

    def start(self, ids, status=202, **body):
        r = self.client.post(ACCEPT, {"ids": ids, "background": True, **body}, format="json")
        self.assertEqual(r.status_code, status, r.content)
        return r.json()

    def status(self, query=""):
        return self.client.get(f"{self.url}accepting/{query}").json()


class AcceptRunTests(_Case, APITestCase):
    def test_it_takes_what_it_can_and_says_what_it_left(self):
        ids = self.proposals()
        self.device("d1")
        C.objects.filter(name="d2").update(site=None)
        run = self.start(ids)["run"]
        self.assertEqual((run["state"], run["total"], run["mine"], run["may_stop"]),
                         ("queued", 5, True, True))
        self.assertEqual((self.status("?ids=1")["ids"], Device.objects.count()), (ids, 1))
        self.assertEqual(runs.work(run["id"]), "done")
        got = self.status("?ids=1")
        self.assertEqual((got["run"]["state"], got["run"]["done"], got["run"]["counts"], got["ids"]),
                         ("done", 5, {"accepted": 3, "failed": 1, "needs_choice": 1}, []))
        self.assertEqual(C.objects.get(name="d1").error, "A device with this name already exists.")
        self.assertTrue(C.objects.get(name="d2").needs_choice)
        self.assertEqual(CatalystLink.objects.count(), 3)
        note = Notification.objects.get()
        self.assertEqual((note.title, note.body, note.url), (
            f"{self.conn.name}: 3 accepted", "1 needs a choice, 1 failed",
            f"/catalyst/{self.conn.pk}?tab=review&left={run['id']}"))
        # Also once a later sync has changed what those are.
        left = {str(C.objects.get(name=n).pk) for n in ("d1", "d2")}
        self.run_sync()
        self.assertEqual(C.objects.get(name="d1").error, "")
        self.assertEqual(set(self.status(f"?left={run['id']}")["left"]), left)
        self.assertEqual(self.status("?left=x")["left"], [])
        entry = ChangeLogEntry.objects.filter(object_type="api.device", object_repr="d0").first()
        self.assertEqual((entry.user, entry.cause), (self.root, "Catalyst Center sync"))
        issues = self.client.get(f"/api/background-runs/{run['id']}/").json()["issues"]
        self.assertEqual([i["name"] for i in issues], ["d1", "d2"])
        r = self.client.get(f"/api/background-runs/{run['id']}/failed-rows/")
        self.assertIn(b"d1", b"".join(r.streaming_content))

    def test_new_sites_go_first(self):
        spot = self.conn.site_maps.get()
        spot.site, spot.create = None, True
        spot.save()
        ids = self.proposals(3)
        site = C.objects.get(kind=C.SITE)
        run = self.start([i for i in ids if i != str(site.pk)] + [str(site.pk)])["run"]
        self.assertEqual(self.status("?ids=1")["ids"][0], str(site.pk))
        runs.work(run["id"])
        self.assertEqual(self.status()["run"]["counts"], {"accepted": 4})
        self.assertEqual(Device.objects.filter(site__name="HQ").count(), 3)

    def test_a_second_press_does_not_start_another(self):
        ids = self.proposals()
        run = self.start(ids)["run"]
        again = self.start(ids, 409)
        self.assertEqual((again["code"], again["run"]["id"]), ("accepting", run["id"]))
        self.assertEqual(BackgroundRun.objects.count(), 1)
        runs.work(run["id"])
        # What is left of a stale list is nothing.
        self.assertEqual(self.start(ids, 200)["accepted"], 0)

    def test_a_few_are_taken_at_once(self):
        ids = self.proposals(2)
        self.assertEqual(self.start(ids, 200)["accepted"], 2)
        self.assertFalse(BackgroundRun.objects.exists())

    def test_it_stops_and_goes_on(self):
        ids = self.proposals()
        run = self.start(ids)["run"]
        with mock.patch.object(accepting, "BATCH_SECONDS", -1):
            real, seen = runs._batch, []

            def batch(*a, **kw):
                seen.append(1)
                if len(seen) == 3:
                    runs.cancel(run["id"])
                return real(*a, **kw)

            with mock.patch.object(runs, "_batch", batch):
                self.assertEqual(runs.work(run["id"]), "cancelled")
        self.assertEqual((Device.objects.count(), self.status()["run"]["state"]), (2, "cancelled"))
        r = self.client.post(f"/api/background-runs/{run['id']}/continue/")
        self.assertEqual(r.status_code, 200, r.content)
        runs.work(run["id"])
        self.assertEqual((Device.objects.count(), self.status()["run"]["counts"]),
                         (5, {"accepted": 5}))

    def test_an_error_in_one_change_does_not_stop_the_rest(self):
        ids = self.proposals(3)
        from . import catalyst_apply

        real = catalyst_apply._HANDLERS[C.NEW]

        def odd(change, how):
            if change.name == "d1":
                raise KeyError("secret")
            return real(change, how)

        run = self.start(ids)["run"]
        with mock.patch.dict(catalyst_apply._HANDLERS, {C.NEW: odd}), \
                self.assertLogs("danbyte.external_sync", "ERROR") as logs:
            runs.work(run["id"])
        self.assertNotIn("secret", str(logs.output))
        self.assertEqual(self.status()["run"]["counts"], {"accepted": 2, "failed": 1})

    def test_rows_that_went_meanwhile(self):
        ids = self.proposals(4)
        run = self.start(ids)["run"]
        C.objects.filter(name="d0").delete()
        C.objects.filter(name="d1").update(ignored=True)
        runs.work(run["id"])
        self.assertEqual(self.status()["run"]["counts"], {"accepted": 2, "gone": 2})

    def test_a_second_person_sees_it_but_cannot_stop_it(self):
        run = self.start(self.proposals())["run"]
        view = {"catalystconnection": ["view"], "catalystchange": ["view"], "device": ["view"]}
        self.sign_in(self.member("two", view))
        got = self.status()["run"]
        self.assertEqual((got["id"], got["started_by"], got["mine"], got["may_stop"]),
                         (run["id"], "root", False, False))
        self.assertEqual(self.client.post(
            f"/api/background-runs/{run['id']}/cancel/").status_code, 404)
        self.sign_in(self.member("three", {"catalystconnection": ["view"]}))
        self.assertEqual(self.client.get(f"{self.url}accepting/").status_code, 403)

    def test_rights_are_those_of_the_moment(self):
        both = ["view", "change", "add"]
        user = self.member("dan", {"catalystchange": both, "device": both,
                                   "catalystconnection": ["view"]})
        ids = self.proposals()
        self.sign_in(user)
        run = self.start(ids)["run"]
        user.object_permissions.filter(object_types=["catalystchange"]).delete()
        self.assertEqual(runs.work(run["id"]), "stopped")
        self.assertEqual((Device.objects.count(), BackgroundRun.objects.get().detail),
                         (0, "You may no longer accept changes."))

    def test_only_rows_the_person_sees(self):
        north = Site.objects.create(tenant=self.tenant, name="North")
        ids = self.proposals()
        both = ["view", "change", "add"]
        self.sign_in(self.member("north", {"catalystchange": both, "device": both}, sites=[north]))
        self.assertEqual(self.start(ids, 200)["accepted"], 0)
        self.assertFalse(BackgroundRun.objects.exists())

    def test_the_connection_goes_away(self):
        run = self.start(self.proposals())["run"]
        self.conn.delete()
        self.assertEqual(runs.work(run["id"]), "stopped")

    def test_a_sync_compares_after_it(self):
        ids = self.proposals()
        run = self.start(ids)["run"]
        self.fake.add("late", "S99", self.floor)
        with mock.patch.object(sync, "enqueue") as enqueue:
            self.assertEqual(self.run_sync(), {"skipped": "accepting"})
            self.assertFalse(C.objects.filter(name="late").exists())
            self.assertEqual(CatalystRun.objects.first().state, "paused")
            self.assertEqual(sync.enqueue_due(), 0)
            with self.captureOnCommitCallbacks(execute=True):
                runs.work(run["id"])
            enqueue.assert_called_once_with(self.conn.pk, asked=True)
        self.assertEqual(self.run_sync()["new"], 1)
        self.assertEqual(list(C.objects.values_list("name", flat=True)), ["late"])
        self.assertEqual(self.conn_now().progress, {})

    def test_it_waits_for_a_comparison(self):
        run = self.start(self.proposals())["run"]
        with accepting.alone("00000000-0000-4000-8000-000000000001") as free:
            self.assertTrue(free)  # another connection
        with accepting.alone(self.conn.pk) as free:
            self.assertFalse(free)
            self.assertEqual(self.status()["run"]["waiting"], "Waiting for the sync to finish")
            self.assertEqual(runs.work(run["id"]), "waits")
            self.assertEqual((self.status()["run"]["state"], Device.objects.count()),
                             ("queued", 0))
            runs.nudge.reset_mock()
        runs.nudge.assert_called_once()
        self.assertEqual(runs.work(run["id"]), "done")
        self.assertFalse(accepting.writing(self.conn.pk))

    def conn_now(self):
        return CatalystConnection.objects.get(pk=self.conn.pk)


class LinkedTests(_Case, APITestCase):
    """What the Linked tab filters on."""

    def test_links_say_where_and_what_the_device_is(self):
        self.proposals(1)
        self.fake.add("off", "S9", self.floor, reachabilityStatus="Unreachable")
        self.run_sync()
        self.start([str(c.pk) for c in C.objects.all()], 200)
        rows = {r["name"]: r for r in self.client.get(
            f"/api/catalyst-links/?connection={self.conn.pk}").json()["results"]}
        self.assertEqual((rows["d0"]["reachable"], rows["off"]["reachable"]), ("yes", "no"))
        self.assertEqual((rows["d0"]["site"]["name"], rows["d0"]["stack"]), ("Aarhus", None))
        self.fake.devices.clear()
        self.fake.add("off", "S9", self.floor)
        self.run_sync()
        self.assertEqual(CatalystLink.objects.get(name="off").reachable, "yes")

