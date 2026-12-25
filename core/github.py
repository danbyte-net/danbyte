"""Minimal GitHub release helpers - shared by the Outpost package store and the
Danbyte self-update. Neutral home (``core``) so both apps import in the right
direction.
"""
from __future__ import annotations

import re


def _owner_repo(git_url: str):
    m = re.search(r"github\.com[/:]([^/]+)/([^/.]+)", git_url or "")
    return (m.group(1), m.group(2)) if m else (None, None)


#: Where the release API is. A constant, not a setting: the token goes here.
API = "https://api.github.com"


def release_assets(git_url: str, tag: str, token: str = "", *, client=None) -> dict[str, dict]:
    """``{name: {"url", "size"}}`` of the files of one release, or ``{}`` if
    the tag or the repo isn't found. With a token ``url`` is the file's
    address in the API, the only one that takes a token: ask it for
    ``application/octet-stream``."""
    from urllib.parse import quote

    import httpx

    owner, repo = _owner_repo(git_url)
    if not owner:
        return {}
    headers = {"Accept": "application/vnd.github+json"}
    if token:
        headers["Authorization"] = f"Bearer {token}"
    own = client or httpx.Client(timeout=20, follow_redirects=True)
    try:
        r = own.get(f"{API}/repos/{owner}/{repo}/releases/tags/{quote(tag, safe='')}",
                    headers=headers)
        if r.status_code == 404:
            return {}
        r.raise_for_status()
        return {
            a["name"]: {"url": a["url"] if token else a["browser_download_url"],
                        "size": int(a.get("size") or 0)}
            for a in r.json().get("assets", [])
        }
    finally:
        if client is None:
            own.close()


def list_releases(
    git_url: str, token: str = "", per_page: int = 30, timeout: float = 5
) -> list[dict]:
    """A repo's releases, newest first →
    ``[{tag, name, body, published_at, prerelease, has_binary}]``. ``body`` is the
    release notes (changelog). ``[]`` for a non-GitHub URL.

    ``timeout`` defaults to 5 s, the most a request may wait on it (#478); the
    background refresh in ``core.update_check`` passes a longer one."""
    import httpx

    owner, repo = _owner_repo(git_url)
    if not owner:
        return []
    headers = {"Accept": "application/vnd.github+json"}
    if token:
        headers["Authorization"] = f"Bearer {token}"
    with httpx.Client(timeout=timeout, follow_redirects=True) as client:
        r = client.get(
            f"{API}/repos/{owner}/{repo}/releases?per_page={per_page}",
            headers=headers,
        )
        r.raise_for_status()
        out = []
        for rel in r.json():
            assets = rel.get("assets", [])
            out.append({
                "tag": rel["tag_name"],
                "name": rel.get("name") or rel["tag_name"],
                "body": rel.get("body") or "",
                "published_at": rel.get("published_at"),
                "prerelease": bool(rel.get("prerelease")),
                "has_binary": any(
                    not a["name"].endswith((".tar.gz", ".zip", ".whl"))
                    for a in assets
                ),
            })
        return out
