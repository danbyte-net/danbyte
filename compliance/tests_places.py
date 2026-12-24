"""What is what (#580): the roles a pack's rules mean, guessed by name, chosen by
the tenant, and brought to the rules already added."""
from __future__ import annotations

from django.contrib.auth.models import User
from django.test import SimpleTestCase

from api.models import DeviceRole, Status
from audit.models import ChangeLogEntry
from auth_api.models import ObjectPermission

from . import packs
from .engine import evaluate
from .models import CompliancePlace, ComplianceRule
from .tests_packs import URL as PACK_URL
from .tests_packs import _Base

URL = "/api/compliance/places/"
ACCESS, UPLINK = "access-switches", "uplink-switches"


class GuessTests(SimpleTestCase):
    def test_names_people_use(self):
        access, uplink = packs.DATA_QUALITY.place(ACCESS), packs.DATA_QUALITY.place(UPLINK)
        for name, slug, place in (
                ("Access", "topo-access", access), ("ACCESS SWITCH", "", access),
                ("Floor", "sw-access", access), ("Adgang", "x", access),
                ("Core", "", uplink), ("Distribution", "topo-distribution", uplink),
                ("Campus Core/Dist", "c", uplink), ("Kerne-switch", "k", uplink)):
            for p in (access, uplink):
                self.assertEqual(p.fits(name, slug), p is place, (name, p.key))
        for name in ("Access point", "Door access control", "Accessory", "Score", "Server"):
            self.assertFalse(access.fits(name, "") or uplink.fits(name, ""), name)

    def test_what_is_used_unasked_needs_the_whole_name(self):
        active = packs.DATA_QUALITY.place("active-status")
        self.assertTrue(active.fits("Active", ""))
        self.assertFalse(active.fits("Not active", "not-active"))


class PlacesTests(_Base):
    def setUp(self):
        super().setUp()
        self.access.slug = "topo-access"
        self.access.save()
        self.core = DeviceRole.objects.create(tenant=self.tenant, name="Core", slug="")
        self.dist = DeviceRole.objects.create(tenant=self.tenant, name="Distribution",
                                              slug="topo-distribution")

    def grant(self, name, *types):
        perm = ObjectPermission.objects.create(name=name, object_types=list(types),
                                               actions=["view"])
        perm.users.add(self.user)
        perm.tenants.add(self.tenant)

    def places(self):
        r = self.client.get(URL)
        self.assertEqual(r.status_code, 200, r.content)
        return {p["key"]: p for p in r.json()["places"]}

    def put(self, status=200, dry_run=False, **places):
        r = self.client.put(URL, {"dry_run": dry_run, "places": {
            k.replace("_", "-"): v if isinstance(v, dict) else {"ids": [str(x.pk) for x in v]}
            for k, v in places.items()}}, format="json")
        self.assertEqual(r.status_code, status, r.content)
        return r.json()

    def row(self, key="switch-uplinks"):
        return next(x for x in self.client.get(PACK_URL).json()["rules"] if x["key"] == key)

    def test_a_guess_is_filled_in_and_never_used(self):
        self.grant("roles", "devicerole")
        self.device("sw1")
        got = self.places()
        self.assertEqual((got[ACCESS]["state"], got[ACCESS]["ids"]),
                         ("guess", [str(self.access.pk)]))
        self.assertEqual(got[ACCESS]["count"], {"n": 1, "of": "device"})
        self.assertEqual(set(got[UPLINK]["ids"]), {str(self.core.pk), str(self.dist.pk)})
        self.assertEqual(got["active-status"]["state"], "guess")
        row = self.row()
        self.assertEqual(row["needs"], [ACCESS, UPLINK])
        self.assertIsNotNone(row["error"])
        self.assertEqual(self.row("device-site")["needs"], [])
        self.assertEqual(len(self.add(["switch-uplinks"])["skipped"]), 1)

    def test_chosen_once_and_kept(self):
        self.grant("roles", "devicerole")
        self.put(access_switches=[self.access], uplink_switches=[self.core, self.dist])
        row = self.row()
        self.assertEqual((row["needs"], row["error"], row["places"]),
                         ([], None, [ACCESS, UPLINK]))
        self.add(["switch-uplinks"])
        rule = self.rule("switch-uplinks")
        self.assertEqual(set(rule.uplink_roles), {str(self.core.pk), str(self.dist.pk)})
        self.assertEqual(ChangeLogEntry.objects.filter(
            object_type="compliance.complianceplace", action="create").count(), 2)

    def test_the_same_role_on_both_sides(self):
        self.grant("roles", "devicerole")
        clash = self.put(dry_run=True, access_switches=[self.core],
                         uplink_switches=[self.core])["clashes"]
        self.assertEqual(set(clash), {ACCESS, UPLINK})
        self.put(400, access_switches=[self.core], uplink_switches=[self.core])
        self.put(400, access_switches=[])
        self.assertFalse(CompliancePlace.objects.exists())

    def test_none_of_it(self):
        self.put(access_switches=[self.access], uplink_switches={"none": True})
        row = self.row()
        self.assertEqual((row["needs"], row["error"]),
                         ([], "You don't have distribution or core switches"))
        self.assertEqual(self.places()[UPLINK]["state"], "none")
        self.put(400, active_status={"none": True})

    def test_rules_follow_and_edits_stay(self):
        self.grant("roles", "devicerole")
        self.put(access_switches=[self.access], uplink_switches=[self.core])
        self.add(["switch-uplinks", "device-site"])
        rule = self.rule("switch-uplinks")
        asked = self.put(dry_run=True, uplink_switches=[self.dist])["changes"]
        self.assertEqual([(c["name"], c["changed"]) for c in asked], [(rule.name, True)])
        rule.refresh_from_db()
        self.assertEqual(rule.uplink_roles, [str(self.core.pk)])
        self.put(uplink_switches=[self.dist])
        rule.refresh_from_db()
        self.assertEqual(rule.uplink_roles, [str(self.dist.pk)])
        self.assertEqual(packs.edited_units(rule), [])
        # Its scope was changed by hand: that part stays, the other follows.
        rule.scope = {"kind": "cmp", "field": "role", "cmp": "in",
                      "values": [str(self.panel.pk)]}
        rule.save()
        got = self.put(access_switches=[self.dist], uplink_switches=[self.core])["changes"][0]
        self.assertEqual((got["changed"], got["kept"]), (True, ["Applies to"]))
        rule.refresh_from_db()
        self.assertEqual(rule.scope["values"], [str(self.panel.pk)])
        self.assertEqual(rule.uplink_roles, [str(self.core.pk)])
        # Saying there is none leaves the rule for the user to delete.
        got = self.put(uplink_switches={"none": True})["changes"][0]
        self.assertFalse(got["changed"])
        self.assertTrue(got["reason"])

    def test_the_status_of_what_is_in_use(self):
        self.grant("statuses", "status")
        self.add(["device-site", "prefix-site"])
        live = Status.objects.create(tenant=self.tenant, name="Live", slug="live",
                                     available_to=["device"])
        self.device("a", site=None, status=live)
        self.assertEqual(self.failing("device-site"), [])
        self.put(active_status=[self.status["active"], live])
        self.assertEqual(self.failing("device-site"), ["a"])
        # A status that prefixes cannot have stays out of their rules.
        self.assertNotIn(str(live.pk), str(self.rule("prefix-site").scope))

    def test_a_rule_from_before_it_was_asked(self):
        self.put(access_switches=[self.access], uplink_switches=[self.core])
        self.add(["switch-uplinks"])
        CompliancePlace.objects.all().delete()
        got = self.places()
        self.assertEqual((got[UPLINK]["state"], got[UPLINK]["ids"]),
                         ("used", [str(self.core.pk)]))
        ComplianceRule.objects.update(pack_state={
            **self.rule("switch-uplinks").pack_state, "spec": "older"})
        packs_ = self.client.get("/api/compliance/packs/").json()["packs"][0]
        rule = next(e for e in packs.entries(self.tenant, packs.DATA_QUALITY) if e.rule)
        self.assertEqual((rule.update["take"], rule.update["keep"]), ([], []))
        self.assertIsNotNone(packs_)

    def test_a_deleted_role_is_said(self):
        self.grant("roles", "devicerole")
        self.put(access_switches=[self.access], uplink_switches=[self.core])
        self.add(["switch-uplinks"])
        self.core.delete()
        res = evaluate(self.tenant, rules=[self.rule("switch-uplinks")], triage={})
        self.assertIn("no longer exists", res["rules"][0]["error"])
        self.assertEqual(self.places()[UPLINK]["state"], "missing")
        self.put(uplink_switches=[self.dist])
        self.assertEqual(self.rule("switch-uplinks").uplink_roles, [str(self.dist.pk)])

    def test_who_may_say_it(self):
        other = self.new_tenant("other")
        theirs = DeviceRole.objects.create(tenant=other, name="Core", slug="core")
        spare = DeviceRole.objects.create(tenant=self.tenant, name="Spare", slug="spare")
        self.assertNotIn(str(theirs.pk), str(self.places()))
        a = self.put(400, uplink_switches=[theirs])
        # Out of sight reads the same as another tenant's.
        self.assertEqual(self.put(400, uplink_switches=[spare]), a)
        self.put(400, uplink_switches={"ids": ["x"]})
        self.grant("roles", "devicerole")
        self.put(uplink_switches=[spare])
        self.put(400, uplink_switches=[theirs])
        self.assertFalse(CompliancePlace.objects.filter(tenant=other).exists())

    def test_rights_on_the_rules(self):
        self.put(access_switches=[self.access], uplink_switches=[self.core, self.dist])
        self.add(["switch-uplinks"])
        for actions, get, put in ((["view"], 403, 403), (["view", "add"], 200, 403),
                                  (["view", "change"], 200, 200)):
            name = "-".join(actions)
            self.login(name, ["compliancerule", "devicerole"], actions)
            self.assertEqual(self.client.get(URL).status_code, get, name)
            self.put(put, uplink_switches=[self.core])
        self.assertEqual(self.rule("switch-uplinks").uplink_roles, [str(self.core.pk)])
        self.assertTrue(User.objects.filter(username="view-change").exists())
