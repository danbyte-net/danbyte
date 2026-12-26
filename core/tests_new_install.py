"""A new installation starts from the ready-made database (core.new_install)."""
from __future__ import annotations

import gzip
import json
import tempfile
from pathlib import Path
from unittest import mock

from django.db import connection
from django.db.migrations.loader import MigrationLoader
from django.test import SimpleTestCase, TestCase

from core import new_install
from core.management.commands.new_install_schema import clean, comparable


class TheFile(SimpleTestCase):
    def setUp(self):
        self.head, self.sql = new_install.read()

    def test_every_migration_in_it_ships(self):
        # Make it again with `manage.py new_install_schema --write`.
        self.assertEqual(new_install._not_shipped(self.head["migrations"]), [])

    def test_a_migration_in_it_has_what_it_needs(self):
        have = {tuple(m.split(".", 1)) for m in self.head["migrations"]}
        loader = MigrationLoader(None)
        for key in have:
            needs = {p for p in loader.graph.node_map[key].parents}
            self.assertLessEqual({n.key for n in needs}, have, key)

    def test_it_holds_no_data_of_the_machine_it_was_made_on(self):
        tables = {line.split()[2] for line in self.sql.splitlines()
                  if line.startswith("INSERT INTO ")}
        self.assertLessEqual(tables, {
            "public.django_migrations", "public.django_content_type", "public.auth_group",
            "public.auth_api_groupprofile", "public.auth_api_objectpermission",
            "public.auth_api_objectpermission_groups"})
        for word in ("OWNER TO", "GRANT ", "transaction_timeout", "\\restrict"):
            self.assertNotIn(word, self.sql)


class WhenItIsUsed(TestCase):
    """The test database has tables, so nothing here may load the file."""

    def setUp(self):
        self.said: list[str] = []
        # A test runs in a transaction, which would be reason enough.
        for name, value in (("in_atomic_block", False),):
            p = mock.patch.object(connection, name, value)
            p.start()
            self.addCleanup(p.stop)

    def load(self, **options):
        with mock.patch.object(new_install, "read", side_effect=AssertionError("read")):
            return new_install.load(options, self.said.append)

    def test_a_database_with_tables_is_left_alone(self):
        self.assertFalse(new_install.is_empty(connection))
        self.assertFalse(self.load())
        self.assertEqual(self.said, [])

    def test_other_uses_of_migrate_are_left_alone(self):
        with mock.patch.object(new_install, "is_empty", side_effect=AssertionError("asked")):
            for option in ("app_label", "plan", "fake", "check_unapplied"):
                self.assertFalse(self.load(**{option: "core"}))
            self.assertFalse(self.load(database="other"))
            with mock.patch.dict("os.environ", DANBYTE_SLOW_MIGRATE="1"):
                self.assertFalse(self.load())
        self.assertEqual(self.said, [])


class WhenItDoesNotFit(TestCase):
    def try_file(self, head: dict, sql: str):
        said: list[str] = []
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / "x.gz"
            path.write_bytes(gzip.compress(f"{new_install.HEAD}{json.dumps(head)}\n{sql}".encode()))
            with mock.patch.object(connection, "in_atomic_block", False), \
                    mock.patch.object(new_install, "FILE", path), \
                    mock.patch.object(new_install, "is_empty", return_value=True), \
                    mock.patch.object(new_install, "read", lambda: _read(path)), \
                    mock.patch.object(new_install.transaction, "atomic", _savepoint):
                self.assertFalse(new_install.load({}, said.append))
        self.assertIn("one by one", said[0])
        return said[0]

    def tables(self):
        return set(connection.introspection.table_names())

    def test_a_migration_that_no_longer_ships(self):
        self.assertIn("core.0000_gone", self.try_file({"migrations": ["core.0000_gone"]}, ""))

    def test_an_error_leaves_nothing_behind(self):
        before = self.tables()
        self.try_file({"migrations": ["core.0001_initial"]},
                      "CREATE TABLE public.half (id int);\nCREATE TABEL public.other (id int);")
        self.assertEqual(self.tables(), before)

    def test_a_file_without_all_its_migrations(self):
        before = self.tables()
        self.try_file({"migrations": ["core.0001_initial"]}, "CREATE TABLE public.half (id int);")
        self.assertEqual(self.tables(), before)


_read = new_install.read
_real_atomic = new_install.transaction.atomic


def _savepoint(using=None):
    # The test's own transaction is hidden from load(), so put it back here.
    connection.in_atomic_block = True
    return _real_atomic(using=using)


class TheDump(SimpleTestCase):
    def test_what_only_psql_or_this_server_knows_is_left_out(self):
        self.assertEqual(clean("-- x\n\\restrict abc\nSET transaction_timeout = 0;\n"
                               "SELECT pg_catalog.set_config('search_path', '', false);\n\n"
                               "COMMENT ON EXTENSION pg_trgm IS 'x';\nCREATE TABLE public.a ();\n"),
                         "CREATE TABLE public.a ();\n")

    def test_a_list_of_texts_reads_the_same_after_loading_it(self):
        made = "CHECK (((a)::text = ANY ((ARRAY['x'::character varying, 'y'::character varying])::text[])))"
        loaded = ("CHECK (((a)::text = ANY (ARRAY[('x'::character varying)::text, "
                  "('y'::character varying)::text])))")
        self.assertEqual(comparable(made), comparable(loaded))
        self.assertNotEqual(comparable(made), comparable(loaded.replace("'y'", "'z'")))

    def test_the_order_of_migrations_makes_no_difference(self):
        a = "INSERT INTO m VALUES\n\t(1, 'a', '0001_x', '2026-01-01 10:00:00.1+00'),\n\t(2, 'b', '0001_y', '2026-01-01 10:00:01+00');"
        b = "INSERT INTO m VALUES\n\t(1, 'b', '0001_y', '2026-02-01 10:00:00.1+00'),\n\t(2, 'a', '0001_x', '2026-02-01 10:00:01+00');"
        self.assertEqual(comparable(a), comparable(b))
        self.assertNotEqual(comparable(a), comparable(b.replace("0001_y", "0002_z")))
