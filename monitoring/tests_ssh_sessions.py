"""The life of a browser SSH session (monitoring.ssh_sessions): its bounds, its
rights while it lives, and who can pick it up. Against a real SSH server in the
test, through the whole WebSocket stack with cookies and Origin."""
from __future__ import annotations

import asyncio
import contextlib
import json
from importlib import import_module
from unittest import mock

from channels.testing import WebsocketCommunicator
from django.conf import settings
from django.contrib.auth.models import User
from django.test import TransactionTestCase, override_settings

from api.models import Device, IPAddress, Prefix, Site
from audit.models import ChangeLogEntry
from auth_api.models import ObjectPermission, UserProfile
from core.models import DeploymentSettings, Organization, Tenant

from . import host_key_trust, ssh_sessions
from .models import DeviceCredential, SSHHostKey, StoredSecret
from .ssh_sessions import registry
from .tests_ssh_fake import PASSWORD, FakeHost, signed_in

ORIGIN = "https://danbyte.test"


class Page:
    """One tab: a socket and what it was sent."""

    all: list[Page] = []

    def __init__(self, path, cookie, origin=ORIGIN):
        from danbyte.asgi import application

        headers = [(b"cookie", f"{settings.SESSION_COOKIE_NAME}={cookie}".encode())]
        if origin:
            headers.append((b"origin", origin.encode()))
        self.ws = WebsocketCommunicator(application, path, headers=headers)
        self.frames, self.text, self.ready = [], "", None
        Page.all.append(self)

    async def open(self) -> bool:
        return (await self.ws.connect(timeout=15))[0]

    async def say(self, **msg):
        await self.ws.send_to(json.dumps(msg))

    async def get(self, kind, timeout=15, stamps=True) -> dict:
        """Read on until a frame of ``kind``; returns stamps as a browser does."""
        async with asyncio.timeout(timeout):
            while True:
                event = await self.ws.receive_output(timeout)
                if event["type"] == "websocket.close":
                    raise ConnectionError(self.frames[-3:])
                msg = json.loads(event["text"])
                self.frames.append(msg if msg["t"] != "o" else {"t": "o"})
                if msg["t"] in ("o", "replay"):
                    self.text += msg["d"]
                    if stamps and msg.get("k"):
                        await self.say(t="k", k=msg["k"])
                if msg["t"] == "ready":
                    self.ready = msg
                if kind in (None, msg["t"]):
                    return msg

    async def shows(self, words, timeout=15):
        async with asyncio.timeout(timeout):
            while words not in self.text:
                await self.get(None, timeout)

    async def leave(self):
        with contextlib.suppress(asyncio.CancelledError, Exception):
            await self.ws.disconnect()


@override_settings(ALLOWED_HOSTS=["danbyte.test"], PUBLIC_ALLOWED_HOSTS=["danbyte.test"])
class _Sessions(TransactionTestCase):
    @classmethod
    def tearDownClass(cls):
        super().tearDownClass()
        from auth_api.builtin_groups import ensure_builtin_groups

        ensure_builtin_groups()

    def setUp(self):
        org = Organization.objects.create(name="O", slug="o")
        self.tenant = Tenant.objects.create(org=org, name="One", slug="one")
        self.other = Tenant.objects.create(org=org, name="Two", slug="two")
        self.site = Site.objects.create(tenant=self.tenant, name="HQ")
        self.device = Device.objects.create(tenant=self.tenant, name="sw1", site=self.site)
        prefix = Prefix.objects.create(tenant=self.tenant, cidr="127.0.0.0/8")
        self.device.primary_ip = IPAddress.objects.create(
            tenant=self.tenant, prefix=prefix, ip_address="127.0.0.1")
        self.device.save()
        self.cred = DeviceCredential.objects.create(
            tenant=self.tenant, device=self.device, name="ops", kind="ssh_password",
            username="netadmin", secret_provider="local", secret_path="creds/sw1")
        StoredSecret.objects.create(
            tenant=self.tenant, ref="creds/sw1", value={"password": PASSWORD})
        self.configure(secrets_provider="local", ssh_terminal_enabled=True)
        self.ann = self.person("ann")
        self.key = signed_in(self.ann, self.tenant)
        # The application read its origins when something first imported it,
        # which may have been another test, before this class's settings.
        from danbyte.asgi import application

        origins = mock.patch.object(
            application.application_mapping["websocket"], "allowed_origins", ["danbyte.test"])
        origins.start()
        self.addCleanup(origins.stop)
        registry.__init__()
        self.addCleanup(registry.__init__)
        for name, value in (("RECHECK_SECONDS", 0.2), ("TICK_SECONDS", 0.05)):
            p = mock.patch.object(ssh_sessions, name, value)
            p.start()
            self.addCleanup(p.stop)

    def configure(self, **values):
        dep = DeploymentSettings.load()
        for k, v in values.items():
            setattr(dep, k, v)
        dep.save()

    def person(self, name):
        user = User.objects.create_user(name, password="x")
        UserProfile.objects.create(user=user, role="custom").tenants.add(self.tenant)
        perm = ObjectPermission.objects.create(
            name=f"connect-{name}", object_types=["device"], actions=["view", "connect"])
        perm.users.add(user)
        perm.tenants.add(self.tenant)
        return user

    def run_(self, scene, **kwargs):
        """``scene(host)`` with the fake host up and the device pointing at it."""
        async def go():
            async with FakeHost() as host:
                await asyncio.to_thread(self._point_at, host)
                try:
                    return await scene(host, **kwargs)
                finally:
                    await registry.end_all("over", "test")
                    for page in Page.all:
                        await page.leave()
                    Page.all.clear()

        loop = asyncio.new_event_loop()
        try:
            return loop.run_until_complete(asyncio.wait_for(go(), 60))
        finally:
            loop.run_until_complete(loop.shutdown_asyncgens())
            asyncio.set_event_loop(None)
            loop.close()

    def _point_at(self, host):
        from django.db import connection

        self.cred.port = host.port
        self.cred.save(update_fields=["port"])
        SSHHostKey.objects.filter(device=self.device).delete()
        host_key_trust.accept(SSHHostKey.objects.create(
            tenant=self.tenant, device=self.device, key_type=host.key_type,
            public_key=host.key, fingerprint_sha256=host.fingerprint, uploaded=True))
        connection.close()

    def page(self, cookie=None, **kwargs):
        return Page(f"/ws/ssh/{self.device.pk}/?credential={self.cred.pk}",
                    cookie or self.key, **kwargs)

    async def opened(self, cookie=None):
        page = self.page(cookie)
        self.assertTrue(await page.open())
        await page.get("ready")
        await page.say(t="r", cols=100, rows=30)
        await page.shows("fake$")
        return page

    async def resume(self, ready, cookie=None, **changed):
        """Try to pick a session up: ``(page, its first answer)``."""
        page = Page("/ws/ssh/resume/", cookie or self.key)
        if not await page.open():  # not signed in: not even a socket
            return page, {"t": "gone"}
        await page.say(**{"t": "resume", "id": ready["id"], "token": ready["token"], **changed})
        return page, json.loads(await page.ws.receive_from(timeout=10))

    @staticmethod
    async def db(work, *args, **kwargs):
        from channels.db import database_sync_to_async

        return await database_sync_to_async(work)(*args, **kwargs)


class LifeTests(_Sessions):
    def test_opened_and_ended_are_on_the_devices_change_log(self):
        async def scene(_host):
            page = await self.opened()
            await page.say(t="i", d="hunter2\n")
            await page.shows("got hunter2")
            await page.say(t="end")
            return (await page.get("end"))["code"], page.ready

        code, ready = self.run_(scene)
        self.assertEqual(code, "ended")
        self.assertEqual((ready["login"], ready["username"], ready["tenant"]["name"],
                          ready["site"], ready["host"]["name"]),
                         ("ops, this device", "netadmin", "One", "HQ", "sw1"))
        log = list(ChangeLogEntry.objects.filter(
            object_id=str(self.device.pk), user=self.ann,
            action__in=["connect", "disconnect"]).order_by("timestamp"))
        self.assertEqual([e.action for e in log], ["connect", "disconnect"])
        self.assertEqual(log[0].changes,
                         {"host": "127.0.0.1", "connected_as": "netadmin", "login": "ops"})
        self.assertEqual({**log[1].changes, "lasted": ""},
                         {"host": "127.0.0.1", "connected_as": "netadmin", "login": "ops",
                          "lasted": "", "ended": "You ended the session."})
        self.assertEqual({e.object_site_id for e in log}, {self.site.pk})
        # Neither what was typed, nor the password, nor the session's secret.
        for entry in log:
            for word in ("hunter2", PASSWORD, ready["token"], ready["id"]):
                self.assertNotIn(word, json.dumps(entry.changes))
        self.assertNotIn(PASSWORD, json.dumps(ready))

    def test_the_host_leaving_ends_it(self):
        async def scene(_host):
            page = await self.opened()
            await page.say(t="i", d="bye\n")
            return (await page.get("end"))["code"], len(registry.sessions), len(registry._places)

        self.assertEqual(self.run_(scene), ("exit", 0, 0))

    def test_no_shell_without_an_entry_in_the_log(self):
        async def scene(_host):
            with mock.patch.object(ssh_sessions, "write_log"), mock.patch(
                    "monitoring.ssh_terminal_consumer.write_log", side_effect=RuntimeError):
                page = self.page()
                await page.open()
                return (await page.get("error"))["m"], len(registry._places)

        said, places = self.run_(scene)
        self.assertIn("change log", said)
        self.assertEqual(places, 0)

    def test_idle_is_warned_of_and_ends_it(self):
        async def scene(_host):
            page = await self.opened()
            session = next(iter(registry.sessions.values()))
            session._last_input -= 30 * 60 - 50
            warned = await page.get("warn")
            await page.say(t="keep")
            calm = await page.get("warn")
            session._last_input -= 30 * 60
            return warned, calm, (await page.get("end"))["code"]

        warned, calm, code = self.run_(scene)
        self.assertEqual(warned["why"], "idle")
        self.assertLessEqual(warned["left"], 50)
        self.assertEqual((calm["why"], code), ("", "idle"))

    def test_output_is_not_input(self):
        """A program that prints does not keep a forgotten session open."""
        async def scene(_host):
            page = await self.opened()
            session = next(iter(registry.sessions.values()))
            await page.say(t="i", d="flood\n")
            await page.get("o")
            session._last_input -= 30 * 60
            return (await page.get("end"))["code"]

        self.assertEqual(self.run_(scene), "idle")

    def test_the_longest_life_holds_however_busy(self):
        async def scene(_host):
            page = await self.opened()
            session = next(iter(registry.sessions.values()))
            session._start -= 8 * 60 * 60 - 120
            warned = (await page.get("warn"))["why"]
            await page.say(t="keep")
            session._start -= 120
            return warned, (await page.get("end"))["code"]

        self.assertEqual(self.run_(scene), ("life", "life"))

    def test_limits_per_person_and_in_all(self):
        self.configure(ssh_terminal_per_person=2, ssh_terminal_total=3)
        key = signed_in(self.person("bob"), self.tenant)

        async def scene(_host):
            await asyncio.gather(self.opened(), self.opened())
            third = self.page()
            await third.open()
            mine = await third.get("error")
            await self.opened(key)
            fourth = self.page(key)
            await fourth.open()
            everybody = await fourth.get("error")
            # A place comes free with its session.
            next(iter(registry.sessions.values())).end("x", "x")
            await self.opened()
            return mine, everybody

        mine, everybody = self.run_(scene)
        self.assertEqual((mine["code"], everybody["code"]), ("limit", "limit"))
        self.assertIn("2 open terminals", mine["m"])
        self.assertIn("Too many terminals", everybody["m"])

    def test_many_at_once_do_not_pass_the_limit(self):
        async def scene(_host):
            pages = [self.page() for _ in range(12)]
            await asyncio.gather(*(p.open() for p in pages))

            async def outcome(p):
                try:
                    return (await p.get("ready"))["t"]
                except ConnectionError:
                    return p.frames[-1]["code"]

            return await asyncio.gather(*(outcome(p) for p in pages))

        got = self.run_(scene)
        self.assertEqual((got.count("ready"), got.count("limit")), (5, 7))

    def test_a_place_is_not_held_by_who_never_signs_in(self):
        async def scene(_host):
            with mock.patch.object(ssh_sessions, "HELLO_SECONDS", 0.2):
                page = Page(f"/ws/ssh/{self.device.pk}/?mode=interactive", self.key)
                await page.open()
                await page.get("need_auth")
                taken = len(registry._places)
                return taken, (await page.get("error"))["code"], len(registry._places)

        self.assertEqual(self.run_(scene), (1, "timeout", 0))

    def test_a_wrong_password_leaves_nothing(self):
        async def scene(host):
            page = Page(f"/ws/ssh/{self.device.pk}/?mode=interactive", self.key)
            await page.open()
            await page.get("need_auth")
            with mock.patch.object(ssh_sessions.asyncssh, "connect", wraps=None):
                pass
            await page.say(t="auth", username="ann", password="wrong")
            return (await page.get("error"))["t"], len(registry.sessions), len(registry._places)

        self.assertEqual(self.run_(scene), ("error", 0, 0))

    def test_a_restart_says_so_and_is_logged(self):
        async def scene(_host):
            page = await self.opened()
            await registry.end_all("Danbyte is being restarted or upgraded.", "restart")
            return await page.get("end")

        said = self.run_(scene)
        self.assertEqual(said["code"], "restart")
        entry = ChangeLogEntry.objects.get(action="disconnect")
        self.assertIn("restarted", entry.changes["ended"])


class LoggedLoginTests(_Sessions):
    def test_the_log_has_its_own_name_for_a_login(self):
        """"Yours" would be somebody else's to whoever reads the log."""
        from . import ssh_terminal_consumer

        real = ssh_terminal_consumer.SshTerminalConsumer._open_ssh

        async def named(consumer, ctx, *args):
            ctx.update(login="AD admin, yours", login_logged="personal login AD admin")
            return await real(consumer, ctx, *args)

        async def scene(_host):
            with mock.patch.object(ssh_terminal_consumer.SshTerminalConsumer, "_open_ssh", named):
                page = await self.opened()
            await page.say(t="end")
            await page.get("end")
            return page.ready["login"]

        self.assertEqual(self.run_(scene), "AD admin, yours")
        self.assertEqual(
            {e.changes["login"] for e in ChangeLogEntry.objects.filter(
                action__in=["connect", "disconnect"])}, {"personal login AD admin"})


class RightsTests(_Sessions):
    """Asked again while the session lives, with a window and without."""

    def ends(self, change, code):
        for alone in (False, True):
            with self.subTest(alone=alone):
                async def scene(_host, alone=alone):
                    page = await self.opened()
                    session = next(iter(registry.sessions.values()))
                    if alone:
                        await page.leave()
                    await self.db(change)
                    async with asyncio.timeout(10):
                        while not session.ended:
                            await asyncio.sleep(0.02)
                    if alone:
                        _page, said = await self.resume(page.ready)
                        return said["t"], session.conn.is_closed()
                    return (await page.get("end"))["code"], session.conn.is_closed()

                self.assertEqual(self.run_(scene), ("gone" if alone else code, True))
                self._again()

    def _again(self):
        """Everything as it was, for the second round."""
        self.configure(ssh_terminal_enabled=True)
        User.objects.filter(pk=self.ann.pk).update(is_active=True)
        self.ann.refresh_from_db()
        self.key = signed_in(self.ann, self.tenant)
        ObjectPermission.objects.filter(name="connect-ann").update(
            enabled=True, actions=["view", "connect"])
        ObjectPermission.objects.get(name="connect-ann").tenants.set([self.tenant])
        self.ann.profile.tenants.set([self.tenant])
        Device.objects.filter(pk=self.device.pk).update(tenant=self.tenant)

    def test_signed_out(self):
        store = import_module(settings.SESSION_ENGINE).SessionStore
        self.ends(lambda: store(self.key).delete(), "signed_out")

    def test_the_password_was_changed(self):
        def change():
            user = User.objects.get(pk=self.ann.pk)
            user.set_password("another")
            user.save()

        self.ends(change, "signed_out")

    def test_deactivated(self):
        self.ends(lambda: User.objects.filter(pk=self.ann.pk).update(is_active=False),
                  "signed_out")

    def test_switched_off(self):
        self.ends(lambda: self.configure(ssh_terminal_enabled=False), "off")

    def test_the_connect_right_went(self):
        self.ends(lambda: ObjectPermission.objects.filter(name="connect-ann").update(
            actions=["view"]), "rights")

    def test_the_view_right_went(self):
        self.ends(lambda: ObjectPermission.objects.filter(name="connect-ann").update(
            actions=["connect"]), "rights")

    def test_the_grant_covers_other_sites_now(self):
        def change():
            perm = ObjectPermission.objects.get(name="connect-ann")
            perm.sites.set([Site.objects.create(tenant=self.tenant, name="Branch")])

        self.ends_once(change, "rights")

    def test_no_longer_in_the_tenant(self):
        def change():
            self.ann.profile.tenants.clear()
            ObjectPermission.objects.get(name="connect-ann").tenants.set([self.other])

        self.ends(change, "rights")

    def test_the_device_went_to_another_tenant(self):
        self.ends(lambda: Device.objects.filter(pk=self.device.pk).update(tenant=self.other),
                  "rights")

    def test_the_login_was_removed(self):
        self.ends_once(self.cred.delete, "login")

    def test_the_device_was_deleted(self):
        self.ends_once(lambda: Device.objects.get(pk=self.device.pk).delete(), "rights")

    def ends_once(self, change, code):
        async def scene(_host):
            page = await self.opened()
            await self.db(change)
            return (await page.get("end"))["code"]

        self.assertEqual(self.run_(scene), code)

    def test_no_answer_is_no(self):
        """The database is away: a few tries, then the session ends."""
        async def scene(_host):
            page = await self.opened()
            with mock.patch.object(ssh_sessions, "why_not", side_effect=RuntimeError) as asked:
                code = (await page.get("end"))["code"]
                return code, asked.call_count

        self.assertEqual(self.run_(scene), ("rights", ssh_sessions.MAX_UNSURE))

    def test_new_limits_reach_an_open_session(self):
        async def scene(_host):
            page = await self.opened()
            next(iter(registry.sessions.values()))._last_input -= 120
            await self.db(self.configure, ssh_terminal_idle_minutes=1)
            return (await page.get("end"))["code"]

        self.assertEqual(self.run_(scene), "idle")

    def test_switching_tenant_changes_nothing(self):
        """The session belongs to the tenant it was opened in."""
        self.ann.profile.tenants.add(self.other)

        async def scene(_host):
            page = await self.opened()

            def switch():
                store = import_module(settings.SESSION_ENGINE).SessionStore(self.key)
                store["current_tenant_id"] = str(self.other.pk)
                store.save()

            await self.db(switch)
            await asyncio.sleep(0.6)
            await page.say(t="i", d="still\n")
            await page.shows("got still")
            await page.leave()
            _page, said = await self.resume(page.ready)
            return said["t"], said["tenant"]["name"]

        self.assertEqual(self.run_(scene), ("ready", "One"))


class PickUpTests(_Sessions):
    def test_a_reload_finds_the_shell_as_it_was(self):
        async def scene(_host):
            page = await self.opened()
            await page.say(t="i", d="before\n")
            await page.shows("got before")
            await page.leave()
            again, said = await self.resume(page.ready)
            await again.shows("got before")
            await again.say(t="i", d="after\n")
            await again.shows("got after")
            await again.say(t="end")
            await again.get("end")
            return said, page.ready

        said, first = self.run_(scene)
        self.assertEqual((said["t"], said["again"], said["id"]), ("ready", True, first["id"]))
        self.assertNotIn("token", said)
        entry = ChangeLogEntry.objects.get(action="disconnect")
        self.assertEqual(entry.changes["picked_up_again"], 1)

    def test_nobody_else_and_nothing_less(self):
        """Without all of: the person, the browser session, the id, the secret."""
        bob = signed_in(self.person("bob"), self.tenant)
        elsewhere = signed_in(self.ann, self.tenant)  # her, signed in on another machine

        async def scene(_host):
            page = await self.opened()
            await page.leave()
            tries = {
                "another person, stolen id and secret": {"cookie": bob},
                "the same person in another browser": {"cookie": elsewhere},
                "a guessed secret": {"token": "x" * 43},
                "no secret": {"token": None},
                "a secret that is no text": {"token": {"a": 1}},
                "a guessed id": {"id": "guess"},
                "an id that is no text": {"id": ["x"]},
            }
            out = {}
            for name, how in tries.items():
                _page, out[name] = await self.resume(page.ready, **how)
            _page, right = await self.resume(page.ready)
            return out, right["t"]

        out, right = self.run_(scene)
        for name, said in out.items():
            self.assertEqual((said["t"], said["m"]), ("gone", ssh_sessions.GONE), name)
        self.assertEqual(right, "ready")

    def test_one_window_at_a_time(self):
        async def scene(_host):
            page = await self.opened()
            _second, said = await self.resume(page.ready)
            await page.say(t="i", d="mine\n")
            await page.shows("got mine")
            await page.leave()
            # And of two that come at once, one.
            both = await asyncio.gather(self.resume(page.ready), self.resume(page.ready))
            return said["t"], sorted(s["t"] for _p, s in both)

        self.assertEqual(self.run_(scene), ("busy", ["busy", "ready"]))

    def test_another_site_cannot_open_or_pick_up(self):
        async def scene(_host):
            page = await self.opened()
            await page.leave()
            out = []
            for origin in ("https://evil.example", "null", None):
                for path in ("/ws/ssh/resume/", f"/ws/ssh/{self.device.pk}/"):
                    out.append(await Page(path, self.key, origin=origin).open())
            return out

        self.assertEqual(self.run_(scene), [False] * 6)

    def test_without_a_sign_in_there_is_no_socket(self):
        async def scene(_host):
            return [await Page(path, "nothing").open()
                    for path in ("/ws/ssh/resume/", f"/ws/ssh/{self.device.pk}/")]

        self.assertEqual(self.run_(scene), [False, False])

    def test_a_token_is_not_a_sign_in(self):
        """The sockets take the browser's cookie and nothing else."""
        from auth_api.models import ApiToken, generate_api_key, hash_api_key

        secret = generate_api_key()
        ApiToken.objects.create(user=self.ann, tenant=self.tenant, name="t",
                                key_hash=hash_api_key(secret), prefix=secret[:11])

        async def scene(_host):
            out = []
            for path in ("/ws/ssh/resume/", f"/ws/ssh/{self.device.pk}/"):
                for how in ("Token", "Bearer"):
                    page = Page(path, "nothing")
                    page.ws.scope["headers"].append(
                        (b"authorization", f"{how} {secret}".encode()))
                    out.append(await page.open())
            return out

        self.assertEqual(self.run_(scene), [False] * 4)

    def test_the_wait_is_short(self):
        self.configure(ssh_terminal_keep_minutes=1)

        async def scene(_host):
            page = await self.opened()
            session = next(iter(registry.sessions.values()))
            await page.leave()
            session._alone_since -= 60
            async with asyncio.timeout(5):
                while not session.ended:
                    await asyncio.sleep(0.02)
            _page, said = await self.resume(page.ready)
            return said["t"], session.conn.is_closed()

        self.assertEqual(self.run_(scene), ("gone", True))

    def test_the_wait_can_be_switched_off(self):
        self.configure(ssh_terminal_keep_minutes=0)

        async def scene(_host):
            page = await self.opened()
            session = next(iter(registry.sessions.values()))
            await page.leave()
            return session.ended

        self.assertTrue(self.run_(scene))

    def test_a_socket_that_says_nothing_is_closed(self):
        async def scene(_host):
            with mock.patch.object(ssh_sessions, "HELLO_SECONDS", 0.2):
                page = Page("/ws/ssh/resume/", self.key)
                await page.open()
                return (await page.get("error"))["code"]

        self.assertEqual(self.run_(scene), "timeout")

    def test_the_session_keeps_no_secret(self):
        async def scene(_host):
            await self.opened()
            session = next(iter(registry.sessions.values()))
            return repr(session.about) + repr(vars(session)), session.token

        held, token = self.run_(scene)
        self.assertNotIn(PASSWORD, held)
        self.assertIsNone(token)


class NoiseTests(_Sessions):
    def test_a_browser_that_does_not_keep_up_stops_the_host(self):
        async def scene(_host):
            page = await self.opened()
            session = next(iter(registry.sessions.values()))
            await page.say(t="i", d="flood\n")
            await asyncio.sleep(1.5)
            waiting = page.ws.output_queue.qsize()
            # Returning stamps that never came makes no room.
            for _ in range(50):
                await page.say(t="k", k="0" * 16)
            await asyncio.sleep(0.5)
            same = page.ws.output_queue.qsize()
            # Reading does.
            for _ in range(200):
                await page.get("o")
            return waiting, same, session._kept_chars

        waiting, same, kept = self.run_(scene)
        limit = ssh_sessions.MAX_MARKS * ssh_sessions.MARK_CHARS
        self.assertLess(waiting * 4096, limit * 4)
        self.assertLessEqual(same, waiting + 1)
        self.assertLessEqual(kept, ssh_sessions.KEEP_CHARS + ssh_sessions.READ_CHUNK)

    def test_a_fast_host_does_not_fill_the_server(self):
        """Read at a tenth of what the host can send: the rest has to wait at
        the host, not here. Fails when asyncssh changes under us."""
        async def scene(_host):
            page = await self.opened()
            session = next(iter(registry.sessions.values()))
            waiting = []
            with mock.patch.object(ssh_sessions, "MAX_RATE", 1_000_000):
                await page.say(t="i", d="flood\n")
                start = asyncio.get_running_loop().time()
                while asyncio.get_running_loop().time() - start < 4:
                    await page.get("o")
                    channel, reader = session.proc.channel, session.proc.stdout
                    waiting.append(sum(len(d) for d, _t in channel._recv_buf)
                                   + reader._session._recv_buf_len)
            return max(waiting)

        # The window, and what one read of the socket held.
        self.assertLess(self.run_(scene), 4 * ssh_sessions.WINDOW)

    def test_what_is_kept_stays_bounded_with_nobody_looking(self):
        async def scene(_host):
            page = await self.opened()
            session = next(iter(registry.sessions.values()))
            await page.say(t="i", d="flood\n")
            await page.get("o")
            await page.leave()
            await asyncio.sleep(1)
            return session._kept_chars

        self.assertLessEqual(self.run_(scene), ssh_sessions.KEEP_CHARS + ssh_sessions.READ_CHUNK)

    def test_the_rate_is_bounded(self):
        async def scene(_host):
            page = await self.opened()
            await page.say(t="i", d="flood\n")
            start, before = asyncio.get_running_loop().time(), len(page.text)
            with mock.patch.object(ssh_sessions, "MAX_RATE", 200_000):
                while asyncio.get_running_loop().time() - start < 2:
                    await page.get("o")
            return (len(page.text) - before) / 2

        self.assertLess(self.run_(scene), 400_000)

    def test_too_much_input_ends_it(self):
        async def scene(_host):
            page = await self.opened()
            await page.say(t="i", d="deaf\n")
            await asyncio.sleep(0.3)
            with contextlib.suppress(Exception):
                for _ in range(60):
                    await page.say(t="i", d="y" * 200_000)
            return (await page.get("end"))["code"]

        self.assertEqual(self.run_(scene), "input")

    def test_a_character_cut_in_two_arrives_whole(self):
        async def scene(_host):
            page = await self.opened()
            with mock.patch.object(ssh_sessions, "READ_CHUNK", 1):
                await page.say(t="i", d="Ærø €\n")
                await page.shows("got Ærø €")
            return True

        self.assertTrue(self.run_(scene))

    def test_nonsense_is_ignored(self):
        async def scene(_host):
            page = await self.opened()
            for raw in ("x", "[]", "1", '"i"', '{"t":["i"]}', '{"t":"i","d":5}',
                        '{"t":"r","cols":"a","rows":-1}', '{"t":"auth","username":"x"}'):
                await page.ws.send_to(raw)
            await page.say(t="i", d="fine\n")
            await page.shows("got fine")
            return True

        self.assertTrue(self.run_(scene))
