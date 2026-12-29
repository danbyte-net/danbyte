"""Connection rules (#580): uplinks, power on two feeds and single points of
failure - what each finds, the background run that stores it, and who sees
what of it."""
from __future__ import annotations

from datetime import timedelta
from unittest import mock

from django.db import connection
from django.test.utils import CaptureQueriesContext
from django.utils import timezone

from api.models import (
    Cable,
    CableTermination,
    Circuit,
    CircuitTermination,
    CircuitType,
    DeviceDependency,
    DeviceRole,
    FrontPort,
    Interface,
    PowerFeed,
    PowerOutlet,
    PowerPanel,
    PowerPort,
    Provider,
    RearPort,
    VirtualChassis,
)

from . import packs, runs
from .connections import sentences
from .engine import evaluate, evaluate_for_object
from .models import (
    ComplianceResult,
    ComplianceRule,
    ComplianceRun,
    ComplianceTriage,
)
from .tests_packs import _Base as _PackBase

RUN = "/api/compliance/run/"


class _Base(_PackBase):
    def setUp(self):
        super().setUp()
        patcher = mock.patch("django_rq.get_queue")
        self.queue = patcher.start().return_value
        self.addCleanup(patcher.stop)
        self.dist = DeviceRole.objects.create(
            tenant=self.tenant, name="Distribution", slug="distribution")

    def port(self, device, name, type="10gbase-x-sfpp", **kw):
        return Interface.objects.create(device=device, name=name, type=type, **kw)

    def switch(self, name, role=None, **kw):
        d = self.device(name, ports=0, role=role or self.access, **kw)
        for i in range(4):
            self.port(d, f"Gi{i}", type="1000base-t")
        return d

    def cable(self, a, b, status=None):
        c = Cable.objects.create(tenant=self.tenant, status=status)
        for end, point in (("A", a), ("B", b)):
            field = {
                Interface: "interface", FrontPort: "front_port", RearPort: "rear_port",
                PowerPort: "power_port", PowerOutlet: "power_outlet", PowerFeed: "power_feed",
                CircuitTermination: "circuit_termination",
            }[type(point)]
            CableTermination.objects.create(cable=c, end=end, **{field: point})
        return c

    def uplink(self, sw, dist, n):
        return self.cable(self.port(sw, f"Te{n}"), self.port(dist, f"{sw.name}-{n}"))

    def panel_port(self, name, positions=1):
        panel = self.device(name, role=self.panel, ports=0)
        rear = RearPort.objects.create(device=panel, name="R", positions=positions)
        fronts = [FrontPort.objects.create(device=panel, name=f"F{i}", rear_port=rear,
                                           rear_port_position=i) for i in range(1, positions + 1)]
        return rear, fronts

    def make(self, check="uplinks", types=("device",), **kw):
        if check == "uplinks":
            kw = {"min_count": 2, "uplink_roles": [str(self.dist.pk)],
                  "scope": {"kind": "cmp", "field": "role", "cmp": "in",
                            "values": [str(self.access.pk)]}, **kw}
        return ComplianceRule.objects.create(
            tenant=self.tenant, name=check, object_types=list(types), check_type=check, **kw)

    def found(self, rule):
        """``{object name: (state, sentence)}`` after a run."""
        runs.run_checks(self.tenant.pk)
        rule.refresh_from_db()
        rows = list(rule.results.all())
        text = sentences(self.tenant, [(rule, r.object_id, r.state, r.facts) for r in rows])
        from .engine import _models

        names = {o.pk: str(o) for o in _models()[rule.types[0]].objects.all()}
        return {names[r.object_id]: (r.state, text[rule.id, str(r.object_id)]) for r in rows}


class UplinkTests(_Base):
    def setUp(self):
        super().setUp()
        self.d1, self.d2 = self.switch("d1", self.dist), self.switch("d2", self.dist)
        self.sw = self.switch("sw")

    def test_counts_devices_not_cables(self):
        self.uplink(self.sw, self.d1, 1)
        self.uplink(self.sw, self.d1, 2)
        one = self.switch("one")
        self.uplink(one, self.d2, 1)
        two = self.switch("two")
        self.uplink(two, self.d1, 1)
        self.uplink(two, self.d2, 2)
        none = self.switch("none")
        self.cable(self.port(none, "Te1"), self.port(self.sw, "Te9"))
        self.switch("bare")
        self.assertEqual(self.found(self.make()), {
            "sw": ("failed", "1 uplink (d1, 2 cables), needs 2"),
            "one": ("failed", "1 uplink (d2), needs 2"),
            "two": ("passed", "2 uplinks (d1, d2)"),
            "none": ("failed", "No uplinks, needs 2"),
            "bare": ("unknown", "No network cables recorded"),
        })

    def test_through_patch_panels(self):
        """Front to rear, a trunk with two positions, and back."""
        rear_a, fronts_a = self.panel_port("pa", 2)
        rear_b, fronts_b = self.panel_port("pb", 2)
        self.cable(rear_a, rear_b)
        for i, dist in enumerate((self.d1, self.d2)):
            self.cable(self.port(self.sw, f"Te{i}"), fronts_a[i])
            self.cable(fronts_b[i], self.port(dist, f"Te{i}"))
        self.assertEqual(self.found(self.make())["sw"], ("passed", "2 uplinks (d1, d2)"))

    def test_an_open_uplink_port_is_unknown_a_desk_port_is_not(self):
        self.uplink(self.sw, self.d1, 1)
        desk, fronts = self.panel_port("desk", 2)
        self.cable(self.sw.interfaces.get(name="Gi0"), fronts[0])
        rule = self.make()
        self.assertEqual(self.found(rule)["sw"][0], "failed")
        # A port of the kind its uplink has could be the second one.
        spare = self.port(self.sw, "Te2")
        self.cable(spare, fronts[1])
        self.assertEqual(self.found(rule)["sw"], (
            "unknown", "1 uplink (d1), needs 2. 1 cable not documented to the far end"))
        Interface.objects.filter(pk=spare.pk).update(never_uplink=True)
        self.assertEqual(self.found(rule)["sw"][0], "failed")
        Interface.objects.filter(device=self.sw, name="Gi0").update(is_uplink=True)
        self.assertEqual(self.found(rule)["sw"][0], "unknown")

    def test_planned_cables_and_circuits(self):
        self.uplink(self.sw, self.d1, 1)
        c = self.uplink(self.sw, self.d2, 2)
        rule = self.make()
        self.assertEqual(self.found(rule)["sw"][0], "passed")
        c.status = self.status["planned"]
        c.save()
        self.assertEqual(self.found(rule)["sw"], ("failed", "1 uplink (d1), needs 2"))
        # A circuit is a known far end, just no distribution switch.
        circuit = Circuit.objects.create(
            tenant=self.tenant, cid="C1",
            provider=Provider.objects.create(tenant=self.tenant, name="P", slug="p"),
            type=CircuitType.objects.create(tenant=self.tenant, name="T", slug="t"))
        self.cable(self.port(self.sw, "Te3"),
                   CircuitTermination.objects.create(circuit=circuit, term_side="A", site=self.ams))
        self.assertEqual(self.found(rule)["sw"][0], "failed")

    def test_stacks(self):
        def stack(name, *members):
            vc = VirtualChassis.objects.create(tenant=self.tenant, name=name, master=members[0])
            for i, m in enumerate(members, 1):
                m.virtual_chassis, m.vc_position = vc, i
                m.save()

        stack("dist", self.d1, self.d2)
        other = self.switch("sw-b")
        stack("access", self.sw, other)
        self.uplink(self.sw, self.d1, 1)
        self.uplink(other, self.d2, 1)
        rule = self.make()
        # Both stacks are one device each, judged on the master.
        self.assertEqual(self.found(rule),
                         {"sw": ("failed", "1 uplink (d1, 2 cables), needs 2")})
        d3 = self.switch("d3", self.dist)
        self.uplink(other, d3, 2)
        self.assertEqual(self.found(rule), {"sw": ("passed", "2 uplinks (d1, d3)")})
        rule.count_members = True
        rule.save()
        got = self.found(rule)
        self.assertEqual(got["sw"][0], "failed")
        self.assertEqual(got["sw-b"], ("passed", "2 uplinks (d2, d3)"))

    def test_queries_do_not_grow(self):
        rule = self.make()

        def cost():
            with CaptureQueriesContext(connection) as ctx:
                runs.run_checks(self.tenant.pk)
            return len(ctx.captured_queries)

        self.uplink(self.sw, self.d1, 1)
        _rear, fronts = self.panel_port("p", 8)
        self.cable(self.port(self.sw, "Te7"), fronts[0])
        cost()
        ComplianceResult.objects.all().delete()
        small = cost()
        for i in range(6):
            sw = self.switch(f"x{i}")
            self.uplink(sw, self.d1, 1)
            self.cable(self.port(sw, "Te7"), fronts[i + 1])
        ComplianceResult.objects.all().delete()
        self.assertEqual(cost(), small)
        self.assertEqual(rule.results.count(), 7)

    def test_same_far_ends_as_the_topology_map(self):
        from api.topology_views import _collapse, _physical_links

        from .connections import Network

        rear_a, fronts_a = self.panel_port("pa", 2)
        rear_b, fronts_b = self.panel_port("pb", 2)
        self.cable(rear_a, rear_b)
        self.cable(self.port(self.sw, "Te1"), fronts_a[0])
        self.cable(fronts_b[0], self.port(self.d1, "Te1"))
        self.cable(self.port(self.sw, "Te2"), fronts_a[1])
        self.uplink(self.sw, self.d2, 3)
        want = set()
        for _c, da, _pa, ka, db, _pb, kb, _v in _collapse(_physical_links(self.tenant))[0]:
            if ka == kb == "interface":
                want |= {(da.id, db.id), (db.id, da.id)}
        net = Network(self.tenant)
        self.assertEqual({(d, far) for d, ends in net.ends.items() for far, _p in ends}, want)
        self.assertEqual([p.type for p in net.open[self.sw.pk]], ["10gbase-x-sfpp"])


class PowerTests(_Base):
    def setUp(self):
        super().setUp()
        self.dc = PowerPanel.objects.create(tenant=self.tenant, site=self.ams, name="P")

    def pdu(self, name, side=""):
        """A PDU on its own feed, with outlets that name no inlet."""
        d = self.device(name, ports=0)
        inlet = PowerPort.objects.create(device=d, name="in")
        feed = PowerFeed.objects.create(tenant=self.tenant, power_panel=self.dc,
                                        name=f"feed-{name}", side=side)
        self.cable(feed, inlet)
        return d

    def server(self, name, *pdus):
        d = self.device(name)
        for i, pdu in enumerate(pdus, 1):
            port = PowerPort.objects.create(device=d, name=f"PSU{i}")
            if pdu is not None:
                self.cable(PowerOutlet.objects.create(device=pdu, name=f"{name}-{i}"), port)
        return d

    def test_follows_each_supply_to_its_feed(self):
        a, b = self.pdu("a"), self.pdu("b")
        self.server("ok", a, b)
        self.server("same", a, a)
        self.server("one", a)
        self.server("half", a, None)
        self.server("dark", None, None)
        self.device("none")
        got = self.found(self.make("power_feeds"))
        self.assertEqual({k: got[k] for k in ("ok", "same", "one", "half", "dark", "none")}, {
            "ok": ("passed", "On feed-a, feed-b"),
            "same": ("failed", "Every power supply is on feed-a"),
            "one": ("failed", "One power supply, on feed-a"),
            "half": ("unknown", "PSU2 not documented to a feed, the rest on feed-a"),
            "dark": ("unknown", "PSU1, PSU2 not documented to a feed"),
            "none": ("unknown", "No power supplies recorded"),
        })

    def test_two_feeds_of_one_side_fail(self):
        a1, a2, plain = self.pdu("a1", "A"), self.pdu("a2", "A"), self.pdu("x")
        self.server("aa", a1, a2)
        self.server("ax", a1, plain)
        got = self.found(self.make("power_feeds"))
        self.assertEqual(got["aa"], ("failed", "feed-a1, feed-a2 are all side A"))
        self.assertEqual(got["ax"][0], "passed")

    def test_an_outlet_of_a_pdu_with_two_inlets_must_name_its_own(self):
        a, b = self.pdu("a"), self.pdu("b")
        PowerPort.objects.create(device=a, name="in2")
        srv = self.server("s", a, b)
        rule = self.make("power_feeds")
        self.assertEqual(self.found(rule)["s"][0], "unknown")
        outlet = PowerOutlet.objects.get(device=a)
        outlet.power_port = a.power_ports.get(name="in")
        outlet.save()
        self.assertEqual(self.found(rule)["s"][0], "passed")
        self.assertEqual(srv.power_ports.count(), 2)

    def test_side_over_the_api(self):
        self.login("p", ["powerfeed", "powerpanel"], ["view", "add", "change"])
        r = self.client.post("/api/power-feeds/", {
            "name": "F", "power_panel_id": str(self.dc.pk), "side": "B"}, format="json")
        self.assertEqual((r.status_code, r.json()["side"]), (201, "B"))
        self.client.post("/api/power-feeds/", {
            "name": "G", "power_panel_id": str(self.dc.pk)}, format="json")
        rows = self.client.get("/api/power-feeds/?side=B").json()["results"]
        self.assertEqual([x["name"] for x in rows], ["F"])
        bad = self.client.patch(f"/api/power-feeds/{r.json()['id']}/", {"side": "C"},
                                format="json")
        self.assertEqual(bad.status_code, 400)


class SinglePointTests(_Base):
    def depend(self, down, *ups, group=""):
        for up in ups:
            DeviceDependency.objects.create(
                tenant=self.tenant, upstream=up, downstream=down, redundancy_group=group)

    def site(self, *cores, group=""):
        for i in range(4):
            self.depend(self.device(f"a{i}"), *cores, group=group)

    def test_one_core_two_routers(self):
        """The routers back each other; the core behind them is alone."""
        r1, r2, core = (self.device(n) for n in ("r1", "r2", "core"))
        self.depend(core, r1, r2, group="wan")
        self.site(core)
        got = self.found(self.make("single_point", ("site",)))
        self.assertEqual(got["AMS"], ("failed", "Goes down with core"))
        self.assertEqual(got["LON"], ("unknown", "No device dependencies recorded"))

    def test_two_cores_pass(self):
        self.site(self.device("c1"), self.device("c2"), group="core")
        self.assertEqual(self.found(self.make("single_point", ("site",)))["AMS"],
                         ("passed", "No single device takes the site down"))

    def test_too_few_recorded_is_unknown(self):
        self.site(self.device("core"))
        for i in range(8):
            self.device(f"free{i}")
        self.assertEqual(self.found(self.make("single_point", ("site",)))["AMS"],
                         ("unknown", "Dependencies recorded for 5 of 13 devices"))

    def test_a_device_at_another_site(self):
        self.site(self.device("hq", site=self.lon))
        self.assertEqual(self.found(self.make("single_point", ("site",)))["AMS"],
                         ("failed", "Goes down with hq"))


class ReadingTests(_Base):
    """Three states in every count and list, and names only for those who may
    view them."""

    def setUp(self):
        super().setUp()
        self.d1 = self.switch("d1", self.dist, site=self.lon)
        self.bad, self.dark, self.good = (self.switch(n) for n in ("bad", "dark", "good"))
        d2 = self.switch("d2", self.dist)
        self.uplink(self.bad, self.d1, 1)
        self.uplink(self.good, self.d1, 1)
        self.uplink(self.good, d2, 2)
        self.rule = self.make(severity="critical")
        self.run_now()

    def run_now(self):
        runs.run_checks(self.tenant.pk)

    def results(self, state):
        return self.client.get(
            f"/api/compliance-rules/{self.rule.pk}/results/?state={state}").json()

    def test_summary_and_lists(self):
        body = self.client.get("/api/compliance/summary/").json()
        row = body["rules"][0]
        self.assertEqual((row["violations"], row["unknown"]), (1, 1))
        self.assertEqual(body["totals"]["unknown"], 0)  # it fails for one
        v = self.client.get("/api/compliance/evaluate/").json()["violations"]
        self.assertEqual([(x["object_repr"], x["detail"], x["link"]) for x in v], [
            ("bad", "1 uplink (d1), needs 2", f"/topology/map?device={self.bad.pk}")])
        for state, name in (("failed", "bad"), ("unknown", "dark"), ("passed", "good")):
            got = self.results(state)
            self.assertEqual(got["counts"], {"failed": 1, "unknown": 1, "passed": 1})
            self.assertEqual([x["object_repr"] for x in got["results"]], [name])

    def test_only_unknown_is_not_passing(self):
        self.bad.delete()
        totals = self.client.get("/api/compliance/summary/").json()["totals"]
        self.assertEqual((totals["passing"], totals["failing"], totals["unknown"]), (0, 0, 1))

    def test_device_page(self):
        def page(d):
            return self.client.get(f"/api/compliance/devices/{d.pk}/").json()

        self.assertEqual(page(self.bad)["violations"][0]["detail"], "1 uplink (d1), needs 2")
        self.assertEqual(page(self.bad)["unknown"], [])
        self.assertEqual(page(self.dark)["unknown"], [{
            "rule_id": str(self.rule.pk), "rule_name": "uplinks", "check_type": "uplinks",
            "detail": "No network cables recorded"}])
        self.assertEqual(evaluate_for_object(self.tenant, "device", self.dark), [])

    def test_site_limited_reader(self):
        """Sees their own site's rows, and not the name of a device elsewhere."""
        self.login("ams", ["compliancerule", "device"], ["view"], sites=[self.ams])
        self.assertEqual(self.results("failed")["results"][0]["detail"],
                         "1 uplink ((restricted)), needs 2")
        page = self.client.get(f"/api/compliance/devices/{self.bad.pk}/").json()
        self.assertNotIn("(d1", str(page))
        self.assertNotIn("(d1", str(self.client.get("/api/compliance/evaluate/").json()))
        self.login("lon", ["compliancerule", "device"], ["view"], sites=[self.lon])
        got = self.results("failed")
        self.assertEqual((got["counts"], got["results"]),
                         ({"failed": 0, "unknown": 0, "passed": 0}, []))

    def test_other_tenant(self):
        other = self.new_tenant("other")
        self.login("them", ["compliancerule", "device"], ["view"], tenant=other)
        r = self.client.get(f"/api/compliance-rules/{self.rule.pk}/results/")
        self.assertEqual(r.status_code, 404)
        self.assertIsNone(self.client.post(RUN).json()["run"])
        self.assertFalse(ComplianceRun.objects.filter(tenant=other).exists())

    def test_unknown_keeps_an_acknowledgement_passing_clears_it(self):
        for d in (self.bad, self.dark):
            ComplianceTriage.objects.create(
                tenant=self.tenant, rule=self.rule, object_type="device", object_id=d.pk,
                acknowledged_at=timezone.now(), acknowledged_by=self.user)
        evaluate(self.tenant)
        self.assertEqual(ComplianceTriage.objects.count(), 2)
        self.uplink(self.bad, self.switch("d3", self.dist), 2)
        self.run_now()
        evaluate(self.tenant)
        self.assertEqual([t.object_id for t in ComplianceTriage.objects.all()], [self.dark.pk])

    def test_a_changed_rule_waits_for_its_next_run(self):
        self.client.patch(f"/api/compliance-rules/{self.rule.pk}/", {"min_count": 1},
                          format="json")
        row = self.client.get("/api/compliance/summary/").json()["rules"][0]
        self.assertEqual((row["not_checked"], row["violations"]),
                         ("Waiting for the first check", 0))
        self.assertEqual(self.results("failed")["count"], 0)
        self.run_now()
        self.assertEqual(self.results("passed")["counts"]["passed"], 2)
        # A new name changes nothing the results hang on.
        self.client.patch(f"/api/compliance-rules/{self.rule.pk}/", {"name": "N"},
                          format="json")
        self.assertEqual(self.results("passed")["counts"]["passed"], 2)

    def test_preview_judges_without_storing(self):
        before = ComplianceResult.objects.count()
        r = self.client.post("/api/compliance-rules/preview/", {
            "object_types": ["device"], "check_type": "uplinks", "min_count": 2,
            "uplink_roles": [str(self.dist.pk)], "scope": self.rule.scope}, format="json")
        self.assertEqual(r.status_code, 200, r.content)
        got = r.json()["by_type"]["device"]
        self.assertEqual((got["in_scope"], got["failing"], got["unknown"]), (3, 1, 1))
        self.assertEqual(ComplianceResult.objects.count(), before)

    def test_deleted_role_is_broken(self):
        self.dist.delete()
        row = self.client.get("/api/compliance/summary/").json()["rules"][0]
        self.assertEqual(row["error"], "A referenced device role no longer exists.")


class RuleApiTests(_Base):
    def post(self, **kw):
        return self.client.post("/api/compliance-rules/", {
            "name": "r", "object_types": ["device"], "check_type": "uplinks",
            "uplink_roles": [str(self.dist.pk)], **kw}, format="json")

    def test_saves_with_two_as_default(self):
        self.login("rules", ["compliancerule", "devicerole"], ["view", "add"])
        r = self.post()
        self.assertEqual(r.status_code, 201, r.content)
        self.assertEqual(r.json()["min_count"], 2)
        self.assertEqual(r.json()["refs"][str(self.dist.pk)]["name"], "Distribution")

    def test_refusals(self):
        other = DeviceRole.objects.create(
            tenant=self.new_tenant("other"), name="X", slug="x")
        for key, kw in (
            ("uplink_roles", {"uplink_roles": []}),
            ("uplink_roles", {"uplink_roles": [str(other.pk)]}),
            ("uplink_roles", {"uplink_roles": ["nope"]}),
            ("min_count", {"min_count": 0}),
            ("object_types", {"object_types": ["prefix"]}),
            ("object_types", {"check_type": "single_point"}),
        ):
            with self.subTest(kw=kw):
                r = self.post(**kw)
                self.assertEqual(r.status_code, 400)
                self.assertIn(key, r.json())

    def test_other_checks_keep_neither(self):
        r = self.post(check_type="power_feeds", min_count=3)
        self.assertEqual((r.json()["min_count"], r.json()["uplink_roles"]), (None, []))


class RunTests(_Base):
    def setUp(self):
        super().setUp()
        self.rule = self.make()
        self.switch("sw")

    def request(self):
        with self.captureOnCommitCallbacks(execute=True):
            return runs.request_run(self.tenant.pk)

    def job(self):
        """The queued job's arguments."""
        return self.queue.enqueue.call_args.args[1:]

    def row(self):
        return ComplianceRun.objects.get(tenant=self.tenant)

    def test_one_at_a_time(self):
        self.request()
        self.request()
        self.assertEqual(self.queue.enqueue.call_count, 1)
        tenant, token = self.job()
        real = runs.run_checks

        def during(*args):
            self.assertEqual(self.row().status, "running")
            self.request()  # asked for while it works
            return real(*args)

        with mock.patch.object(runs, "run_checks", side_effect=during), \
                self.captureOnCommitCallbacks(execute=True):
            runs.run_job(tenant, token)
        # Another follows, and only one.
        self.assertEqual((self.row().status, self.queue.enqueue.call_count), ("queued", 2))
        with self.captureOnCommitCallbacks(execute=True):
            runs.run_job(*self.job())
        self.assertEqual((self.row().status, self.queue.enqueue.call_count), ("ok", 2))
        self.assertEqual(self.rule.results.count(), 1)

    def test_a_job_that_lost_its_turn_does_nothing(self):
        self.request()
        old = self.job()
        ComplianceRun.objects.update(requested_at=timezone.now() - timedelta(hours=2))
        self.request()
        runs.run_job(*old)
        self.assertEqual(self.row().status, "queued")
        self.assertFalse(self.rule.results.exists())

    def test_a_dead_run_reads_as_failed_and_gives_way(self):
        self.request()
        ComplianceRun.objects.update(
            status="running", beat_at=timezone.now() - timedelta(hours=1))
        run = self.client.get(RUN).json()["run"]
        self.assertEqual((run["status"], run["error"]), ("failed", runs.STOPPED))
        old = self.row().token
        self.assertEqual(self.client.post(RUN).json()["run"]["status"], "queued")
        with self.assertRaises(runs.Superseded):
            runs.run_checks(self.tenant.pk, old)
        self.assertFalse(self.rule.results.exists())

    def test_a_crash_is_recorded(self):
        self.request()
        with mock.patch.object(runs, "run_checks", side_effect=RuntimeError("secret")):
            runs.run_job(*self.job())
        self.assertEqual(self.row().status, "failed")
        self.assertNotIn("secret", self.row().error)

    def test_no_queue(self):
        self.queue.enqueue.side_effect = ConnectionError
        self.request()
        self.assertEqual(self.row().status, "failed")

    def test_only_with_a_connection_rule(self):
        self.rule.enabled = False
        self.rule.save()
        self.assertFalse(self.request())
        self.assertIsNone(self.client.get(RUN).json()["run"])
        self.assertEqual(runs.request_all(), 0)

    def test_saving_a_rule_asks_for_a_run(self):
        with self.captureOnCommitCallbacks(execute=True):
            self.client.patch(f"/api/compliance-rules/{self.rule.pk}/", {"min_count": 3},
                              format="json")
        self.assertEqual(self.queue.enqueue.call_count, 1)

    def test_results_follow_the_objects(self):
        runs.run_checks(self.tenant.pk)
        kept = self.rule.results.get()
        sw2 = self.switch("sw2")
        runs.run_checks(self.tenant.pk)
        self.assertEqual(self.rule.results.count(), 2)
        self.assertTrue(self.rule.results.filter(pk=kept.pk).exists())
        sw2.role = self.dist
        sw2.save()
        runs.run_checks(self.tenant.pk)
        self.assertEqual(self.rule.results.get().pk, kept.pk)


class PackTests(_Base):
    def setUp(self):
        super().setUp()
        self.say(self.access, self.dist)

    def rows(self):
        return {x["key"]: x for x in self.client.get(
            "/api/compliance/packs/data-quality/").json()["rules"]}

    def test_offered_unticked(self):
        rows = self.rows()
        self.assertFalse(rows["switch-uplinks"]["suggested"])
        self.assertTrue(rows["device-site"]["suggested"])
        self.assertIsNone(rows["switch-uplinks"]["error"])
        # Not an update to a tenant that has the rest.
        self.add([r.key for r in packs.DATA_QUALITY.rules if r.suggested])
        self.assertEqual(
            self.client.get("/api/compliance/packs/").json()["packs"][0]["updates"], 0)

    def test_needs_the_roles(self):
        self.dist.delete()
        self.assertEqual(self.rows()["switch-uplinks"]["error"],
                         "No distribution or core switch role")

    def test_adds_with_the_tenants_roles(self):
        self.add(["switch-uplinks", "device-power"])
        rule = self.rule("switch-uplinks")
        self.assertEqual((rule.min_count, rule.uplink_roles), (2, [str(self.dist.pk)]))
        one = self.device("one")
        PowerPort.objects.create(device=one, name="1")
        two = self.device("two")
        for n in "12":
            PowerPort.objects.create(device=two, name=n)
        self.assertEqual(list(self.found(self.rule("device-power"))), ["two"])
