"""Renumbering a large prefix as a background run: all or nothing, with the
rights of now, and a plain answer for who saves in the same space meanwhile."""
from __future__ import annotations

from unittest import mock

from django.contrib.auth.models import User
from django.db import connection, transaction
from django.test import TransactionTestCase, override_settings
from django.utils import timezone

from api import renumber as rn
from api import renumber_runs
from api.models import VRF, IPAddress, IPRange, Prefix
from audit.models import ChangeLogEntry, JournalEntry
from auth_api.models import ObjectPermission, UserProfile
from core.models import Notification, Organization, Tenant
from jobs import runs
from jobs.models import BackgroundRun
from routing.models import StaticRoute

from .tests_prefix_renumber import _Base


class Killed(BaseException):
    pass


class _Runs(_Base):
    def setUp(self):
        super().setUp()
        for ctx in (mock.patch.object(renumber_runs, "LARGE", 2),
                    mock.patch.object(runs, "queue_up", return_value=True),
                    mock.patch.object(runs, "nudge", return_value=True),
                    # The test's rows are not there yet for a second connection.
                    mock.patch.object(runs._Pulse, "SECONDS", 3600)):
            ctx.__enter__()
            self.addCleanup(ctx.__exit__, None, None, None)
        self.top = Prefix.objects.create(tenant=self.tenant, cidr="10.0.0.0/16")
        self.sub = Prefix.objects.create(tenant=self.tenant, cidr="10.0.1.0/24")
        self.ips = [IPAddress.objects.create(
            tenant=self.tenant, prefix=self.sub, ip_address=f"10.0.1.{n}") for n in (5, 6, 7)]

    def ask(self, new="10.9.0.0/16", status=202, **extra):
        r = self.post(self.top, new, dry_run=False, background=True, **extra)
        self.assertEqual(r.status_code, status, r.content)
        return r.json()["run"]["id"] if status == 202 else r.json()

    def cidrs(self):
        return sorted(Prefix.objects.values_list("cidr", flat=True))

    def addresses(self):
        return sorted(map(str, IPAddress.objects.values_list("ip_address", flat=True)))

    OLD = ["10.0.1.5", "10.0.1.6", "10.0.1.7"]

    def unchanged(self):
        self.assertEqual((self.cidrs(), self.addresses()),
                         (["10.0.0.0/16", "10.0.1.0/24"], self.OLD))
        self.assertFalse(JournalEntry.objects.exists())


class RenumberRunTests(_Runs):
    def test_it_all_moves_under_one_request(self):
        run_id = self.ask()
        self.unchanged()
        got = self.client.get(f"/api/background-runs/{run_id}/").json()
        self.assertEqual((got["total"], got["object_id"], got["title"]),
                         (5, str(self.top.pk), "10.0.0.0/16 to 10.9.0.0/16"))
        self.assertEqual(runs.work(run_id), "done")
        self.assertEqual(self.cidrs(), ["10.9.0.0/16", "10.9.1.0/24"])
        self.assertEqual(self.addresses(), ["10.9.1.5", "10.9.1.6", "10.9.1.7"])
        run = BackgroundRun.objects.get(pk=run_id)
        self.assertEqual((run.state, run.done, run.counts), ("done", 5, {"renumbered": 5}))
        entries = ChangeLogEntry.objects.filter(action="update", request_id=run.request_id)
        self.assertEqual(sorted(entries.values_list("object_type", flat=True)),
                         ["api.ipaddress"] * 3 + ["api.prefix"] * 2)
        self.assertEqual(set(entries.values_list("cause", "user")),
                         {("Renumbered 10.0.0.0/16 to 10.9.0.0/16", self.admin.pk)})
        note = Notification.objects.get()
        self.assertEqual((note.title, note.url),
                         ("10.0.0.0/16 to 10.9.0.0/16: renumbered", f"/prefixes/{self.top.pk}"))

    def test_a_small_one_and_a_caller_that_waits_get_the_answer(self):
        r = self.post(self.sub, "10.0.2.0/24", dry_run=False)
        self.assertEqual((r.status_code, r.json()["applied"]), (200, True), r.content)
        with mock.patch.object(renumber_runs, "LARGE", 500):
            r = self.post(self.top, "10.9.0.0/16", dry_run=False, background=True)
        self.assertEqual((r.status_code, r.json()["applied"]), (200, True), r.content)
        self.assertFalse(BackgroundRun.objects.exists())

    def test_too_many_for_a_request(self):
        with mock.patch.object(renumber_runs, "MOST_IN_REQUEST", 3):
            r = self.post(self.top, "10.9.0.0/16", dry_run=False)
            self.assertEqual(r.status_code, 400)
            self.assertIn("5 objects are too many", r.json()["background"][0])
            self.unchanged()
            with mock.patch.object(runs, "queue_up", return_value=False):
                self.ask(status=503)
        # Without a queue what fits is done here all the same.
        with mock.patch.object(runs, "queue_up", return_value=False):
            self.assertTrue(self.ask(status=200)["applied"])

    def test_what_is_in_the_way_is_said_before_it_starts(self):
        for n in range(7):
            Prefix.objects.create(tenant=self.tenant, cidr=f"10.9.{n}.0/24")
        said = self.ask(status=400)["new_prefix"][0]
        self.assertIn(" and 2 more already exist inside 10.9.0.0/16.", said)
        self.assertFalse(BackgroundRun.objects.exists())

    def test_what_came_in_the_way_stops_it(self):
        run_id = self.ask()
        mine = Prefix.objects.create(tenant=self.tenant, cidr="10.9.4.0/24")
        self.assertEqual(runs.work(run_id), "stopped")
        run = BackgroundRun.objects.get(pk=run_id)
        self.assertIn("10.9.4.0/24 already exists", run.detail)
        self.assertEqual((run.done, runs.stopped_at(run)), (0, ""))
        mine.delete()
        self.unchanged()

    def test_what_is_saved_while_it_runs_undoes_it(self):
        run_id = self.ask()
        said = {"10.9.3.3": "10.9.0.0/16", "10.0.1.99": "10.0.0.0/16"}
        for address, space in said.items():
            def meanwhile(plan, address=address, real=rn._meanwhile):
                IPAddress.objects.create(tenant=self.tenant, prefix=self.sub, ip_address=address)
                real(plan)

            with mock.patch.object(rn, "_meanwhile", meanwhile):
                self.assertEqual(runs.work(run_id), "stopped")
            self.assertIn(f"saved in {space} meanwhile",
                          BackgroundRun.objects.get(pk=run_id).detail)
            self.unchanged()
            runs.resume(run_id)

    def test_a_right_taken_away_stops_it(self):
        ed = User.objects.create_user("ed", password="pw")
        UserProfile.objects.create(user=ed, role="custom").tenants.add(self.tenant)
        perm = ObjectPermission.objects.create(
            name="ed", object_types=["prefix", "ipaddress"], actions=["view", "change"])
        perm.users.add(ed)
        perm.tenants.add(self.tenant)
        self.login(ed)
        for types, said in ((["prefix"], "3 objects you can't view"), (["ipaddress"], "")):
            run_id = self.ask()
            perm.object_types = types
            perm.save()
            self.assertEqual(runs.work(run_id), "stopped")
            self.assertIn(said, BackgroundRun.objects.get(pk=run_id).detail)
            self.unchanged()
            perm.object_types = ["prefix", "ipaddress"]
            perm.save()

    def test_a_killed_worker_leaves_the_old_numbers_and_another_does_it(self):
        run_id = self.ask()
        real, seen = IPAddress.save, []

        def save(ip, *args, **kwargs):
            seen.append(ip)
            if len(seen) == 2:
                raise Killed
            return real(ip, *args, **kwargs)

        with mock.patch.object(IPAddress, "save", save), self.assertRaises(Killed):
            runs.work(run_id)
        self.unchanged()
        BackgroundRun.objects.filter(pk=run_id).update(holder=None)
        self.assertEqual(runs.work(run_id), "done")
        self.assertEqual(self.cidrs(), ["10.9.0.0/16", "10.9.1.0/24"])

    def test_killed_after_it_was_saved_is_done(self):
        run_id = self.ask()
        with mock.patch.object(runs, "_end", side_effect=Killed), self.assertRaises(Killed):
            runs.work(run_id)
        self.assertEqual(self.cidrs(), ["10.9.0.0/16", "10.9.1.0/24"])
        BackgroundRun.objects.filter(pk=run_id).update(holder=None)
        self.assertEqual(runs.work(run_id), "done")
        self.assertEqual(JournalEntry.objects.count(), 1)

    def test_cancelling_undoes_it(self):
        run_id = self.ask()
        real = runs._Pulse._note

        def note(pulse, done=None):
            if done == 3:
                pulse._ended = runs._Cancelled()
            real(pulse, done)

        with mock.patch.object(runs._Pulse, "_note", note):
            self.assertEqual(runs.work(run_id), "cancelled")
        self.unchanged()
        run = BackgroundRun.objects.get(pk=run_id)
        self.assertEqual((run.done, runs.can_continue(run)), (0, True))


@override_settings(WSGI_SERVER=True)
class KeepOutTests(_Runs):
    """While a run is going on, over the API."""

    def setUp(self):
        super().setUp()
        self.other = Prefix.objects.create(tenant=self.tenant, cidr="10.0.0.0/8")
        self.elsewhere = Prefix.objects.create(tenant=self.tenant, cidr="10.5.0.0/16")
        BackgroundRun.objects.filter(pk=self.ask()).update(
            state="running", heartbeat_at=timezone.now())

    def each(self):
        ip, sub, top = self.ips[0].pk, self.sub.pk, self.top.pk
        c = self.client
        return {
            "edit an address": lambda: c.patch(
                f"/api/ips/{ip}/", {"description": "x"}, format="json"),
            "take it elsewhere": lambda: c.patch(
                f"/api/ips/{ip}/", {"ip_address": "10.5.0.77",
                                    "prefix_id": str(self.elsewhere.pk)}, format="json"),
            "delete an address": lambda: c.delete(f"/api/ips/{ip}/"),
            "add one": lambda: c.post("/api/ips/", {
                "ip_address": "10.0.1.50", "prefix_id": str(sub)}, format="json"),
            "add one where it goes": lambda: c.post("/api/ips/", {
                "ip_address": "10.9.1.50", "prefix_id": str(self.other.pk)}, format="json"),
            "edit a prefix": lambda: c.patch(
                f"/api/prefixes/{sub}/", {"description": "x"}, format="json"),
            "add a prefix": lambda: c.post(
                "/api/prefixes/", {"cidr": "10.9.8.0/24"}, format="json"),
            "the next free one": lambda: c.post(
                f"/api/prefixes/{top}/allocate/", {"length": 24}, format="json"),
            "delete the prefix": lambda: c.delete(f"/api/prefixes/{top}/"),
            "add a range": lambda: c.post("/api/ip-ranges/", {
                "start_address": "10.0.1.100", "end_address": "10.0.1.110",
                "prefix_id": str(sub)}, format="json"),
            "renumber again": lambda: self.post(self.sub, "10.6.0.0/24", dry_run=False),
        }

    def test_the_same_space_answers_at_once(self):
        for name, ask in self.each().items():
            with self.subTest(name):
                with transaction.atomic():
                    r = ask()
                    transaction.set_rollback(True)
                self.assertEqual((r.status_code, r.json().get("code")), (409, "renumbering"),
                                 r.content[:300])
                self.assertNotIn("10.", r.json()["detail"])
        self.unchanged_but()

    def unchanged_but(self):
        self.assertEqual(self.addresses(), self.OLD)
        self.assertEqual(IPRange.objects.count(), 0)

    def test_other_space_is_free(self):
        vrf = VRF.objects.create(tenant=self.tenant, name="v")
        for body in ({"cidr": "10.5.1.0/24"}, {"cidr": "10.0.1.0/24", "vrf_id": str(vrf.pk)}):
            r = self.client.post("/api/prefixes/", body, format="json")
            self.assertEqual(r.status_code, 201, r.content)
        r = self.client.patch(f"/api/prefixes/{self.other.pk}/", {"description": "x"},
                              format="json")
        self.assertEqual(r.status_code, 200, r.content)

    def test_a_job_waits_for_its_turn(self):
        with override_settings(WSGI_SERVER=False):
            IPAddress.objects.create(
                tenant=self.tenant, prefix=self.elsewhere, ip_address="10.5.0.9")
            self.ips[0].save()

    def test_waiting_done_and_dead_ones_keep_nobody_out(self):
        long_ago = timezone.now() - 2 * runs.STALE
        for now in ({"state": "queued"}, {"state": "done"},
                    {"state": "running", "heartbeat_at": long_ago}):
            BackgroundRun.objects.update(**now)
            r = self.each()["edit an address"]()
            self.assertEqual(r.status_code, 200, r.content)


class LockTests(TransactionTestCase):
    """What a renumber holds: its own rows, nothing else of the tenant."""

    @classmethod
    def tearDownClass(cls):
        super().tearDownClass()
        from auth_api.builtin_groups import ensure_builtin_groups

        ensure_builtin_groups()

    def test_other_rows_and_numbers_stay_free(self):
        org = Organization.objects.create(name="A", slug="a")
        t = Tenant.objects.create(org=org, name="A", slug="a")
        user = User.objects.create_superuser("root", "r@a.c", "pw")
        top = Prefix.objects.create(tenant=t, cidr="10.0.0.0/16")
        other = Prefix.objects.create(tenant=t, cidr="10.5.0.0/16")
        # As an import leaves them: without a number.
        IPAddress.objects.bulk_create(IPAddress(
            tenant=t, prefix=top, ip_address=f"10.0.0.{n}") for n in range(1, 5))
        from api.models import Device

        dev = Device.objects.create(tenant=t, name="r1")
        mine = StaticRoute.objects.create(tenant=t, device=dev, prefix="10.0.3.0/24",
                                          next_hop="198.51.100.1")
        far = StaticRoute.objects.create(tenant=t, device=dev, prefix="192.0.2.0/24",
                                         next_hop="198.51.100.1")
        run = BackgroundRun.objects.create(
            tenant=t, user=user, kind="renumber", total=6, request_id="r",
            params={"object_id": str(top.pk), "old": "10.0.0.0/16", "new": "10.9.0.0/16",
                    "vrf": ""})
        real, tried = rn._meanwhile, {}

        def meanwhile(plan):
            import threading

            def others():
                try:
                    for name, work in {
                        "route": lambda: StaticRoute.objects.select_for_update().get(pk=far.pk),
                        "own route": lambda: StaticRoute.objects.select_for_update().get(
                            pk=mine.pk),
                        "address": lambda: IPAddress.objects.create(
                            tenant=t, prefix=other, ip_address="10.5.0.1"),
                    }.items():
                        try:
                            with transaction.atomic(), connection.cursor() as cur:
                                cur.execute("SET LOCAL lock_timeout = 300")
                                work()
                            tried[name] = True
                        except Exception:  # noqa: BLE001 - the lock was held
                            tried[name] = False
                finally:
                    connection.close()

            thread = threading.Thread(target=others)
            thread.start()
            thread.join()
            real(plan)

        with (mock.patch.object(rn, "_meanwhile", meanwhile),
              mock.patch.object(runs, "nudge", return_value=True),
              mock.patch.object(runs, "queue_up", return_value=True)):
            self.assertEqual(runs.work(run.pk), "done",
                             BackgroundRun.objects.get(pk=run.pk).detail)
        self.assertEqual(tried, {"route": True, "own route": False, "address": True})
        numbers = list(IPAddress.objects.values_list("numid", flat=True))
        self.assertEqual((len(set(numbers)), None in numbers), (5, False))
