"""Named dashboards: visibility, ownership, duplicate, home, and validation."""
from __future__ import annotations

from django.contrib.auth.models import Group, User
from rest_framework.test import APITestCase

from api.models import Site
from audit.models import ChangeLogEntry
from auth_api.models import (
    ApiToken,
    GroupStartDashboard,
    ObjectPermission,
    UserPreference,
    UserProfile,
    generate_api_key,
    hash_api_key,
)
from core.models import Dashboard, Organization, Tenant

URL = "/api/dashboards/"


class _Base(APITestCase):
    def setUp(self):
        org = Organization.objects.create(name="Acme", slug="acme")
        self.tenant = Tenant.objects.create(org=org, name="Acme", slug="acme")
        self.alice = self.member("alice")
        self.bob = self.member("bob")
        self.login(self.alice)

    def member(self, name):
        u = User.objects.create_user(name, password="x")
        UserProfile.objects.create(user=u).tenants.add(self.tenant)
        return u

    def login(self, user):
        self.client.force_login(user)
        s = self.client.session
        s["current_tenant_id"] = str(self.tenant.id)
        s.save()

    def create(self, **kw):
        r = self.client.post(URL, {"name": "NOC", **kw}, format="json")
        self.assertEqual(r.status_code, 201, r.content)
        return r.json()

    def names(self):
        return [d["name"] for d in self.client.get(URL).json()["results"]]

    def grant(self, user, *types, sites=(), tenants=(), actions=("view",)):
        p = ObjectPermission.objects.create(
            name=f"{user}-{ObjectPermission.objects.count()}", object_types=list(types),
            actions=list(actions))
        p.users.add(user)
        p.sites.set(sites)
        p.tenants.set(tenants)
        return p

    def home(self):
        return self.client.get(f"{URL}home/").json()


class DashboardTests(_Base):
    def test_private_by_default_and_owner_only_edits(self):
        d = self.create()
        self.assertTrue(d["mine"])
        self.login(self.bob)
        self.assertEqual(self.names(), [])
        self.login(self.alice)
        self.client.patch(f"{URL}{d['id']}/", {"visibility": "tenant"}, format="json")
        self.login(self.bob)
        self.assertEqual(self.names(), ["NOC"])
        r = self.client.patch(f"{URL}{d['id']}/", {"name": "Mine now"}, format="json")
        self.assertEqual(r.status_code, 403)
        self.assertEqual(self.client.delete(f"{URL}{d['id']}/").status_code, 403)

    def test_bulk_delete_takes_only_my_own_boards(self):
        mine = self.create()["id"]
        shared = self.create(name="Shared", visibility="tenant")["id"]
        self.login(self.bob)
        bobs = self.create(name="Bob's")["id"]
        ids = [mine, shared, bobs]
        r = self.client.post(f"{URL}bulk-delete/", {"ids": ids, "dry_run": True},
                             format="json")
        self.assertEqual(r.status_code, 200, r.content)
        body = r.json()
        # Alice's private board is not his to see; her shared one stays.
        self.assertEqual(body["deleted_ids"], [bobs])
        self.assertEqual(body["skipped"], [{"id": shared, "name": "Shared",
                                            "reason": "Belongs to someone else."}])
        r = self.client.post(f"{URL}bulk-delete/", {"ids": ids}, format="json")
        self.assertEqual(r.json()["deleted"], 1)
        self.assertEqual(sorted(Dashboard.objects.values_list("name", flat=True)),
                         ["NOC", "Shared"])

    def test_shared_with_a_group(self):
        noc = Group.objects.create(name="noc")
        self.alice.groups.add(noc)
        self.create(visibility="groups", groups=[noc.id])
        self.login(self.bob)
        self.assertEqual(self.names(), [])
        self.bob.groups.add(noc)
        self.assertEqual(self.names(), ["NOC"])

    def test_cannot_share_with_a_group_you_are_not_in(self):
        other = Group.objects.create(name="finance")
        r = self.client.post(URL, {"name": "X", "visibility": "groups", "groups": [other.id]},
                             format="json")
        self.assertEqual(r.status_code, 400)

    def test_duplicate_gives_a_private_copy(self):
        d = self.create(visibility="tenant", scope={"tag": ["core"]})
        self.login(self.bob)
        r = self.client.post(f"{URL}{d['id']}/duplicate/")
        self.assertEqual(r.status_code, 201)
        copy = r.json()
        self.assertEqual(copy["name"], "NOC (copy)")
        self.assertTrue(copy["mine"])
        self.assertEqual(copy["visibility"], "private")
        self.assertEqual(copy["scope"], {"tag": ["core"]})

    def test_home_pick(self):
        d = self.create()
        self.assertEqual(self.client.get(f"{URL}home/").json(),
                         {"id": None, "source": None})
        self.client.put(f"{URL}home/", {"id": d["id"]}, format="json")
        self.assertEqual(self.client.get(f"{URL}home/").json(),
                         {"id": d["id"], "source": "own"})
        # Someone else's private board can't be picked.
        self.login(self.bob)
        r = self.client.put(f"{URL}home/", {"id": d["id"]}, format="json")
        self.assertEqual(r.status_code, 403)

    def test_home_pick_needs_an_id(self):
        """Something that is not an id is a 400, not a database error (#273)."""
        for bad in ("abc", "", ["x"], {"x": 1}):
            r = self.client.put(f"{URL}home/", {"id": bad}, format="json")
            self.assertEqual(r.status_code, 400, bad)
            self.assertEqual(r.json(), {"id": "Not a dashboard id."})
        r = self.client.put(f"{URL}home/", {"id": None}, format="json")
        self.assertEqual((r.status_code, r.json()), (200, {"id": None, "source": "own"}))

    def test_validation(self):
        for bad in (
            {"layout": {"v": 1}},
            {"scope": {"planet": ["x"]}},
            {"scope": {"site": ["not-an-id"]}},
            {"refresh_seconds": 7},
            {"name": "  "},
        ):
            r = self.client.post(URL, {"name": "X", **bad}, format="json")
            self.assertEqual(r.status_code, 400, bad)

    def test_other_tenants_boards_stay_out(self):
        org = Organization.objects.create(name="O", slug="o")
        other = Tenant.objects.create(org=org, name="O", slug="o")
        Dashboard.objects.create(tenant=other, owner=self.bob, name="Theirs", visibility="tenant")
        self.assertEqual(self.names(), [])

    def test_members_see_their_own_groups(self):
        mine = Group.objects.create(name="noc")
        Group.objects.create(name="finance")
        self.alice.groups.add(mine)
        r = self.client.get(f"{URL}share-groups/")
        self.assertEqual([g["name"] for g in r.json()], ["noc"])


class BuiltInSitesTests(_Base):
    """The built-in Sites dashboard: for whoever may view more than one site."""

    def setUp(self):
        super().setUp()
        self.a = Site.objects.create(tenant=self.tenant, name="Aarhus")
        self.b = Site.objects.create(tenant=self.tenant, name="Billund")
        self.grant(self.alice, "site", "device")
        # Bob's grants reach one site; Carol may view none.
        self.grant(self.bob, "site", "device", sites=[self.a])
        self.carol = self.member("carol")

    def offered(self):
        return [b["id"] for b in self.client.get(URL).json()["built_in"]]

    def test_offered_to_those_who_compare_sites(self):
        self.assertEqual(self.offered(), ["sites"])
        board = self.client.get(f"{URL}sites/").json()
        self.assertEqual((board["name"], board["built_in"], board["mine"]),
                         ("Sites", True, False))
        self.assertEqual([i["id"] for i in board["layout"]["items"]], [
            "sites-risk", "sites-attention", "map", "sites-arriving", "sites-fullest",
            "alerts-severity", "my-tasks"])
        # Beside the named ones, not among them: no row stands behind it.
        self.assertEqual(self.client.get(URL).json()["count"], 0)
        self.assertFalse(Dashboard.objects.exists())

    def test_not_there_for_one_site_or_none(self):
        for user in (self.bob, self.carol):
            self.login(user)
            self.assertEqual(self.offered(), [], user)
            self.assertEqual(self.client.get(f"{URL}sites/").status_code, 404)
            self.assertEqual(self.client.post(f"{URL}sites/duplicate/").status_code, 404)
            r = self.client.put(f"{URL}home/", {"id": "sites"}, format="json")
            self.assertEqual(r.status_code, 403)

    def test_other_tenants_sites_do_not_count(self):
        self.b.delete()
        other = Tenant.objects.create(org=self.tenant.org, name="O", slug="o")
        Site.objects.create(tenant=other, name="Elsewhere")
        self.assertEqual(self.offered(), [])

    def test_read_only_and_duplicate_is_an_ordinary_private_copy(self):
        for call in (lambda: self.client.patch(f"{URL}sites/", {"name": "X"}, format="json"),
                     lambda: self.client.delete(f"{URL}sites/")):
            self.assertEqual(call().status_code, 403)
        r = self.client.post(f"{URL}sites/duplicate/")
        self.assertEqual(r.status_code, 201, r.content)
        copy = Dashboard.objects.get()
        self.assertEqual((copy.name, copy.owner, copy.visibility, copy.tenant),
                         ("Sites (copy)", self.alice, "private", self.tenant))
        self.assertFalse(r.json()["built_in"])
        r = self.client.patch(f"{URL}{copy.pk}/", {
            "name": "Mine", "layout": r.json()["layout"]}, format="json")
        self.assertEqual(r.status_code, 200, r.content)
        # The next reader still gets the shipped one.
        self.assertEqual(self.client.get(f"{URL}sites/").json()["name"], "Sites")

    def test_open_as_my_dashboard(self):
        self.assertEqual(self.home(), {"id": None, "source": None})  # nobody's by itself
        r = self.client.put(f"{URL}home/", {"id": "sites"}, format="json")
        self.assertEqual(r.json(), {"id": "sites", "source": "own"})
        self.b.delete()  # one site left to see
        self.assertEqual(self.home(), {"id": None, "source": None})

    def test_an_api_token_gets_the_same(self):
        key = generate_api_key()
        ApiToken.objects.create(user=self.alice, tenant=self.tenant, name="t",
                                key_hash=hash_api_key(key))
        self.client.logout()
        auth = {"HTTP_AUTHORIZATION": f"Token {key}"}
        self.assertEqual(self.client.get(f"{URL}sites/", **auth).json()["id"], "sites")
        self.assertEqual(self.client.get(URL, **auth).json()["built_in"][0]["id"], "sites")


class GroupStartTests(_Base):
    """The dashboard a group's members start on."""

    def setUp(self):
        super().setUp()
        for name in ("Aarhus", "Billund"):
            Site.objects.create(tenant=self.tenant, name=name)
        self.grant(self.bob, "site")
        self.ops = Group.objects.create(name="ops")
        self.noc = Group.objects.create(name="noc")
        self.bob.groups.add(self.ops)
        self.shared = self.board("Shared", visibility="tenant")
        self.root = User.objects.create_superuser("root", password="x")
        UserProfile.objects.create(user=self.root).tenants.add(self.tenant)

    def board(self, name, *groups, tenant=None, **kw):
        d = Dashboard.objects.create(tenant=tenant or self.tenant, owner=self.alice,
                                     name=name, **kw)
        d.groups.set(groups)
        return d

    def choose(self, group, value, user=None, status=200):
        self.login(user or self.root)
        r = self.client.patch(f"/api/groups/{group.pk}/", {"start_dashboard": value},
                              format="json")
        self.assertEqual(r.status_code, status, r.content)
        return r

    def options(self, group=None):
        r = self.client.get("/api/groups/start-dashboards/",
                            {"group": group.pk} if group else {})
        self.assertEqual(r.status_code, 200, r.content)
        return r.json()

    def bobs_home(self):
        self.login(self.bob)
        return self.home()

    def test_order_of_choice(self):
        self.choose(self.ops, "sites")
        self.assertEqual(self.bobs_home(), {"id": "sites", "source": "group"})
        # A saved layout of his own comes before the group's...
        UserPreference.objects.create(user=self.bob, tenant=self.tenant, table_id="dashboard",
                                      data={"v": 2, "items": []})
        self.assertEqual(self.home(), {"id": None, "source": "own"})
        # ...and the dashboard he picked before both.
        self.client.put(f"{URL}home/", {"id": str(self.shared.pk)}, format="json")
        self.assertEqual(self.home(), {"id": str(self.shared.pk), "source": "own"})
        # Gone: his layout is next.
        self.shared.delete()
        self.assertEqual(self.home(), {"id": None, "source": "own"})
        # Reset drops the layout: the group's again.
        self.client.delete("/api/prefs/dashboard/")
        self.assertEqual(self.home(), {"id": "sites", "source": "group"})

    def test_choosing_my_own_layout_holds_until_reset(self):
        self.choose(self.ops, "sites")
        self.login(self.bob)
        self.client.put(f"{URL}home/", {"id": None}, format="json")
        self.assertEqual(self.home(), {"id": None, "source": "own"})
        self.client.delete("/api/prefs/dashboard/")
        self.assertEqual(self.home()["id"], "sites")

    def test_the_first_group_by_name_wins(self):
        self.bob.groups.add(self.noc)
        self.choose(self.ops, "sites")
        self.choose(self.noc, str(self.shared.pk))
        self.assertEqual(self.bobs_home()["id"], str(self.shared.pk))
        self.shared.delete()
        self.assertEqual(self.home()["id"], "sites")

    def test_only_what_the_group_can_see(self):
        private = self.board("Private")
        nocs = self.board("NOC's", self.noc, visibility="groups")
        mine = self.board("Ops'", self.ops, visibility="groups")
        other = Tenant.objects.create(org=self.tenant.org, name="O", slug="o")
        theirs = self.board("Theirs", tenant=other, visibility="tenant")
        self.login(self.root)
        self.assertEqual([o["name"] for o in self.options(self.ops)["options"]],
                         ["Sites", "Ops'", "Shared"])
        self.assertEqual([o["name"] for o in self.options()["options"]], ["Sites", "Shared"])
        refused = {self.choose(self.ops, str(d.pk), status=400).content
                   for d in (private, nocs, theirs)}
        refused.add(self.choose(self.ops, "nope", status=400).content)
        self.assertEqual(len(refused), 1)  # says nothing about which exist
        self.choose(self.ops, str(mine.pk))
        self.assertEqual(self.options(self.ops)["value"], str(mine.pk))
        self.assertEqual(self.bobs_home()["id"], str(mine.pk))

    def test_a_dashboard_no_longer_shared_is_passed_over(self):
        self.choose(self.ops, str(self.shared.pk))
        self.client.force_login(self.alice)
        Dashboard.objects.filter(pk=self.shared.pk).update(visibility="private")
        self.assertEqual(self.bobs_home(), {"id": None, "source": None})
        # Choosing it shared it with nobody.
        self.assertEqual(self.client.get(f"{URL}{self.shared.pk}/").status_code, 404)
        self.login(self.root)
        self.assertIsNone(self.options(self.ops)["value"])

    def test_a_member_with_one_site_starts_as_before(self):
        self.choose(self.ops, "sites")
        ObjectPermission.objects.all().delete()
        self.assertEqual(self.bobs_home(), {"id": None, "source": None})

    def test_the_choice_is_per_tenant(self):
        other = Tenant.objects.create(org=self.tenant.org, name="O", slug="o")
        self.root.profile.tenants.add(other)
        self.bob.profile.tenants.add(other)
        self.choose(self.ops, "sites")
        mine, self.tenant = self.tenant, other
        self.assertEqual(self.bobs_home(), {"id": None, "source": None})
        self.login(self.root)
        self.assertEqual(self.options(self.ops), {
            "value": None, "options": [{"id": "sites", "name": "Sites", "built_in": True}]})
        self.choose(self.ops, None)  # clears nothing in the first
        self.tenant = mine
        self.assertEqual(self.bobs_home()["id"], "sites")

    def test_deployment_admins_only(self):
        self.grant(self.alice, "user", "group", tenants=[self.tenant],
                   actions=("view", "add", "change", "delete"))
        for user in (self.alice, self.bob):  # a tenant's admin, a member
            self.choose(self.ops, "sites", user=user, status=403)
            self.assertEqual(self.client.get("/api/groups/start-dashboards/").status_code, 403)
        self.assertFalse(GroupStartDashboard.objects.exists())
        self.grant(self.alice, "user", "group", actions=("view", "add", "change"))
        self.choose(self.ops, "sites", user=self.alice)

    def test_created_with_the_group_renamed_and_cleared(self):
        self.login(self.root)
        r = self.client.post("/api/groups/", {"name": "hq", "start_dashboard": "sites"},
                             format="json")
        self.assertEqual(r.status_code, 201, r.content)
        hq = Group.objects.get(name="hq")
        self.client.patch(f"/api/groups/{hq.pk}/", {"name": "head office"}, format="json")
        self.assertEqual(self.options(hq)["value"], "sites")  # not sent: not touched
        self.choose(hq, None)
        self.assertIsNone(self.options(hq)["value"])

    def test_it_is_change_logged(self):
        self.choose(self.ops, "sites")
        self.choose(self.ops, str(self.shared.pk))
        self.choose(self.ops, None)
        log = ChangeLogEntry.objects.filter(object_type="auth_api.groupstartdashboard")
        self.assertEqual(list(log.order_by("timestamp").values_list("action", "object_repr")),
                         [("create", "ops"), ("update", "ops"), ("delete", "ops")])
        self.assertEqual({e.user for e in log}, {self.root})
        self.assertEqual({e.tenant for e in log}, {self.tenant})

    def test_home_costs_no_overview(self):
        """A member whose group chose a named one reads no sites for it."""
        from django.db import connection
        from django.test.utils import CaptureQueriesContext

        self.choose(self.ops, str(self.shared.pk))
        self.login(self.bob)
        self.home()
        with CaptureQueriesContext(connection) as q:
            self.home()
        self.assertFalse([x for x in q if 'FROM "api_' in x["sql"]])
