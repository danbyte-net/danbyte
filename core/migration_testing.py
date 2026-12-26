"""Run a real migration in a test without going back through the history.

Taking the test database back to before a migration unapplies everything built
on it since, in every app: hundreds of migrations, a quarter of an hour, and
then the way forward again. A test of one migration needs none of that. It needs
the tables that migration works on as they were then.

:class:`OldTables` makes those, empty, in a schema of their own that hides the
live tables of the same name. The rest of the database stays as it is, so rows
made before with the live models can be pointed at. The schema has its own record
of applied migrations too, so Django's own executor runs the migration as it is
written, with the dependencies it names, there and back.

A migration may only touch tables it was given: name them all in ``models``.
"""
from __future__ import annotations

from django.db import connection
from django.db.migrations.executor import MigrationExecutor

SCHEMA = "old_tables"


class OldTables:
    """``OldTables(("api", "0252_device_size_mm"), models=[("api", "Device")])``:
    the database as that migration finds it. Several migrations when a test runs
    more than one. In a ``TestCase`` it goes with the test's transaction;
    elsewhere call :meth:`drop`."""

    def __init__(self, *migrations, models):
        with connection.cursor() as cur:
            # ALTER TABLE refuses a table with foreign keys still to be checked.
            cur.execute("SET CONSTRAINTS ALL IMMEDIATE")
        graph = MigrationExecutor(connection).loader.graph
        before = {n for m in migrations for n in graph.forwards_plan(m)} - set(migrations)
        for m in migrations:
            if before & set(graph.backwards_plan(m)):
                raise ValueError(f"{m} comes before another one that is not named")
        with connection.cursor() as cur:
            # A run that was killed may have left one in a kept test database.
            cur.execute(f"DROP SCHEMA IF EXISTS {SCHEMA} CASCADE")
            cur.execute(f"CREATE SCHEMA {SCHEMA}")
            cur.execute(f"SET search_path TO {SCHEMA}, public")
        recorder = MigrationExecutor(connection).recorder
        with connection.schema_editor() as editor:
            editor.create_model(recorder.Migration)
        recorder.migration_qs.bulk_create(
            recorder.Migration(app=app, name=name) for app, name in sorted(before))
        self.apps = self._state()
        with connection.schema_editor() as editor:
            for label in models:
                editor.create_model(self.apps.get_model(*label))

    def _state(self):
        executor = MigrationExecutor(connection)
        return executor._create_project_state(with_applied_migrations=True).apps

    def migrate(self, *targets):
        """Go to ``targets``, forwards or backwards. Returns the models as they
        are then, for :attr:`apps` too."""
        MigrationExecutor(connection).migrate(list(targets))
        self.apps = self._state()
        return self.apps

    def drop(self) -> None:
        """The live tables again."""
        with connection.cursor() as cur:
            cur.execute("RESET search_path")
            cur.execute(f"DROP SCHEMA IF EXISTS {SCHEMA} CASCADE")
