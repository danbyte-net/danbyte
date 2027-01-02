"""The lanes of cable trays (#645): runs written whole, cables moved by hand,
rights and tenants, trays that join, copies of a plan (api/tray_lanes.py)."""
import uuid
from datetime import timedelta
from io import StringIO
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.core.management import call_command
from django.utils import timezone

from audit.models import ChangeLogEntry
from auth_api.models import ObjectPermission, UserProfile
from core.models import Tag, Tenant

from . import floor_plan_snapshots as snaps
from . import tray_lanes as lanes
from .models import FloorPlan, FloorPlanTray, Site, TrayLaneSet
from .tests_floorplan_cable_paths import _Plan

User = get_user_model()

POWER = {"name": "Power", "takes": ["power"], "divider": True}
DATA = {"name": "Data", "takes": ["copper", "fiber"], "lay": "round", "bundle_size": 4}


class _Lanes(_Plan):
    """The plan of ``_Plan`` with its trunk (OH-1, 11 cells), a tray that goes
    on from it, a branch drawn towards it and a tray by itself."""

    def setUp(self):
        super().setUp()
        self.on = self._tray("OH-2", [[11, 1], [20, 1]])
        self.branch = self._tray("OH-3", [[5, 8], [5, 1]])
        self.lone = self._tray("OH-9", [[0, 15], [9, 15]])
        self.cables = [self._cable(f"C-{n}", self.dev_a, self.dev_b) for n in range(2, 12)]
        self.power = self._cable("P-1", self.dev_a, self.dev_b)
        self.power.type = "power"
        self.power.save()
        self.tray.cables.set([self.cable, *self.cables, self.power])
        self.on.cables.set(self.cables[:4])

    def _tray(self, name, points, plan=None, **kw):
        return FloorPlanTray.objects.create(
            floor_plan=plan or self.plan, name=name, points=points, **kw)

    def url(self, tray=None, what="run"):
        return f"/api/floor-plan-trays/{(tray or self.tray).id}/{what}/"

    def run_(self, tray=None):
        r = self.client.get(self.url(tray))
        self.assertEqual(r.status_code, 200, r.content)
        return r.json()

    def put(self, body, tray=None, status=200):
        r = self.client.put(self.url(tray), body, format="json")
        self.assertEqual(r.status_code, status, r.content)
        return r.json()

    def move(self, body, tray=None, status=200):
        r = self.client.post(self.url(tray, "move-cables"), body, format="json")
        self.assertEqual(r.status_code, status, r.content)
        return r.json()

    def layout(self, tray=None):
        r = self.client.get(self.url(tray, "layout"))
        self.assertEqual(r.status_code, 200, r.content)
        return r.json()

    def lane_of(self, cable, tray=None):
        out = self.layout(tray)
        names = {x["id"]: x["name"] for x in out["lanes"]}
        row = next(c for c in out["cables"] if c["cable"] == str(cable.pk))
        return names[row["lane"]], row["bundle"]

    def member(self, name, grants, sites=()):
        u = User.objects.create_user(name, f"{name}@example.com", "x")
        profile, _ = UserProfile.objects.get_or_create(user=u)
        profile.tenants.add(self.tenant)
        for types, actions in grants:
            p = ObjectPermission.objects.create(
                name=f"{name}-{types[0]}", object_types=types, actions=actions)
            p.users.add(u)
            p.tenants.add(self.tenant)
            p.sites.set(sites)
        return u


class RunTests(_Lanes):
    def test_a_run_is_read_with_its_branches(self):
        run = self.run_()
        rows = {t["name"]: t for t in run["trays"]}
        self.assertEqual(set(rows), {"OH-1", "OH-2", "OH-3"})
        self.assertEqual([rows[n]["reversed"] for n in ("OH-1", "OH-2", "OH-3")],
                         [False, False, True])
        self.assertEqual(rows["OH-2"]["from"], str(self.tray.pk))
        self.assertEqual(rows["OH-3"]["joint"], [5, 1])
        # The version a plan's own save is checked against.
        self.assertEqual(rows["OH-1"]["updated_at"], self.client.get(
            f"/api/floor-plan-trays/{self.tray.pk}/").json()["updated_at"])
        self.assertEqual(run["lane_sets"], [])
        self.assertEqual(rows["OH-1"]["fill"][0]["cable_count"], 12)
        cable = next(c for c in run["cables"] if c["id"] == str(self.cable.pk))
        self.assertEqual((cable["from"], cable["to"], cable["diameter_mm"]),
                         ("sw-a", "sw-b", 6.1))

    def test_one_save_for_the_whole_run(self):
        before = self.run_()
        body = {"lanes": [POWER, DATA], "version": before["version"]}
        self.assertEqual(self.put({**body, "dry_run": True}), {"changed": 3})
        self.assertFalse(TrayLaneSet.objects.exists())
        out = self.put(body)
        self.assertEqual(out["changed"], 3)
        s = TrayLaneSet.objects.get()
        self.assertEqual((s.site_id, s.name), (self.site.pk, "OH-1"))
        self.assertEqual(set(s.trays.all()), {self.tray, self.on, self.branch})
        self.branch.refresh_from_db()
        self.assertTrue(self.branch.lanes_reversed)
        # The old read is out of date now, and saving the same changes nothing.
        self.put(body, status=409)
        again = {"lanes": out["lane_sets"][0]["lanes"], "version": out["version"]}
        self.assertEqual(self.put(again)["changed"], 0)
        self.assertEqual(self.lane_of(self.power)[0], "Power")
        self.assertEqual(self.lane_of(self.cable), ("Data", 1))

    def test_lanes_that_cannot_be(self):
        bad = self.put({"lanes": [
            {"name": "A", "takes": ["power"], "width_mm": 1},
            {"name": "a", "takes": ["power"], "lay": "flat", "bundle_size": 1, "tag": "x"},
        ]}, status=400)["lanes"]
        self.assertEqual(set(bad[0]), {"width_mm"})
        self.assertEqual(set(bad[1]), {"name", "takes", "lay", "bundle_size", "tag"})
        for tag in (["x"], {"a": 1}, 5, True):   # (#669)
            bad = self.put({"lanes": [{"name": "A", "tag": tag}]}, status=400)["lanes"]
            self.assertEqual(set(bad[0]), {"tag"})
        self.put({"lanes": "x"}, status=400)
        self.put({"lanes": [DATA] * 13}, status=400)
        self.put({"lanes": [DATA], "trays": [{"id": str(self.lone.pk)}]}, status=400)

    def test_one_tray_with_fewer_and_narrower_lanes(self):
        out = self.put({"lanes": [POWER, DATA]})
        data = next(x for x in out["lane_sets"][0]["lanes"] if x["name"] == "Data")
        out = self.put({
            "lanes": out["lane_sets"][0]["lanes"],
            "trays": [{"id": str(self.branch.pk), "width_mm": 100,
                       "lanes": [{"id": data["id"], "width_mm": 80}]}],
        }, tray=self.on)
        self.assertEqual(out["changed"], 1)
        rows = {t["name"]: t for t in out["trays"]}
        self.assertEqual([f["name"] for f in rows["OH-3"]["fill"]], ["Data"])
        self.assertEqual(rows["OH-3"]["fill"][0]["width_mm"], 100)
        self.assertEqual(rows["OH-1"]["lanes"], [])
        # All lanes at the run's widths is "the run's lanes" again.
        out = self.put({"lanes": out["lane_sets"][0]["lanes"],
                        "trays": [{"id": str(self.branch.pk), "lanes": []}]})
        self.assertEqual({t["name"]: t["lanes"] for t in out["trays"]}["OH-3"], [])

    def test_a_lane_only_some_trays_have(self):
        extra = {**POWER, "id": str(uuid.uuid4()), "optional": True}
        data = {**DATA, "id": str(uuid.uuid4())}
        out = self.put({"lanes": [extra, data], "trays": [
            {"id": str(self.tray.pk)}, {"id": str(self.branch.pk)},
            {"id": str(self.on.pk), "lanes": [{"id": extra["id"]}, {"id": data["id"]}]},
        ]})
        fill = {t["name"]: [f["name"] for f in t["fill"]] for t in out["trays"]}
        self.assertEqual(fill, {"OH-1": ["Data"], "OH-2": ["Power", "Data"], "OH-3": ["Data"]})
        # Gone from the last tray that had it: gone.
        out = self.put({"lanes": [extra, data], "trays": [{"id": str(self.on.pk), "lanes": []}]})
        self.assertEqual([x["name"] for x in out["lane_sets"][0]["lanes"]], ["Data"])

    def test_no_lanes_again(self):
        self.put({"lanes": [POWER, DATA]})
        self.assertEqual(self.put({"lanes": []})["changed"], 3)
        self.assertFalse(TrayLaneSet.objects.exists())
        self.assertEqual(self.layout()["lanes"][0]["id"], None)

    def test_the_change_log(self):
        self.put({"lanes": [POWER, DATA]})
        s = TrayLaneSet.objects.get()
        entry = ChangeLogEntry.objects.get(object_type="api.traylaneset", action="create")
        self.assertEqual((entry.object_id, entry.object_repr), (str(s.pk), "OH-1"))
        self.move({"cables": [str(self.cable.pk)], "lane": "Power"})
        entry = ChangeLogEntry.objects.get(object_type="api.traylaneset", action="update")
        self.assertIn("placed", entry.changes)

    def test_a_tag_finds_its_lane(self):
        tag = Tag.objects.create(tenant=self.tenant, name="Lab", slug="lab")
        other = Tenant.objects.create(org=self.org, name="U", slug="u")
        theirs = Tag.objects.create(tenant=other, name="Lab", slug="lab")
        self.cable.tags.add(tag)
        self.put({"lanes": [DATA, {"name": "Lab", "tag": str(theirs.pk)}]}, status=400)
        self.put({"lanes": [DATA, {"name": "Lab", "tag": str(tag.pk)}]})
        self.assertEqual(self.lane_of(self.cable)[0], "Lab")


class ByHandTests(_Lanes):
    def setUp(self):
        super().setUp()
        self.put({"lanes": [POWER, DATA]})

    def test_to_a_lane_and_back(self):
        self.move({"cables": [str(self.cables[0].pk)], "lane": "Power"})
        self.assertEqual(self.lane_of(self.cables[0])[0], "Power")
        self.assertEqual(self.lane_of(self.cables[0], self.on)[0], "Power")
        self.move({"cables": [str(self.cables[0].pk)], "lane": None})
        self.assertEqual(self.lane_of(self.cables[0])[0], "Data")
        self.assertEqual(TrayLaneSet.objects.get().placed, [])

    def test_from_here_on_and_one_tray(self):
        c = self.cables[0]
        self.move({"cables": [str(c.pk)], "lane": "Power", "apply": "onward"}, tray=self.on)
        self.assertEqual(self.lane_of(c)[0], "Data")
        self.assertEqual(self.lane_of(c, self.on)[0], "Power")
        # The whole run, and one tray by itself again.
        self.move({"cables": [str(c.pk)], "lane": "Power"})
        self.move({"cables": [str(c.pk)], "lane": None, "apply": "tray"}, tray=self.on)
        self.assertEqual((self.lane_of(c)[0], self.lane_of(c, self.on)[0]), ("Power", "Data"))

    def test_bundles(self):
        # Eleven data cables, four to a bundle: 1, 2, 3.
        self.assertEqual([b["number"] for b in self.layout()["bundles"]], [1, 2, 3])
        first = [c for c in [self.cable, *self.cables] if self.lane_of(c)[1] == 1][0]
        self.move({"cables": [str(first.pk)], "lane": "Data", "bundle": 3})
        self.assertEqual(self.lane_of(first), ("Data", 3))
        # The same bundle further on.
        self.on.cables.add(first)
        self.assertEqual(self.lane_of(first, self.on), ("Data", 3))
        self.move({"cables": [str(first.pk)], "lane": "Data", "bundle": "new"})
        self.assertEqual(self.lane_of(first), ("Data", 4))
        self.assertEqual(sum(1 for c in self.layout()["cables"] if c["bundle"] == 4), 1)
        kept = next(x for x in TrayLaneSet.objects.get().lanes if x["name"] == "Data")["bundles"]
        self.move({"cables": [str(self.cables[-1].pk)], "lane": "Data",
                   "bundle": kept[-1]["id"]})
        self.assertEqual(self.lane_of(self.cables[-1])[1], 4)
        # Back by themselves: the bundle nobody needs is gone.
        self.move({"cables": [str(first.pk), str(self.cables[-1].pk)], "lane": None})
        lane = next(x for x in TrayLaneSet.objects.get().lanes if x["name"] == "Data")
        self.assertEqual(lane["bundles"], [])

    def test_refused(self):
        c = str(self.cable.pk)
        self.move({"cables": [], "lane": "Data"}, status=400)
        self.move({"cables": [c], "lane": "Nope"}, status=400)
        self.move({"cables": [c], "lane": "Power", "bundle": 1}, status=400)
        self.move({"cables": [c], "lane": "Data", "bundle": 9}, status=400)
        self.move({"cables": [c], "lane": "Data", "apply": "all"}, status=400)
        self.move({"cables": [c], "lane": "Data"}, tray=self.on, status=400)
        self.move({"cables": [c], "lane": "Data"}, tray=self.lone, status=400)

    def test_the_run_is_written_with_its_placings(self):
        run = self.run_()
        lanes = run["lane_sets"][0]["lanes"]
        body = {"lanes": lanes, "placed": [
            {"cable": str(self.cable.pk), "tray": None, "lane": lanes[0]["id"], "bundle": None}]}
        self.put(body)
        self.assertEqual(self.lane_of(self.cable)[0], "Power")
        # Left out: kept.
        self.put({"lanes": lanes})
        self.assertEqual(self.lane_of(self.cable)[0], "Power")
        self.put({"lanes": lanes, "placed": []})
        self.assertEqual(self.lane_of(self.cable)[0], "Data")
        body["placed"][0]["lane"] = str(uuid.uuid4())
        self.put(body, status=400)
        body["placed"][0] = {**body["placed"][0], "lane": lanes[0]["id"],
                             "cable": str(uuid.uuid4())}
        self.put(body, status=400)

    def test_a_lane_taken_away_frees_its_cables(self):
        self.move({"cables": [str(self.cable.pk)], "lane": "Power"})
        lanes = self.run_()["lane_sets"][0]["lanes"]
        self.put({"lanes": lanes[1:]})
        self.assertEqual(TrayLaneSet.objects.get().placed, [])


class ComingAndGoingTests(_Lanes):
    def setUp(self):
        super().setUp()
        self.put({"lanes": [POWER, DATA]})
        self.set = TrayLaneSet.objects.get()

    def test_a_new_tray_gets_the_lanes_of_its_run(self):
        r = self.client.post("/api/floor-plan-trays/", {
            "floor_plan_id": str(self.plan.pk), "name": "New", "points": [[20, 9], [20, 1]],
        }, format="json").json()
        self.assertEqual(r["lane_set"]["id"], str(self.set.pk))
        self.assertTrue(r["lanes_reversed"])
        r = self.client.post("/api/floor-plan-trays/", {
            "floor_plan_id": str(self.plan.pk), "name": "Far", "points": [[30, 9], [30, 12]],
        }, format="json").json()
        self.assertIsNone(r["lane_set"])
        # Moved so that it joins.
        r = self.client.patch(f"/api/floor-plan-trays/{r['id']}/",
                              {"points": [[20, 1], [30, 1]]}, format="json").json()
        self.assertEqual(r["lane_set"]["id"], str(self.set.pk))

    def test_a_tray_taken_off_keeps_its_own(self):
        r = self.client.patch(f"/api/floor-plan-trays/{self.branch.pk}/",
                              {"points": [[30, 18], [30, 11]]}, format="json").json()
        self.assertEqual(r["lane_set"]["id"], str(self.set.pk))
        self.assertTrue(r["lanes_reversed"])
        # Changing it now leaves the run it came from alone.
        self.put({"lanes": [DATA]}, tray=self.branch)
        self.branch.refresh_from_db()
        self.assertNotEqual(self.branch.lane_set_id, self.set.pk)
        self.set.refresh_from_db()
        self.assertEqual(len(self.set.lanes), 2)

    def test_two_runs_that_meet_keep_their_lanes_until_somebody_says(self):
        self.put({"lanes": [{"name": "All", "takes": ["others"]}]}, tray=self.lone)
        r = self.client.patch(f"/api/floor-plan-trays/{self.lone.pk}/",
                              {"points": [[20, 9], [20, 1]]}, format="json").json()
        self.assertNotEqual(r["lane_set"]["id"], str(self.set.pk))
        run = self.run_()
        self.assertEqual(len(run["lane_sets"]), 2)
        out = self.put({"lane_set": str(self.set.pk),
                        "lanes": next(s for s in run["lane_sets"]
                                      if s["id"] == str(self.set.pk))["lanes"]})
        self.assertEqual([s["id"] for s in out["lane_sets"]], [str(self.set.pk)])
        self.assertEqual(out["changed"], 1)

    def test_a_copy_of_the_plan_has_its_own(self):
        self.move({"cables": [str(self.cable.pk)], "lane": "Power"})
        copy, _ = snaps.make_snapshot(
            self.plan, snaps.Crop(0, 0, 40, 20), name="Copy", mode="copy")
        trays = {t.name: t for t in copy.trays.all()}
        self.assertEqual(
            len({trays[n].lane_set_id for n in ("OH-1", "OH-2", "OH-3")} | {self.set.pk}), 2)
        new = trays["OH-1"].lane_set
        self.assertEqual((new.lanes, new.placed), (self.set.lanes, []))
        self.assertTrue(trays["OH-3"].lanes_reversed)
        self.assertIsNone(trays["OH-9"].lane_set)

    def test_lanes_no_tray_uses_go_after_a_day(self):
        lane_set = TrayLaneSet.objects.get()
        long_ago = timezone.now() - timedelta(days=9)
        TrayLaneSet.objects.update(updated_at=long_ago)
        self.assertEqual(lanes.drop_unused(), 0)
        for t in list(lane_set.trays.all()):
            t.delete()
        # An undo brings the tray back to them.
        self.assertEqual(lanes.drop_unused(), 0)
        TrayLaneSet.objects.update(updated_at=long_ago)
        with patch("core.housekeeping.run", return_value={"freed_bytes": 0, "removed": []}):
            call_command("housekeeping", stdout=StringIO())
        self.assertFalse(TrayLaneSet.objects.exists())

    def test_the_room_has_the_places(self):
        out = self.client.get(f"/api/floor-plans/{self.plan.pk}/scene/").json()
        rows = {t["name"]: t for t in out["trays"]}
        self.assertIsNone(rows["OH-9"]["laid"])
        laid = rows["OH-1"]["laid"]
        self.assertEqual([x["name"] for x in laid["lanes"]], ["Power", "Data"])
        self.assertTrue(laid["lanes"][0]["divider"])
        self.assertEqual(len(laid["places"]), 12)
        self.assertEqual(len(laid["bundles"]), 3)
        self.assertTrue(rows["OH-3"]["laid"]["reversed"])


class TrayFieldTests(_Lanes):
    def patch(self, body, tray=None, status=200):
        r = self.client.patch(f"/api/floor-plan-trays/{(tray or self.lone).pk}/", body,
                              format="json")
        self.assertEqual(r.status_code, status, r.content)
        return r.json()

    def test_sizes_and_lanes_through_the_tray(self):
        r = self.client.post("/api/tray-lane-sets/", {
            "name": "Rows", "site_id": str(self.site.pk), "lanes": [POWER, DATA]}, format="json")
        self.assertEqual(r.status_code, 201, r.content)
        s = r.json()
        out = self.patch({"width_mm": 300, "side_height_mm": 60, "lane_set_id": s["id"],
                          "lanes": [{"name": "data", "width_mm": 120}]})
        self.assertEqual(out["lanes"], [{"id": s["lanes"][1]["id"], "width_mm": 120}])
        lanes = self.layout(self.lone)
        self.assertEqual((lanes["width_mm"], lanes["side_height_mm"]), (300, 60))
        self.patch({"lanes": [{"name": "Nope"}]}, status=400)
        self.patch({"width_mm": 5}, status=400)
        # A lane a tray lists can't be taken from under it.
        url = f"/api/tray-lane-sets/{s['id']}/"
        r = self.client.patch(url, {"lanes": [s["lanes"][0]]}, format="json")
        self.assertEqual(r.status_code, 400)
        r = self.client.patch(url, {"lanes": s["lanes"][::-1]}, format="json")
        self.assertEqual([x["name"] for x in r.json()["lanes"]], ["Data", "Power"])
        found = self.client.get(f"/api/tray-lane-sets/?floor_plan={self.plan.pk}").json()
        self.assertEqual([x["tray_count"] for x in found["results"]], [1])
        self.assertEqual(self.patch({"lane_set_id": None})["lanes"], [])
        self.patch({"lanes": [{"name": "data"}]}, status=400)

    def test_lanes_of_another_site_or_tenant(self):
        site = Site.objects.create(tenant=self.tenant, name="Other")
        theirs = TrayLaneSet.objects.create(
            tenant=Tenant.objects.create(org=self.org, name="U", slug="u"), name="x")
        other = TrayLaneSet.objects.create(tenant=self.tenant, site=site, name="y")
        self.patch({"lane_set_id": str(theirs.pk)}, status=400)
        self.patch({"lane_set_id": str(other.pk)}, status=400)
        self.assertEqual(
            self.client.get(f"/api/tray-lane-sets/{theirs.pk}/").status_code, 404)
        self.assertEqual(
            {x["id"] for x in self.client.get("/api/tray-lane-sets/").json()["results"]},
            {str(other.pk)})

    def test_new_trays_in_a_plans_save(self):
        r = self.bulk({"trays": {"create": [
            {"key": "n", "points": [[0, 18], [9, 18]], "width_mm": 400, "side_height_mm": 110}]}})
        self.assertEqual(r.status_code, 200, r.content)
        row = next(t for t in r.json()["tray_rows"] if t["name"] == "Run 1")
        self.assertEqual((row["width_mm"], row["side_height_mm"]), (400, 110))


class RightsTests(_Lanes):
    def test_who_may_read_and_write(self):
        self.put({"lanes": [POWER, DATA]})
        read = (["floorplantray", "cable"], ["view"])
        self.login(self.member("reader", [read], [self.site]))
        self.assertEqual(self.run_()["tray"], str(self.tray.pk))
        self.layout()
        self.put({"lanes": [DATA]}, status=403)
        self.move({"cables": [str(self.cable.pk)], "lane": "Power"}, status=403)
        r = self.client.post("/api/tray-lane-sets/", {"name": "x"}, format="json")
        self.assertEqual(r.status_code, 403)
        self.login(self.member(
            "writer", [read, (["floorplantray"], ["view", "change"])], [self.site]))
        self.put({"lanes": [DATA]})
        elsewhere = Site.objects.create(tenant=self.tenant, name="Other")
        self.login(self.member(
            "away", [(["floorplantray", "cable"], ["view", "change"])], [elsewhere]))
        self.assertEqual(self.client.get(self.url()).status_code, 404)
        self.assertEqual(self.client.get("/api/tray-lane-sets/").status_code, 403)
        self.login(self.member("lanes", [(
            ["traylaneset", "floorplantray"], ["view"]), (["traylaneset"], ["change", "delete"]),
        ], [self.site]))
        s = self.client.get("/api/tray-lane-sets/").json()["results"][0]
        url = f"/api/tray-lane-sets/{s['id']}/"
        self.assertEqual(
            self.client.patch(url, {"name": "n"}, format="json").status_code, 200)
        # The trays they are on would change.
        self.assertEqual(
            self.client.patch(url, {"lanes": []}, format="json").status_code, 403)
        self.assertEqual(self.client.delete(url).status_code, 403)
        self.client.logout()
        self.assertIn(self.client.get(self.url()).status_code, (401, 403))

    def test_every_tray_that_changes_is_asked_for(self):
        u = self.member("some", [(["floorplantray", "cable"], ["view"])])
        p = ObjectPermission.objects.create(
            name="one", object_types=["floorplantray"], actions=["change"],
            constraints={"name": "OH-1"})
        p.users.add(u)
        p.tenants.add(self.tenant)
        self.login(u)
        self.put({"lanes": [DATA]}, status=403)
        self.assertFalse(TrayLaneSet.objects.exists())
        self.put({"lanes": [DATA], "trays": [{"id": str(self.tray.pk)}]})
        self.login(self.admin)
        self.put({"lanes": [DATA]})
        # Its own tray, but lanes the others have too.
        self.login(u)
        lanes = self.run_()["lane_sets"][0]["lanes"]
        self.put({"lanes": [{**lanes[0], "lay": "loose"}],
                  "trays": [{"id": str(self.tray.pk)}]}, status=403)
        self.move({"cables": [str(self.cable.pk)], "lane": "Data", "bundle": "new"}, status=403)

    def test_a_hidden_cable_keeps_its_place_and_its_name_to_itself(self):
        out = self.put({"lanes": [POWER, DATA]})
        self.move({"cables": [str(self.cable.pk)], "lane": "Power"})
        self.login(self.member("blind", [(["floorplantray"], ["view", "change"])]))
        run = self.run_()
        text = str(run) + str(self.layout())
        for word in (str(self.cable.pk), "C-1", "sw-a", "e1"):
            self.assertNotIn(f"'{word}'", text)
        self.assertEqual(len(run["cables"]), 12)
        self.assertTrue(all(c["hidden"] for c in run["cables"]))
        self.assertEqual(run["lane_sets"][0]["placed"][0]["cable"][:7], "hidden-")
        self.assertEqual(self.layout()["hidden_cable_count"], 12)
        lanes = out["lane_sets"][0]["lanes"]
        self.put({"lanes": lanes, "placed": run["lane_sets"][0]["placed"]})
        self.put({"lanes": lanes, "placed": []})
        self.assertEqual(TrayLaneSet.objects.get().placed[0]["cable"], str(self.cable.pk))
        self.move({"cables": [str(self.cable.pk)], "lane": None}, status=400)
        room = self.client.get(f"/api/floor-plans/{self.plan.pk}/scene/")
        if room.status_code == 200:
            self.assertNotIn(str(self.cable.pk), room.content.decode())

    def test_a_tag_the_writer_may_not_view(self):
        tag = Tag.objects.create(tenant=self.tenant, name="Secret", slug="secret")
        u = self.member("lanes", [(["floorplan"], ["view", "change"]),
                                  (["floorplantray"], ["view", "change"]),
                                  (["traylaneset"], ["view", "add", "change"])])
        self.login(u)
        body = {"lanes": [{**DATA, "tag": str(tag.pk)}, POWER]}
        out = self.put(body, status=400)
        self.assertEqual(out["lanes"][0]["tag"], "Unknown tag.")
        self.login(self.admin)
        self.put(body)
        # Somebody else's stays, and is answered without a name.
        self.login(u)
        r = self.client.get(self.url())
        self.assertNotContains(r, "Secret")
        kept = r.json()["lane_sets"][0]["lanes"]
        self.put({"lanes": [{**kept[0], "name": "IT"}, kept[1]]})
        self.assertEqual(TrayLaneSet.objects.get().lanes[0]["tag"], str(tag.pk))

    def test_another_tenants_tray(self):
        other = Tenant.objects.create(org=self.org, name="U", slug="u")
        site = Site.objects.create(tenant=other, name="X")
        plan = FloorPlan.objects.create(tenant=other, site=site, name="P")
        tray = self._tray("T", [[0, 0], [5, 0]], plan)
        for what in ("run", "layout"):
            self.assertEqual(self.client.get(self.url(tray, what)).status_code, 404)
        self.put({"lanes": [DATA]}, tray=tray, status=404)

    def test_reading_a_long_run_costs_no_more_queries(self):
        self.put({"lanes": [POWER, DATA]})
        few = self._count(self.run_)
        for n in range(12):
            t = self._tray(f"N{n}", [[20 + n, 1], [21 + n, 1]], lane_set=self.set_())
            t.cables.set(self.cables)
        self.assertLessEqual(self._count(self.run_), few)

    def set_(self):
        return TrayLaneSet.objects.get()

    def _count(self, fn):
        from django.db import connection
        from django.test.utils import CaptureQueriesContext

        with CaptureQueriesContext(connection) as got:
            fn()
        return len(got)
