"""The rows a stretch of work changes, however it wrote them."""
from __future__ import annotations

from django.db import connection
from django.db.models import F, Q
from django.test import TestCase

from api.models import VLAN, Prefix, Site, Status
from core.models import Organization, Tenant
from core.row_journal import RowJournal, columns, decode, encode, model_of_table, row_of


class RowJournalTests(TestCase):
    def setUp(self):
        org = Organization.objects.create(name="O", slug="o")
        self.tenant = Tenant.objects.create(org=org, name="T", slug="t")
        self.site = Site.objects.create(tenant=self.tenant, name="S")
        self.vlans = [VLAN.objects.create(tenant=self.tenant, vlan_id=n, name=f"v{n}",
                                          site=self.site) for n in (1, 2, 3)]
        self.journal = RowJournal(lambda m: "copy" if m in (VLAN, Site, Prefix) else None)
        self.journal.step = 1

    def names(self):
        return {d["name"][0]: d["name"][1] for _l, _pk, d in self.journal.changed(1)}

    def test_every_way_to_update(self):
        with connection.execute_wrapper(self.journal):
            self.vlans[0].name = "saved WHERE (it's \"odd\")"
            self.vlans[0].save()
            VLAN.objects.filter(Q(site__name="S") & Q(vlan_id=2)).update(name="queried")
            self.vlans[2].name = "bulk"
            VLAN.objects.bulk_update([self.vlans[2]], ["name"])
        self.assertEqual(self.journal.hole, "")
        self.assertEqual(self.names(), {
            "v1": "saved WHERE (it's \"odd\")", "v2": "queried", "v3": "bulk"})

    def test_the_first_state_counts_and_new_rows_have_none(self):
        with connection.execute_wrapper(self.journal):
            VLAN.objects.filter(vlan_id=1).update(name="a")
            VLAN.objects.filter(vlan_id=1).update(name="b")
            new = VLAN.objects.create(tenant=self.tenant, vlan_id=9, name="new")
            VLAN.objects.bulk_create([VLAN(tenant=self.tenant, vlan_id=n, name="x")
                                      for n in (10, 11)])
            VLAN.objects.filter(vlan_id__gt=8).update(name="renamed")
            new.delete()
        self.assertEqual(self.names(), {"v1": "b"})
        self.assertEqual(self.journal.deleted, {})

    def test_a_delete_with_all_that_goes_or_loses_its_link(self):
        Status.objects.filter(pk=None).delete()
        prefix = Prefix.objects.create(tenant=self.tenant, cidr="10.0.0.0/24", site=self.site)
        was = row_of(self.site)
        with connection.execute_wrapper(self.journal):
            self.site.delete()
        self.assertEqual([(label, row["name"]) for label, row in self.journal.deleted[1]],
                         [("api.site", "S")])
        self.assertEqual(self.journal.deleted[1][0][1], was)
        links = {pk: d["site_id"] for _l, pk, d in self.journal.changed(1)}
        self.assertEqual(links[str(prefix.pk)], [was["id"], None])
        self.assertEqual(len(links), 4)

    def test_nothing_outside_a_step_and_a_hole_is_said(self):
        self.journal.step = None
        with connection.execute_wrapper(self.journal):
            VLAN.objects.update(vlan_id=F("vlan_id") + 100)
        self.assertEqual(self.journal.updated, {})
        self.journal.step = 1
        with connection.execute_wrapper(self.journal), connection.cursor() as cur:
            cur.executemany('UPDATE "api_vlan" SET "name" = %s WHERE "vlan_id" = %s',
                            [("q", 101)])
        self.assertIn("api.vlan", self.journal.hole)
        # The work itself went on.
        self.assertTrue(VLAN.objects.filter(name="q").exists())

    def test_a_row_survives_the_trip(self):
        for obj in (self.site, self.vlans[0]):
            back = type(obj)(**{f.attname: decode(f, encode(f.value_from_object(obj)))
                                for f in columns(type(obj))})
            self.assertEqual(row_of(back), row_of(obj))
            self.assertEqual(back.created_at, obj.created_at)
        self.assertIs(model_of_table("api_vlan"), VLAN)
