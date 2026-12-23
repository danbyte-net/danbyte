"""When discovery sweeps a prefix next, why it doesn't, and what the last sweep
found (monitoring.next_discovery, monitoring.sweeps)."""
from __future__ import annotations

from datetime import UTC, datetime, timedelta
from unittest import mock

from django.contrib.auth.models import User
from django.db import transaction
from django.test import Client, TestCase, override_settings
from django.utils import timezone

from api.models import VRF, IPAddress, Prefix
from auth_api.models import ObjectPermission, UserProfile
from core.beat import Beat
from core.models import Organization, ScheduledJob, ScheduledRun, Tenant
from core.schedule import find

from . import discovery, next_discovery, sweeps
from .models import (
    MonitoringDenySubnet,
    MonitoringEngine,
    MonitoringEngineBinding,
    MonitoringSettings,
    PrefixSweep,
)

NOW = datetime(2026, 12, 23, 12, 2, 0, tzinfo=UTC)


@override_settings(SCHEDULER_OFF=frozenset())
class _Base(TestCase):
    def setUp(self):
        org = Organization.objects.create(name="A", slug="a")
        self.tenant = Tenant.objects.create(org=org, name="A", slug="a")
        self.conf = MonitoringSettings.for_tenant(self.tenant)
        self.conf.discovery_enabled = True
        self.conf.discovery_interval_minutes = 30
        self.conf.save()
        self.prefix = Prefix.objects.create(
            tenant=self.tenant, cidr="192.0.2.0/24", auto_discover=True)
        self.ran()

    def ran(self, ago=timedelta(minutes=1), name="dispatch", status="ok"):
        ScheduledRun.objects.all().delete()
        return ScheduledRun.objects.create(
            name=name, label=name, status=status, started_at=NOW - ago, finished_at=NOW - ago)

    def swept(self, at):
        Prefix.objects.filter(pk=self.prefix.pk).update(last_discovered_at=at)
        self.prefix.refresh_from_db()

    def said(self, now=NOW):
        self.prefix = Prefix.objects.get(pk=self.prefix.pk)
        return next_discovery.describe(self.prefix, now)

    def outpost(self, **values):
        engine = MonitoringEngine.objects.create(
            tenant=self.tenant, name="Edge", slug="edge", kind="remote",
            **{"last_seen_at": NOW, **values})
        MonitoringEngineBinding.objects.create(
            tenant=self.tenant, scope="prefix", object_id=self.prefix.pk, engine=engine)
        return engine

    def sweep(self, *alive, prefix=None):
        def ping(addresses, count, timeout_ms):
            return [mock.Mock(address=a, is_alive=a in alive) for a in addresses]

        with mock.patch("monitoring.worker._multiping", side_effect=ping) as asked:
            async def pinged(*args, **kwargs):
                return ping(*args, **kwargs)

            asked.side_effect = pinged
            discovery.discover_prefix(prefix or self.prefix, self.conf)
        return PrefixSweep.objects.get(prefix=prefix or self.prefix)


class WhenTests(_Base):
    def test_the_round_after_it_is_due(self):
        # Swept in the 11:45 round; due from 12:14 on, so in the one of 12:15.
        self.swept(datetime(2026, 12, 23, 11, 45, 1, tzinfo=UTC))
        said = self.said()
        self.assertEqual((said["state"], said["next_at"]),
                         ("planned", datetime(2026, 12, 23, 12, 15, tzinfo=UTC)))

    def test_it_is_what_the_scheduler_and_discovery_then_do(self):
        """Minute by minute through the real beat and the real rule."""
        for swept, every in ((datetime(2026, 12, 23, 11, 45, 1, 200, tzinfo=UTC), 30),
                             (datetime(2026, 12, 23, 11, 58, 40, tzinfo=UTC), 7),
                             (datetime(2026, 12, 23, 12, 0, 59, tzinfo=UTC), 60)):
            with self.subTest(swept=swept, every=every):
                MonitoringSettings.objects.update(discovery_interval_minutes=every)
                conf = MonitoringSettings.objects.get()
                self.swept(swept)
                said = self.said()["next_at"]
                went = self._first_round_that_takes_it(conf)
                self.assertLess(abs(went - said), timedelta(minutes=1))

    def _first_round_that_takes_it(self, conf):
        clock, went = [NOW], []

        def start(_task):
            if discovery._prefix_due(self.prefix, conf, clock[0]):
                went.append(clock[0])
            return 1

        beat = Beat((find("discover"),), spawn=start)
        beat._seen["danbyte-discover"] = find("discover").slot(NOW.astimezone())
        while not went:
            clock[0] += timedelta(seconds=7)
            beat.running.clear()
            beat.tick(clock[0].astimezone())
        return went[0]

    def test_a_round_a_moment_early_still_takes_it(self):
        self.swept(NOW - timedelta(minutes=30) + timedelta(seconds=1))
        self.assertTrue(discovery._prefix_due(self.prefix, self.conf, NOW))
        self.swept(NOW - timedelta(minutes=28))
        self.assertFalse(discovery._prefix_due(self.prefix, self.conf, NOW))

    def test_due_and_not_yet_its_turn(self):
        for at in (None, NOW - timedelta(hours=2)):
            self.swept(at)
            self.assertEqual((self.said()["state"], self.said()["next_at"]), ("waiting", None))

    def test_running_and_cut_off(self):
        self.swept(NOW - timedelta(minutes=5))
        sweeps.begin(self.prefix)
        PrefixSweep.objects.update(started_at=NOW - timedelta(minutes=1))
        self.assertEqual(self.said()["state"], "running")
        self.assertEqual(self.said(NOW + timedelta(minutes=20))["state"], "blocked")
        PrefixSweep.objects.update(started_at=NOW - timedelta(minutes=16))
        self.assertEqual(self.said()["state"], "planned")

    def test_an_outpost_asks_every_ten_minutes(self):
        self.swept(NOW - timedelta(minutes=12))  # due in 17
        engine = self.outpost(sweep_polled_at=NOW - timedelta(minutes=2))
        said = self.said()
        self.assertEqual((said["state"], said["next_at"], said["engine"]),
                         ("planned", NOW + timedelta(minutes=18), "Edge"))
        # Asked for by hand, or never heard asking: its next answer decides.
        MonitoringEngine.objects.filter(pk=engine.pk).update(sweep_requested_at=NOW)
        self.assertEqual(self.said()["state"], "waiting")
        MonitoringEngine.objects.filter(pk=engine.pk).update(
            sweep_requested_at=None, sweep_polled_at=None)
        self.assertEqual(self.said()["state"], "waiting")


class WhyNotTests(_Base):
    def why(self, **expected):
        said = self.said()
        self.assertEqual((said["state"], said["next_at"]), ("blocked", None))
        self.assertEqual({k: said["why"].get(k) for k in expected}, expected)

    def test_off(self):
        Prefix.objects.update(auto_discover=False)
        self.assertEqual((self.said()["state"], self.said()["through"]), ("off", None))

    def test_off_in_the_settings(self):
        MonitoringSettings.objects.update(discovery_enabled=False)
        self.why(code="off")

    def test_too_large(self):
        MonitoringSettings.objects.update(discovery_min_prefix_length=25)
        self.why(code="too_large", length=24, limit=25)
        MonitoringSettings.objects.update(discovery_min_prefix_length=22)
        Prefix.objects.update(cidr="2001:db8::/64")
        self.why(code="too_large", length=64, limit=116)

    def test_denied(self):
        deny = MonitoringDenySubnet.objects.create(tenant=self.tenant, cidr="192.0.2.0/25")
        self.assertEqual(self.said()["state"], "waiting")  # the other half is swept
        engine = self.outpost()
        self.why(code="denied")
        engine.delete()
        deny.cidr = "192.0.0.0/16"
        deny.save()
        self.why(code="denied")
        deny.vrf = VRF.objects.create(tenant=self.tenant, name="v")
        deny.save()
        self.assertEqual(self.said()["state"], "waiting")

    def test_the_outpost(self):
        engine = self.outpost(last_seen_at=NOW - timedelta(minutes=4))
        self.why(code="outpost_down", at=engine.last_seen_at)
        MonitoringEngine.objects.update(last_seen_at=NOW, transport="ssh")
        self.why(code="outpost_ssh")
        # Switched off: the Danbyte server takes over.
        MonitoringEngine.objects.update(enabled=False)
        self.assertEqual(self.said()["state"], "waiting")
        self.assertNotIn("engine", self.said())

    def test_the_scheduler(self):
        run = self.ran(timedelta(minutes=12))
        self.why(code="scheduler_down", at=run.started_at)
        ScheduledRun.objects.all().delete()
        self.why(code="scheduler_down", at=None)
        # A long round of its own, and other jobs still start.
        self.ran()
        ScheduledRun.objects.create(name="discover", label="x", started_at=NOW - timedelta(
            minutes=40))
        self.assertEqual(self.said()["state"], "waiting")
        ScheduledRun.objects.filter(name="discover").update(status="failed")
        self.why(code="failing")
        with override_settings(SCHEDULER_OFF=frozenset({"discover"})):
            self.why(code="job_off")
        ScheduledJob.objects.create(name="discover", on=False)
        self.why(code="job_switched")

    def test_through_another_prefix(self):
        Prefix.objects.update(auto_discover=False)
        around = Prefix.objects.create(
            tenant=self.tenant, cidr="192.0.0.0/16", auto_discover=True)
        said = self.said()
        self.assertEqual((said["on"], said["state"], said["through"]["cidr"]),
                         (False, "waiting", around.cidr))
        Prefix.objects.filter(pk=around.pk).update(auto_discover=False)
        MonitoringSettings.objects.update(discovery_all_prefixes=True)
        self.assertEqual(self.said()["through"], {"by": "all"})


class FoundTests(_Base):
    def test_new_and_gone(self):
        row = self.sweep("192.0.2.10", "192.0.2.20")
        self.assertEqual((row.hosts, row.responders, row.created, row.gone), (254, 2, 2, 0))
        row = self.sweep("192.0.2.20", "192.0.2.30")
        self.assertEqual((row.responders, row.created, row.gone), (2, 1, 1))
        # It was said once; not there again is no news.
        row = self.sweep("192.0.2.20", "192.0.2.30")
        self.assertEqual((row.created, row.gone), (0, 0))
        last = self.said(timezone.now())["last"]
        self.assertEqual((last["responders"], last["new"], last["gone"]), (2, 0, 0))
        self.assertLess(last["took"], 60)

    def test_what_could_not_be_asked_is_not_gone(self):
        self.sweep("192.0.2.10")
        with mock.patch("monitoring.worker._multiping", side_effect=OSError("no socket")):
            discovery.discover_prefix(self.prefix, self.conf)
        self.assertEqual(PrefixSweep.objects.get().gone, 0)
        self.assertEqual(self.sweep("192.0.2.10").gone, 0)

    def test_another_network_starts_anew(self):
        self.sweep("192.0.2.10")
        Prefix.objects.update(cidr="198.51.100.0/24")
        self.prefix.refresh_from_db()
        self.assertEqual(self.sweep("198.51.100.1").gone, 0)

    def test_in_parts(self):
        self.sweep("192.0.2.10", "192.0.2.200")
        run = sweeps.begin(self.prefix, parts=2)
        half = [f"192.0.2.{n}" for n in range(1, 129)]
        sweeps.report(self.prefix, run, ["192.0.2.10"], 0, count=128, first=half[0])
        self.assertIsNone(PrefixSweep.objects.get().finished_at)
        sweeps.report(self.prefix, run, [], 0, count=126, first="192.0.2.129")
        row = PrefixSweep.objects.get()
        self.assertEqual((row.hosts, row.responders, row.gone), (254, 1, 1))
        self.assertIsNotNone(row.finished_at)
        # A part of a sweep that another one replaced counts for nothing.
        sweeps.report(self.prefix, run, ["192.0.2.5"], 1, count=1, first="192.0.2.5")
        sweeps.begin(self.prefix)
        sweeps.report(self.prefix, run, ["192.0.2.5"], 1, count=1, first="192.0.2.5")
        self.assertEqual(PrefixSweep.objects.get().created, 0)

    def test_an_outposts_sweep(self):
        self.outpost()
        sweeps.handed_out([str(self.prefix.pk)])
        self.assertEqual(self.said(timezone.now())["state"], "running")
        discovery.ingest_discovered(self.prefix.pk, ["192.0.2.4"], self.tenant)
        row = PrefixSweep.objects.get()
        self.assertEqual((row.responders, row.created, row.parts_left), (1, 1, 0))

    def test_denied_addresses_are_not_touched(self):
        MonitoringDenySubnet.objects.create(tenant=self.tenant, cidr="192.0.2.128/25")
        self.sweep("192.0.2.10", "192.0.2.200")
        self.assertEqual([str(i.ip_address) for i in IPAddress.objects.all()], ["192.0.2.10"])


class ApiTests(_Base):
    def ask(self, user, prefix=None):
        self.client.force_login(user)
        session = self.client.session
        session["current_tenant_id"] = str(self.tenant.pk)
        session.save()
        return self.client.get(
            f"/api/monitoring/prefixes/{(prefix or self.prefix).pk}/discovery/")

    def test_who_may_view_the_prefix(self):
        user = User.objects.create_user("ann", password="x")
        UserProfile.objects.create(user=user, role="custom").tenants.add(self.tenant)
        self.assertEqual(self.ask(user).status_code, 404)
        around = Prefix.objects.create(
            tenant=self.tenant, cidr="192.0.0.0/16", auto_discover=True)
        Prefix.objects.filter(pk=self.prefix.pk).update(auto_discover=False)
        perm = ObjectPermission.objects.create(
            name="p", object_types=["prefix"], actions=["view"],
            constraints={"cidr": self.prefix.cidr})
        perm.users.add(user)
        perm.tenants.add(self.tenant)
        r = self.ask(user)
        self.assertEqual((r.status_code, r.json()["through"]), (200, {"by": "parent"}))
        self.assertEqual(self.ask(user, around).status_code, 404)

    def test_only_who_runs_the_server_gets_the_command(self):
        user = User.objects.create_user("ann", password="x")
        UserProfile.objects.create(user=user, role="admin").tenants.add(self.tenant)
        root = User.objects.create_superuser("chief", password="x")
        for off, code, units in (
                ({"discover"}, "job_off", "danbyte-scheduler danbyte-web"),
                (set(), "scheduler_down", "danbyte-scheduler")):
            ScheduledRun.objects.all().delete()
            with override_settings(SCHEDULER_OFF=frozenset(off)):
                perm = ObjectPermission.objects.create(
                    name=code, object_types=["prefix"], actions=["view"])
                perm.users.add(user)
                perm.tenants.add(self.tenant)
                why = self.ask(user).json()["why"]
                self.assertEqual(why["code"], code)
                self.assertNotIn("restart", why)
                for method, services, command in (
                        ("systemd", True, f"systemctl --user restart {units}"),
                        ("docker", False, "docker compose -f docker-compose.prod.yml "
                                          "--env-file .env up -d")):
                    with mock.patch("core.version.deployment_method", return_value=method):
                        why = self.ask(root).json()["why"]
                    self.assertEqual((why["code"], why["services"], why["restart"]),
                                     (code, services, command))

    def test_another_tenants_prefix(self):
        other = Tenant.objects.create(org=self.tenant.org, name="B", slug="b")
        theirs = Prefix.objects.create(tenant=other, cidr="10.0.0.0/24")
        boss = User.objects.create_superuser("chief", "r@a.c", "x")
        self.assertEqual(self.ask(boss).status_code, 200)
        self.assertEqual(self.ask(boss, theirs).status_code, 404)


class OutpostByHandTests(_Base):
    """*Discover now* behind an Outpost, with the requests its agent makes."""

    def setUp(self):
        super().setUp()
        Prefix.objects.update(auto_discover=False)
        self.now = timezone.now()
        self.engine = self.outpost(
            token={"secret": "tok"}, agent_version="0.10.1", last_seen_at=self.now)
        self.boss = User.objects.create_superuser("chief", "r@a.c", "x")

    def press(self, user=None, prefix=None):
        self.client.force_login(user or self.boss)
        session = self.client.session
        session["current_tenant_id"] = str(self.tenant.pk)
        session.save()
        return self.client.post(
            f"/api/monitoring/prefixes/{(prefix or self.prefix).pk}/discover/")

    def agent(self, path, body=None):
        url, auth = f"/api/outpost/{path}/", {"HTTP_AUTHORIZATION": "Bearer tok"}
        r = (Client().get(url, **auth) if body is None else
             Client().post(url, body, content_type="application/json", **auth))
        self.assertEqual(r.status_code, 200, r.content)
        return r.json()

    def test_a_prefix_that_is_not_on_auto_discover(self):
        self.assertEqual(self.agent("sweep-work")["prefixes"], [])
        self.assertEqual(self.press().status_code, 202)
        said = self.said(self.now)
        self.assertEqual((said["state"], said["by_hand"]["asked"]), ("waiting", True))
        self.assertLess(said["by_hand"]["contact_at"], timezone.now() + timedelta(seconds=20))

        self.assertTrue(self.agent("work")["sweep_pending"])
        # What every agent that sweeps has always been given.
        self.assertEqual(self.agent("sweep-work"), {
            "prefixes": [{"prefix_id": str(self.prefix.pk), "cidr": "192.0.2.0/24"}],
            "interval_seconds": 600})
        said = self.said(timezone.now())
        self.assertEqual((said["state"], said["by_hand"]["asked"]), ("running", False))

        self.agent("discovered", {"results": [
            {"prefix_id": str(self.prefix.pk), "alive": ["192.0.2.4", "192.0.2.5"]}]})
        said = self.said(timezone.now())
        self.assertEqual((said["state"], said["last"]["new"]), ("off", 2))
        # Once.
        self.assertFalse(self.agent("work")["sweep_pending"])
        self.assertEqual(self.agent("sweep-work")["prefixes"], [])

    def test_with_discovery_off_for_the_tenant_as_from_the_server(self):
        MonitoringSettings.objects.update(discovery_enabled=False)
        self.press()
        self.assertEqual(len(self.agent("sweep-work")["prefixes"]), 1)

    def test_only_the_one_that_was_asked_for(self):
        Prefix.objects.create(tenant=self.tenant, cidr="198.51.100.0/24")
        self.press()
        self.assertEqual([p["cidr"] for p in self.agent("sweep-work")["prefixes"]],
                         ["192.0.2.0/24"])

    def test_what_it_never_gets(self):
        for said, change in {
            "denied": lambda: MonitoringDenySubnet.objects.create(
                tenant=self.tenant, cidr="192.0.2.8/29"),
            "too_large": lambda: MonitoringSettings.objects.update(
                discovery_min_prefix_length=25),
            "outpost_ssh": lambda: MonitoringEngine.objects.update(transport="ssh"),
            "outpost_old": lambda: MonitoringEngine.objects.update(agent_version="0.2.1"),
        }.items():
            with self.subTest(said):
                # Asked for before the limit was there: the limit counts.
                self.press()
                with transaction.atomic():
                    change()
                    r = self.press()
                    self.assertEqual((r.status_code, r.json()["skipped"]), (200, said))
                    self.assertEqual(self.said(self.now)["by_hand"]["why"]["code"], said)
                    if not said.startswith("outpost"):
                        self.assertEqual(self.agent("sweep-work")["prefixes"], [])
                    transaction.set_rollback(True)

    def test_when_the_outpost_comes(self):
        def contact(**values):
            MonitoringEngine.objects.update(**values)
            PrefixSweep.objects.all().delete()
            sweeps.ask(self.prefix)
            return self.said(self.now)["by_hand"]["contact_at"]

        self.assertEqual(contact(), self.now + timedelta(seconds=15))
        # 0.3 and 0.4 don't listen between their rounds of ten minutes.
        polled = self.now - timedelta(minutes=4)
        self.assertEqual(contact(agent_version="0.4.0", sweep_polled_at=polled),
                         self.now + timedelta(minutes=6))
        self.assertIsNone(contact(last_seen_at=self.now - timedelta(hours=1)))
        self.assertEqual(self.said(self.now)["state"], "waiting")
        self.assertEqual(self.said(self.now + timedelta(days=2))["state"], "off")

    def test_who_may_not_discover_asks_nothing(self):
        user = User.objects.create_user("ann", password="x")
        UserProfile.objects.create(user=user, role="custom").tenants.add(self.tenant)
        perm = ObjectPermission.objects.create(
            name="p", object_types=["prefix", "ipaddress"], actions=["view"])
        perm.users.add(user)
        perm.tenants.add(self.tenant)
        self.assertEqual(self.press(user).status_code, 403)
        self.assertEqual(self.agent("sweep-work")["prefixes"], [])

    def test_many_at_once_go_to_whom_they_belong(self):
        here = Prefix.objects.create(tenant=self.tenant, cidr="198.51.100.0/24")
        self.press()
        PrefixSweep.objects.all().delete()
        with (mock.patch("django_rq.get_queue") as queue,
              mock.patch.object(discovery, "_run_conn")):
            r = self.client.post(
                "/api/monitoring/bulk-discover/",
                {"prefix_ids": [str(here.pk), str(self.prefix.pk)]},
                content_type="application/json")
        self.assertEqual((r.status_code, r.json()["prefixes"], r.json()["on_outposts"]),
                         (202, 1, 1))
        self.assertEqual([c.args[1] for c in queue().enqueue.call_args_list], [str(here.pk)])
        self.assertEqual(len(self.agent("sweep-work")["prefixes"]), 1)
