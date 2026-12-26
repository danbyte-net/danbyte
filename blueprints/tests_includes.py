"""Blueprints that include other blueprints: expansion and refs, count and
when, cycles and depth, the cap after expansion, version pinning, who may
include what, and replaying stored bodies in Compare, Remove and staging."""
from __future__ import annotations

from django.test import SimpleTestCase

from api.models import Cable, Device, Rack
from auth_api.models import ObjectPermission
from planning.models import PlannedChange

from . import includes as including
from . import schema
from .models import Blueprint, BlueprintDeployment
from .tests import BLUEPRINTS, DEPLOYMENTS, MAKES, Base, _derived

PLANNED = "/api/planning/planned-changes/"

CLOSET = """\
parameters:
  closet: {type: text, required: true}
  switches: {type: integer, default: 2, min: 1, max: 4}
objects:
  - rack: {ref: r, name: "{{ site.short_name }}-{{ closet }}", role: network}
  - device:
      ref: "sw{{ index }}"
      count: "{{ switches }}"
      name: "{{ site.short_name }}-{{ closet }}-SW{{ index }}"
      device_type: C9300
      role: access
      rack: r
"""

CAMPUS = """\
parameters:
  closets: {type: integer, default: 2}
  extra: {type: boolean, default: false}
objects:
  - device: {ref: core, name: "{{ site.short_name }}-CORE", device_type: C9300, role: access}
  - include:
      blueprint: access-closet
      as: "closet{{ index }}"
      count: "{{ closets }}"
      values: {closet: "IDF{{ index }}", switches: 1}
  - include: {blueprint: access-closet, as: spare, when: "{{ extra }}",
              values: {closet: SPARE}}
  - cable:
      a: {device: core, port: Gi1/0/1}
      b: {device: closet1.sw1, port: Gi1/0/48}
"""


def _stub(bodies: dict):
    """A resolver over ``{slug: body}`` (version 1 each)."""
    def resolve(slug, version):
        if slug not in bodies:
            raise schema.RenderError(f"No blueprint {slug} that you can use here.")
        return schema.Child(slug=slug, name=slug.title(), version=version or 1,
                            body=bodies[slug])
    return resolve


def _render(text, bodies, values=None, chain=()):
    body = schema.load(text)
    params, errors = schema.normalise_parameters(body["parameters"])
    assert not errors, errors
    vals, verrs = schema.check_values(params, values or {})
    assert not verrs, verrs
    return schema.render(body, params, vals, site={"id": "", "name": "AMS"},
                         includes=_stub(bodies), chain=chain)


class ExpandTests(SimpleTestCase):
    def test_expansion_prefixes_refs_and_keeps_origin(self):
        steps, errors = _render(CAMPUS, {"access-closet": CLOSET})
        self.assertEqual(errors, [])
        self.assertEqual([s.ref for s in steps],
                         ["core", "closet1.r", "closet1.sw1", "closet2.r", "closet2.sw1", ""])
        sw = steps[2]
        self.assertEqual(sw.fields["rack"], "closet1.r")
        self.assertEqual(sw.fields["name"], "AMS-IDF1-SW1")
        self.assertEqual(sw.where, "closet1: objects[2] device #1")
        self.assertEqual(sw.origin[0]["slug"], "access-closet")
        self.assertEqual(schema.path_of(sw), "closet1")
        self.assertEqual(steps[-1].fields["b"]["device"], "closet1.sw1")
        groups = schema.groups(steps)
        self.assertEqual([(g["path"], g["start"], g["end"]) for g in groups],
                         [("closet1", 1, 2), ("closet2", 3, 4)])

    def test_when_and_count(self):
        steps, errors = _render(CAMPUS, {"access-closet": CLOSET},
                                {"closets": 0, "extra": True})
        # closet1 is not there, so the cable to it is an error.
        self.assertIn("no earlier object has ref closet1.sw1", errors[0]["message"])
        self.assertEqual({schema.path_of(s) for s in steps}, {"", "spare"})
        self.assertEqual(len([s for s in steps if s.kind == "device"]), 3)  # core + 2

    def test_missing_and_unknown_values_are_errors_on_the_include(self):
        parent = "objects:\n  - include: {blueprint: c, as: x}\n"
        _steps, errors = _render(parent, {"c": CLOSET})
        self.assertEqual(errors, [{"where": "objects[1] include",
                                   "message": "values.closet: Required."}])
        parent = "objects:\n  - include: {blueprint: c, as: x, values: {nope: 1, closet: A}}\n"
        _steps, errors = _render(parent, {"c": CLOSET})
        self.assertIn("c has no such setting", errors[0]["message"])

    def test_child_errors_land_on_the_include_row(self):
        child = "objects:\n  - rack: {name: x, role: '{{ nope }}'}\n"
        _steps, errors = _render("objects:\n  - include: {blueprint: c, as: x}\n",
                                 {"c": child})
        self.assertEqual(errors[0]["where"], "objects[1] include")
        self.assertIn("c v1: objects[1] rack: Unknown name nope.", errors[0]["message"])

    def test_cycles_are_refused_naming_the_chain(self):
        a = "objects:\n  - include: {blueprint: b, as: b1}\n"
        b = "objects:\n  - include: {blueprint: a, as: a1}\n"
        _steps, errors = _render(a, {"a": a, "b": b}, chain=("a",))
        self.assertIn("Includes go round: a → b → a.", errors[0]["message"])
        _steps, errors = _render("objects:\n  - include: {blueprint: a, as: me}\n",
                                 {"a": a}, chain=("a",))
        self.assertIn("Includes go round: a → a.", errors[0]["message"])

    def test_depth_is_three(self):
        def nest(child):
            return f"objects:\n  - include: {{blueprint: {child}, as: n}}\n"
        bodies = {"b": nest("c"), "c": nest("d"), "d": "objects:\n  - rack: {name: x}\n"}
        steps, errors = _render(nest("b"), bodies, chain=("a",))
        self.assertEqual(errors, [])
        self.assertEqual(steps[0].ref, "")
        self.assertEqual(steps[0].where, "n: n: n: objects[1] rack")
        self.assertEqual(len(steps[0].origin), 3)
        bodies["d"] = nest("e")
        bodies["e"] = "objects:\n  - rack: {name: x}\n"
        _steps, errors = _render(nest("b"), bodies, chain=("a",))
        self.assertIn("at most 3 deep: a → b → c → d → e", errors[0]["message"])

    def test_the_cap_counts_after_expansion(self):
        child = ("objects:\n  - rack: {name: 'r{{ index }}', count: 100}\n"
                 "  - rack: {name: 's{{ index }}', count: 100}\n")
        parent = "objects:\n  - include: {blueprint: c, as: 'x{{ index }}', count: 3}\n"
        steps, errors = _render(parent, {"c": child})
        self.assertEqual(len(steps), schema.MAX_OBJECTS)
        self.assertIn("More than 500 objects", errors[-1]["message"])

    def test_as_names_are_checked(self):
        bodies = {"c": "objects: []\n"}
        _s, errors = _render("objects:\n  - include: {blueprint: c, as: 'a.b'}\n", bodies)
        self.assertIn("as is a name", errors[0]["message"])
        _s, errors = _render("objects:\n  - include: {blueprint: c, as: x}\n"
                             "  - include: {blueprint: c, as: x}\n", bodies)
        self.assertIn("as x is used twice", errors[0]["message"])

    def test_object_settings_pass_through_by_type(self):
        child = ("parameters:\n  dt: {type: object, object: devicetype}\n"
                 "objects:\n  - device: {name: d, device_type: '{{ dt }}', role: r}\n")
        parent_ok = ("parameters:\n  model: {type: object, object: devicetype}\n"
                     "objects:\n  - include: {blueprint: c, as: x, values: {dt: '{{ model }}'}}\n")
        found = schema.analyse(parent_ok, includes=_stub({"c": child}))
        self.assertEqual(found["errors"], [])
        self.assertEqual(found["summary"], {"device": 1})
        parent_bad = parent_ok.replace("object: devicetype", "object: platform", 1)
        found = schema.analyse(parent_bad, includes=_stub({"c": child}))
        self.assertIn("model is not a device type", found["errors"][0]["message"])

    def test_nested_counts_stop_at_the_expansion_budget(self):
        # b -> c -> d, 128 copies each and nothing made: without a budget
        # that is two million lookups.
        n = schema.MAX_COUNT
        bodies = {
            "b": f"objects:\n  - include: {{blueprint: c, as: 'c{{{{ index }}}}', count: {n}}}\n",
            "c": f"objects:\n  - include: {{blueprint: d, as: 'd{{{{ index }}}}', count: {n}}}\n",
            "d": "objects: []\n",
        }
        calls = []
        stub = _stub(bodies)

        def counting(slug, version):
            calls.append(slug)
            return stub(slug, version)

        top = f"objects:\n  - include: {{blueprint: b, as: 'b{{{{ index }}}}', count: {n}}}\n"
        found = schema.analyse(top, includes=counting)
        self.assertLessEqual(len(calls), schema.MAX_EXPANSION)
        self.assertEqual(len(found["errors"]), 1)
        self.assertIn("expand to more than", found["errors"][0]["message"])

    def test_distinct_children_are_capped(self):
        many = schema.MAX_CHILDREN + 5

        def any_slug(slug, version):
            return schema.Child(slug=slug, name=slug, version=1, body="objects: []\n")

        top = ("objects:\n  - include: {blueprint: 'c{{ index }}', "
               f"as: 'x{{{{ index }}}}', count: {many}}}\n")
        found = schema.analyse(top, includes=any_slug)
        self.assertIn(f"At most {schema.MAX_CHILDREN} different blueprints",
                      found["errors"][0]["message"])

    def test_included_text_is_capped(self):
        big = "objects: []\n" + "#" * (60 * 1024)

        def any_slug(slug, version):
            return schema.Child(slug=slug, name=slug, version=1, body=big)

        top = ("objects:\n  - include: {blueprint: 'c{{ index }}', "
               "as: 'x{{ index }}', count: 20}\n")
        found = schema.analyse(top, includes=any_slug)
        self.assertIn("hold more than 1024 KB together", found["errors"][0]["message"])

    def test_without_a_resolver_an_include_is_an_error(self):
        found = schema.analyse("objects:\n  - include: {blueprint: c, as: x}\n")
        self.assertIn("read when the blueprint is saved", found["errors"][0]["message"])


class _Includes(Base):
    def setUp(self):
        super().setUp()
        self.closet = Blueprint.objects.create(
            tenant=self.tenant, name="Access closet", slug="access-closet", body=CLOSET,
            **_derived(CLOSET))
        self.campus = Blueprint.objects.create(
            tenant=self.tenant, name="Campus", slug="campus", body=CAMPUS,
            parameters=_derived(CAMPUS)["parameters"])

    def at(self, site=None, **values):
        return {"site_id": str((site or self.site_a).pk), "values": values}

    def review(self, bp=None, **kw):
        return self.ok(self.plan(blueprint=bp or self.campus, **(kw or self.at())))

    def apply(self, bp=None, target=None):
        bp = bp or self.campus
        target = target or self.at()
        p = self.ok(self.plan(blueprint=bp, **target))
        self.assertTrue(p["ok"], p)
        r = self.ok(self.deploy(p["token"], blueprint=bp, body=target), 201)
        return BlueprintDeployment.objects.get(pk=r["deployment"]["id"]), r

    def new_version(self, bp, body):
        bp.body = body
        bp.version += 1
        bp.save()


class DeployTests(_Includes):
    def test_review_groups_rows_and_names_the_version(self):
        p = self.review()
        self.assertTrue(p["ok"], p)
        self.assertEqual(p["summary_text"], "2 racks · 3 devices · 1 cable")
        self.assertEqual([g["path"] for g in p["includes"]], ["closet1", "closet2"])
        self.assertEqual(p["includes"][0]["name"], "Access closet")
        self.assertEqual(p["includes"][0]["version"], 1)
        rows = {o["name"]: o["include"] for o in p["objects"]}
        self.assertEqual(rows["Amsterdam-IDF1-SW1"], "closet1")
        self.assertEqual(rows["Amsterdam-CORE"], "")

    def test_apply_makes_everything_and_keeps_the_bodies(self):
        dep, r = self.apply()
        self.assertEqual(Device.objects.count(), 3)
        self.assertEqual(Rack.objects.count(), 2)
        cable = Cable.objects.get()
        self.assertEqual(cable.terminations.count(), 2)
        self.assertEqual(dep.includes["blueprints"][0]["body"], CLOSET)
        self.assertEqual(dep.includes["blueprints"][0]["version"], 1)
        d = self.ok(self.client.get(f"{DEPLOYMENTS}{dep.pk}/"))
        self.assertEqual([g["path"] for g in d["includes"]], ["closet1", "closet2"])
        self.assertNotIn("blueprints", d["includes"][0])
        by_name = {o["name"]: o["include"] for o in d["objects"]}
        self.assertEqual(by_name["Amsterdam-IDF2-SW1"], "closet2")
        self.assertEqual(by_name["Amsterdam-CORE"], "")

    def test_version_pinning(self):
        self.new_version(self.closet, CLOSET.replace("-SW{{ index }}", "-AS{{ index }}"))
        pinned = CAMPUS.replace("as: \"closet{{ index }}\"",
                                "as: \"closet{{ index }}\"\n      version: 1")
        self.campus.body = pinned
        self.campus.save()
        p = self.review()
        self.assertTrue(p["ok"], p)
        self.assertEqual(p["includes"][0]["version"], 1)
        self.assertIn("Amsterdam-IDF1-SW1", [o["name"] for o in p["objects"]])
        self.campus.body = CAMPUS
        self.campus.save()
        p = self.review()
        self.assertEqual(p["includes"][0]["version"], 2)
        self.assertIn("Amsterdam-IDF1-AS1", [o["name"] for o in p["objects"]])
        self.campus.body = pinned.replace("version: 1", "version: 7")
        self.campus.save()
        p = self.review()
        self.assertFalse(p["ok"])
        self.assertIn("access-closet has no v7.", p["errors"][0]["message"])

    def test_a_child_changed_since_the_review_is_a_conflict(self):
        p = self.review()
        self.new_version(self.closet, CLOSET.replace("max: 4", "max: 5"))
        r = self.deploy(p["token"], blueprint=self.campus, body=self.at())
        self.assertEqual(r.status_code, 409)

    def test_a_child_the_person_cannot_view(self):
        user = self.member("narrow", [
            (["site", "devicetype", "devicerole", "rackrole", "status", "manufacturer"],
             ["view"]),
            (MAKES, ["view", "add"]),
        ])
        perm = ObjectPermission.objects.create(
            name="campus-only", object_types=["blueprint"], actions=["view", "deploy"],
            constraints={"slug": "campus"})
        perm.users.add(user)
        perm.tenants.add(self.tenant)
        self.login(user)
        p = self.review()
        self.assertFalse(p["ok"])
        self.assertEqual(p["errors"][0]["where"], "objects[2] include #1")
        self.assertIn("No blueprint access-closet that you can use here",
                      p["errors"][0]["message"])
        self.assertEqual(Device.objects.count(), 0)

    def test_a_child_local_to_another_site(self):
        self.closet.owning_site = self.site_b
        self.closet.save()
        p = self.review()
        self.assertFalse(p["ok"])
        self.assertIn("local to Berlin; it can't be included at Amsterdam",
                      p["errors"][0]["message"])
        # At its own site it is fine.
        self.assertTrue(self.review(**self.at(site=self.site_b))["ok"])

    def test_another_tenants_slug_is_not_found(self):
        self.closet.delete()
        Blueprint.objects.create(tenant=self.other, name="Theirs", slug="access-closet",
                                 body=CLOSET)
        p = self.review()
        self.assertFalse(p["ok"])
        self.assertIn("No blueprint access-closet", p["errors"][0]["message"])


class ReplayTests(_Includes):
    def test_compare_after_the_child_changed_or_went(self):
        dep, _r = self.apply()
        self.new_version(self.closet, CLOSET.replace("-SW{{ index }}", "-AS{{ index }}"))
        c = self.ok(self.client.get(f"{DEPLOYMENTS}{dep.pk}/compare/"))
        self.assertTrue(c["ok"], c)
        self.assertFalse(c["differs"], c)
        self.closet.delete()
        c = self.ok(self.client.get(f"{DEPLOYMENTS}{dep.pk}/compare/"))
        self.assertTrue(c["ok"], c)
        self.assertFalse(c["differs"], c)
        Device.objects.get(name="Amsterdam-IDF2-SW1").delete()
        c = self.ok(self.client.get(f"{DEPLOYMENTS}{dep.pk}/compare/"))
        self.assertEqual(c["counts"]["missing"], 1)

    def test_remove_after_the_child_went(self):
        dep, _r = self.apply()
        self.closet.delete()
        r = self.ok(self.client.get(f"{DEPLOYMENTS}{dep.pk}/removal/"))
        self.assertTrue(r["ok"], r)
        self.ok(self.client.post(f"{DEPLOYMENTS}{dep.pk}/remove/",
                                 {"token": r["token"]}, format="json"))
        self.assertEqual((Device.objects.count(), Rack.objects.count(),
                          Cable.objects.count()), (0, 0, 0))

    def stage(self):
        p = self.review()
        r = self.ok(self.client.post(f"{BLUEPRINTS}{self.campus.pk}/stage/",
                                     {**self.at(), "token": p["token"]}, format="json"), 201)
        return (BlueprintDeployment.objects.get(pk=r["deployment"]["id"]),
                PlannedChange.objects.get(pk=r["planned_change"]["id"]))

    def test_staged_apply_uses_the_staged_child_body(self):
        dep, pc = self.stage()
        self.assertEqual(dep.includes["blueprints"][0]["body"], CLOSET)
        self.new_version(self.closet, CLOSET.replace("-SW{{ index }}", "-AS{{ index }}"))
        self.ok(self.client.post(f"{PLANNED}{pc.pk}/apply/", {}, format="json"))
        self.assertTrue(Device.objects.filter(name="Amsterdam-IDF1-SW1").exists())
        self.assertFalse(Device.objects.filter(name__contains="-AS").exists())

    def test_staged_apply_rechecks_each_child(self):
        _dep, pc = self.stage()
        self.closet.delete()
        r = self.client.post(f"{PLANNED}{pc.pk}/apply/", {}, format="json")
        self.assertEqual(r.status_code, 400, r.content)
        self.assertIn("Access closet was deleted", str(r.content))
        self.assertEqual(Device.objects.count(), 0)


class SaveTests(_Includes):
    def test_save_expands_for_the_summary(self):
        r = self.ok(self.client.patch(f"{BLUEPRINTS}{self.campus.pk}/",
                                      {"body": CAMPUS + "\n"}, format="json"))
        self.assertEqual(r["summary_text"], "2 racks · 3 devices · 1 cable")

    def test_a_cycle_is_refused_on_save(self):
        r = self.client.patch(f"{BLUEPRINTS}{self.closet.pk}/", {
            "body": CLOSET + "  - include: {blueprint: campus, as: loop, "
                             "values: {closets: 1}}\n"}, format="json")
        self.assertEqual(r.status_code, 400)
        self.assertIn("Includes go round: access-closet → campus → access-closet",
                      str(r.json()["body"]))

    def test_a_global_blueprint_includes_only_global_ones(self):
        self.closet.owning_site = self.site_b
        self.closet.save()
        r = self.client.patch(f"{BLUEPRINTS}{self.campus.pk}/", {"body": CAMPUS + "\n"},
                              format="json")
        self.assertEqual(r.status_code, 400)
        self.assertIn("a global blueprint includes only global ones", str(r.json()["body"]))
        # The editor's check reads it all the same.
        c = self.ok(self.client.post(f"{BLUEPRINTS}check/", {"body": CAMPUS}, format="json"))
        self.assertEqual(c["errors"], [])

    def test_a_scope_change_alone_rechecks_the_includes(self):
        self.closet.owning_site = self.site_b
        self.closet.save()
        r = self.client.patch(f"{BLUEPRINTS}{self.campus.pk}/",
                              {"owning_site_id": str(self.site_a.pk)}, format="json")
        self.assertEqual(r.status_code, 400, r.content)
        self.assertIn("local to Berlin", str(r.json()["body"]))
        self.campus.refresh_from_db()
        self.assertIsNone(self.campus.owning_site_id)
        # Its own site is fine.
        r = self.client.patch(f"{BLUEPRINTS}{self.campus.pk}/",
                              {"owning_site_id": str(self.site_b.pk)}, format="json")
        self.assertEqual(r.status_code, 200, r.content)

    def test_promote_keeps_the_includes_valid(self):
        self.closet.owning_site = self.site_b
        self.closet.save()
        self.campus.owning_site = self.site_b
        self.campus.save()
        r = self.client.post(f"{BLUEPRINTS}{self.campus.pk}/promote/", {}, format="json")
        self.assertEqual(r.status_code, 400, r.content)
        self.campus.refresh_from_db()
        self.assertEqual(self.campus.owning_site, self.site_b)

    def test_global_filter_for_the_picker(self):
        self.closet.owning_site = self.site_b
        self.closet.save()
        r = self.ok(self.client.get(f"{BLUEPRINTS}?picker=1&global=1"))
        self.assertNotIn("access-closet", [b["slug"] for b in r["results"]])
        r = self.ok(self.client.get(f"{BLUEPRINTS}?picker=1&usable_at={self.site_b.pk}"))
        self.assertIn("access-closet", [b["slug"] for b in r["results"]])

    def test_lookups_are_memoised(self):
        from django.test import RequestFactory

        request = RequestFactory().get("/")
        request.user = self.admin
        live = including.Live(request, self.tenant, site=self.site_a)
        live("access-closet", None)
        with self.assertRaises(schema.RenderError):
            live("nope", None)
        with self.assertNumQueries(0):
            live("access-closet", None)
            with self.assertRaisesMessage(schema.RenderError, "No blueprint nope"):
                live("nope", None)

    def test_used_by_reads_past_decoys(self):
        decoy = 'objects:\n  - rack: {name: "blueprint: access-closet", role: network}\n'
        for i in range(including.MAX_USED_BY + 10):
            Blueprint.objects.create(tenant=self.tenant, name=f"A decoy {i:03}",
                                     slug=f"decoy-{i}", body=decoy)
        r = self.ok(self.client.get(f"{BLUEPRINTS}{self.closet.pk}/used-by/"))
        self.assertEqual([b["slug"] for b in r["results"]], ["campus"])
        self.assertFalse(r["truncated"])

    def test_used_by(self):
        r = self.ok(self.client.get(f"{BLUEPRINTS}{self.closet.pk}/used-by/"))
        self.assertEqual([b["slug"] for b in r["results"]], ["campus"])
        self.assertEqual(self.ok(self.client.get(f"{BLUEPRINTS}{self.campus.pk}/used-by/")),
                         {"results": [], "truncated": False})
