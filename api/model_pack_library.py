"""Browsing the public device library from the app: DCIM → Device library
→ Browse library (docs/dcim/model-packs.md#browse-the-library).

The library publishes ``packs.json`` (``MODEL_PACK_CATALOG_URL``: every pack
and bundle with its zip) and, next to it, ``catalog.json`` (one entry per
type, naming the packs it ships in). Both are fetched by the server through
the pack URL guards (api.model_pack_install._get) - never by the browser -
slimmed to what the page shows, and kept in the cache for an hour. So is
``community.json``, the types without a 3D version (api.community_library);
a library that has none is the packs alone.

A server that can't reach the library may be handed the same files by the
person's browser, or a zip of types: api.community_library's offers.

An install starts from a pack id: its zip URL and SHA-256 come from the
cached ``packs.json``, never from the client, and it then runs the same
download, check and install as a pack URL (api.model_pack_install.start_url).

An airgapped install (api.devicetype_import.airgap_refusal) or a blank
catalog URL makes no network call: the page says so and offers the upload.
"""
from __future__ import annotations

import hashlib
import json
import logging
import re
import zlib
from urllib.parse import urljoin

from django.core.cache import cache
from django.utils import timezone

from core.errors import NETWORK_ERRORS, public_error

from . import model_pack_install as mpi

logger = logging.getLogger(__name__)

CACHE_SECONDS = 3600
#: The largest catalog.json read (about 1.4 MB today).
MAX_INDEX_BYTES = 32 * 1024 * 1024
#: The fields each type keeps - what the Devices table shows and filters on.
DEVICE_FIELDS = ("vendor", "model", "part_number", "family", "category")
#: What the one list of types (api.community_library) shows besides.
TYPE_FIELDS = ("u_height", "ports", "bays", "has_3d")
#: How long a failed read of community.json is remembered.
RETRY_SECONDS = 300
NO_LIBRARY = "No device library is configured (MODEL_PACK_CATALOG_URL)."
AIRGAPPED = ("The device library needs internet access, and downloads are off on this "
             "airgapped install. Packs can still be uploaded as a .zip.")


class LibraryUnavailable(Exception):
    """The library couldn't be read; the message is for the user."""


def offline_detail() -> str | None:
    """Why the library isn't browsed at all, or None. No network call."""
    from .devicetype_import import airgap_refusal

    if airgap_refusal():
        return AIRGAPPED
    if not mpi.catalog_url():
        return NO_LIBRARY
    return None


def _cache_key(url: str) -> str:
    # "3": the packs carry min_danbyte.
    return "model-pack-library:3:" + hashlib.sha256(url.encode()).hexdigest()[:32]


def _read_json(url: str, limit: int) -> dict:
    resp = mpi._get(url, "application/json")
    try:
        body = bytearray()
        for chunk in resp.iter_content(256 * 1024):
            body += chunk
            if len(body) > limit:
                raise LibraryUnavailable("The device library's index is too large.")
    finally:
        resp.close()
    try:
        doc = json.loads(bytes(body).decode("utf-8"))
    except ValueError:
        doc = None
    if not isinstance(doc, dict) or doc.get("format") != mpi.CATALOG_FORMAT:
        raise LibraryUnavailable("The device library isn't readable.")
    return doc


def _str(v, n: int) -> str:
    return str(v)[:n] if isinstance(v, (str, int, float)) else ""


def _packs(doc: dict, base: str, *, offline: bool = False) -> list[dict]:
    """The packs of a packs.json. ``offline``: one a browser read, whose zips
    the browser fetches too, so the server's airgap switch doesn't matter."""
    from .model_pack_check import PACK_ID_RE

    refused = mpi.source_refusal if offline else mpi.url_refusal
    out, seen = [], set()
    for row in mpi.catalog_rows(doc):
        kind = row.get("kind") or "pack"
        pid, file = str(row.get("id") or ""), row.get("file")
        if kind not in ("pack", "bundle") or not PACK_ID_RE.match(pid) or pid in seen:
            continue
        if not isinstance(file, str) or not file:
            continue
        url = urljoin(base, file)
        if refused(url):
            continue
        seen.add(pid)
        counts = row.get("counts") if isinstance(row.get("counts"), dict) else {}
        counts = {str(k)[:40]: v for k, v in counts.items() if isinstance(v, int)}
        sha = str(row.get("sha256") or "").lower()
        out.append({
            "id": pid, "kind": kind,
            "name": _str(row.get("name"), 200) or pid,
            "description": _str(row.get("description"), 2000),
            "version": _str(row.get("version"), 50),
            "license": _str(row.get("license"), 100),
            "author": _str(row.get("author"), 200),
            "requires": [str(x)[:100] for x in row.get("requires") or [] if isinstance(x, str)],
            "includes": [str(x)[:100] for x in row.get("includes") or [] if isinstance(x, str)],
            "counts": counts,
            "types": sum(counts.values()),
            "size": row.get("size") if isinstance(row.get("size"), int) else None,
            "min_danbyte": _str(row.get("min_danbyte"), 40),
            # Server side only (stripped from the response): what an install
            # downloads and what it must hash to.
            "url": url,
            "sha256": sha if re.fullmatch(r"[0-9a-f]{64}", sha) else "",
        })
    return out


def _devices(doc: dict, known: set[str]) -> list[dict]:
    out = []
    for e in doc.get("entries") or []:
        if not isinstance(e, dict):
            continue
        packs = [str(p.get("id")) for p in e.get("packs") or []
                 if isinstance(p, dict) and str(p.get("id") or "") in known]
        if not packs:
            continue
        row = {"id": _str(e.get("id"), 300), "kind": _str(e.get("kind"), 40)}
        for f in DEVICE_FIELDS:
            row[f] = _str(e.get(f), 200)
        ports, bays = e.get("ports"), e.get("module_bays")
        row.update(
            packs=packs, u_height=e.get("u_height"), has_3d=e.get("has_3d") is True,
            ports=ports.get("interfaces") if isinstance(ports, dict) else 0,
            bays=len(bays) if isinstance(bays, list) else 0)
        out.append(row)
    return out


def slim_devices(devices: list[dict]) -> list[dict]:
    """The packs' types as ``library/`` answers them."""
    return [{k: v for k, v in d.items() if k not in TYPE_FIELDS} for d in devices]


def load(*, refresh: bool = False) -> dict:
    """The library, from the cache unless ``refresh`` or not cached:
    ``{"generated", "fetched_at", "packs", "devices"}``. Raises
    :class:`LibraryUnavailable` with a message for the user."""
    url = mpi.catalog_url()
    key = _cache_key(url)
    if not refresh:
        hit = cache.get(key)
        if isinstance(hit, dict):
            return hit
    try:
        doc = _read_json(url, mpi.MAX_CATALOG_BYTES)
        packs = _packs(doc, url)
        index = _read_json(urljoin(url, "catalog.json"), MAX_INDEX_BYTES)
    except LibraryUnavailable:
        raise
    except mpi._Failed as exc:
        raise LibraryUnavailable(f"The device library can't be read: {exc}") from exc
    except NETWORK_ERRORS as exc:
        raise LibraryUnavailable(public_error(
            exc, "The device library can't be reached.", expected=NETWORK_ERRORS,
            log=False)) from exc
    data = {"generated": _str(doc.get("generated"), 40),
            "fetched_at": timezone.now().isoformat(),
            "packs": packs,
            "devices": _devices(index, {p["id"] for p in packs})}
    cache.set(key, data, CACHE_SECONDS)
    if refresh:
        cache.delete(key + ":community")
    return data


def load_community() -> tuple[list[list], str]:
    """The rows of the library's ``community.json`` and a digest of them,
    cached like the rest. An older library or a mirror without the file has
    none, which is no error; neither is one that can't be read just now (it
    is tried again in a few minutes): the packs are listed either way."""
    from . import community_library as cl

    url = mpi.catalog_url()
    key = _cache_key(url) + ":community"
    hit = cache.get(key)
    if isinstance(hit, bytes):
        try:
            return json.loads(zlib.decompress(hit)), hashlib.sha256(hit).hexdigest()[:16]
        except (ValueError, zlib.error):
            pass
    ttl = CACHE_SECONDS
    try:
        rows = cl.parse_index(_read_json(urljoin(url, cl.INDEX), cl.MAX_INDEX_BYTES))
    except mpi._Failed as exc:
        rows = []
        if "answered 404" not in str(exc):
            ttl = RETRY_SECONDS
            logger.warning("community.json can't be read: %s", exc)
    except (LibraryUnavailable, ValueError, *NETWORK_ERRORS) as exc:
        rows, ttl = [], RETRY_SECONDS
        logger.warning("community.json can't be read: %s", exc)
    raw = zlib.compress(json.dumps(rows, ensure_ascii=False).encode("utf-8"), 6)
    cache.set(key, raw, ttl)
    return rows, hashlib.sha256(raw).hexdigest()[:16]


def _version_key(v: str):
    parts = re.split(r"[.\-+]", v or "")
    return tuple(int(p) for p in parts) if parts and all(p.isdecimal() for p in parts) else None


def _status(installed: str | None, latest: str) -> str:
    if installed is None:
        return "not_installed"
    if installed == latest or not latest:
        return "installed"
    a, b = _version_key(installed), _version_key(latest)
    if a is not None and b is not None:
        return "update_available" if b > a else "installed"
    return "update_available"


def annotate(tenant, packs: list[dict], *, urls: bool = False) -> list[dict]:
    """Each pack as the response shows it: the server-only fields dropped,
    with this tenant's installed version and where it stands. ``urls`` keeps
    the zip's URL and SHA-256, for a browser that fetches it itself."""
    from .model_pack_check import read_min_danbyte
    from .models import ModelPack

    installed: dict[tuple[str, str], str] = {}
    rows = (ModelPack.objects.filter(tenant=tenant, status="installed",
                                     slug__in=[p["id"] for p in packs])
            .order_by("-installed_at").values_list("kind", "slug", "version"))
    for kind, slug, version in rows:
        installed.setdefault((kind, slug), version)
    out = []
    for p in packs:
        row = {k: v for k, v in p.items() if urls or k not in ("url", "sha256")}
        have = installed.get((p["kind"], p["id"]))
        row["installed_version"] = have
        row["status"] = _status(have, p["version"])
        # Worked out here, not when cached: an upgrade changes the answer.
        row["min_danbyte"], row["refused"] = read_min_danbyte(p)
        out.append(row)
    return out


def find(pack_id: str) -> dict | None:
    """The library's pack or bundle ``pack_id``, with its zip URL."""
    for p in load()["packs"]:
        if p["id"] == pack_id:
            return p
    return None
