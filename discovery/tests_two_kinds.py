"""One profile for open ports and installed software: two runs, each with its
own result, and signing in is authorised anew (#451)."""
from importlib import import_module
from unittest import mock

from django.apps import apps
from django.test import override_settings

from . import runner
from .models import InventoryHostResult, InventoryProfile, InventoryRun
from .tests_discovery import ApiBase

BOTH = ["service_scan", "inventory"]
URL = "/api/discovery/profiles/"


@override_settings(DISCOVERY_ENABLED=True)
class TwoKindsTests(ApiBase):
    def setUp(self):
        super().setUp()
        self.a = self.host("a", "10.0.0.1", site=self.site)
        self.login(self.su)
        self.quiet = mock.patch.object(runner, "enqueue")
        self.enqueue = self.quiet.start()
        self.addCleanup(self.quiet.stop)

    def both(self, **kw):
        p = self.profile(name=kw.pop("name", "both"), kind="service_scan",
                         also_kind="inventory", **kw)
        p.devices.set([self.a])
        return p

    def send(self, method, url, body, code=200):
        r = getattr(self.client, method)(url, body, format="json")
        self.assertEqual(r.status_code, code, r.content)
        return r.json()

    # ── the API ──────────────────────────────────────────────────────────────

    def test_kind_goes_on_and_kinds_is_new(self):
        old = self.send("post", URL, {"name": "old", "kind": "inventory"}, 201)
        self.assertEqual((old["kind"], old["kinds"]), ("inventory", ["inventory"]))
        self.assertEqual(self.send("post", URL, {"name": "none"}, 201)["kinds"], ["inventory"])
        new = self.send("post", URL, {"name": "new", "kinds": BOTH[::-1]}, 201)
        self.assertEqual((new["kind"], new["kinds"]), ("service_scan", BOTH))
        # A worker of before 0.22 does the first, which signs in nowhere.
        self.assertEqual(InventoryProfile.objects.get(pk=new["id"]).also_kind, "inventory")
        for kind in BOTH:
            rows = self.client.get(f"{URL}?kind={kind}").json()["results"]
            self.assertIn("new", [r["name"] for r in rows])
        self.send("post", URL, {"name": "x", "kinds": []}, 400)
        self.send("post", URL, {"name": "x", "kinds": ["ping"]}, 400)
        self.send("post", URL, {"name": "x", "kind": "inventory", "kinds": BOTH[:1]}, 400)
        one = f"{URL}{old['id']}/"
        self.assertEqual(self.send("patch", one, {"kind": "inventory"})["kinds"], ["inventory"])
        self.send("patch", one, {"kind": "service_scan"}, 400)
        self.assertEqual(self.send("patch", one, {"kinds": ["service_scan"]})["kind"],
                         "service_scan")

    def test_existing_profiles_keep_their_one_kind(self):
        p = self.profile(name="as before", kind="service_scan")
        self.assertEqual(p.kinds, ["service_scan"])
        ops = import_module("discovery.migrations.0022_profile_two_kinds").Migration.operations
        self.assertEqual([o.name for o in ops if type(o).__name__ == "AddField"], ["also_kind"])
        self.assertEqual(apps.get_model("discovery.InventoryProfile")._meta.get_field(
            "also_kind").db_default, "")

    def test_one_more_kind_is_authorised_anew_and_one_less_is_not(self):
        p = self.profile(name="s", kind="service_scan", ports=[22])
        url = f"{URL}{p.pk}/"
        self.assertTrue(self.send("patch", url, {"kinds": ["service_scan"]})["authorised"])
        r = self.send("patch", url, {"kinds": BOTH})
        self.assertFalse(r["authorised"])
        r = self.send("patch", url, {"authorisation": "Change 43"})
        self.assertTrue(r["authorised"])
        # Other ports still ask, also while it does both.
        self.assertFalse(self.send("patch", url, {"ports": [22, 80]})["authorised"])
        self.assertTrue(self.send("patch", url, {"authorisation": "Change 44"})["authorised"])
        r = self.send("patch", url, {"kinds": ["inventory"]})
        self.assertEqual((r["authorised"], r["kind"]), (True, "inventory"))

    def test_starting_to_sign_in_needs_scan(self):
        p = self.profile(name="s", kind="service_scan")
        self.member("ed", {"inventoryprofile": ["view", "change"], "device": ["view"]})
        r = self.client.patch(f"{URL}{p.pk}/", {"kinds": BOTH, "authorisation": "Me"},
                              format="json")
        self.assertEqual(r.status_code, 403)
        p.refresh_from_db()
        self.assertEqual(p.kinds, ["service_scan"])

    def test_a_pinned_login_asks_again_when_it_starts_to_be_used(self):
        from monitoring.models import SharedCredential

        cred = SharedCredential.objects.create(
            tenant=self.tenant, name="all", kind="ssh_password", username="inv",
            secret_managed=False, secret_provider="local", secret_path="x/all")
        p = self.profile(name="s", kind="service_scan", shared_credential=cred)
        with mock.patch("discovery.api.decides") as asked:
            self.send("patch", f"{URL}{p.pk}/", {"kinds": BOTH})
        asked.assert_called_once()

    # ── running ──────────────────────────────────────────────────────────────

    def test_run_now_starts_both_ports_first(self):
        p = self.both()
        with self.captureOnCommitCallbacks(execute=True):
            body = self.send("post", f"{URL}{p.pk}/run/", {"accept_new_host_keys": True}, 202)
        self.assertEqual([r["kind"] for r in body["runs"]], BOTH)
        self.assertEqual(body["id"], body["runs"][0]["id"])
        self.assertEqual([c.args[0].kind for c in self.enqueue.call_args_list], BOTH)
        flags = dict(InventoryRun.objects.values_list("kind", "accept_new_host_keys"))
        self.assertEqual(flags, {"service_scan": False, "inventory": True})
        self.send("post", f"{URL}{p.pk}/run/", {}, 409)
        # What is over can start again beside what goes on.
        InventoryRun.objects.filter(kind="service_scan").update(status="ok")
        body = self.send("post", f"{URL}{p.pk}/run/", {}, 202)
        self.assertEqual([r["kind"] for r in body["runs"]], ["service_scan"])

    def test_each_has_its_own_result(self):
        p = self.both()
        ports, software = runner.start_all(p, user=self.su)
        InventoryRun.objects.filter(pk=ports.pk).update(status="ok")
        InventoryRun.objects.filter(pk=software.pk).update(status="failed")
        body = self.client.get(f"{URL}{p.pk}/").json()
        self.assertEqual([(r["kind"], r["status"]) for r in body["last_runs"]],
                         [("service_scan", "ok"), ("inventory", "failed")])

    def test_the_schedule_starts_both_once(self):
        p = self.both(interval_hours=24)
        self.assertEqual(runner.dispatch()["queued"], 2)
        self.assertEqual(runner.dispatch()["queued"], 0)
        self.assertEqual(InventoryRun.objects.filter(profile=p, trigger="schedule").count(), 2)

    def test_a_kind_taken_away_does_not_run(self):
        p = self.both()
        _ports, software = runner.start_all(p, user=self.su)
        p.kinds = ["service_scan"]
        p.save()
        runner.execute(str(software.pk))
        software.refresh_from_db()
        self.assertEqual((software.status, software.errors),
                         ("skipped", ["The profile no longer does this."]))
        self.assertFalse(InventoryHostResult.objects.filter(run=software).exists())

    def test_without_the_right_to_logins_it_does_not_run(self):
        p = self.both()
        self.member("scan", {"inventoryprofile": ["view", "scan"], "device": ["view"]})
        said = self.send("post", f"{URL}{p.pk}/run/", {}, 403)["detail"]
        self.assertIn("needs view on Device credentials", said)
        self.assertIn("a profile with only Open ports", said)
        r = self.send("post", f"{URL}bulk-run/", {"ids": [str(p.pk)]})
        self.assertEqual((r["started"], len(r["refused"])), ([], 1))

    def test_hosts_of_each_kind(self):
        p = self.both()
        url = f"{URL}{p.pk}/hosts/"
        self.assertEqual(self.client.get(url).json(),
                         self.client.get(url, {"kind": "service_scan"}).json())
        row = self.client.get(url, {"kind": "inventory"}).json()["results"][0]
        self.assertEqual((row["kind"], row["credential"]["name"]), ("device", "login"))
        self.send("get", url, {"kind": "follow"}, 400)

    def test_settings_say_whether_there_is_a_login(self):
        self.assertTrue(self.client.get("/api/discovery/settings/").json()["logins"])
        self.login(self.su, self.other)
        self.assertFalse(self.client.get("/api/discovery/settings/").json()["logins"])
