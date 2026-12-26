"""The old tables a migration test runs on, and what those tests no longer show
by going back through the whole history: that one could."""
from __future__ import annotations

from django.apps import apps as live
from django.db import connection
from django.db.migrations.loader import MigrationLoader
from django.db.migrations.recorder import MigrationRecorder
from django.test import SimpleTestCase, TestCase

from api.models import Site
from core.migration_testing import SCHEMA, OldTables
from core.models import Organization, Tenant

SIZE = ("api", "0252_device_size_mm")


class OldTablesTests(TestCase):
    def test_only_its_own_tables_are_old(self):
        org = Organization.objects.create(name="O", slug="o")
        Tenant.objects.create(org=org, name="T", slug="t")
        applied = MigrationRecorder(connection).applied_migrations().keys()
        old = OldTables(SIZE, models=[("api", "Device")])
        self.assertEqual(Tenant.objects.count(), 1)  # the live one
        self.assertNotIn(SIZE, MigrationRecorder(connection).applied_migrations())
        old.migrate(SIZE)
        self.assertIn(SIZE, MigrationRecorder(connection).applied_migrations())
        old.drop()
        self.assertEqual(MigrationRecorder(connection).applied_migrations().keys(), applied)
        with connection.cursor() as cur:
            cur.execute("SELECT count(*) FROM pg_namespace WHERE nspname = %s", [SCHEMA])
            self.assertEqual(cur.fetchone()[0], 0)
        self.assertEqual(Site.objects.count(), 0)

    def test_one_that_needs_another_says_so(self):
        with self.assertRaisesMessage(ValueError, "comes before another one"):
            OldTables(SIZE, ("api", "0265_drop_unparseable_prefixes"), models=[])


class WayBackTests(SimpleTestCase):
    def test_every_migration_can_be_undone(self):
        """A step without a way back makes a broken upgrade harder to mend."""
        ours = {c.label for c in live.get_app_configs() if "site-packages" not in c.path}
        no_way = {
            f"{app}.{name}" for (app, name), m in MigrationLoader(None).disk_migrations.items()
            if app in ours and not all(
                getattr(op, "reversible", True) for op in m.operations)}
        self.assertEqual(no_way, set())
