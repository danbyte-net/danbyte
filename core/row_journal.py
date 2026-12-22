"""What a stretch of work changes in the database, as rows: the state of every
row before it was updated or deleted.

Signals and the change log see a part of it: ``bulk_update``, ``update()`` and
the cascades of a delete pass both by. Every statement passes the database
connection, so :class:`RowJournal` listens there: ahead of an ``UPDATE`` or a
``DELETE`` it reads the rows the statement is about to touch.

It keeps rows per *step*, so that undoing the steps from last to first gives
back exactly what was there (:mod:`planning.undo`). Values are kept as JSON
takes them; :func:`encode` and :func:`decode` are each other's inverse.
"""
from __future__ import annotations

import datetime
import decimal
import re
import uuid
from functools import cache

from django.apps import apps
from django.db import connection
from django.db.models import GeneratedField, IntegerField

_UPDATE = re.compile(r'\s*UPDATE "(?P<table>[^"]+)" SET ')
_DELETE = re.compile(r'\s*DELETE FROM "(?P<table>[^"]+)"(?: WHERE |$)')
_INSERT = re.compile(r'\s*INSERT INTO "(?P<table>[^"]+)" \((?P<columns>[^)]*)\)')


@cache
def model_of_table(table: str):
    for model in apps.get_models(include_auto_created=True):
        if model._meta.db_table == table and not model._meta.proxy:
            return model
    return None


def columns(model) -> list:
    """The columns a row is made of; computed ones come by themselves."""
    return [f for f in model._meta.concrete_fields if not isinstance(f, GeneratedField)]


def encode(value):
    if value is None or isinstance(value, (bool, int, float, str)):
        return value
    if isinstance(value, dict):
        return {str(k): encode(v) for k, v in value.items()}
    if isinstance(value, (list, tuple, set)):
        return [encode(v) for v in value]
    if isinstance(value, (datetime.datetime, datetime.date, datetime.time)):
        return value.isoformat()
    if isinstance(value, (uuid.UUID, decimal.Decimal)):
        return str(value)
    return str(value)


def decode(field, value):
    return None if value is None else field.to_python(value)


def row_of(obj, fields=None) -> dict:
    return {f.attname: encode(f.value_from_object(obj)) for f in fields or columns(type(obj))}


def _where(sql: str) -> int:
    """Where the statement's own ``WHERE`` starts, past any inside brackets or
    quotes; -1 without one."""
    depth, quote = 0, ""
    for i, ch in enumerate(sql):
        if quote:
            quote = "" if ch == quote else quote
        elif ch in "'\"":
            quote = ch
        elif ch == "(":
            depth += 1
        elif ch == ")":
            depth -= 1
        elif depth == 0 and ch == " " and sql.startswith(" WHERE ", i):
            return i
    return -1


class RowJournal:
    """Use with ``connection.execute_wrapper``. ``wants(model)`` says what to
    do with a table's rows: ``"copy"`` them, ``"count"`` those deleted, or
    None. Nothing is kept outside a step."""

    def __init__(self, wants):
        self.wants = wants
        self.step = None
        #: step -> {(label, pk): row before the step}
        self.updated: dict = {}
        #: step -> [(label, row)]
        self.deleted: dict = {}
        #: step -> {label: rows deleted that are not copied}
        self.left: dict = {}
        self._made: set = set()
        self._busy = False
        #: Set when a statement could not be read; the journal has a hole then.
        self.hole = ""

    def __call__(self, execute, sql, params, many, context):
        if self.step is not None and not self._busy and not self.hole:
            self._busy = True
            try:
                self._look(str(sql), params, many)
            finally:
                self._busy = False
        return execute(sql, params, many, context)

    def _look(self, sql, params, many):
        for pattern, seen in ((_UPDATE, self._update), (_DELETE, self._delete),
                              (_INSERT, self._insert)):
            m = pattern.match(sql)
            if m is None:
                continue
            model = model_of_table(m["table"])
            want = self.wants(model) if model is not None else None
            if want is None:
                return
            # The savepoint: a read that fails must not take the work with it.
            with connection.cursor() as cur:
                cur.execute("SAVEPOINT row_journal")
                try:
                    if many:
                        raise ValueError("executemany")
                    seen(model, want, sql, list(params or ()), m)
                except Exception as exc:  # noqa: BLE001 - the work itself goes on
                    cur.execute("ROLLBACK TO SAVEPOINT row_journal")
                    self.hole = f"{model._meta.label_lower}: {exc}"[:300]
                cur.execute("RELEASE SAVEPOINT row_journal")
            return

    def _rows(self, model, sql, params):
        """The rows the statement's own condition matches."""
        at = _where(sql)
        tail = sql[at:] if at >= 0 else ""
        n = tail.replace("%%", "").count("%s")
        pk = model._meta.pk
        with connection.cursor() as cur:
            cur.execute(f'SELECT "{model._meta.db_table}"."{pk.column}" '
                        f'FROM "{model._meta.db_table}"{tail}',
                        params[len(params) - n:] if n else None)
            pks = [r[0] for r in cur.fetchall()]
        return model._base_manager.filter(pk__in=pks) if pks else ()

    def _update(self, model, want, sql, params, _m):
        if want != "copy":
            return
        label = model._meta.label_lower
        mine = self.updated.setdefault(self.step, {})
        for obj in self._rows(model, sql, params):
            key = (label, encode(obj.pk))
            if key not in mine and key not in self._made:
                mine[key] = row_of(obj)

    def _delete(self, model, want, sql, params, _m):
        label = model._meta.label_lower
        rows = self._rows(model, sql, params)
        if want != "copy":
            n = rows.count() if rows else 0
            if n:
                left = self.left.setdefault(self.step, {})
                left[label] = left.get(label, 0) + n
            return
        before = self.updated.setdefault(self.step, {})
        for obj in rows:
            key = (label, encode(obj.pk))
            if key not in self._made:
                # As it was when the step began: a cascade may have emptied a
                # reference of it first.
                self.deleted.setdefault(self.step, []).append(
                    (label, before.pop(key, None) or row_of(obj)))

    def _insert(self, model, _want, _sql, params, m):
        """Rows made on the way are no earlier state: remember them."""
        names = [c.strip().strip('"') for c in m["columns"].split(",")]
        if model._meta.pk.column not in names or isinstance(model._meta.pk, IntegerField):
            return
        at = names.index(model._meta.pk.column)
        if len(params) == len(names) and isinstance(params[at], list):
            ids = params[at]  # one array per column
        elif len(params) % len(names) == 0:
            ids = params[at::len(names)]
        else:
            raise ValueError("an INSERT with computed values")
        self._made |= {(model._meta.label_lower, encode(i)) for i in ids}

    def changed(self, step) -> list:
        """``(label, pk, {column: [before, after]})`` of the rows a step updated
        and left in place, as they are now."""
        out = []
        by_label: dict = {}
        for (label, pk), row in self.updated.get(step, {}).items():
            by_label.setdefault(label, {})[pk] = row
        for label, rows in by_label.items():
            model = apps.get_model(label)
            for obj in model._base_manager.filter(pk__in=list(rows)):
                was, now = rows[encode(obj.pk)], row_of(obj)
                diff = {c: [was[c], now[c]] for c in was if was[c] != now[c]}
                if diff:
                    out.append((label, encode(obj.pk), diff))
        return out
