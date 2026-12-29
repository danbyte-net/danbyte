"""Explicit change-log writes for bulk operations.

Bulk endpoints use ``queryset.update()`` for one round-trip, which
**bypasses** model signals - so it would otherwise be invisible. A
``queryset.delete()`` does send ``post_delete`` for every row, so an audited
model logs its own deletes; :func:`log_bulk_delete` writes only the rows that
are not in the log yet. Call these helpers around the bulk op.

Usage:
    qs = self.get_queryset().filter(pk__in=ids)
    rows = list(qs)                 # snapshot OLD values before the write
    n = qs.update(**updates)
    log_bulk_update(rows, updates)

    rows = list(qs)                 # snapshot before delete
    qs.delete()
    log_bulk_delete(rows)
"""
from __future__ import annotations

from django.dispatch import Signal

from . import access, bookkeeping
from .context import current_cause, current_request_id, current_user, current_via
from .models import ChangeAction, ChangeLogEntry
from .signals import _actor, _diff, _ser


def _entry(instance, action, changes, user, rid):
    from .site_capture import entry_site_id

    # An Outpost acting through its token is no Django user: named, no FK.
    actor, actor_name = _actor(user)
    return ChangeLogEntry(
        tenant_id=getattr(instance, "tenant_id", None),
        user=actor,
        user_name=actor_name,
        action=action,
        object_type=instance._meta.label_lower,
        object_label=instance._meta.verbose_name.title(),
        object_id=str(instance.pk),
        object_repr=str(instance)[:255],
        object_site_id=entry_site_id(instance),
        changes=changes,
        request_id=rid,
        # Without a person it is a rule or a job, whoever's request set it off.
        via=(current_via() if user is not None else "") or "system",
        cause=current_cause(),
    )


#: Sent by :func:`log_bulk_update` after its entries, ``sender`` the rows'
#: model, with ``rows`` (the values from before the write), ``updates`` and
#: ``per_row`` - what a ``queryset.update()`` changed, for the derived data
#: that follows it (the stored list summaries, api.summary_hooks).
bulk_updated = Signal()


def log_bulk_update(rows, updates: dict, per_row: dict | None = None) -> None:
    """One UPDATE entry per row whose value actually changed. ``updates`` keys
    are model attnames (``status``, ``vrf_id``, …) as passed to ``.update()``.
    ``per_row`` adds what differs per row (``{pk: {attname: value}}``) - a
    merged ``custom_fields``, a group dropped by a cluster move - to that
    row's one entry. ``rows`` hold the values from before the write."""
    rows = list(rows)
    if rows and access.covers(type(rows[0])):
        access.bulk_update(rows, updates, per_row)
        bulk_updated.send(sender=type(rows[0]), rows=rows, updates=updates, per_row=per_row)
        return
    user = current_user()
    rid = current_request_id()
    entries = []
    for r in rows:
        # A relation is logged under its field name (``status``, not
        # ``status_id``), as the save signals log it, so the change log
        # resolves it to a name.
        names = {f.attname: f.name for f in r._meta.concrete_fields}
        changes = {}
        extra = (per_row or {}).get(r.pk) or {}
        for k, v in {**updates, **extra}.items():
            old = _ser(getattr(r, k, None))
            new = _ser(v)
            if old != new:
                changes[names.get(k, k)] = _diff(r, k, old, new)
        label = r._meta.label_lower
        changes, routine = bookkeeping.split(label, changes)
        if changes:
            entries.append(_entry(r, ChangeAction.UPDATE,
                                  bookkeeping.fit_changes(label, changes), user, rid))
        if routine and bookkeeping.everything():
            entry = _entry(r, ChangeAction.UPDATE,
                           bookkeeping.fit_changes(label, routine, routine=True), user, rid)
            entry.routine = True
            entries.append(entry)
    if entries:
        ChangeLogEntry.objects.bulk_create(entries)
    if rows:
        bulk_updated.send(sender=type(rows[0]), rows=rows, updates=updates, per_row=per_row)


def log_bulk_delete(rows) -> None:
    """One DELETE entry per removed row - unless the audit signals already
    wrote it: a queryset ``delete()`` sends ``post_delete`` for every row of
    an audited model, so those are in the log once already."""
    from datetime import timedelta

    from django.utils import timezone

    rows = list(rows)
    if not rows or access.covers(type(rows[0])):
        return  # the access signals wrote them (audit.access)
    user = current_user()
    rid = current_request_id()
    logged = ChangeLogEntry.objects.filter(
        action=ChangeAction.DELETE, object_id__in=[str(r.pk) for r in rows]
    )
    logged = (logged.filter(request_id=rid) if rid
              else logged.filter(timestamp__gte=timezone.now() - timedelta(minutes=1)))
    done = set(logged.values_list("object_type", "object_id"))
    entries = [
        _entry(r, ChangeAction.DELETE, {}, user, rid)
        for r in rows if (r._meta.label_lower, str(r.pk)) not in done
    ]
    if entries:
        ChangeLogEntry.objects.bulk_create(entries)


_TEMPLATE_RELATIONS = (
    ("interfaces", "interface_templates"),
    ("console_ports", "console_port_templates"),
    ("console_server_ports", "console_server_port_templates"),
    ("aux_ports", "aux_port_templates"),
    ("antennas", "antenna_templates"),
    ("power_ports", "power_port_templates"),
    ("power_outlets", "power_outlet_templates"),
    ("cooling_outflows", "cooling_outflow_templates"),
    ("cooling_intakes", "cooling_intake_templates"),
    ("rear_ports", "rear_port_templates"),
    ("front_ports", "front_port_templates"),
    ("module_bays", "module_bay_templates"),
    ("device_bays", "device_bay_templates"),
    ("inventory_items", "inventory_item_templates"),
)


def log_device_type_deletes(types) -> None:
    """One DELETE entry per device type, its field snapshot carrying the
    component templates it had (names per kind) - what the type contained,
    without a row per template. The caller deletes with the audit suspended."""
    from .signals import _field_dict

    user = current_user()
    rid = current_request_id()
    entries = []
    for dt in types:
        templates = {}
        for key, rel in _TEMPLATE_RELATIONS:
            manager = getattr(dt, rel, None)
            if manager is None:
                continue
            names = list(manager.order_by("name").values_list("name", flat=True))
            if names:
                templates[key] = names
        pre = _field_dict(dt)
        pre["templates"] = templates
        entry = _entry(dt, ChangeAction.DELETE, {}, user, rid)
        entry.pre_change = pre
        entries.append(entry)
    if entries:
        ChangeLogEntry.objects.bulk_create(entries)


def log_tag_change(instance, added=(), removed=()) -> None:
    """Record a tag add/remove on one object (m2m doesn't fire save signals)."""
    if not added and not removed:
        return
    user = current_user()
    changes = {
        "tags": {"old": sorted(removed) or None, "new": sorted(added) or None}
    }
    _entry(instance, ChangeAction.UPDATE, changes, user, current_request_id()).save()


def log_field_change(instance, name: str, old, new) -> None:
    """Record a change to something that is no column of the row, such as a list of
    related objects by name."""
    if old != new:
        _entry(instance, ChangeAction.UPDATE, {name: {"old": old or None, "new": new or None}},
               current_user(), current_request_id()).save()


def _by_rule(added, removed, rules) -> str:
    """``gaming added by rule Steam``."""
    said = [f"{', '.join(sorted(names))} {verb}"
            for names, verb in ((removed, "removed"), (added, "added")) if names]
    return (f"{', '.join(said)} by {'rule' if len(rules) == 1 else 'rules'} "
            f"{', '.join(sorted(rules))}")


def log_automatic_tags(changes) -> None:
    """Record what rules did to tags, one entry per object: ``[(object, added, removed,
    rule names)]``. Nobody's name stands on it, the rule's does."""
    ChangeLogEntry.objects.bulk_create([
        _entry(obj, ChangeAction.UPDATE, {
            "tags": {"old": sorted(removed) or None, "new": sorted(added) or None},
            "automatic_tags": _by_rule(added, removed, rules),
        }, None, current_request_id())
        for obj, added, removed, rules in changes
    ], batch_size=1000)


def log_tag_merge(moved, dropped, source_name: str, target_name: str) -> None:
    """One UPDATE entry per object a tag merge touched, shaped like
    :func:`log_tag_change`: ``moved`` objects swapped ``source`` for
    ``target``; ``dropped`` ones already carried ``target`` and only lost
    ``source``."""
    user = current_user()
    rid = current_request_id()
    entries = [
        _entry(obj, ChangeAction.UPDATE,
               {"tags": {"old": [source_name], "new": [target_name]}}, user, rid)
        for obj in moved
    ] + [
        _entry(obj, ChangeAction.UPDATE,
               {"tags": {"old": [source_name], "new": None}}, user, rid)
        for obj in dropped
    ]
    if entries:
        ChangeLogEntry.objects.bulk_create(entries)


def log_rail_change(instance, old, new, key="rails") -> None:
    """Record a change to a cabinet's or cabinet type's DIN rails. They are
    written as a set through their parent, so the change lands on its entry;
    ``old`` / ``new`` are one line per rail (``api.din.summaries``). A cable
    type's "Sold in" rows are logged the same way, under ``key``."""
    if old == new:
        return
    changes = {key: {"old": list(old) or None, "new": list(new) or None}}
    _entry(instance, ChangeAction.UPDATE, changes, current_user(), current_request_id()).save()


def log_io_device_changes(changes) -> None:
    """Record I/O devices added to, changed in or taken out of their I/O
    systems, on each system's own entry: it is at the system's site, who may
    read the system reads it, and it outlives the device. ``changes`` are
    ``(io_system, old, new)``, ``old`` and ``new`` an ``api.io_systems.
    summary`` or None for not there."""
    from api.io_systems import history_diff

    user, rid = current_user(), current_request_id()
    entries = [
        _entry(system, ChangeAction.UPDATE, {"devices": history_diff(old, new)}, user, rid)
        for system, old, new in changes if old != new
    ]
    if entries:
        ChangeLogEntry.objects.bulk_create(entries)


def apply_and_log_bulk_tags(
    qs, add_tag_ids, remove_tag_ids, tenant=None, request=None
) -> None:
    """Resolve tag ids → Tag rows, apply add/remove across ``qs``, and record
    one changelog entry per object whose tag set actually changed.

    Two things the naive per-object ``tags.add(*ids)`` loop got wrong: taggit's
    ``add()``/``remove()`` take Tag instances or *names*, never pks (raw ids
    raise ValueError on add and silently no-op on remove), and m2m operations
    fire no save signals, so the changes never reached the change log.

    Pass ``tenant`` so foreign-tenant tag ids are silently dropped - tags are
    tenant-scoped now, and this raw path bypasses the serializer's scoped
    field (legacy NULL-tenant tags stay attachable).

    Pass ``request`` as well and ``add_tag_ids`` is checked as the
    ``tag_ids`` field checks it: an id that is not a tag the request may use
    (another tenant's, another site's local tag, not an id at all) is a 400
    on ``add_tag_ids`` instead of being dropped (#456)."""
    if not add_tag_ids and not remove_tag_ids:
        return
    from django.db.models import Q

    from core.models import Tag
    from core.tags import TAGS, tags_of

    if request is not None and add_tag_ids:
        from api.serializers import resolve_tag_ids

        add = list(dict.fromkeys(resolve_tag_ids(request, add_tag_ids, "add_tag_ids")))
        add_tag_ids = []
    else:
        add = None

    def _ids(raw):
        # Tag ids are integers; anything else names no tag here (and would
        # make the id lookup raise).
        if not isinstance(raw, (list, tuple)):
            return []
        return [
            int(i) for i in raw
            if not isinstance(i, bool)
            and (isinstance(i, int) or (isinstance(i, str) and i.strip().isdecimal()))
        ]

    add_tag_ids, remove_tag_ids = _ids(add_tag_ids), _ids(remove_tag_ids)
    tag_qs = Tag.objects.filter(id__in={*add_tag_ids, *remove_tag_ids})
    if tenant is not None:
        tag_qs = tag_qs.filter(Q(tenant=tenant) | Q(tenant__isnull=True))
    tags = {t.id: t for t in tag_qs}
    if add is None:
        add = [tags[i] for i in add_tag_ids if i in tags]
    remove = [tags[i] for i in remove_tag_ids if i in tags]
    for obj in qs.prefetch_related(TAGS):
        current = {t.id for t in tags_of(obj)}
        added = [t.name for t in add if t.id not in current]
        removed = [t.name for t in remove if t.id in current]
        if add:
            obj.tags.add(*add)
        if removed:
            obj.tags.remove(*removed)
        log_tag_change(obj, added=added, removed=removed)
