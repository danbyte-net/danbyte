"""SSRF guard for outbound, user-configured network egress (webhooks,
notifications, automation, device-type import, SMTP/LDAP relays, monitoring
targets).

Resolves the host and rejects every address that isn't public unicast:
loopback, RFC1918, RFC 6598 shared address space (CGNAT, Tailscale, NetBird),
link-local ``169.254.0.0/16`` (cloud metadata!), ULA, the other IANA
special-purpose ranges, and IPv6 forms that carry one of those IPv4 addresses
- so a tenant admin can't point egress at internal services and read the
response back. The classification lives in ``danbyte_checks.netguard``.

Internal targets that are *legitimately* needed (e.g. an on-prem automation
runner or SMTP relay) are allow-listed via ``DANBYTE_SSRF_ALLOWLIST`` - a
comma-separated list of CIDRs/IPs whose resolved addresses are permitted.
Empty by default.

Three entry points:
- URL callers use ``safe_request`` / ``safe_post`` / ``safe_get`` instead of
  ``requests.*`` - they validate the host, force ``allow_redirects=False`` (a
  redirect could bounce to an internal address), AND **pin the connection to
  the validated IP** so a DNS-rebinding flip between the check and the connect
  can't reach an internal address (TOCTOU).
- Clients that keep a session across calls (login once, reuse a token) use
  ``SafeSession`` - a ``requests.Session`` that applies the same checks and
  pinning to every request it makes.
- Bare host:port callers (SMTP, LDAP) use ``assert_public_host(host, port)``
  before opening their own socket, or ``resolve_public_host`` to get the
  checked addresses and connect to one of them (SFTP backup targets).
"""
from __future__ import annotations

import ipaddress
import os
import socket
import ssl
from functools import lru_cache
from urllib.parse import urlparse, urlunparse

import requests
from requests.adapters import HTTPAdapter
from requests.utils import should_bypass_proxies

from danbyte_checks import netguard

from .trial import leaving


class SSRFError(ValueError):
    """Raised when an outbound target resolves to a non-public address."""


@lru_cache(maxsize=1)
def _allowlist() -> tuple:
    nets = []
    for part in os.getenv("DANBYTE_SSRF_ALLOWLIST", "").split(","):
        part = part.strip()
        if not part:
            continue
        try:
            nets.append(ipaddress.ip_network(part, strict=False))
        except ValueError:
            continue
    return tuple(nets)


def _db_allowlist() -> tuple:
    """Deployment-admin-managed allowlist (Settings → Network).

    Read fresh per check - guards run rarely and the singleton read is one
    indexed query, while caching would make the setting appear to "not work"
    until a restart. Deployment tier on purpose: a TENANT admin must never be
    able to widen the guard (that's who it protects against).
    """
    try:
        from core.models import DeploymentSettings

        entries = DeploymentSettings.load().ssrf_allowlist or []
    except Exception:  # noqa: BLE001 - DB not ready (migrations, early boot)
        return ()
    nets = []
    for part in entries:
        try:
            nets.append(ipaddress.ip_network(str(part).strip(), strict=False))
        except ValueError:
            continue
    return tuple(nets)


def _blocked(ip: str) -> bool:
    """Whether ``ip`` is refused: anything but a public unicast address (every
    IANA special-purpose range, RFC 6598 shared address space included), and
    any IPv6 form that carries such an IPv4 address (mapped, translated,
    NAT64, 6to4, Teredo). Only the deployment allow-list widens this."""
    addr = ipaddress.ip_address(ip)
    allow = _allowlist() + _db_allowlist()

    def allowed(a) -> bool:
        return any(a in net for net in allow)

    embedded = netguard.embedded_v4(addr)
    if allowed(addr) and not any(
        netguard.is_non_public(v4) and not allowed(v4) for v4 in embedded
    ):
        return False
    same = netguard.same_host_v4(addr)
    if same is not None and allowed(same):
        return False
    return netguard.is_non_public(addr)


#: The internal ranges a cloud's private endpoint can have: RFC 1918, and
#: RFC 6598, which Azure treats as private too. Never loopback, link-local
#: (cloud metadata) or an IPv6 form that carries one of these.
_PRIVATE_ENDPOINT_NETS = tuple(
    ipaddress.ip_network(n)
    for n in ("10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16", "100.64.0.0/10")
)


def host_under(host: str, domains) -> bool:
    """Whether ``host`` is a name below one of ``domains``, by whole labels:
    ``a.example.com`` is below ``example.com``; ``a-example.com`` and
    ``example.com.evil.net`` are not."""
    host = (host or "").lower().rstrip(".")
    return any(host.endswith("." + d) and host != "." + d for d in domains)


def _private_endpoint(ip: str) -> bool:
    addr = ipaddress.ip_address(ip)
    return addr.version == 4 and any(addr in net for net in _PRIVATE_ENDPOINT_NETS)


def _resolve_public(host: str, port: int, private_under=()) -> list[str]:
    """Resolve ``host`` and return its addresses, or raise :class:`SSRFError`
    if it doesn't resolve or ANY resolved address is non-public. A name below
    one of ``private_under`` may have a private endpoint's address."""
    leaving("another system")
    if not host:
        raise SSRFError("No host to resolve.")
    try:
        infos = socket.getaddrinfo(host, port, proto=socket.IPPROTO_TCP)
    except socket.gaierror as exc:
        raise SSRFError(f"Could not resolve host '{host}': {exc}") from exc
    ips = []
    for info in infos:
        ip = info[4][0]
        if _blocked(ip) and not (host_under(host, private_under) and _private_endpoint(ip)):
            raise SSRFError(
                f"Host '{host}' resolves to a non-public address ({ip}). A "
                "deployment admin can permit it under Settings → Security → "
                "Outbound connections (or via DANBYTE_SSRF_ALLOWLIST)."
            )
        ips.append(ip)
    if not ips:
        raise SSRFError(f"Host '{host}' did not resolve to any address.")
    return ips


def _split(url: str) -> tuple[str, str, int]:
    parsed = urlparse(url or "")
    if parsed.scheme not in ("http", "https"):
        raise SSRFError(f"URL scheme '{parsed.scheme or '(none)'}' is not allowed.")
    host = parsed.hostname
    if not host:
        raise SSRFError("URL has no host.")
    port = parsed.port or (443 if parsed.scheme == "https" else 80)
    return parsed.scheme, host, port


def assert_public_url(url: str) -> None:
    """Raise :class:`SSRFError` unless ``url`` is http(s) and every address its
    host resolves to is public (or explicitly allow-listed)."""
    _, host, port = _split(url)
    _resolve_public(host, port)


def assert_public_host(host: str, port: int) -> None:
    """Validate a bare ``host:port`` (SMTP, LDAP, …) resolves only to public
    addresses. Raises :class:`SSRFError` otherwise. Use before opening a raw
    socket to a user-configured host."""
    _resolve_public(host, int(port))


def resolve_public_ip(host: str, port: int) -> str:
    """The address to pin a connection to: like :func:`assert_public_host`,
    but returns the first validated address so the caller connects to exactly
    what was checked instead of resolving the name again."""
    return _resolve_public(host, int(port))[0]


def pinned_url(url: str, ip: str) -> tuple[str, str]:
    """``(url with its host replaced by ip, Host header for the original)``."""
    parsed = urlparse(url)
    scheme, host = parsed.scheme, parsed.hostname
    netloc_ip = f"[{ip}]" if ":" in ip else ip
    if parsed.port:
        netloc_ip += f":{parsed.port}"
    default_port = 443 if scheme == "https" else 80
    host_header = host if parsed.port in (None, default_port) else f"{host}:{parsed.port}"
    return urlunparse(parsed._replace(netloc=netloc_ip)), host_header


def mount_pinned_adapter(session: requests.Session, url: str, server_hostname: str) -> None:
    """Mount a :class:`_PinnedSNIAdapter` for the pinned https ``url``'s origin
    so TLS is verified against ``server_hostname``, not the address. One
    adapter per origin, reused so keep-alive works; remounted only if the
    hostname behind the same address changes. The trailing slash keeps 1.2.3.4
    from also matching 1.2.3.45 or another port."""
    parsed = urlparse(url)
    if parsed.scheme != "https":
        return
    prefix = f"https://{parsed.netloc}/"
    adapter = session.adapters.get(prefix)
    if not isinstance(adapter, _PinnedSNIAdapter) or adapter._sni != server_hostname:
        session.mount(prefix, _PinnedSNIAdapter(server_hostname))


def pinned_ssl_context(server_hostname: str, *, verify: bool = True) -> ssl.SSLContext:
    """An ``ssl.SSLContext`` for clients built on ``http.client`` (pyVmomi)
    that connect to a pinned address: whatever host the client wraps the
    socket for, SNI and certificate verification use ``server_hostname``.
    ``verify=False`` keeps the encryption but checks no certificate, the same
    as the clients' own "do not verify" switch."""
    ctx = _PinnedSSLContext(ssl.PROTOCOL_TLS_CLIENT)
    ctx.sni_hostname = server_hostname
    if verify:
        ctx.load_default_certs()
    else:
        ctx.check_hostname = False
        ctx.verify_mode = ssl.CERT_NONE
    return ctx


def warn_if_private(url: str, what: str, logger) -> None:
    """Log a warning when ``url``'s host resolves to a non-public address.

    For URLs a deployment admin sets (the SSO identity provider): those stay
    allowed, since an internal IdP is normal, but an address nobody expected
    is visible in the log. Never raises; the request reports its own errors.
    Allow-listed addresses do not warn."""
    try:
        _, host, port = _split(url)
        infos = socket.getaddrinfo(host, port, proto=socket.IPPROTO_TCP)
    except (SSRFError, OSError, ValueError):
        return
    private = sorted({info[4][0] for info in infos if _blocked(info[4][0])})
    if private:
        logger.warning(
            "%s %s resolves to a non-public address (%s); allowed because a deployment "
            "admin set it.", what, host, ", ".join(private),
        )


def resolve_public_host(host: str, port: int) -> list[str]:
    """Like :func:`assert_public_host`, but return the validated addresses so
    a non-HTTP client (SFTP) can connect to one of them directly - the same
    pinning the URL helpers do against a DNS flip between check and connect."""
    return _resolve_public(host, int(port))


class _PinnedSNIAdapter(HTTPAdapter):
    """Verifies TLS against the original hostname while the URL connects to a
    pre-validated IP - so cert checking still works after we rewrite the URL's
    host to the pinned address."""

    def __init__(self, server_hostname: str, **kw):
        self._sni = server_hostname
        super().__init__(**kw)

    def init_poolmanager(self, connections, maxsize, block=False, **kw):
        kw["server_hostname"] = self._sni
        kw["assert_hostname"] = self._sni
        super().init_poolmanager(connections, maxsize, block=block, **kw)

    def proxy_manager_for(self, proxy, **proxy_kwargs):
        # Through an outbound proxy the tunnel still ends at the pinned IP, so
        # the target's TLS must be checked against the hostname here as well.
        proxy_kwargs.setdefault("server_hostname", self._sni)
        proxy_kwargs.setdefault("assert_hostname", self._sni)
        return super().proxy_manager_for(proxy, **proxy_kwargs)


class _PinnedSSLContext(ssl.SSLContext):
    """See :func:`pinned_ssl_context`."""

    sni_hostname = ""

    def wrap_socket(self, sock, *args, server_hostname=None, **kwargs):
        return super().wrap_socket(
            sock, *args, server_hostname=self.sni_hostname or server_hostname, **kwargs
        )


class SafeSession(requests.Session):
    """A ``requests.Session`` hardened against SSRF on every request it makes:
    the host must resolve to a public (or allow-listed) IP, the connection is
    **pinned to that IP** (closing the DNS-rebinding TOCTOU) with the Host
    header and TLS SNI/cert verification kept on the original hostname, and
    redirects are never followed - not even when a caller or ``Session.get``'s
    default asks for them (#321).

    Use it where a client logs in once and reuses the session's headers,
    cookies or ``verify`` for a whole pass (vCenter, Cloud Director); one-shot
    callers use :func:`safe_request` / :func:`safe_get` / :func:`safe_post`.

    ``private_under`` names a cloud's own domains (``openai.azure.com``). A host
    below one may also have an internal address, over https only: that is how a
    private endpoint of that service looks from inside.
    """

    def __init__(self, *, private_under=()):
        super().__init__()
        self._private_under = tuple(private_under)

    def request(self, method, url, **kwargs):
        scheme, host, port = _split(url)
        ip = _resolve_public(host, port, self._private_under if scheme == "https" else ())[0]
        kwargs["allow_redirects"] = False

        pinned, host_header = pinned_url(url, ip)
        headers = dict(kwargs.pop("headers", None) or {})
        headers.setdefault("Host", host_header)

        if self.trust_env and should_bypass_proxies(url, no_proxy=None):
            # NO_PROXY names hosts; decide on the hostname, not the pinned IP
            # the URL now carries, so an exempted host stays direct.
            proxies = dict(kwargs.pop("proxies", None) or {})
            proxies.setdefault("no_proxy", ip)
            kwargs["proxies"] = proxies

        mount_pinned_adapter(self, pinned, host)
        return super().request(method, pinned, headers=headers, **kwargs)


def safe_request(method: str, url: str, *, private_under=(), **kwargs):
    """``requests.request`` hardened against SSRF: validates the host resolves
    to a public IP, forces ``allow_redirects=False``, and **pins the connection
    to the validated IP** (closing the DNS-rebinding TOCTOU) while preserving
    the Host header and TLS SNI/cert verification against the original host.
    ``private_under``: see :class:`SafeSession`."""
    with SafeSession(private_under=private_under) as sess:
        return sess.request(method, url, **kwargs)


def safe_post(url: str, **kwargs):
    return safe_request("POST", url, **kwargs)


def safe_get(url: str, **kwargs):
    return safe_request("GET", url, **kwargs)
