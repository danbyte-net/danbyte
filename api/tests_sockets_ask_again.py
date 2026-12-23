"""An open socket ends when its person's access does (#615): presence, one
address's checks, the assistant. The terminals are in monitoring."""
from __future__ import annotations

import asyncio
import json
from importlib import import_module
from unittest import mock

from channels.db import database_sync_to_async as db
from channels.layers import get_channel_layer
from channels.testing import WebsocketCommunicator
from django.conf import settings
from django.contrib.auth.models import User
from django.test import TransactionTestCase, override_settings

from api.models import Device, IPAddress, Prefix
from auth_api import socket_auth
from auth_api.models import ObjectPermission, UserProfile
from core.models import Organization, Tenant
from monitoring import live
from monitoring.tests_ssh_fake import signed_in


@override_settings(
    ALLOWED_HOSTS=["danbyte.test"], PUBLIC_ALLOWED_HOSTS=["danbyte.test"],
    CHANNEL_LAYERS={"default": {"BACKEND": "channels.layers.InMemoryChannelLayer"}})
class AskAgainTests(TransactionTestCase):
    @classmethod
    def tearDownClass(cls):
        super().tearDownClass()
        from auth_api.builtin_groups import ensure_builtin_groups

        ensure_builtin_groups()

    def setUp(self):
        org = Organization.objects.create(name="O", slug="o")
        self.tenant = Tenant.objects.create(org=org, name="T", slug="t")
        self.elsewhere = Tenant.objects.create(org=org, name="E", slug="e")
        self.device = Device.objects.create(tenant=self.tenant, name="sw1")
        prefix = Prefix.objects.create(tenant=self.tenant, cidr="10.0.0.0/24")
        self.ip = IPAddress.objects.create(
            tenant=self.tenant, prefix=prefix, ip_address="10.0.0.5")
        self.person()
        p = mock.patch.object(socket_auth, "RECHECK_SECONDS", 0)
        p.start()
        self.addCleanup(p.stop)

    def person(self):
        User.objects.filter(username="ann").delete()
        self.ann = User.objects.create_user("ann", password="x")
        UserProfile.objects.create(user=self.ann, role="custom").tenants.add(self.tenant)
        ObjectPermission.objects.filter(name="ann").delete()
        perm = ObjectPermission.objects.create(
            name="ann", object_types=["device", "ipaddress"], actions=["view"])
        perm.users.add(self.ann)
        perm.tenants.add(self.tenant)
        self.key = signed_in(self.ann, self.tenant)

    def socket(self, path):
        from danbyte.asgi import application

        return WebsocketCommunicator(application, path, headers=[
            (b"origin", b"https://danbyte.test"),
            (b"cookie", f"{settings.SESSION_COOKIE_NAME}={self.key}".encode())])

    #: What ends it, and the code the page gets.
    CASES = {
        "account disabled": (lambda t: User.objects.filter(pk=t.ann.pk).update(
            is_active=False), 4401),
        "account deleted": (lambda t: User.objects.filter(pk=t.ann.pk).delete(), 4401),
        "right removed": (lambda t: ObjectPermission.objects.filter(name="ann").delete(), 4403),
        "sign-in ended": (lambda t: import_module(settings.SESSION_ENGINE).SessionStore(
            t.key).delete(), 4401),
        "tenant left": (lambda t: (
            t.ann.profile.tenants.clear(),
            ObjectPermission.objects.get(name="ann").tenants.set([t.elsewhere])), 4403),
    }

    @staticmethod
    async def closed(ws) -> tuple[int, list]:
        got = []
        while True:
            event = await ws.receive_output(5)
            if event["type"] == "websocket.close":
                return event["code"], got
            got.append(json.loads(event["text"]))

    def each(self, path, provoke, skip=()):
        for name, (change, code) in self.CASES.items():
            if name in skip:
                continue
            with self.subTest(name):
                async def scene(change=change):
                    ws = self.socket(path)
                    self.assertTrue((await ws.connect(5))[0])
                    await ws.receive_output(5)
                    await db(change)(self)
                    await provoke(ws)
                    return await self.closed(ws)

                loop = asyncio.new_event_loop()
                try:
                    self.assertEqual(loop.run_until_complete(scene()), (code, self.said))
                finally:
                    asyncio.set_event_loop(None)
                    loop.close()
                self.person()

    said: list = []

    def presence(self):
        return f"/ws/presence/?object_type=device&object_id={self.device.pk}&mode=viewing"

    def test_presence_on_the_pages_ping(self):
        async def ping(ws):
            await ws.send_to(json.dumps({"type": "ping"}))

        self.each(self.presence(), ping)

    def test_presence_when_somebody_else_comes(self):
        """Names went out without a word from the page."""
        from core import presence

        group = presence.group_name(str(self.tenant.pk), "device", str(self.device.pk))

        async def comes(_ws):
            await get_channel_layer().group_send(group, {"type": "presence.refresh"})

        self.each(self.presence(), comes)

    def test_the_checks_of_an_address(self):
        async def update(_ws):
            await get_channel_layer().group_send(
                live.group_for(self.tenant.pk, str(self.ip.pk)),
                {"type": "monitoring.update", "payload": {"status": "down"}})

        self.each(f"/ws/monitoring/?ip={self.ip.pk}", update)

    def test_not_an_id(self):
        async def scene():
            return (await self.socket("/ws/monitoring/?ip=nonsense").connect(5))[0]

        loop = asyncio.new_event_loop()
        try:
            self.assertFalse(loop.run_until_complete(scene()))
        finally:
            asyncio.set_event_loop(None)
            loop.close()

    def test_the_assistant(self):
        ready = {"tenant_id": str(self.tenant.pk), "model": "m", "mode": "read"}
        from asgiref.sync import sync_to_async

        async def ask(ws):
            answered.reset_mock()
            await ws.send_to(json.dumps({"t": "ask", "text": "who am I"}))

        with (mock.patch("assistant.consumers.ChatConsumer._prepare",
                         sync_to_async(lambda _self: dict(ready))),
              mock.patch("integrations.toggles.integration_enabled", return_value=True),
              mock.patch("assistant.consumers.ChatConsumer._answer") as answered):
            for name, (_change, code) in self.CASES.items():
                self.CASES = {name: AskAgainTests.CASES[name]}
                self.said = [{"t": "error", "m": (
                    "You were signed out." if code == 4401
                    else "You do not have access to this tenant.")}]
                # What the assistant may read is asked with every tool.
                self.each("/ws/chat/", ask, skip=("right removed",))
            answered.assert_not_called()

    def test_a_working_socket_goes_on(self):
        async def scene():
            ws = self.socket(self.presence())
            await ws.connect(5)
            await ws.receive_output(5)
            for _ in range(3):
                await ws.send_to(json.dumps({"type": "ping"}))
            quiet = await ws.receive_nothing(0.5)
            await ws.disconnect()
            return quiet

        loop = asyncio.new_event_loop()
        try:
            self.assertTrue(loop.run_until_complete(scene()))
        finally:
            asyncio.set_event_loop(None)
            loop.close()
