"""A stand-in for the Datalix API: the fields and types a real account's
answers had in December 2026 for KVM servers, and the published description for
the rest. Every name, address and key is made up.

``FakeDatalix.answer`` is one request; ``patch`` puts it behind the real
client's transport.
"""
from __future__ import annotations

import io
import json
import re
import time
from types import SimpleNamespace
from unittest import mock
from urllib.parse import unquote, urlsplit

import requests
from requests.adapters import HTTPAdapter

KEY = "dlx-9f8e7d6c5b4a39281706"
ROOT_PASSWORD = "r00t-Pa55word-xyz"
CONSOLE = "https://console.example.net/one-time/abcdef0123"
FR5 = "00000009-0000-4000-8000-000000000001"
SHARED = ("203.0.113.1", "255.255.255.0")


def uid(n: int) -> str:
    return f"{n:08x}-0000-4000-8000-{n:012x}"


class FakeDatalix:
    """``answers`` maps a path to ``(status, headers, body)`` or an exception,
    used every time; ``limits`` are the numbers of the calls that get a 429."""

    def __init__(self, *, key=KEY, answers=None, limits=(), retry_after=""):
        self.key, self.answers = key, dict(answers or {})
        self.limits, self.retry_after = set(limits), retry_after
        self.services: list[dict] = []
        self.products: dict[str, dict] = {}
        self.ips: dict[str, dict] = {}
        self.sent: list = []

    # ── contents ─────────────────────────────────────────────────────

    def add(self, name, product="KVM Server", status="running", v4=(), v6=(), cores=4,
            memory=8192, disk=51200, hostname="", days=20, **service) -> str:
        n = len(self.products) + 1
        ext_id, now = uid(n), int(time.time())
        self.services.append({
            "id": ext_id, "created_on": now - 90 * 86400, "delete_at": 0,
            "deletedone": 0, "expire_at": now + days * 86400, "name": name, "daysleft": days,
            "preorder": 0, "price": "5.99", "productdisplay": product, "sortorder": 999999,
            "maintenance": None, "groupid": None, "lockticket": None, "lockreason": None,
            "locked": 0, "fav": 0, "renew": 1, "autorenew": 1, "autorenewtry": 0,
            "autorenewpayment": "credit", "addons": False, "productid": 1000 + n,
            "attacknotify": 1, "ip": v4[0][0] if v4 else None, **service})
        kvm = product == "KVM Server"
        self.products[ext_id] = {
            "id": uid(1000 + n), "cores": cores, "memory": memory, "disk": disk,
            "hostname": hostname or f"v{1000 + n}.example.net", "status": status,
            "packet": FR5, "serviceid": ext_id, "user": "root", "password": ROOT_PASSWORD,
            "mac": f"4A:63:06:6D:02:{n:02X}" if kvm else None, "proxmoxid": 1000 + n,
            "uplink": 1000, "maxuplink": 10000, "nodeid": uid(77), "os": uid(78),
            "additionaltraffic": "0", "node": "vhost16" if kvm else None,
            "cluster": "Old Xeon v2" if kvm else None, "cputype": "IvyBridge" if kvm else None,
            "ostype": "Debian 12", "location": "Cogent DC - Frankfurt am Main - Germany",
            "extradisk": 0, "mitigation": "AS203446 SmartMitigate", "port": "22",
            "statusreason": "", "clusterinfo": {}, "backupslots": 4, "plannedmaintenance": 0,
            "consolelink": CONSOLE, "backup": {"encryption_key": ROOT_PASSWORD}}
        self.ips[ext_id] = {
            "ipv4": [{"gw": gw, "ip": ip, "netmask": mask, "rdns": "", "subnetid": 97,
                      "protstatus": "dynamic", "subnet": "24", "note": "", "tenantos": 0,
                      "nullroute": {"active": False, "since": None, "locked": False}}
                     for ip, gw, mask in v4],
            "ipv6": [{"firstip": f"{net}2", "gw": f"{net}1", "netmask": f"{net}0",
                      "subnet": f"{net}/64", "subnetid": 49} for net in v6]}
        return ext_id

    def remove(self, ext_id: str) -> None:
        self.services = [s for s in self.services if s["id"] != ext_id]

    # ── answers ──────────────────────────────────────────────────────

    def answer(self, method: str, path: str, query: str, headers) -> tuple:
        self.sent.append(SimpleNamespace(
            method=method, path=path, query=query, headers=dict(headers)))
        call = path.removeprefix("/v1")
        if len(self.sent) in self.limits:
            extra = {"Retry-After": self.retry_after} if self.retry_after else {}
            return 429, extra, {"error": "This function was used too often"}
        if call in self.answers:
            return self.answers[call]
        if call == f"/kvmserver/packet/{FR5}":
            return 200, {}, {"id": FR5, "location": "eq7", "locationname": "Equinix FR5",
                             "city": "Frankfurt am Main", "country": "Deutschland"}
        if call == f"/dedicated/packet/{FR5}":
            return 200, {}, {"data": {"location": "eq7", "locationname": "Equinix FR5",
                                      "city": "Frankfurt am Main"}, "optionsram": []}
        if headers.get("Authorization") != f"Bearer {self.key}":
            return 401, {}, {"error": "Invalid session"}
        if method != "GET":
            return 403, {}, {"error": "This key is read-only"}
        if call == "/service/list":
            return 200, {}, self.services
        found = re.fullmatch(r"/service/([^/]+)(/ip)?", call)
        service = found and next(
            (s for s in self.services if s["id"] == found.group(1)), None)
        if not service:
            return 404, {}, {"error": "This resource could not be found"}
        if found.group(2):
            return 200, {}, self.ips[service["id"]]
        return 200, {}, {"display": {"backup": True, "novnc": True, "logindata": True},
                         "product": self.products[service["id"]],
                         "service": service, "maintenance": []}

    # ── behind the client ────────────────────────────────────────────

    def __call__(self, adapter, request, **kw):
        parts = urlsplit(request.url)
        got = self.answer(request.method, unquote(parts.path), parts.query, request.headers)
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

    def asked(self) -> set[str]:
        """The services something was asked about."""
        return {m.group(1) for s in self.sent
                if (m := re.fullmatch(r"/v1/service/([^/]+)(/.*)?", s.path))} - {"list"}


def account(**kw) -> FakeDatalix:
    """Five KVM servers, two dedicated ones and two services that are neither."""
    fake = FakeDatalix(**kw)
    fake.web = fake.add("web-01", v4=[("203.0.113.10", *SHARED)], v6=["2001:db8:10:1::"])
    fake.db = fake.add("db-01", v4=[("203.0.113.11", *SHARED)], v6=["2001:db8:10:2::"],
                       cores=8, memory=32768, disk=204800)
    # The API escapes names, and writes "null" for a service without one.
    fake.mail = fake.add("Mail &amp; Groupware", v4=[
        ("203.0.113.12", *SHARED), ("198.51.100.18", "198.51.100.17", "255.255.255.248")])
    fake.stopped = fake.add("null", status="stopped", hostname="staging.example.net",
                            v4=[("203.0.113.13", *SHARED)])
    fake.expired = fake.add("old-shop", status="stopped", days=-4,
                            v4=[("203.0.113.14", *SHARED)])
    fake.root1 = fake.add("root-01", "Dedicated Server", cores=32, memory=131072, disk=0,
                          hostname="root-01.example.net", v4=[("203.0.113.50", *SHARED)],
                          v6=["2001:db8:20:1::"])
    fake.root2 = fake.add("root-02", "Dedicated Server", cores=16, memory=65536, disk=0,
                          v4=[("203.0.113.51", *SHARED)])
    fake.servers = [s["id"] for s in fake.services]
    fake.game = fake.add("minecraft", "Gameserver")
    fake.add("site", "Webspace")
    return fake
