"""Blueprints: the parts list and the physical checks of the review."""
from __future__ import annotations

from decimal import Decimal
from types import SimpleNamespace

from api.models import (
    Device,
    DeviceType,
    Manufacturer,
    PowerPort,
    PowerPortTemplate,
    Rack,
    RackType,
)

from . import parts
from .models import BlueprintDeployment
from .tests import DEPLOYMENTS
from .tests_engine import EngineBase


class _Parts(EngineBase):
    def setUp(self):
        super().setUp()
        self.apc = Manufacturer.objects.create(tenant=self.tenant, name="APC", slug="apc")
        self.rt = RackType.objects.create(tenant=self.tenant, manufacturer=self.apc,
                                          name="AR3100", u_height=42)
        self.r1 = Rack.objects.create(tenant=self.tenant, site=self.site_a, name="R1",
                                      u_height=42)

    def kinds(self, p, rack="R1"):
        return [(c["kind"], c["level"]) for c in p["checks"] if c["rack"]["name"] == rack]

    def check(self, p, kind, level, rack="R1"):
        return next(c for c in p["checks"] if c["rack"]["name"] == rack
                    and c["kind"] == kind and c["level"] == level)

    def put(self, dt="C9300", position=10, rack="R1"):
        return self.bp(
            "objects:\n"
            f"  - device: {{name: NEW, device_type: {dt}, role: access,"
            f" rack: {{existing: {rack}}}, position: {position}, face: front}}\n")


class PartsTests(_Parts):
    BODY = """\
objects:
  - rack: {ref: ra, name: RA, rack_type: AR3100}
  - rack: {ref: rb, name: RB, u_height: 24}
  - rack: {ref: rc, name: RC, u_height: 24}
  - device: {ref: s1, name: S1, device_type: C9300, role: access, rack: ra, position: 1, face: front}
  - device: {ref: s2, name: S2, device_type: C9300, role: access, rack: ra, position: 2, face: front}
  - device: {ref: s3, name: S3, device_type: C9300, role: access}
  - cable: {a: {device: s1, port: Gi1/0/1}, b: {device: s2, port: Gi1/0/1}, type: cat6, length: 2, length_unit: m}
  - cable: {a: {device: s1, port: Gi1/0/2}, b: {device: s2, port: Gi1/0/2}, type: cat6, length: 2, length_unit: m}
  - cable: {a: {device: s1, port: Gi1/0/3}, b: {existing: {device: AMS-CORE, port: Te1/1/1}}}
"""

    def test_counts_what_it_makes(self):
        bp = self.bp(self.BODY)
        p, target = self.go(bp)
        self.assertTrue(p["ok"], p)
        want = {
            "devices": [{"manufacturer": "Cisco", "model": "C9300", "count": 3,
                         "u_each": 1, "u_total": 3}],
            "racks": [{"manufacturer": "", "type": "", "u_height": 24, "count": 2},
                      {"manufacturer": "APC", "type": "AR3100", "u_height": 42, "count": 1}],
            "cables": [{"type": "", "length": "", "length_unit": "", "count": 1},
                       {"type": "CAT6", "length": "2", "length_unit": "m", "count": 2}],
        }
        self.assertEqual(p["parts"], want)
        r = self.ok(self.apply(bp, p, target), 201)
        self.assertEqual(r["parts"], want)
        dep = BlueprintDeployment.objects.get()
        got = self.ok(self.client.get(f"{DEPLOYMENTS}{dep.pk}/"))
        self.assertEqual(got["parts"], want)
        self.assertNotIn("parts", got["summary"])
        self.assertEqual(got["summary_text"], "3 racks · 3 devices · 3 cables")

    def test_adopted_and_existing_rows_are_not_counted(self):
        bp = self.bp("objects:\n"
                     "  - device: {name: AMS-CORE, device_type: C9300, role: access,"
                     " adopt: true}\n"
                     "  - rack: {name: R1, u_height: 42, adopt: true}\n"
                     "  - device: {name: NEW, device_type: C9300, role: access}\n")
        p, _ = self.go(bp)
        self.assertTrue(p["ok"], p)
        self.assertEqual([o["role"] for o in p["objects"]], ["adopted", "adopted", "created"])
        self.assertEqual(p["parts"]["devices"][0]["count"], 1)
        self.assertEqual(p["parts"]["racks"], [])

    def test_older_deployment_counts_from_its_objects(self):
        bp = self.bp(self.BODY)
        p, target = self.go(bp)
        self.ok(self.apply(bp, p, target), 201)
        dep = BlueprintDeployment.objects.get()
        dep.summary = {k: v for k, v in dep.summary.items() if k != "parts"}
        dep.save(update_fields=["summary"])
        got = self.ok(self.client.get(f"{DEPLOYMENTS}{dep.pk}/"))
        self.assertEqual(got["parts"]["devices"][0]["count"], 3)
        self.assertEqual(sum(r["count"] for r in got["parts"]["cables"]), 3)
        listed = self.ok(self.client.get(DEPLOYMENTS))["results"][0]
        self.assertIsNone(listed["parts"])


class CheckTests(_Parts):
    def test_full_rack(self):
        self.r1.u_height = 2
        self.r1.save()
        Device.objects.create(tenant=self.tenant, name="OLD", site=self.site_a, rack=self.r1,
                              position=1, face="front", device_type=self.dt, role=self.role)
        p, _ = self.go(self.put(position=2))
        self.assertTrue(p["ok"], p)
        c = self.check(p, "space", "warning")
        self.assertEqual((c["used"], c["limit"], c["text"]), (2, 2, "Full: 2 of 2 U used"))
        self.assertEqual(c["rack"], {"id": str(self.r1.pk), "name": "R1"})

    def test_power_over_budget_and_apply_is_not_blocked(self):
        PowerPortTemplate.objects.create(device_type=self.dt, name="PS1", maximum_draw=7200)
        self.r1.max_power_w = 6000
        self.r1.save()
        bp = self.put()
        p, target = self.go(bp)
        c = self.check(p, "power", "warning")
        self.assertEqual((c["text"], c["used"], c["limit"]), ("Power 7.2 kW of 6.0 kW",
                                                              7200, 6000))
        r = self.ok(self.apply(bp, p, target), 201)
        self.assertTrue(Device.objects.filter(name="NEW").exists())
        self.assertEqual(self.check(r, "power", "warning")["used"], 7200)

    def test_cooling_over_capacity(self):
        self.dt.heat_output_w = 900
        self.dt.save()
        self.r1.cooling_capacity_w = 500
        self.r1.save()
        p, _ = self.go(self.put())
        self.assertEqual(self.check(p, "cooling", "warning")["text"],
                         "Heat 900 W of 500 W cooling")

    def test_over_max_weight(self):
        self.dt.weight, self.dt.weight_unit = Decimal("7.5"), "kg"
        self.dt.save()
        self.r1.max_weight, self.r1.max_weight_unit = Decimal("5"), "kg"
        self.r1.save()
        p, _ = self.go(self.put())
        c = self.check(p, "weight", "warning")
        self.assertEqual((c["text"], c["used"], c["limit"]), ("Weight 7.5 kg of 5 kg", 7.5, 5))

    def test_missing_data_is_said_once_per_kind(self):
        PowerPortTemplate.objects.create(device_type=self.dt, name="PS1")
        other = DeviceType.objects.create(tenant=self.tenant, name="X1", model="X1",
                                          u_height=1)
        PowerPortTemplate.objects.create(device_type=other, name="PS1")
        old = Device.objects.create(tenant=self.tenant, name="OLD", site=self.site_a,
                                    rack=self.r1, position=1, face="front",
                                    device_type=other, role=self.role)
        PowerPort.objects.create(device=old, name="PS1")
        p, _ = self.go(self.put())
        self.assertTrue(p["ok"], p)
        self.assertEqual(self.kinds(p), [("power", "info"), ("cooling", "info"),
                                         ("weight", "info")])
        self.assertEqual(self.check(p, "power", "info")["text"],
                         "No power budget or supply; no power figures for 2 device types")
        self.assertEqual(self.check(p, "cooling", "info")["text"],
                         "No cooling capacity; no heat figures for 2 device types")
        self.assertEqual(self.check(p, "weight", "info")["text"],
                         "No max weight; no weight figures for 2 device types")

    def test_a_new_rack_has_no_id_in_the_review(self):
        bp = self.bp("objects:\n  - rack: {ref: ra, name: RA, u_height: 1}\n"
                     "  - device: {name: S1, device_type: C9300, role: access, rack: ra,"
                     " position: 1, face: front}\n")
        p, target = self.go(bp)
        c = self.check(p, "space", "warning", rack="RA")
        self.assertIsNone(c["rack"]["id"])
        r = self.ok(self.apply(bp, p, target), 201)
        made = Rack.objects.get(name="RA")
        self.assertEqual(self.check(r, "space", "warning", rack="RA")["rack"]["id"],
                         str(made.pk))

    def test_nothing_racked_no_checks(self):
        p, _ = self.go(self.bp("objects:\n  - vlan: {vid: 77, name: x}\n"))
        self.assertEqual(p["checks"], [])

    def test_a_rack_the_caller_cannot_view_gets_no_figures(self):
        secret = Rack.objects.create(tenant=self.tenant, site=self.site_a, name="SECRET",
                                     u_height=1, max_power_w=1)
        dev = Device.objects.create(tenant=self.tenant, name="IN", site=self.site_a,
                                    rack=secret, position=1, face="front",
                                    device_type=self.dt, role=self.role)
        user = self.member("narrow", [(["device"], ["view"])])
        user.__dict__.pop("_perm_cache", None)
        req = SimpleNamespace(user=user)
        out = parts.rack_checks(req, self.tenant, [dev])
        self.assertEqual(out, [{"rack": {"id": None, "name": parts.HIDDEN}, "kind": None,
                                "level": "info", "text": "No figures", "used": None,
                                "limit": None}])
        self.assertNotIn("SECRET", str(out))
        # A rack of another tenant is never read.
        theirs = Rack.objects.create(tenant=self.other, site=self.site_x, name="THEIRS",
                                     u_height=1)
        dev.rack = theirs
        out = parts.rack_checks(SimpleNamespace(user=self.admin), self.tenant, [dev])
        self.assertNotIn("THEIRS", str(out))
