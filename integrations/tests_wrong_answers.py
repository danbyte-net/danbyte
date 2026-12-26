"""Every connection pointed at a server that is something else (#584).

It answers 200 with JSON of the wrong shape - a wrong address, or a proxy or
gateway in between. Test must say so, never fail with a server error, and a
sync must not take the answer for an empty estate.
"""
from __future__ import annotations

import io
import json
import socket
from unittest import mock

import requests
from django.contrib.auth import get_user_model
from django.test import SimpleTestCase, TestCase
from requests.adapters import HTTPAdapter
from rest_framework.test import APITestCase

from core.models import Organization, Tenant

from . import dhcp_sync, dns_sync, virt_client, virt_sync
from .models import (
    CatalystConnection,
    DhcpScope,
    DnsZone,
    IntegrationSettings,
    ServiceNowConnection,
    VirtGuest,
    VirtualizationSource,
    WindowsServerConnection,
)
from .toggles import KEYS
from .winrm_client import WinRMError

#: JSON no product here answers with.
WRONG = (
    [], [1], ["x"], [{"foo": 1}], "text", "", 5, 0, 1.5, None, True, {}, {"foo": 1},
    {"data": None}, {"data": "x"}, {"data": [1]}, {"response": "x"}, {"result": "x"},
    {"record": "x"}, {"record": [1]}, {"total": "x"}, {"results": 5}, {"error": "x"},
    {"versionInfo": 5}, {"versionInfo": ["x"]}, {"Version": 5}, {"Version": {}},
    {"access_token": 5}, {"Token": ["x"]}, {"scopes": "x"},
)


class _Server:
    """Answers every request on the wire with ``body``, or what ``routes``
    (path part → body) says first."""

    def __init__(self, body, routes=None, headers=None):
        self.body, self.routes, self.headers = body, routes or {}, headers or {}

    def send(self, request) -> requests.Response:
        body = next((b for part, b in self.routes.items() if part in request.url), self.body)
        r = requests.Response()
        r.status_code = 200
        r.headers.update({"Content-Type": "application/json", **self.headers})
        r.raw = io.BytesIO(json.dumps(body).encode())
        r.request, r.url = request, request.url
        return r

    def __enter__(self):
        self._patches = [
            mock.patch.object(HTTPAdapter, "send", lambda _a, request, **kw: self.send(request)),
            mock.patch("core.ssrf.socket.getaddrinfo", return_value=[
                (socket.AF_INET, socket.SOCK_STREAM, 6, "", ("93.184.216.34", 443))]),
        ]
        for p in self._patches:
            p.start()
        return self

    def __exit__(self, *exc):
        for p in self._patches:
            p.stop()


class TestButtonTests(APITestCase):
    def setUp(self):
        org = Organization.objects.create(name="O", slug="o")
        self.tenant = Tenant.objects.create(org=org, name="T", slug="t")
        IntegrationSettings.objects.update_or_create(
            tenant=self.tenant, defaults={f: True for f in KEYS.values()}
        )
        self.client.force_login(
            get_user_model().objects.create_superuser("root", "r@x.io", "pw")
        )
        self.client.post(f"/api/tenants/{self.tenant.id}/switch/")

    def source(self, kind):
        return VirtualizationSource.objects.create(
            tenant=self.tenant, kind=kind, name=kind, host="hv.example.com", port=443,
            credentials={"token_id": "a@pam!t", "secret": "s", "username": "u", "password": "p"},
        )

    def windows(self):
        return WindowsServerConnection.objects.create(
            tenant=self.tenant, name="dc", host="dc.example.com", username="u",
            credentials={"password": "p"}, dhcp_enabled=True, dns_enabled=True,
        )

    def refused(self, url, body, *, product, key="error", routes=None, method="post", **server):
        with self.subTest(url=url, body=body, routes=routes), _Server(body, routes, **server):
            res = getattr(self.client, method)(url)
            self.assertEqual(res.status_code, 502, res.content)
            self.assertIn(f"The server's answer isn't from {product}", res.json()[key])

    def test_proxmox(self):
        url = f"/api/virtualization-sources/{self.source('proxmox').pk}/"
        for body in WRONG:
            self.refused(f"{url}test/", body, product="a Proxmox API")
            self.refused(f"{url}discovered/", body, product="a Proxmox API", method="get")
        for nodes in (None, "x", 5, {}, [1]):
            self.refused(f"{url}test/", {"data": nodes}, product="a Proxmox API",
                         routes={"/version": {"data": {"version": "8.2"}}})

    def test_vcenter(self):
        url = f"/api/virtualization-sources/{self.source('vcenter').pk}/"
        for body in WRONG:
            if body in ("text",):
                continue  # a session id, as far as anyone can tell
            self.refused(f"{url}test/", body, product="a vCenter API")
        for rows in (None, "x", 5, {}, {"value": []}, [1]):
            for path in ("test/", "discovered/"):
                self.refused(f"{url}{path}", rows, product="a vCenter API",
                             routes={"/api/session": "session-id"},
                             method="post" if path == "test/" else "get")

    def test_cloud_director(self):
        url = f"/api/virtualization-sources/{self.source('vcloud').pk}/"
        for body in WRONG:
            if body == [1]:
                continue  # reads as API 1.0, and is refused as too old
            self.refused(f"{url}test/", body, product="a Cloud Director API")
        token = {"X-VMWARE-VCLOUD-ACCESS-TOKEN": "t"}
        for body in (None, [], "x", 5, {}, {"foo": 1}, {"total": "x"}, {"total": None}):
            self.refused(f"{url}test/", body, product="a Cloud Director API", headers=token)
        for body in (None, [], "x", 5, {}, {"record": "x"}, {"record": 5}, {"record": [1]}):
            self.refused(f"{url}discovered/", body, product="a Cloud Director API",
                         headers=token, method="get")

    def test_a_hypervisor_with_names_that_are_no_text(self):
        """A name of digits can arrive as a number; the lists still sort."""
        rows = [{"name": 5, "type": "node"}, {"name": "b", "type": "node"},
                {"name": {"x": 1}, "type": "node"}]
        url = f"/api/virtualization-sources/{self.source('proxmox').pk}/discovered/"
        with _Server({"data": rows}):
            res = self.client.get(url)
        self.assertEqual(res.json()["host"], ["5", "b"])

    def test_windows(self):
        url = f"/api/windows-connections/{self.windows().pk}/test/"
        for body in (*WRONG, {"ps_version": 5}):
            with self.subTest(body=body), mock.patch(
                "integrations.winrm_client.run_ps", return_value=json.dumps(body)
            ):
                res = self.client.post(url)
                self.assertEqual(res.status_code, 502, res.content)
                self.assertIn("isn't from Windows PowerShell", res.json()["error"])

    def test_netbox(self):
        for body in WRONG:
            with self.subTest(body=body), _Server(body):
                res = self.client.post("/api/netbox-import/test/", {
                    "url": "https://netbox.example.com", "token": "t"}, format="json")
                self.assertEqual(res.status_code, 502, res.content)
                self.assertIn("isn't from a NetBox API", res.json()["error"])

    def test_servicenow_and_catalyst_say_what_is_wrong(self):
        now = {
            kind: ServiceNowConnection.objects.create(
                tenant=self.tenant, name=kind, instance="dev1.service-now.com", auth_kind=kind,
                credentials={"username": "u", "password": "p", "client_id": "i",
                             "client_secret": "s"},
            ) for kind in ("basic", "oauth")
        }
        cat = CatalystConnection.objects.create(
            tenant=self.tenant, name="c", address="catalyst.example.com",
            credentials={"username": "u", "password": "p"},
        )
        for body in WRONG:
            for url, routes in (
                (f"/api/servicenow-connections/{now['basic'].pk}/test/", {}),
                (f"/api/servicenow-connections/{now['oauth'].pk}/test/", {}),
                (f"/api/servicenow-connections/{now['oauth'].pk}/test/",
                 {"/oauth_token.do": {"access_token": "t", "expires_in": "x"}}),
                (f"/api/catalyst-connections/{cat.pk}/test/", {}),
                (f"/api/catalyst-connections/{cat.pk}/test/", {"/auth/token": {"Token": "t"}}),
            ):
                with self.subTest(url=url, body=body, routes=routes), _Server(body, routes):
                    res = self.client.post(url)
                    self.assertIn(res.status_code, (200, 502), res.content)
                    if "Token" not in str(routes):  # with one it is a controller
                        self.assertEqual(res.json()["status"], "failed", res.content)


    def test_prtg_and_oxidized(self):
        from oxidized.models import OxidizedConnection
        from prtg.models import PrtgConnection

        prtg = PrtgConnection.objects.create(
            tenant=self.tenant, name="p", url="https://prtg.example.com",
            credentials={"api_key": "k"},
        )
        oxi = OxidizedConnection.objects.create(
            tenant=self.tenant, name="o", url="https://oxidized.example.com",
        )
        for body in WRONG:
            self.refused(f"/api/prtg/connections/{prtg.pk}/test/", body,
                         product="PRTG", key="detail")
            if body != []:  # an Oxidized without nodes answers just that
                self.refused(f"/api/oxidized/connections/{oxi.pk}/test/", body,
                             product="oxidized-web", key="detail")
        for body in (None, "x", {}, {"sensors": 5}, {"probenode": "x"}):
            self.refused(f"/api/prtg/connections/{prtg.pk}/test/", body, product="PRTG",
                         key="detail", routes={"getstatus": {"Version": "26.3.124.1727"}})
        for conn in (prtg, oxi):
            conn.refresh_from_db()
            self.assertIn("The server's answer isn't from", conn.last_error)
            self.assertIsNotNone(conn.last_checked_at)


class PrtgV2Tests(SimpleTestCase):
    def test_reads_refuse_or_skip_what_is_no_object(self):
        from prtg.client import PrtgError
        from prtg.client_v2 import PrtgV2Client, _table

        client = PrtgV2Client("https://prtg.example.com/api/v2")
        for body in (None, [1], "x", 5, {}, {"prtg_version": 5}):
            with self.subTest(body=body), mock.patch.object(client, "get", return_value=body):
                with self.assertRaises(PrtgError):
                    client.version()
                self.assertEqual(client.kinds("1"), [])
                self.assertEqual(client.device_templates(), [])
                self.assertIsInstance(client.post_schema("1", "ping"), dict)
        for body in (None, "x", 5, {}):
            with mock.patch.object(client, "get", return_value=body), self.assertRaises(PrtgError):
                client.probes()
        for body in ({"headers": 5, "rows": 5}, {"headers": {"values": 5}, "rows": [1, "x"]},
                     {"headers": ["a"], "rows": {"a": 1}}, [1], "x"):
            self.assertEqual(_table(body), [])


class OtherServersTests(SimpleTestCase):
    """The servers a deployment admin configures."""

    def test_vault(self):
        from monitoring.secret_store import SecretStoreError
        from monitoring.secret_store_vault import VaultSecretStore

        store = VaultSecretStore("https://vault.example.com", "t")
        for body in ([], [1], "x", 5, None, {"data": "x"}, {"data": {"data": "x"}},
                     {"data": {"keys": 5}}):
            with self.subTest(body=body), mock.patch(
                "monitoring.secret_store_vault.requests.request", return_value=_reply(body)
            ):
                for read in (lambda: store.get("t", "ssh/1"), lambda: store._list("")):
                    try:
                        self.assertIsInstance(read(), dict | list | None)
                    except SecretStoreError as exc:
                        self.assertIn("isn't from Vault", str(exc))

    def test_key_vault(self):
        from monitoring.secret_store import SecretStoreError
        from monitoring.secret_store_azure import AzureKeyVaultSecretStore, _object

        for body in ([], [1], "x", 5, None):
            with self.subTest(body=body), self.assertRaisesMessage(
                SecretStoreError, "isn't from Key Vault"
            ):
                _object(_reply(body))
        store = AzureKeyVaultSecretStore.__new__(AzureKeyVaultSecretStore)
        store.vault_url = "https://kv.example.com"
        for body in ({"value": 5}, {"value": [1]}):
            with mock.patch.object(store, "_req", return_value=_reply(body)):
                with self.assertRaises(SecretStoreError):
                    store._read("secrets/x")
                with self.assertRaises(SecretStoreError):
                    store._secret_names()

    def test_redfish(self):
        from types import SimpleNamespace

        from monitoring import redfish

        endpoint = SimpleNamespace(host="192.0.2.9", port=443, secret_params={},
                                   verify_tls=False, timeout_ms=1000)

        def collect(answer):
            http = mock.Mock()
            http.get.side_effect = lambda url, **kw: _reply(answer(url.path))
            with mock.patch.object(redfish, "_resolve_bmc", return_value=("192.0.2.9", "")), \
                    mock.patch.object(redfish.httpx, "Client", return_value=http):
                return redfish.collect(endpoint)

        for body in WRONG:
            with self.subTest(body=body), self.assertRaisesMessage(
                ValueError, redfish.NOT_REDFISH
            ):
                collect(lambda _path, body=body: body)
        odd = {
            "/redfish/v1/": {"Systems": {"@odata.id": "/redfish/v1/Systems"}, "Chassis": "x"},
            "/redfish/v1/Systems": {"Members": [1, {"@odata.id": "/redfish/v1/Systems/1"}]},
            "/redfish/v1/Systems/1": {"Model": 5, "Status": "OK", "Storage": [], "Memory": "x"},
        }
        self.assertEqual(collect(odd.get)["system"]["model"], "5")

    def test_model_provider(self):
        from assistant import providers

        def lines(*events):
            r = mock.MagicMock(status_code=200)
            r.iter_lines.return_value = [f"data: {json.dumps(e)}" for e in events]
            return r

        for kind in ("openai", "anthropic"):
            conn = providers.Connection(kind, "m", "https://llm.example.com", "k")
            for events in ([], [1], ["x"], [None], [[]], [{}], [{"foo": 1}], [{"choices": 5}],
                           [{"choices": ["x"]}], [{"choices": [{"delta": "x"}]}],
                           [{"type": "message_start", "message": "x"}],
                           [{"type": "message_delta", "usage": "x"}],
                           [{"choices": [{"delta": {"content": 5}}]}]):
                with self.subTest(kind=kind, events=events), mock.patch.object(
                    providers, "_post", return_value=lines(*events)
                ), self.assertRaisesMessage(providers.ProviderError, "isn't from a model provider"):
                    providers.probe(conn)


def _reply(body):
    r = mock.Mock(status_code=200, text="")
    r.json.return_value = body
    return r


class ClientShapeTests(SimpleTestCase):
    def test_vcenter_detail_parts_have_their_documented_types(self):
        read = virt_client._vcenter_data
        self.assertEqual(
            read("vcenter/vm/vm-1", {
                "name": "a", "cpu": 4, "memory": "x", "nics": [1],
                "disks": {"2000": 5, "2001": {"label": 7, "capacity": "x", "backing": "y"}},
            }),
            {"name": "a", "cpu": {"count": 0}, "memory": {"size_MiB": 0}, "nics": {},
             "disks": {"2001": {"label": "7", "capacity": 0, "backing": {}}}},
        )
        self.assertEqual(
            read("vcenter/vm/vm-1/guest/networking/interfaces", [
                1, {"mac_address": 5, "ip": "x"},
                {"ip": {"ip_addresses": [1, {"ip_address": 5}, {"ip_address": "10.0.0.1"}]}},
            ]),
            [{"mac_address": "5", "ip": {"ip_addresses": []}},
             {"mac_address": "", "ip": {"ip_addresses": [{"ip_address": "10.0.0.1"}]}}],
        )


class SyncKeepsWhatIsThereTests(TestCase):
    def setUp(self):
        org = Organization.objects.create(name="O", slug="o")
        self.tenant = Tenant.objects.create(org=org, name="T", slug="t")

    def test_a_wrong_answer_never_empties_a_hypervisor(self):
        for kind, engine in (("proxmox", virt_sync.sync_proxmox),
                             ("vcenter", virt_sync.sync_vcenter),
                             ("vcloud", virt_sync.sync_vcloud)):
            source = VirtualizationSource.objects.create(
                tenant=self.tenant, kind=kind, name=kind, host="hv.example.com", port=443,
                credentials={"token_id": "a", "secret": "s", "username": "u", "password": "p"},
                sync_mode="auto", auto_prune=True,
            )
            VirtGuest.objects.create(source=source, vmid=1)
            for body in (None, "x", 5, {}, {"foo": 1}, {"data": None}, {"data": "x"}, [1]):
                with self.subTest(kind=kind, body=body), _Server(
                    body, {"/api/session": "s"}, {"X-VMWARE-VCLOUD-ACCESS-TOKEN": "t"}
                ), self.assertRaises(virt_client.VirtAPIError):
                    engine(source)
            guest = VirtGuest.objects.get(source=source)
            self.assertEqual(guest.vmid, 1)

    def test_a_wrong_answer_never_empties_dhcp_or_dns(self):
        conn = WindowsServerConnection.objects.create(
            tenant=self.tenant, name="dc", host="dc.example.com", username="u",
            credentials={"password": "p"},
        )
        DhcpScope.objects.create(connection=conn, scope_id="10.0.0.0")
        DnsZone.objects.create(connection=conn, name="example.com", sync=True)
        for data in (None, [], [1], "x", 5, {}, {"foo": 1}, {"scopes": "x"}, {"scopes": [1]},
                     {"scopes": [{"Name": "x"}]}, {"scopes": [{"scope_id": {}}]}):
            with self.subTest(data=data), mock.patch.object(
                dhcp_sync, "run_json", return_value=data
            ), self.assertRaises(WinRMError):
                dhcp_sync.sync_dhcp(conn)
        for data in ("x", 5, [1], {"foo": 1}, [{"ZoneName": []}]):
            with self.subTest(data=data), mock.patch.object(
                dns_sync, "run_json", return_value=data
            ), self.assertRaises(WinRMError):
                dns_sync.sync_dns(conn)
        zones = [{"ZoneName": "example.com", "zone_type": "Primary"}]
        for data in (None, "x", [], {}, {"records": "x"}, {"records": [{"zone": "x"}]}):
            with self.subTest(records=data), mock.patch.object(
                dns_sync, "run_json", side_effect=[zones, data]
            ), self.assertRaises(WinRMError):
                dns_sync.sync_dns(conn)
        self.assertEqual(DhcpScope.objects.filter(connection=conn).count(), 1)
        self.assertEqual(DnsZone.objects.filter(connection=conn).count(), 1)
