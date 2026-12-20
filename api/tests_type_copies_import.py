"""Pack imports and part-number lookups with local copies of global types
(api.type_copies): the global entry is the match, a copy follows it and is
reported, never changed, and no longer makes the type ambiguous."""
from __future__ import annotations

from api.model_pack import _match
from api.models import DeviceType, Manufacturer, ModuleType, Site
from api.type_copies import make_copy
from integrations.servicenow_fields import TypeIndex

from .tests_model_pack_update import _Base, old_c9300, real


class PackImportWithCopiesTests(_Base):
    def setUp(self):
        super().setUp()
        self.a = Site.objects.create(tenant=self.tenant, name="Aarhus")
        self.b = Site.objects.create(tenant=self.tenant, name="Bergen")

    def test_without_copies_a_re_import_matches_as_before(self):
        self.run_pack({"C9300-48P": old_c9300()})
        result = self.run_pack({"C9300-48P": real("C9300-48P")}, version="2.0.0")
        row = self.row(result, "C9300-48P")
        self.assertEqual(row.action, "matched")
        self.assertFalse(any(n.startswith("local copies") for n in row.notes))

    def test_the_global_type_is_updated_and_its_copy_left_alone(self):
        self.run_pack({"C9300-48P": old_c9300()})
        origin = self.dt("C9300-48P")
        copy = make_copy(origin, self.a)
        before = self.ifaces(copy)
        self.assertFalse(copy.power_port_templates.exists())

        result = self.run_pack({"C9300-48P": real("C9300-48P")}, version="2.0.0")
        row = self.row(result, "C9300-48P")
        self.assertEqual(row.action, "matched")
        self.assertEqual(row.id, str(origin.pk))
        self.assertIn(f"local copies not updated: {copy.name} (Aarhus).", row.notes)
        self.assertTrue(origin.power_port_templates.exists())
        copy.refresh_from_db()
        self.assertEqual(self.ifaces(copy), before)
        self.assertFalse(copy.power_port_templates.exists())
        self.assertIsNone(copy.pack_state)

    def test_two_copies_at_two_sites_are_both_followers(self):
        self.run_pack({"C9300-48P": old_c9300()})
        origin = self.dt("C9300-48P")
        ca, cb = make_copy(origin, self.a), make_copy(origin, self.b)
        result = self.run_pack({"C9300-48P": real("C9300-48P")}, version="2.0.0")
        row = self.row(result, "C9300-48P")
        self.assertEqual(row.action, "matched")
        note = next(n for n in row.notes if n.startswith("local copies"))
        self.assertIn(ca.name, note)
        self.assertIn(cb.name, note)

    def test_a_site_type_with_the_same_part_number_no_longer_blocks_the_global(self):
        self.run_pack({"C9300-48P": old_c9300()})
        origin = DeviceType.objects.get(tenant=self.tenant, part_number="C9300-48P")
        DeviceType.objects.create(tenant=self.tenant, name="Own C9300",
                                  manufacturer=origin.manufacturer, part_number="C9300-48P",
                                  owning_site=self.a)
        result = self.run_pack({"C9300-48P": real("C9300-48P")}, version="2.0.0")
        row = self.row(result, "C9300-48P")
        self.assertEqual(row.action, "matched")
        self.assertEqual(row.id, str(origin.pk))

    def test_two_global_types_with_one_part_number_are_still_skipped(self):
        self.run_pack({"C9300-48P": old_c9300()})
        origin = DeviceType.objects.get(tenant=self.tenant, part_number="C9300-48P")
        DeviceType.objects.create(tenant=self.tenant, name="Second", part_number="C9300-48P",
                                  manufacturer=origin.manufacturer)
        result = self.run_pack({"C9300-48P": real("C9300-48P")}, version="2.0.0")
        row = self.row(result, "C9300-48P")
        self.assertEqual(row.action, "error")
        self.assertIn("more than one", row.notes[0])

    def test_a_copy_whose_origin_was_deleted_is_an_ordinary_site_type(self):
        self.run_pack({"C9300-48P": old_c9300()})
        origin = DeviceType.objects.get(tenant=self.tenant, part_number="C9300-48P")
        copy = make_copy(origin, self.a)
        origin.delete()
        copy.refresh_from_db()
        self.assertIsNone(copy.copied_from_id)
        result = self.run_pack({"C9300-48P": real("C9300-48P")}, version="2.0.0")
        row = self.row(result, "C9300-48P")
        self.assertEqual(row.action, "matched")
        self.assertEqual(row.id, str(copy.pk))

    def test_a_dry_run_reports_copies_and_writes_nothing(self):
        self.run_pack({"C9300-48P": old_c9300()})
        origin = DeviceType.objects.get(tenant=self.tenant, part_number="C9300-48P")
        make_copy(origin, self.a)
        result = self.run_pack({"C9300-48P": real("C9300-48P")}, version="2.0.0",
                               dry_run=True)
        row = self.row(result, "C9300-48P")
        self.assertEqual(row.action, "matched")
        self.assertTrue(any(n.startswith("local copies") for n in row.notes))
        self.assertFalse(origin.power_port_templates.exists())


class PartNumberLookupTests(_Base):
    def setUp(self):
        super().setUp()
        self.site = Site.objects.create(tenant=self.tenant, name="Aarhus")
        self.mfr = Manufacturer.objects.create(tenant=self.tenant, name="Cisco", slug="cisco")

    def test_module_type_match_prefers_the_origin(self):
        mt = ModuleType.objects.create(tenant=self.tenant, name="NM-8X", part_number="NM-8X",
                                       manufacturer=self.mfr)
        make_copy(mt, self.site)
        hit, why = _match(ModuleType, self.tenant,
                          {"manufacturer": "Cisco", "part_number": "NM-8X", "model": "NM-8X"})
        self.assertIsNone(why)
        self.assertEqual(hit, mt)

    def test_servicenow_index_matches_the_origin_not_its_copies(self):
        dt = DeviceType.objects.create(tenant=self.tenant, name="C9300-48P",
                                       part_number="C9300-48P", manufacturer=self.mfr)
        make_copy(dt, self.site)
        index = TypeIndex(self.tenant)
        self.assertEqual(index.match("Cisco", ["C9300-48P"]), str(dt.pk))

    def test_renders_modules_pick_the_origin_module_type(self):
        from api.model_pack import _map_modules

        dt = DeviceType.objects.create(tenant=self.tenant, name="C9300-48P",
                                       manufacturer=self.mfr)
        dt.module_bay_templates.create(name="Network Module")
        mt = ModuleType.objects.create(tenant=self.tenant, name="NM-8X", part_number="NM-8X",
                                       manufacturer=self.mfr)
        make_copy(mt, self.site)
        notes: list = []
        _map_modules(dt, {"Network Module": "NM-8X"}, notes)
        self.assertFalse(any("more than one" in n for n in notes), notes)
