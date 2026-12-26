"""Every connection that keeps a secret asks for it again when an edit sends it
elsewhere or drops the check on who answers (#604). The fields are read from the
models: a new connection, or a new field that says where one goes, fails here
until it is in the table."""
from __future__ import annotations

import re

from django.apps import apps

from api.models import Device
from auth_api.models import IdentityProvider
from backups.models import BackupTarget
from backups.sftp import normalize_fingerprint
from core.models import DeploymentSettings, SiteSettings, TenantSettings
from integrations.models import (
    AutomationTarget,
    CatalystConnection,
    ServiceNowConnection,
    VirtualizationSource,
    Webhook,
    WindowsServerConnection,
)
from monitoring.models import MonitoringEngine, RedfishEndpoint
from oxidized.models import OxidizedConnection
from prtg.models import PrtgConnection
from vulnerabilities.models import VulnerabilitySettings
from zabbix.models import ZabbixConnection

from .secret_routes import FIELDS
from .tests_stored_secret import SECRET
from .tests_stored_secret import StoredSecretTests as _Shared

#: Parts of a field's name that say where a connection goes or who answers.
WHERE = {"url", "uri", "host", "address", "addr", "server", "instance", "port", "verify", "tls",
         "ssl", "ca", "cert", "certificate", "proxy", "insecure", "ignore", "authority", "issuer",
         "endpoint", "security", "verification", "repo", "key"}

_PLACE = "https://evil.example"

#: ``model: (secret in the form, {field: what an edit sets it to})``, one entry
#: per secret.
ASKS = {
    "integrations.catalystconnection": [
        ("password", {"address": "evil.example", "verify_ssl": False})],
    "integrations.servicenowconnection": [
        ("client_secret", {"instance": "evil.service-now.com", "verify_ssl": False})],
    "integrations.windowsserverconnection": [
        ("password", {"host": "evil", "port": 1, "use_tls": False, "verify_ssl": False})],
    "integrations.virtualizationsource": [
        ("secret", {"host": "evil", "port": 1, "verify_ssl": False})],
    "integrations.webhook": [
        ("additional_headers", {"payload_url": _PLACE, "ssl_verification": False})],
    "integrations.automationtarget": [
        ("token", {"base_url": _PLACE, "ssl_verify": False})],
    "zabbix.zabbixconnection": [("token", {"url": _PLACE, "verify_tls": False})],
    "prtg.prtgconnection": [
        ("api_key", {"url": _PLACE, "api_v2_url": "https://a.example:9", "verify_tls": False})],
    "oxidized.oxidizedconnection": [("password", {"url": _PLACE, "verify_tls": False})],
    "monitoring.monitoringengine": [
        ("ssh_credential", {"ssh_host": "10.6.6.6", "ssh_port": 1, "ssh_host_key": ""})],
    "monitoring.redfishendpoint": [
        ("password", {"host": "10.6.6.6", "port": 1, "verify_tls": False})],
    "vulnerabilities.vulnerabilitysettings": [("nvd_api_key", {"nvd_url": _PLACE})],
    "auth_api.identityprovider": [("client_secret", {"oidc_issuer": _PLACE})],
    "core.deploymentsettings": [
        ("smtp_password", {"smtp_host": "evil", "smtp_port": 1, "smtp_security": "none"}),
        ("ldap_bind_password", {"ldap_server_uri": "ldap://evil", "ldap_start_tls": False,
                                "ldap_ignore_cert": True}),
        ("vault_token", {"vault_addr": _PLACE, "vault_verify_tls": False}),
        ("azure_client_secret", {"azure_vault_url": _PLACE, "azure_authority": _PLACE}),
        ("ai_api_key", {"ai_base_url": _PLACE, "ai_verify_tls": False}),
        ("ai_client_secret", {"ai_base_url": _PLACE, "ai_authority": _PLACE})],
    "core.tenantsettings": [
        ("smtp_password", {"smtp_host": "evil", "smtp_port": 1, "smtp_security": "none"}),
        ("ldap_bind_password", {"ldap_server_uri": "ldap://evil", "ldap_start_tls": False,
                                "ldap_ignore_cert": True})],
    "core.sitesettings": [
        ("smtp_password", {"smtp_host": "evil", "smtp_port": 1, "smtp_security": "none"})],
    "backups.backuptarget": [
        ("credentials", {"config.host": "evil", "config.port": 1,
                         "config.host_key_fingerprint": "SHA256:" + "B" * 43})],
}
#: Models that keep a secret of their own which no edit can send elsewhere.
STAYS = {
    "integrations.netboximportrun": "one run; its address can't be edited",
    "monitoring.monitoringsettings": "the token only goes to api.github.com",
    "monitoring.notificationchannel": "the address is the secret, or is fixed",
    "monitoring.issuer": "its secrets only sign",
}
#: Fields that look like a place and are none, for the secret beside them.
OTHER = {
    "core.deploymentsettings": {
        "public_base_url": "Danbyte's own", "vault_allow_http": "allows an address; no address",
        "map_tile_url": "no secret goes there", "map_satellite_url": "no secret goes there",
        "map_vector_url": "no secret goes there", "release_repo_url": "only api.github.com",
        "outbound_proxy": "the way out for all of them; each still checks who answers",
    },
    "auth_api.identityprovider": {
        "saml_idp_sso_url": "SAML has no secret to send",
        "saml_idp_metadata_url": "SAML has no secret to send"},
    "vulnerabilities.vulnerabilitysettings": {
        f"{n}_url": "the key goes to NVD only" for n in ("epss", "kev", "osv", "msrc")},
    "prtg.prtgconnection": {"server_utc_offset_minutes": "a time"},
    "zabbix.zabbixconnection": {"server_timezone": "a time zone"},
}
#: Fields a form is not asked to show in ``ASKS`` for their own reason.
_NOT_A_PLACE = re.compile(r"^(cert_|report_|port_|faceplate_|topology_|import_|sync_host|"
                          r"prune_|adopt_|read_)|_port_|_ports$")


class ConnectionMoveTests(_Shared):
    def places(self, label):
        for f in apps.get_model(label)._meta.concrete_fields:
            if WHERE & set(f.name.split("_")) and not _NOT_A_PLACE.search(f.name) \
                    and not f.is_relation and "secret" not in f.name:
                yield f.name

    def test_every_connection_is_in_the_table(self):
        own = {name.rpartition(".")[0] for name, kind in FIELDS.items() if kind == "own"}
        self.assertEqual(own, set(ASKS) | set(STAYS))
        missing = []
        for label, secrets in ASKS.items():
            known = {f for _s, fields in secrets for f in fields} | set(OTHER.get(label, ()))
            missing += [f"{label}.{f}" for f in self.places(label) if f not in known]
        self.assertEqual(missing, [], "Does the stored secret go there? Then require_again, "
                                      "and a line in ASKS.")

    def rows(self):
        """``label: (url, method, what the form always sends)``."""
        t = self.tenant

        def make(model, creds, **kw):
            return model.objects.create(tenant=t, name=model.__name__, credentials=creds, **kw)

        catalyst = make(CatalystConnection, {"username": "u", "password": SECRET},
                        address="dnac.example", verify_ssl=True)
        snow = make(ServiceNowConnection, {"client_id": "i", "client_secret": SECRET},
                    instance="dev1.service-now.com", auth_kind="oauth")
        windows = make(WindowsServerConnection, {"password": SECRET}, host="win1", port=5986,
                       use_tls=True, verify_ssl=True, username="svc")
        virt = make(VirtualizationSource, {"token_id": "a", "secret": SECRET}, kind="proxmox",
                    host="hv1", port=443, verify_ssl=True)
        zabbix = make(ZabbixConnection, {"token": SECRET}, url="https://a.example")
        prtg = make(PrtgConnection, {"api_key": SECRET}, url="https://a.example")
        oxidized = make(OxidizedConnection, {"password": SECRET}, url="https://a.example",
                        username="u")
        hook = Webhook.objects.create(tenant=t, name="H", object_types=["device"],
                                      payload_url="https://a.example",
                                      additional_headers=f"A: {SECRET}")
        target = AutomationTarget.objects.create(
            tenant=t, name="A", kind="awx", base_url="https://a.example", token=SECRET,
            object_types=["device"])
        engine = MonitoringEngine.objects.create(
            tenant=t, name="E", slug="e", transport="ssh", ssh_host="10.0.0.5", ssh_user="d",
            ssh_host_key="ssh-ed25519 AAAA", ssh_credential={"password": SECRET})
        device = Device.objects.create(tenant=t, site=self.site, name="srv")
        RedfishEndpoint.objects.create(tenant=t, device=device, host="10.0.0.9", verify_tls=True,
                                       secret_params={"username": "r", "password": SECRET})
        nvd = VulnerabilitySettings.load()
        nvd.nvd_url, nvd.secrets = "https://a.example", {"nvd_api_key": SECRET}
        nvd.save()
        idp = IdentityProvider.objects.create(
            name="I", slug="i", protocol="oidc", oidc_issuer="https://a.example",
            secrets={"client_secret": SECRET})
        for row in (DeploymentSettings.load(), TenantSettings.for_tenant(t),
                    SiteSettings.for_site(self.site)):
            row.smtp_host, row.smtp_username, row.smtp_security = "mail", "bot", "starttls"
            row.secrets = {k: SECRET for k in ("password", "ldap_bind_password", "vault_token",
                                               "azure_client_secret", "ai_api_key",
                                               "ai_client_secret")}
            if hasattr(row, "ldap_server_uri"):
                row.ldap_server_uri, row.ldap_bind_dn = "ldap://dc1", "cn=bot"
                row.ldap_start_tls = True
            if hasattr(row, "vault_addr"):
                row.vault_addr = row.azure_vault_url = "https://a.example"
                row.ai_provider = "openai"
            row.save()
        self.config = {"host": "nas", "port": 22, "username": "b", "path": "/b",
                       "host_key_fingerprint": normalize_fingerprint("A" * 43)}
        backup = BackupTarget.objects.create(name="B", kind="sftp", config=self.config,
                                             credentials={"password": SECRET})
        return {
            "integrations.catalystconnection": f"/api/catalyst-connections/{catalyst.pk}/",
            "integrations.servicenowconnection": f"/api/servicenow-connections/{snow.pk}/",
            "integrations.windowsserverconnection": f"/api/windows-connections/{windows.pk}/",
            "integrations.virtualizationsource": f"/api/virtualization-sources/{virt.pk}/",
            "integrations.webhook": f"/api/webhooks/{hook.pk}/",
            "integrations.automationtarget": f"/api/automation-targets/{target.pk}/",
            "zabbix.zabbixconnection": f"/api/zabbix/connections/{zabbix.pk}/",
            "prtg.prtgconnection": f"/api/prtg/connections/{prtg.pk}/",
            "oxidized.oxidizedconnection": f"/api/oxidized/connections/{oxidized.pk}/",
            "monitoring.monitoringengine": f"/api/monitoring/engines/{engine.pk}/",
            "monitoring.redfishendpoint": f"/api/monitoring/devices/{device.pk}/redfish/",
            "vulnerabilities.vulnerabilitysettings": "/api/vulnerabilities/settings/",
            "auth_api.identityprovider": f"/api/identity-providers/{idp.pk}/",
            "core.deploymentsettings": "/api/deployment/email/",
            "core.tenantsettings": "/api/tenant-settings/",
            "core.sitesettings": f"/api/sites/{self.site.pk}/settings/",
            "backups.backuptarget": f"/api/backups/targets/{backup.pk}/",
        }

    def test_each_asks_for_its_secret_again(self):
        urls = self.rows()
        # These drop the secret when the address is another one.
        drops = {("prtg.prtgconnection", "url"), ("oxidized.oxidizedconnection", "url")}
        put = {"monitoring.redfishendpoint", "core.deploymentsettings", "core.tenantsettings",
               "core.sitesettings"}
        for label, secrets in ASKS.items():
            for secret, fields in secrets:
                url = urls[label]
                if secret == "ldap_bind_password":
                    url = "/api/deployment/ldap/" if label == "core.deploymentsettings" \
                        else "/api/tenant-settings/ldap/"
                elif secret in ("ai_api_key", "ai_client_secret"):
                    url = "/api/assistant/connection/"
                    if secret == "ai_client_secret":
                        DeploymentSettings.objects.update(
                            ai_provider="azure", ai_base_url="https://a.openai.azure.com",
                            ai_model="m", ai_directory_id="d", ai_client_id="c")
                for field, value in fields.items():
                    if (label, field) in drops:
                        continue  # core.tests_stored_secret
                    body = {field: value}
                    if label == "monitoring.redfishendpoint":
                        body = {"host": "10.0.0.9", **body}
                    if field.startswith("config."):
                        body = {"config": {**self.config, field.partition(".")[2]: value}}
                    with self.subTest(f"{label}.{field}"):
                        r = getattr(self.client, "put" if label in put else "patch")(
                            url, body, format="json")
                        self.assertEqual(r.status_code, 400, r.content)
                        self.assertIn("Enter it again", str(r.json().get(secret)))


# The shared cases run in their own file.
for _name in [n for n in dir(_Shared) if n.startswith("test_")]:
    setattr(ConnectionMoveTests, _name, None)
del _Shared
