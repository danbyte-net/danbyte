"""Prove it's you (auth_api.prove): what counts, for whom, for how long."""
from __future__ import annotations

import time
from datetime import UTC, datetime, timedelta
from importlib import import_module
from unittest import mock
from urllib.parse import parse_qs, urlparse

import pyotp
from django.apps import apps
from django.contrib.auth.models import User
from django.core.cache import cache
from django.test import override_settings
from django.utils import timezone
from rest_framework.test import APIClient, APITestCase

from api.models import Device
from audit.models import ChangeLogEntry
from core.models import DeploymentSettings, Organization, Tenant, TenantSettings
from monitoring.models import DeviceCredential

from . import prove, sso
from .models import (
    ApiToken,
    IdentityProvider,
    SamlLoginState,
    UserProfile,
    generate_api_key,
    hash_api_key,
)
from .proof_testing import proved

URL = "/api/auth/prove/"
PASSWORD = "a-long-password-1"


class _Base(APITestCase):
    def setUp(self):
        cache.clear()
        self.tenant = Tenant.objects.create(
            org=Organization.objects.create(name="O", slug="o"), name="T", slug="t")
        s = DeploymentSettings.load()
        s.secrets_provider = "local"
        s.save()
        device = Device.objects.create(tenant=self.tenant, name="sw-1")
        self.cred = DeviceCredential.objects.create(
            tenant=self.tenant, device=device, name="admin", kind="ssh_password", username="a")
        self.cred.store_managed_secret({"password": "marked-secret"})
        self.cred.save()
        self.user = User.objects.create_superuser("root", "root@x.test", PASSWORD)
        self.profile = UserProfile.objects.get_or_create(user=self.user)[0]
        self.profile.tenants.add(self.tenant)

    def sign_in(self, client=None):
        client = client or self.client
        client.force_login(self.user)
        s = client.session
        s["current_tenant_id"] = str(self.tenant.id)
        s.save()
        return client

    def reveal(self, client=None, **headers):
        return (client or self.client).post(
            f"/api/monitoring/device-credentials/{self.cred.pk}/reveal/", **headers)


class PasswordProofTests(_Base):
    def test_a_signed_in_session_alone_shows_nothing(self):
        self.sign_in()
        r = self.reveal()
        self.assertEqual((r.status_code, r.json()["code"]), (403, "proof_required"))
        self.assertNotIn("marked-secret", r.content.decode())

    def test_the_password_opens_it_for_five_minutes(self):
        self.sign_in()
        self.assertEqual(self.client.get(URL).json()["method"], "password")
        r = self.client.post(URL, {"password": PASSWORD}, format="json")
        self.assertEqual(r.status_code, 200)
        self.assertEqual(self.reveal().json()["secret"], {"password": "marked-secret"})
        proved(self.client, ago=prove.SECONDS - 5)
        self.assertEqual(self.reveal().status_code, 200)
        proved(self.client, ago=prove.SECONDS + 1)
        self.assertEqual(self.reveal().status_code, 403)

    def test_using_it_does_not_make_it_last_longer(self):
        self.sign_in()
        proved(self.client, ago=200)
        self.reveal()
        self.assertLessEqual(self.client.get(URL).json()["seconds_left"], prove.SECONDS - 200)

    def test_a_proof_from_the_future_does_not_count(self):
        self.sign_in()
        proved(self.client, ago=-1000)
        self.assertEqual(self.reveal().status_code, 403)

    def test_it_counts_in_this_browser_session_only(self):
        self.sign_in()
        other = self.sign_in(APIClient())
        self.client.post(URL, {"password": PASSWORD}, format="json")
        self.assertEqual(self.reveal(other).status_code, 403)
        self.assertEqual(self.reveal().status_code, 200)

    def test_somebody_elses_password_or_proof_is_none(self):
        other = User.objects.create_superuser("other", password="another-password-2")
        self.sign_in()
        r = self.client.post(URL, {"password": "another-password-2"}, format="json")
        self.assertEqual(r.status_code, 400)
        s = self.client.session
        s[prove.KEY] = {"user": other.pk, "at": time.time()}
        s.save()
        self.assertEqual(self.reveal().status_code, 403)

    def test_wrong_tries_count_as_sign_in_tries(self):
        self.sign_in()
        for _ in range(10):
            r = self.client.post(URL, {"password": "wrong"}, format="json")
            self.assertEqual(r.status_code, 400)
        r = self.client.post(URL, {"password": PASSWORD}, format="json")
        self.assertEqual(r.status_code, 429)
        r = APIClient().post("/api/auth/login/", {"username": "root", "password": PASSWORD},
                             format="json")
        self.assertEqual(r.status_code, 429)

    def test_a_body_that_is_no_password_is_refused(self):
        self.sign_in()
        for body in ({}, {"password": ""}, {"password": ["x"]}, {"password": None}, [1]):
            with self.subTest(body):
                self.assertEqual(self.client.post(URL, body, format="json").status_code, 400)
        self.assertEqual(self.reveal().status_code, 403)

    def test_signing_out_ends_it(self):
        self.sign_in()
        proved(self.client)
        self.client.post("/api/auth/logout/")
        self.sign_in()
        self.assertEqual(self.reveal().status_code, 403)

    def test_it_needs_the_csrf_token(self):
        client = self.sign_in(APIClient(enforce_csrf_checks=True))
        r = client.post(URL, {"password": PASSWORD}, format="json")
        self.assertEqual(r.status_code, 403)
        self.assertNotIn(prove.KEY, client.session)

    def test_turning_a_kept_secret_external_asks_too(self):
        self.sign_in()
        url = f"/api/monitoring/device-credentials/{self.cred.pk}/"
        body = {"secret_managed": False, "secret_provider": "local", "secret_path": "team/x"}
        self.assertEqual(self.client.patch(url, body, format="json").json()["code"],
                         "proof_required")
        proved(self.client)
        self.assertEqual(self.client.patch(url, body, format="json").status_code, 200)


class NoBrowserTests(_Base):
    """A token, the assistant and a script act for a person, but are not one."""

    def _token(self, **over):
        key = generate_api_key()
        self.row = ApiToken.objects.create(**{
            "user": self.user, "tenant": self.tenant, "name": "ci",
            "key_hash": hash_api_key(key), "prefix": key[:11], **over})
        return key

    def test_a_token_reads_none_and_proves_nothing(self):
        key = self._token()
        client = APIClient()
        auth = {"HTTP_AUTHORIZATION": f"Token {key}"}
        r = self.reveal(client, **auth)
        self.assertEqual((r.status_code, r.json()["code"]), (403, "token_no_secrets"))
        self.assertIn(client.post(URL, {"password": PASSWORD}, format="json", **auth).status_code,
                      (401, 403))

    def test_a_token_beside_a_proved_session_gets_nothing(self):
        key = self._token()
        self.sign_in()
        proved(self.client)
        self.assertEqual(self.reveal(HTTP_AUTHORIZATION=f"Token {key}").status_code, 403)

    def test_one_that_was_allowed_reads_and_is_named(self):
        key = self._token(reads_secrets=True)
        r = self.reveal(APIClient(), HTTP_AUTHORIZATION=f"Token {key}")
        self.assertEqual(r.json()["secret"], {"password": "marked-secret"})
        for label in ("monitoring.devicecredential", "api.device"):
            entry = ChangeLogEntry.objects.get(action="reveal", object_type=label)
            self.assertEqual(entry.changes["token"], f"ci ({key[:11]}…)")
            self.assertEqual(entry.user, self.user)

    def test_what_takes_it_away_from_one_that_was_allowed(self):
        key = self._token(reads_secrets=True)

        def got():
            return self.reveal(APIClient(), HTTP_AUTHORIZATION=f"Token {key}").status_code

        self.assertEqual(got(), 200)
        for change in ({"scope": "read"}, {"scope": "propose"}, {"kind": "run"},
                       {"reads_secrets": False}):
            with self.subTest(change):
                ApiToken.objects.update(**change)
                # 409: what a propose-only token sends never gets this far.
                self.assertIn(got(), (403, 409))
                ApiToken.objects.update(scope="full", kind="user", reads_secrets=True)
        TenantSettings.objects.update_or_create(
            tenant=self.tenant, defaults={"max_token_mode": "propose"})
        self.assertIn(got(), (403, 409))
        TenantSettings.objects.update(max_token_mode="full")
        DeploymentSettings.objects.update(tokens_may_read_secrets=False)
        self.assertEqual(got(), 403)
        DeploymentSettings.objects.update(tokens_may_read_secrets=True)
        self.assertEqual(got(), 200)
        User.objects.filter(pk=self.user.pk).update(is_superuser=False)
        self.assertIn(got(), (403, 404))  # its user may no longer reveal

    def test_even_an_allowed_one_reads_no_personal_login(self):
        auth = {"HTTP_AUTHORIZATION": f"Token {self._token(reads_secrets=True)}"}
        self.assertIn(APIClient().get("/api/me/logins/", **auth).status_code, (401, 403))

    def test_nor_does_an_in_process_call_that_carries_one(self):
        self._token(reads_secrets=True)
        client = APIClient()
        client.force_authenticate(self.user, self.row)
        self.assertEqual(self.reveal(client).status_code, 403)

    def test_who_may_allow_it(self):
        self._token()
        url = f"/api/api-tokens/{self.row.pk}/stored-secrets/"
        self.sign_in()
        ask = lambda allow=True: self.client.post(url, {"allow": allow}, format="json")  # noqa: E731
        self.assertEqual(ask().json()["code"], "proof_required")
        proved(self.client)
        self.assertEqual(ask("yes").status_code, 400)
        r = ask()
        self.assertEqual((r.status_code, r.json()["secrets_now"]), (200, True))
        entry = ChangeLogEntry.objects.filter(object_type="auth_api.apitoken").first()
        self.assertEqual(entry.changes["may_read_stored_secrets"], {"old": False, "new": True})
        # Taking it back needs no proof.
        proved(self.client, ago=1000)
        self.assertEqual(ask(False).json()["reads_secrets"], False)
        proved(self.client)
        ApiToken.objects.update(scope="propose")
        self.assertEqual(ask().status_code, 400)
        ApiToken.objects.update(scope="full")
        DeploymentSettings.objects.update(tokens_may_read_secrets=False)
        self.assertEqual(ask().status_code, 403)
        DeploymentSettings.objects.update(tokens_may_read_secrets=True)
        User.objects.filter(pk=self.user.pk).update(is_superuser=False)
        self.assertEqual(ask().status_code, 403)
        self.assertFalse(ApiToken.objects.get().reads_secrets)
        # Nor when it is made, nor with a token.
        body = {"name": "n", "tenant_id": str(self.tenant.pk), "reads_secrets": True}
        self.assertEqual(self.client.post("/api/api-tokens/", body, format="json").status_code,
                         403)
        key = self._token(name="other")
        r = APIClient().post(url, {"allow": True}, format="json",
                             HTTP_AUTHORIZATION=f"Token {key}")
        self.assertEqual(r.status_code, 403)

    def test_an_in_process_call_gets_nothing(self):
        client = APIClient()
        client.force_authenticate(self.user)
        self.assertEqual(self.reveal(client).status_code, 403)

    def test_the_assistant_gets_nothing_even_over_a_session(self):
        self.sign_in()
        proved(self.client)
        with mock.patch("audit.context.current_via", return_value="chat"):
            self.assertEqual(self.reveal().json()["code"], "browser_only")


class AuthenticatorProofTests(_Base):
    def setUp(self):
        super().setUp()
        self.secret = pyotp.random_base32()
        self.profile.secrets = {"totp": self.secret}
        self.profile.mfa_totp_confirmed = True
        self.profile.save()

    def _code(self, ahead=0):
        return pyotp.TOTP(self.secret).at(time.time() + 30 * ahead)

    def _sign_in_with_code(self):
        self.client.post("/api/auth/login/", {"username": "root", "password": PASSWORD},
                         format="json")
        r = self.client.post("/api/auth/mfa/verify/", {"method": "totp", "code": self._code()},
                             format="json")
        self.assertEqual(r.status_code, 200, r.content)
        s = self.client.session
        s["current_tenant_id"] = str(self.tenant.id)
        s.save()

    def test_a_fresh_code_does_the_password_does_not(self):
        self._sign_in_with_code()
        self.assertEqual(self.client.get(URL).json()["method"], "totp")
        self.assertEqual(
            self.client.post(URL, {"password": PASSWORD}, format="json").status_code, 400)
        # The code used to sign in is spent.
        self.assertEqual(
            self.client.post(URL, {"code": self._code()}, format="json").status_code, 400)
        self.assertEqual(
            self.client.post(URL, {"code": self._code(1)}, format="json").status_code, 200)
        self.assertEqual(self.reveal().status_code, 200)

    def test_wrong_codes_run_out(self):
        self._sign_in_with_code()
        got = [self.client.post(URL, {"code": "000000"}, format="json").status_code
               for _ in range(16)]
        self.assertEqual((got[0], got[-1]), (400, 429))

    def test_a_stolen_session_neither_adds_nor_replaces_nor_removes_one(self):
        self._sign_in_with_code()
        for act in ("setup", "confirm", "disable"):
            r = self.client.post(f"/api/auth/mfa/totp/{act}/", {"code": self._code(1)},
                                 format="json")
            self.assertEqual((r.status_code, r.json()["code"]), (403, "proof_required"), act)
        self.profile.refresh_from_db()
        self.assertEqual(self.profile.secrets, {"totp": self.secret})
        self.profile.secrets, self.profile.mfa_totp_confirmed = {}, False
        self.profile.save()
        thief = self.sign_in(APIClient())
        self.assertEqual(thief.post("/api/auth/mfa/totp/setup/").status_code, 403)
        self.assertEqual(thief.get(URL).json()["method"], "password")

    def test_replacing_it_takes_the_old_one_and_goes_on_with_the_new(self):
        self._sign_in_with_code()
        # The next code, so the new authenticator's comes from a step the old
        # one spent already.
        self.assertEqual(self.client.post(URL, {"code": self._code(1)}, format="json").status_code,
                         200)
        secret = self.client.post("/api/auth/mfa/totp/setup/").json()["secret"]
        r = self.client.post("/api/auth/mfa/totp/confirm/", {"code": pyotp.TOTP(secret).now()},
                             format="json")
        self.assertEqual(r.status_code, 200, r.content)
        self.assertEqual(self.client.get(URL).json()["method"], "totp")
        proved(self.client, ago=1000)
        self.assertEqual(self.client.post(URL, {"code": self._code(1)}, format="json").status_code,
                         400)


class UpgradeTests(_Base):
    """auth_api 0080: who read a secret with a token lately keeps it."""

    def _token(self, name, **over):
        key = generate_api_key()
        row = ApiToken.objects.create(**{
            "user": self.user, "tenant": self.tenant, "name": name,
            "key_hash": hash_api_key(key), "prefix": key[:11],
            "last_used_at": timezone.now(), **over})
        ApiToken.objects.filter(pk=row.pk).update(
            created_at=timezone.now() - timedelta(days=200))
        return row

    def _read(self, days, **over):
        row = ChangeLogEntry.objects.create(**{
            "tenant": self.tenant, "user": self.user, "action": "reveal", "via": "api",
            "object_type": "routing.routingkeychain", "object_label": "K", "object_id": "1",
            "object_repr": "k", **over})
        ChangeLogEntry.objects.filter(pk=row.pk).update(
            timestamp=timezone.now() - timedelta(days=days))

    def _kept(self):
        ApiToken.objects.update(reads_secrets=False)
        import_module("auth_api.migrations.0080_token_reads_secrets").keep_who_read(apps, None)
        return set(ApiToken.objects.filter(reads_secrets=True).values_list("name", flat=True))

    def test_who_keeps_it(self):
        other = User.objects.create_user("other")
        self._token("pushes")
        self._token("reads only", scope="read")
        self._token("expired", expires_at=timezone.now() - timedelta(days=1))
        self._token("script", kind="run")
        self._token("asleep", last_used_at=timezone.now() - timedelta(days=60))
        self._token("somebody else's", user=other)
        self.assertEqual(self._kept(), set())
        self._read(days=120)
        self._read(days=5, via="ui")
        self._read(days=5, object_type="monitoring.certificaterequest")
        self.assertEqual(self._kept(), set())
        self._read(days=5)
        self.assertEqual(self._kept(), {"pushes"})
        self._read(days=80)
        self.assertEqual(self._kept(), {"pushes", "asleep"})

        from core.upgrade_notes import NOTES

        note = next(n for n in NOTES if n.id == "0.22.0-tokens-and-secrets")
        self.assertFalse(note.check())
        self.assertIn("pushes (root, T)", note.says())
        ApiToken.objects.update(reads_secrets=False)
        self.assertTrue(note.check())

    def test_who_fetched_a_certificate_key_keeps_it_too(self):
        """auth_api 0081."""
        self._token("certs")
        self._token("reads only", scope="read")
        keep = import_module("auth_api.migrations.0081_tokens_that_read_keys").keep_who_read_keys
        kept = lambda: set(ApiToken.objects.filter(  # noqa: E731
            reads_secrets=True).values_list("name", flat=True))
        self._read(days=5)
        keep(apps, None)
        self.assertEqual(kept(), set())
        self._read(days=5, object_type="monitoring.certificaterequest")
        keep(apps, None)
        self.assertEqual(kept(), {"certs"})

    def test_the_host_key_note_counts_machines(self):
        from core.upgrade_notes import NOTES
        from monitoring.models import SSHHostKey

        note = next(n for n in NOTES if n.id == "0.22.0-accepted-host-keys")
        self.assertTrue(note.check())  # the terminal is off
        DeploymentSettings.objects.update(ssh_terminal_enabled=True)
        self.assertFalse(note.check())
        self.assertIn("1 machine has", note.says())
        key = SSHHostKey.objects.create(
            tenant=self.tenant, device=self.cred.device, key_type="ssh-ed25519", public_key="x",
            fingerprint_sha256="SHA256:x", observed=True)
        self.assertFalse(note.check())
        SSHHostKey.objects.filter(pk=key.pk).update(uploaded=True)
        self.assertTrue(note.check())


ISSUER = "https://idp.example"
DOC = {"issuer": ISSUER, "authorization_endpoint": f"{ISSUER}/auth",
       "token_endpoint": f"{ISSUER}/token", "jwks_uri": f"{ISSUER}/certs",
       "claims_parameter_supported": True}


class OidcProofTests(_Base):
    def setUp(self):
        super().setUp()
        self.provider = IdentityProvider.objects.create(
            name="Entra", slug="entra", protocol="oidc", enabled=True, oidc_issuer=ISSUER,
            oidc_client_id="danbyte")
        self.user.set_unusable_password()
        self.user.save()
        UserProfile.objects.filter(pk=self.profile.pk).update(
            auth_source="sso", sso_provider=self.provider, sso_subject="u-1")
        self.user = User.objects.get(pk=self.user.pk)
        self.sign_in()
        patch = mock.patch.object(sso, "discover", return_value=DOC)
        patch.start()
        self.addCleanup(patch.stop)

    def _start(self):
        r = self.client.get("/api/auth/prove/sso/")
        self.assertTrue(r["Location"].startswith(f"{ISSUER}/auth?"), r["Location"])
        return {k: v[0] for k, v in parse_qs(urlparse(r["Location"]).query).items()}

    def _answer(self, state, claims, client=None):
        with mock.patch.object(sso, "exchange_code", return_value=claims):
            return (client or self.client).get(
                "/api/auth/sso/entra/callback/", {"code": "c", "state": state})

    def test_it_asks_for_a_fresh_sign_in(self):
        q = self._start()
        self.assertEqual((q["prompt"], q["max_age"]), ("login", "0"))
        self.assertIn("auth_time", q["claims"])

    def test_the_same_person_signing_in_now_proves_it(self):
        self.assertEqual(self.client.get(URL).json(),
                         {"method": "sso", "provider": "Entra", "seconds_left": 0, "said": ""})
        r = self._answer(self._start()["state"], {"sub": "u-1", "auth_time": int(time.time())})
        self.assertEqual(r["Location"], "/confirmed")
        self.assertEqual(self.reveal().status_code, 200)

    def test_what_does_not_count(self):
        now = int(time.time())
        for claims in ({"sub": "u-2", "auth_time": now}, {"sub": "", "auth_time": now},
                       {"sub": "u-1"}, {"sub": "u-1", "auth_time": now - 3600},
                       {"sub": "u-1", "auth_time": True}, {"sub": "u-1", "auth_time": "now"},
                       {"sub": "u-1", "auth_time": now + 3600}):
            with self.subTest(claims):
                r = self._answer(self._start()["state"], claims)
                self.assertIn("/confirmed?problem=", r["Location"])
                self.assertEqual(self.reveal().status_code, 403)
                # The page that asked can say why.
                self.assertTrue(self.client.get(URL).json()["said"])
        self._answer(self._start()["state"], {"sub": "u-1"})
        self.assertIn("auth_time", self.client.get(URL).json()["said"])

    def test_another_browser_with_the_same_session_does_not_finish_it(self):
        """A copied cookie starts it and has the person themselves sign in."""
        state = self._start()["state"]
        person = APIClient()
        person.cookies["sessionid"] = self.client.cookies["sessionid"].value
        claims = {"sub": "u-1", "auth_time": int(time.time())}
        self.assertIn("problem", self._answer(state, claims, person)["Location"])
        self.assertEqual(self.client.get(URL).json()["seconds_left"], 0)

    def test_the_answer_signs_nobody_in_and_is_spent(self):
        state = self._start()["state"]
        claims = {"sub": "u-1", "auth_time": int(time.time())}
        stranger = APIClient()
        self.assertIn("/login", self._answer(state, claims, stranger)["Location"])
        self.assertNotIn("_auth_user_id", stranger.session)
        self._answer(state, claims)
        proved(self.client, ago=1000)
        self.assertIn("/login", self._answer(state, claims)["Location"])
        self.assertEqual(self.reveal().status_code, 403)

    def test_a_password_does_not_do(self):
        r = self.client.post(URL, {"password": PASSWORD}, format="json")
        self.assertEqual(r.status_code, 400)

    def test_nothing_left_to_prove_it_with(self):
        IdentityProvider.objects.update(enabled=False)
        self.assertEqual(self.client.post(URL, {}, format="json").json()["code"], "no_method")


@override_settings(ALLOWED_HOSTS=["*"])
class SamlProofTests(_Base):
    def setUp(self):
        super().setUp()
        self.provider = IdentityProvider.objects.create(
            name="ADFS", slug="adfs", protocol="saml", enabled=True,
            saml_idp_sso_url="https://idp.example/sso")
        self.user.set_unusable_password()
        self.user.save()
        UserProfile.objects.filter(pk=self.profile.pk).update(
            auth_source="sso", sso_provider=self.provider, sso_subject="u-1")
        self.user = User.objects.get(pk=self.user.pk)
        self.sign_in()

    def _start(self):
        import base64
        import zlib

        r = self.client.get("/api/auth/prove/sso/")
        raw = parse_qs(urlparse(r["Location"]).query)["SAMLRequest"][0]
        self.assertIn(b'ForceAuthn="true"', zlib.decompress(base64.b64decode(raw), -15))
        return SamlLoginState.objects.get(proof_user=self.user, consumed_at=None).request_id

    def _answer(self, request_id, subject="u-1", at=None):
        def fake(provider, response, acs, base, *, consume_request_id, details):
            consume_request_id(request_id)
            details.update(in_response_to=request_id, authn_at=at or datetime.now(UTC))
            return {"nameid": subject}

        # The IdP's POST is cross-site: it arrives without the session.
        client = APIClient()
        with mock.patch("auth_api.saml.parse_and_validate", fake):
            r = client.post("/api/auth/sso/adfs/acs/", {"SAMLResponse": "x"})
        self.assertNotIn("_auth_user_id", client.session)
        return r

    def _hand_in(self, answer, client=None):
        ticket = parse_qs(urlparse(answer["Location"]).query)["ticket"][0]
        return (client or self.client).post(URL, {"ticket": ticket}, format="json")

    def test_the_asking_browser_hands_the_answer_in_once(self):
        rid = self._start()
        other = self.sign_in(APIClient())
        got = self._answer(rid)
        self.assertEqual(self._hand_in(got, other).status_code, 403)
        self.assertEqual(self._hand_in(got).status_code, 200)
        self.assertGreater(self.client.get(URL).json()["seconds_left"], 290)
        self.assertEqual(self.reveal().status_code, 200)
        self.assertEqual(self.reveal(other).status_code, 403)
        proved(self.client, ago=1000)
        self.assertEqual(self._hand_in(got).status_code, 403)
        self.assertIn("/login", self._answer(rid)["Location"])

    def test_a_sign_in_in_another_browser_proves_nothing(self):
        """A copied cookie asks, and the person themselves is sent the link: they
        sign in there, in their own browser and even their own session."""
        got = self._answer(self._start())
        self.assertEqual(self.client.get(URL).json()["seconds_left"], 0)
        person = APIClient()
        person.cookies["sessionid"] = self.client.cookies["sessionid"].value
        self.assertEqual(self._hand_in(got, person).json()["code"], "not_here")
        self.assertEqual(self.reveal().status_code, 403)

    def test_another_person_or_an_old_sign_in_does_not_count(self):
        self.assertIn("problem", self._answer(self._start(), subject="u-2")["Location"])
        old = datetime.fromtimestamp(time.time() - 3600, UTC)
        self.assertIn("problem", self._answer(self._start(), at=old)["Location"])
        self.assertEqual(self.client.get(URL).json()["seconds_left"], 0)


class DirectoryProofTests(_Base):
    def test_the_directory_checks_the_password(self):
        self.user.set_unusable_password()
        self.user.save()
        UserProfile.objects.filter(pk=self.profile.pk).update(auth_source="ldap")
        self.user = User.objects.get(pk=self.user.pk)
        self.sign_in()
        self.assertEqual(self.client.get(URL).json()["method"], "password")
        with mock.patch.object(prove, "authenticate", return_value=self.user) as check:
            r = self.client.post(URL, {"password": "directory"}, format="json")
        self.assertEqual(r.status_code, 200)
        self.assertEqual(check.call_args.kwargs, {"username": "root", "password": "directory"})
