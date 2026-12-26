"""Danbyte's own advisories as vulnerability records, for hosts that run it.

They come with the update check (``core.advisories``), so nothing more is
asked for, and are filed as OSV records of the package
``pkg:github/danbyte-net/danbyte``. Only stored when somebody mapped it.
"""
from __future__ import annotations

import logging

from .sources import RecordError, normalise_osv

log = logging.getLogger(__name__)

NAME = "danbyte-net/danbyte"
PURL = f"pkg:github/{NAME}"
KEY = ("purl", "", "github", NAME)


def _affected(r: dict) -> dict:
    out = {"package": {"ecosystem": "GitHub", "name": NAME, "purl": PURL}}
    events, versions = [], []
    lower = "0"
    for op, v in r["bounds"]:
        if op == "=":
            versions.append(v)
        elif op in (">", ">="):
            lower = v
        else:
            events.append({"fixed" if op == "<" else "last_affected": v})
    if versions:
        out["versions"] = versions
    else:
        out["ranges"] = [{"type": "SEMVER", "events": [{"introduced": lower}, *events]}]
    return out


def record(a: dict) -> dict:
    """One advisory of ``core.advisories`` as a record for the store."""
    rec = normalise_osv({
        "id": a["id"], "aliases": [a["cve"]] if a["cve"] else [], "summary": a["title"],
        "published": a["published_at"], "modified": a["updated_at"],
        "severity": [{"type": "CVSS_V3", "score": a["vector"]}] if a["vector"] else [],
        "affected": [_affected(r) for r in a["ranges"]],
        "references": [{"type": "ADVISORY", "url": a["url"]}] if a["url"] else [],
        "database_specific": {"cwe_ids": a["cwes"]},
    })
    if a["severity"] and not (rec["cvss"] or {}).get("severity"):
        # The older ones say how serious they are without a vector.
        rec["cvss"] = {**(rec["cvss"] or {}), "severity": a["severity"]}
    return rec


def store(advisories) -> dict | None:
    """File them when the feature is on and Danbyte is a mapped product."""
    from . import products
    from .models import VulnerabilitySettings
    from .store import store_records

    if not advisories or not VulnerabilitySettings.load().enabled:
        return None
    tracked = products.tracked()
    if not tracked.wants([KEY]):
        return None
    records = []
    for a in advisories:
        try:
            records.append(record(a))
        except RecordError as exc:
            log.warning("own advisory left out: %s", exc)
    return store_records(records, source="osv", tracked=tracked)


def store_cached() -> None:
    """RQ entry point: right after Danbyte is mapped, from the last check."""
    from core.models import DeploymentSettings
    from core.update_check import cached

    dep = DeploymentSettings.load()
    if not dep.disable_update_check:
        store((cached(dep) or {}).get("advisories"))
