"""Danbyte's own address: where a link in a mail points.

``DeploymentSettings.public_base_url`` is the one address mails, chat messages
and webhooks link to. Nothing else is: a request's Host header is written by
whoever sends the request, so a link made from it could lead anywhere, in
somebody else's inbox. While no address is set, messages go out without links,
and Settings, Getting started and the test mail say so.

:func:`proposed` works out the address an administrator's browser uses, for
them to confirm with one press. It is never used by itself.
"""
from __future__ import annotations

import ipaddress
from urllib.parse import urlsplit

from django.conf import settings
from django.core.exceptions import DisallowedHost

#: Said wherever links are missing.
MISSING = "The address of Danbyte is not set, so messages have no links."
WHERE = "Settings, Network, Address of Danbyte"


def clean(value) -> str:
    """``value`` as an address links can be put on. ``ValueError`` with what
    is wrong with it; "" stays ""."""
    value = str(value or "").strip()
    if not value:
        return ""
    if any(c.isspace() or c in "\\<>\"'" or ord(c) < 32 for c in value):
        raise ValueError("An address has no spaces, quotes or brackets.")
    try:
        parts = urlsplit(value)
        host, _port = parts.hostname, parts.port
    except ValueError:
        raise ValueError("That is not an address. Write it like https://danbyte.acme.com.") from None
    if parts.scheme not in ("https", "http"):
        raise ValueError("Start it with https:// or http://.")
    if not host:
        raise ValueError("That is not an address. Write it like https://danbyte.acme.com.")
    if parts.username is not None or parts.password is not None:
        raise ValueError("Leave the username and password out.")
    if parts.query or parts.fragment or "?" in value or "#" in value:
        raise ValueError("Leave out everything after the address: no ? and no #.")
    return value.rstrip("/")


def public_url() -> str:
    """The confirmed address without a slash at the end, or "". One stored
    before addresses were checked, and unusable, counts as none."""
    from .models import DeploymentSettings

    try:
        return clean(DeploymentSettings.load().public_base_url)
    except ValueError:
        return ""


def link(path: str) -> str:
    """``path`` on this install as a full link, "" while the address is not
    known."""
    base = public_url()
    return f"{base}{path}" if base and path else ""


def own_host() -> str:
    """A Host header Django's own check lets pass, for a request Danbyte makes
    to itself. Not an address to link to."""
    for host in settings.ALLOWED_HOSTS:
        host = (host or "").strip()
        if host and host != "*":
            return host.lstrip(".")
    return "localhost"


def request_origin(request) -> str:
    """The origin of ``request``, "" unless its host is one the operator named
    in ALLOWED_HOSTS. A wildcard entry names nobody: under one, any Host
    header passes Django's own check. ``X-Forwarded-Host`` is not read."""
    if request is None:
        return ""
    try:
        request.get_host()  # Django's check, and what it refuses
    except DisallowedHost:
        return ""
    said = request.META.get("HTTP_HOST") or ""
    if not said:  # HTTP/1.0 and the test client: the server's own name
        said = request.get_host()
    scheme = "https" if request.is_secure() else "http"
    try:
        origin = clean(f"{scheme}://{said}")
        parts = urlsplit(origin)
    except ValueError:
        return ""
    if parts.path or f"{scheme}://{parts.netloc}" != origin:
        return ""
    host = (parts.hostname or "").rstrip(".").lower()
    internal = getattr(settings, "INTERNAL_HOST", "").strip("[]")
    named = {h.strip().strip("[]").rstrip(".").lower() for h in settings.ALLOWED_HOSTS or []
             if h.strip() and not h.strip().startswith(("*", "."))}
    if internal and internal not in {
            h.strip("[]").lower() for h in getattr(settings, "PUBLIC_ALLOWED_HOSTS", [])}:
        named.discard(internal)
    return origin if host in named else ""


def _only_here(host: str) -> bool:
    """Whether ``host`` leads nowhere from another machine."""
    if host == "localhost" or host.endswith(".localhost"):
        return True
    try:
        ip = ipaddress.ip_address(host)
    except ValueError:
        return False
    return ip.is_loopback or ip.is_unspecified or ip.is_link_local


def proposed(request) -> str:
    """The address to offer the administrator who is asking: the one their
    browser uses, when it is one the operator named and others can reach it.
    "" once an address is set."""
    if public_url():
        return ""
    origin = request_origin(request)
    return "" if not origin or _only_here(urlsplit(origin).hostname or "") else origin
