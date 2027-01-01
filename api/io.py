"""Pluggable round-trip export/import handlers.

A *round-trip* file carries each object's ``id`` (UUID) plus stable, human-readable
keys for its foreign keys, tags and custom fields - so it can be exported, edited
offline, and re-uploaded to **update** existing rows (matched by ``id``, then by a
natural key, else created). This is distinct from the pretty client-side export in
``frontend/src/lib/table-export.ts`` (visible columns, not reimportable).

Every registered, tenant-scoped model gets a working handler for free (the
synthesized :class:`ModelIOHandler`). A model with special keys overrides it by
subclassing and calling :func:`register_io`. A plugin app does the same from its
``<app>/io.py`` (auto-imported in ``ApiConfig.ready``), making import/export
genuinely pluggable.

Reuses the helpers in :mod:`api.bulk_import` (``_resolve_fk``, ``_coerce``,
``_importable_fields``) for field coercion and reference lookup. On top of those,
a reference is resolved within the row's own scope (its device, VRF, site) and
every row is validated as the API validates it - see :meth:`ModelIOHandler.apply`.
"""
from __future__ import annotations

import csv
import io
import json
import uuid
from functools import lru_cache

from django.core.exceptions import PermissionDenied, ValidationError
from django.db.models import UniqueConstraint

from auth_api.object_types import model_for, registry_payload, slug_for_model
from auth_api.people_scope import ANOTHER, NAME_COLUMN, restore_custom_fields
from auth_api.people_scope import current as people_now
from auth_api.prove import wants_proof
from core import batch_memo
from core.models import CustomFieldsMixin, Tag, TaggableMixin
from core.tags import TAGS, find_visible_tag, tags_of

from .bulk_import import (
    _SKIP,
    NONE_WORDS,
    _coerce,
    _exportable_fields,
    _importable_fields,
    _resolve_fk,
    check_status_offered,
    importable_field_names,
    parse_json_cell,
    scope_fields,
)

#: Where an export's reference cache keeps what each name matches.
_MEMO = "memo"


def _is_tenant_scoped(model) -> bool:
    return any(f.name == "tenant" for f in model._meta.concrete_fields)


def tenant_path(model) -> str | None:
    """Where ``model`` keeps its tenant: its own column, or the parent it
    belongs to (``device__tenant`` for a port). ``None``: it has none, and
    such a type is never imported or exported."""
    from .serializers import _PARENT_TENANT_PATH

    if model is None:
        return None
    return "tenant" if _is_tenant_scoped(model) else _PARENT_TENANT_PATH.get(model.__name__)


#: The types whose tags a rule can set (``compliance.auto_tags``): an export says which.
RULE_TAGGED = ("device", "virtualmachine")


def _is_taggable(model) -> bool:
    return issubclass(model, TaggableMixin)


def _has_custom_fields(model) -> bool:
    return issubclass(model, CustomFieldsMixin)


def _unique_sets(model) -> list[list[str]]:
    """Unconditional unique field sets, tenant left out."""
    sets = [list(ut) for ut in model._meta.unique_together or ()]
    for c in model._meta.constraints:
        if isinstance(c, UniqueConstraint) and c.fields and c.condition is None:
            sets.append(list(c.fields))
    return [[x for x in s if x != "tenant"] for s in sets]


def _infer_natural_key(model) -> list[str]:
    """A fallback upsert key: a single unique field, else slug/name, else none.

    A key that is only part of a unique set (a rack's name, unique per site)
    is widened to the whole set, so a keyless row for another site creates a
    new object instead of moving this one (#352)."""
    if model is None:
        return []
    key = _narrow_natural_key(model)
    importable = {f.name for f in _importable_fields(model)}
    for s in sorted(_unique_sets(model), key=len):
        if key and set(key) < set(s) and set(s) <= importable:
            return s
    return key


def _narrow_natural_key(model) -> list[str]:
    for f in model._meta.concrete_fields:
        if f.name in ("id", "tenant") or f.auto_created:
            continue
        if getattr(f, "unique", False):
            return [f.name]
    for ut in model._meta.unique_together or ():
        fields = [x for x in ut if x != "tenant"]
        if len(fields) == 1:
            return fields
    for c in model._meta.constraints:
        if isinstance(c, UniqueConstraint):
            fields = [x for x in c.fields if x != "tenant"]
            if len(fields) == 1:
                return fields
    names = {f.name for f in model._meta.concrete_fields}
    if "slug" in names:
        return ["slug"]
    if "name" in names:
        return ["name"]
    return []


# Readable keys tried, in order, when a reference is written to a file.
_READABLE_KEYS = ("cidr", "ip_address", "address", "vlan_id", "name", "rd", "slug")
_UNKNOWN = object()


def format_tag_cell(names) -> str:
    """Tag names for one cell, ``;``-separated. A name holding ``;`` or a
    quote is quoted CSV-style, so it reads back as one tag (#355)."""
    buf = io.StringIO()
    csv.writer(buf, delimiter=";", lineterminator="").writerow(list(names))
    return buf.getvalue()


def _split_list(raw) -> list[str]:
    """The names in a list cell. VLAN numbers may be separated by commas
    too, as people write them."""
    items = parse_tag_cell(raw)
    if len(items) == 1 and "," in items[0]:
        parts = [p.strip() for p in items[0].split(",") if p.strip()]
        if all(p.isdecimal() for p in parts):
            return list(dict.fromkeys(parts))
    return items


def parse_tag_cell(raw) -> list[str]:
    if isinstance(raw, (list, tuple)):
        names = [str(n) for n in raw]
    else:
        text = str(raw or "")
        names = next(csv.reader([text], delimiter=";"), []) if text.strip() else []
    out = []
    for n in names:
        n = n.strip()
        if n and n not in out:
            out.append(n)
    return out


class ModelIOHandler:
    """Round-trip export/import for one model. Subclass to customise; the defaults
    cover any tenant-scoped model."""

    model = None
    slug: str | None = None
    columns: list[str] | None = None      # explicit order, else auto
    natural_key: list[str] | None = None  # fallback upsert key, else inferred
    fk_keys: dict[str, str] = {}          # field_name → attr on related to key by
    # field_name → {related field: row field}: the row columns that say which
    # of several same-named objects a reference means. Inferred when a
    # container (site, VRF, device, …) appears once on both sides.
    # The row side may go one step further, to a column of the object the row
    # names: ``{"vlan": {"site": "device.site"}}``.
    fk_scopes: dict[str, dict[str, str]] = {}
    # Many-to-many fields carried as one cell of ``;``-separated names.
    list_columns: tuple[str, ...] = ()

    def __init__(self):
        if self.slug is None and self.model is not None:
            self.slug = slug_for_model(self.model)
        if self.natural_key is None:
            self.natural_key = _infer_natural_key(self.model)
        self._fields = {f.name: f for f in _importable_fields(self.model)}
        self._lists = {n: self.model._meta.get_field(n) for n in self.list_columns}
        self._scopes: dict[str, list[tuple[str, str]]] = {}
        self._write_map: dict[str, str] | None = None

    # ── the API write path ────────────────────────────────────────────────
    #: The viewset whose serializer and create/update hooks own this type's
    #: writes. Found on the URL routes when not set.
    viewset = None

    def write_viewset(self):
        """The routed viewset that creates and edits this type through the
        API, or ``None`` when the API cannot write it."""
        if self.viewset is not None:
            return self.viewset
        return _write_viewsets().get(self.model)

    def importable(self) -> bool:
        """Import writes only what the API can write (#364): a type with no
        API write path is export-only."""
        return self.write_viewset() is not None

    def read_viewset(self):
        """The routed viewset that lists this type through the API, or
        ``None`` when the API does not list it."""
        if self.viewset is not None and "list" in _routed_actions(self.model, self.viewset):
            return self.viewset
        return read_viewset_for(self.model)

    def api_gate(self, request, action) -> None:
        """Run the gates the API runs before it serves ``action``
        (``list``, ``create`` or ``partial_update``) for this type: the
        allowed methods and the viewset's ``initial()``, which holds its
        permission classes and any whole-type switch (an integration or a
        plugin off for the tenant). Raises the API's own ``APIException``
        (404, 403, 405). A type the API does not serve that way has no gate
        here; RBAC still applies to it (#388)."""
        from rest_framework.exceptions import MethodNotAllowed

        cls = self.read_viewset() if action == "list" else self.write_viewset()
        if cls is None:
            return
        method = _GATE_METHODS[action]
        if method.lower() not in cls.http_method_names:
            raise MethodNotAllowed(method)
        req = _as_method(request, method)
        view = cls(request=req, args=(), kwargs={}, format_kwarg=None, action=action)
        view.headers = {}
        view.initial(req)

    def _read_serializer(self, request):
        cls = self.read_viewset()
        if cls is None or request is None:
            return None
        req = _as_method(request, "GET")
        view = cls(request=req, args=(), kwargs={}, format_kwarg=None, action="list")
        return view.get_serializer()

    def field_visibility(self, request):
        """The type's API serializer for this request when it hides fields
        from some users (``hidden_fields``), else ``None`` (#387)."""
        from core.hidden_fields import PermissionHiddenFieldsMixin

        ser = self._read_serializer(request)
        return ser if isinstance(ser, PermissionHiddenFieldsMixin) else None

    def hidden_columns(self, visibility, tenant=None, obj=None) -> set[str]:
        """The columns the API shows the user of the ``visibility``
        serializer (:meth:`field_visibility`) without: for ``obj``, else for
        any object of ``tenant`` (#387)."""
        if visibility is None:
            return set()
        if obj is None:
            obj = self.model(tenant=tenant) if _is_tenant_scoped(self.model) else self.model()
        out = set()
        for name in visibility.hidden_fields(obj):
            out.add(name)
            sf = visibility.fields.get(name)
            if sf is not None and sf.source and sf.source != "*":
                out.add(sf.source.split(".")[0])
        return out

    def _view(self, request, action):
        return self.write_viewset()(
            request=request, args=(), kwargs={}, format_kwarg=None, action=action,
        )

    def write_map(self) -> dict[str, str]:
        """``{model field: serializer field}`` for every column an import may
        set: the fields the type's API serializer writes. A field the API
        holds read-only (a script's ``trusted`` and ``owner``, a discovered
        timestamp) or does not offer at all (a PSK's store path) is
        export-only, as ``numid`` is (#349, #364)."""
        if self._write_map is not None:
            return self._write_map
        from rest_framework import serializers

        out: dict[str, str] = {}
        if self.importable():
            view = self._view(None, "partial_update")
            try:
                ser_cls = view.get_serializer_class()
            except Exception:  # noqa: BLE001 - a class that reads the request
                ser_cls = view.serializer_class
            fields = ser_cls(context={"view": view}).fields
            for sname, sf in fields.items():
                if sf.read_only or isinstance(sf, (serializers.BaseSerializer,
                                                   serializers.FileField)):
                    continue
                src = sf.source
                target = src if src in self._fields else next(
                    (n for n, f in self._fields.items() if f.attname == src), None
                )
                if target and target != "custom_fields":
                    out.setdefault(target, sname)
        self._write_map = out
        return out

    def _list_source(self, ser, name) -> str | None:
        """The serializer field that writes the list column ``name``."""
        return next((n for n, f in ser.fields.items()
                     if f.source == name and not f.read_only), None)

    # ── columns / schema ──────────────────────────────────────────────────
    def column_names(self) -> list[str]:
        if self.columns is not None:
            return list(self.columns)
        cols = ["id"]
        for f in _exportable_fields(self.model):
            if f.name == "custom_fields":
                continue
            cols.append(f.name)
        cols.extend(self._lists)
        if _is_taggable(self.model):
            cols.append("tags")
        if self.model._meta.model_name in RULE_TAGGED:
            cols.append("automatic_tags")
        if _has_custom_fields(self.model):
            cols.append("custom_fields")
        return cols

    def field_info(self) -> list[dict]:
        """The columns an import sets, plus the natural-key columns it
        matches on."""
        writable = self.write_map()
        nk_names = set(self.natural_key or [])
        info = [
            f for f in importable_field_names(self.model)
            if f["name"] != "custom_fields"
            and (f["name"] in writable or f["name"] in nk_names)
        ]
        info += [{"name": n, "kind": "list", "required": False} for n in self._lists]
        if _is_taggable(self.model):
            info.append({"name": "tags", "kind": "tags", "required": False})
        if _has_custom_fields(self.model):
            info.append({"name": "custom_fields", "kind": "json", "required": False})
        # Flag natural-key columns so the UI can hint "match key".
        nk = set(self.natural_key or [])
        for f in info:
            f["natural_key"] = f["name"] in nk
        return info

    # ── references ────────────────────────────────────────────────────────
    def scope_pairs(self, field) -> list[tuple[str, str]]:
        """``(related_field, row_field)`` pairs that narrow ``field``'s
        reference to the row's own scope: the interface within the row's
        device, the prefix within its VRF, the rack within its site."""
        if field.name in self._scopes:
            return self._scopes[field.name]
        if field.name in self.fk_scopes:
            pairs = list(self.fk_scopes[field.name].items())
        else:
            by_model: dict = {}
            for f in self._fields.values():
                if f.is_relation and f.name != field.name:
                    by_model.setdefault(f.related_model, []).append(f.name)
            pairs = []
            for g in scope_fields(field):
                names = by_model.get(g.related_model, [])
                if len(names) == 1:
                    pairs.append((g.name, names[0]))
        self._scopes[field.name] = pairs
        return pairs

    def _resolve_fks(self, row, tenant, user=None, existing=None, only=None) -> dict:
        """The row's reference cells as objects (``None`` = no link), each
        resolved within the scope the row's other columns give it."""
        present = {}
        for col, raw in row.items():
            key = (col or "").strip()
            field = self._fields.get(key)
            if field is not None and field.is_relation:
                present[field.name] = raw
        resolved: dict = {}
        visiting: set = set()

        def scope_value(name):
            name, _, further = name.partition(".")
            if further:
                return self._column_of(name, scope_value(name), further)
            if name in present:
                resolve(name)
                return resolved.get(name, _UNKNOWN)
            if existing is not None and name in self._fields:
                return getattr(existing, self._fields[name].attname)
            return _UNKNOWN

        def resolve(name):
            if name in resolved or name in visiting or name not in present:
                return
            visiting.add(name)
            field = self._fields[name]
            raw = present[name]
            if field.null and (raw is None or (
                isinstance(raw, str) and raw.strip().lower() in NONE_WORDS
            )):
                resolved[name] = None
            else:
                scope = {}
                for rel_name, row_name in self.scope_pairs(field):
                    if row_name.partition(".")[0] in visiting:
                        continue
                    val = scope_value(row_name)
                    if val is not _UNKNOWN:
                        scope[rel_name] = val
                resolved[name] = _coerce(field, raw, tenant, user, scope=scope)
            visiting.discard(name)

        for name in (only if only is not None else list(present)):
            resolve(name)
        return resolved

    def _column_of(self, name, value, further):
        """The id in column ``further`` of the object column ``name`` holds
        (an object, or its id)."""
        if value is None or value is _UNKNOWN:
            return _UNKNOWN
        related = self._fields[name].related_model
        attname = related._meta.get_field(further).attname
        if isinstance(value, related):
            return getattr(value, attname)
        return batch_memo.remember(
            ("column of", related, str(value), attname), [related],
            lambda: related._default_manager.filter(pk=value)
            .values_list(attname, flat=True).first())

    def _resolve_list(self, name, raw, tenant, user, scope_of) -> list:
        """The objects a list cell names, each within the row's scope."""
        field = self._lists[name]
        scope = {}
        for rel_name, row_name in self.scope_pairs(field):
            value = scope_of(row_name)
            if value is not _UNKNOWN:
                scope[rel_name] = value
        out = []
        for item in _split_list(raw):
            obj = _resolve_fk(field, item, tenant, user, scope=scope)
            if obj not in out:
                out.append(obj)
        return out

    def _readable(self, rel, f) -> str | None:
        attr = self.fk_keys.get(f.name)
        if attr:
            v = getattr(rel, attr, None)
            return str(v) if v not in (None, "") else None
        for cand in _READABLE_KEYS:
            v = getattr(rel, cand, None)
            if v not in (None, ""):
                return str(v)
        return None

    def _ref_value(self, obj, f, refs=None) -> str:
        """A reference cell: the readable key when it reads back to this very
        object in the row's scope, else the object's id (#330)."""
        rel_pk = getattr(obj, f.attname, None)
        if rel_pk is None:
            return ""  # empty cell = "none"/global (phpIPAM convention)
        rel = getattr(obj, f.name, None)
        if rel is None:
            return ""
        return self._name_for(obj, rel, f, refs)

    def _name_for(self, obj, rel, f, refs=None) -> str:
        if people_now().hides(rel):
            return ANOTHER
        key = self._readable(rel, f)
        if key is None:
            return str(rel.pk)
        if f.null and key.strip().lower() in NONE_WORDS:
            # A region named "Global" or a VRF named "none" would read back
            # as "no link" (#371).
            return str(rel.pk)
        scope = {}
        for g, h in self.scope_pairs(f):
            head, _, further = h.partition(".")
            if head not in self._fields:
                continue
            value = getattr(obj, self._fields[head].attname)
            if further:
                value = self._column_of(head, getattr(obj, head) if value else None, further)
                if value is _UNKNOWN:
                    continue
            scope[g] = value
        cache_key = (f.name, key, tuple(sorted(scope.items(), key=lambda kv: kv[0])))
        if refs is None:
            refs = {}
        if cache_key not in refs:
            try:
                refs[cache_key] = _resolve_fk(
                    f, key, self.tenant_id_of(obj), None, scope=scope,
                    memo=refs.setdefault(_MEMO, {}), known=rel,
                ).pk
            except ValidationError:
                refs[cache_key] = None
        return key if refs[cache_key] == rel.pk else str(rel.pk)

    # ── export ────────────────────────────────────────────────────────────
    def tenant_rows(self, tenant):
        """The type's rows in ``tenant``, before RBAC - what an export starts
        from. Its own ``tenant`` column, unless the type reaches its tenant
        another way (a synced DHCP scope through its server connection)."""
        return self.own_rows(tenant)

    def own_rows(self, tenant):
        """The rows an import may match or change: the tenant's own, reached
        through the parent for a type without a tenant column. An id of
        another tenant's port is no match."""
        path = tenant_path(self.model)
        if path is None or tenant is None:
            return self.model._default_manager.none()
        return self.model._default_manager.filter(**{path: tenant})

    def tenant_id_of(self, obj):
        path = tenant_path(self.model)
        if path is None:
            return None
        *parents, _own = path.split("__")
        for name in parents:
            obj = getattr(obj, name, None)
        return getattr(obj, "tenant_id", None)

    def visible_rows(self, qs, user):
        """``qs`` narrowed to the rows ``user`` sees through the API, for a
        type whose list narrows past RBAC (a script shared with some users
        only). Export and import read and match only these. Default: all."""
        return qs

    def export_queryset(self, qs):
        if _is_taggable(self.model):
            qs = qs.prefetch_related(TAGS)
        return qs.prefetch_related(*self._lists) if self._lists else qs

    def with_references(self, qs, columns=None):
        """``qs`` with the objects its reference columns name loaded along,
        instead of one query per cell (#575)."""
        names = [
            f.name for f in _exportable_fields(self.model)
            if f.is_relation and (columns is None or f.name in columns)
        ]
        return qs.select_related(*names) if names else qs

    def _export_value(self, obj, f, refs=None) -> str:
        from core.secret_fields import is_secret_field

        if is_secret_field(self.model, f):
            return ""  # defence in depth - secrets are not even columns
        if f.is_relation:
            return self._ref_value(obj, f, refs)
        val = getattr(obj, f.attname, None)
        if val is None or val == "":
            return ""
        if NAME_COLUMN.match(f.name):
            return people_now().stored(val)
        if f.get_internal_type() == "JSONField" or isinstance(val, (list, dict)):
            # An empty list stays "[]": a blank cell would read back as
            # something else (#354).
            if f.name == "cf_values":
                return json.dumps(people_now().custom_fields(val))
            return json.dumps(people_now().data(val))
        return str(val)

    def _display(self, f, value) -> str:
        """A value as the preview shows it."""
        if value is None:
            return ""
        if f.is_relation:
            rel = f.related_model._default_manager.filter(pk=value).first()
            if rel is None:
                return str(value)
            return self._readable(rel, f) or str(rel.pk)
        if f.get_internal_type() == "JSONField" or isinstance(value, (list, dict)):
            return json.dumps(value)
        return str(value)

    def to_row(self, obj, refs=None, columns=None, visibility=None) -> dict:
        """One object as a file row. ``refs`` is a cache shared across the
        rows of one export; ``columns`` are the file's columns. A field the
        ``visibility`` serializer hides for this object stays empty, as the
        API leaves it out (#387)."""
        hidden = self.hidden_columns(visibility, obj=obj)
        row = {"id": str(obj.pk)}
        for f in _exportable_fields(self.model):
            if f.name == "custom_fields" or f.name in hidden:
                continue
            row[f.name] = self._export_value(obj, f, refs)
        for name, f in self._lists.items():
            row[name] = format_tag_cell(
                self._name_for(obj, rel, f, refs) for rel in getattr(obj, name).all())
        if _is_taggable(self.model):
            row["tags"] = format_tag_cell(t.name for t in tags_of(obj))
        if self.model._meta.model_name in RULE_TAGGED:
            row["automatic_tags"] = format_tag_cell(
                t.name for t in tags_of(obj) if getattr(t, "automatic", None))
        if _has_custom_fields(self.model):
            cf = people_now().custom_fields(obj.custom_fields or {})
            row["custom_fields"] = json.dumps(cf) if cf else ""
        for name in hidden:
            row.pop(name, None)
        # A value the API shows masked (a generated flow's name with an end
        # the user may not view as Hidden) is the file's value too.
        if visibility is not None:
            for name, value in visibility.masked_fields(obj).items():
                if name in row:
                    row[name] = ("" if value is None
                                 else json.dumps(value) if isinstance(value, dict | list)
                                 else str(value))
        return {c: row.get(c, "") for c in (columns or self.column_names())}

    # ── import ────────────────────────────────────────────────────────────
    def lookup(self, row, tenant, user=None):
        """Find the existing row to update: by id, then natural key. ``None`` →
        a new object will be created. Raises on an ambiguous natural key.

        A natural-key column missing from the file leaves that part of the key
        open; present but empty, it matches an empty value."""
        base = self.own_rows(tenant)
        id_val = str(row.get("id") or "").strip()
        if id_val:
            try:
                uuid.UUID(id_val)
                obj = base.filter(pk=id_val).first()
                if obj is not None:
                    return obj
            except (ValueError, TypeError):
                pass
        if not self.natural_key:
            return None
        def cell(nk):
            raw = row.get(nk)
            return str(raw if raw is not None else "").strip()

        filt = {}
        refs = [
            nk for nk in self.natural_key
            if nk in row and self.model._meta.get_field(nk).is_relation
            and cell(nk).lower() not in NONE_WORDS
        ]
        resolved = self._resolve_fks(row, tenant, user, only=refs) if refs else {}
        for nk in self.natural_key:
            field = self.model._meta.get_field(nk)
            if nk not in row:
                # Not in the file: not part of this match, nullable or not;
                # several matches are then an "ambiguous" row error (#370).
                continue
            if field.is_relation:
                val = resolved.get(field.name)
                if val is None:
                    if not field.null:
                        return None
                    filt[f"{nk}__isnull"] = True
                else:
                    filt[nk] = val
                continue
            val = cell(nk)
            if val == "":
                if not field.null:
                    return None
                filt[f"{nk}__isnull"] = True
            else:
                filt[nk] = val
        if not filt:
            return None
        matches = list(base.filter(**filt)[:2])
        if len(matches) > 1:
            key = " / ".join(str(row.get(k, "")) for k in self.natural_key)
            raise ValidationError(
                f"More than one {self.model._meta.verbose_name} matches "
                f"{'+'.join(self.natural_key)} '{key}' - use its id."
            )
        return matches[0] if matches else None

    def new_object(self, tenant):
        """The unsaved row a create starts from: the tenant set, plus
        whatever the type's API sets on create that no column carries."""
        obj = self.model()
        if _is_tenant_scoped(self.model):
            obj.tenant = tenant
        return obj

    def apply(self, existing, row, tenant, user=None, request=None):
        """Build/mutate + validate (no save). Returns
        ``(obj, action, changes, tag_names)``. ``tag_names`` is ``None`` when the
        file has no ``tags`` column (leave tags untouched).

        Validation is the API's: the model's own checks with the tenant set
        (so tenant-wide uniqueness is a row error, #353), custom fields
        against their definitions (#348), then - given the ``request`` - the
        type's serializer over the fields the row sets or changes (#351).

        Only the columns the API can write are set (:meth:`write_map`); the
        rest are export-only. With a ``request`` the validated serializer is
        kept on the object, and :meth:`commit` saves through the viewset's
        own create/update hooks (#364, #365)."""
        row = self._without_hidden_people(row)
        if existing is None:
            obj = self.new_object(tenant)
            action = "create"
            old = {}
            old_cf = {}
        else:
            obj = existing
            action = "update"
            old = self._raw_snapshot(obj)
            old_cf = dict(getattr(obj, "custom_fields", None) or {})

        writable = self.write_map()
        resolved = self._resolve_fks(
            row, tenant, user, existing,
            only=[n for n in writable if self._fields[n].is_relation],
        )
        # A reference resolved only to narrow another one is not written.
        resolved = {n: v for n, v in resolved.items() if n in writable}
        supplied = set(resolved)
        for col, raw in row.items():
            key = (col or "").strip()
            if not key or key in ("id", "tags", "custom_fields") or key in _SKIP:
                continue
            field = self._fields.get(key)
            if field is None or field.is_relation or key not in writable:
                continue  # unknown or export-only column ignored; refs above
            # An empty cell on a required column with a default means "the
            # default" (gateway_policy, status flags), not an empty string.
            if (
                existing is None and not field.blank
                and field.has_default() and isinstance(raw, str) and raw.strip() == ""
            ):
                continue
            setattr(obj, field.attname, self._coerce_scalar(field, raw, tenant, user))
            supplied.add(field.name)
        if "cf_values" in supplied:
            obj.cf_values = restore_custom_fields(
                obj.cf_values, old.get("cf_values"), tenant)
        for name, val in resolved.items():
            check_status_offered(self._fields[name], val, existing)
            setattr(obj, name, val)
        if existing is not None and request is not None:
            # A cell that repeats the value the export showed masked (a
            # generated flow's name) leaves the stored value as it is.
            visibility = self.field_visibility(request)
            if visibility is not None:
                for name, shown in visibility.masked_fields(existing).items():
                    if name in old and getattr(obj, name, None) == shown:
                        setattr(obj, name, old[name])

        lists = self._apply_lists(obj, existing, row, resolved, tenant, user)

        if _has_custom_fields(self.model) and "custom_fields" in row:
            self._apply_custom_fields(obj, existing, row.get("custom_fields"), tenant)

        self.lock_for_write(obj, old, tenant)
        obj.full_clean()

        if existing is None:
            touched = supplied
        else:
            new = self._raw_snapshot(obj)
            touched = {k for k in new if old.get(k) != new[k]}
        if _has_custom_fields(self.model) and (obj.custom_fields or {}) != old_cf:
            touched.add("custom_fields")
        self._api_validate(obj, existing, touched, request, lists)
        _mark_imported_version(obj, touched)

        tag_names = None
        if _is_taggable(self.model) and "tags" in row:
            # A copy of the host gets a rule's tag from the rule, not from the file.
            by_rule = {n.lower() for n in parse_tag_cell(row.get("automatic_tags"))}
            tag_names = [n for n in parse_tag_cell(row.get("tags"))
                         if n.lower() not in by_rule]

        changes = {}
        if action == "update":
            new = self._raw_snapshot(obj)
            changes = {
                k: [self._display(self._fields[k], old.get(k)),
                    self._display(self._fields[k], new[k])]
                for k in new if old.get(k) != new[k]
            }
            for name, objs in lists.items():
                changes[name] = [
                    format_tag_cell(self._display_name(o, name) for o in side)
                    for side in (getattr(existing, name).all(), objs)]
        return obj, action, changes, tag_names

    def _without_hidden_people(self, row) -> dict:
        """The row without the cells an export wrote "Another user" in: who
        that is stays as it is."""
        out = {}
        for col, raw in row.items():
            key = (col or "").strip()
            f = self._fields.get(key) or self._lists.get(key)
            person = f is not None and (
                f.related_model._meta.label_lower in ("auth.user", "api.contact")
                if f.is_relation
                else bool(NAME_COLUMN.match(key)))
            if person and any(v.strip().lower() == ANOTHER.lower()
                              for v in _split_list(raw) if isinstance(v, str)):
                continue
            out[col] = raw
        return out

    def _display_name(self, rel, name) -> str:
        return self._readable(rel, self._lists[name]) or str(rel.pk)

    def _apply_lists(self, obj, existing, row, resolved, tenant, user) -> dict:
        """``{list column: objects}`` for the list cells that change
        something. An empty cell empties the list, as an export of an empty
        one reads back."""
        out = {}
        for name in self._lists:
            if name not in row:
                continue

            def scope_of(column):
                head, _, further = column.partition(".")
                value = getattr(obj, self._fields[head].attname)
                if value is None:
                    return _UNKNOWN
                if further:
                    return self._column_of(head, getattr(obj, head), further)
                return value

            objs = self._resolve_list(name, row[name], tenant, user, scope_of)
            before = set() if existing is None else {
                o.pk for o in getattr(existing, name).all()}
            if {o.pk for o in objs} != before:
                out[name] = objs
        return out

    def lock_for_write(self, obj, old, tenant) -> None:
        """Hook run before the row is validated, for a lock the API takes
        before validating the same write (``old`` is the stored row's
        values, empty for a create). Default: none."""

    def _coerce_scalar(self, field, raw, tenant, user):
        if field.get_internal_type() == "ArrayField" and (
            raw is None or (isinstance(raw, str) and raw.strip() == "")
        ):
            return parse_json_cell(field, raw)
        return _coerce(field, raw, tenant, user)

    def _apply_custom_fields(self, obj, existing, cfraw, tenant):
        from customization.cf_validation import clean_custom_fields

        if isinstance(cfraw, str):
            cfraw = cfraw.strip()
        if not cfraw:
            return  # an empty cell leaves the values as they are
        if isinstance(cfraw, dict):
            cf = cfraw
        else:
            try:
                cf = json.loads(cfraw)
            except (TypeError, ValueError):
                raise ValidationError({"custom_fields": "Not valid JSON."}) from None
        if not isinstance(cf, dict):
            raise ValidationError({"custom_fields": "Must be a JSON object."})
        cf = restore_custom_fields(cf, getattr(existing, "custom_fields", None), tenant)
        if existing is not None and cf == (existing.custom_fields or {}):
            return
        cleaned, errors = clean_custom_fields(tenant, self.model._meta.model_name, cf)
        if errors:
            raise ValidationError({k: [str(v)] for k, v in errors.items()})
        obj.custom_fields = cleaned

    def _api_validate(self, obj, existing, names, request, lists=None) -> None:
        """Run the type's API serializer over the fields this row sets (a
        create) or changes (an update), as a POST or PATCH would, and keep
        what it normalises. The validated serializer and its view are kept
        on ``obj`` for :meth:`commit`. Nothing to validate (no request, no
        API write path, an unchanged row) keeps nothing."""
        obj._io_write = None
        if request is None or not self.importable() or (
                existing is not None and not names and not lists):
            return
        view = self._view(request, "create" if existing is None else "partial_update")
        instance = (
            None if existing is None
            else self.model._default_manager.get(pk=existing.pk)
        )
        # Built once: making a large type's fields takes longer than the save.
        ser = view.get_serializer(instance, data={}, partial=existing is not None)
        to_ser = self.write_map()
        payload = {}
        for name in names:
            sname = to_ser.get(name)
            if sname is None:
                continue
            field = self._fields[name]
            value = getattr(obj, name if field.is_relation else field.attname)
            if value is None:
                if existing is not None:
                    payload[sname] = None
                continue
            payload[sname] = ser.fields[sname].to_representation(value)
        for name, objs in (lists or {}).items():
            payload[self._list_source(ser, name)] = [str(o.pk) for o in objs]
        self._check_local_fields(obj, instance, request)
        ser.initial_data = payload
        if existing is None:
            _share_lookups(ser, payload)
        if not ser.is_valid():
            raise ValidationError(_django_errors(ser.errors, to_ser))
        for key, value in ser.validated_data.items():
            field = self._fields.get(key)
            if field is not None and key != "custom_fields" and not field.many_to_many:
                setattr(obj, key, value)
        obj._io_write = (ser, view)

    def _check_local_fields(self, obj, instance, request) -> None:
        """Custom fields local to another site; the serializer checks the
        rest, but is not given these."""
        from . import local_use
        from .views import _get_active_tenant

        if not _has_custom_fields(self.model):
            return
        attrs = {f.name: getattr(obj, f.name, None) for f in obj._meta.concrete_fields}
        errors = local_use.check_row(
            self.model, attrs, instance, request.user, _get_active_tenant(request))
        if "custom_fields" in errors:
            raise ValidationError({"custom_fields": [errors["custom_fields"]]})

    def _save_through_api(self, obj, ser, view):
        """Save as the API saves: the viewset's ``perform_create`` or
        ``perform_update`` over the validated serializer, so the checks and
        side effects that live there (a deployment-admin gate, a cleared
        trust, a stamped owner) apply to the row (#364, #365). Returns the
        saved object."""
        from rest_framework import exceptions as drf

        if _has_custom_fields(self.model):
            ser.validated_data["custom_fields"] = obj.custom_fields
        try:
            if ser.instance is None:
                view.perform_create(ser)
            else:
                view.perform_update(ser)
        except (drf.PermissionDenied, drf.NotAuthenticated) as exc:
            if wants_proof(exc):
                raise
            if isinstance(exc.detail, dict) and "code" in exc.detail:
                raise PermissionDenied(str(exc.detail["detail"])) from None
            raise PermissionDenied(" ".join(_flat(exc.detail))) from None
        except drf.ValidationError as exc:
            raise ValidationError(_django_errors(exc.detail, self.write_map())) from None
        return ser.instance

    def commit(self, obj, tag_names):
        """Save the row and its tags; returns the saved object. A row that
        :meth:`apply` validated through the API is saved through it."""
        write = getattr(obj, "_io_write", None)
        if write is not None:
            obj = self._save_through_api(obj, *write)
        else:
            obj.save()
        if tag_names is not None:
            # Tags are tenant-scoped (name unique per tenant). A tenant-less
            # (deployment-wide) tag of that name is the same tag the API
            # offers, so it is reused rather than copied (#355).
            from core.models import Tenant

            tenant_id = self.tenant_id_of(obj)
            tenant = None if tenant_id is None else batch_memo.remember(
                ("tenant", tenant_id), [Tenant], lambda: Tenant.objects.get(pk=tenant_id))
            tags = []
            for name in tag_names:
                # Trimmed, case ignored: "Prod" reuses "prod" (one name per
                # what a tenant sees).
                t = find_visible_tag(name, tenant)
                if t is None:
                    t = Tag(name=name, tenant=tenant)
                    t.save()
                tags.append(t)
            obj.tags.set(tags)
        return obj

    def _raw_snapshot(self, obj) -> dict:
        return {
            f.name: f.value_from_object(obj)
            for f in self._fields.values()
            if f.name != "custom_fields"
        }


def _share_lookups(ser, names) -> None:
    """Many new rows of a batch name the same site, type and status: what an
    id field of ``ser`` makes of one is worked out once. The answer cannot
    depend on the row - a create has no instance - and a refusal is not kept."""
    from rest_framework.serializers import PrimaryKeyRelatedField

    if not batch_memo.active():
        return
    for name in names:
        field = ser.fields.get(name)
        if not isinstance(field, PrimaryKeyRelatedField):
            continue

        def shared(value, field=field, name=name, ask=field.to_internal_value):
            return batch_memo.remember(
                ("id field", type(ser), name, str(value)), [field.queryset.model],
                lambda: ask(value))

        field.to_internal_value = shared


def _mark_imported_version(obj, touched) -> None:
    """A software version a file sets is the import's (#451): no automatic
    source overwrites it, and the source says where it came from."""
    if "software_version" not in touched or not hasattr(obj, "software_version_source"):
        return
    source = "import" if obj.software_version else ""
    obj.software_version_source = source
    obj.software_version_seen_at = None
    write = getattr(obj, "_io_write", None)
    if write is not None:
        write[0].validated_data["software_version_source"] = source
        write[0].validated_data["software_version_seen_at"] = None


def _flat(err) -> list[str]:
    if isinstance(err, dict):
        return [m for v in err.values() for m in _flat(v)]
    if isinstance(err, (list, tuple)):
        return [m for v in err for m in _flat(v)]
    return [str(err)]


def _django_errors(detail, to_ser) -> dict | list:
    """A DRF error body as a Django ``ValidationError`` payload, keyed by
    the model field a serializer field writes."""
    if not isinstance(detail, dict):
        return _flat(detail)
    back = {s: m for m, s in to_ser.items()}
    return {
        ("__all__" if k in ("non_field_errors", "detail") else back.get(k, k)): _flat(v)
        for k, v in detail.items()
    }


_GATE_METHODS = {"list": "GET", "create": "POST", "partial_update": "PATCH"}


def _as_method(request, method):
    """A copy of the DRF ``request`` that reads as ``method``, so a gate or
    permission class that looks at the method judges the action an import
    or export stands for, not the POST that carried the file."""
    import copy

    req = copy.copy(request)
    inner = copy.copy(request._request)
    inner.method = method
    req._request = inner
    return req


def _routed_actions(model, cls) -> set:
    return _routed_viewsets().get(model, {}).get(cls, set())


def read_viewset_for(model):
    """The routed viewset that lists ``model``, preferring the one that
    also writes it, or ``None``."""
    if model is None:
        return None
    viewsets = _routed_viewsets().get(model, {})
    writer = _write_viewsets().get(model)
    if writer is not None and "list" in viewsets.get(writer, set()):
        return writer
    return next((cls for cls, acts in viewsets.items() if "list" in acts), None)


@lru_cache(maxsize=1)
def _write_viewsets() -> dict:
    """``{model: viewset}`` for every routed viewset that creates and
    partially updates its model."""
    out = {}
    for model, viewsets in _routed_viewsets().items():
        for cls, actions in viewsets.items():
            if {"create", "partial_update"} <= actions:
                out[model] = cls
                break
    return out


@lru_cache(maxsize=1)
def _routed_viewsets() -> dict:
    """``{model: {viewset: actions}}`` for every routed viewset, read off
    the URL routes - every app's router, plugins included."""
    from django.urls import URLPattern, URLResolver, get_resolver

    found: dict = {}

    def walk(patterns):
        for p in patterns:
            if isinstance(p, URLResolver):
                walk(p.url_patterns)
            elif isinstance(p, URLPattern):
                cls = getattr(p.callback, "cls", None)
                actions = getattr(p.callback, "actions", None)
                qs = getattr(cls, "queryset", None)
                if cls is None or not actions or qs is None:
                    continue
                found.setdefault(qs.model, {}).setdefault(cls, set()).update(
                    actions.values()
                )

    walk(get_resolver().url_patterns)
    return found


class DeviceIOHandler(ModelIOHandler):
    """Devices: a new one gets its type's components, as through the API."""

    def commit(self, obj, tag_names):
        from .models import materialize_device_components

        # Through the API, DeviceViewSet.perform_create materialises them.
        adding = obj._state.adding and getattr(obj, "_io_write", None) is None
        obj = super().commit(obj, tag_names)
        if adding:
            materialize_device_components(obj)
        return obj


class PrefixIOHandler(ModelIOHandler):
    """Prefixes: a row that creates one, or moves one to a new CIDR or VRF,
    takes the allocation lock (prefix_space_views.lock_holders) before it
    is validated, as the API's create and edit do."""

    def _resolve_fks(self, row, tenant, user=None, existing=None, only=None) -> dict:
        """A role local to a site the importer does not edit is refused like
        one that does not exist, as the API's ``role_id`` refuses it."""
        out = super()._resolve_fks(row, tenant, user, existing, only)
        role = out.get("role")
        if (
            role is not None and role.owning_site_id is not None
            and user is not None and not user.is_superuser
            and (existing is None or existing.role_id != role.pk)
        ):
            from auth_api import rbac
            from core.effective_settings import separation_enabled

            editable = rbac.editable_sites(user, tenant) if separation_enabled(tenant) else None
            if editable is not None and role.owning_site_id not in {
                getattr(s, "pk", s) for s in editable
            }:
                raise ValidationError(f"role: no prefix role matching '{row.get('role')}'.")
        return out

    def lock_for_write(self, obj, old, tenant) -> None:
        from .prefix_space_views import lock_holders, parse_cidr

        net = parse_cidr(obj.cidr)
        if net is None:
            return  # validation refuses it
        if old and str(net) == str(parse_cidr(old.get("cidr"))) and (
            obj.vrf_id == old.get("vrf")
        ):
            return
        lock_holders(getattr(tenant, "pk", None) or obj.tenant_id, obj.vrf_id, net)


class InstalledSoftwareIOHandler(ModelIOHandler):
    """Installed software (#436): a row an import creates is marked
    ``source=import`` unless the file says otherwise."""

    def apply(self, existing, row, tenant, user=None, request=None):
        if existing is None and not str(row.get("source") or "").strip():
            row = {**row, "source": "import"}
        if str(row.get("services") or "").strip() and "service" in row \
                and not str(row.get("service") or "").strip():
            # Only the list was filled in.
            row = {k: v for k, v in row.items() if k != "service"}
        return super().apply(existing, row, tenant, user, request)


class ComponentIOHandler(ModelIOHandler):
    """A part of a device or a VM - a port, a bay, an interface - known by
    its parent and its name. A device's own ports exist as soon as the device
    does, so a row that names one updates it."""

    #: The column naming what the part belongs to.
    parent = "device"

    def lookup(self, row, tenant, user=None):
        found = super().lookup({k: v for k, v in row.items() if k == "id"}, tenant, user)
        if found is not None:
            return found
        parent = str(row.get(self.parent) or "").strip()
        if not parent and not self.model._meta.get_field(self.parent).null:
            raise ValidationError(f"{self.parent}: name what this belongs to.")
        return super().lookup(row, tenant, user) if parent else None

    def apply(self, existing, row, tenant, user=None, request=None):
        from .name_range import NAME_RANGE_RE

        # The API makes a whole range from one name; a row is one part.
        if existing is None and NAME_RANGE_RE.search(str(row.get("name") or "")):
            raise ValidationError({"name": "Give each one its own row."})
        return super().apply(existing, row, tenant, user, request)


class StockedIOHandler(ComponentIOHandler):
    """Inventory items: on a device, or in stock at a site."""

    def own_rows(self, tenant):
        from .serializers import _TENANT_Q

        return self.model._default_manager.filter(_TENANT_Q[self.model.__name__](tenant))

    def tenant_id_of(self, obj):
        return obj.owner_tenant_id


class ExportOnlyIOHandler(ModelIOHandler):
    """A type whose writes have side effects only its API performs."""

    def importable(self) -> bool:
        return False


# ── registry ──────────────────────────────────────────────────────────────

_REGISTRY: dict[str, ModelIOHandler | None] = {}


def register_io(handler: ModelIOHandler) -> None:
    """Register (or override) the handler for ``handler.slug``."""
    _REGISTRY[handler.slug] = handler


@lru_cache(maxsize=None)
def _auto_handler(slug: str):
    model = model_for(slug)
    if model is None or not _is_tenant_scoped(model):
        return None
    cls = type(f"AutoIO_{slug}", (ModelIOHandler,), {"model": model})
    return cls()


def no_io(slug: str) -> None:
    """``slug`` is neither exported nor imported: who may read a row takes more
    than the right on its type."""
    _REGISTRY[slug] = None


def io_for(slug: str):
    """The handler for ``slug``: an explicit registration, else a synthesized
    default for any tenant-scoped registered model, else ``None``."""
    if slug in _REGISTRY:
        return _REGISTRY[slug]
    return _auto_handler(slug)


def io_types() -> list[dict]:
    """``[{slug,label,group,natural_key}]`` for every IO-capable type."""
    out = []
    for entry in registry_payload():
        slug = entry["slug"]
        h = io_for(slug)
        if h is None:
            continue
        out.append({
            "slug": slug,
            "label": entry["label"],
            "group": entry["group"],
            "natural_key": h.natural_key,
            "importable": h.importable(),
        })
    return out


def _handler(model, base=ModelIOHandler, **attrs) -> ModelIOHandler:
    cls = type(f"IO_{model.__name__}", (base,), {"model": model, **attrs})
    return cls()


def register_builtins() -> None:
    """High-value models whose natural keys / FK keys we pin explicitly.

    Prefix / IPAddress / VLAN have no DB-unique field, so without these the
    auto-inferred key would be empty (id-only) and every keyless row would
    create a duplicate. Each key is the whole of what makes the object unique
    - a VLAN number per site or group, a prefix per VRF - so a keyless row
    never lands on its namesake elsewhere (#352). Called from
    ``ApiConfig.ready``.
    """
    from .models import VLAN, Device, IPAddress, IPRange, Prefix, SupportContract, SupportCoverage

    register_io(_handler(
        Prefix, PrefixIOHandler, natural_key=["cidr", "vrf"],
        fk_keys={"site": "name", "vlan": "vlan_id", "vrf": "name", "role": "slug"},
    ))
    register_io(_handler(
        IPAddress, natural_key=["ip_address", "vrf"], fk_keys={"vrf": "name"},
        # Two device/interface pairs: the address's own, and the switch port
        # it was seen on. Each interface is looked up on its own device.
        fk_scopes={
            "assigned_interface": {"device": "assigned_device"},
            "switch_interface": {"device": "switch"},
        },
    ))
    register_io(_handler(
        IPRange, natural_key=["start_address", "end_address"],
        fk_keys={"prefix": "cidr", "vrf": "name"},
    ))
    register_io(_handler(
        VLAN, natural_key=["vlan_id", "site", "group"], fk_keys={"site": "name"}
    ))
    register_io(_handler(
        Device, DeviceIOHandler, natural_key=["name", "site"], fk_keys={"site": "name"}
    ))
    # Support coverage (#421): a contract by its number per manufacturer, a
    # coverage row by contract number and device name.
    register_io(_handler(
        SupportContract, natural_key=["manufacturer", "contract_number"],
        fk_keys={"manufacturer": "name"},
    ))
    register_io(_handler(
        SupportCoverage, natural_key=["contract", "device"],
        fk_keys={"contract": "contract_number", "device": "name"},
    ))
    # Applications and installed software (#436): an application by its
    # slug, an install by application, device or VM name and version.
    from .models import Application, InstalledSoftware

    register_io(_handler(
        Application, natural_key=["slug"],
        fk_keys={"parent": "slug", "manufacturer": "name"},
    ))
    register_io(_handler(
        InstalledSoftware, InstalledSoftwareIOHandler,
        natural_key=["application", "device", "virtual_machine", "version"],
        fk_keys={"application": "slug", "device": "name", "virtual_machine": "name",
                 "service": "name", "group": "slug"},
        fk_scopes={"services": {"device": "device", "virtual_machine": "virtual_machine"}},
        list_columns=("services",),
    ))
    # Application groups (#436): a group by its slug. Assignments export
    # only: assigning records installs, which only the API does.
    from .models import ApplicationGroup, ApplicationGroupAssignment

    register_io(_handler(ApplicationGroup, natural_key=["slug"]))
    register_io(_handler(
        ApplicationGroupAssignment, ExportOnlyIOHandler,
        natural_key=["group", "device", "virtual_machine"],
        fk_keys={"group": "slug", "device": "name", "virtual_machine": "name"},
    ))
    # Application flows (#163): matched by application slug and flow name;
    # each end by address, CIDR or (ranges) id.
    from .models import ApplicationFlow

    register_io(_handler(
        ApplicationFlow, natural_key=["application", "name"],
        fk_keys={"application": "slug", "service": "name",
                 "source_ip": "ip_address", "destination_ip": "ip_address",
                 "source_prefix": "cidr", "destination_prefix": "cidr"},
    ))
    # Device dependencies (#450): a pair by its two device names, the medium
    # by slug. Rows save through the viewset, so a cycle refuses the row
    # with its path, in a dry run too.
    from .models import DependencyMedium, DeviceDependency

    register_io(_handler(DependencyMedium, natural_key=["slug"]))
    register_io(_handler(
        DeviceDependency, natural_key=["upstream", "downstream"],
        fk_keys={"upstream": "name", "downstream": "name", "medium": "slug"},
    ))
    # Rooms (floor plans P1b): a room by its name in its location. The slug
    # is derived, so a row without one never lands on another room there.
    from .models import Room

    register_io(_handler(Room, natural_key=["location", "name"], fk_keys={"location": "name"}))

    # Device and VM components (#578). They have no tenant column: every one
    # reaches its tenant through its device or VM (see own_rows).
    from . import models as m

    def l2(parent, *own) -> dict:
        return {**{n: {"site": f"{parent}.site"} for n in ("vlan", "tagged_vlans")},
                **{n: {parent: parent} for n in own}}

    register_io(_handler(
        m.Interface, ComponentIOHandler, natural_key=["device", "name"],
        fk_scopes=l2("device", "parent", "lag", "bridge"), list_columns=("tagged_vlans",),
    ))
    for model in (m.FrontPort, m.RearPort, m.ConsolePort, m.ConsoleServerPort, m.PowerPort,
                  m.PowerOutlet, m.AuxPort, m.Antenna, m.CoolingOutflow, m.ModuleBay,
                  m.DeviceBay):
        register_io(_handler(model, ComponentIOHandler, natural_key=["device", "name"]))
    # The outflow that feeds an intake is on another device.
    register_io(_handler(
        m.CoolingIntake, ComponentIOHandler, natural_key=["device", "name"],
        fk_scopes={"outflow": {}},
    ))
    # A part in stock is on no device, and ten alike share a name: matched by
    # id only.
    register_io(_handler(
        m.InventoryItem, StockedIOHandler, natural_key=["device", "name"],
        fk_scopes={"device": {}, "parent": {"device": "device", "site": "site",
                                            "location": "location"}},
    ))
    register_io(_handler(
        m.VMInterface, ComponentIOHandler, natural_key=["vm", "name"], parent="vm",
        fk_scopes=l2("vm", "parent"), list_columns=("tagged_vlans",),
    ))
    # A cable tray by its plan and name (#645). Its run and lanes go by the
    # API: the file has the tray's own values.
    register_io(_handler(
        m.FloorPlanTray, ComponentIOHandler, natural_key=["floor_plan", "name"],
        parent="floor_plan",
    ))
