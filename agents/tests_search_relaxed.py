"""A search that finds nothing tells the model what partly matched.

A query of several words matches as one phrase, so "palo alto firewall"
found no device whose text read "PA-3420 Palo Alto Networks" with the role
Firewall, and the assistant took the empty list as proof there were none.
"""
from __future__ import annotations

from api.models import Device, DeviceRole, DeviceType, Manufacturer
from api.search_index import rebuild

from .tests_mcp import _Base


class RelaxedSearchTests(_Base):
    def setUp(self):
        super().setUp()
        pan = Manufacturer.objects.create(tenant=self.tenant, name="Palo Alto Networks",
                                          slug="paloalto")
        pa = DeviceType.objects.create(tenant=self.tenant, manufacturer=pan, name="PA-3420",
                                       model="PA-3420")
        fw = DeviceRole.objects.create(tenant=self.tenant, name="Firewall", slug="firewall")
        self.fw = Device.objects.create(tenant=self.tenant, name="aalborg-fw1", site=self.site,
                                        device_type=pa, role=fw)
        rebuild()

    def test_the_role_name_is_searchable(self):
        found = self.tool("search", {"q": "firewall", "type": "device"})
        self.assertEqual([h["title"] for h in found["hits"]], ["aalborg-fw1"])
        self.assertNotIn("note", found)

    def test_a_multi_term_miss_returns_partial_matches_with_a_note(self):
        found = self.tool("search", {"q": "type:device palo alto firewall zzqx", "limit": 5})
        self.assertEqual(found["total"], 0)
        self.assertIn("No object matched all terms", found["note"])
        hit = found["hits"][0]
        self.assertEqual(hit["title"], "aalborg-fw1")
        self.assertTrue(hit["partial"])
        self.assertEqual(hit["matched_terms"], ["palo", "alto", "firewall"])

    def test_every_term_matching_apart_says_so(self):
        # The query from the report.
        found = self.tool("search", {"q": "type:device palo alto firewall", "limit": 5})
        self.assertEqual(found["total"], 0)
        self.assertIn("as one phrase", found["note"])
        self.assertEqual(found["hits"][0]["matched_terms"], ["palo", "alto", "firewall"])

    def test_an_exact_match_is_unchanged(self):
        found = self.tool("search", {"q": "palo alto"})
        self.assertGreaterEqual(found["total"], 1)
        self.assertNotIn("note", found)
        self.assertNotIn("partial", found["hits"][0])

    def test_nothing_at_all_still_says_what_was_tried(self):
        found = self.tool("search", {"q": "qqzz xxyy"})
        self.assertEqual(found["hits"], [])
        self.assertIn("not proof", found["note"])

    def test_a_filter_that_empties_a_list_is_named(self):
        listed = self.tool("list", {"type": "device", "filters": {"site": "Aarhus",
                                                                  "role": "Firewal"}})
        self.assertEqual(listed["rows"], [])
        self.assertIn("role='Firewal'", listed["note"])
        counted = self.tool("count", {"type": "device", "filters": {"role": "Firewal"}})
        self.assertEqual(counted["count"], 0)
        self.assertIn("role='Firewal'", counted["note"])
        self.assertNotIn("note", self.tool("count", {"type": "device",
                                                     "filters": {"role": "Firewall"}}))
