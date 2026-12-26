"""Database session settings (#443)."""
import json
import os
import subprocess
import sys

from django.conf import settings
from django.db import connection
from django.test import SimpleTestCase, TestCase


class JitOffTests(TestCase):
    def test_sessions_run_without_jit(self):
        # A wide list query crossed jit_above_cost and paid seconds of JIT
        # compile on every request; Danbyte's sessions turn JIT off.
        with connection.cursor() as cur:
            cur.execute("SHOW jit")
            self.assertEqual(cur.fetchone()[0], "off")


class JitOptionTests(SimpleTestCase):
    def test_option_is_on_the_connection_settings(self):
        self.assertEqual(settings.DATABASES["default"]["OPTIONS"].get("options"), "-c jit=off")


#: What the process ends up with on a connection it opens itself, whether it
#: takes that for its children, and how the database names it.
_PROBE = (
    "import importlib, json, os, sys; importlib.import_module(sys.argv[1]); import django; "
    "django.setup(); from django.db import connection as c; k = c.cursor(); "
    "k.execute(\"SELECT current_setting('lock_timeout'), current_setting('application_name')\"); "
    "print(json.dumps([*k.fetchone(), 'DANBYTE_WSGI_SERVER' in os.environ]))"
)


def session_of(module: str, **env) -> list:
    base = {k: v for k, v in os.environ.items()
            if k not in ("DB_LOCK_TIMEOUT", "DB_JIT", "DANBYTE_WSGI_SERVER")}
    base.update(DJANGO_SETTINGS_MODULE="danbyte.settings",
                DB_NAME=settings.DATABASES["default"]["NAME"], **env)
    out = subprocess.run(  # noqa: S603
        [sys.executable, "-c", _PROBE, module], env=base, cwd=settings.BASE_DIR,
        capture_output=True, text=True, timeout=120, check=True)
    return json.loads(out.stdout.strip().splitlines()[-1])


class WaitingForARowTests(SimpleTestCase):
    """Only a web request gives up waiting for a row (#602)."""

    databases = {"default"}

    def test_the_web_app(self):
        # Also that what it starts - an upgrade - is not taken for the web.
        self.assertEqual(session_of("danbyte.wsgi"), ["10s", "danbyte-web", False])

    def test_whatever_jit_is_set_to(self):
        """A pooler may refuse the option JIT is switched off with; the limit is
        no part of it."""
        self.assertEqual(session_of("danbyte.wsgi", DB_JIT="on")[0], "10s")

    def test_it_can_be_set_and_left_out(self):
        self.assertEqual(session_of("danbyte.wsgi", DB_LOCK_TIMEOUT="25")[0], "25s")
        self.assertEqual(session_of("danbyte.wsgi", DB_LOCK_TIMEOUT="0")[0], "0")

    def test_nobody_else(self):
        """daphne, and what workers, the scheduler and commands load."""
        for module in ("danbyte.asgi", "danbyte.settings"):
            self.assertEqual(session_of(module), ["0", "danbyte", False], module)
