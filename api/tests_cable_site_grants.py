"""A cable grant limited to sites (docs/access/permissions.md).

A cable has no site of its own: it is local to a site when every end is.
A grant on Cables limited to sites writes a cable only when every end the
write touches - the old ends and the new - is inside the grant's sites, on
every path that writes or authorises a cable. Superusers and tenant-wide
grants are unchanged.
"""
from __future__ import annotations

from django.contrib.auth import get_user_model
from rest_framework.test import APITestCase

from auth_api import rbac
from auth_api.models import ObjectPermission, UserProfile
from core.models import Organization, Tenant

from .models import (
    Cable,
    CableTermination,
    Device,
    DeviceType,
    FloorPlan,
    Interface,
    Site,
    VirtualChassis,
)

CABLES = "/api/cables/"


def end(port):
    return [{"kind": "interface", "id": str(port.id)}]


class _Case(APITestCase):
    def setUp(self):
        org = Organization.objects.create(name="Acme", slug="acme")
        self.tenant = Tenant.objects.create(org=org, name="Acme", slug="acme")
        self.site_a = Site.objects.create(tenant=self.tenant, name="dc-a")
        self.site_b = Site.objects.create(tenant=self.tenant, name="dc-b")
        dt = DeviceType.objects.create(tenant=self.tenant, name="sw")
        self.a1 = Device.objects.create(tenant=self.tenant, name="a1", device_type=dt,
                                        site=self.site_a)
        self.a2 = Device.objects.create(tenant=self.tenant, name="a2", device_type=dt,
                                        site=self.site_a)
        self.b1 = Device.objects.create(tenant=self.tenant, name="b1", device_type=dt,
                                        site=self.site_b)
        self.ia = [Interface.objects.create(device=self.a1, name=f"a{n}") for n in range(4)]
        self.ia2 = [Interface.objects.create(device=self.a2, name=f"a{n}") for n in range(4)]
        self.ib = [Interface.objects.create(device=self.b1, name=f"b{n}") for n in range(4)]

    def cable(self, a, b, **kw):
        c = Cable.objects.create(tenant=self.tenant, **kw)
        CableTermination.objects.create(cable=c, end="A", interface=a)
        CableTermination.objects.create(cable=c, end="B", interface=b)
        return c

    def login(self, user):
        self.client.force_login(user)
        s = self.client.session
        s["current_tenant_id"] = str(self.tenant.id)
        s.save()

    def user(self, name, grants):
        """``grants``: ``[(types, actions, sites)]``; ``sites`` empty = tenant-wide."""
        user = get_user_model().objects.create_user(name, password="x")
        UserProfile.objects.create(user=user, role="custom").tenants.add(self.tenant)
        for i, (types, actions, sites) in enumerate(grants):
            perm = ObjectPermission.objects.create(
                name=f"{name}-{i}", object_types=list(types), actions=list(actions))
            perm.users.add(user)
            perm.tenants.add(self.tenant)
            if sites:
                perm.sites.set(sites)
        return user

    def local(self, name="local", actions=("view", "add", "change", "delete")):
        """Cables limited to site A, devices and ports there too."""
        return self.user(name, [
            (["cable", "device", "interface"], actions, [self.site_a]),
        ])


class HelperTests(_Case):
    """The shared rbac helpers read a cable's locality from its ends."""

    def test_can_act_on_reads_every_end(self):
        user = self.local()
        inside = self.cable(self.ia[0], self.ia2[0])
        across = self.cable(self.ia[1], self.ib[1])
        for action in ("change", "delete"):
            self.assertTrue(rbac.can_act_on(user, self.tenant, "cable", action, inside))
            self.assertFalse(rbac.can_act_on(user, self.tenant, "cable", action, across))

    def test_restrict_queryset_reads_every_end(self):
        user = self.local()
        inside = self.cable(self.ia[0], self.ia2[0])
        self.cable(self.ia[1], self.ib[1])
        qs = Cable.objects.filter(tenant=self.tenant)
        self.assertEqual(
            list(rbac.restrict_queryset(qs, user, self.tenant, "cable", "change")), [inside])

    def test_row_filter_is_not_tenant_wide(self):
        user = self.local()
        self.assertIsNot(rbac.row_filter(user, self.tenant, "cable", "change"), True)

    def test_site_scope_names_the_grant_sites(self):
        user = self.local()
        self.assertEqual(rbac.site_scope(user, self.tenant, "cable", "add"), {self.site_a.pk})

    def test_tenant_wide_and_superuser_unchanged(self):
        wide = self.user("wide", [(["cable"], ["view", "change"], [])])
        root = get_user_model().objects.create_superuser("root", "r@x.c", "x")
        across = self.cable(self.ia[1], self.ib[1])
        for user in (wide, root):
            self.assertTrue(rbac.can_act_on(user, self.tenant, "cable", "change", across))
            self.assertIsNone(rbac.site_scope(user, self.tenant, "cable", "change"))
        self.assertIs(rbac.row_filter(wide, self.tenant, "cable", "change"), True)


class CableApiTests(_Case):
    def setUp(self):
        super().setUp()
        self.login(self.local())

    def test_create_inside_own_site(self):
        r = self.client.post(CABLES, {"a": end(self.ia[0]), "b": end(self.ia2[0])},
                             format="json")
        self.assertEqual(r.status_code, 201, r.content)

    def test_create_to_another_site_refused(self):
        r = self.client.post(CABLES, {"a": end(self.ia[0]), "b": end(self.ib[0])},
                             format="json")
        self.assertEqual(r.status_code, 403, r.content)
        self.assertFalse(Cable.objects.exists())

    def test_move_an_end_to_another_site_refused(self):
        c = self.cable(self.ia[0], self.ia2[0])
        r = self.client.patch(f"{CABLES}{c.id}/", {"b": end(self.ib[0])}, format="json")
        self.assertEqual(r.status_code, 403, r.content)
        self.assertEqual(c.terminations.get(end="B").interface_id, self.ia2[0].id)

    def test_move_an_end_home_from_another_site_refused(self):
        c = self.cable(self.ia[0], self.ib[0])
        r = self.client.patch(f"{CABLES}{c.id}/", {"b": end(self.ia2[0])}, format="json")
        self.assertEqual(r.status_code, 404, r.content)
        self.assertEqual(c.terminations.get(end="B").interface_id, self.ib[0].id)

    def test_edit_and_delete_own_site_cable(self):
        c = self.cable(self.ia[0], self.ia2[0])
        r = self.client.patch(f"{CABLES}{c.id}/", {"label": "x"}, format="json")
        self.assertEqual(r.status_code, 200, r.content)
        r = self.client.delete(f"{CABLES}{c.id}/")
        self.assertEqual(r.status_code, 204, r.content)

    def test_edit_and_delete_across_sites_refused(self):
        c = self.cable(self.ia[0], self.ib[0])
        r = self.client.patch(f"{CABLES}{c.id}/", {"label": "x"}, format="json")
        self.assertEqual(r.status_code, 404, r.content)
        r = self.client.delete(f"{CABLES}{c.id}/")
        self.assertEqual(r.status_code, 404, r.content)
        self.assertTrue(Cable.objects.filter(pk=c.pk).exists())

    def test_bulk_create_across_sites_refused(self):
        r = self.client.post(f"{CABLES}bulk-create/", {"cables": [
            {"a": end(self.ia[0]), "b": end(self.ia2[0])},
            {"a": end(self.ia[1]), "b": end(self.ib[1])},
        ]}, format="json")
        self.assertEqual(r.status_code, 403, r.content)
        self.assertFalse(Cable.objects.exists())

    def test_routing_put_across_sites_refused(self):
        c = self.cable(self.ia[0], self.ib[0])
        plan = FloorPlan.objects.create(tenant=self.tenant, site=self.site_a, name="hall")
        r = self.client.put(f"{CABLES}{c.id}/routing/",
                            {"floor_plan": str(plan.id), "tray_ids": []}, format="json")
        self.assertIn(r.status_code, (403, 404), r.content)

    def test_auto_route_across_sites_refused(self):
        c = self.cable(self.ia[0], self.ib[0])
        plan = FloorPlan.objects.create(tenant=self.tenant, site=self.site_a, name="hall")
        r = self.client.post(f"{CABLES}{c.id}/auto-route/",
                             {"floor_plan": str(plan.id)}, format="json")
        self.assertIn(r.status_code, (403, 404), r.content)


class StackAutoConnectTests(_Case):
    """Auto-connect makes and deletes cables between the members."""

    def setUp(self):
        super().setUp()
        self.vc = VirtualChassis.objects.create(tenant=self.tenant, name="STACK")
        for pos, dev in enumerate((self.a1, self.a2), start=1):
            dev.virtual_chassis = self.vc
            dev.vc_position = pos
            dev.save()
        self.vc.master = self.a1
        self.vc.save()

    def toggle(self):
        return self.client.patch(f"/api/virtual-chassis/{self.vc.id}/",
                                 {"auto_connect_stack": True}, format="json")

    def test_cable_grant_at_another_site_refused(self):
        self.login(self.user("op", [
            (["virtualchassis", "device"], ["view", "change"], [self.site_a]),
            (["cable"], ["view", "add", "delete"], [self.site_b]),
        ]))
        r = self.toggle()
        self.assertEqual(r.status_code, 400, r.content)
        self.vc.refresh_from_db()
        self.assertFalse(self.vc.auto_connect_stack)

    def test_cable_grant_at_the_stack_site_allowed(self):
        self.login(self.user("op", [
            (["virtualchassis", "device"], ["view", "change"], [self.site_a]),
            (["cable"], ["view", "add", "delete"], [self.site_a]),
        ]))
        r = self.toggle()
        self.assertEqual(r.status_code, 200, r.content)


class StackJoinTests(_Case):
    """Joining or leaving a stack that auto-connects rewires its cables, so
    a device edit that does it needs cable rights at the stack's sites."""

    def setUp(self):
        super().setUp()
        self.vc = VirtualChassis.objects.create(
            tenant=self.tenant, name="B-STACK", auto_connect_stack=True)
        self.b1.virtual_chassis = self.vc
        self.b1.vc_position = 1
        self.b1.save()

    def join(self):
        return self.client.patch(f"/api/devices/{self.a1.id}/", {
            "virtual_chassis_id": str(self.vc.id), "vc_position": 2}, format="json")

    def test_device_rights_alone_cannot_join(self):
        self.login(self.user("op", [
            (["device", "interface"], ["view", "change"], [self.site_a]),
            (["virtualchassis"], ["view"], []),
        ]))
        r = self.join()
        self.assertEqual(r.status_code, 400, r.content)
        self.a1.refresh_from_db()
        self.assertIsNone(self.a1.virtual_chassis_id)

    def test_a_cable_grant_at_one_site_cannot_join_across(self):
        self.login(self.user("op", [
            (["device", "interface"], ["view", "change"], [self.site_a]),
            (["virtualchassis"], ["view"], []),
            (["cable"], ["view", "add", "delete"], [self.site_a]),
        ]))
        self.assertEqual(self.join().status_code, 400)

    def test_cable_rights_at_both_sites_join(self):
        self.login(self.user("op", [
            (["device", "interface"], ["view", "change"], [self.site_a]),
            (["virtualchassis"], ["view"], []),
            (["cable"], ["view", "add", "delete"], [self.site_a, self.site_b]),
        ]))
        r = self.join()
        self.assertEqual(r.status_code, 200, r.content)

    def test_a_stack_without_auto_connect_needs_no_cable_rights(self):
        self.vc.auto_connect_stack = False
        self.vc.save()
        self.login(self.user("op", [
            (["device", "interface"], ["view", "change"], [self.site_a]),
            (["virtualchassis"], ["view"], []),
        ]))
        self.assertEqual(self.join().status_code, 200)


class PlannedChangeTests(_Case):
    """Applying a planned cable edit or create is a cable write."""

    def setUp(self):
        super().setUp()
        from planning.models import PlannedChange  # noqa: F401 - app loaded

        self.op = self.user("op", [
            (["cable", "device", "interface"], ["view", "add", "change"], [self.site_a]),
            (["plannedchange"], ["view", "add", "change"], []),
        ])
        self.login(self.op)

    def stage(self, **kw):
        from planning.models import PlannedChange

        return PlannedChange.objects.create(
            tenant=self.tenant, title="t", object_type="api.cable",
            object_site_id=self.site_a.pk, created_by=self.op, **kw)

    def apply(self, pc):
        return self.client.post(f"/api/planning/planned-changes/{pc.id}/apply/", {},
                                format="json")

    def test_edit_of_a_cable_across_sites_refused(self):
        c = self.cable(self.ia[0], self.ib[0], label="old")
        pc = self.stage(kind="update", object_id=c.pk, payload={"label": "new"},
                        before={"label": "old"})
        r = self.apply(pc)
        # The change hides with its cable, which this grant can't view.
        self.assertIn(r.status_code, (403, 404), r.content)
        c.refresh_from_db()
        self.assertEqual(c.label, "old")

    def test_edit_moving_an_end_away_refused(self):
        c = self.cable(self.ia[0], self.ia2[0])
        pc = self.stage(kind="update", object_id=c.pk, payload={"b": end(self.ib[0])},
                        before={})
        r = self.apply(pc)
        self.assertEqual(r.status_code, 403, r.content)
        self.assertEqual(c.terminations.get(end="B").interface_id, self.ia2[0].id)

    def test_create_across_sites_refused(self):
        pc = self.stage(kind="create", payload={"a": end(self.ia[0]), "b": end(self.ib[0])})
        r = self.apply(pc)
        self.assertEqual(r.status_code, 403, r.content)
        self.assertFalse(Cable.objects.exists())

    def test_create_inside_own_site(self):
        pc = self.stage(kind="create", payload={"a": end(self.ia[0]), "b": end(self.ia2[0])})
        r = self.apply(pc)
        self.assertEqual(r.status_code, 200, r.content)
        self.assertEqual(Cable.objects.count(), 1)
