from unittest import mock

from django.core.management import CommandError, call_command
from django.db import OperationalError
from django.test import SimpleTestCase


class WaitForDbTests(SimpleTestCase):
    databases = {"default"}

    def test_returns_once_the_database_answers(self):
        calls = {"n": 0}

        def flaky():
            calls["n"] += 1
            if calls["n"] < 3:
                raise OperationalError("the database system is starting up")

        with mock.patch("django.db.backends.base.base.BaseDatabaseWrapper.ensure_connection",
                        side_effect=flaky), mock.patch("time.sleep"):
            call_command("wait_for_db", timeout=60)
        self.assertEqual(calls["n"], 3)

    def test_gives_up_after_the_timeout(self):
        with mock.patch("django.db.backends.base.base.BaseDatabaseWrapper.ensure_connection",
                        side_effect=OperationalError("down")), mock.patch("time.sleep"):
            with self.assertRaises(CommandError):
                call_command("wait_for_db", timeout=0)
