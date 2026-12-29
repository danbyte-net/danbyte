"""Model signals that write change-log entries.

Connected per-model in ``apps.ready()`` so they only fire for audited models.
pre_save snapshots the old row; post_save diffs it; post_delete records removal.

Limitations (v1): bulk operations (`queryset.update/delete`, `bulk_create`) and
m2m edits (tags) don't fire these signals, so they aren't logged - single-object
CRUD via the API / admin / shell is covered.
"""
from __future__ import annotations

import datetime
import decimal
import hashlib
import json
import uuid

from django.contrib.auth import get_user_model
from django.db.models.fields.files import FieldFile
from django.db.models.signals import post_delete, post_save, pre_save

from . import bookkeeping
from .context import (
    current_cause,
    current_request_id,
    current_user,
    current_via,
    heard,
    is_suspended,
)
from .models import ChangeAction, ChangeLogEntry

_SKIP_FIELDS = {"created_at", "updated_at"}

# Secrets must never enter the change log in cleartext - not in the field diff,
# not in the pre/post snapshots. EncryptedJSONField columns decrypt
# transparently on read (so a naive getattr() would log the plaintext), and a
# few models keep credentials in plain columns. Redacted fields log "•••" when
# set / None when empty: the trail still shows *that* a secret exists, never
# its value. (Consequence: a rotation from one secret to another produces no
# diff entry - by design; even revealing a hash would aid offline guessing.)
# The classifier lives in core.secret_fields so exports and share links use
# the exact same definition of "secret" as the audit trail.
from core.secret_fields import is_secret_field as _is_secret  # noqa: E402


def _ser(v):
    if isinstance(v, (uuid.UUID, decimal.Decimal)):
        return str(v)
    if isinstance(v, (datetime.datetime, datetime.date, datetime.time)):
        return v.isoformat()
    # FileField / ImageField → store the file name, not the FieldFile object
    # (which isn't JSON serializable).
    if isinstance(v, FieldFile):
        return v.name or None
    # A binary column (a tenant's report cover image) logs its size and a
    # short digest: enough to see that it changed, never the bytes.
    if isinstance(v, (bytes, bytearray, memoryview)):
        data = bytes(v)
        if not data:
            return None
        return f"{len(data):,} bytes, sha256 {hashlib.sha256(data).hexdigest()[:12]}"
    return v


# JSON columns logged as a summary instead of verbatim, per model
# (``label_lower`` -> field names). A saved topology view's ``state`` holds
# every node position of every style, up to 8 MB; logged whole, one save
# stored it four times (the diff's old and new plus both snapshots). The
# summary keeps what a reader needs - which top-level keys changed and how
# big the value is. Change detection still compares the raw values.
_SUMMARISED_JSON_FIELDS: dict[str, frozenset[str]] = {
    "api.topologyview": frozenset({"state"}),
    # A floor plan's view defaults (the Display menu's choices, the eyes'
    # hidden tiles); the view-defaults endpoint logs its own compact entry.
    "api.floorplan": frozenset({"state"}),
    # A CAD drawing's layer list and cached renders can run to thousands of
    # entries; what changed is enough.
    "api.floorplandrawing": frozenset({"layers", "variants"}),
    # A 3D model's scanned anchors: every port and LED with its position.
    # A model-pack import's record of every template it set (pack_state).
    "api.devicetype": frozenset({"model_anchors", "image_leds", "pack_state"}),
    "api.device": frozenset({"model_anchors"}),
    "api.moduletype": frozenset({"model_anchors", "pack_state"}),
    "api.racktype": frozenset({"pack_state"}),
    # What a rule pack gave the rule (compliance.packs).
    "compliance.compliancerule": frozenset({"pack_state"}),
    # The call log behind the diagnostics file, and where a run stands.
    "integrations.catalystconnection": frozenset({"diagnostics", "progress"}),
    # The same for a Datalix or Azure source, and its list of services.
    "integrations.virtualizationsource": frozenset({"diagnostics", "services"}),
}


def _summarised(instance) -> frozenset[str]:
    return _SUMMARISED_JSON_FIELDS.get(instance._meta.label_lower, frozenset())


def _json_summary(value, keys=None) -> dict | None:
    """``{"keys": [...], "bytes": n}`` for a summarised value: its top-level
    keys (only those in ``keys`` when given) and its serialised size, measured
    as TopologyViewSerializer measures its cap."""
    if value is None:
        return None
    present = sorted(value) if isinstance(value, dict) else []
    if keys is not None:
        present = [k for k in present if k in keys]
    size = len(json.dumps(value, separators=(",", ":"), default=str))
    return {"keys": present, "bytes": size}


def _diff(instance, field, old, new) -> dict:
    """One field's entry in ``changes``: ``{"old", "new"}`` verbatim, or for a
    summarised JSON field the changed top-level keys plus each side's summary
    restricted to them - still ``old``/``new``, so every renderer copes."""
    if field not in _summarised(instance):
        return {"old": old, "new": new}
    a = old if isinstance(old, dict) else {}
    b = new if isinstance(new, dict) else {}
    missing = object()
    changed = sorted(
        k for k in a.keys() | b.keys() if a.get(k, missing) != b.get(k, missing)
    )
    return {
        "changed_keys": changed,
        "old": _json_summary(old, changed),
        "new": _json_summary(new, changed),
    }


def _summarise(instance, row: dict) -> dict:
    """``row`` with its summarised JSON fields replaced by their summary."""
    fields = _summarised(instance)
    if not fields:
        return row
    return {k: _json_summary(v) if k in fields else v for k, v in row.items()}


def _field_dict(instance, *, raw=False, own=False) -> dict:
    """The row as the log stores it, without what the system keeps for itself
    (audit.bookkeeping) unless ``own``. ``raw`` keeps every value verbatim -
    the pre_save snapshot needs them to detect a change."""
    out = {}
    label = instance._meta.label_lower
    skip = _SKIP_FIELDS if own else _SKIP_FIELDS | bookkeeping.fields_of(label)
    for f in instance._meta.concrete_fields:
        if f.name in skip:
            continue
        if _is_secret(instance, f):
            out[f.name] = "•••" if getattr(instance, f.attname) else None
            continue
        out[f.name] = _ser(getattr(instance, f.attname))
    return out if raw else _kept(instance, out)


def _kept(instance, row: dict) -> dict:
    """``row`` as stored: large values replaced by what they were."""
    return bookkeeping.fit_row(instance._meta.label_lower, _summarise(instance, row))


def _safe_repr(instance) -> str:
    """``str(instance)`` for the log, but never crash the operation being logged:
    a model's ``__str__`` may dereference a related row that's already been
    deleted mid-cascade (e.g. TunnelTermination -> interface), which raises
    DoesNotExist. Fall back to a stable type+pk label in that case."""
    try:
        return str(instance)[:255]
    except Exception:  # noqa: BLE001 - logging must not break the delete/save
        return f"{instance._meta.label} {instance.pk}"[:255]


def _actor(user) -> tuple:
    """``(user_for_the_fk, name_for_the_log)`` for whoever is acting.

    Not every authenticated caller is a Django user. An Outpost presents its
    engine as ``request.user`` so DRF's ``IsAuthenticated`` passes; it has no
    username and cannot go in a user foreign key. Naming it and leaving the FK
    null is both what the log wants to say and the only thing that works -
    before this, every Outpost write to an audited model died in the audit
    signal with ``AttributeError``, which is the one place a logger must never
    fail.
    """
    if user is None:
        return None, ""
    if isinstance(user, get_user_model()):
        return user, user.get_username()
    name = getattr(user, "get_username", None)
    return None, (name() if callable(name) else str(user))[:150]


def _record(instance, action, changes, pre=None, post=None, *, routine=False):
    from .site_capture import entry_site_id

    if is_suspended():
        return
    from .access import settings_scope

    actor, actor_name = _actor(current_user())
    entry = ChangeLogEntry.objects.create(
        tenant_id=getattr(instance, "tenant_id", None),
        user=actor,
        user_name=actor_name,
        action=action,
        object_type=instance._meta.label_lower,
        object_label=instance._meta.verbose_name.title(),
        object_id=str(instance.pk),
        object_repr=_safe_repr(instance),
        object_site_id=entry_site_id(instance),
        changes=changes,
        pre_change=pre,
        post_change=post,
        request_id=current_request_id(),
        via=current_via() or "system",
        cause=current_cause(),
        routine=routine,
        **({} if routine else settings_scope(instance, changes)),
    )
    if not routine:
        heard(entry.pk)


def _only_bookkeeping(sender, update_fields) -> bool:
    own = bookkeeping.fields_of(sender._meta.label_lower)
    return bool(own and update_fields) and set(update_fields) <= own | _SKIP_FIELDS


def _snapshot(sender, instance, update_fields=None, **kwargs):
    instance._audit_old = None
    own = bookkeeping.fields_of(sender._meta.label_lower)
    if not instance.pk or (_only_bookkeeping(sender, update_fields)
                           and not bookkeeping.everything()):
        return  # a new row, or one poll of many: nothing to compare
    rows = sender.objects.filter(pk=instance.pk)
    routine = bool(own) and bookkeeping.everything()
    # Often the largest columns of the row, and not looked at.
    old = (rows if routine or not own else rows.defer(*own)).first()
    if old is not None:
        instance._audit_old = _field_dict(old, raw=True, own=routine)
        instance._audit_routine = routine


def _on_save(sender, instance, created, **kwargs):
    if created:
        _record(instance, ChangeAction.CREATE, {}, post=_field_dict(instance))
        return
    old = getattr(instance, "_audit_old", None)
    if old is None:
        return
    label = instance._meta.label_lower
    new = _field_dict(instance, raw=True, own=getattr(instance, "_audit_routine", False))
    changes, routine = bookkeeping.split(label, {
        k: _diff(instance, k, old.get(k), v)
        for k, v in new.items()
        if old.get(k) != v
    })
    if changes:
        own = bookkeeping.fields_of(label)
        pre, post = ({k: v for k, v in row.items() if k not in own} for row in (old, new))
        _record(
            instance, ChangeAction.UPDATE, bookkeeping.fit_changes(label, changes),
            pre=_kept(instance, pre), post=_kept(instance, post),
        )
    if routine:
        _record(instance, ChangeAction.UPDATE,
                bookkeeping.fit_changes(label, routine, routine=True), routine=True)


def _on_delete(sender, instance, **kwargs):
    if is_suspended():
        return  # before the row is read out for it
    _record(instance, ChangeAction.DELETE, {}, pre=_field_dict(instance))


def connect(models: list) -> None:
    for model in models:
        key = model._meta.label_lower
        pre_save.connect(_snapshot, sender=model, dispatch_uid=f"audit:pre:{key}")
        post_save.connect(_on_save, sender=model, dispatch_uid=f"audit:save:{key}")
        post_delete.connect(
            _on_delete, sender=model, dispatch_uid=f"audit:del:{key}"
        )
