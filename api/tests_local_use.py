"""An entry local to one site is used at that site only (#610): refused on a
create, an edit, a bulk edit, an import and a change set; nobody loses an entry
because it was made local under them; a row already in that state is saved with
the value unchanged."""
from __future__ import annotations

from api.models import (
    VLAN,
    VRF,
    Cluster,
    ClusterType,
    Device,
    DeviceRole,
    DeviceType,
    Interface,
    Manufacturer,
    Platform,
    Prefix,
    Rack,
    Site,
    Status,
    VirtualMachine,
    Zone,
)
from core.models import Tag
from customization.models import CustomField

from .local_use import catalogs, uses_of
from .tests_local_catalogs import _Base, _platform, _role


class _Local(_Base):
    def setUp(self):
        super().setUp()
        t = self.tenant
        self.maker = Manufacturer.objects.create(tenant=t, name="Acme", slug="acme")
        self.type = DeviceType.objects.create(tenant=t, manufacturer=self.maker, name="X1")
        self.role = _role(t, "Core")
        self.role_b = _role(t, "Core-b", self.b)
        self.platform_b = _platform(t, "Nos-b", self.b)
        self.type_b = DeviceType.objects.create(
            tenant=t, manufacturer=self.maker, name="X1-b", owning_site=self.b)
        self.dev_a = Device.objects.create(
            tenant=t, name="sw-a", site=self.a, device_type=self.type, role=self.role)
        self._login(self.hq)

    def _device(self, **kw):
        return self.client.post("/api/devices/", {
            "name": "new", "site_id": str(self.a.pk), "device_type_id": str(self.type.pk),
            **{k: str(v.pk) for k, v in kw.items()}}, format="json")

    def _patch(self, obj, url="devices", **kw):
        return self.client.patch(f"/api/{url}/{obj.pk}/", kw, format="json")

    def _refused(self, res, field, *words):
        self.assertEqual(res.status_code, 400, res.content)
        self.assertIn(field, res.json())
        for w in words:
            self.assertIn(w, str(res.json()[field]))


class WriteTests(_Local):
    def test_create_and_edit(self):
        for field, entry in (("role_id", self.role_b), ("platform_id", self.platform_b),
                             ("device_type_id", self.type_b)):
            with self.subTest(field=field):
                self._refused(self._device(**{field: entry}), field, entry.name, "local to B")
                self._refused(self._patch(self.dev_a, **{field: str(entry.pk)}), field, "local to B")
        self.assertFalse(Device.objects.filter(name="new").exists())
        ok = self.client.post("/api/devices/", {
            "name": "at-b", "site_id": str(self.b.pk), "device_type_id": str(self.type_b.pk),
            "role_id": str(self.role_b.pk)}, format="json")
        self.assertEqual(ok.status_code, 201, ok.content)

    def test_moving_a_device_asks_for_another_entry(self):
        dev = Device.objects.create(tenant=self.tenant, name="sw-b", site=self.b,
                                    device_type=self.type, role=self.role_b)
        self._refused(self._patch(dev, site_id=str(self.a.pk)), "role_id",
                      "local to B. Pick another for A")
        ok = self._patch(dev, site_id=str(self.a.pk), role_id=str(self.role.pk))
        self.assertEqual(ok.status_code, 200, ok.content)

    def test_other_objects_and_catalogs(self):
        t = self.tenant
        status_b = Status.objects.create(tenant=t, name="Ours", slug="ours", owning_site=self.b,
                                         available_to=["rack", "prefix", "virtualmachine"])
        zone_b = Zone.objects.create(tenant=t, name="Z", slug="z", owning_site=self.b)
        rack = Rack.objects.create(tenant=t, name="R", site=self.a, u_height=42)
        self._refused(self._patch(rack, "racks", status_id=str(status_b.pk)), "status_id", "B")
        vlan = VLAN.objects.create(tenant=t, vlan_id=5, name="v", site=self.a)
        self._refused(self._patch(vlan, "vlans", zone_id=str(zone_b.pk)), "zone_id", "B")
        prefix = Prefix.objects.create(tenant=t, cidr="10.1.0.0/24", site=self.a)
        self._refused(self._patch(prefix, "prefixes", status_id=str(status_b.pk)), "status_id")
        # A component's site is its device's.
        vrf_b = VRF.objects.create(tenant=t, name="V", owning_site=self.b)
        nic = Interface.objects.create(device=self.dev_a, name="e0")
        self._refused(self._patch(nic, "interfaces", vrf_id=str(vrf_b.pk)), "vrf_id", "B")
        # A global catalog entry is used everywhere.
        maker_b = Manufacturer.objects.create(tenant=t, name="Mb", slug="mb", owning_site=self.b)
        self._refused(self._patch(self.type, "device-types", manufacturer_id=str(maker_b.pk)),
                      "manufacturer_id", "B")

    def test_tags_and_custom_fields(self):
        tag = Tag.objects.create(tenant=self.tenant, name="ours", slug="ours", owning_site=self.b)
        self._refused(self._patch(self.dev_a, tag_ids=[tag.pk]), "tag_ids", "ours", "B")
        CustomField.objects.create(tenant=self.tenant, key="bay", label="Bay", type="text",
                                   applies_to=["device"], owning_site=self.b)
        self._refused(self._patch(self.dev_a, custom_fields={"bay": "4"}), "custom_fields", "Bay")

    def test_a_location_brings_its_site(self):
        from api.models import Location

        there = Location.objects.create(tenant=self.tenant, site=self.b, name="LB", slug="lb")
        vrf_b = VRF.objects.create(tenant=self.tenant, name="V", owning_site=self.b)
        p = Prefix.objects.create(tenant=self.tenant, cidr="10.2.0.0/24", site=self.a)
        self._refused(self._patch(p, "prefixes", vrf_id=str(vrf_b.pk)), "vrf_id", "B")
        res = self._patch(p, "prefixes", location_id=str(there.pk), vrf_id=str(vrf_b.pk))
        self.assertEqual(res.status_code, 200, res.content)

    def test_separation_off_changes_nothing(self):
        from core.models import DeploymentSettings

        dep = DeploymentSettings.load()
        dep.enhanced_site_separation = False
        dep.save()
        self.assertEqual(self._device(role_id=self.role_b).status_code, 201)
        res = self.client.post(f"/api/device-roles/{self.role.pk}/assign-site/",
                               {"site_id": str(self.b.pk)}, format="json")
        self.assertEqual(res.status_code, 200, res.content)

    def test_bulk_edit(self):
        kind = ClusterType.objects.create(tenant=self.tenant, name="ct", slug="ct")
        vms = {}
        for name, site, role in (("vm-a", self.a, self.role), ("vm-b", self.b, self.role_b)):
            vms[name] = VirtualMachine.objects.create(
                tenant=self.tenant, name=name, site=site, role=role,
                cluster=Cluster.objects.create(
                    tenant=self.tenant, name=name, type=kind, site=site))
        a, b = vms["vm-a"], vms["vm-b"]

        def bulk(rows, **fields):
            return self.client.post("/api/virtual-machines/bulk-update/", {
                "ids": [str(r.pk) for r in rows], "fields": fields}, format="json")

        self._refused(bulk([a, b], role_id=str(self.role_b.pk)),
                      "role_id", "vm-a", "Core-b is local to B")
        a.refresh_from_db()
        self.assertEqual(a.role, self.role)
        self.assertEqual(bulk([b], role_id=str(self.role_b.pk)).status_code, 200)
        # A bulk edit of something else leaves a held value alone.
        VirtualMachine.objects.filter(pk=a.pk).update(role=self.role_b)
        res = bulk([a, b], platform_id=None)
        self.assertEqual(res.status_code, 200, res.content)
        # A hand-written bulk update.
        zone_b = Zone.objects.create(tenant=self.tenant, name="Z", slug="z", owning_site=self.b)
        p = VLAN.objects.create(tenant=self.tenant, vlan_id=5, name="v", site=self.a)
        res = self.client.post("/api/vlans/bulk-update/", {
            "ids": [str(p.pk)], "fields": {"zone_id": str(zone_b.pk)}}, format="json")
        self.assertIn("Z is local to B", res.content.decode())
        tag = Tag.objects.create(tenant=self.tenant, name="ours", slug="ours", owning_site=self.b)
        res = self.client.post("/api/vlans/bulk-update/", {
            "ids": [str(p.pk)], "fields": {"add_tag_ids": [tag.pk]}}, format="json")
        self.assertIn("ours is local to B", res.content.decode())

    def test_import(self):
        def run(csv):
            return self.client.post("/api/io/device/import/", {
                "format": "csv", "content": csv, "dry_run": False}, format="json")

        res = run("name,site,device_type,role\nimp-a,A,X1,Core-b\nimp-b,B,X1,Core-b\n")
        self.assertIn("local to B", str(res.json()), res.content)
        self.assertFalse(Device.objects.filter(name="imp-a").exists())

    def test_change_set(self):
        made = self.client.post("/api/change-sets/", {"name": "cs"}, format="json")
        self.assertEqual(made.status_code, 201, made.content)
        res = self.client.patch(
            f"/api/devices/{self.dev_a.pk}/", {"role_id": str(self.role_b.pk)}, format="json",
            headers={"X-Danbyte-Change-Set": made.json()["id"]})
        self._refused(res, "role_id", "local to B")


class AssignTests(_Local):
    def setUp(self):
        super().setUp()
        Device.objects.create(tenant=self.tenant, name="sw-a2", site=self.a,
                              device_type=self.type, role=self.role)
        Device.objects.create(tenant=self.tenant, name="sw-b1", site=self.b,
                              device_type=self.type, role=self.role)

    def _assign(self, url, obj, site):
        return self.client.post(f"/api/{url}/{obj.pk}/assign-site/", {"site_id": str(site.pk)},
                                format="json")

    def test_refused_while_used_elsewhere_and_says_where(self):
        ct = ClusterType.objects.create(tenant=self.tenant, name="ct", slug="ct")
        cl = Cluster.objects.create(tenant=self.tenant, name="c", type=ct, site=self.a)
        VirtualMachine.objects.create(tenant=self.tenant, name="vm", cluster=cl, site=self.a,
                                      role=self.role)
        res = self._assign("device-roles", self.role, self.b)
        self._refused(res, "site_id", "Core is used elsewhere: A (2 devices, 1 virtual machine)")
        self.assertEqual(res.json()["used_elsewhere"]["sites"], [{
            "id": str(self.a.pk), "name": "A", "uses": [
                {"type": "devices", "count": 2}, {"type": "virtual machine", "count": 1}]}])
        asked = self.client.get(
            f"/api/device-roles/{self.role.pk}/used-elsewhere/?site={self.b.pk}").json()
        self.assertEqual(asked, res.json()["used_elsewhere"])
        self.role.refresh_from_db()
        self.assertIsNone(self.role.owning_site_id)
        self._refused(self._patch(self.role, "device-roles", owning_site_id=str(self.b.pk)),
                      "owning_site_id", "2 devices")
        self._refused(self._assign("device-types", self.type, self.b), "site_id", "2 devices")

    def test_allowed_when_only_that_site_uses_it(self):
        Device.objects.filter(site=self.a).update(role=None)
        self.assertEqual(self._assign("device-roles", self.role, self.b).status_code, 200)

    def test_global_entries_and_rows_of_no_site_count(self):
        self._refused(self._assign("manufacturers", self.maker, self.a), "site_id",
                      "No site (1 device type)")

    def test_a_site_out_of_sight_is_not_named_when_an_entry_moves(self):
        from api.models import Site
        from auth_api.models import ObjectPermission

        secret = Site.objects.create(tenant=self.tenant, name="Secret-site")
        maker = Manufacturer.objects.create(tenant=self.tenant, name="Mx", slug="mx",
                                            owning_site=secret)
        Platform.objects.filter(pk=self.platform_b.pk).update(manufacturer=maker)
        user = self._user("cat")
        for types, actions, sites in ((["platform"], ["view", "change"], []),
                                      (["site"], ["view"], [self.a])):
            p = ObjectPermission.objects.create(name=str(types), object_types=types,
                                                actions=actions)
            p.users.add(user)
            p.tenants.set([self.tenant])
            p.sites.set(sites)
        self._login(user)
        url = f"/api/platforms/{self.platform_b.pk}/promote/"
        said = self.client.post(url).content.decode()
        self.assertIn("Mx (local to another site)", said)
        self.assertNotIn("Secret-site", said)
        user.is_superuser = True
        user.save()
        self.assertIn("Mx (local to Secret-site)", self.client.post(url).content.decode())

    def test_an_entry_goes_where_what_it_names_is_usable(self):
        maker_b = Manufacturer.objects.create(
            tenant=self.tenant, name="Mb", slug="mb", owning_site=self.b)
        Platform.objects.filter(pk=self.platform_b.pk).update(manufacturer=maker_b)
        res = self.client.post(f"/api/platforms/{self.platform_b.pk}/promote/")
        self._refused(res, "site_id", "Mb (local to B)")

    def test_counts_what_the_reader_may_view(self):
        from auth_api.models import ObjectPermission

        user = self._user("catalog")
        grant = ObjectPermission.objects.create(
            name="roles", object_types=["devicerole", "site"], actions=["view", "change"])
        grant.users.add(user)
        grant.tenants.set([self.tenant])
        self._login(user)
        res = self._assign("device-roles", self.role, self.b)
        self._refused(res, "site_id", "objects you can't view")
        self.assertNotIn("2 devices", res.content.decode())
        far = self.client.get(f"/api/device-roles/{self.role.pk}/used-elsewhere/?site={self.far.pk}")
        self.assertEqual(far.status_code, 400)


class AlreadyThereTests(_Local):
    """Rows from before the rule."""

    def setUp(self):
        super().setUp()
        tag = Tag.objects.create(tenant=self.tenant, name="ours", slug="ours", owning_site=self.b)
        Device.objects.filter(pk=self.dev_a.pk).update(
            role=self.role_b, platform=self.platform_b)
        self.dev_a.refresh_from_db()
        self.dev_a.tags.add(tag)
        self.tag = tag

    def test_the_sites_editor_saves_with_the_value_unchanged(self):
        self._login(self.editor)
        res = self._patch(self.dev_a, description="new", role_id=str(self.role_b.pk),
                          platform_id=str(self.platform_b.pk), tag_ids=[self.tag.pk],
                          site_id=str(self.a.pk))
        self.assertEqual(res.status_code, 200, res.content)
        self.dev_a.refresh_from_db()
        self.assertEqual((self.dev_a.description, self.dev_a.role), ("new", self.role_b))
        # Another one of that site's is still not theirs to pick.
        other = _role(self.tenant, "Edge-b", self.b)
        self._refused(self._patch(self.dev_a, role_id=str(other.pk)), "role_id")
        # Taken off, it is gone.
        self.assertEqual(self._patch(self.dev_a, role_id=None).status_code, 200)
        self._refused(self._patch(self.dev_a, role_id=str(self.role_b.pk)), "role_id")

    def test_the_form_is_told_the_name_and_the_site(self):
        self._login(self.editor)
        got = self.client.get(f"/api/devices/{self.dev_a.pk}/").json()
        self.assertEqual(got["local_elsewhere"]["role_id"],
                         {"id": str(self.role_b.pk), "name": "Core-b", "site": "B"})
        self.assertIn("platform_id", got["local_elsewhere"])
        clean = Device.objects.create(tenant=self.tenant, name="c", site=self.a,
                                      device_type=self.type)
        self.assertNotIn("local_elsewhere", self.client.get(f"/api/devices/{clean.pk}/").json())

    def test_a_site_the_reader_cannot_view_is_not_named(self):
        from auth_api.models import ObjectPermission

        user = self._user("viewer-a")
        grant = ObjectPermission.objects.create(
            name="only a", object_types=["device", "site"], actions=["view"])
        grant.users.add(user)
        grant.tenants.set([self.tenant])
        grant.sites.set([self.a])
        self._login(user)
        got = self.client.get(f"/api/devices/{self.dev_a.pk}/").json()
        self.assertIsNone(got["local_elsewhere"]["role_id"]["site"])


class RegistryTests(_Base):
    def test_every_local_catalog_a_site_row_names_is_covered(self):
        """A new foreign key to a local catalog is checked without being
        listed anywhere."""
        from django.apps import apps

        from auth_api.site_paths import SITE_PATHS

        for m in apps.get_models():
            if m._meta.model_name not in SITE_PATHS or m._meta.model_name == "delivery":
                continue
            want = {f.name for f in m._meta.concrete_fields
                    if f.many_to_one and f.related_model in catalogs()}
            got = {f for f, _cat in uses_of(m).fks}
            self.assertEqual(got, want, m._meta.label)
        self.assertIn("role", {f for f, _ in uses_of(Device).fks})
        self.assertIn(DeviceRole, catalogs())
        self.assertNotIn(Site, catalogs())
