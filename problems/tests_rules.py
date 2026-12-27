"""Which rule an object falls under, and the rules over the API."""
from __future__ import annotations

import uuid

from django.contrib.auth.models import Group
from django.db import connection
from django.db.models.deletion import ProtectedError
from django.test.utils import CaptureQueriesContext

from api.models import Circuit, CircuitTermination, CircuitType, Provider
from api.test_utils import status_for
from audit.models import ChangeLogEntry
from core.models import DeploymentSettings, Tag
from oncall.models import OnCallTeam

from .kinds import KINDS
from .models import ProblemRule, ProblemRulePick
from .rules import load, rule_for, rules_for
from .tests_base import RULES, Base, P


class MatchTests(Base):
    def name_for(self, obj):
        rule = rule_for(obj)
        return rule and rule.name

    def test_all_fields_must_match_and_of_one_field_any(self):
        self.rule.sites.set([self.south, self.north])
        self.rule.roles.set([self.server])
        self.rule.limits = ["sites", "roles"]
        self.rule.save()
        self.assertEqual(self.name_for(self.dev), "Servers")
        self.assertEqual(self.name_for(self.device("n", self.north)), "Servers")
        self.assertIsNone(self.name_for(self.device("sw", role=None)))
        self.assertIsNone(self.name_for(self.app("ERP")))

    def test_every_field(self):
        tag = Tag.objects.create(tenant=self.tenant, name="gold", slug="gold")
        self.dev.tags.add(tag)
        plain = self.device("plain", self.north, role=None, device_type=None)
        self.rule.delete()
        for field, value in (("sites", self.south), ("roles", self.server), ("tags", tag),
                             ("device_types", self.model), ("manufacturers", self.maker)):
            with self.subTest(field):
                rule = self.a_rule(field, object_types=["device"], **{field: [value]})
                self.assertEqual((self.name_for(self.dev), self.name_for(plain)), (field, None))
                rule.delete()

    def test_a_field_the_kind_does_not_have_never_matches(self):
        self.a_rule("Apps", object_types=["application"], sites=[self.south])
        self.assertIsNone(self.name_for(self.app("ERP")))

    def test_circuits_and_sites(self):
        maker = Provider.objects.create(tenant=self.tenant, name="Telia", slug="telia")
        kind = CircuitType.objects.create(tenant=self.tenant, name="MPLS", slug="mpls")
        c = Circuit.objects.create(tenant=self.tenant, cid="C-1", provider=maker, type=kind,
                                   status=status_for(self.tenant, "active"))
        for side, site in (("A", self.south), ("Z", self.south)):
            CircuitTermination.objects.create(circuit=c, term_side=side, site=site)
        self.a_rule("South", object_types=["circuit", "site"], sites=[self.south])
        self.assertEqual([self.name_for(o) for o in (c, self.south, self.north)],
                         ["South", "South", None])

    def test_by_hand_beats_matching_and_order_decides(self):
        self.a_rule("Later", object_types=["device"])
        self.assertEqual(self.name_for(self.dev), "Servers")
        by_hand = self.a_rule("Hand", picks=[self.dev])
        self.assertEqual(self.name_for(self.dev), "Hand")
        first = self.a_rule("First hand", picks=[self.dev], position=0)
        self.assertEqual(self.name_for(self.dev), "First hand")
        first.enabled = by_hand.enabled = False
        first.save()
        by_hand.save()
        self.assertEqual(self.name_for(self.dev), "Servers")

    def test_an_exception_takes_it_out_of_that_rule_only(self):
        ProblemRulePick.objects.create(rule=self.rule, object_type="device",
                                       object_id=self.dev.pk, exclude=True)
        self.assertIsNone(self.name_for(self.dev))
        self.a_rule("Next", object_types=["device"])
        self.assertEqual(self.name_for(self.dev), "Next")

    def test_the_last_site_deleted_doesnt_open_the_rule_to_all(self):
        self.rule.roles.set([self.server])
        self.rule.limits = ["roles"]
        self.rule.save()
        other = self.device("other", role=None)
        self.dev.role = None
        self.dev.save()
        self.server.delete()
        self.assertEqual((self.name_for(self.dev), self.name_for(other)), (None, None))
        self.assertEqual(self.get(f"{RULES}{self.rule.pk}/")["problem"], "limit_gone")

    def test_a_local_rule_stays_at_its_site(self):
        self.rule.owning_site = self.north
        self.rule.save()
        ProblemRulePick.objects.create(rule=self.rule, object_type="device", object_id=self.dev.pk)
        self.assertIsNone(self.name_for(self.dev))
        self.assertEqual(self.name_for(self.device("n", self.north)), "Servers")

    def test_many_objects_cost_the_same(self):
        for n in range(4):
            self.a_rule(f"r{n}", object_types=["device"], sites=[self.north], picks=[self.dev])
        some = [self.device(f"d{n}") for n in range(20)]

        def cost(ids):
            with CaptureQueriesContext(connection, ) as q:
                rules_for(self.tenant, KINDS["device"], ids, load(self.tenant))
            return len(q)

        self.assertEqual(cost([self.dev.pk]), cost([d.pk for d in some]))


class ApiTests(Base):
    def form(self, **kw):
        return {"name": "Net", "team_id": str(self.net.pk), "object_types": ["device"], **kw}

    def test_write_and_read(self):
        got = self.post(RULES, **self.form(
            site_ids=[str(self.south.pk)], manufacturer_ids=[str(self.maker.pk)],
            text="Call first", picks=[{"object_type": "device", "object_id": str(self.dev.pk)}]))
        self.assertEqual((got["position"], got["night"], got["visible"], got["problem"]),
                         (1, "everybody", "", ""))
        self.assertEqual(got["hours"]["0"], [["08:00", "16:00"]])
        self.assertEqual(got["sites"], [{"id": str(self.south.pk), "name": "South"}])
        self.assertEqual(got["picks"], [{"object_type": "device", "object_id": str(self.dev.pk),
                                         "name": "srv1", "exclude": False}])
        url = f"{RULES}{got['id']}/"
        got = self.patch(url, site_ids=[], picks=[])
        self.assertEqual((got["sites"], got["picks"], got["manufacturers"][0]["name"]),
                         ([], [], "Dell"))
        self.assertEqual(ProblemRule.objects.get(name="Net").limits, ["manufacturers"])
        said = {k for e in ChangeLogEntry.objects.filter(
            object_type="problems.problemrule", object_id=got["id"]) for k in e.changes or {}}
        self.assertLessEqual({"sites", "manufacturers", "picked by hand"}, said)
        self.assertEqual(self.get(f"{RULES}?team={self.net.pk}")["count"], 2)

    def test_refused(self):
        foreign = self.team("Foreign", tenant=self.other)
        theirs = self.device("x", tenant=self.other)
        for bad in ({"team_id": str(foreign.pk)}, {"team_id": None}, {"object_types": []},
                    {"object_types": ["prefix"]}, {"name": "servers"}, {"hours": {"9": []}},
                    {"text": "x" * 1001}, {"night": "x"}, {"visible": "x"},
                    {"site_ids": [str(uuid.uuid4())]}, {"visible_group_ids": [999999]},
                    {"picks": [{"object_type": "device", "object_id": str(theirs.pk)}]},
                    {"picks": [{"object_type": "tenant", "object_id": str(self.dev.pk)}]},
                    {"picks": "x"}):
            with self.subTest(bad):
                self.post(RULES, 400, **self.form(**bad))
        self.post(RULES, **self.form(object_types=[], picks=[
            {"object_type": "device", "object_id": str(self.dev.pk)}]))

    def test_rights(self):
        self.login(self.uma)
        self.get(RULES, 403)
        self.post(RULES, 403, **self.form())
        self.get(f"{P}uncovered/", 403)
        reader = self.user("reader", types=["problemrule"])
        self.login(reader)
        self.assertEqual(self.get(RULES)["count"], 1)
        self.patch(f"{RULES}{self.rule.pk}/", 403, name="x")
        self.post(f"{RULES}order/", 403, ids=[str(self.rule.pk)])
        self.login(self.admin, self.other)
        self.get(f"{RULES}{self.rule.pk}/", 404)

    def test_a_pick_the_reader_may_not_see_is_not_shown_and_stays(self):
        north = self.device("secret", self.north)
        ProblemRulePick.objects.create(rule=self.rule, object_type="device", object_id=north.pk)
        self.login(self.person(
            "south", (["problemrule", "oncallteam"], ["view", "change"], []),
            (["device"], ["view"], [self.south])))
        url = f"{RULES}{self.rule.pk}/"
        self.assertEqual(self.get(url)["picks"], [])
        self.patch(url, picks=[{"object_type": "device", "object_id": str(self.dev.pk)}])
        self.assertEqual({p.object_id for p in self.rule.picks.all()}, {north.pk, self.dev.pk})
        self.patch(url, 400, picks=[{"object_type": "device", "object_id": str(north.pk)}])

    def test_order(self):
        b, c = self.a_rule("B"), self.a_rule("C")
        self.post(f"{RULES}order/", 200, ids=[str(c.pk), str(self.rule.pk)])
        self.assertEqual([r["name"] for r in self.get(RULES)["results"]], ["C", "B", "Servers"])
        for bad in ([], [str(b.pk)] * 2, "x", ["x"]):
            self.post(f"{RULES}order/", 400, ids=bad)
        self.post(f"{RULES}order/", 403, ids=[str(uuid.uuid4())])

    def test_a_rule_that_reaches_nobody_says_so(self):
        url = f"{RULES}{self.rule.pk}/"
        for c in (self.anna, self.bo, self.boss):
            c.email = ""
            c.save()
        self.assertEqual(self.get(url)["problem"], "team_empty")
        dep = DeploymentSettings.load()
        dep.email_enabled = False
        dep.save()
        self.assertEqual(self.get(url)["problem"], "mail_off")

    def test_a_responsible_team_cant_be_deleted(self):
        with self.assertRaises(ProtectedError):
            self.net.delete()
        r = self.client.delete(f"/api/oncall/teams/{self.net.pk}/")
        self.assertIn(r.status_code, (400, 409), r.content)
        self.assertTrue(OnCallTeam.objects.filter(pk=self.net.pk).exists())

    def test_preview(self):
        self.device("n", self.north)
        self.app("ERP")
        got = self.post(f"{RULES}preview/", 200, object_types=["device", "application"])
        self.assertEqual((got["count"], got["by_type"], got["taken_by_earlier"]),
                         (3, {"device": 2, "application": 1}, 2))
        self.assertEqual([o["name"] for o in got["first"]], ["n", "srv1", "ERP"])
        got = self.post(f"{RULES}preview/", 200, id=str(self.rule.pk), object_types=["device"],
                        site_ids=[str(self.south.pk)])
        self.assertEqual((got["count"], got["taken_by_earlier"]), (1, 0))
        got = self.post(f"{RULES}preview/", 200, picks=[
            {"object_type": "device", "object_id": str(self.dev.pk)}])
        self.assertEqual((got["count"], got["taken_by_earlier"]), (1, 0))
        self.assertEqual(self.post(f"{RULES}preview/", 200)["count"], 0)
        # Only what the caller may view is counted.
        self.login(self.person("s", (["problemrule"], ["view"], []),
                               (["device"], ["view"], [self.north])))
        got = self.post(f"{RULES}preview/", 200, object_types=["device"])
        self.assertEqual([o["name"] for o in got["first"]], ["n"])
        self.assertEqual(ProblemRule.objects.count(), 1)

    def test_uncovered(self):
        self.app("ERP")
        self.app("CRM")
        got = self.get(f"{P}uncovered/?page_size=3")
        self.assertEqual([r["name"] for r in got["results"]], ["CRM", "ERP", "North"])
        self.assertEqual((got["count"], got["counts"]["device"], got["counts"]["site"]), (4, 0, 2))
        self.assertEqual([r["name"] for r in self.get(
            f"{P}uncovered/?page_size=3&page=2")["results"]], ["South"])
        got = self.get(f"{P}uncovered/?object_type=site")
        self.assertEqual((got["count"], got["results"][0]["object_type"]), (2, "site"))
        self.get(f"{P}uncovered/?object_type=x", 400)

    def test_settings(self):
        url = f"{P}settings/"
        self.assertEqual(self.get(url), {
            "visible": "all", "visible_groups": [], "keep_closed_months": None})
        g = Group.objects.create(name="Desk")
        got = self.patch(url, visible="some", visible_group_ids=[g.pk], keep_closed_months=12)
        self.assertEqual((got["visible"], got["visible_groups"], got["keep_closed_months"]),
                         ("some", [{"id": g.pk, "name": "Desk"}], 12))
        self.patch(url, 400, keep_closed_months=0)
        self.login(self.uma)
        self.get(url, 403)
        self.patch(url, 403, visible="all")

    def test_list_queries_dont_grow(self):
        def cost():
            with CaptureQueriesContext(connection) as q:
                self.get(RULES)
            return len(q)

        self.a_rule("one", object_types=["device"], sites=[self.south], picks=[self.dev])
        cost()
        few = cost()
        for n in range(8):
            self.a_rule(f"r{n}", object_types=["device"], sites=[self.south], picks=[self.dev],
                        team=self.team(f"t{n}", members=[self.bo]))
        self.assertEqual(cost(), few)
