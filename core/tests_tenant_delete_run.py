"""Deleting a large tenant as a background run (#623): closed to everyone
meanwhile, all of it or nothing, and never closed for ever."""
from __future__ import annotations

import tempfile
import threading
from contextlib import ExitStack
from datetime import timedelta
from unittest import mock

from django.contrib.auth.models import User
from django.core.files.base import ContentFile
from django.db import IntegrityError, OperationalError, connection, transaction
from django.test import TransactionTestCase, override_settings
from django.utils import timezone
from rest_framework.test import APIClient, APITestCase

from api.models import Device, Document, Interface, Manufacturer, Prefix, Site, Status
from audit.models import ChangeLogEntry
from auth_api.models import (
    ApiToken,
    ObjectPermission,
    UserProfile,
    generate_api_key,
    hash_api_key,
)
from core import tenant_delete, tenant_delete_run, tenant_lock
from core.models import Notification, Organization, Tenant
from jobs import gate, runs
from jobs.models import BackgroundRun


class Killed(BaseException):
    """The worker process is gone."""


def issue(user, tenant):
    raw = generate_api_key()
    return ApiToken.objects.create(
        user=user, tenant=tenant, name="t", key_hash=hash_api_key(raw)), raw


def fill(tenant, devices=3):
    st = Status.objects.create(tenant=tenant, name="Active", slug="active")
    site = Site.objects.create(tenant=tenant, name="A")
    for n in range(devices):
        dev = Device.objects.create(tenant=tenant, name=f"sw{n}", site=site, status=st)
        Interface.objects.bulk_create(Interface(device=dev, name=f"e{i}") for i in range(4))
    Prefix.objects.create(tenant=tenant, cidr="10.0.0.0/24", status=st)


class _Runs(APITestCase):
    def setUp(self):
        with ExitStack() as stack:
            for ctx in (mock.patch.object(tenant_delete_run, "LARGE", 5),
                        mock.patch.object(tenant_delete, "CHUNK", 2),
                        mock.patch.object(tenant_delete_run.time, "sleep"),
                        mock.patch.object(runs, "queue_up", return_value=True),
                        mock.patch.object(runs, "nudge", return_value=True),
                        # The test's rows are not there yet for a second connection.
                        mock.patch.object(runs._Pulse, "SECONDS", 3600)):
                stack.enter_context(ctx)
            self.addCleanup(stack.pop_all().close)
        self.org = Organization.objects.create(name="O", slug="o")
        self.tenant = Tenant.objects.create(org=self.org, name="Acme", slug="acme")
        self.other = Tenant.objects.create(org=self.org, name="Other", slug="other")
        for t in (self.tenant, self.other):
            fill(t)
        self.root = User.objects.create_superuser("root", "r@a.c", "pw")
        self.login(self.root, self.other)

    def login(self, user, tenant):
        self.client.force_login(user)
        s = self.client.session
        s["current_tenant_id"] = str(tenant.pk)
        s.save()

    def member(self, name, *grants, tenants=()):
        """A user of ``tenants`` with ``(tenants, types, actions)`` grants."""
        user = User.objects.create_user(name, password="pw")
        profile, _ = UserProfile.objects.get_or_create(user=user)
        profile.tenants.set(tenants)
        for where, types, actions in grants:
            p = ObjectPermission.objects.create(
                name=f"{name}{len(types)}", object_types=types, actions=actions)
            p.users.add(user)
            p.tenants.set(where)
        return user

    def url(self, tenant=None):
        return f"/api/tenants/{(tenant or self.tenant).pk}/"

    def ask(self, tenant=None):
        r = self.client.delete(self.url(tenant))
        self.assertEqual(r.status_code, 202, r.content)
        return r.json()["run"]["id"]

    def run_of(self, pk):
        return BackgroundRun.objects.get(pk=pk)

    def untouched(self, tenant):
        tenant.refresh_from_db()
        self.assertEqual(
            (tenant.is_active, tenant.deleting_at, Device.objects.filter(tenant=tenant).count(),
             Interface.objects.filter(device__tenant=tenant).count()), (True, None, 3, 12))


class TenantDeleteRunTests(_Runs):
    def test_it_goes_and_nobody_elses(self):
        run_id = self.ask()
        self.tenant.refresh_from_db()
        self.assertFalse(self.tenant.is_active)
        self.assertEqual(Device.objects.filter(tenant=self.tenant).count(), 3)
        before = self.client.get(f"/api/background-runs/{run_id}/").json()
        self.assertEqual((before["title"], before["state"], before["object_id"]),
                         ("Acme", "queued", str(self.tenant.pk)))

        self.assertEqual(runs.work(run_id), "done")

        self.assertFalse(Tenant.objects.filter(pk=self.tenant.pk).exists())
        self.assertFalse(Device.objects.filter(tenant_id=self.tenant.pk).exists())
        self.untouched(self.other)
        run = self.run_of(run_id)
        self.assertEqual((run.state, run.done, run.tenant_id), ("done", run.total, None))
        entry = ChangeLogEntry.objects.get(object_type="core.tenant", action="delete")
        self.assertEqual((entry.user, entry.object_id, entry.request_id),
                         (self.root, str(self.tenant.pk), run.request_id))
        note = Notification.objects.get(user=self.root)
        self.assertEqual((note.title, note.tenant_id), ("Acme: deleted", None))
        after = self.client.get(f"/api/background-runs/{run_id}/").json()
        self.assertEqual((after["state"], after["counts"]), ("done", {"deleted": run.total}))

    def test_a_small_one_goes_at_once(self):
        with mock.patch.object(tenant_delete_run, "LARGE", 10_000):
            r = self.client.delete(self.url())
        self.assertEqual(r.status_code, 204)
        self.assertFalse(Tenant.objects.filter(pk=self.tenant.pk).exists())
        self.assertFalse(BackgroundRun.objects.exists())
        self.assertTrue(ChangeLogEntry.objects.filter(
            object_type="core.tenant", action="delete", user=self.root).exists())

    def test_the_progress_counts_its_rows(self):
        run_id, told = self.ask(), []
        real = tenant_delete.force_delete_tenant

        def tell_us(tenant, tell):
            return real(tenant, tell=lambda n: (told.append(n), tell(n)))

        with mock.patch.object(tenant_delete_run, "force_delete_tenant", tell_us):
            runs.work(run_id)
        self.assertEqual(told, sorted(told))
        self.assertEqual(told[-1], self.run_of(run_id).total)

    def test_without_a_queue_nothing_happens(self):
        with mock.patch.object(runs, "queue_up", return_value=False):
            r = self.client.delete(self.url())
        self.assertEqual(r.status_code, 503)
        self.assertIn("Nothing was deleted", r.json()["detail"])
        self.untouched(self.tenant)
        self.assertFalse(BackgroundRun.objects.exists())

    def test_asked_twice_it_is_the_same_run(self):
        self.assertEqual(self.ask(), self.ask())
        self.assertEqual(BackgroundRun.objects.count(), 1)

    def test_its_own_runs_end_first(self):
        mine = BackgroundRun.objects.create(
            tenant=self.tenant, user=self.root, kind="export", state="running",
            holder="11111111-1111-1111-1111-111111111111", heartbeat_at=timezone.now())
        waiting = BackgroundRun.objects.create(tenant=self.tenant, user=self.root, kind="import")
        theirs = BackgroundRun.objects.create(tenant=self.other, user=self.root, kind="import")
        run_id = self.ask()
        self.assertEqual(runs.work(run_id), "waits")
        mine.refresh_from_db()
        waiting.refresh_from_db()
        theirs.refresh_from_db()
        self.assertTrue(mine.cancel_requested)
        self.assertEqual((waiting.state, theirs.state), ("cancelled", "queued"))
        BackgroundRun.objects.filter(pk=mine.pk).update(state="cancelled")
        self.assertEqual(runs.work(run_id), "done")


class RightsTests(_Runs):
    def test_who_may_ask(self):
        reader = self.member("reader", ([], ["tenant"], ["view"]),
                             tenants=[self.tenant, self.other])
        self.login(reader, self.other)
        self.assertEqual(self.client.delete(self.url()).status_code, 403)
        r = self.client.post("/api/tenants/bulk-delete/", {"ids": [str(self.tenant.pk)]},
                             format="json")
        self.assertEqual(r.status_code, 403)
        # May delete tenants, but does not reach this one.
        far = self.member("far", ([], ["tenant"], ["view", "delete"]), tenants=[self.other])
        self.login(far, self.other)
        self.assertEqual(self.client.delete(self.url()).status_code, 404)
        self.untouched(self.tenant)

    def test_the_rights_are_those_of_when_it_starts(self):
        boss = self.member("boss", ([], ["tenant"], ["view", "delete"]),
                           tenants=[self.tenant, self.other])
        self.login(boss, self.other)
        for take in (lambda: ObjectPermission.objects.update(enabled=False),
                     lambda: boss.profile.tenants.remove(self.tenant),
                     lambda: User.objects.filter(pk=boss.pk).update(is_active=False)):
            run_id = self.ask()
            take()
            self.assertEqual(runs.work(run_id), "stopped")
            run = self.run_of(run_id)
            self.assertEqual(run.state, "failed")
            self.assertTrue(run.detail.endswith("Nothing was deleted."), run.detail)
            self.untouched(self.tenant)
            ObjectPermission.objects.update(enabled=True)
            boss.profile.tenants.add(self.tenant)

    def test_from_inside_the_tenant(self):
        boss = self.member("boss", ([self.tenant], ["tenant"], ["view", "delete"]))
        self.login(boss, self.tenant)
        run_id = self.ask()
        self.assertEqual(self.client.get(f"/api/background-runs/{run_id}/").status_code, 200)
        self.assertEqual(runs.work(run_id), "done")
        self.untouched(self.other)

    def test_an_api_token_that_was_taken_back(self):
        token, raw = issue(self.root, self.tenant)
        api = APIClient()
        api.credentials(HTTP_AUTHORIZATION=f"Token {raw}")
        r = api.delete(self.url())
        self.assertEqual(r.status_code, 202, r.content)
        run_id = r.json()["run"]["id"]
        # Closed for its token too, from now on.
        self.assertEqual(api.get(f"/api/background-runs/{run_id}/").status_code, 401)
        token.delete()
        self.assertEqual(runs.work(run_id), "stopped")
        self.untouched(self.tenant)

    def test_who_sees_the_run(self):
        run_id = self.ask()
        url = f"/api/background-runs/{run_id}/"
        boss = self.member("boss", ([], ["tenant"], ["view", "delete"]),
                           ([self.other], ["user"], ["view", "change"]),
                           tenants=[self.tenant, self.other])
        self.login(boss, self.other)  # an administrator of the other tenant
        self.assertEqual(self.client.get(url).status_code, 404)
        self.assertEqual(self.client.post(f"{url}cancel/").status_code, 404)
        self.assertEqual(self.client.delete(self.url()).status_code, 409)
        _token, raw = issue(self.root, self.other)
        api = APIClient()
        api.credentials(HTTP_AUTHORIZATION=f"Token {raw}")
        self.assertEqual(api.get(url).status_code, 404)
        second = User.objects.create_superuser("second", "s@a.c", "pw")
        self.login(second, self.other)
        self.assertEqual(self.client.get(url).status_code, 200)


class ClosedTests(_Runs):
    """While it is being deleted."""

    def setUp(self):
        super().setUp()
        self.login(self.root, self.tenant)
        self.run_id = self.ask()

    def test_nobody_reads_or_writes_in_it(self):
        dev = Device.objects.filter(tenant=self.tenant).first()
        for call in (lambda: self.client.get("/api/devices/"),
                     lambda: self.client.get(f"/api/devices/{dev.pk}/"),
                     lambda: self.client.post("/api/devices/", {"name": "new"}, format="json"),
                     lambda: self.client.patch(f"/api/devices/{dev.pk}/", {"name": "x"},
                                               format="json"),
                     lambda: self.client.post("/api/io/device/import/", {}, format="json"),
                     lambda: self.client.get("/api/search/?q=sw"),
                     lambda: self.client.get("/api/dashboard/")):
            r = call()
            self.assertEqual((r.status_code, r.json().get("code")), (409, "tenant_deleting"),
                             r.content)
        self.assertIn("Acme is being deleted", r.json()["detail"])
        self.assertFalse(Device.objects.filter(name__in=("new", "x")).exists())

    def test_they_are_told_and_can_go_elsewhere(self):
        me = self.client.get("/api/me/").json()
        self.assertEqual(me["active_tenant"], None)
        self.assertEqual(me["tenant_deleting"], {"id": str(self.tenant.pk), "name": "Acme"})
        for url in ("/api/notifications/", "/api/background-runs/", "/api/tenants/",
                    "/api/tenants/active/", "/api/me/prefs/", self.url()):
            self.assertEqual(self.client.get(url).status_code, 200, url)
        r = self.client.post(f"{self.url(self.other)}switch/")
        self.assertEqual(r.status_code, 200)
        self.assertEqual(self.client.get("/api/devices/").json()["count"], 3)
        self.assertIsNone(self.client.get("/api/me/").json()["tenant_deleting"])

    def test_it_is_not_offered(self):
        names = [t["name"] for t in self.client.get("/api/tenants/?picker=1").json()["results"]]
        self.assertEqual(names, ["Other"])
        listed = {t["name"]: t["deleting"]
                  for t in self.client.get("/api/tenants/").json()["results"]}
        self.assertEqual(listed, {"Acme": True, "Other": False})
        self.login(self.root, self.other)
        self.assertEqual(self.client.post(f"{self.url()}switch/").status_code, 409)

    def test_the_tenant_itself_can_not_be_changed(self):
        self.login(self.root, self.other)
        r = self.client.patch(self.url(), {"is_active": True}, format="json")
        self.assertEqual(r.status_code, 409)
        r = self.client.post("/api/tenants/bulk-update/", {
            "ids": [str(self.tenant.pk), str(self.other.pk)], "fields": {"is_active": True}},
            format="json")
        self.assertEqual(r.status_code, 409)
        self.tenant.refresh_from_db()
        self.assertFalse(self.tenant.is_active)

    def test_its_api_tokens_are_refused(self):
        _t, raw = issue(self.root, self.tenant)
        api = APIClient()
        api.credentials(HTTP_AUTHORIZATION=f"Token {raw}")
        self.assertIn(api.get("/api/devices/").status_code, (401, 403))

    def test_no_job_runs_for_it(self):
        done = []
        for args, ran in (((str(self.tenant.pk),), False), ((self.tenant.pk,), False),
                          ((str(self.other.pk),), True), (("x", 5), True)):
            job = gate.Job.create("math.sqrt", args=args, connection=mock.Mock())
            before = len(done)
            with mock.patch("rq.job.Job.perform", lambda j: done.append(j)):
                job.perform()
            self.assertEqual(len(done) > before, ran, args)
        with mock.patch.object(tenant_lock, "locked_ids", side_effect=IntegrityError), \
                self.assertRaises(IntegrityError):
            gate.Job.create("math.sqrt", args=(str(self.other.pk),),
                            connection=mock.Mock()).perform()

    def test_the_queues_use_that_job(self):
        import django_rq

        self.assertIs(django_rq.get_queue("default").job_class, gate.Job)

    def test_the_schedulers_leave_it_out(self):
        from monitoring.models import CheckState
        from monitoring.scheduler import materialise_states

        self.assertEqual(materialise_states()["tenants"], 1)
        rows = tenant_lock.leave_out(Device.objects.all())
        self.assertEqual(set(rows.values_list("tenant", flat=True)), {self.other.pk})
        runs.cancel(self.run_id)
        self.assertEqual(materialise_states()["tenants"], 2)
        rows = CheckState.objects.all()
        self.assertIs(tenant_lock.leave_out(rows), rows)

    def test_sockets_have_no_tenant(self):
        from auth_api.permissions import active_tenant

        self.assertIsNone(active_tenant(self.root, self.client.session))


class FileTests(_Runs):
    """Files go with the commit of the run, never before."""

    def setUp(self):
        super().setUp()
        media = tempfile.TemporaryDirectory(prefix="danbyte-tenant-run-test-")
        self.addCleanup(media.cleanup)
        used = override_settings(MEDIA_ROOT=media.name)
        used.enable()
        self.addCleanup(used.disable)
        self.files = {}
        for t in (self.tenant, self.other):
            doc = Document.objects.create(
                tenant=t, name="Plan", object_type="core.tenant", object_id=t.pk,
                file=ContentFile(b"plan", name="plan.pdf"))
            t.picture.save("x.webp", ContentFile(b"logo"))
            self.files[t.pk] = [doc.file, t.picture]

    def there(self, tenant):
        return [f.storage.exists(f.name) for f in self.files[tenant.pk]]

    def test_they_stay_when_it_stops_and_go_when_it_is_through(self):
        run_id = self.ask()
        with self.captureOnCommitCallbacks(execute=True), \
                mock.patch.object(tenant_delete, "_keep_out", side_effect=runs.Stop("No.")):
            self.assertEqual(runs.work(run_id), "stopped")
        self.assertEqual(self.there(self.tenant), [True, True])
        with self.captureOnCommitCallbacks(execute=True):
            self.assertEqual(runs.work(self.ask()), "done")
        self.assertEqual(self.there(self.tenant), [False, False])
        self.assertEqual(self.there(self.other), [True, True])


class NotDeletedTests(_Runs):
    """What is left when it does not get through: everything, and open."""

    def test_the_worker_dies_halfway_and_it_starts_over(self):
        run_id, real, left = self.ask(), tenant_delete._keep_out, []

        def die(tenant):
            left.append(Device.objects.filter(tenant=tenant).count())
            raise Killed

        with mock.patch.object(tenant_delete, "_keep_out", die), self.assertRaises(Killed):
            runs.work(run_id)
        self.assertLess(left[0], 3)  # it was on its way
        self.assertEqual(Device.objects.filter(tenant=self.tenant).count(), 3)
        self.tenant.refresh_from_db()
        self.assertIsNotNone(self.tenant.deleting_at)  # closed still: it goes on by itself
        self.assertFalse(ChangeLogEntry.objects.filter(object_type="core.tenant",
                                                       action="delete").exists())
        self.assertEqual(runs.work(run_id), "nothing to do")  # not taken for dead yet
        BackgroundRun.objects.filter(pk=run_id).update(
            heartbeat_at=timezone.now() - 2 * runs.STALE)
        self.assertIs(tenant_delete._keep_out, real)
        self.assertEqual(runs.work(run_id), "done")
        self.assertFalse(Tenant.objects.filter(pk=self.tenant.pk).exists())

    def test_an_error_stops_it_and_opens_it_again(self):
        run_id = self.ask()
        with mock.patch.object(tenant_delete, "_keep_out",
                               side_effect=IntegrityError("secret detail")), \
                self.assertLogs("danbyte.tenants", "ERROR"):
            self.assertEqual(runs.work(run_id), "stopped")
        run = self.run_of(run_id)
        self.assertEqual((run.state, run.done), ("failed", 0))
        self.assertIn(tenant_delete_run.NOTHING, run.detail)
        self.assertNotIn("secret", run.detail)
        self.untouched(self.tenant)
        self.assertEqual(self.client.post(
            f"/api/background-runs/{run_id}/continue/").status_code, 200)
        self.assertEqual(runs.work(run_id), "done")

    def test_a_worker_that_keeps_dying_opens_it_again(self):
        run_id = self.ask()
        BackgroundRun.objects.filter(pk=run_id).update(attempts=1 + runs.MAX_CONTINUES)
        self.assertEqual(runs.work(run_id), "stopped")
        self.untouched(self.tenant)
        self.assertIn("Nothing was deleted.", self.run_of(run_id).detail)
        self.assertEqual(Notification.objects.get().title, "Acme: not deleted")
        # And again, by whoever started it.
        r = self.client.post(f"/api/background-runs/{run_id}/continue/")
        self.assertEqual(r.status_code, 200, r.content)
        self.tenant.refresh_from_db()
        self.assertIsNotNone(self.tenant.deleting_at)
        self.assertEqual(runs.work(run_id), "done")

    def test_started_again_when_it_is_gone_or_going(self):
        run_id = self.ask()
        runs.cancel(run_id)
        self.untouched(self.tenant)
        second = self.ask()
        again = f"/api/background-runs/{run_id}/continue/"
        r = self.client.post(again)
        self.assertEqual((r.status_code, r.json()["detail"]),
                         (409, "This tenant is already being deleted."))
        self.assertEqual(runs.work(second), "done")
        r = self.client.post(again)
        self.assertEqual((r.status_code, r.json()["detail"]),
                         (409, "This tenant no longer exists."))

    def test_the_worker_died_after_it_was_through(self):
        run_id = self.ask()
        with mock.patch.object(runs, "_end", side_effect=Killed), self.assertRaises(Killed):
            runs.work(run_id)
        self.assertFalse(Tenant.objects.filter(pk=self.tenant.pk).exists())
        BackgroundRun.objects.filter(pk=run_id).update(
            heartbeat_at=timezone.now() - 2 * runs.STALE)
        self.assertEqual(runs.work(run_id), "done")
        self.assertEqual(self.run_of(run_id).state, "done")

    def test_cancelled_halfway(self):
        run_id = self.ask()
        with mock.patch.object(tenant_delete, "_keep_out", side_effect=runs._Cancelled):
            self.assertEqual(runs.work(run_id), "cancelled")
        self.untouched(self.tenant)

    def test_an_inactive_tenant_is_inactive_again(self):
        Tenant.objects.filter(pk=self.tenant.pk).update(is_active=False)
        run_id = self.ask()
        runs.cancel(run_id)
        self.tenant.refresh_from_db()
        self.assertEqual((self.tenant.is_active, self.tenant.deleting_at), (False, None))

    def test_a_row_that_came_in_makes_it_start_over(self):
        run_id, real, turns = self.ask(), tenant_delete._keep_out, []

        def keep_out(tenant):
            turns.append(1)
            if len(turns) == 1:
                with connection.cursor() as cur:  # as PostgreSQL would say it
                    cur.execute("INSERT INTO auth_user_groups (user_id, group_id) "
                                "VALUES (%s, 2000000000)", [self.root.pk])
            real(tenant)

        with mock.patch.object(tenant_delete, "_keep_out", keep_out):
            self.assertEqual(runs.work(run_id), "done")
        self.assertEqual(len(turns), 2)

    def test_somebody_who_never_stops(self):
        run_id = self.ask()
        exc = IntegrityError("x")
        exc.__cause__ = type("E", (Exception,), {"sqlstate": "23503"})()
        with mock.patch.object(tenant_delete, "_keep_out", side_effect=exc):
            self.assertEqual(runs.work(run_id), "stopped")
        self.assertEqual(self.run_of(run_id).detail,
                         "Something kept saving in this tenant. Nothing was deleted.")
        self.untouched(self.tenant)

    def test_the_sweep_opens_one_without_a_run(self):
        kept = self.ask()
        tenant_lock.lock(self.other)
        old = timezone.now() - timedelta(hours=1)
        Tenant.objects.update(deleting_at=old)
        runs.sweep()
        self.untouched(self.other)
        self.tenant.refresh_from_db()
        self.assertEqual(self.tenant.deleting_at, old)
        BackgroundRun.objects.filter(pk=kept).delete()
        runs.sweep()
        self.untouched(self.tenant)


class BulkTests(_Runs):
    def bulk(self, *tenants):
        r = self.client.post("/api/tenants/bulk-delete/",
                             {"ids": [str(t.pk) for t in tenants]}, format="json")
        self.assertEqual(r.status_code, 200, r.content)
        return r.json()

    def test_small_ones_at_once_and_a_run_for_each_large_one(self):
        small = Tenant.objects.create(org=self.org, name="Small", slug="small")
        out = self.bulk(self.tenant, small, self.other)
        self.assertEqual((out["deleted"], out["failed"]), (1, []))
        # The one they are in is last: their rights may be from there.
        self.assertEqual([r["title"] for r in out["runs"]], ["Acme", "Other"])
        for run in out["runs"]:
            self.assertEqual(runs.work(run["id"]), "done")
        self.assertFalse(Tenant.objects.exists())
        self.assertEqual(ChangeLogEntry.objects.filter(
            object_type="core.tenant", action="delete").count(), 3)

    def test_one_that_fails_does_not_hide_the_others(self):
        small = Tenant.objects.create(org=self.org, name="Small", slug="small")
        real = tenant_delete.force_delete_tenant

        def fail(tenant, **kw):
            if tenant.pk == small.pk:
                raise IntegrityError("secret detail")
            return real(tenant, **kw)

        with mock.patch.object(tenant_delete, "force_delete_tenant", fail):
            out = self.bulk(small, self.tenant)
        self.assertEqual((out["deleted"], len(out["runs"])), (0, 1))
        self.assertEqual([f["name"] for f in out["failed"]], ["Small"])
        self.assertNotIn("secret", out["failed"][0]["detail"])
        self.assertTrue(Tenant.objects.filter(pk=small.pk, deleting_at=None).exists())

    def test_a_small_one_that_is_written_in_gets_a_run(self):
        small = Tenant.objects.create(org=self.org, name="Small", slug="small")
        real, turns = tenant_delete.force_delete_tenant, []

        def tangled(tenant, **kw):
            turns.append(tenant.deleting_at is not None)
            if len(turns) == 1:
                exc = OperationalError("deadlock detected")
                exc.__cause__ = type("E", (Exception,), {"sqlstate": "40P01"})()
                raise exc
            return real(tenant, **kw)

        with mock.patch.object(tenant_delete, "force_delete_tenant", tangled), \
                mock.patch.object(tenant_delete_run, "force_delete_tenant", tangled):
            self.assertEqual(runs.work(self.ask(small)), "done")
        self.assertEqual(turns, [False, True])  # closed for the second
        self.assertFalse(Tenant.objects.filter(pk=small.pk).exists())
        self.assertEqual(ChangeLogEntry.objects.filter(
            object_type="core.tenant", object_id=small.pk, action="delete").count(), 1)

    def test_no_time_left_for_more_at_once(self):
        small = Tenant.objects.create(org=self.org, name="Small", slug="small")
        with mock.patch("api.viewsets.TENANTS_AT_ONCE_SECONDS", 0):
            out = self.bulk(small)
        self.assertEqual((out["deleted"], len(out["runs"])), (0, 1))


@override_settings(ALLOWED_HOSTS=["testserver"])
class MeanwhileTests(TransactionTestCase):
    """What the delete holds, seen from another connection."""

    @classmethod
    def tearDownClass(cls):
        super().tearDownClass()
        from auth_api.builtin_groups import ensure_builtin_groups

        ensure_builtin_groups()

    def elsewhere(self, work):
        """``work`` on a connection of its own: what became of it."""
        out = []

        def go():
            try:
                with transaction.atomic(), connection.cursor() as cur:
                    cur.execute("SET LOCAL lock_timeout = 300")
                    work()
                out.append("done")
            except Exception as exc:  # noqa: BLE001
                out.append(type(exc).__name__)
            finally:
                connection.close()

        t = threading.Thread(target=go)
        t.start()
        t.join()
        return out[0]

    def test_others_work_on_and_nothing_slips_in(self):
        org = Organization.objects.create(name="O", slug="o")
        gone = Tenant.objects.create(org=org, name="Acme", slug="acme")
        kept = Tenant.objects.create(org=org, name="Other", slug="other")
        for t in (gone, kept):
            fill(t)
        root = User.objects.create_superuser("root", "r@a.c", "pw")
        real, seen = tenant_delete._keep_out, {}

        def add(tenant, name):
            return lambda: Manufacturer.objects.create(tenant=tenant, name=name, slug=name)

        def keep_out(tenant):
            seen["before"] = self.elsewhere(add(gone, "early"))
            seen["closed"] = self.elsewhere(
                lambda: seen.update(ids=tenant_lock.locked_ids()))
            real(tenant)
            seen["after"] = self.elsewhere(add(gone, "late"))
            seen["other"] = self.elsewhere(add(kept, "late"))

        with mock.patch.object(tenant_delete_run, "LARGE", 5), \
                mock.patch.object(tenant_delete, "CHUNK", 2), \
                mock.patch.object(runs, "queue_up", return_value=True), \
                mock.patch.object(runs, "nudge", return_value=True), \
                mock.patch.object(tenant_delete, "_keep_out", keep_out):
            self.client.force_login(root)
            r = self.client.delete(f"/api/tenants/{gone.pk}/")
            self.assertEqual(r.status_code, 202, r.content)
            self.assertEqual(runs.work(r.json()["run"]["id"]), "done")
        self.assertEqual(seen, {"before": "done", "closed": "done", "ids": [gone.pk],
                                "after": "OperationalError", "other": "done"})
        self.assertFalse(Tenant.objects.filter(pk=gone.pk).exists())
        self.assertEqual(Manufacturer.objects.filter(name__in=("early", "late")).get().tenant, kept)
        self.assertEqual(Device.objects.count(), 3)
