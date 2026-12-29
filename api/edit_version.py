"""Overwrite protection for single-object writes (#579).

Every single-object read and write answers with an ``ETag``: the version of
what a *person can edit* on that object. A client sends it back as
``If-Match`` on ``PATCH``, ``PUT`` or ``DELETE``; when the object changed in
between, nothing is written and the answer is ``412`` with the object as it is
now, who changed it, and which fields differ.

What counts as a change
    The stored value of every field the type's serializer accepts, with tags,
    links and custom fields. Not ``updated_at`` (bulk edits do not move it,
    machine writes do) and not the response body ("last seen" changes by
    itself). What only a machine writes is not in the version, so monitoring
    never makes one stale.

What the version is
    A keyed digest per field, side by side. The server needs nothing else to
    say *which* fields changed since a version was handed out, and which of
    the caller's values differ from what they were looking at - so ``412`` can
    name the fields, and a form can keep both people's changes. The digests
    are keyed with the secret key and with the object, so they reveal neither
    a value nor that two objects share one. Clients treat the tag as opaque.

:class:`EditVersionMixin` adds it to a viewset; ``TenantScopedViewSet`` has it.
"""
from __future__ import annotations

import base64
import datetime
import decimal
import functools
import hashlib
import json
import logging
import re
from dataclasses import dataclass, field

from django.conf import settings
from django.core.exceptions import FieldDoesNotExist
from django.core.exceptions import ValidationError as DjangoValidationError
from django.db import connection, models, transaction
from rest_framework import serializers
from rest_framework import status as drf_status
from rest_framework.exceptions import APIException, ValidationError
from rest_framework.response import Response

log = logging.getLogger(__name__)

#: Bytes per digest. Four keeps a sixty-field tag near 350 characters; a clash
#: (one in four billion, per field and edit) misses one warning.
_SIZE = 4
#: Links are also digested one by one, so two people's tags merge item by
#: item. Beyond this many the set counts as one value, which bounds the header.
_MAX_ITEMS = 48
#: A write that names no field worth showing (a trigger, a secret).
_NEVER = frozenset({"password"})
#: How long a value the conflict answer spells out may be.
_MAX_DISPLAY = 160

_TAG = re.compile(r'(?:W/)?"([^"]*)"')


# ─── What a type's version covers ──────────────────────────────────────


@dataclass(frozen=True)
class Tracked:
    """One write key and where its stored value is read from."""

    key: str                    # the payload key: "site_id", "tag_ids"
    source: str                 # the model attribute: "site", "tags"
    kind: str                   # atom | fk | set | map | rows | extra
    model_field: object = field(default=None, compare=False)


_TRACKED: dict[type, tuple[Tracked, ...]] = {}


def _model_field(model, source: str):
    """The model field behind a write key, or None for a trigger and for a
    secret kept elsewhere. A plain list of ids (``site_ids``) stands for the
    link of that name."""
    names = [source, f"{source[:-4]}s"] if source.endswith("_ids") else [source]
    for name in names:
        try:
            return model._meta.get_field(name)
        except FieldDoesNotExist:
            continue
    return None


def tracked_fields(serializer_class) -> tuple[Tracked, ...]:
    """The write keys of ``serializer_class`` that have a stored value, in a
    fixed order. A serializer may add keys with no model field behind them
    (a cable's ends) in ``version_extra``: ``{key: fn(instance) -> value}``."""
    cached = _TRACKED.get(serializer_class)
    if cached is not None:
        return cached
    model = serializer_class.Meta.model
    extra = getattr(serializer_class, "version_extra", {})
    out = []
    for key, f in serializer_class().fields.items():
        if f.read_only or key in _NEVER or isinstance(f, serializers.HiddenField):
            continue
        if key in extra:
            out.append(Tracked(key, key, "extra"))
            continue
        if isinstance(f, serializers.ListSerializer):
            if hasattr(model, f.source):
                out.append(Tracked(key, f.source, "rows"))
            continue
        mf = _model_field(model, f.source)
        if mf is None:
            continue
        if getattr(mf, "many_to_many", False):
            kind = "set"
        elif isinstance(mf, models.ForeignKey):
            kind = "fk"
        elif not mf.concrete:
            continue
        else:
            kind = "map" if key == "custom_fields" else "atom"
        out.append(Tracked(key, mf.name, kind, mf))
    result = tuple(sorted(out, key=lambda t: t.key))
    _TRACKED[serializer_class] = result
    return result


def _canon(value):
    """One spelling per value, for a stored one and a validated one alike:
    ``Decimal("5.00")`` is ``5``, an object is its id, empty is empty."""
    if value is None or value == "" or value == [] or value == {}:
        return None
    if isinstance(value, bool):
        return value
    if isinstance(value, int):
        return f"n{value}"
    if isinstance(value, float | decimal.Decimal):
        try:
            return f"n{format(decimal.Decimal(str(value)).normalize(), 'f')}"
        except (decimal.InvalidOperation, ValueError):
            return str(value)
    if isinstance(value, models.Model):
        return str(value.pk)
    if isinstance(value, datetime.datetime):
        if value.tzinfo is not None:
            value = value.astimezone(datetime.UTC)
        # The forms' date and time fields hold no seconds.
        return value.replace(second=0, microsecond=0).isoformat()
    if isinstance(value, dict):
        return {str(k): _canon(v) for k, v in value.items()}
    if isinstance(value, list | tuple):
        return [_canon(v) for v in value]
    if isinstance(value, bytes | bytearray | memoryview):
        return hashlib.sha256(bytes(value)).hexdigest()
    return str(value)


def _rows(items, child) -> list:
    """Nested rows (a cabinet's rails) as their writable values, without ids:
    what a person edits, the same for a stored row and a validated one."""
    out = []
    for item in items:
        row = {}
        for name, f in child.fields.items():
            if f.read_only or name == "id":
                continue
            src = f.source
            row[src] = _canon(item.get(src) if isinstance(item, dict)
                              else getattr(item, src, None))
        out.append(row)
    return out


def _related_ids(instance, source: str) -> list[str]:
    if source == "tags":
        from core.tags import tags_of

        return sorted(str(t.pk) for t in tags_of(instance))
    return sorted(str(o.pk) for o in getattr(instance, source).all())


def _child(serializer_class, key):
    return serializer_class().fields[key].child


def stored_value(t: Tracked, instance, serializer_class):
    """The canonical stored value behind one write key."""
    if t.kind == "extra":
        return _canon(serializer_class.version_extra[t.key](instance))
    if t.kind == "fk":
        pk = getattr(instance, t.model_field.attname)
        return None if pk is None else str(pk)
    if t.kind == "set":
        return _related_ids(instance, t.source)
    if t.kind == "rows":
        rows = getattr(instance, t.source)
        # Rows of their own, or a list kept in a JSON field (a cable way's hops).
        rows = rows.all() if hasattr(rows, "all") else rows or []
        return _rows(rows, _child(serializer_class, t.key))
    if t.kind == "map":
        raw = getattr(instance, t.source)
        raw = raw if isinstance(raw, dict) else {}  # saved wrong once (#636)
        return {k: c for k, v in raw.items() if (c := _canon(v)) is not None}
    return _canon(getattr(instance, t.model_field.attname))


# ─── The tag ───────────────────────────────────────────────────────────


def _key() -> bytes:
    return hashlib.sha256(b"danbyte.edit-version:" + settings.SECRET_KEY.encode()).digest()


class _Digest:
    """Digests bound to one object, so equal values on two objects differ."""

    def __init__(self, instance):
        self.base = hashlib.blake2b(
            f"{instance._meta.label_lower}:{instance.pk}\x00".encode(),
            digest_size=_SIZE, key=_key(),
        )

    def __call__(self, name: str, value) -> bytes:
        h = self.base.copy()
        h.update(json.dumps([name, value], sort_keys=True, default=str).encode())
        return h.digest()


def _items(value) -> list | None:
    """The parts a set or map merges by, or None when there are too many."""
    if len(value) > _MAX_ITEMS:
        return None
    return sorted(value.items()) if isinstance(value, dict) else list(value)


def _b64(raw: bytes) -> str:
    return base64.urlsafe_b64encode(raw).rstrip(b"=").decode()


def _unb64(text: str) -> bytes:
    return base64.urlsafe_b64decode(text + "=" * (-len(text) % 4))


def _schema(fields) -> str:
    names = ",".join(f"{t.key}:{t.kind}" for t in fields)
    return _b64(hashlib.sha256(names.encode()).digest()[:3])


class State:
    """The editable state of one object: canonical values and its tag."""

    def __init__(self, instance, serializer_class):
        self.fields = tracked_fields(serializer_class)
        self.digest = _Digest(instance)
        self.values = {t.key: stored_value(t, instance, serializer_class) for t in self.fields}

    def etag(self) -> str:
        """``"<schema>.<field digests>.<items of the 1st set>.<of the 2nd>"``."""
        whole = b"".join(self.digest(t.key, self.values[t.key]) for t in self.fields)
        parts = [_schema(self.fields), _b64(whole)]
        for t in self.fields:
            if t.kind in ("set", "map"):
                items = _items(self.values[t.key])
                parts.append("~" if items is None else _b64(
                    b"".join(self.digest(f"{t.key}[]", i) for i in items)))
        return '"' + ".".join(parts) + '"'


@dataclass
class Seen:
    """What a client's tag says it was looking at."""

    whole: dict[str, bytes]
    items: dict[str, set[bytes] | None]


def _chunks(raw: bytes) -> list[bytes]:
    return [raw[i:i + _SIZE] for i in range(0, len(raw), _SIZE)]


def parse(tag: str, fields) -> Seen | None:
    """The digests in ``tag``, or None when this release cannot read it: made
    up, or handed out before an upgrade changed the type's fields."""
    schema, _, rest = tag.partition(".")
    parts = rest.split(".")
    merging = [t for t in fields if t.kind in ("set", "map")]
    if schema != _schema(fields) or len(parts) != 1 + len(merging):
        return None
    try:
        whole = _chunks(_unb64(parts[0]))
        items = {t.key: None if p == "~" else set(_chunks(_unb64(p)))
                 for t, p in zip(merging, parts[1:], strict=True)}
    except ValueError:
        return None
    if len(whole) != len(fields):
        return None
    return Seen({t.key: d for t, d in zip(fields, whole, strict=True)}, items)


def if_match(request) -> list[str] | None:
    """The versions the request accepts, without the quotes and the ``W/`` a
    compressing proxy (or our own gzip) adds. None when it names none, and
    for ``*``, which any existing object meets."""
    raw = (request.META.get("HTTP_IF_MATCH") or "").strip()
    if not raw or raw == "*":
        return None
    return _TAG.findall(raw) or [raw]


def etag_for(instance, serializer_class) -> str:
    return State(instance, serializer_class).etag()


# ─── The answer to a stale write ───────────────────────────────────────


class EditConflict(APIException):
    """412: the object changed since the version the caller sent."""

    status_code = drf_status.HTTP_412_PRECONDITION_FAILED
    default_detail = "This changed since you read it. Nothing was saved."
    default_code = "edit_conflict"

    def __init__(self, body: dict):
        super().__init__()
        # Set as it is: APIException would turn every value into a string.
        self.detail = body


def _shorten(text: str) -> str:
    text = " ".join(str(text).split())
    return text if len(text) <= _MAX_DISPLAY else text[: _MAX_DISPLAY - 1] + "…"


def _text(value) -> str:
    """A validated or represented value in words."""
    if value is None or value == "" or value == [] or value == {}:
        return ""
    if isinstance(value, bool):
        return "Yes" if value else "No"
    if isinstance(value, dict):
        for k in ("name", "display", "label", "cidr", "ip_address", "cid", "title"):
            if value.get(k):
                return _shorten(value[k])
        return _shorten(json.dumps(value, default=str, sort_keys=True))
    if isinstance(value, list | tuple | set):
        if all(isinstance(v, models.Model | str | int)
               or (isinstance(v, dict) and v.get("name")) for v in value):
            return _shorten(", ".join(_text(v) for v in value))
        return f"{len(value)} {'item' if len(value) == 1 else 'items'}"
    if isinstance(value, decimal.Decimal):
        return format(value.normalize(), "f")
    return _shorten(value)


def _choice(t: Tracked, value):
    flat = dict(getattr(t.model_field, "flatchoices", None) or [])
    if flat and isinstance(value, str | int) and value in flat:
        return str(flat[value])
    return _text(value)


class Conflict:
    """Compares three states of one object: what the caller had open, what
    they send, and what is stored now."""

    def __init__(self, view, instance, state: State, seen: Seen | None, data):
        self.view = view
        self.instance = instance
        self.state = state
        self.seen = seen
        self.data = data if hasattr(data, "get") else {}
        self.serializer = view.get_serializer(instance)
        #: The object as this reader may see it.
        self.current = dict(self.serializer.data)
        self.writer = view.get_serializer(instance, data=self.data, partial=True)

    # what the caller sends, spelled like the stored value

    def _clean(self, key):
        """The sent value as the field itself reads it, or as it was sent when
        the field refuses it. The row's rules are not run - the write will."""
        f = self.writer.fields.get(key)
        raw = self.data.get(key)
        if f is None:
            return raw
        try:
            if hasattr(self.data, "getlist"):
                raw = f.get_value(self.data)
            value = f.run_validation(raw)
            check = getattr(self.writer, f"validate_{key}", None)
            return check(value) if check else value
        except Exception:  # noqa: BLE001 - a bad value still is the caller's change
            return raw

    def _sent(self, t: Tracked, value):
        if t.kind == "extra":
            clean = getattr(type(self.writer), "version_extra_sent", {}).get(t.key)
            return _canon(clean(value) if clean else value)
        if t.kind == "set":
            return sorted(str(getattr(v, "pk", v)) for v in value or [])
        if t.kind == "rows":
            return _rows(value or [], self.writer.fields[t.key].child)
        if t.kind == "map":
            return {k: c for k, v in (value or {}).items() if (c := _canon(v)) is not None}
        return _canon(value)

    def _hidden(self, t: Tracked) -> bool:
        """Whether this reader is not shown the stored value: a field they
        lack the right to, a write-only one, a link out of their reach."""
        if t.kind in ("extra", "rows"):
            return False
        if t.source not in self.current and t.key not in self.current:
            # A link the type never answers with (a port template's device
            # type) is no secret; one it does, and not to this reader, is. A
            # plain value that is only ever written stays unsaid.
            shown = {n for n, f in self.serializer.fields.items() if not f.write_only}
            return t.kind not in ("fk", "set") or bool({t.source, t.key} & shown)
        return t.kind == "fk" and self.state.values[t.key] is not None \
            and self.current.get(t.source, self.current.get(t.key)) is None

    def _as_shown(self, t: Tracked, value) -> bool:
        shown = self.current.get(t.source, self.current.get(t.key))
        if t.kind == "fk":
            shown = shown.get("id") if isinstance(shown, dict) else shown
            return shown is not None and str(shown) == str(getattr(value, "pk", value))
        return t.kind == "atom" and (t.key in self.current or t.source in self.current) \
            and _canon(shown) == _canon(value)

    # words

    def _label(self, t: Tracked) -> str:
        from .field_labels import label_for_field, label_for_name

        if t.model_field is not None:
            return label_for_field(self.instance._meta.label_lower, t.model_field)
        name = re.sub(r"^set_", "", t.key)
        return label_for_name(f"{name[:-4]}s" if name.endswith("_ids") else name)

    def _theirs_text(self, t: Tracked) -> str:
        """The stored value as this reader may see it: a link to an object
        out of their reach is ``Hidden``, as the object itself shows it."""
        if t.kind == "extra" or t.kind == "rows":
            shown = self.current.get(f"{t.key}_terminations", self.current.get(t.key))
            return _text(shown)
        if t.source in self.current:
            shown = self.current[t.source]
            return "Hidden" if self._hidden(t) else _choice(t, shown)
        if t.key in self.current:
            return _choice(t, self.current[t.key])
        # Write-only: say that it changed, never what to.
        return "Changed"

    # the comparison

    def fields(self) -> list[dict]:
        """One entry per field that differs from what the caller had open:
        ``changed`` is ``theirs``, ``yours`` or ``both``."""
        if self.seen is None:
            return []
        out = []
        for t in self.state.fields:
            now, was = self.state.values[t.key], self.seen.whole[t.key]
            theirs = self.state.digest(t.key, now) != was
            sent = t.key in self.data
            yours, value, mine = False, None, None
            if sent:
                value = self._clean(t.key)
                try:
                    mine = self._sent(t, value)
                except Exception:  # noqa: BLE001 - not even the right shape
                    mine = {"invalid": str(value)}
                yours = self.state.digest(t.key, mine) != was
                if self._hidden(t):
                    # Said without comparing it to the stored value: the
                    # answer would tell a guess from a hit.
                    yours = _canon(value) is not None
                elif mine == now or (not theirs and self._as_shown(t, value)):
                    # Both ended at the same value, or it is what the object
                    # itself answers (a value derived where none is stored).
                    yours = False
            if not theirs and not yours:
                continue
            if not sent and self._hidden(t):
                # A field this reader is not shown (a contract's cost): the
                # version is stale, but which field is theirs to know.
                continue
            entry = {
                "field": t.key, "label": self._label(t),
                "changed": "both" if theirs and yours else "theirs" if theirs else "yours",
                "sent": sent,
            }
            if theirs and yours:
                self._merge(t, entry, value, mine, now)
            if t.kind == "map":
                self._name_parts(t, entry, mine, now)
            if entry["changed"] == "both" and "merged" not in entry:
                entry["yours"] = _choice(t, value)
                entry["theirs"] = self._theirs_text(t)
            out.append(entry)
        return out

    def _merge(self, t: Tracked, entry: dict, value, mine, now) -> None:
        """Two people's changes to one set or map, item by item: what each
        added stays, what each took away goes. Only a custom field both set
        to different values is left to choose (``items``)."""
        had = self.seen.items.get(t.key)
        if had is None or t.kind not in ("set", "map"):
            return
        if self.state.digest(t.key, now) != self.seen.whole[t.key] and _items(now) is None:
            return

        def known(item):
            return self.state.digest(f"{t.key}[]", item) in had

        if t.kind == "set":
            shown = self._shown_ids(t)
            if shown is None:
                return
            for v in value:  # in the type the API takes them in
                shown.setdefault(str(getattr(v, "pk", v)), getattr(v, "pk", v))
            keep = [i for i in now if i in mine or not known(i)]
            keep += [i for i in mine if i not in now and not known(i)]
            entry["merged"] = [shown[i] for i in keep]
            return
        stored = self.current.get(t.key)
        if not isinstance(stored, dict) or not isinstance(value, dict):
            return
        merged, clashes = {}, []
        for k in dict.fromkeys([*now, *mine]):
            in_now, in_mine = k in now, k in mine
            theirs = in_now and not known((k, now[k]))
            yours = in_mine and not known((k, mine[k]))
            if in_now and in_mine and theirs and yours and now[k] != mine[k]:
                clashes.append(k)
                merged[k] = value[k]
            elif theirs or (in_now and in_mine and not yours):
                merged[k] = stored.get(k)
            elif yours:
                merged[k] = value[k]
            # else: one side took it away and the other left it alone.
        entry["merged"] = merged
        if clashes:
            names = self._custom_labels(clashes)
            entry["items"] = [{
                "key": k, "label": names.get(k, k),
                "yours": _text(value[k]), "theirs": _text(stored.get(k)),
                "theirs_value": stored.get(k),
            } for k in clashes]

    def _name_parts(self, t: Tracked, entry: dict, mine, now) -> None:
        """Name the custom fields each side changed: "Owner" says more than
        "Custom fields"."""
        had = self.seen.items.get(t.key)
        if had is None:
            return

        def new(side) -> list[str]:
            return [k for k, v in side.items()
                    if self.state.digest(f"{t.key}[]", (k, v)) not in had]

        theirs = new(now)
        yours = new(mine) if isinstance(mine, dict) else []
        names = self._custom_labels({*theirs, *yours})
        entry["theirs_parts"] = [names.get(k, k) for k in theirs]
        entry["yours_parts"] = [names.get(k, k) for k in yours]

    def _shown_ids(self, t: Tracked) -> dict | None:
        """Stored ids in the type the API writes them, by their text; None
        when the reader is not shown the set, so it is not merged for them."""
        shown = self.current.get(t.source, self.current.get(t.key))
        if not isinstance(shown, list):
            return None
        ids = [o.get("id") if isinstance(o, dict) else o for o in shown]
        found = {str(i): i for i in ids}
        return found if set(self.state.values[t.key]) <= set(found) else None

    def _custom_labels(self, keys) -> dict:
        from customization.models import CustomField

        tenant_id = getattr(self.instance, "tenant_id", None)
        return dict(CustomField.objects.filter(tenant_id=tenant_id, key__in=keys)
                    .values_list("key", "label"))

    def body(self) -> dict:
        rows = self.fields()
        who = Attribution(self.view.request, self.instance)
        latest = None
        for row, t in ((r, self._tracked(r["field"])) for r in rows if r["changed"] != "yours"):
            by = who.of(t)
            row.update(by)
            if not by["automatic"] and (
                latest is None or (by["changed_at"] or "") > (latest["changed_at"] or "")
            ):
                latest = by
        return {
            "detail": EditConflict.default_detail,
            "code": EditConflict.default_code,
            "changed_by": latest["changed_by"] if latest else None,
            "changed_at": latest["changed_at"] if latest else None,
            # False: the tag is from before an upgrade, so what changed is
            # not known field by field.
            "comparable": self.seen is not None,
            # The version to send next, also the answer's ETag.
            "version": self.state.etag(),
            "fields": rows,
            "current": self.current,
        }

    def _tracked(self, key):
        return next(t for t in self.state.fields if t.key == key)


def person_for(reader, tenant, user_ids) -> dict[str, dict]:
    """``{user id: {"id", "name", "avatar"}}`` for those of ``user_ids`` that
    ``reader`` may see in ``tenant`` - the people pickers' rule. Everyone
    else is "another user" to them: absent here, and never named."""
    from auth_api.avatars import avatar_for
    from auth_api.people_api import tenant_members

    if tenant is None:
        return {}
    ids = {int(i) for i in user_ids if str(i).isdecimal()}
    if not ids:
        return {}
    rows = tenant_members(tenant, reader).filter(pk__in=ids).select_related("profile")
    return {
        str(u.pk): {
            "id": u.pk,
            "name": (u.get_full_name() or "").strip() or u.get_username(),
            "avatar": avatar_for(u),
        }
        for u in rows
    }


class Attribution:
    """Who last changed a field, from the change log.

    The log is only believed where its newest value for the field is the one
    stored now: a machine write that is not logged (a name from reverse DNS)
    must not be blamed on whoever set the field last month. A plain field the
    log cannot explain was therefore written by a machine, and a form may
    keep both sides without asking."""

    def __init__(self, request, instance):
        from audit.apps import AUDITED_MODELS
        from audit.models import ChangeLogEntry
        from audit.registry import _DYNAMIC_AUDITED

        self.request = request
        self.instance = instance
        label = instance._meta.label_lower
        self.audited = label in {m.lower() for m in (*AUDITED_MODELS, *_DYNAMIC_AUDITED)}
        self.entries = list(
            ChangeLogEntry.objects.filter(
                object_type=label, object_id=str(instance.pk), action="update",
                routine=False,
            ).order_by("-timestamp")[:50]
        )
        self._people = None

    def _person(self, user_id):
        if self._people is None:
            from .views import _get_active_tenant

            self._people = person_for(
                self.request.user, _get_active_tenant(self.request),
                {e.user_id for e in self.entries if e.user_id},
            )
        return self._people.get(str(user_id))

    def _explains(self, entry, t: Tracked) -> bool:
        from audit.signals import _is_secret, _ser

        change = (entry.changes or {}).get(t.source)
        if change is None:
            return False
        if t.model_field is None or t.kind == "set" or "changed_keys" in change \
                or "cut" in change \
                or _is_secret(self.instance, t.model_field):
            return True
        now = json.loads(json.dumps(_ser(getattr(self.instance, t.model_field.attname)),
                                    default=str))
        return change.get("new") == now

    def of(self, t: Tracked) -> dict:
        """``changed_by`` is ``{"id", "name", "avatar", "you"}``, or
        ``{"hidden": True}`` for a person the reader may not see; null when
        nobody is known. ``automatic``: no person did it."""
        entry = next((e for e in self.entries if self._explains(e, t)), None)
        if entry is None:
            unlogged = t.kind in ("set", "rows", "extra") or not self.audited
            return {"changed_by": None, "changed_at": None, "automatic": not unlogged}
        at = entry.timestamp.isoformat()
        if entry.user_id is None:
            # A sync, a check, an Outpost.
            return {"changed_by": None, "changed_at": at, "automatic": True}
        person = self._person(entry.user_id)
        you = entry.user_id == self.request.user.pk
        by = {**person, "you": you} if person else {"hidden": True}
        return {"changed_by": by, "changed_at": at, "automatic": False}


# ─── The viewset part ──────────────────────────────────────────────────


# A comment, not a docstring: the API schema would print it on every endpoint
# whose viewset has none.
#
# ``ETag`` on a single object, ``If-Match`` on its update and delete. Sits
# before the generic views in the MRO. The check runs in ``get_object()``,
# inside the write's transaction with the row locked, so an override of
# ``update`` or ``destroy`` is covered as long as it reaches ``super()``. A
# viewset whose reads and writes use different serializers names the one that
# writes in ``version_serializer_class``.
class EditVersionMixin:
    version_serializer_class = None

    def _version_class(self):
        cls = self.version_serializer_class or getattr(self, "serializer_class", None)
        if getattr(getattr(cls, "Meta", None), "model", None) is None:
            return None
        return cls if tracked_fields(cls) else None

    def get_object(self):
        obj = super().get_object()
        action = getattr(self, "action", None)
        if action in ("update", "partial_update"):
            obj = self._hold(obj)
        if action in ("update", "partial_update", "destroy"):
            obj = self._check_version(obj)
        self._version_obj = obj
        return obj

    def _hold(self, obj):
        """``obj`` as it is once nobody else can write it (#617). A save writes
        every field back, so one that was read a moment too early would undo what
        somebody else saved in between, or a renumbering its new address."""
        if not isinstance(obj, models.Model) or not connection.in_atomic_block:
            return obj
        # no_key: a check result naming this row may still be written.
        row = (type(obj)._base_manager.filter(pk=obj.pk)
               .select_for_update(no_key=True, of=("self",)).first())
        read = obj.__dict__
        if row is not None and all(
            read[f.attname] == getattr(row, f.attname)
            for f in obj._meta.concrete_fields if f.attname in read
        ):
            return obj
        # Changed, moved or gone since: through the view's own rules again.
        return super().get_object()

    def _check_version(self, obj):
        wanted = if_match(self.request)
        cls = self._version_class()
        if wanted is None or cls is None or not isinstance(obj, cls.Meta.model):
            return obj
        rows = type(obj)._base_manager.filter(pk=obj.pk)
        if connection.in_atomic_block:
            # no_key: a check result naming this row may still be written.
            rows = rows.select_for_update(no_key=True, of=("self",))
        row = rows.first()
        if row is None:
            return obj
        state = State(row, cls)
        if state.etag().strip('"') in wanted:
            return obj
        obj = super().get_object()
        self._version_tag = state.etag()
        raise EditConflict(Conflict(
            self, obj, state, parse(wanted[0], state.fields),
            self.request.data if self.request.method != "DELETE" else {},
        ).body())

    def update(self, request, *args, **kwargs):
        # Always: see _hold.
        with transaction.atomic():
            return super().update(request, *args, **kwargs)

    def destroy(self, request, *args, **kwargs):
        if if_match(request) is None:
            return super().destroy(request, *args, **kwargs)
        with transaction.atomic():
            return super().destroy(request, *args, **kwargs)

    def finalize_response(self, request, response, *args, **kwargs):
        response = super().finalize_response(request, response, *args, **kwargs)
        tag = getattr(self, "_version_tag", None)
        action = getattr(self, "action", None)
        if tag is None and response.status_code == drf_status.HTTP_200_OK:
            obj = getattr(self, "_version_obj", None)
            if action == "retrieve":
                tag = self._tag_of(obj)
            elif action in ("update", "partial_update") and obj is not None:
                # From the database: the instance in hand may still carry the
                # links it was loaded with.
                tag = self._tag_of(type(obj)._base_manager.filter(pk=obj.pk).first())
                self._announce_save(obj, tag)
        if tag:
            response["ETag"] = tag
        return response

    def _tag_of(self, obj) -> str | None:
        cls = self._version_class()
        if obj is None or cls is None or not isinstance(obj, cls.Meta.model):
            return None
        return etag_for(obj, cls)

    def _announce_save(self, obj, tag) -> None:
        """Tell whoever else has this object open that it was just saved."""
        from .presence_views import announce_save

        announce_save(self.request, obj, tag)


# ─── Bulk edit ─────────────────────────────────────────────────────────


def versioned_bulk(bulk_update):
    """Let a ``bulk-update`` take ``versions``: ``{id: etag}`` for any of its
    ``ids``. Rows that changed since are left alone and named in the answer's
    ``skipped`` (``[{id, name}]``) instead of failing the rest. Without
    ``versions`` nothing changes."""

    @functools.wraps(bulk_update)
    def inner(self, request, *args, **kwargs):
        data = request.data if isinstance(request.data, dict) else {}
        versions = data.get("versions")
        if versions is None:
            return bulk_update(self, request, *args, **kwargs)
        if not isinstance(versions, dict):
            raise ValidationError({"versions": 'Send an object: {"<id>": "<etag>"}.'})
        with transaction.atomic():
            skipped = _stale_rows(self, versions)
            gone = {row["id"] for row in skipped}
            ids = data.get("ids")
            if gone and isinstance(ids, list):
                data["ids"] = [i for i in ids if str(i).lower() not in gone]
                if not data["ids"]:
                    return Response({"updated": 0, "skipped": skipped})
            response = bulk_update(self, request, *args, **kwargs)
            if response.status_code >= 400:
                transaction.set_rollback(True)
            elif isinstance(response.data, dict):
                response.data["skipped"] = skipped
            return response

    return inner


def _stale_rows(view, versions: dict) -> list[dict]:
    cls = view._version_class()
    model = cls.Meta.model
    wanted = {}
    for pk, tag in versions.items():
        try:
            wanted[model._meta.pk.to_python(pk)] = str(tag)
        except DjangoValidationError:
            raise ValidationError({"versions": f"«{pk}» is not an id."}) from None
    # The caller's own rows only: another tenant's id is neither locked nor
    # named.
    mine = view.get_queryset().filter(pk__in=list(wanted)).order_by().values("pk")
    links = [t.source for t in tracked_fields(cls) if t.kind in ("set", "rows")]
    rows = list(model._base_manager.filter(pk__in=mine).order_by("pk")
                .select_for_update(no_key=True, of=("self",)).prefetch_related(*links))
    return [
        {"id": str(row.pk), "name": str(row)} for row in rows
        if etag_for(row, cls).strip('"') not in (_TAG.findall(wanted[row.pk]) or [wanted[row.pk]])
    ]
