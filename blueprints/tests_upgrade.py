"""Upgrading a deployment to a newer version of its blueprint (stage 3):
matching, new / changed / conflict / gone / same rows, includes, the token,
rights, tenants, staging and the revision record."""
from __future__ import annotations

from api.models import VLAN, Device, Interface, IPAddress, Rack
from audit.models import ChangeLogEntry
from planning.models import PlannedChange, PlannedChangeState

from .models import Blueprint, BlueprintDeployment, BlueprintDeploymentRevision
from .tests import DEPLOYMENTS, MAKES, _derived
from .tests_includes import CAMPUS, CLOSET
from .tests_lifecycle import PLANNED, _Deployed


class _Upgrade(_Deployed):
    def new_version(self, body, bp=None):
        bp = bp or self.blueprint
        bp.refresh_from_db()
        bp.body = body
        bp.version += 1
        bp.parameters = _derived(body)["parameters"]
        bp.save()
        return bp

    def review(self, dep, **kw):
        return self.ok(self.client.post(f"{DEPLOYMENTS}{dep.pk}/upgrade-plan/", kw,
                                        format="json"))

    def apply(self, dep, token, **kw):
        return self.client.post(f"{DEPLOYMENTS}{dep.pk}/upgrade/", {**kw, "token": token},
                                format="json")

    def upgraded(self, dep, **kw):
        r = self.review(dep, **kw)
        self.assertTrue(r["ok"], r)
        return self.ok(self.apply(dep, r["token"], **kw))

    def rows(self, r, state=None):
        return [x for x in r["rows"] if state is None or x["state"] == state]

    def row(self, r, kind, state=None):
        found = [x for x in self.rows(r, state) if x["kind"] == kind]
        self.assertEqual(len(found), 1, r["rows"])
        return found[0]


class MatchTests(_Upgrade):
    def test_by_ref_by_name_and_by_position(self):
        dep = self.deployed()
        body = (self.blueprint.body
                .replace('"{{ code }}-R1"', '"{{ code }}-RACK1"')
                .replace("name: Vlan10, type: virtual", "name: Vlan10, type: virtual, "
                         "description: mgmt")
                .replace("port: Gi1/0/48", "port: Gi1/0/47"))
        self.new_version(body)
        r = self.review(dep)
        self.assertTrue(r["ok"], r)
        rack = self.row(r, "rack")
        self.assertEqual((rack["state"], rack["match"]), ("changed", ""))
        self.assertEqual(rack["fields"][0]["from"], "AMS-R1")
        self.assertEqual(rack["fields"][0]["to"], "AMS-RACK1")
        iface = self.row(r, "interface")
        self.assertEqual((iface["state"], iface["match"]), ("changed", "name"))
        cable = self.row(r, "cable")
        self.assertEqual((cable["state"], cable["match"]), ("same", "position"))
        self.assertTrue(any("not changed here" in n for n in cable["notes"]))
        self.assertEqual(self.row(r, "vlan")["state"], "same")
        self.assertEqual(r["counts"].get("new"), None)
        # Nothing was written by the review.
        self.assertTrue(Rack.objects.filter(name="AMS-R1").exists())

    def test_a_renamed_ref_with_a_new_name_is_new_and_gone(self):
        dep = self.deployed()
        self.new_version(self.blueprint.body.replace("{ref: users, vid: 10, name: users}",
                                                     "{ref: staff, vid: 11, name: staff}")
                         .replace("vlan: users", "vlan: staff"))
        r = self.review(dep)
        self.assertEqual(self.row(r, "vlan", "new")["name"], "11 staff")
        gone = self.row(r, "vlan", "gone")
        self.assertFalse(gone["remove"])
        # The prefix now points at the new VLAN, so the old one holds nothing.
        self.assertEqual(self.row(r, "prefix")["state"], "changed")


class RowTests(_Upgrade):
    V2_PARAM = "  floor: {type: text, default: \"1\"}\nobjects:\n"
    V2_RACK = "  - rack: {ref: r2, name: \"{{ code }}-R2-F{{ floor }}\", role: network, " \
              "u_height: 42}\n"

    def v2(self):
        body = self.blueprint.body.replace("objects:\n", self.V2_PARAM, 1) + self.V2_RACK
        return self.new_version(body)

    def test_new_changed_and_same_then_apply(self):
        dep = self.deployed()
        self.v2()
        r = self.review(dep)
        self.assertEqual(r["from_version"], 1)
        self.assertEqual(r["to_version"], 2)
        self.assertEqual([p["name"] for p in r["parameters"]], ["floor"])
        self.assertEqual(r["values"]["code"], "AMS")
        new = self.row(r, "rack", "new")
        self.assertEqual(new["name"], "AMS-R2-F1")
        self.assertIsNone(new["id"])
        self.assertEqual(r["counts"]["new"], 1)
        self.assertEqual(r["counts"]["same"], 8)
        self.assertEqual(r["summary_text"], "1 rack")
        self.assertEqual(r["parts"]["racks"][0]["count"], 1)
        # A value given now for the new setting is used.
        out = self.upgraded(dep, values={"floor": "3"})
        self.assertTrue(Rack.objects.filter(name="AMS-R2-F3").exists())
        dep.refresh_from_db()
        self.assertEqual(dep.blueprint_version, 2)
        self.assertEqual(dep.values["floor"], "3")
        self.assertEqual(dep.values["code"], "AMS")
        self.assertEqual(dep.items.count(), 9)
        self.assertEqual(dep.summary["rack"], 2)
        self.assertEqual(out["deployment"]["blueprint_version"], 2)

    def test_a_revision_row_is_written_and_listed(self):
        dep = self.deployed()
        old_body = dep.body
        self.v2()
        self.upgraded(dep)
        rev = BlueprintDeploymentRevision.objects.get(deployment=dep)
        self.assertEqual((rev.from_version, rev.to_version), (1, 2))
        self.assertEqual(rev.body, old_body)
        self.assertEqual(rev.values["code"], "AMS")
        self.assertNotIn("floor", rev.values)
        self.assertEqual(rev.created_by, self.admin)
        self.assertEqual(rev.changes, {"made": 1, "changed": 0, "removed": 0})
        d = self.ok(self.client.get(f"{DEPLOYMENTS}{dep.pk}/"))
        self.assertEqual([(x["from_version"], x["to_version"]) for x in d["revisions"]],
                         [(1, 2)])
        self.assertIsNone(d["upgrade"])

    def test_the_change_log_names_the_upgrade(self):
        dep = self.deployed()
        self.new_version(self.blueprint.body.replace('"{{ code }}-R1"', '"{{ code }}-RACK1"')
                         + self.V2_RACK.replace("{{ floor }}", "1"))
        self.upgraded(dep)
        why = f"Upgraded deployment #{dep.numid} to v2"
        rack = Rack.objects.get(name="AMS-RACK1")
        entry = ChangeLogEntry.objects.filter(object_type="api.rack", object_id=str(rack.pk),
                                              action="update").latest("timestamp")
        self.assertEqual(entry.cause, why)
        made = ChangeLogEntry.objects.filter(object_type="api.rack", action="create",
                                             cause=why)
        self.assertEqual(made.count(), 1)
        self.assertEqual(BlueprintDeploymentRevision.objects.get().cause, why)

    def test_the_deployment_says_an_upgrade_is_there(self):
        dep = self.deployed()
        self.v2()
        d = self.ok(self.client.get(f"{DEPLOYMENTS}{dep.pk}/"))
        self.assertEqual(d["upgrade"]["to"], 2)
        self.assertEqual(d["upgrade"]["behind"], 1)
        self.assertTrue(d["can_upgrade"])

    def test_already_up_to_date(self):
        dep = self.deployed()
        r = self.review(dep)
        self.assertFalse(r["ok"])
        self.assertEqual(r["problem"], "Already up to date.")
        self.assertEqual(r["token"], "")

    def test_a_chosen_older_version_is_refused(self):
        dep = self.deployed()
        self.v2()
        self.v2()
        dep.blueprint_version = 2
        dep.save()
        r = self.client.post(f"{DEPLOYMENTS}{dep.pk}/upgrade-plan/", {"version": 1},
                             format="json")
        self.assertEqual(r.status_code, 400, r.content)


class ConflictTests(_Upgrade):
    def setUp(self):
        super().setUp()
        self.dep = self.deployed()
        rack = Rack.objects.get(name="AMS-R1")
        rack.u_height = 45
        rack.save()
        self.new_version(self.blueprint.body.replace("u_height: 42", "u_height: 48"))

    def test_a_hand_edit_is_kept_by_default(self):
        r = self.review(self.dep)
        rack = self.row(r, "rack", "conflict")
        self.assertFalse(rack["overwrite"])
        c = rack["conflicts"][0]
        self.assertEqual((c["field"], c["from"], c["to"], c["was"]),
                         ("u_height", "45", "48", "42"))
        self.ok(self.apply(self.dep, r["token"]))
        self.assertEqual(Rack.objects.get(name="AMS-R1").u_height, 45)
        # The hand edit is still a hand edit for Remove.
        self.dep.refresh_from_db()
        kept = {o["name"]: o for o in self.removal(self.dep)["keep"]}
        self.assertIn("Edited after the deployment.", kept["AMS-R1"]["reasons"])

    def test_a_ticked_conflict_is_overwritten(self):
        key = self.review(self.dep)["rows"][0]["key"]
        r = self.review(self.dep, overwrite=[key])
        self.assertTrue(self.row(r, "rack", "conflict")["overwrite"])
        self.ok(self.apply(self.dep, r["token"], overwrite=[key]))
        self.assertEqual(Rack.objects.get(name="AMS-R1").u_height, 48)

    def test_a_change_after_the_review_is_a_409(self):
        r = self.review(self.dep)
        rack = Rack.objects.get(name="AMS-R1")
        rack.description = "later"
        rack.save()
        res = self.apply(self.dep, r["token"])
        self.assertEqual(res.status_code, 409, res.content)
        self.assertIn("plan", res.json())
        self.dep.refresh_from_db()
        self.assertEqual(self.dep.blueprint_version, 1)
        self.assertFalse(BlueprintDeploymentRevision.objects.exists())

    def test_without_a_token_nothing_changes(self):
        self.assertEqual(self.apply(self.dep, "").status_code, 409)
        self.dep.refresh_from_db()
        self.assertEqual(self.dep.blueprint_version, 1)


class GoneTests(_Upgrade):
    IP = '  - ip: {address: "{{ gw }}", interface: {device: sw1, name: Vlan10}}\n'

    def test_kept_by_default_removed_when_ticked(self):
        dep = self.deployed()
        self.new_version(self.blueprint.body.replace(self.IP, ""))
        r = self.review(dep)
        ip = self.row(r, "ip", "gone")
        self.assertTrue(ip["removable"])
        self.assertFalse(ip["remove"])
        r2 = self.review(dep, remove=[ip["key"]])
        self.assertTrue(self.row(r2, "ip", "gone")["remove"])
        self.ok(self.apply(dep, r2["token"], remove=[ip["key"]]))
        self.assertFalse(IPAddress.objects.filter(ip_address="10.9.0.10").exists())
        self.assertFalse(dep.items.filter(kind="ip").exists())
        gone = ChangeLogEntry.objects.get(object_type="api.ipaddress", action="delete")
        self.assertEqual(gone.cause, f"Upgraded deployment #{dep.numid} to v2")

    def test_kept_when_not_ticked(self):
        dep = self.deployed()
        self.new_version(self.blueprint.body.replace(self.IP, ""))
        self.upgraded(dep)
        self.assertTrue(IPAddress.objects.filter(ip_address="10.9.0.10").exists())
        # Still the deployment's own: offered again next time, and Remove takes it.
        item = dep.items.get(kind="ip")
        self.assertEqual(item.position, 7)

    def test_remove_rules_hold(self):
        dep = self.deployed()
        ip = IPAddress.objects.get(ip_address="10.9.0.10")
        ip.description = "by hand"
        ip.save()
        body = (self.blueprint.body.replace(self.IP, "")
                .replace("  - vlan: {ref: users, vid: 10, name: users}\n", "")
                .replace(', vlan: users}', '}'))
        self.new_version(body)
        r = self.review(dep)
        ip_row = self.row(r, "ip", "gone")
        self.assertFalse(ip_row["removable"])
        self.assertIn("Edited after the deployment.", ip_row["reasons"])
        vlan = self.row(r, "vlan", "gone")
        self.assertFalse(vlan["removable"])
        self.assertTrue(any("which stays" in x for x in vlan["reasons"]), vlan)
        # Ticked anyway: kept.
        keys = [ip_row["key"], vlan["key"]]
        r = self.review(dep, remove=keys)
        self.ok(self.apply(dep, r["token"], remove=keys))
        self.assertTrue(IPAddress.objects.filter(pk=ip.pk).exists())
        self.assertEqual(VLAN.objects.count(), 1)


class IncludeTests(_Upgrade):
    def setUp(self):
        super().setUp()
        self.closet = Blueprint.objects.create(
            tenant=self.tenant, name="Access closet", slug="access-closet", body=CLOSET,
            **_derived(CLOSET))
        self.campus = Blueprint.objects.create(
            tenant=self.tenant, name="Campus", slug="campus", body=CAMPUS,
            parameters=_derived(CAMPUS)["parameters"])

    def test_an_included_blueprint_is_upgraded(self):
        target = {"site_id": str(self.site_a.pk), "values": {}}
        p = self.ok(self.plan(blueprint=self.campus, **target))
        r = self.ok(self.deploy(p["token"], blueprint=self.campus, body=target), 201)
        dep = BlueprintDeployment.objects.get(pk=r["deployment"]["id"])
        self.new_version(CLOSET.replace("role: network}", "role: network, u_height: 48}"),
                         bp=self.closet)
        d = self.ok(self.client.get(f"{DEPLOYMENTS}{dep.pk}/"))
        self.assertEqual(d["upgrade"]["includes"][0]["to"], 2)
        r = self.review(dep)
        self.assertTrue(r["ok"], r)
        racks = self.rows(r, "changed")
        self.assertEqual({x["ref"] for x in racks}, {"closet1.r", "closet2.r"})
        self.assertEqual({x["include"] for x in racks}, {"closet1", "closet2"})
        self.ok(self.apply(dep, r["token"]))
        self.assertEqual(set(Rack.objects.values_list("u_height", flat=True)), {48})
        dep.refresh_from_db()
        self.assertEqual(dep.blueprint_version, 1)
        self.assertEqual({b["version"] for b in dep.includes["blueprints"]}, {2})
        rev = dep.revisions.get()
        self.assertEqual({b["version"] for b in rev.includes["blueprints"]}, {1})


class RightsTests(_Upgrade):
    def test_missing_change_rights(self):
        dep = self.deployed()
        self.new_version(self.blueprint.body.replace('"{{ code }}-R1"', '"{{ code }}-RACK1"'))
        user = self.member("nochange", [(["*"], ["view"]), (MAKES, ["add", "delete"]),
                                        (["blueprint"], ["deploy"])])
        self.login(user)
        r = self.review(dep)
        self.assertFalse(r["ok"])
        self.assertIn("permission to change", self.row(r, "rack")["errors"][0])
        self.assertEqual(self.apply(dep, "x").status_code, 409)
        self.assertTrue(Rack.objects.filter(name="AMS-R1").exists())

    def test_needs_deploy(self):
        dep = self.deployed()
        self.new_version(self.blueprint.body.replace('"{{ code }}-R1"', '"{{ code }}-RACK1"'))
        self.login(self.member("nodeploy", [(["*"], ["view", "add", "change", "delete"])]))
        r = self.client.post(f"{DEPLOYMENTS}{dep.pk}/upgrade-plan/", {}, format="json")
        self.assertEqual(r.status_code, 403, r.content)
        d = self.ok(self.client.get(f"{DEPLOYMENTS}{dep.pk}/"))
        self.assertFalse(d["can_upgrade"])

    def test_another_tenant(self):
        dep = self.deployed()
        self.new_version(self.blueprint.body.replace('"{{ code }}-R1"', '"{{ code }}-RACK1"'))
        user = self.member("outsider", [(["*"], ["view", "add", "change"]),
                                        (["blueprint"], ["deploy"])], tenant=self.other)
        self.login(user, tenant=self.other)
        r = self.client.post(f"{DEPLOYMENTS}{dep.pk}/upgrade-plan/", {}, format="json")
        self.assertEqual(r.status_code, 404)
        r = self.client.post(f"{DEPLOYMENTS}{dep.pk}/upgrade/", {"token": "x"}, format="json")
        self.assertEqual(r.status_code, 404)
        self.assertTrue(Rack.objects.filter(name="AMS-R1").exists())


class StagedTests(_Upgrade):
    def stage(self, dep, **kw):
        r = self.review(dep, **kw)
        self.assertTrue(r["ok"], r)
        out = self.ok(self.client.post(f"{DEPLOYMENTS}{dep.pk}/stage-upgrade/",
                                       {**kw, "token": r["token"], "title": ""},
                                       format="json"), 201)
        return PlannedChange.objects.get(pk=out["planned_change"]["id"])

    def setUp(self):
        super().setUp()
        self.dep = self.deployed()
        self.new_version(self.blueprint.body.replace('"{{ code }}-R1"', '"{{ code }}-RACK1"'))

    def test_staged_then_applied(self):
        pc = self.stage(self.dep)
        self.assertEqual(pc.kind, "upgrade")
        self.assertEqual(pc.object_id, self.dep.pk)
        self.assertEqual(pc.title, "Upgrade Branch at Amsterdam to v2")
        self.assertNotIn("body", pc.payload)
        self.assertTrue(Rack.objects.filter(name="AMS-R1").exists())
        d = self.ok(self.client.get(f"{DEPLOYMENTS}{self.dep.pk}/"))
        self.assertEqual(d["planned_upgrade"]["id"], str(pc.pk))
        # A later version does not change what was planned.
        self.new_version(self.blueprint.body.replace('"{{ code }}-RACK1"', '"{{ code }}-X"'))
        prev = self.ok(self.client.post(f"{PLANNED}apply-many/",
                                        {"ids": [str(pc.pk)], "preview": True}, format="json"))
        self.assertTrue(prev["results"][0]["ok"], prev)
        out = self.ok(self.client.post(f"{PLANNED}{pc.pk}/apply/", {}, format="json"))
        self.assertEqual(out["state"], "applied")
        self.assertTrue(Rack.objects.filter(name="AMS-RACK1").exists())
        self.dep.refresh_from_db()
        self.assertEqual(self.dep.blueprint_version, 2)
        self.assertEqual(self.dep.revisions.count(), 1)

    def test_one_open_upgrade_at_a_time(self):
        self.stage(self.dep)
        r = self.review(self.dep)
        res = self.client.post(f"{DEPLOYMENTS}{self.dep.pk}/stage-upgrade/",
                               {"token": r["token"]}, format="json")
        self.assertEqual(res.status_code, 400, res.content)

    def test_refused_when_upgraded_since(self):
        pc = self.stage(self.dep)
        self.upgraded(self.dep)
        r = self.client.post(f"{PLANNED}{pc.pk}/apply/", {}, format="json")
        self.assertEqual(r.status_code, 400, r.content)
        self.assertIn("upgraded since", str(r.json()))
        pc.refresh_from_db()
        self.assertEqual(pc.state, PlannedChangeState.PLANNED)

    def test_refused_without_deploy_at_that_moment(self):
        pc = self.stage(self.dep)
        user = self.member("planner", [(["*"], ["view"]),
                                       (["plannedchange"], ["view", "change"]),
                                       (MAKES, ["add", "change"])])
        self.login(user)
        r = self.client.post(f"{PLANNED}{pc.pk}/apply/", {}, format="json")
        self.assertEqual(r.status_code, 403, r.content)
        self.assertTrue(Rack.objects.filter(name="AMS-R1").exists())
        self.dep.refresh_from_db()
        self.assertEqual(self.dep.blueprint_version, 1)

    def test_not_stageable_through_the_planned_change_api(self):
        r = self.client.post(PLANNED, {"kind": "upgrade", "object_type": "api.rack",
                                       "object_id": str(Rack.objects.get().pk),
                                       "payload": {"name": "x"}}, format="json")
        self.assertEqual(r.status_code, 400, r.content)


class NotUpgradableTests(_Upgrade):
    def test_a_removed_deployment(self):
        dep = self.deployed()
        self.new_version(self.blueprint.body.replace('"{{ code }}-R1"', '"{{ code }}-RACK1"'))
        rv = self.removal(dep)
        self.ok(self.remove(dep, rv["token"]))
        r = self.review(dep)
        self.assertFalse(r["ok"])
        self.assertIn("removed", r["problem"])
        self.assertEqual(Device.objects.count(), 0)
        self.assertEqual(Interface.objects.count(), 0)


class DocExampleTests(_Upgrade):
    """The worked example under Upgrading a deployment in the docs."""

    def test_the_worked_example(self):
        dep = self.deployed()
        rack = Rack.objects.get(name="AMS-R1")
        rack.u_height = 45
        rack.save()
        body = (self.blueprint.body
                .replace("objects:\n", RowTests.V2_PARAM, 1)
                .replace('"{{ code }}-R1"', '"{{ code }}-RACK1"')
                .replace("u_height: 42", "u_height: 48")
                .replace(GoneTests.IP, "")) + RowTests.V2_RACK.replace("u_height: 42",
                                                                      "u_height: 48")
        self.new_version(body)
        r = self.review(dep)
        self.assertEqual([p["name"] for p in r["parameters"]], ["floor"])
        self.assertEqual(self.row(r, "rack", "new")["name"], "AMS-R2-F1")
        conflict = self.row(r, "rack", "conflict")
        self.assertEqual([f["field"] for f in conflict["fields"]], ["name"])
        self.assertEqual([(c["from"], c["was"], c["to"]) for c in conflict["conflicts"]],
                         [("45", "42", "48")])
        self.assertEqual(self.row(r, "ip", "gone")["name"], "10.9.0.10/24")
        self.assertEqual(r["counts"]["same"], 6)
        self.ok(self.apply(dep, r["token"]))
        rack.refresh_from_db()
        self.assertEqual((rack.name, rack.u_height), ("AMS-RACK1", 45))
        self.assertTrue(IPAddress.objects.filter(ip_address="10.9.0.10").exists())
        self.assertTrue(Rack.objects.filter(name="AMS-R2-F1").exists())


class ReviewFixTests(_Upgrade):
    """Regressions from the review of the first upgrade build."""
    IP = GoneTests.IP

    def test_a_kept_leftover_is_never_matched_by_position(self):
        dep = self.deployed()
        v1 = self.blueprint.body
        self.new_version(v1.replace(self.IP, ""))
        self.upgraded(dep)
        self.assertEqual(dep.items.get(kind="ip").position, 7)
        # A different address now lands where the leftover was parked.
        self.new_version(v1.replace(self.IP, "") + '  - ip: {address: "10.9.0.99/24"}\n')
        r = self.review(dep)
        self.assertEqual(self.row(r, "ip", "new")["match"], "")
        self.assertEqual(self.row(r, "ip", "gone")["state"], "gone")
        self.upgraded(dep)
        self.assertTrue(IPAddress.objects.filter(ip_address="10.9.0.10").exists())
        self.assertTrue(IPAddress.objects.filter(ip_address="10.9.0.99").exists())

    def test_an_unrendered_match_is_a_conflict_never_a_change(self):
        dep = self.deployed()
        BlueprintDeployment.objects.filter(pk=dep.pk).update(body="objects: [")
        dep.refresh_from_db()
        self.new_version(self.blueprint.body.replace('"{{ code }}-R1"', '"{{ code }}-RACK1"'))
        r = self.review(dep)
        rack = self.row(r, "rack")
        self.assertEqual(rack["state"], "conflict", rack)
        self.assertEqual(rack["fields"], [])
        # Nothing ref-less is matched by position without its old step: the
        # review is refused rather than rewriting the wrong objects.
        self.assertFalse(r["ok"])
        self.assertEqual(self.apply(dep, r["token"]).status_code, 409)
        self.assertTrue(Rack.objects.filter(name="AMS-R1").exists())

    def test_an_unrendered_entry_is_never_matched_by_position(self):
        from types import SimpleNamespace

        from . import upgrade

        dep = self.deployed()
        rack = Rack.objects.get(name="AMS-R1")
        item = dep.items.get(kind="rack")
        step = SimpleNamespace(kind="rack", ref="", fields={"name": "X"}, origin=[])
        e = upgrade._Entry(item=item, obj=rack, step=None, path="")
        self.assertEqual(upgrade.match([step], [e]), {})

    def test_a_hand_edit_after_staging_refuses_the_staged_overwrite(self):
        dep = self.deployed()
        rack = Rack.objects.get(name="AMS-R1")
        rack.u_height = 45
        rack.save()
        self.new_version(self.blueprint.body.replace("u_height: 42", "u_height: 48")
                         .replace('"{{ code }}-R1"', '"{{ code }}-RACK1"'))
        key = self.row(self.review(dep), "rack", "conflict")["key"]
        r = self.review(dep, overwrite=[key])
        out = self.ok(self.client.post(f"{DEPLOYMENTS}{dep.pk}/stage-upgrade/",
                                       {"overwrite": [key], "token": r["token"], "title": ""},
                                       format="json"), 201)
        pc = PlannedChange.objects.get(pk=out["planned_change"]["id"])
        rack.refresh_from_db()
        rack.name = "AMS-CUSTOM"
        rack.save()
        prev = self.ok(self.client.post(f"{PLANNED}apply-many/",
                                        {"ids": [str(pc.pk)], "preview": True}, format="json"))
        self.assertFalse(prev["results"][0]["ok"], prev)
        res = self.client.post(f"{PLANNED}{pc.pk}/apply/", {}, format="json")
        self.assertEqual(res.status_code, 400, res.content)
        self.assertIn("Changed since it was planned", str(res.json()))
        rack.refresh_from_db()
        self.assertEqual((rack.name, rack.u_height), ("AMS-CUSTOM", 45))

    def test_a_second_edit_of_an_overwritten_field_refuses_too(self):
        dep = self.deployed()
        rack = Rack.objects.get(name="AMS-R1")
        rack.u_height = 45
        rack.save()
        self.new_version(self.blueprint.body.replace("u_height: 42", "u_height: 48"))
        key = self.row(self.review(dep), "rack", "conflict")["key"]
        r = self.review(dep, overwrite=[key])
        out = self.ok(self.client.post(f"{DEPLOYMENTS}{dep.pk}/stage-upgrade/",
                                       {"overwrite": [key], "token": r["token"], "title": ""},
                                       format="json"), 201)
        rack.refresh_from_db()
        rack.u_height = 46
        rack.save()
        res = self.client.post(f"{PLANNED}{out['planned_change']['id']}/apply/", {},
                               format="json")
        self.assertEqual(res.status_code, 400, res.content)
        self.assertEqual(Rack.objects.get(name="AMS-R1").u_height, 46)

    def _meanwhile(self, change):
        """Apply with ``change`` made to the deployment row between the token
        check and the lock, as a second submit or a removal would."""
        from unittest import mock

        from . import upgrade

        real = upgrade._token

        def token(deployment, *a, **kw):
            out = real(deployment, *a, **kw)
            if self.armed:
                self.armed = False
                BlueprintDeployment.objects.filter(pk=deployment.pk).update(**change)
            return out

        self.armed = False
        with mock.patch.object(upgrade, "_token", token):
            dep = self.deployed()
            self.new_version(self.blueprint.body + RowTests.V2_RACK.replace(
                "-F{{ floor }}", ""))
            r = self.review(dep)
            self.assertTrue(r["ok"], r)
            self.armed = True
            return dep, self.apply(dep, r["token"])

    def test_a_double_submit_is_refused_under_the_lock(self):
        dep, res = self._meanwhile({"blueprint_version": 2})
        self.assertEqual(res.status_code, 409, res.content)
        self.assertFalse(Rack.objects.filter(name="AMS-R2").exists())
        self.assertFalse(BlueprintDeploymentRevision.objects.exists())

    def test_an_upgrade_into_a_removed_deployment_is_refused(self):
        dep, res = self._meanwhile({"state": BlueprintDeployment.REMOVED})
        self.assertIn(res.status_code, (400, 409), res.content)
        self.assertFalse(Rack.objects.filter(name="AMS-R2").exists())
        self.assertFalse(BlueprintDeploymentRevision.objects.exists())

    def test_the_planned_upgrade_needs_planned_change_view(self):
        dep = self.deployed()
        self.new_version(self.blueprint.body.replace('"{{ code }}-R1"', '"{{ code }}-RACK1"'))
        StagedTests.stage(self, dep)
        self.ok(self.client.get(f"{DEPLOYMENTS}{dep.pk}/"))
        self.login(self.member("looker", [(MAKES + ["blueprint", "blueprintdeployment",
                                                     "site", "location"], ["view"])]))
        d = self.ok(self.client.get(f"{DEPLOYMENTS}{dep.pk}/"))
        self.assertIsNone(d["planned_upgrade"])

    def test_one_hand_edit_does_not_make_every_later_upgrade_noisy(self):
        dep = self.deployed()
        rack = Rack.objects.get(name="AMS-R1")
        rack.u_height = 45
        rack.save()
        self.new_version(self.blueprint.body.replace("u_height: 42", "u_height: 48"))
        self.upgraded(dep)
        # v3 renames the VLAN: nothing else was edited by hand, so it is a
        # plain change, and Remove calls only the rack edited.
        self.new_version(self.blueprint.body.replace("name: users}", "name: staff}"))
        r = self.review(dep)
        self.assertEqual(self.row(r, "vlan")["state"], "changed")
        self.upgraded(dep)
        dep.refresh_from_db()
        kept = self.removal(dep)["keep"]
        self.assertEqual([o["kind"] for o in kept], ["rack"])
