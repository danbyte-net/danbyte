"""The sign-in at Entra ID that everything Azure shares (#626)."""
from __future__ import annotations

from unittest import mock

import requests
from django.test import TestCase

from . import entra


def _resp(status=200, body=None, text=""):
    r = mock.Mock(status_code=status, text=text)
    r.json.return_value = body if body is not None else {}
    return r


def _token(value="T", lifetime=3600):
    return _resp(200, {"access_token": value, "expires_in": lifetime})


class EntraTests(TestCase):
    def setUp(self):
        entra.clear_token_cache()
        self.addCleanup(entra.clear_token_cache)
        self.post = mock.Mock(side_effect=[_token("A"), _token("B"), _token("C")])

    def app(self, **kw):
        base = {"directory_id": "dir", "client_id": "app", "client_secret": "s3cret",
                "scope": "https://ai.azure.com/.default", "service": "Azure OpenAI",
                "post": self.post}
        return entra.App(**{**base, **kw})

    def failing(self, answer, **kw):
        self.post.side_effect = answer if isinstance(answer, Exception) else [answer]
        with self.assertRaises(entra.EntraError) as caught:
            self.app(**kw).token()
        self.assertNotIn("s3cret", str(caught.exception))
        return caught.exception

    def test_what_is_sent(self):
        self.assertEqual(self.app().token(), "A")
        args, kw = self.post.call_args
        self.assertEqual(args[0], "https://login.microsoftonline.com/dir/oauth2/v2.0/token")
        self.assertEqual(kw["data"]["grant_type"], "client_credentials")
        self.assertEqual(kw["data"]["scope"], "https://ai.azure.com/.default")
        self.assertIs(kw["allow_redirects"], False)

    def test_one_token_until_it_is_about_to_expire(self):
        with mock.patch("core.entra.time.monotonic", return_value=0.0) as clock:
            self.assertEqual(self.app().token(), "A")
            clock.return_value = 3299.0
            self.assertEqual(self.app().token(), "A")
            clock.return_value = 3301.0
            self.assertEqual(self.app().token(), "B")
        self.assertEqual(self.app(scope="other").token(), "C")  # never another's token

    def test_renew_signs_in_again(self):
        self.app().token()
        self.assertEqual(self.app().token(renew=True), "B")
        self.assertEqual(self.app().token(), "B")

    def test_the_reason_in_plain_words(self):
        for code, words in entra.REASONS.items():
            exc = self.failing(_resp(401, text=f"AADSTS{code}: s3cret is wrong"))
            self.assertEqual((exc.status, exc.reason), (401, words))
        # AADSTS700016 is no AADSTS7000161.
        self.assertEqual(self.failing(_resp(400, text="AADSTS7000161: x")).reason, "")

    def test_no_answer_and_a_wrong_answer(self):
        self.assertIn("unreachable", str(self.failing(requests.ConnectionError("down"))))
        for r in (_resp(302), _resp(200, []), _resp(200, {}), _resp(200, {"access_token": 5})):
            self.failing(r)

    def test_https_only_and_behind_the_guard(self):
        self.failing(_token(), authority="http://login.example")
        self.post.assert_not_called()
        app = entra.App(directory_id="d", client_id="c", client_secret="s", scope="x",
                        service="Azure", authority="https://10.0.0.5")
        with self.assertRaises(entra.EntraError) as caught:
            app.token()
        self.assertIn("non-public", str(caught.exception))
        self.assertNotIn("s3cret", repr(self.app()))
