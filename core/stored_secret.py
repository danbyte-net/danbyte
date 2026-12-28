"""A stored secret belongs to the server it was typed for.

Secrets are never returned by the API, but an edit that points a connection at
another host would have Danbyte send the stored one there. So an edit that
moves a connection, or that drops the check on who answers, has to bring the
secret again. :func:`require_again` is that rule, shared by every connection
type that stores one.
"""
from __future__ import annotations

from urllib.parse import urlsplit

from rest_framework.serializers import ValidationError

MOVED = "Enter it again: the address changed."
CHECKS_OFF = "Enter it again: certificate checks are off now."
KEY_CHANGED = "Enter it again: the host key changed."
PLAIN = "Enter it again: the connection is not encrypted now."

_DEFAULT_PORTS = {"http": 80, "https": 443, "ldap": 389, "ldaps": 636}


def origin(url: str) -> tuple:
    """``(scheme, host, port)`` of a URL, the port filled in when it is the
    scheme's own. A URL that clients may read differently (user info, a
    backslash, white space) is its own origin, so any change to it counts."""
    url = (url or "").strip()
    if any(c in "\\@" or c.isspace() or ord(c) < 32 for c in url):
        return (url,)
    try:
        parts = urlsplit(url)
        port = parts.port
    except ValueError:
        return (url,)
    scheme = parts.scheme.lower()
    return scheme, (parts.hostname or "").lower(), port or _DEFAULT_PORTS.get(scheme)


def _plain(value):
    return value.strip().lower() if isinstance(value, str) else value


def _changed(old, attrs, fields) -> bool:
    return any(attrs.get(f) and _plain(attrs[f]) != _plain(getattr(old, f)) for f in fields)


def moved(old, attrs, *, urls=(), address=()) -> bool:
    """Whether ``attrs`` sends the connection ``old`` somewhere else: another
    origin in one of ``urls``, or another value in one of ``address``. Blank is
    nowhere, so clearing an address is no move; filling it in again is."""
    return _changed(old, attrs, address) or any(
        attrs.get(f) and origin(attrs[f]) != origin(getattr(old, f)) for f in urls
    )


def require_again(
    field: str, old, attrs, *, stored, given, urls=(), address=(), checks=(), tls=(),
) -> None:
    """Refuse an edit that would send the stored secret to a place it was not
    typed for. ``field`` is where the form shows the message. ``checks`` and
    ``tls`` name switches whose turning off leaves the secret less protected.
    """
    if old is None or given or not stored:
        return
    if moved(old, attrs, urls=urls, address=address):
        raise ValidationError({field: MOVED})
    for names, message in ((tls, PLAIN), (checks, CHECKS_OFF)):
        if any(getattr(old, f) and f in attrs and not attrs[f] for f in names):
            raise ValidationError({field: message})


def require_smtp_password(old, attrs) -> None:
    """The rule for the three mail settings (deployment, tenant, site). A relay
    without a login has no use for the password, so that move drops it."""
    given = attrs.get("smtp_password")
    stored = (old.secrets or {}).get("password") if old is not None else None
    if not stored or given:
        return
    if moved(old, attrs, address=("smtp_host", "smtp_port")):
        if _forget_without_login(old, attrs, "smtp_username", "password"):
            return
        raise ValidationError({"smtp_password": MOVED})
    if old.smtp_security != "none" and attrs.get("smtp_security") == "none":
        raise ValidationError({"smtp_password": PLAIN})


_MAIL = ("override_email", "email_enabled", "smtp_host", "smtp_port", "smtp_security",
         "smtp_username", "email_from")


def require_mail_server(old, attrs) -> None:
    """Email can't be on without a server, in the same three settings. Asked
    only when one of them changes: whoever has it like that from before can
    still save everything else."""
    from types import SimpleNamespace

    from .effective_settings import has_mail_server

    def now(name, default=None):
        return attrs.get(name, getattr(old, name, default))

    if not any(f in attrs and attrs[f] != getattr(old, f, None) for f in _MAIL):
        return
    if now("override_email", True) and now("email_enabled") and not has_mail_server(
            SimpleNamespace(smtp_host=now("smtp_host"))):
        raise ValidationError({"smtp_host": "Fill in the mail server, or turn email off."})


def require_ldap_password(old, attrs) -> None:
    """The rule for the two directories (deployment, tenant)."""
    given = attrs.get("ldap_bind_password")
    stored = (old.secrets or {}).get("ldap_bind_password") if old is not None else None
    if not stored or given:
        return
    # Several servers may be listed, separated by spaces or commas.
    if "ldap_server_uri" in attrs:
        def servers(value):
            return {origin(u) for u in (value or "").replace(",", " ").split()}

        if servers(attrs["ldap_server_uri"]) - servers(old.ldap_server_uri):
            if _forget_without_login(old, attrs, "ldap_bind_dn", "ldap_bind_password"):
                return
            raise ValidationError({"ldap_bind_password": MOVED})
    if old.ldap_start_tls and attrs.get("ldap_start_tls") is False:
        uri = attrs.get("ldap_server_uri", old.ldap_server_uri) or ""
        if any(o[0] != "ldaps" for o in map(origin, uri.replace(",", " ").split())):
            raise ValidationError({"ldap_bind_password": PLAIN})
    if not old.ldap_ignore_cert and attrs.get("ldap_ignore_cert"):
        raise ValidationError({"ldap_bind_password": CHECKS_OFF})


def _forget_without_login(old, attrs, login_field, key) -> bool:
    if (attrs.get(login_field, getattr(old, login_field)) or "").strip():
        return False
    old.secrets = {k: v for k, v in (old.secrets or {}).items() if k != key}
    return True
