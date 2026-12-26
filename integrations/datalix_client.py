"""Datalix API client. It can only read: :func:`allowed` lets nothing leave
but a GET of one of :data:`PATHS`.

Written from the API description Datalix publishes, not from a real account.
The host is fixed, so a source can't send its key anywhere else. The key goes
in the ``Authorization`` header, never in the address (the API would also take
``?token=``).

:meth:`DatalixClient.read` returns every chosen server or raises: an answer
that is half there must not look like servers that are gone. The answer about a
service holds its root password; :func:`parse` drops that before anything else
sees it.
"""
from __future__ import annotations

import html
import ipaddress
import re
import time
from collections import deque

import requests

from core.redaction import redact_secrets
from core.ssrf import SafeSession, SSRFError
from core.storable import loads

from .datalix_diagnostics import CallLog
from .virt_client import VirtAPIError, not_from, refuse_redirect

HOST = "backend.datalix.de"
PORT = 443
BASE = f"https://{HOST}/v1"

LIST = "/service/list"
SERVICE = "/service/{id}"
IPS = "/service/{id}/ip"
#: Per kind of server: the package it was ordered as, which names the data center.
PACKETS = {"kvm": "/kvmserver/packet/{id}", "dedicated": "/dedicated/packet/{id}"}

#: Everything this client may ask for, as GET. A GET is not harmless by itself
#: at Datalix: ``novncdata`` and ``websockettoken`` open a console,
#: ``plesklogin`` signs in, ``file/unzip`` writes, ``backup/{id}/files`` opens a
#: backup. Look a path up in the API description before it goes on this list.
PATHS = frozenset({LIST, SERVICE, IPS, *PACKETS.values()})

#: Documented: 30 requests a minute on each of these calls. Four of them
#: together also stay under the 240 a minute an account has in all.
PER_MINUTE = 28
WINDOW = 60
#: No Retry-After is documented.
LIMIT_WAIT = 60
MAX_WAIT = 300
MAX_WAITS = 5
REQUEST_TIMEOUT = 30
MAX_BYTES = 8 * 1024 * 1024
#: Seconds for a background run, and for a connection test inside a request.
RUN_BUDGET = 55 * 60
TEST_BUDGET = 30

_KEY = re.compile(r"[\x21-\x7e]+")
_MAC = re.compile(r"(?i)[0-9a-f]{2}(?::[0-9a-f]{2}){5}")
_ID = re.compile(r"[A-Za-z0-9-]{1,64}")
#: Fields that are dropped as an answer is parsed, wherever they are in it.
_SECRET = re.compile(
    r"(?i)pass|secret|token|ticket|credential|login|console|vnc|private|signature"
    r"|keys?$|^user(name)?$|^pin$|pin$|^auth")


class _Hidden:
    """Stands where a secret was. Says that there was one, not what."""

    def __repr__(self) -> str:
        return "(not read)"


HIDDEN = _Hidden()


def allowed(method: str, template: str, ext_id: str = "") -> str:
    """The path of a request this client may send; raises for any other."""
    if method != "GET" or template not in PATHS:
        raise ValueError(f"Danbyte never sends {method} {template} to Datalix.")
    if ("{id}" in template) != bool(ext_id) or (ext_id and not _ID.fullmatch(ext_id)):
        raise ValueError("Not an id of a Datalix service.")
    return template.replace("{id}", ext_id)


def parse(raw: bytes):
    """An answer without its secrets: they are gone before it is an object."""
    return loads(raw, object_pairs_hook=lambda pairs: {
        k: HIDDEN if v not in (None, "") and _SECRET.search(k) else v for k, v in pairs})


def valid_key(key) -> bool:
    """A key that can go in a header."""
    return isinstance(key, str) and bool(_KEY.fullmatch(key))


# ─── Reading the answers ─────────────────────────────────────────────────────


def _text(value, limit: int = 255) -> str:
    """A label: the API escapes names as HTML and writes "null" for none."""
    if not isinstance(value, str | int | float) or isinstance(value, bool):
        return ""
    text = " ".join(html.unescape(str(value)).split())[:limit].strip()
    return "" if text.casefold() == "null" else text


def _number(value) -> int:
    """Numbers come as numbers or as text."""
    try:
        return max(int(float(value)), 0) if not isinstance(value, bool) else 0
    except (TypeError, ValueError, OverflowError):
        return 0


def _part(data, key: str) -> dict:
    found = data.get(key) if isinstance(data, dict) else None
    if not isinstance(found, dict):
        raise not_from("Datalix")
    return found


def _rows(value) -> list[dict]:
    """The objects of a list. PHP writes a list with gaps as an object."""
    if value is None:
        return []
    if isinstance(value, dict):
        value = list(value.values())
    if not isinstance(value, list) or any(not isinstance(r, dict) for r in value):
        raise not_from("Datalix")
    return value


def kind_of(product: str) -> str:
    """``kvm``, ``dedicated`` or "" for a service that is not a server."""
    name = product.casefold()
    return "kvm" if "kvm" in name else "dedicated" if "dedi" in name else ""


def service_row(row: dict) -> dict:
    ext_id = row.get("id")
    if not isinstance(ext_id, str) or not _ID.fullmatch(ext_id) or not isinstance(
            row.get("productdisplay"), str):
        raise not_from("Datalix")
    return {
        "id": ext_id, "name": _text(row.get("name")), "product": _text(row["productdisplay"]),
        "kind": kind_of(row["productdisplay"]), "expires": _number(row.get("expire_at")),
        "gone": _number(row.get("deletedone")) > 0, "waiting": _number(row.get("preorder")) > 0,
    }


def _network(address, mask) -> ipaddress.IPv4Network | None:
    """The network an IPv4 address is in; None for a mask that can't be one."""
    try:
        net = ipaddress.ip_network(f"{address}/{mask}", strict=False)
    except ValueError:
        return None
    return net if net.version == 4 and net.prefixlen >= 16 else None


def addresses(data) -> dict:
    """``{"ips": [...], "prefixes": [{cidr, gateway}], "odd": [...]}``."""
    if not isinstance(data, dict) or "ipv4" not in data or "ipv6" not in data:
        raise not_from("Datalix")
    ips, prefixes, odd = [], {}, []

    def add(net, gateway) -> None:
        try:
            gw = ipaddress.ip_address(str(gateway))
        except ValueError:
            gw = None
        prefixes.setdefault(str(net), {
            "cidr": str(net), "gateway": str(gw) if gw is not None and gw in net else ""})

    for row in _rows(data["ipv4"]):
        try:
            ip = ipaddress.IPv4Address(str(row.get("ip")))
        except ValueError:
            odd.append(_text(row.get("ip"), 60) or "an IPv4 address")
            continue
        ips.append(str(ip))
        net = _network(ip, row.get("netmask"))
        if net is not None:
            add(net, row.get("gw"))
    for row in _rows(data["ipv6"]):
        try:
            net = ipaddress.IPv6Network(str(row.get("subnet")), strict=False)
        except ValueError:
            net = None
        if net is None or net.prefixlen < 32:
            odd.append(_text(row.get("subnet"), 60) or "an IPv6 subnet")
            continue
        add(net, row.get("gw"))
        try:
            first = ipaddress.IPv6Address(str(row.get("firstip")))
        except ValueError:
            continue
        if first in net:
            ips.append(str(first))
    return {"ips": list(dict.fromkeys(ips)), "prefixes": list(prefixes.values()), "odd": odd}


def _location(value) -> tuple[str, str]:
    """``(city, center)`` of "Cogent DC - Frankfurt am Main - Germany"."""
    parts = [p.strip() for p in _text(value).split(" - ") if p.strip()]
    if len(parts) >= 3:
        return parts[-2][:128], " - ".join(parts[:-2])[:128]
    return "", " - ".join(parts)[:128]


#: Kept from a service's answer as the provider's facts: text and numbers.
#: The rest is not looked at, a login least of all.
_FACT_TEXT = ("node", "cluster", "cputype", "ostype", "hostname", "location", "mitigation")
_FACT_NUMBERS = ("proxmoxid", "uplink", "maxuplink", "extradisk", "port")


def _facts(product: dict, service: dict) -> dict:
    out = {k: _text(product.get(k), 128) for k in _FACT_TEXT}
    out |= {k: _number(product.get(k)) for k in _FACT_NUMBERS}
    out = {k: v for k, v in out.items() if v}
    if out.get("port", 0) > 65535:
        del out["port"]
    if (expires := _number(service.get("expire_at"))):
        out["expires"] = expires
    if service.get("autorenew") is not None:
        out["autorenew"] = _number(service["autorenew"]) > 0
    return out


def server_row(service: dict, data, ip_data) -> dict:
    """One server, from the three answers about it."""
    product = _part(data, "product")
    mac = str(product.get("mac") or "").strip().lower()
    hostname = _text(product.get("customhostname")) or _text(product.get("hostname"))
    hostname = "" if hostname.startswith("#") else hostname
    city, center = _location(product.get("location"))
    label = "vserver" if service["kind"] == "kvm" else "dedicated"
    expired = bool(service["expires"]) and service["expires"] < time.time()
    status = _text(product.get("status"), 16).casefold()
    return {
        **service, "hostname": hostname,
        "name": service["name"] or hostname or f"{label}-{service['id'][:8]}",
        "facts": _facts(product, _part(data, "service")),
        "cores": _number(product.get("cores")),
        "memory_mb": _number(product.get("memory")), "disk_mb": _number(product.get("disk")),
        "mac": mac if _MAC.fullmatch(mac) else "",
        "status": "expired" if expired and status != "running" else status,
        "packet": _text(product.get("packet"), 64), "city": city, "center": center,
        "at_cluster": _text(product.get("cluster"), 128),
        "at_host": _text(product.get("node"), 128),
        **addresses(ip_data),
    }


# ─── The client ──────────────────────────────────────────────────────────────


class DatalixClient:
    """One pass over one account. ``patient`` waits out the request limit; a
    connection test reports it instead."""

    def __init__(self, source, *, patient: bool = False, log: CallLog | None = None):
        self.log = log or CallLog()
        self._key = (source.credentials or {}).get("secret") or ""
        self.patient = patient
        self._deadline = time.monotonic() + (RUN_BUDGET if patient else TEST_BUDGET)
        self._calls: dict[str, deque] = {}
        self._waits = 0
        self._places: dict[tuple, dict] = {}
        self._http = SafeSession()

    def __enter__(self) -> DatalixClient:
        return self

    def __exit__(self, *exc) -> None:
        self._http.close()

    # ── one call ─────────────────────────────────────────────────────

    def _sleep(self, seconds: float) -> None:
        time.sleep(seconds)

    def _wait(self, seconds: float) -> None:
        if time.monotonic() + seconds >= self._deadline:
            raise VirtAPIError("Reading the Datalix account took too long. Nothing was changed.")
        self._sleep(seconds)

    def _pace(self, template: str) -> None:
        calls = self._calls.setdefault(template, deque())
        now = time.monotonic()
        while calls and now - calls[0] >= WINDOW:
            calls.popleft()
        if self.patient and len(calls) >= PER_MINUTE:
            self._wait(WINDOW - (now - calls[0]))
            calls.popleft()
        calls.append(time.monotonic())

    def _send(self, method: str, template: str, ext_id: str = "") -> tuple[requests.Response, bytes]:
        path = allowed(method, template, ext_id)
        if not valid_key(self._key):
            raise VirtAPIError("This source has no usable API key. Enter it again.")
        late = VirtAPIError("Datalix did not answer in time.")
        stop = time.monotonic() + REQUEST_TIMEOUT
        try:
            resp = self._http.request(
                method, f"{BASE}{path}", timeout=REQUEST_TIMEOUT, stream=True,
                headers={"Authorization": f"Bearer {self._key}", "Accept": "application/json"})
            try:
                chunks, size = [], 0
                for chunk in resp.iter_content(64 * 1024):
                    size += len(chunk)
                    if size > MAX_BYTES:
                        raise VirtAPIError("Datalix sent an answer that is far too large.")
                    if time.monotonic() > stop:
                        raise late
                    chunks.append(chunk)
            finally:
                resp.close()
        except SSRFError as exc:
            raise VirtAPIError(str(exc)) from None
        except requests.exceptions.SSLError:
            raise VirtAPIError("Datalix' certificate could not be verified.") from None
        except requests.exceptions.Timeout:
            raise late from None
        except requests.RequestException:
            raise VirtAPIError(f"{HOST} could not be reached.") from None
        return resp, b"".join(chunks)

    def _said(self, raw: bytes) -> str:
        try:
            data = parse(raw)
        except ValueError:
            return ""
        text = _text(data.get("error"), 200) if isinstance(data, dict) else ""
        return f" Datalix says: {redact_secrets(text, self._key)}" if text else ""

    def get(self, template: str, ext_id: str = ""):
        """The decoded answer of one call."""
        allowed("GET", template, ext_id)
        while True:
            self._pace(template)
            began = time.monotonic()
            try:
                resp, raw = self._send("GET", template, ext_id)
            except VirtAPIError:
                self.log.call("GET", template, "no answer", time.monotonic() - began)
                raise
            self.log.call("GET", template, resp.status_code, time.monotonic() - began)
            if resp.status_code != 429:
                break
            told = resp.headers.get("Retry-After", "").strip()
            wait = int(told) if re.fullmatch(r"\d{1,6}", told) else LIMIT_WAIT
            self._waits += 1
            if not self.patient or wait > MAX_WAIT or self._waits > MAX_WAITS:
                raise VirtAPIError(
                    "Datalix' request limit is reached. Try again in a few minutes.")
            self._wait(max(wait, 1))
        self._waits = 0
        refuse_redirect(resp, "Datalix")
        status = resp.status_code
        if status == 401:
            raise VirtAPIError(f"Datalix refused the API key (401).{self._said(raw)}")
        if status == 403:
            raise VirtAPIError(
                f"The API key may not read {template} (403).{self._said(raw)}")
        if status != 200:
            raise VirtAPIError(
                f"Datalix answered HTTP {status} for {template}.{self._said(raw)}")
        try:
            data = parse(raw)
        except ValueError:
            self.log.note("not_json")
            raise not_from("Datalix") from None
        self.log.answer(template, data)
        return data

    # ── the account ──────────────────────────────────────────────────

    def services(self) -> list[dict]:
        """Every service of the account that still exists, whatever it is.
        One call, that asks nothing about any single service."""
        data = self.get(LIST)
        if not isinstance(data, list):
            raise not_from("Datalix")
        found = {r["id"]: r for r in (service_row(r) for r in _rows(data)) if not r["gone"]}
        return list(found.values())

    def place(self, kind: str, packet: str) -> dict:
        """``{"city", "center"}`` of a package, blank when Datalix does not
        say: a package that is no longer sold may not answer."""
        if not _ID.fullmatch(packet):
            return {"city": "", "center": ""}
        if (kind, packet) not in self._places:
            try:
                data = self.get(PACKETS[kind], packet)
            except VirtAPIError:
                data = {}
            if isinstance(data, dict) and isinstance(data.get("data"), dict):
                data = data["data"]
            data = data if isinstance(data, dict) else {}
            self._places[kind, packet] = {
                "city": _text(data.get("city"), 128), "center": _text(data.get("locationname"), 128)}
        return self._places[kind, packet]

    def read(self, chosen, progress=None) -> tuple[list[dict], list[dict]]:
        """``(every service, the servers among those chosen)``. All of it, or
        an error. Nothing is asked about a service that is not chosen.
        ``progress`` is told how many of them are read."""
        listed, servers = self.services(), []
        wanted = [s for s in listed
                  if s["id"] in chosen and s["kind"] and not s["waiting"]]
        for service in wanted:
            if progress is not None:
                progress(len(servers) + 1, len(wanted))
            try:
                row = server_row(service, self.get(SERVICE, service["id"]),
                                 self.get(IPS, service["id"]))
            except VirtAPIError as exc:
                name = service["name"] or service["id"]
                raise VirtAPIError(f"{name}: {exc} Nothing was changed.") from None
            if not row["city"]:  # the package says where it is sold
                row.update({k: v for k, v in self.place(
                    row["kind"], row["packet"]).items() if v})
            servers.append(row)
        return listed, servers
