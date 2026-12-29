"""What isn't text, or can't be saved as text, gets the same answer as a wrong
password or link, not a server error (#639)."""
from __future__ import annotations

import json
import re
from pathlib import Path
from unittest import mock

from django.conf import settings
from django.contrib.auth.models import User
from django.core.cache import cache
from django.test import Client, SimpleTestCase, TestCase
from django.utils.http import urlsafe_base64_encode

from auth_api.models import UserProfile

WRONG = [5, 1.5, True, [[1]], {"a": 1}, "a\0b", "\ud800", None]
DEEP = "[" * 200_000
DEEP_OBJECT = '{"username": ' * 50_000


class WrongInputTests(TestCase):
    def setUp(self):
        cache.clear()
        self.user = User.objects.create_user("ada", email="a@example.com", password="Str0ngPazz99")
        UserProfile.objects.create(user=self.user)
        self.client = Client(raise_request_exception=False)
        on = mock.patch("auth_api.password_api.reset_available", return_value=True)
        on.start()
        self.addCleanup(on.stop)

    def _post(self, url, body):
        body = body if isinstance(body, str) else json.dumps(body)
        return self.client.post(url, body, content_type="application/json")

    def test_login(self):
        for value in WRONG:
            for body in ({"username": value, "password": "x"},
                         {"username": "ada", "password": value}):
                cache.clear()
                with self.subTest(body=body):
                    r = self._post("/api/auth/login/", body)
                    self.assertEqual(r.status_code, 400, r.content)
                    self.assertEqual(r.json()["detail"], "Invalid username or password.")

    def test_the_other_forms(self):
        uid = urlsafe_base64_encode(str(self.user.pk).encode())
        for url, fields in (
            ("/api/auth/set-password/", ("uid", "token", "password")),
            ("/api/auth/password-reset/", ("identifier",)),
            ("/api/auth/password-reset/confirm/", ("uid", "token", "password")),
        ):
            for field in fields:
                for value in WRONG:
                    cache.clear()
                    with self.subTest(url=url, field=field, value=value):
                        body = {**dict.fromkeys(fields, "x-y"), "uid": uid, field: value}
                        self.assertLess(self._post(url, body).status_code, 500)

    def test_a_code_and_a_new_password(self):
        self.client.force_login(self.user)
        profile = self.user.profile
        profile.secrets = {"totp_pending": "JBSWY3DPEHPK3PXP"}
        profile.save()
        for value in WRONG:
            cache.clear()
            s = self.client.session
            s["mfa_pending"] = {"user_id": self.user.pk, "exp": 9e12, "methods": ["totp"]}
            s.save()
            for url, body in (
                ("/api/auth/mfa/verify/", {"method": "totp", "code": value}),
                ("/api/auth/mfa/verify/", {"method": value, "code": "1"}),
                ("/api/auth/mfa/totp/confirm/", {"code": value}),
                ("/api/auth/password/change/", {"current_password": value, "new_password": "x"}),
                ("/api/auth/password/change/",
                 {"current_password": "Str0ngPazz99", "new_password": value}),
                ("/api/auth/prove/", {"password": value}),
            ):
                with self.subTest(url=url, body=body):
                    r = self._post(url, body)
                    self.assertIn(r.status_code, (400, 401, 403, 429), r.content)

    def test_json_nested_too_deep(self):
        for url in ("/api/auth/login/", "/api/auth/set-password/", "/api/auth/password-reset/",
                    "/api/auth/password-reset/confirm/"):
            for body in (DEEP, DEEP_OBJECT):
                with self.subTest(url=url):
                    self.assertEqual(self._post(url, body).status_code, 400)
        self.assertEqual(self._post("/api/csp-report/", DEEP).status_code, 204)
        self.client.force_login(self.user)
        for url in ("/api/me/prefs/", "/api/me/avatar/"):
            r = self.client.put(url, DEEP, content_type="application/json")
            self.assertLess(r.status_code, 500, url)

    def test_signing_in_still_works(self):
        r = self._post("/api/auth/login/", {"username": " ada ", "password": "Str0ngPazz99"})
        self.assertEqual((r.status_code, r.json()), (200, {"ok": True}))


#: These read what another server answers.
OTHER_SERVERS = ("model_pack_install.py",)


class BodyReaderGuardTests(SimpleTestCase):
    def test_every_view_reads_json_the_same_way(self):
        """``json.loads`` of a body and REST framework's own parser both fall
        over JSON that is nested too deep: core.json_body and api.parsers
        don't."""
        wrong = re.compile(
            r"(?<!json_body)(?<!\w)json\.loads\((?:\w+\.)?(?:raw_)?body\b"
            r"|rest_framework\.parsers import [^\n]*\bJSONParser")
        found = []
        for path in Path(settings.BASE_DIR).glob("*/*.py"):
            if path.name.startswith("tests") or path.name in ("parsers.py", *OTHER_SERVERS) \
                    or path.parent.name in ("danbyte_checks", "vulnerabilities"):
                continue
            if wrong.search(path.read_text()):
                found.append(f"{path.parent.name}/{path.name}")
        self.assertEqual(found, [])
