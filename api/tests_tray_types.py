"""Tray types (#645): what a tray gets from its type, the default of a site,
using a changed type again, rights and tenants (api/tray_types.py)."""
from core.models import Tenant, TenantSettings

from .models import FloorPlan, FloorPlanTray, Location, Site, TrayLaneSet, TrayType
from .tests_tray_lanes import DATA, POWER, _Lanes

LANES = [POWER, DATA]


class _Types(_Lanes):
    def setUp(self):
        super().setUp()
        self.basket = self.type_(name="Basket", kind="Wire basket", level="underfloor",
                                 width_mm=400, side_height_mm=110, lanes=LANES)

    def type_(self, status=201, **body):
        r = self.client.post("/api/tray-types/", body, format="json")
        self.assertEqual(r.status_code, status, r.content)
        return TrayType.objects.get(pk=r.json()["id"]) if status == 201 else r.json()

    def patch(self, obj, status=200, **body):
        what = "tray-types" if isinstance(obj, TrayType) else "floor-plan-trays"
        r = self.client.patch(f"/api/{what}/{obj.pk}/", body, format="json")
        self.assertEqual(r.status_code, status, r.content)
        obj.refresh_from_db()
        return r.json()

    def new_tray(self, status=201, **body):
        r = self.client.post("/api/floor-plan-trays/", {
            "floor_plan_id": str(self.plan.pk), "name": "New", "points": [[0, 18], [9, 18]],
            **body}, format="json")
        self.assertEqual(r.status_code, status, r.content)
        return FloorPlanTray.objects.get(pk=r.json()["id"]) if status == 201 else r.json()

    def apply(self, tray_type=None, status=200, **body):
        r = self.client.post(f"/api/tray-types/{(tray_type or self.basket).pk}/apply/", body,
                             format="json")
        self.assertEqual(r.status_code, status, r.content)
        return r.json()

    def names(self, tray):
        tray.refresh_from_db()
        return [x["name"] for x in tray.lane_set.lanes] if tray.lane_set else []


class TypeTests(_Types):
    def test_a_type_is_written_and_read(self):
        r = self.client.get(f"/api/tray-types/{self.basket.pk}/").json()
        self.assertEqual([x["name"] for x in r["lanes"]], ["Power", "Data"])
        self.assertEqual((r["width_mm"], r["tray_count"], r["is_default"]), (400, 0, False))
        self.assertNotIn("type_values", r)
        self.type_(status=400, name="Basket")
        self.type_(status=400, name="X", width_mm=5)
        self.assertIn("width_mm", self.type_(
            status=400, name="Y", lanes=[{"name": "A", "width_mm": 1}])["lanes"][0])

    def test_new_lanes_get_ids_of_their_own(self):
        """The same each time, and never one a lane has already."""
        body = {"lanes": [{"name": "A"}, {"name": "B"}]}
        a, b = self.type_(name="A", **body), self.type_(name="B", **body)
        ids = [x["id"] for x in a.lanes]
        self.assertEqual(len(set(ids)), 2)
        self.assertEqual(ids, [x["id"] for x in b.lanes])
        r = self.client.patch(f"/api/tray-types/{a.pk}/", {"lanes": [
            {"name": "New"}, {"id": ids[0], "name": "A"}]}, format="json")
        self.assertEqual(r.status_code, 200, r.content)
        new, kept = r.json()["lanes"]
        self.assertEqual(kept["id"], ids[0])
        self.assertNotEqual(new["id"], ids[0])

    def test_one_default_for_each_site(self):
        a = self.type_(name="A", is_default=True)
        b = self.type_(name="B", is_default=True)
        here = self.type_(name="C", is_default=True, owning_site_id=str(self.site.pk))
        a.refresh_from_db()
        b.refresh_from_db()
        self.assertEqual((a.is_default, b.is_default), (False, True))
        self.assertEqual(self.new_tray().tray_type, here)
        found = self.client.get(f"/api/tray-types/?default_for={self.plan.pk}").json()["results"]
        self.assertEqual([x["name"] for x in found], ["C"])
        here.delete()
        self.assertEqual(self.new_tray(name="N2").tray_type, b)

    def test_a_site_that_goes_takes_its_default_along(self):
        site = Site.objects.create(tenant=self.tenant, name="LON")
        self.type_(name="A", is_default=True)
        b = self.type_(name="B", is_default=True, owning_site_id=str(site.pk))
        site.delete()
        b.refresh_from_db()
        self.assertEqual((b.owning_site, b.is_default), (None, False))

    def test_a_type_of_another_tenant(self):
        other = Tenant.objects.create(org=self.org, name="U", slug="u")
        theirs = TrayType.objects.create(tenant=other, name="Theirs", is_default=True)
        self.assertEqual(self.client.get(f"/api/tray-types/{theirs.pk}/").status_code, 404)
        self.assertEqual(self.client.post(
            f"/api/tray-types/{theirs.pk}/apply/", {}, format="json").status_code, 404)
        self.patch(self.tray, status=400, tray_type_id=str(theirs.pk))
        self.new_tray(status=400, tray_type_id=str(theirs.pk))
        self.assertIsNone(self.new_tray().tray_type)

    def test_a_type_of_another_site(self):
        TenantSettings.objects.update_or_create(tenant=self.tenant, defaults={
            "override_separation": True, "enhanced_site_separation": True})
        site = Site.objects.create(tenant=self.tenant, name="LON")
        far = TrayType.objects.create(tenant=self.tenant, name="Far", owning_site=site)
        self.patch(self.lone, status=400, tray_type_id=str(far.pk))
        self.new_tray(status=400, tray_type_id=str(far.pk))
        r = self.client.post("/api/floor-plan-trays/bulk-update/", {
            "ids": [str(self.lone.pk)], "fields": {"tray_type_id": str(far.pk)}}, format="json")
        self.assertEqual(r.status_code, 400)

    def test_rights(self):
        reader = self.member("reader", [(["traytype", "floorplantray", "floorplan"], ["view"])])
        self.client.force_login(reader)
        self.assertEqual(self.client.get("/api/tray-types/").json()["count"], 1)
        self.type_(status=403, name="No")
        self.patch(self.basket, status=403, name="No")
        self.client.force_login(self.member("nobody", [(["floorplantray"], ["view"])]))
        self.assertEqual(self.client.get("/api/tray-types/").status_code, 403)

    def test_the_default_needs_the_right_to_change_the_one_before(self):
        self.patch(self.basket, is_default=True)
        adder = self.member("adder", [(["traytype"], ["view", "add"])])
        self.client.force_login(adder)
        self.assertIn("is_default", self.type_(status=400, name="Mine", is_default=True))
        self.type_(name="Mine")


class TrayTests(_Types):
    def test_a_new_tray_gets_its_type(self):
        t = self.new_tray(tray_type_id=str(self.basket.pk), width_mm=250)
        self.assertEqual((t.kind, t.level, t.width_mm, t.side_height_mm),
                         ("Wire basket", "underfloor", 250, 110))
        self.assertEqual(self.names(t), ["Power", "Data"])
        r = self.client.get(f"/api/floor-plan-trays/{t.pk}/").json()
        self.assertEqual(r["type_changes"], ["width_mm"])
        self.assertEqual(r["tray_type"]["name"], "Basket")

    def test_the_default_and_no_type(self):
        self.patch(self.basket, is_default=True)
        self.assertEqual(self.names(self.new_tray()), ["Power", "Data"])
        none = self.new_tray(name="N2", points=[[20, 18], [29, 18]], tray_type_id=None)
        self.assertEqual((none.tray_type, none.width_mm, none.level), (None, None, "overhead"))
        # One that joins a run leaves the lanes of the run alone.
        joined = self.new_tray(name="N3", points=[[9, 15], [9, 12]], level="overhead")
        self.assertEqual(joined.tray_type, self.basket)
        self.assertEqual((self.names(joined), self.names(self.lone)), ([], []))

    def test_a_type_for_a_tray_gives_its_run_the_lanes(self):
        self.patch(self.tray, tray_type_id=str(self.basket.pk), level="overhead")
        self.assertEqual(self.tray.level, "overhead")
        self.assertEqual(self.names(self.on), ["Power", "Data"])
        self.on.refresh_from_db()
        self.assertEqual((self.on.width_mm, self.on.tray_type), (None, None))
        # The same type again changes nothing that was set since.
        self.patch(self.tray, width_mm=300)
        self.patch(self.tray, tray_type_id=str(self.basket.pk))
        self.assertEqual(self.tray.width_mm, 300)
        # No type: it keeps what it has.
        self.patch(self.tray, tray_type_id=None)
        self.assertEqual((self.tray.width_mm, self.tray.type_values), (300, None))
        self.assertEqual(self.names(self.tray), ["Power", "Data"])

    def test_a_run_keeps_its_own_lanes(self):
        self.put({"lanes": [{**DATA, "name": "Own"}]})
        body = {"tray_type_id": str(self.basket.pk), "level": "overhead"}
        self.patch(self.tray, **body)
        self.assertEqual(self.names(self.tray), ["Own"])
        self.patch(self.tray, **body, replace_lanes=True)
        self.assertEqual(self.names(self.tray), ["Power", "Data"])

    def test_another_type_replaces_what_the_first_gave(self):
        thin = self.type_(name="Thin", width_mm=100, lanes=[{"name": "All"}])
        self.patch(self.lone, tray_type_id=str(self.basket.pk))
        self.patch(self.lone, tray_type_id=str(thin.pk))
        self.assertEqual((self.lone.width_mm, self.lone.kind), (100, "Wire basket"))
        self.assertEqual(self.names(self.lone), ["All"])

    def test_lanes_need_the_right_to_change_the_run(self):
        editor = self.member("one", [(["traytype", "floorplantray", "floorplan"], ["view"])])
        from auth_api.models import ObjectPermission

        p = ObjectPermission.objects.create(
            name="one-c", object_types=["floorplantray"], actions=["change"],
            constraints=[{"name": "OH-1"}])
        p.users.add(editor)
        p.tenants.add(self.tenant)
        self.client.force_login(editor)
        self.patch(self.tray, status=403, tray_type_id=str(self.basket.pk), level="overhead")
        self.assertIsNone(self.tray.tray_type)

    def test_the_draft_of_a_plan_sets_types(self):
        def save(**tray):
            r = self.client.post(f"/api/floor-plans/{self.plan.pk}/bulk/", {"trays": {"create": [
                {"key": "k", "points": [[30, 2], [39, 2]], **tray}]}}, format="json")
            self.assertEqual(r.status_code, 200, r.content)
            return FloorPlanTray.objects.order_by("-created_at").first()

        self.patch(self.basket, is_default=True)
        t = save(name="D1")
        self.assertEqual((t.tray_type, t.level), (self.basket, "underfloor"))
        t = save(name="D2", tray_type_id=None, points=[[30, 9], [39, 9]])
        self.assertEqual((t.tray_type, t.level), (None, "overhead"))
        t = save(name="D3", tray_type_id=str(self.basket.pk), width_mm=None,
                 points=[[30, 12], [39, 12]])
        self.assertIsNone(t.width_mm)

    def test_several_trays_at_once(self):
        def bulk(ids, status=200, **fields):
            r = self.client.post("/api/floor-plan-trays/bulk-update/", {
                "ids": [str(t.pk) for t in ids], "fields": fields}, format="json")
            self.assertEqual(r.status_code, status, r.content)
            return r.json()

        trays = [self.tray, self.on, self.branch]
        self.assertEqual(bulk(trays, tray_type_id=str(self.basket.pk)), {"updated": 3})
        self.assertEqual([self.names(t) for t in trays], [["Power", "Data"]] * 3)
        self.assertEqual(TrayLaneSet.objects.count(), 1)
        bulk(trays, kind=None, width_mm=200)
        self.tray.refresh_from_db()
        self.assertEqual((self.tray.kind, self.tray.width_mm), ("", 200))
        bulk(trays, status=400, points=[])
        bulk(trays, status=400, width_mm=1)
        self.client.force_login(self.member("v", [(["floorplantray"], ["view"])]))
        bulk(trays, status=403, kind="x")

    def test_a_copy_of_a_plan_keeps_the_types(self):
        self.patch(self.lone, tray_type_id=str(self.basket.pk))
        r = self.client.post(f"/api/floor-plans/{self.plan.pk}/clone/", {"name": "Copy"},
                             format="json")
        self.assertLess(r.status_code, 300, r.content)
        t = FloorPlanTray.objects.exclude(floor_plan=self.plan).get(name="OH-9")
        self.assertEqual((t.tray_type, bool(t.type_values)), (self.basket, True))


class ApplyTests(_Types):
    def setUp(self):
        super().setUp()
        self.patch(self.lone, tray_type_id=str(self.basket.pk))
        self.other = self.new_tray(tray_type_id=str(self.basket.pk))

    def test_a_changed_type_waits_for_apply(self):
        self.patch(self.other, width_mm=250)
        self.patch(self.basket, width_mm=500, lanes=[*self.basket.lanes, {"name": "Spare"}])
        self.lone.refresh_from_db()
        self.assertEqual(self.lone.width_mm, 400)
        rows = {r["name"]: r for r in self.apply(dry_run=True)["trays"]}
        self.assertEqual(rows["OH-9"]["changes"], ["width_mm", "lanes"])
        self.assertEqual((rows["OH-9"]["by_hand"], rows["New"]["by_hand"]), ([], ["width_mm"]))
        self.lone.refresh_from_db()
        self.assertEqual(self.lone.width_mm, 400)
        self.assertEqual(self.apply()["changed"], 1)
        self.lone.refresh_from_db()
        self.other.refresh_from_db()
        self.assertEqual((self.lone.width_mm, self.other.width_mm), (500, 250))
        self.assertEqual(self.names(self.lone), ["Power", "Data", "Spare"])
        self.apply(trays=[str(self.other.pk)])
        self.other.refresh_from_db()
        self.assertEqual(self.other.width_mm, 500)
        self.assertEqual(self.apply()["changed"], 0)

    def test_cables_put_in_a_lane_stay_in_it(self):
        self.lone.cables.set([self.cable, self.power])
        self.move({"cables": [str(self.cable.pk)], "lane": "Power"}, tray=self.lone)
        self.patch(self.basket, lanes=[{**POWER, "width_mm": 120}, DATA])
        self.assertEqual(
            [r["by_hand"] for r in self.apply(dry_run=True)["trays"]], [[], []])
        self.apply()
        self.assertEqual(self.lane_of(self.cable, self.lone)[0], "Power")
        # A lane that goes takes them along, so that counts as changed by hand.
        self.patch(self.basket, lanes=[DATA])
        rows = {r["name"]: r["by_hand"] for r in self.apply(dry_run=True)["trays"]}
        self.assertEqual(rows, {"OH-9": ["cables"], "New": []})

    def test_rights(self):
        self.patch(self.basket, width_mm=500)
        self.client.force_login(self.member("r", [(["traytype", "floorplantray"], ["view"])]))
        rows = self.apply(dry_run=True)["trays"]
        self.assertEqual([(r["may_change"], r["floor_plan"]) for r in rows], [(False, None)] * 2)
        self.apply(status=403)
        self.client.force_login(self.member("t", [(["traytype"], ["view"])]))
        out = self.apply(dry_run=True)
        self.assertEqual((out["trays"], out["hidden_tray_count"]), ([], 2))
        self.apply(status=400, trays=[str(self.lone.pk)])

    def test_trays_that_are_not_of_the_type(self):
        self.apply(status=400, trays=[str(self.tray.pk)])
        self.apply(status=400, trays="x")
        self.apply(status=400, trays=["x"])


class ListTests(_Types):
    def rows(self, query=""):
        r = self.client.get(f"/api/floor-plan-trays/?view=table&page_size=100{query}")
        self.assertEqual(r.status_code, 200, r.content)
        return {x["name"]: x for x in r.json()["results"]}

    def fill(self, trays):
        r = self.client.get("/api/floor-plan-trays/fill/?ids=" + ",".join(
            str(t.pk) for t in trays))
        self.assertEqual(r.status_code, 200, r.content)
        return {x["id"]: x for x in r.json()["results"]}

    def test_a_row(self):
        self.patch(self.tray, tray_type_id=str(self.basket.pk), level="overhead")
        row = self.rows()["OH-1"]
        self.assertEqual((row["floor_plan"]["name"], row["site"]["name"], row["cable_count"]),
                         ("Hall A", "AMS", 12))
        self.assertEqual(row["lane_names"], ["Power", "Data"])
        self.assertNotIn("points", row)
        self.assertEqual(set(self.rows(f"&tray_type={self.basket.pk}")), {"OH-1"})
        self.assertEqual(len(self.rows("&search=hall")), 4)

    def test_facets(self):
        r = self.client.get("/api/floor-plan-trays/facets/")
        self.assertEqual(r.status_code, 200, r.content)

    def test_hidden_plans_and_cables(self):
        self.client.force_login(self.member("h", [(["floorplantray"], ["view"])]))
        row = self.rows()["OH-1"]
        self.assertEqual((row["floor_plan"], row["cable_count"], row["hidden_cable_count"]),
                         (None, 0, 12))
        self.assertNotIn(b"Hall A", self.client.get("/api/floor-plan-trays/facets/").content)
        self.assertEqual(self.rows("&search=hall"), {})
        self.assertEqual(self.fill([self.tray])[str(self.tray.pk)]["lanes"][0]["cable_count"], 12)

    def test_the_cables_of_a_tray(self):
        def count(tray, status=200):
            r = self.client.get(f"/api/cables/?tray={tray}")
            self.assertEqual(r.status_code, status, r.content)
            return r.json().get("count")

        self.assertEqual(count(self.tray.pk), self.tray.cables.count())
        self.assertEqual(count(self.lone.pk), 0)
        count("x", 400)
        self.client.force_login(self.member("c", [(["cable"], ["view"])]))
        self.assertEqual(count(self.tray.pk), 0)

    def test_the_fill_is_that_of_the_run(self):
        self.put({"lanes": LANES})
        want = {t["id"]: t["fill"] for t in self.run_()["trays"]}
        got = self.fill([self.on, self.branch, self.lone])
        self.assertEqual(got[str(self.on.pk)]["lanes"], want[str(self.on.pk)])
        self.assertEqual(got[str(self.branch.pk)]["lanes"], want[str(self.branch.pk)])
        self.assertEqual(got[str(self.lone.pk)]["full_percent"], 0)
        for ids in ("", "x", ",".join(["a"] * 201)):
            self.assertEqual(self.client.get(
                f"/api/floor-plan-trays/fill/?ids={ids}").status_code, 400)

    def _more(self):
        out = []
        for n in range(5):
            loc = Location.objects.create(
                tenant=self.tenant, site=self.site, name=f"R{n}", slug=f"r{n}")
            plan = FloorPlan.objects.create(
                tenant=self.tenant, location=loc, name=f"P{n}", cell_mm=600, grid_width=40,
                grid_height=20)
            for m in range(4):
                t = self._tray(f"M-{n}-{m}", [[0, m * 2], [9, m * 2]], plan=plan)
                t.cables.set(self.cables[:3])
                out.append(t)
        return out

    def test_queries_do_not_grow_with_the_trays(self):
        from django.db import connection
        from django.test.utils import CaptureQueriesContext

        self.put({"lanes": LANES})
        self.rows()
        self.fill([self.tray])

        def count(fn):
            with CaptureQueriesContext(connection) as c:
                fn()
            return len(c)

        few = count(self.rows), count(lambda: self.fill([self.tray, self.lone]))
        more = self._more()
        many = count(self.rows), count(lambda: self.fill([self.tray, *more]))
        self.assertLessEqual(many[0], few[0])
        self.assertLessEqual(many[1], few[1])


class NothingSeededTests(_Lanes):
    def test_no_types_and_trays_as_before(self):
        self.assertFalse(TrayType.objects.exists())
        r = self.client.post("/api/floor-plan-trays/", {
            "floor_plan_id": str(self.plan.pk), "name": "T", "points": [[0, 18], [9, 18]]},
            format="json").json()
        self.assertEqual((r["tray_type"], r["level"], r["width_mm"], r["lane_set"]),
                         (None, "overhead", None, None))
