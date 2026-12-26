"""Directory and SSO groups feeding the local IT groups (docs/access/local-it.md,
"From AD or SSO"): sign-in through each source gives rights at exactly the
mapped sites, and nothing more when a group is missing, renamed or foreign."""
from __future__ import annotations

from types import SimpleNamespace
from unittest import mock

from django.contrib.auth.models import Group, User
from django.core.cache import cache
from rest_framework.test import APITestCase

from api.models import Location, Site
from auth_api import rbac
from auth_api.builtin_groups import ensure_builtin_groups
from auth_api.ldap import DanbyteLDAPBackend
from auth_api.models import (
    IdentityProvider,
    LDAPGroupMapping,
    ObjectPermission,
    SiteAccessGroup,
    SsoGroupMapping,
    UserProfile,
)
from auth_api.sso import resolve_user
from core.models import DeploymentSettings, Organization, Tenant, TenantSettings

SETUP = "/api/rbac/site-access/"
DN = "CN=AD-Site-{},OU=Groups,DC=acme,DC=local"


def _dn(name):
    return DN.format(name)


class _Base(APITestCase):
    def setUp(self):
        cache.clear()
        ensure_builtin_groups()
        org = Organization.objects.create(name="O", slug="o")
        self.tenant = Tenant.objects.create(org=org, name="Acme", slug="acme")
        self.other = Tenant.objects.create(org=org, name="Umbra", slug="umbra")
        self.sites = {
            n: Site.objects.create(tenant=self.tenant, name=n)
            for n in ("North", "South", "West")
        }
        self.other_site = Site.objects.create(tenant=self.other, name="North")
        self.places = {
            n: Location.objects.create(tenant=self.tenant, site=s, name=f"{n} room", slug=f"{n.lower()}-room")
            for n, s in self.sites.items()
        }
        self.admin = User.objects.create_superuser("root", password="x")
        UserProfile.objects.create(user=self.admin).tenants.add(self.tenant, self.other)
        self.login(self.admin)
        r = self.client.post(SETUP, {"sites": "all", "head_office": True}, format="json")
        self.assertEqual(r.status_code, 200, r.content)
        self.group = {
            (row.site.name if row.site else "Head office"): row.group
            for row in SiteAccessGroup.objects.filter(tenant=self.tenant)
            .select_related("group", "site")
        }

    def login(self, user, tenant=None):
        self.client.force_login(user)
        s = self.client.session
        s["current_tenant_id"] = str((tenant or self.tenant).id)
        s.save()

    # What a signed-in person may do, read fresh.
    def edits(self, user):
        cache.clear()
        user = User.objects.get(pk=user.pk)
        qs = rbac.restrict_queryset(
            Location.objects.filter(site__tenant=self.tenant), user, self.tenant,
            "location", "change")
        return {loc.site.name for loc in qs.select_related("site")}

    def views(self, user):
        cache.clear()
        user = User.objects.get(pk=user.pk)
        qs = rbac.restrict_queryset(
            Site.objects.filter(tenant=self.tenant), user, self.tenant, "site", "view")
        return set(qs.values_list("name", flat=True))

    def access_groups(self, user):
        return set(
            User.objects.get(pk=user.pk).groups.filter(site_access__isnull=False)
            .values_list("name", flat=True))


class _Ldap:
    """Sign in through ``DanbyteLDAPBackend`` with the directory mocked: the
    bind returns the account carrying ``group_dns`` as django-auth-ldap does."""

    def ldap_sign_in(self, username, dns):
        def bind(request, username=None, password=None):
            user = User.objects.filter(username=username).first() \
                or User.objects.create_user(username)
            user.ldap_user = SimpleNamespace(group_dns=list(dns))
            return user

        backend = mock.Mock()
        backend.authenticate.side_effect = bind
        with mock.patch("auth_api.ldap._configured_backend", return_value=backend):
            user = DanbyteLDAPBackend().authenticate(None, username=username, password="pw")
        self.assertIsNotNone(user)
        return user


class _Cases:
    """The same promises for every source; ``sign_in`` and ``map`` differ."""

    def test_one_group_gives_its_site_only(self):
        self.map("North-IT", self.group["North"])
        u = self.sign_in("ann", ["North-IT"])
        self.assertEqual(self.access_groups(u), {"North IT"})
        self.assertEqual(self.edits(u), {"North"})

    def test_two_groups_give_both_sites(self):
        self.map("North-IT", self.group["North"])
        self.map("South-IT", self.group["South"])
        u = self.sign_in("bea", ["North-IT", "South-IT", "Unmapped"])
        self.assertEqual(self.edits(u), {"North", "South"})

    def test_head_office_gives_every_site(self):
        self.map("HQ", self.group["Head office"])
        u = self.sign_in("cy", ["HQ"])
        self.assertEqual(self.views(u), {"North", "South", "West"})
        self.assertEqual(self.edits(u), {"North", "South", "West"})

    def test_leaving_the_group_removes_access_at_next_sign_in(self):
        self.map("North-IT", self.group["North"])
        self.map("South-IT", self.group["South"])
        self.sign_in("dee", ["North-IT", "South-IT"])
        u = self.sign_in("dee", ["South-IT"])
        self.assertEqual(self.edits(u), {"South"})
        u = self.sign_in("dee", [])
        self.assertEqual(self.edits(u), set())
        self.assertEqual(self.access_groups(u), set())

    def test_renamed_group_matches_nothing(self):
        self.map("North-IT", self.group["North"])
        self.sign_in("eve", ["North-IT"])
        u = self.sign_in("eve", ["North-IT-Renamed"])
        self.assertEqual(self.access_groups(u), set())
        self.assertEqual(self.edits(u), set())


class _TenantScopedCases:
    """A tenant's own directory or provider: refused once a site group carries a
    grant not limited to this tenant, and never usable from another tenant."""

    def test_widened_site_group_is_refused(self):
        self.map("North-IT", self.group["North"])
        widened = ObjectPermission.objects.create(
            name="wide", object_types=["device"], actions=["view", "change"])
        widened.groups.add(self.group["North"])
        u = self.sign_in("fay", ["North-IT"])
        self.assertEqual(self.access_groups(u), set())
        self.assertEqual(self.edits(u), set())


# ─── LDAP ────────────────────────────────────────────────────────────────────

class DeploymentLdapTests(_Ldap, _Cases, _Base):
    def setUp(self):
        super().setUp()
        dep = DeploymentSettings.load()
        dep.ldap_enabled, dep.ldap_server_uri = True, "ldaps://dc.deploy.local"
        dep.save()

    def map(self, name, group):
        LDAPGroupMapping.objects.create(ldap_group_dn=_dn(name), group=group)

    def sign_in(self, username, names):
        return self.ldap_sign_in(username, [_dn(n).lower() for n in names])

    def test_another_tenants_directory_mapping_is_not_used(self):
        LDAPGroupMapping.objects.create(
            ldap_group_dn=_dn("North-IT"), group=self.group["North"], tenant=self.other)
        u = self.sign_in("gus", ["North-IT"])
        self.assertEqual(self.access_groups(u), set())


def _tenant_directory(tenant):
    ts = TenantSettings.for_tenant(tenant)
    ts.override_ldap, ts.ldap_enabled = True, True
    ts.ldap_server_uri = f"ldaps://dc.{tenant.slug}.local"
    ts.save()


class TenantLdapTests(_Ldap, _Cases, _TenantScopedCases, _Base):
    def setUp(self):
        super().setUp()
        _tenant_directory(self.tenant)

    def map(self, name, group, tenant=None):
        LDAPGroupMapping.objects.create(
            ldap_group_dn=_dn(name), group=group, tenant=tenant or self.tenant)

    def sign_in(self, username, names):
        return self.ldap_sign_in(username, [_dn(n) for n in names])

    def test_another_tenants_directory_never_grants_these_groups(self):
        # Only Umbra's directory answers; its mapping names Acme's group.
        TenantSettings.objects.filter(tenant=self.tenant).update(ldap_enabled=False)
        _tenant_directory(self.other)
        self.map("North-IT", self.group["North"], tenant=self.other)
        u = self.sign_in("hal", ["North-IT"])
        self.assertEqual(self.access_groups(u), set())
        self.assertEqual(self.edits(u), set())

    def test_deployment_mapping_is_not_used_by_a_tenant_directory(self):
        LDAPGroupMapping.objects.create(ldap_group_dn=_dn("North-IT"), group=self.group["North"])
        u = self.sign_in("ivy", ["North-IT"])
        self.assertEqual(self.access_groups(u), set())


# ─── SSO ─────────────────────────────────────────────────────────────────────

class _Sso:
    protocol = "oidc"
    scoped = False

    def setUp(self):
        super().setUp()
        self.provider = self.make_provider("idp", self.tenant if self.scoped else None)

    def make_provider(self, slug, tenant):
        return IdentityProvider.objects.create(
            name=slug, slug=slug, protocol=self.protocol, tenant=tenant,
            jit_provisioning=True, default_tenant=self.tenant if tenant is None else None,
            claim_username="preferred_username", claim_groups="groups")

    def map(self, name, group, provider=None):
        SsoGroupMapping.objects.create(
            provider=provider or self.provider, idp_group=name, group=group)

    def claims(self, username, names):
        c = {"preferred_username": username, "email": f"{username}@acme.example"}
        if names is not None:
            # SAML hands one value as a string, several as a list.
            c["groups"] = names[0] if self.protocol == "saml" and len(names) == 1 else names
        return c

    def sign_in(self, username, names, provider=None):
        return resolve_user(provider or self.provider, self.claims(username, names))

    def test_missing_groups_claim_gives_no_site_group(self):
        self.map("North-IT", self.group["North"])
        self.sign_in("jo", ["North-IT"])
        u = self.sign_in("jo", None)
        self.assertEqual(self.access_groups(u), set())
        self.assertEqual(self.edits(u), set())

    def test_empty_groups_claim_gives_no_site_group(self):
        self.map("North-IT", self.group["North"])
        u = self.sign_in("kim", [])
        self.assertEqual(self.access_groups(u), set())

    def test_value_differs_only_in_case_still_matches(self):
        self.map("North-IT", self.group["North"])
        u = self.sign_in("lu", ["north-it"])
        self.assertEqual(self.edits(u), {"North"})


class DeploymentOidcTests(_Sso, _Cases, _Base):
    pass


class DeploymentSamlTests(_Sso, _Cases, _Base):
    protocol = "saml"


class TenantOidcTests(_Sso, _Cases, _TenantScopedCases, _Base):
    scoped = True

    def test_another_tenants_provider_never_grants_these_groups(self):
        theirs = self.make_provider("umbra-idp", self.other)
        self.map("North-IT", self.group["North"], provider=theirs)
        u = self.sign_in("max", ["North-IT"], provider=theirs)
        self.assertEqual(self.access_groups(u), set())
        self.assertEqual(self.edits(u), set())


class TenantSamlTests(_Sso, _Cases, _TenantScopedCases, _Base):
    protocol = "saml"
    scoped = True


# ─── Managing the mappings from site access ─────────────────────────────────

DIRECTORY = "/api/rbac/site-access/directory/"


class _Endpoint(_Base):
    def setUp(self):
        super().setUp()
        dep = DeploymentSettings.load()
        dep.ldap_enabled, dep.ldap_server_uri = True, "ldaps://dc.deploy.local"
        dep.save()
        _tenant_directory(self.tenant)
        self.idp = IdentityProvider.objects.create(
            name="Entra", slug="entra", protocol="oidc", tenant=None)
        self.acme_idp = IdentityProvider.objects.create(
            name="Acme IdP", slug="acme-idp", protocol="saml", tenant=self.tenant)
        self.umbra_idp = IdentityProvider.objects.create(
            name="Umbra IdP", slug="umbra-idp", protocol="oidc", tenant=self.other)

    def post(self, expect=201, **body):
        r = self.client.post(DIRECTORY, body, format="json")
        self.assertEqual(r.status_code, expect, r.content)
        return r.json()

    def person(self, name, perms=(), tenant=None):
        u = User.objects.create_user(name, password="x")
        UserProfile.objects.create(user=u).tenants.add(self.tenant)
        for types, actions, scoped in perms:
            p = ObjectPermission.objects.create(name=name, object_types=types, actions=actions)
            p.users.add(u)
            if scoped:
                p.tenants.add(scoped)
        return u

    def mappings(self):
        return sorted(
            [("ldap", m.tenant_id, m.ldap_group_dn, m.group.name, m.grants_superuser)
             for m in LDAPGroupMapping.objects.all()]
            + [("sso", str(m.provider_id), m.idp_group, m.group.name, m.grants_superuser)
               for m in SsoGroupMapping.objects.all()], key=str)


class EndpointTests(_Endpoint):
    def test_lists_sources_and_the_sites_groups(self):
        LDAPGroupMapping.objects.create(ldap_group_dn=_dn("North-IT"), group=self.group["North"])
        r = self.client.get(DIRECTORY, {"site": str(self.sites["North"].pk)}).json()
        self.assertEqual([s["name"] for s in r["sources"]],
                         ["Directory", "Acme directory", "Acme IdP", "Entra"])
        self.assertEqual([g["name"] for g in r["groups"]], ["North IT", "Head office"])
        self.assertEqual([m["value"] for m in r["groups"][0]["mappings"]], [_dn("North-IT")])

    def test_unconfigured_sources_are_not_offered(self):
        DeploymentSettings.objects.update(ldap_enabled=False)
        TenantSettings.objects.update(ldap_enabled=False)
        IdentityProvider.objects.update(enabled=False)
        self.assertEqual(self.client.get(DIRECTORY).json()["sources"], [])

    def test_add_and_remove_each_source(self):
        for source, value in (("ldap", _dn("A")), ("tenant_ldap", _dn("B")),
                              (f"sso:{self.idp.pk}", "C"), (f"sso:{self.acme_idp.pk}", "D")):
            made = self.post(source=source, group_id=self.group["North"].pk, value=value)
            self.assertEqual(self.client.delete(f"{DIRECTORY}{made['id']}/").status_code, 204)
        self.assertEqual(self.mappings(), [])

    def test_mapping_then_sign_in(self):
        self.post(source="tenant_ldap", group_id=self.group["South"].pk, value=_dn("South-IT"))
        self.assertEqual(LDAPGroupMapping.objects.get().ldap_group_cn, "AD-Site-South-IT")
        DeploymentSettings.objects.update(ldap_enabled=False)  # else it answers first
        u = _Ldap.ldap_sign_in(self, "nia", [_dn("South-IT")])
        self.assertEqual(self.edits(u), {"South"})

    def test_bad_requests_change_nothing(self):
        before = self.mappings()
        north = self.group["North"].pk
        plain = Group.objects.create(name="Plain")
        other = Site.objects.get(pk=self.other_site.pk)
        self.login(self.admin, self.other)
        self.client.post(SETUP, {"sites": [str(other.pk)]}, format="json")
        theirs = SiteAccessGroup.objects.get(site=other).group
        self.login(self.admin)
        for body, key in [
            ({"source": "nope", "group_id": north, "value": _dn("X")}, "source"),
            ({"source": f"sso:{self.umbra_idp.pk}", "group_id": north, "value": "X"}, "source"),
            ({"source": "ldap", "group_id": plain.pk, "value": _dn("X")}, "group_id"),
            ({"source": "ldap", "group_id": theirs.pk, "value": _dn("X")}, "group_id"),
            ({"source": "ldap", "group_id": str(north), "value": _dn("X")}, "group_id"),
            ({"source": "ldap", "group_id": True, "value": _dn("X")}, "group_id"),
            ({"source": "ldap", "group_id": north, "value": "  "}, "value"),
            ({"source": "ldap", "group_id": north, "value": "North-IT"}, "value"),
            ({"source": "ldap", "group_id": north, "value": _dn("X"),
              "grants_superuser": True}, "grants_superuser"),
        ]:
            self.assertIn(key, self.post(400, **body), body)
        self.assertEqual(self.mappings(), before)

    def test_a_value_maps_to_one_group(self):
        self.post(source="ldap", group_id=self.group["North"].pk, value=_dn("X"))
        r = self.post(400, source="ldap", group_id=self.group["South"].pk, value=_dn("x").lower())
        self.assertIn("North IT", r["value"][0])

    def test_widened_group_refused_for_tenant_sources_only(self):
        wide = ObjectPermission.objects.create(name="w", object_types=["site"], actions=["view"])
        wide.groups.add(self.group["North"])
        north = self.group["North"].pk
        self.post(400, source="tenant_ldap", group_id=north, value=_dn("X"))
        self.post(400, source=f"sso:{self.acme_idp.pk}", group_id=north, value="X")
        self.post(source="ldap", group_id=north, value=_dn("X"))

    def test_superuser_mappings_are_left_alone(self):
        m = LDAPGroupMapping.objects.create(
            ldap_group_dn=_dn("Root"), group=self.group["North"], grants_superuser=True)
        groups = self.client.get(DIRECTORY).json()["groups"]
        self.assertEqual([x for g in groups for x in g["mappings"]], [])
        self.assertEqual(self.client.delete(f"{DIRECTORY}ldap:{m.pk}/").status_code, 404)

    def test_other_tenants_mapping_cannot_be_removed_here(self):
        g = Group.objects.create(name="Elsewhere")
        m = LDAPGroupMapping.objects.create(ldap_group_dn=_dn("E"), group=g, tenant=self.other)
        self.assertEqual(self.client.delete(f"{DIRECTORY}ldap:{m.pk}/").status_code, 404)
        self.assertEqual(self.client.delete(f"{DIRECTORY}bogus/").status_code, 404)
        self.assertTrue(LDAPGroupMapping.objects.filter(pk=m.pk).exists())


class EndpointRightsTests(_Endpoint):
    def test_member_sees_nothing_and_changes_nothing(self):
        m = LDAPGroupMapping.objects.create(ldap_group_dn=_dn("N"), group=self.group["North"])
        self.login(self.person("plain", [(["site"], ["view"], self.tenant)]))
        self.assertEqual(self.client.get(DIRECTORY).json(), {"sources": [], "groups": []})
        self.post(403, source="ldap", group_id=self.group["North"].pk, value=_dn("X"))
        self.assertEqual(self.client.delete(f"{DIRECTORY}ldap:{m.pk}/").status_code, 404)

    def test_tenant_admin_manages_only_the_tenants_directory(self):
        dep = LDAPGroupMapping.objects.create(ldap_group_dn=_dn("N"), group=self.group["North"])
        self.login(self.person("tadmin", [(["*", "user", "group", "site"],
                                           ["view", "add", "change", "delete"], self.tenant)]))
        r = self.client.get(DIRECTORY).json()
        self.assertEqual([s["id"] for s in r["sources"]], ["tenant_ldap"])
        self.assertEqual([x for g in r["groups"] for x in g["mappings"]], [])
        north = self.group["North"].pk
        self.post(400, source="ldap", group_id=north, value=_dn("X"))
        self.post(400, source=f"sso:{self.idp.pk}", group_id=north, value="X")
        self.assertEqual(self.client.delete(f"{DIRECTORY}ldap:{dep.pk}/").status_code, 404)
        self.post(source="tenant_ldap", group_id=north, value=_dn("X"))
        # The same as the directory's own settings endpoint.
        self.assertEqual(self.client.get("/api/ldap-group-mappings/").status_code, 403)
        self.assertEqual(self.client.get("/api/tenant-ldap-group-mappings/").status_code, 200)

    def test_only_viewable_sites(self):
        u = self.person("tadmin", [(["user"], ["view", "change"], self.tenant)])
        p = ObjectPermission.objects.create(name="v", object_types=["site"], actions=["view"])
        p.users.add(u)
        p.tenants.add(self.tenant)
        p.sites.add(self.sites["North"])
        self.login(u)
        r = self.client.get(DIRECTORY).json()
        self.assertEqual([g["name"] for g in r["groups"]], ["North IT", "Head office"])
        self.post(400, source="tenant_ldap", group_id=self.group["South"].pk, value=_dn("X"))
        self.assertEqual(
            self.client.get(DIRECTORY, {"site": str(self.sites["South"].pk)}).status_code, 404)


class SetupColumnTests(_Endpoint):
    def setUp(self):
        super().setUp()
        self.east = Site.objects.create(tenant=self.tenant, name="East")
        Location.objects.create(tenant=self.tenant, site=self.east, name="E", slug="e")

    def run_setup(self, expect=200, **directory):
        r = self.client.post(SETUP, {
            "sites": [str(self.east.pk), str(self.sites["North"].pk)], "head_office": True,
            "directory": directory, **directory.pop("extra", {}),
        }, format="json")
        self.assertEqual(r.status_code, expect, r.content)
        return r.json()

    def test_preview_shows_and_apply_maps_new_and_kept_groups(self):
        LDAPGroupMapping.objects.create(
            ldap_group_dn=_dn("North-IT"), group=self.group["North"], tenant=self.tenant)
        body = {"source": "tenant_ldap", "groups": {
            str(self.east.pk): _dn("East-IT"), str(self.sites["North"].pk): _dn("North-IT"),
            "head_office": _dn("HQ")}}
        before = self.mappings()
        shown = self.run_setup(extra={"preview": True}, **body)
        self.assertEqual(self.mappings(), before)
        self.assertEqual([(g["name"], g["directory"]["action"]) for g in shown["groups"]],
                         [("East IT", "create"), ("North IT", "reuse"), ("Head office", "create")])
        self.run_setup(**body)
        east = SiteAccessGroup.objects.get(site=self.east).group
        self.assertEqual(
            {m.ldap_group_dn: m.group for m in LDAPGroupMapping.objects.filter(tenant=self.tenant)},
            {_dn("East-IT"): east, _dn("North-IT"): self.group["North"],
             _dn("HQ"): self.group["Head office"]})
        DeploymentSettings.objects.update(ldap_enabled=False)
        u = _Ldap.ldap_sign_in(self, "ola", [_dn("East-IT"), _dn("North-IT")])
        self.assertEqual(self.edits(u) & {"East", "North", "South"}, {"East", "North"})

    def test_taken_value_refuses_the_whole_apply(self):
        LDAPGroupMapping.objects.create(ldap_group_dn=_dn("X"), group=self.group["South"])
        before = (self.mappings(), Group.objects.count())
        body = {"source": "ldap", "groups": {str(self.east.pk): _dn("X")}}
        shown = self.run_setup(extra={"preview": True}, **body)
        self.assertEqual(shown["groups"][0]["directory"],
                         {"value": _dn("X"), "action": "taken", "taken_by": "South IT"})
        self.assertIn("directory", self.run_setup(400, **body))
        self.assertEqual((self.mappings(), Group.objects.count()), before)

    def test_bad_directory_is_a_field_error(self):
        for body in ({"source": "nope"}, {"source": "ldap", "groups": {"x": _dn("X")}},
                     {"source": "ldap", "groups": {str(self.sites["South"].pk): _dn("X")}},
                     {"source": "ldap", "groups": {str(self.east.pk): "plain"}},
                     {"source": f"sso:{self.umbra_idp.pk}", "groups": {}}):
            self.assertIn("directory", self.run_setup(400, **body), body)

    def test_blank_values_are_skipped(self):
        r = self.run_setup(source=f"sso:{self.idp.pk}", groups={str(self.east.pk): " "})
        self.assertEqual({g["directory"] for g in r["groups"]}, {None})
        self.assertEqual(self.mappings(), [])
