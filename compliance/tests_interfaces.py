"""Rules on the interfaces of a host and their addresses (#616)."""
from __future__ import annotations

from datetime import timedelta
from unittest import mock

from django.contrib.auth.models import User
from django.db import connection
from django.utils import timezone

from api.models import (
    VLAN,
    VRF,
    Cable,
    CableTermination,
    Cluster,
    ClusterType,
    Device,
    DeviceRole,
    Interface,
    IPAddress,
    Prefix,
    Status,
    VirtualMachine,
    VMInterface,
)
from auth_api.models import ObjectPermission
from core.models import Tag
from monitoring.models import CheckState, CheckTemplate, DeviceSnmp, StateTransition
from monitoring.snmp_poll import persist_snmp_result

from . import auto_tags, interfaces
from .engine import preview_rule
from .models import AutomaticTag, TagCheckDue, TagRule
from .tests_installed import Base as InstalledBase


class Base(InstalledBase):
    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()
        cls.v10, cls.v20 = (VLAN.objects.create(
            tenant=cls.tenant, vlan_id=n, name=f"V{n}", site=cls.hq) for n in (10, 20))
        cls.core = DeviceRole.objects.create(tenant=cls.tenant, name="Core", slug="core")
        cls.port_ = {}
        for host in (cls.pc, cls.srv, cls.old):
            for n in (1, 2):
                cls.port_[host.name, n] = Interface.objects.create(
                    device=host, name=f"Gi1/0/{n}", speed="1G", mode="access")
        # "never" has another kind of name.
        cls.port_["never", 1] = Interface.objects.create(device=cls.never, name="eth0")

    def port(self, host, n=1, **values):
        row = self.port_[host.name, n]
        Interface.objects.filter(pk=row.pk).update(**values)
        return row

    def poll(self, host, reachable=True, **links):
        """``one="up"`` is Gi1/0/1."""
        n = {"one": "Gi1/0/1", "two": "Gi1/0/2"}
        return persist_snmp_result(self.tenant, None, {"reachable": reachable, "interfaces": [
            {"name": n[k], "descr": n[k], "oper_status": v, "admin_status": "up", "index": k}
            for k, v in links.items()]}, device=host)

    def cable(self, a, b, **kw):
        cable = Cable.objects.create(tenant=self.tenant, **kw)
        for end, i in (("A", a), ("B", b)):
            CableTermination.objects.create(cable=cable, end=end, interface=i)
        return cable

    def address(self, port, ip="10.0.10.5", state=None):
        prefix, _ = Prefix.objects.get_or_create(tenant=self.tenant, cidr="10.0.0.0/16")
        row = IPAddress.objects.create(tenant=self.tenant, prefix=prefix, ip_address=ip,
                                       assigned_interface=port)
        for s in state or ():
            self.state(row, s)
        return row

    def state(self, ip, status):
        n = CheckTemplate.objects.count()
        return CheckState.objects.create(
            tenant=self.tenant, target_ip=ip, status=status, kind="icmp",
            template=CheckTemplate.objects.create(
                tenant=self.tenant, name=f"c{n}", slug=f"c{n}", kind="icmp"))

    def asks(self, negated=False, **match):
        return self.has("interface", negated, **match)

    def result(self, negated=False, **match):
        """``(names that fail, how many are not checked)``."""
        clean, problem = interfaces.SUBJECT.clean(match)
        self.assertIsNone(problem)
        return self.judge(self.rule(self.has("interface", negated, **clean)))

    def failing(self, negated=False, **match):
        got, unknown = self.result(negated, **match)
        return sorted(got), unknown


class PartTests(Base):
    def test_name(self):
        self.assertEqual(self.failing(names=["Gi1/0/1"]), (["never"], 0))
        self.assertEqual(self.failing(names=["gi1/*"]), (["never"], 0))
        self.assertEqual(self.failing(True, names=["eth*"]), (["never"], 0))

    def test_link(self):
        self.poll(self.pc, one="up", two="down")
        self.poll(self.srv, one="down", two="up")
        # "never" has no such name, "old" was not polled.
        failing, unknown = self.result(names=["Gi1/0/1"], link="up")
        self.assertEqual(unknown, 1)
        self.assertEqual(failing, {
            "srv": "Gi1/0/1: link down",
            "never": "No interface named Gi1/0/1 with link up"})
        self.poll(self.srv, reachable=False)
        self.assertEqual(self.failing(names=["Gi1/0/1"], link="up"), (["never"], 2))

    def test_all_parts_are_about_the_same_interface(self):
        self.poll(self.pc, one="up", two="down")
        self.port(self.pc, 1, vlan=self.v20)
        self.port(self.pc, 2, vlan=self.v10)
        for host in (self.srv, self.old, self.never):
            host.delete()
        self.assertEqual(self.failing(link="up", vlans=[10]), (["pc"], 0))
        self.assertEqual(self.failing(link="up", vlans=[20]), ([], 0))

    def test_vlan(self):
        self.port(self.pc, vlan=self.v10)
        self.port(self.srv).tagged_vlans.add(self.v10)
        self.port(self.old, mode="tagged-all")
        self.assertEqual(self.failing(vlans=[10]), (["never"], 0))
        self.assertEqual(self.failing(vlans=[10], vlan_as="untagged"),
                         (["never", "old", "srv"], 0))
        self.assertEqual(self.failing(vlans=[10], vlan_as="tagged"), (["never", "pc"], 0))
        self.assertEqual(self.failing(vlan_refs=[str(self.v20.pk)]), (["never", "pc", "srv"], 0))

    def test_what_is_documented(self):
        vrf = VRF.objects.create(tenant=self.tenant, name="Red")
        lag = Interface.objects.create(device=self.pc, name="Po1", type="lag")
        self.port(self.pc, enabled=False, speed="10G", mode="tagged", vrf=vrf, lag=lag,
                  type="10gbase-x-sfpp")
        rest = ["never", "old", "srv"]
        for match in ({"enabled": False}, {"speeds": ["10 Gbps"]}, {"mode": "tagged"},
                      {"vrfs": [str(vrf.pk)]}, {"lag": True}, {"types": ["10gbase-x-sfpp"]}):
            self.assertEqual(self.failing(**match), (rest, 0), match)

    def test_speed_however_it_is_written(self):
        for text in ("10G", "10 Gbps", "10Gbit/s", "10000 Mbps", "10000000", "10.0g"):
            self.port(self.pc, speed=text)
            self.assertNotIn("pc", self.failing(speeds=["10G"])[0], text)
        for text in ("1G", "100G", "10M", "210G", "10 Gbps x2", ""):
            self.port(self.pc, speed=text)
            self.assertIn("pc", self.failing(speeds=["10G"])[0], text)
        self.assertEqual([interfaces._speed(v) for v in ("2.5G", "100 Mbps", "fast")],
                         ["2.5G", "100M", None])

    def test_cable_and_role(self):
        Device.objects.filter(pk=self.srv.pk).update(role=self.core)
        self.cable(self.port(self.pc), self.port(self.srv))
        self.port(self.old, mark_connected=True)
        self.assertEqual(self.failing(names=["Gi1/0/1"], cable=True), (["never"], 0))
        self.assertEqual(self.failing(peer_roles=[str(self.core.pk)]),
                         (["never", "old", "srv"], 0))

    def test_a_planned_cable_is_none(self):
        self.cable(self.port(self.pc), self.port(self.srv), status=Status.objects.create(
            tenant=self.tenant, name="Planned", slug="planned", is_planned=True))
        self.assertEqual(self.failing(cable=True), (["never", "old", "pc", "srv"], 0))

    def test_address(self):
        self.address(self.port(self.pc), "10.0.10.5", ["up"])
        self.address(self.port(self.srv), "10.0.20.5", ["up", "down"])
        self.address(self.port(self.old), "10.0.10.6")
        self.assertEqual(self.failing(addresses=["10.0.10.0/24"]), (["never", "srv"], 0))
        self.assertEqual(self.failing(addresses=["10.0.10.5"]), (["never", "old", "srv"], 0))
        # One nobody checks is neither up nor down.
        self.assertEqual(self.failing(address_state="up"), (["never", "srv"], 1))
        self.assertEqual(self.failing(address_state="down"), (["never", "pc"], 1))
        self.assertEqual(self.failing(addresses=["10.0.10.0/24"], address_state="up"),
                         (["never", "srv"], 1))

    def test_the_parts_of_an_address_are_about_one(self):
        port = self.port(self.pc)
        self.address(port, "10.0.10.5", ["down"])
        self.address(port, "10.0.20.5", ["up"])
        self.assertIn("pc", self.failing(addresses=["10.0.10.0/24"], address_state="up")[0])

    def test_the_state_is_the_one_its_page_shows(self):
        from monitoring.rollup import worst_status

        port = self.port(self.pc)
        for i, states in enumerate((["up"], ["down"], ["stale"], ["up", "degraded"],
                                    ["unknown", "up"], ["degraded", "down"], ["skipped"], [],
                                    ["unknown", "degraded"], ["skipped", "up"])):
            ip = self.address(port, f"10.0.30.{i + 1}", states)
            got = IPAddress.objects.annotate(s=interfaces.address_state()).get(pk=ip.pk).s
            want = {"stale": "down", "unknown": "", "skipped": "", None: ""}
            worst = worst_status(states) if states else None
            self.assertEqual(got, want.get(worst, worst), states)

    def test_a_virtual_machine(self):
        kind = ClusterType.objects.create(tenant=self.tenant, name="K", slug="k")
        cluster = Cluster.objects.create(tenant=self.tenant, name="C", type=kind)
        for name, vlan in (("a", self.v10), ("b", self.v20)):
            vm = VirtualMachine.objects.create(tenant=self.tenant, name=name, cluster=cluster,
                                               site=self.hq)
            VMInterface.objects.create(vm=vm, name="eth0", vlan=vlan)
        got = self.judge(self.rule(self.asks(names=["eth0"], vlans=[10]),
                                   object_types=["virtualmachine"]))
        self.assertEqual(got, ({"b": "eth0: not in VLAN 10"}, 0))


class CountTests(Base):
    def test_at_least(self):
        self.poll(self.pc, one="up", two="up")
        self.poll(self.srv, one="up", two="down")
        failing, unknown = self.result(at_least=2, link="up")
        self.assertEqual(failing["srv"], "1 of 2: Gi1/0/1")
        # One interface can never be two.
        self.assertEqual((sorted(failing), unknown), (["never", "srv"], 1))

    def test_a_sure_number_does_not_need_the_rest(self):
        self.poll(self.old, one="up")   # the other one is not known
        self.assertNotIn("old", self.failing(link="up")[0])
        got = self.judge(self.rule(self.asks(at_least=2, link="up")))
        self.assertNotIn("old", got[0])
        self.assertEqual(got[1], 4 - len(got[0]))

    def test_none(self):
        self.poll(self.pc, one="up", two="down")
        self.poll(self.srv, one="down", two="down")
        failing, unknown = self.result(True, link="up")
        self.assertEqual((failing, unknown), ({"pc": "Gi1/0/1"}, 2))

    def test_every(self):
        self.poll(self.pc, one="up", two="up")
        self.poll(self.srv, one="up", two="down")
        self.poll(self.old, one="up")
        failing, unknown = self.result(names=["Gi1/0/*"], must={"link": "up"})
        self.assertEqual(failing, {"srv": "Gi1/0/2: link down"})
        # "old" has one nobody knows of, "never" has none of that name.
        self.assertEqual(unknown, 2)

    def test_every_one_that_is_must_be(self):
        """Which ones are meant can be unknown too."""
        self.port(self.pc, 1, vlan=self.v10)
        self.poll(self.pc, one="up", two="down")
        for host in (self.srv, self.never):
            host.delete()
        self.assertEqual(self.failing(link="up", must={"vlans": [10]}), ([], 1))
        self.assertEqual(self.failing(link="up", must={"vlans": [20]}), (["pc"], 1))


class FormTests(Base):
    def post(self, condition, url="", **kw):
        return self.client.post(self.URL + url, {
            "name": "Ports", "object_types": ["device"], "check_type": "expression",
            "condition": condition, **kw}, format="json")

    def test_saved_as_it_is_understood(self):
        self.login(self.su)
        r = self.post(self.asks(names="Gi1/0/1", link="up", vlans="10", speeds=["10 Gbps"]))
        self.assertEqual(r.status_code, 201, r.content)
        self.assertEqual(r.json()["condition"]["match"], {
            "names": ["Gi1/0/1"], "link": "up", "vlans": [10], "speeds": ["10G"]})

    def test_what_is_refused(self):
        self.login(self.su)
        for match, why in (
            ({}, "Say which interface."),
            ({"vlans": [5000]}, "VLAN: A VLAN is a number from 1 to 4094."),
            ({"vlan_as": "tagged"}, "Tagging: Say which VLAN."),
            ({"addresses": ["10.0.0.300"]},
             "IP address: An address or a prefix, such as 10.0.10.0/24."),
            ({"colour": "red"}, "An interface has no colour."),
            ({"names": ["x"], "must": {}}, "Say what every one of them must have."),
            ({"names": ["x"], "at_least": 0}, "A number from 1 to 1000."),
            ({"names": ["x"], "at_least": 2, "must": {"link": "up"}},
             "Every one, or a number of them. Not both."),
            ({"types": ["warp"]}, "Type: Not one of the types."),
        ):
            r = self.post(self.asks(**match))
            self.assertEqual(r.status_code, 400, match)
            self.assertIn(why, str(r.json()), match)

    def test_a_virtual_machine_has_no_cable(self):
        self.login(self.su)
        r = self.post(self.asks(names=["x"], must={"cable": True}),
                      object_types=["device", "virtualmachine"])
        self.assertIn("virtual machine has no cable", str(r.json()))

    def test_a_vlan_of_another_tenant(self):
        self.login(self.su)
        theirs = VLAN.objects.create(tenant=self.other, vlan_id=10, name="theirs")
        for match in ({"vlan_refs": [str(theirs.pk)]},
                      {"names": ["x"], "must": {"vlan_refs": [str(theirs.pk)]}}):
            r = self.post(self.asks(**match))
            self.assertEqual(r.status_code, 400)
            self.assertIn("Not one of this tenant's VLANs.", str(r.json()))

    def person(self, *types, site=None):
        user = User.objects.create_user(f"u{User.objects.count()}", password="x")
        for t in types:
            p = ObjectPermission.objects.create(
                name=f"{user}-{t}", object_types=[t],
                actions=["view", "add", "change"])
            p.tenants.add(self.tenant)
            p.users.add(user)
            if site:
                p.sites.add(site)
        self.login(user)
        return user

    def test_only_for_who_may_see_interfaces(self):
        self.person("compliancerule", "device")
        r = self.post(self.asks(names=["x"]))
        self.assertIn("You can't view interfaces on hosts", str(r.json()))
        fields = self.client.get("/api/compliance/fields/?object_types=device").json()["fields"]
        self.assertNotIn("interface", [f["key"] for f in fields])
        self.person("compliancerule", "device", "interface")
        self.assertEqual(self.post(self.asks(names=["x"])).status_code, 201)
        r = self.post(self.asks(address_state="up"))
        self.assertIn("You can't view IP addresses on hosts", str(r.json()))

    def test_the_preview_only_counts_the_hosts_of_its_reader(self):
        Device.objects.filter(pk__in=[self.srv.pk, self.never.pk]).update(site=self.far)
        self.person("compliancerule", "device", "interface", site=self.hq)
        self.poll(self.pc, one="down")
        r = self.post(self.asks(names=["Gi1/0/1"], link="up"), "preview/")
        got = r.json()["by_type"]["device"]
        self.assertEqual((got["in_scope"], got["failing"], got["unknown"]), (2, 1, 1))
        self.assertEqual([s["repr"] for s in got["sample"]], ["pc"])
        self.assertNotIn("srv", r.content.decode())
        self.assertEqual(got["notes"], ["Links as polled by SNMP 0 minutes ago."])

    def test_the_preview_says_what_fits_nothing(self):
        self.login(self.su)
        r = self.post(self.asks(names=["Gi1/0/4*"], must={"link": "up"}), "preview/")
        got = r.json()["by_type"]["device"]
        self.assertEqual((got["failing"], got["unknown"]), (0, 4))
        self.assertEqual(got["notes"], [
            "4 devices have no interface named Gi1/0/4*.",
            "No device was polled by SNMP lately, so no link is known."])

    def test_the_form_gets_its_parts_and_names(self):
        self.login(self.su)
        fields = {f["key"]: f for f in self.client.get(
            "/api/compliance/fields/?object_types=device").json()["fields"]}
        keys = [p["key"] for p in fields["interface"]["parts"]]
        self.assertEqual(keys[:4], ["names", "link", "cable", "vlans"])
        self.assertTrue(fields["interface"]["many"])
        # An interface of a virtual machine has no cable to ask for.
        vm = next(f for f in self.client.get(
            "/api/compliance/fields/?object_types=device,virtualmachine").json()["fields"]
            if f["key"] == "interface")
        self.assertNotIn("cable", [p["key"] for p in vm["parts"]])
        vlans = self.client.get("/api/vlans/?picker=1").json()["results"]
        self.assertIn("site", vlans[0])
        r = self.client.post("/api/compliance/installed/", {
            "object_types": ["device"], "field": "interface", "search": "gi"}, format="json")
        self.assertEqual(r.json()["results"], [
            {"value": "Gi1/0/1", "hosts": 3}, {"value": "Gi1/0/2", "hosts": 3}])

    def test_why_nobody_can_tell(self):
        self.poll(self.pc, reachable=False)
        self.poll(self.srv, two="up")
        self.poll(self.old, one="up")
        DeviceSnmp.objects.filter(device=self.old).update(
            polled_at=timezone.now() - timedelta(hours=5))
        node = self.asks(names=["Gi1/0/1"], link="up")
        hosts = [d.pk for d in (self.pc, self.srv, self.old, self.never)]
        got = interfaces.why_not(self.tenant, "device", node, hosts)
        self.assertEqual(got, {
            self.pc.pk: "The last SNMP poll failed",
            self.srv.pk: "Not in the last SNMP poll: Gi1/0/1",
            self.old.pk: "Last polled by SNMP 5 hours ago"})

    def test_a_deleted_vlan_breaks_the_rule(self):
        rule = self.rule(self.asks(vlan_refs=[str(self.v20.pk)]))
        self.v20.delete()
        got = preview_rule(self.tenant, rule, lambda _t, qs: qs)
        self.assertEqual(got["error"], "A referenced VLAN no longer exists.")


class TagTests(Base):
    def setUp(self):
        patcher = mock.patch("django_rq.get_queue")
        self.queue = patcher.start().return_value
        self.addCleanup(patcher.stop)
        self.red = Tag.objects.create(tenant=self.tenant, name="Red", slug="red")
        self.login(self.su)

    def make(self, node):
        r = self.client.post("/api/tag-rules/", {
            "name": "Up", "object_types": ["device"], "condition": node,
            "steps": [{"tag_ids": [self.red.pk]}]}, format="json")
        self.assertEqual(r.status_code, 201, r.content)
        auto_tags.run_rule("tagrule", r.json()["id"])
        TagCheckDue.objects.all().delete()
        return TagRule.objects.get(pk=r.json()["id"])

    def tagged(self):
        return sorted(AutomaticTag.objects.values_list("device__name", flat=True))

    def due(self, change):
        connection._tags_due = connection._interfaces_due = None   # of setUp's transaction
        with self.captureOnCommitCallbacks(execute=True):
            change()
        ids = set(TagCheckDue.objects.values_list("object_id", flat=True))
        TagCheckDue.objects.all().delete()
        return sorted(Device.objects.filter(pk__in=ids).values_list("name", flat=True))

    def test_the_tag_stays_while_nobody_knows(self):
        self.poll(self.pc, one="up")
        rule = self.make(self.asks(names=["Gi1/0/1"], link="up"))
        self.assertEqual(self.tagged(), ["pc"])
        self.poll(self.pc, reachable=False)
        auto_tags.run(self.tenant.pk, rules=[rule])
        self.assertEqual(self.tagged(), ["pc"])
        self.poll(self.pc, one="down")
        auto_tags.run(self.tenant.pk, rules=[rule])
        self.assertEqual(self.tagged(), [])

    def test_what_asks_for_a_new_check(self):
        self.make(self.asks(names=["Gi1/0/1"], link="up", vlans=[10]))
        pc, srv = self.port_["pc", 1], self.port_["srv", 1]
        pc.description = "x"
        self.assertEqual(self.due(pc.save), ["pc"])
        self.assertEqual(self.due(lambda: pc.tagged_vlans.add(self.v10)), ["pc"])
        self.assertEqual(self.due(lambda: self.cable(pc, srv)), ["pc", "srv"])
        self.assertEqual(self.due(lambda: Cable.objects.all().delete()), ["pc", "srv"])
        self.assertEqual(self.due(lambda: self.poll(self.srv, one="up")), ["srv"])
        # A poll that changes nothing asks for nothing.
        self.assertEqual(self.due(lambda: self.poll(self.srv, one="up")), [])
        ip = self.address(pc)
        ip.assigned_interface = srv
        self.assertEqual(self.due(ip.save), ["pc", "srv"])
        self.assertEqual(self.due(lambda: interfaces.states_changed(
            [StateTransition(tenant=self.tenant, target_ip=ip)])), ["srv"])
        self.assertEqual(self.due(self.port_["old", 2].delete), ["old"])
        self.assertEqual(self.due(self.old.delete), [])

    def test_nothing_where_no_rule_asks(self):
        self.make(self.has(names=["TeamViewer*"]))
        self.assertEqual(self.due(self.port_["pc", 1].save), [])
        self.assertEqual(self.due(lambda: self.poll(self.srv, one="up")), [])

    def test_the_preview_and_the_hosts_page(self):
        self.poll(self.pc, one="up")
        body = {"name": "Up", "object_types": ["device"],
                "condition": self.asks(names=["Gi1/0/1"], link="up"),
                "steps": [{"tag_ids": [self.red.pk]}]}
        r = self.client.post("/api/tag-rules/preview/", body, format="json").json()
        self.assertEqual((r["tag"], r["not_checked"], r["error"]), (1, 2, None))
        self.assertEqual(r["notes"][0], "1 device has no interface named Gi1/0/1.")
        rule = self.make(body["condition"])
        r = self.client.get(f"/api/tag-rules/{rule.pk}/hosts/?state=not_checked").json()
        self.assertEqual({h["object_repr"]: h["detail"] for h in r["results"]},
                         {"srv": "Never polled by SNMP", "old": "Never polled by SNMP"})
