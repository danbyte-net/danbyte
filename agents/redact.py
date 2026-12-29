"""What a tool call may show once it has run.

A tool gets its arguments as given; the call log, the stored chat and the chat
panel get them from :func:`digest`, and texts about the call (its error, its
card) from :func:`scrub`. One set of rules for all of them.
"""
from __future__ import annotations

import json
import re

from core.config_secrets import mask_text

MASK = "•••"
# A key carrying one of these holds a credential wherever it sits. "key"
# also covers api_key, private_key and key_hash; "credential" the encrypted
# credential blobs.
_SECRET_WORDS = ("password", "passphrase", "secret", "token", "key", "psk", "ppk",
                 "credential", "additional_headers")
# Narrower, for looking a value up in other text: a custom field's ``key`` is
# masked in the arguments, but its text is no secret to take out of a title.
_CREDENTIAL = re.compile(
    r"password|passwd|passphrase|secret|token|psk|ppk|credential|additional_headers"
    r"|(private|auth|api|shared|access|encryption)_?key", re.IGNORECASE)
#: Shorter values are too common to replace in a sentence.
_MIN_SCRUB = 4


def _secret_names(arguments) -> frozenset[str]:
    from . import dispatch

    return dispatch.secret_field_names(
        dispatch.model_of(str((arguments or {}).get("type") or "")))


def digest(arguments: dict, *, max_items: int | None = 20) -> dict:
    """Arguments as given, minus anything that smells like a credential.

    Masked at every level, not only the top one: a write's values sit
    inside ``payload``, and a refused write is logged as well (#326). A
    key is judged by its name and by what the secret classifier says about
    the target type, so a notification channel's ``config`` is masked
    while a site's is kept. Lists are cut at ``max_items``; None keeps them.
    """
    arguments = arguments or {}
    return _mask(json.loads(json.dumps(arguments, default=str)),
                 _secret_names(arguments), max_items)


def _of_a_configuration(value: dict) -> bool:
    """A compliance rule on configurations: any text in it may be a line of one."""
    return value.get("check_type") == "config" or any(
        str(k).startswith("config_h") or str(k).startswith("config_b") for k in value)


def _mask(value, names: frozenset[str], max_items, lines: bool = False):
    if isinstance(value, dict):
        lines = lines or _of_a_configuration(value)
        return {
            key: (MASK if val not in (None, "") else val) if _is_secret(key, names)
            else _mask(val, names, max_items, lines)
            for key, val in value.items()
        }
    if isinstance(value, list):
        return [_mask(v, names, max_items, lines) for v in value[:max_items]]
    if isinstance(value, str):
        # Tools also take an object sent as JSON text, so a payload can
        # arrive as a string; mask what it holds rather than storing it raw.
        parsed = _as_json(value)
        if parsed is not None:
            masked = _mask(parsed, names, max_items, lines)
            return masked if masked != parsed else value
        if value.lstrip()[:1] in ("{", "[") and (
                _CREDENTIAL.search(value) or "config_" in value):
            return MASK  # an object sent as broken JSON: no telling what is what
        if lines:
            return mask_text(value)
    return value


def _as_json(text: str):
    if text.lstrip()[:1] not in ("{", "["):
        return None
    try:
        parsed = json.loads(text)
    except ValueError:
        return None
    return parsed if isinstance(parsed, (dict, list)) else None


def _is_secret(key, names: frozenset[str]) -> bool:
    name = str(key).lower()
    return name in names or any(word in name for word in _SECRET_WORDS)


def scrub(value, arguments: dict):
    """``value`` (a text, or a card holding texts) without the secrets of
    ``arguments``: a refusal may quote what it refuses."""
    names = _secret_names(arguments)
    found: set[str] = set()
    _values(json.loads(json.dumps(arguments or {}, default=str)), names, False, found)
    return _replace(value, sorted(found, key=len, reverse=True)) if found else value


def _values(value, names, secret: bool, found: set[str]) -> None:
    if isinstance(value, dict):
        for key, val in value.items():
            hit = secret or str(key).lower() in names or bool(_CREDENTIAL.search(str(key)))
            _values(val, names, hit, found)
    elif isinstance(value, list):
        for val in value:
            _values(val, names, secret, found)
    elif isinstance(value, str):
        parsed = _as_json(value)
        if parsed is not None:
            _values(parsed, names, secret, found)
        if secret and len(value) >= _MIN_SCRUB:
            found.add(value)
    elif secret and value is not None and len(str(value)) >= _MIN_SCRUB \
            and not isinstance(value, bool):
        found.add(str(value))


def _replace(value, secrets: list[str]):
    if isinstance(value, dict):
        return {k: _replace(v, secrets) for k, v in value.items()}
    if isinstance(value, list):
        return [_replace(v, secrets) for v in value]
    if isinstance(value, str):
        for secret in secrets:
            value = value.replace(secret, MASK)
    return value


def hidden_values(payload, slug: str = "") -> list[str]:
    """The secret keys of a write whose value is the mask itself. A model that
    read "•••" somewhere may send it back; that is no key anybody chose."""
    names = _secret_names({"type": slug})
    out: list[str] = []

    def walk(value):
        if isinstance(value, dict):
            for key, val in value.items():
                if isinstance(val, str) and val.strip() and not val.strip().strip("•"):
                    if _is_secret(key, names):
                        out.append(str(key))
                else:
                    walk(val)
        elif isinstance(value, list):
            for val in value:
                walk(val)

    walk(payload)
    return out
