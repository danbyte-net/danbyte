"""Imports and exports as background runs: nothing is lost or done twice when
a worker dies, rights are read again for every batch, and only the person who
started a run (and the tenant's administrators) sees it (#577, #578)."""
import csv
import io
import shutil
import tempfile
import uuid
from datetime import UTC, datetime, timedelta
from unittest import mock

from django.contrib.auth.models import User
from django.db import OperationalError
from django.test import override_settings
from django.utils import timezone
from rest_framework.test import APITestCase

from api import io_import, io_views
from api.models import (
    Device,
    DeviceRole,
    DeviceType,
    InterfaceTemplate,
    IPAddress,
    Manufacturer,
    Prefix,
    SearchEntry,
    Site,
)
from api.test_utils import status_for
from audit.models import ChangeLogEntry
from auth_api.models import ApiToken, ObjectPermission, UserProfile
from core.models import Notification, Organization, Tenant
from jobs import run_files, runs
from jobs.models import BackgroundRun, RunIssue


class Killed(BaseException):
    """What the test's worker dies of: no handler of ours sees it."""


class RunCase(APITestCase):
    @classmethod
    def setUpTestData(cls):
        org = Organization.objects.create(name="O", slug="o")
        cls.t1 = Tenant.objects.create(org=org, name="T1", slug="t1")
        cls.t2 = Tenant.objects.create(org=org, name="T2", slug="t2")
        cls.root = cls._user("root", is_superuser=True)
        cls.root2 = cls._user("root2", is_superuser=True)
        cls.user = cls._user("ann")
        for t in (cls.t1, cls.t2):
            status_for(t)
            Site.objects.create(tenant=t, name="AMS")
        cls.site2 = Site.objects.create(tenant=cls.t1, name="BER")

    @classmethod
    def _user(cls, name, **kw):
        user = User.objects.create_user(name, password="x", **kw)
        UserProfile.objects.create(user=user).tenants.add(cls.t1, cls.t2)
        return user

    @classmethod
    def _grant(cls, user, types, actions, sites=()):
        perm = ObjectPermission.objects.create(
            name=f"p{ObjectPermission.objects.count()}", object_types=types, actions=actions)
        perm.users.add(user)
        perm.sites.set(sites)
        return perm

    def setUp(self):
        media = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, media, ignore_errors=True)
        for ctx in (override_settings(MEDIA_ROOT=media),
                    mock.patch.object(io_views, "DIRECT_ROWS", 2),
                    # Batches of 50 rows, however slow the machine.
                    mock.patch.object(io_import, "BATCH_SECONDS", 60),
                    mock.patch.object(runs, "queue_up", return_value=True),
                    mock.patch.object(runs, "nudge", side_effect=lambda run: True)):
            ctx.__enter__()
            self.addCleanup(ctx.__exit__, None, None, None)
        self.as_(self.root)

    def as_(self, user, tenant=None):
        self.client.force_login(user)
        self.client.post(f"/api/tenants/{(tenant or self.t1).id}/switch/")

    def send(self, rows, slug="site", **kw):
        return self.client.post(
            f"/api/io/{slug}/import/",
            {"rows": rows, "background": True, "filename": "f.csv", **kw}, format="json")

    def start(self, rows, slug="site", **kw):
        resp = self.send(rows, slug, **kw)
        self.assertEqual(resp.status_code, 202, resp.content[:300])
        return resp.json()["run"]["id"]

    def get(self, run_id, status=200):
        resp = self.client.get(f"/api/background-runs/{run_id}/")
        self.assertEqual(resp.status_code, status)
        return resp.json()

    @staticmethod
    def names(n, prefix="s"):
        return [{"name": f"{prefix}{i:03d}"} for i in range(1, n + 1)]

    def count(self, prefix="s", tenant=None):
        return Site.objects.filter(tenant=tenant or self.t1, name__startswith=prefix).count()

    def die_at(self, number):
        """A worker that is killed while it works on this row."""
        real = io_import.RowImporter._row

        def row(importer, n, data, out):
            if n == number:
                raise Killed
            real(importer, n, data, out)

        return mock.patch.object(io_import.RowImporter, "_row", row)

    def silence(self, run_id):
        BackgroundRun.objects.filter(pk=run_id).update(
            heartbeat_at=timezone.now() - timedelta(minutes=3))


class ImportRunTests(RunCase):
    def test_a_large_file_runs_by_itself(self):
        run_id = self.start([*self.names(120), {"name": ""}])
        self.assertEqual(self.get(run_id)["state"], "queued")
        self.assertEqual(self.count(), 0)
        self.assertEqual(runs.work(run_id), "done")

        run = self.get(run_id)
        self.assertEqual((run["state"], run["done"], run["total"]), ("done", 121, 121))
        self.assertEqual(run["counts"], {"created": 120, "updated": 0, "failed": 1})
        self.assertEqual([i["row"] for i in run["issues"]], [121])
        self.assertEqual(self.count(), 120)
        self.assertEqual(SearchEntry.objects.filter(title__startswith="s0").count(), 99)
        entry = ChangeLogEntry.objects.filter(object_repr="s001").get()
        self.assertEqual((entry.user, entry.cause, entry.via),
                         (self.root, "Import: f.csv", "ui"))
        note = Notification.objects.get(user=self.root)
        self.assertEqual(note.title, "Sites: 120 created, 1 failed")
        self.assertEqual(note.url, f"/import/runs/{run_id}")

    def test_a_small_file_is_answered_directly(self):
        body = self.send(self.names(2)).json()
        self.assertEqual((body["created"], body["not_processed"], body["continue_from"]),
                         (2, 0, None))
        self.assertFalse(BackgroundRun.objects.exists())

    def test_nothing_runs_in_the_background_unasked(self):
        resp = self.send(self.names(5), background=False)
        self.assertEqual((resp.status_code, resp.json()["created"]), (200, 5))

    def test_a_killed_worker_loses_no_row_and_doubles_none(self):
        run_id = self.start(self.names(130))
        with self.die_at(77), self.assertRaises(Killed):
            runs.work(run_id)
        run = self.get(run_id)
        self.assertEqual((run["state"], run["done"]), ("running", 50))
        self.assertEqual(self.count(), 50)

        # Someone still has it, as far as anyone can tell.
        self.assertEqual(runs.work(run_id), "nothing to do")
        self.silence(run_id)
        with mock.patch.object(runs, "nudge", return_value=True) as nudge:
            self.assertEqual(runs.sweep()["picked_up"], 1)
        self.assertEqual(str(nudge.call_args.args[0].pk), run_id)
        self.assertEqual(runs.work(run_id), "done")
        self.assertEqual(self.get(run_id)["counts"]["created"], 130)
        self.assertEqual(self.count(), 130)

    def test_a_row_that_keeps_killing_workers_is_named(self):
        run_id = self.start(self.names(130))
        with self.die_at(77):
            # The first two die in a batch of 50; from then on row by row.
            for _ in range(2 + runs.MAX_CONTINUES):
                with self.assertRaises(Killed):
                    runs.work(run_id)
                self.silence(run_id)
            self.assertEqual(runs.work(run_id), "stopped")
        run = self.get(run_id)
        self.assertEqual((run["state"], run["stopped_at"]), ("failed", "Stopped at row 77"))
        self.assertEqual(self.count(), 76)
        self.assertIn("stopped at row 77", Notification.objects.get().title)

        self.assertTrue(run["can_continue"])
        self.assertEqual(
            self.client.post(f"/api/background-runs/{run_id}/continue/").status_code, 200)
        self.assertEqual(runs.work(run_id), "done")
        self.assertEqual(self.count(), 130)

    def test_a_worker_that_was_replaced_writes_nothing(self):
        run_id = self.start(self.names(5))
        run = runs._claim(run_id, BackgroundRun().id)
        with self.assertRaises(runs._Lost):
            runs._batch(run.pk, BackgroundRun().id, runs.HANDLERS["import"],
                        runs.HANDLERS["import"].open(run, lambda: None), limit=None, careful=False)
        self.assertEqual(self.count(), 0)

    def test_an_error_of_ours_is_tried_again_not_left_running(self):
        run_id = self.start(self.names(5))
        with mock.patch.object(io_import.RowImporter, "batch", side_effect=RuntimeError), \
                self.assertLogs("danbyte.runs", "ERROR"), self.assertRaises(RuntimeError):
            runs.work(run_id)
        self.assertEqual(runs.work(run_id), "done")
        self.assertEqual(self.count(), 5)

    def test_a_lock_someone_holds_makes_the_batch_wait_not_the_row_fail(self):
        class Timeout(Exception):
            sqlstate = "55P03"

        real, hits = io_import.RowImporter._row, []

        def row(importer, n, data, out):
            if n == 3 and len(hits) < 2:
                hits.append(1)
                raise OperationalError("lock") from Timeout()
            real(importer, n, data, out)

        with mock.patch.object(io_import.RowImporter, "_row", row):
            run_id = self.start(self.names(5))
            self.assertEqual(runs.work(run_id), "done")
            self.assertEqual(self.get(run_id)["counts"], {"created": 5, "updated": 0, "failed": 0})
            hits.clear()
            body = self.send(self.names(5, "d"), background=False).json()
        self.assertEqual((body["created"], body["errors"]), (5, []))

    def test_a_row_undone_behind_our_back_is_not_counted(self):
        """Code that swallows a database error leaves the row's savepoint to
        be rolled back without an exception."""
        from django.db import transaction

        from api.io import ModelIOHandler

        real = ModelIOHandler.commit

        def commit(handler, obj, tags):
            obj = real(handler, obj, tags)
            transaction.set_rollback(obj.name == "s002")
            return obj

        with mock.patch.object(ModelIOHandler, "commit", commit):
            body = self.send(self.names(3), background=False).json()
        self.assertEqual((body["created"], self.count()), (2, 2))
        self.assertEqual([e["row"] for e in body["errors"]], [2])

    def test_a_check_writes_nothing(self):
        run_id = self.start(self.names(60), dry_run=True)
        self.assertEqual(runs.work(run_id), "done")
        self.assertEqual(self.get(run_id)["counts"]["created"], 60)
        self.assertEqual(self.count(), 0)
        self.assertEqual(Notification.objects.get().title, "Sites checked: 60 new")

    def test_the_failed_rows_come_back_ready_to_fix(self):
        run_id = self.client.post("/api/io/site/import/", {
            "content": "name,description\na,\nb,\nc,\n,'=1+1\n", "format": "csv",
            "filename": "f.csv", "background": True}, format="json").json()["run"]["id"]
        runs.work(run_id)
        resp = self.client.get(f"/api/background-runs/{run_id}/failed-rows/")
        self.assertIn("f-failed.csv", resp["Content-Disposition"])
        text = b"".join(resp.streaming_content).decode()
        row, = csv.DictReader(io.StringIO(text))
        self.assertIn("name", row["import_error"])
        self.assertEqual(list(row), ["name", "description", "import_error"])
        fixed = text.replace("\r\n,", "\r\nfixed,")
        body = self.client.post("/api/io/site/import/", {"content": fixed, "format": "csv"},
                                format="json").json()
        self.assertEqual((body["created"], body["errors"]), (1, []))
        self.assertEqual(Site.objects.get(name="fixed").description, "=1+1")

    def test_cancel(self):
        waiting = self.start(self.names(5))
        self.assertEqual(self.client.post(
            f"/api/background-runs/{waiting}/cancel/").json()["state"], "cancelled")
        self.assertEqual(runs.work(waiting), "nothing to do")

        run_id = self.start(self.names(130))
        real = runs._batch

        def batch(*a, **kw):
            out = real(*a, **kw)
            self.assertTrue(self.client.post(
                f"/api/background-runs/{run_id}/cancel/").json()["cancelling"])
            return out

        with mock.patch.object(runs, "_batch", batch):
            self.assertEqual(runs.work(run_id), "cancelled")
        run = self.get(run_id)
        self.assertEqual((run["state"], run["done"], self.count()), ("cancelled", 50, 50))
        self.assertFalse(Notification.objects.exists())
        self.client.post(f"/api/background-runs/{run_id}/continue/")
        runs.work(run_id)
        self.assertEqual(self.count(), 130)
        self.assertEqual(self.client.post(
            f"/api/background-runs/{run_id}/cancel/").status_code, 400)

    def test_an_import_from_a_row_on(self):
        run_id = self.start(self.names(10), start_row=5)
        self.assertEqual(self.get(run_id)["done"], 4)
        runs.work(run_id)
        self.assertEqual(self.count(), 6)

    def test_the_worker_is_handed_back_when_others_wait(self):
        run_id = self.start(self.names(130))
        with mock.patch.object(runs, "SLICE_SECONDS", -1), \
                mock.patch.object(runs, "_others_waiting", return_value=True):
            self.assertEqual(runs.work(run_id), "handed back")
            self.assertEqual(self.get(run_id)["done"], 50)
            self.assertEqual(runs.work(run_id), "handed back")
            self.assertEqual(runs.work(run_id), "done")
        self.assertEqual(self.count(), 130)

    def test_without_a_queue_only_small_files(self):
        with mock.patch.object(runs, "queue_up", return_value=False):
            resp = self.send(self.names(5))
            self.assertEqual(resp.status_code, 503)
            self.assertIn("queue", resp.json()["detail"])
            self.assertEqual(self.send(self.names(2)).json()["created"], 2)
        with mock.patch.object(runs, "nudge", return_value=False):
            self.assertEqual(self.send(self.names(5)).status_code, 503)
        self.assertFalse(BackgroundRun.objects.exists())
        self.assertEqual(run_files.stored_ids(), [])


class OnlyIfValidTests(RunCase):
    """"Only if every row is fine": a check of all rows, then the import."""

    def test_one_bad_row_and_nothing_is_imported(self):
        run_id = self.start([*self.names(120), {"name": ""}], only_if_valid=True)
        self.assertEqual(runs.work(run_id), "done")
        run = self.get(run_id)
        self.assertEqual((run["state"], run["stopped_at"], run["can_continue"]),
                         ("failed", "", False))
        self.assertEqual(run["detail"], "Nothing was imported: 1 of 121 rows has an error.")
        self.assertEqual(run["counts"], {"failed": 1})
        self.assertEqual([i["row"] for i in run["issues"]], [121])
        self.assertTrue(run["can_download_failed"])
        self.assertEqual(self.count(), 0)
        self.assertEqual(Notification.objects.get().title, "Sites: nothing imported")

    def test_all_fine_and_it_goes_on_to_import(self):
        run_id = self.start(self.names(120), only_if_valid=True, start_row=11)
        with self.die_at(77), self.assertRaises(Killed):
            runs.work(run_id)
        run = self.get(run_id)
        self.assertEqual((run["checking"], run["done"], self.count()), (True, 60, 0))
        self.silence(run_id)
        self.assertEqual(runs.work(run_id), "done")
        run = self.get(run_id)
        self.assertEqual((run["state"], run["checking"], run["counts"]["created"]),
                         ("done", False, 110))
        self.assertEqual(self.count(), 110)

    def test_a_small_file(self):
        body = self.send([*self.names(1), {"name": ""}], only_if_valid=True).json()
        self.assertEqual((body["imported"], body["created"], len(body["errors"])), (False, 0, 1))
        self.assertEqual(self.count(), 0)
        body = self.send(self.names(2), only_if_valid=True).json()
        self.assertEqual((body["imported"], body["created"], self.count()), (True, 2, 2))
        with mock.patch.object(io_views, "_export_seconds", return_value=0.0):
            self.assertEqual(self.send(self.names(2), only_if_valid=True).status_code, 413)


class IdempotencyTests(RunCase):
    """A retry after a lost answer gets the run the first call started."""

    def send(self, rows, slug="site", key="k1", **kw):
        return self.client.post(
            f"/api/io/{slug}/import/", {"rows": rows, "background": True, **kw},
            format="json", HTTP_IDEMPOTENCY_KEY=key)

    def test_the_same_call_again_is_the_same_run(self):
        run_id = self.start(self.names(5))
        self.assertEqual(self.start(self.names(5)), run_id)
        runs.work(run_id)
        again = self.send(self.names(5)).json()["run"]
        self.assertEqual((again["id"], again["state"]), (run_id, "done"))
        self.assertEqual(BackgroundRun.objects.count(), 1)
        self.assertEqual(run_files.stored_ids(), [uuid.UUID(run_id)])

    def test_the_key_for_something_else_is_refused(self):
        self.start(self.names(5))
        for rows, kw in ((self.names(6), {}), (self.names(5), {"dry_run": True})):
            resp = self.send(rows, **kw)
            self.assertEqual(resp.status_code, 409)
        self.assertEqual(self.client.post(
            "/api/ips/bulk-delete/", {"ids": [str(uuid.uuid4()) for _ in range(300)],
                                      "background": True},
            format="json", HTTP_IDEMPOTENCY_KEY="k1").status_code, 409)
        self.assertEqual(BackgroundRun.objects.count(), 1)
        self.assertEqual(len(run_files.stored_ids()), 1)

    def test_it_holds_per_person_and_tenant_for_a_day(self):
        first = self.start(self.names(5))
        self.as_(self.root2)
        self.assertNotEqual(self.start(self.names(5)), first)
        self.as_(self.root, self.t2)
        self.assertNotEqual(self.start(self.names(5)), first)
        self.as_(self.root)
        BackgroundRun.objects.filter(pk=first).update(
            created_at=timezone.now() - timedelta(hours=25))
        self.assertNotEqual(self.start(self.names(5)), first)

    def test_without_a_key_every_call_counts(self):
        ids = {self.send(self.names(5), key="").json()["run"]["id"] for _ in range(2)}
        self.assertEqual(len(ids), 2)

    def test_two_at_the_same_moment(self):
        first = self.start(self.names(5))
        real, calls = runs._earlier, []

        def late(run):
            calls.append(1)
            return None if len(calls) == 1 else real(run)

        with mock.patch.object(runs, "_earlier", late):
            self.assertEqual(self.start(self.names(5)), first)


class LargeFileTests(RunCase):
    """Files are read row by row; one too slow to read in the request is read
    by the run."""

    CSV = "name,description\n" + "".join(f"s{i:03d},x\n" for i in range(1, 131))

    def upload(self, name, data, **kw):
        fh = io.BytesIO(data if isinstance(data, bytes) else data.encode())
        fh.name = name
        return self.client.post("/api/io/site/import/", {"file": fh, **kw})

    def test_a_file_the_request_has_no_time_for_is_read_by_the_run(self):
        from api import io_files

        # The clock runs out at the first look at it, after 200 rows.
        text = "name\n" + "".join(f"s{i:03d}\n" for i in range(1, 251))
        with mock.patch.object(io_views, "READ_SECONDS", -1):
            run = self.upload("f.csv", text, background="true").json()["run"]
            self.assertIsNone(run["total"])
            look = self.upload("f.csv", text, dry_run="true", limit=2).json()
        self.assertEqual((look["total"], look["created"], look["continue_from"]), (None, 2, 3))
        with self.die_at(77), self.assertRaises(Killed):
            runs.work(run["id"])
        self.assertEqual(self.get(run["id"])["total"], 250)
        self.silence(run["id"])
        self.assertEqual(runs.work(run["id"]), "done")
        self.assertEqual(self.count(), 250)

        with mock.patch.object(io_views, "READ_SECONDS", -1):
            run_id = self.upload("f.csv", text, background="true").json()["run"]["id"]
        with mock.patch.object(io_files, "MAX_IMPORT_ROWS", 200):
            self.assertEqual(runs.work(run_id), "stopped")
        self.assertIn("Too many rows", self.get(run_id)["detail"])
        self.assertFalse(self.get(run_id)["can_continue"])

    def test_a_direct_import_needs_the_whole_file(self):
        with mock.patch.object(io_views, "_export_seconds", return_value=-1):
            resp = self.upload("f.csv", "name\n" + "x\n" * 250)
        self.assertEqual(resp.status_code, 413)
        self.assertIn("background", resp.json()["detail"])

    def test_every_format_uploads_as_a_file(self):
        self.assertEqual(self.upload("f.csv", self.CSV, limit=3).json()["created"], 3)
        self.assertEqual(self.upload(
            "f.json", '[{"name": "j1"}, {"name": "j2"}]').json()["created"], 2)
        self.assertEqual(self.upload("noext", '[{"name": "j3"}]').json()["created"], 1)
        # A plain CSV out of a western Excel.
        self.assertEqual(self.upload(
            "f.csv", "name;description\nÅrhus;Ærø\n".encode("cp1252")).json()["created"], 1)
        self.assertEqual(Site.objects.get(name="Århus").description, "Ærø")
        self.assertEqual(self.upload("f.json", "[{").status_code, 400)
        self.assertEqual(self.upload("f.xlsx", b"PKnope").status_code, 400)

    def test_failed_rows_too_many_for_a_sheet_come_as_csv(self):
        from openpyxl import Workbook

        from api import io_runs

        wb = Workbook()
        for row in (["name", "description"], ["", "a"], ["", "b"], ["", "c"]):
            wb.active.append(row)
        buf = io.BytesIO()
        wb.save(buf)
        run_id = self.upload("f.xlsx", buf.getvalue(), background="true").json()["run"]["id"]
        runs.work(run_id)
        path = f"/api/background-runs/{run_id}/failed-rows/"
        self.assertIn("f-failed.xlsx", self.client.get(path)["Content-Disposition"])
        with mock.patch.object(io_runs, "MAX_FAILED_SHEET", 2):
            self.assertIn("f-failed.csv", self.client.get(path)["Content-Disposition"])


class FairUseTests(RunCase):
    def test_one_import_a_tenant_and_two_in_all(self):
        first = self.start(self.names(3, "a"))
        second = self.start(self.names(3, "b"))
        self.as_(self.root, self.t2)
        other = self.start(self.names(3, "c"))
        self.assertIsNotNone(runs._claim(first, BackgroundRun().id))
        self.assertIsNone(runs._claim(second, BackgroundRun().id))
        self.assertIsNotNone(runs._claim(other, BackgroundRun().id))
        t3 = Tenant.objects.create(org=self.t1.org, name="T3", slug="t3")
        BackgroundRun.objects.create(tenant=t3, user=self.root, kind="import")
        self.assertEqual(runs.kick(), 0)
        self.as_(self.root)
        self.assertEqual(self.get(second)["waiting"], "Waiting for another import to finish")
        BackgroundRun.objects.filter(pk=first).update(state="done")
        with mock.patch.object(runs, "nudge", return_value=True) as nudge:
            self.assertEqual(runs.kick(), 1)
        self.assertEqual(str(nudge.call_args.args[0].pk), second)

    def test_old_files_go(self):
        run_id = self.start([*self.names(3), {"name": ""}])
        runs.work(run_id)
        self.assertTrue(self.get(run_id)["can_download_failed"])
        BackgroundRun.objects.filter(pk=run_id).update(files_until=timezone.now())
        with mock.patch.object(run_files, "older_than", return_value=True):
            self.assertEqual(runs.tidy()["files_removed"], 1)
        self.assertFalse(RunIssue.objects.exists())
        self.assertEqual(run_files.stored_ids(), [])
        self.assertFalse(self.get(run_id)["can_download_failed"])
        BackgroundRun.objects.update(finished_at=timezone.now() - timedelta(days=91))
        runs.tidy()
        self.get(run_id, 404)

    def test_the_sweep_has_a_worker_tidy_on_the_hour(self):
        with mock.patch.object(runs, "_ask_tidy") as ask, \
                mock.patch.object(runs.timezone, "now") as now:
            for minute, asked in ((59, 0), (0, 1), (1, 1)):
                now.return_value = datetime(2026, 12, 22, 9, minute, tzinfo=UTC)
                runs.sweep()
                self.assertEqual(ask.call_count, asked)

    def test_a_run_that_is_going_keeps_its_file(self):
        run_id = self.start(self.names(3))
        with mock.patch.object(run_files, "older_than", return_value=True):
            runs.tidy()
        self.assertEqual(runs.work(run_id), "done")


class RightsTests(RunCase):
    def _stops(self, run_id, change, said):
        """``change`` happens after the first batch."""
        real, calls = runs._batch, []

        def batch(*a, **kw):
            out = real(*a, **kw)
            if not calls:
                calls.append(1)
                change()
            return out

        with mock.patch.object(runs, "_batch", batch):
            self.assertEqual(runs.work(run_id), "stopped")
        run = BackgroundRun.objects.get(pk=run_id)
        self.assertEqual(run.done, 50)
        self.assertEqual(self.count(), 50)
        self.assertIn(said, run.detail)

    def test_the_role_is_taken_away(self):
        perm = self._grant(self.user, ["site"], ["view", "add"])
        self.as_(self.user)
        self._stops(self.start(self.names(130)), perm.delete, "can't import")

    def test_the_person_is_deactivated(self):
        self._grant(self.user, ["site"], ["view", "add"])
        self.as_(self.user)
        self._stops(self.start(self.names(130)),
                    lambda: User.objects.filter(pk=self.user.pk).update(is_active=False),
                    "no longer has access")

    def test_the_person_leaves_the_tenant(self):
        self._grant(self.user, ["site"], ["view", "add"])
        self.as_(self.user)
        self._stops(self.start(self.names(130)),
                    lambda: self.user.profile.tenants.remove(self.t1), "no longer has access")

    def _token(self):
        from auth_api.models import hash_api_key

        token = ApiToken.objects.create(
            user=self.root, tenant=self.t1, name="ci", key_hash=hash_api_key("k" * 40))
        self.client.logout()
        self.client.credentials(HTTP_AUTHORIZATION="Token " + "k" * 40)
        return token

    def test_the_token_is_deleted(self):
        token = self._token()
        run_id = self.start(self.names(130))
        self._stops(run_id, token.delete, "token")
        self.assertEqual(ChangeLogEntry.objects.filter(object_repr="s001").get().via, "api")

    def test_the_token_becomes_read_only(self):
        token = self._token()
        self._stops(self.start(self.names(130)),
                    lambda: ApiToken.objects.filter(pk=token.pk).update(scope="read"),
                    "read-only")

    def test_site_limits_hold_in_a_run(self):
        self._grant(self.user, ["prefix"], ["view", "add", "change"], [self.site2])
        self._grant(self.user, ["site", "status"], ["view"])
        self.as_(self.user)
        rows = [{"cidr": f"10.0.{i}.0/24", "site": site, "status": "active"}
                for i, site in enumerate(["BER", "AMS", "BER", "AMS"])]
        run_id = self.start(rows, "prefix")
        runs.work(run_id)
        run = self.get(run_id)
        self.assertEqual(run["counts"], {"created": 2, "updated": 0, "failed": 2})
        self.assertEqual(set(Prefix.objects.values_list("site__name", flat=True)), {"BER"})

    def test_ids_of_another_tenant_do_nothing(self):
        theirs = Site.objects.create(tenant=self.t2, name="theirs")
        rows = [{"id": str(theirs.id), "name": "mine"}, *self.names(2)]
        run_id = self.start(rows)
        runs.work(run_id)
        theirs.refresh_from_db()
        self.assertEqual(theirs.name, "theirs")
        self.assertEqual(Site.objects.get(name="mine").tenant, self.t1)
        prefixes = [{"cidr": f"10.1.{i}.0/24", "site": str(theirs.id), "status": "active"}
                    for i in range(3)]
        run_id = self.start(prefixes, "prefix")
        runs.work(run_id)
        self.assertEqual(self.get(run_id)["counts"]["failed"], 3)

    def test_who_sees_a_run(self):
        self._grant(self.user, ["site"], ["view", "add"])
        other = self._user("bob")
        self._grant(other, ["site"], ["view", "add"])
        self.as_(self.user)
        run_id = self.start([*self.names(3), {"name": ""}])
        runs.work(run_id)
        paths = ("", "failed-rows/", "download/")
        self.as_(other)
        for p in paths:
            self.assertEqual(
                self.client.get(f"/api/background-runs/{run_id}/{p}").status_code, 404)
        for p in ("cancel/", "continue/"):
            self.assertEqual(
                self.client.post(f"/api/background-runs/{run_id}/{p}").status_code, 404)
        self.assertEqual(self.client.get("/api/background-runs/").json()["results"], [])
        # An administrator sees it in its own tenant only, and can't go on for them.
        self.as_(self.root)
        self.assertFalse(self.get(run_id)["mine"])
        self.assertEqual(
            self.client.post(f"/api/background-runs/{run_id}/continue/").status_code, 403)
        self.assertEqual(
            self.client.get("/api/background-runs/?mine=1").json()["results"], [])
        self.as_(self.root, self.t2)
        self.get(run_id, 404)

    def test_the_folder_is_not_served(self):
        run_id = self.start(self.names(3))
        resp = self.client.get(f"/media/background-runs/{run_id}/input")
        self.assertEqual(resp.status_code, 404)


class DirectImportTests(RunCase):
    def test_it_stops_in_time_and_says_where_to_go_on(self):
        with mock.patch.object(io_import, "BATCH_ROWS", 1), \
                mock.patch.object(io_views, "_export_seconds", return_value=0.0):
            body = self.send(self.names(5), background=False).json()
        self.assertEqual((body["created"], body["not_processed"], body["continue_from"]),
                         (0, 5, 1))
        body = self.send(self.names(5), background=False, limit=3).json()
        self.assertEqual((body["total"], body["created"], body["continue_from"]), (5, 3, 4))
        body = self.send(self.names(5), background=False,
                         start_row=body["continue_from"]).json()
        self.assertEqual((body["created"], body["updated"], body["continue_from"]), (2, 0, None))
        self.assertEqual(self.count(), 5)

    def test_numbers_that_make_no_sense(self):
        for kw in ({"start_row": 0}, {"limit": "x"}, {"start_row": 9}):
            self.assertEqual(self.send(self.names(5), background=False, **kw).status_code, 400)

    def test_a_refused_row_leaves_no_search_entry(self):
        self._grant(self.user, ["prefix"], ["view", "add"], [self.site2])
        self._grant(self.user, ["site", "status"], ["view"])
        self.as_(self.user)
        body = self.send([{"cidr": "10.9.0.0/24", "site": "AMS", "status": "active"}],
                         "prefix").json()
        self.assertEqual(len(body["errors"]), 1)
        self.assertFalse(SearchEntry.objects.filter(title="10.9.0.0/24").exists())


class SharedLookupTests(RunCase):
    """Names are looked up once a batch, and again once a row changes them."""

    def setUp(self):
        super().setUp()
        maker = Manufacturer.objects.create(tenant=self.t1, name="Acme", slug="acme")
        self.kind = DeviceType.objects.create(tenant=self.t1, manufacturer=maker, model="X1",
                                              name="X1")
        for i in range(3):
            InterfaceTemplate.objects.create(device_type=self.kind, name=f"ge{i}")
        DeviceRole.objects.create(tenant=self.t1, name="Leaf", slug="leaf")

    def _devices(self, n, prefix="d"):
        return [{"name": f"{prefix}{i}", "site": "AMS", "device_type": "X1", "role": "leaf",
                 "status": "active"} for i in range(n)]

    def test_devices_of_one_batch_all_get_their_ports(self):
        self.assertEqual(self.send(self._devices(2), "device").json()["errors"], [])
        self.assertEqual(
            [d.interfaces.count() for d in Device.objects.filter(tenant=self.t1)], [3, 3])

    def test_a_row_may_name_one_the_file_made_or_renamed(self):
        rows = [{"name": "child", "parent": "top", "slug": "child"},
                {"name": "top", "slug": "top", "parent": ""},
                {"name": "late", "parent": "top", "slug": "late"}]
        body = self.send(rows, "region", background=False).json()
        # The first names a region that is not there yet; the last one does.
        self.assertEqual([e["row"] for e in body["errors"]], [1], body)
        self.assertEqual(body["created"], 2)

    def test_a_missing_name_is_found_once_it_exists(self):
        p = Prefix.objects.create(tenant=self.t1, cidr="10.0.0.0/24", status=status_for(self.t1))
        rows = [{"ip_address": f"10.0.0.{i}", "prefix": str(p.id), "status": "active",
                 "assigned_device": "d1"} for i in (1, 2)]
        self.assertEqual(len(self.send(rows, "ipaddress").json()["errors"]), 2)
        self.assertEqual(self.send(self._devices(2), "device").json()["errors"], [])
        self.assertEqual(self.send(rows, "ipaddress").json()["errors"], [])

    def test_queries_per_ip_row(self):
        from django.db import connection
        from django.test.utils import CaptureQueriesContext

        p = Prefix.objects.create(tenant=self.t1, cidr="10.0.0.0/16", status=status_for(self.t1))
        rows = [{"ip_address": f"10.0.1.{i}", "prefix": str(p.id), "status": "active"}
                for i in range(1, 51)]
        with CaptureQueriesContext(connection) as ctx:
            body = self.send(rows, "ipaddress", background=False).json()
        self.assertEqual(body["created"], 50)
        # About 35 a row before the lookups were shared.
        self.assertLess(len(ctx) / 50, 19)


class ExportRunTests(RunCase):
    def setUp(self):
        super().setUp()
        for i in range(6):
            Site.objects.create(tenant=self.t1, name=f"x{i}")
        ctx = mock.patch.object(io_views, "RUN_EXPORT_ROWS", 3)
        ctx.__enter__()
        self.addCleanup(ctx.__exit__, None, None, None)

    def export(self, **body):
        return self.client.post("/api/io/site/export/", {"fmt": "csv", **body}, format="json")

    def _rows(self, run_id):
        resp = self.client.get(f"/api/background-runs/{run_id}/download/")
        self.assertEqual(resp.status_code, 200)
        return list(csv.DictReader(io.StringIO(b"".join(resp.streaming_content).decode())))

    def test_a_large_export_becomes_a_download(self):
        self.assertEqual(self.export().status_code, 200)
        resp = self.export(background=True)
        self.assertEqual(resp.status_code, 202)
        run_id = resp.json()["run"]["id"]
        self.assertEqual(
            self.client.get(f"/api/background-runs/{run_id}/download/").status_code, 404)
        self.assertEqual(runs.work(run_id), "done")
        self.assertEqual(len(self._rows(run_id)), Site.objects.filter(tenant=self.t1).count())
        self.assertEqual(Notification.objects.get().title, "Sites: export ready")

    def test_a_selection_stays_a_selection(self):
        ids = [str(pk) for pk in Site.objects.filter(
            name__startswith="x").values_list("pk", flat=True)[:4]]
        run_id = self.export(background=True, ids=ids).json()["run"]["id"]
        runs.work(run_id)
        self.assertEqual({r["id"] for r in self._rows(run_id)}, set(ids))

        run_id = self.export(background=True, ids=ids).json()["run"]["id"]
        run_files.remove(run_id)
        self.assertEqual(runs.work(run_id), "stopped")

    def test_out_of_time_it_goes_on_in_the_background_when_allowed(self):
        with mock.patch.object(io_views, "RUN_EXPORT_ROWS", 5000), \
                mock.patch.object(io_views, "_export_seconds", return_value=-1):
            self.assertEqual(self.export().status_code, 413)
            self.assertEqual(self.export(background=True).status_code, 202)

    def test_rights_are_read_when_it_runs(self):
        perm = self._grant(self.user, ["site"], ["view"])
        self.as_(self.user)
        run_id = self.export(background=True).json()["run"]["id"]
        perm.sites.set([self.site2])
        runs.work(run_id)
        self.assertEqual([r["name"] for r in self._rows(run_id)], ["BER"])

    def test_the_working_site_is_kept(self):
        BackgroundRun.objects.all().delete()
        for i in range(5):
            Prefix.objects.create(tenant=self.t1, cidr=f"10.{i}.0.0/24", site=self.site2,
                                  status=status_for(self.t1))
            Prefix.objects.create(
                tenant=self.t1, cidr=f"10.{i}.1.0/24", status=status_for(self.t1),
                site=Site.objects.get(tenant=self.t1, name="AMS"))
        session = self.client.session
        session["working_site_id"] = str(self.site2.pk)
        session.save()
        run_id = self.client.post("/api/io/prefix/export/", {"fmt": "csv", "background": True},
                                  format="json").json()["run"]["id"]
        runs.work(run_id)
        self.assertEqual({r["site"] for r in self._rows(run_id)}, {"BER"})

    def test_a_killed_export_starts_over(self):
        run_id = self.export(background=True).json()["run"]["id"]
        with mock.patch.object(io_views.ExportPlan, "to_row", side_effect=Killed), \
                self.assertRaises(Killed):
            runs.work(run_id)
        self.silence(run_id)
        self.assertEqual(runs.work(run_id), "done")
        self.assertEqual(len(self._rows(run_id)), Site.objects.filter(tenant=self.t1).count())
        folder = run_files.folder(BackgroundRun.objects.get(pk=run_id))
        self.assertEqual([p.name for p in folder.iterdir()], ["output"])


class ConnectionRulesAfterImportTests(RunCase):
    """The rules about connections are judged again once a file is in."""

    def _asked(self, **kw):
        with mock.patch("compliance.runs.request_run") as ask:
            with self.captureOnCommitCallbacks(execute=True):
                runs.work(self.start(self.names(60), **kw))
        return [c.args for c in ask.call_args_list]

    def test_once_after_the_last_batch(self):
        self.assertEqual(self._asked(), [(self.t1.pk,)])

    def test_not_after_a_check(self):
        self.assertEqual(self._asked(dry_run=True), [])
