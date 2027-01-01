"""Blueprints (#542, stage 1): the body, parameters and placeholders; review and
apply through the create APIs; all or nothing; the 409 conflict check; the
deploy verb; site editors at their own site; other tenants; change-log
causes; the registries."""
from __future__ import annotations

from unittest import mock

from django.contrib.auth.models import User
from django.test import SimpleTestCase
from rest_framework.test import APITestCase

from api.models import (
    VLAN,
    Cable,
    Device,
    DeviceRole,
    DeviceType,
    Interface,
    InterfaceTemplate,
    IPAddress,
    Manufacturer,
    Prefix,
    Rack,
    RackRole,
    Site,
)
from api.test_utils import status_for
from audit.apps import AUDITED_MODELS
from audit.models import ChangeLogEntry
from auth_api.models import ObjectPermission, UserProfile
from auth_api.object_types import CAPABILITY_VERBS, _registry
from auth_api.site_paths import (
    CATALOG_SITE_PATHS,
    GENERIC_LINK_SCOPING,
    SITE_PATHS,
    site_role_catalog_types,
    site_role_types,
)
from core.models import DeploymentSettings, Organization, Tenant
from core.tests_migration_safety import problems

from . import engine, schema
from .models import Blueprint, BlueprintDeployment, BlueprintDeploymentObject

BLUEPRINTS = "/api/blueprints/"
DEPLOYMENTS = "/api/blueprint-deployments/"

BODY = """\
parameters:
  code: {type: text, label: Site code, required: true, pattern: "^[A-Z]{3}$"}
  switches: {type: integer, default: 2, min: 1, max: 4}
  mgmt: {type: prefix, default: 10.9.0.0/24}
  gw: {type: ip, default: 10.9.0.10/24}
  uplinks: {type: boolean, default: true}
objects:
  - rack: {ref: r1, name: "{{ code }}-R1", role: network, u_height: 42}
  - device:
      ref: "sw{{ index }}"
      count: "{{ switches }}"
      name: "{{ code }}-SW{{ index:02 }}"
      device_type: C9300
      role: access
      rack: r1
      position: "{{ index }}"
      face: front
  - interface: {device: sw1, name: Vlan10, type: virtual}
  - cable:
      when: "{{ uplinks }}"
      a: {device: sw1, port: Gi1/0/48}
      b: {device: sw2, port: Gi1/0/48}
      type: cat6
  - vlan: {ref: users, vid: 10, name: users}
  - prefix: {prefix: "{{ mgmt }}", vlan: users}
  - ip: {address: "{{ gw }}", interface: {device: sw1, name: Vlan10}}
"""


# ── The body, without a database ─────────────────────────────────────────

class LoadTests(SimpleTestCase):
    def test_refuses_aliases_and_anchors(self):
        with self.assertRaisesMessage(schema.BlueprintError, "anchors and aliases"):
            schema.load("a: &x [1, 2]\nb: *x\n")

    def test_refuses_billion_laughs(self):
        text = 'a: &a ["x","x"]\nb: &b [*a,*a]\nc: &c [*b,*b]\n'
        with self.assertRaises(schema.BlueprintError):
            schema.load(text)

    def test_refuses_python_tags(self):
        with self.assertRaises(schema.BlueprintError):
            schema.load("objects: !!python/object/apply:os.system ['true']\n")

    def test_refuses_dates_and_odd_keys(self):
        with self.assertRaisesMessage(schema.BlueprintError, "quotes"):
            schema.load("objects:\n  - rack: {name: 2024-01-01}\n")
        with self.assertRaisesMessage(schema.BlueprintError, "keys must be text"):
            schema.load("objects:\n  - {1: x}\n")

    def test_refuses_unknown_top_level_and_shapes(self):
        with self.assertRaisesMessage(schema.BlueprintError, "Unknown top-level key: devices"):
            schema.load("devices: []\n")
        with self.assertRaisesMessage(schema.BlueprintError, "objects is a list"):
            schema.load("objects: {}\n")
        with self.assertRaisesMessage(schema.BlueprintError, "Line"):
            schema.load("objects: [\n")

    def test_size_cap(self):
        with self.assertRaisesMessage(schema.BlueprintError, "KB"):
            schema.load("#" * (schema.MAX_BODY + 1))

    def test_empty_body_is_empty(self):
        self.assertEqual(schema.load(""), {"parameters": {}, "objects": []})


class ParameterTests(SimpleTestCase):
    def norm(self, raw):
        return schema.normalise_parameters(raw)

    def test_every_type(self):
        params, errors = self.norm({
            "a": {"type": "text", "pattern": "^x", "max_length": 5},
            "b": {"type": "integer", "min": 1, "max": 3, "default": 2},
            "c": {"type": "boolean"},
            "d": {"type": "choice", "choices": ["s", "m"], "default": "m"},
            "e": {"type": "prefix", "default": "10.0.0.0/24"},
            "f": {"type": "ip", "default": "10.0.0.1/24"},
            "g": {"type": "object", "object": "devicetype"},
        })
        self.assertEqual(errors, [])
        self.assertEqual([p["type"] for p in params],
                         ["text", "integer", "boolean", "choice", "prefix", "ip", "object"])
        self.assertEqual(params[1]["default"], 2)
        self.assertEqual(params[0]["label"], "A")

    def test_bad_declarations(self):
        cases = {
            "Bad": {"type": "text"},
            "site": {"type": "text"},
            "x": {"type": "float"},
            "y": {"type": "text", "min": 1},
            "z": {"type": "integer", "min": 5, "max": 1},
            "w": {"type": "choice", "choices": []},
            "v": {"type": "text", "pattern": "("},
            "u": {"type": "object", "object": "user"},
            "t": {"type": "object", "object": "vrf", "default": "x"},
            "s": {"type": "integer", "default": "many"},
            "r": "text",
        }
        params, errors = self.norm(cases)
        self.assertEqual(params, [])
        self.assertEqual(len(errors), len(cases))
        self.assertTrue(any("filled in by Danbyte" in e["message"] for e in errors))

    def test_values_are_typed_and_checked(self):
        params, _ = self.norm({
            "code": {"type": "text", "required": True, "pattern": "^[A-Z]{3}$"},
            "n": {"type": "integer", "min": 1, "max": 4, "default": 2},
            "on": {"type": "boolean"},
            "size": {"type": "choice", "choices": ["s", "m"]},
            "net": {"type": "prefix"},
            "gw": {"type": "ip"},
            "dt": {"type": "object", "object": "devicetype"},
        })
        values, errors = schema.check_values(params, {
            "code": "AMS", "n": "3", "on": "true", "size": "m", "net": "10.0.0.0/24",
            "gw": "10.0.0.1/24", "dt": "6f1c1c4a-4a8a-4a7c-9a1f-6b7a3c1d2e3f"})
        self.assertEqual(errors, {})
        self.assertEqual(values["n"], 3)
        self.assertIs(values["on"], True)
        values, errors = schema.check_values(params, {
            "code": "ams", "n": 9, "on": "maybe", "size": "xl", "net": "10.0.0.1/24",
            "gw": "10.0.0.1", "dt": "nope", "extra": 1})
        self.assertEqual(set(errors), {"code", "n", "on", "size", "net", "gw", "dt", "extra"})
        values, errors = schema.check_values(params, {})
        self.assertEqual(errors["code"], "Required.")
        self.assertEqual(errors["dt"], "Required.")
        self.assertEqual(values["n"], 2)
        self.assertIs(values["on"], False)


class PlaceholderTests(SimpleTestCase):
    ctx = {"n": 3, "on": True, "code": "AMS", "site": {"id": "1", "name": "Amsterdam"},
           "dt": {"id": "abc", "name": "C9300", "slug": ""}}

    def test_one_placeholder_keeps_its_type(self):
        self.assertEqual(schema.substitute("{{ n }}", self.ctx), 3)
        self.assertIs(schema.substitute("{{on}}", self.ctx), True)
        self.assertEqual(schema.substitute("{{ dt }}", self.ctx), "abc")

    def test_text_and_padding_and_attributes(self):
        self.assertEqual(schema.substitute("{{ code }}-SW{{ n:02 }}", self.ctx), "AMS-SW03")
        self.assertEqual(schema.substitute("{{ site.name }} {{ dt.name }}", self.ctx),
                         "Amsterdam C9300")

    def test_no_expressions(self):
        for bad in ("{{ n + 1 }}", "{{ code|upper }}", "{{ __class__ }}",
                    "{{ site.__dict__ }}", "{{ code.upper() }}", "{{ n:2 }}"):
            with self.subTest(bad=bad), self.assertRaises(schema.RenderError):
                schema.substitute(bad, self.ctx)

    def test_unknown_and_unclosed(self):
        with self.assertRaisesMessage(schema.RenderError, "Unknown name nope"):
            schema.substitute("{{ nope }}", self.ctx)
        with self.assertRaisesMessage(schema.RenderError, "not closed"):
            schema.substitute("{{ code", self.ctx)
        with self.assertRaisesMessage(schema.RenderError, "not closed"):
            schema.substitute("x {{ code }} }}", self.ctx)


class RenderTests(SimpleTestCase):
    def render(self, text, values=None):
        body = schema.load(text)
        params, errors = schema.normalise_parameters(body["parameters"])
        self.assertEqual(errors, [])
        vals, verrs = schema.check_values(params, values or {})
        self.assertEqual(verrs, {})
        return schema.render(body, params, vals, site={"id": "s", "name": "S"})

    def test_example_renders(self):
        steps, errors = self.render(BODY, {"code": "AMS"})
        self.assertEqual(errors, [])
        self.assertEqual([s.kind for s in steps],
                         ["rack", "device", "device", "interface", "cable", "vlan",
                          "prefix", "ip"])
        self.assertEqual(steps[2].fields["name"], "AMS-SW02")
        self.assertEqual(steps[2].fields["position"], 2)
        self.assertEqual(steps[2].ref, "sw2")

    def test_when_drops_and_count_zero(self):
        steps, _ = self.render(BODY, {"code": "AMS", "uplinks": False})
        self.assertNotIn("cable", [s.kind for s in steps])
        steps, errors = self.render(
            "parameters:\n  n: {type: integer, default: 0}\n"
            "objects:\n  - vlan: {count: '{{ n }}', vid: 1, name: x}\n")
        self.assertEqual((steps, errors), ([], []))

    def test_reference_errors(self):
        _, errors = self.render(
            "objects:\n"
            "  - vlan: {ref: v, vid: 1, name: a}\n"
            "  - device: {name: d, device_type: x, role: r, rack: v}\n"
            "  - interface: {device: nope, name: e0, type: virtual}\n"
            "  - vlan: {ref: v, vid: 2, name: b}\n")
        messages = " ".join(e["message"] for e in errors)
        self.assertIn("v is a vlan, not a rack", messages)
        self.assertIn("no earlier object has ref nope", messages)
        self.assertIn("ref v is used twice", messages)

    def test_field_errors(self):
        _, errors = self.render(
            "objects:\n"
            "  - rack: {name: r, colour: red}\n"
            "  - widget: {name: w}\n"
            "  - device: {name: d}\n"
            "  - rack: {name: r2, u_height: tall}\n"
            "  - cable: {a: {device: x}, b: {device: y, port: p}}\n")
        self.assertEqual(len(errors), 5)

    def test_count_cap(self):
        _, errors = self.render(
            f"objects:\n  - vlan: {{count: {schema.MAX_COUNT + 1}, vid: 1, name: x}}\n")
        self.assertIn("count", errors[0]["message"])

    def test_object_cap(self):
        text = "objects:\n" + "".join(
            f"  - vlan: {{count: 100, vid: 1, name: x{i}}}\n" for i in range(6))
        steps, errors = self.render(text)
        self.assertEqual(len(steps), schema.MAX_OBJECTS)
        self.assertIn("split the blueprint", errors[-1]["message"])

    def test_short_name_falls_back_to_the_name(self):
        body = schema.load(
            "objects:\n"
            "  - vlan: {vid: 1, name: '{{ site.short_name }}-{{ location.short_name }}'}\n"
            "  - vlan: {vid: 2, name: 'x{{ site.code }}x{{ location.code }}x'}\n")
        named = schema.render(body, [], {},
                              site={"id": "s", "name": "København HQ", "code": "KBH"},
                              location={"id": "l", "name": "Floor 1", "code": "F1"})[0]
        self.assertEqual([s.fields["name"] for s in named], ["KBH-F1", "xKBHxF1x"])
        unnamed = schema.render(body, [], {},
                                site={"id": "s", "name": "København HQ"},
                                location={"id": "l", "name": "Floor 1"})[0]
        self.assertEqual([s.fields["name"] for s in unnamed],
                         ["København HQ-Floor 1", "xxx"])
        self.assertEqual(schema.analyse(
            "objects:\n  - vlan: {vid: 1, name: '{{ site.short_name }}'}\n")["errors"], [])

    def test_short_name_only_on_site_and_location(self):
        ctx = {"dt": {"id": "a", "name": "C9300", "slug": ""}}
        with self.assertRaisesMessage(schema.RenderError, "only site and location"):
            schema.substitute("{{ dt.short_name }}", ctx)

    def test_analyse_counts_at_defaults(self):
        found = schema.analyse(BODY)
        self.assertEqual(found["errors"], [])
        self.assertEqual(found["summary"], {"rack": 1, "device": 2, "interface": 1,
                                            "cable": 1, "vlan": 1, "prefix": 1, "ip": 1})
        self.assertEqual(schema.summary_text({"rack": 1, "device": 2}), "1 rack · 2 devices")


# ── Through the API ──────────────────────────────────────────────────────

class Base(APITestCase):
    def setUp(self):
        org = Organization.objects.create(name="O", slug="o")
        self.tenant = Tenant.objects.create(org=org, name="T", slug="t")
        self.other = Tenant.objects.create(org=org, name="Other", slug="other")
        self.site_a = Site.objects.create(tenant=self.tenant, name="Amsterdam")
        self.site_b = Site.objects.create(tenant=self.tenant, name="Berlin")
        self.site_x = Site.objects.create(tenant=self.other, name="Theirs")
        mfr = Manufacturer.objects.create(tenant=self.tenant, name="Cisco", slug="cisco")
        self.dt = DeviceType.objects.create(tenant=self.tenant, manufacturer=mfr,
                                            model="C9300", u_height=1)
        for i in range(1, 49):
            InterfaceTemplate.objects.create(device_type=self.dt, name=f"Gi1/0/{i}",
                                             type="1000base-t")
        self.role = DeviceRole.objects.create(tenant=self.tenant, name="Access",
                                              slug="access")
        self.rack_role = RackRole.objects.create(tenant=self.tenant, name="Network",
                                                 slug="network")
        status_for(self.tenant)
        self.admin = User.objects.create_superuser("blueprints-root", password="x")
        self.login(self.admin)
        self.blueprint = Blueprint.objects.create(
            tenant=self.tenant, name="Branch", slug="branch", body=BODY,
            **_derived(BODY))

    def login(self, user, tenant=None):
        self.client.force_login(user)
        s = self.client.session
        s["current_tenant_id"] = str((tenant or self.tenant).id)
        s.save()

    def ok(self, r, code=200):
        self.assertEqual(r.status_code, code, r.content)
        return r.json() if r.content else None

    def target(self, site=None, **values):
        return {"site_id": str((site or self.site_a).pk),
                "values": {"code": "AMS", **values}}

    def plan(self, blueprint=None, **kw):
        return self.client.post(f"{BLUEPRINTS}{(blueprint or self.blueprint).pk}/plan/",
                                kw or self.target(), format="json")

    def deploy(self, token, blueprint=None, body=None):
        body = body or self.target()
        return self.client.post(f"{BLUEPRINTS}{(blueprint or self.blueprint).pk}/deploy/",
                                {**body, "token": token}, format="json")

    def member(self, name, grants, sites=None, tenant=None):
        user = User.objects.create_user(name, password="x")
        profile, _ = UserProfile.objects.get_or_create(user=user)
        profile.tenants.add(tenant or self.tenant)
        for i, (types, actions) in enumerate(grants):
            p = ObjectPermission.objects.create(
                name=f"{name}-{i}", object_types=types, actions=actions)
            p.users.add(user)
            p.tenants.add(tenant or self.tenant)
            if sites:
                p.sites.set(sites)
        return user

    def counts(self):
        return (Rack.objects.count(), Device.objects.count(), Interface.objects.count(),
                Cable.objects.count(), VLAN.objects.count(), Prefix.objects.count(),
                IPAddress.objects.count(), BlueprintDeployment.objects.count(),
                BlueprintDeploymentObject.objects.count())


def _derived(body):
    found = schema.analyse(body)
    return {"parameters": found["parameters"], "summary": found["summary"]}


MAKES = ["rack", "device", "interface", "cable", "vlan", "prefix", "ipaddress"]


class CatalogTests(Base):
    def test_create_derives_parameters_and_summary(self):
        d = self.ok(self.client.post(BLUEPRINTS, {"name": "Rack 42U", "body": BODY},
                                     format="json"), 201)
        self.assertEqual(d["slug"], "rack-42u")
        self.assertEqual(d["version"], 1)
        self.assertEqual([p["name"] for p in d["parameters"]],
                         ["code", "switches", "mgmt", "gw", "uplinks"])
        self.assertEqual(d["summary_text"],
                         "1 rack · 2 devices · 1 interface · 1 cable · 1 VLAN · 1 prefix · "
                         "1 IP address")
        self.assertIsNone(d["owning_site"])

    def test_bad_body_is_refused_with_where(self):
        r = self.client.post(BLUEPRINTS, {"name": "X", "body": "objects:\n  - widget: {}\n"},
                             format="json")
        self.assertEqual(r.status_code, 400)
        self.assertIn("objects[1]", r.json()["body"][0])

    def test_version_goes_up_only_when_the_body_changes(self):
        url = f"{BLUEPRINTS}{self.blueprint.pk}/"
        self.ok(self.client.patch(url, {"description": "x"}, format="json"))
        self.assertEqual(Blueprint.objects.get(pk=self.blueprint.pk).version, 1)
        d = self.ok(self.client.patch(url, {"body": BODY.replace("u_height: 42",
                                                                 "u_height: 48")},
                                      format="json"))
        self.assertEqual(d["version"], 2)

    def test_check_does_not_save(self):
        r = self.ok(self.client.post(f"{BLUEPRINTS}check/", {"body": BODY}, format="json"))
        self.assertEqual(r["errors"], [])
        self.assertEqual(r["summary"]["device"], 2)
        self.assertTrue(r["ok"])
        r = self.ok(self.client.post(f"{BLUEPRINTS}check/", {"body": "a: *x"}, format="json"))
        self.assertTrue(r["errors"])
        self.assertFalse(r["ok"])
        bad = BODY.replace("  - vlan: {ref: users", "  - vlan: {ref: users, colour: red")
        r = self.ok(self.client.post(f"{BLUEPRINTS}check/", {"body": bad}, format="json"))
        line = BODY.splitlines().index(
            next(x for x in BODY.splitlines() if x.startswith("  - vlan:"))) + 1
        self.assertEqual(r["error"]["line"], line)
        self.assertIn("colour", r["error"]["message"])

    def test_names_are_unique_per_tenant(self):
        r = self.client.post(BLUEPRINTS, {"name": "Branch"}, format="json")
        self.assertEqual(r.status_code, 400)
        self.assertIn("already exists", str(r.json()))

    def test_blueprints_are_audited(self):
        self.ok(self.client.post(BLUEPRINTS, {"name": "New", "body": ""}, format="json"), 201)
        self.assertTrue(ChangeLogEntry.objects.filter(
            object_type="blueprints.blueprint", action="create").exists())


class ReviewAndApplyTests(Base):
    def test_review_writes_nothing_and_says_what_it_makes(self):
        before = self.counts()
        p = self.ok(self.plan())
        self.assertEqual(self.counts(), before)
        self.assertTrue(p["ok"], p)
        self.assertTrue(p["token"])
        kinds = [o["kind"] for o in p["objects"]]
        self.assertEqual(kinds, ["rack", "device", "device", "interface", "cable", "vlan",
                                 "prefix", "ip"])
        sw1 = p["objects"][1]
        self.assertEqual(sw1["name"], "AMS-SW01")
        self.assertIn(["Type", "Cisco C9300"], sw1["detail"])
        self.assertIn(["Interfaces", "48"], sw1["detail"])
        self.assertIn(["Rack", "AMS-R1 U1"], sw1["detail"])
        self.assertIsNone(sw1["id"])
        self.assertEqual(p["summary_text"].split(" · ")[0], "1 rack")

    def test_dry_run_equals_apply(self):
        p = self.ok(self.plan())
        r = self.ok(self.deploy(p["token"]), 201)
        strip = [{k: v for k, v in o.items() if k not in ("id",)} for o in r["objects"]]
        planned = [{k: v for k, v in o.items() if k not in ("id",)} for o in p["objects"]]
        self.assertEqual(strip, planned)
        self.assertEqual(Device.objects.filter(site=self.site_a).count(), 2)
        sw1 = Device.objects.get(name="AMS-SW01")
        self.assertEqual(sw1.rack.name, "AMS-R1")
        self.assertEqual(sw1.interfaces.count(), 49)  # 48 from the type + Vlan10
        cable = Cable.objects.get()
        self.assertEqual(cable.terminations.count(), 2)
        self.assertEqual(VLAN.objects.get().site, self.site_a)
        prefix = Prefix.objects.get(cidr="10.9.0.0/24")
        self.assertEqual(prefix.vlan.vlan_id, 10)
        ip = IPAddress.objects.get(assigned_interface__name="Vlan10")
        self.assertEqual(ip.assigned_interface.device, sw1)
        dep = BlueprintDeployment.objects.get()
        self.assertEqual(dep.items.count(), 8)
        self.assertEqual(dep.site, self.site_a)
        self.assertEqual(dep.values["code"], "AMS")
        self.assertEqual(dep.blueprint_version, 1)
        self.assertEqual(r["deployment"]["id"], str(dep.pk))
        self.assertTrue(all(o["id"] for o in r["objects"]))

    def test_every_change_log_entry_carries_the_cause(self):
        p = self.ok(self.plan())
        self.ok(self.deploy(p["token"]), 201)
        dep = BlueprintDeployment.objects.get()
        self.assertEqual(dep.cause, f"Deployed from blueprint Branch v1 (deployment #{dep.numid})")
        made = ChangeLogEntry.objects.filter(
            object_type__in=[f"api.{m}" for m in MAKES], action="create")
        self.assertTrue(made.exists())
        self.assertEqual(set(made.values_list("cause", flat=True)), {dep.cause})
        # The interface the blueprint adds; the ones a device type stamps are
        # written in bulk and never logged one by one, as on a normal create.
        self.assertEqual(made.filter(object_type="api.interface").count(), 1)
        self.assertTrue(ChangeLogEntry.objects.filter(
            object_type="blueprints.blueprintdeployment", object_id=str(dep.pk)).exists())

    def test_location_is_used(self):
        from api.models import Location

        loc = Location.objects.create(tenant=self.tenant, site=self.site_a, name="Hall",
                                      slug="hall")
        body = {**self.target(), "location_id": str(loc.pk)}
        p = self.ok(self.client.post(f"{BLUEPRINTS}{self.blueprint.pk}/plan/", body,
                                     format="json"))
        self.ok(self.client.post(f"{BLUEPRINTS}{self.blueprint.pk}/deploy/",
                                 {**body, "token": p["token"]}, format="json"), 201)
        self.assertEqual(Rack.objects.get().location, loc)
        self.assertEqual(Device.objects.get(name="AMS-SW01").location, loc)

    def test_errors_sit_on_their_object(self):
        Device.objects.create(tenant=self.tenant, name="AMS-SW02", site=self.site_a,
                              device_type=self.dt, role=self.role)
        before = self.counts()
        p = self.ok(self.plan())
        self.assertFalse(p["ok"])
        self.assertEqual(p["token"], "")
        sw2 = p["objects"][2]
        self.assertTrue(sw2["errors"])
        self.assertEqual(p["objects"][1]["errors"], [])
        # The cable needs sw2: it says so instead of a second unrelated error.
        cable = p["objects"][4]
        self.assertIn("sw2 was not made", " ".join(cable["errors"]))
        self.assertEqual(self.counts(), before)

    def test_value_errors_come_back_by_parameter(self):
        p = self.ok(self.plan(**self.target(code="ams", switches=9)))
        self.assertFalse(p["ok"])
        self.assertEqual(set(p["value_errors"]), {"code", "switches"})
        self.assertEqual(p["objects"], [])

    def test_unknown_catalog_names_are_explained(self):
        body = BODY.replace("role: access", "role: core")
        d = Blueprint.objects.create(tenant=self.tenant, name="B2", slug="b2", body=body,
                                  **_derived(body))
        p = self.ok(self.plan(blueprint=d, **self.target()))
        self.assertIn("No device role core", " ".join(p["objects"][1]["errors"]))

    def test_object_parameter(self):
        body = BODY.replace("parameters:\n",
                            "parameters:\n  model: {type: object, object: devicetype}\n"
                            ).replace("device_type: C9300", 'device_type: "{{ model }}"')
        d = Blueprint.objects.create(tenant=self.tenant, name="B3", slug="b3", body=body,
                                  **_derived(body))
        p = self.ok(self.plan(blueprint=d, **self.target(model=str(self.dt.pk))))
        self.assertTrue(p["ok"], p)
        p = self.ok(self.plan(blueprint=d, **self.target()))
        self.assertEqual(p["value_errors"], {"model": "Required."})


class TakenNameTests(Base):
    def test_a_second_deploy_at_the_same_site_names_what_is_taken(self):
        first = self.ok(self.plan())
        self.ok(self.deploy(first["token"]), 201)
        again = self.ok(self.plan())
        self.assertFalse(again["ok"])
        rack = next(o for o in again["objects"] if o["kind"] == "rack")
        self.assertEqual(rack["errors"], ["AMS-R1 already exists here."])
        cable = next(o for o in again["objects"] if o["kind"] == "cable")
        self.assertEqual(cable["name"], "Cable")


class AllOrNothingTests(Base):
    def test_a_failure_part_way_leaves_nothing(self):
        p = self.ok(self.plan())
        before = self.counts()
        real = engine._create
        calls = []

        def flaky(request, kind, payload, tenant):
            calls.append(kind)
            if len(calls) == 5:  # the cable, after a rack, two devices, an interface
                from rest_framework.exceptions import ValidationError

                raise ValidationError({"a": "Port is in use."})
            return real(request, kind, payload, tenant)

        with mock.patch.object(engine, "_create", side_effect=flaky):
            r = self.deploy(p["token"])
        self.assertEqual(r.status_code, 409, r.content)
        self.assertEqual(self.counts(), before)
        self.assertFalse(ChangeLogEntry.objects.filter(cause__startswith="Deployed").exists())
        body = r.json()
        self.assertIn("changed since the review", body["reason"])
        self.assertIn("Port is in use", " ".join(body["plan"]["objects"][4]["errors"]))

    def test_a_name_taken_after_the_review_is_a_conflict(self):
        p = self.ok(self.plan())
        Device.objects.create(tenant=self.tenant, name="AMS-SW02", site=self.site_a,
                              device_type=self.dt, role=self.role)
        before = self.counts()
        r = self.deploy(p["token"])
        self.assertEqual(r.status_code, 409)
        self.assertEqual(self.counts(), before)
        fresh = r.json()["plan"]
        self.assertFalse(fresh["ok"])
        self.assertTrue(fresh["objects"][2]["errors"])

    def test_unexpected_error_rolls_back_too(self):
        p = self.ok(self.plan())
        before = self.counts()
        real = engine._create
        calls = []

        def boom(request, kind, payload, tenant):
            calls.append(kind)
            if len(calls) == 3:
                raise RuntimeError("disk on fire")
            return real(request, kind, payload, tenant)

        with mock.patch.object(engine, "_create", side_effect=boom), \
                self.assertRaises(RuntimeError):
            self.deploy(p["token"])
        self.assertEqual(self.counts(), before)


class ConflictTests(Base):
    def test_without_a_review_is_a_conflict(self):
        r = self.deploy("")
        self.assertEqual(r.status_code, 409)
        self.assertIn("Review the blueprint", r.json()["reason"])
        self.assertTrue(r.json()["plan"]["token"])
        self.assertEqual(Device.objects.count(), 0)

    def test_a_used_catalog_row_that_changed_is_a_conflict(self):
        p = self.ok(self.plan())
        self.role.name = "Access switches"
        self.role.save()
        r = self.deploy(p["token"])
        self.assertEqual(r.status_code, 409)
        fresh = r.json()["plan"]
        self.assertNotEqual(fresh["token"], p["token"])
        self.assertEqual(Device.objects.count(), 0)
        # Apply with the fresh review works.
        self.ok(self.deploy(fresh["token"]), 201)

    def test_a_changed_blueprint_is_a_conflict(self):
        p = self.ok(self.plan())
        self.ok(self.client.patch(f"{BLUEPRINTS}{self.blueprint.pk}/",
                                  {"body": BODY.replace("vid: 10", "vid: 20")},
                                  format="json"))
        r = self.deploy(p["token"])
        self.assertEqual(r.status_code, 409)
        self.assertEqual(Device.objects.count(), 0)

    def test_other_values_than_reviewed_are_a_conflict(self):
        p = self.ok(self.plan())
        r = self.deploy(p["token"], body=self.target(code="BER"))
        self.assertEqual(r.status_code, 409)

    def test_another_site_than_reviewed_is_a_conflict(self):
        p = self.ok(self.plan())
        r = self.deploy(p["token"], body=self.target(site=self.site_b))
        self.assertEqual(r.status_code, 409)


class PermissionTests(Base):
    BUILDS = (MAKES, ["view", "add"])

    def builder(self, name, *, deploy=True, sites=None, extra=()):
        grants = [(["*"], ["view"]), self.BUILDS, *extra]
        if deploy:
            grants.append((["blueprint"], ["deploy"]))
        return self.member(name, grants, sites=sites)

    def test_deploy_is_its_own_verb(self):
        user = self.builder("nodeploy", deploy=False,
                            extra=[(["blueprint"], ["view", "add", "change", "delete"])])
        self.login(user)
        r = self.plan()
        self.assertEqual(r.status_code, 403)
        self.assertIn("deploy blueprints", r.json()["detail"])
        self.assertFalse(self.ok(self.client.get(f"{BLUEPRINTS}{self.blueprint.pk}/"))
                         ["can_deploy"])

    def test_deploy_without_add_on_what_it_makes(self):
        user = self.member("deployonly", [(["*"], ["view"]), (["blueprint"], ["deploy"])])
        self.login(user)
        p = self.ok(self.plan())
        self.assertFalse(p["ok"])
        self.assertEqual(p["objects"][0]["errors"],
                         ["You don't have permission to add racks."])
        self.assertEqual(Rack.objects.count(), 0)

    def test_deploy_with_rights(self):
        user = self.builder("builder")
        self.login(user)
        p = self.ok(self.plan())
        self.assertTrue(p["ok"], p)
        self.ok(self.deploy(p["token"]), 201)
        self.assertEqual(BlueprintDeployment.objects.get().created_by, user)

    def test_deploy_grant_limited_to_sites(self):
        user = self.member("limited", [(["*"], ["view"]), self.BUILDS])
        p = ObjectPermission.objects.create(name="dep", object_types=["blueprint"],
                                            actions=["deploy"])
        p.users.add(user)
        p.tenants.add(self.tenant)
        p.sites.set([self.site_a])
        self.login(user)
        self.assertTrue(self.ok(self.plan())["ok"])
        r = self.plan(**self.target(site=self.site_b))
        self.assertEqual(r.status_code, 403)
        self.assertIn("only at Amsterdam", r.json()["detail"])

    def test_deploy_grant_with_constraints(self):
        user = self.member("constrained", [(["*"], ["view"]), self.BUILDS])
        p = ObjectPermission.objects.create(name="dep", object_types=["blueprint"],
                                            actions=["deploy"],
                                            constraints={"slug": "other"})
        p.users.add(user)
        p.tenants.add(self.tenant)
        self.login(user)
        self.assertEqual(self.plan().status_code, 403)

    def test_viewing_blueprints_needs_view(self):
        user = self.member("blind", [(MAKES, ["view", "add"]), (["blueprint"], ["deploy"])])
        self.login(user)
        self.assertEqual(self.plan().status_code, 403)


class SiteEditorTests(Base):
    """A site editor deploys a head-office blueprint only into their own site."""

    def setUp(self):
        super().setUp()
        from auth_api.api import assemble_site_role

        dep = DeploymentSettings.load()
        dep.enhanced_site_separation = True
        dep.save()
        self.editor = User.objects.create_user("local-it", password="x")
        profile, _ = UserProfile.objects.get_or_create(user=self.editor)
        profile.tenants.add(self.tenant)
        assemble_site_role(self.tenant, "editor", [self.site_a], user_ids=[self.editor.id])
        grant = ObjectPermission.objects.create(name="deploy", object_types=["blueprint"],
                                                actions=["deploy"])
        grant.users.add(self.editor)
        grant.tenants.add(self.tenant)
        self.login(self.editor)

    def test_a_site_role_alone_cables_at_its_site(self):
        # The site role adds cables whose ends are all at its sites.
        p = self.ok(self.plan())
        self.assertTrue(p["ok"], p)
        self.ok(self.deploy(p["token"]), 201)
        self.assertEqual(Cable.objects.filter(tenant=self.tenant).count(), 1)

    def test_head_office_blueprint_at_own_site(self):
        p = self.ok(self.plan())
        self.assertTrue(p["ok"], p)
        self.ok(self.deploy(p["token"]), 201)
        self.assertEqual(Device.objects.filter(site=self.site_a).count(), 2)

    def test_not_at_another_site(self):
        before = self.counts()
        r = self.plan(**self.target(site=self.site_b))
        # An unscoped deploy grant still makes nothing the editor can't add.
        if r.status_code == 200:
            self.assertFalse(r.json()["ok"])
            r2 = self.deploy("x", body=self.target(site=self.site_b))
            self.assertIn(r2.status_code, (400, 403, 409))
        else:
            self.assertIn(r.status_code, (400, 403))
        self.assertEqual(self.counts(), before)

    def test_not_at_another_site_with_a_site_limited_grant(self):
        ObjectPermission.objects.filter(name="deploy").first().sites.set([self.site_a])
        r = self.plan(**self.target(site=self.site_b))
        self.assertEqual(r.status_code, 403)

    def test_local_blueprint_deploys_only_at_its_site(self):
        local = Blueprint.objects.create(tenant=self.tenant, name="Local", slug="local",
                                      body=BODY, owning_site=self.site_b, **_derived(BODY))
        self.login(self.admin)
        r = self.plan(blueprint=local, **self.target(site=self.site_a))
        self.assertEqual(r.status_code, 400)
        self.assertIn("local to Berlin", str(r.json()))

    def test_editor_blueprints_are_local_to_their_site(self):
        d = self.ok(self.client.post(BLUEPRINTS, {"name": "Mine", "body": BODY},
                                     format="json"), 201)
        self.assertEqual(d["owning_site"]["id"], str(self.site_a.pk))

    def test_editor_sees_only_deployments_at_their_site(self):
        self.login(self.admin)
        for site, code, net in ((self.site_a, "AMS", "10.9.0"), (self.site_b, "BER", "10.8.0")):
            body = self.target(site=site, code=code, mgmt=f"{net}.0/24", gw=f"{net}.10/24")
            p = self.ok(self.client.post(f"{BLUEPRINTS}{self.blueprint.pk}/plan/", body,
                                         format="json"))
            self.ok(self.deploy(p["token"], body=body), 201)
        viewer = User.objects.create_user("viewer", password="x")
        UserProfile.objects.get_or_create(user=viewer)[0].tenants.add(self.tenant)
        from auth_api.api import assemble_site_role

        assemble_site_role(self.tenant, "viewer", [self.site_a], user_ids=[viewer.id])
        self.login(viewer)
        rows = self.ok(self.client.get(DEPLOYMENTS))["results"]
        self.assertEqual([r["site"]["name"] for r in rows], ["Amsterdam"])
        other = BlueprintDeployment.objects.get(site=self.site_b)
        self.assertEqual(self.client.get(f"{DEPLOYMENTS}{other.pk}/").status_code, 404)
        mine = self.ok(self.client.get(f"{DEPLOYMENTS}{rows[0]['id']}/"))
        self.assertEqual(len(mine["objects"]), 8)
        self.assertTrue(all(o["exists"] for o in mine["objects"]))


class TenantTests(Base):
    def test_other_tenants_blueprint_is_not_found(self):
        theirs = Blueprint.objects.create(tenant=self.other, name="X", slug="x", body=BODY,
                                       **_derived(BODY))
        self.assertEqual(self.plan(blueprint=theirs).status_code, 404)

    def test_other_tenants_site_is_refused(self):
        r = self.plan(**self.target(site=self.site_x))
        self.assertEqual(r.status_code, 400)
        self.assertIn("site_id", r.json())

    def test_other_tenants_catalog_rows_are_not_found(self):
        mfr = Manufacturer.objects.create(tenant=self.other, name="M", slug="m")
        DeviceType.objects.create(tenant=self.other, manufacturer=mfr, model="EX4300")
        theirs = DeviceType.objects.get(model="EX4300")
        body = BODY.replace("device_type: C9300", "device_type: EX4300")
        d = Blueprint.objects.create(tenant=self.tenant, name="B4", slug="b4", body=body,
                                  **_derived(body))
        p = self.ok(self.plan(blueprint=d))
        self.assertIn("No device type EX4300", " ".join(p["objects"][1]["errors"]))
        # By id through an object parameter: refused the same way.
        body = BODY.replace("parameters:\n",
                            "parameters:\n  model: {type: object, object: devicetype}\n"
                            ).replace("device_type: C9300", 'device_type: "{{ model }}"')
        d = Blueprint.objects.create(tenant=self.tenant, name="B5", slug="b5", body=body,
                                  **_derived(body))
        p = self.ok(self.plan(blueprint=d, **self.target(model=str(theirs.pk))))
        self.assertIn("model", p["value_errors"])
        self.assertEqual(Device.objects.count(), 0)

    def test_other_tenant_member_cannot_reach_blueprints(self):
        user = self.member("outsider", [(["*"], ["view", "add"]), (["blueprint"], ["deploy"])],
                           tenant=self.other)
        self.login(user, tenant=self.other)
        self.assertEqual(self.plan().status_code, 404)
        self.assertEqual(self.client.get(BLUEPRINTS).json()["count"], 0)
        self.assertEqual(self.client.get(DEPLOYMENTS).json()["count"], 0)


class RegistryTests(SimpleTestCase):
    def test_wired_into_the_registries(self):
        registry = _registry()
        self.assertIn("blueprint", registry)
        self.assertIn("blueprintdeployment", registry)
        self.assertNotIn("blueprintdeploymentobject", registry)
        self.assertEqual(CAPABILITY_VERBS["blueprint"], ["deploy"])
        self.assertEqual(CATALOG_SITE_PATHS["blueprint"], "owning_site")
        self.assertEqual(SITE_PATHS["blueprintdeployment"], "site")
        self.assertIn("blueprintdeployment", site_role_types())
        self.assertIn("blueprint", site_role_catalog_types())
        self.assertIn("blueprints.blueprintdeploymentobject", GENERIC_LINK_SCOPING)
        for label in ("blueprints.Blueprint", "blueprints.BlueprintDeployment"):
            self.assertIn(label, AUDITED_MODELS)

    def test_migrations_are_safe(self):
        self.assertEqual(problems(only_apps={"blueprints"}), [])


class DocExamplesTests(Base):
    """The examples in docs/features/blueprints/write.md parse, and the three
    worked examples deploy for real, so the docs can't drift."""

    def _blocks(self):
        import re
        from pathlib import Path

        text = (Path(__file__).resolve().parent.parent
                / "docs" / "features" / "blueprints" / "write.md").read_text()
        return re.findall(r"```yaml\n(.*?)```", text, re.S)

    def _examples(self):
        """The block of each worked example, by the anchor of its heading."""
        import re
        from pathlib import Path

        text = (Path(__file__).resolve().parent.parent
                / "docs" / "features" / "blueprints" / "write.md").read_text()
        out = []
        for anchor in ("small-branch-office", "a-wiring-closet", "office-vlans-guest-network-optional",
                       "access-closet-on-an-existing-core", "two-wiring-closets-on-one-floor",
                       "racks-and-a-tray-on-a-floor-plan"):
            section = text.split(f"{{#{anchor}}}\n", 1)[1].split("\n## ", 1)[0]
            out.append(re.search(r"```yaml\n(.*?)```", section, re.S).group(1))
        return out

    def _type(self, model, ports):
        mfr = Manufacturer.objects.get(slug="cisco")
        dt = DeviceType.objects.create(tenant=self.tenant, manufacturer=mfr, model=model,
                                       name=model, u_height=1)
        for name in ports:
            InterfaceTemplate.objects.create(device_type=dt, name=name, type="1000base-t")
        return dt

    def _deploy(self, body, values):
        n = Blueprint.objects.count()
        bp = Blueprint.objects.create(tenant=self.tenant, name=f"Doc {n}",
                                      slug=f"doc-{n}", body=body,
                                      **_derived(body))
        target = {"site_id": str(self.site_a.pk), "values": values}
        p = self.ok(self.plan(blueprint=bp, **target))
        self.assertTrue(p["ok"], p)
        return self.ok(self.deploy(p["token"], blueprint=bp, body=target), 201)

    def _children(self):
        """The blueprints the include examples name, by slug."""
        bodies = {"wiring-closet": self._examples()[1],
                  "access-closet": "parameters:\n  closet: {type: text, required: true}\n"
                                   "objects:\n  - rack: {name: '{{ closet }}'}\n"}

        def resolve(slug, version):
            return schema.Child(slug=slug, name=slug, version=version or 1,
                                body=bodies[slug])
        return resolve

    def test_shared_examples_are_the_docs_examples(self):
        """blueprints.examples (the assistant's guide) holds bodies from here."""
        from .examples import EXAMPLES

        examples = self._examples()
        for title, _slug, _shows, body in EXAMPLES:
            self.assertIn(body, examples, title)

    def test_every_example_parses_cleanly(self):
        blocks = self._blocks()
        self.assertGreaterEqual(len(blocks), 4)
        for block in blocks:
            self.assertEqual(schema.analyse(block, includes=self._children())["errors"], [],
                             block[:60])

    def test_the_include_example_deploys(self):
        closet, floor = self._examples()[1], self._examples()[4]
        for slug in ("access-switch", "core-switch"):
            DeviceRole.objects.create(tenant=self.tenant, name=slug, slug=slug)
        core = self._type("C9500", [f"Gi1/0/{i}" for i in range(1, 49)])
        Blueprint.objects.create(tenant=self.tenant, name="Wiring closet",
                                 slug="wiring-closet", body=closet, **_derived(closet))
        self.site_a.code = "AMS01"
        self.site_a.save(update_fields=["code"])
        r = self._deploy(floor, {"core": str(core.pk), "access": str(self.dt.pk)})
        self.assertEqual([g["path"] for g in r["includes"]], ["idf1", "idf2"])
        self.assertEqual(Device.objects.filter(name__startswith="AMS01-IDF").count(), 6)
        self.assertEqual(Cable.objects.count(), 2 * 2 + 1)

    def test_the_worked_examples_deploy(self):
        branch, closet, vlans = self._examples()[:3]
        for slug in ("router", "access-switch", "core-switch"):
            DeviceRole.objects.create(tenant=self.tenant, name=slug, slug=slug)
        router = self._type("ISR1100", ["Gi0/0", "Gi0/1"])
        core = self._type("C9500", [f"Gi1/0/{i}" for i in range(1, 49)])

        self.site_a.code = "AMS01"
        self.site_a.save(update_fields=["code"])
        self._deploy(branch, {"router": str(router.pk), "switch": str(self.dt.pk)})
        rtr = Device.objects.get(name="AMS01-RTR01")
        self.assertEqual(rtr.rack.name, "AMS01-R1")
        # The router takes over the .1 the gateway policy gave the prefix.
        gw = IPAddress.objects.get(ip_address="10.20.0.1")
        self.assertEqual(gw.assigned_interface.device, rtr)

        self._deploy(closet, {"closet": "IDF2", "switches": 3, "core": str(core.pk),
                              "access": str(self.dt.pk)})
        self.assertEqual(Device.objects.filter(name__startswith="AMS01-IDF2-SW").count(), 3)
        self.assertTrue(Rack.objects.filter(name="AMS01-IDF2").exists())
        self.assertEqual(Cable.objects.count(), 1 + 3)

        status_for(self.tenant, "reserved")
        self._deploy(vlans, {"base": "40", "guest": False})
        self.assertFalse(VLAN.objects.filter(name="guest").exists())
        self.assertEqual(Prefix.objects.filter(cidr__startswith="10.40.").count(), 2)

    def test_the_floor_plan_example_deploys(self):
        from api.models import FloorPlan, TrayType

        basket = TrayType.objects.create(tenant=self.tenant, name="Basket", width_mm=300)
        self._deploy(self._examples()[5], {"tray": str(basket.pk)})
        plan = FloorPlan.objects.get(name="Server room")
        self.assertEqual(sorted(plan.tiles.values_list("rack__name", "x")), [
            (f"Amsterdam-R0{n}", 0.5 + n * 1.5) for n in range(1, 5)])
        self.assertEqual(plan.trays.get().width_mm, 300)

    def test_the_example_on_an_existing_core_deploys(self):
        closet = self._examples()[3]
        DeviceRole.objects.create(tenant=self.tenant, name="Access", slug="access-switch")
        core = Device.objects.create(tenant=self.tenant, name="AMS01-CORE", site=self.site_a,
                                     device_type=self.dt, role=self.role)
        Interface.objects.create(device=core, name="Te1/1/1", type="10gbase-x-sfpp")
        supernet = Prefix.objects.create(tenant=self.tenant, cidr="10.60.0.0/16",
                                         site=self.site_a)
        Prefix.objects.create(tenant=self.tenant, cidr="10.60.0.0/24", site=self.site_a)
        self.site_a.code = "AMS01"
        self.site_a.save(update_fields=["code"])
        r = self._deploy(closet, {"core": str(core.pk), "supernet": str(supernet.pk),
                                  "access": str(self.dt.pk)})
        sw = Device.objects.get(name="AMS01-SW01")
        self.assertEqual(Prefix.objects.get(cidr="10.60.1.0/24").vlan.vlan_id, 100)
        ip = IPAddress.objects.get(assigned_interface__device=sw)
        self.assertEqual(ip.ip_address, "10.60.1.2")
        self.assertEqual(Cable.objects.count(), 1)
        roles = {o["name"]: o["role"] for o in r["objects"]}
        core_row = next(o for o in r["objects"] if o["name"] == "AMS01-CORE")
        self.assertEqual(core_row["notes"], ["Te1/1/1 cabled to AMS01-SW01 Gi1/0/48"])
        self.assertEqual(roles["AMS01-CORE"], "changed")
        self.assertEqual(roles["10.60.0.0/16"], "existing")
