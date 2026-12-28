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
import uuid
from functools import cache

from django.db import DatabaseError, connection, transaction
from django.db.models import BooleanField, CharField, IntegerField, TextField, UUIDField

from api import list_summaries
from auth_api import rbac
from core import looking as private_looking
from core.looking import NotHere
from core.row_journal import RowJournal, model_of_table

from .models import AfterRow, ChangeSet

#: Rows that follow from others and that lists read: stored with the rest. By
#: the columns that say what they are about: live may work out its own row for
#: the same thing after the set's was kept, and the set's goes first.
_DERIVED = {
    "api.searchentry": ("object_type", "object_id"),
    "api.deviceportstat": ("device_id",),
    "api.macsummary": ("tenant_id", "key"),
}

#: More touched live rows than this are named by a subquery, not one by one.
_INLINE = 400

#: How long one page may take of the database.
TIMEOUT = "15s"

NEW, CHANGED, GONE = AfterRow.Kind.NEW, AfterRow.Kind.CHANGED, AfterRow.Kind.GONE


#: What decides who may do what is read as it is live.
_RIGHTS = {"core.tenantsettings", "core.sitesettings", "core.deploymentsettings"}


def shown(model) -> bool:
    """Whether the rows of ``model`` are part of the picture."""
    from . import undo

    if model._meta.label_lower in _RIGHTS:
        return False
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
        self.marked: dict = {}
        self._since = None

    @contextlib.contextmanager
    def following(self):
        # In a savepoint of its own: whatever it writes has an id from here on.
        with transaction.atomic():
            with connection.cursor() as cur:
                cur.execute("SELECT (pg_snapshot_xmax(pg_current_snapshot())::text::numeric "
                            "% 4294967296)::bigint::text")
                self._since = cur.fetchone()[0]
            with (list_summaries.hearing() as self.marked,
                  connection.execute_wrapper(self)):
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
        with connection.execute_wrapper(self):
            for kind in list_summaries.kinds():
                list_summaries.refresh_heard(kind, tenant, self.marked)
        out = {}
        for table, model in self.tables.items():
            with connection.cursor() as cur:
                cur.execute(
                    f'SELECT to_jsonb(t)::text FROM "{table}" t '
                    # Written since, and by this transaction: what somebody
                    # else saved meanwhile is no longer in progress.
                    "WHERE age(t.xmin) <= age(%s::text::xid) AND pg_xact_status(("
                    "pg_current_xact_id()::text::numeric - age(t.xmin))::text::xid8"
                    ") = 'in progress'", [self._since])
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


def forget(cs) -> None:
    """There is nothing left to look forward to: merged, or closed."""
    AfterRow.objects.filter(change_set=cs).delete()
    ChangeSet.objects.filter(pk=cs.pk).update(after_revision=None)
    cs.after_revision = None


# ─── Laying them over the tables ─────────────────────────────────────────────

class _Overlay:
    """The wrapper that puts the named queries in front of a statement."""

    def __init__(self, cs, hidden=None):
        """``hidden``: ``{table: keys}`` this reader is not shown."""
        self.cs, self.hidden = cs, hidden or {}
        self.queries: dict[str, str] = {}
        self.reads: dict[str, list] = {}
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
                keys = json.loads(keys) if keys else None
                if keys and table in self.hidden:
                    keys = [k for k in keys if k not in self.hidden[table]]
                by_table.setdefault(table, {})[kind] = (n, keys)
        for table, kinds in by_table.items():
            model = model_of_table(table)
            if model is not None:  # a table that is gone since
                self.queries[table] = self._query(schema, model, kinds)
        # A view reads its own tables, which are the live ones: it becomes a
        # named query too, after those it reads.
        for view, text in _views():
            if any(re.search(rf"\b{re.escape(t)}\b", text) for t in self.queries):
                self.queries[view] = f'"{view}" AS NOT MATERIALIZED ({text})'
                self.reads[view] = [t for t in self.queries
                                    if t != view and re.search(rf"\b{re.escape(t)}\b", text)]
        names = "|".join(re.escape(t) for t in sorted(self.queries, key=len, reverse=True))
        self._names = re.compile(rf'(?<![\w"])(?:{names})(?![\w"])|"(?:{names})"'
                                 if names else r"(?!)")
        # Named with its schema a table is the live one, whatever is in front.
        self._past = re.compile(rf'(?:\bpublic|{re.escape(schema)})"?\s*\.\s*"?(?:{names})\b'
                                if names else r"(?!)")

    def _query(self, schema, model, kinds) -> str:
        table, pk, as_ = model._meta.db_table, model._meta.pk.column, _type(model)
        real, kept = f'{schema}."{table}"', f'{schema}."{AfterRow._meta.db_table}"'
        mine = f"o.change_set_id = '{self.cs.pk}'::uuid AND o.\"table\" = '{table}'"
        if self.hidden.get(table):
            ids = ",".join(f"'{_IDS[as_](key)}'" for key in sorted(self.hidden[table]))
            mine += f" AND o.key <> ALL (ARRAY[{ids}]::text[])"
        arms = []
        touched = [k for k in (CHANGED, GONE) if k in kinds]
        where = ""
        if touched:
            named = [kinds[k][1] for k in touched]
            as_id = _IDS.get(as_)
            if None in named or as_id is None:
                where = (f' WHERE NOT EXISTS (SELECT 1 FROM {kept} o WHERE {mine} AND '
                         f"o.kind <> '{NEW}' AND o.key = t.\"{pk}\"::text)")
            else:
                ids = ",".join(f"'{as_id(key)}'" for keys in named for key in keys)
                where = f' WHERE t."{pk}" <> ALL (ARRAY[{ids}]::{as_}[])'
        # Column by column and not as one record: PostgreSQL then reads only
        # those a query asks for, and filters on them early. With 4,000 new
        # ports that is 2 ms a query instead of 25.
        columns = _columns(real)
        about = _DERIVED.get(model._meta.label_lower)
        if NEW in kinds and about:
            of = dict(columns)
            same = " AND ".join(f't."{c}" = {_cast(real, c, of[c])}' for c in about)
            where += (f"{' AND' if where else ' WHERE'} NOT EXISTS (SELECT 1 FROM {kept} o "
                      f"WHERE {mine} AND o.kind = '{NEW}' AND {same})")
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
            tables = {m[0].strip('"') for m in self._names.finditer(text)}
            for table in list(tables):
                tables.update(self.reads.get(table, ()))
            # In the order they were laid: a view after its tables.
            tables = [t for t in self.queries if t in tables]
            if ";" in text and ";" in _QUOTED.sub("", text).rstrip("; \n"):
                raise NotHere("Two statements in one: only the first would show the set.")
            if self._past.search(text):
                raise NotHere("A table named with its schema shows live rows.")
            if tables:
                first = ", ".join(self.queries[t] for t in tables)
                if params:
                    first = first.replace("%", "%%")
                own = _WITH.match(text)
                text = (f"WITH {own[1] or ''}{first}, {text[own.end():]}" if own
                        else f"WITH {first} {text}")
        try:
            return execute(text, params, many, context)
        except DatabaseError as exc:
            code = getattr(exc.__cause__, "pgcode", None)
            if code in _REFUSED:
                raise NotHere(_REFUSED[code]) from exc
            raise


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


@cache
def _views() -> tuple:
    """``(name, query)`` of the database's views, those they read first. The
    query names its tables without their schema, as this connection finds them."""
    with connection.cursor() as cur:
        cur.execute(
            "SELECT relname, pg_get_viewdef(oid) FROM pg_class WHERE relkind IN ('v', 'm') "
            "AND relnamespace = current_schema()::regnamespace ORDER BY oid")
        return tuple((name, text.strip().rstrip(";")) for name, text in cur.fetchall())


def _cast(table: str, column: str, as_: str) -> str:
    """One column out of a kept row, as the table has it."""
    if as_ == "jsonb":
        return f"NULLIF(o.row->'{column}', 'null'::jsonb)"
    if as_.endswith("[]"):
        return (f"(jsonb_populate_record(NULL::{table}, jsonb_build_object("
                f"'{column}', o.row->'{column}'))).\"{column}\"")
    return f"(o.row->>'{column}')::{as_}"


#: Ids go into the statement as what they are, a UUID or a number, and never as
#: the text they are kept as. Nothing else of the set is in it: names and values
#: stay in the kept rows and are read from there.
_IDS = {"uuid": uuid.UUID, "bigint": int}


def hidden_from(user, tenant, cs) -> dict:
    """``{table: keys}`` of the kept rows this reader must not be shown: what
    the set does to an object they can't see live, also where it would bring
    that object within their sight. New objects are not in here: their own
    site and the reader's rights decide, as for any row."""
    from auth_api.object_types import is_registered, slug_for_model

    if user.is_superuser:
        return {}
    changed: dict = {}
    for table, key in AfterRow.objects.filter(change_set=cs).exclude(kind=NEW).values_list(
            "table", "key"):
        changed.setdefault(table, set()).add(key)
    out: dict = {}

    def unseen(model, keys) -> set:
        """Those of ``keys`` that are live and not for this reader."""
        rows = model._base_manager.filter(pk__in=keys)
        seen = rbac.restrict_queryset(rows, user, tenant, slug_for_model(model), "view")
        return ({str(k) for k in rows.values_list("pk", flat=True)}
                - {str(k) for k in seen.values_list("pk", flat=True)})

    away: set = set()
    for table, keys in changed.items():
        model = model_of_table(table)
        if model is None or model._meta.label_lower in _DERIVED:
            continue
        if is_registered(slug_for_model(model)) and (gone := unseen(model, keys)):
            out[table] = gone
            away |= gone
    # A cable's end and a row between two objects are their owner's: a new one
    # says as much about a hidden cable as a changed one.
    for table in AfterRow.objects.filter(change_set=cs).values_list("table", flat=True).distinct():
        model = model_of_table(table)
        owner = _owner(model) if model is not None else None
        if owner is None:
            continue
        mine = AfterRow.objects.filter(change_set=cs, table=table)
        of = dict(mine.exclude(row=None).filter(row__has_key=owner.column).values_list(
            "key", f"row__{owner.column}"))
        old = [k for k in mine.values_list("key", flat=True) if k not in of]
        of |= {str(k): str(v) for k, v in model._base_manager.filter(pk__in=old).values_list(
            "pk", owner.attname)}
        gone = unseen(owner.related_model, {v for v in of.values() if v})
        if held := {k for k, v in of.items() if v in gone}:
            out.setdefault(table, set()).update(held)
            away |= gone
    if away:
        # And what is worked out from them. A MAC address is about many
        # objects at once: those lists keep what is live.
        kept = AfterRow.objects.filter(change_set=cs)
        for table, held in (
            ("api_searchentry", _entries(kept, away)),
            ("api_deviceportstat", kept.filter(table="api_deviceportstat", key__in=away)),
            ("api_macsummary", kept.filter(table="api_macsummary")),
        ):
            if keys := set(held.values_list("key", flat=True)):
                out[table] = keys
    return out


def _entries(kept, away):
    from api.models import SearchEntry

    ids = [str(k) for k in SearchEntry.objects.filter(object_id__in=away).values_list(
        "pk", flat=True)]
    rows = kept.filter(table="api_searchentry")
    return rows.filter(key__in=ids) | rows.filter(row__object_id__in=list(away))


def _owner(model):
    """The foreign key to the object a row belongs to, for rows that have no
    rights of their own."""
    if model._meta.label_lower == "api.cabletermination":
        return model._meta.get_field("cable")
    source = model._meta.auto_created
    if not source:
        return None
    return next((f for f in model._meta.fields if f.related_model is source), None)


_QUOTED = re.compile(r"'(?:[^']|'')*'|\"[^\"]*\"")
_LOCKS = re.compile(r"\bFOR (?:NO KEY )?(?:UPDATE|SHARE)\b|\bFOR KEY SHARE\b")
#: What PostgreSQL itself refuses here, by its code.
_REFUSED = {"25006": "It writes.", "57014": "It takes too long."}
#: A comment is taken whole or not at all, so a row of them stays quick.
_LEAD = r"(?:[\s(]|(?>/\*.*?\*/)|--[^\n]*\n)*+"
_HEAD = re.compile(_LEAD + r"([A-Za-z]+)", re.S)
_WITH = re.compile(r"(?:\s|(?>/\*.*?\*/)|--[^\n]*\n)*+WITH\s+(RECURSIVE\s+)?", re.I | re.S)
_READS = frozenset({"SELECT", "WITH", "SAVEPOINT", "RELEASE", "ROLLBACK", "SET", "SHOW", "VALUES",
                    "EXPLAIN", "DECLARE", "FETCH", "CLOSE"})


@contextlib.contextmanager
def looking(cs, user=None):
    """Every query of the block sees live data with ``cs`` merged, less what
    ``user`` can't see live (:func:`hidden_from`). Read only,
    undone, and private: see the module and :mod:`core.looking`."""
    features = connection.features
    had = features.__dict__.get("allows_group_by_selected_pks")
    try:
        with transaction.atomic(), private_looking.private(), rbac.short_memo():
            with connection.cursor() as cur:
                cur.execute(f"SET LOCAL statement_timeout = '{TIMEOUT}'")
                cur.execute("SET LOCAL jit = off")
                cur.execute("SET LOCAL transaction_read_only = on")
            overlay = _Overlay(cs, hidden_from(user, cs.tenant, cs) if user else None)
            # Grouping by a primary key alone is a table's privilege; a named
            # query has none.
            features.allows_group_by_selected_pks = False
            with connection.execute_wrapper(overlay):
                yield
            transaction.set_rollback(True)
    finally:
        if had is None:
            features.__dict__.pop("allows_group_by_selected_pks", None)
        else:
            features.allows_group_by_selected_pks = had


__all__ = ["After", "forget", "keep", "looking", "rows_of", "shown"]
