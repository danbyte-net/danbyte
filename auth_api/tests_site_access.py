"""Local IT per site (auth_api.site_access, docs/access/local-it.md) and what
deleting a site or tenant does to the grants limited to it (auth_api.grant_scope)."""
from __future__ import annotations

from unittest import mock

from django.contrib.auth.models import Group, User
from django.core.cache import cache
from rest_framework.test import APITestCase

from api.models import Location, Site
from audit.models import ChangeLogEntry
from auth_api import rbac
from auth_api.api import assemble_site_role
from auth_api.builtin_groups import ensure_builtin_groups
from auth_api.models import (
    GroupStartDashboard,
    ObjectPermission,
    SiteAccessGroup,
    UserProfile,
)
from auth_api.permissions import user_tenants
from core.effective_settings import separation_enabled
from core.models import Organization, Tenant, TenantSettings
from core.tenant_delete import force_delete_tenant

URL = "/api/rbac/site-access/"


class _Base(APITestCase):
    def setUp(self):
        cache.clear()
        ensure_builtin_groups()
        self.org = Organization.objects.create(name="O", slug="o")
        self.tenant = Tenant.objects.create(org=self.org, name="Acme", slug="acme")
        self.other = Tenant.objects.create(org=self.org, name="Umbra", slug="umbra")
        self.north = Site.objects.create(tenant=self.tenant, name="North")
        self.south = Site.objects.create(tenant=self.tenant, name="South")
        self.other_north = Site.objects.create(tenant=self.other, name="North")
        self.admin = User.objects.create_superuser("root", password="x")
        UserProfile.objects.create(user=self.admin).tenants.add(self.tenant, self.other)
        self.login(self.admin)

    def login(self, user, tenant=None):
        self.client.force_login(user)
        s = self.client.session
        s["current_tenant_id"] = str((tenant or self.tenant).id)
        s.save()

    def send(self, expect=200, **body):
        r = self.client.post(URL, body, format="json")
        self.assertEqual(r.status_code, expect, r.content)
        return r.json()

    def person(self, name, *groups, tenant=None):
        u = User.objects.create_user(name, password="x")
        UserProfile.objects.create(user=u).tenants.add(tenant or self.tenant)
        u.groups.add(*groups)
        return u

    def group_of(self, site):
        return SiteAccessGroup.objects.get(site=site).group

    def snapshot(self):
        return {
            "groups": sorted(Group.objects.values_list("pk", "name")),
            "grants": sorted((str(p.pk), p.name, p.enabled, str(p.object_types), str(p.actions),
                              sorted(p.groups.values_list("pk", flat=True)),
                              sorted(str(s) for s in p.sites.values_list("pk", flat=True)),
                              sorted(str(t) for t in p.tenants.values_list("pk", flat=True)))
                             for p in ObjectPermission.objects.all()),
            "starts": sorted(GroupStartDashboard.objects.values_list("group_id", "built_in")),
            "markers": sorted(SiteAccessGroup.objects.values_list("group_id", flat=True)),
            "states": sorted(str(s) for s in TenantSettings.objects.values_list(
                "onboarding_state", flat=True)),
        }


class RightsTests(_Base):
    def grant(self, user, types, actions, tenant=None):
        p = ObjectPermission.objects.create(name="g", object_types=types, actions=actions)
        p.users.add(user)
        if tenant:
            p.tenants.add(tenant)

    def refused(self, user):
        self.login(user)
        before = self.snapshot()
        self.assertEqual(self.client.get(URL).status_code, 403)
        self.send(403, sites=[str(self.north.id)], preview=True)
        self.send(403, sites=[str(self.north.id)])
        self.assertEqual(self.snapshot(), before)
        self.assertNotIn("access", self.client.get("/api/setup/").json()["steps"])

    def test_anonymous(self):
        self.client.logout()
        self.assertIn(self.client.get(URL).status_code, (401, 403))
        self.assertIn(self.client.post(URL, {}, format="json").status_code, (401, 403))

    def test_member_and_operator(self):
        self.refused(self.person("plain"))
        self.refused(self.person("op", Group.objects.get(name="Operator")))

    def test_a_tenants_own_administrator(self):
        # Groups are deployment-wide: a grant limited to one tenant is not enough.
        u = self.person("tadmin")
        self.grant(u, ["*", "user", "group", "objectpermission"],
                   ["view", "add", "change", "delete"], self.tenant)
        self.refused(u)

    def test_user_manager_without_group_add(self):
        u = self.person("um")
        self.grant(u, ["user", "site"], ["view", "change"])
        self.refused(u)

    def test_built_in_administrator(self):
        self.login(self.person("adm", Group.objects.get(name="Administrator")))
        self.send(sites=[str(self.north.id)])
        self.assertIn("access", self.client.get("/api/setup/").json()["steps"])


class ValidationTests(_Base):
    def test_bad_input_changes_nothing(self):
        before = self.snapshot()
        for body, key in [
            ({"sites": "some"}, "sites"),
            ({"sites": ["nope"]}, "sites"),
            ({"sites": [str(self.north.id), str(self.other_north.id)]}, "sites"),
            ({"see": "none"}, "see"),
            ({"mode": "many"}, "mode"),
            ({"head_office": "yes"}, "head_office"),
            ({"new_site": "East"}, "new_site"),
            ({"user_ids": [1]}, "user_ids"),
        ]:
            self.assertIn(key, self.send(400, **body), body)
        self.assertEqual(self.snapshot(), before)


class SetUpTests(_Base):
    def test_preview_writes_nothing_and_equals_the_result(self):
        Group.objects.create(name="south it")  # taken, in another case
        before, logged = self.snapshot(), ChangeLogEntry.objects.count()
        body = {"sites": "all", "see": "own", "head_office": True}
        shown = self.send(preview=True, **body)
        self.assertEqual(self.snapshot(), before)
        self.assertEqual(ChangeLogEntry.objects.count(), logged)

        done = self.send(**body)
        ids = [g.pop("group_id") for g in done["groups"]]
        self.assertEqual([g.pop("group_id") for g in shown["groups"]], [None] * 3)
        self.assertEqual((shown["groups"], shown["changes"]), (done["groups"], done["changes"]))
        self.assertEqual([g["name"] for g in done["groups"]],
                         ["North IT", "South IT (Acme)", "Head office"])
        self.assertEqual(shown["changes"], ["New sites get a group by default."])
        for pk, row in zip(ids, done["groups"], strict=True):
            self.assertEqual(Group.objects.get(pk=pk).name, row["name"])
        self.assertEqual(Group.objects.count(), len(before["groups"]) + 3)

    def test_grants_are_the_one_click_roles(self):
        self.send(sites=[str(self.north.id)], see="all")
        self.send(sites=[str(self.south.id)], see="own")
        for site, silo in ((self.north, False), (self.south, True)):
            made = self.group_of(site).object_permissions
            byhand = assemble_site_role(self.tenant, "editor", [site], silo=silo, name="x")
            shape = lambda ps: sorted(  # noqa: E731
                (p.object_types, p.actions, p.constraints,
                 list(p.sites.values_list("pk", flat=True)),
                 list(p.tenants.values_list("pk", flat=True))) for p in ps)
            self.assertEqual(shape(made.all()), shape(byhand))

    def test_head_office_edits_every_site_in_this_tenant(self):
        self.send(sites=[], head_office=True)
        group = SiteAccessGroup.objects.get(site=None).group
        grants = list(group.object_permissions.all())
        self.assertTrue(grants)
        for g in grants:
            self.assertEqual(list(g.tenants.all()), [self.tenant])
            self.assertEqual(list(g.sites.all()), [])
        u = self.person("boss", group)
        self.assertEqual(set(user_tenants(u)), {self.tenant})
        # Every site, also one added later; never access or the site record.
        self.assertTrue(rbac.has_action(u, self.tenant, "device", "change"))
        self.assertIsNone(rbac.site_scope(u, self.tenant, "device", "change"))
        self.assertTrue(rbac.has_action(u, self.tenant, "delivery", "add"))
        for slug in ("site", "user", "group", "objectpermission"):
            self.assertFalse(rbac.has_action(u, self.tenant, slug, "change"), slug)
        self.login(u)
        self.assertEqual(self.client.get("/api/dashboards/home/").json(),
                         {"id": "sites", "source": "group"})

    def test_a_second_run_changes_nothing(self):
        body = {"sites": "all", "head_office": True}
        self.send(**body)
        Group.objects.filter(name="North IT").update(name="Nordics")  # renamed by hand
        before, logged = self.snapshot(), ChangeLogEntry.objects.count()
        again = self.send(**{**body, "see": "all"})
        self.assertEqual({g["action"] for g in again["groups"]}, {"reuse"})
        self.assertEqual(again["groups"][0]["name"], "Nordics")
        self.assertEqual(again["changes"], [])
        self.assertEqual(self.snapshot(), before)
        self.assertEqual(ChangeLogEntry.objects.count(), logged)

    def test_after_a_partial_run_only_the_rest_is_made(self):
        self.send(sites=[str(self.north.id)])
        north = self.group_of(self.north)
        out = self.send(sites="all", head_office=True)["groups"]
        self.assertEqual([g["action"] for g in out], ["reuse", "create", "create"])
        self.assertEqual(self.group_of(self.north), north)
        self.assertEqual(north.object_permissions.count(), 2)

    def test_a_reused_group_that_differs_is_kept_and_said(self):
        self.send(sites=[str(self.north.id)], see="all")
        before = self.snapshot()["grants"]
        row = self.send(sites=[str(self.north.id)], see="own", preview=True)["groups"][0]
        self.assertEqual((row["action"], row["sees"], row["edits"]), ("reuse", "all", True))
        self.send(sites=[str(self.north.id)], see="own")
        self.assertEqual(self.snapshot()["grants"], before)
        self.group_of(self.north).object_permissions.all().delete()
        row = self.send(sites=[str(self.north.id)], preview=True)["groups"][0]
        self.assertEqual((row["action"], row["sees"], row["edits"]), ("reuse", "own", False))

    def test_same_site_name_in_two_tenants(self):
        self.send(sites=[str(self.north.id)])
        self.login(self.admin, self.other)
        self.assertIsNone(self.client.get(URL).json()["sites"][0]["group"])
        row = self.send(sites=[str(self.other_north.id)])["groups"][0]
        self.assertEqual((row["action"], row["name"]), ("create", "North IT (Umbra)"))
        mine, theirs = self.group_of(self.north), self.group_of(self.other_north)
        self.assertNotEqual(mine, theirs)
        u = self.person("umbra", theirs, tenant=self.other)
        self.assertTrue(rbac.can_act_on(u, self.other, "site", "view", self.other_north))
        self.assertEqual(rbac.effective_actions(u, self.tenant), {})
        self.assertEqual(set(user_tenants(u)), {self.other})

    def test_an_unrelated_group_with_the_name_is_left_alone(self):
        for name in ("North IT", "North IT (Acme)"):
            self.person(f"in {name}", Group.objects.create(name=name))
        row = self.send(sites=[str(self.north.id)])["groups"][0]
        self.assertEqual((row["action"], row["name"], row["notes"]),
                         ("create", "North IT (Acme) 2", ["“North IT” is taken."]))
        for name in ("North IT", "North IT (Acme)"):
            self.assertFalse(Group.objects.get(name=name).object_permissions.exists())

    def test_long_site_name(self):
        site = Site.objects.create(tenant=self.tenant, name="x" * 255)
        twin = Site.objects.create(tenant=self.tenant, name="x" * 254 + "y")
        names = [g["name"] for g in self.send(sites=[str(site.id), str(twin.id)])["groups"]]
        self.assertEqual(len(set(names)), 2)
        self.assertLessEqual(max(map(len, names)), 150)

    def test_rollback(self):
        before, logged = self.snapshot(), ChangeLogEntry.objects.count()
        calls = []

        def second_fails(*args, **kwargs):
            calls.append(1)
            if len(calls) == 2:
                raise RuntimeError("no")
            return assemble_site_role(*args, **kwargs)

        with mock.patch("auth_api.api.assemble_site_role", second_fails):
            self.client.raise_request_exception = False
            r = self.client.post(URL, {"sites": "all", "head_office": True}, format="json")
        self.assertEqual((r.status_code, len(calls)), (500, 2))
        self.assertEqual([s for s in self.snapshot().items() if s[0] != "states"],
                         [s for s in before.items() if s[0] != "states"])
        self.assertEqual(ChangeLogEntry.objects.count(), logged)

    def test_nobody_is_added_and_separation_stays_off(self):
        self.send(sites="all", see="own", head_office=True)
        self.assertFalse(User.objects.filter(groups__site_access__isnull=False).exists())
        self.assertFalse(separation_enabled(self.tenant))

    def test_change_log(self):
        self.send(sites=[str(self.north.id)], head_office=True)
        logged = set(ChangeLogEntry.objects.filter(user=self.admin).values_list(
            "object_type", "object_repr", "action"))
        for want in [("auth_api.siteaccessgroup", "North IT", "create"),
                     ("auth_api.siteaccessgroup", "Head office", "create"),
                     ("auth_api.groupstartdashboard", "Head office", "create")]:
            self.assertIn(want, logged)
        self.assertIn("core.tenantsettings", {t for t, _, _ in logged})

    def test_the_choice(self):
        see = lambda: self.client.get(URL).json()["see"]  # noqa: E731
        self.send(sites=[str(self.north.id)], remember=False)
        self.assertIsNone(see())
        self.assertEqual(self.send(sites=[], see="own")["changes"],
                         ["New sites get a group by default."])
        self.assertEqual(see(), "own")
        self.assertEqual(self.client.get("/api/setup/").json()["tenant"]["site_access"], "own")
        out = self.send(mode="one", sites="all")
        self.assertEqual((out["groups"], out["changes"]),
                         ([], ["New sites get no group by default."]))
        self.assertIsNone(see())
        self.assertTrue(SiteAccessGroup.objects.filter(site=self.north).exists())

    def test_one_it_team_on_a_fresh_tenant_changes_nothing(self):
        before = self.snapshot()
        self.assertEqual(self.send(mode="one", preview=True),
                         {"preview": True, "groups": [], "changes": []})
        self.assertEqual(self.snapshot(), before)

    def test_preview_of_a_site_not_made_yet(self):
        row = self.send(new_site="East", preview=True, remember=False)["groups"][0]
        self.assertEqual((row["name"], row["action"]), ("East IT", "create"))


class MemberTests(_Base):
    """What a member of a made group sees and changes, over the API."""

    def setUp(self):
        super().setUp()
        for site in (self.north, self.south):
            Location.objects.create(tenant=self.tenant, site=site, name=f"Room {site.name}")

    def member(self, see):
        self.send(sites=[str(self.north.id)], see=see)
        u = self.person(f"it-{see}", self.group_of(self.north))
        self.login(u)
        return u

    def names(self, path):
        return {r["name"] for r in self.client.get(path).json()["results"]}

    def add_location(self, site):
        return self.client.post("/api/locations/", {"name": "New", "site_id": str(site.id)},
                                format="json").status_code

    def writes(self):
        self.assertEqual(self.add_location(self.north), 201)
        self.assertIn(self.add_location(self.south), (400, 403))
        mine = Location.objects.get(name="Room North")
        self.assertEqual(self.client.patch(f"/api/locations/{mine.id}/", {"name": "Room N"},
                                           format="json").status_code, 200)
        theirs = Location.objects.get(name="Room South")
        for r in (self.client.patch(f"/api/locations/{theirs.id}/", {"name": "X"},
                                    format="json"),
                  self.client.delete(f"/api/locations/{theirs.id}/"),
                  self.client.delete(f"/api/sites/{self.north.id}/"),
                  self.client.post("/api/groups/", {"name": "G"}, format="json"),
                  self.client.post(URL, {"sites": "all"}, format="json")):
            self.assertIn(r.status_code, (403, 404))

    def test_sees_all_sites_edits_its_own(self):
        self.member("all")
        self.assertEqual(self.names("/api/sites/"), {"North", "South"})
        self.assertEqual(self.names("/api/locations/"), {"Room North", "Room South"})
        self.writes()

    def test_sees_and_edits_only_its_own(self):
        self.member("own")
        self.assertEqual(self.names("/api/sites/"), {"North"})
        self.assertEqual(self.names("/api/locations/"), {"Room North"})
        self.writes()


class AfterwardsTests(_Base):
    """The site is renamed or deleted, or its tenant is."""

    def edits(self, user, site, tenant=None):
        return rbac.row_filter(user, tenant or self.tenant, "location", "change") is not None \
            and rbac.can_act_on(user, tenant or self.tenant, "location", "change",
                                Location.objects.get_or_create(
                                    tenant=site.tenant, site=site, name="L")[0])

    def test_rename(self):
        self.send(sites=[str(self.north.id)])
        u = self.person("it", self.group_of(self.north))
        Site.objects.filter(pk=self.north.pk).update(name="Nord")
        self.assertTrue(self.edits(u, self.north))
        self.assertFalse(self.edits(u, self.south))
        # A new site with the old name does not inherit the group.
        new = Site.objects.create(tenant=self.tenant, name="North")
        rows = {g["site"]["name"]: g for g in self.send(sites="all")["groups"]}
        self.assertEqual((rows["Nord"]["action"], rows["Nord"]["name"]), ("reuse", "North IT"))
        self.assertEqual((rows["North"]["action"], rows["North"]["name"]),
                         ("create", "North IT (Acme)"))
        self.assertFalse(self.edits(u, new))

    def test_delete_does_not_widen(self):
        for see, site in (("all", self.north), ("own", self.south)):
            self.send(sites=[str(site.id)], see=see)
        groups = {"all": self.group_of(self.north), "own": self.group_of(self.south)}
        keep = Site.objects.create(tenant=self.tenant, name="Keep")
        people = {k: self.person(k, g) for k, g in groups.items()}
        for site in (self.north, self.south):
            self.assertEqual(self.client.delete(f"/api/sites/{site.id}/").status_code, 204)
        for u in people.values():
            self.assertFalse(self.edits(u, keep))
            self.assertEqual(rbac.editable_sites(u, self.tenant), set())
        self.assertTrue(rbac.can_act_on(people["all"], self.tenant, "site", "view", keep))
        self.assertEqual(rbac.effective_actions(people["own"], self.tenant), {})
        # The groups and their people stay; a new North gets a group of its own.
        self.assertEqual(Group.objects.filter(pk__in=[g.pk for g in groups.values()]).count(), 2)
        self.assertFalse(SiteAccessGroup.objects.exists())
        again = Site.objects.create(tenant=self.tenant, name="North")
        self.assertEqual(self.send(sites=[str(again.id)])["groups"][0]["action"], "create")
        self.assertFalse(self.edits(people["all"], again))

    def test_a_grant_for_several_sites_shrinks_then_goes(self):
        grant = assemble_site_role(self.tenant, "viewer", [self.north, self.south])[0]
        self.north.delete()
        self.assertEqual(list(grant.sites.all()), [self.south])
        self.south.delete()
        self.assertFalse(ObjectPermission.objects.filter(pk=grant.pk).exists())

    def test_bulk_delete_of_every_site_of_a_grant(self):
        grant = assemble_site_role(self.tenant, "editor", [self.north, self.south],
                                   silo=True)[0]
        r = self.client.post("/api/sites/bulk-delete/",
                             {"ids": [str(self.north.id), str(self.south.id)]}, format="json")
        self.assertEqual(r.status_code, 200, r.content)
        self.assertFalse(ObjectPermission.objects.filter(pk=grant.pk).exists())

    def test_deleting_the_tenant_does_not_widen(self):
        self.send(sites="all", head_office=True)
        u = self.person("it", *Group.objects.filter(site_access__isnull=False))
        u.profile.tenants.add(self.other)
        unlimited = ObjectPermission.objects.filter(tenants__isnull=True).count()
        force_delete_tenant(self.tenant)
        self.assertEqual(ObjectPermission.objects.filter(tenants__isnull=True).count(),
                         unlimited)
        self.assertEqual(rbac.effective_actions(u, self.other), {})


class GettingStartedTests(_Base):
    def listed(self):
        self.login(self.admin)
        return [i for i in self.client.get("/api/setup/checklist/").json()["items"]
                if i["id"] == "site-groups"]

    def test_only_while_a_group_made_here_is_empty(self):
        Group.objects.create(name="Somebody's empty group")
        self.assertEqual(self.listed(), [])
        self.send(sites="all")
        self.assertEqual([i["done"] for i in self.listed()], [False])
        self.person("a", self.group_of(self.north))
        self.assertEqual(len(self.listed()), 1)
        self.person("b", self.group_of(self.south))
        self.assertEqual(self.listed(), [])

    def test_hidden_from_those_who_may_not(self):
        self.send(sites="all")
        self.login(self.person("op", Group.objects.get(name="Operator")))
        ids = {i["id"] for i in self.client.get("/api/setup/checklist/").json()["items"]}
        self.assertNotIn("site-groups", ids)

    def test_an_install_already_set_up_does_not_open_the_window(self):
        self.client.post("/api/setup/complete/")
        body = self.client.get("/api/setup/").json()
        self.assertIsNone(body["auto_open"])
        self.assertIn("access", body["steps"])
