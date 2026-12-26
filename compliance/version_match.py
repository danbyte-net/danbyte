"""Does an installed version fit what a rule asks of it: "11 or older"?

A rule names as much of a version as it means, and only that much is compared:
"11 or older" fits 11.4 and 11.0.2, "older than 11.2" does not fit 11.2.5. Parts are
numbers, so 9 is older than 11. A version that has more than numbers in it
("3.0.2-0ubuntu1.15") is ordered by the scheme of its kind
(:mod:`vulnerabilities.versions`). What can't be compared - "2019 SP1", "R2", nothing -
is None: not checked, never a guess.
"""
from __future__ import annotations

import re

from vulnerabilities.versions import compare, parse

#: What a version is asked, and how it reads after the version.
CMPS = {
    "is": "is", "is_not": "is not", "lt": "older than", "lte": "or older",
    "gt": "newer than", "gte": "or newer", "between": "between", "unknown": "unknown",
}
MAX_VERSION = 64

_NUMBERS = re.compile(r"^v?(\d{1,9}(?:\.\d{1,9}){0,7})(\S*)$", re.IGNORECASE)
_EPOCH = re.compile(r"^\d{1,9}:")
#: A letter right behind the number or a tag behind a separator: 1.1.1w, 8.7p1-38,
#: 17.0.2+8. Anything else is no version we know the order of.
_REST = re.compile(r"^(?:[a-z]{1,3}\d{0,4})?(?:[-+~_.^][0-9a-z.+~_^:-]*)?$", re.IGNORECASE)

#: The package kinds of discovery, and the scheme their versions follow.
SCHEMES = {"deb": "dpkg", "rpm": "rpm", "apk": "apk"}


def numbers(version: str) -> tuple[int, ...] | None:
    """The numbers a version starts with, without the epoch of a Linux package."""
    m = _NUMBERS.match(_EPOCH.sub("", (version or "").strip()))
    if not m or not _REST.match(m[2]):
        return None
    return tuple(int(n) for n in m[1].split("."))


def check(cond) -> tuple[dict | None, str | None]:
    """``(clean, error)`` for a version condition as written."""
    if not isinstance(cond, dict) or not isinstance(cond.get("cmp"), str) \
            or cond["cmp"] not in CMPS:
        return None, "Pick how to compare the version."
    out = {"cmp": cond["cmp"]}
    if out["cmp"] == "unknown":
        return out, None
    for key in ("value", "to") if out["cmp"] == "between" else ("value",):
        text = cond.get(key)
        text = str(text).strip() if isinstance(text, (str, int, float)) \
            and not isinstance(text, bool) else ""
        if not text or len(text) > MAX_VERSION:
            return None, "Enter a version."
        if numbers(text) is None:
            return None, f"{text} is not a version that can be compared. Start with a number."
        out[key] = text
    if out["cmp"] == "between":
        a, b = numbers(out["value"]), numbers(out["to"])
        if a[:len(b)] > b[:len(a)]:
            return None, "The first version is newer than the second."
    return out, None


def order(version: str, asked: str, kind: str = "") -> int | None:
    """-1 older, 0 the same as far as ``asked`` goes, 1 newer; None: can't tell."""
    want = numbers(asked)
    plain = want is not None and _NUMBERS.match(asked.strip())[2] == ""
    if plain:
        have = numbers(version)
        if have is None:
            return None
        have = (have + (0,) * len(want))[:len(want)]
        return (have > want) - (have < want)
    scheme = SCHEMES.get(kind, "semver")
    a, b = parse(version, scheme), parse(asked, scheme)
    return compare(a, b) if a and b else None


def fits(version: str, cond: dict, kind: str = "") -> bool | None:
    """Whether ``version`` fits ``cond``; None when that can't be told."""
    cmp = cond["cmp"]
    text = (version or "").strip()
    if cmp == "unknown":
        return not text or numbers(text) is None
    if text and text == cond["value"] and cmp in ("is", "is_not", "lte", "gte"):
        return cmp != "is_not"
    at = order(text, cond["value"], kind) if text else None
    if at is None:
        return None
    if cmp == "between":
        end = order(text, cond["to"], kind)
        return None if end is None else at >= 0 and end <= 0
    return {"is": at == 0, "is_not": at != 0, "lt": at < 0, "lte": at <= 0,
            "gt": at > 0, "gte": at >= 0}[cmp]


def words(cond: dict | None) -> str:
    """``11 or older``, ``between 12 and 14``."""
    if not cond:
        return ""
    cmp = cond["cmp"]
    if cmp == "unknown":
        return "with an unknown version"
    if cmp == "between":
        return f"between {cond['value']} and {cond['to']}"
    if cmp in ("lte", "gte"):
        return f"{cond['value']} {CMPS[cmp]}"
    return cond["value"] if cmp == "is" else f"{CMPS[cmp]} {cond['value']}"
