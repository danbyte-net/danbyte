"""Undoing a merged change set as one unit (#582).

An undo is a change set of its own, made here from the merged one: what the
merge added is deleted, what it changed goes back, what it deleted comes back.
It is reviewed, approved, checked against the compliance rules and merged like
any other, by the same code, so none of that has a second version.

What it needs beyond that is what was there before, and the change log does
not have it: it leaves out links, hides secrets and says nothing of rows
written past the models. So a merge keeps its own copy (:class:`Keeper`,
stored with it as a :class:`~planning.models.MergeCopy`), change by change:

* the values each edit replaced and the ones it wrote,
* the whole of every row a delete took with it, whatever table it was in,
* every other row a change touched on the way: an address that moved into a
  new prefix, a port renamed with its stack, a link emptied by a delete,
* the new objects as the merge left them, to see later who changed them.

Not in it, and said on the undo's page before anything is put back:
credentials (:func:`core.secret_fields.is_secret_field`, and rows whose key is
in the secret store), permissions, links to other systems and what monitoring
recorded.

Undoing only takes back what nobody touched since. A field somebody changed
after the merge, a new object somebody edited or now uses, is a conflict for a
person to settle (:meth:`Undoing.look`).
"""
from __future__ import annotations

import hashlib
import json
import logging
from collections import defaultdict
from copy import copy
from datetime import timedelta
from functools import cache, wraps

from django.apps import apps
from django.db import DatabaseError, connection, transaction
from django.db.models import FileField, ForeignKey, Q
from django.db.models.signals import post_save, pre_save
from django.utils import timezone
from rest_framework.exceptions import PermissionDenied, ValidationError
from rest_framework.response import Response
from rest_framework.serializers import ListSerializer

from api.field_labels import label_for_name, type_names
from api.object_writes import CREATE, DELETE, request_for, view_for, viewset_for, write
from audit.context import suspended
from auth_api import rbac
from auth_api.object_types import is_registered
from core.row_journal import RowJournal, columns, decode, encode, row_of
from core.secret_fields import CREDENTIAL_ACCESSORS, is_secret_field

from .change_set_types import TAKEN, refuse_server
from .diffing import _ABSENT, _SECRET_KEY, _model_field, json_safe
from .hanging import Hanging
from .models import (
    ChangeSet,
    ChangeSetState,
    MergeCopy,
    PlannedChange,
    PlannedChangeKind,
)
from .planned_changes import model_for_label

log = logging.getLogger(__name__)

Kind = PlannedChangeKind

#: How long a merge can be undone. After a month others have built on it, and
#: what somebody deleted should be gone at some point.
KEEP_DAYS = 30

#: Up to this many objects are named before they are counted.
FEW = 3

#: A copy larger than this is not kept: a merge that deletes a site with
#: thousands of ports.
MAX_BYTES = 20_000_000

NOT_FOLLOWED = "Not everything this merge did could be followed, so it can't be undone."

#: The same, when it is the undo that can't be taken back.
AGAIN = {NOT_FOLLOWED: "Not everything the undo did could be followed, so it can't be "
                       "merged again."}


# ─── What is copied ──────────────────────────────────────────────────────────

_COPIED_APPS = {"api", "core", "customization", "routing", "profiles", "monitoring",
                "blueprints", "compliance", "vulnerabilities"}

#: Worked out from other rows, and worked out again.
_DERIVED = {
    "api.searchentry", "api.listsummarystate", "api.listsummarydirty", "api.macsummary",
    "api.deviceportstat", "api.numidsequence", "vulnerabilities.vulnerabilitymatch",
    "vulnerabilities.vulnerabilityhoststat",
    # One person's own: which login they used on a machine or picked for it, and
    # that they let it go there. Asked again.
    "monitoring.trustedhost", "monitoring.loginchoice", "monitoring.personallogin",
    "monitoring.loginpick", "monitoring.personallogin_default_sites",
    "monitoring.personallogin_default_roles", "monitoring.personallogin_default_device_types",
    "monitoring.personallogin_default_tags",
}

_RIGHTS = "who had rights on it"
_LINKS = "its links to other systems"
_LOGINS = "stored logins and keys"
_RECORDED = "what monitoring and discovery recorded"

_LEFT_APPS = {"auth_api": _RIGHTS, "integrations": _LINKS, "prtg": _LINKS, "zabbix": _LINKS,
              "oxidized": _LINKS, "discovery": _RECORDED}

_LEFT_MODELS = {
    **dict.fromkeys(("alert", "arpsighting", "checkresult", "checkstate", "devicesnmp",
                     "macsighting", "networkneighbor", "rootcauseincident",
                     "snmpinterfacesample", "statetransition"), _RECORDED),
    "sshhostkey": _LOGINS,
}


def left_out(model) -> str:
    """What to call the rows of ``model`` that an undo can't bring back, or
    "" when they are copied."""
    app, name = model._meta.app_label, model._meta.model_name
    if model._meta.label_lower in TAKEN:
        return ""
    if app in _LEFT_APPS:
        return _LEFT_APPS[app]
    if any(hasattr(model, a) for a in CREDENTIAL_ACCESSORS) or (
            app == "monitoring" and name.startswith("sharedcredential")):
        return _LOGINS
    return _LEFT_MODELS.get(name, "") if app == "monitoring" else ""


def wants(model) -> str | None:
    if model._meta.label_lower in _DERIVED:
        return None
    if left_out(model):
        return "count"
    return "copy" if (model._meta.app_label in _COPIED_APPS
                      or model._meta.label_lower in TAKEN) else None


def _is_secret(model, field) -> bool:
    return (is_secret_field(model, field)
            or field.name.endswith(("secret_path", "secret_provider")))


def _without_secrets(model, row) -> tuple[dict, list[str]]:
    """``row`` without its credentials, and the names of those it had."""
    had, out = [], dict(row)
    for f in columns(model):
        if _is_secret(model, f) and out.pop(f.attname, None) not in (None, "", {}, []):
            if not f.name.endswith("secret_provider"):
                name = f.name.removesuffix("_secret_path")
                had.append("Stored password or key" if name.startswith("secret")
                           else label_for_name(name))
    return out, had


def form_of(viewset):
    """The serializer a form writes through, where reading has another."""
    return getattr(viewset, "version_serializer_class", None) or viewset.serializer_class


def _writable(model) -> dict:
    """The keys a form may write on ``model``, with the attribute behind each:
    what a person can have changed. Credentials are not among them."""
    viewset = viewset_for(model)
    if viewset is None:
        return {}
    fields = form_of(viewset)().fields
    return {name: f.source for name, f in fields.items()
            if not f.read_only and not _SECRET_KEY.search(name)}


def written_values(obj) -> dict:
    """``obj`` as its form would send it back."""
    from .change_sets import _live

    out = {}
    for key in _writable(type(obj)):
        value = _live(obj, key)
        if value is not _ABSENT:
            out[key] = json_safe(encode(value))
    return out


@cache
def _rows_of_form(model) -> frozenset[str]:
    """The types of the rows written with ``model``: the applications in a
    group, the rails of a cabinet."""
    viewset = viewset_for(model)
    fields = form_of(viewset)().fields.values() if viewset is not None else ()
    return frozenset(
        f.child.Meta.model._meta.label_lower for f in fields
        if isinstance(f, ListSerializer) and not f.read_only
        and getattr(getattr(f.child, "Meta", None), "model", None) is not None)


def _filled_in(obj) -> dict:
    return {k: v for k, v in written_values(obj).items() if v not in (None, "", [], {})}


def told_values(obj) -> dict:
    """:func:`written_values` without what nobody filled in: a row that comes
    back is shown by what was particular about it."""
    out = {}
    for key, value in written_values(obj).items():
        f = _model_field(type(obj), key)
        if getattr(f, "has_default", bool)() and value == json_safe(encode(f.get_default())):
            continue
        out[key] = value
    return out


def _part_columns(model) -> list:
    """The columns of a part, a port of a new switch, that its form writes."""
    sources = set(_writable(model).values())
    return [f for f in columns(model)
            if (f.name in sources or f.attname in sources) and not _is_secret(model, f)]


# ─── Keeping it, inside the merge ────────────────────────────────────────────

def _in_the_background(step):
    """Following a merge never breaks it: what goes wrong is undone by itself
    and leaves the merge without a copy."""
    @wraps(step)
    def run(self, *args):
        if self.why_not:
            return
        try:
            with transaction.atomic():
                step(self, *args)
        except Exception:  # noqa: BLE001 - see above
            log.exception("could not follow a merge, so it can't be undone")
            self.why_not = NOT_FOLLOWED
            self.journal.step = None
    return run


class Keeper:
    """Follows a merge and collects what undoing it takes. It never stands in
    the way: when it could not follow, ``why_not`` says so and the merge goes
    on without a copy."""

    def __init__(self):
        self.journal = RowJournal(wants)
        self.entries: list[dict] = []
        self.new: dict[str, dict] = {}  # entry of a new object, by its id
        self.why_not = ""

    def listening(self):
        return connection.execute_wrapper(self.journal)

    @_in_the_background
    def before(self, pc, obj) -> None:
        from .change_sets import _live

        entry = {"change": str(pc.pk), "kind": pc.kind, "type": pc.object_type,
                 "id": str(pc.object_id), "title": pc.title, "fields": {}, "beside": [],
                 "rows": [], "lost": [], "parts": []}
        if pc.kind == Kind.UPDATE:
            for key, value in pc.payload.items():
                if key == "custom_fields":
                    live = getattr(obj, "custom_fields", None) or {}
                    entry["fields"][key] = {k: [encode(live.get(k))] for k in value}
                    continue
                was = _live(obj, key)
                if was is _ABSENT:
                    entry["lost"].append(label_for_name(key))
                else:
                    entry["fields"][key] = [json_safe(encode(was))]
        self.entries.append(entry)
        self.journal.step = pc.pk

    @_in_the_background
    def after(self, pc, obj, made) -> None:
        from .change_sets import _live

        self.journal.step = None
        entry = self.entries[-1]
        for key, was in entry["fields"].items():
            if key == "custom_fields":
                live = getattr(obj, "custom_fields", None) or {}
                for name, pair in was.items():
                    pair.append(encode(live.get(name)))
            else:
                was.append(json_safe(encode(_live(obj, key))))
        # Asked through the form, put back through the form.
        model = model_for_label(pc.object_type)
        through_form = {getattr(_model_field(model, k), "attname", k) for k in entry["fields"]}
        for label, pk, diff in self.journal.changed(pc.pk):
            of = apps.get_model(label)
            own = label == pc.object_type and obj is not None and pk == encode(obj.pk)
            keep = {}
            for f in columns(of):
                if (f.attname not in diff or getattr(f, "auto_now", False)
                        or _is_secret(of, f) or own and f.attname in through_form):
                    continue
                keep[f.attname] = diff[f.attname]
            if keep:
                entry["beside"].append([label, pk, keep])
        for label, row in self.journal.deleted.get(pc.pk, []):
            row, had = _without_secrets(apps.get_model(label), row)
            entry["rows"].append([label, row])
            entry["lost"] += [f"{h} of {row.get('name') or type_names(apps.get_model(label))[0]}"
                              for h in had]
        entry["lost"] += sorted({left_out(apps.get_model(label))
                                 for label in self.journal.left.get(pc.pk, {})})
        entry["parts"] = [[r._meta.label_lower, encode(r.pk)] for r in made]
        if pc.kind in Kind.born():
            self.new[str(pc.object_id)] = entry

    def data(self) -> dict:
        """The copy, once everything is written: the new objects are read as
        the merge leaves them."""
        from .change_sets import pk_in

        for entry in self.new.values():
            model = model_for_label(entry["type"])
            obj = model._base_manager.filter(pk=pk_in(model, entry["id"])).first()
            if obj is None:
                continue
            entry["left"] = written_values(obj)
            by_label = defaultdict(list)
            for label, pk in entry["parts"]:
                by_label[label].append(pk)
            entry["left_parts"] = {}
            for label, pks in by_label.items():
                part = apps.get_model(label)
                cols = _part_columns(part)
                entry["left_parts"][label] = {
                    "columns": [f.attname for f in cols],
                    "rows": {encode(o.pk): list(row_of(o, cols).values())
                             for o in part._base_manager.filter(pk__in=pks)}}
        return {"entries": self.entries}

    @_in_the_background
    def _close(self) -> None:
        if self.journal.hole:
            log.warning("could not follow a merge: %s", self.journal.hole)
            self.why_not = NOT_FOLLOWED
            return
        self._data = self.data()
        if len(json.dumps(self._data)) > MAX_BYTES:
            self.why_not = "It deleted too much to keep a copy of."

    def store(self, cs) -> None:
        self._close()
        data = None if self.why_not else self._data
        MergeCopy.objects.update_or_create(change_set=cs, defaults={
            "data": data, "why_not": self.why_not,
            "until": timezone.now() + timedelta(days=KEEP_DAYS)})


# ─── Whether, and making the undo ────────────────────────────────────────────

def live_round(origin) -> ChangeSet | None:
    """The undo of ``origin`` that is being prepared, or the way back."""
    return origin.rounds.filter(state__in=ChangeSetState.live()).order_by("-created_at").first()


def rounds_of(origin):
    """What became of a merged set since, latest first."""
    return (origin.rounds.filter(state=ChangeSetState.MERGED).select_related("merged_by")
            .order_by("-merged_at"))


def last_merge(origin) -> ChangeSet:
    """The set whose merge the next round takes back."""
    return rounds_of(origin).first() or origin


def why_not(origin) -> str:
    """Why a merged set can't be undone, or once undone can't be merged
    again, in a line; or ""."""
    if origin.state != ChangeSetState.MERGED:
        return "Only a merged change set can be undone."
    if origin.origin_id:
        return f"This is part of {origin.origin.name}. Go on from there."
    kept = MergeCopy.objects.filter(change_set=last_merge(origin)).defer("data").first()
    back = origin.undone_at is not None
    if kept is None:
        return "This was merged before merges could be undone."
    if kept.why_not:
        return AGAIN.get(kept.why_not, kept.why_not) if back else kept.why_not
    if kept.dropped or kept.until < timezone.now():
        return (f"It can be merged again for {KEEP_DAYS} days after it was undone." if back
                else f"A merge can be undone for {KEEP_DAYS} days.")
    return ""


def is_heavy(merged, rows, seconds) -> bool:
    """Whether undoing ``merged`` is more than a web request should wait for:
    it took long itself, or took many rows along."""
    if ((merged.review or {}).get("seconds") or 0) > seconds:
        return True
    kept = MergeCopy.objects.filter(change_set=merged).first()
    return sum(len(e["rows"]) + len(e["beside"]) + len(e["parts"])
               for e in ((kept and kept.data) or {}).get("entries", [])) > rows


@transaction.atomic
def prepare(tenant, user, origin) -> ChangeSet:
    """The change set that undoes ``origin``, or merges it again when it is
    undone: the one already being worked on, or a new one. Nothing happens
    until it is merged."""
    origin = ChangeSet.objects.select_for_update().get(pk=origin.pk)
    there = None if origin.origin_id else live_round(origin)
    if there is not None:
        return there
    blocked = why_not(origin)
    if blocked:
        raise ValidationError(blocked)
    cs = last_merge(origin)
    entries = cs.copy.data["entries"]
    sites = dict(cs.changes().values_list("pk", "object_site_id"))
    new = {e["id"]: e for e in entries if e["kind"] in Kind.born()}
    steps = defaultdict(list)
    for e in entries:
        # What an edit of a new object did beside it goes with the object.
        steps[new.get(e["id"], e)["change"]].append(e["change"])
    out = []
    for e in reversed(entries):
        if e["kind"] == Kind.UPDATE and e["id"] in new:
            continue
        pc = _backwards(e)
        if pc is None:
            continue
        pc.tenant, pc.created_by = tenant, user
        pc.object_site_id = next((s for pk, s in sites.items() if str(pk) == e["change"]), None)
        pc.made = {**(pc.made or {}), "steps": steps[e["change"]],
                   "lost": [] if e["kind"] in Kind.born() else e["lost"]}
        out.append(pc)
    if not out:
        raise ValidationError("There is nothing to undo.")
    back = origin.undone_at is not None
    undo = ChangeSet.objects.create(
        tenant=tenant, undoes=cs, origin=origin, redo=back, created_by=user, revision=1,
        change_number=origin.change_number, change_url=origin.change_url,
        name=f"Merge {origin.name[:108]} again" if back else f"Undo {origin.name}"[:120])
    with suspended():
        for i, pc in enumerate(out, 1):
            pc.change_set, pc.position = undo, i
        PlannedChange.objects.bulk_create(out, batch_size=500)
    return undo


def _backwards(entry) -> PlannedChange | None:
    """One merged change the other way round, or None when it did nothing."""
    pc = PlannedChange(object_type=entry["type"], object_id=entry["id"], title=entry["title"],
                       payload={}, before={}, display=[])
    if entry["kind"] in Kind.born():
        pc.kind = Kind.DELETE
        return pc
    if entry["kind"] == Kind.DELETE:
        if not entry["rows"]:
            return None  # it went with an earlier delete, and comes back with it
        pc.kind = Kind.RESTORE
        rows, refers = [], set()
        for label, row in entry["rows"]:
            model = apps.get_model(label)
            pk = row[model._meta.pk.attname]
            if is_registered(model._meta.model_name) and str(pk) != entry["id"]:
                rows.append({"type": label, "id": str(pk), "name": str(row.get("name") or "")})
            refers |= {str(row[f.attname]) for f in columns(model)
                       if isinstance(f, ForeignKey) and row.get(f.attname)}
        pc.made = {"rows": rows}
        # So it runs after whatever brings those back.
        pc.payload = {"refers_to": sorted(refers - {r["id"] for r in rows} - {entry["id"]})}
        return pc
    pc.kind = Kind.UPDATE
    for key, pair in entry["fields"].items():
        if key == "custom_fields":
            changed = {k: v for k, v in pair.items() if v[0] != v[1]}
            if changed:
                pc.payload[key] = {k: v[0] for k, v in changed.items()}
                pc.before[key] = {k: v[1] for k, v in changed.items()}
        elif pair[0] != pair[1]:
            pc.payload[key], pc.before[key] = pair
    return pc if pc.payload or entry["beside"] else None


# ─── Running it ──────────────────────────────────────────────────────────────

#: How many objects a sentence names before it counts the rest.
_NAMED = 6


def _in_text_of(pc) -> str:
    from .change_sets import _in_text, label_of_type

    return _in_text(label_of_type(pc.object_type))


class Undoing:
    """What a run of an undo needs besides the ordinary writes. Made per run
    from the copy of the merge; for any other set, :func:`of` answers None."""

    def __init__(self, cs, run):
        kept = MergeCopy.objects.filter(change_set=cs.undoes_id).first()
        if kept is None or kept.data is None:
            raise ValidationError(
                "What was there before the merge is no longer kept, so this can't be undone.")
        self.run = run
        self.entries = {e["change"]: e for e in kept.data["entries"]}
        self.kept: dict = {}
        self.against: dict = {}
        self._fitting: set = set()

    @classmethod
    def of(cls, cs, run):
        return cls(cs, run) if cs.undoes_id else None

    def _steps(self, pc):
        return [self.entries[s] for s in (pc.made or {}).get("steps", []) if s in self.entries]

    # ── what nobody may lose without having seen it ─────────────────────────

    def look(self, order) -> dict:
        """Per delete of this undo, what changed since the merge and what hangs
        on the object now. Asked before anything is written. Decides
        :attr:`kept` and :attr:`against` on the way."""
        deletes = [pc for pc in order if pc.kind == Kind.DELETE]
        objs = self._objects(deletes)
        self.decide(deletes, objs)
        going, coming_back, kept_refs = set(), set(), {}
        for pc in order:
            if pc.pk in self.kept:
                continue
            if pc.kind == Kind.DELETE:
                going.add((pc.object_type, str(pc.object_id)))
                for e in self._steps(pc):
                    going |= {(label, str(pk)) for label, pk in e["parts"]}
            elif pc.kind == Kind.UPDATE:
                kept_refs[(pc.object_type, str(pc.object_id))] = json.dumps(pc.before)
            for e in self._steps(pc):
                coming_back |= {(label, str(pk)) for label, pk, _d in e["beside"]}
        edited = self._edited([pc for pc in deletes if pc.pk in objs], objs)
        out = {}
        for pc in deletes:
            obj = objs.get(pc.pk)
            if obj is None:
                continue
            found = edited[pc.pk]
            users = [] if pc.pk in self.kept else [
                key for key in self.hanging.users[pc.pk]
                if key not in going and key not in coming_back
                # Part of the object's own form: an edit of it, if anything.
                and key[0] not in _rows_of_form(type(obj))
                and key != (pc.object_type, str(pc.object_id))
                and str(obj.pk) not in kept_refs.get(key, "")
                # What a kept object needs is kept with it, or said as such.
                and not self.hanging.owners.get(key, set()) & self.kept.keys()]
            if users and (names := self._names(users)):
                found.append({"field": "object", "label": "Used by", "was": "",
                              "live": names, "yours": ""})
            if found and _digest(found) != (pc.made or {}).get("accepted"):
                out[pc.pk] = found
        return out

    def decide(self, deletes, objs=None) -> None:
        """What stays. :attr:`kept` has a delete the person took back, with
        what stays because of it, and everything such an object needs to exist,
        through any number of links: ``{"chosen": bool, "also" or "for": text}``.
        :attr:`against` has both sides where something it needs is one the
        person chose to delete all the same."""
        objs = self._objects(deletes) if objs is None else objs
        there = [pc for pc in deletes if pc.pk in objs]
        self.hanging = Hanging({pc.pk: [
            (type(objs[pc.pk]), objs[pc.pk].pk),
            *((m, m._meta.pk.to_python(pk)) for e in self._steps(pc)
              for m, pk in ((apps.get_model(label), pk) for label, pk in e["parts"]))]
            for pc in there})
        self.kept, self.against = {}, {}
        chosen = [pc for pc in there if (pc.made or {}).get("keep")]
        if not chosen:
            return
        needs = self._needs(there, objs)
        accepted = {pc.pk for pc in there if (pc.made or {}).get("accepted")}
        because: dict = defaultdict(set)
        refused: dict = defaultdict(set)
        for root in chosen:
            seen, todo = {root.pk}, [root.pk]
            while todo:
                for pk in needs[todo.pop()] - seen:
                    seen.add(pk)
                    if pk in accepted:
                        refused[pk].add(root.pk)
                        continue
                    because[pk].add(root.pk)
                    todo.append(pk)
        mine = {pc.pk for pc in chosen}

        def names(pks):
            found = [pc for pc in deletes if pc.pk in pks]
            said = [f"{_in_text_of(pc)} {pc.title}" for pc in found[:_NAMED]]
            if len(found) > _NAMED:
                said.append(f"{len(found) - _NAMED} more")
            return " and ".join([", ".join(said[:-1]), said[-1]] if len(said) > 1 else said)

        for pc in there:
            if pc.pk in mine:
                also = {pk for pk, roots in because.items() if pc.pk in roots} - mine
                self.kept[pc.pk] = {"chosen": True, "also": names(also) if also else ""}
                lost = {pk for pk, roots in refused.items() if pc.pk in roots}
                if lost:
                    self.against[pc.pk] = f"It needs {names(lost)}, which you chose to delete."
            elif pc.pk in because:
                self.kept[pc.pk] = {"chosen": False, "for": names(because[pc.pk])}
            elif pc.pk in refused:
                many = len(refused[pc.pk]) > 1
                self.against[pc.pk] = (
                    f"You chose to delete it, but {names(refused[pc.pk])} "
                    f"{'need' if many else 'needs'} it and you keep "
                    f"{'them' if many else 'that'}.")

    def _needs(self, there, objs) -> dict:
        """Per delete, the other deletes whose objects it can't do without:
        those it or a part of it points at, and the addresses on it."""
        hang, out = self.hanging, defaultdict(set)
        by_key = {(pc.object_type, str(pc.object_id)): pc.pk for pc in there}
        for pc in there:
            for key in hang.users[pc.pk]:
                for owner in hang.owners.get(key, ()):
                    out[owner].add(pc.pk)
            out[pc.pk] |= {by_key[k] for k in hang.addresses[pc.pk] if k in by_key}
            if pc.object_type == "customization.customfield":
                for pk, obj in objs.items():
                    if (getattr(obj, "custom_fields", None) or {}).get(
                            objs[pc.pk].key) not in (None, "", []):
                        out[pk].add(pc.pk)
        for pk, found in out.items():
            found.discard(pk)
        return out

    def also(self, pc) -> list[dict]:
        """What goes along with a delete, counted by type."""
        from .change_sets import _counted

        n: dict = defaultdict(int)
        for label, pk in self.hanging.parts[pc.pk]:
            if (label, pk) != (pc.object_type, str(pc.object_id)):
                n[apps.get_model(label)] += 1
        return _counted(n)

    def _objects(self, changes) -> dict:
        """``{change: its live object}``, without those that are gone."""
        from .change_sets import pk_in

        by_model = defaultdict(dict)
        for pc in changes:
            model = model_for_label(pc.object_type)
            by_model[model][pk_in(model, pc.object_id)] = pc.pk
        return {pcs[o.pk]: o for model, pcs in by_model.items()
                for o in model._base_manager.filter(pk__in=list(pcs))}

    def _edited(self, deletes, objs) -> dict:
        """Per delete, what somebody changed of the object or its parts since
        the merge left them."""
        from .change_sets import _label, _same, _show

        out = {pc.pk: [] for pc in deletes}
        parts: dict = defaultdict(list)
        for pc in deletes:
            entry = next((e for e in self._steps(pc) if e["id"] == str(pc.object_id)
                          and "left" in e), None)
            if entry is None:
                continue
            obj = objs[pc.pk]
            model, now = type(obj), written_values(obj)

            def differs(label, was, live, to=out[pc.pk]):
                to.append({"field": "object", "label": label, "was": was, "live": live,
                           "yours": ""})

            for key, was in entry["left"].items():
                if key not in now or _same(now[key], was):
                    continue
                if key == "custom_fields":
                    for name in {**(was or {}), **(now[key] or {})}:
                        a, b = (was or {}).get(name), (now[key] or {}).get(name)
                        if not _same(b, a):
                            differs(label_for_name(name), str(a or ""), str(b or ""))
                    continue
                differs(_label(model, key), _show(model, key, was),
                        _show(model, key, now[key]))
            for label, table in entry["left_parts"].items():
                parts[label].append((table, differs))
        for label, tables in parts.items():
            part = apps.get_model(label)
            live = {encode(o.pk): o for o in part._base_manager.filter(
                pk__in=[pk for table, _d in tables for pk in table["rows"]])}
            for table, differs in tables:
                cols = [part._meta.get_field(c) for c in _names_of(part, table["columns"])]
                for pk, left in table["rows"].items():
                    o = live.get(pk)
                    if o is None:
                        continue
                    was, row = dict(zip(table["columns"], left, strict=True)), row_of(o, cols)
                    for f in cols:
                        if row[f.attname] != was[f.attname]:
                            differs(f"{getattr(o, 'name', '') or o} "
                                    f"{_label(part, f.name).lower()}",
                                    _show(part, f.name, was[f.attname]),
                                    _show(part, f.name, row[f.attname]))
        return out

    def waits_for(self, pc, failed) -> list:
        """The deletes of ``failed`` whose object sits in the one ``pc``
        deletes: a switch that stays, in a rack that can't go before it."""
        return [f for f in failed if f.kind == pc.kind == Kind.DELETE and any(
            str(pc.object_id) in json.dumps(e.get("left")) for e in self._steps(f))]

    def _names(self, keys) -> str:
        """The users behind ``keys`` in words, those this person may see."""
        from .change_sets import _in_text, name_of, pk_in

        by_model = defaultdict(list)
        for label, pk in keys:
            model = apps.get_model(label)
            by_model[model].append(pk_in(model, pk))
        shown, seen, hidden = [], 0, 0
        for model, pks in by_model.items():
            rows = model._base_manager.filter(pk__in=pks)
            may = rbac.restrict_queryset(rows, self.run.user, self.run.tenant,
                                         model._meta.model_name, "view").order_by("pk")
            n = may.count()
            seen, hidden = seen + n, hidden + rows.count() - n
            shown += [f"{_in_text(type_names(model)[0])} {name_of(u)}" for u in may[:50]]
        shown.sort()
        more = seen - _NAMED
        text = ", ".join(shown[:_NAMED]) + (f" and {more} more" if more > 0 else "")
        if hidden:
            text += f"{' and ' if text else ''}{hidden} you can't see"
        return text

    # ── putting back ────────────────────────────────────────────────────────

    def restore(self, pc) -> tuple:
        """``(object, response data, rows that came with it, notes)``: every
        row the delete took, with its own id. Needs the right to add one there."""
        from .change_sets import _check_deferred, _json, pk_in

        model = model_for_label(pc.object_type)
        viewset = viewset_for(model)
        request = request_for(self.run.tenant, self.run.user, method="POST", outer=self.run.outer)
        vs = view_for(viewset, CREATE, request)
        vs.check_permissions(request)
        entry = next(e for e in self._steps(pc) if e["id"] == str(pc.object_id) and e["rows"])
        rows, notes = self._still_fitting(entry, pc)
        objs = defaultdict(list)
        for label, row in rows:
            of = apps.get_model(label)
            fields = {f.attname: f for f in columns(of)}
            values = {}
            for name, value in row.items():
                f = fields.get(name)
                if f is None:
                    continue  # a column that is gone since
                if isinstance(f, FileField) and value and not f.storage.exists(value):
                    notes.append(f"The file {value.rsplit('/', 1)[-1]} is gone")
                    value = ""
                values[name] = decode(f, value)
            objs[of].append(of(**values))
        pk = pk_in(model, pc.object_id)
        obj = next(o for o in objs[model] if o.pk == pk)
        refuse_server(pc.object_type, None, obj)
        fits = self._fits_as_new(viewset, vs, obj)
        with transaction.atomic():
            told = [(of, o) for of, found in objs.items() if not of._meta.auto_created
                    for o in found]
            for of, o in told:
                pre_save.send(sender=of, instance=o, raw=False, using="default",
                              update_fields=None)
            _check_deferred()  # from here on, links wait for the last row
            for of, found in objs.items():
                # As they were, dates and numbers too: no field works out a
                # value of its own.
                of._base_manager.all()._insert(found, fields=columns(of), using="default",
                                               raw=True)
                for o in found:
                    o._state.adding, o._state.db = False, "default"
            _check_deferred()
            # Told when all of it is there again: search, webhooks and the
            # change log read what hangs together.
            for of, o in told:
                post_save.send(sender=of, instance=o, created=True, raw=False,
                               using="default", update_fields=None)
            obj = model._base_manager.get(pk=pk)
            vs._assert_write_in_site_scope(Response({"id": obj.pk}), "add")
            data = _json(viewset.serializer_class(obj, context=vs.get_serializer_context()).data)
        if fits:
            self._fitting.add(pc.pk)
        return obj, data, [o for _of, o in told if o.pk != pk], notes

    @staticmethod
    def _fits_as_new(viewset, vs, obj) -> bool:
        """Whether its form would make ``obj`` right now. Asked before it is
        back, or it would be in its own way. No is no answer yet: the form
        can't know what comes back along with it (:meth:`still_fits`)."""
        ser = form_of(viewset)(data=_filled_in(obj), context=vs.get_serializer_context())
        try:
            with transaction.atomic():
                return ser.is_valid()
        except (ValidationError, PermissionDenied, DatabaseError):
            return False

    def still_fits(self, pc, obj) -> None:
        """The rules a save of ``obj`` is held to: the slot in the rack is
        taken, the address belongs to somebody else by now. Asked once what
        pointed at it does so again (:meth:`put_back`)."""
        if pc.pk in self._fitting:
            return
        viewset = viewset_for(type(obj))
        vs = view_for(viewset, CREATE, request_for(
            self.run.tenant, self.run.user, method="POST", outer=self.run.outer))
        # Many rules ask only about what changes, so the object is judged
        # against itself with nothing filled in, as if it were being placed.
        bare = copy(obj)
        writes = set(_writable(type(obj)).values())
        for f in columns(type(obj)):
            if f.null and f.name in writes:
                setattr(bare, f.name, None)
        ser = form_of(viewset)(bare, data=_filled_in(obj), partial=True,
                                 context=vs.get_serializer_context())
        ser.is_valid(raise_exception=True)

    def _still_fitting(self, entry, pc) -> tuple[list, list[str]]:
        """The rows to put back, with links to what is gone since taken out."""
        rows = [(label, dict(row)) for label, row in entry["rows"]]
        notes, gone = [], 0
        while True:
            here = defaultdict(set)
            asked = defaultdict(set)
            links = []
            for label, row in rows:
                model = apps.get_model(label)
                here[model].add(str(row[model._meta.pk.attname]))
                for f in columns(model):
                    if isinstance(f, ForeignKey) and row.get(f.attname) not in (None, ""):
                        target = f.related_model._meta.concrete_model
                        asked[target].add(str(row[f.attname]))
                        links.append((label, row, f, target))
            there = {}
            for target, pks in asked.items():
                missing = pks - here[target]
                there[target] = here[target] | {
                    str(pk) for pk in target._base_manager.filter(pk__in=missing)
                    .values_list("pk", flat=True)}
            drop = set()
            for label, row, f, target in links:
                if str(row[f.attname]) in there[target]:
                    continue
                primary = label == entry["type"] and str(
                    row[apps.get_model(label)._meta.pk.attname]) == str(
                        self._pk(pc))
                if f.null:
                    row[f.attname] = None
                    if primary:
                        notes.append(f"Its {type_names(target)[0]} no longer exists, "
                                     "so that is left empty")
                    else:
                        gone += 1
                elif primary:
                    raise ValidationError(f"Its {type_names(target)[0]} no longer exists.")
                else:
                    drop.add(id(row))
                    gone += 1
            if not drop:
                break
            rows = [(label, row) for label, row in rows if id(row) not in drop]
        if gone:
            notes.append(f"{gone} link{'s' if gone != 1 else ''} to objects that no longer "
                         "exist stay out")
        return rows, notes

    @staticmethod
    def _pk(pc):
        from .change_sets import pk_in

        return pk_in(model_for_label(pc.object_type), pc.object_id)

    def put_back(self, pc, order) -> list:
        """What the merged change did beside its own object, back as it was
        where it still is as the merge left it. The rows it wrote."""
        going = {(c.object_type, str(c.object_id)) for c in order
                 if c.kind == Kind.DELETE and c.pk not in self.kept}
        wrote = []
        if pc.kind == Kind.DELETE:
            self._delete_what_came_along(pc)
        for entry in reversed(self._steps(pc)):
            for label, pk, diff in entry["beside"]:
                model = apps.get_model(label)
                if (label, str(pk)) in going:
                    continue
                obj = model._base_manager.select_for_update(of=("self",)).filter(pk=pk).first()
                if obj is None:
                    continue
                todo = []
                for name in _names_of(model, diff):
                    f = model._meta.get_field(name)
                    was, left = diff[f.attname]
                    if encode(f.value_from_object(obj)) != left or was == left:
                        continue
                    if isinstance(f, ForeignKey) and was is not None and not (
                            f.related_model._base_manager.filter(pk=was).exists()):
                        continue
                    setattr(obj, f.attname, decode(f, was))
                    todo.append(f.name)
                if not todo:
                    continue
                self._may_change(model, obj)
                todo += [f.name for f in model._meta.concrete_fields
                         if getattr(f, "auto_now", False)]
                obj.save_base(update_fields=todo, using="default")
                self._may_change(model, obj)
                wrote.append(obj)
        return wrote

    def _delete_what_came_along(self, pc) -> None:
        """The rows the merge made with a new object and that outlive it: the
        gateway address of a prefix goes back to the prefix around it."""
        for entry in self._steps(pc):
            for label, pk in entry["parts"]:
                model = apps.get_model(label)
                if viewset_for(model) is not None and model._base_manager.filter(pk=pk).exists():
                    write(self.run.tenant, self.run.user, model, DELETE, pk=pk,
                          outer=self.run.outer)

    def _may_change(self, model, obj) -> None:
        """A right on every object it writes, before and after: also the ones
        the merge itself reached without asking."""
        slug = model._meta.model_name
        if model._meta.auto_created or not is_registered(slug):
            return
        if not rbac.restrict_queryset(model._base_manager.filter(pk=obj.pk), self.run.user,
                                      self.run.tenant, slug, "change").exists():
            raise PermissionDenied(
                f"You may not change every {type_names(model)[0]} this has to put back.")


def _names_of(model, attnames) -> list[str]:
    """The fields behind stored column names, those that still exist."""
    by_attname = {f.attname: f.name for f in columns(model)}
    return [by_attname[a] for a in attnames if a in by_attname]


def _digest(found) -> str:
    raw = json.dumps(found, sort_keys=True, default=str).encode()
    return hashlib.sha256(raw).hexdigest()[:32]


def choose(pc, keep, conflicts=()) -> None:
    """What the person decided about a new object this undo would delete:
    ``live`` keeps it, ``mine`` deletes it although they saw ``conflicts``
    (what comes up later is asked again), ``ask`` takes the choice back."""
    pc.made = {k: v for k, v in (pc.made or {}).items() if k not in ("keep", "accepted")}
    if keep == "live":
        pc.made["keep"] = True
    elif keep == "mine":
        pc.made["accepted"] = _digest(conflicts)


def settled(cs, review, change_id, field) -> None:
    """Somebody just decided ``field`` of one change of ``cs``: say at once
    what else that keeps, and strike it from ``review``, the current one. It
    stays to work down, marked as outdated: nothing goes live before the
    next one."""
    from .change_sets import Run

    changes = list(cs.changes())
    deletes = [pc for pc in changes if pc.kind == Kind.DELETE]
    undoing = Undoing(cs, Run(cs.tenant, None))
    undoing.decide(deletes)
    note_kept(deletes, undoing.kept, undoing.against)
    if review is None:
        return
    rows, by_id = [], {str(pc.pk): pc for pc in changes}
    for r in review["rows"]:
        pc = by_id.get(r["change"])
        if pc is None:
            continue
        made = pc.made or {}
        r = {**r, "display": pc.display, "kept": made.get("kept")}
        if r["change"] == str(change_id) and pc.kind == Kind.UPDATE:
            r["conflicts"] = [c for c in r["conflicts"] if c["field"] != field]
        left = r["conflicts"]
        if made.get("against"):
            r.update(status="conflict", errors=[made["against"]])
        elif made.get("kept"):
            r.update(status="kept", errors=[])
        elif left and _digest(left) != made.get("accepted"):
            r.update(status="conflict", errors=[])
        elif r["status"] != "error":
            # Ready, or waiting for something: the next review knows.
            r.update(status=None, errors=[])
        rows.append(r)
    cs.review = {**review, "rows": rows, "ok": False, "stale": True, "token": "",
                 "errors": [], "checks": None}
    cs.review_revision = cs.revision
    ChangeSet.objects.filter(pk=cs.pk).update(
        review=cs.review, review_revision=cs.review_revision)


def note_kept(changes, kept, against) -> None:
    """Write what stays, and why, on the rows it is about."""
    out = []
    for pc in changes:
        made = {k: v for k, v in (pc.made or {}).items() if k not in ("kept", "against")}
        if pc.pk in kept:
            made["kept"] = kept[pc.pk]
        if pc.pk in against:
            made["against"] = against[pc.pk]
        if made != (pc.made or {}):
            pc.made = made
            out.append(pc)
    PlannedChange.in_sets.bulk_update(out, ["made"], batch_size=500)


# ─── After it ────────────────────────────────────────────────────────────────

def done(round_, user) -> None:
    """``round_`` went live: its set is undone, or merged again."""
    origin = ChangeSet.objects.select_for_update().get(pk=round_.origin_id)
    before = rounds_of(origin).exclude(pk=round_.pk).first() or origin
    if before.pk != round_.undoes_id:
        raise ValidationError(moved_on(origin))
    origin.undone_at = None if round_.redo else round_.merged_at
    origin.undone_by = None if round_.redo else user
    origin.save(update_fields=["undone_at", "undone_by", "updated_at"])


def moved_on(origin) -> str:
    return f"{origin.name} went on without this one. Start from its page."


def check_reopen(round_) -> None:
    """A closed round comes back only while it is still the next one."""
    origin = ChangeSet.objects.select_for_update().get(pk=round_.origin_id)
    if live_round(origin) is not None or last_merge(origin).pk != round_.undoes_id:
        raise ValidationError(moved_on(origin))


# ─── In words ────────────────────────────────────────────────────────────────

def in_words(round_, changes) -> list[str]:
    """What merging ``round_`` does to real objects, a sentence per kind:
    by name when there are few, counted by type when there are many."""
    from .change_sets import _counted, _in_text, label_of_type

    def listed(parts):
        return " and ".join([", ".join(parts[:-1]), parts[-1]] if len(parts) > 1 else parts)

    out = []
    verb = "Changes" if round_.redo else "Changes back"
    for kind, start in ((Kind.DELETE, "Deletes"), (Kind.RESTORE, "Brings back"),
                        (Kind.UPDATE, verb)):
        rows = [pc for pc in changes if pc.kind == kind
                and not (pc.made or {}).get("kept")]
        if not rows:
            continue
        if len(rows) > FEW:
            n: dict = defaultdict(int)
            for pc in rows:
                n[model_for_label(pc.object_type)] += 1
            said = [f"{c['count']} {c['label']}" for c in _counted(n)]
        elif kind == Kind.UPDATE:
            said = []
            for pc in rows:
                fields = sum(len(v) if k == "custom_fields" else 1
                             for k, v in pc.payload.items())
                said.append(f"{fields} field{'s' if fields != 1 else ''} on {pc.title}"
                            if fields else pc.title)
        else:
            said = [f"the {_in_text(label_of_type(pc.object_type))} {pc.title}" for pc in rows]
        out.append(f"{start} {listed(said)}.")
    return out


def clean_up(now=None) -> int:
    """Forget the copies whose time is up. One an undo is being prepared from
    stays until that is merged or closed."""
    now = now or timezone.now()
    busy = ChangeSet.objects.filter(
        undoes__isnull=False, state__in=ChangeSetState.live()).values("undoes_id")
    return (MergeCopy.objects.filter(until__lt=now, dropped=False)
            .exclude(Q(change_set__in=busy)).update(data=None, dropped=True))
