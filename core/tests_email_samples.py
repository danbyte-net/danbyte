"""Every mail has a sample, and each sample is a whole mail: the same facts in
both halves, one button, and why it came - or none of the links while Danbyte
doesn't know its address."""
from __future__ import annotations

import ast
import re
import sys
from html import unescape
from pathlib import Path

from django.conf import settings
from django.test import SimpleTestCase, TestCase

from core.email_samples import SAMPLES, TEMPLATE_KEYS, render_sample
from core.models import DeploymentSettings

ROOT = Path(settings.BASE_DIR)
ADDRESS = "https://danbyte.example.com:8443"

#: What makes a mail: a function that calls one of these writes one.
WRITES = {"compose", "render_layout", "About", "Words"}
#: Django's own ways to send, which skip the layout.
RAW = {"EmailMessage", "EmailMultiAlternatives", "send_mail", "send_mass_mail", "mail_admins"}
#: Functions that only pass on what another one wrote.
PASS_ON = {
    ("core/email.py", "compose"), ("core/email.py", "build_message"),
    ("core/email.py", "send_text_email"),
    ("monitoring/notify.py", "_filled"),
    # Runs while Danbyte is stopped, without Django's settings or templates.
    ("scripts/upgrade/dbtool.py", "mail"),
}
SKIP = {"node_modules", "migrations", ".venv", "site", "staticfiles", "plugins_local", "media"}


def _called(node) -> str:
    f = node.func
    return f.attr if isinstance(f, ast.Attribute) else getattr(f, "id", "")


def _words(node) -> bool:
    """A dict with a "subject" and a "lead": what a mail says, for another
    function to lay out."""
    keys = {k.value for k in node.keys if isinstance(k, ast.Constant)}
    return {"subject", "lead"} <= keys


def writers() -> set[tuple[str, str]]:
    """``(file, function)`` of everything that writes a mail."""
    out = set()
    for path in ROOT.rglob("*.py"):
        rel = path.relative_to(ROOT)
        if SKIP & set(rel.parts) or path.name.startswith(("tests", "test_")) \
                or path.name == "email_samples.py" or "tests" in rel.parts:
            continue
        source = path.read_text()
        if not any(w in source for w in (*WRITES, *RAW, '"lead"')):
            continue
        for func in ast.walk(ast.parse(source)):
            if not isinstance(func, ast.FunctionDef | ast.AsyncFunctionDef):
                continue
            for node in ast.walk(func):
                if isinstance(node, ast.Dict) and _words(node):
                    out.add((str(rel), func.name))
                elif isinstance(node, ast.Call) and _called(node) in WRITES | RAW:
                    mine = _called(node) != "compose" or _ours(node, source)
                    # core.email has a send_mail of its own.
                    raw = _called(node) != "send_mail" or "django.core.mail import send_mail" in source
                    if mine and raw:
                        out.add((str(rel), func.name))
    return out - PASS_ON


def _ours(node, source) -> bool:
    """``ek.compose``, not another module's ``compose``."""
    f = node.func
    return (isinstance(f, ast.Attribute) and getattr(f.value, "id", "") in ("ek", "email")
            or isinstance(f, ast.Name) and "def render_layout" in source)


class EveryMailHasASample(TestCase):
    def test_each_function_that_writes_a_mail_is_run_by_a_sample(self):
        """A new mail: add a Sample to core/email_samples.py that calls the
        function named here."""
        ran = set()

        def seen(frame, event, _arg):
            if event == "call":
                ran.add((frame.f_code.co_filename, frame.f_code.co_name))

        sys.setprofile(seen)
        try:
            for key in TEMPLATE_KEYS:
                render_sample(key)
        finally:
            sys.setprofile(None)
        without = sorted(w for w in writers() if (str(ROOT / w[0]), w[1]) not in ran)
        self.assertEqual(without, [])

    def test_the_search_finds_mails(self):
        found = writers()
        for one in (("planning/change_set_mail.py", "ask_words"),
                    ("deliveries/notify.py", "late_words"),
                    ("monitoring/notify.py", "alert_about"),
                    ("auth_api/login_api.py", "code_mail")):
            self.assertIn(one, found)

    def test_keys_are_unique(self):
        self.assertEqual(len(SAMPLES), len(TEMPLATE_KEYS))


def _plain(html: str) -> str:
    return " ".join(unescape(re.sub(r"<[^>]+>", " ", html)).split())


def _address(value: str) -> None:
    dep = DeploymentSettings.load()
    dep.public_base_url = value
    dep.save()


class WholeMails(TestCase):
    #: Sent to be read, not to lead anywhere.
    NO_BUTTON = {"signin_code", "delivery_mailbox", "password_reset"}
    #: Only sent when there is an address.
    LINK_IS_THE_MAIL = {"invite", "password_link", "password_reset"}

    def each(self):
        return [(key, *render_sample(key)) for key in TEMPLATE_KEYS]

    def test_with_an_address(self):
        _address(ADDRESS)
        for key, subject, html, text in self.each():
            self.assertNotIn("\n", subject)
            self.assertLess(len(subject), 160, key)
            links = set(re.findall(r'href="([^"]+)"', html))
            self.assertTrue(all(unescape(u).startswith(f"{ADDRESS}/") for u in links), links)
            for url in links:
                self.assertIn(unescape(url), text, key)
            buttons = html.count("display:inline-block;padding:10px 18px;")
            self.assertEqual(buttons, 0 if key in self.NO_BUTTON else 1, key)

    def test_without_an_address(self):
        _address("")
        for key, _subject, html, text in self.each():
            if key not in self.LINK_IS_THE_MAIL:
                self.assertNotIn("href=", html, key)
                self.assertNotIn("://", text, key)
            self.assertNotIn('href="/', html)

    def test_the_text_says_what_the_html_says(self):
        _address(ADDRESS)
        for key, _subject, html, text in self.each():
            body = html.split("</h1>")[-1]
            said = " ".join(text.split())
            for value in re.findall(r"<td[^>]*border-bottom:1px solid #f1f1f3;\">([^<]+)</td>", body):
                self.assertIn(" ".join(unescape(value).split()), said, key)

    def test_everyone_is_told_why(self):
        _address(ADDRESS)
        for key, _subject, html, _text in self.each():
            self.assertNotIn("notification list", html)
            if key != "password_reset":
                self.assertRegex(_plain(html.split("Sent by")[-1]), r"\. \S.{10,}", key)


class RawSendingTests(SimpleTestCase):
    def test_nothing_sends_past_the_layout(self):
        """Mail goes out through core.email: the tenant's server, the logo,
        the text half and the names a reader may see."""
        raw = set()
        for rel, name in writers():
            tree = ast.parse((ROOT / rel).read_text())
            for func in ast.walk(tree):
                if isinstance(func, ast.FunctionDef) and func.name == name and any(
                        isinstance(n, ast.Call) and _called(n) in RAW - {"send_mail"}
                        for n in ast.walk(func)):
                    raw.add((rel, name))
        self.assertEqual(raw, set())
