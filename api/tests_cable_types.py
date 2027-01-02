"""Cable types (#644): the type and its "Sold in" rows, what a cable takes
from its type, the search, bulk edit, tenancy and sites."""
from __future__ import annotations

from django.contrib.auth.models import User
from rest_framework.test import APITestCase

from audit.models import ChangeLogEntry
from auth_api.models import ObjectPermission, UserProfile
from core.models import DeploymentSettings, Organization, Tenant

from . import cable_types
from .models import Cable, CableType, Device, Interface, Manufacturer, Site

BLUE, RED, NAVY = "#2563eb", "#dc2626", "#1d4ed8"


class _Base(APITestCase):
    def setUp(self):
        org = Organization.objects.create(name="O", slug="o")
        self.tenant = Tenant.objects.create(org=org, name="T", slug="t")
        self.other = Tenant.objects.create(org=org, name="U", slug="u")
        self.site = Site.objects.create(tenant=self.tenant, name="A")
        self.site_b = Site.objects.create(tenant=self.tenant, name="B")
        self.maker = Manufacturer.objects.create(tenant=self.tenant, name="Example Cables")
        self.n = 0
        self.ports = self._ports(self.site)
        self.login(User.objects.create_superuser("root", "r@x", "x"))

    def _ports(self, site, count=24):
        self.n += 1
        d = Device.objects.create(tenant=self.tenant, name=f"sw{self.n}", site=site)
        return [Interface.objects.create(device=d, name=f"p{i}") for i in range(count)]

    def login(self, user):
        self.client.force_login(user)
        s = self.client.session
        s["current_tenant_id"] = str(self.tenant.pk)
        s.save()

    def member(self, name, types, actions, sites=()):
        u = User.objects.create_user(name, password="x")
        UserProfile.objects.create(user=u, role="custom").tenants.add(self.tenant)
        p = ObjectPermission.objects.create(name=name, object_types=types, actions=actions)
        p.sites.set(sites)
        p.users.add(u)
        return u

    def ok(self, r, code=200):
        self.assertEqual(r.status_code, code, r.content)
        return r.json() if r.content else None

    def make_type(self, name="Cat6A patch", code=201, **extra):
        return self.ok(self.client.post("/api/cable-types/", {
            "name": name, "medium": "cat6a", **extra}, format="json"), code)

    def make_cable(self, a, b, code=201, **extra):
        return self.ok(self.client.post("/api/cables/", {
            "a": [{"kind": "interface", "id": str(a.pk)}],
            "b": [{"kind": "interface", "id": str(b.pk)}], **extra}, format="json"), code)

    def patch(self, path, code=200, **body):
        return self.ok(self.client.patch(path, body, format="json"), code)


class TypeTests(_Base):
    def test_create_with_rows_and_replace_them(self):
        t = self.make_type(manufacturer_id=str(self.maker.pk), outer_diameter_mm=5.8,
                           min_bend_mm=24, parts=[
                               {"part_number": "A-1", "length": "1", "color": BLUE},
                               {"part_number": "A-2", "length": "2", "color": BLUE.upper()}])
        self.assertEqual([p["color_name"] for p in t["parts"]], ["blue", "blue"])
        self.assertEqual(t["parts"][1]["color"], BLUE)
        keep = {**t["parts"][0], "part_number": "A-1b"}
        t = self.patch(f"/api/cable-types/{t['id']}/", parts=[
            keep, {"length": "50", "length_unit": "cm", "color": RED}])
        self.assertEqual(len(t["parts"]), 2)
        self.assertEqual(t["parts"][0]["id"], keep["id"])
        entry = next(e for e in ChangeLogEntry.objects.filter(
            object_id=t["id"], action="update") if "sold_in" in (e.changes or {}))
        self.assertEqual(entry.changes["sold_in"]["new"], ["50 cm · red", "A-1b · 1 m · blue"])

    def test_rows_are_checked(self):
        r = self.make_type(code=400, parts=[{"part_number": ""}])
        self.assertIn("part_number", r["parts"]["0"])
        r = self.make_type(code=400, parts=[{"length": "2"}, {"length": "2.00"}])
        self.assertEqual(r["parts"]["1"]["part_number"], ["The same as row 1."])
        other = self.make_type("Other", parts=[{"length": "2"}])
        mine = self.make_type("Mine")
        self.patch(f"/api/cable-types/{mine['id']}/", 400, parts=other["parts"])

    def test_sizes_are_numbers(self):
        cable = self.make_cable(*self.ports[:2])
        t = self.make_type()
        for value in ("nan", "inf", "-inf", "NaN"):
            for field in ("outer_diameter_mm", "min_bend_mm", "pitch_mm"):
                r = self.make_type("X", 400, **{field: value})
                self.assertEqual(list(r), [field], value)
                self.patch(f"/api/cable-types/{t['id']}/", 400, **{field: value})
                if field != "pitch_mm":
                    r = self.patch(f"/api/cables/{cable['id']}/", 400, **{field: value})
                    self.assertEqual(list(r), [field], value)

    def test_medium_is_required_and_known(self):
        self.assertIn("medium", self.make_type(code=400, medium=""))
        self.assertIn("medium", self.make_type(code=400, medium="string"))
        self.assertIn("fiber_count", self.make_type(code=400, fiber_count=2))
        self.assertIn("count", self.make_type(code=400, count=4))

    def test_name_is_taken_once(self):
        self.make_type()
        self.assertIn("name", self.make_type(code=400))

    def test_in_use_is_not_deleted(self):
        t = self.make_type()
        p = self.ports
        c = self.make_cable(p[0], p[1], cable_type_id=t["id"])
        r = self.ok(self.client.delete(f"/api/cable-types/{t['id']}/"), 409)
        self.assertEqual(r["detail"], "1 cable uses this type.")
        self.make_cable(p[2], p[3], cable_type_id=t["id"])
        r = self.ok(self.client.delete(f"/api/cable-types/{t['id']}/"), 409)
        self.assertEqual(r["detail"], "2 cables use this type.")
        Cable.objects.all().delete()
        self.ok(self.client.delete(f"/api/cable-types/{t['id']}/"), 204)
        self.assertTrue(c)

    def test_a_new_medium_goes_to_its_cables(self):
        t = self.make_type()
        c = self.make_cable(*self.ports[:2], cable_type_id=t["id"])
        self.patch(f"/api/cable-types/{t['id']}/", medium="cat7")
        self.assertEqual(Cable.objects.get(pk=c["id"]).type, "cat7")
        self.assertTrue(any("type" in (e.changes or {}) for e in ChangeLogEntry.objects.filter(
            object_id=c["id"], action="update")))

    def test_a_fibre_type_with_counted_cables_stays_fibre(self):
        t = self.make_type("Duplex", medium="mmf-om4", fiber_count=2)
        self.make_cable(*self.ports[:2], cable_type_id=t["id"])
        r = self.patch(f"/api/cable-types/{t['id']}/", 400, medium="cat6")
        self.assertEqual(r["medium"], ["1 cable of this type has a number of fibres."])

    def test_list_counts_and_searches(self):
        t = self.make_type(parts=[{"part_number": "XY-77"}])
        self.make_type("Fibre", medium="mmf-om4")
        self.make_cable(*self.ports[:2], cable_type_id=t["id"])
        rows = self.ok(self.client.get("/api/cable-types/?search=xy-7"))["results"]
        self.assertEqual([(r["name"], r["cable_count"]) for r in rows], [("Cat6A patch", 1)])

    def test_another_tenants_type(self):
        theirs = CableType.objects.create(tenant=self.other, name="X", medium="cat6")
        self.ok(self.client.get(f"/api/cable-types/{theirs.pk}/"), 404)
        self.assertIn("cable_type_id", self.make_cable(
            *self.ports[:2], code=400, cable_type_id=str(theirs.pk)))
        self.assertEqual(self.ok(self.client.get("/api/cable-types/search/"))["results"], [])

    def test_permission(self):
        self.make_type()
        self.login(self.member("cables", ["cable"], ["view"]))
        self.ok(self.client.get("/api/cable-types/"), 403)
        self.ok(self.client.get("/api/cable-types/search/"), 403)
        self.login(self.member("reader", ["cabletype"], ["view"]))
        self.assertEqual(len(self.ok(self.client.get("/api/cable-types/search/"))["results"]), 1)
        self.make_type("New", code=403)


class CableTests(_Base):
    def setUp(self):
        super().setUp()
        self.type = self.make_type(outer_diameter_mm=5.8, min_bend_mm=24)
        self.om4 = self.make_type("OM4 duplex", medium="mmf-om4", fiber_count=2)

    def test_the_type_gives_the_medium(self):
        p = self.ports
        c = self.make_cable(p[0], p[1], cable_type_id=self.type["id"])
        self.assertEqual((c["type"], c["cable_type"]["name"]), ("cat6a", "Cat6A patch"))
        r = self.make_cable(p[2], p[3], code=400, cable_type_id=self.type["id"], type="cat6")
        self.assertEqual(r["type"], ["The cable type Cat6A patch is CAT6a."])
        self.patch(f"/api/cables/{c['id']}/", 400, type="cat6")
        # Without the type the medium is the cable's own again.
        c = self.patch(f"/api/cables/{c['id']}/", cable_type_id=None, type="cat6")
        self.assertEqual((c["type"], c["cable_type"]), ("cat6", None))

    def test_fibres_come_with_the_type_once(self):
        p = self.ports
        self.assertEqual(self.make_cable(p[0], p[1], cable_type_id=self.om4["id"])[
            "fiber_count"], 2)
        c = self.make_cable(p[2], p[3], cable_type_id=self.om4["id"], fiber_count=12)
        self.assertEqual(c["fiber_count"], 12)
        c = self.patch(f"/api/cables/{c['id']}/", label="x")
        self.assertEqual(c["fiber_count"], 12)
        # And go when it is no fibre any more (#671).
        c = self.patch(f"/api/cables/{c['id']}/", cable_type_id=self.type["id"])
        self.assertEqual((c["type"], c["fiber_count"]), ("cat6a", None))

    def test_sizes_say_where_they_are_from(self):
        p = self.ports
        c = self.make_cable(p[0], p[1], cable_type_id=self.type["id"], outer_diameter_mm=6.2)
        c = self.ok(self.client.get(f"/api/cables/{c['id']}/"))
        self.assertEqual(c["sizes"], {
            "outer_diameter_mm": {"value": 6.2, "source": "cable"},
            "min_bend_mm": {"value": 24.0, "source": "type"}})
        self.patch(f"/api/cable-types/{self.type['id']}/", min_bend_mm=30)
        c = self.ok(self.client.get(f"/api/cables/{c['id']}/"))
        self.assertEqual(c["sizes"]["min_bend_mm"]["value"], 30)
        bare = self.make_cable(p[2], p[3], type="cat6")
        self.assertEqual(self.ok(self.client.get(f"/api/cables/{bare['id']}/"))["sizes"][
            "min_bend_mm"], {"value": None, "source": None})

    def test_the_drawing_gets_the_diameter_in_use(self):
        def diameter(**kw):
            return cable_types.outer_diameter(Cable(**kw))
        t = CableType.objects.get(pk=self.type["id"])
        self.assertEqual(diameter(cable_type=t), 5.8)
        self.assertEqual(diameter(cable_type=t, outer_diameter_mm=7), 7)
        self.assertIsNone(diameter(type="cat6"))

    def test_the_type_name_without_a_right_to_types(self):
        c = self.make_cable(*self.ports[:2], cable_type_id=self.type["id"])
        self.login(self.member("cables", ["cable"], ["view"]))
        self.assertEqual(self.ok(self.client.get(f"/api/cables/{c['id']}/"))["cable_type"][
            "name"], "Cat6A patch")

    def test_filter_and_facet(self):
        p = self.ports
        self.make_cable(p[0], p[1], cable_type_id=self.type["id"])
        self.make_cable(p[2], p[3], type="cat6")
        r = self.ok(self.client.get(f"/api/cables/?cable_type={self.type['id']}"))
        self.assertEqual(r["count"], 1)
        r = self.ok(self.client.get("/api/cables/?search=cat6a%20patch"))
        self.assertEqual(r["count"], 1)

    def test_bulk_edit(self):
        p = self.ports
        ids = [self.make_cable(p[i], p[i + 1], type="cat6")["id"] for i in (0, 2)]
        self.ok(self.client.post("/api/cables/bulk-update/", {
            "ids": ids, "fields": {"cable_type_id": self.om4["id"], "color": BLUE}},
            format="json"))
        for c in Cable.objects.all():
            self.assertEqual((c.type, str(c.cable_type_id), c.fiber_count, c.color),
                             ("mmf-om4", self.om4["id"], 2, BLUE))
        # Copper again: no fibres any more (#671). Not when they have names.
        body = {"ids": ids, "fields": {"cable_type_id": self.type["id"]}}
        named = Cable.objects.filter(pk=ids[1])
        named.update(strands={"1": {"label": "spare"}})
        self.assertIn("Its fibres have names", str(self.ok(
            self.client.post("/api/cables/bulk-update/", body, format="json"), 400)))
        self.assertEqual(Cable.objects.filter(type="mmf-om4").count(), 2)
        named.update(strands={})
        self.ok(self.client.post("/api/cables/bulk-update/", body, format="json"))
        self.assertEqual(set(Cable.objects.values_list("type", "fiber_count")),
                         {("cat6a", None)})
        fields = self.ok(self.client.get("/api/cables/bulk-edit-fields/"))["fields"]
        self.assertEqual([f["key"] for f in fields],
                         ["cable_type_id", "status_id", "color", "description"])


class SearchTests(_Base):
    def setUp(self):
        super().setUp()
        self.cat = self.make_type("Cat6A patch", manufacturer_id=str(self.maker.pk), parts=[
            {"part_number": f"C6-{color}-{n}", "length": n, "color": hexa}
            for color, hexa in (("B", BLUE), ("R", RED)) for n in ("0.5", "1", "2", "10", "12")])
        self.om4 = self.make_type("OM4 duplex", medium="mmf-om4", fiber_count=2,
                                  parts=[{"part_number": "F-2", "length": "200",
                                          "length_unit": "cm"}])

    def find(self, q, **kw):
        return [r["label"] for r in self.ok(self.client.get(
            "/api/cable-types/search/", {"q": q, **kw}))["results"]]

    def test_all_in_one_field(self):
        for q in ("cat6a blue 2", "2 cat6a blue", "blue 2m patch", "cat6a, blue, 2 m",
                  "example blu 200cm", "C6-B-2"):
            self.assertEqual(self.find(q)[0], "Cat6A patch, blue, 2 m", q)
        self.assertEqual(self.find("blue 0,5"), ["Cat6A patch, blue, 0.5 m"])
        self.assertEqual(self.find("om4 2m")[0], "OM4 duplex, 200 cm")
        self.assertEqual(self.find("multimode")[-1], "OM4 duplex")
        self.assertEqual(self.find("yellow"), [])

    def test_a_bare_number_is_not_part_of_another(self):
        found = self.find("cat6a blue 2")
        self.assertNotIn("Cat6A patch, blue, 12 m", found)

    def test_lengths_in_order_and_the_type_last(self):
        self.assertEqual(self.find("blue"), [
            f"Cat6A patch, blue, {n} m" for n in ("0.5", "1", "2", "10", "12")])
        self.assertEqual(self.find("cat6a")[-1], "Cat6A patch")
        self.assertEqual(len(self.find("", limit=3)), 3)
        self.ok(self.client.get("/api/cable-types/search/?limit=x"), 400)

    def test_last_used_first(self):
        p = self.ports
        self.make_cable(p[0], p[1], cable_type_id=self.cat["id"], color=RED, length="10")
        self.make_cable(p[2], p[3], cable_type_id=self.cat["id"], color=BLUE, length="1")
        rows = self.ok(self.client.get("/api/cable-types/search/"))["results"]
        self.assertEqual([r["label"] for r in rows[:2]],
                         ["Cat6A patch, blue, 1 m", "Cat6A patch, red, 10 m"])
        self.assertEqual([r["recent"] for r in rows[:3]], [True, True, False])
        # A length that was typed still comes before the last used.
        self.assertEqual(self.find("cat6a 2")[:2],
                         ["Cat6A patch, blue, 2 m", "Cat6A patch, red, 2 m"])

    def test_a_cut_length_counts_as_the_type(self):
        self.make_cable(*self.ports[:2], cable_type_id=self.om4["id"], length="3.2")
        self.assertEqual(self.find("")[0], "OM4 duplex")

    def test_color_names(self):
        for value, name in ((BLUE, "blue"), (NAVY, "blue"), (RED, "red"), ("#eab308", "yellow"),
                            ("#00b5c7", "aqua"), ("#71717a", "grey"), ("#18181b", "black"),
                            ("#ffffff", "white"), ("#7b4a12", "brown"), ("#16a34a", "green"),
                            ("#9333ea", "purple"), ("#ec4899", "pink"), ("#f97316", "orange"),
                            ("", ""), ("blue", "")):
            self.assertEqual(cable_types.color_name(value), name, value)


class SiteTests(_Base):
    """A type local to a site, with site separation on."""

    def setUp(self):
        super().setUp()
        dep = DeploymentSettings.load()
        dep.enhanced_site_separation = True
        dep.save()
        self.local = self.make_type("Local", owning_site_id=str(self.site_b.pk))
        self.b = self._ports(self.site_b, 6)

    def test_only_with_an_end_at_the_site(self):
        p = self.ports
        r = self.make_cable(p[0], p[1], code=400, cable_type_id=self.local["id"])
        self.assertEqual(r["cable_type_id"], ["Local is local to B."])
        c = self.make_cable(p[0], self.b[0], cable_type_id=self.local["id"])
        # Moved away from the site it has to go.
        self.patch(f"/api/cables/{c['id']}/", 400,
                   b=[{"kind": "interface", "id": str(p[1].pk)}])

    def test_bulk_edit_keeps_to_it(self):
        c = self.make_cable(*self.ports[:2])
        r = self.ok(self.client.post("/api/cables/bulk-update/", {
            "ids": [c["id"]], "fields": {"cable_type_id": self.local["id"]}}, format="json"), 400)
        self.assertIn("cable_type_id", r)

    def test_a_used_type_is_not_made_local(self):
        t = self.make_type("Global")
        self.make_cable(*self.ports[:2], cable_type_id=t["id"])
        r = self.ok(self.client.post(f"/api/cable-types/{t['id']}/assign-site/",
                                     {"site_id": str(self.site_b.pk)}, format="json"), 400)
        self.assertEqual(r["site_id"], "1 cable of this type has no end at B.")
        self.patch(f"/api/cable-types/{t['id']}/", 400, owning_site_id=str(self.site_b.pk))
        self.patch(f"/api/cable-types/{t['id']}/", owning_site_id=str(self.site.pk))

    def test_the_search_for_two_ends(self):
        """Either end's site may own the type, as saving the cable allows."""
        def found(*ports):
            q = "&".join(f"port=interface:{p.pk}" for p in ports)
            return {r["label"] for r in self.ok(
                self.client.get(f"/api/cable-types/search/?{q}"))["results"]}
        p, b = self.ports, self.b
        self.make_type("Global")
        self.assertEqual(found(), {"Global", "Local"})
        self.assertEqual(found(p[0]), {"Global"})
        self.assertEqual(found(p[0], p[1]), {"Global"})
        self.assertEqual(found(p[0], b[0]), {"Global", "Local"})
        for bad in ("interface", "interface:x", f"cabinet:{p[0].pk}"):
            self.ok(self.client.get("/api/cable-types/search/", {"port": bad}), 400)
        # With separation off a local type goes anywhere.
        dep = DeploymentSettings.load()
        dep.enhanced_site_separation = False
        dep.save()
        self.assertEqual(found(p[0]), {"Global", "Local"})

    def test_a_port_of_another_tenant_says_nothing(self):
        site = Site.objects.create(tenant=self.other, name="X")
        d = Device.objects.create(tenant=self.other, name="x", site=site)
        port = Interface.objects.create(device=d, name="p")
        rows = self.ok(self.client.get(
            f"/api/cable-types/search/?port=interface:{port.pk}"))["results"]
        self.assertEqual(rows, [])

    def test_the_search_for_one_site(self):
        self.make_type("Global")
        rows = self.ok(self.client.get(
            f"/api/cable-types/search/?usable_at={self.site.pk}"))["results"]
        self.assertEqual([r["label"] for r in rows], ["Global"])
