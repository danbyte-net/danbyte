"""Accepting many ServiceNow proposals as a background run. How a run goes is
tested with Catalyst Center's (``tests_catalyst_accept``)."""
from __future__ import annotations

import shutil
import tempfile
from unittest import mock

from django.contrib.auth.models import User
from django.test import override_settings
from rest_framework.test import APITestCase

from api.models import Device
from audit.models import ChangeLogEntry
from core.models import Notification
from jobs import runs
from jobs.models import BackgroundRun

from . import accept_runs as accepting
from . import servicenow_sync as sync
from . import tests_servicenow_import as imports
from .models import ServiceNowChange, ServiceNowLink, ServiceNowRun

ci = imports.ci


class ServiceNowAcceptTests(APITestCase):
    device, fake, run_sync = imports.Base.device, imports.Base.fake, imports.Base.run_sync
    member = imports.ImportApiTests.member

    def setUp(self):
        imports.Base.setUp(self)
        media = tempfile.mkdtemp(prefix="servicenow-accept-")
        self.addCleanup(shutil.rmtree, media, True)
        for ctx in (override_settings(MEDIA_ROOT=media),
                    mock.patch.object(accepting, "DIRECT", 2),
                    mock.patch.object(runs, "queue_up", return_value=True),
                    mock.patch.object(runs, "nudge", return_value=True)):
            ctx.__enter__()
            self.addCleanup(ctx.__exit__, None, None, None)
        self.root = User.objects.create_superuser("root", password="x")
        self.sign_in(self.root)
        self.url = f"/api/servicenow-connections/{self.conn.pk}/"

    def sign_in(self, user):
        self.client.force_authenticate(user)
        s = self.client.session
        s["current_tenant_id"] = str(self.tenant.pk)
        s.save()

    def proposals(self):
        self.records = [ci(n, f"d{n}", location=imports.IN_ROOM) for n in range(1, 5)]
        self.records.append(ci(5, "d5"))  # no site
        self.run_sync(*self.records)
        return [str(pk) for pk in ServiceNowChange.objects.values_list("pk", flat=True)]

    def start(self, ids, status=202):
        r = self.client.post("/api/servicenow-changes/accept-selected/",
                             {"ids": ids, "background": True}, format="json")
        self.assertEqual(r.status_code, status, r.content)
        return r.json()

    def status(self, query=""):
        return self.client.get(f"{self.url}accepting/{query}").json()

    def test_it_takes_what_it_can_and_says_what_it_left(self):
        ids = self.proposals()
        self.device("d2")
        run = self.start(ids)["run"]
        self.assertEqual((run["total"], len(self.status("?ids=1")["ids"])), (5, 5))
        self.assertEqual(self.start(ids, 409)["run"]["id"], run["id"])
        self.assertEqual(runs.work(run["id"]), "done")
        got = self.status()["run"]
        self.assertEqual((got["state"], got["counts"]),
                         ("done", {"accepted": 3, "failed": 1, "needs_choice": 1}))
        self.assertEqual(ServiceNowLink.objects.count(), 3)
        self.assertTrue(ServiceNowChange.objects.get(name="d2").error)
        self.assertEqual(len(self.status(f"?left={run['id']}")["left"]), 2)
        note = Notification.objects.get()
        self.assertEqual((note.title, note.url), (
            "SN: 3 accepted", f"/servicenow/{self.conn.pk}?tab=review&left={run['id']}"))
        entry = ChangeLogEntry.objects.filter(object_type="api.device", object_repr="d1").first()
        self.assertEqual((entry.user, entry.cause), (self.root, "ServiceNow sync"))

    def test_a_sync_starts_after_it(self):
        run = self.start(self.proposals())["run"]
        with mock.patch.object(sync, "enqueue", return_value=True) as enqueue:
            self.assertTrue(self.client.post(f"{self.url}sync/").json()["waits"])
            enqueue.reset_mock()
            self.assertEqual(sync.enqueue_due(), 0)
            self.assertEqual(self.run_sync(ci(9, "late")), {"skipped": "accepting"})
            self.assertEqual(self.sent.sent, [])
            last = ServiceNowRun.objects.first()
            self.assertEqual((last.state, last.error), ("stopped", sync.WAITS))
            enqueue.assert_not_called()
            with self.captureOnCommitCallbacks(execute=True):
                self.assertEqual(runs.work(run["id"]), "done")
            enqueue.assert_called_once_with(self.conn.pk, full=True)
        self.run_sync(*self.records, ci(9, "late"))
        self.assertTrue(ServiceNowChange.objects.filter(name="late").exists())
        # Nothing waits any more: the next accept starts no sync.
        with mock.patch.object(sync, "enqueue") as enqueue:
            sync.go_on(self.conn)
            enqueue.assert_not_called()

    def test_it_waits_for_a_sync(self):
        run = self.start(self.proposals())["run"]
        with accepting.alone(self.conn.pk):
            self.assertEqual(runs.work(run["id"]), "waits")
        self.assertEqual(runs.work(run["id"]), "done")

    def test_only_who_sees_the_review_list(self):
        run = self.start(self.proposals())["run"]
        self.sign_in(self.member(
            "two", {"view": ["servicenowconnection", "servicenowchange", "device"]}))
        got = self.status()["run"]
        self.assertEqual((got["id"], got["mine"], got["may_stop"]), (run["id"], False, False))
        self.sign_in(self.member("three", {"view": ["servicenowconnection"]}))
        self.assertEqual(self.client.get(f"{self.url}accepting/").status_code, 403)

    def test_rights_are_those_of_the_moment(self):
        everything = ["servicenowchange", "device"]
        user = self.member("dan", {"view": [*everything, "servicenowconnection"],
                                   "change": everything, "add": ["device"]})
        ids = self.proposals()
        self.sign_in(user)
        run = self.start(ids)["run"]
        user.object_permissions.all().delete()
        self.assertEqual(runs.work(run["id"]), "stopped")
        self.assertEqual((Device.objects.count(), BackgroundRun.objects.get().state),
                         (0, "failed"))
