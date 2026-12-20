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

    def test_head_office_sees_every_site_and_edits_none(self):
        self.map("HQ", self.group["Head office"])
        u = self.sign_in("cy", ["HQ"])
        self.assertEqual(self.views(u), {"North", "South", "West"})
        self.assertEqual(self.edits(u), set())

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
