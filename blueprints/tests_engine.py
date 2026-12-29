"""Blueprints past stage 1 (#542): next-free prefixes, addresses and VIDs,
existing objects, and adopting what is already there."""
from __future__ import annotations

from django.test import SimpleTestCase

from api.models import (
    VLAN,
    Cable,
    CableType,
    Device,
    DeviceRole,
    DeviceType,
    Interface,
    InterfaceTemplate,
    IPAddress,
    Manufacturer,
    Prefix,
    Site,
    VLANGroup,
)
from api.test_utils import status_for
from audit.models import ChangeLogEntry
from auth_api.models import ObjectPermission

from . import schema
from .models import Blueprint, BlueprintDeployment, BlueprintDeploymentObject
from .tests import BLUEPRINTS, Base, _derived


def render(text, values=None):
    body = schema.load(text)
    params, errors = schema.normalise_parameters(body["parameters"])
    assert errors == [], errors
    vals, _ = schema.check_values(params, values or {})
    return schema.render(body, params, vals, site={"id": "s", "name": "S"})


class SchemaTests(SimpleTestCase):
    def test_from_shapes(self):
        steps, errors = render(
            "objects:\n"
            "  - prefix: {ref: sup, prefix: 10.0.0.0/16}\n"
            "  - prefix: {ref: a, from: sup, length: 24}\n"
            "  - prefix: {from: 10.9.0.0/16, length: 24}\n"
            "  - prefix: {from: {status: container}, length: 24}\n"
            "  - prefix: {from: {tag: users}, length: 24}\n"
            "  - ip: {from: a}\n"
            "  - ip: {from: {existing: 10.1.0.0/24}}\n"
            "  - vlan: {name: x, from: {group: users, range: '100-199'}}\n")
        self.assertEqual(errors, [])
        self.assertEqual([s.fields["from"] for s in steps[1:]], [
            {"ref": "sup"}, {"existing": "10.9.0.0/16"}, {"status": "container"},
            {"tag": "users"}, {"ref": "a"}, {"existing": "10.1.0.0/24"},
            {"group": "users", "range": [100, 199]}])

    def test_from_mistakes(self):
        cases = {
            "  - prefix: {prefix: 10.0.0.0/24, from: 10.0.0.0/16, length: 24}\n": "not both",
            "  - prefix: {from: 10.0.0.0/16}\n": "length is required",
            "  - prefix: {prefix: 10.0.0.0/24, length: 24}\n": "length goes with from",
            "  - prefix: {from: nope, length: 24}\n": "no earlier prefix",
            "  - prefix: {}\n": "prefix is required, or from",
            "  - ip: {from: 10.0.0.0/24, prefix: x}\n": "leave prefix out",
            "  - vlan: {name: x}\n": "vid is required, or from",
            "  - vlan: {name: x, from: {range: '0-5000'}}\n": "1 to 4094",
            "  - vlan: {name: x, from: 5}\n": "from is {group",
            "  - cable: {adopt: true, a: {device: d, port: p}, b: {device: d, port: q}}\n":
                "Unknown field adopt",
        }
        for line, msg in cases.items():
            with self.subTest(line=line):
                _, errors = render("objects:\n" + line)
                self.assertIn(msg, errors[0]["message"])

    def test_existing_refs_skip_the_ref_check(self):
        steps, errors = render(
            "objects:\n"
            "  - prefix: {prefix: 10.0.0.0/24, vlan: {existing: 99}}\n"
            "  - interface: {device: {existing: CORE}, name: Vlan9, type: virtual}\n"
            "  - cable:\n"
            "      a: {existing: {device: CORE, port: Te1/1/1}}\n"
            "      b: {existing: {device: CORE2, port: Te1/1/1}}\n"
            "  - ip: {address: 10.0.0.5/24, prefix: {existing: 10.0.0.0/24},"
            " interface: {existing: {device: CORE, name: Vlan9}}}\n")
        self.assertEqual(errors, [])
        self.assertEqual(steps[0].fields["vlan"], {"existing": "99"})
        self.assertTrue(steps[2].fields["a"]["existing"])
        self.assertEqual(steps[2].fields["a"]["kind"], "interface")

    def test_adopt_flag(self):
        steps, errors = render(
            "parameters:\n  again: {type: boolean, default: true}\n"
            "objects:\n  - vlan: {vid: 1, name: a, adopt: '{{ again }}'}\n"
            "  - vlan: {vid: 2, name: b}\n")
        self.assertEqual(errors, [])
        self.assertEqual([s.adopt for s in steps], [True, False])

    def test_site_object_parameters(self):
        params, errors = schema.normalise_parameters({
            "core": {"type": "object", "object": "device"},
            "net": {"type": "object", "object": "prefix"},
            "v": {"type": "object", "object": "vlan"},
        })
        self.assertEqual(errors, [])
        found = schema.analyse(
            "parameters:\n  sup: {type: object, object: prefix}\n"
            "objects:\n  - prefix: {from: '{{ sup }}', length: 24}\n")
        self.assertEqual(found["errors"], [])


class EngineBase(Base):
    def setUp(self):
        super().setUp()
        self.core = Device.objects.create(tenant=self.tenant, name="AMS-CORE", site=self.site_a,
                                          device_type=self.dt, role=self.role)
        Interface.objects.create(device=self.core, name="Te1/1/1", type="10gbase-x-sfpp")
        self.supernet = Prefix.objects.create(tenant=self.tenant, cidr="10.50.0.0/16",
                                              site=self.site_a,
                                              status=status_for(self.tenant, "container"))

    def bp(self, body, name=None):
        n = Blueprint.objects.count()
        return Blueprint.objects.create(tenant=self.tenant, name=name or f"E{n}",
                                        slug=f"e{n}", body=body, **_derived(body))

    def go(self, bp, values=None, **extra):
        target = {"site_id": str(self.site_a.pk), "values": values or {}, **extra}
        p = self.ok(self.client.post(f"{BLUEPRINTS}{bp.pk}/plan/", target, format="json"))
        return p, target

    def apply(self, bp, p, target):
        return self.client.post(f"{BLUEPRINTS}{bp.pk}/deploy/",
                                {**target, "token": p["token"]}, format="json")


ALLOC = """\
parameters:
  sup: {type: object, object: prefix}
objects:
  - vlan: {ref: v, name: users, from: {range: "100-199"}}
  - prefix: {ref: users, from: "{{ sup }}", length: 24, vlan: v}
  - prefix: {ref: voice, from: "{{ sup }}", length: 24}
  - ip: {from: users, description: printer}
"""


class AllocationTests(EngineBase):
    def test_review_picks_and_apply_makes_them(self):
        Prefix.objects.create(tenant=self.tenant, cidr="10.50.0.0/24", site=self.site_a)
        VLAN.objects.create(tenant=self.tenant, site=self.site_a, vlan_id=100, name="taken")
        bp = self.bp(ALLOC)
        p, target = self.go(bp, {"sup": str(self.supernet.pk)})
        self.assertTrue(p["ok"], p)
        picked = [o["picked"] for o in p["objects"] if o.get("picked")]
        # The site's gateway policy took .1, so the printer gets .2.
        self.assertEqual([x["value"] for x in picked],
                         ["101", "10.50.1.0/24", "10.50.2.0/24", "10.50.1.2/24"])
        self.assertEqual(picked[1], {"value": "10.50.1.0/24", "within": "10.50.0.0/16",
                                     "override": False})
        parent = next(o for o in p["objects"] if o["role"] == "existing")
        self.assertEqual(parent["name"], "10.50.0.0/16")
        self.assertEqual(parent["id"], str(self.supernet.pk))
        self.assertIn("Parent of 10.50.1.0/24", parent["notes"])
        self.ok(self.apply(bp, p, target), 201)
        self.assertTrue(Prefix.objects.filter(cidr="10.50.1.0/24", vlan__vlan_id=101).exists())
        self.assertTrue(IPAddress.objects.filter(ip_address="10.50.1.2",
                                                 description="printer").exists())
        dep = BlueprintDeployment.objects.get()
        self.assertEqual({k: v for k, v in dep.summary.items() if k != "parts"},
                         {"vlan": 1, "prefix": 2, "ip": 1})
        # Using the parent is not a change: it is not on the record.
        self.assertFalse(dep.items.exclude(role="created").exists())

    def test_picked_values_compare_as_unchanged(self):
        bp = self.bp(ALLOC)
        p, target = self.go(bp, {"sup": str(self.supernet.pk)})
        self.ok(self.apply(bp, p, target), 201)
        dep = BlueprintDeployment.objects.get()
        c = self.ok(self.client.get(f"/api/blueprint-deployments/{dep.pk}/compare/"))
        self.assertFalse(c["differs"], c)

    def test_a_pick_taken_since_the_review_is_a_conflict(self):
        bp = self.bp(ALLOC)
        p, target = self.go(bp, {"sup": str(self.supernet.pk)})
        Prefix.objects.create(tenant=self.tenant, cidr="10.50.0.0/24", site=self.site_a)
        before = Prefix.objects.count()
        r = self.apply(bp, p, target)
        self.assertEqual(r.status_code, 409, r.content)
        self.assertIn("picked for you", r.json()["reason"])
        self.assertEqual(Prefix.objects.count(), before)
        fresh = r.json()["plan"]
        self.assertTrue(any(o.get("picked", {}).get("value") == "10.50.1.0/24"
                            for o in fresh["objects"]))
        self.ok(self.apply(bp, fresh, target), 201)

    def test_overrides(self):
        bp = self.bp(ALLOC)
        where = "objects[3] prefix"
        p, target = self.go(bp, {"sup": str(self.supernet.pk)},
                            overrides={where: "10.50.9.0/24"})
        self.assertTrue(p["ok"], p)
        row = next(o for o in p["objects"] if o["where"] == where)
        self.assertEqual(row["picked"]["value"], "10.50.9.0/24")
        self.assertTrue(row["picked"]["override"])
        self.ok(self.apply(bp, p, target), 201)
        self.assertTrue(Prefix.objects.filter(cidr="10.50.9.0/24").exists())
        # Outside the parent, or taken: an error on the row, nothing made.
        for bad in ("10.60.0.0/24", "10.50.9.0/24"):
            p, _ = self.go(bp, {"sup": str(self.supernet.pk)}, overrides={where: bad})
            self.assertFalse(p["ok"])
            row = next(o for o in p["objects"] if o["where"] == where)
            self.assertIn("10.50.0.0/16", " ".join(row["errors"]))
            self.assertEqual(row["picked"], {"value": bad, "within": "", "override": True})

    def test_vlan_group_and_container_at_the_site(self):
        group = VLANGroup.objects.create(tenant=self.tenant, name="Users", slug="users",
                                         min_vid=200, max_vid=210)
        VLAN.objects.create(tenant=self.tenant, group=group, vlan_id=200, name="a")
        bp = self.bp("objects:\n"
                     "  - vlan: {name: users, from: {group: users}}\n"
                     "  - prefix: {from: {status: container}, length: 23}\n")
        p, target = self.go(bp)
        self.assertTrue(p["ok"], p)
        self.assertEqual([o["picked"]["value"] for o in p["objects"] if o.get("picked")],
                         ["201", "10.50.0.0/23"])
        self.ok(self.apply(bp, p, target), 201)
        self.assertEqual(VLAN.objects.get(vlan_id=201).group, group)

    def test_no_room_is_said(self):
        bp = self.bp("objects:\n  - vlan: {name: x, from: {range: '5-5'}}\n")
        VLAN.objects.create(tenant=self.tenant, site=self.site_a, vlan_id=5, name="five")
        p, _ = self.go(bp)
        self.assertEqual(p["objects"][0]["errors"], ["from: No free VID in 5-5 at Amsterdam."])

    def test_a_parent_at_another_site_or_tenant_is_not_found(self):
        Prefix.objects.create(tenant=self.tenant, cidr="10.70.0.0/16", site=self.site_b)
        theirs = Prefix.objects.create(tenant=self.other, cidr="10.80.0.0/16")
        bp = self.bp("parameters:\n  sup: {type: object, object: prefix}\n"
                     "objects:\n  - prefix: {from: 10.70.0.0/16, length: 24}\n")
        p, _ = self.go(bp, {"sup": str(self.supernet.pk)})
        self.assertIn("No prefix 10.70.0.0/16 at Amsterdam", " ".join(p["objects"][0]["errors"]))
        p, _ = self.go(bp, {"sup": str(theirs.pk)})
        self.assertIn("sup", p["value_errors"])


CABLE = """\
parameters:
  core: {type: object, object: device}
objects:
  - device: {ref: sw, name: AMS-SW01, device_type: C9300, role: access}
  - cable:
      a: {device: sw, port: Gi1/0/48}
      b: {existing: {device: "{{ core }}", port: Te1/1/1}}
  - interface: {device: {existing: AMS-CORE}, name: Vlan20, type: virtual}
"""


class ExistingTests(EngineBase):
    def test_cable_to_an_existing_core(self):
        bp = self.bp(CABLE)
        p, target = self.go(bp, {"core": str(self.core.pk)})
        self.assertTrue(p["ok"], p)
        core = [o for o in p["objects"] if o["id"] == str(self.core.pk)]
        self.assertEqual(len(core), 1)
        self.assertEqual(core[0]["role"], "changed")
        self.assertEqual(core[0]["notes"],
                         ["Te1/1/1 cabled to AMS-SW01 Gi1/0/48", "Vlan20 added"])
        self.assertEqual(p["counts"], {"changed": 1})
        self.assertEqual(p["summary_text"], "1 device · 1 interface · 1 cable")
        self.ok(self.apply(bp, p, target), 201)
        self.assertTrue(Cable.objects.exists())
        self.assertTrue(self.core.interfaces.filter(name="Vlan20").exists())
        dep = BlueprintDeployment.objects.get()
        changed = dep.items.get(role=BlueprintDeploymentObject.CHANGED)
        self.assertEqual(changed.object_id, self.core.pk)
        self.assertEqual(set(ChangeLogEntry.objects.filter(
            object_type="api.cable", action="create").values_list("cause", flat=True)),
            {dep.cause})
        self.assertTrue(ChangeLogEntry.objects.filter(
            object_type="api.interface", action="create", cause=dep.cause).exists())

    def test_cable_type(self):
        CableType.objects.create(tenant=self.tenant, name="Cat6A patch", medium="cat6a")
        bp = self.bp(CABLE.replace("  - cable:\n", "  - cable:\n      cable_type: Cat6A patch\n"))
        p, target = self.go(bp, {"core": str(self.core.pk)})
        self.assertTrue(p["ok"], p)
        self.ok(self.apply(bp, p, target), 201)
        cable = Cable.objects.get()
        self.assertEqual((cable.cable_type.name, cable.type), ("Cat6A patch", "cat6a"))

    def test_changing_needs_change_on_that_device(self):
        grants = [(["*"], ["view"]),
                  (["device", "interface", "cable"], ["view", "add"]),
                  (["blueprint"], ["deploy"])]
        self.login(self.member("nochange", grants))
        bp = self.bp(CABLE)
        p, _ = self.go(bp, {"core": str(self.core.pk)})
        self.assertFalse(p["ok"])
        cable = next(o for o in p["objects"] if o["kind"] == "cable")
        self.assertIn("You don't have permission to change AMS-CORE.", cable["errors"])
        # With change on that one device, it goes.
        self.login(self.member("change", grants + [(["device"], ["change"])]))
        p, _ = self.go(bp, {"core": str(self.core.pk)})
        self.assertTrue(p["ok"], p)

    def test_lookups_stay_at_the_site_and_in_view(self):
        Device.objects.create(tenant=self.tenant, name="BER-CORE", site=self.site_b,
                              device_type=self.dt, role=self.role)
        bp = self.bp("objects:\n"
                     "  - interface: {device: {existing: BER-CORE}, name: x, type: virtual}\n")
        p, _ = self.go(bp)
        self.assertIn("device: No device BER-CORE at Amsterdam that you can see.",
                      p["objects"][0]["errors"])
        bp = self.bp(CABLE)
        theirs_site = Site.objects.get(pk=self.site_x.pk)
        mfr = Manufacturer.objects.create(tenant=self.other, name="M", slug="m")
        dt = DeviceType.objects.create(tenant=self.other, manufacturer=mfr, model="X")
        role = DeviceRole.objects.create(tenant=self.other, name="R", slug="r")
        theirs = Device.objects.create(tenant=self.other, name="X", site=theirs_site,
                                       device_type=dt, role=role)
        p, _ = self.go(bp, {"core": str(theirs.pk)})
        self.assertIn("core", p["value_errors"])
        # A device the caller may not view is not found either.
        user = self.member("narrow", [
            (["site", "devicetype", "devicerole", "blueprint", "status"], ["view"]),
            (["device"], ["view"]), (["blueprint"], ["deploy"])])
        ObjectPermission.objects.filter(name="narrow-1").update(
            constraints={"name": "AMS-SW01"})
        self.login(user)
        p, _ = self.go(bp, {"core": str(self.core.pk)})
        self.assertIn("core", p["value_errors"])

    def test_existing_vlan_and_prefix(self):
        VLAN.objects.create(tenant=self.tenant, site=self.site_a, vlan_id=99, name="mgmt")
        bp = self.bp("objects:\n"
                     "  - prefix: {ref: p, prefix: 10.50.3.0/24, vlan: {existing: 99}}\n"
                     "  - ip: {address: 10.50.0.9/16, prefix: {existing: 10.50.0.0/16}}\n")
        p, target = self.go(bp)
        self.assertTrue(p["ok"], p)
        used = {o["name"]: o for o in p["objects"] if o["role"] == "existing"}
        self.assertEqual(used["99 mgmt"]["notes"], ["VLAN of 10.50.3.0/24"])
        self.assertEqual(used["10.50.0.0/16"]["notes"], ["Holds 10.50.0.9/16"])
        self.ok(self.apply(bp, p, target), 201)
        self.assertEqual(Prefix.objects.get(cidr="10.50.3.0/24").vlan.vlan_id, 99)


class AdoptTests(EngineBase):
    BODY = ("objects:\n"
            "  - vlan: {ref: v, vid: 99, name: mgmt}\n"
            "  - prefix: {prefix: 10.50.4.0/24, vlan: v}\n")

    def setUp(self):
        super().setUp()
        self.vlan = VLAN.objects.create(tenant=self.tenant, site=self.site_a, vlan_id=99,
                                        name="old-name")

    def test_a_clash_stays_an_error_and_offers_to_adopt(self):
        bp = self.bp(self.BODY)
        p, _ = self.go(bp)
        self.assertFalse(p["ok"])
        row = p["objects"][0]
        self.assertTrue(row["errors"])
        self.assertTrue(row["adoptable"])
        self.assertNotIn("adoptable", p["objects"][1])

    def test_adopting_in_the_review(self):
        bp = self.bp(self.BODY)
        p, target = self.go(bp, adopt=["objects[1] vlan"])
        self.assertTrue(p["ok"], p)
        row = p["objects"][0]
        self.assertEqual(row["role"], "adopted")
        self.assertEqual(row["id"], str(self.vlan.pk))
        self.assertEqual(row["notes"], ["Already here; left as it is.",
                                        "VLAN of 10.50.4.0/24"])
        self.assertEqual(p["summary_text"], "1 prefix")
        self.assertEqual(p["counts"], {"adopted": 1})
        self.ok(self.apply(bp, p, target), 201)
        self.assertEqual(VLAN.objects.count(), 1)
        self.vlan.refresh_from_db()
        self.assertEqual(self.vlan.name, "old-name")
        self.assertEqual(Prefix.objects.get(cidr="10.50.4.0/24").vlan, self.vlan)
        item = BlueprintDeployment.objects.get().items.get(kind="vlan")
        self.assertEqual((item.role, item.object_id), ("adopted", self.vlan.pk))

    def test_adopt_key_and_create_when_missing(self):
        body = self.BODY.replace("name: mgmt}", "name: mgmt, adopt: true}")
        bp = self.bp(body)
        p, _ = self.go(bp)
        self.assertTrue(p["ok"], p)
        self.assertEqual(p["objects"][0]["role"], "adopted")
        self.vlan.delete()
        p, target = self.go(bp)
        self.assertEqual(p["objects"][0]["role"], "created")
        self.ok(self.apply(bp, p, target), 201)
        self.assertEqual(VLAN.objects.get().name, "mgmt")

    def test_adopting_a_device_then_cabling_it_needs_change(self):
        body = ("objects:\n"
                "  - device: {ref: c, name: AMS-CORE, device_type: C9300, role: access,"
                " adopt: true}\n"
                "  - device: {ref: s, name: AMS-SW09, device_type: C9300, role: access}\n"
                "  - cable: {a: {device: s, port: Gi1/0/1}, b: {device: c, port: Te1/1/1}}\n")
        bp = self.bp(body)
        p, _ = self.go(bp)
        self.assertTrue(p["ok"], p)
        core = p["objects"][0]
        self.assertEqual(core["role"], "adopted")
        self.assertEqual(core["notes"][-1], "Te1/1/1 cabled to AMS-SW09 Gi1/0/1")
        grants = [(["*"], ["view"]), (["device", "interface", "cable"], ["view", "add"]),
                  (["blueprint"], ["deploy"])]
        self.login(self.member("adopter", grants))
        p, _ = self.go(bp)
        self.assertFalse(p["ok"])

    def test_the_adopted_row_must_not_change_between_review_and_apply(self):
        bp = self.bp(self.BODY)
        p, target = self.go(bp, adopt=["objects[1] vlan"])
        self.vlan.delete()
        VLAN.objects.create(tenant=self.tenant, site=self.site_a, vlan_id=99, name="new")
        r = self.apply(bp, p, target)
        self.assertEqual(r.status_code, 409)
        self.assertEqual(Prefix.objects.filter(cidr="10.50.4.0/24").count(), 0)
