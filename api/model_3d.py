"""Uploaded 3D models for device types and devices (binary glTF only).

A model is a file a browser loads and parses, so what is stored has to be
something the 3D room can open on its own: one self-contained GLB. The
checks here run before anything is written:

* the 12-byte header: magic ``glTF``, version 2, and a declared length equal
  to the file's size;
* the size cap, ``settings.DEVICE_MODEL_MAX_BYTES`` (25 MB by default);
* the JSON chunk: it parses, says glTF 2.x, and every buffer and image
  either rides inside the file (the BIN chunk or a buffer view) or is a
  ``data:`` URI - no external reference, so a model can't make a viewer's
  browser fetch from anywhere;
* required extensions: only the ones the room's loader handles without a
  decoder fetched from elsewhere. Draco and Basis textures need a WASM
  decoder Danbyte does not ship, so they are refused.

Files are served through the type's or device's ``model/`` action, never
from ``/media/`` (api.media_views serves nothing under ``device-models/``).
"""
from __future__ import annotations

import json
import struct

from django.conf import settings
from django.core.exceptions import ValidationError

from . import model_views
from .bay_cover import covers_in

GLB_MAGIC = b"glTF"
CHUNK_JSON = 0x4E4F534A
CHUNK_BIN = 0x004E4942
CONTENT_TYPE = "model/gltf-binary"
DEFAULT_MAX_BYTES = 25 * 1024 * 1024

#: Extensions a model may *require*: what three's GLTFLoader reads itself,
#: plus meshopt, whose decoder is bundled with the app. Ones a model only
#: *uses* are not checked - a loader that does not know one ignores it.
SUPPORTED_REQUIRED = frozenset({
    "KHR_materials_anisotropy",
    "KHR_materials_clearcoat",
    "KHR_materials_dispersion",
    "KHR_materials_emissive_strength",
    "KHR_materials_ior",
    "KHR_materials_iridescence",
    "KHR_materials_sheen",
    "KHR_materials_specular",
    "KHR_materials_transmission",
    "KHR_materials_unlit",
    "KHR_materials_volume",
    "KHR_mesh_quantization",
    "KHR_texture_transform",
    "KHR_lights_punctual",
    "EXT_materials_bump",
    "EXT_mesh_gpu_instancing",
    "EXT_meshopt_compression",
    "EXT_texture_webp",
    "EXT_texture_avif",
})


def max_bytes() -> int:
    return int(getattr(settings, "DEVICE_MODEL_MAX_BYTES", DEFAULT_MAX_BYTES))


def _mb(n: int) -> str:
    return f"{n / (1024 * 1024):.0f} MB"


def _is_meshopt_fallback(buffer: dict) -> bool:
    ext = (buffer.get("extensions") or {}).get("EXT_meshopt_compression")
    return isinstance(ext, dict) and ext.get("fallback") is True


def validate_glb(data: bytes) -> dict:
    """The parsed JSON chunk of ``data``, or ValidationError saying why the
    file is refused."""
    cap = max_bytes()
    if len(data) > cap:
        raise ValidationError(f"The model is larger than {_mb(cap)}.")
    if len(data) < 20 or data[:4] != GLB_MAGIC:
        raise ValidationError("Not a binary glTF (.glb) file.")
    version, length = struct.unpack_from("<II", data, 4)
    if version != 2:
        raise ValidationError(f"glTF version {version} is not supported; export glTF 2.0.")
    if length != len(data):
        raise ValidationError("The file's declared length does not match its size.")
    chunk_len, chunk_type = struct.unpack_from("<II", data, 12)
    if chunk_type != CHUNK_JSON or 20 + chunk_len > len(data):
        raise ValidationError("The file has no readable glTF JSON chunk.")
    try:
        doc = json.loads(data[20:20 + chunk_len].decode("utf-8"))
    except (UnicodeDecodeError, ValueError) as exc:
        raise ValidationError("The file's glTF JSON does not parse.") from exc
    if not isinstance(doc, dict):
        raise ValidationError("The file's glTF JSON does not parse.")
    asset = doc.get("asset")
    if not isinstance(asset, dict) or not str(asset.get("version", "")).startswith("2."):
        raise ValidationError("The file does not say glTF 2.0.")
    has_bin = False
    offset = 20 + chunk_len + (-chunk_len % 4)
    if offset + 8 <= len(data):
        bin_len, bin_type = struct.unpack_from("<II", data, offset)
        has_bin = bin_type == CHUNK_BIN and offset + 8 + bin_len <= len(data)
    used = doc.get("extensionsUsed") or []
    meshopt = isinstance(used, list) and "EXT_meshopt_compression" in used
    for key in ("buffers", "images"):
        items = doc.get(key) or []
        if not isinstance(items, list):
            raise ValidationError(f"The file's {key} are malformed.")
        for i, item in enumerate(items):
            if not isinstance(item, dict):
                raise ValidationError(f"The file's {key} are malformed.")
            uri = item.get("uri")
            if uri is None:
                # The BIN chunk (buffer 0), an image in a buffer view, or a
                # meshopt fallback buffer: gltfpack's compressed output
                # declares one with no data, for loaders that can't decode
                # (ours can, so nothing is read from it).
                if key == "buffers" and not (i == 0 and has_bin) and not (
                    meshopt and _is_meshopt_fallback(item)
                ):
                    raise ValidationError("A buffer has no data.")
                continue
            if not isinstance(uri, str) or not uri.startswith("data:"):
                raise ValidationError(
                    "The model refers to external files. Export it as one "
                    "self-contained .glb."
                )
    required = doc.get("extensionsRequired") or []
    if not isinstance(required, list):
        raise ValidationError("The file's required extensions are malformed.")
    unknown = sorted({str(e) for e in required} - SUPPORTED_REQUIRED)
    if unknown:
        raise ValidationError(
            "The model needs extensions the 3D room can't read: " + ", ".join(unknown) + "."
        )
    bin_len = struct.unpack_from("<I", data, offset)[0] if has_bin else 0
    check_budget(doc, data, bin_start=offset + 8, bin_len=bin_len)
    return doc


# ── What a viewer's browser has to allocate (#556) ──────────────────────────
#
# A few hundred bytes of JSON can declare gigabytes: an accessor with no
# buffer view is all zeros by the spec, and the loader allocates it in full;
# a node listed as the child of two parents is cloned under each, so a short
# chain of them doubles at every level. Every model is held to what the
# browser would build from it, before it is stored. The same numbers are
# checked again in the browser (frontend floorplan3d/glb-budget.ts) so a model
# stored before this check can't freeze a viewer either.

#: Triangles the default scene may draw, instances included. A pack's
#: chassis budget is 150,000 (api.model_pack_check.BUDGETS); an upload gets
#: more room, not unlimited room.
MAX_TRIANGLES = 1_000_000
#: Bytes all accessors decode to (each becomes a typed array and a GPU
#: buffer), and the meshopt-decoded buffer views on top.
MAX_DECODED_BYTES = 256 * 1024 * 1024
#: Bytes of accessors with no buffer view, which the browser zero-fills.
MAX_ZERO_FILLED_BYTES = 16 * 1024 * 1024
#: Entries in any one top-level array (nodes, meshes, accessors, …).
MAX_ITEMS = 100_000
#: How deep the node tree may go.
MAX_DEPTH = 256
#: Pixels an embedded image may be on a side.
MAX_IMAGE_SIDE = 8192

_COMPONENT_BYTES = {5120: 1, 5121: 1, 5122: 2, 5123: 2, 5125: 4, 5126: 4}
_TYPE_COMPONENTS = {"SCALAR": 1, "VEC2": 2, "VEC3": 3, "VEC4": 4,
                    "MAT2": 4, "MAT3": 9, "MAT4": 16}


def _int(v, *, lo: int = 0) -> int | None:
    return v if isinstance(v, int) and not isinstance(v, bool) and v >= lo else None


def _items(doc: dict, key: str) -> list:
    items = doc.get(key)
    if items is None:
        return []
    if not isinstance(items, list):
        raise ValidationError(f"The file's {key} are malformed.")
    if len(items) > MAX_ITEMS:
        raise ValidationError(f"The model has more than {MAX_ITEMS} {key}.")
    return items


def _check_shape(doc: dict) -> None:
    """Refuse a file whose objects and lists are not where glTF has them, so
    that what reads it later needn't expect anything else."""
    def lists(row: dict, key: str, what: str) -> list:
        rows = row.get(key)
        if rows is None:
            return []
        if not isinstance(rows, list):
            raise ValidationError(f"The file's {what} are malformed.")
        return rows

    def objects(row: dict, keys: tuple[str, ...], what: str) -> None:
        if any(row.get(k) is not None and not isinstance(row[k], dict) for k in keys):
            raise ValidationError(f"The file's {what} are malformed.")

    for key in ("nodes", "meshes", "scenes", "accessors", "bufferViews", "materials",
                "textures", "samplers", "skins", "animations"):
        for row in _items(doc, key):
            if not isinstance(row, dict):
                raise ValidationError(f"The file's {key} are malformed.")
            objects(row, ("extensions",), key)
    for scene in _items(doc, "scenes"):
        lists(scene, "nodes", "scenes")
    for mesh in _items(doc, "meshes"):
        for prim in lists(mesh, "primitives", "meshes"):
            if not isinstance(prim, dict):
                raise ValidationError("The file's meshes are malformed.")
            objects(prim, ("attributes", "extensions"), "meshes")
    for clip in _items(doc, "animations"):
        lists(clip, "channels", "animations")
        lists(clip, "samplers", "animations")


def _data_uri_bytes(uri: str) -> int:
    head, _, body = uri.partition(",")
    if head.endswith(";base64"):
        return len(body) * 3 // 4
    return len(body)


def _fits(start, length, size) -> bool:
    return start is not None and length is not None and start + length <= size


def check_budget(doc: dict, data: bytes = b"", *, bin_start: int = 0, bin_len: int = 0) -> int:
    """Refuse a model whose declared geometry is more than a browser should
    build: accessors that read past their buffer view, views past their
    buffer, more zero-filled or decoded bytes than the caps, a node tree that
    isn't a tree, images over ``MAX_IMAGE_SIDE``, or a default scene over
    ``MAX_TRIANGLES``. Returns the scene's triangle count."""
    _check_shape(doc)
    buffers = _items(doc, "buffers")
    views = _items(doc, "bufferViews")
    accessors = _items(doc, "accessors")
    for key in ("meshes", "materials", "textures", "images", "samplers", "scenes",
                "skins", "animations", "cameras"):
        _items(doc, key)

    sizes = []
    for i, b in enumerate(buffers):
        n = _int(b.get("byteLength"), lo=1)
        if n is None:
            raise ValidationError("A buffer has no valid length.")
        uri = b.get("uri")
        if isinstance(uri, str):
            if n > _data_uri_bytes(uri) + 3:
                raise ValidationError("A buffer is longer than its data.")
        elif i == 0 and bin_len and n > bin_len:
            raise ValidationError("A buffer is longer than the file's binary chunk.")
        sizes.append(n)

    view_sizes, decoded = [], 0
    for v in views:
        if not isinstance(v, dict):
            raise ValidationError("The file's bufferViews are malformed.")
        b = _int(v.get("buffer"))
        n = _int(v.get("byteLength"), lo=1)
        if b is None or b >= len(sizes) or n is None or not _fits(
                _int(v.get("byteOffset", 0)), n, sizes[b]):
            raise ValidationError("A buffer view reads past its buffer.")
        mo = (v.get("extensions") or {}).get("EXT_meshopt_compression")
        if isinstance(mo, dict):
            mb, count, stride = _int(mo.get("buffer")), _int(mo.get("count")), _int(
                mo.get("byteStride"), lo=1)
            if mb is None or mb >= len(sizes) or count is None or stride is None or not _fits(
                    _int(mo.get("byteOffset", 0)), _int(mo.get("byteLength"), lo=1), sizes[mb]):
                raise ValidationError("A compressed buffer view is malformed.")
            if count * stride > n:
                raise ValidationError("A compressed buffer view decodes past its length.")
            decoded += count * stride
        view_sizes.append(n)
    if decoded > MAX_DECODED_BYTES:
        raise ValidationError(f"The model decodes to more than {_mb(MAX_DECODED_BYTES)}.")

    decoded, zeros = 0, 0
    for a in accessors:
        if not isinstance(a, dict):
            raise ValidationError("The file's accessors are malformed.")
        size = _COMPONENT_BYTES.get(_int(a.get("componentType")))
        comps = _TYPE_COMPONENTS.get(str(a.get("type")))
        count = _int(a.get("count"), lo=1)
        if size is None or comps is None or count is None:
            raise ValidationError("An accessor is malformed.")
        elem = size * comps
        decoded += count * elem
        bv = a.get("bufferView")
        if bv is None:
            zeros += count * elem
        else:
            bv = _int(bv)
            if bv is None or bv >= len(view_sizes):
                raise ValidationError("An accessor points at a missing buffer view.")
            stride = _int((views[bv] or {}).get("byteStride"), lo=1) or elem
            if not _fits(_int(a.get("byteOffset", 0)), stride * (count - 1) + elem,
                         view_sizes[bv]):
                raise ValidationError("An accessor reads past its buffer view.")
        sparse = a.get("sparse")
        if sparse is not None:
            _check_sparse(sparse, count, elem, view_sizes)
            decoded += count * elem  # the loader copies the base to apply it
        if zeros > MAX_ZERO_FILLED_BYTES:
            raise ValidationError(
                f"The model declares more than {_mb(MAX_ZERO_FILLED_BYTES)} of empty "
                "geometry with no data behind it.")
        if decoded > MAX_DECODED_BYTES:
            raise ValidationError(f"The model decodes to more than {_mb(MAX_DECODED_BYTES)}.")

    _check_tree(doc)
    _check_images(doc, data, views, bin_start, bin_len)
    from .model_pack_check import triangles

    tri = triangles(doc)
    if tri > MAX_TRIANGLES:
        raise ValidationError(f"{tri} triangles; a model may have {MAX_TRIANGLES}.")
    return tri


def _check_sparse(sparse, count: int, elem: int, view_sizes: list) -> None:
    if not isinstance(sparse, dict):
        raise ValidationError("A sparse accessor is malformed.")
    n = _int(sparse.get("count"), lo=1)
    idx, val = sparse.get("indices"), sparse.get("values")
    if n is None or n > count or not isinstance(idx, dict) or not isinstance(val, dict):
        raise ValidationError("A sparse accessor is malformed.")
    for part, width in ((idx, _COMPONENT_BYTES.get(_int(idx.get("componentType")))), (val, elem)):
        bv = _int(part.get("bufferView"))
        if width is None or bv is None or bv >= len(view_sizes) or not _fits(
                _int(part.get("byteOffset", 0)), n * width, view_sizes[bv]):
            raise ValidationError("A sparse accessor reads past its buffer view.")


def _check_tree(doc: dict) -> None:
    """Nodes form trees, as the spec asks: no node has two parents, none is
    its own ancestor, none sits deeper than ``MAX_DEPTH``. A browser clones
    a shared child under each parent, so a shared chain grows as 2^depth."""
    nodes = _items(doc, "nodes")
    parent: dict[int, int] = {}
    for i, node in enumerate(nodes):
        if not isinstance(node, dict):
            raise ValidationError("The file's nodes are malformed.")
        children = node.get("children") or []
        if not isinstance(children, list):
            raise ValidationError("The file's nodes are malformed.")
        for c in children:
            c = _int(c)
            if c is None or c >= len(nodes) or c == i or c in parent:
                raise ValidationError("The model's node tree is malformed: a node "
                                      "has two parents or is its own child.")
            parent[c] = i
    for i in range(len(nodes)):
        depth, j = 0, i
        while j in parent:
            j = parent[j]
            depth += 1
            if depth > MAX_DEPTH:
                raise ValidationError("The model's node tree is cyclic or deeper "
                                      f"than {MAX_DEPTH} levels.")


def _check_images(doc: dict, data: bytes, views: list, bin_start: int, bin_len: int) -> None:
    """Embedded images are at most ``MAX_IMAGE_SIDE`` px a side: a small
    file can declare a huge picture, and the browser decodes it in full.
    Only the header is read."""
    import base64
    import io

    from PIL import Image

    for img in _items(doc, "images"):
        raw = None
        uri = img.get("uri") if isinstance(img, dict) else None
        if isinstance(uri, str):
            head, _, body = uri.partition(",")
            try:
                raw = base64.b64decode(body) if head.endswith(";base64") else body.encode()
            except ValueError:
                continue  # undecodable: the browser gets no picture from it
        elif isinstance(img, dict) and _int(img.get("bufferView")) is not None:
            v = views[img["bufferView"]] if img["bufferView"] < len(views) else None
            if not isinstance(v, dict) or v.get("buffer") != 0 or not bin_len:
                continue  # in a data: buffer or decoded by meshopt: not sized here
            start = bin_start + (_int(v.get("byteOffset", 0)) or 0)
            raw = data[start:start + v["byteLength"]]
        if not raw:
            continue
        try:
            with Image.open(io.BytesIO(raw)) as im:
                w, h = im.size
        except Image.DecompressionBombError as exc:
            raise ValidationError(
                f"An image in the model is over {MAX_IMAGE_SIDE} px a side.") from exc
        except Exception:  # noqa: BLE001 - not an image Pillow knows: the
            continue  # browser can't decode it either, so it allocates nothing
        if max(w, h) > MAX_IMAGE_SIDE:
            raise ValidationError(
                f"An image in the model is {w} × {h} px; at most {MAX_IMAGE_SIDE} a side.")


def read_upload(upload) -> bytes:
    """The upload's bytes, refusing early when it is over the cap."""
    cap = max_bytes()
    size = getattr(upload, "size", None)
    if size is not None and size > cap:
        raise ValidationError(f"The model is larger than {_mb(cap)}.")
    data = upload.read(cap + 1)
    if len(data) > cap:
        raise ValidationError(f"The model is larger than {_mb(cap)}.")
    return data


def version_of(field) -> str:
    """A token that changes whenever the stored file does: its random name."""
    import os

    return os.path.splitext(os.path.basename(field.name))[0][:12]


def options_of(obj) -> dict:
    return {
        "fit": obj.model_3d_fit or "auto",
        "up": obj.model_3d_up or "y",
        "front": obj.model_3d_front or "+z",
    }
def _owner_base(obj) -> str:
    from .models import DeviceType, ModuleType

    if isinstance(obj, DeviceType):
        return f"/api/device-types/{obj.pk}"
    if isinstance(obj, ModuleType):
        return f"/api/module-types/{obj.pk}"
    return f"/api/devices/{obj.pk}"


def type_url(dt) -> str | None:
    """A device type's or module type's own download URL."""
    if not dt.model_3d:
        return None
    return f"{_owner_base(dt)}/model/?v={version_of(dt.model_3d)}"


def far_type_url(dt) -> str | None:
    """A type's far-distance model URL - only beside the full model."""
    if not dt.model_3d or not dt.model_3d_far:
        return None
    return f"{_owner_base(dt)}/model-far/?v={version_of(dt.model_3d_far)}"


def device_url(device) -> str | None:
    """The device's own download URL, serving its effective model."""
    owner = effective_owner(device)
    if owner is None:
        return None
    return f"/api/devices/{device.pk}/model/?v={version_of(owner.model_3d)}"


def device_far_url(device) -> str | None:
    owner = effective_owner(device)
    if owner is None or not owner.model_3d_far:
        return None
    return f"/api/devices/{device.pk}/model-far/?v={version_of(owner.model_3d_far)}"


def effective_owner(device):
    """The device when it has its own model, else its type when that has one,
    else None."""
    if device.model_3d:
        return device
    dt = device.device_type
    if dt is not None and dt.model_3d:
        return dt
    return None


def drawn_owner(device):
    """The owner of the model a device draws: its own model's, its type's,
    else the generated one (api.model_generated), else None."""
    owner = effective_owner(device)
    if owner is not None:
        return owner
    from .model_generated import generated_owner

    return generated_owner(device)


def has_bays(owner) -> bool:
    return bool(owner is not None and (owner.model_anchors or {}).get("bays"))


# ── installed parts ─────────────────────────────────────────────────────────

def installed_parts(devices, user=None, tenant=None, *, names: bool = True) -> None:
    """Load what each device has in its module bays, for the devices whose
    drawn model names bays, in one batch: stored on each as
    ``_installed_parts`` - ``[{name, position, module, type, type_viewable}]``
    in bay order, ``module`` / ``type`` None for an empty bay.

    With ``user`` (and ``tenant``) only the bays and modules the reader may
    view count, and a module type's own URL is used only where the reader may
    view the type. A device whose model names no bays gets ``[]``.

    ``names`` also loads the batch's template names, which a model's
    anchors resolve against; False leaves them to load on first use - for a
    read that draws no model, so it doesn't pay for names nothing reads."""
    from auth_api import rbac

    from .anchor_names import prime as prime_anchor_names
    from .models import Module, ModuleBay, ModuleType
    from .natural import natural_key

    devices = list(devices)
    wanted = [d for d in devices if has_bays(drawn_owner(d))]
    for d in devices:
        d._installed_parts = []
    if not wanted:
        if names:
            prime_anchor_names(devices)
        return
    ids = [d.id for d in wanted]
    bays = ModuleBay.objects.filter(device_id__in=ids).order_by()
    modules = (Module.objects.filter(device_id__in=ids)
               .select_related("status").order_by())
    if user is not None:
        bays = rbac.restrict_queryset(bays, user, tenant, "modulebay", "view")
        modules = rbac.restrict_queryset(modules, user, tenant, "module", "view")
    by_bay = {m.module_bay_id: m for m in modules}
    viewable: set = set()
    type_ids = {m.module_type_id for m in by_bay.values()}
    if type_ids:
        qs = ModuleType.objects.filter(id__in=type_ids)
        # Each type is read once and shared by its modules: joined to them,
        # its JSON fields would be parsed again for every module.
        types = qs.in_bulk()
        for m in by_bay.values():
            if m.module_type_id in types:
                m.module_type = types[m.module_type_id]
        if user is not None:
            qs = rbac.restrict_queryset(qs.filter(tenant=tenant), user, tenant,
                                        "moduletype", "view")
        viewable = set(qs.values_list("id", flat=True))
    per: dict = {}
    for b in bays:
        m = by_bay.get(b.id)
        per.setdefault(b.device_id, []).append({
            "name": b.name, "label": b.label, "position": b.position, "module": m,
            "type": m.module_type if m else None,
            "type_viewable": bool(m and m.module_type_id in viewable),
        })
    for d in wanted:
        d._installed_parts = sorted(per.get(d.id, []), key=lambda r: natural_key(r["name"]))
    # A stack member's anchors resolve against its types' templates: loaded
    # here for the batch too.
    if names:
        prime_anchor_names(devices)


def parts_of(device) -> list:
    """The device's ``installed_parts`` rows, loading them (without a
    reader's scope) when no batch did."""
    if not hasattr(device, "_installed_parts"):
        installed_parts([device])
    return device._installed_parts


def _part_urls(device, row, owner=None) -> dict | None:
    mt = row["type"]
    if mt is None:
        return None
    if not mt.model_3d:
        # In a generated chassis a module without a model is generated to
        # fit its slot (api.model_generated).
        return _generated_part(device, row, owner)
    if row["type_viewable"]:
        return {"url": type_url(mt), "far_url": far_type_url(mt)}
    m = row["module"]
    return {
        "url": f"/api/devices/{device.pk}/module-model/{m.pk}/?v={version_of(mt.model_3d)}",
        "far_url": (f"/api/devices/{device.pk}/module-model-far/{m.pk}/"
                    f"?v={version_of(mt.model_3d_far)}" if mt.model_3d_far else None),
    }


def _generated_part(device, row, owner) -> dict | None:
    from . import model_generated as gen

    if not getattr(owner, "generated", False):
        return None
    slot = gen.slot_of(owner, row["name"])
    if not slot:
        return None
    mt = row["type"]
    if row["type_viewable"]:
        return {"url": gen.module_url(mt, slot), "far_url": None}
    built = gen.generated(mt, slot)
    return {"url": (f"/api/devices/{device.pk}/model-generated/?module={row['module'].pk}"
                    f"&slot={gen.slot_param(slot)}&v={built['version']}"),
            "far_url": None}


def _generated_effective(device, owner, type_viewable: bool, load_parts: bool) -> dict:
    """``effective`` for a device drawing a generated model: the layout's
    URL (the type's when the reader may view it, else the device's), fitted
    as authored, its bays' parts generated where they have no model."""
    from . import model_generated as gen

    url = (gen.type_url(owner.type) if type_viewable
           else f"/api/devices/{device.pk}/model-generated/?v={owner.version}")
    out = {"url": url, "far_url": None, "source": "type", **gen.OPTIONS,
           "bays": [], "empty_mode": "filler", "generated": True}
    if has_bays(owner) and (load_parts or hasattr(device, "_installed_parts")):
        rows = parts_of(device)
        over = covers_in(rows)
        out["bays"] = [
            {"name": r["name"], "label": r.get("label", ""), "position": r["position"],
             "installed": r["module"] is not None, "part": _part_urls(device, r, owner),
             **({"covered_by": over[r["name"]]} if r["name"] in over else {})}
            for r in rows
        ]
    return out


def effective(device, type_viewable: bool = False, *, load_parts: bool = True,
              generate: bool = True) -> dict | None:
    """What the 3D room draws for ``device``: ``{url, far_url, source, fit,
    up, front, bays, empty_mode}`` or None. An inherited model points at the
    type's URL when the reader may view the type, so every device of it
    shares one download; otherwise at the device's own, which serves the
    same file.

    ``bays`` lists the device's module bays when the model names bays (its
    ``bay:`` anchors, api.model_anchors): each ``{name, label, position,
    installed, part}``, ``part`` the installed module type's model URLs (``url``,
    ``far_url``) or null, and ``covered_by`` the bay whose wide module covers
    it (api.bay_cover). Call ``installed_parts`` first for many devices;
    with ``load_parts`` False a device it wasn't called for lists none.

    A model with views (api.model_views) also has ``views``, and a bay in a
    moving part the ``view`` that opens it.

    A device with no model whose type generates one (api.model_generated)
    gets that, marked ``generated``, unless ``generate`` is False (a list,
    which never pays for the layouts)."""
    owner = effective_owner(device)
    if owner is None:
        if not generate:
            return None
        from .model_generated import generated_owner

        gen = generated_owner(device)
        return _generated_effective(device, gen, type_viewable, load_parts) if gen else None
    source = "device" if owner is device else "type"
    shared = source == "type" and type_viewable
    out = {
        "url": type_url(owner) if shared else device_url(device),
        "far_url": far_type_url(owner) if shared else device_far_url(device),
        "source": source, **options_of(owner),
        "bays": [], "empty_mode": "filler",
    }
    mode = (owner.model_anchors or {}).get("empty_mode")
    if mode in ("filler", "hole", "nothing"):
        out["empty_mode"] = mode
    views = model_views.offered(owner.model_anchors)
    if views:
        out["views"] = views
    if has_bays(owner) and (load_parts or hasattr(device, "_installed_parts")):
        opens = model_views.bay_views(owner.model_anchors) if views else {}
        rows = parts_of(device)
        over = covers_in(rows)
        out["bays"] = [
            {"name": r["name"], "label": r.get("label", ""), "position": r["position"],
             "installed": r["module"] is not None, "part": _part_urls(device, r),
             **({"view": opens[r["name"]]} if r["name"] in opens else {}),
             **({"covered_by": over[r["name"]]} if r["name"] in over else {})}
            for r in rows
        ]
    return out


def serve(field, filename: str):
    """The stored model as a download: never sniffed, never inline."""
    from django.http import FileResponse, Http404

    try:
        fh = field.open("rb")
    except (FileNotFoundError, ValueError) as exc:
        raise Http404("The stored model is missing.") from exc
    resp = FileResponse(
        fh, content_type=CONTENT_TYPE, as_attachment=True, filename=filename
    )
    resp["X-Content-Type-Options"] = "nosniff"
    resp["Content-Security-Policy"] = "sandbox; default-src 'none'"
    resp["Cache-Control"] = "private, max-age=86400"
    return resp


def serve_module(device, module_id, far: bool = False):
    """An installed module's model, served through its device (``module-
    model/<id>/``) for a reader who may view the device and the module but
    not the module type. ``device`` came from ``get_object()``."""
    from django.http import Http404

    row = next((r for r in parts_of(device)
                if r["module"] is not None and str(r["module"].pk) == str(module_id)), None)
    mt = row["type"] if row else None
    field = (mt.model_3d_far if far else mt.model_3d) if mt is not None else None
    if mt is None or not mt.model_3d or not field:
        raise Http404("No 3D model.")
    from django.utils.text import slugify

    stem = slugify(mt.name) or "module"
    return serve(field, f"{stem}{'.far' if far else ''}.glb")


def handle(request, obj, filename_stem: str, *, far: bool = False):
    """GET/POST/DELETE on an object's ``model/`` (or, with ``far``,
    ``model-far/``) action. ``obj`` came from ``get_object()``, so the
    caller's view or change scope already holds. Answers a Response, or for
    a POST that stored the file the upload's scan report
    (api.model_anchors.scan_result) for ``respond`` to send with the object."""
    from django.http import Http404
    from rest_framework import status
    from rest_framework.exceptions import ValidationError as DRFValidationError
    from rest_framework.response import Response

    from . import model_anchors
    from .models import Device

    field_name = "model_3d_far" if far else "model_3d"
    if request.method == "GET":
        owner = effective_owner(obj) if isinstance(obj, Device) else obj
        field = getattr(owner, field_name) if owner is not None else None
        if owner is None or not owner.model_3d or not field:
            raise Http404("No 3D model.")
        return serve(field, f"{filename_stem}{'.far' if far else ''}.glb")
    if request.method == "DELETE":
        names = [field_name] if far else ["model_3d", "model_3d_far"]
        changed = False
        from .type_copies import drop_file

        for name in names:
            # A type and its local copies share their model files.
            if drop_file(obj, name):
                changed = True
        if changed:
            if not far:
                # Ports mapped onto the model and its anchors go with it
                # (api.model_ports, api.model_anchors).
                obj.model_ports = None
                obj.model_anchors = None
            obj.save()
        return Response(status=status.HTTP_204_NO_CONTENT)
    upload = request.FILES.get("file")
    if upload is None:
        raise DRFValidationError({"file": "Choose a .glb file."})
    if far and not obj.model_3d:
        raise DRFValidationError({"file": "Upload the full model first."})
    try:
        data = read_upload(upload)
        doc = validate_glb(data)
    except ValidationError as exc:
        raise DRFValidationError({"file": exc.messages}) from exc
    anchors, report = model_anchors.scan_result(obj, doc, far=far)
    if far:
        store(obj, data, far=True)
        return report
    errors = {}
    for key, choices in (
        ("fit", ("auto", "native")),
        ("up", ("y", "z")),
        ("front", ("+z", "-z", "+x", "-x")),
    ):
        val = request.data.get(key)
        if val in (None, ""):
            continue
        if val not in choices:
            errors[key] = f"One of {', '.join(choices)}."
        else:
            setattr(obj, f"model_3d_{key}", val)
    if errors:
        raise DRFValidationError(errors)
    obj.model_ports = _kept_ports(request, obj)
    obj.model_anchors = anchors
    store(obj, data)
    return report


def store(obj, data: bytes, *, far: bool = False) -> None:
    """Save checked model bytes on ``obj`` (and the row), removing the file
    it replaces."""
    from django.core.files.base import ContentFile

    field = obj.model_3d_far if far else obj.model_3d
    old = field.name if field else None
    field.save("model.glb", ContentFile(data), save=False)
    obj.save()
    if old and old != field.name:
        from .type_copies import release_file

        # A type and its local copies share their model files.
        release_file(field.storage, old, owner=obj)


def respond(out, data):
    """A ``handle`` result as the action's answer: its Response, or the
    object's ``data`` with the upload's ``model_scan`` report."""
    from rest_framework.response import Response

    if not isinstance(out, dict):
        return out
    return Response({**data, "model_scan": out})


def _kept_ports(request, obj):
    """The port mapping a replaced model keeps: none, unless the upload asks
    to keep it (``keep_ports=1``) and names the new model's upright size
    (``ports_bounds``, JSON ``[w, h, d]``) with the old one's proportions -
    then the mapping stays, rescaled to the new bounds."""
    from rest_framework.exceptions import ValidationError as DRFValidationError

    from .model_ports import similar_bounds

    doc = obj.model_ports
    if not doc or str(request.data.get("keep_ports", "")).lower() not in ("1", "true", "yes"):
        return None
    try:
        bounds = json.loads(request.data.get("ports_bounds") or "null")
    except ValueError as exc:
        raise DRFValidationError({"ports_bounds": "Three numbers, as JSON."}) from exc
    if not similar_bounds(doc.get("bounds"), bounds):
        return None
    return {**doc, "bounds": [round(float(b), 6) for b in bounds]}
