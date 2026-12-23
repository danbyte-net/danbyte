"""Accepting findings: every kind in one call, software linked to the service
of its port, and taking back what an accept made."""
from __future__ import annotations

from unittest import mock

from django.contrib.auth.models import User
from django.test import override_settings
from django.utils import timezone

from api.models import Application, InstalledSoftware, Platform, Service
from auth_api.models import ObjectPermission
from jobs import runs
from jobs.models import BackgroundRun
from monitoring.models import SharedCredential
from vulnerabilities.models import ProductMapping, VulnerabilitySettings

from . import findings_runs
from .models import AcceptedFinding, FindingDecision, HostOsFact, ObservedService
from .tests_discovery import ApiBase

ACCEPT = "/api/discovery/findings/accept/"
BACK = "/api/discovery/findings/take-back/"
LIST = "/api/discovery/findings/"
CPE = "cpe:2.3:a:openbsd:openssh:{}:*:*:*:*:*:*:*"


@override_settings(DISCOVERY_ENABLED=True)
class AcceptBase(ApiBase):
    def setUp(self):
        super().setUp()
        self.a = self.host("a", "10.0.0.1", site=self.site, cred=None, key=False)
        self.b = self.host("b", "10.0.0.2", site=self.branch, cred=None, key=False)
        self.ssh = self.port(self.a, 22, "ssh", "OpenSSH", "9.6p1", cpe=CPE.format("9.6p1"))
        self.login(self.su)

    def port(self, host, port, service="", product="", version="", confidence="high", **kw):
        now = timezone.now()
        return ObservedService.objects.create(
            tenant=self.tenant, ip_address=host.primary_ip, device=host,
            address=host.primary_ip.ip_address, port=port, service_name=service,
            product=product, version=version, source="danbyte", confidence=confidence,
            first_seen=now, last_seen=now, **kw)

    def post(self, url, ids, **kw):
        r = self.client.post(url, {"ids": ids, **kw}, format="json")
        self.assertIn(r.status_code, (200, 202), r.data)
        return r.data

    def found(self, **params):
        q = "&".join(f"{k}={v}" for k, v in params.items())
        return {f["id"]: f for f in self.client.get(f"{LIST}?{q}").data["results"]}


class MixedTests(AcceptBase):
    def test_every_kind_in_one_call_in_the_right_order(self):
        VulnerabilitySettings.objects.update_or_create(pk=1, defaults={"enabled": True})
        self.port(self.b, 80, "http", "nginx", "1.28", cpe="cpe:2.3:a:f5:nginx:1.28:*:*")
        Application.objects.create(tenant=self.tenant, name="nginx", slug="nginx")
        ids = list(self.found())
        self.assertEqual({i.split(":")[0] for i in ids}, {"service", "software", "cpe"})
        # Handed over the wrong way round on purpose.
        out = self.post(ACCEPT, sorted(ids, reverse=True))
        self.assertEqual((out["refused"], out["already"]), ([], []))
        self.assertEqual(len(out["created"]), len(ids))
        for host, name in ((self.a, "ssh"), (self.b, "http")):
            inst = InstalledSoftware.objects.get(device=host)
            self.assertEqual((inst.service.name, inst.description, inst.service.description),
                             (name, "", ""))
        self.assertTrue(ProductMapping.objects.filter(application__name="nginx").exists())

    def test_a_refused_one_holds_up_nothing_and_says_why(self):
        self.member("svc", {"ipaddress": ["view"], "device": ["view"], "service": ["add", "view"]})
        rows = self.found()
        self.assertEqual({k.split(":")[0]: r["can_accept"] for k, r in rows.items()},
                         {"service": True, "software": False})
        self.assertEqual([i.split(":")[0] for i in self.found(acceptable="true")], ["service"])
        out = self.post(ACCEPT, list(rows))
        self.assertEqual([c["kind"] for c in out["created"]], ["service"])
        self.assertEqual(out["refused"], [{
            "id": f"software:{self.ssh.pk}", "title": "Add installed software OpenSSH 9.6p1",
            "reason": "You need permission to add installed software."}])
        self.assertIn(f"software:{self.ssh.pk}", self.found())

    def test_can_accept_follows_the_site(self):
        self.port(self.b, 22, "ssh")
        self.member("hq", {"ipaddress": ["view"]})
        perm = ObjectPermission.objects.create(name="hq-add", object_types=["service"],
                                               actions=["add"])
        perm.users.add(User.objects.get(username="hq"))
        perm.tenants.add(self.tenant)
        perm.sites.add(self.site)
        self.assertEqual({r["host"]["name"]: r["can_accept"]
                          for r in self.found(kind="service").values()}, {"a": True, "b": False})

    def test_many_become_a_background_run(self):
        ids = [f"service:{self.ssh.pk}", f"software:{self.ssh.pk}", "service:nonsense"]
        with mock.patch.object(findings_runs, "DIRECT_IDS", 2), \
                mock.patch("jobs.runs.queue_up", return_value=True), \
                mock.patch("jobs.runs.nudge", return_value=True):
            r = self.client.post(ACCEPT, {"ids": ids, "background": True}, format="json")
        self.assertEqual(r.status_code, 202, r.data)
        run = BackgroundRun.objects.get(pk=r.data["run"]["id"])
        with self.captureOnCommitCallbacks(execute=False):
            self.assertEqual(runs.work(str(run.pk)), "done")
        run.refresh_from_db()
        self.assertEqual(run.counts, {"accepted": 2, "failed": 1})
        self.assertEqual(run.issues.get().message, "Not found.")
        self.assertEqual(InstalledSoftware.objects.get(device=self.a).service.name, "ssh")


class LinkTests(AcceptBase):
    def install(self, **kw):
        app, _ = Application.objects.get_or_create(tenant=self.tenant, name="OpenSSH",
                                                   slug="openssh")
        return InstalledSoftware.objects.create(tenant=self.tenant, application=app,
                                                device=self.a, version="9.6p1", **kw)

    def service(self, name="ssh", **kw):
        return Service.objects.create(tenant=self.tenant, name=name, protocol="tcp", ports=[22],
                                      device=self.a, **kw)

    def test_accepting_one_links_to_the_other_made_by_hand(self):
        svc = self.service()
        self.post(ACCEPT, [f"software:{self.ssh.pk}"])
        inst = InstalledSoftware.objects.get(device=self.a)
        self.assertEqual(inst.service_id, svc.pk)
        inst.delete()
        svc.delete()
        inst = self.install()
        self.post(ACCEPT, [f"service:{self.ssh.pk}"])
        inst.refresh_from_db()
        self.assertEqual(inst.service.device_id, self.a.pk)

    def test_both_there_is_a_finding(self):
        inst, svc = self.install(), self.service()
        fid = f"join:{self.ssh.pk}"
        self.assertEqual(self.found()[fid]["title"], "Link OpenSSH 9.6p1 to ssh (tcp/22)")
        out = self.post(ACCEPT, [fid])
        inst.refresh_from_db()
        self.assertEqual(inst.service_id, svc.pk)
        # And back: the link goes, both stay.
        self.assertEqual(len(self.post(BACK, [out["created"][0]["accepted"]])["done"]), 1)
        inst.refresh_from_db()
        self.assertIsNone(inst.service_id)
        self.assertNotIn(fid, self.found())
        self.assertTrue(self.found(ignored="true")[fid]["ignored"])

    def test_only_when_it_is_clear(self):
        self.install()
        self.service()
        two = self.service("ssh again")
        self.assertNotIn(f"join:{self.ssh.pk}", self.found())
        two.delete()
        # The same program on a second port: which one is the install's?
        other = self.port(self.a, 2222, "ssh", "OpenSSH", "9.6p1")
        self.assertNotIn(f"join:{self.ssh.pk}", self.found())
        other.delete()
        self.assertIn(f"join:{self.ssh.pk}", self.found())
        # Never over a link somebody made.
        web = Service.objects.create(tenant=self.tenant, name="web", ports=[80], device=self.a)
        InstalledSoftware.objects.update(service=web)
        self.assertNotIn(f"join:{self.ssh.pk}", self.found())
        self.post(ACCEPT, [f"join:{self.ssh.pk}"])
        self.assertEqual(InstalledSoftware.objects.get().service_id, web.pk)

    def test_the_two_show_each_other(self):
        self.post(ACCEPT, list(self.found()))
        [svc] = self.client.get(f"/api/services/?device={self.a.pk}").data["results"]
        [inst] = self.client.get(f"/api/installed-software/?device={self.a.pk}").data["results"]
        self.assertEqual([(s["name"], s["version"]) for s in svc["software"]],
                         [("OpenSSH", "9.6p1")])
        self.assertEqual((inst["service"]["id"], inst["service"]["ports"]), (svc["id"], [22]))
        self.member("nosoft", {"service": ["view"], "device": ["view"]})
        [svc] = self.client.get(f"/api/services/?device={self.a.pk}").data["results"]
        self.assertEqual(svc["software"], [])

    def test_seen(self):
        self.post(ACCEPT, [f"service:{self.ssh.pk}"])
        Service.objects.create(tenant=self.tenant, name="web", ports=[80], device=self.a)
        rows = {s["name"]: s["seen"] for s in self.client.get(
            f"/api/services/?device={self.a.pk}").data["results"]}
        self.assertEqual((rows["ssh"]["source"], rows["ssh"]["closed"]), ("discovery", False))
        self.assertEqual(rows["web"], {"source": "manual", "last_seen": None, "closed": False})
        ObservedService.objects.update(gone_at=timezone.now())
        s = self.client.get(f"/api/services/{Service.objects.get(name='ssh').pk}/").data
        self.assertTrue(s["seen"]["closed"])


class HostPageTests(AcceptBase):
    def test_a_host_shows_its_own_and_only_to_who_may_accept(self):
        self.port(self.b, 80, "http")
        rows = self.found(device=self.a.pk, acceptable="true")
        self.assertEqual({f["place"] for f in rows.values()}, {"services", "software"})
        self.assertEqual({f["host"]["name"] for f in rows.values()}, {"a"})
        self.member("look", {"ipaddress": ["view"], "installedsoftware": ["view"]})
        self.assertEqual(len(self.found(device=self.a.pk)), 2)
        self.assertEqual(self.found(device=self.a.pk, acceptable="true"), {})

    def test_two_ports_say_choose(self):
        self.port(self.a, 2222, "ssh", "OpenSSH", "9.6p1")
        rows = self.found(kind="software")
        self.assertEqual({f["proposal"]["on_ports"] for f in rows.values()}, {2})
        self.post(ACCEPT, list(self.found()))
        [inst] = self.client.get(f"/api/installed-software/?device={self.a.pk}").data["results"]
        self.assertEqual((inst["service"], inst["on_ports"]), (None, 2))
        # Chosen: nothing left to say.
        InstalledSoftware.objects.update(service=Service.objects.filter(ports=[22]).first())
        [inst] = self.client.get(f"/api/installed-software/?device={self.a.pk}").data["results"]
        self.assertEqual(inst["on_ports"], 0)

    def test_a_platform_that_brings_a_login_says_so(self):
        debian = Platform.objects.create(tenant=self.tenant, name="Debian 13", slug="debian-13")
        HostOsFact.objects.create(tenant=self.tenant, device=self.a, os_id="debian",
                                  version_id="13", pretty_name="Debian 13",
                                  collected_at=timezone.now())
        [row] = self.found(kind="platform").values()
        self.assertNotIn("logins", row)
        login = SharedCredential.objects.create(tenant=self.tenant, name="Debian root",
                                                kind="ssh_password", username="root")
        login.platforms.add(debian)
        [row] = self.found(kind="platform").values()
        self.assertEqual((row["logins"], row["place"]), (["Debian root"], "platform"))
        self.member("chg", {"device": ["view", "change"], "installedsoftware": ["view"]})
        [row] = self.found(kind="platform").values()
        self.assertEqual(row["logins"], [""])


class TakeBackTests(AcceptBase):
    def test_back_removes_what_was_made(self):
        out = self.post(ACCEPT, list(self.found()))
        ids = [c["accepted"] for c in out["created"]]
        back = self.post(BACK, ids, ignore=False)
        self.assertEqual(back["refused"], [])
        self.assertCountEqual(back["done"], ids)
        self.assertEqual((Service.objects.count(), InstalledSoftware.objects.count(),
                          Application.objects.count()), (0, 0, 0))
        # Waiting again, as before the click.
        self.assertEqual(len(self.found()), 2)
        self.assertFalse(FindingDecision.objects.exists())
        self.assertEqual(self.post(BACK, ids)["refused"][0]["reason"], "Not found.")

    def test_changed_since_is_left_alone(self):
        out = self.post(ACCEPT, [f"service:{self.ssh.pk}"])
        svc = Service.objects.get()
        svc.description = "The jump host"
        svc.save()
        back = self.post(BACK, [out["created"][0]["accepted"]])
        self.assertIn("was changed since", back["refused"][0]["reason"])
        self.assertTrue(Service.objects.exists())

    def test_an_application_something_else_uses_stays(self):
        out = self.post(ACCEPT, [f"software:{self.ssh.pk}"])
        InstalledSoftware.objects.create(tenant=self.tenant, device=self.b,
                                         application=Application.objects.get())
        self.post(BACK, [out["created"][0]["accepted"]])
        self.assertTrue(Application.objects.exists())
        self.assertEqual(InstalledSoftware.objects.get().device_id, self.b.pk)

    def test_needs_the_right_to_delete_and_the_tenant(self):
        out = self.post(ACCEPT, [f"service:{self.ssh.pk}"])
        self.member("adder", {"ipaddress": ["view"], "device": ["view"],
                              "service": ["add", "view"]})
        back = self.post(BACK, [out["created"][0]["accepted"]])
        self.assertIn("permission to delete", back["refused"][0]["reason"])
        self.login(self.su, self.other)
        self.assertEqual(self.post(BACK, [out["created"][0]["accepted"]])["refused"][0]["reason"],
                         "Not found.")
        self.assertIsNone(AcceptedFinding.objects.get().undone_at)
