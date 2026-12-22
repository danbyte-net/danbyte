"""What hangs on a set of objects: the rows that go when they go, and the rows
that only point at them.

Django's own collector answers that for one delete, at some twenty queries an
object, and says neither which object a row hangs on nor how. This walks the
same foreign keys for all of them together, a query per link and level, and
keeps both. It reads ids only and changes nothing.
"""
from __future__ import annotations

from collections import defaultdict
from functools import cache

from django.apps import apps
from django.contrib.contenttypes.models import ContentType
from django.db.models import CASCADE, DO_NOTHING
from django.db.models.deletion import get_candidate_relations_to_delete

from auth_api.object_types import is_registered

#: What can hang on an object by its type and id, without a foreign key.
ATTACHED = ("api.document", "api.contactassignment", "api.imageattachment",
            "monitoring.certificateassignment")

_CHUNK = 5000


def key_of(model, pk) -> tuple[str, str]:
    """An object, however its id is stored."""
    from .change_sets import counts_ids, id_in

    return model._meta.label_lower, str(id_in(model, pk) if counts_ids(model) else pk)


@cache
def _links(model) -> list:
    """``(model that points here, its field, whether it goes along)``."""
    return [(r.related_model, r.field, r.field.remote_field.on_delete is CASCADE)
            for r in get_candidate_relations_to_delete(model._meta)
            if r.field.remote_field.on_delete is not DO_NOTHING]


@cache
def _person(model):
    """``(model a person knows, the column with its id)`` for rows of
    ``model``: the cable for its end, the port for a VLAN on it. None when
    there is none, ``"generic"`` when the row says its type itself."""
    label = model._meta.label_lower
    if label == "core.taggeditem":
        return "generic"
    if label == "api.cabletermination":
        return apps.get_model("api.cable"), "cable_id"
    if model._meta.auto_created:
        owner = model._meta.auto_created
        f = next(f for f in model._meta.concrete_fields
                 if f.is_relation and f.related_model is owner)
        return (owner, f.attname) if is_registered(owner._meta.model_name) else None
    return (model, model._meta.pk.attname) if is_registered(model._meta.model_name) else None


@cache
def _worth_reading(model, seen=()) -> bool:
    """Whether rows of ``model`` lead to anything a person knows. Check
    results, by the million, do not."""
    if _person(model) is not None:
        return True
    return any(_person(m) is not None or cascades and m not in seen
               and _worth_reading(m, (*seen, model))
               for m, _f, cascades in _links(model))


class Hanging:
    """``roots`` is ``{name: [(model, id), …]}``: per object its own row and
    the rows that count as part of it."""

    def __init__(self, roots):
        #: {name: keys of what goes with it or points at it}
        self.users: dict = defaultdict(set)
        #: {name: keys of what goes with it}
        self.parts: dict = defaultdict(set)
        #: {name: keys of the addresses on it}
        self.addresses: dict = defaultdict(set)
        #: {key: names of the objects it is a part of}. An object that is a
        #: root itself is a part of nothing else, nor is what hangs on it.
        self.owners: dict = defaultdict(set)
        self._own = {key_of(*rows[0]) for rows in roots.values() if rows}
        #: {(model, id): (names it hangs on, names it is a part of)}
        self._seen: dict = {}
        level = defaultdict(set)
        for name, rows in roots.items():
            for i, (model, pk) in enumerate(rows):
                key = key_of(model, pk)
                own = i == 0 or key not in self._own
                self._reach(level, model, pk, {name}, {name} if own else set())
                if own:
                    self.owners[key].add(name)
        while level:
            level = self._next(level)
        self._attached()

    def _reach(self, level, model, pk, names, own) -> None:
        had = self._seen.setdefault((model, pk), (set(), set()))
        if not (names <= had[0] and own <= had[1]):
            had[0].update(names)
            had[1].update(own)
            level[model].add(pk)

    def _next(self, level) -> dict:
        found = defaultdict(set)
        for model, pks in level.items():
            pks = list(pks)
            for of, field, goes in _links(model):
                if not _worth_reading(of):
                    continue
                known = _person(of)
                who = ("content_type_id", "object_id") if known == "generic" else (
                    (known[1],) if known else ())
                for i in range(0, len(pks), _CHUNK):
                    rows = of._base_manager.filter(
                        **{f"{field.name}__in": pks[i:i + _CHUNK]}).values_list(
                            "pk", field.attname, *who)
                    for pk, target, *ids in rows:
                        self._row(found, of, field, goes, known, pk, (model, target), ids)
        return found

    def _row(self, found, of, field, goes, known, pk, target, ids) -> None:
        names, own = self._seen[target]
        key = None
        if known == "generic":
            model = ContentType.objects.get_for_id(ids[0]).model_class()
            if model is not None and is_registered(model._meta.model_name):
                key = key_of(model, model._meta.pk.to_python(ids[1]))
        elif known and ids[0] is not None:
            key = key_of(known[0], ids[0])
        if key is not None:
            for name in names:
                self.users[name].add(key)
        if goes:
            mine = own if key_of(of, pk) not in self._own else set()
            self._reach(found, of, pk, names, mine)
            if key is not None and known[0] is of:
                for name in names:
                    self.parts[name].add(key)
                if key not in self._own:
                    self.owners[key] |= mine
        elif of._meta.label_lower == "api.ipaddress" and field.name.startswith("assigned_"):
            for name in own:
                self.addresses[name].add(key)

    def _attached(self) -> None:
        by_id = {pk: held for (_m, pk), held in self._seen.items() if hasattr(pk, "hex")}
        ids = list(by_id)
        for label in ATTACHED:
            model = apps.get_model(label)
            if _person(model) is None:
                continue
            for i in range(0, len(ids), _CHUNK):
                for pk, at in model._base_manager.filter(
                        object_id__in=ids[i:i + _CHUNK]).values_list("pk", "object_id"):
                    names, own = by_id[at]
                    key = key_of(model, pk)
                    for name in names:
                        self.users[name].add(key)
                    if key not in self._own:
                        self.owners[key] |= own
