"""``GET /api/racks/{id}/connected/`` (#629): the racks a rack has cables to,
for its 3D view - which count, in what order and how many, and that a cable,
device or rack the caller may not view is neither named nor counted."""
from __future__ import annotations

from django.contrib.auth import get_user_model
from django.db import connection
from django.test.utils import CaptureQueriesContext

from auth_api.models import ObjectPermission, UserProfile
from core.models import Tenant

from .models import Cable, CableTermination, Device, DeviceType, Interface, Rack, RearPort, Site
from .tests_rack_view import _RackBase

User = get_user_model()


class ConnectedRacksTests(_RackBase):
    def setUp(self):
        super().setUp()
        self.type = DeviceType.objects.create(tenant=self.tenant, name="1U", u_height=1)
        self.dev = self.device(self.rack, "sw-1")

    def rack_at(self, name, site=None, tenant=None):
        return Rack.objects.create(tenant=tenant or self.tenant, site=site or self.site, name=name)

    def device(self, rack, name, position=10):
        return Device.objects.create(
            tenant=rack.tenant if rack else self.tenant, name=name,
            site=rack.site if rack else self.site, device_type=self.type,
            rack=rack, position=position if rack else None,
        )

    def cable(self, *ends, tenant=None):
        """A cable between ``(end, device)`` pairs, each on a new port."""
        c = Cable.objects.create(tenant=tenant or self.tenant, type="cat6a")
        for i, (end, dev) in enumerate(ends):
            CableTermination.objects.create(cable=c, end=end, interface=Interface.objects.create(
                device=dev, name=f"p-{c.pk}-{i}"))
        return c

    def beside(self, name, cables=1, **kw):
        rack = self.rack_at(name, **kw)
        dev = self.device(rack, f"sw-{name}")
        for _ in range(cables):
            self.cable(("A", self.dev), ("B", dev))
        return rack

    def viewer(self, *grants, sites=()):
        user = User.objects.create_user("viewer", password="x")
        UserProfile.objects.create(user=user).tenants.add(self.tenant)
        for i, (types, constraints) in enumerate(grants):
            g = ObjectPermission.objects.create(
                name=f"g{i}", object_types=types, actions=["view"], constraints=constraints)
            g.users.add(user)
            g.tenants.add(self.tenant)
            g.sites.add(*sites)
        self._login(user)

    def get(self, **params):
        return self.client.get(f"/api/racks/{self.rack.pk}/connected/", params)

    def answer(self, **params):
        r = self.get(**params)
        self.assertEqual(r.status_code, 200, r.content)
        return r.json()

    def names(self):
        body = self.answer()
        self.assertEqual(body["total"], len(body["racks"]))
        return [r["name"] for r in body["racks"]]

    # ── what is in it ────────────────────────────────────────────────────

    def test_a_cable_and_its_ends(self):
        far = self.rack_at("R02")
        panel = self.device(far, "pp")
        c = Cable.objects.create(tenant=self.tenant, type="cat6a", color="#2563eb", label="T1")
        CableTermination.objects.create(cable=c, end="B", interface=Interface.objects.create(
            device=self.dev, name="Gi1"))
        CableTermination.objects.create(cable=c, end="A", rear_port=RearPort.objects.create(
            device=panel, name="1"))
        body = self.answer()
        (rack,) = body["racks"]
        self.assertEqual((body["total"], rack["id"], rack["name"], rack["cable_count"]),
                         (1, str(far.pk), "R02", 1))
        (doc,) = rack["cables"]
        self.assertEqual(
            (doc["cable_id"], doc["label"], doc["color"], doc["type"]),
            (str(c.pk), "T1", "#2563eb", "cat6a"))
        self.assertEqual(doc["ends"], [
            {"end": "A", "device": str(panel.pk), "port": "1", "kind": "rear_port",
             "rack": str(far.pk)},
            {"end": "B", "device": str(self.dev.pk), "port": "Gi1", "kind": "interface",
             "rack": str(self.rack.pk)},
        ])

    def test_the_most_cables_first_then_by_name(self):
        self.beside("R10", 2)
        self.beside("R9", 2)
        self.beside("R1", 3)
        self.assertEqual(self.names(), ["R1", "R9", "R10"])

    def test_a_rack_without_cables_to_others(self):
        self.cable(("A", self.dev), ("B", self.device(self.rack, "sw-2", 12)))
        self.cable(("A", self.dev), ("B", self.device(None, "camera")))
        self.cable(("A", self.dev))
        # Two other racks with a cable between them.
        other = self.device(self.rack_at("R02"), "a")
        self.cable(("A", other), ("B", self.device(self.rack_at("R03"), "b")))
        self.assertEqual(self.answer(), {"total": 0, "racks": []})

    def test_an_empty_rack(self):
        self.dev.delete()
        self.assertEqual(self.answer(), {"total": 0, "racks": []})

    def test_a_breakout_counts_once_in_each_rack_it_reaches(self):
        a = self.device(self.rack_at("R02"), "a")
        b = self.device(self.rack_at("R03"), "b")
        self.cable(("A", self.dev), ("B", a), ("B", a), ("B", b))
        racks = {r["name"]: r for r in self.answer()["racks"]}
        self.assertEqual({n: r["cable_count"] for n, r in racks.items()}, {"R02": 1, "R03": 1})
        self.assertEqual([e["end"] for e in racks["R02"]["cables"][0]["ends"]], ["A", "B", "B"])
        self.assertEqual(len(racks["R03"]["cables"][0]["ends"]), 2)

    # ── how many ─────────────────────────────────────────────────────────

    def test_the_first_four_and_more_when_asked(self):
        for i in range(1, 7):
            self.beside(f"R{i:02}x", 7 - i)
        body = self.answer()
        self.assertEqual((body["total"], len(body["racks"])), (6, 4))
        self.assertNotIn("R05x", str(body))
        self.assertEqual(len(self.answer(limit=8)["racks"]), 6)

    def test_a_limit_out_of_range(self):
        for limit in ("0", "25", "-1", "many", ""):
            r = self.get(limit=limit)
            self.assertEqual(r.status_code, 400, limit)
            self.assertIn("limit", r.json())

    def test_no_more_queries_for_more_racks(self):
        self.beside("R02")
        self.answer()
        with CaptureQueriesContext(connection) as one:
            self.answer()
        for i in range(3, 7):
            self.beside(f"R{i:02}", 5)
        with CaptureQueriesContext(connection) as many:
            self.answer()
        self.assertEqual(len(many), len(one))

    # ── who sees what ────────────────────────────────────────────────────

    def test_another_tenants_racks(self):
        other = Tenant.objects.create(org=self.org, name="Other", slug="other")
        site = Site.objects.create(tenant=other, name="LON")
        theirs = self.beside("THEIRS", site=site, tenant=other)
        # A cable of theirs between two racks of ours.
        ours = self.device(self.rack_at("R02"), "a")
        self.cable(("A", self.dev), ("B", ours), tenant=other)
        self.assertEqual(self.answer(), {"total": 0, "racks": []})
        r = self.client.get(f"/api/racks/{theirs.pk}/connected/")
        self.assertEqual(r.status_code, 404)

    def test_only_racks_of_the_callers_site(self):
        away = Site.objects.create(tenant=self.tenant, name="LON")
        hidden = self.beside("SECRET", 3, site=away)
        self.beside("R02")
        self.viewer((["rack", "device", "cable"], None), sites=[self.site])
        r = self.get()
        self.assertEqual([x["name"] for x in r.json()["racks"]], ["R02"])
        self.assertEqual(r.json()["total"], 1)
        self.assertNotIn("SECRET", r.content.decode())
        self.assertNotIn(str(hidden.pk), r.content.decode())

    def test_a_rack_the_caller_may_not_view(self):
        self.beside("SECRET", 3)
        self.beside("R02")
        self.viewer((["device", "cable"], None), (["rack"], {"name__startswith": "R"}))
        r = self.get()
        self.assertEqual(r.json()["total"], 1)
        self.assertNotIn("SECRET", r.content.decode())

    def test_a_device_the_caller_may_not_view(self):
        self.beside("SECRET", 3)
        far = self.beside("R02")
        self.cable(("A", self.dev), ("B", self.device(far, "hidden")))
        self.viewer((["rack", "cable"], None),
                    (["device"], {"name__in": ["sw-1", "sw-R02"]}))
        body = self.answer()
        self.assertEqual((body["total"], body["racks"][0]["name"],
                          body["racks"][0]["cable_count"]), (1, "R02", 1))

    def test_a_device_of_this_rack_the_caller_may_not_view(self):
        self.beside("R02")
        self.viewer((["rack", "cable"], None), (["device"], {"name": "sw-R02"}))
        self.assertEqual(self.answer(), {"total": 0, "racks": []})

    def test_cables_the_caller_may_not_view(self):
        self.beside("R02")
        self.viewer((["rack", "device"], None))
        self.assertEqual(self.answer(), {"total": 0, "racks": []})

    def test_gated_on_rack_view(self):
        self.beside("R02")
        self.viewer((["device", "cable"], None))
        self.assertEqual(self.get().status_code, 403)

    def test_signed_out(self):
        self.client.logout()
        self.assertIn(self.get().status_code, (401, 403))
