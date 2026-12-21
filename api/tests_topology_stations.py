"""PLC stations on the topology map (#570): by default each station the
caller may view is folded into its controller's card - its modules' cables
end on the controller, a cable between two of its parts is inside the card,
and the card says how many modules it holds. ``collapse_stations=0`` draws
the modules again; every station member still says which station it is in.

Visibility never widens: a station the caller may not view is neither named
nor folded, and a module the caller may not view as a device is neither on
the map nor counted."""

from __future__ import annotations

from django.contrib.auth import get_user_model
from rest_framework.test import APITestCase

from auth_api.models import ObjectPermission, UserProfile
from core.models import Organization, Tenant

from .models import (
    Cable,
    CableTermination,
    Cluster,
    ClusterType,
    Device,
    Interface,
    Site,
    Station,
)

User = get_user_model()


class _Base(APITestCase):
    def setUp(self):
        org = Organization.objects.create(name="Acme", slug="acme")
        self.tenant = Tenant.objects.create(org=org, name="Acme", slug="acme")
        self.site = Site.objects.create(tenant=self.tenant, name="plant")
        self.cpu = self._dev("cpu")
        self.di = self._dev("di")
        self.cp = self._dev("cp")
        self.sw = self._dev("sw")
        self.hmi = self._dev("hmi")
        self.st = Station.objects.create(tenant=self.tenant, name="Line-2", controller=self.cpu)
        for slot, d in ((1, self.cpu), (2, self.di), (3, self.cp)):
            d.station, d.station_slot = self.st, slot
            d.save()
        self._cable(self.cpu, "X1", self.sw, "ge1")
        self._cable(self.cp, "X1", self.sw, "ge2")
        self._cable(self.di, "X1", self.hmi, "eth0")
        # Between two of the station's own parts: inside its card.
        self._cable(self.cpu, "X2", self.cp, "X2")

    def _dev(self, name, site=None, **extra):
        return Device.objects.create(tenant=self.tenant, name=name, site=site or self.site, **extra)

    def _cable(self, a, pa, b, pb):
        ia = Interface.objects.create(device=a, name=pa)
        ib = Interface.objects.create(device=b, name=pb)
        cab = Cable.objects.create(tenant=self.tenant)
        CableTermination.objects.create(cable=cab, end="A", interface=ia)
        CableTermination.objects.create(cable=cab, end="B", interface=ib)

    def _login(self, user):
        self.client.force_login(user)
        session = self.client.session
        session["current_tenant_id"] = str(self.tenant.id)
        session.save()

    def _admin(self):
        self._login(User.objects.create_superuser("admin", "a@example.com", "x"))

    def _member(self, *grants):
        """A user holding ``grants``: (object types, constraints or None)."""
        user = User.objects.create_user("m", password="x")
        UserProfile.objects.create(user=user).tenants.add(self.tenant)
        for i, (types, constraints) in enumerate(grants):
            perm = ObjectPermission.objects.create(
                name=f"g{i}",
                object_types=list(types),
                actions=["view"],
                constraints=constraints,
            )
            perm.users.add(user)
            perm.tenants.add(self.tenant)
        self._login(user)
        return user

    def _graph(self, **body):
        r = self.client.post("/api/topology/", body, format="json")
        self.assertEqual(r.status_code, 200, r.content)
        return r.json()

    def _nodes(self, graph):
        return {n["data"]["name"]: n for n in graph["nodes"]}

    def _links(self, graph):
        names = {n["id"]: n["data"]["name"] for n in graph["nodes"]}
        return sorted(
            tuple(sorted((names[e["source"]], names[e["target"]]))) for e in graph["edges"]
        )


class StationCollapseTests(_Base):
    def test_folded_into_the_controller_by_default(self):
        self._admin()
        g = self._graph()
        nodes = self._nodes(g)
        self.assertEqual(sorted(nodes), ["cpu", "hmi", "sw"])
        st = nodes["cpu"]["data"]["station"]
        self.assertEqual(st["id"], str(self.st.id))
        self.assertEqual(st["name"], "Line-2")
        self.assertTrue(st["is_controller"])
        self.assertEqual(st["module_count"], 2)
        self.assertEqual([m["name"] for m in st["modules"]], ["di", "cp"])
        self.assertEqual([m["slot"] for m in st["modules"]], [2, 3])
        self.assertEqual(st["inner"], 1)
        # The modules' cables end on the controller; two to the switch.
        self.assertEqual(self._links(g), [("cpu", "hmi"), ("cpu", "sw"), ("cpu", "sw")])
        self.assertEqual(nodes["cpu"]["data"]["interface_count"], 5)

    def test_merged_ports_name_their_module_and_match_the_edges(self):
        self._admin()
        g = self._graph()
        ports = {p["name"] for p in self._nodes(g)["cpu"]["data"]["ports"]}
        # X2 on both ends is the cable inside the station: no nub.
        self.assertEqual(ports, {"X1", "di/X1", "cp/X1"})
        by_id = {n["id"]: n["data"]["name"] for n in g["nodes"]}
        ends = set()
        for e in g["edges"]:
            for p in e["data"]["pairs"]:
                if by_id[e["source"]] == "cpu":
                    ends.add(p["a_port"])
                if by_id[e["target"]] == "cpu":
                    ends.add(p["b_port"])
        self.assertEqual(ends, ports)

    def test_switch_draws_the_modules(self):
        self._admin()
        for g in (
            self._graph(collapse_stations=False),
            self.client.get("/api/topology/?collapse_stations=0").json(),
        ):
            nodes = self._nodes(g)
            self.assertEqual(sorted(nodes), ["cp", "cpu", "di", "hmi", "sw"])
            self.assertEqual(
                nodes["di"]["data"]["station"],
                {"id": str(self.st.id), "name": "Line-2", "slot": 2, "is_controller": False},
            )
            self.assertNotIn("module_count", nodes["cpu"]["data"]["station"])
            self.assertNotIn("station", nodes["sw"]["data"])

    def test_focus_on_a_module_keeps_it(self):
        self._admin()
        self._cable(self.di, "X3", self.sw, "ge3")
        g = self._graph(device=str(self.cp.id), depth=2)
        nodes = self._nodes(g)
        self.assertIn("cp", nodes)
        self.assertNotIn("di", nodes)
        self.assertEqual([m["name"] for m in nodes["cpu"]["data"]["station"]["modules"]], ["di"])

    def test_a_hand_built_map_keeps_what_was_placed(self):
        self._admin()
        g = self._graph(devices=[str(d.id) for d in (self.cpu, self.di, self.sw)])
        self.assertEqual(sorted(self._nodes(g)), ["cpu", "di", "sw"])

    def test_no_controller_on_the_map_folds_nothing(self):
        self._admin()
        self.st.controller = None
        self.st.save()
        nodes = self._nodes(self._graph())
        self.assertIn("di", nodes)
        self.assertIn("cp", nodes)
        self.assertEqual(nodes["di"]["data"]["station"]["name"], "Line-2")

    def test_a_controller_in_a_cluster_frame_is_left_to_it(self):
        self._admin()
        ct = ClusterType.objects.create(tenant=self.tenant, name="x", slug="x")
        cl = Cluster.objects.create(tenant=self.tenant, name="c", type=ct)
        self.cpu.cluster = cl
        self.cpu.save()
        g = self._graph(group_clusters=True)
        self.assertIn("di", self._nodes(g))
        g = self._graph()
        self.assertNotIn("di", self._nodes(g))


class StationVisibilityTests(_Base):
    def test_without_station_view_nothing_is_named_or_folded(self):
        self._member((["device"], None))
        g = self._graph()
        nodes = self._nodes(g)
        self.assertEqual(sorted(nodes), ["cp", "cpu", "di", "hmi", "sw"])
        for n in g["nodes"]:
            self.assertNotIn("station", n["data"])
        self.assertNotIn("Line-2", str(g))

    def test_a_hidden_module_is_not_counted(self):
        # Devices other than "di" only; every station.
        self._member((["device"], {"name__in": ["cpu", "cp", "sw", "hmi"]}), (["station"], None))
        g = self._graph()
        nodes = self._nodes(g)
        self.assertEqual(sorted(nodes), ["cpu", "hmi", "sw"])
        st = nodes["cpu"]["data"]["station"]
        self.assertEqual(st["module_count"], 1)
        self.assertEqual([m["name"] for m in st["modules"]], ["cp"])
        self.assertNotIn(str(self.di.id), str(g))
        self.assertNotIn('"di"', str(g).replace("'", '"'))

    def test_a_hidden_controller_folds_nothing_into_it(self):
        self._member((["device"], {"name__in": ["di", "cp", "sw", "hmi"]}), (["station"], None))
        g = self._graph()
        nodes = self._nodes(g)
        self.assertEqual(sorted(nodes), ["cp", "di", "hmi", "sw"])
        self.assertNotIn(str(self.cpu.id), str(g))

    def test_another_tenants_station_never_reaches_the_map(self):
        org = Organization.objects.create(name="Other", slug="other")
        other = Tenant.objects.create(org=org, name="Other", slug="other")
        osite = Site.objects.create(tenant=other, name="o")
        ocpu = Device.objects.create(tenant=other, name="ocpu", site=osite)
        Station.objects.create(tenant=other, name="Secret", controller=ocpu)
        self._admin()
        g = self._graph()
        self.assertNotIn("Secret", str(g))
        self.assertNotIn("ocpu", str(g))
