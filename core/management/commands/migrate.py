"""Django's ``migrate``, with the hooks Danbyte's upgrades need.

While ``core.upgrade_migrate.run_migrate`` holds the whole plan in one
transaction, each finished migration checks the deferred constraints it
left behind (``SET CONSTRAINTS ALL IMMEDIATE``) and defers them again for
the next one - what a commit between the two would have done, so a data
migration that briefly breaks a deferred foreign key still works, and a
later ``ALTER TABLE`` never meets "pending trigger events".

When an upgrader from before the upgrade stage (0.16.x, 0.17.0-dev1) runs
this release's ``manage.py migrate``, ``LegacyBridge`` stops the services
first and migrates all or nothing (see its docstring). An empty database is
first filled from a ready-made one (``core.new_install``). Everywhere else this
is Django's command unchanged.
"""
from __future__ import annotations

import os

from django.core.management.base import CommandError
from django.core.management.commands import migrate as django_migrate
from django.core.management.commands.migrate import Command as DjangoMigrate
from django.db import migrations

from core import new_install, upgrade_migrate


class Command(DjangoMigrate):
    def handle(self, *args, **options):
        if upgrade_migrate.LegacyBridge.applies(options):
            code = upgrade_migrate.LegacyBridge(stdout=self.stdout).run(options.get("verbosity", 1))
            if code:
                raise CommandError("migration failed", returncode=code)
            return
        say = self.stdout.write if options.get("verbosity", 1) else lambda text: None
        if new_install.load(options, say):
            # The groups in it are new, not changed by an upgrade.
            from audit import upgrades

            upgrades.new_installation = True
        if os.environ.get("DANBYTE_MIGRATIONS_ONLY"):  # new_install_schema --write
            django_migrate.emit_post_migrate_signal = lambda *a, **kw: None
        return super().handle(*args, **options)

    def migration_progress_callback(self, action, migration=None, fake=False):
        super().migration_progress_callback(action, migration, fake)
        alias = upgrade_migrate.flushing()
        if alias and action == "apply_start" and not fake:
            _flush_after_data_steps(migration, alias)
        if alias and action == "apply_success" and not fake:
            upgrade_migrate.flush_deferred(alias)


def _flush_after_data_steps(migration, alias: str) -> None:
    """Check the deferred constraints after each RunPython of ``migration``.

    Rows a data step updates, when an earlier migration in the same
    transaction inserted them, leave foreign-key checks pending; the index
    Django creates at the end of the migration (an added foreign key's) is
    then refused with "pending trigger events" (SQLSTATE 55006). Between
    migrations in a plain migrate those checks would already have run."""
    for op in migration.operations:
        if isinstance(op, migrations.RunPython) and not getattr(op, "_danbyte_flush", False):
            op.code = _then_flush(op.code, alias)
            op._danbyte_flush = True


def _then_flush(code, alias: str):
    def run(apps, schema_editor):
        code(apps, schema_editor)
        upgrade_migrate.flush_deferred(alias)

    return run
