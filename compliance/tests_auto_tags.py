"""Tags that rules set (#616)."""
from __future__ import annotations

from datetime import timedelta
from unittest import mock

from django.contrib.auth.models import User
from django.db import connection

from api.models import Cluster, ClusterType, Device, VirtualMachine
from audit.models import ChangeLogEntry
from auth_api.models import ObjectPermission, UserProfile
from core.models import DeploymentSettings, Tag, TaggedItem
from core.tags import TAGS, tags_of
from discovery.models import HostOsFact, HostPackage
from monitoring.models import SharedCredential

from . import auto_tags
from .models import (
    AutomaticTag,
    ComplianceRule,
    ComplianceTriage,
    TagCheckDue,
    TagRule,
    TagRuleException,
)
from .tests_installed import Base as InstalledBase


class Base(InstalledBase):
    URL = "/api/tag-rules/"

    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()
        cls.red, cls.blue, cls.mine = (
            Tag.objects.create(tenant=cls.tenant, name=n, slug=n.lower())
            for n in ("Red", "Blue", "Mine"))
        cls.su.first_name = "Root"
        cls.su.save()
        UserProfile.objects.get_or_create(user=cls.su)[0].tenants.add(cls.tenant)

    def setUp(self):
        # Jobs run when a test says so.
        patcher = mock.patch("django_rq.get_queue")
        self.queue = patcher.start().return_value
        self.addCleanup(patcher.stop)

    def body(self, node=None, *, steps=None, **kw):
        return {"name": "No TeamViewer", "object_types": ["device"],
                "condition": node or self.has(names=["TeamViewer*"]),
                "steps": steps or [{"tag_ids": [self.red.pk]}], **kw}

    def make(self, node=None, **kw):
        """A rule through the API, and its first run."""
        self.login(self.su)
        r = self.client.post(self.URL, self.body(node, **kw), format="json")
        self.assertEqual(r.status_code, 201, r.content)
        rule = TagRule.objects.get(pk=r.json()["id"])
        auto_tags.run_rule("tagrule", str(rule.pk))
        return rule

    def tagged(self):
        """``{host: [tags, those a rule set with a *]}``."""
        out = {}
        for d in Device.objects.filter(tenant=self.tenant).prefetch_related(TAGS):
            names = sorted(t.name + "*" * bool(t.automatic) for t in tags_of(d))
            if names:
                out[d.name] = names
        return out

    def forget(self, host, name):
        HostPackage.objects.filter(device=host, name=name).update(removed_at=self.now)


class RuleTests(Base):
    def test_added_and_taken_away(self):
        rule = self.make()
        self.assertEqual(self.tagged(), {"pc": ["Red*"]})
        self.assertEqual(auto_tags.run(self.tenant.pk), 0)   # nothing new, nothing logged
        self.read(self.srv, ("TeamViewer", "9"))
        self.forget(self.pc, "TeamViewer")
        self.assertEqual(auto_tags.run(self.tenant.pk), 2)
        self.assertEqual(self.tagged(), {"srv": ["Red*"]})
        entries = ChangeLogEntry.objects.filter(object_id=str(self.pc.pk))
        self.assertCountEqual([e.changes for e in entries if "automatic_tags" in e.changes], [
            {"tags": {"old": ["Red"], "new": None},
             "automatic_tags": "Red removed by rule No TeamViewer"},
            {"tags": {"old": None, "new": ["Red"]},
             "automatic_tags": "Red added by rule No TeamViewer"}])
        rule.refresh_from_db()
        self.assertEqual((rule.error, bool(rule.checked_at)), ("", True))

    def test_a_host_nobody_reads_any_more_keeps_it(self):
        self.make()
        HostOsFact.objects.update(collected_at=self.now - timedelta(days=90))
        auto_tags.run(self.tenant.pk)
        self.assertEqual(self.tagged(), {"pc": ["Red*"]})

    def test_a_read_that_could_not_see_everything_takes_nothing_away(self):
        self.make()
        self.forget(self.pc, "TeamViewer")
        HostOsFact.objects.filter(device=self.pc).update(
            windows_parts={"programs": {"state": "refused"}})
        auto_tags.run(self.tenant.pk)
        self.assertEqual(self.tagged(), {"pc": ["Red*"]})

    def test_a_tag_set_by_hand_is_left_alone(self):
        self.pc.tags.add(self.red)
        self.never.tags.add(self.red)
        self.srv.tags.add(self.red)
        rule = self.make()
        self.assertEqual(self.tagged(), {"pc": ["Red"], "never": ["Red"], "srv": ["Red"]})
        TagRule.objects.filter(pk=rule.pk).update(take_over=True)
        auto_tags.run(self.tenant.pk)
        # srv was read and has none; never may have it.
        self.assertEqual(self.tagged(), {"pc": ["Red"], "never": ["Red"]})

    def test_kept(self):
        rule = self.make(keep=True)
        self.forget(self.pc, "TeamViewer")
        auto_tags.run(self.tenant.pk)
        self.assertEqual(self.tagged(), {"pc": ["Red*"]})
        rule.delete()
        self.assertEqual(self.tagged(), {"pc": ["Red"]})   # now a tag like any other

    def test_steps_by_version(self):
        self.read(self.srv, parts={})
        self.read(self.never, ("IGSS", "13.2"))
        self.read(self.old, ("IGSS", "16"))
        rule = self.make(self.has(names=["IGSS"]), steps=[
            {"version": {"cmp": "lte", "value": "11"}, "tag_ids": [self.red.pk]},
            {"version": {"cmp": "between", "value": "12", "to": "14"},
             "tag_ids": [self.blue.pk]}])
        # srv has "R2": it can't be compared.
        self.assertEqual(self.tagged(), {"pc": ["Red*"], "never": ["Blue*"]})
        HostPackage.objects.filter(device=self.pc, name="IGSS").update(version="12.1")
        auto_tags.run(self.tenant.pk)
        self.assertEqual(self.tagged(), {"pc": ["Blue*"], "never": ["Blue*"]})
        entries = ChangeLogEntry.objects.filter(object_id=str(self.pc.pk))
        self.assertIn({"old": ["Red"], "new": ["Blue"]},
                      [e.changes.get("tags") for e in entries])
        self.assertEqual(rule.steps.count(), 2)

    def test_two_rules_and_one_tag(self):
        first = self.make()
        self.make(self.has(names=["IGSS"], version={"cmp": "lte", "value": "11"}), name="b")
        tag = tags_of(self.pc)[0]
        self.assertEqual([r["name"] for r in tag.automatic["rules"]], ["No TeamViewer", "b"])
        first.delete()
        self.assertEqual(self.tagged(), {"pc": ["Red*"]})
        TagRule.objects.get(name="b").delete()
        self.assertEqual(self.tagged(), {})
        self.assertFalse(AutomaticTag.objects.exists())

    def test_vms(self):
        cluster = Cluster.objects.create(
            tenant=self.tenant, name="c",
            type=ClusterType.objects.create(tenant=self.tenant, name="t", slug="t"))
        vm = VirtualMachine.objects.create(tenant=self.tenant, name="vm", cluster=cluster)
        self.read(vm, ("TeamViewer", "1"))
        self.make(object_types=["device", "virtualmachine"])
        self.assertEqual([t.name for t in vm.tags.all()], ["Red"])

    def test_a_rule_that_goes_off_or_names_another_tag(self):
        rule = self.make()
        r = self.client.patch(f"{self.URL}{rule.pk}/", {
            "steps": [{"tag_ids": [self.blue.pk]}]}, format="json")
        self.assertEqual(r.status_code, 200, r.content)
        self.assertEqual(self.tagged(), {})
        auto_tags.run_rule("tagrule", str(rule.pk))
        self.assertEqual(self.tagged(), {"pc": ["Blue*"]})
        entries = ChangeLogEntry.objects.filter(object_id=str(rule.pk))
        self.assertIn({"old": ["Red"], "new": ["Blue"]},
                      [e.changes.get("sets") for e in entries])
        self.client.patch(f"{self.URL}{rule.pk}/", {"enabled": False}, format="json")
        self.assertEqual(self.tagged(), {})


class ByHandTests(Base):
    """A tag a rule set stays, whichever way somebody takes it off."""

    def test_every_write(self):
        from audit.bulk import apply_and_log_bulk_tags

        self.make()
        self.pc.tags.add(self.mine)
        self.pc.tags.set([self.blue])
        self.assertEqual(self.tagged(), {"pc": ["Blue", "Red*"]})
        self.pc.tags.remove("Red", "Blue")
        self.pc.tags.remove(self.red)
        self.assertEqual(self.tagged(), {"pc": ["Red*"]})
        self.pc.tags.add(self.mine)
        self.pc.tags.clear()
        self.assertEqual(self.tagged(), {"pc": ["Red*"]})
        self.pc.tags.set([self.mine], clear=True)
        apply_and_log_bulk_tags(Device.objects.filter(pk=self.pc.pk), [], [self.red.pk],
                                tenant=self.tenant)
        self.assertEqual(self.tagged(), {"pc": ["Mine", "Red*"]})

    def test_the_api_says_so(self):
        self.make()
        r = self.client.patch(f"/api/devices/{self.pc.pk}/", {"tag_ids": []}, format="json")
        self.assertEqual(r.status_code, 200, r.content)
        for tags in (r.json()["tags"],
                     self.client.get("/api/devices/").json()["results"][2]["tags"]):
            self.assertEqual([(t["name"], t["automatic"]["rules"][0]["name"]) for t in tags],
                             [("Red", "No TeamViewer")])
        self.srv.tags.add(self.mine)
        r = self.client.get(f"/api/devices/{self.srv.pk}/").json()
        self.assertEqual([(t["name"], t["automatic"]) for t in r["tags"]], [("Mine", None)])

    def test_an_exception(self):
        rule = self.make()
        where = {"object_type": "device", "object_id": str(self.pc.pk)}
        self.assertEqual(self.client.post(
            f"{self.URL}{rule.pk}/exceptions/", where, format="json").status_code, 204)
        self.assertEqual(self.tagged(), {})
        auto_tags.run(self.tenant.pk)
        self.assertEqual(self.tagged(), {})
        r = self.client.get(f"{self.URL}{rule.pk}/hosts/", {"state": "exception"}).json()
        self.assertEqual([o["object_repr"] for o in r["results"]], ["pc"])
        self.assertEqual(r["counts"], {"tagged": 0, "not_checked": 2, "exception": 1})
        self.client.delete(f"{self.URL}{rule.pk}/exceptions/", where, format="json")
        self.assertEqual(self.tagged(), {"pc": ["Red*"]})


class ReachTests(Base):
    def person(self, *types, sites=(), actions=("view", "change"), name="p"):
        user = User.objects.create_user(name)
        UserProfile.objects.create(user=user, role="custom").tenants.add(self.tenant)
        perm = ObjectPermission.objects.create(
            name=name, object_types=list(types), actions=list(actions))
        perm.users.add(user)
        perm.tenants.add(self.tenant)
        perm.sites.set(sites)
        return user

    def test_no_further_than_whoever_saved_it(self):
        Device.objects.filter(pk=self.srv.pk).update(site=self.far)
        self.read(self.srv, ("TeamViewer", "2"))
        user = self.person("tag", name="t")
        ObjectPermission.objects.create(
            name="d", object_types=["device", "installedsoftware"], actions=["view", "change"])
        grant = ObjectPermission.objects.get(name="d")
        grant.users.add(user)
        grant.tenants.add(self.tenant)
        grant.sites.set([self.far])
        self.login(user)
        r = self.client.post(f"{self.URL}preview/", self.body(), format="json")
        self.assertEqual((r.status_code, r.json().get("tag")), (200, 1), r.content)
        r = self.client.post(self.URL, self.body(), format="json")
        self.assertEqual(r.status_code, 201, r.content)
        auto_tags.run(self.tenant.pk)
        self.assertEqual(self.tagged(), {"srv": ["Red*"]})
        # The host moves away: the rule has no say there, so its tag goes.
        Device.objects.filter(pk=self.srv.pk).update(site=self.hq)
        Device.objects.filter(pk=self.never.pk).update(site=self.far)
        auto_tags.run(self.tenant.pk)
        self.assertEqual(self.tagged(), {})
        # Rights taken away: it stands still and says so.
        Device.objects.filter(pk=self.srv.pk).update(site=self.far)
        auto_tags.run(self.tenant.pk)
        ObjectPermission.objects.filter(name="t").delete()
        auto_tags.run(self.tenant.pk)
        self.assertEqual(self.tagged(), {"srv": ["Red*"]})
        self.assertIn("Save it again", TagRule.objects.get().error)

    def test_a_wider_rule_is_not_theirs_to_change(self):
        rule = self.make()
        user = self.person("tag", "device", "installedsoftware", sites=[self.far])
        self.login(user)
        for call in (lambda u: self.client.patch(u, {"enabled": False}, format="json"),
                     self.client.delete):
            self.assertEqual(call(f"{self.URL}{rule.pk}/").status_code, 403)
        r = self.client.post(f"{self.URL}{rule.pk}/exceptions/", {
            "object_type": "device", "object_id": str(self.pc.pk)}, format="json")
        self.assertEqual(r.status_code, 400)

    def test_a_rule_with_another_sites_tag_is_not_shown(self):
        rule = self.make()
        own = Tag.objects.create(
            tenant=self.tenant, name="HQ only", slug="hq-only", owning_site=self.hq)
        self.login(self.person("tag", "device", "installedsoftware", sites=[self.far]))
        url = f"{self.URL}{rule.pk}/"
        self.assertEqual(self.client.get(url).status_code, 200)
        rule.steps.get().tags.add(own)
        self.assertEqual(self.client.get(url).status_code, 200)  # tags have no site yet
        dep = DeploymentSettings.load()
        dep.enhanced_site_separation = True
        dep.save()
        self.assertEqual(self.client.get(url).status_code, 404)
        self.assertEqual(self.client.delete(url).status_code, 404)
        self.assertNotIn("HQ only", self.client.get(self.URL).content.decode())
        self.login(self.person("tag", "device", sites=[self.hq], name="hq"))
        self.assertEqual(self.client.get(url).status_code, 200)

    def test_who_may(self):
        rule = self.make()
        for types, actions, wanted in (
                (["device"], ["view", "change"], (403, 403)),
                (["tag", "device"], ["view"], (200, 403)),
                (["tag"], ["view", "change"], (200, 400))):
            user = self.person(*types, actions=actions, name="-".join(types + actions))
            self.login(user)
            self.assertEqual((
                self.client.get(self.URL).status_code,
                self.client.post(self.URL, self.body(name="x"), format="json").status_code),
                wanted, types)
        # Hosts one may not view are not counted either.
        self.login(user)
        r = self.client.get(f"{self.URL}{rule.pk}/")
        self.assertEqual(r.json()["hosts"], 0)
        self.assertEqual(self.client.get(f"{self.URL}{rule.pk}/hosts/").json()["counts"],
                         {"tagged": 0, "not_checked": 0, "exception": 0})

    def test_other_tenants(self):
        rule = self.make()
        user = User.objects.create_superuser("two", password="x")
        UserProfile.objects.get_or_create(user=user)[0].tenants.add(self.other)
        self.client.force_login(user)
        s = self.client.session
        s["current_tenant_id"] = str(self.other.pk)
        s.save()
        self.assertEqual(self.client.get(self.URL).json()["count"], 0)
        self.assertEqual(self.client.get(f"{self.URL}{rule.pk}/").status_code, 404)
        self.assertEqual(self.client.post(
            self.URL, self.body(), format="json").status_code, 400)


class SavingTests(Base):
    def refused(self, field, **kw):
        self.login(self.su)
        for path in ("", "preview/"):
            r = self.client.post(f"{self.URL}{path}", self.body(**kw), format="json")
            self.assertEqual((r.status_code, list(r.json())), (400, [field]), r.content)
        return str(r.json()[field])

    def test_the_preview(self):
        self.srv.tags.add(self.red)
        self.login(self.su)
        r = self.client.post(f"{self.URL}preview/", self.body(take_over=True),
                             format="json").json()
        self.assertEqual((r["tag"], r["untag"], r["not_checked"], r["error"]), (1, 1, 2, None))
        self.assertEqual([(h["name"], h["change"], h["tags"]) for h in r["hosts"]], [
            ("srv", "untag", [str(self.red.pk)]), ("pc", "tag", [str(self.red.pk)])])
        self.assertIn("TeamViewer 15.62.4", r["hosts"][1]["found"])
        self.assertEqual(TagRule.objects.count() + AutomaticTag.objects.count(), 0)

    def test_a_tag_that_gives_access(self):
        SharedCredential.objects.create(
            tenant=self.tenant, name="W", kind="ssh_password").tags.add(self.red)
        self.assertIn("Red can't be set by a rule: a shared login uses it",
                      self.refused("steps"))

    def test_a_door_that_opened_later(self):
        """Past every check: the run looks again, and takes the tag back."""
        self.make()
        SharedCredential.tags.through.objects.create(
            sharedcredential=SharedCredential.objects.create(
                tenant=self.tenant, name="W", kind="ssh_password"), tag=self.red)
        auto_tags.run(self.tenant.pk)
        self.assertEqual(self.tagged(), {})
        self.assertIn("a shared login", TagRule.objects.get().error)

    def test_rules_do_not_wait_for_each_other(self):
        asks = {"kind": "cmp", "field": "tags", "cmp": "in", "values": [str(self.red.pk)]}
        self.assertIn("Red", self.refused("steps", node=asks))          # of itself
        self.make(name="first")
        self.assertIn("Red", self.refused(
            "steps", node=asks, steps=[{"tag_ids": [self.blue.pk]}]))   # of another
        ComplianceRule.objects.create(
            tenant=self.tenant, name="c", check_type="expression", object_type="device",
            condition={**asks, "values": [str(self.blue.pk)]})
        self.make(name="second", steps=[{"tag_ids": [self.blue.pk]}])   # sets no tags: fine

    def test_steps(self):
        igss = self.has(names=["IGSS"])
        old = {"version": {"cmp": "lt", "value": "11"}, "tag_ids": [self.red.pk]}
        self.refused("steps", node=igss, steps=[old, {"tag_ids": [self.blue.pk]}])
        self.refused("steps", node=self.has(negated=True, names=["IGSS"]), steps=[old])
        self.refused("steps", node=self.has(names=["IGSS"], version={"cmp": "is", "value": "1"}),
                     steps=[old])
        self.refused("steps", steps=[{"tag_ids": []}])
        self.refused("steps", node=igss, steps=[{**old, "version": {"cmp": "lt", "value": "x"}}])
        self.refused("condition", node=self.has())
        self.refused("object_types", object_types=["site"])
        foreign = Tag.objects.create(tenant=self.other, name="F", slug="f")
        self.refused("steps", steps=[{"tag_ids": [foreign.pk]}])


class FailTagTests(Base):
    COMPLIANCE = "/api/compliance-rules/"

    def fail_rule(self, **kw):
        self.login(self.su)
        r = self.client.post(self.COMPLIANCE, {
            "name": "No TeamViewer", "object_types": ["device"], "check_type": "expression",
            "condition": self.has(negated=True, names=["TeamViewer*"]),
            "fail_tag_ids": [self.red.pk], **kw}, format="json")
        return r

    def test_while_it_fails(self):
        r = self.fail_rule()
        self.assertEqual(r.status_code, 201, r.content)
        rule = ComplianceRule.objects.get()
        auto_tags.run_rule("compliancerule", str(rule.pk))
        self.assertEqual(self.tagged(), {"pc": ["Red*"]})
        note = tags_of(self.pc)[0].automatic
        self.assertEqual((note["rules"][0]["kind"], note["rules"][0]["name"]),
                         ("compliance_rule", "No TeamViewer"))
        self.forget(self.pc, "TeamViewer")
        auto_tags.run(self.tenant.pk)
        self.assertEqual(self.tagged(), {})

    def test_while_it_passes(self):
        """Checked and passed: not one nobody read, nor one the rule isn't about."""
        r = self.fail_rule(pass_tag_ids=[self.blue.pk], scope={
            "kind": "cmp", "field": "name", "cmp": "!=", "value": "old"})
        self.assertEqual(r.status_code, 201, r.content)
        self.read(self.old, ("Chrome", "1"))
        self.never.tags.add(self.mine)
        auto_tags.run(self.tenant.pk)
        self.assertEqual(self.tagged(), {"pc": ["Red*"], "srv": ["Blue*"], "never": ["Mine"]})
        # Acknowledged or not, it fails: the tag stays.
        ComplianceTriage.objects.create(
            tenant=self.tenant, rule=ComplianceRule.objects.get(), object_type="device",
            object_id=self.pc.pk, acknowledged_at=self.now)
        auto_tags.run(self.tenant.pk)
        self.assertEqual(self.tagged()["pc"], ["Red*"])
        # Too long ago to know: "passes" would be a claim, "fails" waits for a check.
        HostOsFact.objects.update(collected_at=self.now - timedelta(days=90))
        auto_tags.run(self.tenant.pk)
        self.assertEqual(self.tagged(), {"pc": ["Red*"], "never": ["Mine"]})
        HostOsFact.objects.update(collected_at=self.now)
        self.forget(self.pc, "TeamViewer")
        auto_tags.run(self.tenant.pk)
        self.assertEqual(self.tagged()["pc"], ["Blue*"])
        listed = self.client.get(self.COMPLIANCE).json()["results"][0]
        self.assertEqual([t["name"] for t in listed["pass_tags"]], ["Blue"])
        self.assertEqual((listed["fail_tagged"], listed["pass_tagged"]), (0, 2))

    def test_tags_for_passing_that_are_refused(self):
        for body, field in (
                ({"pass_tag_ids": [self.red.pk]}, "pass_tag_ids"),
                ({"pass_tag_ids": [self.blue.pk], "check_type": "eol_status",
                  "eol_fail_on": "eol", "condition": None}, "pass_tag_ids")):
            r = self.fail_rule(**body)
            self.assertEqual((r.status_code, list(r.json())), (400, [field]), r.content)
        SharedCredential.objects.create(
            tenant=self.tenant, name="W", kind="ssh_password").tags.add(self.blue)
        r = self.fail_rule(fail_tag_ids=[], pass_tag_ids=[self.blue.pk])
        self.assertIn("a shared login", str(r.json()["pass_tag_ids"]))

    def test_other_checks_too(self):
        r = self.fail_rule(check_type="required", field="serial_number", condition=None)
        self.assertEqual(r.status_code, 201, r.content)
        Device.objects.filter(pk=self.pc.pk).update(serial_number="1")
        auto_tags.run(self.tenant.pk)
        self.assertEqual(sorted(self.tagged()), ["never", "old", "srv"])

    def test_off_and_gone(self):
        self.fail_rule()
        rule = ComplianceRule.objects.get()
        auto_tags.run(self.tenant.pk)
        self.client.patch(f"{self.COMPLIANCE}{rule.pk}/", {"enabled": False}, format="json")
        self.assertEqual(self.tagged(), {})
        self.client.patch(f"{self.COMPLIANCE}{rule.pk}/", {"enabled": True}, format="json")
        auto_tags.run(self.tenant.pk)
        self.client.delete(f"{self.COMPLIANCE}{rule.pk}/")
        self.assertEqual(self.tagged(), {})

    def test_what_is_refused(self):
        r = self.fail_rule(object_types=["site"], check_type="required", field="description",
                           condition=None)
        self.assertEqual((r.status_code, list(r.json())), (400, ["fail_tag_ids"]), r.content)
        SharedCredential.objects.create(
            tenant=self.tenant, name="W", kind="ssh_password").tags.add(self.red)
        self.assertIn("a shared login", str(self.fail_rule().json()["fail_tag_ids"]))

    def test_who_may_change_what_gets_tagged(self):
        """Who edits the conditions decides who gets the tag."""
        self.fail_rule()
        rule = ComplianceRule.objects.get()
        user = User.objects.create_user("c")
        UserProfile.objects.create(user=user, role="custom")
        perm = ObjectPermission.objects.create(
            name="c", actions=["view", "change"],
            object_types=["compliancerule", "device", "installedsoftware"])
        perm.users.add(user)
        perm.tenants.add(self.tenant)
        self.login(user)
        url = f"{self.COMPLIANCE}{rule.pk}/"
        r = self.client.patch(url, {"condition": self.has(names=["x"])}, format="json")
        self.assertEqual((r.status_code, list(r.json())), (400, ["fail_tag_ids"]), r.content)
        r = self.client.patch(url, {"description": "x", "severity": "info"}, format="json")
        self.assertEqual(r.status_code, 200, r.content)
        rule.refresh_from_db()
        self.assertEqual(rule.fail_tags_by, self.su)


class NotAllowedTests(Base):
    """*Also not allowed*: a compliance rule from the same conditions."""

    def test_it_fails_on_the_hosts_that_get_the_tag(self):
        other = {"kind": "cmp", "field": "name", "cmp": "!=", "value": "srv"}
        self.read(self.srv, ("TeamViewer", "3"))
        for node, wanted in (
                (self.has(names=["TeamViewer*"]), {"pc", "srv"}),
                ({"kind": "group", "op": "and", "terms": [other, self.has(names=["TeamViewer*"])]},
                 {"pc"}),
                ({"kind": "group", "op": "and", "terms": [
                    self.has(names=["TeamViewer*"]), self.has(names=["Chrome"])]}, {"pc"}),
                ({"kind": "group", "op": "or", "terms": [
                    self.has(names=["Microsoft Defender"]), self.has(names=["Chrome"])]},
                 {"pc", "srv"})):
            rule = self.make(node, not_allowed_severity="critical")
            made = ComplianceRule.objects.get()
            self.assertEqual(set(self.tagged()), wanted)
            failing, _unknown = self.judge(made)
            self.assertEqual((set(failing), made.severity), (wanted, "critical"))
            made.delete()
            rule.delete()

    def test_only_the_versions_that_get_a_tag(self):
        self.read(self.never, ("IGSS", "16"))
        self.make(self.has(names=["IGSS"]), not_allowed_severity="warning", steps=[
            {"version": {"cmp": "lte", "value": "10"}, "tag_ids": [self.red.pk]},
            {"version": {"cmp": "is", "value": "11"}, "tag_ids": [self.blue.pk]}])
        self.assertEqual(list(self.judge(ComplianceRule.objects.get())[0]), ["pc"])

    def test_it_follows_the_tag_rule_until_it_is_changed(self):
        rule = self.make(not_allowed_severity="info")
        url = f"{self.URL}{rule.pk}/"
        got = self.client.get(url).json()["not_allowed"]
        self.assertEqual((got["name"], got["severity"]), ("No TeamViewer not allowed", "info"))
        self.client.patch(url, {"condition": self.has(names=["Chrome"])}, format="json")
        made = ComplianceRule.objects.get()
        self.assertEqual(made.condition, self.has(names=["Chrome"], negated=True))
        mine = f"/api/compliance-rules/{made.pk}/"
        self.assertEqual(self.client.get(mine).json()["made_from"],
                         {"id": str(rule.pk), "name": rule.name})
        # One of the two sets the tag, never both.
        r = self.client.patch(mine, {"fail_tag_ids": [self.blue.pk]}, format="json")
        self.assertIn("already sets a tag", str(r.json()["fail_tag_ids"]))
        self.client.patch(mine, {"description": "x"}, format="json")
        made.refresh_from_db()
        self.assertEqual(made.tag_rule, rule)
        self.client.patch(mine, {"condition": self.has(names=["x"], negated=True)},
                          format="json")
        made.refresh_from_db()
        self.assertIsNone(made.tag_rule)
        self.assertIsNone(self.client.get(url).json()["not_allowed"])

    def test_it_may_have_a_tag_for_passing(self):
        self.read(self.srv, ("Chrome", "1"))
        rule = self.make(not_allowed_severity="info")
        made = ComplianceRule.objects.get()
        mine = f"/api/compliance-rules/{made.pk}/"
        # As the form sends it.
        now = self.client.get(mine).json()
        r = self.client.patch(mine, {"pass_tag_ids": [self.red.pk]}, format="json")
        self.assertIn("sets Red on the hosts that fail", str(r.json()["pass_tag_ids"]))
        r = self.client.patch(mine, {
            "condition": now["condition"], "scope": now["scope"], "object_types": ["device"],
            "fail_tag_ids": [], "pass_tag_ids": [self.blue.pk]}, format="json")
        self.assertEqual(r.status_code, 200, r.content)
        auto_tags.run(self.tenant.pk)
        tags = self.tagged()
        self.assertEqual((tags["pc"], tags["srv"]), (["Red*"], ["Blue*"]))
        # Saving the tag rule again takes neither the tag nor the link.
        self.client.patch(f"{self.URL}{rule.pk}/", {"condition": self.has(names=["Chrome"])},
                          format="json")
        made.refresh_from_db()
        self.assertEqual((made.tag_rule, list(made.pass_tags.all())), (rule, [self.blue]))

    def test_taken_off_and_gone(self):
        rule = self.make(not_allowed_severity="info")
        url = f"{self.URL}{rule.pk}/"
        self.client.patch(url, {"not_allowed_severity": None}, format="json")
        self.assertFalse(ComplianceRule.objects.exists())
        self.client.patch(url, {"not_allowed_severity": "info"}, format="json")
        self.client.delete(url)
        self.assertIsNone(ComplianceRule.objects.get().tag_rule)   # stays, on its own

    def test_what_is_refused(self):
        self.login(self.su)
        named = {"kind": "cmp", "field": "name", "cmp": "=", "value": "pc"}
        for node in (named, {"kind": "group", "op": "or", "terms": [
                named, self.has(names=["x"])]}):
            r = self.client.post(self.URL, self.body(node, not_allowed_severity="info"),
                                 format="json")
            self.assertEqual((r.status_code, list(r.json())),
                             (400, ["not_allowed_severity"]), r.content)
        user = User.objects.create_user("t")
        UserProfile.objects.create(user=user, role="custom")
        perm = ObjectPermission.objects.create(name="t", actions=["view", "change"], object_types=[
            "tag", "device", "installedsoftware"])
        perm.users.add(user)
        perm.tenants.add(self.tenant)
        self.login(user)
        r = self.client.post(self.URL, self.body(not_allowed_severity="info"), format="json")
        self.assertEqual(r.json(), {"not_allowed_severity": ["You need add on compliance rules."]})


class DueTests(Base):
    """After a read only that host is judged."""

    def test_a_read_host_is_due_once(self):
        self.make()
        self.queue.enqueue.reset_mock()
        TagCheckDue.objects.all().delete()
        from django.core.cache import cache

        cache.delete(auto_tags._waiting(self.tenant.pk))
        connection._tags_due = None   # noted by make(), in this test's own transaction
        with self.captureOnCommitCallbacks(execute=True):
            for host in (self.srv, self.srv, self.never):
                fact, _new = HostOsFact.objects.get_or_create(device=host, defaults={
                    "tenant": self.tenant, "os_id": "windows", "collected_at": self.now})
                fact.save()
        self.assertEqual({d.object_id for d in TagCheckDue.objects.all()},
                         {self.srv.pk, self.never.pk})
        self.assertEqual(self.queue.enqueue.call_count, 1)
        with mock.patch("compliance.auto_tags.run") as run:
            auto_tags.run_due(str(self.tenant.pk))
            auto_tags.run_due(str(self.tenant.pk))
        run.assert_called_once_with(str(self.tenant.pk),
                                    {"device": {self.srv.pk, self.never.pk}})

    def test_only_those_hosts(self):
        self.make()
        for host in (self.srv, self.never):
            self.read(host, ("TeamViewer", "1"))
        auto_tags.run(self.tenant.pk, {"device": {self.srv.pk}})
        self.assertEqual(self.tagged(), {"pc": ["Red*"], "srv": ["Red*"]})

    def test_nothing_is_noted_without_a_rule(self):
        with self.captureOnCommitCallbacks(execute=True):
            self.pc.save()
        self.assertFalse(TagCheckDue.objects.exists())

    def test_the_nightly_run(self):
        from django.core.management import call_command

        self.make()
        self.queue.enqueue.reset_mock()
        call_command("automatic_tags")
        self.queue.enqueue.assert_called_once()
        self.read(self.srv, ("TeamViewer", "1"))
        auto_tags.run_all(str(self.tenant.pk))
        self.assertEqual(sorted(self.tagged()), ["pc", "srv"])

    def test_nobody_but_the_engine_marks_a_tag(self):
        self.make()
        self.pc.tags.add(self.red)
        self.assertEqual(TaggedItem.objects.filter(object_id=self.pc.pk).count(), 1)
        self.assertEqual(TagRuleException.objects.count(), 0)
