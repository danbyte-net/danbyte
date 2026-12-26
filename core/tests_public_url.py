"""Danbyte's own address: what may be stored, what is offered, and that no
Host header ever puts a link in somebody's mail (core.public_url)."""
from __future__ import annotations

from django.contrib.auth import get_user_model
from django.core import mail
from django.test import RequestFactory, SimpleTestCase, TestCase, override_settings
from rest_framework.test import APITestCase

from auth_api.login_api import NoAddress, build_set_password_url
from core import public_url as pu
from core.models import DeploymentSettings, Organization, Tenant, TenantSettings

NAMED = ["danbyte.acme.com", "192.0.2.10", "localhost", "[2001:db8::1]"]


def _set(value: str) -> None:
    dep = DeploymentSettings.load()
    dep.public_base_url = value
    dep.save()


class CleanTests(SimpleTestCase):
    def test_good_ones(self):
        for said, kept in (
            (" https://danbyte.acme.com/ ", "https://danbyte.acme.com"),
            ("http://192.0.2.10:8080", "http://192.0.2.10:8080"),
            ("https://[2001:db8::1]:8443", "https://[2001:db8::1]:8443"),
            ("https://acme.com/danbyte/", "https://acme.com/danbyte"), ("", "")):
            self.assertEqual(pu.clean(said), kept)

    def test_bad_ones(self):
        for said in ("danbyte.acme.com", "javascript:alert(1)", "ftp://a.b", "https://",
                     "https://user:pw@evil.example", "https://a.b/?x=1", "https://a.b/#x",
                     "https://a.b?", "https://a b", "https://a.b\"onclick=", "https://a.b:port",
                     "https://a.b\\@evil", "https://a.b\nBcc: x"):
            with self.subTest(said), self.assertRaises(ValueError):
                pu.clean(said)


@override_settings(ALLOWED_HOSTS=NAMED, PUBLIC_ALLOWED_HOSTS=NAMED, INTERNAL_HOST="")
class OfferTests(TestCase):
    def offer(self, host, secure=True, **headers):
        return pu.proposed(RequestFactory().get("/", HTTP_HOST=host, secure=secure, **headers))

    def test_the_address_the_browser_uses(self):
        self.assertEqual(self.offer("danbyte.acme.com"), "https://danbyte.acme.com")
        self.assertEqual(self.offer("192.0.2.10:8443"), "https://192.0.2.10:8443")
        self.assertEqual(self.offer("192.0.2.10", secure=False), "http://192.0.2.10")
        self.assertEqual(self.offer("[2001:db8::1]:8443"), "https://[2001:db8::1]:8443")

    def test_not_one_nobody_else_reaches(self):
        self.assertEqual(self.offer("localhost:3000"), "")
        with override_settings(ALLOWED_HOSTS=["127.0.0.1", "0.0.0.0", "[::1]"]):
            for host in ("127.0.0.1:8000", "0.0.0.0", "[::1]"):
                self.assertEqual(self.offer(host), "", host)

    def test_a_host_nobody_named(self):
        for host in ("evil.example", "danbyte.acme.com.evil.example", "evil.example:443",
                     "danbyte.acme.com@evil.example", "danbyte.acme.com/x", "a b", "", "@"):
            self.assertEqual(self.offer(host), "", host)

    def test_a_wildcard_names_nobody(self):
        for hosts in (["*"], [".acme.com"], ["localhost", "*"]):
            with override_settings(ALLOWED_HOSTS=hosts):
                self.assertEqual(self.offer("danbyte.acme.com"), "", hosts)
        # Beside a wildcard, a name in the list is still the operator's.
        with override_settings(ALLOWED_HOSTS=["danbyte.acme.com", "*"]):
            self.assertEqual(self.offer("danbyte.acme.com"), "https://danbyte.acme.com")
            self.assertEqual(self.offer("evil.example"), "")

    def test_forwarded_host_is_not_read(self):
        for more in ({"HTTP_X_FORWARDED_HOST": "evil.example"},
                     {"HTTP_FORWARDED": "host=evil.example"},
                     {"HTTP_X_FORWARDED_PORT": "666"}):
            self.assertEqual(self.offer("danbyte.acme.com", **more), "https://danbyte.acme.com")
        with override_settings(USE_X_FORWARDED_HOST=True):
            self.assertEqual(self.offer("evil.example",
                                        HTTP_X_FORWARDED_HOST="danbyte.acme.com"), "")
            self.assertEqual(self.offer("danbyte.acme.com",
                                        HTTP_X_FORWARDED_HOST="evil.example"), "")

    def test_the_name_only_the_server_uses(self):
        with override_settings(ALLOWED_HOSTS=[*NAMED, "backend"], INTERNAL_HOST="backend"):
            self.assertEqual(self.offer("backend:8000"), "")

    def test_nothing_is_offered_once_it_is_set(self):
        _set("https://danbyte.acme.com")
        self.assertEqual(self.offer("192.0.2.10"), "")

    def test_no_request_changes_it(self):
        self.offer("danbyte.acme.com")
        self.assertEqual(pu.public_url(), "")
        self.assertEqual(pu.link("/alerts"), "")

    def test_one_stored_before_and_unusable_counts_as_none(self):
        _set("danbyte.acme.com")
        self.assertEqual(pu.public_url(), "")
        self.assertEqual(self.offer("danbyte.acme.com"), "https://danbyte.acme.com")


@override_settings(ALLOWED_HOSTS=[*NAMED, "testserver"], INTERNAL_HOST="")
class SettingsPageTests(APITestCase):
    URL = "/api/deployment/email/"

    def setUp(self):
        self.admin = get_user_model().objects.create_superuser("admin", "admin@acme.com", "pw")
        self.client.force_login(self.admin)

    def read(self, host="danbyte.acme.com"):
        return self.client.get(self.URL, HTTP_HOST=host, secure=True).json()

    def test_offered_confirmed_and_then_used(self):
        got = self.read()
        self.assertEqual((got["public_base_url"], got["links_to"], got["address_proposed"]),
                         ("", "", "https://danbyte.acme.com"))
        # The page sends the whole form back with the one press.
        r = self.client.put(self.URL, {**got, "public_base_url": got["address_proposed"]},
                            format="json", HTTP_HOST="192.0.2.10", secure=True)
        self.assertEqual(r.status_code, 200, r.content)
        got = self.read()
        self.assertEqual((got["links_to"], got["address_proposed"]),
                         ("https://danbyte.acme.com", ""))

    def test_the_offer_is_not_written_by_saving_something_else(self):
        self.client.put(self.URL, {**self.read(), "deployment_name": "Acme"}, format="json",
                        HTTP_HOST="danbyte.acme.com", secure=True)
        self.assertEqual(DeploymentSettings.load().public_base_url, "")

    def test_a_bad_one_is_refused_with_what_is_wrong(self):
        r = self.client.put(self.URL, {"public_base_url": "danbyte.acme.com"}, format="json")
        self.assertEqual(r.status_code, 400)
        self.assertIn("https://", str(r.json()["public_base_url"]))

    def test_an_old_bad_one_does_not_stop_other_settings(self):
        _set("danbyte.acme.com")
        r = self.client.put(self.URL, {**self.read(), "deployment_name": "Acme"}, format="json")
        self.assertEqual(r.status_code, 200, r.content)

    def test_only_whoever_manages_the_installation(self):
        self.client.force_login(get_user_model().objects.create_user("bo", "bo@acme.com", "pw"))
        self.assertEqual(self.client.get(self.URL).status_code, 403)
        self.assertEqual(self.client.put(
            self.URL, {"public_base_url": "https://evil.example"}, format="json").status_code, 403)

    def test_the_test_mail_says_it(self):
        r = self.client.post("/api/deployment/email/test/", {"to": "a@acme.com"}, format="json")
        self.assertEqual((r.status_code, r.json()["links"]), (200, False), r.content)
        self.assertEqual(mail.outbox[0].subject, "Test: email works, but links are missing")
        self.assertIn(pu.MISSING, mail.outbox[0].body)
        _set("https://danbyte.acme.com")
        self.client.post("/api/deployment/email/test/", {"to": "a@acme.com"}, format="json",
                         HTTP_HOST="192.0.2.10")
        self.assertIn("https://danbyte.acme.com/settings/email", mail.outbox[1].body)
        self.assertNotIn("192.0.2.10", mail.outbox[1].body + str(mail.outbox[1].alternatives))

    def test_the_other_scopes_are_told(self):
        tenant = Tenant.objects.create(
            name="T", slug="t", org=Organization.objects.create(name="O", slug="o"))
        TenantSettings.for_tenant(tenant)
        s = self.client.session
        s["current_tenant_id"] = str(tenant.pk)
        s.save()
        got = self.client.get("/api/tenant-settings/").json()
        self.assertEqual(got["deployment_defaults"]["links_to"], "")


class InviteLinkTests(APITestCase):
    """The link carries a token: whoever chooses its host gets the account."""

    def setUp(self):
        self.admin = get_user_model().objects.create_superuser("admin", "admin@acme.com", "pw")
        self.jo = get_user_model().objects.create_user("jo", "jo@acme.com")
        self.client.force_login(self.admin)

    def send(self, host):
        return self.client.post(f"/api/users/{self.jo.pk}/send-reset/", HTTP_HOST=host)

    def test_a_planted_host_sends_nothing(self):
        with override_settings(ALLOWED_HOSTS=["*"]):
            request = RequestFactory().get("/", HTTP_HOST="evil.example")
            with self.assertRaises(NoAddress):
                build_set_password_url(request, self.jo)
            r = self.send("evil.example")
        self.assertEqual(r.status_code, 400, r.content)
        self.assertIn("own address", r.json()["detail"])
        self.assertEqual(mail.outbox, [])

    def test_the_own_address_wins_over_every_host(self):
        _set("https://danbyte.acme.com")
        with override_settings(ALLOWED_HOSTS=["*"]):
            self.assertEqual(self.send("evil.example").status_code, 200)
        body = mail.outbox[0].body + str(mail.outbox[0].alternatives)
        self.assertIn("https://danbyte.acme.com/set-password?uid=", mail.outbox[0].body)
        self.assertNotIn("evil", body)

    def test_a_named_host_still_works_without_an_address(self):
        with override_settings(ALLOWED_HOSTS=NAMED):
            self.assertEqual(self.send("192.0.2.10:8443").status_code, 200)
        self.assertIn("http://192.0.2.10:8443/set-password?uid=", mail.outbox[0].body)

    def test_no_account_is_made_when_the_invite_cannot_go(self):
        body = {"username": "kim", "email": "kim@acme.com", "send_invite": True}
        with override_settings(ALLOWED_HOSTS=["*"]):
            r = self.client.post("/api/users/", body, format="json", HTTP_HOST="evil.example")
        self.assertEqual(r.status_code, 400, r.content)
        self.assertIn("send_invite", r.json())
        self.assertFalse(get_user_model().objects.filter(username="kim").exists())
        self.assertEqual(mail.outbox, [])

    def test_an_invitation_and_a_new_password_read_differently(self):
        _set("https://danbyte.acme.com")
        self.send("testserver")
        self.assertIn("invited", mail.outbox[0].subject)
        self.jo.set_password("an old password")
        self.jo.save()
        self.send("testserver")
        self.assertIn("new password", mail.outbox[1].subject)
