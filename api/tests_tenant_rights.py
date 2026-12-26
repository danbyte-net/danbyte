"""A tenant is changed and deleted with the rights somebody has in it,
whichever tenant they work in."""
from __future__ import annotations

from unittest import mock

from django.contrib.auth.models import User
from rest_framework.test import APIClient, APITestCase

from auth_api.models import (
    ApiToken,
    ObjectPermission,
    UserProfile,
    generate_api_key,
    hash_api_key,
)
from core import tenant_delete_run
from core.models import Organization, Tenant, TenantGroup
from jobs import runs

WRITE = ["view", "change", "delete"]


class Base(APITestCase):
    def setUp(self):
        self.org = Organization.objects.create(name="O", slug="o")
        self.a, self.b = (Tenant.objects.create(org=self.org, name=n, slug=n.lower())
                          for n in ("Alpha", "Beta"))
        self.user = User.objects.create_user("ann", password="pw")
        profile, _ = UserProfile.objects.get_or_create(user=self.user)
        profile.tenants.set([self.a, self.b])

    def grant(self, *tenants, types=("*",), actions=WRITE, **more):
        p = ObjectPermission.objects.create(
            name=f"p{ObjectPermission.objects.count()}", object_types=list(types),
            actions=list(actions), **more)
        p.users.add(self.user)
        p.tenants.set(tenants)
        return p

    def work_in(self, tenant, user=None):
        self.client.force_login(user or self.user)
        s = self.client.session
        s["current_tenant_id"] = str(tenant.pk)
        s.save()

    def token(self, user, tenant):
        raw = generate_api_key()
        ApiToken.objects.create(user=user, tenant=tenant, name="t", key_hash=hash_api_key(raw))
        api = APIClient()
        api.credentials(HTTP_AUTHORIZATION=f"Token {raw}")
        return api

    def url(self, tenant):
        return f"/api/tenants/{tenant.pk}/"

    def bulk(self, what, *tenants, api=None, **body):
        return (api or self.client).post(
            f"/api/tenants/bulk-{what}/", {"ids": [str(t.pk) for t in tenants], **body},
            format="json")

    def there(self, tenant):
        """Untouched."""
        now = Tenant.objects.get(pk=tenant.pk)
        self.assertEqual((now.name, now.slug, now.is_active, now.deleting_at),
                         (tenant.name, tenant.slug, True, None))

    def permissions(self, api=None):
        rows = (api or self.client).get("/api/tenants/").json()["results"]
        return {r["name"]: (r["permissions"]["change"], r["permissions"]["delete"])
                for r in rows}


class OneTests(Base):
    def test_rights_in_the_active_tenant_only(self):
        self.grant(self.a)
        self.grant(self.b, actions=["view"])
        self.work_in(self.a)
        for call in (lambda: self.client.patch(self.url(self.b), {"name": "x"}, format="json"),
                     lambda: self.client.put(self.url(self.b), {"name": "x", "slug": "x"},
                                             format="json"),
                     lambda: self.client.delete(self.url(self.b)),
                     lambda: self.bulk("update", self.b, fields={"is_active": False}),
                     lambda: self.bulk("delete", self.b)):
            r = call()
            self.assertEqual(r.status_code, 403, r.content)
            self.assertIn("Beta", r.json()["detail"])
            self.there(self.b)
        self.assertEqual(self.client.get(self.url(self.b)).status_code, 200)

    def test_rights_in_the_other_tenant_only(self):
        self.grant(self.b)
        self.grant(self.a, actions=["view"])
        self.work_in(self.a)
        r = self.client.patch(self.url(self.b), {"name": "Better"}, format="json")
        self.assertEqual((r.status_code, r.json()["name"]), (200, "Better"))
        r = self.bulk("update", self.b, fields={"group_id": None})
        self.assertEqual((r.status_code, r.json()), (200, {"updated": 1}))
        self.assertEqual(self.client.patch(self.url(self.a), {"name": "x"},
                                           format="json").status_code, 403)
        self.assertEqual(self.client.delete(self.url(self.b)).status_code, 204)
        self.there(self.a)

    def test_a_grant_for_all_tenants(self):
        self.grant()
        self.work_in(self.a)
        r = self.client.patch(self.url(self.b), {"name": "Better"}, format="json")
        self.assertEqual(r.status_code, 200)
        self.assertEqual(self.client.delete(self.url(self.b)).status_code, 204)

    def test_one_they_do_not_reach(self):
        self.grant()
        self.user.profile.tenants.set([self.a])
        self.work_in(self.a)
        self.assertEqual(self.client.delete(self.url(self.b)).status_code, 404)
        self.there(self.b)

    def test_change_is_not_delete(self):
        self.grant(self.a, self.b, actions=["view", "change"])
        self.work_in(self.a)
        self.assertEqual(self.client.delete(self.url(self.b)).status_code, 403)
        self.assertEqual(self.permissions(), {"Alpha": (True, False), "Beta": (True, False)})

    def test_a_grant_for_some_sites(self):
        from api.models import Site

        p = self.grant(self.b)
        p.sites.add(Site.objects.create(tenant=self.b, name="S"))
        self.work_in(self.b)
        self.assertEqual(self.client.delete(self.url(self.b)).status_code, 403)
        self.there(self.b)

    def test_conditions(self):
        self.grant(self.a, self.b, constraints={"slug": "alpha"})
        self.work_in(self.a)
        self.assertEqual(self.client.patch(self.url(self.b), {"name": "x"},
                                           format="json").status_code, 403)
        self.assertEqual(self.client.delete(self.url(self.b)).status_code, 403)
        self.there(self.b)
        self.assertEqual(self.permissions(), {"Alpha": (True, True), "Beta": (False, False)})
        r = self.client.patch(self.url(self.a), {"description": "ours"}, format="json")
        self.assertEqual(r.status_code, 200, r.content)

    def test_a_save_stays_within_the_conditions(self):
        self.grant(self.a, constraints={"slug": "alpha", "is_active": True})
        self.work_in(self.a)
        r = self.client.patch(self.url(self.a), {"slug": "other"}, format="json")
        self.assertEqual(r.status_code, 403)
        self.assertIn("Nothing was saved", r.json()["detail"])
        r = self.bulk("update", self.a, fields={"is_active": False})
        self.assertEqual(r.status_code, 403)
        self.there(self.a)

    def test_a_condition_that_fits_nothing(self):
        self.grant(self.a, constraints={"device__name": "x"})
        self.work_in(self.a)
        self.assertEqual(self.client.delete(self.url(self.a)).status_code, 403)
        self.there(self.a)

    def test_the_picture(self):
        self.grant(self.a, self.b)
        self.work_in(self.a)
        self.assertEqual(self.client.delete(f"{self.url(self.a)}picture/").status_code, 403)
        root = User.objects.create_superuser("root", "r@a.c", "pw")
        api = self.token(root, self.a)
        self.assertEqual(api.delete(f"{self.url(self.a)}picture/").status_code, 200)
        self.assertEqual(api.delete(f"{self.url(self.b)}picture/").status_code, 403)

    def test_no_rights_to_switch(self):
        self.work_in(self.a)
        self.assertEqual(self.client.post(f"{self.url(self.b)}switch/").status_code, 200)


class BulkTests(Base):
    def setUp(self):
        super().setUp()
        self.c = Tenant.objects.create(org=self.org, name="Gamma", slug="gamma")
        self.user.profile.tenants.add(self.c)
        self.grant(self.a, self.c)
        self.grant(self.b, actions=["view"])
        self.work_in(self.a)

    def test_an_edit_is_all_or_nothing(self):
        r = self.bulk("update", self.a, self.b, self.c, fields={"is_active": False})
        self.assertEqual(r.status_code, 403)
        self.assertEqual(r.json()["detail"], "You don't have permission to change the tenant "
                                             "Beta. Nothing was changed.")
        for t in (self.a, self.b, self.c):
            self.there(t)
        ObjectPermission.objects.update(actions=["view"])
        r = self.bulk("update", self.a, self.b, fields={"is_active": False})
        self.assertEqual(r.json()["detail"], "You don't have permission to change these tenants: "
                                             "Alpha, Beta. Nothing was changed.")

    def test_a_delete_names_what_it_leaves(self):
        r = self.bulk("delete", self.a, self.b, self.c)
        self.assertEqual(r.status_code, 200, r.content)
        self.assertEqual((r.json()["deleted"], r.json()["failed"]), (2, [{
            "id": str(self.b.pk), "name": "Beta",
            "detail": "You don't have permission to delete the tenant Beta."}]))
        self.assertEqual(list(Tenant.objects.all()), [self.b])

    def test_the_list_says_what_can_be_done(self):
        self.assertEqual(self.permissions(), {
            "Alpha": (True, True), "Beta": (False, False), "Gamma": (True, True)})
        one = self.client.get(self.url(self.b)).json()
        self.assertEqual(one["permissions"], {"change": False, "delete": False})


class TokenTests(Base):
    def test_only_its_own_tenant(self):
        self.grant()
        root = User.objects.create_superuser("root", "r@a.c", "pw")
        for user in (self.user, root):
            api = self.token(user, self.a)
            for r in (api.patch(self.url(self.b), {"name": "x"}, format="json"),
                      api.delete(self.url(self.b)),
                      self.bulk("update", self.a, self.b, api=api, fields={"is_active": False}),
                      self.bulk("delete", self.b, api=api)):
                self.assertEqual(r.status_code, 403, r.content)
                self.assertIn("This API token is for the tenant Alpha", r.json()["detail"])
            self.there(self.a)
            self.there(self.b)
            self.assertEqual(self.permissions(api),
                             {"Alpha": (True, True), "Beta": (False, False)})
            r = api.patch(self.url(self.a), {"description": user.username}, format="json")
            self.assertEqual(r.status_code, 200, r.content)

    def test_it_deletes_its_own(self):
        self.grant(self.a)
        self.assertEqual(self.token(self.user, self.a).delete(self.url(self.a)).status_code, 204)


class CreateTests(Base):
    def add(self, **body):
        return self.client.post("/api/tenants/", {"name": "New", "slug": "new", **body},
                                format="json")

    def test_it_takes_a_grant_for_all_tenants(self):
        self.grant(self.a, self.b, actions=["view", "add"])
        self.work_in(self.a)
        self.assertEqual(self.add().status_code, 403)
        self.grant(actions=["add"])
        self.assertEqual(self.add().status_code, 201)

    def test_conditions(self):
        group = TenantGroup.objects.create(org=self.org, name="Customers", slug="customers")
        self.grant(types=["tenant"], actions=["add"], constraints={"group__slug": "customers"})
        self.work_in(self.a)
        self.assertEqual(self.add().status_code, 403)
        self.assertFalse(Tenant.objects.filter(slug="new").exists())
        self.assertEqual(self.add(group_id=str(group.pk)).status_code, 201)

    def test_the_first_one(self):
        Tenant.objects.all().delete()
        Organization.objects.all().delete()
        root = User.objects.create_superuser("root", "r@a.c", "pw")
        self.client.force_login(root)
        r = self.add()
        self.assertEqual(r.status_code, 201, r.content)
        self.assertEqual(self.client.patch(f"/api/tenants/{r.json()['id']}/", {"name": "First"},
                                           format="json").status_code, 200)


class RunTests(Base):
    """A large one is deleted by a job, which asks again."""

    def setUp(self):
        super().setUp()
        for ctx in (mock.patch.object(tenant_delete_run, "LARGE", 0),
                    mock.patch.object(tenant_delete_run.time, "sleep"),
                    mock.patch.object(runs, "queue_up", return_value=True),
                    mock.patch.object(runs, "nudge", return_value=True),
                    mock.patch.object(runs._Pulse, "SECONDS", 3600)):
            ctx.start()
            self.addCleanup(ctx.stop)
        from api.models import Site

        for t in (self.a, self.b):
            Site.objects.create(tenant=t, name="S")
        self.work_in(self.a)

    def ask(self, api=None):
        r = (api or self.client).delete(self.url(self.b))
        self.assertEqual(r.status_code, 202, r.content)
        return r.json()["run"]["id"]

    def test_without_the_right_it_does_not_start(self):
        self.grant(self.a)
        self.assertEqual(self.client.delete(self.url(self.b)).status_code, 403)
        self.there(self.b)

    def test_with_the_right_there_it_goes(self):
        self.grant(self.b)
        self.assertEqual(runs.work(self.ask()), "done")
        self.assertEqual(list(Tenant.objects.all()), [self.a])

    def test_the_right_was_taken_back(self):
        self.grant(self.a)
        there = self.grant(self.b)
        run = self.ask()
        there.tenants.set([self.a])
        self.assertEqual(runs.work(run), "stopped")
        self.there(self.b)

    def test_a_condition_came_in_between(self):
        there = self.grant(self.b)
        run = self.ask()
        there.constraints = {"slug": "alpha"}
        there.save()
        self.assertEqual(runs.work(run), "stopped")
        self.there(self.b)

    def test_a_token_for_it(self):
        self.grant(self.b)
        self.assertEqual(runs.work(self.ask(self.token(self.user, self.b))), "done")

    def test_the_token_is_for_another_tenant_by_now(self):
        self.grant()
        run = self.ask(self.token(self.user, self.b))
        ApiToken.objects.update(tenant=self.a)
        self.assertEqual(runs.work(run), "stopped")
        self.there(self.b)

    def test_a_superuser_and_one_that_is_off(self):
        root = User.objects.create_superuser("root", "r@a.c", "pw")
        self.work_in(self.a, root)
        Tenant.objects.filter(pk=self.b.pk).update(is_active=False)
        self.assertEqual(runs.work(self.ask()), "done")


class ShortLinkTests(Base):
    def test_only_a_tenant_they_reach(self):
        from api.models import Site

        site = Site.objects.create(tenant=self.b, name="S")
        self.grant(actions=["view"])
        self.work_in(self.a)
        url = f"/api/resolve/?type=site&numid={site.numid}&tenant=beta"
        self.assertEqual(self.client.get(url).status_code, 200)
        self.assertEqual(self.token(self.user, self.a).get(url).status_code, 404)
        self.user.profile.tenants.set([self.a])
        self.work_in(self.a)
        self.assertEqual(self.client.get(url).status_code, 404)
