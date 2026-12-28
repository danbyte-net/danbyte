"""A floor plan's view defaults (#574): the per-key merge endpoint, the shape
and size checks on ``state``, permissions, and the change log."""
from django.contrib.auth import get_user_model
from rest_framework.test import APITestCase

from audit.models import ChangeLogEntry
from auth_api.models import ObjectPermission, UserProfile
from core.models import Organization, Tenant

from . import floor_plan_view_defaults as vd
from .models import FloorPlan, Location, Site

User = get_user_model()


class _Base(APITestCase):
    def setUp(self):
        self.org = Organization.objects.create(name="Acme", slug="acme")
        self.tenant = Tenant.objects.create(org=self.org, name="Acme", slug="acme")
        self.admin = User.objects.create_superuser("admin", "admin@example.com", "x")
        self.site = Site.objects.create(tenant=self.tenant, name="AMS")
        self.loc = Location.objects.create(
            tenant=self.tenant, site=self.site, name="Hall A", slug="hall-a"
        )
        self.plan = FloorPlan.objects.create(
            tenant=self.tenant, location=self.loc, name="Ground",
            state={"detail": "auto", "shell_3d": "solid", "show_3d_ceiling": False},
        )
        self.url = f"/api/floor-plans/{self.plan.id}/view-defaults/"
        self._login(self.admin)

    def _login(self, user, tenant=None):
        self.client.force_login(user)
        s = self.client.session
        s["current_tenant_id"] = str((tenant or self.tenant).id)
        s.save()

    def _member(self, name, actions, sites=()):
        u = User.objects.create_user(name, password="x")
        UserProfile.objects.create(user=u).tenants.add(self.tenant)
        perm = ObjectPermission.objects.create(
            name=name, object_types=["floorplan"], actions=list(actions)
        )
        perm.users.add(u)
        perm.tenants.add(self.tenant)
        for s in sites:
            perm.sites.add(s)
        return u


class MergeTests(_Base):
    def test_two_editors_keep_each_others_keys(self):
        # Both pages loaded the same state; each sends only its own key.
        r = self.client.patch(self.url, {"show_3d_ceiling": True}, format="json")
        self.assertEqual(r.status_code, 200, r.content)
        r = self.client.patch(self.url, {"shell_3d": "xray"}, format="json")
        self.assertEqual(r.status_code, 200, r.content)
        want = {"detail": "auto", "shell_3d": "xray", "show_3d_ceiling": True}
        self.assertEqual(r.json(), {"state": want})
        self.plan.refresh_from_db()
        self.assertEqual(self.plan.state, want)

    def test_merge_reads_the_row_not_the_callers_copy(self):
        stale = FloorPlan.objects.get(pk=self.plan.pk)
        FloorPlan.objects.filter(pk=self.plan.pk).update(
            state={**self.plan.state, "show_3d_ceiling": True}
        )
        vd.merge(stale, {"shell_3d": "xray"}, [])
        self.plan.refresh_from_db()
        self.assertTrue(self.plan.state["show_3d_ceiling"])
        self.assertEqual(self.plan.state["shell_3d"], "xray")

    def test_direction_lines_takes_a_name_only(self):
        r = self.client.patch(self.url, {"direction_lines": "racks"}, format="json")
        self.assertEqual(r.status_code, 200, r.content)
        self.assertEqual(r.json()["state"]["direction_lines"], "racks")
        r = self.client.patch(self.url, {"direction_lines": False}, format="json")
        self.assertEqual(r.status_code, 400, r.content)

    def test_null_removes_a_key(self):
        r = self.client.patch(self.url, {"detail": None, "show_trays": False},
                              format="json")
        self.assertEqual(r.status_code, 200, r.content)
        self.assertEqual(
            r.json()["state"],
            {"shell_3d": "solid", "show_3d_ceiling": False, "show_trays": False},
        )

    def test_empty_state_column(self):
        FloorPlan.objects.filter(pk=self.plan.pk).update(state={})
        r = self.client.patch(self.url, {"hidden": {"types": ["x"]}}, format="json")
        self.assertEqual(r.json()["state"], {"hidden": {"types": ["x"]}})


class ValidationTests(_Base):
    def test_patch_body_must_be_an_object(self):
        for body in ([1, 2], {}):
            r = self.client.patch(self.url, body, format="json")
            self.assertEqual(r.status_code, 400, body)

    def test_types_of_display_keys(self):
        r = self.client.patch(self.url, {"show_3d_ceiling": "yes", "hidden": [1]},
                              format="json")
        self.assertEqual(r.status_code, 400)
        self.assertEqual(set(r.json()), {"show_3d_ceiling", "hidden"})
        r = self.client.patch(self.url, {"area_names": {"position": "nowhere"}},
                              format="json")
        self.assertEqual(r.status_code, 400)
        self.assertIn("area_names", r.json())
        self.plan.refresh_from_db()
        self.assertFalse(self.plan.state["show_3d_ceiling"])

    def test_size_cap_on_the_merged_state(self):
        big = "x" * (vd.MAX_STATE_BYTES // 2)
        r = self.client.patch(self.url, {"note_a": big}, format="json")
        self.assertEqual(r.status_code, 200, r.content[:200])
        r = self.client.patch(self.url, {"note_b": big}, format="json")
        self.assertEqual(r.status_code, 400)
        self.assertIn("state", r.json())
        self.plan.refresh_from_db()
        self.assertNotIn("note_b", self.plan.state)

    def test_plan_patch_checks_state_too(self):
        url = f"/api/floor-plans/{self.plan.id}/"
        r = self.client.patch(url, {"state": "nope"}, format="json")
        self.assertEqual(r.status_code, 400)
        r = self.client.patch(
            url, {"state": {"blob": "x" * (vd.MAX_STATE_BYTES + 1)}}, format="json"
        )
        self.assertEqual(r.status_code, 400)
        self.assertIn("state", r.json())
        r = self.client.patch(url, {"state": {"show_fov": 1}}, format="json")
        self.assertEqual(r.status_code, 400)
        # Keys the plan has always taken still round-trip.
        r = self.client.patch(url, {"state": {"overlay": "power", "grid": False}},
                              format="json")
        self.assertEqual(r.status_code, 200, r.content)


class PermissionTests(_Base):
    def test_viewer_is_refused(self):
        self._login(self._member("viewer", ["view"]))
        r = self.client.patch(self.url, {"show_3d_ceiling": True}, format="json")
        self.assertEqual(r.status_code, 403)
        self.plan.refresh_from_db()
        self.assertFalse(self.plan.state["show_3d_ceiling"])

    def test_editor_may(self):
        self._login(self._member("editor", ["view", "change"]))
        r = self.client.patch(self.url, {"show_3d_ceiling": True}, format="json")
        self.assertEqual(r.status_code, 200, r.content)

    def test_other_tenant_is_not_found(self):
        other = Tenant.objects.create(org=self.org, name="Other", slug="other")
        other_site = Site.objects.create(tenant=other, name="LON")
        plan = FloorPlan.objects.create(tenant=other, site=other_site, name="X")
        r = self.client.patch(f"/api/floor-plans/{plan.id}/view-defaults/",
                              {"show_3d_ceiling": True}, format="json")
        self.assertEqual(r.status_code, 404)
        plan.refresh_from_db()
        self.assertNotIn("show_3d_ceiling", plan.state)

    def test_site_limited_change_grant(self):
        other_site = Site.objects.create(tenant=self.tenant, name="LON")
        far = FloorPlan.objects.create(tenant=self.tenant, site=other_site, name="Far")
        user = self._member("local", ["view", "change"], sites=[self.site])
        self._login(user)
        r = self.client.patch(self.url, {"show_3d_ceiling": True}, format="json")
        self.assertEqual(r.status_code, 200, r.content)
        r = self.client.patch(f"/api/floor-plans/{far.id}/view-defaults/",
                              {"show_3d_ceiling": True}, format="json")
        self.assertEqual(r.status_code, 404)
        far.refresh_from_db()
        self.assertNotIn("show_3d_ceiling", far.state)

    def test_view_everywhere_change_at_one_site(self):
        other_site = Site.objects.create(tenant=self.tenant, name="LON")
        far = FloorPlan.objects.create(tenant=self.tenant, site=other_site, name="Far")
        user = self._member("reader", ["view"])
        perm = ObjectPermission.objects.create(
            name="local-change", object_types=["floorplan"], actions=["change"]
        )
        perm.users.add(user)
        perm.tenants.add(self.tenant)
        perm.sites.add(self.site)
        self._login(user)
        r = self.client.patch(f"/api/floor-plans/{far.id}/view-defaults/",
                              {"show_3d_ceiling": True}, format="json")
        self.assertIn(r.status_code, (403, 404))
        far.refresh_from_db()
        self.assertNotIn("show_3d_ceiling", far.state)


class ChangeLogTests(_Base):
    def _entries(self):
        return ChangeLogEntry.objects.filter(
            object_type="api.floorplan", object_id=str(self.plan.pk)
        ).order_by("timestamp")

    def test_one_compact_entry_with_the_changed_keys(self):
        FloorPlan.objects.filter(pk=self.plan.pk).update(
            state={**self.plan.state, "hidden": {"tiles": ["t"] * 2000}}
        )
        before = self._entries().count()
        r = self.client.patch(self.url, {"show_3d_ceiling": True}, format="json")
        self.assertEqual(r.status_code, 200)
        entries = list(self._entries())
        self.assertEqual(len(entries), before + 1)
        e = entries[-1]
        self.assertEqual(e.action, "update")
        self.assertEqual(e.changes, {"state": {
            "changed_keys": ["show_3d_ceiling"],
            "old": {"show_3d_ceiling": False},
            "new": {"show_3d_ceiling": True},
        }})
        self.assertIsNone(e.pre_change)
        self.assertIsNone(e.post_change)
        self.assertEqual(e.cause, "View defaults")
        self.assertEqual(e.user_id, self.admin.pk)

    def test_no_entry_when_nothing_changed(self):
        before = self._entries().count()
        self.client.patch(self.url, {"shell_3d": "solid"}, format="json")
        self.assertEqual(self._entries().count(), before)

    def test_long_value_logged_by_size(self):
        tiles = [f"tile-{i:05d}" for i in range(500)]
        self.client.patch(self.url, {"hidden": {"tiles": tiles}}, format="json")
        e = self._entries().last()
        self.assertEqual(e.changes["state"]["changed_keys"], ["hidden"])
        self.assertIsNone(e.changes["state"]["old"]["hidden"])
        self.assertIn("bytes", e.changes["state"]["new"]["hidden"])

    def test_plan_updates_still_logged(self):
        url = f"/api/floor-plans/{self.plan.id}/"
        r = self.client.patch(url, {"name": "Ground floor"}, format="json")
        self.assertEqual(r.status_code, 200, r.content)
        e = self._entries().last()
        self.assertEqual(e.changes["name"], {"old": "Ground", "new": "Ground floor"})
        # A whole-state write is logged by its changed keys, not copied twice.
        r = self.client.patch(url, {"state": {**self.plan.state, "detail": "full"}},
                              format="json")
        self.assertEqual(r.status_code, 200, r.content)
        e = self._entries().last()
        self.assertEqual(e.changes["state"]["changed_keys"], ["detail"])
        self.assertEqual(set(e.post_change["state"]), {"keys", "bytes"})
