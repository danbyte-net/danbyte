"""A stand-in for a Cisco Catalyst Center, written from Cisco's published API
definitions - not from a real controller. Every name, address and serial
number in it is made up.

``FakeController.answer`` is one request; ``patch`` puts it behind the real
client's transport, and the same object can sit behind an HTTPS server.
"""
from __future__ import annotations

import base64
import io
import json
import re
from collections import Counter
from types import SimpleNamespace
from unittest import mock
from urllib.parse import parse_qs, unquote, urlsplit

import requests
from requests.adapters import HTTPAdapter

USER, PASSWORD = "danbyte-read", "pa55-w0rd-value"
HOST = "catalyst.example.com"
CITIES = ("Aarhus", "Odense", "Aalborg", "Esbjerg", "Kolding")


def uid(kind: int, n: int) -> str:
    return f"{kind:08x}-0000-4000-8000-{n:012x}"


def device(n: int, name, serial, model="C9300-24P", **extra) -> dict:
    """A device record with the documented fields, many of them null."""
    row = {
        "reachabilityFailureReason": "", "reachabilityStatus": "Reachable",
        "series": "Cisco Catalyst 9300 Series Switches", "snmpContact": "", "snmpLocation": "",
        "tagCount": "0", "tunnelUdpPort": None, "uptimeSeconds": 4567890, "waasDeviceMode": None,
        "serialNumber": serial, "lastUpdateTime": 1734800000000,
        "macAddress": f"00:1b:0c:{n >> 16 & 255:02x}:{n >> 8 & 255:02x}:{n & 255:02x}",
        "upTime": "52 days, 20:51:30.00", "deviceSupportLevel": "Supported", "hostname": name,
        "type": "Cisco Catalyst 9300 Switch", "memorySize": "1419044", "family":
        "Switches and Hubs", "errorCode": None, "softwareType": "IOS-XE",
        "softwareVersion": "17.9.4a", "description": "Cisco IOS Software [Cupertino]",
        "roleSource": "AUTO", "location": None, "role": "ACCESS",
        "collectionInterval": "Global Default", "inventoryStatusDetail": "",
        "apEthernetMacAddress": None, "apManagerInterfaceIp": "", "associatedWlcIp": "",
        "bootDateTime": "2026-10-28 12:00:00", "collectionStatus": "Managed",
        "errorDescription": None, "interfaceCount": "0", "lastUpdated": "2026-12-21 09:00:00",
        "lineCardCount": "0", "lineCardId": "", "locationName": None, "managedAtleastOnce": True,
        "managementIpAddress": f"10.{20 + (n >> 16)}.{n >> 8 & 255}.{n & 255}",
        "platformId": model, "managementState": "Managed", "id": uid(1, n),
        "instanceUuid": uid(1, n), "instanceTenantId": "5f7f7b4e22689d00c4c923e7",
    }
    return {**row, **extra}


def port(n: int, dev: str, name: str, **extra) -> dict:
    return {
        "addresses": [], "adminStatus": "UP", "className": "EthrntPrtclEndpntExtndd",
        "description": "", "name": None, "deviceId": dev, "duplex": "FullDuplex",
        "id": uid(2, n), "ifIndex": str(n), "instanceTenantId": "5f7f7b4e22689d00c4c923e7",
        "instanceUuid": uid(2, n), "interfaceType": "Physical", "ipv4Address": None,
        "ipv4Mask": None, "isisSupport": "false", "lastUpdated": "2026-12-21 09:00:00",
        "macAddress": f"00:2a:10:{n >> 16 & 255:02x}:{n >> 8 & 255:02x}:{n & 255:02x}",
        "mediaType": "10/100/1000BaseTX", "mtu": "1500", "nativeVlanId": "1",
        "ospfSupport": "false", "pid": "C9300-24P", "portMode": "access", "portName": name,
        "portType": "Ethernet Port", "serialNo": "", "series": "", "speed": "1000000",
        "status": "up", "vlanId": "1", "voiceVlan": "", **extra,
    }


def member(number: int, serial, model="C9300-24P", role="MEMBER", state="READY", **extra) -> dict:
    return {"entPhysicalIndex": str(1000 * number), "hwPriority": 0,
            "macAddress": f"00:3c:10:00:00:{number:02x}", "numNextReload": number,
            "platformId": model, "role": role, "serialNumber": serial,
            "softwareImage": "CAT9K_IOSXE", "stackMemberNumber": number, "state": state,
            "switchPriority": 15 if role == "MASTER" else 1, **extra}


def part(name, product, serial="", kind="", **extra) -> dict:
    """One piece of equipment, by the documented fields."""
    return {"operationalStateCode": "OK", "productId": product, "serialNumber": serial,
            "vendorEquipmentType": kind, "description": "", "instanceUuid": f"u-{serial or name}",
            "name": name, "manufacturer": "Cisco Systems, Inc.", **extra}


def chassis_parts(number: int, serial: str, uplink="C9300-NM-8X", psus=("PWR-C1-715WAC-P",),
                  fans=3, model="C9300-24P") -> list[dict]:
    """What one switch has in its bays, named after its stack member."""
    at = f"Switch {number}"
    rows = [part(at, model, serial, "Chassis"),
            part(f"{at} - Temperature Sensor", "", "", "Other"),
            part(f"{at} - Processor", "", "", "PROCESSOR"),
            part(f"Te{number}/1/1", "SFP-10G-LR", f"O{serial}", "SFP")]
    if uplink:
        rows.append(part(f"{at} FRU Uplink Module 1", uplink, f"N{serial}", "Module"))
    rows += [part(f"{at} - Power Supply {'AB'[i]}", p, f"P{serial}{i}", "PowerSupply")
             for i, p in enumerate(psus)]
    return rows + [part(f"{at} - FAN {i} - T2", "FAN-T2", "", "Fan")
                   for i in range(1, fans + 1)]


class FakeController:
    """``old``: a release without the newer site calls. ``answers`` maps a
    path to ``(status, headers, body)`` or an exception, used every time;
    ``limits`` are the numbers of the calls that get a 429."""

    def __init__(self, *, old=False, answers=None, limits=(), retry_after="1",
                 token_calls=0, version="2.3.7.9-70301", page_cap=500):
        self.old, self.answers = old, dict(answers or {})
        self.limits, self.retry_after = set(limits), retry_after
        self.token_calls, self.version, self.page_cap = token_calls, version, page_cap
        self.devices: list = []
        self.ports: list = []
        self.members: dict[str, list] = {}
        self.equipment: dict[str, list] = {}
        self.sites: list[dict] = []
        self.assigned: dict[str, str] = {}
        self.sent: list = []
        self.tokens = 0
        self._left = 0
        self._token = ""
        self._site("global", None, "Global")

    # ── contents ─────────────────────────────────────────────────────

    def _site(self, kind, parent, name, address="") -> str:
        above = next((s for s in self.sites if s["id"] == parent), None)
        row = {"id": uid(3, len(self.sites) + 1), "parentId": parent, "name": name,
               "nameHierarchy": f"{above['nameHierarchy']}/{name}" if above else name,
               "type": kind}
        if address:
            row.update(address=address, latitude=56.1, longitude=10.2, country="Denmark")
        self.sites.append(row)
        return row["id"]

    def area(self, name, parent=None) -> str:
        return self._site("area", parent or self.sites[0]["id"], name)

    def building(self, name, parent, address="Main Street 1") -> str:
        return self._site("building", parent, name, address)

    def floor(self, name, parent) -> str:
        return self._site("floor", parent, name)

    def add(self, name, serial, at="", ports=(), members=None, model="C9300-24P", **extra) -> str:
        """Add a device; its id."""
        n = len(self.devices) + 1
        row = device(n, name, serial, model, **extra)
        self.devices.append(row)
        if at:
            self.assigned[row["id"]] = at
        if members:
            self.members[row["id"]] = members
        for p in ports:
            kw = {} if isinstance(p, str) else dict(p[1])
            self.ports.append(port(
                len(self.ports) + 1, row["id"], p if isinstance(p, str) else p[0], **kw))
        return row["id"]

    # ── answers ──────────────────────────────────────────────────────

    def answer(self, method: str, path: str, params: dict, headers) -> tuple:
        self.sent.append(SimpleNamespace(
            method=method, path=path, params=params, headers=dict(headers)))
        if len(self.sent) in self.limits:
            extra = {"Retry-After": self.retry_after} if self.retry_after else {}
            return 429, extra, {"response": {"errorCode": "Rate Limit exceeded"}}
        if path in self.answers:
            return self.answers[path]
        if path == "/dna/system/api/v1/auth/token":
            want = "Basic " + base64.b64encode(f"{USER}:{PASSWORD}".encode()).decode()
            if method != "POST" or headers.get("Authorization") != want:
                return 401, {}, {"error": "Authentication has failed"}
            self.tokens += 1
            self._token, self._left = f"token-{self.tokens}-abcdef", self.token_calls or 10**9
            return 200, {}, {"Token": self._token}
        if method != "GET":
            return 405, {}, {}
        if headers.get("X-Auth-Token") != self._token or self._left <= 0:
            return 401, {}, {"error": "Authentication has failed. Please provide valid token."}
        self._left -= 1
        return self._read(re.sub(r"^/dna/intent/api/v1/", "", path), params)

    def _read(self, call: str, params: dict) -> tuple:
        if call == "dnac-release":
            return 200, {}, {"response": {"name": "dnac", "installedVersion": self.version,
                                          "corePackages": []}, "version": "1.6"}
        if call == "network-device":
            return self._page(self.devices, params)
        if call == "network-device/count":
            return 200, {}, {"response": len(self.devices), "version": "1.0"}
        if m := re.fullmatch(r"network-device/([^/]+)/stack", call):
            if m.group(1) not in self.members:
                return 404, {}, {"response": {"errorCode": "NOT_FOUND"}}
            return 200, {}, {"response": {"deviceId": m.group(1), "stackPortInfo": [],
                                          "stackSwitchInfo": self.members[m.group(1)]}}
        if m := re.fullmatch(r"network-device/([^/]+)/equipment", call):
            rows, kind = self.equipment.get(m.group(1), []), params.get("type")
            if self.old and kind not in ("PowerSupply", "Fan"):
                return 400, {}, {"response": {"errorCode": "BAD_REQUEST"}}
            return 200, {}, {"response": [
                r for r in rows if not kind or r["vendorEquipmentType"] == kind]}
        if call == "network-device/module":
            if not params.get("deviceId"):
                return 400, {}, {"response": {"errorCode": "BAD_REQUEST"}}
            return self._page([
                {"id": r["instanceUuid"], "name": r["name"], "partNumber": r["productId"],
                 "serialNumber": r["serialNumber"], "vendorEquipmentType": "Module",
                 "isFieldReplaceable": "TRUE", "containmentEntity": "0"}
                for r in self.equipment.get(params["deviceId"], [])
                if r["vendorEquipmentType"] == "Module"], params)
        if call == "interface":
            return self._page(self.ports, params)
        if call == "interface/count":
            return 200, {}, {"response": len(self.ports)}
        if not self.old and call == "sites":
            return self._page(self.sites, params)
        if not self.old and call == "networkDevices/assignedToSite":
            if not params.get("siteId"):
                return 400, {}, {"response": {"errorCode": "BAD_REQUEST"}}
            inside = self._below(params["siteId"])
            return self._page([
                {"deviceId": d, "siteId": s, "siteType": "building"}
                for d, s in sorted(self.assigned.items()) if s in inside], params)
        if call == "site":
            return self._page([self._older(s) for s in self.sites], params)
        if m := re.fullmatch(r"membership/([^/]+)", call):
            return self._membership(m.group(1))
        return 404, {}, {"response": {"errorCode": "NOT_FOUND", "message": "No such API"}}

    def _page(self, rows, params) -> tuple:
        start, size = int(params.get("offset") or 1), int(params.get("limit") or self.page_cap)
        if start < 1 or not 1 <= size <= self.page_cap:
            return 400, {}, {"response": {"errorCode": "BAD_REQUEST", "message": "Bad limit"}}
        return 200, {}, {"response": rows[start - 1:start - 1 + size], "version": "1.0"}

    def _below(self, ext_id) -> set:
        inside, grown = {ext_id}, True
        while grown:
            more = {s.get("id") for s in self.sites if s.get("parentId") in inside} - inside
            inside, grown = inside | more, bool(more)
        return inside

    @staticmethod
    def _older(s: dict) -> dict:
        attrs = {"type": s["type"], **({"address": s["address"]} if s.get("address") else {})}
        return {"id": s["id"], "parentId": s["parentId"], "name": s["name"],
                "siteNameHierarchy": s["nameHierarchy"], "siteHierarchy": s["id"],
                "additionalInfo": [{"nameSpace": "Location", "attributes": attrs}]}

    def _membership(self, ext_id) -> tuple:
        rows = {d["id"]: d for d in self.devices if isinstance(d, dict) and d.get("id")}
        inside = Counter(self.assigned.values())
        spots = [s for s in sorted(self._below(ext_id)) if inside[s] or s == ext_id]
        return 200, {}, {
            "site": {"response": [self._older(s) for s in self.sites
                                  if s["parentId"] == ext_id], "version": "1.0"},
            "device": [{"siteId": s, "version": "1.0", "response": [
                rows[d] for d, at in self.assigned.items() if at == s and d in rows]}
                for s in spots],
        }

    # ── behind the client ────────────────────────────────────────────

    def __call__(self, adapter, request, **kw):
        parts = urlsplit(request.url)
        params = {k: v[0] for k, v in parse_qs(parts.query).items()}
        status, headers, body = self._or_raise(
            self.answer(request.method, unquote(parts.path), params, request.headers))
        r = requests.Response()
        r.status_code = status
        r.headers.update({"Content-Type": "application/json", **headers})
        r.raw = io.BytesIO(body.encode() if isinstance(body, str) else json.dumps(body).encode())
        r.request, r.url = request, request.url
        return r

    @staticmethod
    def _or_raise(answer):
        if isinstance(answer, Exception):
            raise answer
        return answer

    def patch(self):
        return mock.patch.object(
            HTTPAdapter, "send", lambda adapter, request, **kw: self(adapter, request, **kw))

    def called(self, call: str) -> list:
        return [s for s in self.sent if s.path == f"/dna/intent/api/v1/{call}"]


def campus(**kw) -> FakeController:
    """300 switches (40 stacks among them), 900 access points, two
    controllers and a handful of records no parser would like."""
    fake = FakeController(**kw)
    buildings = []
    country = fake.area("Denmark")
    for city in CITIES:
        area = fake.area(city, country)
        for n in (1, 2):
            spot = fake.building(f"{city} {n}", area, f"Havnegade {n}, {city}")
            buildings.append((spot, [fake.floor(f"Floor {f}", spot) for f in (1, 2, 3)]))

    def ports(number, model):
        out = [(f"GigabitEthernet{number}/0/{i}", {
            "description": f"Room {i}" if i % 6 == 0 else "",
            "adminStatus": "DOWN" if i % 11 == 0 else "UP"}) for i in range(1, 25)]
        if model == "C9300-24P" and uplink == "C9300-NM-2Q":
            return out + [f"FortyGigabitEthernet{number}/1/{i}" for i in (1, 2)]
        return out + [f"TenGigabitEthernet{number}/1/{i}" for i in range(1, 9)]

    def bays(count, serial_of):
        """What the controller tells of the bays: nothing for every fourth
        switch, and now and then a part nobody has a type for."""
        if number % 4 == 0:
            return []
        psu = "PWR-C1-9999WAC-P" if number % 50 == 1 else "PWR-C1-715WAC-P"
        return [r for m in range(1, count + 1) for r in chassis_parts(
            m, serial_of(m), uplink, (psu,) * (1 + number % 2))]

    whole = [("Vlan1", {"interfaceType": "Virtual"}), ("Null0", {"interfaceType": "Virtual"}),
             ("GigabitEthernet0/0", {"description": "Management"})]
    made = number = 0
    while made < 300:
        number += 1
        spot, floors = buildings[number % len(buildings)]
        at = floors[number % 3]
        name = f"sw-{CITIES[(number % len(buildings)) // 2][:3].lower()}-{number:03d}"
        kind = {"role": "ACCESS"}
        uplink = "C9300-NM-2Q" if number % 9 == 0 else "C9300-NM-8X"
        model = "C9300-24P"
        if number % 25 == 0:
            kind, model = {"role": "DISTRIBUTION"}, "C9500-24Y4C"
        if number % 90 == 0:
            kind, model = {"role": "CORE"}, "C9606R"
        if number <= 40 and 300 - made > 2:
            size = 2 + number % 2
            serials = [f"FOC{number:04d}S{m}A" for m in range(1, size + 1)]
            key = fake.add(name, ", ".join(serials), at, model=", ".join([model] * size), **kind,
                     ports=[*whole, *(p for m in range(1, size + 1) for p in ports(m, model))],
                     members=[member(m, s, model, "MASTER" if m == 1 else "MEMBER")
                              for m, s in enumerate(serials, 1)])
            made += size
            fake.equipment[key] = bays(size, lambda m, s=serials: s[m - 1])
        else:
            serial = f"FCW{number:04d}L0{number % 10}"
            key = fake.add(name, serial, spot if number % 7 == 0 else at,
                     model=model, ports=[*whole, *ports(1, model)], **kind)
            made += 1
            if model == "C9300-24P":
                fake.equipment[key] = bays(1, lambda m, s=serial: s)
    for n in (1, 2):
        fake.add(f"wlc-{n}", f"9ZZ{n:04d}WLCX", buildings[0][0], model="C9800-40-K9",
                 family="Wireless Controller", type="Cisco Catalyst 9800-40 Wireless Controller",
                 softwareVersion="17.9.5")
    for n in range(1, 901):
        spot, floors = buildings[n % len(buildings)]
        fake.add(f"ap-{n:04d}", f"FGL{n:04d}APXX", floors[n % 3], model="C9120AXI-E",
                 family="Unified AP", type="Cisco Catalyst 9120AXI Unified Access Point",
                 softwareType=None, softwareVersion="17.9.5.47", role="ACCESS")
    odd = buildings[1][0]
    # Records that are not quite there.
    fake.add(None, "FCW9001ODD0", odd)
    fake.add("odd-no-serial", None, odd)
    fake.add("odd-no-site", "FCW9003ODD0")
    fake.add("odd-types", 12345678901, odd, managementIpAddress={"address": "10.9.9.9"},
             softwareVersion=17.9, platformId=None, role=None, family=None, somethingNew=[1, 2])
    fake.add("odd-stack", "FCW9005ODD1, FCW9005ODD2", odd)  # no stack details
    fake.add("odd-third-party", "TP-1", odd, model="XYZ-48", family="Third Party Device",
             type="Third Party Device", softwareType=None, softwareVersion=None)
    fake.devices.append({"id": uid(1, 999_999)})
    fake.devices.append("not an object")
    return fake
