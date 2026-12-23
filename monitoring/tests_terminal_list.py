"""The administrators' list of open SSH terminals (monitoring.terminal_list):
who sees what, ending one, and a cache that comes and goes. The sessions are
real ones, against the SSH server of the tests."""
from __future__ import annotations

import asyncio
import json
from unittest import mock

from channels.db import database_sync_to_async
from django.contrib.auth.models import User
from django.core.cache import cache
from rest_framework.test import APIClient

from audit.models import ChangeLogEntry
from auth_api.models import ObjectPermission, UserProfile

from . import ssh_sessions, terminal_list
from .tests_ssh_fake import PASSWORD
from .tests_ssh_sessions import _Sessions

LIST = "/api/terminal-sessions/"


class TerminalListTests(_Sessions):
    def setUp(self):
        super().setUp()
        cache.delete(terminal_list.KEY)
        self.addCleanup(cache.delete, terminal_list.KEY)
        p = mock.patch.object(terminal_list, "EVERY", 0.05)
        p.start()
        self.addCleanup(p.stop)
        self.boss = User.objects.create_superuser("boss", "b@x.y", "x")

    def tenant_admin(self, tenant, name="local", also=("device",)):
        user = User.objects.create_user(name, password="x")
        UserProfile.objects.create(user=user, role="custom").tenants.add(tenant)
        perm = ObjectPermission.objects.create(
            name=f"admin-{name}", object_types=["user", *also], actions=["view", "change"])
        perm.users.add(user)
        perm.tenants.add(tenant)
        return user

    async def call(self, user, path=LIST, body=None, tenant=None):
        def ask():
            c = APIClient(HTTP_HOST="danbyte.test")
            c.force_login(user)
            s = c.session
            s["current_tenant_id"] = str((tenant or self.tenant).pk)
            s.save()
            r = c.get(path) if body is None else c.post(path, body, format="json")
            return r.status_code, r.json()

        return await asyncio.to_thread(self._closed, ask)

    @staticmethod
    def _closed(work):
        from django.db import connection

        try:
            return work()
        finally:
            connection.close()

    async def listed(self, n=1):
        async with asyncio.timeout(5):
            while len(cache.get(terminal_list.KEY) or {}) != n:
                await asyncio.sleep(0.02)

    def test_who_where_as_what_and_since_when(self):
        async def scene(_host):
            page = await self.opened()
            await page.say(t="i", d="hunter2\n")
            await page.shows("got hunter2")
            await asyncio.sleep(0.2)
            return page.ready, await self.call(self.boss), await self.call(
                self.boss, f"{LIST}?user={self.boss.pk}"), repr(cache.get(terminal_list.KEY))

        ready, (code, got), (_c, other), stored = self.run_(scene)
        row = got["results"][0]
        self.assertEqual((code, got["count"], other["count"]), (200, 1, 0))
        self.assertEqual(
            (row["user"], row["host"]["name"], row["login"], row["username"], row["tenant"],
             row["site"], row["waiting"]),
            ("ann", "sw1", "ops, this device", "netadmin", "One", "HQ", False))
        self.assertGreater(row["last_input"], row["since"])
        for word in (ready["token"], ready["id"], PASSWORD, "hunter2", self.key):
            self.assertNotIn(word, stored + json.dumps(got))

    def test_only_who_administers_and_only_their_tenant(self):
        here = self.tenant_admin(self.tenant)
        there = self.tenant_admin(self.other, "elsewhere")
        blind = self.tenant_admin(self.tenant, "blind", also=())

        async def scene(_host):
            page = await self.opened()
            await self.listed()
            ref = next(iter(cache.get(terminal_list.KEY)))
            end = f"{LIST}{ref}/end/"
            out = {
                "local": await self.call(here),
                "elsewhere": await self.call(there, tenant=self.other),
                "blind": await self.call(blind),
                "ann": await self.call(self.ann),
                "end elsewhere": await self.call(there, end, {}, tenant=self.other),
                "end ann": await self.call(self.ann, end, {}),
                "end nothing": await self.call(self.boss, f"{LIST}nope/end/", {}),
            }
            # A request written by hand for another tenant is not taken either.
            cache.set(terminal_list.END + ref, {
                "by": "x", "reason": "", "tenant_id": str(self.other.pk)}, 10)
            await asyncio.sleep(0.3)
            await page.say(t="i", d="still\n")
            await page.shows("got still")
            return out

        out = self.run_(scene)
        self.assertEqual({k: v[0] for k, v in out.items()}, {
            "local": 200, "elsewhere": 200, "blind": 200, "ann": 403,
            "end elsewhere": 404, "end ann": 403, "end nothing": 404})
        self.assertEqual([out[k][1]["count"] for k in ("local", "elsewhere", "blind")], [1, 0, 1])
        # The machine has no name for who may not view it.
        self.assertEqual(out["blind"][1]["results"][0]["host"],
                         {"kind": "device", "id": None, "name": ""})

    def test_the_login_is_for_who_may_view_logins(self):
        """As in Connect and the change log."""
        blind = self.tenant_admin(self.tenant, "nologins")
        sees = self.tenant_admin(self.tenant, "sees", also=("device", "devicecredential"))

        async def scene(_host):
            await self.opened()
            await self.listed()
            return [(await self.call(u))[1]["results"][0] for u in (blind, sees, self.boss)]

        rows = self.run_(scene)
        self.assertEqual([(r["login"], r["username"]) for r in rows], [
            ("Login of the machine", ""), ("ops, this device", "netadmin"),
            ("ops, this device", "netadmin")])
        for row in rows:
            self.assertNotIn("login_of", row)

    def test_ended_with_a_reason(self):
        async def scene(_host):
            page = await self.opened()
            await self.listed()
            ref = next(iter(cache.get(terminal_list.KEY)))
            code = await self.call(self.boss, f"{LIST}{ref}/end/",
                                   {"reason": "Maintenance\x1b[2J\nstarts"})
            return code, (await page.get("end")), (await self.call(self.boss))[1]["count"]

        code, said, left = self.run_(scene)
        self.assertEqual((code, left), ((200, {"ended": True}), 0))
        self.assertEqual((said["code"], said["m"]), (
            "admin", "An administrator ended this session: Maintenance [2J starts"))
        entry = ChangeLogEntry.objects.get(action="disconnect")
        self.assertEqual((entry.changes["ended_by"], entry.user), ("boss", self.ann))
        self.assertIn("Maintenance", entry.changes["ended"])

    def test_a_login_of_ones_own_is_only_that(self):
        def about(source):
            session = mock.Mock(ref="r", started_at=1, input_at=2, holder=None)
            session.about = dict.fromkeys(ssh_sessions._ABOUT, "x") | {
                "login_source": source, "login": "AD admin, yours", "username": "adm-ann"}
            return terminal_list._row(session)

        for source, name in (("personal", "Personal login"), ("typed", "Typed login"),
                             ("something new", "Personal login")):
            row = about(source)
            self.assertEqual((row["login"], row["username"]), (name, ""))
            self.assertNotIn("adm-ann", repr(row))
        self.assertEqual(about("shared")["username"], "adm-ann")

    def test_the_cache_restarts(self):
        async def scene(_host):
            page = await self.opened()
            await self.listed()
            cache.delete(terminal_list.KEY)  # what a restart leaves
            await self.listed()
            ref = next(iter(cache.get(terminal_list.KEY)))
            with mock.patch.object(terminal_list, "_exchange", side_effect=ConnectionError):
                with mock.patch.object(terminal_list, "_listed", side_effect=terminal_list._Away):
                    away = await self.call(self.boss)
                    end = await self.call(self.boss, f"{LIST}{ref}/end/", {})
                await page.say(t="i", d="unharmed\n")
                await page.shows("got unharmed")
            # And a request the other side never took is said, not assumed.
            with (mock.patch.object(terminal_list, "WAIT", 0.5),
                  mock.patch.object(terminal_list, "_exchange", return_value={})):
                lost = await self.call(self.boss, f"{LIST}{ref}/end/", {})
            cache.delete(terminal_list.END + ref)
            await self.listed()
            return away[0], end[0], lost[0], (await self.call(self.boss, f"{LIST}{ref}/end/", {}))[0]

        self.assertEqual(self.run_(scene), (503, 503, 503, 200))

    def test_the_list_goes_with_the_last_and_comes_with_the_next(self):
        async def scene(_host):
            page = await self.opened()
            await self.listed()
            await page.say(t="end")
            await self.listed(0)
            await self.opened()
            await self.listed()
            return True

        self.assertTrue(self.run_(scene))

    def test_a_deleted_account_is_in_the_log_by_name(self):
        async def scene(_host):
            page = await self.opened()
            await database_sync_to_async(User.objects.filter(pk=self.ann.pk).delete)()
            return (await page.get("end"))["m"]

        self.assertEqual(self.run_(scene), "You were signed out.")
        entry = ChangeLogEntry.objects.get(action="disconnect")
        self.assertEqual((entry.user, entry.user_name), (None, "ann"))


