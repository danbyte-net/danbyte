"""Sign in to Microsoft Entra ID as an application.

The client-credentials flow, for everything in Danbyte that talks to Azure: Key
Vault (:mod:`monitoring.secret_store_azure`) and the assistant's Azure OpenAI
provider (:mod:`assistant.providers`). Each brings its own app registration, so
the credential of one never opens the other.

No Azure SDK: it is one POST, and the SDK would pull a dependency tree into an
airgapped installer for nothing.

The sign-in endpoint must be ``https://``: the client secret is posted to it
(#512). The request goes through the outbound guard unless the caller passes
its own ``post``. A redirect is never followed.
"""
from __future__ import annotations

import hashlib
import re
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from urllib.parse import urlsplit

import requests

from .ssrf import SSRFError, safe_post

PUBLIC_AUTHORITY = "https://login.microsoftonline.com"

# Tokens shared by everything in this process (#510). Callers build a fresh
# object per operation, so a cache on the instance never got a second hit.
# Keyed on everything that decides the token - authority, directory, client,
# scope, and a digest of the client secret - so a settings change misses the
# cache and signs in again at once.
_TOKENS: dict[tuple, tuple[str, float]] = {}
_TOKENS_LOCK = threading.Lock()
#: One per key, so a slow sign-in holds up only who needs the same token.
_SIGNING_IN: dict[tuple, threading.Lock] = {}
#: Renew this long before the token's stated expiry (at most half its life).
TOKEN_MARGIN = 300

#: What went wrong, by the code Entra ID gives. Microsoft may change the codes,
#: so whoever shows one falls back to Entra ID's own words.
#: https://learn.microsoft.com/en-us/entra/identity-platform/reference-error-codes
REASONS = {
    "7000215": "The client secret is wrong. Copy its value, not its ID.",
    "7000222": "The client secret has expired. Make a new one in Azure.",
    "700016": "The application isn't in this directory. Check both IDs.",
    "90002": "There is no directory with this ID.",
}


class EntraError(RuntimeError):
    """The sign-in failed. ``status`` is the HTTP status (0 when there was no
    answer) and ``said`` the start of the answer, without any secret in it."""

    def __init__(self, message: str, *, status: int = 0, said: str = ""):
        super().__init__(message)
        self.status = status
        self.said = said

    @property
    def reason(self) -> str:
        """In plain words, or ``""`` for a code that isn't in :data:`REASONS`."""
        codes = re.findall(r"AADSTS(\d+)", self.said)
        return next((REASONS[c] for c in codes if c in REASONS), "")


def clear_token_cache() -> None:
    """Forget every cached token."""
    with _TOKENS_LOCK:
        _TOKENS.clear()


def https_url_problem(value: str, label: str) -> str:
    """Why ``value`` is not an https URL with a host, or ``""`` when it is.

    Azure serves everything over HTTPS only, so a plain-http value is a typo or
    a man in the middle: the client secret, the bearer token and what they
    protect would cross the wire in clear (#512)."""
    parts = urlsplit((value or "").strip())
    if parts.scheme.lower() != "https" or not parts.hostname:
        return f"{label} must be an https:// URL."
    return ""


def scrub(text: str, *secrets: str) -> str:
    """``text`` without ``secrets`` or any token. Something in between that
    echoes a request must not hand out what it signs in with."""
    with _TOKENS_LOCK:
        tokens = [token for token, _ in _TOKENS.values()]
    for secret in (*secrets, *tokens):
        if secret:
            text = text.replace(secret, "•••")
    return text


@dataclass(frozen=True)
class App:
    """An app registration, and what it signs in for."""

    directory_id: str
    client_id: str
    client_secret: str = field(repr=False)
    scope: str
    #: Named in an error, to tell one sign-in from another.
    service: str
    authority: str = ""
    timeout: float = 8
    #: Sends the sign-in. The outbound guard unless the caller has a reason.
    post: Callable = field(default=safe_post, repr=False, compare=False)

    @property
    def endpoint(self) -> str:
        return (self.authority or PUBLIC_AUTHORITY).rstrip("/")

    def _key(self) -> tuple:
        secret = hashlib.sha256(self.client_secret.encode()).hexdigest()
        return (self.endpoint, self.directory_id, self.client_id, self.scope, secret)

    def token(self, *, renew: bool = False) -> str:
        """A token from the process-wide cache, signing in when there is none,
        it is about to expire, or ``renew`` (the service refused the cached
        one). Concurrent callers for the same token share one sign-in."""
        key = self._key()
        with _TOKENS_LOCK:
            signing_in = _SIGNING_IN.setdefault(key, threading.Lock())
        with signing_in:
            now = time.monotonic()
            with _TOKENS_LOCK:
                hit = _TOKENS.get(key)
            if hit and not renew and now < hit[1]:
                return hit[0]
            token, lifetime = self._sign_in()
            margin = min(TOKEN_MARGIN, lifetime // 2)
            with _TOKENS_LOCK:
                for stale in [k for k, (_, exp) in _TOKENS.items() if exp <= now]:
                    del _TOKENS[stale]
                _TOKENS[key] = (token, now + max(0, lifetime - margin))
            return token

    def _sign_in(self) -> tuple[str, int]:
        """One client-credentials round trip: ``(access_token, expires_in)``."""
        problem = https_url_problem(self.endpoint, "Sign-in endpoint")
        if problem:
            raise EntraError(problem)
        try:
            r = self.post(
                f"{self.endpoint}/{self.directory_id}/oauth2/v2.0/token",
                data={
                    "grant_type": "client_credentials",
                    "client_id": self.client_id,
                    "client_secret": self.client_secret,
                    "scope": self.scope,
                },
                timeout=self.timeout,
                allow_redirects=False,
            )
        except (requests.RequestException, SSRFError) as exc:
            raise EntraError(f"Entra ID unreachable: {exc}") from exc
        if r.status_code != 200:
            # The body names the AADSTS code, which is what an operator needs
            # to tell a wrong secret from a missing role assignment.
            said = scrub(r.text or "", self.client_secret)[:200]
            raise EntraError(f"{self.service} sign-in failed ({r.status_code}): {said}",
                             status=r.status_code, said=said)
        try:
            body = r.json()
        except ValueError:
            body = None
        if not isinstance(body, dict):
            raise EntraError("The server's answer isn't from Entra ID. Check the address.")
        token = body.get("access_token")
        if not isinstance(token, str) or not token:
            raise EntraError(f"{self.service} sign-in returned no access token.", status=200)
        try:
            lifetime = int(body.get("expires_in") or 3600)
        except (TypeError, ValueError):
            lifetime = 3600
        return token, lifetime
