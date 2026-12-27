"""The tab Work and the line of the badge: whose work, who may read it, queries."""
from __future__ import annotations

from django.db import connection
from django.test.utils import CaptureQueriesContext

from api.models import (
    Cluster,
    ClusterType,
    Device,
    DeviceRole,
    DeviceType,
    Manufacturer,
    Site,
    VirtualMachine,
)
from monitoring.alerts import set_acknowledged
from monitoring.models import WatchedEndpoint
from problems.models import Problem, ProblemRule

from .tests_steps import MIN, Alerts

W = "/api/oncall/work/"
WA = f"{W}alerts/"
NOW = "/api/oncall/current/"


class Work(Alerts):
    """Anna's team is Network; Servers is another one."""

    def setUp(self):
        super().setUp()
        self.north = Site.objects.create(tenant=self.tenant, name="North")
        self.role = DeviceRole.objects.create(tenant=self.tenant, name="Server", slug="server")
        maker = Manufacturer.objects.create(tenant=self.tenant, name="Dell", slug="dell")
        self.model = DeviceType.objects.create(
            tenant=self.tenant, manufacturer=maker, model="R650")
        self.servers = self.team("Servers", handover_mail=False)

    def device(self, name, site=None):
        return Device.objects.create(tenant=self.tenant, name=name, site=site or self.site,
                                     role=self.role, device_type=self.model)

    def on(self, obj, **kw):
        """An alert on an address of a device or virtual machine."""
        field = "assigned_vm" if isinstance(obj, VirtualMachine) else "assigned_device"
        return self.alert(target_ip=self.ip(site=obj.site, **{field: obj}), **kw)

    def rule(self, team, *types, **kw):
        return ProblemRule.objects.create(
            tenant=self.tenant, name=f"{team.name} {types}", team=team, object_types=list(types),
            hours={}, position=ProblemRule.objects.count(), **kw)

    def problem(self, team, obj=None, **kw):
        obj = obj or self.device(f"d{Problem.objects.count()}")
        kw.setdefault("number", Problem.objects.count() + 1)
        return Problem.objects.create(
            tenant=obj.tenant, team=team, team_name=team.name if team else "",
            object_type=obj._meta.model_name, object_id=obj.pk, object_name=obj.name,
            site=obj.site, **kw)

    def member(self, name="anna", contact=None, *grants):
        """An account that is Anna, in the Network team."""
        user = self.person(name, *grants)
        contact = contact or self.anna
        contact.user = user
        contact.save()
        return user

    def titles(self, url=WA):
        return [r["id"] for r in self.get(url)["results"]]


class ListTests(Work):
    def test_sent_or_responsible(self):
        srv, plain = self.device("srv1"), self.device("sw1")
        kind = ClusterType.objects.create(tenant=self.tenant, name="ESXi", slug="esxi")
        vm = VirtualMachine.objects.create(
            tenant=self.tenant, name="vm1", site=self.site, cluster=Cluster.objects.create(
                tenant=self.tenant, name="prod", type=kind))
        sent, theirs, on_vm = self.on(plain), self.on(srv), self.on(vm)
        self.on(self.device("nobodys", self.north))
        self.begin(sent)
        self.rule(self.servers).picks.create(object_type="device", object_id=srv.pk)
        self.rule(self.servers, "virtualmachine")
        got = {r["id"]: r for r in self.get(WA)["results"]}
        self.assertEqual(set(got), {str(a.pk) for a in (sent, theirs, on_vm)})
        self.assertEqual(got[str(sent.pk)]["teams"], [
            {"id": str(self.net.pk), "name": "Network", "color": self.net.color}])
        self.assertEqual(got[str(theirs.pk)]["teams"][0]["name"], "Servers")
        self.assertEqual(got[str(theirs.pk)]["object"],
                         {"object_type": "device", "id": str(srv.pk), "name": "srv1"})
        self.assertEqual(got[str(on_vm.pk)]["object"]["object_type"], "virtualmachine")
        self.assertEqual(self.titles(f"{WA}?team={self.net.pk}"), [str(sent.pk)])
        self.assertEqual(self.get(f"{W}?team={self.servers.pk}")["alerts"], 2)

    def test_only_one_team_answers_for_an_object(self):
        dev = self.device("srv1")
        self.on(dev)
        self.rule(self.net, "device")
        self.rule(self.servers, "device")
        self.assertEqual(self.get(f"{W}?team={self.net.pk}")["alerts"], 1)
        self.assertEqual(self.get(f"{W}?team={self.servers.pk}")["alerts"], 0)

    def test_the_order_and_what_is_over(self):
        old = self.alert(severity="warning", opened_at=self.now - 9 * MIN)
        loud, louder = self.alert(), self.alert(opened_at=self.now - MIN)
        had, over = self.alert(opened_at=self.now - 30 * MIN), self.alert()
        explained = self.alert()
        self.begin(old, loud, louder, had, over, explained)
        set_acknowledged(had, True, contact=self.bo)
        self.resolve(over)
        type(explained).objects.filter(pk=explained.pk).update(notify_state="explained")
        rows = self.get(WA)["results"]
        self.assertEqual([r["id"] for r in rows],
                         [str(a.pk) for a in (louder, loud, old, had)])
        self.assertEqual(rows[-1]["acknowledged_by_name"], "Bo")

    def test_a_watched_host(self):
        end = WatchedEndpoint.objects.create(tenant=self.tenant, host="www.example.com", port=443)
        a = self.alert(target_ip=None, watched_endpoint=end)
        self.begin(a)
        got = self.get(WA)["results"][0]
        self.assertEqual((got["where"], got["object"]), ("www.example.com:443", None))

    def test_the_default_is_the_own_teams(self):
        self.problem(self.net)
        self.problem(self.servers)
        self.problem(None)
        self.assertEqual(self.get(W)["problems"], 3)  # the administrator is in none
        grants = (["oncallteam", "problem", "device"], ["view"], [])
        self.login(self.member("anna", None, grants))
        got = self.get(W)
        self.assertEqual(got["problems"], 1)
        self.assertEqual([(t["name"], t["mine"]) for t in got["teams"]],
                         [("Network", True), ("Servers", False)])
        self.assertEqual(self.get(f"{W}?team=all")["problems"], 3)
        self.assertEqual(self.get(f"{W}?team={self.servers.pk}")["problems"], 1)
        self.get(f"{W}?team=x", 400)


class RightTests(Work):
    def test_being_in_the_team_opens_no_alert(self):
        self.begin(self.alert())
        self.problem(self.net)
        self.login(self.member())
        got = self.get(W)
        self.assertEqual(got["sees"], {"problems": True, "alerts": False})
        self.assertEqual((got["problems"], got["alerts"]), (1, 0))
        self.assertEqual(self.titles(), [])
        self.assertEqual([t["name"] for t in got["teams"]], ["Network"])

    def test_sites(self):
        south, north = self.on(self.device("s")), self.on(self.device("n", self.north))
        self.begin(south, north)
        self.login(self.member("anna", None, (["ipaddress"], ["view"], [self.site])))
        rows = self.get(WA)["results"]
        self.assertEqual([r["id"] for r in rows], [str(south.pk)])
        self.assertEqual(self.get(W)["alerts"], 1)
        # They may view the address, not the device.
        self.assertIsNone(rows[0]["object"])

    def test_the_problems_of_other_teams_take_the_right(self):
        self.problem(self.servers)
        self.login(self.person("viewer", (["oncallteam", "ipaddress"], ["view"], [])))
        got = self.get(f"{W}?team=all")
        self.assertEqual((got["sees"], got["problems"]),
                         ({"problems": False, "alerts": True}, 0))

    def test_nothing_here(self):
        self.begin(self.alert())
        self.login(self.person("uma", (["device"], ["view"], [])))
        got = self.get(W)
        self.assertEqual((got["sees"], got["teams"], got["alerts"]),
                         ({"problems": False, "alerts": False}, [], 0))
        self.assertEqual(self.titles(), [])
        # A team they may not view isn't named, asked for or not.
        self.login(self.person("ips", (["ipaddress"], ["view"], [])))
        self.assertEqual(self.titles(f"{WA}?team={self.net.pk}"), [])

    def test_a_hidden_team_is_not_named(self):
        dev = self.device("srv1")
        a = self.on(dev)
        self.begin(a)
        self.rule(self.servers, "device")
        self.login(self.member("anna", None, (["ipaddress"], ["view"], [])))
        self.assertEqual([t["name"] for t in self.get(WA)["results"][0]["teams"]], ["Network"])

    def test_tenants(self):
        self.begin(self.alert())
        self.problem(self.net)
        self.login(self.admin, self.other)
        for url in (W, f"{W}?team={self.net.pk}", f"{W}?team=all"):
            got = self.get(url)
            self.assertEqual((got["problems"], got["alerts"], got["teams"]), (0, 0, []))
        self.assertEqual(self.titles(f"{WA}?team={self.net.pk}"), [])


class BadgeTests(Work):
    def test_only_the_own_teams(self):
        self.begin(self.alert())
        self.problem(self.net)
        self.problem(self.servers)
        self.assertIsNone(self.get(NOW)["open_work"])
        self.login(self.member("anna", None, (["oncallteam", "ipaddress"], ["view"], [])))
        self.assertEqual(self.get(NOW)["open_work"], {"problems": 1, "alerts": 1})
        Problem.objects.update(status=Problem.SOLVED)
        self.assertEqual(self.get(NOW)["open_work"], {"problems": 0, "alerts": 1})

    def test_the_queries_do_not_grow(self):
        self.rule(self.servers, "device")
        self.login(self.member("anna", None, (
            ["oncallteam", "ipaddress", "device", "problem"], ["view"], [])))
        counts = []
        for more in (2, 12):
            for n in range(more):
                dev = self.device(f"{more}-{n}")
                self.begin(self.on(dev))
                self.on(self.device(f"{more}-{n}b"))
                self.problem(self.net, dev)
            line = []
            for url in (NOW, W, WA, f"{WA}?team=all"):
                self.get(url)
                with CaptureQueriesContext(connection) as q:
                    self.get(url)
                line.append(len(q))
            counts.append(line)
        self.assertEqual(counts[0], counts[1])
        # Every open page asks this each minute.
        self.login(self.person("viewer", (["oncallteam"], ["view"], [])))
        self.get(NOW)
        with CaptureQueriesContext(connection) as q:
            self.get(NOW)
        self.assertLess(len(q), counts[1][0])
