"""Conditions on the support of a host's OS (#616)."""
from __future__ import annotations

from datetime import timedelta

from django.db import connection
from django.test.utils import CaptureQueriesContext
from django.utils import timezone

from api.models import Cluster, ClusterType, Device, Platform, VirtualMachine

from . import auto_tags, eol
from .models import EolMapping, EolProduct, EolSettings, TagRule
from .tests_auto_tags import Base as TagBase


class Base(TagBase):
    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()
        EolSettings.objects.update_or_create(pk=1, defaults={
            "enabled": True, "warning_days": 180})
        today = timezone.localdate()
        cls.today = today
        cls.product = EolProduct.objects.create(source="endoflife", name="debian", releases=[
            {"name": "9", "extended_until": (today - timedelta(days=1)).isoformat()},
            {"name": "10", "extended_until": (today + timedelta(days=300)).isoformat()},
            {"name": "12", "extended_until": None}])

        def platform(name, cycle=None, end=None, **kw):
            p = Platform.objects.create(
                tenant=cls.tenant, name=name, slug=name.lower().replace(" ", "-"), **kw)
            if cycle:
                EolMapping.objects.create(
                    tenant=cls.tenant, platform=p, source="endoflife", product="debian",
                    cycle=cycle, eol_date=end, synced_at=cls.now)
            return p

        cls.deb9 = platform("Debian 9", "9", today - timedelta(days=900))
        cls.deb10 = platform("Debian 10", "10", today - timedelta(days=90))
        cls.deb12 = platform("Debian 12", "12", today + timedelta(days=900))
        cls.bare = platform("Homemade")
        # Entered by hand: that counts, not the data of the source.
        cls.entered = platform("Entered", "9", today - timedelta(days=900),
                               end_of_support=today + timedelta(days=30))
        cls.hosts = {}
        for name, p in (("nine", cls.deb9), ("ten", cls.deb10), ("twelve", cls.deb12),
                        ("bare", cls.bare), ("by-hand", cls.entered)):
            cls.hosts[name] = Device.objects.create(
                tenant=cls.tenant, name=name, site=cls.hq, platform=p)
        Device.objects.filter(name__in=["pc", "srv", "never", "old"]).delete()
        cls.no_os = Device.objects.create(tenant=cls.tenant, name="no-os", site=cls.hq)

    @staticmethod
    def support(*values, cmp="in"):
        return {"kind": "cmp", "field": "os_support", "cmp": cmp, "values": list(values)}

    @staticmethod
    def extended(value=True, cmp="="):
        return {"kind": "cmp", "field": "extended_support", "cmp": cmp,
                "value": "true" if value else "false"}

    def preview(self, node, **kw):
        self.login(self.su)
        r = self.client.post(self.URL + "preview/", self.body(node, **{"name": "Try", **kw}),
                             format="json")
        self.assertEqual(r.status_code, 200, r.content)
        got = r.json()
        return {h["name"]: h["found"] for h in got["hosts"]}, got["not_checked"], got["notes"]


class FieldTests(Base):
    def test_each_status(self):
        for values, cmp, want, unknown in (
                (["eol"], "in", ["nine", "ten"], 2),
                (["ending"], "in", ["by-hand"], 2),
                (["supported"], "in", ["twelve"], 2),
                (["eol"], "not_in", ["by-hand", "twelve"], 2),
                (["unknown"], "in", ["bare", "no-os"], 0),
                (["eol", "unknown"], "in", ["bare", "nine", "no-os", "ten"], 0),
                (["eol", "unknown"], "not_in", ["by-hand", "twelve"], 0)):
            hosts, n, _notes = self.preview(self.support(*values, cmp=cmp))
            self.assertEqual((sorted(hosts), n), (want, unknown), (values, cmp))

    def test_why_and_the_notes(self):
        hosts, _n, notes = self.preview(self.support("eol"))
        self.assertEqual(hosts["ten"], "Debian 10, support ended "
                         f"{(self.today - timedelta(days=90)).isoformat()}")
        self.assertEqual(notes, ["1 device has no platform.",
                                 "1 device has a platform without an end of support."])

    def test_extended_support(self):
        for node, want in ((self.extended(), ["ten"]),
                           (self.extended(False), ["by-hand", "nine", "twelve"]),
                           (self.extended(cmp="!="), ["by-hand", "nine", "twelve"])):
            hosts, n, _notes = self.preview(node)
            self.assertEqual((sorted(hosts), n), (want, 2))
        both = {"kind": "group", "op": "and", "terms": [
            self.support("eol"), self.extended(False)]}
        hosts, _n, _notes = self.preview(both)
        self.assertEqual(list(hosts), ["nine"])
        self.assertIn(", extended support ended ", hosts["nine"])
        # A release that left the catalog: nobody knows.
        EolProduct.objects.update(releases=[])
        self.assertEqual(self.preview(self.extended(False))[:2], ({}, 6))

    def test_switched_off_nothing_is_known(self):
        rule = self.make(self.support("eol"))
        EolSettings.objects.update(enabled=False)
        for node in (self.support("eol"), self.support("unknown"), self.extended(False)):
            hosts, n, notes = self.preview(node)
            self.assertEqual((hosts, n), ({}, 6))
            self.assertEqual(notes, [
                "End-of-life data is off, so the support of an OS is not checked."])
        # And the tags stay.
        self.assertEqual(auto_tags.run(self.tenant.pk), 0)
        rows = self.client.get(f"{self.URL}{rule.pk}/hosts/?state=not_checked").json()
        self.assertEqual({r["detail"] for r in rows["results"]}, {"End-of-life data is off"})

    def test_a_compliance_rule(self):
        rule = self.rule(self.support("eol", cmp="not_in"))
        failing, unknown = self.judge(rule)
        self.assertEqual((sorted(failing), unknown), (["nine", "ten"], 2))
        self.assertIn("support ended", failing["nine"])
        # Under "Only objects where".
        rule = self.rule({"kind": "cmp", "field": "name", "cmp": "=", "value": "x"},
                         scope=self.support("eol"))
        failing, unknown = self.judge(rule)
        self.assertEqual((sorted(failing), unknown), (["nine", "ten"], 2))

    def test_virtual_machines(self):
        cluster = Cluster.objects.create(tenant=self.tenant, name="c", type=ClusterType.objects
                                         .create(tenant=self.tenant, name="t", slug="t"))
        VirtualMachine.objects.create(
            tenant=self.tenant, name="vm9", cluster=cluster, platform=self.deb9)
        hosts, _n, _notes = self.preview(
            self.support("eol"), object_types=["device", "virtualmachine"])
        self.assertEqual(sorted(hosts), ["nine", "ten", "vm9"])

    def test_another_tenants_platforms_and_products(self):
        theirs = Platform.objects.create(tenant=self.other, name="Theirs", slug="theirs",
                                         end_of_support=self.today - timedelta(days=1))
        Device.objects.create(tenant=self.other, name="other-host", platform=theirs)
        custom = EolProduct.objects.create(tenant=self.other, source="custom", name="own", releases=[
            {"name": "1", "extended_until": "2999-01-01"}])
        EolMapping.objects.create(tenant=self.tenant, platform=self.bare, source="custom",
                                  product=custom.name, cycle="1", synced_at=self.now)
        self.assertNotIn("other-host", self.preview(self.support("eol"))[0])
        self.assertEqual(sorted(self.preview(self.extended())[0]), ["ten"])

    def test_as_many_queries_for_many_hosts(self):
        def count():
            with CaptureQueriesContext(connection) as seen:
                self.preview({"kind": "group", "op": "and", "terms": [
                    self.support("eol"), self.extended(False)]})
            return len(seen)

        count()
        few = count()
        for i in range(40):
            p = Platform.objects.create(tenant=self.tenant, name=f"P{i}", slug=f"p{i}")
            EolMapping.objects.create(
                tenant=self.tenant, platform=p, source="endoflife", product="debian", cycle="9",
                eol_date=self.today, synced_at=self.now)
            Device.objects.create(tenant=self.tenant, name=f"n{i}", platform=p)
        self.assertEqual(count(), few)

    def test_the_form_gets_both_with_words(self):
        self.login(self.su)
        got = {f["key"]: f for f in self.client.get(
            "/api/compliance/fields/?object_types=device,prefix").json()["fields"]}
        self.assertEqual(got["os_support"]["types"], ["device"])
        self.assertEqual([c["label"] for c in got["os_support"]["choices"]],
                         ["Supported", "Ending soon", "Ended", "Unknown"])
        self.assertIn("doesn't say that you have bought it", got["extended_support"]["help"])
        self.assertEqual(got["name"]["help"], "")

    def test_also_not_allowed(self):
        rule = self.make(self.support("eol"), not_allowed_severity="warning")
        beside = rule.not_allowed
        self.assertEqual(beside.condition, self.support("eol", cmp="not_in"))
        self.assertEqual(sorted(self.judge(beside)[0]), ["nine", "ten"])


class RunTests(Base):
    def test_a_date_passes(self):
        self.make(self.support("eol"))
        self.assertEqual(sorted(self.tagged()), ["nine", "ten"])
        EolMapping.objects.filter(platform=self.deb12).update(eol_date=self.today)
        auto_tags.run_all(str(self.tenant.pk))   # the nightly run
        self.assertEqual(sorted(self.tagged()), ["nine", "ten", "twelve"])

    def test_an_os_without_a_date_is_not_old(self):
        """Unknown keeps a tag elsewhere, as a host that was not read. Here another OS was
        put on the host."""
        self.make(self.support("eol"))
        self.make({"kind": "group", "op": "or", "terms": [
            self.support("eol"), self.has(names=["X"])]}, name="With a program",
            steps=[{"tag_ids": [self.blue.pk]}])
        for name, p in (("nine", self.bare), ("ten", None)):
            Device.objects.filter(name=name).update(platform=p)
        auto_tags.run_all(str(self.tenant.pk))
        # What was not read may still fit the other rule.
        self.assertEqual(self.tagged(), {"nine": ["Blue*"], "ten": ["Blue*"]})

    def test_tags_of_a_compliance_rule_too(self):
        self.login(self.su)
        r = self.client.post("/api/compliance-rules/", {
            "name": "Supported OS", "object_types": ["device"], "check_type": "expression",
            "condition": self.support("eol", cmp="not_in"),
            "fail_tag_ids": [self.red.pk], "pass_tag_ids": [self.blue.pk]}, format="json")
        self.assertEqual(r.status_code, 201, r.content)
        auto_tags.run_rule("compliancerule", r.json()["id"])
        self.assertEqual(self.tagged(), {"nine": ["Red*"], "ten": ["Red*"],
                                         "twelve": ["Blue*"], "by-hand": ["Blue*"]})
        Device.objects.filter(name__in=["nine", "twelve"]).update(platform=self.bare)
        auto_tags.run_all(str(self.tenant.pk))
        self.assertEqual(self.tagged(), {"ten": ["Red*"], "by-hand": ["Blue*"]})

    def test_what_asks_for_a_check(self):
        self.make(self.support("eol"))

        def asked(change):
            auto_tags.TagCheckDue.objects.all().delete()
            self.queue.reset_mock()
            connection.run_on_commit = []   # of the changes before
            with self.captureOnCommitCallbacks(execute=True):
                change()
            return (sorted(auto_tags.TagCheckDue.objects.values_list("object_id", flat=True)),
                    [c.args[0].__name__ for c in self.queue.enqueue.call_args_list
                     if c.args[0] is auto_tags.run_rule])

        def entered():
            self.bare.end_of_support = self.today
            self.bare.save()

        self.assertEqual(asked(entered), ([self.hosts["bare"].pk], []))
        self.assertEqual(asked(EolMapping.objects.get(platform=self.deb9).delete),
                         ([self.hosts["nine"].pk], []))
        self.assertEqual(asked(EolSettings.load().save), ([], ["run_rule"]))
        self.assertEqual(asked(lambda: eol.apply_custom(EolProduct(
            tenant=self.tenant, source="custom", name="x"))), ([], ["run_rule"]))
        # Where no rule asks, a changed platform costs nothing.
        TagRule.objects.all().delete()
        self.assertEqual(asked(entered), ([], []))
        self.assertEqual(asked(EolSettings.load().save), ([], []))


class PlatformNameTests(Base):
    """One system is many platforms, so a rule can ask for the name."""

    @staticmethod
    def named(text, cmp="~"):
        return {"kind": "cmp", "field": "platform_name", "cmp": cmp, "value": text}

    def names(self, condition):
        from core.expressions import compile_q

        from .fields import Registry

        reg = Registry(self.tenant)
        q = compile_q(condition, reg.field_on("device"), "device")
        return set(Device.objects.filter(q, tenant=self.tenant).values_list("name", flat=True))

    def test_finds_every_release(self):
        self.assertEqual(self.names(self.named("debian 1")), {"ten", "twelve"})

    def test_a_host_without_a_platform_does_not_have_the_name(self):
        self.assertEqual(self.names(self.named("debian", "!~")), {"bare", "by-hand", "no-os"})
