"""SSH checker.

``up`` = TCP connect **and** authentication succeed (or, when a ``command`` is
configured, the command meets its exit-code / output criteria). Auth failure is
distinguished from connect failure: a refused/timed-out connection is ``down``
(the host is unreachable), while a reachable host that rejects the credentials
is ``degraded`` (it's up, the check just can't log in) - surfaced so a rotated
password doesn't read as an outage.

Credentials come from ``secret_params`` (encrypted at rest): ``username`` +
``password`` and/or ``private_key`` (PEM string). ``params["host_keys"]`` (lines of
key type and key) are the only host keys they are sent to. A host that shows
another one, or a check without any, gets no login: ``degraded``, and says why. A
check with no credentials verifies nothing, as it has nothing to lose.
"""
from __future__ import annotations

import asyncio
import contextlib
import time

import base64

import asyncssh

from . import patterns
from .base import CheckConfigError, CheckOutcome, register, require_port


def _capture_host_key(conn) -> dict | None:
    """The SSH host key the server presented, as
    ``{key_type, public_key(b64), fingerprint}`` - the shape the Django side
    reconciles into a ``SSHHostKey`` and drifts on. Best-effort: any asyncssh
    version/API surprise degrades to ``None`` and never disturbs the
    reachability check that is this probe's real job. The fingerprint matches
    ``danbyte_checks.ssh_hostkey.fingerprint_from_blob`` for the same key, so an
    observed key and an uploaded one are the same identity."""
    try:
        key = conn.get_server_host_key()
        if key is None:
            return None
        blob = base64.b64encode(key.public_data).decode("ascii")
        return {
            "key_type": key.get_algorithm(),
            "public_key": blob,
            "fingerprint": key.get_fingerprint(),  # "SHA256:…"
        }
    except Exception:  # noqa: BLE001 - host-key capture is a bonus, never fatal
        return None


NOBODY = "Not signed in: nobody accepted this SSH host key for this address."
ANOTHER = "Not signed in: this isn't the SSH host key that was accepted for this address."


class _OnlyTo(asyncssh.SSHClient):
    """Goes on to sign in only with a host whose key is one of ``lines``."""

    def __init__(self, lines):
        self.lines = {" ".join(str(x).split()[:2]) for x in lines}
        self.algorithms: list[str] = []
        for line in sorted(self.lines):
            with contextlib.suppress(asyncssh.KeyImportError, ValueError):
                self.algorithms += [
                    a.decode() for a in asyncssh.import_public_key(line).sig_algorithms]
        self.shown: dict | None = None

    def validate_host_public_key(self, host, addr, port, key) -> bool:
        blob = base64.b64encode(key.public_data).decode("ascii")
        self.shown = {"key_type": key.get_algorithm(), "public_key": blob,
                      "fingerprint": key.get_fingerprint()}
        return f"{key.get_algorithm()} {blob}" in self.lines

    def validate_host_ca_key(self, host, addr, port, key) -> bool:
        return False


@register
class SshChecker:
    kind = "ssh"

    def validate_params(self, params: dict) -> None:
        if "port" in params and params["port"] is not None:
            require_port(params)
        out_re = params.get("expected_output_regex")
        if out_re:
            if problem := patterns.check(out_re):
                raise CheckConfigError(f"'expected_output_regex': {problem}")

    async def run(
        self, target: str, params: dict, secret_params: dict, timeout_ms: int
    ) -> CheckOutcome:
        port = int(params.get("port", 22))
        username = secret_params.get("username") or params.get("username")
        password = secret_params.get("password")
        client_key = secret_params.get("private_key")
        command = params.get("command")
        timeout_s = max(timeout_ms / 1000, 0.2)
        started = time.monotonic()
        # Danbyte 0.22 and later say which keys, and give no password without.
        trusted = params.get("host_keys")
        client = _OnlyTo(trusted or []) if trusted is not None else None
        nobody = trusted is not None and not (password or client_key)

        conn_kwargs = {
            "port": port,
            "known_hosts": None if client is None else ([], [], []),
            "compression_algs": None,
        }
        if client is not None:
            # Only the login it was given, and the accepted keys asked for first.
            conn_kwargs |= {"client_factory": lambda: client, "agent_path": None,
                            "client_keys": None}
            if client.algorithms:
                conn_kwargs["server_host_key_algs"] = "^" + ",".join(client.algorithms)
        # asyncssh rejects username=None; omit it to fall back to the local
        # user for a connect-only reachability probe.
        if username:
            conn_kwargs["username"] = username
        if password:
            conn_kwargs["password"] = password
        if client_key:
            try:
                conn_kwargs["client_keys"] = [asyncssh.import_private_key(client_key)]
            except (asyncssh.KeyImportError, ValueError) as e:
                return CheckOutcome.unknown(f"bad private_key: {e}")

        try:
            async with asyncio.timeout(timeout_s):
                async with asyncssh.connect(target, **conn_kwargs) as conn:
                    latency = (time.monotonic() - started) * 1000
                    host_key = _capture_host_key(conn)
                    if not command:
                        detail = {"port": port, "auth": True}
                        if host_key:
                            detail["host_key"] = host_key
                        return CheckOutcome("up", latency, detail)
                    result = await conn.run(command, check=False)
                    detail = {
                        "port": port,
                        "command": command,
                        "exit_status": result.exit_status,
                    }
                    if host_key:
                        detail["host_key"] = host_key
                    ok = True
                    exp_code = params.get("expected_exit_code")
                    if exp_code is not None and result.exit_status != int(exp_code):
                        ok = False
                    out_re = params.get("expected_output_regex")
                    if ok and out_re:
                        ok = patterns.compile(out_re).search(
                            result.stdout or "") is not None
                        if not ok:
                            detail["output_mismatch"] = out_re
                    return CheckOutcome("up" if ok else "degraded", latency, detail)
        except asyncssh.HostKeyNotVerifiable as e:
            if client is None or client.shown is None:
                return CheckOutcome("down", None, {"port": port, "error": str(e)})
            return CheckOutcome("degraded", None, {
                "port": port, "auth": False, "host_key": client.shown,
                "error": NOBODY if nobody else ANOTHER})
        except asyncssh.PermissionDenied as e:
            # Reachable but auth rejected → degraded, not down.
            return CheckOutcome(
                "degraded", None, {"port": port, "auth": False, "error": str(e)}
            )
        except (OSError, asyncssh.Error, asyncio.TimeoutError) as e:
            return CheckOutcome("down", None, {"port": port, "error": str(e) or type(e).__name__})
        except Exception as e:  # noqa: BLE001 - config/internal issue → unknown
            return CheckOutcome.unknown(f"ssh error: {e}", port=port)
