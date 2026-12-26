"""What the list under *Governance → Rules* reads (#616)."""
from __future__ import annotations

from django.contrib.auth.models import User
from django.db import connection
from django.test.utils import CaptureQueriesContext

from api.models import Device
from auth_api.models import ObjectPermission, UserProfile
from core.models import Tag

from . import auto_tags
from .models import ComplianceRule, TagRule, TagRuleException, TagRuleStep
from .tests_auto_tags import Base


class RulesListTests(Base):
    COMPLIANCE = "/api/compliance-rules/"
    SUMMARY = "/api/compliance/summary/"

    def person(self, name, slugs, actions):
        user = User.objects.create_user(name)
        UserProfile.objects.create(user=user, role="custom")
        perm = ObjectPermission.objects.create(name=name, actions=actions, object_types=slugs)
        perm.users.add(user)
        perm.tenants.add(self.tenant)
        return user

    def beside(self, **kw):
        """A tag rule with the compliance rule made from it."""
        return self.make(not_allowed_severity="warning", **kw)

    def test_failing_and_passing_are_never_added_up(self):
        """The list and Compliance name the same number for one rule."""
        self.login(self.su)
        self.read(self.never, ("Chrome", "1"))
        r = self.client.post(self.COMPLIANCE, {
            "name": "Defender is there", "object_types": ["device"], "check_type": "expression",
            "condition": self.has(names=["Microsoft Defender"]),
            "fail_tag_ids": [self.red.pk], "pass_tag_ids": [self.blue.pk]}, format="json")
        self.assertEqual(r.status_code, 201, r.content)
        auto_tags.run(self.tenant.pk)
        row = self.client.get(self.COMPLIANCE).json()["results"][0]
        live = self.client.get(self.SUMMARY).json()["rules"][0]
        self.assertEqual((row["fail_tagged"], row["pass_tagged"]), (2, 1))
        self.assertEqual((live["violations"], live["unknown"]), (2, 1))
        # One rule alone says the same.
        one = self.client.get(f"{self.COMPLIANCE}{row['id']}/").json()
        self.assertEqual((one["fail_tagged"], one["pass_tagged"]), (2, 1))

    def test_a_host_with_two_tags_of_a_rule_is_one_host(self):
        rule = self.make(steps=[{"tag_ids": [self.red.pk, self.blue.pk]}])
        self.assertEqual(self.client.get(self.URL).json()["results"][0]["hosts"], 1)
        self.assertEqual(self.client.get(f"{self.URL}{rule.pk}/").json()["hosts"], 1)

    def test_only_hosts_the_reader_may_view_are_counted(self):
        self.read(self.srv, ("TeamViewer", "3"))
        self.make()
        user = self.person("t", ["tag"], ["view"])
        perm = ObjectPermission.objects.create(
            name="pc", actions=["view"], object_types=["device"], constraints={"name": "pc"})
        perm.users.add(user)
        perm.tenants.add(self.tenant)
        self.login(user)
        self.assertEqual(self.client.get(self.URL).json()["results"][0]["hosts"], 1)
        self.assertEqual(list(self.results().values()), [0])

    def fill(self, n):
        for i in range(n):
            rule = TagRule.objects.create(
                tenant=self.tenant, name=f"t{n}-{i}", object_types=["device"], runs_as=self.su,
                condition=self.has(names=["TeamViewer*"]))
            TagRuleStep.objects.create(rule=rule).tags.add(self.red)
            made = ComplianceRule.objects.create(
                tenant=self.tenant, name=f"c{n}-{i}", object_types=["device"],
                object_type="device", check_type="expression", tag_rule=rule,
                condition=self.has(negated=True, names=["TeamViewer*"]))
            made.pass_tags.add(self.blue)

    def test_the_queries_do_not_grow_with_the_rules(self):
        self.login(self.su)
        counted = []
        for n in (2, 20):
            self.fill(n)
            auto_tags.run(self.tenant.pk)
            got = []
            for url in (self.URL, self.COMPLIANCE):
                self.client.get(url)
                with CaptureQueriesContext(connection) as q:
                    self.assertEqual(self.client.get(url).status_code, 200)
                got.append(len(q))
            counted.append(got)
        self.assertEqual(counted[0], counted[1])

    # ── not checked ──

    def results(self):
        r = self.client.get(f"{self.URL}results/")
        self.assertEqual(r.status_code, 200, r.content)
        return r.json()["not_checked"]

    def test_not_checked_is_the_number_of_the_tab(self):
        steps = [{"version": {"cmp": "lte", "value": "10"}, "tag_ids": [self.red.pk]},
                 {"version": {"cmp": "gt", "value": "11"}, "tag_ids": [self.blue.pk]}]
        rules = [self.make(name="a"),
                 self.make(self.has(names=["IGSS"]), name="b", steps=steps),
                 self.make({"kind": "cmp", "field": "name", "cmp": "=", "value": "pc"}, name="c"),
                 self.make(name="d", enabled=False)]
        TagRuleException.objects.create(rule=rules[0], device=self.never)
        got = self.results()
        self.assertEqual(set(got), {str(r.pk) for r in rules[:3]})
        for rule in rules[:3]:
            tab = self.client.get(f"{self.URL}{rule.pk}/hosts/").json()["counts"]
            self.assertEqual(got[str(rule.pk)], tab["not_checked"], rule.name)
        self.assertEqual(got[str(rules[2].pk)], 0)
        self.assertGreater(got[str(rules[1].pk)], got[str(rules[0].pk)])

    def test_a_rule_that_cannot_be_judged_is_left_out(self):
        rule = self.make()
        TagRule.objects.filter(pk=rule.pk).update(condition={
            "kind": "group", "op": "and", "terms": [
                self.has(names=["x"]),
                {"kind": "list", "field": "role", "cmp": "in",
                 "values": ["00000000-0000-0000-0000-000000000000"]}]})
        self.assertEqual(self.results(), {})

    def test_another_tenant_sees_nothing(self):
        self.make()
        there = Tag.objects.create(tenant=self.other, name="There", slug="there")
        rule = TagRule.objects.create(
            tenant=self.other, name="B", object_types=["device"], runs_as=self.su,
            condition=self.has(names=["x"]))
        TagRuleStep.objects.create(rule=rule).tags.add(there)
        Device.objects.create(tenant=self.other, name="b")
        self.assertNotIn(str(rule.pk), self.results())
        self.login(self.person("c", ["compliancerule", "device"], ["view"]))
        self.assertEqual(self.client.get(f"{self.URL}results/").status_code, 403)

    # ── off and gone, one of the two or both ──

    def on(self):
        """``(tag rule, compliance rule)``: on, off, or None for gone."""
        tag, check = TagRule.objects.first(), ComplianceRule.objects.first()
        return tag and tag.enabled, check and check.enabled

    def test_off_together_or_one_of_them(self):
        rule = self.beside()
        url = f"{self.URL}{rule.pk}/"
        self.client.patch(url, {"enabled": False}, format="json")
        self.assertEqual(self.on(), (False, False))
        self.client.patch(url, {"enabled": True}, format="json")
        self.assertEqual(self.on(), (True, True))
        self.client.patch(url, {"enabled": False, "with_not_allowed": False}, format="json")
        self.assertEqual((self.on(), self.tagged()), ((False, True), {}))
        self.assertTrue(self.client.get(url).json()["not_allowed"]["enabled"])
        # Another change doesn't switch the other one.
        self.client.patch(url, {"condition": self.has(names=["Chrome"])}, format="json")
        self.assertEqual(self.on(), (False, True))

    def test_deleted_together(self):
        rule = self.beside()
        r = self.client.delete(f"{self.URL}{rule.pk}/?with_not_allowed=true")
        self.assertEqual((r.status_code, self.on()), (204, (None, None)))

    def test_with_the_right_to_tags_only(self):
        rule = self.beside()
        url = f"{self.URL}{rule.pk}/"
        self.login(self.person(
            "t", ["tag", "device", "installedsoftware"], ["view", "change"]))
        row = self.client.get(self.URL).json()["results"][0]
        self.assertIsNone(row["not_allowed"])
        r = self.client.patch(url, {"condition": self.has(names=["Chrome"])}, format="json")
        self.assertIn("A compliance rule looks for the same", str(r.json()["condition"]))
        # The form sends all of it.
        r = self.client.patch(url, {
            "enabled": False, "condition": row["condition"],
            "object_types": row["object_types"]}, format="json")
        self.assertEqual((r.status_code, self.on()), (200, (False, True)), r.content)
        r = self.client.delete(f"{url}?with_not_allowed=true")
        self.assertEqual((r.status_code, self.on()), (403, (False, True)))
        self.assertIn("compliance rule", r.json()["detail"])
        self.assertEqual(self.client.delete(url).status_code, 204)
        self.assertEqual(self.on(), (None, True))

    def test_with_the_right_to_compliance_only(self):
        rule = self.beside()
        made = ComplianceRule.objects.get()
        self.login(self.person(
            "c", ["compliancerule", "device", "installedsoftware"], ["view", "change", "delete"]))
        self.assertEqual(self.client.get(self.URL).status_code, 403)
        url = f"{self.COMPLIANCE}{made.pk}/"
        r = self.client.patch(url, {"enabled": False}, format="json")
        self.assertEqual((r.status_code, self.on()), (200, (True, False)), r.content)
        self.assertEqual(self.client.delete(f"{self.URL}{rule.pk}/").status_code, 403)
        self.assertEqual(self.client.delete(url).status_code, 204)
        self.assertEqual(self.on(), (True, None))
