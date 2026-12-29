"""An id for a text, so that two texts can be compared without showing either (#464).

Keyed with the secret key and the tenant: nobody can work out from it what a password in
the text is by trying them, nor see that two tenants have the same one.
"""
from __future__ import annotations

from django.utils.crypto import salted_hmac

SALT = "danbyte.text-id"


def key_part() -> str:
    """What every id starts with. It changes with the secret key."""
    return salted_hmac(f"{SALT}.key", "", algorithm="sha256").hexdigest()[:8]


def text_id(tenant_id, text: str) -> str:
    """Equal for equal texts of one tenant. Give it the text as it is, not masked."""
    body = f"{tenant_id}:".encode() + text.encode("utf-8", "surrogatepass")
    return f"{key_part()}{salted_hmac(SALT, body, algorithm='sha256').hexdigest()[:40]}"
