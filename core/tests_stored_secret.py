"""A stored secret stays with the server it was typed for: every connection
type that keeps one asks for it again when an edit moves the connection or
drops the check on who answers."""
from __future__ import annotations

from django.contrib.auth.models import User
from django.test import SimpleTestCase
from rest_framework.test import APITestCase

from api.models import Device, DeviceRole, DeviceType, Manufacturer, Site
from auth_api.models import IdentityProvider, UserProfile
from backups.models import BackupTarget
from core.models import DeploymentSettings, Organization, SiteSettings, Tenant, TenantSettings
from core.stored_secret import CHECKS_OFF, MOVED, PLAIN, origin
from integrations.models import (
    AutomationTarget,
    IntegrationSettings,
    ServiceNowConnection,
    VirtualizationSource,
    Webhook,
    WindowsServerConnection,
)
from integrations.toggles import KEYS
from monitoring.models import MonitoringEngine, RedfishEndpoint
from oxidized.models import OxidizedConnection
from prtg.models import PrtgConnection
from vulnerabilities.models import VulnerabilitySettings
from zabbix.models import ZabbixConnection

SECRET = "kept-secret"
NEW = "typed-again"


class OriginTests(SimpleTestCase):
    def test_same_place(self):
        for a, b in (
            ("https://a.example", "https://A.example:443/path"),
            ("http://a.example/", "http://a.example:80"),
            ("ldaps://dc1", "ldaps://dc1:636"),
        ):
            with self.subTest(a=a):
                self.assertEqual(origin(a), origin(b))

    def test_elsewhere(self):
        for other in (
            "https://b.example", "http://a.example", "https://a.example:8443", "",
            # Read as a.example here and as evil.example by some clients.
            "https://evil.example\\@a.example", "https://evil.example@a.example",
            "https://a.example@evil.example", "https://a.example:x",
        ):
            with self.subTest(other=other):
                self.assertNotEqual(origin("https://a.example"), origin(other))


class StoredSecretTests(APITestCase):
    def setUp(self):
        org = Organization.objects.create(name="O", slug="o")
        self.tenant = Tenant.objects.create(org=org, name="T", slug="t")
        toggles, _ = IntegrationSettings.objects.get_or_create(tenant=self.tenant)
        for field in KEYS.values():
            setattr(toggles, field, True)
        toggles.save()
        self.site = Site.objects.create(tenant=self.tenant, name="S")
        user = User.objects.create_superuser("root", password="x")
        UserProfile.objects.get_or_create(user=user)[0].tenants.add(self.tenant)
        self.client.force_login(user)
        self.client.post(f"/api/tenants/{self.tenant.id}/switch/")

    def refused(self, url, body, field, message, method="patch"):
        r = getattr(self.client, method)(url, body, format="json")
        self.assertEqual(r.status_code, 400, r.content)
        self.assertIn(message, str(r.json()[field]))

    def accepted(self, url, body, method="patch"):
        r = getattr(self.client, method)(url, body, format="json")
        self.assertEqual(r.status_code, 200, r.content)
        self.assertNotIn(SECRET, r.content.decode())
        self.assertNotIn(NEW, r.content.decode())

    def connection(self, url, field, moves, *, checks=None, plain=None, harmless=None,
                   method="patch", keep=None):
        """``moves`` are refused without ``field`` and accepted with it."""
        keep = keep or {}
        for body in moves:
            with self.subTest(url=url, body=body):
                self.refused(url, {**keep, **body}, field, MOVED, method)
                self.refused(url, {**keep, **body, field: ""}, field, MOVED, method)
        if checks:
            self.refused(url, {**keep, **checks}, field, CHECKS_OFF, method)
        if plain:
            self.refused(url, {**keep, **plain}, field, PLAIN, method)
        if harmless:
            self.accepted(url, {**keep, **harmless}, method)
        self.accepted(url, {**keep, **moves[0], field: NEW}, method)

    def test_windows_server(self):
        c = WindowsServerConnection.objects.create(
            tenant=self.tenant, name="W", host="win1", port=5986, use_tls=True, verify_ssl=True,
            username="svc", credentials={"password": SECRET})
        self.connection(
            f"/api/windows-connections/{c.id}/", "password",
            [{"host": "evil"}, {"port": 5987}],
            checks={"verify_ssl": False}, plain={"use_tls": False},
            harmless={"host": "WIN1", "name": "W2", "poll_interval_minutes": 30})
        c.refresh_from_db()
        self.assertEqual((c.host, c.credentials["password"]), ("evil", NEW))

    def test_virtualization_source(self):
        for kind, cred, field in (
            ("proxmox", {"token_id": "a@pve!t", "secret": SECRET}, "secret"),
            ("vcenter", {"username": "ro", "password": SECRET}, "password"),
            ("vcloud", {"username": "ro@org", "password": SECRET}, "password"),
        ):
            s = VirtualizationSource.objects.create(
                tenant=self.tenant, name=kind, kind=kind, host="hv1", port=443,
                verify_ssl=True, credentials=cred)
            url = f"/api/virtualization-sources/{s.id}/"
            # A changed user name must not carry the old secret along either.
            self.refused(url, {"host": "evil", "username": "x", "token_id": "x"}, field, MOVED)
            self.connection(
                url, field, [{"host": "evil"}, {"port": 8443}], checks={"verify_ssl": False},
                harmless={"name": f"{kind} 2", "host": "hv1", "port": 443, "verify_ssl": True})
        # Another kind of hypervisor is another kind of login.
        self.refused(url, {"kind": "vcenter"}, "password", MOVED)

    def test_servicenow(self):
        c = ServiceNowConnection.objects.create(
            tenant=self.tenant, name="SN", instance="dev1.service-now.com", auth_kind="oauth",
            credentials={"client_id": "id", "client_secret": SECRET})
        self.connection(
            f"/api/servicenow-connections/{c.id}/", "client_secret",
            [{"instance": "dev2.service-now.com"}], checks={"verify_ssl": False},
            harmless={"instance": "dev1", "client_id": "other"})

    def test_webhook_headers(self):
        w = Webhook.objects.create(
            tenant=self.tenant, name="H", object_types=["device"],
            payload_url="https://hooks.example/a", secret=SECRET,
            additional_headers=f"Authorization: Bearer {SECRET}")
        url = f"/api/webhooks/{w.id}/"
        self.connection(
            url, "additional_headers",
            [{"payload_url": "https://evil.example/a"}, {"payload_url": "http://hooks.example/a"}],
            checks={"ssl_verification": False},
            harmless={"payload_url": "https://hooks.example/b"})
        # Clearing them is an answer too.
        self.accepted(url, {"payload_url": "https://third.example/", "additional_headers": None})
        w.refresh_from_db()
        self.assertEqual(w.additional_headers, "")
        # The signing secret alone never travels.
        self.accepted(url, {"payload_url": "https://fourth.example/"})

    def test_automation_target(self):
        t = AutomationTarget.objects.create(
            tenant=self.tenant, name="A", kind="awx", base_url="https://awx.example",
            token=SECRET, object_types=["device"])
        url = f"/api/automation-targets/{t.id}/"
        self.connection(url, "token", [{"base_url": "https://evil.example"}],
                        checks={"ssl_verify": False},
                        harmless={"base_url": "https://awx.example/sub"})
        # A webhook only signs, but turning it back into AWX would send it.
        self.accepted(url, {"kind": "webhook", "base_url": "https://evil.example"})
        self.refused(url, {"kind": "awx"}, "token", MOVED)

    def test_monitoring_connections(self):
        z = ZabbixConnection.objects.create(
            tenant=self.tenant, name="Z", url="https://zbx.example", credentials={"token": SECRET})
        self.connection(
            f"/api/zabbix/connections/{z.id}/", "token",
            [{"url": "https://evil.example"}, {"url": "https://zbx.example:8443"},
             {"url": "http://zbx.example"}],
            checks={"verify_tls": False}, harmless={"url": "https://zbx.example/zabbix"})
        # PRTG and Oxidized drop the secret when the address moves; weaker
        # checks and a second address on the same host ask for it.
        p = PrtgConnection.objects.create(
            tenant=self.tenant, name="P", url="https://prtg.example",
            credentials={"api_key": SECRET})
        url = f"/api/prtg/connections/{p.id}/"
        self.refused(url, {"api_v2_url": "https://prtg.example:9999"}, "api_key", MOVED)
        self.refused(url, {"verify_tls": False}, "api_key", CHECKS_OFF)
        self.accepted(url, {"api_v2_url": "https://prtg.example:1616/api/v2"})
        self.accepted(url, {"url": "https://evil.example", "api_v2_url": ""})
        p.refresh_from_db()
        self.assertFalse(p.api_key_set)
        o = OxidizedConnection.objects.create(
            tenant=self.tenant, name="O", url="https://ox.example", username="u",
            credentials={"password": SECRET})
        url = f"/api/oxidized/connections/{o.id}/"
        self.refused(url, {"verify_tls": False}, "password", CHECKS_OFF)
        self.accepted(url, {"url": "https://evil.example"})
        o.refresh_from_db()
        self.assertFalse(o.password_set)

    def test_ssh_outpost(self):
        e = MonitoringEngine.objects.create(
            tenant=self.tenant, name="E", slug="e", transport="ssh", ssh_host="10.0.0.5",
            ssh_user="d", ssh_host_key="ssh-ed25519 AAAA", ssh_credential={"password": SECRET})
        url = f"/api/monitoring/engines/{e.id}/"
        for body in ({"ssh_host": "10.6.6.6"}, {"ssh_port": 2222}):
            self.refused(url, body, "ssh_credential", MOVED)
        self.refused(url, {"ssh_host_key": ""}, "ssh_credential", "the host key changed")
        self.accepted(url, {"ssh_host": "10.0.0.5", "poll_interval_seconds": 30})
        self.accepted(url, {"ssh_host": "10.6.6.6", "ssh_credential": {"password": NEW}})
        # A key only signs: the server never sees it.
        MonitoringEngine.objects.filter(pk=e.pk).update(ssh_credential={"private_key": SECRET})
        self.accepted(url, {"ssh_host": "10.7.7.7"})

    def test_bmc(self):
        mf = Manufacturer.objects.create(tenant=self.tenant, name="M", slug="m")
        d = Device.objects.create(
            tenant=self.tenant, site=self.site, name="srv1",
            device_type=DeviceType.objects.create(
                tenant=self.tenant, manufacturer=mf, model="X"),
            role=DeviceRole.objects.create(tenant=self.tenant, name="R", slug="r"))
        RedfishEndpoint.objects.create(
            tenant=self.tenant, device=d, host="10.0.0.9", verify_tls=True,
            secret_params={"username": "root", "password": SECRET})
        self.connection(
            f"/api/monitoring/devices/{d.id}/redfish/", "password",
            [{"host": "10.6.6.6"}, {"port": 8443}], checks={"verify_tls": False},
            harmless={"username": "admin"}, method="put", keep={"host": "10.0.0.9"})

    def _mail(self, url, row, method="put"):
        row.smtp_host, row.smtp_username = "mail.example", "bot"
        row.secrets = {"password": SECRET}
        row.save()
        self.connection(url, "smtp_password", [{"smtp_host": "evil.example"}, {"smtp_port": 25}],
                        plain={"smtp_security": "none"},
                        harmless={"smtp_host": "mail.example", "email_from": "a@b.example"},
                        method=method)
        # A relay without a login: the password is forgotten, not carried.
        self.accepted(url, {"smtp_host": "relay.example", "smtp_username": ""}, method)
        row.refresh_from_db()
        self.assertNotIn("password", row.secrets)

    def test_mail_servers(self):
        self._mail("/api/deployment/email/", DeploymentSettings.load())
        self._mail("/api/tenant-settings/", TenantSettings.for_tenant(self.tenant))
        self._mail(f"/api/sites/{self.site.id}/settings/", SiteSettings.for_site(self.site))

    def test_directories(self):
        for url, row in (
            ("/api/deployment/ldap/", DeploymentSettings.load()),
            ("/api/tenant-settings/ldap/", TenantSettings.for_tenant(self.tenant)),
        ):
            row.ldap_server_uri, row.ldap_bind_dn = "ldap://dc1 ldap://dc2", "cn=bot"
            row.ldap_start_tls = True
            row.secrets = {"ldap_bind_password": SECRET}
            row.save()
            self.connection(
                url, "ldap_bind_password",
                [{"ldap_server_uri": "ldap://dc1 ldap://evil"}, {"ldap_server_uri": "ldap://dc1:3"}],
                checks={"ldap_ignore_cert": True}, plain={"ldap_start_tls": False},
                harmless={"ldap_server_uri": "ldap://dc2"}, method="put")

    def test_deployment_services(self):
        dep = DeploymentSettings.load()
        dep.vault_addr, dep.azure_vault_url = "https://vault.example", "https://kv.example"
        dep.ai_provider = "openai"
        dep.secrets = {"vault_token": SECRET, "azure_client_secret": SECRET, "ai_api_key": SECRET}
        dep.save()
        url = "/api/deployment/email/"
        self.connection(url, "vault_token", [{"vault_addr": "https://evil.example"}], method="put")
        self.connection(url, "azure_client_secret",
                        [{"azure_authority": "https://evil.example"},
                         {"azure_vault_url": "https://evil.example"}], method="put")
        url = "/api/assistant/connection/"
        self.connection(url, "ai_api_key",
                        [{"ai_base_url": "https://evil.example"}, {"ai_provider": "anthropic"}],
                        checks={"ai_verify_tls": False}, harmless={"ai_model": "m"}, method="put")
        self.accepted(url, {"ai_provider": "local", "ai_base_url": "http://127.0.0.1:1"}, "put")
        self.assertNotIn("ai_api_key", DeploymentSettings.load().secrets)

        vs = VulnerabilitySettings.load()
        vs.nvd_url, vs.secrets = "https://mirror.example", {"nvd_api_key": SECRET}
        vs.save()
        self.connection("/api/vulnerabilities/settings/", "nvd_api_key",
                        [{"nvd_url": "https://evil.example"}],
                        harmless={"nvd_url": "https://mirror.example/nvd"})

        idp = IdentityProvider.objects.create(
            name="I", slug="i", protocol="oidc", oidc_issuer="https://idp.example",
            secrets={"client_secret": SECRET})
        self.connection(f"/api/identity-providers/{idp.id}/", "client_secret",
                        [{"oidc_issuer": "https://evil.example"}], harmless={"name": "I2"})

    def test_backup_over_sftp(self):
        config = {"host": "nas", "port": 22, "username": "b", "path": "/b"}
        t = BackupTarget.objects.create(
            name="B", kind="sftp", config=config, credentials={"password": SECRET})
        url = f"/api/backups/targets/{t.id}/"
        self.refused(url, {"config": {**config, "host": "evil"}}, "credentials", MOVED)
        self.accepted(url, {"config": {**config, "path": "/c"}})
        # Not by way of another kind either.
        self.accepted(url, {"kind": "s3", "config": {"bucket": "x", "host": "evil"}})
        self.refused(url, {"kind": "sftp", "config": {**config, "host": "evil"}},
                     "credentials", MOVED)
        self.accepted(url, {"kind": "sftp", "config": {**config, "host": "evil"},
                            "credentials": {"password": NEW}})
