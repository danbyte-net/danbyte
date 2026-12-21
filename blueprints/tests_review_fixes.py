"""Blueprints: regressions from the review of the engine and the lifecycle."""
from __future__ import annotations

from datetime import timedelta

from api.models import VLAN, Cable, CableTermination, Device, Interface, IPAddress, Prefix
from auth_api.models import ObjectPermission
from planning.models import PlannedChange, PlannedChangeState

from .models import BlueprintDeployment
from .tests import DEPLOYMENTS
from .tests_engine import ALLOC, EngineBase

PLANNED = "/api/planning/planned-changes/"
HIDDEN = "something you can't see"


class _Fixes(EngineBase):
    def deploy_bp(self, bp, values=None, **extra):
        p, target = self.go(bp, values, **extra)
        self.assertTrue(p["ok"], p)
        self.ok(self.apply(bp, p, target), 201)
        return BlueprintDeployment.objects.filter(blueprint=bp).latest("created_at")

    def compare(self, dep):
        return self.ok(self.client.get(f"{DEPLOYMENTS}{dep.pk}/compare/"))

    def where(self, plan, kind, ref):
        return next(o["where"] for o in plan["objects"] if o["kind"] == kind and o["ref"] == ref)


class RemovalGateTests(_Fixes):
    def remover(self, name, constraints=None, sites=None, extra=None):
        user = self.member(name, [(["*"], ["view"]), (["vlan"], ["delete"])])
        grants = [(constraints, sites)] + (extra or [])
        for i, (cons, where) in enumerate(grants):
            p = ObjectPermission.objects.create(name=f"{name}-d{i}", object_types=["blueprint"],
                                                actions=["deploy"], constraints=cons)
            p.users.add(user)
            p.tenants.add(self.tenant)
            if where:
                p.sites.set(where)
        return user

    def test_a_grant_constrained_to_another_blueprint_cannot_remove(self):
        dep = self.deploy_bp(self.bp("objects:\n  - vlan: {vid: 78, name: y}\n", name="OtherBP"))
        self.login(self.remover("limited", constraints={"name": "Branch"}))
        self.assertEqual(self.client.get(f"{DEPLOYMENTS}{dep.pk}/removal/").status_code, 403)
        self.assertEqual(self.client.post(f"{DEPLOYMENTS}{dep.pk}/remove/", {"token": "x"},
                                          format="json").status_code, 403)
        self.assertTrue(VLAN.objects.filter(vlan_id=78).exists())

    def test_sites_of_separate_grants_do_not_add_up(self):
        dep = self.deploy_bp(self.bp("objects:\n  - vlan: {vid: 78, name: y}\n", name="OtherBP"))
        # Branch only at Amsterdam; any blueprint, but only at Berlin.
        user = self.remover("split", constraints={"name": "Branch"}, sites=[self.site_a],
                            extra=[(None, [self.site_b])])
        self.login(user)
        self.assertEqual(self.client.get(f"{DEPLOYMENTS}{dep.pk}/removal/").status_code, 403)

    def test_a_deleted_blueprint_needs_an_unconstrained_grant(self):
        bp = self.bp("objects:\n  - vlan: {vid: 78, name: y}\n", name="Branch")
        dep = self.deploy_bp(bp)
        bp.delete()
        self.login(self.remover("byname", constraints={"name": "Branch"}))
        self.assertEqual(self.client.get(f"{DEPLOYMENTS}{dep.pk}/removal/").status_code, 403)
        self.login(self.remover("anyone"))
        self.assertTrue(self.ok(self.client.get(f"{DEPLOYMENTS}{dep.pk}/removal/"))["ok"])


EXISTING = """\
objects:
  - device: {ref: sw, name: SW9, device_type: C9300, role: access}
  - interface: {device: {existing: AMS-CORE}, name: Vlan9, type: virtual}
  - cable:
      a: {existing: {device: AMS-CORE, port: Te1/1/1}}
      b: {device: sw, port: Gi1/0/1}
"""


class CompareTests(_Fixes):
    def test_existing_refs_and_ends_compare_unchanged(self):
        bp = self.bp(EXISTING)
        dep = self.deploy_bp(bp)
        c = self.compare(dep)
        self.assertTrue(c["ok"], c)
        self.assertEqual({o["kind"]: o["state"] for o in c["objects"]},
                         {"device": "unchanged", "interface": "unchanged",
                          "cable": "unchanged"})
        self.assertFalse(c["differs"])
        drift = self.ok(self.client.get(f"/api/blueprints/{bp.pk}/drift/"))
        self.assertEqual(drift["differ"], 0)

    def test_a_moved_existing_end_still_shows(self):
        dep = self.deploy_bp(self.bp(EXISTING))
        other = Interface.objects.create(device=self.core, name="Te1/1/2",
                                         type="10gbase-x-sfpp")
        CableTermination.objects.filter(cable__in=Cable.objects.all(),
                                        interface__name="Te1/1/1").update(interface=other)
        cable = next(o for o in self.compare(dep)["objects"] if o["kind"] == "cable")
        self.assertEqual(cable["state"], "changed")
        self.assertEqual(cable["changes"][0]["actual"], "AMS-CORE Te1/1/2")

    def test_adopted_rows_are_not_compared_field_by_field(self):
        VLAN.objects.create(tenant=self.tenant, site=self.site_a, vlan_id=50, name="old")
        dep = self.deploy_bp(self.bp("objects:\n  - vlan: {vid: 50, name: users, adopt: true}\n"))
        c = self.compare(dep)
        self.assertEqual([(o["role"], o["state"]) for o in c["objects"]],
                         [("adopted", "unchanged")])
        self.assertFalse(c["differs"])

    def test_far_end_names_only_what_the_caller_sees(self):
        dep = self.deploy_bp(self.bp(
            "objects:\n"
            "  - device: {ref: sw, name: SW9, device_type: C9300, role: access}\n"
            "  - device: {ref: sw2, name: SW10, device_type: C9300, role: access}\n"
            "  - cable:\n"
            "      a: {device: sw, port: Gi1/0/1}\n"
            "      b: {device: sw2, port: Gi1/0/1}\n"))
        secret = Device.objects.create(tenant=self.tenant, name="SECRET-DEV", site=self.site_a,
                                       device_type=self.dt, role=self.role)
        port = Interface.objects.create(device=secret, name="Gi1/0/1", type="1000base-t")
        CableTermination.objects.filter(end="B").update(interface=port)
        user = self.member("viewer", [
            (["blueprint", "blueprintdeployment", "cable", "interface", "site", "rack",
              "devicetype", "devicerole", "status"], ["view"])])
        ObjectPermission.objects.create(name="viewer-dev", object_types=["device"],
                                        actions=["view"],
                                        constraints={"name__startswith": "SW"}
                                        ).users.add(user)
        ObjectPermission.objects.get(name="viewer-dev").tenants.add(self.tenant)
        self.login(user)
        cable = next(o for o in self.compare(dep)["objects"] if o["kind"] == "cable")
        self.assertEqual(cable["state"], "changed")
        text = str(cable["changes"])
        self.assertNotIn("SECRET-DEV", text)
        self.assertIn(HIDDEN, text)


class StagingTests(_Fixes):
    def stage(self, bp, plan, target):
        return self.client.post(f"/api/blueprints/{bp.pk}/stage/",
                                {**target, "token": plan["token"]}, format="json")

    def test_staging_keeps_typed_values(self):
        bp = self.bp(ALLOC)
        p, _ = self.go(bp, {"sup": str(self.supernet.pk)})
        typed = {self.where(p, "prefix", "users"): "10.50.9.0/24"}
        p, target = self.go(bp, {"sup": str(self.supernet.pk)}, overrides=typed)
        self.assertTrue(p["ok"], p)
        r = self.ok(self.stage(bp, p, target), 201)
        dep = BlueprintDeployment.objects.get(pk=r["deployment"]["id"])
        self.assertEqual(dep.overrides, typed)
        pc = PlannedChange.objects.get(pk=r["planned_change"]["id"])
        prev = self.ok(self.client.post(f"{PLANNED}apply-many/",
                                        {"ids": [str(pc.pk)], "preview": True}, format="json"))
        self.assertTrue(prev["results"][0]["ok"], prev)
        self.ok(self.client.post(f"{PLANNED}{pc.pk}/apply/", {}, format="json"))
        self.assertEqual(str(Prefix.objects.get(vlan__isnull=False).cidr), "10.50.9.0/24")

    def test_staging_keeps_adopt_choices(self):
        old = VLAN.objects.create(tenant=self.tenant, site=self.site_a, vlan_id=50, name="users")
        bp = self.bp("objects:\n  - vlan: {ref: v, vid: 50, name: users}\n")
        p, _ = self.go(bp)
        self.assertFalse(p["ok"])
        adopt = [self.where(p, "vlan", "v")]
        p, target = self.go(bp, adopt=adopt)
        self.assertTrue(p["ok"], p)
        r = self.ok(self.stage(bp, p, target), 201)
        pc = PlannedChange.objects.get(pk=r["planned_change"]["id"])
        self.ok(self.client.post(f"{PLANNED}{pc.pk}/apply/", {}, format="json"))
        dep = BlueprintDeployment.objects.get(pk=r["deployment"]["id"])
        self.assertEqual(dep.adopt, adopt)
        row = dep.items.get()
        self.assertEqual((row.role, row.object_id), ("adopted", old.pk))
        self.assertEqual(VLAN.objects.filter(vlan_id=50).count(), 1)

    def test_a_typed_prefix_must_have_the_steps_length(self):
        bp = self.bp(ALLOC)
        p, _ = self.go(bp, {"sup": str(self.supernet.pk)})
        where = self.where(p, "prefix", "users")
        p, _ = self.go(bp, {"sup": str(self.supernet.pk)}, overrides={where: "10.50.128.0/17"})
        self.assertFalse(p["ok"])
        row = next(o for o in p["objects"] if o["where"] == where)
        self.assertIn("is not a /24", row["errors"][0])

    def test_a_forged_staged_change_cannot_drop_another_tenants_deployment(self):
        victim = BlueprintDeployment.objects.create(
            tenant=self.other, blueprint_name="x", body="objects: []\n", site=self.site_x,
            state=BlueprintDeployment.PLANNED)
        r = self.client.post(PLANNED, {"object_type": "blueprints.blueprintdeployment",
                                       "kind": "create", "object_id": str(victim.pk),
                                       "payload": {"blueprint_name": "zz"}}, format="json")
        self.assertEqual(r.status_code, 400, r.content)
        self.assertIn("object_type", r.json())
        # Even a row made some other way only drops its own tenant's deployment.
        pc = PlannedChange.objects.create(
            tenant=self.tenant, kind="create", object_type="blueprints.blueprintdeployment",
            object_id=victim.pk, payload={})
        pc.state = PlannedChangeState.CANCELLED
        pc.save()
        pc.delete()
        self.assertTrue(BlueprintDeployment.objects.filter(pk=victim.pk).exists())


class TeardownTests(_Fixes):
    def test_kept_reasons_never_name_what_the_caller_cannot_see(self):
        dep = self.deploy_bp(self.bp(
            "objects:\n  - device: {ref: sw, name: SW9, device_type: C9300, role: access}\n"))
        sw = Device.objects.get(name="SW9")
        cable = Cable.objects.create(tenant=self.tenant, label="SECRET-CABLE")
        CableTermination.objects.create(cable=cable, end="A",
                                        interface=sw.interfaces.get(name="Gi1/0/1"))
        CableTermination.objects.create(cable=cable, end="B",
                                        interface=self.core.interfaces.get(name="Te1/1/1"))
        user = self.member("remover", [
            (["blueprint", "blueprintdeployment", "device", "interface", "site"], ["view"]),
            (["device"], ["delete"]), (["blueprint"], ["deploy"])])
        self.login(user)
        r = self.ok(self.client.get(f"{DEPLOYMENTS}{dep.pk}/removal/"))
        kept = next(o for o in r["keep"] if o["kind"] == "device")
        self.assertIn(HIDDEN, kept["reasons"][0])
        self.assertNotIn("SECRET-CABLE", str(r))

    def test_a_staged_deployment_reads_changes_from_its_apply(self):
        p = self.ok(self.plan())
        r = self.ok(self.client.post(f"/api/blueprints/{self.blueprint.pk}/stage/",
                                     {**self.target(), "token": p["token"]}, format="json"),
                    201)
        pc = PlannedChange.objects.get(pk=r["planned_change"]["id"])
        self.ok(self.client.post(f"{PLANNED}{pc.pk}/apply/", {}, format="json"))
        dep = BlueprintDeployment.objects.get(pk=r["deployment"]["id"])
        self.assertIsNotNone(dep.started_at)
        # Staged a day before the apply; an address put in its prefix in
        # between is not the run's own.
        BlueprintDeployment.objects.filter(pk=dep.pk).update(
            created_at=dep.started_at - timedelta(days=1))
        prefix = Prefix.objects.get(cidr="10.9.0.0/24")
        ip = IPAddress.objects.create(tenant=self.tenant, ip_address="10.9.0.77", prefix=prefix)
        IPAddress.objects.filter(pk=ip.pk).update(
            created_at=dep.started_at - timedelta(hours=1))
        dep.refresh_from_db()
        removal = self.ok(self.client.get(f"{DEPLOYMENTS}{dep.pk}/removal/"))
        kept = {o["kind"]: o for o in removal["keep"]}
        self.assertIn("prefix", kept)
        self.assertIn("address 10.9.0.77", kept["prefix"]["reasons"][0])


class AdoptInterfaceTests(_Fixes):
    BODY = ("objects:\n"
            "  - interface: {device: {existing: AMS-CORE}, name: Te1/1/1,"
            " type: 10gbase-x-sfpp, adopt: true}\n")

    def test_adopting_an_interface_does_not_change_its_device(self):
        user = self.member("adopter", [(["*"], ["view"]), (["interface"], ["add"]),
                                       (["blueprint"], ["deploy"])])
        self.login(user)
        bp = self.bp(self.BODY)
        p, target = self.go(bp)
        self.assertTrue(p["ok"], p)
        self.assertEqual([o["role"] for o in p["objects"]], ["adopted"])
        self.assertNotIn("changed", p["counts"])
        self.ok(self.apply(bp, p, target), 201)
        dep = BlueprintDeployment.objects.get(blueprint=bp)
        self.assertEqual(list(dep.items.values_list("role", flat=True)), ["adopted"])

    def test_making_one_still_needs_change_on_the_device(self):
        user = self.member("maker", [(["*"], ["view"]), (["interface"], ["add"]),
                                     (["blueprint"], ["deploy"])])
        self.login(user)
        bp = self.bp("objects:\n"
                     "  - interface: {device: {existing: AMS-CORE}, name: Vlan9, type: virtual}\n")
        p, _ = self.go(bp)
        self.assertFalse(p["ok"])
        self.assertIn("permission to change AMS-CORE", p["objects"][0]["errors"][0])
