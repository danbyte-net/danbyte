"""Long bulk edits and deletes as background runs: the same endpoint, a few
hundred ids at a time, as the person who asked (#578)."""
import uuid
from unittest import mock

from api import bulk_runs
from api.models import IPAddress, Prefix, Provider, Site
from api.test_utils import status_for
from api.tests_import_runs import Killed, RunCase
from audit.models import ChangeLogEntry
from core.models import Notification
from jobs import runs
from jobs.models import BackgroundRun


class BulkRunTests(RunCase):
    def setUp(self):
        super().setUp()
        for name, n in (("DIRECT_IDS", 3), ("IDS_PER_BATCH", 4), ("_MOST", 4),
                        ("BATCH_SECONDS", 60)):
            ctx = mock.patch.object(bulk_runs, name, n)
            ctx.__enter__()
            self.addCleanup(ctx.__exit__, None, None, None)
        self.st = status_for(self.t1)
        self.prefix = Prefix.objects.create(tenant=self.t1, cidr="10.0.0.0/24", status=self.st)

    def ips(self, n, first=1, tenant=None):
        prefix = self.prefix if tenant is None else Prefix.objects.create(
            tenant=tenant, cidr="10.0.0.0/24", status=status_for(tenant))
        return [IPAddress.objects.create(
            tenant=tenant or self.t1, prefix=prefix, ip_address=f"10.0.0.{first + i}",
            status=prefix.status) for i in range(n)]

    def ask(self, path, ids, status=202, **body):
        resp = self.client.post(path, {"ids": [str(i) for i in ids], "background": True, **body},
                                format="json")
        self.assertEqual(resp.status_code, status, resp.content[:300])
        return resp.json()

    def test_delete(self):
        ips = self.ips(10)
        theirs = self.ips(1, tenant=self.t2)
        keep = self.ips(1, first=50)
        run = self.ask("/api/ips/bulk-delete/", [i.pk for i in (*ips, *theirs)])["run"]
        self.assertEqual((run["kind"], run["title"], run["total"]),
                         ("delete", "IP addresses", 11))
        self.assertEqual(runs.work(run["id"]), "done")
        self.assertEqual(self.get(run["id"])["counts"]["deleted"], 10)
        self.assertEqual(set(IPAddress.objects.values_list("pk", flat=True)),
                         {theirs[0].pk, keep[0].pk})
        logged = ChangeLogEntry.objects.filter(action="delete", object_type="api.ipaddress")
        self.assertEqual({(e.user, e.via) for e in logged}, {(self.root, "ui")})
        self.assertEqual(Notification.objects.get().title, "IP addresses: 10 deleted")

    def test_edit_goes_on_after_a_dead_worker(self):
        ips = self.ips(10)
        run = self.ask("/api/ips/bulk-update/", [i.pk for i in ips],
                       fields={"description": "x"})["run"]
        real, calls = bulk_runs._call, []

        def dies(*a):
            calls.append(a)
            if len(calls) == 2:
                raise Killed
            return real(*a)

        with mock.patch.object(bulk_runs, "_call", dies), self.assertRaises(Killed):
            runs.work(run["id"])
        self.assertEqual(IPAddress.objects.filter(description="x").count(), 4)
        self.silence(run["id"])
        self.assertEqual(runs.work(run["id"]), "done")
        self.assertEqual(self.get(run["id"])["counts"]["updated"], 10)
        self.assertEqual(IPAddress.objects.filter(description="x").count(), 10)

    def test_what_is_in_use_is_kept_and_listed(self):
        rows = [Provider.objects.create(tenant=self.t1, name=f"r{i}", slug=f"r{i}")
                for i in range(6)]
        run = self.ask("/api/providers/bulk-delete/", [r.pk for r in rows])["run"]
        with mock.patch("api.bulk_delete.SafeBulkDeleteMixin.bulk_blockers",
                        lambda view, rows: {r.pk: "In use." for r in rows if r.name == "r4"}):
            runs.work(run["id"])
        run = self.get(run["id"])
        self.assertEqual(run["counts"], {"deleted": 5, "skipped": 1})
        self.assertEqual(run["issues"], [{"row": 5, "name": "r4", "error": "In use.",
                                          "id": str(rows[4].pk)}])
        text = b"".join(self.client.get(
            f"/api/background-runs/{run['id']}/failed-rows/").streaming_content).decode()
        self.assertIn("r4,In use.", text)

    def test_a_refused_edit_stops_with_the_reason(self):
        run = self.ask("/api/ips/bulk-update/", [i.pk for i in self.ips(5)],
                       fields={"status_id": str(uuid.uuid4())})["run"]
        self.assertEqual(runs.work(run["id"]), "stopped")
        run = self.get(run["id"])
        self.assertEqual((run["state"], run["done"]), ("failed", 0))
        self.assertTrue(run["detail"])

    def test_rights_hold_for_every_batch(self):
        perm = self._grant(self.user, ["prefix"], ["view", "change"], [self.site2])
        ams = Site.objects.get(tenant=self.t1, name="AMS")
        rows = [Prefix.objects.create(tenant=self.t1, cidr=f"10.1.{i}.0/24", status=self.st,
                                      site=self.site2 if i == 5 else ams) for i in range(6)]
        ids = [p.pk for p in rows]
        self.as_(self.user)
        self.assertEqual(self.client.post(
            "/api/prefixes/bulk-delete/", {"ids": [str(i) for i in ids], "background": True},
            format="json").status_code, 403)
        run = self.ask("/api/prefixes/bulk-update/", ids, fields={"description": "x"})["run"]
        self.assertEqual(runs.work(run["id"]), "done")
        self.assertEqual(list(Prefix.objects.filter(description="x")), [rows[5]])
        run = self.ask("/api/prefixes/bulk-update/", ids, fields={"description": "y"})["run"]
        perm.delete()
        self.assertEqual(runs.work(run["id"]), "stopped")
        self.assertFalse(Prefix.objects.filter(description="y").exists())

    def test_batches_fit_the_time_they_take(self):
        with mock.patch.object(bulk_runs, "_MOST", 500), \
                mock.patch.object(bulk_runs, "BATCH_SECONDS", 1):
            ids = bulk_runs._Ids([])
            for n, seconds, size in ((4, 0.01, 16), (16, 0.1, 64), (64, 8, 8), (8, 90, 5)):
                ids.took(n, seconds)
                self.assertEqual(ids.size, size)

    def test_short_lists_dry_runs_and_plain_calls_answer_directly(self):
        ips = [i.pk for i in self.ips(5)]
        self.assertEqual(self.ask("/api/ips/bulk-delete/", ips[:2], status=200), {"deleted": 2})
        body = {"ids": [str(i) for i in ips[2:]]}
        self.assertEqual(self.client.post(
            "/api/ips/bulk-delete/", body, format="json").json(), {"deleted": 3})
        self.assertFalse(BackgroundRun.objects.exists())

    def test_the_ip_endpoints_still_take_more_than_a_thousand_ids(self):
        ids = [str(uuid.uuid4()) for _ in range(1500)]
        resp = self.client.post("/api/ips/bulk-delete/", {"ids": ids}, format="json")
        self.assertEqual((resp.status_code, resp.json()), (200, {"deleted": 0}))

    def test_without_a_queue_it_says_so(self):
        with mock.patch.object(runs, "queue_up", return_value=False):
            self.ask("/api/ips/bulk-delete/", [i.pk for i in self.ips(5)], status=503)
        self.assertEqual(IPAddress.objects.count(), 5)

    def test_not_where_another_server_is_asked_first(self):
        body = self.ask("/api/dhcp-reservations/bulk-delete/",
                        [uuid.uuid4() for _ in range(5)], status=400)
        self.assertIn("background", body)
