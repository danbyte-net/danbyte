"""ServiceNow review fixes: restarts after a setup save, run records that
always close, contested records, the connection list's queries, what the
runs list shows a reader, the wait a save sets, location counts."""
from __future__ import annotations

from datetime import timedelta
from unittest import mock

from django.db import connection as dbc
from django.test.utils import CaptureQueriesContext
from django.utils import timezone
from rest_framework.test import APITestCase

from api.models import Site
from auth_api.models import ObjectPermission
from core.models import Tag

from . import servicenow_runs as runs_
from . import servicenow_sync as sync
from . import tests_servicenow_import as imp
from .models import ServiceNowChange, ServiceNowConnection, ServiceNowRun
from .tests_servicenow_import import IN_ROOM, NETGEAR, ci, place, sid

# Test classes are reached through the module: one bound to a name here
# would be collected, and run, a second time.


class RestartTests(imp.Base):
    def stop_once(self):
        calls = []
        real = sync.scan

        def fake_scan(conn, full, now):
            calls.append(full)
            if len(calls) == 1:
                raise sync.Stopped("setup-changed")
            return real(conn, full=full, now=now)

        return calls, mock.patch.object(sync, "scan", side_effect=fake_scan)

    def test_a_setup_saved_without_sync_does_not_restart_the_run(self):
        ServiceNowConnection.objects.filter(pk=self.conn.pk).update(setup_sync=False)
        calls, patch = self.stop_once()
        with patch:
            result = self.run_sync(ci(1, "a"))
        self.assertEqual(calls, [True])
        self.assertEqual(result, {"skipped": "waiting"})
        self.assertEqual(list(ServiceNowRun.objects.values_list("state", flat=True)),
                         ["stopped"])

    def test_a_setup_saved_with_sync_restarts_the_run(self):
        calls, patch = self.stop_once()
        with patch:
            self.run_sync(ci(1, "a"))
        self.assertEqual(calls, [True, True])

    def test_a_scheduled_job_waits_for_retry_at_and_sync_now_does_not(self):
        ServiceNowConnection.objects.filter(pk=self.conn.pk).update(
            retry_at=timezone.now() + timedelta(hours=1))
        self.assertEqual(self.run_sync(ci(1, "a"), full=False), {"skipped": "waiting"})
        self.assertFalse(ServiceNowRun.objects.exists())
        self.run_sync(ci(1, "a"), full=True)
        self.assertEqual(ServiceNowRun.objects.get().state, "ok")


class RunRecordTests(imp.Base):
    def test_an_error_after_the_read_closes_the_record(self):
        ServiceNowConnection.objects.filter(pk=self.conn.pk).update(
            sync_mode="auto", last_full_at=timezone.now())
        self.conn.refresh_from_db()
        with mock.patch.object(sync, "accept", side_effect=RuntimeError("secret boom")), \
                self.assertRaises(RuntimeError):
            self.run_sync(ci(1, "a", location=IN_ROOM))
        run = ServiceNowRun.objects.get()
        self.assertEqual(run.state, "failed")
        self.assertIsNotNone(run.finished_at)
        self.assertNotIn("boom", run.error)

    def test_an_old_running_record_reads_as_failed(self):
        run = ServiceNowRun.objects.create(
            tenant=self.tenant, connection=self.conn,
            started_at=timezone.now() - timedelta(seconds=runs_.JOB_TIMEOUT + 60))
        self.assertEqual(runs_.row(run)["state"], "failed")
        self.assertEqual(runs_.summary(run)["state"], "failed")
        run.started_at = timezone.now()
        self.assertEqual(runs_.row(run)["state"], "running")

    def test_finish_locks_the_connection_before_clearing_setup_made(self):
        ServiceNowConnection.objects.filter(pk=self.conn.pk).update(
            setup_made=[{"id": "x", "name": "Env"}])
        run = runs_.start(self.conn, full=True, now=timezone.now())
        with CaptureQueriesContext(dbc) as q:
            runs_.finish(run, state=ServiceNowRun.OK)
        locked = [x["sql"] for x in q.captured_queries
                  if "FOR UPDATE" in x["sql"] and "servicenowconnection" in x["sql"]]
        self.assertTrue(locked)
        self.assertEqual(run.made["custom_fields"], [{"id": "x", "name": "Env"}])


class ContestTests(imp.Base):
    def test_an_ignored_record_takes_no_part(self):
        self.run_sync(ci(1, "a", serial="S9", updated="2020-01-01 00:00:00"))
        ServiceNowChange.objects.filter(sys_id=sid(1)).update(ignored=True)
        self.run_sync(ci(2, "b", serial="S9", updated="2099-01-01 00:00:00"), full=False)
        self.assertEqual((self.change(1).kind, self.change(1).ignored), ("new", True))
        self.assertEqual(self.change(2).kind, "new")

    def test_a_record_of_an_earlier_run_is_not_taken_off_this_runs_count(self):
        self.run_sync(ci(1, "a", serial="S9", updated="2020-01-01 00:00:00"))
        self.run_sync(ci(2, "b", serial="S9", updated="2099-01-01 00:00:00"), full=False)
        self.assertEqual([self.change(n).kind for n in (1, 2)], ["ambiguous"] * 2)
        counts = self.conn.last_sync_counts
        self.assertEqual((counts.get("new", 0), counts["ambiguous"]), (0, 2))


class ApiTests(APITestCase):
    setUp = imp.ImportApiTests.setUp
    as_, member = imp.ImportApiTests.as_, imp.ImportApiTests.member
    call, draft = imp.ImportApiTests.call, imp.ImportApiTests.draft
    device, fake, run_sync = imp.Base.device, imp.Base.fake, imp.Base.run_sync

    def test_sync_now_lets_a_queued_scheduled_job_run(self):
        ServiceNowConnection.objects.filter(pk=self.conn.pk).update(
            retry_at=timezone.now() + timedelta(hours=1), queued_at=timezone.now())
        r = self.client.post(f"/api/servicenow-connections/{self.conn.pk}/sync/")
        self.assertEqual(r.status_code, 202, r.content)
        self.conn.refresh_from_db()
        self.assertIsNone(self.conn.retry_at)
        self.run_sync(ci(1, "a"), full=False)
        self.assertEqual(ServiceNowRun.objects.get().state, "ok")


    def test_save_stores_whether_it_asked_for_a_run(self):
        self.call(self.fake(), "put", "setup/", {**self.draft(), "sync": False})
        self.conn.refresh_from_db()
        self.assertFalse(self.conn.setup_sync)
        self.call(self.fake(), "put", "setup/", {**self.draft(), "sync": True})
        self.conn.refresh_from_db()
        self.assertTrue(self.conn.setup_sync)

    def test_save_without_sync_keeps_a_later_rate_limit_wait(self):
        later = timezone.now() + timedelta(days=1)
        ServiceNowConnection.objects.filter(pk=self.conn.pk).update(retry_at=later)
        self.call(self.fake(), "put", "setup/", {**self.draft(), "sync": False})
        self.conn.refresh_from_db()
        self.assertEqual(self.conn.retry_at, later)
        ServiceNowConnection.objects.filter(pk=self.conn.pk).update(retry_at=None)
        self.call(self.fake(), "put", "setup/", {**self.draft(), "sync": False})
        self.conn.refresh_from_db()
        self.assertLess(self.conn.retry_at, later)
        self.assertGreater(self.conn.retry_at, timezone.now())

    def test_the_list_reads_last_runs_in_a_fixed_number_of_queries(self):
        def queries():
            with CaptureQueriesContext(dbc) as q:
                r = self.client.get("/api/servicenow-connections/")
            self.assertEqual(r.status_code, 200)
            return len(q.captured_queries), r.json()["results"]

        self.run_sync()
        before, _ = queries()
        for i in range(4):
            other = ServiceNowConnection.objects.create(
                tenant=self.tenant, name=f"c{i}", instance="x.service-now.com")
            ServiceNowRun.objects.create(
                tenant=self.tenant, connection=other, started_at=timezone.now())
        after, rows = queries()
        self.assertEqual(after, before)
        self.assertTrue(all(x["last_run"] for x in rows))

    def test_runs_list_names_only_what_the_reader_may_see(self):
        other = Site.objects.create(tenant=self.tenant, name="Hidden")
        tag = Tag.objects.create(tenant=self.tenant, name="t")
        ServiceNowRun.objects.create(
            tenant=self.tenant, connection=self.conn, started_at=timezone.now(),
            state="ok", made={
                "sites": [{"id": str(self.site.pk), "name": self.site.name},
                          {"id": str(other.pk), "name": "Hidden"}],
                "tags": [{"id": str(tag.pk), "name": "t"}]})
        row = self.client.get(self.base + "runs/").json()["results"][0]
        self.assertEqual(len(row["made"]["sites"]), 2)
        self.assertEqual(row["made_hidden"], {"sites": 0, "custom_fields": 0, "tags": 0})
        user = self.member("local", {"view": ["servicenowconnection"]})
        perm = ObjectPermission.objects.create(
            name="local-sites", object_types=["site"], actions=["view"])
        perm.users.add(user)
        perm.tenants.add(self.tenant)
        perm.sites.set([self.site])
        self.as_(user)
        row = self.client.get(self.base + "runs/").json()["results"][0]
        self.assertEqual([s["name"] for s in row["made"]["sites"]], [self.site.name])
        self.assertEqual(row["made"]["tags"], [])
        self.assertEqual((row["made_hidden"]["sites"], row["made_hidden"]["tags"]), (1, 1))

    def test_a_table_it_may_not_count_makes_counts_incomplete(self):
        fake = self.fake(answers={f"/api/now/table/{NETGEAR}": (403, {}, {})})
        data = self.call(fake, "get", f"locations/?table={NETGEAR}").json()
        self.assertTrue(data["counted"])
        self.assertFalse(data["counts_complete"])

    def test_a_rate_limit_while_counting_keeps_the_tree(self):
        fake = self.fake(answers={f"/api/now/table/{NETGEAR}": (429, {"Retry-After": "60"}, {})})
        r = self.call(fake, "get", f"locations/?table={NETGEAR}")
        self.assertEqual(r.status_code, 200, r.content)
        data = r.json()
        self.assertEqual(len(data["locations"]), 3)
        self.assertFalse(data["counted"])
        self.assertTrue(data["note"])

    def test_truncated_counts_only_named_locations(self):
        fake = self.fake(tables={"cmn_location": [
            *imp.LOCATIONS, place(803, ""), place(804, "")]})
        with mock.patch("integrations.servicenow_import_api.MAX_PLACES", 3):
            data = self.call(fake, "get", "locations/").json()
        self.assertEqual(len(data["locations"]), 3)
        self.assertFalse(data["truncated"])
