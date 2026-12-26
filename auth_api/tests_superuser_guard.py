"""Only somebody who can make superusers hands that right out, by any road
(auth_api/superuser_guard.py); a user administrator keeps doing the rest."""
from __future__ import annotations

from unittest import mock

from django.contrib.auth.models import Group, User
from django.test import Client
from rest_framework.test import APITestCase

from auth_api import superuser_guard as guard
from auth_api.builtin_groups import BUILTINS
from auth_api.models import (
    IdentityProvider,
    LDAPGroupMapping,
    ObjectPermission,
    SiteAccessGroup,
    SsoGroupMapping,
    UserProfile,
)
from core.models import DeploymentSettings, Organization, Tenant, TenantSettings

CRUD = ["view", "add", "change", "delete"]
ACCESS = ["user", "group", "objectpermission"]


def person(name, **kw):
    source = kw.pop("source", None)
    of = kw.pop("of", None)
    user = User.objects.create_user(name, f"{name}@example.com", "Secret-pw-123", **kw)
    if source:
        UserProfile.objects.create(user=user, auth_source=source, ldap_source_tenant=of)
    return user


class Base(APITestCase):
    @classmethod
    def setUpTestData(cls):
        org = Organization.objects.create(name="Org", slug="org")
        cls.tenant = Tenant.objects.create(org=org, name="Acme", slug="acme")
        cls.root = person("root", is_superuser=True)
        cls.admin, cls.trusted = person("admin"), person("trusted")
        for u in (cls.admin, cls.trusted):
            UserProfile.objects.create(user=u).tenants.add(cls.tenant)
        cls.manage = cls.perm("manage", ACCESS, CRUD, users=[cls.admin, cls.trusted])
        cls.strong = Group.objects.create(name="Owners")
        cls.power = cls.perm("power", ["user"], [guard.VERB, "view"],
                             users=[cls.trusted], groups=[cls.strong])
        cls.plain = Group.objects.create(name="Network")
        cls.target = person("target")

    @staticmethod
    def perm(name, types, actions, *, users=(), groups=(), tenants=(), enabled=True):
        p = ObjectPermission.objects.create(
            name=name, object_types=types, actions=actions, enabled=enabled)
        p.users.set(users)
        p.groups.set(groups)
        p.tenants.set(tenants)
        return p

    def call(self, how, url, body, who=None):
        self.client.force_login(who or self.admin)
        return getattr(self.client, how)(url, body, format="json")

    def ok(self, r):
        self.assertIn(r.status_code, (200, 201), r.content)
        return r.json()

    def refused(self, r, *fields):
        self.assertEqual(r.status_code, 400, r.content)
        self.assertEqual(sorted(r.json()), sorted(fields))


class PermissionTests(Base):
    URL = "/api/object-permissions/"

    def one(self, p):
        return f"{self.URL}{p.pk}/"

    def test_the_verb_is_not_given_to_yourself(self):
        new = {"name": "x", "object_types": ["user"], "actions": [guard.VERB],
               "user_ids": [self.admin.pk]}
        self.refused(self.call("post", self.URL, new), "actions")
        self.refused(self.call("patch", self.one(self.manage), {"actions": [*CRUD, guard.VERB]}),
                     "actions")
        self.ok(self.call("post", self.URL, new, self.trusted))
        self.ok(self.call("post", self.URL, new, self.root))

    def test_naming_users_on_a_permission_that_has_it(self):
        p = self.perm("wide", ["*"], [*CRUD, guard.VERB], users=[self.admin])
        self.assertFalse(guard.is_holder(self.admin))
        self.refused(self.call("patch", self.one(p), {"object_types": ["*", "user"]}),
                     "object_types")
        self.ok(self.call("patch", self.one(p), {"description": "All types"}))

    def test_new_holders(self):
        url = self.one(self.power)
        self.refused(self.call("patch", url, {"user_ids": [self.trusted.pk, self.admin.pk]}),
                     "user_ids")
        self.refused(self.call("patch", url, {"group_ids": [self.strong.pk, self.plain.pk]}),
                     "group_ids")
        self.ok(self.call("patch", url, {"user_ids": [self.trusted.pk, self.target.pk]},
                          self.trusted))
        self.ok(self.call("patch", url, {"user_ids": [], "group_ids": []}))

    def test_switching_on_and_widening(self):
        off = self.perm("off", ["user"], [guard.VERB], users=[self.admin], enabled=False)
        here = self.perm("here", ["user"], [guard.VERB], users=[self.admin], tenants=[self.tenant])
        self.assertFalse(guard.is_holder(self.admin))
        self.refused(self.call("patch", self.one(off), {"enabled": True}), "enabled")
        self.refused(self.call("post", f"{self.URL}bulk-update/",
                               {"ids": [str(off.pk)], "fields": {"enabled": True}}), "enabled")
        self.refused(self.call("patch", self.one(here), {"tenant_ids": []}), "tenant_ids")
        off.refresh_from_db()
        self.assertFalse(off.enabled)

    def test_the_whole_form_saves_unchanged_and_ordinary_ones_change(self):
        got = self.ok(self.call("get", self.one(self.power), None))
        form = {
            "name": got["name"], "description": "Kept by the owners", "enabled": True,
            "object_types": got["object_types"], "actions": got["actions"],
            "constraints": None, "group_ids": [self.strong.pk], "user_ids": [self.trusted.pk],
            "tenant_ids": [], "site_ids": [],
        }
        self.ok(self.call("patch", self.one(self.power), form))
        new = self.ok(self.call("post", self.URL, {
            "name": "Devices", "object_types": ["device"], "actions": CRUD,
            "group_ids": [self.plain.pk], "user_ids": [self.target.pk]}))
        self.ok(self.call("patch", f"{self.URL}{new['id']}/", {"enabled": False}))
        self.ok(self.call("patch", f"{self.URL}{new['id']}/", {
            "enabled": True, "user_ids": [self.admin.pk], "tenant_ids": [str(self.tenant.pk)]}))

    def test_no_built_in_group_has_the_verb(self):
        self.assertFalse([name for name, _d, actions, _t in BUILTINS if guard.VERB in actions])


class UserTests(Base):
    def one(self, u):
        return f"/api/users/{u.pk}/"

    def test_joining_a_group_that_has_it(self):
        self.refused(self.call("patch", self.one(self.admin), {"group_ids": [self.strong.pk]}),
                     "group_ids")
        self.refused(self.call("post", "/api/users/", {
            "username": "eve", "password": "Corr3ct-horse-9", "group_ids": [self.strong.pk]}),
            "group_ids")
        self.ok(self.call("patch", self.one(self.target), {"group_ids": [self.strong.pk]},
                          self.trusted))
        # In it already: the form saves, and may take them out.
        self.ok(self.call("patch", self.one(self.target),
                          {"first_name": "T", "group_ids": [self.strong.pk, self.plain.pk]}))
        self.ok(self.call("patch", self.one(self.target), {"group_ids": [self.plain.pk]}))

    def test_a_group_whose_permission_gives_nothing_is_an_ordinary_one(self):
        self.perm("here", ["user"], [guard.VERB], groups=[self.plain], tenants=[self.tenant])
        self.ok(self.call("patch", self.one(self.target), {"group_ids": [self.plain.pk]}))

    def test_an_account_that_has_it_is_not_taken_over(self):
        self.trusted.profile.require_mfa = True
        self.trusted.profile.save()
        url = self.one(self.trusted)
        for field, value in (
            ("password", "Corr3ct-horse-9"), ("email", "admin@example.com"),
            ("username", "admin2"), ("set_auth_source", "ldap"),
            ("set_require_mfa", False), ("send_invite", True),
        ):
            with self.subTest(field):
                with mock.patch("auth_api.login_api.link_base", return_value="https://x"):
                    self.refused(self.call("patch", url, {field: value}), field)
        self.assertEqual(self.call("post", f"{url}send-reset/", {}).status_code, 403)
        self.trusted.refresh_from_db()
        self.assertTrue(self.trusted.check_password("Secret-pw-123"))

        form = {"username": "trusted", "email": "trusted@example.com", "first_name": "Tina",
                "last_name": "", "is_active": True, "is_superuser": False,
                "set_require_mfa": True, "set_auth_source": "local", "group_ids": [],
                "tenant_ids": [str(self.tenant.pk)]}
        self.assertTrue(self.ok(self.call("patch", url, form))["can_make_superusers"])
        # Switching them off is taking away; on again is not.
        self.ok(self.call("patch", url, {"is_active": False}))
        self.refused(self.call("patch", url, {"is_active": True}), "is_active")
        self.refused(self.call("post", "/api/users/bulk-update/", {
            "ids": [self.trusted.pk], "fields": {"is_active": True}}), "is_active")

    def test_the_normal_job(self):
        new = self.ok(self.call("post", "/api/users/", {
            "username": "eve", "password": "Corr3ct-horse-9", "group_ids": [self.plain.pk],
            "tenant_ids": [str(self.tenant.pk)]}))
        self.assertFalse(new["can_make_superusers"])
        self.ok(self.call("patch", f"/api/users/{new['id']}/", {
            "password": "An0ther-horse-9", "email": "eve@example.com", "set_auth_source": "ldap"}))
        rows = self.ok(self.call("get", "/api/groups/", None))
        rows = rows["results"] if isinstance(rows, dict) else rows
        self.assertEqual([g["name"] for g in rows if g["can_make_superusers"]], ["Owners"])


class MappingTests(Base):
    LDAP, SSO = "/api/ldap-group-mappings/", "/api/sso-group-mappings/"

    def setUp(self):
        self.idp = IdentityProvider.objects.create(name="A", slug="a", protocol="oidc",
                                                   oidc_issuer="https://idp.example")

    def test_directory_groups(self):
        body = {"ldap_group_dn": "CN=Mine,DC=x", "group_id": self.strong.pk}
        self.refused(self.call("post", self.LDAP, body), "group_id")
        self.refused(self.call("post", self.LDAP, {
            **body, "group_id": self.plain.pk, "grants_superuser": True}), "grants_superuser")
        self.ok(self.call("post", self.LDAP, body, self.trusted))
        self.ok(self.call("post", self.LDAP, {"ldap_group_dn": "CN=N,DC=x",
                                              "group_id": self.plain.pk}))

    def test_an_armed_mapping_keeps_its_directory_group(self):
        m = LDAPGroupMapping.objects.create(ldap_group_dn="CN=Boss,DC=x", group=self.plain,
                                            grants_superuser=True)
        url = f"{self.LDAP}{m.pk}/"
        self.refused(self.call("patch", url, {"ldap_group_dn": "CN=Mine,DC=x"}),
                     "grants_superuser")
        self.ok(self.call("patch", url, {"ldap_group_cn": "Bosses", "grants_superuser": True}))
        self.ok(self.call("patch", url, {"grants_superuser": False}))

    def test_provider_groups(self):
        body = {"provider": str(self.idp.pk), "idp_group": "mine", "group": self.strong.pk}
        self.refused(self.call("post", self.SSO, body), "group")
        m = SsoGroupMapping.objects.create(provider=self.idp, idp_group="boss", group=self.plain,
                                           grants_superuser=True)
        self.refused(self.call("patch", f"{self.SSO}{m.pk}/", {"idp_group": "mine"}),
                     "grants_superuser")
        self.ok(self.call("post", self.SSO, {**body, "group": self.plain.pk}))

    def test_a_site_group(self):
        SiteAccessGroup.objects.create(group=self.strong, tenant=self.tenant, site=None)
        DeploymentSettings.objects.update_or_create(pk=1, defaults={
            "ldap_enabled": True, "ldap_server_uri": "ldaps://dc.example"})
        url, body = "/api/rbac/site-access/directory/", {
            "source": "ldap", "group_id": self.strong.pk, "value": "CN=Mine,DC=x"}
        self.refused(self.call("post", url, body), "group_id")
        self.ok(self.call("post", url, body, self.trusted))

    def test_the_group_everybody_new_gets(self):
        url = f"/api/identity-providers/{self.idp.pk}/"
        self.refused(self.call("patch", url, {"default_group": self.strong.pk}), "default_group")
        self.ok(self.call("patch", url, {"default_group": self.plain.pk}))


class ServerTests(Base):
    LDAP = "/api/deployment/ldap/"

    def ldap(self, **values):
        dep = DeploymentSettings.load()
        for k, v in {"ldap_server_uri": "ldaps://dc.example", **values}.items():
            setattr(dep, k, v)
        dep.save()

    def test_a_directory_of_superusers_stays_where_it_is(self):
        self.ldap()
        self.assertFalse(self.ok(self.call("get", self.LDAP, None))["server_locked"])
        self.ok(self.call("put", self.LDAP, {"ldap_server_uri": "ldaps://dc2.example"}))
        person("boss", is_superuser=True, source="ldap")
        self.assertTrue(self.ok(self.call("get", self.LDAP, None))["server_locked"])
        for field, value in (("ldap_server_uri", "ldap://mine.example"),
                             ("ldap_user_search_filter", "(sAMAccountName=eve)"),
                             ("ldap_ignore_cert", True)):
            self.refused(self.call("put", self.LDAP, {field: value}), field)
        self.ok(self.call("put", self.LDAP, {"ldap_server_uri": "ldaps://dc2.example",
                                             "ldap_attr_email": "mail", "ldap_enabled": False}))
        self.assertFalse(self.ok(self.call("get", self.LDAP, None, self.trusted))["server_locked"])
        self.ok(self.call("put", self.LDAP, {"ldap_server_uri": "ldaps://dc3.example"},
                          self.trusted))

    def test_a_directory_whose_mapping_makes_them(self):
        self.ldap()
        LDAPGroupMapping.objects.create(ldap_group_dn="CN=B,DC=x", group=self.strong)
        self.refused(self.call("put", self.LDAP, {"ldap_server_uri": "ldap://mine.example"}),
                     "ldap_server_uri")

    def test_a_tenants_directory(self):
        row = TenantSettings.for_tenant(self.tenant)
        row.ldap_server_uri = "ldaps://t.example"
        row.save()
        url = "/api/tenant-settings/ldap/"
        self.ok(self.call("put", url, {"ldap_server_uri": "ldaps://t2.example"}))
        person("boss@t", is_superuser=True, source="ldap", of=self.tenant)
        self.refused(self.call("put", url, {"ldap_server_uri": "ldaps://t3.example"}),
                     "ldap_server_uri")
        # Another directory's superuser locks nothing here.
        self.assertFalse(guard.directory_is_strong())

    def test_a_provider_of_superusers(self):
        idp = IdentityProvider.objects.create(name="A", slug="a", protocol="saml",
                                              saml_idp_x509="CERT\n")
        url = f"/api/identity-providers/{idp.pk}/"
        self.ok(self.call("patch", url, {"saml_idp_entity_id": "one"}))
        UserProfile.objects.create(user=self.root, sso_provider=idp, sso_subject="s")
        self.assertTrue(self.ok(self.call("get", url, None))["server_locked"])
        for field in ("saml_idp_entity_id", "saml_idp_x509", "saml_idp_sso_url", "oidc_issuer"):
            self.refused(self.call("patch", url, {field: "mine"}), field)
        self.ok(self.call("patch", url, {"name": "B", "saml_idp_x509": "CERT",
                                         "saml_idp_entity_id": "one", "enabled": False}))
        self.ok(self.call("patch", url, {"saml_idp_entity_id": "two"}, self.root))


class DirectorySignInTests(Base):
    """The deployment's directory and accounts that are there already."""

    def sign_in(self, name):
        dep = DeploymentSettings.load()
        dep.ldap_enabled, dep.ldap_server_uri = True, "ldaps://dc.example"
        dep.save()

        def answers(_request, username, password):
            return User.objects.get_or_create(username=username)[0] if password == "theirs" else None

        backend = mock.Mock(authenticate=mock.Mock(side_effect=answers))
        with mock.patch("auth_api.ldap._configured_backend", return_value=backend):
            c = Client()
            c.post("/api/auth/login/", {"username": name, "password": "theirs"},
                   content_type="application/json")
        uid = c.session.get("_auth_user_id")
        return uid and User.objects.get(pk=uid).username

    def test_a_strong_account_only_when_it_is_an_ldap_one(self):
        staff = person("staff", is_staff=True)
        for user in (self.root, self.trusted, staff):
            with self.subTest(user.username), self.assertLogs("danbyte.ldap", "WARNING"):
                self.assertIsNone(self.sign_in(user.username))
        # A superuser's form makes it one.
        self.ok(self.call("patch", f"/api/users/{self.root.pk}/", {"set_auth_source": "ldap"},
                          self.root))
        self.assertEqual(self.sign_in("root"), "root")

    def test_everybody_else_as_before(self):
        self.assertEqual(self.sign_in("target"), "target")
        self.assertEqual(self.sign_in("newcomer"), "newcomer")
        self.assertEqual(self.target.profile.auth_source, "ldap")
        # Marked by that sign-in, so a promotion later locks nobody out.
        User.objects.filter(pk=self.target.pk).update(is_superuser=True)
        self.assertEqual(self.sign_in("target"), "target")

    def test_the_local_password_still_works(self):
        dep = DeploymentSettings.load()
        dep.ldap_enabled, dep.ldap_server_uri = True, "ldaps://dc.example"
        dep.save()
        with self.assertLogs("danbyte.ldap", "WARNING"):
            r = Client().post("/api/auth/login/", {"username": "root", "password": "Secret-pw-123"},
                              content_type="application/json")
        self.assertEqual(r.json(), {"ok": True})
