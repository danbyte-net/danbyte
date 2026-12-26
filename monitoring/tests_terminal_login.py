"""Which login a terminal signs in with, and what has to be true before its
password leaves (monitoring.terminal_login). Against a real SSH server inside
the test that writes down who tried to sign in and with what."""
from __future__ import annotations

import asyncio
import json
from unittest import mock
from urllib.parse import quote

import asyncssh
from django.contrib.auth.models import User
from django.utils import timezone
from rest_framework.test import APIClient

from api.models import Device, DeviceRole, IPAddress, Site
from audit import events
from audit.models import ChangeLogEntry
from auth_api.models import ApiToken, ObjectPermission, generate_api_key, hash_api_key

from . import host_key_trust, ssh_sessions, terminal_login
from . import personal_logins as own
from .models import (
    DeviceCredential,
    LoginChoice,
    PersonalLogin,
    SharedCredential,
    SSHHostKey,
    TrustedHost,
)
from .ssh_sessions import registry
from .tests_ssh_fake import _shell
from .tests_ssh_sessions import Page, _Sessions

MARK = "Marked-Pa55word"


class Machine:
    """An SSH server that takes one password or key and remembers every try."""

    def __init__(self, password=MARK, key=None, host_key=None, ask=False):
        self.password, self.user_key, self.ask = password, key, ask
        self.host_key = host_key or asyncssh.generate_private_key("ssh-ed25519")
        self.tries: list[tuple] = []

    async def __aenter__(self):
        machine = self

        class Server(asyncssh.SSHServer):
            def begin_auth(self, username):
                machine.tries.append(("user", username))
                return True

            def password_auth_supported(self):
                return machine.user_key is None and not machine.ask

            def validate_password(self, username, password):
                machine.tries.append(("password", password))
                return password == machine.password

            def kbdint_auth_supported(self):
                return machine.ask

            def get_kbdint_challenge(self, username, lang, submethods):
                return "", "", "", [("Password: ", False)]

            def validate_kbdint_response(self, username, responses):
                machine.tries.append(("password", responses[0]))
                return responses[0] == machine.password

            def public_key_auth_supported(self):
                return machine.user_key is not None

            def validate_public_key(self, username, key):
                machine.tries.append(("key", key.get_fingerprint()))
                return key == machine.user_key

        self.server = await asyncssh.create_server(
            Server, "127.0.0.1", 0, server_host_keys=[self.host_key], process_factory=_shell,
            line_editor=False)
        self.port = self.server.sockets[0].getsockname()[1]
        # The same machine at a second address.
        self.second = await asyncssh.create_server(
            Server, "127.0.0.2", self.port, server_host_keys=[self.host_key],
            process_factory=_shell, line_editor=False)
        self.key_type, self.key = self.host_key.export_public_key().decode().split()[:2]
        self.fingerprint = self.host_key.get_fingerprint()
        return self

    async def __aexit__(self, *_exc):
        self.second.close()
        self.server.close()
        await asyncio.wait_for(self.server.wait_closed(), 5)

    @property
    def secrets(self) -> list:
        return [what for kind, what in self.tries if kind != "user"]


class _Logins(_Sessions):
    def setUp(self):
        super().setUp()
        self.cred.store_managed_secret({"password": MARK})
        self.cred.secret_managed = True
        self.cred.save()
        # Everybody here proved it's them; tests about that take it away.
        self.proof(ago=0)

    def proof(self, ago=None, key=None, user=None):
        """The session's proof as it was ``ago`` seconds ago, or none."""
        import time
        from importlib import import_module

        from django.conf import settings

        from auth_api import prove

        session = import_module(settings.SESSION_ENGINE).SessionStore(key or self.key)
        session.pop(prove.KEY, None)
        session.pop("proved_for_keys", None)
        if ago is not None:
            session[prove.KEY] = {"user": (user or self.ann).pk, "at": time.time() - ago}
        session.save()

    def run_(self, scene, machine=None, accept=True):
        """``scene(machine)`` with the machine up and every login on its port."""
        async def go():
            async with machine or Machine() as m:
                await asyncio.to_thread(self._ports, m, accept)
                try:
                    return await scene(m)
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

    def _ports(self, m, accept):
        from django.db import connection

        for model in (DeviceCredential, SharedCredential, PersonalLogin):
            model.objects.update(port=m.port)
        if accept:
            self.host_key(m)
        connection.close()

    def host_key(self, m, uploaded=True, device=None):
        row = SSHHostKey.objects.create(
            tenant=self.tenant, device=device or self.device, key_type=m.key_type,
            public_key=m.key, fingerprint_sha256=m.fingerprint, observed=True,
            uploaded=uploaded)
        if uploaded:
            host_key_trust.accept(row)
        return row

    def personal(self, user=None, **over):
        login = PersonalLogin.objects.create(**{
            "owner": user or self.ann, "tenant": self.tenant, "name": "AD admin",
            "kind": "ssh_password", "username": "adm-ann", **over})
        own.store(login, own.checked_value(login.kind, password=MARK) if login.kind
                  == "ssh_password" else {"private_key": self.key_text})
        return login

    def shared(self, **over):
        row = SharedCredential.objects.create(**{
            "tenant": self.tenant, "name": "ops", "kind": "ssh_password", "username": "ops",
            "all_hosts": True, **over})
        row.store_managed_secret({"password": MARK})
        row.save()
        return row

    def grant(self, user, types, actions, sites=()):
        p = ObjectPermission.objects.create(
            name=f"grant {ObjectPermission.objects.count()}", object_types=types, actions=actions)
        p.users.add(user)
        p.tenants.add(self.tenant)
        p.sites.set(sites)
        return p

    def ask(self, login, accept="", cookie=None, device=None):
        query = f"login={quote(str(login))}" + (f"&accept={quote(accept)}" if accept else "")
        return Page(f"/ws/ssh/{(device or self.device).pk}/?{query}", cookie or self.key)

    async def answer(self, login, **kw):
        """The first frame that says how it went."""
        page = self.ask(login, **kw)
        self.assertTrue(await page.open())
        while True:
            msg = await page.get(None)
            if msg["t"] in ("ready", "error"):
                return msg


class HostKeyTests(_Logins):
    def test_nothing_goes_to_a_machine_with_a_changed_key(self):
        """Not a stored login, not a person's own, not a typed one, and not
        for somebody who says yes to the new key."""
        me = self.personal()
        self.grant(self.ann, ["sshhostkey", "sharedcredential"], ["view", "change", "use"])
        shared = self.shared()
        real = Machine()

        async def scene(fake):
            await asyncio.to_thread(self._real_key, real)
            out = []
            for choice in (f"device:{self.cred.pk}", f"personal:{me.pk}", f"shared:{shared.pk}"):
                out.append(await self.answer(choice))
                out.append(await self.answer(choice, accept=fake.fingerprint))
            return out, fake.secrets

        said, secrets = self.run_(scene, accept=False)
        self.assertEqual({m["code"] for m in said}, {"hostkey_changed"})
        self.assertEqual(secrets, [])
        self.assertFalse(TrustedHost.objects.exists())

    def _real_key(self, real):
        from django.db import connection

        line = real.host_key.export_public_key().decode().split()
        host_key_trust.accept(SSHHostKey.objects.create(
            tenant=self.tenant, device=self.device, key_type=line[0], public_key=line[1],
            fingerprint_sha256=real.host_key.get_fingerprint(), uploaded=True))
        connection.close()

    def test_a_kept_login_goes_nowhere_nobody_vouched_for(self):
        kim, away = self.person("kim"), Site.objects.create(tenant=self.tenant, name="Away")
        User.objects.filter(pk=kim.pk).update(first_name="Kim", last_name="Key")
        self.grant(kim, ["sshhostkey"], ["change"])
        self.grant(self.person("elsewhere"), ["sshhostkey"], ["change"], sites=[away])
        async def scene(m):
            choice = f"device:{self.cred.pk}"
            return (await self.answer(choice), await self.answer(choice, accept=m.fingerprint),
                    m.secrets)

        first, insists, secrets = self.run_(scene, accept=False)
        self.assertEqual((first["code"], insists["code"]), ("hostkey_nobody",) * 2)
        self.assertIn("Kim Key can accept the key.", first["m"])
        self.assertEqual(secrets, [])
        # What it showed is on the list for whoever may accept it.
        row = SSHHostKey.objects.get()
        self.assertEqual((row.observed, row.uploaded), (True, False))

    def test_a_key_only_seen_is_not_an_accepted_one(self):
        async def scene(m):
            await asyncio.to_thread(self._seen, m)
            return await self.answer(f"device:{self.cred.pk}"), m.secrets

        said, secrets = self.run_(scene, accept=False)
        self.assertEqual((said["code"], said["seen"], secrets), ("hostkey_nobody", True, []))

    def _seen(self, m):
        from django.db import connection

        self.host_key(m, uploaded=False)
        connection.close()

    def test_who_may_accept_it_does_so_for_everybody(self):
        self.grant(self.ann, ["sshhostkey"], ["view", "change"])

        async def scene(m):
            choice = f"device:{self.cred.pk}"
            asked = await self.answer(choice)
            wrong = await self.answer(choice, accept="SHA256:another")
            nothing = list(m.secrets)
            return asked, wrong, nothing, await self.answer(choice, accept=m.fingerprint)

        asked, wrong, nothing, ready = self.run_(scene, accept=False)
        self.assertEqual((asked["code"], asked["whole"]), ("hostkey_confirm", True))
        self.assertEqual((wrong["code"], nothing, ready["t"]), ("hostkey_confirm", [], "ready"))
        row = SSHHostKey.objects.get()
        self.assertTrue(row.uploaded)
        entry = ChangeLogEntry.objects.filter(
            object_id=str(row.pk), action="update", changes__uploaded__new=True).get()
        self.assertEqual(entry.user, self.ann)

    def test_the_right_to_accept_is_for_the_site(self):
        away = Site.objects.create(tenant=self.tenant, name="Away")
        self.grant(self.ann, ["sshhostkey"], ["view", "change"], sites=[away])

        async def scene(m):
            return (await self.answer(f"device:{self.cred.pk}", accept=m.fingerprint),
                    m.secrets)

        said, secrets = self.run_(scene, accept=False)
        self.assertEqual((said["code"], secrets), ("hostkey_nobody", []))
        self.assertFalse(SSHHostKey.objects.get().uploaded)

    def test_ones_own_login_asks_once_also_when_the_key_is_accepted(self):
        me = self.personal()

        async def scene(m):
            choice = f"personal:{me.pk}"
            asked = await self.answer(choice)
            nothing = list(m.secrets)
            ready = await self.answer(choice, accept=m.fingerprint)
            return asked, nothing, ready, await self.answer(choice)

        asked, nothing, ready, again = self.run_(scene)
        self.assertEqual((asked["code"], asked["accepted"], asked["whole"], asked["changed"]),
                         ("hostkey_confirm", True, False, ""))
        self.assertEqual((nothing, ready["t"], again["t"]), ([], "ready", "ready"))
        # Agreeing for oneself accepts nothing for others.
        self.assertEqual(TrustedHost.objects.get().login, me)

    def test_it_asks_again_when_the_address_or_the_key_is_another(self):
        me = self.personal()

        async def scene(m):
            choice = f"personal:{me.pk}"
            await self.answer(choice, accept=m.fingerprint)
            tried = len(m.secrets)
            await asyncio.to_thread(self._edit, address="127.0.0.2")
            moved = await self.answer(choice)
            await asyncio.to_thread(self._edit, address="127.0.0.1", fingerprint="SHA256:old")
            return moved, await self.answer(choice), len(m.secrets) - tried

        moved, rekeyed, more = self.run_(scene, accept=False)
        self.assertEqual((moved["code"], moved["changed"], moved["address"]),
                         ("hostkey_confirm", "address", "127.0.0.2"))
        self.assertEqual((rekeyed["code"], rekeyed["changed"]), ("hostkey_confirm", "key"))
        self.assertEqual(more, 0)

    def _edit(self, address, fingerprint=None):
        """What somebody else with rights on the device can do."""
        from django.db import connection

        IPAddress.objects.filter(pk=self.device.primary_ip_id).update(ip_address=address)
        if fingerprint:
            TrustedHost.objects.update(fingerprint=fingerprint)
        connection.close()

    def test_a_typed_login_asks_only_when_nobody_accepted_the_key(self):
        async def typed(m, accept=""):
            with mock.patch.object(terminal_login, "TYPED_PORT", m.port):
                page = self.ask("typed", accept=accept)
                await page.open()
                await page.get("need_auth")
            await page.say(t="auth", username="x", password=MARK)
            while (msg := await page.get(None))["t"] not in ("ready", "error"):
                pass
            return msg

        async def scene(m):
            asked, nothing = await typed(m), list(m.secrets)
            return asked, nothing, await typed(m, m.fingerprint), await typed(m), m.secrets

        asked, nothing, ready, again, secrets = self.run_(scene, accept=False)
        self.assertEqual((asked["code"], nothing), ("hostkey_confirm", []))
        self.assertEqual((ready["t"], again["t"], secrets), ("ready", "ready", [MARK, MARK]))
        TrustedHost.objects.all().delete()
        SSHHostKey.objects.all().delete()

        async def accepted(m):
            return await typed(m)

        self.assertEqual(self.run_(accepted)["t"], "ready")
        self.assertNotIn(MARK, json.dumps([e.changes for e in ChangeLogEntry.objects.all()]))


class PickTests(_Logins):
    def test_each_kind_signs_in_and_is_logged_as_what_it_is(self):
        me, shared = self.personal(), self.shared()
        self.grant(self.ann, ["sharedcredential"], ["use"])

        async def scene(m):
            return [await self.answer(c, accept=m.fingerprint) for c in (
                f"personal:{me.pk}", f"device:{self.cred.pk}", f"shared:{shared.pk}")], m.tries

        ready, tries = self.run_(scene)
        self.assertEqual([r.get("login") for r in ready],
                         ["AD admin, yours", "ops, this device", "ops, shared"])
        self.assertEqual([w for k, w in tries if k == "user"], ["adm-ann", "netadmin", "ops"])
        log = ChangeLogEntry.objects.filter(action="connect").order_by("timestamp")
        self.assertEqual([(e.changes["login"], e.changes["connected_as"]) for e in log], [
            ("Personal login AD admin", "adm-ann"), ("ops", "netadmin"),
            ("Shared login ops", "ops")])
        self.assertNotIn(MARK, json.dumps([e.changes for e in ChangeLogEntry.objects.all()])
                         + json.dumps(ready))
        self.assertEqual(LoginChoice.objects.get().choice, f"shared:{shared.pk}")
        me.refresh_from_db()
        self.assertIsNotNone(me.last_used_at)

    def test_somebody_elses_login_is_nobodys_for_everyone(self):
        me = self.personal()
        bob, root = self.person("bob"), self.person("root")
        root.is_superuser = True
        root.save()
        from .tests_ssh_fake import signed_in

        keys = [signed_in(u, self.tenant) for u in (bob, root)]

        async def scene(m):
            out = []
            for cookie in keys:
                for choice in (f"personal:{me.pk}",
                               "personal:00000000-0000-4000-8000-000000000000",
                               "personal:x", "typed:1", "", f"device:{me.pk}",
                               f"shared:{me.pk}"):
                    out.append(await self.answer(choice, accept=m.fingerprint, cookie=cookie))
            return out, m.tries

        said, tries = self.run_(scene)
        self.assertEqual({(m["code"], m["m"]) for m in said},
                         {("login", "Pick a login for this device.")})
        self.assertEqual(tries, [])

    def test_an_ssh_key(self):
        key = asyncssh.generate_private_key("ssh-ed25519")
        self.key_text = key.export_private_key().decode()
        me = self.personal(kind="ssh_key")

        async def scene(m):
            return await self.answer(f"personal:{me.pk}", accept=m.fingerprint), m.secrets

        ready, tries = self.run_(scene, machine=Machine(key=key.convert_to_public()))
        self.assertEqual((ready["t"], set(tries)), ("ready", {key.get_fingerprint()}))

    def test_a_password_is_tried_once_however_the_machine_asks(self):
        me = self.personal()

        async def scene(m):
            return await self.answer(f"personal:{me.pk}", accept=m.fingerprint), m.secrets

        said, tries = self.run_(scene, machine=Machine(password="another"))
        self.assertEqual((said["code"], tries), ("login_refused", [MARK]))
        self.assertNotIn(MARK, json.dumps(said))
        TrustedHost.objects.all().delete()
        SSHHostKey.objects.all().delete()
        ready, tries = self.run_(scene, machine=Machine(ask=True))
        self.assertEqual((ready["t"], tries), ("ready", [MARK]))

    def test_no_secret_is_read_before_the_key_was_checked(self):
        me = self.personal()
        read = mock.Mock(side_effect=own.read)

        async def scene(m):
            with mock.patch.object(own, "read", read):
                await self.answer(f"personal:{me.pk}")
                before = read.call_count
                await self.answer(f"personal:{me.pk}", accept=m.fingerprint)
            return before

        self.assertEqual((self.run_(scene), read.call_count), (0, 1))

    def test_a_right_that_goes_while_the_machine_answers_stops_it(self):
        me = self.personal()
        real = terminal_login.host_keys

        def lose_it(*args):
            keys = real(*args)
            ObjectPermission.objects.all().delete()
            return keys

        async def scene(m):
            with mock.patch.object(terminal_login, "host_keys", lose_it):
                return await self.answer(f"personal:{me.pk}", accept=m.fingerprint), m.secrets

        said, secrets = self.run_(scene)
        self.assertEqual((said["code"], secrets), ("login", []))

    def test_a_store_that_is_away_says_so_plainly(self):
        from .secret_store import SecretStoreError

        me = self.personal()
        leak = SecretStoreError("denied for token s.VaultToken")

        async def scene(m):
            with mock.patch.object(own, "read_managed", side_effect=leak), \
                    mock.patch.object(DeviceCredential, "resolve_secret", side_effect=leak):
                return [await self.answer(c, accept=m.fingerprint) for c in (
                    f"personal:{me.pk}", f"device:{self.cred.pk}")], m.secrets

        said, secrets = self.run_(scene)
        self.assertEqual({(s["code"], s["m"]) for s in said}, {("store", own.STORE_AWAY)})
        self.assertEqual(secrets, [])

    def test_the_context_and_the_session_never_hold_it(self):
        me = self.personal()

        async def scene(m):
            await self.answer(f"personal:{me.pk}", accept=m.fingerprint)
            session = next(iter(registry.sessions.values()))
            return repr(vars(session)) + repr(session.login_ok.__self__)

        self.assertNotIn(MARK, self.run_(scene))


class WhileOpenTests(_Logins):
    """A session does not outlive the login it was opened with."""

    def _ended_by(self, act, choice=None):
        me = self.personal()

        async def scene(m):
            page = self.ask(choice or f"personal:{me.pk}", accept=m.fingerprint)
            await page.open()
            await page.get("ready")
            await self.db(act, me)
            end = await page.get("end")
            return end["code"], end["m"]

        return self.run_(scene)

    def test_removed_changed_locked_or_forbidden(self):
        def remove(login):
            login.delete()

        def by_administrator(login):
            user = login.owner
            user.set_password("somebody-elses")
            own.lock_all(user, "x")

        def other_user(login):
            PersonalLogin.objects.filter(pk=login.pk).update(username="root")

        def off(_login):
            self.configure(personal_logins="off")

        for act in (remove, by_administrator, other_user, off):
            with self.subTest(act.__name__):
                PersonalLogin.objects.all().delete()
                SSHHostKey.objects.all().delete()
                self.configure(personal_logins="on")
                self.assertEqual(self._ended_by(act)[0], "login")

    def test_a_shared_one_whose_scope_or_right_goes(self):
        shared = self.shared()
        use = self.grant(self.ann, ["sharedcredential"], ["use"])

        def scope(_login):
            SharedCredential.objects.update(all_hosts=False)

        def right(_login):
            use.users.clear()

        for act in (scope, right):
            with self.subTest(act.__name__):
                PersonalLogin.objects.all().delete()
                SSHHostKey.objects.all().delete()
                SharedCredential.objects.update(all_hosts=True)
                self.assertEqual(self._ended_by(act, f"shared:{shared.pk}")[0], "login")


class PickedUpAgainTests(_Logins):
    """The logins and the sessions together: a page that was reloaded."""

    def _left(self, act):
        """Open with one's own login, close the page, let ``act`` happen, and
        come back for it."""
        me = self.personal()

        async def scene(m):
            page = self.ask(f"personal:{me.pk}", accept=m.fingerprint)
            await page.open()
            ready = await page.get("ready")
            await page.say(t="r", cols=100, rows=30)
            await page.shows("fake$")
            await page.leave()
            with mock.patch.object(ssh_sessions, "RECHECK_SECONDS", 600):
                await self.db(act, me)
                _page, got = await self.resume(ready)
            if got["t"] == "ready":
                await _page.get("replay")
            held = "".join(repr(vars(s)) for s in registry.sessions.values())
            return got, m, held + json.dumps(_page.frames) + _page.text

        with mock.patch.object(ssh_sessions, "RECHECK_SECONDS", 600):
            return self.run_(scene)

    def test_it_is_there_and_nothing_in_it_is_a_secret(self):
        got, m, held = self._left(lambda login: None)
        self.assertEqual((got["t"], got["login"], len(m.secrets)),
                         ("ready", "AD admin, yours", 1))  # signed in once
        self.assertNotIn(MARK, held + json.dumps(got))
        log = list(ChangeLogEntry.objects.filter(object_id=str(self.device.pk), action__in=(
            "connect", "disconnect")).order_by("timestamp"))
        self.assertEqual([(e.action, e.changes["login"], e.via) for e in log], [
            ("connect", "Personal login AD admin", "ui"),
            ("disconnect", "Personal login AD admin", "ui")])
        self.assertEqual(log[1].changes["picked_up_again"], 1)
        self.assertEqual([f["label"] for f in events.facts(log[1].changes)],
                         ["Host", "Connected as", "Login", "Lasted", "Ended", "Picked up again"])

    def test_the_login_is_asked_before_anything_is_shown(self):
        """With the clock that asks every few seconds out of the way."""
        def removed(login):
            login.delete()

        def locked(login):
            PersonalLogin.objects.filter(pk=login.pk).update(locked_at=timezone.now())

        def logins_off(_login):
            self.configure(personal_logins="off")

        def terminal_off(_login):
            self.configure(ssh_terminal_enabled=False)

        def right_gone(_login):
            ObjectPermission.objects.all().delete()

        for act in (removed, locked, logins_off, terminal_off, right_gone):
            with self.subTest(act.__name__):
                for model in (PersonalLogin, SSHHostKey, TrustedHost, ChangeLogEntry):
                    model.objects.all().delete()
                self.configure(personal_logins="on", ssh_terminal_enabled=True)
                got, _m, held = self._left(act)
                self.assertEqual(got["t"], "gone")
                self.assertNotIn("fake$", held)
                self.assertNotIn(MARK, held + json.dumps(got))
                self.assertTrue(ChangeLogEntry.objects.filter(action="disconnect").exists())


class SharedTests(_Logins):
    def setUp(self):
        super().setUp()
        self.client = APIClient(HTTP_HOST="danbyte.test")
        self.client.cookies["sessionid"] = self.key

    def offered(self, device=None, client=None):
        r = (client or self.client).get(
            f"/api/monitoring/terminal-logins/?device={(device or self.device).pk}")
        self.assertEqual(r.status_code, 200, r.content)
        return r.json()

    def choices(self, **kw):
        return {o["choice"] for o in self.offered(**kw)["logins"] if o["source"] == "shared"}

    def test_it_takes_the_right_to_use_and_a_scope_that_covers(self):
        s = self.shared()
        self.assertEqual(self.choices(), set())
        self.grant(self.ann, ["sharedcredential"], ["view", "change", "reveal"])
        self.assertEqual(self.choices(), set())
        self.grant(self.ann, ["sharedcredential"], ["use"])
        self.assertEqual(self.choices(), {f"shared:{s.pk}"})
        for change in ({"enabled": False}, {"all_hosts": False}, {"kind": "windows_login"},
                       {"applies_to_devices": False}):
            with self.subTest(change):
                SharedCredential.objects.filter(pk=s.pk).update(**{
                    "enabled": True, "all_hosts": True, "kind": "ssh_password",
                    "applies_to_devices": True, **change})
                self.assertEqual(self.choices(), set())

    def test_a_right_for_one_site_is_not_one_for_another(self):
        s = self.shared()
        away = Site.objects.create(tenant=self.tenant, name="Away")
        far = Device.objects.create(tenant=self.tenant, name="far", site=away)
        self.grant(self.ann, ["sharedcredential"], ["use"], sites=[self.site])
        self.assertEqual(self.choices(), {f"shared:{s.pk}"})
        self.assertEqual(self.choices(device=far), set())

        async def scene(m):
            return await self.answer(f"shared:{s.pk}", accept=m.fingerprint, device=far), m.tries

        IPAddress.objects.create(tenant=self.tenant, prefix=self.device.primary_ip.prefix,
                                 ip_address="127.0.0.3")
        far.primary_ip = IPAddress.objects.get(ip_address="127.0.0.3")
        far.save()
        said, tries = self.run_(scene)
        self.assertEqual((said["m"], tries), ("Pick a login for this device.", []))

    def test_given_to_machines_one_by_one(self):
        s = self.shared(all_hosts=False)
        self.grant(self.ann, ["sharedcredential"], ["use"])
        url = f"/api/monitoring/shared-credentials/{s.pk}/hosts/"
        body = {"device_ids": [str(self.device.pk)]}
        self.assertEqual(self.client.post(url, body, format="json").status_code, 403)
        self.grant(self.ann, ["sharedcredential"], ["view", "change"])
        # Nor without the right to change the machine it is sent to.
        self.assertEqual(self.client.post(url, body, format="json").status_code, 400)
        self.grant(self.ann, ["device"], ["change"])
        self.assertEqual(self.client.post(url, body, format="json").json(), {"changed": 1})
        self.assertEqual(self.client.post(url, body, format="json").json(), {"changed": 0})
        self.assertEqual(self.choices(), {f"shared:{s.pk}"})
        self.assertEqual([h["name"] for h in self.client.get(url).json()["hosts"]], ["sw1"])
        entry = ChangeLogEntry.objects.filter(
            object_type="api.device", object_id=str(self.device.pk)).first()
        self.assertEqual(entry.changes["login"]["new"], "ops (SSH password, ops), shared")
        self.client.post(url, {**body, "remove": True}, format="json")
        self.assertEqual(self.choices(), set())

    def test_a_site_role_gives_it_to_its_own_machines_only(self):
        s = self.shared(all_hosts=False)
        s.sites.set([self.site])
        away = Site.objects.create(tenant=self.tenant, name="Away")
        far = Device.objects.create(tenant=self.tenant, name="far", site=away)
        other = Device.objects.create(tenant=self.other, name="theirs")
        self.grant(self.ann, ["sharedcredential"], ["view", "change"], sites=[self.site])
        self.grant(self.ann, ["device"], ["change"])
        url = f"/api/monitoring/shared-credentials/{s.pk}/hosts/"
        for d in (far, other):
            r = self.client.post(url, {"device_ids": [str(d.pk)]}, format="json")
            self.assertEqual(r.status_code, 400)
        # Given to a machine elsewhere, it isn't a site's any more.
        s.devices.add(far)
        self.assertEqual(self.client.get(url).status_code, 404)

    def test_the_offer_names_no_secret_and_no_machine_out_of_reach(self):
        self.personal()
        text = json.dumps(self.offered())
        self.assertNotIn(MARK, text)
        self.assertNotIn("personal-logins/", text)
        theirs = Device.objects.create(tenant=self.other, name="theirs")
        for pk in (theirs.pk, "nope", ""):
            r = self.client.get(f"/api/monitoring/terminal-logins/?device={pk}")
            self.assertEqual(r.status_code, 404)
        ObjectPermission.objects.all().delete()
        r = self.client.get(f"/api/monitoring/terminal-logins/?device={self.device.pk}")
        self.assertEqual(r.status_code, 404)

    def test_a_login_picked_for_the_machine_still_asks_there(self):
        """A pick is no yes: a new machine, address or key asks as ever."""
        from .models import LoginPick

        me = self.personal()
        LoginPick.objects.create(owner=self.ann, login=me, device=self.device)
        self.assertEqual(self.offered()["why"], "picked")

        async def scene(m):
            got = await self.answer(f"personal:{me.pk}")
            self.assertEqual((got["code"], m.secrets), ("hostkey_confirm", []))

        self.run_(scene)

    def test_a_token_is_offered_nothing(self):
        key = generate_api_key()
        ApiToken.objects.create(user=self.ann, tenant=self.tenant, name="ci",
                                key_hash=hash_api_key(key), prefix=key[:11])
        client = APIClient(HTTP_HOST="danbyte.test")
        client.credentials(HTTP_AUTHORIZATION=f"Token {key}")
        r = client.get(f"/api/monitoring/terminal-logins/?device={self.device.pk}")
        self.assertIn(r.status_code, (401, 403))

    def test_the_obvious_one(self):
        d = f"device:{self.cred.pk}"
        self.assertEqual(self.offered()["best"], d)  # the only one
        me = self.personal()
        self.assertEqual(self.offered()["best"], "")  # two, and nothing to go by
        role = DeviceRole.objects.create(tenant=self.tenant, name="Core", slug="core")
        me.default_roles.add(role)
        self.assertEqual(self.offered()["best"], "")
        Device.objects.filter(pk=self.device.pk).update(role=role)
        self.assertEqual(self.offered()["best"], f"personal:{me.pk}")
        LoginChoice.objects.create(owner=self.ann, device=self.device, choice=d)
        self.assertEqual(self.offered()["best"], d)  # what was used last
        self.cred.delete()
        self.assertEqual(self.offered()["best"], f"personal:{me.pk}")
        PersonalLogin.objects.update(secret_ref="")
        got = self.offered()
        self.assertEqual((got["best"], bool(got["logins"][0]["problem"])), ("", True))
