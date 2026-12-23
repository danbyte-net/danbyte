"""Findings accepted by themselves: at the level that was authorised, with the
rights of who authorised it, and never what a person decided against or what
decides a login."""
from __future__ import annotations

from unittest import mock

from django.contrib.auth.models import User
from django.utils import timezone

from api.models import Application, Device, InstalledSoftware, IPAddress, Platform, Service
from audit.models import ChangeLogEntry
from auth_api.models import ObjectPermission
from integrations.models import IntegrationSettings
from vulnerabilities.models import VulnerabilitySettings

from . import accepting, automatic, runner
from .models import (
    AcceptedFinding,
    DiscoverySettings,
    FindingDecision,
    HostOsFact,
    HostPackage,
    InventoryHostResult,
    InventoryProfile,
    InventoryRun,
    ObservedService,
)
from .tests_accepting import ACCEPT, BACK, CPE, AcceptBase

ACCEPTED = "/api/discovery/findings/accepted/"
EVERYTHING = {"ipaddress": ["view"], "service": ["view", "add"],
              "installedsoftware": ["view", "add", "change"], "application": ["view", "add"],
              "device": ["view"]}


class AutomaticBase(AcceptBase):
    def setUp(self):
        super().setUp()
        self.port(self.a, 80, "http", "nginx", "", confidence="medium")
        self.port(self.b, 53, "domain", confidence="low")

    def scan(self, at="high", *, by=None, kind="service_scan", hosts=None, **kw):
        """A finished run of a profile that accepts at ``at``."""
        by = by or self.su
        p = self.profile(name=f"p{InventoryProfile.objects.count()}", kind=kind,
                         auto_accept=at, authorised_accept=at, authorised_by=by,
                         authorised_by_name=by.username, **kw)
        return self.again(p, hosts)

    def again(self, p, hosts=None):
        now = timezone.now()
        run = InventoryRun.objects.create(tenant=self.tenant, profile=p, kind=p.kind,
                                          status="ok", started_at=now, finished_at=now)
        ObservedService.objects.filter(tenant=self.tenant).update(run=run)
        for h in hosts or (self.a, self.b):
            InventoryHostResult.objects.create(tenant=self.tenant, run=run, device=h,
                                               status="ok")
        return run

    def names(self):
        return sorted(Service.objects.values_list("name", flat=True)), sorted(
            InstalledSoftware.objects.values_list("application__name", flat=True))


class LevelTests(AutomaticBase):
    def test_every_kind_has_chosen(self):
        self.assertEqual(set(automatic.AUTOMATIC), set(accepting.ALL_KINDS))

    def test_off_is_the_default_and_accepts_nothing(self):
        p = self.profile(kind="service_scan", authorised_by=self.su)
        self.assertEqual(automatic.level(p), "off")
        self.assertEqual(automatic.accept_run(self.again(p).pk), {})
        self.assertEqual(self.names(), ([], []))

    def test_each_level_takes_its_confidence(self):
        automatic.accept_run(self.scan("high").pk)
        self.assertEqual(self.names(), (["ssh"], ["OpenSSH"]))
        automatic.accept_run(self.scan("medium").pk)
        self.assertEqual(self.names(), (["http", "ssh"], ["OpenSSH", "nginx"]))
        run = self.scan("all")
        automatic.accept_run(run.pk)
        self.assertEqual(self.names()[0], ["domain", "http", "ssh"])
        run.refresh_from_db()
        self.assertEqual((run.counts["accepted"], run.counts["not_accepted"]), (1, 0))
        self.assertIn("1 accepted automatically", runner.summary(run.counts))

    def test_only_what_this_run_saw(self):
        run = self.scan("all")
        other = self.again(run.profile)
        ObservedService.objects.filter(device=self.a).update(run=run)
        automatic.accept_run(other.pk)
        self.assertEqual(self.names()[0], ["domain"])

    def test_a_wider_tenant_setting_waits_for_the_authorisation(self):
        p = self.profile(kind="service_scan", authorised_by=self.su)
        DiscoverySettings.for_tenant(self.tenant)
        r = self.client.patch("/api/discovery/settings/", {"auto_accept": "all"}, format="json")
        self.assertEqual(r.data["auto_accept"], "all")
        url = f"/api/discovery/profiles/{p.pk}/"
        r = self.client.get(url)
        self.assertEqual((r.data["accepts"], r.data["authorised"]), ("off", True))
        self.assertIn("Authorise the profile again", r.data["accept_note"])
        # An edit of something else keeps the authorisation and the level.
        r = self.client.patch(url, {"description": "x"}, format="json")
        self.assertEqual((r.data["accepts"], r.data["authorised"]), ("off", True))
        r = self.client.patch(url, {"authorisation": "Change 43"}, format="json")
        self.assertEqual((r.data["accepts"], r.data["accept_note"]), ("all", ""))
        # Lower at the tenant is lower at once.
        self.client.patch("/api/discovery/settings/", {"auto_accept": "high"}, format="json")
        self.assertEqual(self.client.get(url).data["accepts"], "high")
        r = self.client.patch("/api/discovery/settings/", {"auto_accept": "some"}, format="json")
        self.assertEqual(r.status_code, 400)

    def test_a_wider_setting_of_the_profile_clears_the_authorisation(self):
        p = self.scan("high").profile
        url = f"/api/discovery/profiles/{p.pk}/"
        r = self.client.patch(url, {"auto_accept": "off"}, format="json")
        self.assertEqual((r.data["accepts"], r.data["authorised"]), ("off", True))
        r = self.client.patch(url, {"auto_accept": "high"}, format="json")
        self.assertEqual((r.data["accepts"], r.data["authorised"]), ("high", True))
        r = self.client.patch(url, {"auto_accept": "medium"}, format="json")
        self.assertEqual((r.data["accepts"], r.data["authorised"]), ("off", False))
        r = self.client.patch(url, {"auto_accept": "all", "authorisation": "Change 44"},
                              format="json")
        self.assertEqual((r.data["accepts"], r.data["authorised"]), ("all", True))

    def test_a_finished_run_queues_it(self):
        for at, calls in (("high", 1), ("off", 0)):
            run = self.scan(at)
            with mock.patch("django_rq.get_queue") as queue, \
                    self.captureOnCommitCallbacks(execute=True):
                runner.after_run(run.pk)
            jobs = [c for c in queue.return_value.enqueue.call_args_list
                    if c.args[0] is automatic.accept_run]
            self.assertEqual(len(jobs), calls)


class DecisionTests(AutomaticBase):
    def test_what_a_person_decided_stays(self):
        # Ignored, though the version changed since.
        FindingDecision.objects.create(tenant=self.tenant, observed=self.ssh, kind="service",
                                       evidence="older", decided_at=timezone.now())
        run = self.scan("all")
        automatic.accept_run(run.pk)
        self.assertEqual(self.names()[0], ["domain", "http"])
        # Deleted by a person: it does not come back.
        Service.objects.get(name="http").delete()
        automatic.accept_run(self.again(run.profile).pk)
        self.assertEqual(self.names()[0], ["domain"])

    def test_nothing_recorded_is_changed(self):
        app = Application.objects.create(tenant=self.tenant, name="OpenSSH", slug="openssh")
        inst = InstalledSoftware.objects.create(tenant=self.tenant, application=app,
                                                device=self.a, version="1.0", source="manual")
        svc = Service.objects.create(tenant=self.tenant, device=self.a, name="mine", ports=[22])
        automatic.accept_run(self.scan("all").pk)
        inst.refresh_from_db()
        svc.refresh_from_db()
        # Only the link between the two, which was empty.
        self.assertEqual((inst.version, inst.source, inst.service), ("1.0", "manual", svc))
        self.assertEqual(svc.name, "mine")
        # Unlinked by a person: it stays unlinked.
        inst.service = None
        inst.save()
        automatic.accept_run(self.scan("all").pk)
        inst.refresh_from_db()
        self.assertIsNone(inst.service)

    def test_an_unlinked_service_of_an_accepted_software_stays_unlinked(self):
        self.post(ACCEPT, [f"service:{self.ssh.pk}", f"software:{self.ssh.pk}"])
        InstalledSoftware.objects.update(service=None)
        automatic.accept_run(self.scan("all").pk)
        self.assertIsNone(InstalledSoftware.objects.get(application__name="OpenSSH").service)

    def test_nothing_that_decides_a_login(self):
        """Whatever the setting, and whatever is found."""
        VulnerabilitySettings.objects.update_or_create(pk=1, defaults={"enabled": True})
        self.port(self.b, 22, "ssh", "OpenSSH", "9.6p1", cpe=CPE.format("9.6p1"))
        Platform.objects.create(tenant=self.tenant, name="Debian 13", slug="debian-13")
        now = timezone.now()
        HostOsFact.objects.create(tenant=self.tenant, device=self.a, os_id="debian",
                                  version_id="13", pretty_name="Debian 13", collected_at=now)
        HostPackage.objects.create(
            tenant=self.tenant, device=self.a, purl_type="deb", namespace="debian",
            name="nginx", version="1", match_name="debian/nginx", match_version="1",
            first_seen=now, last_seen=now)
        loose = IPAddress.objects.create(tenant=self.tenant, ip_address="10.0.0.99",
                                         prefix=self.a.primary_ip.prefix)
        ObservedService.objects.create(tenant=self.tenant, ip_address=loose, address="10.0.0.99",
                                       port=22, service_name="ssh", confidence="high",
                                       source="danbyte", first_seen=now, last_seen=now)
        self.assertIn("platform", {f["kind"] for f in self.found().values()})
        fields = ("platform_id", "primary_ip_id", "device_type_id", "role_id", "site_id")

        def hosts():
            return [(d.pk, *(getattr(d, f) for f in fields), sorted(d.tags.names())
                     if hasattr(d.tags, "names") else [t.pk for t in d.tags.all()])
                    for d in Device.objects.order_by("pk")]

        before = hosts()
        for kind in ("service_scan", "inventory"):
            automatic.accept_run(self.scan("all", kind=kind).pk)
        self.assertEqual(hosts(), before)
        kinds = set(AcceptedFinding.objects.values_list("kind", flat=True))
        self.assertLessEqual({"service", "software"}, kinds)
        self.assertEqual({k for k in kinds if not automatic.AUTOMATIC[k]}, set())
        # The address without a device has its service, and still no device.
        self.assertEqual(Service.objects.get(ip_address=loose).device, None)


class RightsTests(AutomaticBase):
    def test_it_has_the_rights_of_who_authorised_it(self):
        ed = self.member("ed", EVERYTHING, sites=[self.site])
        run = self.scan("all", by=ed)
        automatic.accept_run(run.pk)
        # Not the port on the host of another site.
        self.assertEqual(self.names(), (["http", "ssh"], ["OpenSSH", "nginx"]))

    def test_without_the_right_it_waits_and_says_so(self):
        ed = self.member("ed", {**EVERYTHING, "service": ["view"]})
        run = self.scan("all", by=ed)
        automatic.accept_run(run.pk)
        self.assertEqual(self.names()[0], [])
        self.login(self.su)
        url = f"/api/discovery/profiles/{run.profile_id}/"
        self.assertEqual(self.client.get(url).data["accept_note"],
                         "3 findings wait: ed may not add services there.")
        # Given the right, the next run takes them and the note goes.
        ObjectPermission.objects.filter(name="ed-service").update(actions=["view", "add"])
        automatic.accept_run(self.again(run.profile).pk)
        self.assertEqual(len(self.names()[0]), 3)
        self.assertEqual(self.client.get(url).data["accept_note"], "")

    def test_a_user_who_is_gone_accepts_nothing(self):
        ed = self.member("ed", EVERYTHING)
        run = self.scan("all", by=ed)
        User.objects.filter(pk=ed.pk).update(is_active=False)
        self.assertEqual(automatic.accept_run(run.pk), {})
        self.assertEqual(self.names(), ([], []))
        run.profile.refresh_from_db()
        self.assertIn("ed can't sign in", run.profile.accept_problem)
        ed.delete()
        self.assertEqual(automatic.accept_run(run.pk), {})

    def test_a_user_who_left_the_tenant_accepts_nothing(self):
        ed = self.member("ed", EVERYTHING)
        run = self.scan("all", by=ed)
        # A grant that names a tenant is access to it: those go as well.
        ed.profile.tenants.set([self.other])
        for perm in ObjectPermission.objects.filter(users=ed):
            perm.tenants.set([self.other])
        automatic.accept_run(run.pk)
        self.assertEqual(self.names(), ([], []))


class RecordTests(AutomaticBase):
    def test_the_change_log_names_the_profile(self):
        ed = self.member("ed", EVERYTHING)
        run = self.scan("high", by=ed)
        automatic.accept_run(run.pk)
        entry = ChangeLogEntry.objects.filter(object_type="api.service").latest("timestamp")
        self.assertEqual((entry.cause, entry.user_id, entry.via),
                         (f"Accepted by discovery profile {run.profile.name}, authorised by ed",
                          None, "system"))

    def test_found_again_and_taken_back_in_one_go(self):
        self.post(ACCEPT, [f"service:{self.ssh.pk}"])
        run = self.scan("all")
        automatic.accept_run(run.pk)
        every = self.client.get(ACCEPTED).data
        mine = self.client.get(f"{ACCEPTED}?run={run.pk}").data["results"]
        self.assertEqual(every["count"], len(mine) + 1)
        self.assertEqual({(r["automatic"], r["profile"]) for r in mine},
                         {(True, run.profile.name)})
        self.assertEqual(self.client.get(f"{ACCEPTED}?automatic=false").data["count"], 1)
        self.assertEqual(self.post(BACK, [r["id"] for r in mine])["refused"], [])
        self.assertEqual(self.names(), (["ssh"], []))
        self.assertFalse(Application.objects.exists())
        automatic.accept_run(self.again(run.profile).pk)
        self.assertEqual(self.names(), (["ssh"], []))

    def test_another_tenant_sees_and_gets_nothing(self):
        run = self.scan("all")
        automatic.accept_run(run.pk)
        self.assertFalse(Service.objects.exclude(tenant=self.tenant).exists())
        other = IntegrationSettings.objects.get_or_create(tenant=self.other)[0]
        other.discovery_enabled = True
        other.save()
        self.login(self.su, self.other)
        self.assertEqual(self.client.get(ACCEPTED).data["count"], 0)
