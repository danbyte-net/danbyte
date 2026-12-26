"""Who may do what is in the change log (audit.access): every write leaves one
entry, no entry holds a secret, and only administrators read them."""
from __future__ import annotations

import json
import re
from unittest import mock

from django.contrib.auth import get_user_model
from django.contrib.auth.models import Group
from django.core import mail
from django.db import connection
from django.test import TestCase
from django.test.utils import CaptureQueriesContext
from django.utils import timezone
from rest_framework.test import APIClient, APITestCase

from api.models import Site
from auth_api.models import (
    ApiToken,
    GroupProfile,
    IdentityProvider,
    LDAPGroupMapping,
    ObjectPermission,
    SsoGroupMapping,
    UserProfile,
)
from auth_api.proof_testing import ProvedClient
from core.models import DeploymentSettings, Organization, Tenant, TenantSettings

from . import access, upgrades
from .context import by_the_system
from .models import ChangeLogEntry
from .retention import prune

User = get_user_model()
PASSWORD = "Correct-Horse-77-battery"
SECRET = "sup3r-cl1ent-s3cret"


def entries(**kw):
    return ChangeLogEntry.objects.filter(**kw).order_by("timestamp")


class Base(APITestCase):
    def setUp(self):
        org = Organization.objects.create(name="O", slug="o")
        self.a = Tenant.objects.create(org=org, name="Alpha", slug="alpha")
        self.b = Tenant.objects.create(org=org, name="Beta", slug="beta")
        self.site = Site.objects.create(tenant=self.a, name="Aarhus")
        self.b_site = Site.objects.create(tenant=self.b, name="Bergen")
        self.root = User.objects.create_superuser("root", "root@example.com", PASSWORD)
        self.person(self.root, self.a, self.b)
        self.bob = self.person(User.objects.create_user("bob", "bob@example.com", PASSWORD), self.a)
        self.bea = self.person(User.objects.create_user("bea", "bea@example.com", PASSWORD), self.b)
        # Administers Alpha, and nothing else.
        self.adam = self.person(
            User.objects.create_user("adam", "adam@example.com", PASSWORD), self.a)
        # Naming the access types and a tenant makes a tenant administrator.
        self.permission("alpha admin", [self.a], ["*", "user", "group", "objectpermission"],
                        ["view", "add", "change", "delete"], users=[self.adam])
        self.ops = Group.objects.create(name="Alpha ops")
        self.permission("alpha ops", [self.a], ["device"], ["view"], groups=[self.ops])
        self.theirs = Group.objects.create(name="Beta secret project")
        self.permission("beta", [self.b], ["device"], ["view"], groups=[self.theirs])
        ChangeLogEntry.objects.all().delete()
        self.as_(self.root)

    def person(self, user, *tenants):
        UserProfile.objects.create(user=user, role="custom").tenants.set(tenants)
        return user

    def permission(self, name, tenants, types, actions, users=(), groups=(), sites=()):
        p = ObjectPermission.objects.create(name=name, object_types=types, actions=actions)
        p.tenants.set(tenants)
        p.users.set(users)
        p.groups.set(groups)
        p.sites.set(sites)
        return p

    def as_(self, user, tenant=None):
        self.client = ProvedClient()
        self.client.force_login(user)
        s = self.client.session
        s["current_tenant_id"] = str((tenant or self.a).pk)
        s.save()

    def send(self, method, path, body=None, status=None):
        r = getattr(self.client, method)(path, body or {}, format="json")
        if status is None:
            self.assertLess(r.status_code, 300, r.content)
        else:
            self.assertEqual(r.status_code, status, r.content)
        return r.json() if r.content else None

    def one(self, **kw):
        found = list(entries(access=True, **kw))
        self.assertEqual(len(found), 1, [(e.object_type, e.action, e.changes) for e in found])
        return found[0]

    def read(self, **params):
        r = self.client.get("/api/changelog/", {"access": "1", **params})
        self.assertEqual(r.status_code, 200, r.content)
        return r.json()["results"]


class WhatIsLoggedTests(Base):
    def test_one_entry_for_all_a_form_does(self):
        made = self.send("post", "/api/users/", {
            "username": "carl", "email": "carl@example.com", "password": PASSWORD,
            "group_ids": [self.ops.pk], "tenant_ids": [str(self.a.pk)],
            "set_require_mfa": True})
        e = self.one()
        self.assertEqual((e.action, e.object_type, e.object_repr, e.user, e.via),
                         ("create", "auth.user", "carl", self.root, "ui"))
        self.assertEqual([g["n"] for g in e.post_change["groups"]], ["Alpha ops"])
        self.assertTrue(e.post_change["two_step_required"])

        self.send("patch", f"/api/users/{made['id']}/", {
            "first_name": "Carl", "is_active": False, "is_superuser": True,
            "group_ids": [], "tenant_ids": [str(self.b.pk)], "password": PASSWORD + "2"})
        e = self.one(action="update")
        self.assertEqual(set(e.changes), {
            "first_name", "is_active", "is_superuser", "groups", "tenants", "password"})
        self.assertEqual(e.changes["password"], {"old": "", "new": "changed"})
        self.assertEqual(e.changes["groups"]["old"][0]["n"], "Alpha ops")
        self.assertIsNone(e.changes["groups"]["new"])

        self.send("delete", f"/api/users/{made['id']}/")
        self.assertEqual(self.one(action="delete").pre_change["email"], "carl@example.com")

    def test_an_invite_and_a_reset_link(self):
        made = self.send("post", "/api/users/", {
            "username": "carl", "email": "carl@example.com", "send_invite": True})
        self.assertEqual(self.one().changes,
                         {"link_to_choose_a_password": {"old": None, "new": "sent"}})
        self.send("post", f"/api/users/{made['id']}/send-reset/")
        self.one(action="update")
        link = re.search(r"uid=([^&\s]+)&token=([^\s\"&]+)", mail.outbox[0].body)
        self.client.logout()
        self.send("post", "/api/auth/set-password/", {
            "uid": link[1], "token": link[2], "password": PASSWORD})
        e = entries(access=True).last()
        self.assertEqual((e.user_name, e.changes["password"]["new"]), ("carl", "changed"))
        self.assertIn("emailed link", e.cause)

    def test_nothing_changed_nothing_written(self):
        r = self.client.get(f"/api/users/{self.bob.pk}/").json()
        self.send("patch", f"/api/users/{self.bob.pk}/", {
            "username": r["username"], "email": r["email"],
            "tenant_ids": [str(self.a.pk)], "group_ids": []})
        p = ObjectPermission.objects.get(name="alpha ops")
        self.send("patch", f"/api/object-permissions/{p.pk}/", {
            "actions": ["view"], "group_ids": [self.ops.pk], "tenant_ids": [str(self.a.pk)]})
        self.assertFalse(entries(access=True).exists())

    def test_a_group_and_its_members(self):
        self.send("patch", f"/api/groups/{self.ops.pk}/", {
            "name": "Alpha night ops", "set_description": "Nights"})
        self.assertEqual(set(self.one().changes), {"name", "description"})
        self.send("patch", f"/api/users/{self.bob.pk}/", {"group_ids": [self.ops.pk]})
        joined = self.one(object_type="auth.user")
        # On the group's page too, without a second entry.
        page = self.client.get(
            f"/api/changelog/?object_type=auth.group&object_id={self.ops.pk}").json()
        self.assertEqual({r["id"] for r in page["results"]},
                         {str(e.pk) for e in entries(access=True)})
        self.assertIn(str(joined.pk), {r["id"] for r in page["results"]})
        # From the group's side it is the same entry.
        self.ops.user_set.remove(self.bob)
        self.assertEqual(entries(object_type="auth.user").last().changes["groups"]["old"][0]["n"],
                         "Alpha night ops")
        self.ops.user_set.add(self.bob)
        self.send("delete", f"/api/groups/{self.ops.pk}/")
        self.assertEqual(self.one(action="delete").pre_change["members"][0]["n"], "bob")

    def test_a_permission_in_words(self):
        p = self.permission("sites", [self.a], ["device"], ["view"], groups=[self.ops])
        ChangeLogEntry.objects.all().delete()
        self.send("patch", f"/api/object-permissions/{p.pk}/", {
            "object_types": ["*"], "actions": ["view", "delete"],
            "site_ids": [str(self.site.pk)], "user_ids": [self.bob.pk]})
        row = self.read()[0]
        self.assertEqual(row["changes"], {
            "object_types": {"old": ["Devices"], "new": ["Every type"]},
            "actions": {"old": None, "new": ["delete"]},
            "sites": {"old": None, "new": ["Aarhus"]},
            "users": {"old": None, "new": ["bob"]},
        })
        for kind, pk in (("auth.user", self.bob.pk), ("auth.group", self.ops.pk)):
            page = self.client.get(f"/api/changelog/?object_type={kind}&object_id={pk}").json()
            self.assertEqual(page["count"], 1, kind)

    def test_a_limit_with_several_ways(self):
        p = ObjectPermission.objects.get(name="alpha ops")
        self.send("patch", f"/api/object-permissions/{p.pk}/", {
            "constraints": [{"name": "a"}, {"name": "b"}]})
        self.assertEqual(self.read()[0]["changes"], {
            "constraints": {"old": None, "new": [{"name": "a"}, {"name": "b"}]}})

    def test_bulk(self):
        ids = [self.bob.pk, self.bea.pk]
        self.send("post", "/api/users/bulk-update/", {"ids": ids, "fields": {"is_active": False}})
        self.assertEqual(entries(access=True, action="update").count(), 2)
        self.assertEqual(entries(access=True).first().changes,
                         {"is_active": {"old": True, "new": False}})
        self.send("post", "/api/users/bulk-delete/", {"ids": ids})
        self.assertEqual(entries(access=True, action="delete").count(), 2)
        self.assertEqual(ChangeLogEntry.objects.count(), 4)

    def test_tokens(self):
        made = self.send("post", "/api/api-tokens/", {
            "name": "awx", "tenant_id": str(self.a.pk), "scope": "propose"})
        e = self.one()
        self.assertEqual(e.object_repr, f"awx ({made['prefix']}…)")
        self.assertEqual(e.post_change["access"], "Propose only")
        self.assertNotIn(made["key"], json.dumps([e.post_change, e.object_repr]))
        t = ApiToken.objects.get()
        t.last_used_at = timezone.now()
        t.save(update_fields=["last_used_at"])
        self.send("delete", f"/api/api-tokens/{made['id']}/")
        self.assertEqual(entries(access=True).count(), 2)

    def test_a_script_run_leaves_no_token_entries(self):
        t = ApiToken.objects.create(user=self.bob, tenant=self.a, name="run", kind="run",
                                    key_hash="x", prefix="dbt")
        t.delete()
        self.assertFalse(entries(access=True).exists())

    def test_deleting_a_user_says_what_went_with_them(self):
        ApiToken.objects.create(user=self.bob, tenant=self.a, name="awx", key_hash="x",
                                prefix="dbt")
        ChangeLogEntry.objects.all().delete()
        self.send("delete", f"/api/users/{self.bob.pk}/")
        self.assertEqual(sorted(entries(access=True).values_list("object_type", "action")),
                         [("auth.user", "delete"), ("auth_api.apitoken", "delete")])

    def test_two_step(self):
        import pyotp

        self.as_(self.bob)
        secret = self.send("post", "/api/auth/mfa/totp/setup/")["secret"]
        self.assertFalse(entries(access=True).exists())
        self.send("post", "/api/auth/mfa/totp/confirm/", {"code": pyotp.TOTP(secret).now()})
        self.assertEqual(self.one().changes, {"two_step_app": {"old": False, "new": True}})
        self.send("post", "/api/auth/mfa/totp/disable/")
        self.assertEqual(entries(access=True).last().changes,
                         {"two_step_app": {"old": True, "new": False}})
        self.assertNotIn(secret, dump())

    def test_the_tools_that_make_several(self):
        self.send("post", "/api/rbac/site-role/", {
            "role": "editor", "site_ids": [str(self.site.pk)], "user_ids": [self.bob.pk]})
        made = entries(access=True, action="create", object_type="auth_api.objectpermission")
        self.assertEqual(made.count(), entries(access=True).count())
        self.assertEqual({u["n"] for e in made for u in e.post_change["users"]}, {"bob"})
        ChangeLogEntry.objects.all().delete()
        self.send("post", "/api/rbac/site-access/", {
            "mode": "local", "sites": [str(self.site.pk)], "see": "own"})
        self.assertEqual(entries(object_type="auth.group", access=True).count(), 1)
        self.assertGreaterEqual(
            entries(object_type="auth_api.objectpermission", access=True).count(), 2)

    def test_a_rolled_back_change_leaves_nothing(self):
        from django.db import transaction

        with self.assertRaises(ZeroDivisionError), transaction.atomic():
            self.bob.groups.add(self.ops)
            1 / 0  # noqa: B018
        self.assertFalse(entries(access=True).exists())
        self.bob.groups.add(self.ops)
        self.one()

    def test_nobody_edits_or_deletes_an_entry(self):
        self.bob.groups.add(self.ops)
        e = self.one()
        for method in ("put", "patch", "delete"):
            self.send(method, f"/api/changelog/{e.pk}/", status=405)
        with self.assertRaises(TypeError):
            e.delete()
        e.user_name = "somebody else"
        with self.assertRaises(TypeError):
            e.save()
        # Nor can anything write a second one beside it.
        with self.assertRaises(TypeError):
            ChangeLogEntry.objects.create(
                object_type="auth.user", object_label="User", object_id="1", action="update")
        self.site.delete()
        self.a.delete()
        self.assertTrue(entries(pk=e.pk).exists(), "outlives the tenant it was about")


class SignInTests(Base):
    """People moved between groups by a directory or a provider."""

    def test_the_first_and_the_next_sign_in(self):
        from auth_api.sso import resolve_user

        provider = IdentityProvider.objects.create(
            name="Entra", slug="entra", protocol="oidc", default_tenant=self.a)
        SsoGroupMapping.objects.create(provider=provider, idp_group="ops", group=self.ops)
        ChangeLogEntry.objects.all().delete()
        claims = {"sub": "1", "preferred_username": "eva", "email": "eva@example.com",
                  "groups": ["ops"]}
        with access.together():
            user = resolve_user(provider, claims)
        e = self.one()
        self.assertEqual((e.action, e.user, e.via, e.cause),
                         ("create", None, "system", "Sign-in through Entra"))
        self.assertEqual(e.post_change["identity_provider"], "Entra")
        self.assertNotIn("password", e.changes)

        with access.together():
            resolve_user(provider, claims)
        self.one()

        with access.together():
            resolve_user(provider, {**claims, "groups": []})
        gone = entries(access=True).last()
        self.assertEqual(gone.changes["groups"]["old"][0]["n"], "Alpha ops")
        self.assertEqual(gone.object_id, str(user.pk))

    def test_the_directory(self):
        from auth_api.ldap import mark_ldap_user, sync_user_groups

        LDAPGroupMapping.objects.create(ldap_group_dn="cn=ops", group=self.ops)
        mark_ldap_user(self.bob)
        ChangeLogEntry.objects.all().delete()
        with access.together(), by_the_system("Sign-in through the directory"):
            sync_user_groups(self.bob, ["cn=ops"])
        self.assertEqual(self.one().cause, "Sign-in through the directory")
        with access.together(), CaptureQueriesContext(connection) as q:
            sync_user_groups(self.bob, ["cn=ops"])
        self.one()
        self.assertFalse([c for c in q if "changelogentry" in c["sql"]])

    def test_a_sign_in_that_renews_the_hash(self):
        from django.contrib.auth.hashers import make_password

        User.objects.filter(pk=self.bob.pk).update(
            password=make_password(PASSWORD, hasher="pbkdf2_sha1"))
        client = APIClient()
        r = client.post("/api/auth/login/", {"username": "bob", "password": PASSWORD},
                        format="json")
        self.assertEqual(r.status_code, 200, r.content)
        self.assertFalse(entries(access=True).exists())


class WhoReadsTests(Base):
    def names(self, rows):
        return json.dumps(rows)

    def test_a_tenant_administrator_reads_what_concerns_the_tenant(self):
        self.bob.groups.add(self.ops)
        self.bea.groups.add(self.theirs)
        self.bea.is_active = False
        self.bea.save()
        self.theirs.name = "Beta other project"
        self.theirs.save()
        self.permission("both", [self.a, self.b], ["device"], ["view"],
                        users=[self.bob], sites=[self.site, self.b_site])
        self.as_(self.adam)
        rows = self.read()
        self.assertEqual({r["object_repr"] for r in rows}, {"bob", "both"})
        said = self.names([self.client.get(f"/api/changelog/{r['id']}/").json() for r in rows])
        for name in ("Beta", '"bea"', "Bergen"):
            self.assertNotIn(name, said)
        self.assertIn("1 outside this tenant", said)
        self.assertIn("Aarhus", said)
        hidden = entries(object_repr="bea").first()
        self.send("get", f"/api/changelog/{hidden.pk}/", status=404)
        self.assertEqual(self.client.get(
            f"/api/changelog/?object_type=auth.user&object_id={self.bea.pk}").json()["count"], 0)

        self.as_(self.root)
        self.assertIn("bea", {r["object_repr"] for r in self.read()})
        self.assertIn("Beta other project", {r["object_repr"] for r in self.read()})

    def test_a_group_given_rights_here_is_our_concern(self):
        p = ObjectPermission.objects.get(name="beta")
        p.tenants.add(self.a)
        self.as_(self.adam)
        self.assertEqual([r["object_repr"] for r in self.read()], ["beta"])
        # A user of another tenant who joins a group with rights here.
        self.bea.groups.add(self.ops)
        self.assertIn("bea", {r["object_repr"] for r in self.read()})

    def test_the_permissions_of_a_deleted_account(self):
        for name, where in (("ours", [self.a]), ("theirs", [self.b]), ("shared", [self.a, self.b]),
                            ("for all", [])):
            self.permission(name, where, ["device"], ["view"], users=[self.bob])
        self.bob.delete()
        e = self.one(action="delete")
        self.as_(self.adam)
        seen = self.client.get(f"/api/changelog/{e.pk}/").json()["pre_change"]["permissions"]
        self.assertEqual(seen, ["for all", "ours", "shared", "1 outside this tenant"])
        self.as_(self.root)
        seen = self.client.get(f"/api/changelog/{e.pk}/").json()["pre_change"]["permissions"]
        self.assertEqual(seen, ["for all", "ours", "shared", "theirs"])

    def test_the_permissions_of_an_account_deleted_earlier(self):
        """Older entries hold the names alone."""
        self.permission("ours", [self.a], ["device"], ["view"])
        self.permission("theirs", [self.b], ["device"], ["view"])
        self.bob.delete()
        e = self.one(action="delete")
        names = ["gone since", "ours", "theirs"]
        ChangeLogEntry.objects.filter(pk=e.pk).update(
            pre_change={**e.pre_change, "permissions": names})
        self.as_(self.adam)
        seen = self.client.get(f"/api/changelog/{e.pk}/").json()["pre_change"]["permissions"]
        self.assertEqual(seen, ["ours", "2 outside this tenant"])
        self.as_(self.root)
        seen = self.client.get(f"/api/changelog/{e.pk}/").json()["pre_change"]["permissions"]
        self.assertEqual(seen, names)

    def test_nobody_else(self):
        self.bob.groups.add(self.ops)
        self.permission("views users", [self.a], ["*", "user", "group", "objectpermission"],
                        ["view"], users=[self.bea])
        self.bea.profile.tenants.add(self.a)
        for user in (self.bob, self.bea):
            self.as_(user)
            self.assertEqual(self.read(), [])
            self.assertEqual(self.client.get(
                f"/api/changelog/?object_type=auth.user&object_id={self.bob.pk}"
            ).json()["count"], 0)
            self.assertNotIn("auth.", self.client.get("/api/changelog/").content.decode())

    def test_separation_and_approval_are_about_access(self):
        from planning.models import ApprovalRule

        ts = TenantSettings.objects.create(tenant=self.a)
        ts.people_visibility = "site"
        ts.save()
        ts.date_format = "DD.MM.YYYY"
        ts.save()
        d = DeploymentSettings.load()
        d.ldap_server_uri = "ldaps://dc.example.com"
        d.save()
        ApprovalRule.objects.create(tenant=self.a, technical=2)
        self.assertEqual(entries(access=True).count(), 3)
        self.as_(self.adam)
        self.assertEqual({r["object_type"] for r in self.read()},
                         {"core.tenantsettings", "planning.approvalrule"})

    def test_the_settings_exist(self):
        have = {f.name for m in (TenantSettings, DeploymentSettings) for f in m._meta.fields}
        self.assertEqual(access.SETTINGS - have, set())

    def test_no_webhook_hears_of_it(self):
        from integrations.models import Webhook

        Webhook.objects.create(tenant=self.a, name="all", payload_url="https://example.com",
                               object_types=[], on_delete=True)
        with mock.patch("integrations.webhooks._enqueue") as sent, (
                self.captureOnCommitCallbacks(execute=True)):
            self.bob.groups.add(self.ops)
            self.send("post", "/api/api-tokens/", {"name": "n", "tenant_id": str(self.a.pk)})
            self.permission("p", [self.a], ["device"], ["view"], users=[self.bob])
        sent.assert_not_called()
        self.assertEqual(entries(access=True).count(), 5)

    def test_a_long_page_costs_no_more(self):
        self.as_(self.adam)
        counts = []
        for n in (2, 40):
            for _ in range(n):
                self.bob.is_active = not self.bob.is_active
                self.bob.save()
                self.bob.groups.set([] if self.bob.groups.exists() else [self.ops])
            with CaptureQueriesContext(connection) as q:
                self.read(page_size="100")
            counts.append(len(q))
        self.assertLessEqual(counts[1], counts[0] + 2)


class KeptTests(Base):
    def test_they_stay_longer(self):
        d = DeploymentSettings.load()
        self.assertEqual(d.access_log_retention_days, 1825)
        self.bob.groups.add(self.ops)
        Site.objects.create(tenant=self.a, name="Old")
        ChangeLogEntry.objects.update(timestamp=timezone.now() - timezone.timedelta(days=1000))
        self.assertEqual(prune()["deleted"], 1)
        self.one()
        d.changelog_retention_days = 0
        d.save()
        self.assertEqual(prune()["access_retention_days"], 0)
        # Never less than the others.
        d.changelog_retention_days, d.access_log_retention_days = 2000, 10
        d.save()
        ChangeLogEntry.objects.filter(object_type__startswith="core.").delete()
        self.assertEqual((prune()["access_retention_days"], prune()["deleted"]), (2000, 0))
        ChangeLogEntry.objects.update(timestamp=timezone.now() - timezone.timedelta(days=2001))
        prune()
        self.assertFalse(entries(access=True).exists())

    def test_an_upgrade_is_logged(self):
        upgrades.before(None)
        # As a migration writes: no signals.
        ObjectPermission.objects.filter(name="alpha ops").update(actions=["view", "merge"])
        Group.objects.bulk_create([Group(name="New built-in")])
        upgrades.after(None)
        e = self.one(object_type="auth_api.objectpermission")
        self.assertEqual(e.changes, {"actions": {"old": None, "new": ["merge"]}})
        self.assertTrue(e.cause.startswith("Upgrade to"))
        self.assertEqual((e.user, e.via), (None, "system"))
        self.assertEqual(self.one(object_type="auth.group").action, "create")
        upgrades.before(None)
        upgrades.after(None)
        self.assertEqual(entries(access=True).count(), 2)


# ─── Every write, and no secret ──────────────────────────────────────────────


def dump() -> str:
    """Everything the change log holds, as text."""
    with connection.cursor() as c:
        c.execute("SELECT coalesce(string_agg(t::text, E'\\n'), '') FROM audit_changelogentry t")
        return c.fetchone()[0]


class EveryWriteTests(Base):
    """Walks each write of the endpoints for accounts and rights. One that is
    not listed in ``WRITES`` fails the test: say what it sends, so that it is
    seen to leave its entry."""

    maxDiff = None

    def setUp(self):
        super().setUp()
        self.provider = IdentityProvider.objects.create(
            name="Entra", slug="entra", protocol="oidc", oidc_issuer="https://idp.example.com")
        self.sso = SsoGroupMapping.objects.create(
            provider=self.provider, idp_group="ops", group=self.ops)
        self.ldap = LDAPGroupMapping.objects.create(ldap_group_dn="cn=ops", group=self.ops)
        self.tldap = LDAPGroupMapping.objects.create(
            ldap_group_dn="cn=tops", group=self.ops, tenant=self.a)
        self.token = ApiToken.objects.create(
            user=self.root, tenant=self.a, name="old", key_hash="0" * 64, prefix="dbt_old")
        self.perm = ObjectPermission.objects.get(name="alpha ops")
        self.bob.profile.avatar = "avatars/x.webp"
        self.bob.profile.save()
        GroupProfile.objects.create(group=self.ops)
        ChangeLogEntry.objects.all().delete()

    def writes(self):
        a = str(self.a.pk)
        user, group, perm = self.bob.pk, self.ops.pk, self.perm.pk
        return {
            ("UserViewSet", "create"): ("post", "/api/users/", {
                "username": "new", "password": PASSWORD}),
            ("UserViewSet", "update"): ("put", f"/api/users/{user}/", {
                "username": "bobby", "password": PASSWORD + "9"}),
            ("UserViewSet", "partial_update"): ("patch", f"/api/users/{user}/", {
                "password": PASSWORD + "8"}),
            ("UserViewSet", "destroy"): ("delete", f"/api/users/{user}/", {}),
            ("UserViewSet", "bulk_update"): ("post", "/api/users/bulk-update/", {
                "ids": [user], "fields": {"is_active": False}}),
            ("UserViewSet", "bulk_delete"): ("post", "/api/users/bulk-delete/", {"ids": [user]}),
            ("UserViewSet", "remove_avatar"): ("delete", f"/api/users/{user}/avatar/", {}),
            ("UserViewSet", "send_reset"): ("post", f"/api/users/{user}/send-reset/", {}),
            ("GroupViewSet", "create"): ("post", "/api/groups/", {"name": "New"}),
            ("GroupViewSet", "update"): ("put", f"/api/groups/{group}/", {"name": "Other"}),
            ("GroupViewSet", "partial_update"): ("patch", f"/api/groups/{group}/", {
                "set_description": "Said"}),
            ("GroupViewSet", "destroy"): ("delete", f"/api/groups/{group}/", {}),
            ("GroupViewSet", "bulk_delete"): ("post", "/api/groups/bulk-delete/", {
                "ids": [group]}),
            ("ObjectPermissionViewSet", "create"): ("post", "/api/object-permissions/", {
                "name": "New", "object_types": ["device"], "actions": ["view"],
                "tenant_ids": [a]}),
            ("ObjectPermissionViewSet", "update"): ("put", f"/api/object-permissions/{perm}/", {
                "name": "Other", "object_types": ["site"], "actions": ["view"]}),
            ("ObjectPermissionViewSet", "partial_update"): (
                "patch", f"/api/object-permissions/{perm}/", {"enabled": False}),
            ("ObjectPermissionViewSet", "destroy"): (
                "delete", f"/api/object-permissions/{perm}/", {}),
            ("ObjectPermissionViewSet", "bulk_update"): (
                "post", "/api/object-permissions/bulk-update/", {
                    "ids": [str(perm)], "fields": {"enabled": False}}),
            ("ObjectPermissionViewSet", "bulk_delete"): (
                "post", "/api/object-permissions/bulk-delete/", {"ids": [str(perm)]}),
            ("ApiTokenViewSet", "create"): ("post", "/api/api-tokens/", {
                "name": "New", "tenant_id": a}),
            ("ApiTokenViewSet", "destroy"): (
                "delete", f"/api/api-tokens/{self.token.pk}/", {}),
            ("ApiTokenViewSet", "stored_secrets"): (
                "post", f"/api/api-tokens/{self.token.pk}/stored-secrets/", {"allow": True}),
            ("IdentityProviderViewSet", "create"): ("post", "/api/identity-providers/", {
                "name": "Okta", "slug": "okta", "protocol": "oidc",
                "oidc_issuer": "https://okta.example.com", "client_secret": SECRET}),
            ("IdentityProviderViewSet", "update"): (
                "put", f"/api/identity-providers/{self.provider.pk}/", {
                    "name": "Entra 2", "slug": "entra", "protocol": "oidc",
                    "oidc_issuer": "https://idp.example.com", "client_secret": SECRET}),
            ("IdentityProviderViewSet", "partial_update"): (
                "patch", f"/api/identity-providers/{self.provider.pk}/", {
                    "client_secret": SECRET}),
            ("IdentityProviderViewSet", "destroy"): (
                "delete", f"/api/identity-providers/{self.provider.pk}/", {}),
            ("SsoGroupMappingViewSet", "create"): ("post", "/api/sso-group-mappings/", {
                "provider": str(self.provider.pk), "idp_group": "net", "group": group}),
            ("SsoGroupMappingViewSet", "update"): (
                "put", f"/api/sso-group-mappings/{self.sso.pk}/", {
                    "provider": str(self.provider.pk), "idp_group": "net", "group": group}),
            ("SsoGroupMappingViewSet", "partial_update"): (
                "patch", f"/api/sso-group-mappings/{self.sso.pk}/", {"idp_group": "x"}),
            ("SsoGroupMappingViewSet", "destroy"): (
                "delete", f"/api/sso-group-mappings/{self.sso.pk}/", {}),
            **self.mapping("LDAPGroupMappingViewSet", "ldap-group-mappings", self.ldap),
            **self.mapping("TenantLDAPGroupMappingViewSet", "tenant-ldap-group-mappings",
                           self.tldap),
            ("create_site_role", None): ("post", "/api/rbac/site-role/", {
                "role": "viewer", "site_ids": [str(self.site.pk)], "user_ids": [user]}),
            ("site_access", None): ("post", "/api/rbac/site-access/", {
                "mode": "local", "sites": [str(self.site.pk)]}),
            ("ldap_settings", None): ("put", "/api/deployment/ldap/", {
                "ldap_server_uri": "ldaps://dc.example.com", "ldap_bind_password": SECRET}),
            ("tenant_ldap_settings", None): ("put", "/api/tenant-settings/ldap/", {
                "override_ldap": True, "ldap_server_uri": "ldaps://dc.example.com",
                "ldap_bind_password": SECRET}),
        }

    def mapping(self, view, path, row):
        body = {"ldap_group_dn": "cn=new", "group": self.ops.pk, "group_id": self.ops.pk}
        return {
            (view, "create"): ("post", f"/api/{path}/", body),
            (view, "update"): ("put", f"/api/{path}/{row.pk}/", body),
            (view, "partial_update"): ("patch", f"/api/{path}/{row.pk}/", {
                "ldap_group_dn": "cn=other"}),
            (view, "destroy"): ("delete", f"/api/{path}/{row.pk}/", {}),
        }

    #: Writes of the same endpoints that change nobody's rights.
    NOT_ACCESS = frozenset({
        "ldap_test", "ldap_test_login", "tenant_ldap_test", "tenant_ldap_test_login",
        "MyAvatar", "setup_state", "setup_complete", "setup_checklist_dismiss",
        # The mappings of the set-up, over the rows the mapping endpoints write.
        "site_access_directory", "site_access_directory_mapping",
        "UserPreferenceView",
    })

    def endpoints(self):
        """Every write of the endpoints whose rows are logged here, and of the
        plain views beside them."""
        from auth_api.tests_people_sweep import api_routes

        found = set()
        for route, callback in api_routes():
            cls = getattr(callback, "cls", None)
            if cls is None or "format" in route:
                continue
            model = getattr(getattr(cls, "queryset", None), "model", None) or getattr(
                getattr(getattr(cls, "serializer_class", None), "Meta", None), "model", None)
            if model is not None and model._meta.label_lower in access.TYPES:
                found |= {(cls.__name__, a) for m, a in callback.actions.items()
                          if m not in ("get", "head") and m in cls.http_method_names}
            elif model is None and re.search(r"/ldap|rbac/|/sso|/setup|mfa", route):
                if any(hasattr(cls, m) for m in ("post", "put", "patch", "delete")):
                    found.add((cls.__name__, None))
        return {f for f in found if f[0] not in self.NOT_ACCESS}

    def test_every_write_is_listed(self):
        self.assertEqual(self.endpoints() - set(self.writes()), set())

    def test_each_write_leaves_its_entry_and_no_secret(self):
        from django.db import transaction

        class Undo(Exception):
            pass

        for (view, action), (method, path, body) in self.writes().items():
            with self.subTest(view=view, action=action):
                try:
                    with transaction.atomic():
                        self.send(method, path, body)
                        mine = entries(access=True)
                        self.assertTrue(mine.exists(), "left no entry")
                        self.assertEqual(set(mine.values_list("user_name", flat=True)), {"root"})
                        said = dump()
                        for secret in (PASSWORD, SECRET, "pbkdf2_", "md5$", "argon2", "0" * 64):
                            self.assertNotIn(secret, said)
                        for key in ApiToken.objects.values_list("key_hash", flat=True):
                            self.assertNotIn(key, said)
                        # And it can be read, whole.
                        for e in mine:
                            r = self.client.get(f"/api/changelog/{e.pk}/")
                            self.assertEqual(r.status_code, 200, r.content)
                        raise Undo
                except Undo:
                    pass

    def test_every_field_of_a_form(self):
        """Each field that can be written is seen to change something."""
        a = [str(self.a.pk), str(self.b.pk)]
        forms = {
            f"/api/users/{self.bob.pk}/": {
                "username": "bobby", "email": "x@example.com", "send_invite": True,
                "first_name": "B",
                "last_name": "B", "is_active": False, "is_superuser": True, "is_staff": True,
                "password": PASSWORD + "7", "group_ids": [self.ops.pk],
                "tenant_ids": a, "set_auth_source": "ldap", "set_require_mfa": True},
            f"/api/groups/{self.ops.pk}/": {"name": "Other", "set_description": "Said"},
            f"/api/object-permissions/{self.perm.pk}/": {
                "name": "Other", "description": "Said", "enabled": False,
                "object_types": ["site"], "actions": ["change"],
                "constraints": {"name": "x"}, "group_ids": [], "user_ids": [self.bob.pk],
                "tenant_ids": a, "site_ids": [str(self.site.pk)]},
        }
        from auth_api.api import GroupSerializer, ObjectPermissionSerializer, UserSerializer

        # Only while a user or group is made; a group's start page is logged as
        # a row of its own.
        apart = {"site_role", "start_dashboard"}
        for (path, fields), cls in zip(
                forms.items(), (UserSerializer, GroupSerializer, ObjectPermissionSerializer),
                strict=True):
            writable = {n for n, f in cls().fields.items() if not f.read_only} - apart
            self.assertEqual(writable, set(fields), "a new field: give it a value here")
            for name, value in fields.items():
                with self.subTest(path=path, field=name):
                    ChangeLogEntry.objects.all().delete()
                    self.send("patch", path, {name: value})
                    self.assertEqual(len(self.one().changes), 1)


class MigrationTests(TestCase):
    def test_a_new_installation_is_no_upgrade(self):
        # A kept test database can hold what other tests left.
        ChangeLogEntry.objects.all().delete()
        with mock.patch.object(upgrades, "_read", return_value=None):
            upgrades.before(None)
        upgrades.after(None)
        self.assertFalse(entries(access=True).exists())
