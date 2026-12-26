"""Danbyte's own published security advisories, and which of them a version has.

The release repo's list on GitHub is public and read whole, next to the release
list (``core.update_check``): the running version is compared here and never
sent. ``vulnerabilities.own_advisories`` files the same list for hosts that run
Danbyte.
"""
from __future__ import annotations

import re

from .version import _norm, compare_versions

SEVERITIES = ("critical", "high", "medium", "low")
#: One page of GitHub's API. More are not read, newest first.
MOST = 100
_BOUND = re.compile(r"^(>=|<=|>|<|=)?\s*v?(\d+(?:\.\d+)*[0-9A-Za-z.+-]*)$")


def _text(value, cap: int) -> str:
    return " ".join(value.split())[:cap] if isinstance(value, str) else ""


def parse_range(text) -> list[tuple[str, str]] | None:
    """``">= 0.10.0, < 0.18.1"`` as ``[(">=", "0.10.0"), ("<", "0.18.1")]``;
    None when a part is not understood."""
    if not isinstance(text, str) or not text.strip():
        return None
    out = []
    for part in text.split(","):
        m = _BOUND.match(part.strip())
        if not m:
            return None
        out.append((m[1] or "=", m[2]))
    return out


def _first_version(text) -> str:
    m = re.search(r"\d+(?:\.\d+)+[0-9A-Za-z.+-]*", text) if isinstance(text, str) else None
    return m[0] if m else ""


def normalise(raw) -> dict | None:
    """One advisory of GitHub's API, or None when it is not a published one.
    A token may also be shown drafts: those are never taken."""
    if not isinstance(raw, dict) or raw.get("state") != "published" or raw.get("withdrawn_at"):
        return None
    ghsa = raw.get("ghsa_id")
    if not isinstance(ghsa, str) or not re.fullmatch(r"GHSA(-[0-9a-z]{4}){3}", ghsa):
        return None
    ranges = []
    for v in raw.get("vulnerabilities") or []:
        bounds = parse_range(v.get("vulnerable_version_range")) if isinstance(v, dict) else None
        if bounds:
            ranges.append({"bounds": bounds, "fixed": _first_version(v.get("patched_versions"))})
    url = raw.get("html_url")
    severity = raw.get("severity")
    cvss = raw.get("cvss") if isinstance(raw.get("cvss"), dict) else {}
    return {
        "id": ghsa,
        "cve": raw["cve_id"] if isinstance(raw.get("cve_id"), str) else "",
        "title": _text(raw.get("summary"), 300) or ghsa,
        "severity": severity if severity in SEVERITIES else "",
        "vector": _text(cvss.get("vector_string"), 200),
        "cwes": [c for c in raw.get("cwe_ids") or [] if isinstance(c, str)][:20],
        "published_at": raw.get("published_at"),
        "updated_at": raw.get("updated_at") or raw.get("published_at"),
        "url": url if isinstance(url, str) and url.startswith("https://github.com/") else "",
        "ranges": ranges,
    }


def fetch(git_url: str, token: str = "", *, timeout: float = 15) -> list[dict]:
    """The published advisories of the release repo, newest first."""
    import httpx

    from .github import API, _owner_repo

    owner, repo = _owner_repo(git_url)
    if not owner:
        return []
    headers = {"Accept": "application/vnd.github+json"}
    if token:
        headers["Authorization"] = f"Bearer {token}"
    with httpx.Client(timeout=timeout, follow_redirects=True) as client:
        r = client.get(f"{API}/repos/{owner}/{repo}/security-advisories",
                       params={"state": "published", "per_page": MOST}, headers=headers)
        if r.status_code == 404:
            return []
        r.raise_for_status()
        rows = r.json()
    return [a for a in map(normalise, rows if isinstance(rows, list) else []) if a]


def _holds(version: str, op: str, bound: str) -> bool:
    order = compare_versions(version, bound)
    return {"=": order == 0, "<": order < 0, "<=": order <= 0,
            ">": order > 0, ">=": order >= 0}[op]


def affecting(version: str, advisories) -> list[dict]:
    """The advisories ``version`` has, worst first, each with the release that
    fixes it (``fixed_in``, "" when none is named)."""
    if not _norm(version):
        return []
    out = []
    for a in advisories or []:
        hit = next((r for r in a["ranges"]
                    if all(_holds(version, op, b) for op, b in r["bounds"])), None)
        if hit:
            out.append({k: a[k] for k in ("id", "cve", "title", "severity", "url", "published_at")}
                       | {"fixed_in": hit["fixed"]})
    rank = {s: i for i, s in enumerate(SEVERITIES)}
    return sorted(out, key=lambda a: rank.get(a["severity"], len(rank)))
