"""Danbyte as it will be: the ordinary pages, with a change set's rows laid over
the tables (#582).

A review runs the whole set and undoes it. Before it does, :class:`After` reads
the rows as the set leaves them, and they are kept (:class:`~planning.models.
AfterRow`): a new row whole, a changed one with only what changed, a deleted
one by its id.

:func:`looking` answers one request with them. It changes no row. Each query is
given, in front, a named query for every table the set touches::

    WITH "api_site" AS NOT MATERIALIZED (
        SELECT * FROM public."api_site" WHERE id <> ALL (…touched…)
        UNION ALL …changed rows, the live row with the change on top…
        UNION ALL …new rows…)
    SELECT … FROM "api_site" …

An unqualified name means the named query, so the view, its permissions, its
filters and its counts all work on "live plus the set" without knowing of it.
PostgreSQL folds the named query into the statement and keeps using the
table's indexes.

The other way, writing the rows in and rolling back, was measured against this:
it held the live rows a colleague wanted to save, and left hundreds of dead
rows behind per page. Here nothing is locked and nothing written; the
transaction is read only. :mod:`core.looking` keeps what is worked out along
the way from the shared caches.
"""
from __future__ import annotations

import contextlib
import json
import re
from functools import cache

from django.db import connection, transaction
from django.db.models import BooleanField, CharField, IntegerField, TextField, UUIDField

from auth_api import rbac
from core import looking as private_looking
from core.looking import NotHere
from core.row_journal import RowJournal, model_of_table

from .models import AfterRow, ChangeSet

#: Rows that follow from others and that lists read: stored with the rest.
_DERIVED = {"api.searchentry", "api.deviceportstat", "api.macsummary"}

#: More touched live rows than this are named by a subquery, not one by one.
_INLINE = 400

#: How long one page may take of the database.
TIMEOUT = "15s"

NEW, CHANGED, GONE = AfterRow.Kind.NEW, AfterRow.Kind.CHANGED, AfterRow.Kind.GONE


def shown(model) -> bool:
    """Whether the rows of ``model`` are part of the picture."""
    from . import undo

    return model._meta.label_lower in _DERIVED or undo.wants(model) == "copy"


# ─── Reading the rows, before a trial is undone ──────────────────────────────

class After(RowJournal):
    """Follows a trial with ``connection.execute_wrapper``: which tables it
    writes, and which rows it deletes. Then :meth:`read` finds the rows it
    wrote by the transaction that did."""

    def __init__(self):
        super().__init__(lambda model: "copy" if shown(model) else None)
        self.tables: dict = {}
        self.gone: dict = {}
        self.step = 1
        self._since = None

    @contextlib.contextmanager
    def following(self):
        with connection.cursor() as cur:
            cur.execute("SELECT pg_current_xact_id()::text::numeric % 4294967296")
            self._since = str(int(cur.fetchone()[0]))
        with connection.execute_wrapper(self):
            yield self

    def _look(self, sql, params, many):
        head = sql.lstrip()[:6].upper()
        if head in ("INSERT", "UPDATE"):
            m = re.match(r'\s*(?:INSERT INTO|UPDATE) "([^"]+)"', sql, re.I)
            model = model_of_table(m[1]) if m else None
            if model is not None and shown(model):
                self.tables[model._meta.db_table] = model
        elif head == "DELETE":
            super()._look(sql, params, many)

    def _delete(self, model, want, sql, params, _m):
        self.tables[model._meta.db_table] = model
        rows = self._rows(model, sql, params)
        if rows:
            self.gone.setdefault(model._meta.db_table, set()).update(
                str(pk) for pk in rows.values_list("pk", flat=True))

    def read(self, tenant) -> dict:
        """``{model: ([row, …], [id, …])}`` as the trial leaves them. Inside
        its transaction."""
        from api import list_summaries

        with connection.execute_wrapper(self):
            for kind in list_summaries.kinds():
                list_summaries.flush(kind, tenant)
        out = {}
        for table, model in self.tables.items():
            with connection.cursor() as cur:
                cur.execute(
                    f'SELECT to_jsonb(t)::text FROM "{table}" t '
                    "WHERE age(t.xmin) <= age(%s::text::xid)", [self._since])
                rows = [json.loads(r[0]) for r in cur.fetchall()]
            here = {str(r[model._meta.pk.column]) for r in rows}
            out[model] = (rows, sorted(self.gone.get(table, set()) - here))
        return out


def rows_of(found) -> list[AfterRow]:
    """What to keep of :meth:`After.read`, against the live rows: called once
    the trial is undone."""
    out = []
    for model, (rows, gone) in found.items():
        table, pk = model._meta.db_table, model._meta.pk.column
        ids = [str(r[pk]) for r in rows]
        live = {}
        if ids or gone:
            with connection.cursor() as cur:
                cur.execute(
                    f'SELECT "{pk}"::text, to_jsonb(t)::text FROM "{table}" t '
                    f'WHERE "{pk}" = ANY(%s::{_type(model)}[])', [[*ids, *gone]])
                live = {k: json.loads(v) for k, v in cur.fetchall()}
        secret = _secrets(model)
        for key, row in zip(ids, rows, strict=True):
            was = live.get(key)
            if was is None:
                # A credential stays out; where it is text, as if left blank.
                out.append(AfterRow(table=table, key=key, kind=NEW, row={
                    k: secret.get(k, v) for k, v in row.items()}))
                continue
            diff = {k: v for k, v in row.items() if was.get(k) != v and k not in secret}
            if diff.keys() - {"updated_at", "refreshed_at", "indexed_at"}:
                out.append(AfterRow(table=table, key=key, kind=CHANGED, row=diff))
        out += [AfterRow(table=table, key=key, kind=GONE) for key in gone if key in live]
    return out


def _secrets(model) -> dict:
    """Columns that are never stored here: credentials."""
    from .undo import _is_secret

    return {f.column: None if f.null or not isinstance(f, (CharField, TextField)) else ""
            for f in model._meta.concrete_fields if _is_secret(model, f)}


def _type(model) -> str:
    pk = model._meta.pk
    while pk.remote_field:
        pk = pk.target_field
    return "uuid" if isinstance(pk, UUIDField) else (
        "bigint" if isinstance(pk, IntegerField) and not isinstance(pk, BooleanField) else "text")


@transaction.atomic
def keep(cs, rows, revision) -> None:
    """The set looks like this at ``revision``; what was kept before goes."""
    AfterRow.objects.filter(change_set=cs).delete()
    for row in rows:
        row.change_set = cs
    AfterRow.objects.bulk_create(rows, batch_size=1000)
    ChangeSet.objects.filter(pk=cs.pk).update(after_revision=revision)


# ─── Laying them over the tables ─────────────────────────────────────────────

class _Overlay:
    """The wrapper that puts the named queries in front of a statement."""

    def __init__(self, cs):
        self.cs = cs
        self.queries: dict[str, str] = {}
        with connection.cursor() as cur:
            cur.execute("SELECT current_schema()")
            schema = connection.ops.quote_name(cur.fetchone()[0])
            cur.execute(
                f'SELECT "table", kind, count(*), CASE WHEN kind <> %s AND count(*) <= {_INLINE} '
                f"THEN array_to_json(array_agg(key))::text END "
                f'FROM "{AfterRow._meta.db_table}" WHERE change_set_id = %s '
                f'GROUP BY "table", kind', [NEW, cs.pk])
            by_table: dict = {}
            for table, kind, n, keys in cur.fetchall():
                by_table.setdefault(table, {})[kind] = (n, json.loads(keys) if keys else None)
        for table, kinds in by_table.items():
            model = model_of_table(table)
            if model is not None:  # a table that is gone since
                self.queries[table] = self._query(schema, model, kinds)
        names = "|".join(re.escape(t) for t in sorted(self.queries, key=len, reverse=True))
        self._names = re.compile(rf'(?<![\w."]){names and "(?:" + names + ")"}(?![\w])|"({names})"'
                                 if names else r"(?!)")

    def _query(self, schema, model, kinds) -> str:
        table, pk, as_ = model._meta.db_table, model._meta.pk.column, _type(model)
        real, kept = f'{schema}."{table}"', f'{schema}."{AfterRow._meta.db_table}"'
        mine = f"o.change_set_id = '{self.cs.pk}'::uuid AND o.\"table\" = '{table}'"
        arms = []
        touched = [k for k in (CHANGED, GONE) if k in kinds]
        where = ""
        if touched:
            named = [kinds[k][1] for k in touched]
            if None in named:
                where = (f' WHERE NOT EXISTS (SELECT 1 FROM {kept} o WHERE {mine} AND '
                         f"o.kind <> '{NEW}' AND o.key = t.\"{pk}\"::text)")
            else:
                ids = ",".join("'" + key.replace("'", "''") + "'" for keys in named for key in keys)
                where = f' WHERE t."{pk}" <> ALL (ARRAY[{ids}]::{as_}[])'
        # Column by column and not as one record: PostgreSQL then reads only
        # those a query asks for, and filters on them early. With 4,000 new
        # ports that is 2 ms a query instead of 25.
        columns = _columns(real)
        names = ", ".join(f'"{c}"' for c, _t in columns)
        arms.append(f"SELECT {names} FROM {real} t{where}")
        if CHANGED in kinds:
            each = ", ".join(
                f"CASE WHEN o.row ? '{c}' THEN {_cast(real, c, t)} ELSE t.\"{c}\" END AS \"{c}\""
                for c, t in columns)
            arms.append(f"SELECT {each} FROM {kept} o JOIN {real} t ON t.\"{pk}\" = o.key::{as_} "
                        f"WHERE {mine} AND o.kind = '{CHANGED}'")
        if NEW in kinds:
            each = ", ".join(f'{_cast(real, c, t)} AS "{c}"' for c, t in columns)
            arms.append(f"SELECT {each} FROM {kept} o WHERE {mine} AND o.kind = '{NEW}'")
        return f'"{table}" AS NOT MATERIALIZED ({" UNION ALL ".join(arms)})'

    def __call__(self, execute, sql, params, many, context):
        text = str(sql)
        head = _HEAD.match(text)
        word = head[1].upper() if head else ""
        if word not in _READS or _LOCKS.search(text):
            raise NotHere(f"{word or 'This'} is not for looking.")
        if word in ("SELECT", "WITH"):
            tables = sorted({m[1] or m[0] for m in self._names.finditer(text)})
            if tables:
                first = ", ".join(self.queries[t] for t in tables)
                if params:
                    first = first.replace("%", "%%")
                own = _WITH.match(text)
                text = (f"WITH {own[1] or ''}{first}, {text[own.end():]}" if own
                        else f"WITH {first} {text}")
        return execute(text, params, many, context)


@cache
def _columns(table: str) -> tuple:
    """``(name, type)`` of each column, in order. As fixed as the schema, which
    only an upgrade changes, and that starts a new process."""
    with connection.cursor() as cur:
        cur.execute(
            "SELECT attname, format_type(atttypid, atttypmod) FROM pg_attribute "
            "WHERE attrelid = %s::regclass AND attnum > 0 AND NOT attisdropped "
            "ORDER BY attnum", [table])
        return tuple(cur.fetchall())


def _cast(table: str, column: str, as_: str) -> str:
    """One column out of a kept row, as the table has it."""
    if as_ == "jsonb":
        return f"NULLIF(o.row->'{column}', 'null'::jsonb)"
    if as_.endswith("[]"):
        return (f"(jsonb_populate_record(NULL::{table}, jsonb_build_object("
                f"'{column}', o.row->'{column}'))).\"{column}\"")
    return f"(o.row->>'{column}')::{as_}"


_LOCKS = re.compile(r"\bFOR (?:NO KEY )?(?:UPDATE|SHARE)\b|\bFOR KEY SHARE\b")
_HEAD = re.compile(r"[\s(]*([A-Za-z]+)")
_WITH = re.compile(r"\s*WITH\s+(RECURSIVE\s+)?", re.I)
_READS = frozenset({"SELECT", "WITH", "SAVEPOINT", "RELEASE", "ROLLBACK", "SET", "SHOW", "VALUES",
                    "EXPLAIN", "DECLARE", "FETCH", "CLOSE"})


class _Over(Exception):
    pass


@contextlib.contextmanager
def looking(cs):
    """Every query of the block sees live data with ``cs`` merged. Read only,
    undone, and private: see the module and :mod:`core.looking`."""
    features = connection.features
    had = features.__dict__.get("allows_group_by_selected_pks")
    try:
        with transaction.atomic(), private_looking.private(), rbac.short_memo():
            with connection.cursor() as cur:
                cur.execute(f"SET LOCAL statement_timeout = '{TIMEOUT}'")
                cur.execute("SET LOCAL jit = off")
                cur.execute("SET LOCAL transaction_read_only = on")
            overlay = _Overlay(cs)
            # Grouping by a primary key alone is a table's privilege; a named
            # query has none.
            features.allows_group_by_selected_pks = False
            with connection.execute_wrapper(overlay):
                yield
            raise _Over
    except _Over:
        pass
    finally:
        if had is None:
            features.__dict__.pop("allows_group_by_selected_pks", None)
        else:
            features.allows_group_by_selected_pks = had


__all__ = ["After", "keep", "looking", "rows_of", "shown"]
