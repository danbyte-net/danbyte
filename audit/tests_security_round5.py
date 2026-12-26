from __future__ import annotations

import uuid

from django.contrib.auth.models import User
from django.test import TestCase
from rest_framework.test import APITestCase

from api.models import Device, DeviceType, Site
from auth_api.models import ObjectPermission, UserProfile
from core.migration_testing import OldTables
from core.models import (
    DeploymentSettings,
    Organization,
    Tenant,
    TenantSettings,
)

from .models import ChangeLogEntry, JournalEntry
from .site_capture import UNKNOWN_SITE


class AuditSiteBackfillMigrationTests(TestCase):
    """0007 on entries from before it: one whose object is gone is nobody's to
    see, one of a local catalog belongs to that catalog's site."""

    def test_forward_migration_fails_closed_and_backfills_local_catalogs(self):
        org = Organization.objects.create(name="Migration Org", slug="migration-org")
        tenant = Tenant.objects.create(org=org, name="Migration Tenant", slug="migration-tenant")
        site = Site.objects.create(tenant=tenant, name="Migration Site")
        migration = ("audit", "0007_backfill_audit_site_scope")
        old = OldTables(migration, models=[
            ("audit", "ChangeLogEntry"), ("audit", "JournalEntry"), ("api", "DeviceType"),
            ("core", "DeploymentSettings"), ("core", "TenantSettings")])

        def make(app, model, /, **values):
            return old.apps.get_model(app, model).objects.create(**values)

        make("core", "DeploymentSettings", pk=1, enhanced_site_separation=False)
        make("core", "TenantSettings", tenant_id=tenant.pk, override_separation=True,
             enhanced_site_separation=True)
        local = make("api", "DeviceType", tenant_id=tenant.pk, name="Local catalog",
                     owning_site_id=site.pk)
        gone = {"object_type": "api.device", "object_id": str(uuid.uuid4())}
        catalog = {"object_type": "api.devicetype", "object_id": str(local.pk)}
        rows = [
            (name, make("audit", name, tenant_id=tenant.pk, **about, **extra).pk, expected)
            for name, extra in (
                ("ChangeLogEntry", {"action": "update", "object_label": "x", "object_repr": "x",
                                    "changes": {}}),
                ("JournalEntry", {"comments": "legacy"}))
            for about, expected in ((gone, UNKNOWN_SITE), (catalog, site.pk))
        ]

        new = old.migrate(migration)
        for name, pk, expected in rows:
            self.assertEqual(
                new.get_model("audit", name).objects.get(pk=pk).object_site_id, expected, name)


class AuditGrantCompositionTests(APITestCase):
    def setUp(self):
        org = Organization.objects.create(name="Grant Org", slug="grant-org")
        self.tenant = Tenant.objects.create(org=org, name="Grant Tenant", slug="grant")
        self.site_a = Site.objects.create(tenant=self.tenant, name="Grant Site A")
        self.site_b = Site.objects.create(tenant=self.tenant, name="Grant Site B")
        self.user = User.objects.create_user("audit-grants", password="x")
        UserProfile.objects.create(user=self.user, role="custom").tenants.add(
            self.tenant
        )

    def _grant(self, name, *, site, constraints=None):
        permission = ObjectPermission.objects.create(
            name=name,
            object_types=["device"],
            actions=["view"],
            constraints=constraints,
        )
        permission.users.add(self.user)
        permission.tenants.add(self.tenant)
        permission.sites.add(site)

    def _login(self):
        self.client.force_login(self.user)
        session = self.client.session
        session["current_tenant_id"] = str(self.tenant.id)
        session.save()

    def test_constraints_remain_paired_with_each_grants_site_scope(self):
        allowed_a = Device.objects.create(
            tenant=self.tenant, site=self.site_a, name="allowed-a"
        )
        denied_a = Device.objects.create(
            tenant=self.tenant, site=self.site_a, name="denied-a"
        )
        allowed_b = Device.objects.create(
            tenant=self.tenant, site=self.site_b, name="allowed-b"
        )
        denied_b = Device.objects.create(
            tenant=self.tenant, site=self.site_b, name="denied-b"
        )
        self._grant(
            "constrained site A",
            site=self.site_a,
            constraints={"name__startswith": "allowed"},
        )
        self._grant("unconstrained site B", site=self.site_b)
        self._login()

        response = self.client.get(
            "/api/changelog/?object_type=api.device&page_size=200"
        )
        self.assertEqual(response.status_code, 200)
        object_ids = {row["object_id"] for row in response.json()["results"]}
        self.assertIn(str(allowed_a.id), object_ids)
        self.assertNotIn(str(denied_a.id), object_ids)
        self.assertIn(str(allowed_b.id), object_ids)
        self.assertIn(str(denied_b.id), object_ids)


class AuditTenantBoundaryTests(APITestCase):
    def setUp(self):
        org = Organization.objects.create(name="Tenant Org", slug="tenant-org")
        self.tenant_a = Tenant.objects.create(
            org=org, name="Tenant A", slug="tenant-a"
        )
        self.tenant_b = Tenant.objects.create(
            org=org, name="Tenant B", slug="tenant-b"
        )
        self.user = User.objects.create_user("tenant-auditor", password="x")
        UserProfile.objects.create(user=self.user, role="custom").tenants.add(
            self.tenant_a
        )
        permission = ObjectPermission.objects.create(
            name="constrained tenant view",
            object_types=["tenant"],
            actions=["view"],
            constraints={"name__startswith": "Tenant"},
        )
        permission.users.add(self.user)
        permission.tenants.add(self.tenant_a)
        self._login(self.user)

    def _login(self, user):
        self.client.force_login(user)
        session = self.client.session
        session["current_tenant_id"] = str(self.tenant_a.id)
        session.save()

    def _history(self, tenant):
        response = self.client.get(
            "/api/changelog/",
            {
                "object_type": "core.tenant",
                "object_id": str(tenant.id),
                "page_size": 200,
            },
        )
        self.assertEqual(response.status_code, 200)
        return response.json()["results"]

    def test_constrained_tenant_history_is_clamped_to_active_tenant(self):
        self.assertTrue(self._history(self.tenant_a))
        self.assertEqual(self._history(self.tenant_b), [])

    def test_superuser_tenant_history_is_clamped_to_active_tenant(self):
        superuser = User.objects.create_superuser("audit-root", password="x")
        self._login(superuser)
        self.assertTrue(self._history(self.tenant_a))
        self.assertEqual(self._history(self.tenant_b), [])

    def test_foreign_tenant_cannot_be_targeted_by_journal_create(self):
        foreign = self.client.post(
            "/api/journal/",
            {
                "object_type": "core.tenant",
                "object_id": str(self.tenant_b.id),
                "kind": "info",
                "comments": "foreign",
            },
            format="json",
        )
        self.assertEqual(foreign.status_code, 403)

        current = self.client.post(
            "/api/journal/",
            {
                "object_type": "core.tenant",
                "object_id": str(self.tenant_a.id),
                "kind": "info",
                "comments": "current",
            },
            format="json",
        )
        self.assertEqual(current.status_code, 201, current.content)
