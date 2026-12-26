"""Logins that belong to one person (monitoring.personal_logins): saving,
who can reach one, what a store keeps, and what locks them."""
from __future__ import annotations

import datetime
import json
from unittest import mock

import asyncssh
from django.contrib.auth.models import User
from django.core.management import call_command
from django.utils import timezone
from rest_framework.test import APIClient, APITestCase

from api.models import DeviceRole, Site
from audit.models import ChangeAction, ChangeLogEntry
from auth_api.models import ApiToken, UserProfile, generate_api_key, hash_api_key
from auth_api.proof_testing import proved
from core.models import DeploymentSettings, Organization, Tenant

from . import personal_logins as own
from .models import PersonalLogin, StoredSecret
from .secret_store import _REGISTRY, SecretPathError, SecretStoreError, register_secret_store
from .tests_secret_path_isolation import FakeVault, _enable_vault
from .tests_secret_store_switch import MemStore

URL = "/api/me/logins/"
MARK = "Marked-Pa55word"
KEY = asyncssh.generate_private_key("ssh-ed25519").export_private_key().decode()


def settings(**kw):
    dep = DeploymentSettings.load()
    for k, v in kw.items():
        setattr(dep, k, v)
    dep.save()


class _Base(APITestCase):
    def setUp(self):
        self.org = Organization.objects.create(name="O", slug="o")
        self.tenant = Tenant.objects.create(org=self.org, name="One", slug="one")
        settings(secrets_provider="local", ssh_terminal_enabled=True)
        self.user = self.person("ada")
        self.client = self.signed_in(self.user)

    def person(self, name, *, superuser=False, tenants=None):
        user = User.objects.create_user(name, password="x-1-long-password",
                                        is_superuser=superuser)
        profile = UserProfile.objects.get_or_create(user=user, defaults={"role": "custom"})[0]
        profile.tenants.set(tenants or [self.tenant])
        return user

    def signed_in(self, user, tenant=None):
        client = APIClient()
        client.force_login(user)
        s = client.session
        s["current_tenant_id"] = str((tenant or self.tenant).id)
        s.save()
        return client

    def save_one(self, client=None, **over):
        body = {"name": "AD admin", "kind": "ssh_password", "username": "adm-ada",
                "password": MARK, **over}
        r = (client or self.client).post(URL, body, format="json")
        self.assertEqual(r.status_code, 201, r.content)
        return PersonalLogin.objects.get(pk=r.json()["id"])


class SavingTests(_Base):
    def test_a_password_is_saved_and_never_answered(self):
        r = self.client.post(URL, {"name": "AD admin", "kind": "ssh_password",
                                   "username": "adm-ada", "password": MARK}, format="json")
        self.assertEqual(r.status_code, 201, r.content)
        self.assertEqual(r.json()["problem"], "")
        self.assertNotIn(MARK, r.content.decode() + self.client.get(URL).content.decode())
        login = PersonalLogin.objects.get()
        self.assertEqual(own.read(login, self.user), {"password": MARK})

    def test_the_database_holds_it_nowhere_in_clear(self):
        login = self.save_one()
        from django.db import connection

        with connection.cursor() as c:
            c.execute("SELECT row_to_json(p)::text FROM monitoring_personallogin p")
            row = c.fetchone()[0]
            c.execute("SELECT value FROM monitoring_storedsecret WHERE ref=%s",
                      [login.secret_ref])
            stored = c.fetchone()[0]
        self.assertNotIn(MARK, row + stored)
        # Nor for somebody who can open the store: it is sealed in there too.
        self.assertNotIn(MARK, json.dumps(StoredSecret.objects.get().value))

    def test_a_key_is_checked_when_it_is_pasted(self):
        login = self.save_one(kind="ssh_key", password="", private_key=KEY)
        self.assertIsNotNone(own.load_key(own.read(login, self.user)))
        for bad in ("", "no key " + MARK, KEY[:80]):
            r = self.client.post(URL, {"name": "x", "kind": "ssh_key", "username": "a",
                                       "private_key": bad}, format="json")
            self.assertEqual(r.status_code, 400)
            self.assertIn("private_key", r.json())
            self.assertNotIn(MARK, r.content.decode())

    def test_a_locked_key_needs_its_passphrase(self):
        locked = asyncssh.generate_private_key("ssh-ed25519").export_private_key(
            passphrase="right").decode()
        body = {"name": "k", "kind": "ssh_key", "username": "a", "private_key": locked}
        self.assertIn("passphrase", self.client.post(URL, body, format="json").content.decode())
        r = self.client.post(URL, {**body, "passphrase": "right"}, format="json")
        self.assertEqual(r.status_code, 201, r.content)

    def test_what_is_refused(self):
        self.save_one()
        good = {"name": "b", "kind": "ssh_password", "username": "a", "password": "p"}
        for over in ({"name": "AD admin"}, {"name": ""}, {"username": ""}, {"username": "a b"},
                     {"password": ""}, {"password": "x" * 2000}, {"kind": "windows_login"},
                     {"port": 0}, {"port": 70000}, {"default_site_ids": ["nope"]}):
            with self.subTest(over):
                r = self.client.post(URL, {**good, **over}, format="json")
                self.assertEqual(r.status_code, 400, r.content)
        self.assertEqual(PersonalLogin.objects.count(), 1)

    def test_without_a_store_nothing_is_kept(self):
        settings(secrets_provider="")
        r = self.client.post(URL, {"name": "b", "kind": "ssh_password", "username": "a",
                                   "password": MARK}, format="json")
        self.assertEqual((r.status_code, PersonalLogin.objects.count()), (400, 0))

    def test_replacing_one_takes_the_old_value_away(self):
        login = self.save_one()
        old_ref, old_key = login.secret_ref, login.row_key
        r = self.client.patch(f"{URL}{login.pk}/", {"password": "New-one"}, format="json")
        self.assertEqual(r.status_code, 200, r.content)
        login.refresh_from_db()
        self.assertNotEqual((old_ref, old_key), (login.secret_ref, login.row_key))
        self.assertEqual([s.ref for s in StoredSecret.objects.all()], [login.secret_ref])
        self.assertEqual(own.read(login, self.user), {"password": "New-one"})

    def test_where_it_goes_can_only_be_changed_by_who_is_there(self):
        login = self.save_one()
        site = Site.objects.create(tenant=self.tenant, name="HQ")
        self._see(site)
        for body in ({"username": "root"}, {"port": 2222}, {"default_site_ids": [str(site.pk)]}):
            with self.subTest(body):
                r = self.client.patch(f"{URL}{login.pk}/", body, format="json")
                self.assertEqual(r.json().get("code"), "proof_required")
        # A name or a note says nothing about where it goes.
        self.assertEqual(self.client.patch(f"{URL}{login.pk}/", {"note": "x"},
                                           format="json").status_code, 200)
        proved(self.client)
        r = self.client.patch(f"{URL}{login.pk}/", {"default_site_ids": [str(site.pk)]},
                              format="json")
        self.assertEqual([s["name"] for s in r.json()["default_sites"]], ["HQ"])

    def _see(self, *_rows):
        from auth_api.models import ObjectPermission

        p = ObjectPermission.objects.create(name="v", object_types=["site", "devicerole"],
                                            actions=["view"])
        p.users.add(self.user)
        p.tenants.add(self.tenant)

    def test_a_default_is_something_the_person_may_view_here(self):
        other = Tenant.objects.create(org=self.org, name="Two", slug="two")
        away = Site.objects.create(tenant=other, name="Away")
        role = DeviceRole.objects.create(tenant=self.tenant, name="Core", slug="core")
        body = {"name": "b", "kind": "ssh_password", "username": "a", "password": "p"}
        r = self.client.post(URL, {**body, "default_role_ids": [str(role.pk)]}, format="json")
        self.assertEqual(r.status_code, 400)  # no right to view roles
        self._see()
        self.assertEqual(self.client.post(URL, {**body, "default_role_ids": [str(role.pk)]},
                                          format="json").status_code, 201)
        r = self.client.post(URL, {**body, "name": "c", "default_site_ids": [str(away.pk)]},
                             format="json")
        self.assertEqual(r.status_code, 400)


class WhoTests(_Base):
    """Attackers with an id, a right, a token, the database."""

    def setUp(self):
        super().setUp()
        self.login = self.save_one()
        settings(personal_login_show_own=True)
        self.url = f"{URL}{self.login.pk}/"

    def _tries(self, client):
        return [
            client.get(self.url), client.patch(self.url, {"name": "x"}, format="json"),
            client.patch(self.url, {"password": "x"}, format="json"),
            client.post(f"{self.url}show/"), client.delete(self.url)]

    def test_nobody_elses_id_works_and_it_reads_like_no_id(self):
        import uuid

        for who in (self.person("bob"), self.person("root", superuser=True)):
            client = self.signed_in(who)
            proved(client)
            theirs = self._tries(client)
            self.url = f"{URL}{uuid.uuid4()}/"
            nobody = self._tries(client)
            self.url = f"{URL}{self.login.pk}/"
            for a, b in zip(theirs, nobody, strict=True):
                self.assertEqual((a.status_code, a.content), (b.status_code, b.content))
                self.assertIn(a.status_code, (404, 405))
            self.assertEqual(client.get(URL).json()["logins"], [])
        self.login.refresh_from_db()
        self.assertEqual(self.login.name, "AD admin")

    def test_an_administrator_sees_that_there_is_one_and_may_remove_it(self):
        root = self.signed_in(self.person("root", superuser=True))
        r = root.get(f"/api/people/{self.user.pk}/logins/")
        self.assertEqual(set(r.json()["logins"][0]), {
            "id", "name", "kind_label", "saved_at", "last_used_at", "locked"})
        self.assertNotIn("adm-ada", r.content.decode())
        r = root.delete(f"/api/people/{self.user.pk}/logins/{self.login.pk}/")
        self.assertEqual(r.status_code, 204)
        self.assertFalse(PersonalLogin.objects.exists() or StoredSecret.objects.exists())
        entry = ChangeLogEntry.objects.filter(object_type="auth.user").first()
        self.assertEqual((entry.user_name, entry.changes["personal_login"]),
                         ("root", {"old": "AD admin (Password)", "new": None}))

    def test_a_colleague_does_not_even_see_that(self):
        bob = self.signed_in(self.person("bob"))
        url = f"/api/people/{self.user.pk}/logins/"
        self.assertIn(bob.get(url).status_code, (403, 404))
        self.assertIn(bob.delete(f"{url}{self.login.pk}/").status_code, (403, 404))
        self.assertTrue(PersonalLogin.objects.exists())
        # Not under another person's name either.
        root = self.signed_in(self.person("root", superuser=True))
        ada2 = self.person("ada2")
        r = root.delete(f"/api/people/{ada2.pk}/logins/{self.login.pk}/")
        self.assertEqual(r.status_code, 404)

    def test_in_another_tenant_it_does_not_exist(self):
        two = Tenant.objects.create(org=self.org, name="Two", slug="two")
        self.user.profile.tenants.add(two)
        client = self.signed_in(self.user, two)
        proved(client)
        self.assertEqual(client.get(URL).json()["logins"], [])
        self.assertEqual(client.post(f"{self.url}show/").status_code, 404)

    def test_a_token_of_the_person_is_no_person(self):
        key = generate_api_key()
        ApiToken.objects.create(user=self.user, tenant=self.tenant, name="ci",
                                key_hash=hash_api_key(key), prefix=key[:11])
        client = APIClient()
        client.credentials(HTTP_AUTHORIZATION=f"Token {key}")
        for r in (client.get(URL), client.post(URL, {}, format="json"), *self._tries(client)):
            self.assertIn(r.status_code, (401, 403))
        inside = APIClient()
        inside.force_authenticate(self.user)
        self.assertEqual(inside.get(URL).status_code, 403)

    def test_a_change_needs_the_csrf_token(self):
        client = APIClient(enforce_csrf_checks=True)
        client.force_login(self.user)
        self.assertEqual(client.delete(self.url).status_code, 403)
        self.assertTrue(PersonalLogin.objects.exists())

    def test_showing_it_is_the_installs_choice_asks_and_is_logged(self):
        self.assertEqual(self.client.post(f"{self.url}show/").json()["code"], "proof_required")
        proved(self.client)
        self.assertEqual(self.client.post(f"{self.url}show/").json()["secret"],
                         {"password": MARK})
        entry = ChangeLogEntry.objects.get(action=ChangeAction.REVEAL)
        self.assertEqual((entry.object_id, entry.changes),
                         (str(self.user.pk), {"revealed": "secret",
                                              "personal_login": "AD admin"}))
        settings(personal_login_show_own=False)
        self.assertEqual(self.client.post(f"{self.url}show/").status_code, 403)

    def test_a_copied_row_does_not_open(self):
        bob = self.person("bob")
        two = Tenant.objects.create(org=self.org, name="Two", slug="two")
        for change in ({"owner": bob}, {"tenant": two}, {"kind": "ssh_key"}):
            with self.subTest(change):
                copy = PersonalLogin.objects.get(pk=self.login.pk)
                copy.pk = None
                copy._state.adding = True
                for k, v in {"owner": bob, "name": "copy", **change}.items():
                    setattr(copy, k, v)
                copy.save()
                sealed = StoredSecret.objects.filter(ref=self.login.secret_ref).first()
                StoredSecret.objects.update_or_create(
                    tenant=copy.tenant, ref=copy.secret_ref, defaults={"value": sealed.value})
                with self.assertRaises(own.LoginProblem) as e:
                    own.read(copy, copy.owner)
                self.assertNotIn(MARK, str(e.exception))
                PersonalLogin.objects.filter(pk=copy.pk).update(name=f"gone {change}")
        # Nor the row itself, given to somebody else.
        PersonalLogin.objects.filter(pk=self.login.pk).update(owner=bob)
        with self.assertRaises(own.LoginProblem):
            own.read(PersonalLogin.objects.get(pk=self.login.pk), bob)

    def test_a_swapped_value_does_not_open(self):
        other = self.save_one(name="Other", password="Another")
        a, b = (StoredSecret.objects.get(ref=x.secret_ref) for x in (self.login, other))
        a.value, b.value = b.value, a.value
        a.save()
        b.save()
        for row in (self.login, other):
            with self.assertRaises(own.LoginProblem):
                own.read(row, self.user)

    def test_no_credential_can_point_at_one(self):
        from .secret_store import active_secret_store, validate_external_path

        store = active_secret_store()
        with self.assertRaises(SecretPathError):
            validate_external_path(store, self.login.secret_ref)
        # Spelled otherwise it is another name, which holds nothing.
        self.assertIsNone(store.get_at_path(
            self.tenant.pk, self.login.secret_ref.replace("/", "%2F")))

    def test_no_grant_search_export_or_import_knows_the_type(self):
        from auth_api.object_types import is_registered
        from core.secret_fields import model_holds_secret

        self.assertFalse(is_registered("personallogin"))
        self.assertTrue(model_holds_secret(PersonalLogin))
        for f in PersonalLogin._meta.get_fields():
            if f.is_relation and not f.auto_created:
                self.assertTrue(f.remote_field.hidden, f.name)


    def test_a_change_set_never_holds_one(self):
        from planning.change_set_types import TAKEN
        from planning.change_set_writes import why_not

        self.assertNotIn("monitoring.personallogin", TAKEN)
        # Not collected and not refused: saved at once, being one's own.
        self.assertEqual(why_not("POST", "/api/me/logins/"), "")
        self.assertTrue(why_not("POST", "/api/monitoring/shared-credentials/{}/hosts/"))


class LockTests(_Base):
    def setUp(self):
        super().setUp()
        self.login = self.save_one()

    def _locked(self):
        self.login.refresh_from_db()
        return self.login.locked_at is not None

    def test_a_password_somebody_else_sets_locks_them(self):
        root = self.signed_in(self.person("root", superuser=True))
        r = root.patch(f"/api/users/{self.user.pk}/", {"password": "Set-by-an-admin-1"},
                       format="json")
        self.assertEqual(r.status_code, 200, r.content)
        self.assertTrue(self._locked())
        with self.assertRaises(own.LoginProblem):
            own.read(self.login, self.user)
        client = self.signed_in(User.objects.get(pk=self.user.pk))
        self.assertIn("Enter the password or key again", client.get(URL).json()["logins"][0]["problem"])
        # Typing it again opens it again.
        self.assertEqual(client.patch(f"{URL}{self.login.pk}/", {"password": "p"},
                                      format="json").status_code, 200)
        self.assertFalse(self._locked())

    def test_so_do_a_command_a_rename_and_another_identity(self):
        def by_command():
            user = User.objects.get(pk=self.user.pk)
            user.set_password("other")
            user.save()

        def rename():
            User.objects.get(pk=self.user.pk).__class__.objects.get(pk=self.user.pk)
            user = User.objects.get(pk=self.user.pk)
            user.username = "someone"
            user.save()

        def directory():
            profile = UserProfile.objects.get(user=self.user)
            profile.auth_source = "ldap"
            profile.save()

        for act in (by_command, rename, directory):
            with self.subTest(act.__name__):
                PersonalLogin.objects.update(locked_at=None)
                act()
                self.assertTrue(self._locked())

    def test_a_directory_or_provider_pointed_elsewhere_locks_its_accounts(self):
        from auth_api.models import IdentityProvider
        from core.models import TenantSettings

        idp = IdentityProvider.objects.create(name="I", slug="i", protocol="oidc",
                                              oidc_issuer="https://a.example")
        ts = TenantSettings.objects.get_or_create(tenant=self.tenant)[0]
        profile = UserProfile.objects.filter(user=self.user)
        bob = self.person("bob")
        his = self.save_one(self.signed_in(bob))
        for source, row, field in (
                ({"auth_source": "sso", "sso_provider": idp, "sso_subject": "s"}, idp,
                 "oidc_issuer"),
                ({"auth_source": "ldap"}, DeploymentSettings.load(), "ldap_server_uri"),
                ({"auth_source": "ldap", "ldap_source_tenant": self.tenant}, ts,
                 "ldap_server_uri")):
            with self.subTest(type(row).__name__):
                profile.update(**source)
                PersonalLogin.objects.update(locked_at=None)
                row.save()
                self.assertFalse(self._locked())
                setattr(row, field, "https://elsewhere.example")
                row.save()
                self.assertTrue(self._locked())
                his.refresh_from_db()
                self.assertIsNone(his.locked_at)  # Bob signs in with a password

    def test_ones_own_change_and_a_new_hash_do_not(self):
        r = self.client.post("/api/auth/password/change/", {
            "current_password": "x-1-long-password", "new_password": "a-New-l0ng-password"},
            format="json")
        self.assertEqual(r.status_code, 200, r.content)
        self.assertFalse(self._locked())
        from django.contrib.auth.hashers import make_password

        User.objects.filter(pk=self.user.pk).update(
            password=make_password("pw", hasher="pbkdf2_sha1"))
        with mock.patch("django.contrib.auth.hashers.PBKDF2PasswordHasher.must_update",
                        return_value=True):
            self.assertTrue(User.objects.get(pk=self.user.pk).check_password("pw"))
        self.assertFalse(self._locked())

    def test_a_deactivated_account_uses_nothing_and_a_deleted_one_leaves_nothing(self):
        User.objects.filter(pk=self.user.pk).update(is_active=False)
        user = User.objects.get(pk=self.user.pk)
        self.assertFalse(own.mine(user, self.tenant).exists())
        with self.assertRaises(own.LoginProblem):
            own.read(self.login, user)
        user.delete()
        self.assertFalse(PersonalLogin.objects.exists() or StoredSecret.objects.exists())


class RuleTests(_Base):
    def test_off_keys_only_and_too_old(self):
        login = self.save_one()
        body = {"name": "b", "kind": "ssh_password", "username": "a", "password": "p"}
        settings(personal_logins="keys")
        self.assertIn("SSH keys", own.problem(login))
        self.assertEqual(self.client.post(URL, body, format="json").status_code, 400)
        self.assertEqual(self.client.post(URL, {
            "name": "k", "kind": "ssh_key", "username": "a", "private_key": KEY},
            format="json").status_code, 201)
        settings(personal_logins="off")
        self.assertEqual(self.client.post(URL, body, format="json").status_code, 403)
        with self.assertRaises(own.LoginProblem):
            own.read(login, self.user)
        # What is there can still be removed.
        self.assertEqual(self.client.delete(f"{URL}{login.pk}/").status_code, 204)
        settings(personal_logins="on", personal_login_max_age_days=30)
        login = self.save_one(name="c")
        self.assertEqual(own.problem(login), "")
        login.secret_set_at = timezone.now() - datetime.timedelta(days=31)
        self.assertIn("too old", own.problem(login))


class StoreTests(_Base):
    """Every store: filed apart, gone when replaced, plain words when away."""

    def _mem(self):
        MemStore.data = {}
        register_secret_store("mem", "Memory", MemStore)
        self.addCleanup(_REGISTRY.pop, "mem", None)

    def test_vault_keeps_no_version_of_a_replaced_password(self):
        _enable_vault()
        vault = FakeVault()
        with mock.patch("monitoring.secret_store_vault.requests.request", vault), \
                self.captureOnCommitCallbacks(execute=True):
            login = self.save_one()
        old = f"danbyte/data/{self.tenant.pk}/{login.secret_ref}"
        self.assertIn(old, vault.data)
        self.assertNotIn(MARK, json.dumps(vault.data))
        with mock.patch("monitoring.secret_store_vault.requests.request", vault):
            with self.captureOnCommitCallbacks(execute=True):
                self.client.patch(f"{URL}{login.pk}/", {"password": "New"}, format="json")
            login.refresh_from_db()
            self.assertEqual(own.read(login, self.user), {"password": "New"})
            # The metadata delete takes every version with it.
            self.assertIn(("DELETE", old.replace("/data/", "/metadata/")), vault.calls)
            self.assertNotIn(old, vault.data)
            with self.captureOnCommitCallbacks(execute=True):
                self.client.delete(f"{URL}{login.pk}/")
        self.assertEqual(vault.data, {})

    def test_what_a_vault_keeps_of_a_replaced_one_does_not_open(self):
        self._mem()
        settings(secrets_provider="mem")
        login = self.save_one()
        kept = MemStore.data[(str(self.tenant.pk), login.secret_ref)]
        old = PersonalLogin.objects.get(pk=login.pk)
        self.client.patch(f"{URL}{login.pk}/", {"password": "New"}, format="json")
        login.refresh_from_db()
        MemStore.data[(str(self.tenant.pk), old.secret_ref)] = kept
        login.secret_ref = old.secret_ref
        with self.assertRaises(own.LoginProblem):
            own.read(login, self.user)

    def test_a_key_vault_name_is_legal_and_comes_back_as_its_ref(self):
        from .secret_store_azure import AzureKeyVaultSecretStore

        login = self.save_one()
        store = AzureKeyVaultSecretStore("https://v.vault.azure.net", "d", "c", "s")
        name = store._name(self.tenant.pk, login.secret_ref)
        self.assertRegex(name, r"^[0-9A-Za-z-]{1,127}$")
        with mock.patch.object(store, "_secret_names", return_value=[name]):
            self.assertEqual(store.managed_refs(),
                             [(str(self.tenant.pk), login.secret_ref)])

    def test_moving_to_another_store_and_back(self):
        self._mem()
        login = self.save_one()
        settings(secrets_provider="mem")
        self.assertEqual(own.read(login, self.user), {"password": MARK})
        call_command("migrate_secret_store", "--from", "local", "--to", "mem", "--apply",
                     verbosity=0)
        login.refresh_from_db()
        self.assertEqual(login.secret_provider, "mem")
        self.assertEqual(own.read(login, self.user), {"password": MARK})

    def test_the_sweep_keeps_what_is_in_use_and_finds_what_is_not(self):
        from .secret_refs import owner_exists

        login = self.save_one()
        self.assertTrue(owner_exists(self.tenant.pk, login.secret_ref))
        self.assertFalse(owner_exists(
            self.tenant.pk, "personal-logins/00000000-0000-4000-8000-000000000000"))

    def test_the_install_key_can_be_changed(self):
        from django.test import override_settings

        with override_settings(MONITORING_SECRET_KEY="old-key-old-key-old-key-old-key-1"):
            login = self.save_one()
        with override_settings(MONITORING_SECRET_KEY="new-key-new-key-new-key-new-key-2,"
                                                     "old-key-old-key-old-key-old-key-1"):
            call_command("rotate_monitoring_key", verbosity=0)
        with override_settings(MONITORING_SECRET_KEY="new-key-new-key-new-key-new-key-2"):
            login = PersonalLogin.objects.get(pk=login.pk)
            self.assertEqual(own.read(login, self.user), {"password": MARK})

    def test_a_store_that_is_away_is_said_in_plain_words(self):
        login = self.save_one()
        said = "permission denied for token s.VaultToken at http://10.9.8.7"
        settings(personal_login_show_own=True)
        proved(self.client)
        with mock.patch("monitoring.personal_logins.read_managed",
                        side_effect=SecretStoreError(said)), \
                self.assertLogs("monitoring.personal_logins", "WARNING") as logs:
            r = self.client.post(f"{URL}{login.pk}/show/")
        self.assertEqual((r.status_code, r.json()["detail"]), (400, own.STORE_AWAY))
        self.assertNotIn("VaultToken", " ".join(logs.output))
        with mock.patch("monitoring.personal_logins.write_managed",
                        side_effect=SecretStoreError(said)):
            r = self.client.patch(f"{URL}{login.pk}/", {"password": "x"}, format="json")
        self.assertEqual(r.json()["detail"], own.STORE_AWAY)
        login.refresh_from_db()
        self.assertEqual(own.read(login, self.user), {"password": MARK})

    def test_an_answer_that_echoes_the_request_does_not_leak_the_stores_token(self):
        from .secret_store_vault import VaultSecretStore

        store = VaultSecretStore("https://vault.example", "s.VaultToken")
        echo = mock.Mock(status_code=502, text="Bad gateway. X-Vault-Token: s.VaultToken")
        with mock.patch("monitoring.secret_store_vault.requests.request", return_value=echo):
            for call in (lambda: store.get(self.tenant.pk, "personal-logins/x"),
                         lambda: store.put(self.tenant.pk, "personal-logins/x", {"a": 1})):
                with self.assertRaises(SecretStoreError) as e:
                    call()
                self.assertNotIn("VaultToken", str(e.exception))

    def test_a_dumped_frame_shows_no_value(self):
        login = self.save_one()
        value = own.read(login, self.user)
        self.assertNotIn(MARK, f"{value!r} {value}")
