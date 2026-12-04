"""Document file types and documents on more objects (#545).

The allow-list is built in plus the tenant's own extensions, and a refused
type (executables, scripts, markup a browser runs) never gets in, listed or
not. Downloads are inert attachments. Circuits and prefixes take documents end
to end, and a target in another tenant is refused.
"""
from __future__ import annotations

from unittest.mock import patch

from django.core.files.uploadedfile import SimpleUploadedFile

from core.models import Organization, Tenant, TenantSettings

from .document_files import (
    BUILTIN_EXTENSIONS,
    REFUSED_EXTENSIONS,
    allowed_extensions,
    clean_extra_extensions,
)
from .models import Circuit, Document, Prefix, Provider, Site
from .tests_documents import _Base

CERT = (
    b"-----BEGIN CERTIFICATE-----\nMIIBszCCAVmgAwIBAgIU\n-----END CERTIFICATE-----\n"
)
KEY = b"-----BEGIN PRIVATE KEY-----\nMIIEvQIBADANBgkqhkiG9w0B\n-----END PRIVATE KEY-----\n"


class ExtensionRuleTests(_Base):
    def _upload(self, name, body=b"x"):
        return self.client.post(
            "/api/documents/",
            {"name": name, "object_type": "api.device", "object_id": str(self.device.id),
             "file": SimpleUploadedFile(name, body, content_type="application/octet-stream")},
        )

    def test_builtin_lists_hold_no_refused_type(self):
        self.assertFalse(BUILTIN_EXTENSIONS & REFUSED_EXTENSIONS)

    def test_network_config_and_capture_files_accepted(self):
        for name in ("router.lcf", "sw.cfg", "fw.conf", "mt.rsc", "a.ini", "b.xml",
                     "dump.pcapng", "net.drawio", "rack.vsdx", "mail.eml"):
            with self.subTest(name=name):
                self.assertEqual(self._upload(name).status_code, 201)

    def test_unknown_and_dangerous_refused(self):
        for name in ("a.exe", "a.html", "a.svg", "a.ps1", "a.sh", "a.dwg", "noext"):
            with self.subTest(name=name):
                self.assertEqual(self._upload(name).status_code, 400)

    def test_public_certificate_accepted_private_key_refused(self):
        self.assertEqual(self._upload("site.pem", CERT).status_code, 201)
        r = self._upload("site.pem", CERT + KEY)
        self.assertEqual(r.status_code, 400)
        self.assertIn("private key", str(r.json()))
        self.assertEqual(
            self._upload("k.crt", b"-----BEGIN RSA PRIVATE KEY-----\n").status_code, 400
        )

    def test_tenant_extra_extension_accepted(self):
        TenantSettings.objects.create(tenant=self.tenant, document_extra_extensions=["dwg"])
        self.assertEqual(self._upload("floor.dwg").status_code, 201)

    def test_extra_extension_is_per_tenant(self):
        org2 = Organization.objects.create(name="O2", slug="o2")
        t2 = Tenant.objects.create(org=org2, name="T2", slug="t2")
        TenantSettings.objects.create(tenant=t2, document_extra_extensions=["dwg"])
        self.assertNotIn("dwg", allowed_extensions(self.tenant))
        self.assertIn("dwg", allowed_extensions(t2))

    def test_refused_type_stays_refused_when_stored(self):
        # A row written past the validator (an older release, a shell) still
        # never lets a refused type in.
        TenantSettings.objects.create(
            tenant=self.tenant, document_extra_extensions=["exe", "html"]
        )
        self.assertEqual(self._upload("a.exe").status_code, 400)
        self.assertEqual(self._upload("a.html").status_code, 400)

    def test_size_limit_applies(self):
        with patch("api.serializers.DOCUMENT_MAX_BYTES", 4):
            r = self._upload("big.lcf", b"12345")
        self.assertEqual(r.status_code, 400)
        self.assertIn("limit", str(r.json()))


class TenantSettingTests(_Base):
    def _put(self, value):
        return self.client.put(
            "/api/tenant-settings/", {"document_extra_extensions": value},
            content_type="application/json",
        )

    def test_clean_normalises(self):
        self.assertEqual(
            clean_extra_extensions([".DWG", "dwg", " Bin ", ""]), ["bin", "dwg"]
        )

    def test_put_saves_and_reads_back(self):
        r = self._put([".DWG", "bin"])
        self.assertEqual(r.status_code, 200, r.content)
        self.assertEqual(r.json()["document_extra_extensions"], ["bin", "dwg"])
        self.assertIn("lcf", r.json()["document_builtin_extensions"])

    def test_put_refuses_dangerous_and_malformed(self):
        for value in (["exe"], ["dwg", "JS"], ["svg"], ["tar.gz"], ["a/b"], "dwg"):
            with self.subTest(value=value):
                self.assertEqual(self._put(value).status_code, 400)
        self.assertFalse(
            TenantSettings.objects.filter(
                tenant=self.tenant, document_extra_extensions__contains=["exe"]
            ).exists()
        )

    def test_member_cannot_change_setting(self):
        self._login(self._member("m", [(["document"], ["view", "add"])]))
        self.assertEqual(self._put(["dwg"]).status_code, 403)


class DownloadHeaderTests(_Base):
    def _doc(self, name, body):
        r = self.client.post(
            "/api/documents/",
            {"name": name, "object_type": "api.device", "object_id": str(self.device.id),
             "file": SimpleUploadedFile(name, body, content_type="text/html")},
        )
        self.assertEqual(r.status_code, 201, r.content)
        return self.client.get(r.json()["download_url"])

    def test_config_file_is_an_inert_attachment(self):
        d = self._doc("router.lcf", b"<html><script>alert(1)</script>")
        self.assertEqual(d.status_code, 200)
        self.assertTrue(d["Content-Disposition"].startswith("attachment"))
        self.assertEqual(d["Content-Type"], "application/octet-stream")
        self.assertEqual(d["X-Content-Type-Options"], "nosniff")
        self.assertIn("sandbox", d["Content-Security-Policy"])

    def test_pdf_keeps_its_type(self):
        d = self._doc("spec.pdf", b"%PDF-1.4")
        self.assertEqual(d["Content-Type"], "application/pdf")
        self.assertTrue(d["Content-Disposition"].startswith("attachment"))
        self.assertEqual(d["X-Content-Type-Options"], "nosniff")


class MoreObjectsTests(_Base):
    def setUp(self):
        super().setUp()
        self.provider = Provider.objects.create(tenant=self.tenant, name="ISP", slug="isp")
        self.circuit = Circuit.objects.create(
            tenant=self.tenant, provider=self.provider, cid="C-1"
        )
        self.prefix = Prefix.objects.create(
            tenant=self.tenant, cidr="10.9.0.0/24", site=self.site
        )

    def _attach(self, label, oid, name="router.lcf"):
        return self.client.post(
            "/api/documents/",
            {"name": "Contract", "object_type": label, "object_id": str(oid),
             "file": SimpleUploadedFile(name, b"cfg", content_type="text/plain")},
        )

    def test_circuit_end_to_end(self):
        member = self._member(
            "noc", [(["document"], ["view", "add"]), (["circuit"], ["view"])]
        )
        self._login(member)
        r = self._attach("circuit", self.circuit.id, "contract.pdf")
        self.assertEqual(r.status_code, 201, r.content)
        self.assertEqual(r.json()["object_type"], "api.circuit")
        doc = Document.objects.get(pk=r.json()["id"])
        self.assertIsNone(doc.object_site_id)
        listed = self.client.get(
            f"/api/documents/?object_type=api.circuit&object_id={self.circuit.id}"
        )
        self.assertEqual(listed.json()["count"], 1)
        self.assertEqual(self.client.get(r.json()["download_url"]).status_code, 200)
        detail = self.client.get(f"/api/circuits/{self.circuit.id}/")
        self.assertEqual(detail.json()["document_count"], 1)

    def test_prefix_end_to_end(self):
        member = self._member(
            "ipam", [(["document"], ["view", "add"]), (["prefix"], ["view"])]
        )
        self._login(member)
        r = self._attach("api.prefix", self.prefix.id)
        self.assertEqual(r.status_code, 201, r.content)
        doc = Document.objects.get(pk=r.json()["id"])
        self.assertEqual(doc.object_site_id, self.site.id)
        listed = self.client.get(
            f"/api/documents/?object_type=api.prefix&object_id={self.prefix.id}"
        )
        self.assertEqual(listed.json()["count"], 1)
        detail = self.client.get(f"/api/prefixes/{self.prefix.id}/")
        self.assertEqual(detail.json()["document_count"], 1)

    def test_no_view_on_circuits_no_attach(self):
        self._login(self._member("docs", [(["document"], ["view", "add"])]))
        self.assertEqual(self._attach("api.circuit", self.circuit.id).status_code, 403)

    def test_other_tenants_circuit_refused(self):
        org2 = Organization.objects.create(name="O2", slug="o2")
        t2 = Tenant.objects.create(org=org2, name="T2", slug="t2")
        p2 = Provider.objects.create(tenant=t2, name="ISP2", slug="isp2")
        c2 = Circuit.objects.create(tenant=t2, provider=p2, cid="X-1")
        s2 = Site.objects.create(tenant=t2, name="S2")
        x2 = Prefix.objects.create(tenant=t2, cidr="10.8.0.0/24", site=s2)
        member = self._member(
            "noc", [(["document"], ["view", "add"]), (["circuit", "prefix"], ["view"])]
        )
        for user in (member, self.admin):
            self._login(user)
            with self.subTest(user=user.username):
                self.assertEqual(self._attach("api.circuit", c2.id).status_code, 403)
                self.assertEqual(self._attach("api.prefix", x2.id).status_code, 403)
        self.assertFalse(Document.objects.filter(object_id__in=[c2.id, x2.id]).exists())

    def test_tenant_object_takes_documents_in_its_own_tenant_only(self):
        self.assertEqual(self._attach("core.tenant", self.tenant.id).status_code, 201)
        org2 = Organization.objects.create(name="O2", slug="o2")
        t2 = Tenant.objects.create(org=org2, name="T2", slug="t2")
        self.assertEqual(self._attach("core.tenant", t2.id).status_code, 403)
