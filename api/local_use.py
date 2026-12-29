"""Which site may use a catalog entry that is local to one (#610).

Under enhanced site separation an entry with an ``owning_site`` belongs to
that site alone: a row at another site, a row of no site and a global catalog
entry may not name it. The pickers never offered one; this is the same rule for
what is written, on every path that ends in a serializer (the API, forms,
imports, change sets) and for the bulk edits, which write past one.

* :func:`check_row` - the values of one create or edit.
* :func:`check_bulk` - one bulk edit's values over its rows.
* :func:`used_elsewhere` - who else uses an entry, before it is made local.
* :func:`held` - what a stored row names that its site may not.

A value that was already there is left alone: a row in that state can be saved
with it unchanged. It has to go once the row moves to another site.

With separation off nothing here applies. Rows that belong to no site by
nature (circuits, rack types, policies) may name any entry: they are head
office's.
"""
from __future__ import annotations

from collections import OrderedDict
from dataclasses import dataclass
from functools import cache, lru_cache

from django.apps import apps
from django.core.exceptions import FieldDoesNotExist

from auth_api.site_paths import CATALOG_SITE_PATHS, SITE_PATHS, alternatives, any_of

#: How many rows a bulk refusal names.
NAMED = 3
#: Not a use: where a local copy came from.
_NOT_A_USE = {"copied_from"}
#: Where a row without a site of its own takes it from when saved.
_SITE_GIVERS = ("location", "rack", "cabinet", "cluster")


@dataclass(frozen=True)
class Uses:
    """How rows of one model name local entries, and where their site is."""

    #: The paths to the row's site, the first that is set wins.
    paths: tuple
    #: The row is itself a catalog entry: no site means global.
    catalog: bool
    fks: tuple      # ((field, catalog model), …)
    m2m: tuple      # the same for lists of entries, tags apart
    tags: bool
    fields: bool    # carries custom_fields


@lru_cache(maxsize=1)
def catalogs() -> frozenset:
    """The models whose rows are global or local to a site themselves."""
    return frozenset(m for m in apps.get_models()
                     if CATALOG_SITE_PATHS.get(m._meta.model_name) == "owning_site")


@cache
def uses_of(model) -> Uses | None:
    """None for a model whose rows are no one site's."""
    from core.models import Tag

    slug = model._meta.model_name
    path = SITE_PATHS.get(slug) or CATALOG_SITE_PATHS.get(slug)
    if path is None or any_of(path):
        return None
    paths = tuple(alternatives(path))
    # A component template belongs to its type; naming it is not using it.
    own = {p.split("__")[0] for p in paths}
    known = catalogs()

    def names(fields):
        return tuple((f.name, f.related_model) for f in fields
                     if f.related_model in known and f.related_model is not Tag
                     and f.name not in own and f.name not in _NOT_A_USE)

    try:
        model._meta.get_field("custom_fields")
        fields = True
    except FieldDoesNotExist:
        fields = False
    return Uses(paths=paths, catalog=slug in CATALOG_SITE_PATHS,
                fks=names(f for f in model._meta.concrete_fields if f.many_to_one),
                m2m=names(model._meta.many_to_many),
                tags=any(f.name == "tags" for f in model._meta.get_fields()),
                fields=fields)


def _pk(value):
    return getattr(value, "pk", value)


def _walk(get, path: str, model):
    """The site at the end of ``path`` from a row whose values ``get`` reads."""
    first, *rest = path.split("__")
    if first == "id":
        return get("pk")
    value = get(first)
    for name in rest:
        if value is None:
            return None
        value = getattr(value, name, None)
    return _pk(value)


def _decider(model) -> str | None:
    """The field whose site a row takes on every save, over its own."""
    from .models import AtControllersSite, Prefix

    if issubclass(model, Prefix):
        return "location"
    return "controller" if issubclass(model, AtControllersSite) else None


def _site_of(uses: Uses, get, model):
    decider = _decider(model)
    site = getattr(get(decider), "site_id", None) if decider else None
    if site is not None:
        return site
    for path in uses.paths:
        site = _walk(get, path, model)
        if site is not None:
            return site
    if not uses.catalog and "site" in uses.paths:
        for giver in _SITE_GIVERS:
            site = getattr(get(giver), "site_id", None)
            if site is not None:
                return site
    return None


def applies(tenant) -> bool:
    from core.effective_settings import separation_enabled

    return tenant is not None and separation_enabled(tenant)


def site_names(user, tenant, pks) -> dict:
    """``{pk: name}`` of the sites the reader may view (#404)."""
    from auth_api import rbac

    from .models import Site

    qs = Site.objects.filter(pk__in={p for p in pks if p})
    if user is not None and not getattr(user, "is_superuser", False):
        qs = rbac.restrict_queryset(qs, user, tenant, "site", "view")
    return dict(qs.values_list("pk", "name"))


def _says(name: str, site: str | None, *, here: str | None = None) -> str:
    where = f"{name} is local to {site or 'another site'}"
    return f"{where}. Pick another for {here}." if here else f"{where}."


# ── one row ─────────────────────────────────────────────────────────────────

def check_row(model, attrs: dict, instance, user, tenant, *, editable=None) -> dict:
    """What ``attrs`` would leave wrong on a row: ``{field: message}``.

    ``instance`` is the row before the write, None for a new one. ``editable``
    (the one site a single-site user writes at) is where a new row that names
    no site ends up."""
    uses = uses_of(model)
    if uses is None or not applies(tenant):
        return {}

    def before(name):
        return getattr(instance, name, None) if instance is not None else None

    def after(name):
        return attrs[name] if name in attrs else before(name)

    was = _site_of(uses, before, model) if instance is not None else None
    site = _site_of(uses, after, model)
    if site is None and instance is None and editable is not None:
        site = editable
    moved = instance is not None and site != was

    found: dict = {}        # field -> [entry]

    def look(field, entries, kept):
        for entry in entries:
            owner = getattr(entry, "owning_site_id", None)
            if owner is not None and owner != site and (moved or entry.pk not in kept):
                found.setdefault(field, []).append(entry)

    for field, _cat in uses.fks:
        if field in attrs or moved:
            value = after(field)
            look(field, [value] if value is not None else [], {_pk(before(field))})
    lists = [f for f, _cat in uses.m2m] + (["tags"] if uses.tags else [])
    for field in lists:
        if field not in attrs and not moved:
            continue
        old = list(getattr(instance, field).all()) if instance is not None else []
        look(field, attrs[field] or [] if field in attrs else old, {o.pk for o in old})
    keys = {}
    if uses.fields and ("custom_fields" in attrs or moved):
        new, old = after("custom_fields") or {}, before("custom_fields") or {}
        keys = {k for k, v in new.items()
                if v not in (None, "", [], {}) and (moved or old.get(k) != v)}
        if keys:
            from customization.models import CustomField

            look("custom_fields", CustomField.objects.filter(
                tenant=tenant, key__in=keys, owning_site__isnull=False,
                applies_to__contains=[model._meta.model_name],
            ), set())
    if not found:
        return {}

    owners = {e.owning_site_id for entries in found.values() for e in entries}
    names = site_names(user, tenant, owners | {site})
    here = names.get(site) if moved else None
    return {field: " ".join(
        _says(getattr(e, "label", "") or e.name, names.get(e.owning_site_id), here=here)
        for e in entries) for field, entries in found.items()}


# ── a bulk edit ─────────────────────────────────────────────────────────────

def check_bulk(rows, updates: dict, request, *, add_tag_ids=()) -> None:
    """Refuse a bulk edit that would leave a row naming another site's entry.
    ``rows`` as they are before the write, ``updates`` by column (``role_id``).
    Raises a field error that names the rows and the entry."""
    from rest_framework.exceptions import ValidationError

    from core.models import Tag

    from .views import _get_active_tenant

    tenant, user = _get_active_tenant(request), request.user
    rows = list(rows)
    if not rows or not applies(tenant):
        return
    model = type(rows[0])
    uses = uses_of(model)
    if uses is None:
        return
    column = next((f"{p}_id" for p in uses.paths if p in ("site", "owning_site")), None)
    moving = column is not None and column in updates
    fks = [(f, cat) for f, cat in uses.fks if moving or f"{f}_id" in updates]
    ids = [i for i in add_tag_ids or () if str(i).isdecimal()] if uses.tags else []
    add_tags = list(Tag.objects.filter(
        pk__in=ids, tenant=tenant, owning_site__isnull=False)) if ids else []
    if not fks and not moving and not add_tags:
        return

    pks = [r.pk for r in rows]
    was = _sites_of(model, uses, pks)
    to = {r.pk: updates[column] if moving else was.get(r.pk) for r in rows}
    changed = {r.pk for r in rows if moving and str(to[r.pk]) != str(was.get(r.pk))}
    wrong: OrderedDict = OrderedDict()      # (field, entry pk) -> [entry, rows]

    def add(field, entry, row):
        wrong.setdefault((field, entry.pk), (entry, []))[1].append(row)

    for field, cat in fks:
        col = f"{field}_id"
        values = {str(updates.get(col, getattr(r, col))) for r in rows} - {"None", ""}
        local = {str(e.pk): e for e in cat.objects.filter(
            pk__in=values, owning_site__isnull=False)}
        for r in rows if local else ():
            old = str(getattr(r, col))
            entry = local.get(str(updates.get(col, getattr(r, col))))
            if entry is None or str(entry.owning_site_id) == str(to[r.pk]):
                continue
            if r.pk in changed or str(entry.pk) != old:
                add(col, entry, r)
    for tag in add_tags:
        for r in rows:
            if str(tag.owning_site_id) != str(to[r.pk]):
                add("add_tag_ids", tag, r)
    if changed:
        by_pk = {str(r.pk): r for r in rows}
        for _field, entry, pk in _local_lists(model, uses, changed, tenant):
            if str(entry.owning_site_id) != str(to[by_pk[pk].pk]):
                add(column, entry, by_pk[pk])
    if not wrong:
        return
    names = site_names(user, tenant, {e.owning_site_id for e, _ in wrong.values()})
    errors: dict = {}
    for (field, _entry), (entry, at) in wrong.items():
        more = len(at) - NAMED
        who = ", ".join(str(r) for r in at[:NAMED]) + (f" and {more} more" if more > 0 else "")
        said = _says(getattr(entry, "label", "") or entry.name, names.get(entry.owning_site_id))
        errors.setdefault(field, []).append(f"{who}: {said}")
    raise ValidationError(errors)


def _sites_of(model, uses: Uses, pks) -> dict:
    """``{pk: site pk or None}``, in one query."""
    paths = ["pk" if p == "id" else p for p in uses.paths]
    return {row[0]: next((s for s in row[1:] if s is not None), None)
            for row in model._default_manager.filter(pk__in=pks).values_list("pk", *paths)}


def _local_lists(model, uses: Uses, pks, tenant):
    """``(field, entry, row pk)`` for the tags, lists and custom fields of
    rows that are local to a site."""
    from django.contrib.contenttypes.models import ContentType

    from core.models import TaggedItem
    from customization.models import CustomField

    if uses.tags:
        for item in TaggedItem.objects.filter(
                content_type=ContentType.objects.get_for_model(model), object_id__in=pks,
                tag__owning_site__isnull=False).select_related("tag"):
            yield "tags", item.tag, str(item.object_id)
    for field, cat in uses.m2m:
        pairs = [(pk, e) for pk, e in model._default_manager.filter(
            pk__in=pks, **{f"{field}__owning_site__isnull": False}).values_list("pk", field)]
        entries = cat.objects.in_bulk({e for _, e in pairs})
        for pk, e in pairs:
            if e in entries and entries[e].owning_site_id:
                yield field, entries[e], str(pk)
    if uses.fields:
        local = {f.key: f for f in CustomField.objects.filter(
            tenant=tenant, owning_site__isnull=False,
            applies_to__contains=[model._meta.model_name])}
        if local:
            for pk, values in model._default_manager.filter(
                    pk__in=pks, custom_fields__has_any_keys=list(local)
            ).values_list("pk", "custom_fields"):
                for key, value in values.items():
                    if key in local and value not in (None, "", [], {}):
                        yield "custom_fields", local[key], str(pk)


# ── what a stored row holds ─────────────────────────────────────────────────

def held(obj, user, tenant) -> dict:
    """``{field: {id, name, site}}`` for each entry the row names that is
    local to another site - for the form, whose picker does not offer it.
    ``site`` is None when the reader may not view that site."""
    uses = uses_of(type(obj))
    if uses is None or not applies(tenant):
        return {}
    site = _site_of(uses, lambda name: getattr(obj, name, None), type(obj))
    out = {}
    for field, _cat in uses.fks:
        entry = getattr(obj, field, None)
        owner = getattr(entry, "owning_site_id", None)
        if owner is not None and owner != site:
            out[f"{field}_id"] = (entry, owner)
    if not out:
        return {}
    names = site_names(user, tenant, {o for _, o in out.values()})
    return {f: {"id": str(e.pk), "name": str(getattr(e, "label", "") or e.name),
                "site": names.get(owner)} for f, (e, owner) in out.items()}


# ── who else uses an entry ──────────────────────────────────────────────────

def _users_of(cat):
    """``(model, uses, field)`` for every row type that can name ``cat``."""
    for model in apps.get_models():
        uses = uses_of(model)
        if uses is None:
            continue
        for field, target in (*uses.fks, *uses.m2m):
            if target is cat:
                yield model, uses, field


def used_elsewhere(entry, site, user, tenant) -> dict:
    """Who uses ``entry`` at another site than ``site``, or at none:
    ``{"total": 14, "hidden": False, "sites": [{"id", "name", "uses":
    [{"type": "devices", "count": 12}]}]}``. ``id`` None is what belongs to no
    site. Only what the reader may view is counted; ``hidden`` says there is
    more."""
    from collections import Counter

    from django.contrib.contenttypes.models import ContentType

    from auth_api import rbac
    from core.models import Tag, TaggedItem
    from customization.models import CustomField

    found: dict = {}        # model -> set of row pks
    cat = type(entry)
    if cat is Tag:
        for ct_id, object_id in TaggedItem.objects.filter(tag=entry).values_list(
                "content_type_id", "object_id"):
            model = ContentType.objects.get_for_id(ct_id).model_class()
            if model is not None:
                found.setdefault(model, set()).add(object_id)
    elif cat is CustomField:
        slugs = set(entry.applies_to or ())
        for model in apps.get_models():
            uses = uses_of(model)
            if uses is not None and uses.fields and model._meta.model_name in slugs:
                rows = model._default_manager.filter(custom_fields__has_key=entry.key)
                if any(f.name == "tenant" for f in model._meta.concrete_fields):
                    rows = rows.filter(tenant_id=entry.tenant_id)
                found.setdefault(model, set()).update(
                    pk for pk, values in rows.values_list("pk", "custom_fields")
                    if values.get(entry.key) not in (None, "", [], {}))
    else:
        for model, _uses, field in _users_of(cat):
            found.setdefault(model, set()).update(
                model._default_manager.filter(**{field: entry}).values_list("pk", flat=True))

    counts: dict = {}       # site pk -> Counter
    hidden = False
    for model, pks in found.items():
        uses = uses_of(model)
        if uses is None or not pks:
            continue
        away = {pk: s for pk, s in _sites_of(model, uses, pks).items() if s != site.pk}
        if not away:
            continue
        seen = away
        if not getattr(user, "is_superuser", False):
            seen = set(rbac.restrict_queryset(
                model._default_manager.filter(pk__in=away), user, tenant,
                model._meta.model_name, "view").values_list("pk", flat=True))
            hidden = hidden or len(seen) < len(away)
        for pk, at in away.items():
            if pk in seen:
                counts.setdefault(at, Counter())[model] += 1
    names = site_names(user, tenant, counts)
    out = []
    for at, by_model in counts.items():
        if at is not None and at not in names:
            hidden = True
            continue
        out.append({
            "id": str(at) if at else None,
            "name": names[at] if at else "No site",
            "uses": [{"type": _noun(m, n), "count": n}
                     for m, n in sorted(by_model.items(), key=lambda x: (-x[1], str(x[0])))],
        })
    out.sort(key=lambda s: (s["id"] is None, s["name"].lower()))
    return {"total": sum(u["count"] for s in out for u in s["uses"]),
            "hidden": hidden, "sites": out}


def _noun(model, n: int) -> str:
    meta = model._meta
    return str(meta.verbose_name if n == 1 else meta.verbose_name_plural)


def elsewhere_message(entry, used: dict) -> str | None:
    """Why ``entry`` can't be made local, in one sentence; None when it can."""
    if not used["sites"] and not used["hidden"]:
        return None
    said = [f"{s['name']} ({', '.join(f'{u['count']} {u['type']}' for u in s['uses'])})"
            for s in used["sites"][:5]]
    if len(used["sites"]) > 5:
        said.append(f"{len(used['sites']) - 5} more sites")
    if used["hidden"]:
        said.append("objects you can't view")
    name = getattr(entry, "label", "") or entry.name
    return f"{name} is used elsewhere: {', '.join(said)}."


def names_elsewhere(entry, site, user, tenant) -> str | None:
    """Why ``entry`` can't live at ``site`` (None: be global) because of what
    it names itself: a platform's manufacturer, a type's tags. A site ``user``
    may not view is "another site"."""
    uses = uses_of(type(entry))
    if uses is None:
        return None
    target = _pk(site)
    entries = [getattr(entry, f, None) for f, _cat in uses.fks]
    for field in [f for f, _cat in uses.m2m] + (["tags"] if uses.tags else []):
        entries += list(getattr(entry, field).all())
    wrong = [e for e in entries if getattr(e, "owning_site_id", None) not in (None, target)]
    if not wrong:
        return None
    sites = site_names(user, tenant, {e.owning_site_id for e in wrong})
    named = ", ".join(f"{e.name} (local to {sites.get(e.owning_site_id, 'another site')})"
                      for e in wrong[:NAMED])
    return f"{entry.name} uses {named}."
