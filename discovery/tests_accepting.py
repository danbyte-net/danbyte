"""Accepting findings: every kind in one call, software linked to the service
of its port, and taking back what an accept made."""
from __future__ import annotations

from unittest import mock

from django.contrib.auth.models import User
from django.test import override_settings
from django.utils import timezone

from api.models import (
    Application,
    Cluster,
    ClusterType,
    Device,
    InstalledSoftware,
    IPAddress,
    Platform,
    Service,
)
from auth_api.models import ObjectPermission
from core.models import Tenant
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
        self.assertIn(f"join:{self.ssh.pk}", self.found())

    def test_a_program_on_two_ports_has_both(self):
        """nginx on 80 and 443."""
        http = self.port(self.a, 80, "http", "nginx", "1.28")
        https = self.port(self.a, 443, "https", "nginx", "1.28")
        self.post(ACCEPT, [f"{k}:{o.pk}" for o in (http, https) for k in ("service", "software")])
        inst = InstalledSoftware.objects.get(application__name="nginx")
        self.assertEqual(sorted(s.name for s in inst.services.all()), ["http", "https"])
        # The missing one is offered beside the one that is there.
        web = inst.services.get(name="https")
        inst.services.remove(web)
        found = {i: r for i, r in self.found(kind="join").items()}
        self.assertEqual(list(found), [f"join:{https.pk}"])
        out = self.post(ACCEPT, list(found))
        self.assertEqual(inst.services.count(), 2)
        # Taking it back takes that link only.
        self.post(BACK, [out["created"][0]["accepted"]])
        self.assertEqual([s.name for s in inst.services.all()], ["http"])

    def test_the_links_somebody_made_stay(self):
        inst, svc = self.install(), self.service()
        web = Service.objects.create(tenant=self.tenant, name="web", ports=[80], device=self.a)
        inst.services.add(web)
        self.post(ACCEPT, [f"join:{self.ssh.pk}"])
        self.assertEqual(set(inst.services.all()), {web, svc})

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


class AddressTests(AcceptBase):
    """Open ports on an address no device or VM has."""

    def setUp(self):
        super().setUp()
        self.ip = self.a.primary_ip
        self.loose = IPAddress.objects.create(
            tenant=self.tenant, ip_address="10.0.0.77", prefix=self.ip.prefix, site=self.site,
            dns_name="files.example.net")
        now = timezone.now()
        for port, name in ((22, "ssh"), (445, "microsoft-ds"), (9999, "")):
            ObservedService.objects.create(
                tenant=self.tenant, ip_address=self.loose, address="10.0.0.77", port=port,
                service_name=name, product="OpenSSH" if port == 22 else "", version="10",
                source="danbyte", confidence="high", first_seen=now, last_seen=now)

    def url(self, kind="device"):
        return f"/api/discovery/addresses/{self.loose.pk}/{kind}/"

    def test_services_are_proposed_and_accepted_on_the_address(self):
        r = self.client.get(f"{LIST}?ip_address={self.loose.pk}").data
        rows = {f["id"]: f for f in r["results"]}
        self.assertEqual({f["kind"] for f in rows.values()}, {"service"})
        self.assertEqual({f["host"]["kind"] for f in rows.values()}, {"ip_address"})
        self.assertEqual(r["without_host"], {"ports": 3, "addresses": 1})
        self.assertEqual(len(self.post(ACCEPT, list(rows))["created"]), 2)
        svc = Service.objects.get(name="ssh")
        self.assertEqual((svc.device, svc.virtual_machine, svc.ip_address),
                         (None, None, self.loose))
        self.assertEqual(self.found(ip_address=self.loose.pk), {})
        # The same port elsewhere is still open.
        self.assertIn(f"service:{self.ssh.pk}", self.found())
        self.assertEqual(self.client.get(f"/api/ips/{self.loose.pk}/").data["service_count"], 2)
        r = self.client.get(f"/api/services/?ip_address={self.loose.pk}")
        self.assertEqual(r.data["count"], 2)

    def test_the_site_of_the_address_counts(self):
        self.member("ed", {"ipaddress": ["view"], "service": ["view", "add"]},
                    sites=[self.branch])
        self.assertEqual(self.found(ip_address=self.loose.pk, acceptable="true"), {})
        oid = ObservedService.objects.get(address="10.0.0.77", port=22).pk
        self.assertEqual(self.post(ACCEPT, [f"service:{oid}"])["created"], [])
        self.assertFalse(Service.objects.exists())

    def test_the_form_starts_from_what_the_scan_knows(self):
        r = self.client.get(self.url())
        self.assertEqual((r.data["name"], r.data["name_from"], r.data["site_id"]),
                         ("files", "dns", str(self.site.pk)))
        IPAddress.objects.filter(pk=self.loose.pk).update(dns_name="")
        ObservedService.objects.filter(address="10.0.0.77", port=445).update(
            tls={"subject_cn": "nas.example.net"})
        self.assertEqual(self.client.get(self.url()).data["name_from"], "certificate")

    def test_add_as_device_brings_the_services(self):
        made = self.post(ACCEPT, list(self.found(ip_address=self.loose.pk)))["created"]
        svc = Service.objects.get(name="ssh")
        r = self.client.post(self.url(), {
            "name": "files", "site_id": str(self.site.pk)}, format="json")
        self.assertEqual(r.status_code, 201, r.data)
        dev = Device.objects.get(name="files")
        self.assertEqual(dev.primary_ip, self.loose)
        svc.refresh_from_db()
        self.assertEqual((svc.device, svc.ip_address), (dev, self.loose))
        # Now that there is a device, its software can be added too.
        self.assertEqual({f["kind"] for f in self.found(device=dev.pk).values()}, {"software"})
        # The move is no change by a person: it can still be taken back.
        r = self.post(BACK, [c["accepted"] for c in made])
        self.assertEqual(r["refused"], [])
        # Only once.
        self.assertEqual(self.client.get(self.url()).status_code, 400)
        self.assertEqual(self.client.post(self.url(), {"name": "x"}, format="json").status_code,
                         400)

    def test_add_as_vm(self):
        self.post(ACCEPT, list(self.found(ip_address=self.loose.pk)))
        kind = ClusterType.objects.create(tenant=self.tenant, name="k", slug="k")
        cluster = Cluster.objects.create(tenant=self.tenant, name="c", type=kind)
        r = self.client.post(self.url("virtual-machine"), {
            "name": "files", "cluster_id": str(cluster.pk), "primary_ip_id": str(self.loose.pk)},
            format="json")
        self.assertEqual(r.status_code, 201, r.data)
        self.assertEqual(Service.objects.get(name="ssh").virtual_machine.name, "files")
        self.assertEqual(self.client.get(f"/api/virtual-machines/{r.data['id']}/")
                         .data["primary_ip"]["id"], str(self.loose.pk))

    def test_adding_needs_both_rights_and_leaves_nothing(self):
        self.member("dev", {"ipaddress": ["view"], "device": ["view", "add"]})
        body = {"name": "files"}
        self.assertEqual(self.client.post(self.url(), body, format="json").status_code, 403)
        self.member("adr", {"ipaddress": ["view", "change"], "device": ["view"]})
        self.assertEqual(self.client.post(self.url(), body, format="json").status_code, 403)
        self.assertFalse(Device.objects.filter(name="files").exists())
        self.member("no", {"device": ["view", "add"]})
        self.assertEqual(self.client.get(self.url()).status_code, 403)

    def test_another_tenants_address_is_not_found(self):
        other = Tenant.objects.create(name="Elsewhere", slug="elsewhere", org=self.tenant.org)
        IPAddress.objects.filter(pk=self.loose.pk).update(tenant=other)
        self.assertEqual(self.client.get(self.url()).status_code, 404)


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
