"""A site's local copy of a global device or module type (plan 0.22 §3.B).

Local IT may not change a global type; it copies it to its site and changes
the copy. The copy:

* carries the origin's fields, component templates, tags and documents, and
  points at the same model, photo and document files (nothing duplicated on
  disk; :func:`file_shared` keeps a file while any row still names it);
* records its origin (``copied_from``) and the origin as it was then
  (``copy_base``), so its page tells what it changed from what the origin
  changed since (:func:`diff`);
* is never matched by a pack import or a part-number lookup: it follows its
  origin (``api.model_pack._match``).

Head office merges a copy back (:func:`merge`): the copy's own changes are
applied to the origin, a change both sides made differently waits for a
choice. Devices and modules move between a type and its copy keeping their
components (:func:`move_devices`, :func:`move_modules`) while both types are
the same shape (:func:`shape_problems`).
"""
from __future__ import annotations

import datetime
import decimal
import uuid

from django.db import transaction
from django.db.models import Q
from django.utils import timezone

# ── what a type is made of ──────────────────────────────────────────────────

#: Template relations in creation order: a template another one points at
#: (rear port, power port, cooling intake) comes before it. Each entry is
#: (related name, change-list label).
DEVICE_TEMPLATES = (
    ("interface_templates", "Interface"),
    ("console_port_templates", "Console port"),
    ("console_server_port_templates", "Console server port"),
    ("aux_port_templates", "Aux port"),
    ("antenna_templates", "Antenna"),
    ("power_port_templates", "Power port"),
    ("power_outlet_templates", "Power outlet"),
    ("cooling_intake_templates", "Cooling intake"),
    ("cooling_outflow_templates", "Cooling outflow"),
    ("rear_port_templates", "Rear port"),
    ("front_port_templates", "Front port"),
    ("module_bay_templates", "Module bay"),
    ("device_bay_templates", "Device bay"),
    ("inventory_item_templates", "Inventory item"),
    ("service_templates", "Service"),
)
MODULE_TEMPLATES = (
    ("interface_templates", "Interface"),
    ("power_port_templates", "Power port"),
    ("rear_port_templates", "Rear port"),
    ("front_port_templates", "Front port"),
)

#: Files a type names: shared between a copy and its origin.
DEVICE_FILES = ("model_3d", "model_3d_far", "front_image", "rear_image", "iso_image")
MODULE_FILES = ("model_3d", "model_3d_far")

#: Never compared or copied: identity, locality, bookkeeping, and what a pack
#: import recorded (a copy is never a pack's to update).
_SKIP = {
    "id", "tenant", "name", "numid", "owning_site", "created_at", "updated_at",
    "copied_from", "copy_base", "copied_at", "pack_import", "pack_state",
}

#: What a device's or module's placement depends on, besides its templates.
SHAPE_FIELDS = ("u_height", "rack_width", "is_full_depth", "subdevice_role")


def is_module(obj) -> bool:
    from .models import ModuleType

    return isinstance(obj, ModuleType)


def template_rels(obj) -> tuple:
    rels = MODULE_TEMPLATES if is_module(obj) else DEVICE_TEMPLATES
    # The related name differs between the two kinds for some; resolve them
    # against the model so a missing one never breaks a page.
    names = {r.get_accessor_name() for r in type(obj)._meta.related_objects}
    return tuple((rel, label) for rel, label in rels if rel in names)


def file_fields(obj) -> tuple:
    return MODULE_FILES if is_module(obj) else DEVICE_FILES


def _fields(obj) -> list:
    return [f for f in type(obj)._meta.concrete_fields if f.name not in _SKIP]


def _plain(value):
    """A field value as JSON: ids, file names, numbers and dates as text."""
    if value is None or isinstance(value, (bool, int, float, str, list, dict)):
        return value
    if isinstance(value, (decimal.Decimal, uuid.UUID)):
        return str(value)
    if isinstance(value, (datetime.date, datetime.datetime)):
        return value.isoformat()
    if hasattr(value, "name") and hasattr(value, "storage"):  # FieldFile
        return value.name or None
    return str(value)


def _field_value(obj, f):
    if f.is_relation:
        v = getattr(obj, f.attname)
        return str(v) if v is not None else None
    return _plain(getattr(obj, f.attname))


def _template_row(t, parent_fk: str) -> dict:
    """A template's values, its links to sibling templates by their name."""
    row = {}
    for f in type(t)._meta.concrete_fields:
        if f.name in ("id", "created_at", "updated_at", "name", parent_fk):
            continue
        if f.is_relation and _is_sibling(f, parent_fk):
            target = getattr(t, f.name)
            row[f.name] = target.name if target is not None else None
        else:
            row[f.name] = _field_value(t, f)
    return row


def _is_sibling(f, parent_fk: str) -> bool:
    """A link to another template of the same type (front → rear port)."""
    rel = f.related_model
    return any(g.name == parent_fk for g in rel._meta.concrete_fields) if rel else False


def snapshot(obj) -> dict:
    """``{"fields": {name: value}, "templates": {rel: {name: {field: value}}}}``.
    One query per template kind, whatever the number of templates."""
    parent_fk = "module_type" if is_module(obj) else "device_type"
    fields = {f.name: _field_value(obj, f) for f in _fields(obj)}
    templates: dict = {}
    for rel, _label in template_rels(obj):
        manager = getattr(obj, rel)
        model = manager.model
        sib = [f.name for f in model._meta.concrete_fields
               if f.is_relation and f.name != parent_fk and _is_sibling(f, parent_fk)]
        qs = model.objects.filter(**{parent_fk: obj.pk})
        if sib:
            qs = qs.select_related(*sib)
        templates[rel] = {t.name: _template_row(t, parent_fk) for t in qs}
    return {"fields": fields, "templates": templates}


# ── labels ──────────────────────────────────────────────────────────────────

def field_label(obj, name: str) -> str:
    try:
        f = type(obj)._meta.get_field(name)
    except Exception:  # noqa: BLE001 - a field a later release dropped
        return name
    return str(f.verbose_name)[:1].upper() + str(f.verbose_name)[1:]


def _rel_label(obj, rel: str) -> str:
    return dict(template_rels(obj)).get(rel, rel)


# ── diff ────────────────────────────────────────────────────────────────────

def changes(before: dict, after: dict) -> dict:
    """What changed from snapshot ``before`` to ``after``, by key:
    ``field:<name>`` and ``tpl:<rel>:<name>``. Each value is
    ``{"before": …, "after": …}`` (a template's value is its row, or None
    when it doesn't exist on that side)."""
    out: dict = {}
    bf, af = before.get("fields") or {}, after.get("fields") or {}
    for name in sorted(set(bf) | set(af)):
        if name in bf and name in af and bf[name] != af[name]:
            out[f"field:{name}"] = {"before": bf[name], "after": af[name]}
    bt, at = before.get("templates") or {}, after.get("templates") or {}
    for rel in list(dict.fromkeys([*bt, *at])):
        b, a = bt.get(rel) or {}, at.get(rel) or {}
        for name in sorted(set(b) | set(a)):
            if b.get(name) != a.get(name):
                out[f"tpl:{rel}:{name}"] = {"before": b.get(name), "after": a.get(name)}
    return out


def _item(obj, key: str, before, after) -> dict:
    """One change as the copy's page shows it."""
    if key.startswith("field:"):
        name = key[6:]
        return {"key": key, "kind": "field", "field": name, "label": field_label(obj, name),
                "change": "changed", "before": before, "after": after}
    _, rel, name = key.split(":", 2)
    if before is None:
        change, attrs = "added", []
    elif after is None:
        change, attrs = "removed", []
    else:
        change = "changed"
        attrs = [{"field": k, "before": before.get(k), "after": after.get(k)}
                 for k in sorted(set(before) | set(after)) if before.get(k) != after.get(k)]
    return {"key": key, "kind": "template", "section": rel, "label": _rel_label(obj, rel),
            "name": name, "change": change, "attrs": attrs}


def diff(copy) -> dict:
    """The copy against its origin: ``local`` = what the copy changed since
    it was made, ``origin`` = what the origin changed since, ``conflicts`` =
    keys both changed to different values. A copy whose origin is gone has
    only ``local`` (against what the origin was)."""
    origin = copy.copied_from
    base = copy.copy_base or {}
    mine = snapshot(copy)
    local = changes(base, mine)
    theirs = changes(base, snapshot(origin)) if origin is not None else {}
    conflicts = sorted(k for k in set(local) & set(theirs)
                       if local[k]["after"] != theirs[k]["after"])
    return {
        "origin": ({"id": str(origin.pk), "name": origin.name} if origin is not None else None),
        "copied_at": copy.copied_at.isoformat() if copy.copied_at else None,
        "origin_updated": bool(theirs),
        "local": [_item(copy, k, v["before"], v["after"]) for k, v in local.items()],
        "origin_changes": [_item(copy, k, v["before"], v["after"]) for k, v in theirs.items()],
        "conflicts": [
            {"key": k, "label": _item(copy, k, None, None)["label"],
             "name": (k.split(":", 2)[2] if k.startswith("tpl:") else None),
             "local": local[k]["after"], "origin": theirs[k]["after"]}
            for k in conflicts
        ],
        "same_shape": not shape_problems(copy, origin) if origin is not None else False,
    }


# ── shape: whether devices may move between two types ──────────────────────

def shape_problems(a, b, *, snap_a=None, snap_b=None) -> list[str]:
    """Why devices of ``a`` can't move to ``b`` keeping their components:
    a template one has and the other hasn't, or a different size. Empty when
    they are the same shape."""
    sa = snap_a or snapshot(a)
    sb = snap_b or snapshot(b)
    out: list[str] = []
    if not is_module(a):
        for f in SHAPE_FIELDS:
            va, vb = sa["fields"].get(f), sb["fields"].get(f)
            if va != vb:
                out.append(f"{field_label(a, f)}: {va or '-'} here, {vb or '-'} on {b.name}.")
    for rel, label in template_rels(a):
        na = set(sa["templates"].get(rel) or {})
        nb = set(sb["templates"].get(rel) or {})
        only_a, only_b = sorted(na - nb), sorted(nb - na)
        for names, where in ((only_a, a.name), (only_b, b.name)):
            if names:
                shown = ", ".join(names[:3]) + (", …" if len(names) > 3 else "")
                out.append(f"{label}: {shown} only on {where}.")
    return out


# ── files referenced by several rows ────────────────────────────────────────

def file_shared(name: str | None, *, exclude=None) -> bool:
    """Whether a device or module type other than ``exclude`` names this
    stored file (a copy and its origin share their model and photos)."""
    if not name:
        return False
    from .models import DeviceType, ModuleType

    for model, fields in ((DeviceType, DEVICE_FILES), (ModuleType, MODULE_FILES)):
        q = Q()
        for f in fields:
            q |= Q(**{f: name})
        qs = model._default_manager.filter(q)
        if exclude is not None and isinstance(exclude, model):
            qs = qs.exclude(pk=exclude.pk)
        if qs.exists():
            return True
    return False


def release_file(storage, name: str | None, *, owner=None) -> None:
    """Delete a stored type file nothing else still names."""
    if name and not file_shared(name, exclude=owner):
        try:
            storage.delete(name)
        except OSError:
            pass


def drop_file(obj, field_name: str) -> bool:
    """Clear ``obj.<field_name>`` (unsaved) and delete its file unless another
    type still names it. Returns whether the field held a file."""
    field = getattr(obj, field_name)
    if not field:
        return False
    name, storage = field.name, field.storage
    setattr(obj, field_name, None)
    release_file(storage, name, owner=obj)
    return True


def document_file_shared(name: str | None, *, exclude_pk=None) -> bool:
    from .models import Document

    if not name:
        return False
    return Document.objects.filter(file=name).exclude(pk=exclude_pk).exists()


# ── copy ────────────────────────────────────────────────────────────────────

def default_name(origin, site) -> str:
    """``<origin> (<site>)``, numbered when the tenant already has it."""
    model = type(origin)
    base = f"{origin.name} ({site.name})"[:255]
    name, n = base, 2
    while model.objects.filter(tenant_id=origin.tenant_id, name__iexact=name).exists():
        suffix = f" {n}"
        name = base[: 255 - len(suffix)] + suffix
        n += 1
    return name


def name_problem(model, tenant, name: str) -> str | None:
    """A copy's name exists once in the tenant: among what any site sees -
    the global types and every site's own (as tag names, case ignored)."""
    name = (name or "").strip()
    if not name:
        return "Enter a name."
    if len(name) > 255:
        return "At most 255 characters."
    if model.objects.filter(tenant=tenant, name__iexact=name).exists():
        return "Name already in use."
    return None


@transaction.atomic
def make_copy(origin, site, *, name: str | None = None):
    """A copy of ``origin`` local to ``site``: fields, templates, tags and
    documents; its files named, not duplicated. The caller checked rights."""
    from audit.context import cause

    model = type(origin)
    module = is_module(origin)
    parent_fk = "module_type" if module else "device_type"
    name = (name or "").strip() or default_name(origin, site)
    base = snapshot(origin)
    copy = model(tenant_id=origin.tenant_id, name=name, owning_site=site,
                 copied_from=origin, copy_base=base, copied_at=timezone.now())
    for f in _fields(origin):
        setattr(copy, f.attname, getattr(origin, f.attname))
    for f in file_fields(origin):
        field = getattr(origin, f)
        setattr(copy, f, field.name if field else None)
    with cause(f"Copy of {origin.name}"[:255]):
        copy.save()
        copy.tags.set(list(origin.tags.all()))
        _copy_templates(origin, copy, parent_fk)
        _copy_documents(origin, copy, site)
    return copy


def _copy_templates(origin, copy, parent_fk: str) -> None:
    """Every template, its sibling links pointed at the copy's own."""
    made: dict = {}  # origin template pk -> copy template
    for rel, _label in template_rels(origin):
        model = getattr(origin, rel).model
        rows = []
        for t in model.objects.filter(**{parent_fk: origin.pk}):
            new = model()
            for f in model._meta.concrete_fields:
                if f.name in ("id", "created_at", "updated_at"):
                    continue
                if f.name == parent_fk:
                    setattr(new, f.attname, copy.pk)
                elif f.is_relation and _is_sibling(f, parent_fk):
                    target = getattr(t, f.attname)
                    mapped = made.get(target)
                    setattr(new, f.attname, mapped.pk if mapped is not None else None)
                else:
                    setattr(new, f.attname, getattr(t, f.attname))
            new.id = uuid.uuid4()
            made[t.pk] = new
            rows.append(new)
        if rows:
            model.objects.bulk_create(rows)


def _copy_documents(origin, copy, site) -> None:
    """The origin's manuals and links, on the copy: a file row names the
    same stored file."""
    from .models import Document

    label = f"api.{type(origin)._meta.model_name}"
    rows = []
    for d in Document.objects.filter(tenant_id=origin.tenant_id, object_type=label,
                                     object_id=origin.pk):
        rows.append(Document(
            tenant_id=d.tenant_id, object_type=label, object_id=copy.pk,
            object_site_id=site.pk if site is not None else None,
            name=d.name, description=d.description, category_id=d.category_id,
            file=d.file.name if d.file else None, url=d.url, sort_order=d.sort_order,
            link_status=d.link_status, link_checked_at=d.link_checked_at,
            link_status_code=d.link_status_code,
        ))
    if rows:
        Document.objects.bulk_create(rows)


# ── merge back ──────────────────────────────────────────────────────────────

class MergeConflict(Exception):
    def __init__(self, keys):
        super().__init__("Choose a side for every conflict.")
        self.keys = keys


def merge_plan(copy, choices: dict | None = None) -> dict:
    """What merging the copy back would apply to its origin: the copy's own
    changes, a conflict taken from the copy only when ``choices[key] ==
    "local"``. ``missing`` lists conflicts without a choice."""
    d = diff(copy)
    choices = choices or {}
    conflict_keys = {c["key"] for c in d["conflicts"]}
    apply = [i for i in d["local"]
             if i["key"] not in conflict_keys or choices.get(i["key"]) == "local"]
    missing = sorted(k for k in conflict_keys if choices.get(k) not in ("local", "origin"))
    return {"apply": apply, "missing": missing, "diff": d}


@transaction.atomic
def merge(copy, choices: dict | None = None) -> dict:
    """Apply the copy's changes to its origin. Refuses while a conflict has
    no choice. The copy's base becomes the merged origin."""
    from audit.context import cause

    origin = type(copy).objects.select_for_update().get(pk=copy.copied_from_id)
    plan = merge_plan(copy, choices)
    if plan["missing"]:
        raise MergeConflict(plan["missing"])
    mine = snapshot(copy)
    parent_fk = "module_type" if is_module(copy) else "device_type"
    with cause(f"Merge of {copy.name}"[:255]):
        touched = []
        for item in plan["apply"]:
            if item["kind"] == "field":
                f = type(origin)._meta.get_field(item["field"])
                if f.name in file_fields(origin):
                    setattr(origin, f.name, getattr(copy, f.name).name or None)
                else:
                    setattr(origin, f.attname, getattr(copy, f.attname))
                touched.append(f.name)
        if touched:
            origin.save()
        # Templates: removals first (a name may come back), then the rest in
        # creation order so a front port finds its rear port.
        items = [i for i in plan["apply"] if i["kind"] == "template"]
        order = [rel for rel, _ in template_rels(origin)]
        for item in sorted((i for i in items if i["change"] == "removed"),
                           key=lambda i: -order.index(i["section"])):
            getattr(origin, item["section"]).filter(name=item["name"]).delete()
        for item in sorted((i for i in items if i["change"] != "removed"),
                           key=lambda i: order.index(i["section"])):
            row = mine["templates"][item["section"]][item["name"]]
            _write_template(origin, item["section"], item["name"], row, parent_fk)
        copy.copy_base = snapshot(origin)
        copy.save(update_fields=["copy_base", "updated_at"])
    return {"applied": len(plan["apply"]), "origin": origin}


def _write_template(owner, rel: str, name: str, row: dict, parent_fk: str) -> None:
    manager = getattr(owner, rel)
    model = manager.model
    t = manager.filter(name=name).first() or model(**{parent_fk: owner, "name": name})
    for f in model._meta.concrete_fields:
        if f.name not in row:
            continue
        value = row[f.name]
        if f.is_relation and _is_sibling(f, parent_fk):
            target = (getattr(owner, _sibling_rel(owner, f)).filter(name=value).first()
                      if value else None)
            setattr(t, f.name, target)
        elif f.is_relation:
            setattr(t, f.attname, value)
        else:
            setattr(t, f.attname, f.to_python(value) if value is not None else None)
    t.save()


def _sibling_rel(owner, f) -> str:
    target = f.related_model
    for rel, _label in template_rels(owner):
        if getattr(owner, rel).model is target:
            return rel
    raise LookupError(f.name)


# ── moving devices and modules ──────────────────────────────────────────────

def related(a, b) -> bool:
    """A type and its copy, either way round."""
    return (a.copied_from_id == b.pk) or (b.copied_from_id == a.pk)


@transaction.atomic
def move_devices(devices, target, *, reason: str = "") -> int:
    """Point ``devices`` at ``target``; their components, cables and
    addresses stay as they are. The caller checked rights and shape."""
    from audit.context import cause

    n = 0
    with cause((reason or f"Moved to {target.name}")[:255]):
        for d in devices:
            d.device_type = target
            d.save(update_fields=["device_type", "updated_at"])
            n += 1
    return n


@transaction.atomic
def move_modules(modules, target, *, reason: str = "") -> int:
    """Point ``modules`` at ``target``, their components' template links at
    the target's templates of the same name."""
    from audit.context import cause

    from .models import FrontPort, Interface, PowerPort, RearPort

    by_rel = {rel: {t.name: t.pk for t in getattr(target, rel).all()}
              for rel, _ in template_rels(target)}
    comps = ((Interface, "interface_templates"), (PowerPort, "power_port_templates"),
             (RearPort, "rear_port_templates"), (FrontPort, "front_port_templates"))
    n = 0
    with cause((reason or f"Moved to {target.name}")[:255]):
        for m in modules:
            for model, rel in comps:
                names = by_rel.get(rel) or {}
                for c in model.objects.filter(module=m).exclude(module_template=None) \
                        .select_related("module_template"):
                    pk = names.get(c.module_template.name)
                    if pk is not None and pk != c.module_template_id:
                        model.objects.filter(pk=c.pk).update(module_template_id=pk)
            m.module_type = target
            m.save(update_fields=["module_type", "updated_at"])
            n += 1
    return n
