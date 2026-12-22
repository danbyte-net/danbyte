"""Which approvals a set needs (planning.approval_rules), the business approval
by people who don't edit, and that neither can be got round."""
from __future__ import annotations

import importlib
from datetime import timedelta

from django.apps import apps as django_apps
from django.contrib.auth.models import Group
from django.utils import timezone

from api.models import Device, DeviceRole, Rack, Site
from audit.models import ChangeLogEntry
from auth_api.models import ObjectPermission
from core.models import Notification, Tag, TenantSettings

from . import approval, approval_rules
from .models import ApprovalRule, ChangeSet, ChangeSetApproval
from .tests_change_set_approval import ALL, _Approval

VIEWS = ["view", "approve_business"]


class _Rules(_Approval):
    """anna prepares, bob approves, sam decides and edits nothing."""

    def setUp(self):
        super().setUp()
        TenantSettings.objects.update(change_sets_need_approval=False, change_set_fields=[])
        self.sam = self.member("sam", self.TYPES, VIEWS)

    def rule(self, when="always", match=(), **kw):
        kw = kw or {"technical": 1}
        return ApprovalRule.objects.create(
            tenant=self.tenant, when=when, match=[str(m) for m in match], **kw)

    def approval(self):
        return self.rows()["approval"]

    def kinds(self):
        """``{kind: people}`` of what the set needs."""
        return {a["kind"]: a["people"] for a in self.approval()["asks"]}

    def decide(self, status=200, user=None, **body):
        self.as_user(user or self.sam)
        got = self.rows()
        return self.step("approve-business", {
            "token": got["review"] and got["review"]["token"],
            "plan": got["approval"]["plan"], **body}, status)

    def tech(self, user=None, status=200):
        self.as_user(user or self.bob)
        return self.step("approve", {"token": self.token()}, status)

    def edit(self, status=200, user=None, **body):
        self.as_user(user or self.anna)
        with self.captureOnCommitCallbacks(execute=True):
            r = self.client.patch(f"/api/change-sets/{self.set.pk}/", body, format="json")
        self.assertEqual(r.status_code, status, r.content)
        return r.json()

    def state(self):
        self.set.refresh_from_db()
        return self.set.state


class WhichRulesTests(_Rules):
    def needs(self, set_name, make):
        """Whether the only rule applies to a set made by ``make``."""
        self.as_user(self.admin)
        self.set = self._new_set(set_name)
        make()
        got = self.review()
        self.assertTrue(got["review"]["ok"], got["changes"])
        return bool(got["approval"]["asks"])

    def test_sites_before_and_after_and_what_is_at_no_site(self):
        core, edge = (Site.objects.create(tenant=self.tenant, name=n) for n in ("Core", "Edge"))
        self.rule("sites", [core.pk])
        rack = Rack.objects.create(tenant=self.tenant, name="R", site=edge)
        dev = self._device(name="in-core")
        Device.objects.filter(pk=dev.pk).update(site=core)
        self.assertFalse(self.needs("edge", lambda: self.patch(
            f"/api/racks/{rack.pk}/", {"description": "x"})))
        self.assertTrue(self.needs("away from core", lambda: self.patch(
            f"/api/devices/{dev.pk}/", {"site_id": str(edge.pk)})))
        self.assertTrue(self.needs("nowhere", lambda: self.post(
            "/api/vrfs/", {"name": "shared"})))

    def test_a_role_and_a_tag_reach_the_ports_and_cables_of_the_device(self):
        a, b, c = (self._device(name=n) for n in ("a", "b", "c"))
        core = DeviceRole.objects.create(tenant=self.tenant, name="Core", slug="core")
        Device.objects.filter(pk=a.pk).update(role=core)
        tag = Tag.objects.create(tenant=self.tenant, name="gold", slug="gold")
        b.tags.add(tag)
        ports = {d.name: d.interfaces.first() or d.interfaces.create(name="Gi1", type="1000base-t")
                 for d in (a, b, c)}
        rule = self.rule("roles", [core.pk])

        def port(name):
            return lambda: self.patch(f"/api/interfaces/{ports[name].pk}/", {"description": "x"})

        def cable(x, y):
            return lambda: self.post("/api/cables/", {
                "a": [{"kind": "interface", "id": str(ports[x].pk)}],
                "b": [{"kind": "interface", "id": str(ports[y].pk)}]})

        self.assertTrue(self.needs("core port", port("a")))
        self.assertFalse(self.needs("other port", port("c")))
        self.assertTrue(self.needs("core cable", cable("a", "c")))
        rule.when, rule.match = "tags", [str(tag.pk)]
        rule.save()
        self.assertTrue(self.needs("gold port", port("b")))
        self.assertTrue(self.needs("gold off", lambda: self.patch(
            f"/api/devices/{b.pk}/", {"tag_ids": []})))
        self.assertFalse(self.needs("no gold", port("a")))

    def test_types_deletes_and_what_goes_along(self):
        dev = self._device(name="a")
        dev.interfaces.create(name="Gi9", type="1000base-t")
        rule = self.rule("types", ["api.interface"])
        self.assertFalse(self.needs("vrf", lambda: self.post("/api/vrfs/", {"name": "v"})))
        self.assertTrue(self.needs("device", lambda: self.delete(f"/api/devices/{dev.pk}/")))
        rule.when, rule.match = "deletes", []
        rule.save()
        self.assertFalse(self.needs("add", lambda: self.post("/api/vrfs/", {"name": "v"})))
        self.assertTrue(self.needs("del", lambda: self.delete(f"/api/devices/{dev.pk}/")))

    def test_no_risk_chosen_counts_as_high(self):
        self.rule("risk", ["medium"])
        self.review()
        self.assertEqual(self.kinds(), {"technical": 1})
        self.edit(risk="low")
        self.assertEqual(self.kinds(), {})
        self.edit(risk="high")
        self.assertEqual(self.kinds(), {"technical": 1})

    def test_a_rule_about_something_deleted_counts_for_every_set(self):
        """Not for none: that would drop the rule without anybody noticing."""
        gone = Site.objects.create(tenant=self.tenant, name="Old")
        rule = self.rule("sites", [gone.pk], technical=1)
        rule.names = {str(gone.pk): "Old"}
        rule.save()
        self.review()
        self.assertEqual(self.kinds(), {})
        gone.delete()
        ask = self.approval()["asks"][0]
        self.assertIn("Old", ask["why"][0])
        ApprovalRule.objects.update(match=[])
        self.assertEqual(self.kinds(), {"technical": 1})

    def test_what_cant_be_worked_out_counts(self):
        rule = self.rule("deletes")
        rule.gone = []
        for facts, hit in ((None, None), ({"unknown": True}, True)):
            self.assertIs(approval_rules.applies(rule, facts, ""), hit)
        # Known only after the review, and nothing is submitted or let through.
        self.assertTrue(self.approval()["later"])
        self.step("submit", status=400)

    def test_every_rule_counts_and_the_strictest_of_each_kind(self):
        net = Group.objects.create(name="Network")
        self.rule(technical=1)
        self.rule(technical=2, business=1)
        self.rule(technical=2, technical_group=net.pk)
        asks = self.approval()["asks"]
        self.assertEqual([(a["kind"], a["people"], a["group"]) for a in asks],
                         [("technical", 2, "Network"), ("business", 1, "")])

    def test_it_is_asked_again_when_it_is_merged(self):
        """A tag put on live after the approval brings a rule in."""
        dev = self._device(name="a")
        tag = Tag.objects.create(tenant=self.tenant, name="gold", slug="gold")
        self.rule("tags", [tag.pk], technical=1)
        self.patch(f"/api/devices/{dev.pk}/", {"description": "x"})
        self.review()
        self.assertEqual(self.kinds(), {})
        dev.tags.add(tag)
        got = self.step("merge", {"token": self.token()}, 409)
        self.assertEqual(got["code"], "not_approved")
        dev.refresh_from_db()
        self.assertEqual(dev.description, "")
        self.assertEqual(self.kinds(), {"technical": 1})


class PeopleTests(_Rules):
    def test_two_people_and_one_of_them_twice(self):
        self.rule(technical=2)
        carl = self.member("carl", self.TYPES, [*ALL, "approve"])
        self.submitted()
        self.assertEqual(self.tech()["state"], "submitted")
        self.tech(status=403)
        self.step("merge", {"token": self.token()}, 409, user=self.anna)
        self.assertEqual(self.tech(carl)["state"], "approved")
        self.step("merge", {"token": self.token()}, user=self.anna)
        entry = ChangeLogEntry.objects.get(object_type="api.site", object_id=self.site)
        self.assertEqual(entry.cause, "Change set Office, prepared by anna, approved by bob and carl")

    def test_only_a_group_counts_and_leaving_it_too(self):
        net = Group.objects.create(name="Network")
        self.rule(technical=1, technical_group=net.pk)
        self.submitted()
        self.assertIn("Network", str(self.tech(status=403)))
        self.assertIn("Nobody in Network", self.approval()["asks"][0]["stuck"]["text"])
        self.bob.groups.add(net)
        self.assertEqual(self.tech()["state"], "approved")
        self.bob.groups.clear()
        self.step("merge", {"token": self.token()}, 409, user=self.anna)
        self.assertFalse(self.approval()["met"])

    def test_a_deleted_group_is_nobody_not_everybody(self):
        net = Group.objects.create(name="Network")
        self.rule(technical=1, technical_group=net.pk)
        net.delete()
        self.submitted()
        self.tech(status=403)
        self.assertEqual(approval.approvers(ChangeSet.objects.get(pk=self.set.pk)), [])

    def test_only_the_author_can_and_the_page_says_so(self):
        self.rule(technical=3)
        self.grant(self.anna, ["changeset"], ["approve"])
        self.review()
        # bob and the superuser of the tests; not anna, who made it.
        self.assertEqual(self.approval()["asks"][0]["stuck"]["text"],
                         "Only 2 people can give the technical approval, and it asks for 3.")

    def test_other_rules_reach_the_sets_under_way(self):
        from .approval import rules_changed

        rule = self.rule(technical=1)
        self.submitted()
        self.tech()
        rule.technical = 2
        rule.save()
        rules_changed(self.tenant, self.admin)
        self.assertEqual(self.state(), "submitted")
        self.assertEqual(self.rows()["events"][0]["kind"], "withdrawn")
        rule.technical = 1
        rule.save()
        rules_changed(self.tenant, self.admin)
        self.assertEqual(self.state(), "approved")


class BusinessTests(_Rules):
    def setUp(self):
        super().setUp()
        self.both = self.rule(technical=1, business=1)

    def test_both_are_needed_in_any_order(self):
        self.submitted()
        self.assertEqual(self.told(self.sam), ["change_set_submitted"])
        self.assertEqual(self.decide(comment="Fine for Sunday")["state"], "submitted")
        self.step("merge", {"token": self.token()}, 409, user=self.anna)
        self.assertEqual(self.tech()["state"], "approved")
        self.assertEqual(self.told(self.anna), ["change_set_approved"])
        self.step("merge", {"token": self.token()}, user=self.anna)
        entry = ChangeLogEntry.objects.get(object_type="api.site", object_id=self.site)
        self.assertEqual(entry.cause, "Change set Office, prepared by anna, approved by bob "
                                      "and for the business by sam")
        said = {e["kind"]: e["comment"] for e in self.rows()["events"]}
        self.assertEqual(said["approved_business"], "Fine for Sunday")

    def test_the_business_right_changes_and_merges_nothing(self):
        self.submitted()
        self.as_user(self.sam)
        token = self.token()
        for path in ("review", "submit", "approve", "close", "merge"):
            self.step(path, {"token": token, "reason": "x"}, 403)
        change = self.rows()["changes"][0]["id"]
        self.step(f"changes/{change}/remove", status=403)
        self.edit(403, self.sam, risk="low")
        r = self.client.patch(f"/api/sites/{self.site}/", {"name": "x"}, format="json",
                              **self._h())
        self.assertIn(r.status_code, (403, 409), r.content)
        self.assertEqual(self.state(), "submitted", r.content)
        self.decide()
        self.step("merge", {"token": token, "reason": "x"}, 403)
        self.assertFalse(Site.objects.filter(pk=self.site).exists())

    def test_the_technical_right_is_not_the_business_one(self):
        self.submitted()
        self.decide(403, self.bob)

    def test_nobody_approves_their_own_work_in_either_kind(self):
        """#582, done when: the author can't approve their own set when a second
        person is required. Nor who changed a part or set the risk, nor a
        superuser."""
        self.grant(self.anna, ["changeset"], VIEWS)
        self.grant(self.anna, ["changeset"], ["approve"])
        self.submitted()
        self.decide(403, self.anna)
        self.tech(self.anna, 403)
        self.grant(self.bob, ["changeset"], VIEWS)
        self.edit(user=self.bob, risk="medium")
        self.review()
        self.as_user(self.anna)
        self.step("submit")
        for user in (self.bob, self.anna):
            self.decide(403, user)
        self.tech(status=403)
        self.edit(user=self.admin, impact="None")
        self.decide(403, self.admin)

    def test_a_hidden_change_is_said_and_not_approved(self):
        half = self.member("half", ["site", "changeset"], VIEWS)
        self.post("/api/racks/", {"name": "R1", "site_id": self.site})
        self.submitted()
        got = self.decide(403, half)
        self.assertIn("1 change you can't see", str(got))
        page = self.rows()
        self.assertEqual((page["hidden"], page["approval"]["business_blocked"]),
                         (1, "You can't see every change in it."))
        self.assertIsNone(page["review"]["token"])
        self.assertEqual(page["approval"]["asks"][0]["why"], ["An approval rule applies"])
        r = self.client.get("/api/change-sets/waiting/").json()
        self.assertEqual((r["count"], r["approves"]), (0, True))

    def test_a_site_limited_right_reaches_every_change(self):
        here = Site.objects.create(tenant=self.tenant, name="Here")
        there = Site.objects.create(tenant=self.tenant, name="There")
        local = self.member("local", ["site", "rack"], ["view"])
        self.grant(local, ["changeset"], ["view"])
        self.grant(local, ["changeset"], ["approve_business"], sites=[here])
        self.as_user(self.anna)
        self.set = self._new_set("Racks")
        self.post("/api/racks/", {"name": "R1", "site_id": str(here.pk)})
        self.post("/api/racks/", {"name": "R2", "site_id": str(there.pk)})
        self.submitted()
        self.assertEqual(self.told(local), [])
        self.assertIn("outside the sites", str(self.decide(403, local)))
        self.step("send-back", {"comment": "x"}, 403)
        rows = {r["name"]: r["id"] for r in self.rows()["changes"]}
        self.step(f"changes/{rows['R2']}/remove", user=self.anna)
        self.submitted()
        self.decide(user=local)

    def test_another_tenant(self):
        self.submitted()
        out = self.member("out", ["*"], [*ALL, *VIEWS, "approve"], tenant=self.other)
        self.client.force_login(out)
        for path in ("approve-business", "send-back"):
            self.step(path, {"token": "x", "plan": "x", "comment": "x"}, 404)
        self.assertEqual(self.client.get("/api/change-sets/waiting/").json()["count"], 0)
        self.assertEqual(
            self.client.get(f"/api/change-sets/{self.set.pk}/report/").status_code, 404)
        self.assertNotIn(out, approval.approvers(self.set, "business"))

    def test_an_approver_sends_it_back(self):
        self.submitted()
        self.assertEqual(self.step("send-back", {"comment": "Not in December"},
                                   user=self.sam)["state"], "open")

    def test_what_is_needed_is_said_and_asked(self):
        TenantSettings.objects.update(change_set_fields=None)
        self.review()
        self.assertEqual(self.approval()["missing"], ["description", "risk", "planned"])
        self.assertIn("risk", self.step("submit", status=400))
        now = timezone.now()
        self.edit(400, planned_from=now.isoformat())
        self.edit(400, planned_from=now.isoformat(), planned_to=now.isoformat())
        self.edit(400, change_url="javascript:alert(1)")
        self.edit(description="New office", risk="low", planned_from=now.isoformat(),
                  planned_to=(now + timedelta(hours=1)).isoformat())
        self.step("submit")

    def test_the_page_in_plain_words(self):
        self.as_user(self.admin)
        self.set = self._new_set("Second office")
        self.office()
        self.review()
        got = self.rows()
        self.assertIn("Adds 1 site, 1 rack, ", got["plainly"][0])
        self.assertIn("2 devices (Access)", got["plainly"][0])
        self.assertTrue(got["plainly"][0].endswith(" at Utrecht."))
        self.assertEqual(got["sites"], {"names": ["Utrecht"], "shared": False})


class ChangedAfterwardsTests(_Rules):
    def setUp(self):
        super().setUp()
        self.rule(technical=1, business=1)
        self.edit(risk="medium")
        self.submitted()
        self.decide()
        self.tech()
        self.assertEqual(self.state(), "approved")

    def left(self):
        return sorted(self.set.approvals.values_list("kind", flat=True))

    def test_a_change_withdraws_both(self):
        self.as_user(self.anna)
        self.patch(f"/api/sites/{self.site}/", {"name": "Utrecht 2"})
        self.assertEqual((self.state(), self.left()), ("open", []))

    def test_the_reason_and_the_number_withdraw_nothing(self):
        self.edit(description="Better words", change_number="CHG1", name="Office 2")
        self.assertEqual(self.state(), "approved")

    def test_another_time_withdraws_the_business_one(self):
        now = timezone.now()
        Notification.objects.all().delete()
        self.edit(planned_from=now.isoformat(),
                  planned_to=(now + timedelta(hours=1)).isoformat())
        self.assertEqual((self.state(), self.left()), ("submitted", ["technical"]))
        self.assertEqual((self.told(self.sam), self.told(self.bob)),
                         (["change_set_submitted"], []))
        self.decide()
        self.assertEqual(self.state(), "approved")

    def test_a_higher_risk_withdraws_the_business_one_a_lower_one_both(self):
        self.edit(risk="high")
        self.assertEqual((self.state(), self.left()), ("submitted", ["technical"]))
        self.edit(risk="low")
        self.assertEqual((self.state(), self.left()), ("open", []))

    def test_an_old_page_does_not_decide(self):
        now = timezone.now()
        self.edit(planned_from=now.isoformat(),
                  planned_to=(now + timedelta(hours=1)).isoformat())
        self.decide(409, plan="0" * 16)
        self.decide(409, token="0" * 40)

    def test_what_was_asked_for_is_not_emptied(self):
        TenantSettings.objects.update(change_set_fields=["risk", "description"])
        self.edit(400, risk="")


class MergeTests(_Rules):
    def window(self, start, end):
        now = timezone.now()
        self.edit(planned_from=(now + timedelta(hours=start)).isoformat(),
                  planned_to=(now + timedelta(hours=end)).isoformat())

    def test_outside_the_planned_time_takes_a_reason_and_tells(self):
        self.rule(technical=1, business=1)
        self.window(5, 6)
        self.submitted()
        self.decide()
        self.tech()
        self.assertTrue(self.approval()["outside"])
        Notification.objects.all().delete()
        got = self.step("merge", {"token": self.token()}, 409, user=self.anna)
        self.assertEqual(got["code"], "outside_window")
        self.step("merge", {"token": self.token(), "outside_window": "Truck is early"})
        self.assertEqual((self.told(self.sam), self.told(self.bob)),
                         (["change_set_outside"],) * 2)
        self.assertIn("outside_window", [e["kind"] for e in self.rows()["events"]])

    def test_inside_it_nothing_is_asked(self):
        self.rule(technical=1)
        self.window(-1, 1)
        self.approved()
        self.step("merge", {"token": self.token()}, user=self.anna)

    def test_an_emergency_skips_both_and_tells_both(self):
        self.rule(technical=1, business=1)
        self.grant(self.anna, ["changeset"], ["merge_unapproved"])
        self.review()
        self.step("merge", {"token": self.token(), "reason": "Site is down"})
        self.assertEqual((self.told(self.sam), self.told(self.bob)),
                         (["change_set_unapproved"],) * 2)
        self.as_user(self.sam)
        r = self.client.get("/api/change-sets/?without_approval=1").json()
        self.assertEqual([(s["name"], s["merge_reason"]) for s in r["results"]],
                         [("Office", "Site is down")])
        ChangeSet.objects.update(merged_at=timezone.now() - timedelta(days=91))
        r = self.client.get("/api/change-sets/?without_approval=1").json()
        self.assertEqual(r["results"], [])
        self.as_user(self.anna)
        self.assertEqual(
            self.client.get("/api/change-sets/?without_approval=1").status_code, 403)

    def test_what_was_asked_stays_when_the_rules_go(self):
        self.rule(technical=1)
        self.approved()
        self.step("merge", {"token": self.token()}, user=self.anna)
        ApprovalRule.objects.all().delete()
        ask = self.approval()["asks"][0]
        self.assertEqual((ask["why"], [g["by"] for g in ask["given"]]), (["Always"], ["bob"]))
        r = self.client.get(f"/api/change-sets/{self.set.pk}/report/")
        self.assertEqual((r.status_code, r["Content-Type"]), (200, "application/pdf"))
        self.assertTrue(r.content.startswith(b"%PDF"))

    def test_it_is_on_the_calendar(self):
        self.window(1, 2)
        self.as_user(self.member("cal", ["task", "changeset"], ["view"]))
        day = timezone.now().date()
        url = f"/api/planning/calendar/?start={day}&end={day + timedelta(days=1)}"
        got = self.client.get(url).json()["change_sets"]
        self.assertEqual([(e["kind"], e["name"]) for e in got], [("change_set", "Office")])
        self.as_user(self.member("tasks", ["task"], ["view"]))
        self.assertEqual(self.client.get(url).json()["change_sets"], [])

    def test_an_undo_chooses_its_own_risk(self):
        """Not the risk of what it undoes: deleting is another matter."""
        self.rule("risk", ["high"])
        self.edit(risk="low")
        self.review()
        self.step("merge", {"token": self.token()})
        undo = self.client.post(f"/api/change-sets/{self.set.pk}/undo/").json()
        self.set = ChangeSet.objects.get(pk=undo["id"])
        self.assertEqual(self.kinds(), {"technical": 1})

    def test_an_undo_follows_the_rules(self):
        self.rule(technical=1)
        self.approved()
        self.step("merge", {"token": self.token()}, user=self.anna)
        undo = self.client.post(f"/api/change-sets/{self.set.pk}/undo/").json()
        self.set = ChangeSet.objects.get(pk=undo["id"])
        self.assertEqual(self.kinds(), {"technical": 1})
        self.step("merge", {"token": self.token()}, 409)


class WaitingTests(_Rules):
    def waits(self, user):
        self.as_user(user)
        got = self.client.get("/api/change-sets/waiting/").json()
        listed = self.client.get("/api/change-sets/?waiting=me").json()["results"]
        self.assertEqual(got["count"], len(listed))
        return got["count"]

    def test_only_for_whom_it_waits(self):
        self.rule(technical=1, business=1)
        self.submitted()
        self.assertEqual([self.waits(u) for u in (self.anna, self.bob, self.sam)], [0, 1, 1])
        self.decide()
        self.assertEqual([self.waits(u) for u in (self.bob, self.sam)], [1, 0])


class RuleApiTests(_Rules):
    URL = "/api/change-sets/rules/"

    def post_rule(self, status=201, **body):
        r = self.client.post(self.URL, body, format="json")
        self.assertEqual(r.status_code, status, r.content)
        return r.json()

    def test_only_who_runs_the_tenant(self):
        """ "All object types" with every action is no way in."""
        for user in (self.anna, self.member("op", ["*"], [*ALL, "approve"])):
            self.as_user(user)
            self.assertEqual(self.client.get(self.URL).status_code, 403)
            self.post_rule(403, when="always", technical=1)

    def test_made_changed_and_deleted(self):
        self.as_user(self.admin)
        site = Site.objects.create(tenant=self.tenant, name="Core")
        foreign = Site.objects.create(tenant=self.other, name="Theirs")
        self.post_rule(400, when="always")
        self.post_rule(400, when="sites", technical=1)
        self.post_rule(400, when="sites", match=[str(foreign.pk)], technical=1)
        self.post_rule(400, when="types", match=["auth.user"], technical=1)
        self.post_rule(400, when="always", technical=9)
        self.post_rule(400, when="always", technical=1, technical_group=999999)
        got = self.post_rule(when="sites", match=[str(site.pk)], business=5)
        self.assertEqual(got["condition"], "Something changes at Core")
        self.assertIn("asks for 5", got["stuck"][0]["text"])
        row = TenantSettings.for_tenant(self.tenant)
        self.assertTrue(row.change_sets_need_approval)
        self.assertEqual(ChangeLogEntry.objects.filter(
            object_type="planning.approvalrule").count(), 1)
        self.assertEqual(self.client.delete(f"{self.URL}{got['id']}/").status_code, 204)
        row.refresh_from_db()
        self.assertFalse(row.change_sets_need_approval)

    def test_another_tenants_rule(self):
        theirs = ApprovalRule.objects.create(tenant=self.other, technical=1)
        self.as_user(self.admin)
        self.assertEqual(self.client.get(self.URL).json(), [])
        self.assertEqual(self.client.delete(f"{self.URL}{theirs.pk}/").status_code, 404)

    def test_the_old_switch(self):
        self.as_user(self.admin)

        def switch(on):
            r = self.client.put("/api/tenant-settings/", {"change_sets_need_approval": on},
                                format="json")
            self.assertEqual(r.status_code, 200, r.content)
            return r.json()["change_sets_need_approval"]

        self.assertTrue(switch(True))
        self.assertEqual([str(r) for r in ApprovalRule.objects.all()],
                         ["Always: 1 person (technical)"])
        self.rule("deletes", business=1)
        # Off takes its own rule away, and no other.
        self.assertTrue(switch(False))
        self.assertEqual(ApprovalRule.objects.get().when, "deletes")

    def test_the_group_for_those_who_decide(self):
        self.as_user(self.admin)
        r = self.client.post(f"{self.URL}group/")
        self.assertEqual(r.status_code, 201, r.content)
        perm = ObjectPermission.objects.get(groups=r.json()["id"])
        self.assertEqual((perm.actions, list(perm.tenants.all())), (VIEWS, [self.tenant]))
        self.assertEqual(self.client.post(f"{self.URL}group/").status_code, 400)
        self.as_user(self.anna)
        self.assertEqual(self.client.post(f"{self.URL}group/").status_code, 403)


class VerbUpgradeTests(_Approval):
    def test_administrators_have_it_and_nobody_else(self):
        from auth_api.builtin_groups import BUSINESS_VERBS, ensure_builtin_groups

        ensure_builtin_groups()
        migration = importlib.import_module("auth_api.migrations.0076_business_approval_verb")
        self.assertEqual(tuple(migration.BUSINESS_VERBS), BUSINESS_VERBS)
        for perm in ObjectPermission.objects.all():
            perm.actions = [a for a in perm.actions if a != "approve_business"]
            perm.save()
        for _ in range(2):
            migration.forwards(django_apps, None)
        have = ObjectPermission.objects.filter(actions__contains="approve_business")
        self.assertEqual([g.name for p in have for g in p.groups.all()], ["Administrator"])


class UpgradeTests(_Approval):
    """The setting on, and sets under way, before there were rules."""

    def test_the_setting_becomes_its_rule_and_approvals_stand(self):
        migrate = importlib.import_module(
            "planning.migrations.0021_approval_rules_from_setting").forwards
        self.approved()
        ChangeSetApproval.objects.all().delete()
        self.assertFalse(ApprovalRule.objects.exists())
        for _ in range(2):
            migrate(django_apps, None)
        rule = ApprovalRule.objects.get()
        self.assertEqual((str(rule), rule.tenant), ("Always: 1 person (technical)", self.tenant))
        row = ChangeSetApproval.objects.get()
        self.assertEqual((row.user, row.user_name, row.token),
                         (self.bob, "bob", self.token()))
        self.assertTrue(self.rows()["approval"]["met"])
        self.step("merge", {"token": self.token()}, user=self.anna)
