"""Indexing cost per save (#197): the tag lookup runs once, and a bulk
operation collects its saves and indexes each object once at the end."""
from __future__ import annotations

from unittest.mock import patch

from django.db import connection, transaction
from django.test import TestCase
from django.test.utils import CaptureQueriesContext

from core.models import Organization, Tag, Tenant

from . import search_index
from .models import SearchEntry, Site


class SearchIndexCostTests(TestCase):
    def setUp(self):
        org = Organization.objects.create(name="Acme", slug="acme")
        self.tenant = Tenant.objects.create(org=org, name="Acme", slug="acme")

    def test_tags_are_read_once(self):
        site = Site.objects.create(tenant=self.tenant, name="HQ")
        site.tags.add(Tag.objects.create(tenant=self.tenant, name="core", slug="core"))
        site = Site.objects.get(pk=site.pk)
        with CaptureQueriesContext(connection) as ctx:
            values = search_index.entry_values(site)
        tag_queries = [q for q in ctx.captured_queries if "core_tag" in q["sql"]]
        self.assertEqual(len(tag_queries), 1)
        self.assertIn("core", values["facets"]["tag"])

    def test_deferred_indexes_each_object_once_at_the_end(self):
        with patch.object(search_index, "reindex_rows", wraps=search_index.reindex_rows) as index:
            with search_index.deferred():
                site = Site.objects.create(tenant=self.tenant, name="HQ")
                site.description = "a"
                site.save()
                site.description = "b"
                site.save()
                index.assert_not_called()
            index.assert_called_once_with(Site, [site.pk])
        entry = SearchEntry.objects.get(object_type="site", object_id=site.pk)
        self.assertIn("b", entry.body.split())

    def test_deletes_are_written_together(self):
        rows = [Site.objects.create(tenant=self.tenant, name=f"s{i}") for i in range(3)]
        ids = [r.pk for r in rows]
        with patch.object(search_index, "unindex") as single:
            with search_index.deferred():
                Site.objects.filter(pk__in=ids[:2]).delete()
                sid = transaction.savepoint()
                rows[2].delete()
                transaction.savepoint_rollback(sid)
            single.assert_not_called()
        self.assertEqual(
            list(SearchEntry.objects.filter(object_id__in=ids).values_list("object_id", flat=True)),
            [ids[2]])

    def test_a_row_that_was_undone_gets_no_entry(self):
        with search_index.deferred(), transaction.atomic():
            site = Site.objects.create(tenant=self.tenant, name="HQ")
            transaction.set_rollback(True)
        self.assertFalse(SearchEntry.objects.filter(object_id=site.pk).exists())

    def test_a_dry_run_indexes_nothing(self):
        with patch.object(search_index, "reindex_rows") as index:
            with search_index.deferred(flush=False):
                Site.objects.create(tenant=self.tenant, name="HQ")
            index.assert_not_called()


class RenameTrackingCostTests(TestCase):
    """Noticing a rename costs a save, never a load (#576)."""

    def setUp(self):
        org = Organization.objects.create(name="RO", slug="ro")
        self.tenant = Tenant.objects.create(org=org, name="RT", slug="rt")
        self.site = Site.objects.create(tenant=self.tenant, name="Old")

    def _cascades(self, save):
        from unittest import mock

        with mock.patch("api.search_index._cascade") as cascade:
            save()
        return cascade.call_count

    def test_no_search_hook_runs_on_load(self):
        from django.db.models.signals import post_init

        hooks = [r for r in post_init.receivers if str(r[0][0]).startswith("search:")]
        self.assertEqual(hooks, [])

    def test_a_rename_is_noticed_however_the_row_was_loaded(self):
        for n, site in enumerate((
            Site.objects.get(pk=self.site.pk),
            Site.objects.only("pk").get(pk=self.site.pk),
        )):
            site.name = f"New {n}"
            self.assertEqual(self._cascades(site.save), 1)
            self.assertEqual(self._cascades(site.save), 0)  # nothing changed since

    def test_other_saves_cascade_nothing(self):
        site = Site.objects.get(pk=self.site.pk)
        site.description = "x"
        self.assertEqual(self._cascades(site.save), 0)
        site.name = "Not saved"
        self.assertEqual(
            self._cascades(lambda: site.save(update_fields=["description"])), 0)
        self.assertEqual(self._cascades(
            lambda: Site.objects.create(tenant=self.tenant, name="Another")), 0)

    def test_an_address_set_as_text_is_not_a_rename(self):
        from api.models import IPAddress, Prefix
        from api.test_utils import status_for

        st = status_for(self.tenant)
        prefix = Prefix.objects.create(tenant=self.tenant, cidr="10.0.0.0/24", status=st)
        ip = IPAddress.objects.create(
            tenant=self.tenant, prefix=prefix, ip_address="10.0.0.1", status=st)
        self.assertEqual(self._cascades(prefix.save), 0)
        self.assertEqual(self._cascades(ip.save), 0)
        ip.ip_address = "10.0.0.2"
        self.assertEqual(self._cascades(ip.save), 1)
