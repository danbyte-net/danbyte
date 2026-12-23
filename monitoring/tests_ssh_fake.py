"""An SSH server for tests: a real one, in the test's own event loop. What is
typed decides what it does. No test reaches a machine."""
from __future__ import annotations

import asyncio
from importlib import import_module

import asyncssh
from django.conf import settings
from django.contrib.auth import BACKEND_SESSION_KEY, HASH_SESSION_KEY, SESSION_KEY

PASSWORD = "vm-pw-s3cret"


def signed_in(user, tenant=None):
    """A browser session of ``user``: its key."""
    store = import_module(settings.SESSION_ENGINE).SessionStore()
    store[SESSION_KEY] = str(user.pk)
    store[BACKEND_SESSION_KEY] = settings.AUTHENTICATION_BACKENDS[-1]
    store[HASH_SESSION_KEY] = user.get_session_auth_hash()
    if tenant is not None:
        store["current_tenant_id"] = str(tenant.pk)
    store.create()
    return store.session_key


class _Server(asyncssh.SSHServer):
    def begin_auth(self, _username):
        return True

    def password_auth_supported(self):
        return True

    def validate_password(self, _username, password):
        return password == PASSWORD


async def _shell(process):
    """``flood`` writes without end, ``deaf`` stops reading, ``bye`` leaves; else
    a line comes back."""
    process.stdout.write("fake$ ")
    try:
        while True:
            try:
                line = await process.stdin.readline()
            except asyncssh.TerminalSizeChanged:
                continue
            word = line.strip()
            if not line:
                break
            if word == "bye":
                break
            if word == "flood":
                while True:
                    process.stdout.write("x" * 4096 + "\n")
                    await process.stdout.drain()
            if word == "deaf":
                process.channel.pause_reading()
                await asyncio.sleep(3600)
            process.stdout.write(f"got {word}\n")
    except (asyncssh.Error, OSError):
        return
    process.exit(0)


class FakeHost:
    """``async with FakeHost() as host:`` with ``port`` and ``key`` (the host key
    as a known_hosts line has it: type and base64)."""

    async def __aenter__(self):
        key = asyncssh.generate_private_key("ssh-ed25519")
        self.key_type, self.key = key.export_public_key().decode().split()[:2]
        self.fingerprint = key.get_fingerprint()
        self._server = await asyncssh.create_server(
            _Server, "127.0.0.1", 0, server_host_keys=[key], process_factory=_shell,
            line_editor=False)
        self.port = self._server.sockets[0].getsockname()[1]
        return self

    async def __aexit__(self, *_exc):
        self._server.close()
        await asyncio.wait_for(self._server.wait_closed(), 5)
