"""Rows attached to an object through ``(object_type, object_id)`` follow
the caller's site scope, with enhanced site separation on or off: a user
limited to one site cannot list, read, edit or delete documents, contact and
certificate assignments, maintenance impacts, planned changes, task links
or Zabbix template rules on objects at another site."""
from __future__ import annotations

import hashlib
from datetime import timedelta

from django.contrib.auth.models import User
from django.utils import timezone
from rest_framework.test import APITestCase

from auth_api.models import ObjectPermission, UserProfile
from core.models import DeploymentSettings, Organization, Tenant
from integrations.models import IntegrationSettings
from monitoring.models import Certificate, CertificateAssignment, EventImpact, MaintenanceEvent
from planning.models import Board, PlannedChange, Task, TaskLink, seed_default_statuses
from zabbix.models import ZabbixConnection, ZabbixProvisionRule

from .models import (
    Contact,
    ContactAssignment,
    Device,
    DeviceRole,
    DeviceType,
    Document,
    Manufacturer,
    Site,
)
from .test_utils import status_for


class _GenericLinkScope:
    separation = False

    def setUp(self):
        org = Organization.objects.create(name="G", slug="g")
        self.tenant = Tenant.objects.create(org=org, name="Globex", slug="globex")
        self.s1 = Site.objects.create(tenant=self.tenant, name="site-01")
        self.s2 = Site.objects.create(tenant=self.tenant, name="site-02")
        mfr = Manufacturer.objects.create(tenant=self.tenant, name="M", slug="m")
        dt = DeviceType.objects.create(tenant=self.tenant, manufacturer=mfr, model="X")
        role = DeviceRole.objects.create(tenant=self.tenant, name="R", slug="r")
        self.mine = Device.objects.create(
            tenant=self.tenant, name="own-hub", site=self.s1, device_type=dt, role=role,
        )
        self.hidden = Device.objects.create(
            tenant=self.tenant, name="hidden-hub", site=self.s2, device_type=dt, role=role,
        )
        self.user = self._user("s1only", sites=[self.s1])
        self.wide = self._user("everywhere", sites=[])
        dep = DeploymentSettings.load()
        dep.enhanced_site_separation = self.separation
        dep.save()

        contact = Contact.objects.create(tenant=self.tenant, name="Ada")
        cert = Certificate.objects.create(
            tenant=self.tenant, fingerprint_sha256=hashlib.sha256(b"c").hexdigest(),
            subject_cn="svc", not_before=timezone.now() - timedelta(days=1),
            not_after=timezone.now() + timedelta(days=90), uploaded=True,
        )
        event = MaintenanceEvent.objects.create(
            tenant=self.tenant, name="Upgrade", status=status_for(self.tenant, "confirmed"),
            starts_at=timezone.now() + timedelta(days=2),
            ends_at=timezone.now() + timedelta(days=2, hours=1),
        )
        IntegrationSettings.objects.update_or_create(
            tenant=self.tenant, defaults={"zabbix_enabled": True}
        )
        conn = ZabbixConnection.objects.create(
            tenant=self.tenant, name="zbx", url="https://z.example.com",
            credentials={"token": "t"},
        )
        self.event = event
        board = Board.objects.create(tenant=self.tenant, name="Ops", slug="ops")
        seed_default_statuses(board)
        task = self.task = Task.objects.create(
            tenant=self.tenant, board=board, status=board.statuses.first(), title="t",
        )
        self.rows = {}
        for key, dev in (("mine", self.mine), ("hidden", self.hidden)):
            label, oid, site = "api.device", dev.pk, dev.site_id
            self.rows[key] = {
                "/api/documents/": Document.objects.create(
                    tenant=self.tenant, name=f"doc-{key}", object_type=label, object_id=oid,
                    url="https://example.com/runbook", object_site_id=site,
                ),
                "/api/contact-assignments/": ContactAssignment.objects.create(
                    tenant=self.tenant, contact=contact, object_type=label,
                    object_id=str(oid),
                ),
                "/api/monitoring/certificate-assignments/": CertificateAssignment.objects.create(
                    tenant=self.tenant, certificate=cert, object_type=label,
                    object_id=str(oid),
                ),
                "/api/monitoring/event-impacts/": EventImpact.objects.create(
                    tenant=self.tenant, event=event, object_type=label, object_id=oid,
                    object_site_id=site,
                ),
                "/api/planning/links/": TaskLink.objects.create(
                    tenant=self.tenant, task=task, object_type=label, object_id=oid,
                    object_site_id=site,
                ),
                "/api/planning/planned-changes/": PlannedChange.objects.create(
                    tenant=self.tenant, task=task, object_type=label, object_id=oid,
                    object_site_id=site, payload={"serial": "X"}, before={"serial": ""},
                ),
                "/api/zabbix/template-rules/": ZabbixProvisionRule.objects.create(
                    tenant=self.tenant, connection=conn, scope=ZabbixProvisionRule.SCOPE_SITE,
                    object_id=site, templates=["ICMP Ping"],
                ),
            }
        self.client.force_login(self.user)
        self.client.post(f"/api/tenants/{self.tenant.id}/switch/")

    def _user(self, name, sites):
        user = User.objects.create_user(name, password="x")
        UserProfile.objects.create(user=user).tenants.add(self.tenant)
        grant = ObjectPermission.objects.create(
            name=name, object_types=["*"], actions=["view", "add", "change", "delete"],
        )
        grant.tenants.set([self.tenant])
        grant.sites.set(sites)
        grant.users.add(user)
        return user

    def _ids(self, url):
        res = self.client.get(f"{url}?page_size=500")
        self.assertEqual(res.status_code, 200, res.content)
        body = res.json()
        return {str(r["id"]) for r in (body["results"] if isinstance(body, dict) else body)}

    def test_list_holds_only_rows_on_objects_the_user_may_view(self):
        for url, row in self.rows["hidden"].items():
            with self.subTest(url):
                ids = self._ids(url)
                self.assertIn(str(self.rows["mine"][url].pk), ids)
                self.assertNotIn(str(row.pk), ids)

    def test_detail_update_and_delete_of_another_sites_row_are_404(self):
        for url, row in self.rows["hidden"].items():
            with self.subTest(url):
                detail = f"{url}{row.pk}/"
                self.assertEqual(self.client.get(detail).status_code, 404)
                self.assertEqual(
                    self.client.patch(detail, {"note": "x"}, format="json").status_code, 404
                )
                self.assertEqual(self.client.delete(detail).status_code, 404)
                self.assertTrue(type(row).objects.filter(pk=row.pk).exists())

    def test_own_sites_rows_stay_readable(self):
        for url, row in self.rows["mine"].items():
            with self.subTest(url):
                self.assertEqual(self.client.get(f"{url}{row.pk}/").status_code, 200)

    def test_own_sites_rows_can_be_edited_and_deleted(self):
        for url, row in self.rows["mine"].items():
            with self.subTest(url):
                detail = f"{url}{row.pk}/"
                self.assertEqual(
                    self.client.patch(detail, {}, format="json").status_code, 200
                )
                self.assertEqual(self.client.delete(detail).status_code, 204)

    def test_a_tenant_wide_user_still_sees_every_sites_rows(self):
        self.client.force_login(self.wide)
        self.client.post(f"/api/tenants/{self.tenant.id}/switch/")
        for url in self.rows["hidden"]:
            with self.subTest(url):
                ids = self._ids(url)
                self.assertIn(str(self.rows["mine"][url].pk), ids)
                self.assertIn(str(self.rows["hidden"][url].pk), ids)
                row = self.rows["hidden"][url]
                self.assertEqual(self.client.get(f"{url}{row.pk}/").status_code, 200)

    def test_an_event_and_a_task_show_only_the_visible_objects(self):
        res = self.client.get(f"/api/monitoring/maintenance-events/{self.event.pk}/")
        self.assertEqual(res.status_code, 200, res.content)
        self.assertEqual(
            [i["id"] for i in res.json()["impacts"]],
            [str(self.rows["mine"]["/api/monitoring/event-impacts/"].pk)],
        )
        res = self.client.get(f"/api/planning/tasks/{self.task.pk}/")
        self.assertEqual(res.status_code, 200, res.content)
        body = res.json()
        self.assertEqual(
            [i["id"] for i in body["links"]],
            [str(self.rows["mine"]["/api/planning/links/"].pk)],
        )
        self.assertEqual(
            [i["id"] for i in body["planned_changes"]],
            [str(self.rows["mine"]["/api/planning/planned-changes/"].pk)],
        )

    def test_a_document_cannot_supersede_a_hidden_document(self):
        hidden = self.rows["hidden"]["/api/documents/"]
        res = self.client.post("/api/documents/", {
            "name": "v2", "object_type": "api.device", "object_id": str(self.mine.pk),
            "url": "https://example.com/v2", "supersedes": str(hidden.pk),
        }, format="json")
        self.assertEqual(res.status_code, 400, res.content)
        self.assertIn("supersedes", res.json())

    def test_rows_cannot_be_created_on_a_hidden_object(self):
        cert = CertificateAssignment.objects.first().certificate
        cases = {
            "/api/monitoring/certificate-assignments/": {
                "certificate": str(cert.pk), "object_type": "api.device",
            },
            "/api/monitoring/event-impacts/": {
                "event": str(self.event.pk), "object_type": "api.device",
            },
            "/api/planning/links/": {"task": str(self.task.pk), "object_type": "api.device"},
            "/api/documents/": {
                "name": "x", "object_type": "api.device", "url": "https://example.com/x",
            },
        }
        spare = Device.objects.create(
            tenant=self.tenant, name="own-spare", site=self.s1,
            device_type=self.mine.device_type, role=self.mine.role,
        )
        other = Device.objects.create(
            tenant=self.tenant, name="hidden-spare", site=self.s2,
            device_type=self.mine.device_type, role=self.mine.role,
        )
        for url, body in cases.items():
            with self.subTest(url):
                res = self.client.post(url, {**body, "object_id": str(other.pk)}, format="json")
                self.assertEqual(res.status_code, 403, res.content)
                res = self.client.post(url, {**body, "object_id": str(spare.pk)}, format="json")
                self.assertEqual(res.status_code, 201, res.content)
                self.assertFalse(
                    type(self.rows["hidden"][url]).objects.filter(object_id=other.pk).exists()
                )
        conn = ZabbixConnection.objects.get(tenant=self.tenant)
        ZabbixProvisionRule.objects.filter(connection=conn).delete()
        body = {"connection": str(conn.pk), "scope": "site", "templates": ["x"]}
        res = self.client.post(
            "/api/zabbix/template-rules/", {**body, "object_id": str(self.s2.pk)}, format="json"
        )
        self.assertEqual(res.status_code, 400, res.content)
        self.assertIn("object_id", res.json())
        res = self.client.post(
            "/api/zabbix/template-rules/", {**body, "object_id": str(self.s1.pk)}, format="json"
        )
        self.assertEqual(res.status_code, 201, res.content)

    def test_ingest_keeps_the_impacts_the_caller_cannot_see(self):
        from api.models import Provider

        provider = Provider.objects.create(tenant=self.tenant, name="P", slug="p")
        self.event.provider = provider
        self.event.external_ref = "REF-1"
        self.event.save()
        res = self.client.post("/api/monitoring/maintenance-events/ingest/", {
            "provider": "p", "external_ref": "REF-1", "name": "Upgrade",
            "starts_at": self.event.starts_at.isoformat(),
            "ends_at": self.event.ends_at.isoformat(),
            "impacts": [{"object_type": "api.device", "object_id": str(self.mine.pk)}],
        }, format="json")
        self.assertEqual(res.status_code, 200, res.content)
        hidden = self.rows["hidden"]["/api/monitoring/event-impacts/"]
        self.assertTrue(EventImpact.objects.filter(pk=hidden.pk).exists())
        self.assertFalse(
            EventImpact.objects.filter(pk=self.rows["mine"]["/api/monitoring/event-impacts/"].pk)
            .exists()
        )
        self.assertEqual(self.event.impacts.count(), 2)

    def test_snmp_vrf_binding_of_another_sites_object_is_404(self):
        from monitoring.models import SnmpVrfBinding

        from .models import VRF

        vrf = VRF.objects.create(tenant=self.tenant, name="mgmt")
        SnmpVrfBinding.objects.create(
            tenant=self.tenant, scope="device", object_id=self.hidden.pk, vrf=vrf,
        )
        base = "/api/monitoring/snmp-vrf-binding"
        for scope, obj in (("device", self.hidden), ("site", self.s2)):
            with self.subTest(scope):
                url = f"{base}/{scope}/{obj.pk}/"
                self.assertEqual(self.client.get(url).status_code, 404)
                res = self.client.put(url, {"vrf_id": None}, format="json")
                self.assertEqual(res.status_code, 404)
        self.assertTrue(SnmpVrfBinding.objects.filter(object_id=self.hidden.pk).exists())
        res = self.client.get(f"{base}/device/{self.mine.pk}/")
        self.assertEqual(res.status_code, 200, res.content)

    def test_a_document_on_a_hidden_object_cannot_be_renamed_or_replaced(self):
        doc = self.rows["hidden"]["/api/documents/"]
        res = self.client.patch(
            f"/api/documents/{doc.pk}/", {"name": "renamed"}, format="json"
        )
        self.assertEqual(res.status_code, 404)
        doc.refresh_from_db()
        self.assertEqual(doc.name, "doc-hidden")

    def test_a_contact_cannot_be_assigned_to_a_hidden_object(self):
        contact = Contact.objects.create(tenant=self.tenant, name="Bob")
        body = {"contact_id": str(contact.pk), "object_type": "api.device"}
        res = self.client.post(
            "/api/contact-assignments/", {**body, "object_id": str(self.hidden.pk)},
            format="json",
        )
        self.assertEqual(res.status_code, 403, res.content)
        res = self.client.post(
            "/api/contact-assignments/", {**body, "object_id": str(self.mine.pk)},
            format="json",
        )
        self.assertEqual(res.status_code, 201, res.content)


class GenericLinkScopeSeparationOffTests(_GenericLinkScope, APITestCase):
    separation = False


class GenericLinkScopeSeparationOnTests(_GenericLinkScope, APITestCase):
    separation = True
