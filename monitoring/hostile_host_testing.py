"""For tests: an SSH host that does what a hostile one would, in a process of
its own so that what it costs is measured on our side only. No Django.

    python hostile_host_testing.py <what> [amount]
"""
from __future__ import annotations

import asyncio
import socket
import sys

import asyncssh
from asyncssh.constants import (
    MSG_CHANNEL_OPEN,
    MSG_GLOBAL_REQUEST,
    MSG_IGNORE,
)
from asyncssh.packet import Boolean, String, UInt32

HOW = sys.argv[1] if len(sys.argv) > 1 else ""
AMOUNT = int(sys.argv[2]) if len(sys.argv) > 2 else 0


class Server(asyncssh.SSHServer):
    last = None

    def connection_made(self, conn):
        Server.last = conn

    def begin_auth(self, _username):
        return True

    def password_auth_supported(self):
        return HOW != "questions"

    def validate_password(self, _username, _password):
        return True

    def kbdint_auth_supported(self):
        return HOW == "questions"

    def get_kbdint_challenge(self, *_args):
        return "", "", "", []

    def validate_kbdint_response(self, *_args):
        return "", "", "", []  # and again, for ever


async def shell(process):
    process.stdout.write("fake$ ")
    conn = Server.last
    line = conn._transport
    await asyncio.sleep(0.5)

    async def flood(kind, *payload, listen):
        """As fast as the line takes them."""
        if not listen:
            line.pause_reading()
        for n in range(AMOUNT):
            conn.send_packet(kind, *payload)
            if n % 100 == 0:
                while line.get_write_buffer_size() > 65536:
                    await asyncio.sleep(0.01)

    if HOW == "asks":
        await flood(MSG_GLOBAL_REQUEST, String(b"x"), Boolean(True), listen=False)
    elif HOW == "asks-and-listens":
        await flood(MSG_GLOBAL_REQUEST, String(b"x"), Boolean(True), listen=True)
    elif HOW == "noise":
        await flood(MSG_IGNORE, String(b""), listen=True)
    elif HOW == "channels":
        await flood(MSG_CHANNEL_OPEN, String(b"x11"), UInt32(1), UInt32(1000), UInt32(1000),
                    String(b"a"), UInt32(1), listen=True)
    elif HOW == "bomb":
        conn.send_packet(MSG_IGNORE, String(bytes(AMOUNT)))
    elif HOW == "keys":
        for _ in range(AMOUNT):
            conn._rekey_bytes_sent = conn._rekey_bytes  # due now
            conn.send_packet(MSG_IGNORE, String(b""))
            await asyncio.sleep(0.02)
    elif HOW == "deaf":
        line.pause_reading()
    elif HOW == "output":
        while True:
            process.stdout.write("x" * 4096 + "\n")
            await process.stdout.drain()
    await asyncio.sleep(3600)


async def main():
    kex = {"kex_algs": ["ecdh-sha2-nistp521"]} if HOW == "keys" else {}
    server = await asyncssh.create_server(
        Server, "127.0.0.1", 0, server_host_keys=[asyncssh.generate_private_key("ssh-ed25519")],
        process_factory=shell, line_editor=False,
        compression_algs=["zlib@openssh.com", "none"] if HOW == "bomb" else None, **kex)
    # Small, so what isn't read piles up at the other side soon.
    server.sockets[0].setsockopt(socket.SOL_SOCKET, socket.SO_RCVBUF, 65536)
    print(server.sockets[0].getsockname()[1], flush=True)
    await asyncio.sleep(3600)


if __name__ == "__main__":
    asyncio.run(main())
