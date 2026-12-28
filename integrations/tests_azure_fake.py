"""A stand-in for Azure: the sign-in, the subscriptions, Resource SKUs, DNS and
Resource Graph. Resources have the form Microsoft documents for them, and the
queries are worked out on that, so a wrong path in one gives an empty column
here too. Written from the documentation, not from a real subscription. Every
name, address, id and secret is made up.

``FakeAzure.answer`` is one request; ``patch`` puts it behind the real client's
transport.
"""
from __future__ import annotations

import io
import json
import re
import uuid
from types import SimpleNamespace
from unittest import mock
from urllib.parse import parse_qs, unquote, urlencode, urlsplit

import requests
from requests.adapters import HTTPAdapter

DIRECTORY = "11111111-1111-4111-8111-111111111111"
APPLICATION = "22222222-2222-4222-8222-222222222222"
SECRET = "Zx8~made.up-client_secret"
TOKEN = "eyJ-made-up-token"
ADMIN = "azure-administrator"
PROD, TEST = (f"{n * 8}-0000-4000-8000-000000000000" for n in ("a", "b"))
LOGIN = "login.microsoftonline.com"
ARM = "management.azure.com"
GRAPH = "/providers/Microsoft.ResourceGraph/resources"
PRIVATE_ZONE = "microsoft.network/privatednszones"
RECORDS = "dnsresources"
#: How a public zone and a private one write a record set.
FIELDS = {"A": ("ARecords", "ipv4Address"), "AAAA": ("AAAARecords", "ipv6Address"),
          "PTR": ("PTRRecords", "ptrdname"), "CNAME": ("CNAMERecord", "cname"),
          "TXT": ("TXTRecords", "value"), "NS": ("NSRecords", "nsdname")}


def _path(value, path: str):
    for part in path.split("."):
        value = value.get(part) if isinstance(value, dict) else None
    return value


def _value(row, expression: str):
    call = re.fullmatch(r"(tostring|toint|tolower)\((.+)\)", expression)
    if call is None:
        return _path(row, expression)
    value = _path(row, call.group(2))
    if call.group(1) == "toint":
        return value
    text = "" if value is None else str(value)
    return text.lower() if call.group(1) == "tolower" else text


class FakeAzure:
    """``answers`` maps ``(host, path)`` or the name of a resource type to
    ``(status, headers, body)``, an exception, or a function of the request
    that returns one of those or None; ``limits`` are the numbers of the
    Resource Graph queries that get a 429."""

    def __init__(self, *, answers=None, limits=(), limit_headers=None, page=1000):
        self.answers, self.limits = dict(answers or {}), set(limits)
        self.limit_headers = {"Retry-After": "7"} if limit_headers is None else limit_headers
        self.page = page
        self.subscriptions = {PROD: "Production", TEST: "Test"}
        #: What the application has no role on, though it is asked about.
        self.unreadable: set[str] = set()
        self.resources: list[dict] = []
        #: ``{id: {"name", "sub", "group", "sets": [record sets]}}``
        self.public_zones: dict[str, dict] = {}
        self.private_records: list[dict] = []
        self.sizes = {"Standard_B1ls": (1, 0.5), "Standard_D4s_v5": (4, 16),
                      "Standard_E8-2s_v5": (8, 64, 2)}
        self.sent: list = []
        self.queries = 0

    # ── contents ─────────────────────────────────────────────────────

    def add(self, kind, name, properties, *, subscription=PROD, group="rg-main",
            region="westeurope", **more) -> str:
        ext_id = (f"/subscriptions/{subscription}/resourceGroups/{group}/providers/"
                  f"{kind}/{name}")
        self.resources.append({
            "id": ext_id, "name": name, "type": kind.lower(), "location": region,
            "subscriptionId": subscription, "resourceGroup": group.lower(), "tags": None,
            "properties": properties, **more})
        return ext_id

    @staticmethod
    def guid_of(network: str) -> str:
        """The ``resourceGuid`` of a network, by its name or its id."""
        return str(uuid.uuid5(uuid.NAMESPACE_DNS, network.rsplit("/", 1)[-1].lower()))

    def network(self, name, spaces, subnets, peers=(), **where) -> str:
        return self.add("Microsoft.Network/virtualNetworks", name, {
            "resourceGuid": self.guid_of(name),
            "addressSpace": {"addressPrefixes": list(spaces)},
            "subnets": [{"name": n, "id": f"/…/{n}", "properties": (
                {"addressPrefix": cidrs} if isinstance(cidrs, str)
                else {"addressPrefixes": list(cidrs)})} for n, cidrs in subnets.items()],
            "virtualNetworkPeerings": [{"name": f"to-{p.rsplit('/', 1)[-1]}", "properties": {
                "peeringState": "Connected", "remoteVirtualNetwork": {"id": p}}} for p in peers],
        }, **where)

    def address(self, name, ip, fqdn="", **where) -> str:
        """``ip`` None: a dynamic one that has none at the moment."""
        return self.add("Microsoft.Network/publicIPAddresses", name, {
            "publicIPAllocationMethod": "Static" if ip else "Dynamic",
            **({"ipAddress": ip} if ip else {}),
            **({"dnsSettings": {"fqdn": fqdn}} if fqdn else {})}, **where)

    def machine(self, name, addresses, *, size="Standard_B1ls", power="running", disk=32,
                data=(), public=None, os=("ubuntu", "24.04"), scale_set="", tags=None,
                mac=None, **where) -> str:
        """``addresses`` are ``(network id, subnet, address)``, all on one card."""
        n = len(self.resources) + 1
        vm_id = f"/subscriptions/{where.get('subscription', PROD)}/resourceGroups/" \
                f"{where.get('group', 'rg-main')}/providers/Microsoft.Compute/virtualMachines/{name}"
        card = self.add("Microsoft.Network/networkInterfaces", f"{name}-nic", {
            "macAddress": mac or f"00-0D-3A-00-00-{n:02X}", "virtualMachine": {"id": vm_id},
            "ipConfigurations": [{
                "name": f"ipconfig{i}", "id": f"/subscriptions/x/{name}-nic/ipconfig{i}",
                "properties": {
                    "privateIPAddress": ip, "primary": i == 1,
                    "privateIPAddressVersion": "IPv6" if ":" in ip else "IPv4",
                    # Azure doesn't keep to one case in ids.
                    "subnet": {"id": f"{network.upper()}/subnets/{subnet}"},
                    **({"publicIPAddress": {"id": public}} if public and i == 1 else {}),
                }} for i, (network, subnet, ip) in enumerate(addresses, 1)]}, **where)
        disks = [(f"{name}-os", disk), *((f"{name}-data{i}", d) for i, d in enumerate(data))]
        ids = [self.add("Microsoft.Compute/disks", d, {"diskSizeGB": s}, managedBy=vm_id,
                        sku={"name": "StandardSSD_LRS"}, **where) for d, s in disks]
        return self.add("Microsoft.Compute/virtualMachines", name, {
            "vmId": f"{n:08x}-1234-4000-8000-000000000000",
            "hardwareProfile": {"vmSize": size},
            "osProfile": {"adminUsername": ADMIN, "customData": SECRET},
            "storageProfile": {
                "imageReference": {"publisher": "canonical", "offer": "ubuntu-24_04-lts",
                                   "sku": "server"},
                "osDisk": {"name": disks[0][0], "osType": "Linux", "managedDisk": {"id": ids[0]}},
                "dataDisks": [{"lun": i, "name": d, "managedDisk": {"id": ids[i + 1]}}
                              for i, (d, _) in enumerate(disks[1:])]},
            "networkProfile": {"networkInterfaces": [{"id": card}]},
            **({"virtualMachineScaleSet": {"id": scale_set}} if scale_set else {}),
            "extended": {"instanceView": {
                "powerState": {"code": f"PowerState/{power}", "displayStatus": "VM " + power},
                "osName": os[0], "osVersion": os[1]}},
        }, **{**where, "tags": tags})

    # ── DNS ──────────────────────────────────────────────────────────

    def private_zone(self, name, links=(), records=(), *, group="rg-main", **where) -> str:
        """``links`` are ``(network id, registration)``, ``records`` are
        ``(host, type, *values)``."""
        zone = self.add("Microsoft.Network/privateDnsZones", name, {}, group=group, **where)
        self.records(zone, [("@", "SOA"), *records])
        for network, registration in links:
            self.link(zone, network, registration)
        return zone

    def link(self, zone, network, registration=False) -> None:
        about = next(r for r in self.resources if r["id"] == zone)
        self.resources.append({
            **about, "id": f"{zone}/virtualNetworkLinks/to-{network.rsplit('/', 1)[-1]}",
            "name": "link", "type": f"{PRIVATE_ZONE}/virtualnetworklinks", "properties": {
                "registrationEnabled": registration, "virtualNetwork": {"id": network}}})

    def records(self, zone, records, *, network="") -> None:
        """Put these in place of those with the same name and type. No values
        takes them away. ``network`` registered them by itself; the real Azure
        gives its ``resourceGuid`` there, not its id."""
        for host, rtype, *values in records:
            ext_id = f"{zone}/{rtype}/{host}"
            self.private_records = [r for r in self.private_records if r["id"] != ext_id]
            if not values and rtype != "SOA":
                continue
            field = FIELDS.get(rtype, ("", "host"))[1]
            self.private_records.append({
                "id": ext_id, "type": f"{PRIVATE_ZONE}/{rtype.lower()}",
                "subscriptionId": zone.split("/")[2], "properties": {
                    "ttl": 300, "records": [
                        {field: [v] if rtype == "TXT" else v} for v in values],
                    **({"virtualNetworkId": self.guid_of(network)} if network else {})}})
        for row in self.resources:
            if row["id"] == zone:
                row["properties"]["numberOfRecordSets"] = sum(
                    r["id"].startswith(f"{zone}/") for r in self.private_records)

    def public_zone(self, name, records=(), *, subscription=PROD, group="rg-dns") -> str:
        """``records`` are ``(host, type, *values)``; a value that starts with
        "/" is the resource an alias points to."""
        zone = (f"/subscriptions/{subscription}/resourceGroups/{group}/providers/"
                f"Microsoft.Network/dnszones/{name}")
        self.public_zones[zone] = {
            "name": name, "sub": subscription, "group": group, "sets": []}
        self.public_records(zone, [("@", "SOA", "ns1.example.net"),
                                   ("@", "NS", "ns1.example.net."), *records])
        return zone

    def public_records(self, zone, records) -> None:
        sets = self.public_zones[zone]["sets"]
        for host, rtype, *values in records:
            ext_id = f"{zone}/{rtype}/{host}"
            sets[:] = [s for s in sets if s["id"] != ext_id]
            if not values:
                continue
            alias = [v for v in values if v.startswith("/")]
            values = [v for v in values if v not in alias]
            field, key = FIELDS.get(rtype, ("SOARecord", "host"))
            made = [{key: [v] if rtype == "TXT" else v} for v in values]
            sets.append({
                "id": ext_id, "name": host, "type": f"Microsoft.Network/dnszones/{rtype}",
                "etag": "x", "properties": {
                    "TTL": 3600, "fqdn": f"{host}.{self.public_zones[zone]['name']}.",
                    "targetResource": {"id": alias[0]} if alias else {},
                    field: made[0] if rtype in ("CNAME", "SOA") and made else made}})

    def _dns(self, path, query) -> tuple | None:
        """``path`` as it was sent: the name of a zone can hold a "/"."""
        zones = re.fullmatch(r"/subscriptions/([^/]+)/providers/Microsoft.Network/dnszones", path)
        one = re.fullmatch(r"/subscriptions/([^/]+)/resourceGroups/([^/]+)/providers/"
                           r"Microsoft.Network/dnsZones/([^/]+)/recordsets", path)
        if not zones and not one:
            return None
        subscription = (zones or one).group(1)
        if subscription in self.unreadable:
            return 403, {}, {"error": {"code": "AuthorizationFailed", "message": "No."}}
        if zones:
            rows = [{"id": k, "name": z["name"], "type": "Microsoft.Network/dnszones",
                     "location": "global", "properties": {
                         "numberOfRecordSets": len(z["sets"]), "zoneType": "Public"}}
                    for k, z in self.public_zones.items() if z["sub"] == subscription]
        else:
            group, name = unquote(one.group(2)).lower(), unquote(one.group(3)).lower()
            rows = next((z["sets"] for z in self.public_zones.values() if (
                z["sub"], z["group"].lower(), z["name"].lower()) == (
                    subscription, group, name)), None)
            if rows is None:
                return 404, {}, {"error": {"code": "ResourceNotFound", "message": "No zone."}}
        start = int(query.get("$skiptoken", ["0"])[0])
        size = min(int(query.get("$top", ["100"])[0]), self.page)
        more = {}
        if start + size < len(rows):
            again = urlencode({"api-version": "2018-05-01", "$top": size,
                               "$skiptoken": start + size})
            more = {"nextLink": f"https://{ARM}{path}?{again}"}
        return 200, {}, {"value": rows[start:start + size], **more}

    def find(self, name: str) -> dict:
        return next(r for r in self.resources if r["name"] == name)

    def remove(self, *names: str) -> None:
        self.resources = [r for r in self.resources if r["name"] not in names]

    # ── answers ──────────────────────────────────────────────────────

    def answer(self, request) -> tuple:
        host = request.headers.get("Host") or urlsplit(request.url).hostname
        parts = urlsplit(request.url)
        path, body = unquote(parts.path), request.body
        body = body.decode() if isinstance(body, bytes) else body or ""
        self.sent.append(SimpleNamespace(
            method=request.method, host=host, path=path, raw=parts.path, query=unquote(parts.query), body=body,
            headers=dict(request.headers)))
        got = self.answers.get((host, path))
        got = got(self) if callable(got) else got
        if got is not None:
            return got
        if host == LOGIN:
            return self._sign_in(path, parse_qs(body))
        if request.headers.get("Authorization") != f"Bearer {TOKEN}":
            return 401, {}, {"error": {"code": "InvalidAuthenticationToken", "message": "No."}}
        if (request.method, path) == ("GET", "/subscriptions"):
            return 200, {}, {"value": [
                {"id": f"/subscriptions/{k}", "subscriptionId": k, "displayName": v,
                 "state": "Enabled", "tenantId": DIRECTORY}
                for k, v in self.subscriptions.items()], "count": {"value": 2}}
        if (request.method, path) == ("POST", GRAPH):
            return self._graph(json.loads(body))
        found = re.fullmatch(r"/subscriptions/([^/]+)/providers/Microsoft.Compute/skus", path)
        if request.method == "GET" and found:
            return self._skus(path, parse_qs(parts.query))
        got = request.method == "GET" and self._dns(parts.path, parse_qs(parts.query))
        return got or (404, {}, {"error": {"code": "NotFound", "message": "Not here."}})

    def _sign_in(self, path, form) -> tuple:
        said = {k: v[0] for k, v in form.items()}
        if path != f"/{DIRECTORY}/oauth2/v2.0/token":
            return 400, {}, {"error": "x", "error_description": "AADSTS90002: No such tenant"}
        if said.get("client_secret") != SECRET:
            return 401, {}, {"error": "invalid_client",
                             "error_description": "AADSTS7000215: Invalid client secret"}
        if said.get("scope") != "https://management.azure.com/.default":
            return 400, {}, {"error": "invalid_scope"}
        return 200, {}, {"access_token": TOKEN, "expires_in": 3599, "token_type": "Bearer"}

    def _skus(self, path, query) -> tuple:
        rows = [{"resourceType": "disks", "name": "Premium_LRS", "capabilities": []}]
        for name, (cpus, memory, *less) in self.sizes.items():
            rows.append({"resourceType": "virtualMachines", "name": name, "capabilities": [
                {"name": "vCPUs", "value": str(cpus)}, {"name": "MemoryGB", "value": str(memory)},
                *({"name": "vCPUsAvailable", "value": str(n)} for n in less)]})
        # Two pages, as the API may.
        if "$skiptoken" not in query:
            again = urlencode({"api-version": "2021-07-01", "$skiptoken": "2"})
            return 200, {}, {"value": rows[:2], "nextLink": f"https://{ARM}:443{path}?{again}"}
        return 200, {}, {"value": rows[2:]}

    def _graph(self, body) -> tuple:
        self.queries += 1
        if self.queries in self.limits:
            return 429, self.limit_headers, {"error": {
                "code": "RateLimiting", "message": "Please slow down."}}
        steps = [s.strip() for s in body["query"].split(" | ")]
        kind = (steps[0] if steps[0] == RECORDS
                else re.search(r"type =~ '([^']+)'", steps[1]).group(1))
        got = self.answers.get(kind)
        got = got(self) if callable(got) else got
        if got is not None:
            return got
        chosen = set(body["subscriptions"]) - self.unreadable
        if not chosen:
            return 403, {}, {"error": {"code": "AccessDenied", "message": "No access."}}
        # Those that can't be read are left out without a word.
        if steps[0] == "resourcecontainers":
            rows = [{"id": f"/subscriptions/{s}", "name": self.subscriptions[s],
                     "subscriptionId": s} for s in chosen if s in self.subscriptions]
        elif steps[0] == RECORDS:
            asked = re.findall(r"'([^']+)'", steps[1])
            of_type = " type in~ " in steps[1]
            rows = [r for r in self.private_records if r["subscriptionId"] in chosen and (
                r["type"] in asked if of_type else r["id"].lower().startswith(asked[0]))]
        else:
            rows = [r for r in self.resources
                    if r["type"] == kind and r["subscriptionId"] in chosen]
        for needed in re.findall(r"isnotempty\(([\w.]+)\)", steps[1]):
            rows = [r for r in rows if _path(r, needed)]
        columns = [c.partition("=")[::2] for c in re.split(
            r",\s+", steps[2].removeprefix("project "))]
        rows = sorted(({n: _value(r, e or n) for n, e in columns} for r in rows),
                      key=lambda r: r["id"])
        options = body["options"]
        start, size = int(options.get("$skipToken", 0)), min(options["$top"], self.page)
        page = rows[start:start + size]
        more = start + size < len(rows)
        return 200, {"x-ms-user-quota-remaining": "14",
                     "x-ms-user-quota-resets-after": "00:00:05"}, {
            "totalRecords": len(rows), "count": len(page), "data": page, "facets": [],
            "resultTruncated": "false", **({"$skipToken": str(start + size)} if more else {})}

    # ── behind the client ────────────────────────────────────────────

    def __call__(self, adapter, request, **kw):
        got = self.answer(request)
        if isinstance(got, Exception):
            raise got
        status, headers, body = got
        r = requests.Response()
        r.status_code = status
        r.headers.update({"Content-Type": "application/json", **headers})
        r.raw = io.BytesIO(body.encode() if isinstance(body, str) else json.dumps(body).encode())
        r.request, r.url = request, request.url
        return r

    def patch(self):
        return mock.patch.object(
            HTTPAdapter, "send", lambda adapter, request, **kw: self(adapter, request, **kw))


def estate(**kw) -> FakeAzure:
    """A hub and a spoke, a third network with the hub's range, machines in
    all of them, one public address with a machine and one without."""
    fake = FakeAzure(**kw)
    fake.spoke = fake.network("spoke-vnet", ["10.1.0.0/16"], {"app": "10.1.1.0/24"},
                              group="rg-spoke")
    fake.hub = fake.network(
        "hub-vnet", ["10.0.0.0/16", "fd00:10::/48"],
        {"web": ["10.0.1.0/24", "fd00:10:0:1::/64"], "db": "10.0.2.0/24"}, peers=[fake.spoke])
    fake.lab = fake.network("lab-vnet", ["10.0.0.0/16"], {"web": "10.0.1.0/24"},
                            subscription=TEST, region="northeurope", group="rg-lab")
    fake.pip = fake.address("web-01-ip", "20.50.1.10", "web-01.westeurope.example.net")
    fake.address("nat-ip", "20.50.1.99")
    fake.address("spare-ip", None)
    fake.machine("web-01", [(fake.hub, "web", "10.0.1.4"), (fake.hub, "web", "fd00:10:0:1::4")],
                 public=fake.pip, data=[64], tags={"env": "prod"})
    fake.machine("db-01", [(fake.hub, "db", "10.0.2.4")], size="Standard_D4s_v5",
                 power="deallocated")
    fake.machine("app-01", [(fake.spoke, "app", "10.1.1.4")], size="Standard_E8-2s_v5",
                 group="rg-spoke")
    fake.machine("lab-01", [(fake.lab, "web", "10.0.1.4")], subscription=TEST,
                 region="northeurope", group="rg-lab")
    return fake
