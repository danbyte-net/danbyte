"""The database of a new installation, ready-made.

Django applies every migration since the first release one by one, and after
each step draws all models again in memory: ten minutes for an empty database.
``core/schema/new_install.sql.gz`` is what those migrations end in, dumped by
``manage.py new_install_schema --write``. ``manage.py migrate`` on an empty
database loads it, and then applies the migrations that came after it. So the
file may be older than the release: that only takes longer.

An existing database never gets here. Whatever does not fit (an older
PostgreSQL, a migration in the file that no longer ships, any error) leaves
the database empty, and the migrations are applied one by one as before.
``DANBYTE_SLOW_MIGRATE=1`` asks for that.
"""
from __future__ import annotations

import gzip
import json
import os
from pathlib import Path

from django.db import DEFAULT_DB_ALIAS, connections, transaction

FILE = Path(__file__).resolve().parent / "schema" / "new_install.sql.gz"
HEAD = "-- danbyte new installation "
LOADED = "Loaded the ready-made database"

#: Options of ``migrate`` with which it must do exactly what Django does.
_PLAIN_ONLY = ("app_label", "migration_name", "plan", "check_unapplied", "fake", "fake_initial",
               "prune")


def read(path: Path = FILE) -> tuple[dict, str]:
    """What the file says about itself, and its SQL."""
    text = gzip.decompress(path.read_bytes()).decode()
    head, _, sql = text.partition("\n")
    if not head.startswith(HEAD):
        raise ValueError(f"{path.name} is not a database of a new installation")
    return json.loads(head[len(HEAD):]), sql


def is_empty(connection) -> bool:
    """No table, view or sequence at all in the schema the tables go into."""
    with connection.cursor() as c:
        c.execute("SELECT current_schema()")
        if c.fetchone()[0] != "public":  # the file names the schema
            return False
        c.execute("SELECT NOT EXISTS (SELECT 1 FROM pg_class c JOIN pg_namespace n "
                  "ON n.oid = c.relnamespace WHERE n.nspname = 'public' "
                  "AND c.relkind IN ('r', 'p', 'v', 'm', 'S', 'f') "
                  # an extension's own views, such as pg_stat_statements
                  "AND NOT EXISTS (SELECT 1 FROM pg_depend d WHERE d.classid = 'pg_class'::regclass "
                  "AND d.objid = c.oid AND d.deptype = 'e'))")
        return c.fetchone()[0]


def load(options: dict, say=lambda text: None) -> bool:
    """Fill an empty database from the file. False: nothing was changed."""
    alias = options.get("database") or DEFAULT_DB_ALIAS
    if os.environ.get("DANBYTE_SLOW_MIGRATE") or any(options.get(o) for o in _PLAIN_ONLY):
        return False
    if alias != DEFAULT_DB_ALIAS:
        return False
    connection = connections[alias]
    if connection.vendor != "postgresql" or not FILE.exists():
        return False
    try:
        if connection.in_atomic_block or not is_empty(connection):
            return False
        head, sql = read()
        gone = _not_shipped(head["migrations"])
        if gone:
            raise ValueError(f"{gone[0]} no longer ships")
        with transaction.atomic(using=alias), connection.cursor() as c:
            c.execute(sql)
            c.execute("SELECT count(*) FROM django_migrations")
            if c.fetchone()[0] != len(head["migrations"]):
                raise ValueError("not all migrations are in it")
    except Exception as exc:  # noqa: BLE001 - the slow way always works
        why = str(exc).strip().splitlines() or [type(exc).__name__]
        say(f"The ready-made database can't be used here ({why[0][:200]}). "
            "Applying the migrations one by one, which takes about ten minutes.")
        return False
    say(f"{LOADED}: {len(head['migrations'])} migrations.")
    return True


def _not_shipped(names: list[str]) -> list[str]:
    from django.db.migrations.loader import MigrationLoader

    ships = {f"{app}.{name}" for app, name in MigrationLoader(None).disk_migrations}
    return [n for n in names if n not in ships]
