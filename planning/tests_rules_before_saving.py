"""Compliance rules asked before a change is live (#580): in a change set's
review and merge, and before a planned change is applied."""
from __future__ import annotations

from unittest import mock

from django.core import mail
from django.db import connection
from django.test.utils import CaptureQueriesContext

from api.models import (
    Cable,
    CableTermination,
    Device,
    DeviceRole,
    FrontPort,
    Interface,
    IPAddress,
    IPRole,
    Prefix,
    RearPort,
    Site,
    Status,
)
from audit.models import ChangeLogEntry
from compliance import whatif
from compliance.models import ComplianceRule
from core.models import Notification, TenantSettings

from .models import Board, PlannedChange, Task, TaskStatus
from .tests_change_sets import _Sets

ALL = ["view", "add", "change", "delete"]
OWN = ["site", "device", "cable", "interface", "devicerole", "changeset", "compliancerule",
       "plannedchange", "prefix", "ipaddress"]


class _Rules(_Sets):
    def setUp(self):
        super().setUp()
        self.spare = DeviceRole.objects.create(tenant=self.tenant, name="Spare", slug="spare")
        self.dist = DeviceRole.objects.create(tenant=self.tenant, name="Dist", slug="dist")
        self.d1, self.d2 = (self.box(n, self.dist) for n in ("d1", "d2"))
        self.sw = self.box("sw")
        self.up1, self.up2 = self.link(self.sw, self.d1, 1), self.link(self.sw, self.d2, 2)

    def box(self, name, role=None, **kw):
        return Device.objects.create(tenant=self.tenant, name=name, role=role or self.role, **kw)

    def port(self, device, name):
        return Interface.objects.create(device=device, name=name, type="10gbase-x-sfpp")

    def join(self, a, b):
        c = Cable.objects.create(tenant=self.tenant)
        for end, p in (("A", a), ("B", b)):
            kind = {Interface: "interface", FrontPort: "front_port", RearPort: "rear_port"}
            CableTermination.objects.create(cable=c, end=end, **{kind[type(p)]: p})
        return c

    def link(self, a, b, n):
        return self.join(self.port(a, f"Te{n}"), self.port(b, f"{a.name}-{n}"))

    def uplinks(self, **kw):
        return ComplianceRule.objects.create(
            tenant=self.tenant, name="Two uplinks", object_types=["device"],
            check_type="uplinks", min_count=2, uplink_roles=[str(self.dist.pk)],
            scope={"kind": "cmp", "field": "role", "cmp": "in", "values": [str(self.role.pk)]},
            **kw)

    def sited(self, **kw):
        return ComplianceRule.objects.create(
            tenant=self.tenant, name="Has a site", object_types=["device"],
            check_type="expression",
            condition={"kind": "empty", "field": "site", "negated": True}, **kw)

    def said(self, key="failing"):
        rules = self.review()["review"]["rules"]
        return [(r["object"], r["rule"], r["detail"]) for r in rules[key]]


class ReviewTests(_Rules):
    def test_removing_the_second_uplink(self):
        self.uplinks()
        self.delete(f"/api/cables/{self.up2.pk}/")
        got = self.review()["review"]
        self.assertTrue(got["ok"])
        self.assertEqual(
            [(r["object"], r["rule"], r["detail"]) for r in got["rules"]["failing"]],
            [("sw", "Two uplinks", "1 uplink (d1), needs 2")])
        self.assertEqual((got["rules"]["blocked"], got["rules"]["fixed"]), (0, []))
        self.assertTrue(Cable.objects.filter(pk=self.up2.pk).exists())
        # A warning does not stop the merge.
        self.merge(got["token"])

    def test_what_failed_already_is_not_new(self):
        self.sited()
        self.uplinks()
        self.up2.delete()
        self.patch(f"/api/devices/{self.sw.pk}/", {"description": "x"})
        self.assertEqual(self.said(), [])

    def test_newly_passes(self):
        self.sited()
        site = Site.objects.create(tenant=self.tenant, name="S")
        self.patch(f"/api/devices/{self.sw.pk}/", {"site_id": str(site.pk)})
        self.assertEqual(self.said("fixed"), [("sw", "Has a site", "")])

    def test_an_object_the_set_makes(self):
        self.sited()
        self.uplinks()
        self.post("/api/devices/", {"name": "new", "role_id": str(self.role.pk),
                                    "device_type_id": str(self.dtype.pk)})
        rules = self.review()["review"]["rules"]
        # Its uplinks are not documented yet: unknown, and no failure.
        self.assertEqual([(r["object"], r["rule"], r["live"]) for r in rules["failing"]],
                         [("new", "Has a site", False)])
        self.assertEqual(rules["unsure"], [])

    def test_can_no_longer_be_told(self):
        self.uplinks(blocks=True)
        self.delete(f"/api/cables/{self.up1.pk}/")
        self.delete(f"/api/cables/{self.up2.pk}/")
        got = self.review()["review"]
        self.assertEqual(got["rules"]["failing"], [])
        self.assertEqual([(r["object"], r["detail"]) for r in got["rules"]["unsure"]],
                         [("sw", "No network cables recorded")])
        self.merge(got["token"])

    def test_neighbours(self):
        """A distribution switch that changes role takes an uplink from the
        switches cabled to it, through a patch panel too."""
        self.uplinks()
        other = self.box("other")
        self.link(other, self.d1, 1)
        panel = self.box("panel", DeviceRole.objects.create(
            tenant=self.tenant, name="P", slug="p", is_patch_panel=True))
        rear = RearPort.objects.create(device=panel, name="R")
        front = FrontPort.objects.create(device=panel, name="F", rear_port=rear,
                                         rear_port_position=1)
        self.join(self.port(other, "Te2"), front)
        far = self.join(rear, self.port(self.d2, "x"))
        self.patch(f"/api/devices/{self.d2.pk}/", {"role_id": str(self.spare.pk)})
        self.assertEqual({r[0] for r in self.said()}, {"sw", "other"})
        fresh = self._new_set("Two")
        self.delete(f"/api/cables/{far.pk}/", cs=fresh)
        got = self.review(fresh)["review"]["rules"]
        # Its port now leads nowhere known.
        self.assertEqual([(r["object"], r["rule"]) for r in got["unsure"]],
                         [("other", "Two uplinks")])

    def test_the_interface_of_a_device(self):
        def rule(name, **match):
            ComplianceRule.objects.create(
                tenant=self.tenant, name=name, object_types=["device"], check_type="expression",
                scope={"kind": "cmp", "field": "role", "cmp": "in",
                       "values": [str(self.role.pk)]},
                condition={"kind": "has", "field": "interface", "negated": False,
                           "match": match})

        rule("Cabled", names=["Te1"], cable=True)
        rule("To dist", peer_roles=[str(self.dist.pk)])
        self.delete(f"/api/cables/{self.up1.pk}/")
        self.assertEqual([r[:2] for r in self.said()], [("sw", "Cabled")])
        fresh = self._new_set("Two")
        for d in (self.d1, self.d2):
            self.patch(f"/api/devices/{d.pk}/", {"role_id": str(self.spare.pk)}, cs=fresh)
        got = self.review(fresh)["review"]["rules"]["failing"]
        self.assertEqual([(r["object"], r["rule"]) for r in got], [("sw", "To dist")])

    def test_a_gateway_address_concerns_its_prefix(self):
        ComplianceRule.objects.create(
            tenant=self.tenant, name="Gateway", object_types=["prefix"],
            check_type="expression",
            condition={"kind": "empty", "field": "gateway", "negated": True})
        status = Status.objects.filter(tenant=self.tenant).first() or Status.objects.create(
            tenant=self.tenant, name="A", slug="active", available_to=["ipaddress"])
        role = IPRole.objects.create(tenant=self.tenant, name="G", slug="g", is_gateway=True)
        p = Prefix.objects.create(tenant=self.tenant, cidr="10.0.0.0/24")
        ip = IPAddress.objects.create(tenant=self.tenant, prefix=p, ip_address="10.0.0.1",
                                      role=role, status=status)
        self.delete(f"/api/ips/{ip.pk}/")
        self.assertEqual([r[:2] for r in self.said()], [("10.0.0.0/24", "Gateway")])

    def test_deleting_a_site_concerns_what_was_there(self):
        self.sited()
        site = Site.objects.create(tenant=self.tenant, name="Old")
        Device.objects.filter(pk=self.sw.pk).update(site=site)
        self.delete(f"/api/sites/{site.pk}/")
        self.assertEqual([r[0] for r in self.said()], ["sw"])

    def test_reader_sees_only_their_objects(self):
        self.uplinks()
        ams, lon = (Site.objects.create(tenant=self.tenant, name=n) for n in ("AMS", "LON"))
        Device.objects.filter(pk__in=[self.sw.pk, self.d2.pk]).update(site=ams)
        Device.objects.filter(pk=self.d1.pk).update(site=lon)
        self.delete(f"/api/cables/{self.up2.pk}/")
        self.review()
        reader = self.member("ams", ["device", "cable"], ["view"], [ams])
        self.grant(reader, ["changeset", "compliancerule"], ["view"])
        self.as_user(reader)
        rows = self.rows()["review"]["rules"]
        self.assertEqual([r["detail"] for r in rows["failing"]],
                         ["1 uplink ((restricted)), needs 2"])
        self.as_user(self.member("noview", ["changeset", "device", "cable"], ["view"]))
        rows = self.rows()["review"]["rules"]
        self.assertEqual((rows["failing"], rows["hidden"]), ([], 1))

    def test_no_rules_no_answer(self):
        self.patch(f"/api/devices/{self.sw.pk}/", {"description": "x"})
        self.assertIsNone(self.review()["review"]["rules"])

    def test_a_check_that_dies_leaves_the_review(self):
        from django.db import OperationalError

        self.sited()
        self.patch(f"/api/devices/{self.sw.pk}/", {"description": "x"})
        with mock.patch.object(whatif, "_judge_all", side_effect=OperationalError("slow")):
            got = self.review()["review"]
        self.assertTrue(got["ok"])
        self.assertIsNone(got["rules"])

    def test_queries_do_not_grow_with_the_tenant(self):
        self.uplinks()
        self.delete(f"/api/cables/{self.up2.pk}/")

        def cost():
            with CaptureQueriesContext(connection) as ctx:
                self.review()
            return len(ctx.captured_queries), " ".join(q["sql"] for q in ctx.captured_queries)

        cost()
        few, _sql = cost()
        far = [self.box(f"x{i}") for i in range(8)]
        d3 = self.box("d3", self.dist)
        cables = [self.link(b, d3, 1) for b in far]
        again, sql = cost()
        self.assertEqual(few, again)
        self.assertFalse([c for c in cables if str(c.pk) in sql])


class MergeTests(_Rules):
    def setUp(self):
        super().setUp()
        self.rule = self.uplinks(blocks=True)
        self.delete(f"/api/cables/{self.up2.pk}/")

    def go(self, token, status, **body):
        r = self.client.post(f"/api/change-sets/{self.set.pk}/merge/",
                             {"token": token, **body}, format="json")
        self.assertEqual(r.status_code, status, r.content)
        return r.json()

    def test_blocks_and_says_why(self):
        got = self.review()["review"]
        self.assertEqual(got["rules"]["blocked"], 1)
        said = self.go(got["token"], 409)
        self.assertEqual(said["code"], "rule_blocked")
        self.assertEqual(said["detail"], "Nothing was merged. sw would newly fail Two uplinks: "
                                         "1 uplink (d1), needs 2.")
        self.assertTrue(Cable.objects.filter(pk=self.up2.pk).exists())

    def test_past_it_with_the_right_and_a_reason(self):
        got = self.review()["review"]
        mia = self.member("mia", OWN, [*ALL, "merge"])
        self.grant(mia, ["*"], ["override_block"])  # "*" never carries it
        self.as_user(mia)
        self.go(got["token"], 403, past_rule="moving the switch")
        self.grant(mia, ["compliancerule"], ["override_block"])
        self.assertTrue(self.rows()["review"]["rules"]["may_override"])
        self.go(got["token"], 200, past_rule="moving the switch")
        self.assertFalse(Cable.objects.filter(pk=self.up2.pk).exists())
        events = {e["kind"]: e["comment"] for e in self.rows()["events"]}
        self.assertEqual(events["past_rule"], "moving the switch")
        entry = ChangeLogEntry.objects.get(object_type="api.cable", action="delete")
        self.assertIn("past a rule that blocks it: moving the switch", str(vars(entry)))

    def told(self, user):
        return list(Notification.objects.filter(user=user).values_list("title", "body"))

    def test_approvers_are_told_once(self):
        bob = self.member("bob", OWN, [*ALL, "approve"])
        bob.email = "bob@x.com"
        bob.save()
        row = TenantSettings.for_tenant(self.tenant)
        row.change_sets_need_approval = True
        row.save()
        got = self.review()["review"]
        with self.captureOnCommitCallbacks(execute=True), mock.patch(
                "django_rq.get_queue", side_effect=ConnectionError):
            self.go(got["token"], 200, reason="urgent", past_rule="known")
        me = self.admin.username
        self.assertEqual(self.told(bob), [(
            "Merged without approval and past a rule: Office Utrecht",
            f"{me}, past Two uplinks: known\nWithout approval: urgent")])
        self.assertEqual([m.to for m in mail.outbox], [["bob@x.com"]])
        self.assertEqual(self.told(self.admin), [])

    def test_merging_without_approval_does_not_skip_it(self):
        row = TenantSettings.for_tenant(self.tenant)
        row.change_sets_need_approval = True
        row.save()
        got = self.review()["review"]
        self.assertEqual(self.go(got["token"], 409, reason="urgent")["code"], "rule_blocked")
        self.go(got["token"], 200, reason="urgent", past_rule="known")
        kinds = {e["kind"] for e in self.rows()["events"]}
        self.assertLessEqual({"past_rule", "merged_unapproved"}, kinds)

    def test_what_failed_before_does_not_block(self):
        self.up1.delete()
        self.link(self.sw, self.d1, 3)
        Cable.objects.filter(pk=self.up2.pk).delete()
        fresh = self._new_set("Other")
        self.patch(f"/api/devices/{self.sw.pk}/", {"description": "x"}, cs=fresh)
        got = self.review(fresh)["review"]
        self.assertEqual(got["rules"]["blocked"], 0)
        self.merge(got["token"], fresh)

    def test_live_moved_since_the_review(self):
        self.link(self.sw, self.box("d3", self.dist), 3)
        got = self.review()["review"]
        self.assertEqual(got["rules"]["blocked"], 0)
        self.up1.delete()
        self.assertEqual(self.go(got["token"], 409)["code"], "rule_blocked")
        self.assertTrue(Cable.objects.filter(pk=self.up2.pk).exists())

    def test_a_rule_that_blocks_since_the_review(self):
        ComplianceRule.objects.update(blocks=False)
        got = self.review()["review"]
        ComplianceRule.objects.update(blocks=True)
        self.assertEqual(self.go(got["token"], 409)["code"], "not_reviewed")

    def test_a_broken_rule_does_not_block(self):
        self.rule.uplink_roles = ["00000000-0000-0000-0000-000000000000"]
        self.rule.save()
        got = self.review()["review"]
        self.assertEqual(got["rules"]["skipped"], [{
            "rule": "Two uplinks", "reason": "A referenced device role no longer exists."}])
        self.go(got["token"], 200)


class PlannedChangeTests(_Rules):
    def plan(self, **payload):
        r = self.client.post("/api/planning/planned-changes/", {
            "object_type": "api.device", "object_id": str(self.d2.pk),
            "payload": payload}, format="json")
        self.assertEqual(r.status_code, 201, r.content)
        return r.json()["id"]

    def apply(self, pk, status, **body):
        r = self.client.post(f"/api/planning/planned-changes/{pk}/apply/", body, format="json")
        self.assertEqual(r.status_code, status, r.content)
        return r.json()

    def test_asks_first_only_when_told_to(self):
        self.uplinks()
        pk = self.plan(role_id=str(self.spare.pk))
        said = self.apply(pk, 409, check=True)
        self.assertEqual(said["code"], "would_fail")
        self.assertEqual([(r["object"], r["detail"]) for r in said["rules"]["failing"]][0],
                         ("sw", "1 uplink (d1), needs 2"))
        self.d2.refresh_from_db()
        self.assertEqual(self.d2.role_id, self.dist.pk)
        self.assertEqual(PlannedChange.objects.get(pk=pk).state, "planned")
        # A script that never heard of it applies as before.
        self.apply(pk, 200)
        self.d2.refresh_from_db()
        self.assertEqual(self.d2.role_id, self.spare.pk)

    def test_a_blocking_rule_stops_it(self):
        self.uplinks(blocks=True)
        pk = self.plan(role_id=str(self.spare.pk))
        self.assertIn("sw would newly fail", self.apply(pk, 409)["detail"])
        many = self.client.post("/api/planning/planned-changes/apply-many/",
                                {"ids": [pk]}, format="json").json()
        self.assertFalse(many["results"][0]["ok"])
        self.assertIn("would newly fail", many["results"][0]["error"])
        self.apply(pk, 200, past_rule="agreed")
        entry = ChangeLogEntry.objects.filter(
            object_type="api.device", object_id=str(self.d2.pk), action="update").first()
        self.assertIn("agreed", str(vars(entry)))

    def test_who_hears_of_it(self):
        """The task's assignee and the people who keep the rules, not who did
        it, and no name for a keeper who may not see the change."""
        self.uplinks(blocks=True)
        site = Site.objects.create(tenant=self.tenant, name="AMS")
        Device.objects.filter(pk=self.d2.pk).update(site=site)
        pk = self.plan(role_id=str(self.spare.pk))
        board = Board.objects.create(tenant=self.tenant, name="B", slug="b")
        status = TaskStatus.objects.create(tenant=self.tenant, board=board, name="To do")
        task = Task.objects.create(tenant=self.tenant, board=board, status=status, title="T")
        PlannedChange.objects.filter(pk=pk).update(task=task)
        anna = self.member("anna", ["plannedchange", "task", "board"], ["view"])
        task.assignees.add(anna, self.admin)
        rules = self.member("rules", ["compliancerule"], ["view", "change"])
        other = self.member("other", ["plannedchange"], ["view", "change"])
        with self.captureOnCommitCallbacks(execute=True), mock.patch(
                "django_rq.get_queue", side_effect=ConnectionError):
            self.apply(pk, 200, past_rule="agreed")

        def told(user):
            return list(Notification.objects.filter(
                user=user, kind="change_past_rule").values_list("title", "body"))

        title = "Applied past a rule: Two uplinks"
        me = self.admin.username
        self.assertEqual([t for t, _b in told(anna)], [title])
        self.assertIn("d2", told(anna)[0][1])
        self.assertEqual(told(rules), [(title, f"{me}: agreed")])
        self.assertEqual((told(self.admin), told(other), mail.outbox), ([], [], []))

    def test_preview_of_several(self):
        self.uplinks()
        ids = [self.plan(role_id=str(self.spare.pk)), self.plan(description="x")]
        got = self.client.post("/api/planning/planned-changes/apply-many/",
                               {"ids": ids, "preview": True}, format="json").json()["results"]
        self.assertEqual([len(r["rules"]["failing"]) for r in got], [1, 0])
        self.d2.refresh_from_db()
        self.assertEqual(self.d2.role_id, self.dist.pk)

    def test_a_new_object(self):
        self.sited()
        r = self.client.post("/api/planning/planned-changes/", {
            "object_type": "api.device", "kind": "create",
            "payload": {"name": "n", "device_type_id": str(self.dtype.pk)}}, format="json")
        said = self.apply(r.json()["id"], 409, check=True)["rules"]["failing"]
        self.assertEqual([(x["object"], x["live"]) for x in said], [("n", False)])
        self.assertFalse(Device.objects.filter(name="n").exists())
        self.apply(r.json()["id"], 200)
        self.assertEqual(Device.objects.filter(name="n").count(), 1)

    def test_ordinary_saves_are_not_checked(self):
        self.uplinks(blocks=True)
        with mock.patch.object(whatif, "Watch") as watch:
            r = self.client.delete(f"/api/cables/{self.up2.pk}/")
        self.assertEqual(r.status_code, 204)
        watch.assert_not_called()


class PartialCablingTests(_Rules):
    def test_same_as_the_whole(self):
        """Around a few devices, the partial network is the whole one."""
        from compliance.connections import Network

        panel = self.box("panel")
        rear = RearPort.objects.create(device=panel, name="R", positions=2)
        far_rear = RearPort.objects.create(device=self.box("panel2"), name="R", positions=2)
        fronts = [[FrontPort.objects.create(device=r.device, name=f"F{i}", rear_port=r,
                                            rear_port_position=i) for i in (1, 2)]
                  for r in (rear, far_rear)]
        self.join(rear, far_rear)
        self.join(self.port(self.sw, "Te7"), fronts[0][1])
        self.join(fronts[1][1], self.port(self.d1, "Te7"))
        self.join(self.port(self.sw, "Te8"), fronts[0][0])
        whole, part = Network(self.tenant), Network(self.tenant, {self.sw.pk})

        def ends(net):
            return sorted((str(f), str(p.id)) for f, p in net.ends[self.sw.pk])

        self.assertEqual(len(ends(whole)), 3)
        self.assertEqual(ends(part), ends(whole))
        self.assertEqual([p.id for p in part.open[self.sw.pk]],
                         [p.id for p in whole.open[self.sw.pk]])
