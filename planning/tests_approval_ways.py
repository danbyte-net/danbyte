"""Nobody can approve: why, what is offered to whom, and that the way out goes
by the rules of the Users and Permissions pages (planning.approval_ways)."""
from __future__ import annotations

from unittest import mock

from django.contrib.auth.models import Group, User

from api.models import Site
from audit.models import ChangeLogEntry
from auth_api.models import ApiToken, ObjectPermission, SiteAccessGroup, UserProfile, hash_api_key

from .models import ApprovalRule
from .tests_approval_rules import _Rules

URL = "/api/change-sets/rules/"
WORK = ["view", "add", "change", "delete"]


class _Ways(_Rules):
    def setUp(self):
        super().setUp()
        self.office = Group.objects.create(name="Head office (T)")
        self.site_y = Site.objects.create(tenant=self.tenant, name="Breda")
        # May edit this tenant's settings and accounts, and no other's.
        self.tina = self.member("tina", ["user"], ["view", "change"])
        # Runs the installation, without being a superuser.
        self.otto = User.objects.create_user("otto", "otto@x.com", "x", first_name="Otto")
        UserProfile.objects.create(user=self.otto).tenants.add(self.tenant)
        everywhere = ObjectPermission.objects.create(
            name="otto", object_types=["user", "group", "objectpermission", "*"],
            actions=WORK)
        everywhere.users.add(self.otto)
        self.as_user(self.otto)

    def rights(self, group, types=("device", "site"), actions=WORK, sites=(), tenant=None):
        p = ObjectPermission.objects.create(
            name=f"{group.name}-{len(actions)}", object_types=list(types), actions=list(actions))
        p.groups.add(group)
        p.tenants.add(tenant or self.tenant)
        p.sites.set(sites)
        return p

    def ask(self, path, status=200, **params):
        r = self.client.get(f"{URL}{path}/", params)
        self.assertEqual(r.status_code, status, r.content)
        return r.json()

    def do(self, path, body, status):
        r = self.client.post(f"{URL}{path}/", body, format="json")
        self.assertEqual(r.status_code, status, r.content)
        return r.json()

    def why(self, group=None, kind="technical", people=1):
        return self.ask("why", kind=kind, people=people,
                        group=(group or self.office).pk)["stuck"]


class WhyTests(_Ways):
    def test_another_tenants_group_says_so(self):
        """The one this began with: the right name, and rights elsewhere."""
        theirs = Group.objects.create(name="Head office")
        SiteAccessGroup.objects.create(group=theirs, tenant=self.other)
        self.rights(theirs, tenant=self.other)
        self.bob.groups.add(theirs)
        ObjectPermission.objects.filter(users=self.bob).delete()
        got = self.why(theirs)
        self.assertEqual(got["text"], "Nobody in Head office can give the technical approval: "
                                      f"the group was made for {self.other.name} and has no "
                                      f"rights in {self.tenant.name}. Pick a group of this "
                                      "tenant in the rule.")
        self.assertEqual((got["fixes"], got["ask"]), ([], ""))
        # One made by hand is offered its first rights.
        SiteAccessGroup.objects.all().delete()
        self.assertEqual(self.why(theirs)["fixes"], ["rights"])
        self.assertEqual(self.ask("people", group=theirs.pk)["elsewhere"], [self.other.name])
        SiteAccessGroup.objects.create(group=theirs, tenant=self.other)
        options = {g["name"]: g for g in self.ask("options")["groups"]}
        self.assertEqual((options["Head office"]["here"], options["Head office"]["made_for"]),
                         (False, self.other.name))

    def test_empty_and_without_the_right(self):
        self.rights(self.office)
        got = self.why()
        self.assertIn("nobody is in the group yet and the group may not approve", got["text"])
        self.assertEqual(got["fixes"], ["allow", "people"])
        self.do("allow", {"group": self.office.pk, "kind": "technical", "says": self.ask(
            "allow", group=self.office.pk, kind="technical")["says"]}, 201)
        self.assertEqual(self.why()["fixes"], ["people"])
        self.do("people", {"group": self.office.pk, "users": [self.anna.pk]}, 200)
        self.assertIsNone(self.why())
        self.assertIn("asks for 2", self.why(people=2)["text"])

    def test_who_can_when_the_reader_may_not(self):
        self.rights(self.office)
        ApprovalRule.objects.create(tenant=self.tenant, technical=1,
                                    technical_group=self.office.pk)
        self.as_user(self.tina)
        got = self.client.get(URL).json()[0]["stuck"][0]
        self.assertEqual(got["fixes"], [])
        self.assertIn("Otto", got["ask"])
        self.assertTrue(got["ask"].endswith(" can change that."))
        self.do("allow", {"group": self.office.pk, "kind": "technical", "says": self.ask(
            "allow", group=self.office.pk, kind="technical")["says"]}, 403)
        self.do("people", {"group": self.office.pk, "users": [self.anna.pk]}, 403)
        self.ask("people", 403, group=self.office.pk)
        self.assertFalse(self.anna.groups.exists())

    def test_other_tenants_groups_are_not_theirs_to_know(self):
        theirs = Group.objects.create(name="Secret group")
        self.rights(theirs, tenant=self.other)
        self.as_user(self.tina)
        self.assertNotIn("Secret group", str(self.ask("options")))
        r = self.client.post(URL, {"when": "always", "technical": 1,
                                   "technical_group": theirs.pk}, format="json")
        self.assertEqual(r.status_code, 400)
        self.ask("why", 400, kind="technical", people=1, group=theirs.pk)
        # One a rule names already is shown, without saying whose it is.
        SiteAccessGroup.objects.create(group=theirs, tenant=self.other)
        self.rule(technical=1, technical_group=theirs.pk)
        self.assertIn("made for another tenant", self.why(theirs)["text"])
        self.assertNotIn(f"'{self.other.name}'", str(self.ask("options")["groups"]))

    def test_names_of_hidden_people_are_not_given(self):
        self.rights(self.office)
        self.rule(technical=1, technical_group=self.office.pk)
        self.as_user(self.tina)
        with mock.patch("auth_api.people_scope.People.sees", return_value=False):
            got = self.client.get(URL).json()[0]["stuck"][0]
        self.assertEqual(got["ask"], "An administrator of the installation can change that.")

    def test_on_a_set_everybody_worked_on_it(self):
        self.rights(self.office)
        self.rights(self.office, ["changeset"], ["view", "approve"])
        self.anna.groups.add(self.office)
        self.rule(technical=1, technical_group=self.office.pk)
        self.submitted_by_anna()
        self.as_user(self.otto)
        got = self.approval()["asks"][0]["stuck"]
        self.assertIn("everybody in it worked on this set", got["text"])
        self.assertEqual(got["fixes"], ["people"])

    def submitted_by_anna(self):
        self.as_user(self.anna)
        self.submitted()

    def test_only_you(self):
        self.otto.groups.add(self.office)
        self.rights(self.office, ["changeset"], ["view", "approve"])
        row = next(g for g in self.ask("options")["groups"] if g["id"] == self.office.pk)
        self.assertEqual((row["technical"], row["only_you"]), (1, ["technical"]))


class AllowTests(_Ways):
    def allow(self, status=201, kind="technical", says=None, group=None):
        group = group or self.office
        return self.do("allow", {"group": group.pk, "kind": kind, "says": says or self.ask(
            "allow", group=group.pk, kind=kind)["says"]}, status)

    def made(self):
        return ObjectPermission.objects.get(name=f"{self.office.name} - approve change sets")

    def test_it_keeps_the_sites_and_the_tenant_and_is_logged(self):
        self.rights(self.office, sites=[self.site_y])
        self.rights(self.office, ["*"], ["view"])  # reading everything widens nothing
        says = self.ask("allow", group=self.office.pk, kind="technical")["says"]
        self.assertEqual(says[0], f"Give the technical approval in {self.tenant.name} at Breda")
        self.allow()
        p = self.made()
        self.assertEqual((p.object_types, p.actions, list(p.tenants.all()), list(p.sites.all())),
                         (["changeset"], ["view", "approve"], [self.tenant], [self.site_y]))
        entry = ChangeLogEntry.objects.get(  # one, from audit.access
            object_type="auth_api.objectpermission", object_id=str(p.pk))
        self.assertEqual((entry.user, entry.object_repr, entry.about_tenants, entry.cause),
                         (self.otto, p.name, [str(self.tenant.pk)], "Given from an approval rule"))
        self.allow(400, says=says)  # once

    def test_no_limit_where_the_work_has_none(self):
        self.rights(self.office, sites=[self.site_y])
        self.rights(self.office, ["rack"], ["view", "change"])
        self.allow()
        self.assertFalse(self.made().sites.exists())

    def test_who_changes_nothing_does_not_approve_technically(self):
        self.rights(self.office, ["*"], ["view"])
        self.assertIsNone(self.ask("allow", group=self.office.pk, kind="technical")["says"])
        self.allow(400, says=["x"])
        self.allow(kind="business")
        self.assertEqual(self.made().object_types, ["changeset"])

    def test_deciding_without_any_right_shows_that_it_sees_everything(self):
        says = self.ask("allow", group=self.office.pk, kind="business")["says"]
        self.assertIn(f"See everything in {self.tenant.name}", says)
        self.allow(kind="business")
        self.assertEqual((self.made().object_types, self.made().actions),
                         (["*"], ["view", "approve_business"]))

    def test_what_was_shown_is_what_is_given(self):
        work = self.rights(self.office, sites=[self.site_y])
        says = self.ask("allow", group=self.office.pk, kind="technical")["says"]
        work.sites.clear()
        self.allow(400, says=says)

    def test_the_right_to_make_permissions_is_asked(self):
        """Managing accounts is not enough, as on the Permissions page."""
        self.rights(self.office)
        ObjectPermission.objects.filter(name="otto").update(object_types=["user", "*"])
        self.allow(403)
        self.assertEqual(self.why()["fixes"], ["people"])

    def test_no_token(self):
        self.rights(self.office)
        key = "dbt_x".ljust(52, "0")
        ApiToken.objects.create(user=self.otto, tenant=self.tenant, name="x", scope="full",
                                key_hash=hash_api_key(key), prefix=key[:11])
        says = self.ask("allow", group=self.office.pk, kind="technical")["says"]
        self.client.logout()
        self.client.credentials(HTTP_AUTHORIZATION=f"Token {key}")
        self.do("allow", {"group": self.office.pk, "kind": "technical", "says": says}, 403)
        self.do("people", {"group": self.office.pk, "users": [self.anna.pk]}, 403)
        self.do("group", {}, 403)
        self.assertFalse(self.anna.groups.exists())


class PeopleTests(_Ways):
    def test_added_with_their_other_groups_kept_and_logged(self):
        kept = Group.objects.create(name="Network")
        self.anna.groups.add(kept)
        self.do("people", {"group": self.office.pk, "users": [self.anna.pk, self.bob.pk]}, 200)
        self.assertEqual(set(self.anna.groups.all()), {kept, self.office})
        entry = ChangeLogEntry.objects.get(
            object_type="auth.user", object_repr="anna", cause="Added from an approval rule")
        self.assertIsNone(entry.changes["groups"]["old"])
        self.assertEqual([g["n"] for g in entry.changes["groups"]["new"]], ["Head office (T)"])

    def test_nobody_from_elsewhere_and_no_superuser(self):
        out = User.objects.create_user("out")
        UserProfile.objects.create(user=out).tenants.add(self.other)
        names = {p["name"] for p in self.ask("people", group=self.office.pk)["people"]}
        self.assertIn("anna", names)
        self.assertFalse(names & {"out", self.admin.username})
        for pk in (out.pk, self.admin.pk):
            self.do("people", {"group": self.office.pk, "users": [self.anna.pk, pk]}, 400)
        self.do("people", {"group": self.office.pk, "users": []}, 400)
        self.assertFalse(self.anna.groups.exists())
