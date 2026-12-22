"""Community device types in Settings → Device library → Browse library
(docs/dcim/model-packs.md#community-types).

The library publishes ``community.json`` next to its pack catalog: one row
per device and module type that has a definition but no Danbyte 3D version,
and the YAML files themselves under ``community/``. This module reads that
index, puts its rows behind the types the packs ship, answers the page's
search, filters, sort and paging, and adds the picked types through the
device-library import (api.devicetype_import).

Three sources, one list:

* **server** - this server reads the library, through the pack URL guards,
  cached for an hour (api.model_pack_library);
* **browser** - the server can't, but the person's browser can: it hands over
  the same files it read, and the YAML of each type picked;
* **file** - neither can: a zip of YAML files carried over and uploaded.

What a browser or a file brings is an **offer**: untrusted, seen only by the
user who brought it (in the tenant they brought it to), kept under
``MEDIA_ROOT/model-packs/offers`` (private: api.media_views serves no such
path) and dropped after a week. Whatever the source, a type is created by the
same code, from size-limited YAML, with the rights an import takes.
"""
from __future__ import annotations

import hashlib
import json
import re
import threading
import time
import zipfile
from collections import OrderedDict
from dataclasses import dataclass, field
from pathlib import Path
from urllib.parse import quote, urljoin

import yaml
from django.conf import settings

from . import model_pack_install as mpi

INDEX = "community.json"
FOLDER = "community/"
FIELDS = ("kind", "file", "model", "part_number", "slug", "u_height", "ports", "bays", "hash")
#: Bounds on what an index or a zip may hold (20,000 types today).
MAX_TYPES = 60_000
MAX_INDEX_BYTES = 24 * 1024 * 1024
MAX_YAML_BYTES = 512 * 1024
MAX_ZIP_ENTRIES = 80_000
MAX_ZIP_UNPACKED = 300 * 1024 * 1024
#: Types one request adds; the page sends more in turns.
MAX_ADD = 20
OFFER_DAYS = 7
SOURCES = ("server", "browser", "file")
#: The import record on a type added from here (``pack_state["pack"]``). The
#: colon keeps it apart from every pack id.
PACK_ID = "community:device-types"
PACK_NAME = "Community device types"
KIND_FOR_IMPORT = {"device": "device-type", "module": "module-type"}

_FILE_RE = re.compile(r"^(device|module)-types/([^/\\\x00-\x1f]+)/[^/\\\x00-\x1f]+\.ya?ml$")
_HASH_RE = re.compile(r"^[0-9a-f]{8,64}$")
_Loader = getattr(yaml, "CSafeLoader", yaml.SafeLoader)


class OfferRefused(ValueError):
    """What was handed over can't be used; the message is for the user.
    ``pack``: it is a 3D model pack, which has its own upload."""

    def __init__(self, message: str, *, pack: bool = False):
        super().__init__(message)
        self.pack = pack


# ── the index ───────────────────────────────────────────────────────────────

def _s(v, n: int = 200) -> str:
    return " ".join(str(v).split())[:n] if isinstance(v, (str, int, float)) else ""


def _n(v) -> int:
    return v if isinstance(v, int) and not isinstance(v, bool) and 0 <= v < 100_000 else 0


def _height(v):
    ok = isinstance(v, (int, float)) and not isinstance(v, bool) and 0 <= v < 1000
    return v if ok else None


def parse_index(doc) -> list[list]:
    """The index's rows as ``[maker, *FIELDS]``, only the well-formed ones.
    Raises ``ValueError`` when it isn't a community index at all. A column
    this version doesn't know is ignored."""
    if not isinstance(doc, dict) or doc.get("format") != mpi.CATALOG_FORMAT:
        raise ValueError("not a community index")
    names, makers = doc.get("fields"), doc.get("makers")
    if not isinstance(names, list) or not isinstance(makers, dict) or not all(
            f in names for f in ("kind", "file", "model")):
        raise ValueError("not a community index")
    at = [names.index(f) if f in names else None for f in FIELDS]
    out, seen = [], set()
    for maker, rows in makers.items():
        maker = _s(maker)
        if not maker or not isinstance(rows, list):
            continue
        for raw in rows:
            if not isinstance(raw, list):
                continue
            kind, file, model, part, slug, height, ports, bays, digest = (
                raw[i] if i is not None and i < len(raw) else None for i in at)
            model = _s(model)
            m = _FILE_RE.match(file) if isinstance(file, str) and len(file) < 400 else None
            if not m or m[1] != kind or m[2] in (".", "..") or not model or file in seen:
                continue
            seen.add(file)
            if len(out) >= MAX_TYPES:
                raise ValueError("too many types")
            digest = digest if isinstance(digest, str) and _HASH_RE.match(digest) else ""
            out.append([maker, kind, file, model, _s(part), _s(slug), _height(height),
                        _n(ports), _n(bays), digest])
    return out


# ── the list ────────────────────────────────────────────────────────────────

_DIGITS = re.compile(r"(\d+)")


def _natural(text: str) -> tuple:
    return tuple((1, int(p), "") if p.isdigit() and p.isascii() else (0, 0, p)
                 for p in _DIGITS.split(text.casefold()) if p)


def _squash(text: str) -> str:
    return re.sub(r"[\W_]+", "", text.casefold())


@dataclass(slots=True)
class Type:
    """One row of the list: a pack's type or a community one."""

    id: str
    kind: str
    vendor: str
    model: str
    part_number: str = ""
    family: str = ""
    category: str = ""
    u_height: float | None = None
    ports: int = 0
    bays: int = 0
    has_3d: bool = False
    packs: list = field(default_factory=list)
    file: str = ""           # community types only
    hash: str = ""
    #: What the search reads, squashed: "c9606r|catalyst9606r|cisco|…".
    hay: str = ""
    part_key: str = ""
    model_key: str = ""

    @property
    def community(self) -> bool:
        return bool(self.file)


#: Facet id -> (its value on a row, the value's words).
THREE_D = {"yes": "Yes", "no": "No"}
KINDS = {"device": "Device", "module": "Module", "pluggable": "Pluggable",
         "rack-kit": "Rack kit", "rack-type": "Rack"}
NONE = "__none__"
FACETS = {
    "has_3d": lambda t: "yes" if t.has_3d else "no",
    "vendor": lambda t: t.vendor or NONE,
    "kind": lambda t: t.kind,
    "category": lambda t: t.category or NONE,
}
SORTS = {
    "vendor": lambda t: _natural(t.vendor),
    "model": lambda t: _natural(t.model),
    "part_number": lambda t: _natural(t.part_number),
    "category": lambda t: t.category,
    "family": lambda t: _natural(t.family),
    "u_height": lambda t: t.u_height,
    "ports": lambda t: t.ports,
    "bays": lambda t: t.bays,
}
#: A sort puts rows without the value last, either way.
_BLANK = {"part_number": "", "category": "", "family": "", "u_height": None}


class Library:
    """The whole list in memory, in its default order: types with a 3D model
    first, then by vendor and model."""

    def __init__(self, devices: list[dict], community: list[list]):
        rows = []
        for d in devices:
            rows.append(Type(
                id=d["id"], kind=d["kind"], vendor=d["vendor"], model=d["model"],
                part_number=d["part_number"], family=d["family"], category=d["category"],
                u_height=_height(d.get("u_height")), ports=_n(d.get("ports")),
                bays=_n(d.get("bays")), has_3d=bool(d.get("has_3d")), packs=d["packs"]))
        # The packs may be newer than the community index beside them.
        have = {(r.kind, r.vendor.casefold(), r.part_number.casefold())
                for r in rows if r.part_number}
        for maker, kind, file, model, part, slug, height, ports, bays, digest in community:
            if part and (kind, maker.casefold(), part.casefold()) in have:
                continue
            t = Type(id=FOLDER + file, kind=kind, vendor=maker, model=model, part_number=part,
                     category="module" if kind == "module" else "", u_height=height,
                     ports=ports, bays=bays, file=file, hash=digest)
            t.family = ""
            t.hay = _squash(slug)
            rows.append(t)
        for t in rows:
            t.part_key, t.model_key = _squash(t.part_number), _squash(t.model)
            t.hay = "|".join(x for x in (t.part_key, t.model_key, _squash(t.vendor),
                                         _squash(t.family), t.hay) if x)
        rows.sort(key=lambda t: (t.community, not t.has_3d, _natural(t.vendor),
                                 _natural(t.model)))
        self.rows = rows
        self.by_id = {t.id: t for t in rows}
        self.community = sum(1 for t in rows if t.community)

    # ── search ──

    def _hits(self, words: list[str]) -> list[Type]:
        return [t for t in self.rows if all(w in t.hay for w in words)]

    def search(self, text: str) -> tuple[list[Type], str]:
        """The rows matching ``text`` and, when nothing matched as typed, the
        shorter text that did ("" otherwise).

        Case, dashes, dots and spaces inside a part number don't matter, and
        every word must match. A model as another system gives it may carry an
        ordering suffix (``C9300-48P-A``, ``C9300-48P=``) or words around the
        part number (``Cisco C9606R Chassis``); those are tried without."""
        words = text.split()[:12]
        keys = [k for k in (_squash(w[:100]) for w in words) if k]
        if not keys:
            return self.rows, ""
        hits = self._hits(keys)
        if hits:
            return self._ranked(hits, keys), ""
        parts = [w.strip("=,;()") for w in words if len(_squash(w)) >= 4 and re.search(r"\d", w)]
        for w in parts:
            tries = [w] if len(words) > 1 or w != text.strip() else []
            head = w
            for _ in range(2):  # C9300-48P-10A, WS-C3650-48PS-S
                head = head.rpartition("-")[0]
                if len(_squash(head)) < 5 or not re.search(r"\d", head):
                    break
                tries.append(head)
            for shorter in tries:
                hits = self._hits([_squash(shorter)])
                if hits:
                    return self._ranked(hits, [_squash(shorter)]), shorter
        return [], ""

    @staticmethod
    def _ranked(hits: list[Type], keys: list[str]) -> list[Type]:
        """Types with a 3D model still first; within each group an exact part
        number or model, then one starting with it, then the rest."""
        whole = "".join(keys)
        names = {whole, *(k for k in keys if any(c.isdigit() for c in k))}

        def rank(t: Type) -> int:
            if t.part_key in names or t.model_key in names:
                return 0
            return 1 if t.part_key.startswith(whole) or t.model_key.startswith(whole) else 2

        return sorted(hits, key=lambda t: (t.community, rank(t)))  # stable

    # ── filters, sort ──

    @staticmethod
    def filtered(rows: list[Type], picked: dict[str, set], skip: str = "") -> list[Type]:
        for fid, want in picked.items():
            if want and fid != skip:
                get = FACETS[fid]
                rows = [t for t in rows if get(t) in want]
        return rows

    @staticmethod
    def ordered(rows: list[Type], ordering: str) -> list[Type]:
        key = ordering.lstrip("-")
        if key not in SORTS:
            return rows
        get = SORTS[key]
        blank = _BLANK.get(key, object())
        full = [t for t in rows if getattr(t, key) != blank]
        rest = [t for t in rows if getattr(t, key) == blank]
        return sorted(full, key=get, reverse=ordering.startswith("-")) + rest

    def facets(self, rows: list[Type], picked: dict[str, set]) -> dict[str, list[dict]]:
        out = {}
        for fid, get in FACETS.items():
            counts: dict[str, int] = {}
            for t in self.filtered(rows, picked, skip=fid):
                v = get(t)
                counts[v] = counts.get(v, 0) + 1
            for v in picked.get(fid) or ():
                counts.setdefault(v, 0)
            words = THREE_D if fid == "has_3d" else KINDS if fid == "kind" else {}
            opts = [{"value": v, "count": n,
                     "label": "Not given" if v == NONE else words.get(v, v)}
                    for v, n in counts.items()]
            if fid == "has_3d":
                opts.sort(key=lambda o: o["value"] != "yes")
            else:
                opts.sort(key=lambda o: (o["value"] == NONE, -o["count"], o["label"].casefold()))
            out[fid] = opts
        return out


#: Libraries this process has built, by what they were built from. Building
#: one takes a few hundred ms, so a page turn must not.
_built: OrderedDict[str, Library] = OrderedDict()
_lock = threading.Lock()


def _library(stamp: str, make) -> Library:
    with _lock:
        hit = _built.get(stamp)
        if hit is not None:
            _built.move_to_end(stamp)
            return hit
    lib = Library(*make())
    with _lock:
        _built[stamp] = lib
        while len(_built) > 3:
            _built.popitem(last=False)
    return lib


# ── offers: what a browser or a file brought ────────────────────────────────

def _offer_dir() -> Path:
    return Path(settings.MEDIA_ROOT) / "model-packs" / "offers"


def _offer_path(tenant, user, kind: str) -> Path:
    return _offer_dir() / f"{tenant.pk}-{user.pk}.{'zip' if kind == 'file' else 'json'}"


def _purge() -> None:
    limit = time.time() - OFFER_DAYS * 86400
    for p in _offer_dir().glob("*"):
        try:
            if p.stat().st_mtime < limit:
                p.unlink()
        except OSError:
            pass


def drop_offer(tenant, user) -> None:
    for kind in ("file", "browser"):
        _offer_path(tenant, user, kind).unlink(missing_ok=True)


def _json(raw: bytes):
    try:
        return json.loads(raw.decode("utf-8"))
    except (ValueError, RecursionError) as exc:
        raise OfferRefused("The library's files aren't readable.") from exc


def _write_offer(tenant, user, kind: str, doc: dict) -> None:
    path = _offer_path(tenant, user, kind)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(f".{time.monotonic_ns()}.tmp")
    tmp.write_text(json.dumps(doc), encoding="utf-8")
    tmp.replace(path)


def offer_from_browser(tenant, user, files: dict[str, bytes]) -> None:
    """Keep what the user's browser read from the library: ``packs``,
    ``catalog`` and, when the library has one, ``community``. Read exactly as
    the server reads its own copy."""
    from . import model_pack_library as lib

    packs_doc, index_doc = _json(files["packs"]), _json(files["catalog"])
    for doc in (packs_doc, index_doc):
        if not isinstance(doc, dict) or doc.get("format") != mpi.CATALOG_FORMAT:
            raise OfferRefused("The library's files aren't readable.")
    packs = lib._packs(packs_doc, mpi.catalog_url(), offline=True)
    community = []
    if files.get("community"):
        try:
            community = parse_index(_json(files["community"]))
        except ValueError as exc:
            raise OfferRefused("The library's list of community types isn't readable.") from exc
    _purge()
    drop_offer(tenant, user)
    from django.utils import timezone

    _write_offer(tenant, user, "browser", {
        "generated": lib._str(packs_doc.get("generated"), 40),
        "fetched_at": timezone.now().isoformat(), "packs": packs,
        "devices": lib._devices(index_doc, {p["id"] for p in packs}), "community": community})


def offer_from_file(tenant, user, upload) -> None:
    """Keep an uploaded zip of YAML files, and its index beside it."""
    limit = mpi.max_bytes()
    if upload.size > limit:
        raise OfferRefused(f"The file is larger than {limit // (1024 * 1024)} MB.")
    name = _s(str(getattr(upload, "name", "") or "").replace("\\", "/").rpartition("/")[2], 120)
    if not zipfile.is_zipfile(upload):
        raise OfferRefused("That isn't a zip file.")
    upload.seek(0)
    try:
        with zipfile.ZipFile(upload) as zf:
            rows, members = _read_zip(zf)
    except (zipfile.BadZipFile, NotImplementedError, RuntimeError, OSError, EOFError) as exc:
        raise OfferRefused("The zip file is damaged.") from exc
    if not rows:
        raise OfferRefused("No device or module types in that file.")
    _purge()
    drop_offer(tenant, user)
    path = _offer_path(tenant, user, "file")
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(f".{time.monotonic_ns()}.tmp")
    upload.seek(0)
    with open(tmp, "wb") as fh:
        for chunk in iter(lambda: upload.read(1024 * 1024), b""):
            fh.write(chunk)
    tmp.replace(path)
    from django.utils import timezone

    _write_offer(tenant, user, "browser", {
        "file": name, "fetched_at": timezone.now().isoformat(), "generated": "",
        "packs": [], "devices": [], "community": rows, "members": members})


def _read_zip(zf: zipfile.ZipFile) -> tuple[list[list], dict[str, str]]:
    """The types in a zip and the member each one's YAML is: by the library's
    own index when it has one, else by reading every YAML file. Anything that
    isn't YAML is left alone, so a repository's own zip works too. Nothing is
    extracted to disk."""
    infos = zf.infolist()
    if len(infos) > MAX_ZIP_ENTRIES:
        raise OfferRefused("The zip file holds too many files.")
    yamls, index, total = [], None, 0
    for info in infos:
        name = info.filename
        # At the top, or in the one folder an archiver adds.
        if name.count("/") <= 1 and name.rpartition("/")[2] in ("pack.yaml", "bundle.yaml"):
            raise OfferRefused("That is a 3D model pack. Install it with Install pack… on "
                               "the Device library page.", pack=True)
        if info.is_dir() or info.flag_bits & 0x1:
            continue
        if name.rpartition("/")[2] == INDEX and index is None and info.file_size <= MAX_INDEX_BYTES:
            index = info
        if name.lower().endswith((".yaml", ".yml")) and info.file_size <= MAX_YAML_BYTES:
            yamls.append(info)
            total += info.file_size
    if total > MAX_ZIP_UNPACKED:
        raise OfferRefused("The zip file unpacks to too much.")
    if index is not None:
        try:
            rows = parse_index(_json(zf.read(index)))
        except ValueError:
            rows = []
        base = index.filename[: -len(INDEX)] + FOLDER
        have = {i.filename for i in yamls}
        members = {r[2]: base + r[2] for r in rows if base + r[2] in have}
        rows = [r for r in rows if r[2] in members]
        if rows:
            return rows, members
    rows, members = [], {}
    for info in yamls:
        row = _row_of(zf.read(info))
        if row is None:
            continue
        kind, maker = row[1], re.sub(r"[/\\\x00-\x1f]", "-", row[0])
        leaf = re.sub(r"[/\\\x00-\x1f]", "-", info.filename.rpartition("/")[2])
        file = f"{kind}-types/{maker}/{leaf}"
        if file in members or not _FILE_RE.match(file):
            continue
        if len(rows) >= MAX_TYPES:
            raise OfferRefused("The zip file holds too many types.")
        members[file] = info.filename
        row[2] = file
        rows.append(row)
    return rows, members


def _row_of(raw: bytes) -> list | None:
    """An index row read from a type's YAML; None when it isn't one."""
    from .devicetype_import import detect_kind

    try:
        doc = yaml.load(raw, Loader=_Loader)  # noqa: S506 - a safe loader
    except (yaml.YAMLError, UnicodeDecodeError, ValueError, RecursionError):
        return None
    if not isinstance(doc, dict):
        return None
    maker, model = _s(doc.get("manufacturer")), _s(doc.get("model"))
    kind = {"device-type": "device", "module-type": "module"}.get(detect_kind(doc))
    if not maker or not model or kind is None:
        return None

    def count(*keys):
        return sum(1 for k in keys for r in (doc.get(k) if isinstance(doc.get(k), list) else [])
                   if isinstance(r, dict) and r.get("type") not in ("virtual", "lag", "bridge"))

    return [maker, kind, "", model, _s(doc.get("part_number")), _s(doc.get("slug")),
            _height(doc.get("u_height")) if kind == "device" else None,
            count("interfaces", "front-ports"), count("module-bays", "device-bays"),
            hashlib.sha256(raw).hexdigest()[:16]]


#: The offers this process has read, by path and time.
_offers: OrderedDict[str, dict] = OrderedDict()


def load_offer(tenant, user) -> dict | None:
    """What this user brought, or None: the shape api.model_pack_library.load
    answers, plus ``source``, ``stamp`` and a file's ``file`` and
    ``members``."""
    path = _offer_path(tenant, user, "browser")
    try:
        st = path.stat()
    except OSError:
        return None
    if st.st_mtime < time.time() - OFFER_DAYS * 86400:
        drop_offer(tenant, user)
        return None
    stamp = f"{path}:{st.st_mtime_ns}:{st.st_size}"
    with _lock:
        hit = _offers.get(stamp)
        if hit is not None:
            _offers.move_to_end(stamp)
            return hit
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    data["stamp"] = stamp
    data["source"] = "file" if data.get("file") else "browser"
    with _lock:
        _offers[stamp] = data
        while len(_offers) > 3:
            _offers.popitem(last=False)
    return data


# ── what the views ask ──────────────────────────────────────────────────────

def data_for(tenant, user, source: str) -> dict:
    """The library as ``source`` has it. Raises
    :class:`~api.model_pack_library.LibraryUnavailable`."""
    from . import model_pack_library as lib

    if source == "server":
        detail = lib.offline_detail()
        if detail:
            raise lib.LibraryUnavailable(detail)
        data = dict(lib.load())
        rows, digest = lib.load_community()
        data["community"] = rows
        data["stamp"] = f"server:{mpi.catalog_url()}:{data['fetched_at']}:{digest}"
        return data
    data = load_offer(tenant, user)
    if data is None or data["source"] != source:
        raise lib.LibraryUnavailable("The list is no longer here. Open the library again.")
    return data


def library(data: dict) -> Library:
    return _library(data["stamp"], lambda: (data["devices"], data["community"]))


def present(tenant, user, rows: list[Type]) -> dict[str, dict]:
    """Which community types of ``rows`` this tenant already has: ``{row id:
    {"id", "name"}}``, by maker and part number, or by maker and model. Only
    types the user may see; a site's local copy is not the type itself."""
    from auth_api import rbac

    from .models import DeviceType, ModuleType

    out: dict[str, dict] = {}
    for kind, model, slug in (("device", DeviceType, "devicetype"),
                              ("module", ModuleType, "moduletype")):
        mine = [t for t in rows if t.community and t.kind == kind]
        if not mine:
            continue
        from django.db.models import Q
        from django.db.models.functions import Lower

        names = {t.model.lower() for t in mine}
        parts = {t.part_number.lower() for t in mine if t.part_number}
        qs = rbac.restrict_queryset(
            model.objects.filter(tenant=tenant, copied_from__isnull=True), user, tenant,
            slug, "view")
        found = (qs.annotate(_n=Lower("name"), _p=Lower("part_number"),
                             _m=Lower("manufacturer__name"))
                 .filter(Q(_n__in=names) | Q(_p__in=parts))
                 .values_list("id", "name", "_n", "_p", "_m"))
        by_part, by_name = {}, {}
        for pk, name, n, p, m in found:
            ref = {"id": str(pk), "name": name}
            by_name[(m, n)] = ref
            if p:
                by_part[(m, p)] = ref
        for t in mine:
            maker = t.vendor.lower()
            # Two of a maker's files may share a part number: the one named
            # like the row is the row.
            hit = by_name.get((maker, t.model.lower())) or (
                by_part.get((maker, t.part_number.lower())) if t.part_number else None)
            if hit:
                out[t.id] = hit
    return out


def row_dict(t: Type, have: dict[str, dict]) -> dict:
    return {
        "id": t.id, "kind": t.kind, "vendor": t.vendor, "model": t.model,
        "part_number": t.part_number, "family": t.family, "category": t.category,
        "u_height": t.u_height, "ports": t.ports, "bays": t.bays, "has_3d": t.has_3d,
        "packs": t.packs, "community": t.community, "file": t.file,
        "added": have.get(t.id),
    }


# ── adding ──────────────────────────────────────────────────────────────────

class NotAdded(Exception):
    """One type couldn't be added; the message is for the user."""


def _check_hash(t: Type, raw: bytes) -> bytes:
    if t.hash and not hashlib.sha256(raw).hexdigest().startswith(t.hash):
        raise NotAdded("The library has changed since this list was read. Refresh and try again.")
    return raw


def fetch_yaml(t: Type) -> bytes:
    """The type's YAML from the library, through the pack URL guards."""
    from core.errors import NETWORK_ERRORS

    url = urljoin(mpi.catalog_url(), FOLDER + quote(t.file))
    try:
        resp = mpi._get(url, "application/yaml, text/plain, */*")
        try:
            body = bytearray()
            for chunk in resp.iter_content(64 * 1024):
                body += chunk
                if len(body) > MAX_YAML_BYTES:
                    raise NotAdded("The file is too large.")
        finally:
            resp.close()
    except mpi._Failed as exc:
        raise NotAdded(f"The library couldn't be read: {exc}") from exc
    except NETWORK_ERRORS as exc:
        raise NotAdded("The library can't be reached.") from exc
    return _check_hash(t, bytes(body))


def zip_yaml(tenant, user, data: dict, t: Type) -> bytes:
    """The type's YAML from the uploaded zip."""
    member = (data.get("members") or {}).get(t.file)
    try:
        with zipfile.ZipFile(_offer_path(tenant, user, "file")) as zf:
            info = zf.getinfo(member or "")
            if info.file_size > MAX_YAML_BYTES:
                raise NotAdded("The file is too large.")
            with zf.open(info) as fh:
                raw = fh.read(MAX_YAML_BYTES + 1)
    except (KeyError, OSError, zipfile.BadZipFile, RuntimeError, NotImplementedError) as exc:
        raise NotAdded("It isn't in the uploaded file any more. Upload the file again.") from exc
    if len(raw) > MAX_YAML_BYTES:
        raise NotAdded("The file is too large.")
    return _check_hash(t, raw)


def browser_yaml(t: Type, text) -> bytes:
    """The type's YAML as the user's browser read it."""
    if not isinstance(text, str) or not text.strip():
        raise NotAdded("The browser couldn't read its file.")
    raw = text.encode("utf-8", "replace")
    if len(raw) > MAX_YAML_BYTES:
        raise NotAdded("The file is too large.")
    return _check_hash(t, raw)


def add_type(tenant, t: Type, raw: bytes, *, allowed: set[str], owning_site=None,
             stack_positions: bool = False, images: bool = False) -> dict:
    """Create one community type from its YAML, all or nothing. Returns
    ``{"kind", "id", "name", "created", "notes"}``; raises :class:`NotAdded`.

    The import is api.devicetype_import's. The type also gets an import
    record (api.model_pack_update), so that a pack that later brings the same
    hardware knows what came from the community file and what was changed
    here."""
    from django.db import DataError, IntegrityError, transaction

    from audit.context import cause

    from . import devicetype_import as di
    from .model_pack_update import update_type
    from .models import DeviceType, ModuleType

    try:
        text = raw.decode("utf-8")
        # No library file uses an alias, and nested ones grow without bound.
        if any(isinstance(ev, yaml.AliasEvent) for ev in yaml.parse(text, Loader=_Loader)):
            raise NotAdded("The file isn't a plain device type.")
        data = yaml.load(text, Loader=_Loader)  # noqa: S506 - a safe loader
    except (UnicodeDecodeError, yaml.YAMLError, ValueError, RecursionError) as exc:
        raise NotAdded("The file isn't readable.") from exc
    kind = di.detect_kind(data)
    if not isinstance(data, dict) or kind not in KIND_FOR_IMPORT.values():
        raise NotAdded("The file isn't a device or module type.")
    if kind not in allowed:
        raise NotAdded(f"You can't add {di.KIND_NOUN[kind]}.")
    if (_s(data.get("manufacturer")).casefold() != t.vendor.casefold()
            or _s(data.get("model")).casefold() != t.model.casefold()):
        raise NotAdded("The file describes another type.")
    module = kind == "module-type"
    model = ModuleType if module else DeviceType
    clash = model.objects.filter(tenant=tenant, name=str(data.get("model")).strip()
                                 ).select_related("manufacturer").first()
    if clash is not None:
        maker = clash.manufacturer.name if clash.manufacturer else ""
        noun = "module type" if module else "device type"
        if maker.casefold() == t.vendor.casefold():
            raise NotAdded(f"This tenant already has the {noun} {clash.name}.")
        raise NotAdded(f"The name {clash.name} is taken by a {noun}"
                       f"{f' from {maker}' if maker else ''}. Rename that one first.")
    try:
        with cause(f"Device library: {t.vendor} {t.model}"), transaction.atomic():
            if module:
                rep = di.import_moduletype_yaml(tenant, text, owning_site=owning_site,
                                                comment_links=False)
            else:
                rep = di.import_devicetype_yaml(
                    tenant, text, stack_positions=stack_positions, owning_site=owning_site,
                    image_inventory=None if images else set(), comment_links=False)
            if not rep.get("ok"):
                raise NotAdded(rep.get("error") or "The import failed.")
            obj = model.objects.get(pk=rep["id"])
            plain, _notes = di.with_port_mappings(di.with_member_tokens(data))
            update_type(obj, plain, kind=kind, pack={
                "id": PACK_ID, "name": PACK_NAME,
                **({"slug": _s(data.get("slug"))} if data.get("slug") else {})})
    except (DataError, IntegrityError, TypeError, ValueError, AttributeError,
            OverflowError) as exc:
        import logging

        logging.getLogger(__name__).warning("community type %s not imported: %s", t.file, exc)
        raise NotAdded("The file holds something Danbyte can't store.") from exc
    notes = []
    for n in rep.get("skipped") or []:
        if n.startswith(("front_image:", "rear_image:")):
            if images:
                face = n.partition("_")[0].capitalize()
                notes.append(f"{face} picture added." if "downloaded" in n
                             else f"No {face.lower()} picture found.")
        elif not n.startswith("model3d:"):
            notes.append(n)
    if images and not module and not (data.get("front_image") or data.get("rear_image")):
        notes.append("No pictures for this one.")
    return {"kind": t.kind, "id": rep["id"], "name": rep["name"],
            "created": {k: v for k, v in (rep.get("created") or {}).items() if v},
            "notes": notes[:20]}
