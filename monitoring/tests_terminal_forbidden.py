"""``DANBYTE_TERMINAL_ALLOWED=False``: every way to a terminal is closed, for a
superuser too, whatever the setting says."""
from __future__ import annotations

import asyncio
from pathlib import Path

from django.apps import apps
from django.conf import settings
from django.contrib.auth.models import User
from django.core.cache import cache
from django.test import SimpleTestCase, TestCase, override_settings
from rest_framework.test import APIClient

from core.models import DeploymentSettings
from danbyte.env_switch import allowed

from . import terminal_list
from .ssh_sessions import registry
from .terminal_login import FORBIDDEN
from .tests_ssh_sessions import _Sessions, signed_in


class SwitchTests(SimpleTestCase):
    def test_only_a_clear_yes_allows(self):
        for raw in (None, "True", "true", " YES ", "1", "on"):
            self.assertEqual(allowed(raw), (True, True), raw)
        for raw in ("False", "0", "no", " off "):
            self.assertEqual(allowed(raw), (False, True), raw)
        for raw in ("", " ", "flase", "enabled", "True # for now", "2"):
            self.assertEqual(allowed(raw), (False, False), raw)

    def test_a_value_nobody_understands_is_logged_at_start(self):
        with override_settings(TERMINAL_ALLOWED=False, TERMINAL_ALLOWED_UNDERSTOOD=False), \
                self.assertLogs("monitoring.apps", "ERROR") as got:
            apps.get_app_config("monitoring").ready()
        self.assertIn("DANBYTE_TERMINAL_ALLOWED", got.output[0])
        with self.assertNoLogs("monitoring.apps", "ERROR"):
            apps.get_app_config("monitoring").ready()

    def test_docker_hands_it_on(self):
        """Compose passes on only what it names. Without a colon, an empty
        value stays empty and forbids."""
        text = (Path(settings.BASE_DIR) / "docker-compose.prod.yml").read_text()
        self.assertIn(
            "DANBYTE_TERMINAL_ALLOWED: ${DANBYTE_TERMINAL_ALLOWED-True}", text)


class SocketTests(_Sessions):
    def setUp(self):
        super().setUp()
        self.boss = User.objects.create_superuser("boss", "b@x.y", "x")

    def test_it_does_not_open(self):
        for user in (self.ann, self.boss):
            cookie = signed_in(user, self.tenant)

            async def scene(host, cookie=cookie):
                page = self.page(cookie)
                await page.open()
                return await page.get("error"), len(registry.sessions)

            with self.subTest(user=user.username), override_settings(TERMINAL_ALLOWED=False):
                said, open_now = self.run_(scene)
                self.assertEqual((said["m"], open_now), ("The SSH terminal is turned off.", 0))

    def test_an_open_one_ends_and_is_not_picked_up(self):
        async def scene(_host):
            page = await self.opened()
            session = next(iter(registry.sessions.values()))
            with override_settings(TERMINAL_ALLOWED=False):
                _again, early = await self.resume(page.ready)
                said = await page.get("end")
                _page, late = await self.resume(page.ready)
            return early["t"], said, late["t"], session.conn.is_closed()

        early, said, late, closed = self.run_(scene)
        self.assertEqual((early, said["code"], said["m"], late, closed),
                         ("gone", "off", FORBIDDEN, "gone", True))

    def test_one_without_a_window_is_not_picked_up(self):
        async def scene(_host):
            page = await self.opened()
            await page.leave()
            with override_settings(TERMINAL_ALLOWED=False):
                _page, said = await self.resume(page.ready)
                await asyncio.sleep(0)
            return said["t"]

        self.assertEqual(self.run_(scene), "gone")

    def test_the_logins_and_the_list(self):
        cache.set(terminal_list.KEY, {}, 5)
        self.addCleanup(cache.delete, terminal_list.KEY)
        c = APIClient(HTTP_HOST="danbyte.test")
        c.force_login(self.boss)
        s = c.session
        s["current_tenant_id"] = str(self.tenant.pk)
        s.save()
        logins = f"/api/monitoring/terminal-logins/?device={self.device.pk}"
        here = f"/api/me/logins/here/?device={self.device.pk}"

        def codes():
            return [c.get(logins).status_code, c.get("/api/terminal-sessions/").status_code]

        self.assertEqual(codes(), [200, 200])
        with override_settings(TERMINAL_ALLOWED=False):
            self.assertEqual(codes(), [403, 403])
            r = c.post("/api/terminal-sessions/x/end/", {}, format="json")
            self.assertEqual((r.status_code, r.json()["detail"]), (403, FORBIDDEN))
            self.assertFalse(c.get("/api/me/logins/").json()["terminal_on"])
            self.assertFalse(c.get("/api/me/").json()["ssh_terminal_enabled"])
            r = c.get(here)
            self.assertEqual((r.status_code, r.json().get("may_connect")), (200, False))


class SettingTests(TestCase):
    URL = "/api/deployment/email/"

    def setUp(self):
        self.c = APIClient()
        self.c.force_login(User.objects.create_superuser("boss", "b@x.y", "x"))

    def stored(self):
        return DeploymentSettings.objects.get().ssh_terminal_enabled

    def put(self, **body):
        return self.c.put(self.URL, body, format="json")

    def test_nobody_turns_it_on(self):
        with override_settings(TERMINAL_ALLOWED=False):
            r = self.put(ssh_terminal_enabled=True)
            self.assertEqual((r.status_code, list(r.json())), (400, ["ssh_terminal_enabled"]))
        self.assertFalse(DeploymentSettings.load().ssh_terminal_enabled)
        r = self.put(ssh_terminal_enabled=True)
        self.assertEqual((r.status_code, r.json()["ssh_terminal_enabled"],
                          r.json()["ssh_terminal_locked"]), (200, True, False))

    def test_shown_off_and_what_was_stored_stays(self):
        self.put(ssh_terminal_enabled=True)
        with override_settings(TERMINAL_ALLOWED=False):
            got = self.c.get(self.URL).json()
            self.assertEqual((got["ssh_terminal_enabled"], got["ssh_terminal_locked"]),
                             (False, True))
            # The whole answer sent back, as a script does, with one thing changed.
            r = self.put(ssh_terminal_enabled=False, ssh_terminal_per_person=3)
            self.assertEqual((r.status_code, r.json()["ssh_terminal_enabled"]), (200, False))
        self.assertTrue(self.stored())
        self.assertTrue(DeploymentSettings.load().terminal_on)

    def test_the_field_is_asked_nowhere_else(self):
        """``terminal_on`` knows the server's switch, the field doesn't."""
        may = {"core/models.py", "core/deployment.py", "monitoring/ssh_sessions.py",
               "audit/access.py"}
        found = set()
        for app in ("api", "assistant", "audit", "auth_api", "core", "integrations", "monitoring",
                    "planning"):
            for path in (Path(settings.BASE_DIR) / app).rglob("*.py"):
                name = path.relative_to(settings.BASE_DIR).as_posix()
                if "/migrations/" not in name and "/tests" not in name and (
                        "ssh_terminal_enabled" in path.read_text()):
                    found.add(name)
        # Two more name it: the key in /api/me/ and a docstring.
        self.assertEqual(found - may, {"auth_api/views.py", "monitoring/ssh_terminal_consumer.py"})
