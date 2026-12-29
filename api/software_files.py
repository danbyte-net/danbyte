"""What a platform's version says about its file (#395): the address and the
checksum. Danbyte only keeps the text: it never fetches the address."""
from __future__ import annotations

import re
from urllib.parse import parse_qsl, urlsplit

from django.core.exceptions import ValidationError

SCHEMES = ("http", "https", "ftp", "ftps", "sftp", "scp", "tftp")

#: Query parameters that carry a login: a signed link, a token, a password.
_SECRET_PARAM = re.compile(
    r"^(pass(word|wd)?|pwd|secret|sig|signature|key|(.*[-_])?(token|secret|signature|password)"
    r"|api[-_]?key|access[-_]?key|private[-_]?key)$", re.I)

#: Checksum type by the number of hex digits.
CHECKSUM_TYPES = {32: "md5", 40: "sha1", 64: "sha256", 128: "sha512"}


def _no_login(value: str):
    """The parts of ``value``; refuses one that carries a password or a key.
    The message never repeats the address."""
    try:
        parts = urlsplit(value)
        parts.port  # noqa: B018 - "user:pa/ss@host" shows up as a wrong port
        secret = parts.password is not None or any(
            _SECRET_PARAM.match(k)
            for k, _v in [*parse_qsl(parts.query, keep_blank_values=True),
                          *parse_qsl(parts.fragment, keep_blank_values=True)])
    except ValueError:
        raise ValidationError("This is not a valid address.") from None
    if secret:
        raise ValidationError("Leave passwords and keys out of the address.")
    return parts


def validate_file_address(value: str) -> None:
    if not value:
        return
    if re.search(r"[\s\\\x00-\x1f]", value):
        raise ValidationError("This is not a valid address.")
    parts = _no_login(value)
    if parts.scheme.lower() not in SCHEMES or not parts.hostname:
        raise ValidationError(f"Start the address with one of: {', '.join(SCHEMES)}.")


def validate_notes_url(value: str) -> None:
    if value:
        _no_login(value)


def clean_checksum(value: str) -> str:
    return (value or "").strip().lower()


def checksum_type(value: str) -> str:
    """``md5``, ``sha1``, ``sha256`` or ``sha512``, told by the length."""
    return CHECKSUM_TYPES.get(len(value or ""), "")


def validate_checksum(value: str) -> None:
    if value and not (checksum_type(value) and re.fullmatch(r"[0-9a-fA-F]+", value)):
        raise ValidationError("Not an MD5, SHA-1, SHA-256 or SHA-512 checksum.")
