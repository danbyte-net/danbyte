"""Blueprints after stage 1: removing a deployment, staging one as a planned
change, comparing it with its blueprint, and "part of deployment"."""
from __future__ import annotations

from api.models import VLAN, Cable, Device, Interface, IPAddress, Prefix, Rack
from audit.models import ChangeLogEntry
from auth_api.models import ObjectPermission
from planning.models import PlannedChange, PlannedChangeState

from .models import BlueprintDeployment, BlueprintDeploymentObject
from .tests import DEPLOYMENTS, MAKES, Base

PLANNED = "/api/planning/planned-changes/"


class _Deployed(Base):
    def deployed(self, **values):
        p = self.ok(self.plan(**self.target(**values)) if values else self.plan())
        self.assertTrue(p["ok"], p)
        r = self.ok(self.deploy(p["token"], body=self.target(**values)), 201)
        return BlueprintDeployment.objects.get(pk=r["deployment"]["id"])

    def removal(self, dep, include=()):
        q = f"?include={','.join(include)}" if include else ""
        return self.ok(self.client.get(f"{DEPLOYMENTS}{dep.pk}/removal/{q}"))

    def remove(self, dep, token, include=()):
        return self.client.post(f"{DEPLOYMENTS}{dep.pk}/remove/",
                                {"token": token, "include": list(include)}, format="json")

    def made(self):
        return (Rack.objects.count(), Device.objects.count(), Cable.objects.count(),
                VLAN.objects.count(), Prefix.objects.count(), IPAddress.objects.count())


class RemoveTests(_Deployed):
    def test_review_then_remove_everything(self):
        dep = self.deployed()
        r = self.removal(dep)
        self.assertTrue(r["ok"], r)
        self.assertEqual([o["kind"] for o in r["delete"]],
                         ["cable", "ip", "prefix", "interface", "device", "device", "vlan",
                          "rack"])
        self.assertEqual(r["keep"], [])
        out = self.ok(self.remove(dep, r["token"]))
        self.assertEqual(out["deleted"], 8)
        self.assertEqual(self.made(), (0, 0, 0, 0, 0, 0))
        self.assertEqual(Interface.objects.count(), 0)
        dep.refresh_from_db()
        self.assertEqual(dep.state, "removed")
        self.assertEqual(dep.removed_by, self.admin)
        self.assertEqual(out["deployment"]["state"], "removed")
        # The deletes name the deployment as their cause.
        gone = ChangeLogEntry.objects.filter(
            object_type__in=[f"api.{m}" for m in MAKES], action="delete")
        self.assertTrue(gone.exists())
        self.assertEqual({c for c in gone.values_list("cause", flat=True)},
                         {f"Removed deployment #{dep.numid} of blueprint Branch"})
        # Removed once is removed.
        again = self.removal(dep)
        self.assertFalse(again["ok"])
        self.assertIn("already removed", again["problem"])

    def test_an_edited_object_is_kept_with_what_holds_it(self):
        dep = self.deployed()
        sw1 = Device.objects.get(name="AMS-SW01")
        sw1.description = "moved by hand"
        sw1.save()
        r = self.removal(dep)
        kept = {o["name"]: o for o in r["keep"]}
        self.assertIn("Edited after the deployment.", kept["AMS-SW01"]["reasons"])
        self.assertTrue(kept["AMS-SW01"]["changed"])
        self.assertEqual(kept["AMS-R1"]["reasons"], ["Holds AMS-SW01, which is kept."])
        self.assertFalse(kept["AMS-R1"]["changed"])
        # The cable on sw1 and its addresses still go: they are unchanged.
        self.ok(self.remove(dep, r["token"]))
        self.assertTrue(Device.objects.filter(name="AMS-SW01").exists())
        self.assertTrue(Rack.objects.filter(name="AMS-R1").exists())
        self.assertFalse(Device.objects.filter(name="AMS-SW02").exists())
        self.assertEqual(Cable.objects.count(), 0)

    def test_a_ticked_object_is_deleted_anyway(self):
        dep = self.deployed()
        sw1 = Device.objects.get(name="AMS-SW01")
        sw1.description = "x"
        sw1.save()
        key = str(dep.items.get(object_id=sw1.pk).pk)
        r = self.removal(dep, include=[key])
        self.assertEqual(r["keep"], [])
        ticked = [o for o in r["delete"] if o["key"] == key][0]
        self.assertTrue(ticked["ticked"])
        self.ok(self.remove(dep, r["token"], include=[key]))
        self.assertEqual(Device.objects.count(), 0)

    def test_what_it_gained_keeps_it(self):
        dep = self.deployed()
        prefix = Prefix.objects.get(cidr="10.9.0.0/24")
        IPAddress.objects.create(tenant=self.tenant, ip_address="10.9.0.77", prefix=prefix)
        r = self.removal(dep)
        kept = {o["kind"]: o for o in r["keep"]}
        self.assertIn("address 10.9.0.77", kept["prefix"]["reasons"][0])
        # Its VLAN holds a kept prefix.
        self.assertIn("vlan", kept)
        self.ok(self.remove(dep, r["token"]))
        self.assertTrue(IPAddress.objects.filter(ip_address="10.9.0.77").exists())
        self.assertTrue(Prefix.objects.filter(pk=prefix.pk).exists())

    def test_adopted_objects_are_never_deleted(self):
        dep = self.deployed()
        row = dep.items.get(kind="vlan")
        row.role = "adopted"
        row.save()
        r = self.removal(dep)
        vlan = [o for o in r["keep"] if o["kind"] == "vlan"][0]
        self.assertFalse(vlan["changed"])
        self.assertIn("never deleted", vlan["reasons"][0])
        self.ok(self.remove(dep, r["token"], include=[vlan["key"]]))
        self.assertEqual(VLAN.objects.count(), 1)

    def test_a_change_after_the_review_is_a_conflict(self):
        dep = self.deployed()
        r = self.removal(dep)
        Rack.objects.filter(name="AMS-R1").update(description="later")
        rack = Rack.objects.get(name="AMS-R1")
        rack.save()
        res = self.remove(dep, r["token"])
        self.assertEqual(res.status_code, 409, res.content)
        self.assertIn("AMS-R1", [o["name"] for o in res.json()["review"]["keep"]])
        self.assertEqual(Device.objects.count(), 2)

    def test_without_a_token_nothing_goes(self):
        dep = self.deployed()
        self.assertEqual(self.remove(dep, "").status_code, 409)
        self.assertEqual(Device.objects.count(), 2)

    def test_gone_objects_are_listed(self):
        dep = self.deployed()
        Cable.objects.all().delete()
        r = self.removal(dep)
        self.assertEqual([o["kind"] for o in r["gone"]], ["cable"])


class RemovePermissionTests(_Deployed):
    def user(self, name, *, deploy=True, delete=True, sites=None):
        grants = [(["*"], ["view"]), (MAKES, ["delete"] if delete else [])]
        user = self.member(name, grants)
        if deploy:
            p = ObjectPermission.objects.create(name=f"{name}-d", object_types=["blueprint"],
                                                actions=["deploy"])
            p.users.add(user)
            p.tenants.add(self.tenant)
            if sites:
                p.sites.set(sites)
        return user

    def test_removing_needs_deploy(self):
        dep = self.deployed()
        self.login(self.user("nodeploy", deploy=False))
        r = self.client.get(f"{DEPLOYMENTS}{dep.pk}/removal/")
        self.assertEqual(r.status_code, 403)
        self.assertEqual(self.remove(dep, "x").status_code, 403)
        self.assertFalse(self.ok(self.client.get(f"{DEPLOYMENTS}{dep.pk}/"))["can_remove"])

    def test_removing_needs_delete_on_every_object(self):
        dep = self.deployed()
        self.login(self.user("nodelete", delete=False))
        r = self.removal(dep)
        self.assertFalse(r["ok"])
        self.assertIn("You may not delete", r["problem"])
        self.assertEqual(r["token"], "")
        self.assertEqual(self.remove(dep, "x").status_code, 400)
        self.assertEqual(Device.objects.count(), 2)

    def test_deploy_grant_at_another_site(self):
        dep = self.deployed()
        self.login(self.user("berlin", sites=[self.site_b]))
        r = self.client.get(f"{DEPLOYMENTS}{dep.pk}/removal/")
        self.assertEqual(r.status_code, 403)
        self.assertIn("Amsterdam", r.json()["detail"])

    def test_with_rights(self):
        dep = self.deployed()
        self.login(self.user("remover"))
        self.assertTrue(self.ok(self.client.get(f"{DEPLOYMENTS}{dep.pk}/"))["can_remove"])
        r = self.removal(dep)
        self.assertTrue(r["ok"], r)
        self.ok(self.remove(dep, r["token"]))
        self.assertEqual(Device.objects.count(), 0)

    def test_other_tenant_cannot_reach_it(self):
        dep = self.deployed()
        outsider = self.member("outsider", [(["*"], ["view", "delete"]),
                                            (["blueprint"], ["deploy"])], tenant=self.other)
        self.login(outsider, tenant=self.other)
        self.assertEqual(self.client.get(f"{DEPLOYMENTS}{dep.pk}/removal/").status_code, 404)
        self.assertEqual(self.remove(dep, "x").status_code, 404)


class StageTests(_Deployed):
    def stage(self, token, **extra):
        return self.client.post(f"/api/blueprints/{self.blueprint.pk}/stage/",
                                {**self.target(), "token": token, **extra}, format="json")

    def staged(self, **extra):
        p = self.ok(self.plan())
        r = self.ok(self.stage(p["token"], **extra), 201)
        return BlueprintDeployment.objects.get(pk=r["deployment"]["id"]), \
            PlannedChange.objects.get(pk=r["planned_change"]["id"])

    def test_stage_makes_nothing_and_records_one_change(self):
        dep, pc = self.staged(title="", planned_for="2027-01-04")
        self.assertEqual(self.made(), (0, 0, 0, 0, 0, 0))
        self.assertEqual(dep.state, "planned")
        self.assertEqual(dep.items.count(), 0)
        self.assertEqual(pc.object_type, "blueprints.blueprintdeployment")
        self.assertEqual(pc.object_id, dep.pk)
        self.assertEqual(pc.object_site_id, self.site_a.pk)
        self.assertEqual(pc.title, "Deploy Branch at Amsterdam")
        self.assertEqual(str(pc.planned_for), "2027-01-04")
        self.assertIn("2 devices", pc.display[0]["to"])
        # It reads like any planned change, and is on the deployment.
        listed = self.ok(self.client.get(f"{PLANNED}?no_task=1"))
        self.assertIn(str(pc.pk), [c["id"] for c in listed["results"]])
        d = self.ok(self.client.get(f"{DEPLOYMENTS}{dep.pk}/"))
        self.assertEqual(d["state"], "planned")
        self.assertEqual(d["planned_change"]["id"], str(pc.pk))
        self.assertFalse(d["can_remove"])

    def test_applying_makes_the_objects(self):
        dep, pc = self.staged()
        out = self.ok(self.client.post(f"{PLANNED}{pc.pk}/apply/", {}, format="json"))
        self.assertEqual(out["state"], "applied")
        self.assertEqual(Device.objects.filter(site=self.site_a).count(), 2)
        dep.refresh_from_db()
        self.assertEqual(dep.state, "applied")
        self.assertIsNotNone(dep.applied_at)
        self.assertEqual(dep.items.count(), 8)
        self.assertEqual(dep.cause, f"Deployed from blueprint Branch v1 (deployment #{dep.numid})")
        made = ChangeLogEntry.objects.filter(object_type="api.device", action="create")
        self.assertEqual(set(made.values_list("cause", flat=True)), {dep.cause})
        pc.refresh_from_db()
        self.assertEqual(pc.state, PlannedChangeState.APPLIED)
        self.assertEqual(pc.created_object_id, dep.pk)
        self.assertEqual(BlueprintDeployment.objects.count(), 1)

    def test_apply_uses_the_body_that_was_staged(self):
        dep, pc = self.staged()
        self.blueprint.body = self.blueprint.body.replace("{{ code }}-R1", "{{ code }}-RACK")
        self.blueprint.version = 2
        self.blueprint.save()
        self.ok(self.client.post(f"{PLANNED}{pc.pk}/apply/", {}, format="json"))
        self.assertTrue(Rack.objects.filter(name="AMS-R1").exists())

    def test_apply_needs_deploy_rights_at_that_moment(self):
        dep, pc = self.staged()
        user = self.member("planner", [(["*"], ["view"]),
                                       (["plannedchange"], ["view", "change"]),
                                       (MAKES, ["add"])])
        self.login(user)
        r = self.client.post(f"{PLANNED}{pc.pk}/apply/", {}, format="json")
        self.assertEqual(r.status_code, 403, r.content)
        self.assertEqual(self.made(), (0, 0, 0, 0, 0, 0))
        dep.refresh_from_db()
        self.assertEqual(dep.state, "planned")
        prev = self.ok(self.client.post(f"{PLANNED}apply-many/",
                                        {"ids": [str(pc.pk)], "preview": True}, format="json"))
        self.assertFalse(prev["results"][0]["ok"])

    def test_a_name_taken_since_refuses_and_makes_nothing(self):
        dep, pc = self.staged()
        Rack.objects.create(tenant=self.tenant, site=self.site_a, name="AMS-R1")
        prev = self.ok(self.client.post(f"{PLANNED}apply-many/",
                                        {"ids": [str(pc.pk)], "preview": True}, format="json"))
        self.assertFalse(prev["results"][0]["ok"])
        self.assertIn("AMS-R1", prev["results"][0]["error"])
        r = self.client.post(f"{PLANNED}{pc.pk}/apply/", {}, format="json")
        self.assertEqual(r.status_code, 400, r.content)
        self.assertEqual(Device.objects.count(), 0)
        dep.refresh_from_db()
        self.assertEqual(dep.state, "planned")

    def test_apply_many(self):
        dep, pc = self.staged()
        prev = self.ok(self.client.post(f"{PLANNED}apply-many/",
                                        {"ids": [str(pc.pk)], "preview": True}, format="json"))
        self.assertTrue(prev["results"][0]["ok"], prev)
        out = self.ok(self.client.post(f"{PLANNED}apply-many/", {"ids": [str(pc.pk)]},
                                       format="json"))
        self.assertEqual(out["applied"], 1)
        self.assertEqual(Device.objects.count(), 2)

    def test_cancel_drops_the_planned_deployment(self):
        dep, pc = self.staged()
        self.ok(self.client.post(f"{PLANNED}{pc.pk}/cancel/", {}, format="json"))
        self.assertFalse(BlueprintDeployment.objects.filter(pk=dep.pk).exists())

    def test_delete_drops_it_too(self):
        dep, pc = self.staged()
        self.assertEqual(self.client.delete(f"{PLANNED}{pc.pk}/").status_code, 204)
        self.assertFalse(BlueprintDeployment.objects.filter(pk=dep.pk).exists())

    def test_staging_needs_a_review(self):
        r = self.stage("")
        self.assertEqual(r.status_code, 409)
        self.assertEqual(BlueprintDeployment.objects.count(), 0)
        self.assertEqual(PlannedChange.objects.count(), 0)

    def test_staging_into_a_task(self):
        from planning.models import Board, Task, TaskStatus

        board = Board.objects.create(tenant=self.tenant, name="B", slug="b")
        status = TaskStatus.objects.create(tenant=self.tenant, board=board, name="To do")
        task = Task.objects.create(tenant=self.tenant, board=board, status=status, title="T")
        dep, pc = self.staged(task=str(task.pk))
        self.assertEqual(pc.task, task)
        self.ok(self.client.post(f"{PLANNED}{pc.pk}/apply/", {}, format="json"))
        self.assertTrue(task.links.filter(object_id=dep.pk).exists())

    def test_staging_needs_plan_rights_and_deploy(self):
        user = self.member("nodeploy", [(["*"], ["view"]), (["plannedchange"], ["add"]),
                                        (MAKES, ["add"])])
        self.login(user)
        self.assertEqual(self.plan().status_code, 403)
        user = self.member("noplan", [(["*"], ["view"]), (MAKES, ["add"]),
                                      (["blueprint"], ["deploy"])])
        self.login(user)
        p = self.ok(self.plan())
        r = self.stage(p["token"])
        self.assertEqual(r.status_code, 403)
        self.assertEqual(BlueprintDeployment.objects.count(), 0)


class CompareTests(_Deployed):
    def compare(self, dep):
        return self.ok(self.client.get(f"{DEPLOYMENTS}{dep.pk}/compare/"))

    def test_fresh_deployment_is_unchanged(self):
        dep = self.deployed()
        c = self.compare(dep)
        self.assertTrue(c["ok"], c)
        self.assertFalse(c["differs"], c)
        self.assertEqual(c["counts"]["unchanged"], 8)
        self.assertEqual(c["not_made"], [])

    def test_changed_and_missing(self):
        dep = self.deployed()
        sw2 = Device.objects.get(name="AMS-SW02")
        sw2.name = "AMS-SPARE"
        sw2.save()
        VLAN.objects.all().update(name="guests")
        Cable.objects.all().delete()
        c = self.compare(dep)
        self.assertTrue(c["differs"])
        by = {(o["kind"], o["name"]): o for o in c["objects"]}
        dev = by[("device", "AMS-SW02")]
        self.assertEqual(dev["state"], "changed")
        self.assertEqual(dev["changes"], [{"field": "name", "label": "Name",
                                           "expected": "AMS-SW02", "actual": "AMS-SPARE"}])
        vlan = [o for o in c["objects"] if o["kind"] == "vlan"][0]
        self.assertEqual(vlan["changes"][0]["actual"], "guests")
        self.assertEqual([o["state"] for o in c["objects"] if o["kind"] == "cable"],
                         ["missing"])
        self.assertEqual(c["counts"]["changed"], 2)

    def test_a_moved_device_and_a_retyped_rack(self):
        dep = self.deployed()
        sw1 = Device.objects.get(name="AMS-SW01")
        sw1.rack = None
        sw1.position = None
        sw1.save()
        c = self.compare(dep)
        dev = [o for o in c["objects"] if o["name"] == "AMS-SW01"][0]
        self.assertEqual({ch["field"] for ch in dev["changes"]}, {"rack", "position"})

    def test_blueprint_drift_summary(self):
        dep = self.deployed()
        url = f"/api/blueprints/{self.blueprint.pk}/drift/"
        self.assertEqual(self.ok(self.client.get(url))["differ"], 0)
        Rack.objects.filter(name="AMS-R1").update(u_height=48)
        d = self.ok(self.client.get(url))
        self.assertEqual((d["checked"], d["differ"], d["ids"]), (1, 1, [str(dep.pk)]))

    def test_planned_has_nothing_to_compare(self):
        p = self.ok(self.plan())
        r = self.ok(self.client.post(f"/api/blueprints/{self.blueprint.pk}/stage/",
                                     {**self.target(), "token": p["token"]}, format="json"),
                    201)
        c = self.ok(self.client.get(f"{DEPLOYMENTS}{r['deployment']['id']}/compare/"))
        self.assertFalse(c["ok"])


class PartOfTests(_Deployed):
    def test_object_pages_find_their_deployment(self):
        dep = self.deployed()
        sw1 = Device.objects.get(name="AMS-SW01")
        r = self.ok(self.client.get(
            f"{DEPLOYMENTS}for-object/?object_type=api.device&object_id={sw1.pk}"))
        self.assertEqual(r["results"], [{
            "id": str(dep.pk), "numid": dep.numid, "blueprint_name": "Branch",
            "state": "applied", "site": "Amsterdam", "role": "created"}])
        other = Interface.objects.filter(device=sw1, name="Gi1/0/1").get()
        r = self.ok(self.client.get(
            f"{DEPLOYMENTS}for-object/?object_type=interface&object_id={other.pk}"))
        self.assertEqual(r["results"], [])

    def test_only_deployments_the_caller_sees(self):
        self.deployed()
        sw1 = Device.objects.get(name="AMS-SW01")
        user = self.member("devonly", [(["device"], ["view"])])
        self.login(user)
        r = self.client.get(f"{DEPLOYMENTS}for-object/?object_type=device&object_id={sw1.pk}")
        self.assertEqual(r.status_code, 403)
        # A site viewer elsewhere sees neither the device nor the deployment.
        user = self.member("berlin", [(["*"], ["view"])], sites=[self.site_b])
        self.login(user)
        r = self.ok(self.client.get(
            f"{DEPLOYMENTS}for-object/?object_type=device&object_id={sw1.pk}"))
        self.assertEqual(r["results"], [])

    def test_rows_point_at_real_roles(self):
        dep = self.deployed()
        self.assertEqual(set(dep.items.values_list("role", flat=True)),
                         {BlueprintDeploymentObject.CREATED})
