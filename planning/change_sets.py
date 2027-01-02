"""Change sets: changes prepared together, reviewed, and put live at once (#582).

Everything here runs the ordinary write of the ordinary page
(:mod:`api.object_writes`) inside a transaction. What happens to the
transaction is the only difference between the three uses:

* **Adding** a change runs it, together with the changes of the set it builds
  on, and rolls back. The person gets the answer the live page would have
  given, and the set learns the new object's name, its ports and what differs.
* **Review** runs the whole set, reports every error and conflict it meets,
  and rolls back.
* **Merge** runs the whole set and commits, unless anything at all is wrong.

New objects keep the id they got when they were added (:mod:`core.reserved_ids`),
so later changes can point at them. Webhooks and search updates are queued on
commit, so a rolled-back run sends nothing.
"""
from __future__ import annotations

import hashlib
import json
import re
import time
import uuid
from contextlib import contextmanager, nullcontext
from decimal import Decimal, InvalidOperation
from functools import cache

from django.core.exceptions import ValidationError as DjangoValidationError
from django.db import IntegrityError, OperationalError, connection, transaction
from django.db.models import F, ForeignKey, IntegerField
from django.db.models.deletion import Collector, ProtectedError, RestrictedError
from django.utils import timezone
from rest_framework.exceptions import NotFound, PermissionDenied, ValidationError
from rest_framework.relations import ManyRelatedField, PrimaryKeyRelatedField
from rest_framework.serializers import ListSerializer

from api import search_index
from api.field_labels import type_names
from api.object_writes import (
    CREATE,
    DELETE,
    UPDATE,
    request_for,
    view_for,
    viewset_for,
    write_response,
)
from audit.context import cause, suspended
from audit.site_capture import entry_site_id
from auth_api import rbac
from auth_api.people_scope import as_stored
from compliance import whatif
from compliance.models import CONNECTION_CHECKS
from compliance.runs import request_run
from compliance.whatif import safely
from core import batch_memo, numbers, trial
from core.reserved_ids import reserve
from core.trial import inside_only

from . import affected, approval, approval_rules, looking, undo
from .change_set_access import SLUG
from .change_set_types import TAKEN, refuse_server, why_not
from .diffing import (
    _ABSENT,
    _display_of,
    _label_of,
    _model_field,
    _normalise,
    current_write_value,
    json_safe,
    strip_secrets,
)
from .models import (
    ChangeSet,
    ChangeSetEvent,
    ChangeSetState,
    PlannedChange,
    PlannedChangeKind,
    PlannedChangeState,
)
from .planned_changes import lock_target, model_for_label
from .signals import change_set_merged

#: The object types a set takes (:mod:`planning.change_set_types`).
COLLECTABLE: frozenset[str] = TAKEN

#: Changes one set may hold, and how long a run may take: it answers a web
#: request, which the server ends after a minute.
MAX_CHANGES = 1000
RUN_SECONDS = 45

#: How long a write waits for a row somebody else is saving.
LOCK_TIMEOUT = "5s"


#: How the change log names what proposed a set.
PROPOSED_THROUGH = {"token": "the API token ", "script": "the script ", "assistant": "the "}


class Busy(Exception):
    """A row this run needs is held by another save."""


class TooLong(Exception):
    """The run went over RUN_SECONDS and was undone."""


class NotReviewed(Exception):
    """The merge asked for is not the one that was reviewed."""


class NotApproved(Exception):
    """The tenant asks for a second person, and nobody approved this."""


class OutsideWindow(Exception):
    """It is approved for a planned time, and that is not now."""


class ApprovalOutdated(Exception):
    """Live data moved, so the set comes out differently from what was
    approved. The approval is withdrawn."""


class _Rollback(Exception):
    pass


# ─── Small helpers ───────────────────────────────────────────────────────────

def _in_text(name: str) -> str:
    """A type's name inside a sentence: ``interfaces``, but ``IP addresses``."""
    return name if name[1:2].isupper() else name[:1].lower() + name[1:]


def label_of_type(object_type: str) -> str:
    model = model_for_label(object_type)
    return object_type if model is None else type_names(model)[0]


def many_of_type(object_type: str) -> str:
    """"cables", for a count of them in a sentence."""
    model = model_for_label(object_type)
    return _in_text(type_names(model)[1]) if model is not None else "objects"


def errors_of(exc, name: str = "", model=None) -> list[str]:
    """Any refusal of a write as plain lines, fields by their label."""
    from blueprints.engine import _flatten

    if isinstance(exc, (ValidationError, PermissionDenied)):
        lines = _flatten(exc.detail) or [str(exc)]
    elif isinstance(exc, DjangoValidationError):
        lines = _flatten(getattr(exc, "message_dict", None) or exc.messages)
    elif isinstance(exc, (ProtectedError, RestrictedError)):
        rows = getattr(exc, "protected_objects", None) or exc.restricted_objects
        lines = ["Still used by " + ", ".join(
            f"{c['count']} {c['label']}" for c in _counts(rows)) + "."]
    elif isinstance(exc, IntegrityError):
        text = str(exc).lower()
        lines = [f"{name or 'It'} already exists." if "unique" in text or "uniq_" in text
                 else "The database refused it: something it needs is missing or in use."]
    else:  # pragma: no cover - callers catch only the above
        lines = [str(exc)]
    out = []
    for line in lines:
        key, _, rest = line.partition(": ")
        if "must make a unique set" in line:
            line = f"{name or 'It'} already exists here."
        elif model is not None and rest and re.fullmatch(r"[a-z_]+", key):
            line = f"{_label(model, key)}: {rest}"
        out.append(line)
    return out


_REFUSED = (ValidationError, PermissionDenied, DjangoValidationError, IntegrityError)


def _ids_in(value, out: set[str]) -> set[str]:
    """Every id-shaped string inside a payload."""
    if isinstance(value, dict):
        for v in value.values():
            _ids_in(v, out)
    elif isinstance(value, (list, tuple)):
        for v in value:
            _ids_in(v, out)
    elif isinstance(value, uuid.UUID):
        out.add(str(value))
    elif isinstance(value, str) and len(value) == 36:
        out.add(value.lower())
    return out


def counts_ids(model) -> bool:
    """Tags are numbered; everything else a set takes has a UUID."""
    return isinstance(model._meta.pk, IntegerField)


def id_in(model, pk) -> uuid.UUID:
    """``pk`` as a set keeps it: a UUID, a numbered row's number inside one."""
    return uuid.UUID(int=int(pk)) if counts_ids(model) else uuid.UUID(str(pk))


def pk_in(model, object_id):
    """The id the table knows, from what :func:`id_in` made of it."""
    object_id = uuid.UUID(str(object_id))
    return object_id.int if model is not None and counts_ids(model) else object_id


def new_id(model) -> uuid.UUID:
    if not counts_ids(model):
        return uuid.uuid4()
    # Taken from the table's own counter, which never goes back: no live save
    # can get this number before the merge.
    with connection.cursor() as cur:
        cur.execute("SELECT nextval(pg_get_serial_sequence(%s, %s))",
                    [model._meta.db_table, model._meta.pk.column])
        return uuid.UUID(int=cur.fetchone()[0])


def _points_at(model, payload) -> set[str]:
    """The ids in a payload, numbered ones included, and the custom fields it
    fills in by their key."""
    out = _ids_in(payload, set())
    for key, value in (payload or {}).items():
        if key == "custom_fields" and isinstance(value, dict):
            out |= {f"cf:{name}" for name in value}
        elif model is not None and key.endswith(("_id", "_ids")) and value:
            related = getattr(_model_field(model, key), "related_model", None)
            if related is not None and counts_ids(related):
                out |= {str(id_in(related, v))
                        for v in (value if isinstance(value, list) else [value])
                        if str(v).isdecimal()}
    return out


def made_ids(pc) -> set[str]:
    """The ids ``pc`` brings into being: its object's and those of the parts
    that come with it."""
    if pc.kind not in PlannedChangeKind.born():
        return set()
    return {str(pc.object_id), *(r["id"] for r in (pc.made or {}).get("rows", []))}


class Graph:
    """Which change of a set needs which other: a rack its new site, a cable
    the switches whose ports it joins."""

    def __init__(self, changes):
        self.changes = list(changes)
        self.maker: dict[str, PlannedChange] = {}
        self._known: dict = {}
        for pc in self.changes:
            for i in made_ids(pc):
                self.maker[i] = pc
            if (pc.object_type == "customization.customfield"
                    and pc.kind == PlannedChangeKind.CREATE):
                self.maker[f"cf:{pc.payload.get('key')}"] = pc

    def needs(self, pc) -> list[PlannedChange]:
        # Kept per payload: ordering a large set asks for each change often.
        known = self._known.get(id(pc))
        if known is not None and known[0] is pc.payload:
            return known[1]
        ids = _points_at(model_for_label(pc.object_type), pc.payload)
        if pc.kind not in PlannedChangeKind.born() and pc.object_id:
            ids.add(str(pc.object_id))
        found = {self.maker[i].pk: self.maker[i] for i in ids if i in self.maker}
        found.pop(pc.pk, None)
        out = list(found.values())
        # With the change itself, so its id is not given to another object.
        self._known[id(pc)] = (pc.payload, out, pc)
        return out

    def closure(self, roots) -> list[PlannedChange]:
        """``roots`` and everything they build on, in order."""
        seen = {}
        todo = list(roots)
        while todo:
            pc = todo.pop()
            if pc.pk in seen:
                continue
            seen[pc.pk] = pc
            todo += self.needs(pc)
        return self.ordered(seen.values())

    def ordered(self, changes=None) -> list[PlannedChange]:
        """By position, but never before something it needs."""
        def place(c):
            return (c.position or 0, str(c.pk))

        todo = sorted(self.changes if changes is None else changes, key=place)
        inside = {c.pk for c in todo}
        out, seen = [], set()
        for first in todo:
            # Depth first without recursion: what a change needs, then itself.
            # In a loop the write says what is missing.
            stack = [(first, False)]
            while stack:
                pc, ready = stack.pop()
                if ready:
                    out.append(pc)
                elif pc.pk not in seen:
                    seen.add(pc.pk)
                    stack.append((pc, True))
                    stack += [(n, False) for n in sorted(self.needs(pc), key=place, reverse=True)
                              if n.pk in inside and n.pk not in seen]
        return out


# ─── Values: what differs, and whether live moved ────────────────────────────

_ENDS = ("a", "b")


def _live(obj, key):
    """The live value behind a write key, as the write takes it."""
    if obj._meta.label_lower == "api.cable" and key in _ENDS:
        from api.serializers import _point_kind, _point_of

        return sorted(
            ({"kind": _point_kind(t), "id": str(_point_of(t).pk)}
             for t in obj.terminations.filter(end=key.upper())),
            key=lambda e: (e["kind"], e["id"]))
    f = _write_field(type(obj), key)
    if isinstance(f, ListSerializer):
        rows = getattr(obj, f.source)
        # Rows of their own, or kept as they are written.
        return ([_row_written(f.child, row) for row in rows.all()]
                if hasattr(rows, "all") else json_safe(rows))
    if isinstance(f, ManyRelatedField) and _model_field(type(obj), key) is None:
        # Written under another name than the link has: community_ids.
        return sorted(str(pk) for pk in getattr(obj, f.source).values_list("pk", flat=True))
    return current_write_value(obj, key)


@cache
def _write_fields(model) -> dict:
    viewset = viewset_for(model)
    return dict(undo.form_of(viewset)().fields) if viewset is not None else {}


def _write_field(model, key):
    return _write_fields(model).get(key)


def _row_written(child, row) -> dict:
    """One row of a list that is written with its object, an application in a
    group, as the form sends it."""
    out = {}
    for name, f in child.fields.items():
        if f.read_only:
            continue
        if isinstance(f, PrimaryKeyRelatedField):
            pk = getattr(row, f"{f.source}_id", None)
            out[name] = str(pk) if pk is not None else None
        elif hasattr(row, f.source):
            out[name] = json_safe(getattr(row, f.source))
    return out


def _same(live, new) -> bool:
    if isinstance(new, list) and new and isinstance(new[0], dict) and isinstance(live, list):
        def flat(rows):
            # A form may leave out what is empty.
            return sorted(json.dumps(
                {k: v for k, v in json_safe(r).items() if v not in (None, "", False, [], {})}
                if isinstance(r, dict) else json_safe(r), sort_keys=True) for r in rows)
        return flat(live) == flat(new)
    if _normalise(json_safe(live)) == _normalise(json_safe(new)):
        return True
    if live in (None, "") and new in (None, ""):
        return True
    if isinstance(live, (bool, list, dict)) or isinstance(new, (bool, list, dict)):
        return False
    try:
        return Decimal(str(live)) == Decimal(str(new))
    except (InvalidOperation, ValueError):
        return False


def _show(model, key, value) -> str:
    """A person's words for one value: names, not ids."""
    if value in (None, "", [], {}):
        return ""
    if model._meta.label_lower == "api.cable" and key in _ENDS:
        from api.serializers import CableSerializer

        names = []
        for end in value:
            point_model = CableSerializer._POINT_MODELS.get(end.get("kind"))
            obj = point_model and point_model.objects.filter(pk=end.get("id")).first()
            device = getattr(obj, "device", None)
            names.append(f"{device.name} {obj.name}" if device is not None
                         else str(obj or "a removed port"))
        return ", ".join(names)
    written = _write_field(model, key)
    if isinstance(written, ListSerializer) and isinstance(value, list):
        return ", ".join(_row_text(written.child, r) for r in value)
    field = _model_field(model, key)
    if field is None and isinstance(written, ManyRelatedField):
        field = getattr(model, written.source).field
        return ", ".join(name_of(o) for o in field.related_model._base_manager.filter(
            pk__in=value))
    if isinstance(field, ForeignKey):
        obj = field.related_model._base_manager.filter(pk=value).first()
        return name_of(obj) if obj is not None else "a removed object"
    return _display_of(model, key, value)


def _row_text(child, row) -> str:
    """A row written with its object in words: "nginx 1.24"."""
    said = []
    for name, value in (row.items() if isinstance(row, dict) else ()):
        f = child.fields.get(name)
        if f is None or f.read_only or value in (None, "", False, [], {}):
            continue
        if isinstance(f, PrimaryKeyRelatedField):
            obj = f.queryset.model._base_manager.filter(pk=value).first()
            value = name_of(obj) if obj is not None else "a removed object"
        said.append(str(value))
    return " ".join(said) or "a row"


def _label(model, key) -> str:
    if model._meta.label_lower == "api.cable" and key in _ENDS:
        return f"{key.upper()} side"
    return _label_of(model, key)


def _cf_label(tenant, model, name) -> str:
    from customization.models import CustomField

    cf = CustomField.objects.filter(tenant=tenant, key=name).first()
    return cf.label if cf is not None and cf.label else name.replace("_", " ").capitalize()


def _row(field, label, before, after) -> dict:
    return {"field": field, "label": label, "from": before, "to": after}


def _check_secrets(model, payload) -> dict:
    """``payload`` without blank credentials; a filled one is refused. What a
    set holds is readable by everyone who may see the set."""
    kept = strip_secrets(model, payload)
    filled = [k for k, v in payload.items() if k not in kept and v not in (None, "")]
    if filled:
        raise ValidationError(
            {k: "A password or key can't go into a change set. Set it after the merge."
             for k in filled})
    return kept


def diff_live(obj, payload, serializer) -> tuple[dict, dict]:
    """``(changed, before)`` of an edit of ``obj``: only what differs from the
    live value. Custom fields are compared one by one."""
    payload = as_stored(obj, payload)
    readable = None
    changed, before = {}, {}
    fields = serializer.fields
    for key, new in payload.items():
        if key == "custom_fields" and isinstance(new, dict):
            live = getattr(obj, "custom_fields", None) or {}
            diff = {k: v for k, v in new.items() if not _same(live.get(k), v)}
            if diff:
                changed[key] = diff
                before[key] = {k: json_safe(live.get(k)) for k in diff}
            continue
        if key in fields and fields[key].read_only:
            continue
        live = _live(obj, key)
        if live is _ABSENT:
            # No such attribute: a nested list the serializer writes, say. Its
            # own read of the same key is the live value, when it has one.
            if readable is None:
                readable = serializer.to_representation(obj)
            if key not in readable:
                if key in fields and new not in (None, "", [], {}):
                    changed[key] = new
                continue
            live = readable[key]
        if _same(live, new):
            continue
        changed[key] = new
        before[key] = json_safe(live)
    return changed, before


def display_rows(tenant, model, payload, before=None) -> list[dict]:
    """The rows a person reads: ``[{field, label, from, to}]``. Without
    ``before`` it is a new object, and a value left empty is not shown."""
    # In the model's order: the payload column keeps none.
    order = {f.name: i for i, f in enumerate(model._meta.get_fields())}
    rows = []
    for key in sorted(payload, key=lambda k: order.get(
            getattr(_model_field(model, k), "name", ""), -1 if k in _ENDS else len(order))):
        value = payload[key]
        if key == "custom_fields" and isinstance(value, dict):
            was = (before or {}).get(key) or {}
            for name, v in value.items():
                if before is None and v in (None, "", [], {}):
                    continue
                rows.append(_row(f"custom_fields.{name}", _cf_label(tenant, model, name),
                                 _plain_text(was.get(name)), _plain_text(v)))
            continue
        if before is None and value in (None, "", [], {}, False):
            continue
        if before is None and key.endswith("_unit") and not payload.get(key[:-5]):
            continue  # metres of nothing
        rows.append(_row(key, _label(model, key),
                         _show(model, key, (before or {}).get(key)) if before else "",
                         _show(model, key, value)))
    return rows


def _plain_text(value) -> str:
    if value is None:
        return ""
    if isinstance(value, bool):
        return "Yes" if value else "No"
    if isinstance(value, (list, tuple)):
        return ", ".join(str(v) for v in value)
    return str(value)


def conflicts_of(obj, pc) -> list[dict]:
    """The fields whose live value is no longer the one this edit was made
    from, with the value as it was, as it is and as the set wants it."""
    model = type(obj)
    out = []
    for key, was in (pc.before or {}).items():
        if key == "custom_fields":
            live = getattr(obj, "custom_fields", None) or {}
            for name, old in (was or {}).items():
                if _same(live.get(name), old):
                    continue
                mine = (pc.payload.get(key) or {}).get(name)
                if _same(live.get(name), mine):
                    continue
                out.append({"field": f"custom_fields.{name}",
                            "label": _cf_label(pc.tenant, model, name),
                            "was": _plain_text(old), "live": _plain_text(live.get(name)),
                            "yours": _plain_text(mine)})
            continue
        live = _live(obj, key)
        if live is _ABSENT or _same(live, was) or _same(live, pc.payload.get(key)):
            continue
        out.append({"field": key, "label": _label(model, key),
                    "was": _show(model, key, was), "live": _show(model, key, json_safe(live)),
                    "yours": _show(model, key, pc.payload.get(key))})
    return out


def name_of(obj) -> str:
    """What to call an object in a list of changes."""
    if obj._meta.label_lower == "api.cable":
        if obj.label:
            return obj.label
        ends = [_show(type(obj), end, _live(obj, end)) for end in _ENDS]
        return " to ".join(e for e in ends if e) or str(obj)
    if obj._meta.label_lower == "api.vlan":
        return f"{obj.vlan_id} {obj.name}"
    for attr in ("cidr", "name", "model", "cid"):
        v = getattr(obj, attr, None)
        if v:
            return str(v)
    return str(obj)


# ─── Running changes ─────────────────────────────────────────────────────────

def _json(data):
    from rest_framework.utils.encoders import JSONEncoder

    return json.loads(json.dumps(data, cls=JSONEncoder))


class Run:
    """One pass over changes of a set, as ``user``. Always used inside a
    transaction; the caller decides whether it commits."""

    def __init__(self, tenant, user, outer=None):
        self.tenant = tenant
        self.user = user
        self.outer = outer

    def write(self, pc, *, answer=False):
        """``(object or None, response data, rows made along with it)``. The
        data only with ``answer``: a page's answer counts everything around the
        object, which takes longer than saving it."""
        model = model_for_label(pc.object_type)
        if model is None:
            raise ValidationError("This object type no longer exists.")
        obj = None if pc.kind == PlannedChangeKind.CREATE else model._base_manager.filter(
            pk=pk_in(model, pc.object_id)).first()
        # Before its viewset runs, which would talk to the server.
        refuse_server(pc.object_type, pc.payload, obj)
        if pc.kind == PlannedChangeKind.CREATE:
            with transaction.atomic(), reserve(
                    model, pk_in(model, pc.object_id), pc.object_id) as res:
                obj, data = write_response(self.tenant, self.user, model, CREATE,
                                           data=dict(pc.payload), outer=self.outer,
                                           answer=answer)
            return obj, data, res.made
        if pc.kind == PlannedChangeKind.DELETE:
            with transaction.atomic():
                write_response(self.tenant, self.user, model, DELETE,
                               pk=pk_in(model, pc.object_id), outer=self.outer)
            return None, None, []
        payload = dict(pc.payload)
        if isinstance(payload.get("custom_fields"), dict):
            # The object keeps its other custom fields: only ours change.
            payload["custom_fields"] = {
                **(getattr(obj, "custom_fields", None) or {}), **payload["custom_fields"]}
        with transaction.atomic(), reserve(None, pc.pk) as res:
            obj, data = write_response(self.tenant, self.user, model, UPDATE,
                                       data=payload, pk=pk_in(model, pc.object_id),
                                       outer=self.outer, answer=answer)
        return obj, data, res.made


@contextmanager
def _undone():
    """A transaction that is always rolled back (:func:`core.trial.undone`)."""
    try:
        with trial.undone():
            _limit_locks()
            yield
    except OperationalError as exc:
        raise Busy from exc


def _limit_locks():
    with connection.cursor() as cur:
        cur.execute(f"SET LOCAL lock_timeout = '{LOCK_TIMEOUT}'")


def _check_deferred():
    """Ask now what a commit would ask, and go on as before."""
    with connection.cursor() as cur:
        cur.execute("SET CONSTRAINTS ALL IMMEDIATE")
        cur.execute("SET CONSTRAINTS ALL DEFERRED")


def _counts(rows) -> list[dict]:
    """``rows`` counted by type, most first: ``[{"label": "interfaces", "count": 48}]``."""
    n: dict = {}
    for r in rows:
        n[type(r)] = n.get(type(r), 0) + 1
    return _counted(n)


def _counted(n: dict) -> list[dict]:
    out = [{"label": _in_text(type_names(m)[0 if v == 1 else 1]), "count": v}
           for m, v in n.items() if v]
    return sorted(out, key=lambda x: (-x["count"], x["label"]))


def _known(model) -> bool:
    from auth_api.object_types import is_registered

    return is_registered(model._meta.model_name)


def goes_with(obj) -> list[dict]:
    """What a delete of ``obj`` takes along, counted by type: only types
    people know (the ones permissions are given on)."""
    c = Collector(using="default", origin=obj)
    try:
        c.collect([obj])
    except (ProtectedError, RestrictedError):
        return []  # the delete itself says what is in the way
    n: dict = {}
    for model, rows in c.data.items():
        n[model] = n.get(model, 0) + len([r for r in rows if r.pk != obj.pk])
    for qs in c.fast_deletes:
        n[qs.model] = n.get(qs.model, 0) + qs.count()
    return _counted({m: v for m, v in n.items() if _known(m)})


# ─── Adding a change ─────────────────────────────────────────────────────────

def refuse_type(model) -> ValidationError | None:
    if model is None or model._meta.label_lower not in COLLECTABLE:
        why = why_not(model._meta.label_lower if model is not None else "")
        return ValidationError({
            "detail": f"{why}. Leave the change set to save this live.",
            "code": "change_set_refused",
        })
    return None


class Collected:
    """What one collected write answers."""

    def __init__(self, change, data):
        self.change = change
        self.data = data


def lock_open(change_set) -> ChangeSet:
    """The set locked, or a refusal when it takes no changes any more."""
    return still_open(ChangeSet.objects.select_for_update().filter(pk=change_set.pk).first())


def still_open(cs) -> ChangeSet:
    if cs is None:
        raise ValidationError("This change set no longer exists.")
    if cs.state not in ChangeSetState.live():
        raise ValidationError({
            "detail": f"{cs.name} is {cs.get_state_display().lower()} and takes no more changes.",
            "code": "change_set_not_open",
        })
    return cs


def _touch(cs, user):
    """``user`` added, edited or took out a change: the last review is history,
    and so is an approval, which they can't give themselves any more."""
    cs.revision += 1
    with suspended():
        cs.save(update_fields=["revision", "updated_at"])
        cs.editors.add(user)
    if cs.state != ChangeSetState.OPEN:
        approval.withdraw(cs, user)


@transaction.atomic
def collect(tenant, user, change_set, model, action, *, payload=None, pk=None, outer=None):
    """Put one write into the set instead of doing it. Runs it first, so it is
    refused here for the same reasons the live page refuses it."""
    cs = lock_open(change_set)
    problem = refuse_type(model)
    if problem is not None:
        raise problem
    changes = list(cs.changes())
    graph = Graph(changes)
    label = model._meta.label_lower
    run = Run(tenant, user, outer)
    if action == CREATE:
        if len(changes) >= MAX_CHANGES:
            raise ValidationError(f"A change set holds at most {MAX_CHANGES} changes.")
        pc = PlannedChange(
            tenant=tenant, change_set=cs, kind=PlannedChangeKind.CREATE, object_type=label,
            object_id=new_id(model), payload=json_safe(_check_secrets(model, dict(payload))),
            created_by=user, position=_next_position(changes))
        return _save_create(run, cs, graph, pc, model)

    try:
        pk = str(id_in(model, pk))
    except ValueError:
        raise NotFound from None
    maker = graph.maker.get(pk)
    own = next((c for c in changes if str(c.object_id) == pk and c.object_type == label
                and c.kind != PlannedChangeKind.CREATE), None)
    is_new = maker is not None and str(maker.object_id) == pk
    if action == DELETE:
        if is_new:
            remove(cs, graph, maker, user)
            return Collected(None, None)
        return _collect_delete(run, cs, graph, changes, model, pk, own)
    if own is not None and own.kind == PlannedChangeKind.DELETE:
        raise ValidationError(f"{own.title} is deleted in this change set. "
                              "Take the delete out first.")
    payload = json_safe(_check_secrets(model, dict(payload)))
    if is_new:
        # A value that can only be set once something later exists - the
        # primary address of a new device - is an edit after it, not part of
        # how it is made.
        late = {k for k, v in payload.items() if own is not None and k in own.payload
                or any(maker.pk in {c.pk for c in graph.closure([graph.maker[i]])}
                       for i in _ids_in(v, set()) if i in graph.maker)}
        now = {k: v for k, v in payload.items() if k not in late}
        got = None
        if any(k not in maker.payload or not _same(maker.payload[k], v) for k, v in now.items()):
            maker.payload = {**maker.payload, **now}
            got = _save_create(run, cs, graph, maker, model)
        if not late:
            if got is None:
                raise ValidationError({"detail": "Nothing changed.", "code": "nothing_changed"})
            return got
        payload = {k: payload[k] for k in late}
    if own is None and len(changes) >= MAX_CHANGES:
        raise ValidationError(f"A change set holds at most {MAX_CHANGES} changes.")
    return _collect_update(run, cs, graph, changes, model, pk, own, payload, maker)


def _next_position(changes) -> int:
    return max((c.position or 0 for c in changes), default=0) + 1


#: What an object is known by: two new ones with the same value may clash.
_KNOWN_BY = ("name", "slug", "cidr", "ip_address", "vlan_id", "asn", "cid", "model")


def _may_clash(graph, pc) -> list[PlannedChange]:
    """Other changes of the set that ``pc`` could collide with. They run too,
    so a name taken twice or a second cable on a port is refused when it is
    added, by the same check as live, and not first in the review."""
    if pc.object_type != "api.cable":
        def known(c):
            out = {(k, str(c.payload[k])) for k in _KNOWN_BY if c.payload.get(k)}
            if c.payload.get("rack_id") and c.payload.get("position"):
                out.add(("rack", f"{c.payload['rack_id']} {c.payload['position']}"))
            return out

        mine = known(pc)
        return [c for c in graph.changes if c.pk != pc.pk and c.object_type == pc.object_type
                and c.kind != PlannedChangeKind.DELETE and mine & known(c)]
    ports = _ids_in([pc.payload.get("a"), pc.payload.get("b")], set())
    return [c for c in graph.changes if c.pk != pc.pk and c.object_type == "api.cable"
            and ports & _ids_in([c.payload.get("a"), c.payload.get("b")], set())]


def _replay(run, changes):
    """Run what a change builds on. One that no longer works is named."""
    for dep in changes:
        try:
            run.write(dep)
        except _REFUSED as exc:
            raise ValidationError(
                f"This builds on {dep.title}, which no longer works: "
                f"{' '.join(errors_of(exc, dep.title))}") from exc


def _save_create(run, cs, graph, pc, model) -> Collected:
    got = _save_creates(run, cs, graph, [pc], model)[0]
    if isinstance(got, Exception):
        raise got
    return got


def _save_creates(run, cs, graph, new, model) -> list:
    """Run each of ``new`` on top of what it builds on, once, undo it all, and
    keep them in the set. Per change what was collected, or the refusal; one
    refusal keeps none of them."""
    ours = {pc.pk for pc in new}
    others = Graph([c for c in graph.changes if c.pk not in ours])
    need = others.closure([n for pc in new for n in others.needs(pc)])
    mine = {i for pc in new for i in made_ids(pc)}
    if any(mine & _ids_in(c.payload, set()) for c in need):
        raise ValidationError("This would make two changes wait for each other.")
    out: list = []
    with _undone():
        _replay(run, others.closure(
            [*need, *(c for pc in new for c in _may_clash(others, pc))]))
        for pc in new:
            try:
                obj, data, made = run.write(pc, answer=True)
                _check_deferred()
            except (ValidationError, PermissionDenied) as exc:
                out.append(exc)
                continue
            except IntegrityError as exc:
                out.append(ValidationError(errors_of(exc, str(pc.payload.get("name") or ""))))
                continue
            out.append(Collected(pc, _json(data)))
            pc.title = name_of(obj)[:120]
            pc.display = display_rows(run.tenant, model, pc.payload)
            pc.object_site_id = entry_site_id(obj)
            pc.made = {
                "rows": [{"type": r._meta.label_lower, "id": str(r.pk),
                          "name": str(getattr(r, "name", "") or getattr(r, "ip_address", ""))}
                         for r in made],
                "picker": _list_row(run, model, obj, "picker=1"),
                "row": _list_row(run, model, obj), "also": _counts(made)}
    if not any(isinstance(o, Exception) for o in out):
        with suspended():
            for pc in new:
                pc.save()
        _touch(cs, run.user)
    return out


@transaction.atomic
def collect_many(tenant, user, change_set, model, payloads, *, outer=None) -> list:
    """Several new objects of one type at once, all or none. Per payload what
    was collected, or the refusal."""
    cs = lock_open(change_set)
    problem = refuse_type(model)
    if problem is not None:
        raise problem
    changes = list(cs.changes())
    if len(changes) + len(payloads) > MAX_CHANGES:
        raise ValidationError(f"A change set holds at most {MAX_CHANGES} changes.")
    first = _next_position(changes)
    new = [PlannedChange(
        tenant=tenant, change_set=cs, kind=PlannedChangeKind.CREATE,
        object_type=model._meta.label_lower, object_id=new_id(model),
        payload=json_safe(_check_secrets(model, dict(payload))), created_by=user,
        position=first + i) for i, payload in enumerate(payloads)]
    return _save_creates(Run(tenant, user, outer), cs, Graph(changes), new, model)


def _list_row(run, model, obj, query="") -> dict:
    """The row this object's list has for it, so a form can offer it among the
    live ones: the whole row, or the short one of ``?picker=1``."""
    viewset = viewset_for(model)
    vs = view_for(viewset, "list", request_for(
        run.tenant, run.user, method="GET", outer=run.outer, query=query))
    rows = vs.get_queryset
    vs.get_queryset = lambda: rows().filter(pk=obj.pk)
    try:
        with transaction.atomic():
            data = vs.list(vs.request).data
    except Exception:  # noqa: BLE001 - the list then shows its name only
        data = None
    found = data.get("results") if isinstance(data, dict) else data
    if not found:
        return {"id": str(obj.pk), "name": name_of(obj)}
    return _json(found[0])


def _collect_update(run, cs, graph, changes, model, pk, own, payload, maker) -> Collected:
    pc = own or PlannedChange(
        tenant=run.tenant, change_set=cs, kind=PlannedChangeKind.UPDATE,
        object_type=model._meta.label_lower, object_id=uuid.UUID(pk), created_by=run.user,
        payload={}, before={}, position=_next_position(changes))
    others = Graph([c for c in graph.changes if c.pk != pc.pk])
    out = {}
    # What the submitted values point at, besides what the edit already did.
    asked = PlannedChange(pk=pc.pk, kind=pc.kind, object_type=pc.object_type,
                          object_id=pc.object_id, payload=payload)
    with _undone():
        _replay(run, others.closure([
            *others.needs(pc), *others.needs(asked), *_may_clash(others, asked)]))
        obj = _viewable(run, model, pk)
        vs = view_for(viewset_for(model), UPDATE, request_for(
            run.tenant, run.user, method="PATCH", outer=run.outer), pk=pk_in(model, pk))
        changed, before = diff_live(obj, payload, vs.get_serializer(obj))
        merged, was = _merge_edit(pc, changed, before,
                                  payload if maker is not None else None)
        emptied = not merged and maker is not None and own is not None
        if not merged and not emptied:
            raise ValidationError({"detail": "Nothing changed.", "code": "nothing_changed"})
        pc.payload, pc.before = json_safe(merged), {} if maker is not None else was
        out["display"] = display_rows(run.tenant, model, pc.payload, was) + _left_out(pc)
        saved, data, _made = run.write(pc, answer=True)
        try:
            _check_deferred()
        except IntegrityError as exc:
            raise ValidationError(errors_of(exc, name_of(obj))) from exc
        out.update(data=_json(data), title=name_of(saved)[:120],
                   site=entry_site_id(saved))
    if emptied:
        with suspended():
            own.delete()
        _touch(cs, run.user)
        return Collected(maker, out["data"])
    pc.title, pc.display, pc.object_site_id = out["title"], out["display"], out["site"]
    with suspended():
        pc.save()
    _touch(cs, run.user)
    return Collected(pc, out["data"])


def _left_out(pc) -> list[dict]:
    """The rows saying a secret was taken out of this change (migration 0016).
    No payload key stands behind them, so a display worked out again would
    lose them."""
    return [d for d in pc.display or [] if d.get("left_out")]


def _merge_edit(pc, changed, before, submitted=None) -> tuple[dict, dict]:
    """A second edit of the same object on top of the first. A form shows live
    values, so a field it sends back unchanged was not touched: what the set
    already holds for it stays. Taking a field out is done on the set's page.
    Forms of an object the set makes show the set's values, so there a field
    in ``submitted`` that is back at its first value is taken out."""
    payload, was = dict(pc.payload or {}), dict(pc.before or {})
    for key in submitted or ():
        if key not in changed:
            payload.pop(key, None)
            was.pop(key, None)
    for key, value in changed.items():
        if key == "custom_fields":
            payload[key] = {**(payload.get(key) or {}), **value}
            was[key] = {**(was.get(key) or {}), **before.get(key, {})}
        else:
            payload[key] = value
            if key in before:
                was[key] = before[key]
    return payload, was


def _viewable(run, model, pk):
    """The live object, through the queryset its page uses for this person."""
    pk = pk_in(model, pk)
    vs = view_for(viewset_for(model), "retrieve", request_for(
        run.tenant, run.user, method="GET", outer=run.outer), pk=pk)
    obj = vs.get_queryset().filter(pk=pk).first()
    if obj is None:
        raise ValidationError("The object no longer exists.")
    return obj


def _collect_delete(run, cs, graph, changes, model, pk, own) -> Collected:
    if own is not None and own.kind == PlannedChangeKind.DELETE:
        return Collected(own, None)
    pc = PlannedChange(
        tenant=run.tenant, change_set=cs, kind=PlannedChangeKind.DELETE,
        object_type=model._meta.label_lower, object_id=uuid.UUID(pk), created_by=run.user,
        payload={}, before={}, position=_next_position(changes))

    def tried(first):
        with _undone():
            _replay(run, graph.closure(first))
            obj = _viewable(run, model, pk)
            pc.title = name_of(obj)[:120]
            pc.object_site_id = entry_site_id(obj)
            pc.made = {"rows": [], "also": goes_with(obj)}
            try:
                run.write(pc)
                _check_deferred()
            except IntegrityError as exc:
                raise ValidationError(errors_of(exc, pc.title)) from exc

    try:
        tried(graph.needs(pc))
    except ValidationError:
        # In use live, and perhaps no longer in this set: the machines of a
        # cluster deleted or moved before it.
        freed = [c for c in changes if c.kind in (
            PlannedChangeKind.DELETE, PlannedChangeKind.UPDATE) and c.pk != getattr(own, "pk", 0)]
        if not freed:
            raise
        tried([*graph.needs(pc), *freed])
    with suspended():
        if own is not None:
            own.delete()
        pc.save()
    _touch(cs, run.user)
    return Collected(pc, None)


#: Rows one call may tick for deletion: each is a delete of its own, tried
#: within a web request.
MAX_TICKED = 200


@transaction.atomic
def collect_deletes(tenant, user, change_set, model, pks, *, dry=False, outer=None) -> dict:
    """The ticked rows of a list, one delete each, answered like the list's
    own bulk delete: what can't be deleted is kept and says why. With ``dry``
    only the answer."""
    cs = lock_open(change_set)
    problem = refuse_type(model)
    if problem is not None:
        raise problem
    pks = list(dict.fromkeys(str(id_in(model, pk)) for pk in pks))
    if len(pks) > MAX_TICKED:
        raise ValidationError(
            {"ids": f"At most {MAX_TICKED} at a time can go into a change set."})
    changes = list(cs.changes())
    graph, run = Graph(changes), Run(tenant, user, outer)
    label = model._meta.label_lower
    own = {str(c.object_id): c for c in changes
           if c.object_type == label and c.kind != PlannedChangeKind.CREATE}
    new, taken_out, already = [], [], []
    for i, pk in enumerate(pks):
        maker, mine = graph.maker.get(pk), own.get(pk)
        if maker is not None and str(maker.object_id) == pk:
            taken_out.append(maker)
        elif mine is not None and mine.kind == PlannedChangeKind.DELETE:
            already.append(mine)
        else:
            new.append(PlannedChange(
                tenant=tenant, change_set=cs, kind=PlannedChangeKind.DELETE,
                object_type=label, object_id=uuid.UUID(pk), created_by=user,
                payload={}, before={}, position=_next_position(changes) + i, title=pk))
    if not dry and len(changes) + len(new) > MAX_CHANGES:
        raise ValidationError(f"A change set holds at most {MAX_CHANGES} changes.")
    kept: dict = {}

    def attempt(todo, first):
        """Delete ``todo`` one after the other on top of ``first``, undone."""
        with _undone():
            _replay(run, graph.closure(first))
            for pc in todo:
                kept.pop(pc.pk, None)
                try:
                    obj = _viewable(run, model, str(pc.object_id))
                    pc.title = name_of(obj)[:120]
                    pc.object_site_id = entry_site_id(obj)
                    pc.made = {"rows": [], "also": goes_with(obj)}
                    with transaction.atomic():
                        run.write(pc)
                        _check_deferred()
                except _REFUSED as exc:
                    kept[pc.pk] = " ".join(errors_of(exc, pc.title, model))

    if new:
        attempt(new, [])
        # In use live, and perhaps no longer in this set.
        freed = [c for c in changes if c.kind in (
            PlannedChangeKind.DELETE, PlannedChangeKind.UPDATE)]
        again = [pc for pc in new if pc.pk in kept]
        if again and freed:
            attempt(again, freed)
    going = [pc for pc in new if pc.pk not in kept]
    if not dry:
        for maker in taken_out:
            remove(cs, Graph(cs.changes()), maker, user)
        if going:
            with suspended():
                PlannedChange.in_sets.filter(pk__in=[
                    own[str(pc.object_id)].pk for pc in going if str(pc.object_id) in own
                ]).delete()  # the edit of what goes
                for pc in going:
                    pc.save()
            _touch(cs, user)
    impact: dict = {}
    for pc in going:
        for a in pc.made["also"]:
            impact[a["label"]] = impact.get(a["label"], 0) + a["count"]
    gone = [*taken_out, *already, *going]
    return {"answer": {
        "deleted": len(gone), "deleted_ids": [str(pk_in(model, pc.object_id)) for pc in gone],
        "skipped": [{"id": str(pk_in(model, pc.object_id)), "name": pc.title,
                     "reason": kept[pc.pk]} for pc in new if pc.pk in kept],
        "impact": [{"label": k, "count": v} for k, v in impact.items()],
        "released": [], "notes": [], "dry_run": dry}, "changes": going}


def remove(cs, graph, pc, user) -> None:
    """Take one change out. Refused while another change needs what it makes."""
    # Edits of what it makes, a port's description say, go with it.
    mine = made_ids(pc)
    along = [c for c in graph.changes if c.pk != pc.pk and str(c.object_id) in mine]
    gone = {pc.pk, *(c.pk for c in along)}
    waiting = [c for c in graph.changes if c.pk not in gone
               and any(n.pk in gone for n in graph.needs(c))]
    if waiting:
        names = ", ".join(c.title for c in waiting[:3])
        more = f" and {len(waiting) - 3} more" if len(waiting) > 3 else ""
        raise ValidationError(f"{names}{more} in this change set "
                              f"{'needs' if len(waiting) == 1 else 'need'} {pc.title}. "
                              "Take out what depends on it first.")
    with suspended():
        PlannedChange.in_sets.filter(pk__in=gone).delete()
    _touch(cs, user)


@transaction.atomic
def take_out(change_set, change_id, user) -> None:
    cs = lock_open(change_set)
    graph = Graph(cs.changes())
    pc = next((c for c in graph.changes if str(c.pk) == str(change_id)), None)
    if pc is None:
        raise ValidationError("This change is no longer in the change set.")
    review = _current_review(cs)
    if cs.undoes_id and pc.kind == PlannedChangeKind.DELETE:
        # Not undone means kept, with what it needs.
        _choose(cs, pc, "live", user)
    else:
        remove(cs, graph, pc, user)
    if cs.undoes_id:
        undo.settled(cs, review, change_id, "")


def _current_review(cs) -> dict | None:
    return cs.review if cs.review and cs.review_revision == cs.revision else None


@transaction.atomic
def settle(change_set, change_id, field, keep, user) -> None:
    """Settle one field of an edit: ``mine`` keeps the set's value over the
    live one, ``live`` drops it from the set. In an undo, ``field`` may be
    ``object``: see :func:`undo.choose`."""
    cs = lock_open(change_set)
    whole = field == "object" and cs.undoes_id
    if keep not in ("mine", "live", *(["ask"] if whole else [])):
        raise ValidationError({"keep": "One of mine, live."})
    review = _current_review(cs)
    if whole:
        _settle_object(cs, review, change_id, keep, user)
    else:
        _settle_field(cs, change_id, field, keep, user)
    if cs.undoes_id:
        undo.settled(cs, review, change_id, field)


def _settle_field(cs, change_id, field, keep, user) -> None:
    pc = cs.changes().filter(pk=change_id, kind=PlannedChangeKind.UPDATE).first()
    key, _, name = str(field).partition(".")
    if pc is None or key not in pc.payload or (name and name not in (pc.payload[key] or {})):
        raise ValidationError("This change is no longer in the change set.")
    model = model_for_label(pc.object_type)
    obj = model._base_manager.filter(pk=pk_in(model, pc.object_id)).first()
    if keep == "mine":
        if obj is None:
            raise ValidationError("The object no longer exists.")
        if name:
            live = (getattr(obj, "custom_fields", None) or {}).get(name)
            pc.before = {**pc.before, key: {**(pc.before.get(key) or {}),
                                            name: json_safe(live)}}
        else:
            live = _live(obj, key)
            pc.before = {**pc.before, key: None if live is _ABSENT else json_safe(live)}
    elif name:
        for col in (pc.payload, pc.before):
            left = {k: v for k, v in (col.get(key) or {}).items() if k != name}
            if left:
                col[key] = left
            else:
                col.pop(key, None)
    else:
        pc.payload.pop(key, None)
        pc.before.pop(key, None)
    with suspended():
        if pc.payload:
            pc.display = (
                display_rows(pc.tenant, model, pc.payload, pc.before) + _left_out(pc))
            pc.save(update_fields=["payload", "before", "display", "updated_at"])
        else:
            pc.delete()
    _touch(cs, user)


def _settle_object(cs, review, change_id, keep, user) -> None:
    pc = cs.changes().filter(pk=change_id, kind=PlannedChangeKind.DELETE).first()
    if pc is None:
        raise ValidationError("This change is no longer in the change set.")
    row = next((r for r in (review or {}).get("rows", [])
                if r["change"] == str(change_id) and r["conflicts"]), None)
    if keep == "mine" and row is None:
        raise ValidationError("Review it again first.")
    _choose(cs, pc, keep, user, row["conflicts"] if row else ())


def _choose(cs, pc, keep, user, conflicts=()) -> None:
    undo.choose(pc, keep, conflicts)
    with suspended():
        pc.save(update_fields=["made", "updated_at"])
    _touch(cs, user)


# ─── Review and merge ────────────────────────────────────────────────────────

def _run_all(run, cs, deadline, watch=None, tick=None, keep=None, tried=False) -> dict:
    """Run every change of ``cs`` in the open transaction and report.
    ``keep`` follows it, to undo it later (:class:`planning.undo.Keeper`).
    With ``tried`` it is undone anyway, and locks nothing beforehand.
    ``watch`` compares the compliance rules around it (compliance.whatif);
    ``tick(done)`` hears of every change and may raise to stop."""
    graph = Graph(cs.changes())
    order = graph.ordered()
    touched = approval_rules.Touched(order)
    touched.look()
    # Live rows first, all of them, before anything is written: a change in
    # the set may move what a later one edits, and that is no conflict.
    clash: dict = {}
    gone: set = set()
    for pc in sorted(order, key=lambda c: (c.object_type, str(c.object_id))):
        if pc.kind in PlannedChangeKind.born() or str(pc.object_id) in graph.maker:
            continue
        model = model_for_label(pc.object_type)
        obj = None
        if model is not None:
            pk = pk_in(model, pc.object_id)
            obj = (model._base_manager.filter(pk=pk).first() if tried
                   else lock_target(model, pk))
        if obj is None:
            gone.add(pc.pk)
        elif pc.kind == PlannedChangeKind.UPDATE:
            clash[pc.pk] = conflicts_of(obj, pc)
    live = [(pc, (pc.object_type, pk_in(model_for_label(pc.object_type), pc.object_id)))
            for pc in order if pc.kind not in PlannedChangeKind.born()
            and str(pc.object_id) not in graph.maker and pc.pk not in gone]
    if watch is not None:
        safely(lambda: watch.starts(
            [key for _pc, key in live],
            [key for pc, key in live if pc.kind == PlannedChangeKind.DELETE]))
    undoing = undo.Undoing.of(cs, run)
    if undoing is not None:
        clash.update(undoing.look(order))
    wrote: list = []
    rows, failed = [], set()
    # What a thousand saves ask again and again - the webhooks, the person's
    # rights - is asked once, and each object enters the search index once.
    with rbac.short_memo(), batch_memo.batch_memo(), search_index.deferred():
        for n, pc in enumerate(order):
            if time.monotonic() > deadline:
                raise TooLong
            if tick is not None:
                tick(n)
            row = {"change": str(pc.pk), "kind": pc.kind, "object_type": pc.object_type,
                   "type_label": label_of_type(pc.object_type), "name": pc.title,
                   "object_id": str(pk_in(model_for_label(pc.object_type), pc.object_id)),
                   "display": pc.display, "status": "ok",
                   "errors": [], "conflicts": [], "notes": [],
                   "also": (pc.made or {}).get("also", [])}
            rows.append(row)
            waits = [n for n in graph.needs(pc) if n.pk in failed]
            if undoing is not None and failed:
                waits += undoing.waits_for(pc, [c for c in order if c.pk in failed])
            if pc.pk in gone and undoing is not None and pc.kind == PlannedChangeKind.DELETE:
                row["notes"] = ["Already gone"]
                continue
            if pc.pk in gone:
                row.update(status="error", errors=[
                    "Already deleted live. Take this change out."
                    if pc.kind == PlannedChangeKind.DELETE else "The object no longer exists."])
            elif clash.get(pc.pk):
                row.update(status="conflict", conflicts=clash[pc.pk])
            elif waits:
                row.update(status="waiting", errors=[f"Waits for {waits[0].title}."])
            if undoing is not None and pc.pk in undoing.against:
                row.update(status="conflict", errors=[undoing.against[pc.pk]], against=True,
                           kept=undoing.kept.get(pc.pk))
            elif undoing is not None and pc.pk in undoing.kept:
                row.update(status="kept", kept=undoing.kept[pc.pk], errors=[], also=[])
                continue
            if row["status"] != "ok":
                failed.add(pc.pk)
                continue
            model = model_for_label(pc.object_type)
            try:
                if pc.kind == PlannedChangeKind.DELETE:
                    obj = model._base_manager.filter(pk=pk_in(model, pc.object_id)).first()
                    if obj is None:
                        continue  # went along with an earlier delete of the set
                    row["also"] = goes_with(obj) if undoing is None else undoing.also(pc)
                if keep is not None:
                    keep.before(pc, obj if pc.kind == PlannedChangeKind.DELETE else
                                model._base_manager.filter(pk=pk_in(model, pc.object_id)).first())
                if pc.kind == PlannedChangeKind.RESTORE:
                    obj, _data, made, row["notes"] = undoing.restore(pc)
                elif pc.payload or pc.kind != PlannedChangeKind.UPDATE:
                    obj, _data, made = run.write(pc)
                else:  # only what it did beside the object is left to put back
                    obj, made = model._base_manager.get(pk=pk_in(model, pc.object_id)), []
                if undoing is not None:
                    beside = undoing.put_back(pc, order)
                    if pc.kind == PlannedChangeKind.RESTORE:
                        obj.refresh_from_db()
                        undoing.still_fits(pc, obj)
                    wrote += [(o._meta.label_lower, o.pk) for o in beside]
                    back = _counts([o for o in beside if _known(type(o))])
                    if back:
                        row["notes"] += ["Puts back " + ", ".join(
                            f"{b['count']} {b['label']}" for b in back)]
                if keep is not None:
                    keep.after(pc, obj, made)
            except _REFUSED as exc:
                failed.add(pc.pk)
                row.update(status="error", errors=errors_of(exc, pc.title, model))
                batch_memo.forget()  # what was read of a row that is gone again
                continue
            if obj is not None:
                wrote += [(o._meta.label_lower, o.pk) for o in (obj, *made)]
                row["name"] = name_of(obj)[:120]
                shown = (undo.told_values(obj) if pc.kind == PlannedChangeKind.RESTORE
                         else pc.payload)
                row["display"] = display_rows(run.tenant, model, shown,
                                              pc.before if pc.kind == PlannedChangeKind.UPDATE
                                              else None) + _left_out(pc)
            if pc.kind in PlannedChangeKind.born():
                row["also"] = _counts([m for m in made if _known(type(m))])
    report = {"ok": not failed and any(r["status"] != "kept" for r in rows),
              "errors": [], "rows": rows}
    if rows and all(r["status"] == "kept" for r in rows):
        report["errors"] = ["All of it is kept, so there is nothing to put back."]
    if not failed:
        try:
            with transaction.atomic():
                _check_deferred()
        except IntegrityError as exc:
            report.update(ok=False, errors=errors_of(exc))
    if watch is not None and report["ok"]:
        safely(lambda: watch.wrote(wrote))
    touched.look()
    report["touches"] = touched.found()
    n = {k: 0 for k in ("create", "update", "delete", "restore", "kept")}
    for r in rows:
        n["kept" if r.get("kept") else r["kind"]] += 1
    report["counts"] = {**n, "problems": len(failed),
                        "waiting": sum(1 for r in rows if r["status"] == "waiting")}
    report["token"] = _token(cs, rows)
    return report


def _token(cs, rows) -> str:
    """What the reviewer was shown, hashed: a merge that comes out any other
    way is not the one that was reviewed."""
    shown = [[r["change"], r["kind"], r["status"], r["also"], r["notes"],
              *([r["kept"]] if r.get("kept") else []),
              [[d["field"], d["from"], d["to"]] for d in r["display"]]] for r in rows]
    raw = json.dumps([str(cs.pk), cs.revision, shown], sort_keys=True).encode()
    return hashlib.sha256(raw).hexdigest()[:40]


def run_undone(tenant, user, change_set, *, seconds=None, **how) -> tuple[dict, int]:
    """``(report, revision)`` of running the whole set and undoing it. With
    ``check``, the report's ``checks`` say which compliance rules it would
    newly fail or meet. ``seconds`` and ``tick`` as for :func:`merge`.
    ``check`` and ``look`` keep the rows as the set leaves them, to show the
    pages with it (:mod:`planning.looking`).

    It saves nothing, so nobody waits for it: when somebody does, it is undone
    and starts over once they are through."""
    until = time.monotonic() + (seconds or RUN_SECONDS)
    waited = False

    def work():
        nonlocal waited
        try:
            return _run_undone(tenant, user, change_set, until, **how)
        except trial.GaveWay:
            waited = True
            raise

    try:
        return trial.again(work, seconds=seconds or RUN_SECONDS)
    except (trial.GaveWay, OperationalError) as exc:
        raise Busy from exc
    except TooLong as exc:
        # The time went to waiting for somebody, not to the set itself.
        if waited:
            raise Busy from exc
        raise


def _run_undone(tenant, user, change_set, until, *, outer=None, check=False, tick=None,
                look=False) -> tuple[dict, int]:
    report = {}
    started = time.monotonic()
    rules = whatif.rules_for(tenant) if check else []
    watch = whatif.Watch(tenant, rules) if rules else None
    after = looking.After() if check or look else None
    found = None
    # Not locked: with a change added meanwhile this is the review of the set as
    # it was, and its revision says so.
    cs = still_open(ChangeSet.objects.filter(pk=change_set.pk).first())
    with trial.undone(gives_way=True) as taken:
        with after.following() if after else nullcontext():
            report = _run_all(Run(tenant, user, outer), cs, until, watch, tick, tried=True)
        # For the merge, which takes them all at once (core.numbers).
        report["numbers"] = dict(taken)
        if after is not None:
            found = safely(lambda: after.read(tenant))
    if found is not None:
        # Undone: compared with the rows as they are live.
        safely(lambda: looking.keep(cs, looking.rows_of(found), cs.revision))
    if watch is not None and watch.after is not None:
        # Undone: this is how the same objects are live, and nobody waits.
        report["checks"] = safely(lambda: watch.compare(watch.live()))
    report["seconds"] = round(time.monotonic() - started, 1)
    return report, cs.revision


def review(tenant, user, change_set, *, outer=None, **how) -> dict:
    """Run the whole set, keep the report on it, change nothing else."""
    report, revision = run_undone(tenant, user, change_set, outer=outer, check=True,
                                  **how)
    _keep(change_set, user, report, revision)
    approval.note(change_set, ChangeSetEvent.Kind.REVIEWED, user, problems=max(
        report["counts"]["problems"], 0 if report["ok"] else 1))
    approval.rechecked(change_set, report)
    if change_set.undoes_id:
        undo.note_kept(change_set.changes(), *_kept_in(report))
    return report


def _kept_in(report) -> tuple[dict, dict]:
    """What an undo keeps, and the choices against each other, by change."""
    rows = {uuid.UUID(r["change"]): r for r in report["rows"]}
    return ({pk: r["kept"] for pk, r in rows.items() if r.get("kept")},
            {pk: r["errors"][0] for pk, r in rows.items() if r.get("against")})


def _keep(change_set, user, report, revision) -> None:
    now = timezone.now()
    ChangeSet.objects.filter(pk=change_set.pk).update(
        review=json_safe(report), review_revision=revision, reviewed_at=now,
        reviewed_by=user, updated_at=now)


def merge(tenant, user, change_set, *, token=None, outer=None, unapproved=None,
          past_rule=None, outside=None, seconds=None, tick=None, then=None) -> dict:
    """Put the whole set live, or nothing of it. ``seconds`` is how long it
    may take, ``tick`` see :func:`_run_all`. ``then()`` is what goes with it:
    called last, in the same transaction, so what it raises undoes the merge.

    Needs ``merge`` on change sets. Where the tenant's rules ask for approval,
    only an approved set goes live (:class:`NotApproved`), unless
    ``unapproved`` gives the reason to go without and ``user`` holds
    ``merge_unapproved``. The rules are asked again after the run: what it
    touched then is what counts.

    One approved for a planned time goes live then. Before or after it needs
    ``outside``, a reason (:class:`OutsideWindow`).

    A compliance rule set to block that would newly fail stops it
    (:class:`compliance.whatif.Blocked`), approved or not, unless ``past_rule``
    gives the reason to go past it and ``user`` holds ``override_block`` on
    compliance rules.

    ``token`` is the one the review gave; with it, a run that comes out
    differently from what was reviewed is undone (:class:`NotReviewed`).
    Returns the report; ``merged`` says whether it went live. On a problem the
    report is kept as the set's review, so its page shows what is in the way.
    """
    if not rbac.has_action(user, tenant, SLUG, "merge"):
        raise PermissionDenied("You need the right to merge change sets.")
    rules = whatif.rules_for(tenant, blocking=True)
    if rules and not token:
        review(tenant, user, change_set, outer=outer)
    # The numbers of its new objects, all at once and beforehand: taken one by
    # one, nobody could create an object of those types until it is through.
    known = ChangeSet.objects.filter(
        pk=change_set.pk, review_revision=F("revision")).values_list("review", flat=True).first()
    with numbers.reserved(tenant.pk, (known or {}).get("numbers") or {}) as block:
        report = _merge(tenant, user, change_set, rules, token, outer, unapproved,
                        past_rule, outside, seconds, tick, then)
        block.saved = report["merged"]
    return report


def _merge(tenant, user, change_set, rules, token, outer, unapproved, past_rule, outside,
           seconds, tick, then) -> dict:
    report: dict = {}
    deadline = time.monotonic() + (seconds or RUN_SECONDS)
    moved = outdated = short = False
    asked = approval_rules.rules_of(tenant)
    try:
        with transaction.atomic():
            _limit_locks()
            cs = lock_open(change_set)
            if token and cs.review_revision != cs.revision:
                raise NotReviewed
            now_has = approval.standing(cs, rules=asked)
            must = bool(now_has.asks)
            # What isn't known before the first review is asked after the run.
            approved = cs.state == ChangeSetState.APPROVED and (now_has.met or now_has.later)
            # A reason given where the rules can't tell yet is for what they
            # may ask after the run.
            skipped = (must or now_has.later and bool(unapproved)) and not approved
            if skipped:
                unapproved = _reason_to_skip(tenant, user, unapproved)
            outside = "" if skipped or not must else _reason_outside(cs, outside)
            author = cs.created_by.username if cs.created_by_id else "somebody"
            why = f"Change set {cs.name}, prepared by {author}"
            if cs.proposer_kind:
                why += f" through {PROPOSED_THROUGH.get(cs.proposer_kind, '')}{cs.proposer_name}"
            if approved:
                why += _approved_by(cs)
            elif skipped:
                why += f", merged without approval: {unapproved}"
            seen = (cs.review or {}).get("checks") if (
                cs.review_revision == cs.revision) else None
            watch, before, past = _rule_watch(tenant, user, cs, rules, seen, past_rule)
            if past:
                why += f", past a rule that blocks it: {past}"
            if outside:
                why += f", outside the planned time: {outside}"
            keep = undo.Keeper()
            with cause(why), keep.listening(), inside_only():
                report = _run_all(Run(tenant, user, outer), cs, deadline, watch, tick, keep)
            if seen is not None:
                report["checks"] = seen
            moved = bool(token) and report["ok"] and report["token"] != token
            now_has = approval.standing(cs, rules=asked, facts=report["touches"])
            outdated = bool(now_has.asks) and approved and report["ok"] and (
                cs.approvals.exclude(token=report["token"]).exists())
            short = report["ok"] and bool(now_has.asks) and not now_has.met and not skipped
            if not report["ok"] or moved or outdated or short:
                raise _Rollback
            if watch is not None:
                _stop_at_rules(watch, before, seen, past)
            now = timezone.now()
            mine = PlannedChange.in_sets.filter(change_set=cs)
            kept = [r["change"] for r in report["rows"] if r["status"] == "kept"]
            mine.filter(pk__in=kept).update(state=PlannedChangeState.CANCELLED)
            mine = mine.exclude(pk__in=kept)
            mine.update(state=PlannedChangeState.APPLIED, applied_at=now, applied_by=user)
            mine.filter(kind__in=PlannedChangeKind.born()).update(
                created_object_id=F("object_id"))
            keep.store(cs)
            _keep(cs, user, report, cs.revision)
            # Read back, so the change log has the merge and not the report.
            cs.refresh_from_db()
            cs.state, cs.merged_at, cs.merged_by = ChangeSetState.MERGED, now, user
            looking.forget(cs)
            cs.merge_reason = unapproved if skipped else past or outside
            cs.asked = now_has.as_json()
            cs.save(update_fields=["state", "merged_at", "merged_by", "merge_reason",
                                   "asked", "updated_at"])
            if cs.undoes_id:
                undo.done(cs, user)
            kinds = ChangeSetEvent.Kind
            if past:
                approval.note(cs, kinds.PAST_RULE, user, past)
            if outside:
                approval.note(cs, kinds.OUTSIDE, user, outside)
                approval._tell(approval.told_outside, cs, user, outside)
            approval.note(cs, kinds.MERGED_UNAPPROVED if skipped else kinds.MERGED, user,
                          unapproved if skipped else "")
            if approved or skipped:
                approval._tell(affected.told_live, cs, None)
            if past:
                approval._tell(approval.told_past_rule, cs, user,
                               whatif.blocking_names(seen), past,
                               unapproved if skipped else "")
            elif skipped:
                approval._tell(approval.told_unapproved, cs, user)
            change_set_merged.send(ChangeSet, change_set=cs, user=user)
            if then is not None:
                then()
    except _Rollback:
        _keep(cs, user, report, cs.revision)
        if outdated:
            with transaction.atomic():
                fresh = lock_open(change_set)
                if fresh.state != ChangeSetState.OPEN:
                    approval.withdraw(
                        fresh, None, "Live data changed since the approval, so the set "
                        "comes out differently now.")
            raise ApprovalOutdated from None
        if moved:
            raise NotReviewed from None
        if short:
            approval.fell_short(change_set, user)
            raise NotApproved from None
        return {**report, "merged": False}
    except OperationalError as exc:
        raise Busy from exc
    # Uplinks, power and single points of failure are worked out in the
    # background: not first tonight.
    request_run(tenant.pk)
    return {**report, "merged": True}


def _rule_watch(tenant, user, cs, rules, seen, reason):
    """``(watch, how it is live, reason to go past)`` for the rules that
    block, or a refusal for what the review already showed."""
    if not rules:
        return None, None, ""
    known = whatif.blocking(seen)
    # A review from before the rule blocked, or one that could not check.
    if seen is None or {r.check_type for r in rules} & set(CONNECTION_CHECKS) - set(
            seen["checks"]) or {e["rule_id"] for e in seen["failing"]} & {
                str(r.pk) for r in rules} - {e["rule_id"] for e in known}:
        raise NotReviewed
    reason = str(reason or "").strip()[:500]
    if known:
        if not reason:
            raise whatif.Blocked(seen, _made_in(cs))
        if not whatif.may_override(user, tenant):
            raise PermissionDenied(
                "You need the right to put a change live past a blocking rule.")
    watch = whatif.Watch(tenant, rules, seen["concern"])
    return watch, watch.live(), reason if known else ""


def _stop_at_rules(watch, before, seen, past) -> None:
    """Undo the merge when a blocking rule newly fails, other than what the
    person was shown and goes past."""
    if watch.after is None:
        raise ValidationError("The compliance rules could not be checked. Try again.")
    found = watch.compare(before)
    shown = {(e["rule_id"], e["object_id"]) for e in whatif.blocking(seen)} if past else set()
    fresh = [e for e in found["failing"] if (e["rule_id"], e["object_id"]) not in shown]
    if not fresh:
        return
    looked_at = {i for ids in seen["concern"].values() for i in ids}
    if any(e["object_id"] not in looked_at for e in fresh):
        raise NotReviewed  # live data moved: nobody knows how it was before
    raise whatif.Blocked({**found, "failing": fresh, "failing_count": len(fresh)})


def _made_in(cs) -> set[str]:
    return {i for pc in cs.changes() for i in made_ids(pc)}


def _approved_by(cs) -> str:
    rows = list(cs.approvals.all())
    said = ""
    for kind, how in (("technical", ""), ("business", " for the business")):
        names = approval._names([r for r in rows if r.kind == kind])
        if names:
            said += f"{' and' if said else ', approved'}{how} by {names}"
    return said


def _reason_outside(cs, reason) -> str:
    """Why it goes live at another time than it is approved for; "" within
    that time, or when none was planned."""
    if cs.planned_from is None or cs.planned_from <= timezone.now() <= cs.planned_to:
        return ""
    reason = str(reason or "").strip()[:500]
    if not reason:
        raise OutsideWindow
    return reason


def _reason_to_skip(tenant, user, reason) -> str:
    reason = str(reason or "").strip()
    if not reason:
        raise NotApproved
    if not rbac.has_action(user, tenant, SLUG, "merge_unapproved"):
        raise PermissionDenied("You need the right to merge without approval.")
    return reason[:500]


__all__ = [
    "ApprovalOutdated", "NotApproved", "OutsideWindow", "run_undone",
    "Busy", "COLLECTABLE", "Collected", "Graph", "NotReviewed", "TooLong", "collect",
    "collect_many",
    "merge", "review", "settle", "take_out",
]
