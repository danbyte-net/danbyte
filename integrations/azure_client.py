"""Azure client. It can only read: :func:`allowed` lets nothing leave but the
calls in :data:`CALLS`, and a Resource Graph query only with one of the texts
in :data:`QUERIES`, or that of :func:`zone_query`. The sign-in is
:mod:`core.entra`.

Written from Microsoft's documentation, and tried on one small real subscription.

The host is fixed, so a source can't send its sign-in anywhere else. The
queries name the fields they want: what a virtual machine's ``osProfile``
holds (the administrator's name, start-up data) is never asked for.

:meth:`AzureClient.read` returns everything in the chosen subscriptions or
raises. Resource Graph gives **no sign** when the application can read only some
of the subscriptions, so whether all of them can be seen is asked before and
after. An answer that is half there must not look like machines that are gone.
"""
from __future__ import annotations

import ipaddress
import re
import time
import uuid
from urllib.parse import parse_qsl, quote, urlsplit

import requests
from django.core.cache import cache

from core import entra
from core.ssrf import SafeSession, SSRFError
from core.storable import loads

from .azure_diagnostics import CallLog
from .azure_regions import region_name
from .virt_client import VirtAPIError, refuse_redirect

HOST = "management.azure.com"
PORT = 443
BASE = f"https://{HOST}"
SCOPE = f"{BASE}/.default"

GRAPH = "/providers/Microsoft.ResourceGraph/resources"
SUBSCRIPTIONS = "/subscriptions"
SIZES = "/subscriptions/{id}/providers/Microsoft.Compute/skus"
PUBLIC_ZONES = "/subscriptions/{id}/providers/Microsoft.Network/dnszones"
#: Resource Graph doesn't have the records of public zones.
PUBLIC_RECORDS = ("/subscriptions/{id}/resourceGroups/{group}/providers/Microsoft.Network"
                  "/dnsZones/{zone}/recordsets")

#: Everything this client may send, with the version of each call. The POST is
#: a query: Resource Graph has no other use for one and can't change anything.
CALLS = {
    ("POST", GRAPH): "2024-04-01",
    ("GET", SUBSCRIPTIONS): "2022-12-01",
    ("GET", SIZES): "2021-07-01",
    ("GET", PUBLIC_ZONES): "2018-05-01",
    ("GET", PUBLIC_RECORDS): "2018-05-01",
}

_NETWORK_RESOURCES = "resources | where type =~ 'microsoft.network/"
_PRIVATE_ZONE = "microsoft.network/privatednszones"
#: How this table spells ``ttl`` isn't documented, so both are asked for.
_RECORD_COLUMNS = (
    " | project id=tolower(id), type=tolower(type), records=properties.records,"
    " ttl=tostring(properties.ttl), ttlToo=tostring(properties.TTL),"
    " network=tostring(properties.virtualNetworkId) | order by id asc")
#: One query per kind. Sorted by id, so that paging works; ``tostring`` because
#: an answer whose columns are all dynamic can't be paged.
QUERIES = {
    "subscriptions": (
        "resourcecontainers | where type =~ 'microsoft.resources/subscriptions'"
        " | project id=tolower(id), name, subscriptionId | order by id asc"),
    "networks": (
        f"{_NETWORK_RESOURCES}virtualnetworks'"
        " | project id=tolower(id), name, location, subscriptionId, resourceGroup,"
        " guid=tostring(properties.resourceGuid), spaces=properties.addressSpace.addressPrefixes, subnets=properties.subnets,"
        " peerings=properties.virtualNetworkPeerings | order by id asc"),
    "machines": (
        "resources | where type =~ 'microsoft.compute/virtualmachines'"
        " | project id=tolower(id), name, location, subscriptionId, resourceGroup, tags,"
        " vmId=tostring(properties.vmId), size=tostring(properties.hardwareProfile.vmSize),"
        " power=tostring(properties.extended.instanceView.powerState.code),"
        " osName=tostring(properties.extended.instanceView.osName),"
        " osVersion=tostring(properties.extended.instanceView.osVersion),"
        " osType=tostring(properties.storageProfile.osDisk.osType),"
        " image=properties.storageProfile.imageReference,"
        " osDisk=properties.storageProfile.osDisk, dataDisks=properties.storageProfile.dataDisks,"
        " cards=properties.networkProfile.networkInterfaces,"
        " scaleSet=tostring(properties.virtualMachineScaleSet.id) | order by id asc"),
    "cards": (
        f"{_NETWORK_RESOURCES}networkinterfaces' and isnotempty(properties.virtualMachine.id)"
        " | project id=tolower(id), name, mac=tostring(properties.macAddress),"
        " configs=properties.ipConfigurations | order by id asc"),
    "addresses": (
        f"{_NETWORK_RESOURCES}publicipaddresses'"
        " | project id=tolower(id), name, location, subscriptionId, resourceGroup,"
        " address=tostring(properties.ipAddress), fqdn=tostring(properties.dnsSettings.fqdn)"
        " | order by id asc"),
    "disks": (
        "resources | where type =~ 'microsoft.compute/disks' and isnotempty(managedBy)"
        " | project id=tolower(id), size=toint(properties.diskSizeGB), sku=tostring(sku.name)"
        " | order by id asc"),
    "scale sets": (
        "resources | where type =~ 'microsoft.compute/virtualmachinescalesets'"
        " | project id=tolower(id), name | order by id asc"),
    "private DNS zones": (
        f"resources | where type =~ '{_PRIVATE_ZONE}'"
        " | project id=tolower(id), name, subscriptionId, resourceGroup,"
        " sets=toint(properties.numberOfRecordSets) | order by id asc"),
    "DNS zone links": (
        f"resources | where type =~ '{_PRIVATE_ZONE}/virtualnetworklinks'"
        " | project id=tolower(id), network=tostring(properties.virtualNetwork.id),"
        " registration=tostring(properties.registrationEnabled) | order by id asc"),
    # What is compared, and the SOA record: it says that a zone was read.
    "private DNS records": (
        f"dnsresources | where type in~ ('{_PRIVATE_ZONE}/a', '{_PRIVATE_ZONE}/aaaa',"
        f" '{_PRIVATE_ZONE}/ptr', '{_PRIVATE_ZONE}/soa')" + _RECORD_COLUMNS),
}
#: Record sets of one zone that are shown live, and of a page otherwise.
LIVE = 500

PAGE = 1000
#: Microsoft recommends fewer than 300 subscriptions a query.
GROUP = 100
#: Rows of one kind. More than this is not read at all, and says so.
MAX_ROWS = 100_000
#: Times a kind is read again when it changed while its pages were read.
TRIES = 3
MAX_WAIT = 300
MAX_WAITS = 5
#: When a 429 doesn't say how long. The documented window is 5 seconds.
LIMIT_WAIT = 10
REQUEST_TIMEOUT = 60
MAX_BYTES = 32 * 1024 * 1024
#: Seconds for a background run, and for a connection test inside a request.
RUN_BUDGET = 50 * 60
TEST_BUDGET = 25
SIZES_KEPT = 24 * 3600

_GUID = re.compile(r"[0-9a-f]{8}(-[0-9a-f]{4}){3}-[0-9a-f]{12}")
_REGION = re.compile(r"[a-z0-9-]{1,64}")
#: A resource group: letters, digits and ``_ - . ( )``, no dot at the end.
_GROUP = re.compile(r"[\w.()-]{0,89}[\w()-]")
#: A label may be ``0/25``: a reverse zone for part of a /24.
_LABEL = r"[a-z0-9_-]{1,63}(?:/[0-9]{1,3})?"
_ZONE = re.compile(rf"{_LABEL}(?:\.{_LABEL})*")
_PRIVATE_ID = re.compile(
    r"/subscriptions/[0-9a-f-]{36}/resourcegroups/[\w.()-]{1,90}/providers/"
    rf"{re.escape(_PRIVATE_ZONE)}/{_LABEL}(?:\.{_LABEL})*")
_SECRET = re.compile(r"[\x21-\x7e]+")
_PAUSE = re.compile(r"(\d{1,2}):(\d\d):(\d\d)(?:\.\d+)?")

ROLE_HINT = ("Give the application the role Reader on the subscription itself. "
             "A new role can take 10 minutes to work.")


def not_azure() -> VirtAPIError:
    """An answer of another form: a proxy in between, or an API that changed."""
    return VirtAPIError(
        "The answer isn't from the Azure API. Check whether a proxy answers instead.")


def guid(value) -> str:
    """``value`` as an id in Azure's form, or ``""``."""
    text = str(value or "").strip().lower()
    return text if _GUID.fullmatch(text) else ""


def valid_secret(value) -> bool:
    return isinstance(value, str) and bool(_SECRET.fullmatch(value))


def zone_query(zone_id: str) -> str:
    """The query for every record of one private zone."""
    if not _PRIVATE_ID.fullmatch(zone_id):
        raise ValueError("Not the id of a private DNS zone.")
    return f"dnsresources | where id startswith '{zone_id}/'{_RECORD_COLUMNS}"


def _known(query) -> bool:
    if query in QUERIES.values():
        return True
    parts = query.split("'") if isinstance(query, str) else []
    zone_id = parts[1].removesuffix("/") if len(parts) == 3 else ""
    return bool(_PRIVATE_ID.fullmatch(zone_id)) and query == zone_query(zone_id)


def allowed(method: str, template: str, subscription: str = "", body: dict | None = None,
            *, group: str = "", zone: str = "") -> str:
    """The path of a request this client may send; raises for any other."""
    if (method, template) not in CALLS:
        raise ValueError(f"Danbyte never sends {method} {template} to Azure.")
    if ("{id}" in template) != bool(subscription) or (
            subscription and not _GUID.fullmatch(subscription)):
        raise ValueError("Not the id of a subscription.")
    for key, value, form in (("{group}", group, _GROUP), ("{zone}", zone, _ZONE)):
        if (key in template) != bool(value) or (value and not form.fullmatch(value)):
            raise ValueError("Not the name of a DNS zone in a resource group.")
    if (method == "POST") != (body is not None):
        raise ValueError("Only a query has a body.")
    if body is not None and (set(body) != {"query", "subscriptions", "options"}
                             or not _known(body["query"])):
        raise ValueError("Not one of Danbyte's queries.")
    return template.replace("{id}", subscription).replace(
        "{group}", quote(group, safe="()")).replace("{zone}", quote(zone, safe=""))


# ─── Reading the answers ─────────────────────────────────────────────────────


def _text(value, limit: int = 255) -> str:
    if not isinstance(value, str | int | float) or isinstance(value, bool):
        return ""
    return " ".join(str(value).split())[:limit].strip()


def _number(value) -> float:
    if isinstance(value, bool):
        return 0
    try:
        number = float(value)
    except (TypeError, ValueError):
        return 0
    return number if 0 <= number < 1e9 else 0


def _part(row, key: str) -> dict:
    found = row.get(key) if isinstance(row, dict) else None
    return found if isinstance(found, dict) else {}


def _list(row, key: str) -> list:
    """A list in an answer. Missing is empty; anything else isn't Azure's."""
    found = row.get(key) if isinstance(row, dict) else None
    if found is None:
        return []
    if not isinstance(found, list):
        raise not_azure()
    return found


def _id(value) -> str:
    """A resource's id. Azure doesn't keep to one case in them."""
    return value.strip().lower() if isinstance(value, str) else ""


def key_of(resource_id: str) -> str:
    """A short key for a resource: its id can have more than 255 characters.
    The subscription stays readable in front."""
    parts = resource_id.split("/")
    subscription = parts[2] if len(parts) > 2 and parts[1] == "subscriptions" else ""
    return f"{subscription}/{uuid.uuid5(uuid.NAMESPACE_URL, resource_id)}"


def _range(value) -> str:
    try:
        return str(ipaddress.ip_network(_text(value, 64)))
    except ValueError:
        return ""


def _where(row: dict) -> dict:
    subscription = guid(row.get("subscriptionId"))
    if not subscription or not _text(row.get("name")):
        raise not_azure()
    return {"id": row["id"], "name": _text(row["name"]), "subscription": subscription,
            "region": _text(row.get("location"), 64).lower().replace(" ", ""),
            "group": _text(row.get("resourceGroup"), 90)}


def network_row(row: dict) -> dict:
    """``ranges`` are ``{key, cidr, subnet}``: those without a subnet are the
    address space."""
    ranges, odd = [], []

    def add(subnet: str, value) -> None:
        cidr = _range(value)
        if not cidr:
            odd.append(_text(value, 64) or "an empty range")
            return
        item = {"key": f"{subnet.lower()}|{cidr}", "cidr": cidr, "subnet": subnet}
        if item not in ranges:
            ranges.append(item)

    for space in _list(row, "spaces"):
        add("", space)
    for subnet in _list(row, "subnets"):
        name, inner = _text(_part({"s": subnet}, "s").get("name"), 80), _part(subnet, "properties")
        if not name:
            raise not_azure()
        # One range is in the one field, several are in the other.
        for value in _list(inner, "addressPrefixes") or [inner.get("addressPrefix")]:
            add(name, value)
    peers = [_id(_part(_part(p, "properties"), "remoteVirtualNetwork").get("id"))
             for p in _list(row, "peerings")
             if _part(p, "properties").get("peeringState") == "Connected"]
    own = guid(row.get("guid"))
    return {**_where(row), "key": key_of(row["id"]), "dns_key": key_of(own) if own else "",
            "ranges": ranges, "odd": odd,
            "peers": sorted(p.rsplit("/", 1)[-1] for p in peers if p)}


def machine_row(row: dict) -> dict:
    where = _where(row)
    disks = []
    os_disk = _part(row, "osDisk")
    for key, disk in [("os", os_disk), *(
            (f"lun{int(_number(_part({'d': d}, 'd').get('lun')))}", d)
            for d in _list(row, "dataDisks"))]:
        if isinstance(disk, dict) and disk:
            disks.append({"key": key, "name": _text(disk.get("name")) or key,
                          "id": _id(_part(disk, "managedDisk").get("id")),
                          "size": int(_number(disk.get("diskSizeGB"))), "sku": ""})
    image = _part(row, "image")
    product = " ".join(filter(None, (
        _text(row.get("osName"), 100), _text(row.get("osVersion"), 60))))
    tags = {_text(k, 128): _text(v) for k, v in list(_part(row, "tags").items())[:50]}
    power = _text(row.get("power"), 64).rpartition("/")[2].lower()[:16]
    cards = sorted(
        (c for c in _list(row, "cards") if isinstance(c, dict)),
        key=lambda c: _part(c, "properties").get("primary") is not True)
    return {
        **where, "key": guid(row.get("vmId")) or key_of(row["id"])[-36:],
        "size": _text(row.get("size"), 64), "power": power,
        "os": product or _text(row.get("osType"), 32), "os_named": bool(product),
        "os_type": _text(row.get("osType"), 32), "os_disk": _text(os_disk.get("name")),
        "image": " ".join(filter(None, (
            _text(image.get("offer"), 80), _text(image.get("sku"), 80)))),
        "tags": {k: v for k, v in tags.items() if k},
        "disks": disks, "cards": [_id(c.get("id")) for c in cards],
        "in_scale_set": bool(_text(row.get("scaleSet"))),
    }


def card_row(row: dict) -> dict:
    """``ips`` are ``{key, ip, subnet, public, first}``; ``blocks`` counts the
    ranges a card holds, which are no single address."""
    mac = _text(row.get("mac"), 32).replace("-", ":").lower()
    ips, blocks = [], 0
    for config in _list(row, "configs"):
        inner = _part(config, "properties")
        address, public = _text(inner.get("privateIPAddress"), 64), _part(inner, "publicIPAddress")
        if not address:
            continue
        try:
            block = ipaddress.ip_network(address)
        except ValueError:
            raise not_azure() from None
        if block.num_addresses > 1:
            blocks += 1
            continue
        ips.append({
            "key": key_of(_id(config.get("id")) or f"{row['id']}/{address}")[-36:],
            "ip": str(block.network_address), "subnet": _id(_part(inner, "subnet").get("id")),
            "public": _id(public.get("id")), "first": inner.get("primary") is True})
    ips.sort(key=lambda i: not i["first"])
    return {"id": row["id"], "name": _text(row.get("name"), 64) or "nic",
            "mac": mac if re.fullmatch(r"[0-9a-f]{2}(:[0-9a-f]{2}){5}", mac) else "",
            "ips": ips, "blocks": blocks}


def address_row(row: dict) -> dict | None:
    """A public address, or None for one that has no address at the moment."""
    address = _text(row.get("address"), 64)
    if not address:
        return None
    try:
        ip = str(ipaddress.ip_address(address))
    except ValueError:
        raise not_azure() from None
    return {**_where(row), "key": key_of(row["id"]), "ip": ip,
            "fqdn": _text(row.get("fqdn")).rstrip(".")}


def private_zone_row(row: dict) -> dict:
    where = _where(row)
    return {"id": where["id"], "name": where["name"].rstrip(".").lower(), "public": False,
            "subscription": where["subscription"], "links": [],
            "sets": int(_number(row.get("sets")))}


def public_zone_row(row: dict) -> dict | None:
    """A public zone from the list of a subscription. None for a private one
    of the time before these had a type of their own."""
    ext_id, name = _id(row.get("id")), _text(row.get("name")).rstrip(".").lower()
    parts, inner = ext_id.split("/"), _part(row, "properties")
    if len(parts) < 9 or parts[7] != "dnszones" or not guid(parts[2]) or not name:
        raise not_azure()
    if _text(inner.get("zoneType")).lower() == "private":
        return None
    return {"id": ext_id, "name": name, "public": True, "subscription": parts[2], "links": [],
            "sets": int(_number(inner.get("numberOfRecordSets")))}


#: Per type the name of its list in a public zone, then the fields of one
#: value. In a private zone the list is always ``records``.
_RECORDS = {
    "A": ("ARecords", "ipv4Address"), "AAAA": ("AAAARecords", "ipv6Address"),
    "PTR": ("PTRRecords", "ptrdname"), "CNAME": ("CNAMERecord", "cname"),
    "MX": ("MXRecords", "preference", "exchange"), "NS": ("NSRecords", "nsdname"),
    "SRV": ("SRVRecords", "priority", "weight", "port", "target"),
    "CAA": ("caaRecords", "flags", "tag", "value"), "SOA": ("SOARecord", "host"),
    "TXT": ("TXTRecords", "value"),
}


def _values(rtype: str, found) -> list[str]:
    """The values of a record set, each as one text."""
    # CNAME and SOA have one value, without a list around it in a public zone.
    items = [found] if isinstance(found, dict) else _list({"v": found}, "v")
    if rtype not in _RECORDS:
        return []
    out = []
    for item in items:
        if not isinstance(item, dict):
            raise not_azure()
        if rtype == "TXT":  # in parts of up to 255 characters
            out.append(_text("".join(p for p in _list(item, "value") if isinstance(p, str)), 4096))
            continue
        value = " ".join(_text(item.get(k)) for k in _RECORDS[rtype][1:]).strip()
        out.append(value if rtype == "CAA" else value.rstrip("."))
    if rtype in ("A", "AAAA"):
        try:
            return [str(ipaddress.ip_address(v)) for v in out if v]
        except ValueError:
            raise not_azure() from None
    return [v for v in out if v]


def private_record_row(row: dict) -> tuple[str, dict]:
    """``(zone id, record set)``. The name comes from the id: what this table
    has as ``name`` isn't documented. ``network`` is the virtual network that
    registered the record by itself: its ``resourceGuid``, though the
    documentation shows its id."""
    ext_id, kind = _id(row.get("id")), _text(row.get("type"), 100).lower().rsplit("/", 1)[-1]
    zone_id, _, host = ext_id.rpartition(f"/{kind}/")
    if not kind or not host or f"/{_PRIVATE_ZONE}/" not in zone_id:
        raise not_azure()
    return zone_id, {
        "type": kind.upper(), "host": host, "values": _values(kind.upper(), row.get("records")),
        "ttl": _text(row.get("ttl"), 32) or _text(row.get("ttlToo"), 32), "alias": "",
        "network": _id(row.get("network"))}


def public_record_row(row: dict) -> dict:
    """``alias`` is the resource that the record points to instead of a value."""
    rtype = _text(row.get("type"), 100).rsplit("/", 1)[-1].upper()
    host, inner = _text(row.get("name")).lower(), _part(row, "properties")
    if not rtype or not host:
        raise not_azure()
    alias = _id(_part(inner, "targetResource").get("id"))
    return {"type": rtype, "host": host,
            "values": _values(rtype, inner.get(_RECORDS.get(rtype, ("",))[0])),
            "ttl": _text(inner.get("TTL"), 32), "alias": alias.rsplit("/", 1)[-1][:255],
            "network": ""}


# ─── The client ──────────────────────────────────────────────────────────────


class AzureClient:
    """One pass over the chosen subscriptions. ``patient`` waits out the request
    limit; a connection test reports it instead."""

    def __init__(self, source, *, patient: bool = False, log: CallLog | None = None):
        stored = source.credentials or {}
        self.log = log or CallLog()
        self._secret = stored.get("secret") or ""
        self._app = entra.App(
            guid(stored.get("directory_id")), guid(stored.get("client_id")), self._secret,
            SCOPE, "Azure")
        self.patient = patient
        self._deadline = time.monotonic() + (RUN_BUDGET if patient else TEST_BUDGET)
        self._waits = 0
        self._http = SafeSession()

    def __enter__(self) -> AzureClient:
        return self

    def __exit__(self, *exc) -> None:
        self._http.close()

    # ── one call ─────────────────────────────────────────────────────

    def _sleep(self, seconds: float) -> None:
        time.sleep(seconds)

    def _wait(self, seconds: float) -> None:
        if time.monotonic() + seconds >= self._deadline:
            raise VirtAPIError("Reading Azure took too long. Nothing was changed.")
        self._sleep(seconds)

    def sign_in(self, *, renew: bool = False) -> str:
        app = self._app
        if not (app.directory_id and app.client_id and valid_secret(self._secret)):
            raise VirtAPIError("The sign-in of this source isn't complete. Enter it again.")
        try:
            return app.token(renew=renew)
        except entra.EntraError as exc:
            why = exc.reason or entra.scrub(str(exc), self._secret)
            raise VirtAPIError(f"Signing in to Microsoft failed. {why}") from None

    def _send(self, method: str, template: str, subscription: str = "", *, params=(),
              body: dict | None = None, renew: bool = False,
              **names) -> tuple[requests.Response, bytes]:
        path = allowed(method, template, subscription, body, **names)
        token = self.sign_in(renew=renew)
        if time.monotonic() >= self._deadline:
            raise VirtAPIError("Reading Azure took too long. Nothing was changed.")
        timeout = REQUEST_TIMEOUT if self.patient else TEST_BUDGET
        late, stop = VirtAPIError("Azure did not answer in time."), time.monotonic() + timeout
        try:
            resp = self._http.request(
                method, f"{BASE}{path}", timeout=timeout, stream=True, json=body,
                params=[("api-version", CALLS[method, template]), *params],
                headers={"Authorization": f"Bearer {token}", "Accept": "application/json"})
            try:
                chunks, size = [], 0
                for chunk in resp.iter_content(64 * 1024):
                    size += len(chunk)
                    if size > MAX_BYTES:
                        raise VirtAPIError("Azure sent an answer that is far too large.")
                    if time.monotonic() > stop:
                        raise late
                    chunks.append(chunk)
            finally:
                resp.close()
        except SSRFError as exc:
            raise VirtAPIError(str(exc)) from None
        except requests.exceptions.SSLError:
            raise VirtAPIError("Azure's certificate could not be verified.") from None
        except requests.exceptions.Timeout:
            raise late from None
        except requests.RequestException:
            raise VirtAPIError(f"{HOST} could not be reached.") from None
        return resp, b"".join(chunks)

    def _said(self, raw: bytes) -> str:
        try:
            error = _part(loads(raw), "error")
        except ValueError:
            return ""
        text = ": ".join(filter(None, (_text(error.get("code"), 80),
                                       _text(error.get("message"), 300))))
        return f" Azure says: {entra.scrub(text, self._secret)}" if text else ""

    def _pause(self, resp) -> int:
        """Seconds until the next query may be sent, as Azure puts it."""
        told = resp.headers.get("Retry-After", "").strip()
        if re.fullmatch(r"\d{1,6}", told):
            return int(told)
        reset = _PAUSE.fullmatch(resp.headers.get("x-ms-user-quota-resets-after", "").strip())
        if reset:
            hours, minutes, seconds = map(int, reset.groups())
            return hours * 3600 + minutes * 60 + seconds + 1
        return LIMIT_WAIT

    def call(self, name: str, method: str, template: str, subscription: str = "", *,
             params=(), body: dict | None = None, **names) -> dict:
        """The decoded answer of one call. ``name`` is what the log calls it,
        ``names`` are the group and zone in the address."""
        allowed(method, template, subscription, body, **names)
        renew = False
        while True:
            began = time.monotonic()
            try:
                resp, raw = self._send(
                    method, template, subscription, params=params, body=body, renew=renew,
                    **names)
            except VirtAPIError:
                self.log.call(method, name, "no answer", time.monotonic() - began)
                raise
            self.log.call(method, name, resp.status_code, time.monotonic() - began)
            if resp.status_code == 401 and not renew:
                renew = True  # the kept token may be from before the role
                continue
            if resp.status_code != 429:
                break
            wait = self._pause(resp)
            self._waits += 1
            if not self.patient or wait > MAX_WAIT or self._waits > MAX_WAITS:
                raise VirtAPIError("Azure's request limit is reached. Try again in a few minutes.")
            self._wait(max(wait, 1))
        self._waits = 0
        refuse_redirect(resp, "Azure")
        if resp.status_code in (401, 403):
            raise VirtAPIError(
                f"The application may not read this ({resp.status_code}). {ROLE_HINT}"
                f"{self._said(raw)}")
        if resp.status_code != 200:
            raise VirtAPIError(f"Azure answered HTTP {resp.status_code}.{self._said(raw)}")
        try:
            data = loads(raw)
        except ValueError:
            data = None
        if not isinstance(data, dict):
            self.log.note("not_json")
            raise not_azure()
        self.log.answer(name, data)
        if self.patient and resp.headers.get("x-ms-user-quota-remaining", "").strip() == "0":
            self._wait(min(self._pause(resp), MAX_WAIT))
        return data

    def _list_all(self, name: str, template: str, subscription: str = "", params=(), **names):
        """The rows of a GET that is answered in pages."""
        seen = set()
        while True:
            data = self.call(name, "GET", template, subscription, params=params, **names)
            if not isinstance(data.get("value"), list):
                raise not_azure()
            yield from (r for r in data["value"] if isinstance(r, dict))
            link = data.get("nextLink")
            if not link:
                return
            # Only its parameters are used: the address stays ours.
            parts = urlsplit(link) if isinstance(link, str) else None
            if parts is None or parts.hostname != HOST or link in seen or len(seen) > 200:
                raise not_azure()
            seen.add(link)
            params = [(k, v) for k, v in parse_qsl(parts.query) if k.lower() != "api-version"]

    # ── Resource Graph ───────────────────────────────────────────────

    def _pages(self, kind: str, subscriptions: list[str]) -> list[dict] | None:
        """All rows of one kind, or None when they changed meanwhile."""
        rows, totals, tokens, got, token = {}, set(), set(), 0, ""
        while True:
            options = {"resultFormat": "objectArray", "$top": PAGE}
            if token:
                options["$skipToken"] = token
            data = self.call(kind, "POST", GRAPH, body={
                "query": QUERIES[kind], "subscriptions": subscriptions, "options": options})
            page, total = data.get("data"), data.get("totalRecords")
            if (not isinstance(page, list) or not isinstance(total, int)
                    or any(not isinstance(r, dict) or not _id(r.get("id")) for r in page)):
                raise not_azure()
            if total > MAX_ROWS:
                raise VirtAPIError(
                    f"The chosen subscriptions have {total} {kind}. Danbyte reads up to "
                    f"{MAX_ROWS} with one source. Choose fewer. Nothing was changed.")
            got += len(page)
            totals.add(total)
            if len(totals) > 1:
                return None  # it is changing: no use in reading on
            rows |= {_id(r["id"]): {**r, "id": _id(r["id"])} for r in page}
            token = data.get("$skipToken") or ""
            if not token:
                break
            if not isinstance(token, str) or token in tokens or not page or got > MAX_ROWS:
                raise not_azure()
            tokens.add(token)
        # Something that came or went between two pages moves the rest along,
        # and a row can fall through. One total and no row twice says it didn't.
        whole = len(rows) == got == total
        return list(rows.values()) if whole else None

    def query(self, kind: str, subscriptions) -> list[dict]:
        """Every row of one kind in ``subscriptions``, or an error."""
        chosen, out = sorted(subscriptions), []
        for start in range(0, len(chosen), GROUP):
            for _try in range(TRIES):
                rows = self._pages(kind, chosen[start:start + GROUP])
                if rows is not None:
                    break
            else:
                raise VirtAPIError(
                    f"Azure's answer about {kind} wasn't complete. Nothing was changed.")
            out += rows
        return out

    # ── what the sync asks ───────────────────────────────────────────

    def subscriptions(self) -> list[dict]:
        """``[{id, name, state}]`` of all that the application can see."""
        out = {}
        for row in self._list_all("subscriptions list", SUBSCRIPTIONS):
            ext_id = guid(row.get("subscriptionId"))
            if not ext_id:
                raise not_azure()
            out[ext_id] = {"id": ext_id, "name": _text(row.get("displayName")) or ext_id,
                           "state": _text(row.get("state"), 32)}
        return sorted(out.values(), key=lambda s: (s["name"].casefold(), s["id"]))

    def readable(self, subscriptions) -> set[str]:
        """Those of ``subscriptions`` whose resources can be read."""
        return {guid(r.get("subscriptionId")) for r in self.query("subscriptions", subscriptions)}

    def _check(self, subscriptions: dict[str, str]) -> None:
        lost = sorted(set(subscriptions) - self.readable(subscriptions))
        if lost:
            names = ", ".join(subscriptions[s] for s in lost[:5])
            more = f" and {len(lost) - 5} more" if len(lost) > 5 else ""
            raise VirtAPIError(
                f"Danbyte can't read {names}{more}. Nothing was changed. {ROLE_HINT}")

    def sizes(self, wanted: dict[str, set[str]], subscription_in: dict[str, str],
              warnings: list[str]) -> dict[tuple[str, str], tuple[int, int]]:
        """``{(region, size): (vCPUs, MB)}``. A region that doesn't answer only
        costs the numbers. Kept for a day, since they don't change."""
        out = {}
        for region, names in sorted(wanted.items()):
            keys = {n: f"azure-size:{region}:{n}".lower().replace(" ", "") for n in names if n}
            known = cache.get_many(list(keys.values()))
            out |= {(region, n): tuple(known[k]) for n, k in keys.items() if k in known}
            missing = {n for n, k in keys.items() if k not in known}
            if not missing or not _REGION.fullmatch(region):
                continue
            try:
                found = self._sizes_of(region, subscription_in[region])
            except VirtAPIError as exc:
                warnings.append(f"The sizes in {region_name(region)} couldn't be read, so new virtual "
                                f"machines there have no vCPUs and memory: {exc}")
                continue
            fresh = {n: found.get(n.lower(), (0, 0)) for n in missing}
            cache.set_many({keys[n]: v for n, v in fresh.items()}, SIZES_KEPT)
            out |= {(region, n): v for n, v in fresh.items()}
        return out

    def _sizes_of(self, region: str, subscription: str) -> dict[str, tuple[int, int]]:
        out = {}
        for row in self._list_all("sizes", SIZES, subscription, params=[
                ("$filter", f"location eq '{region}'")]):
            if row.get("resourceType") != "virtualMachines":
                continue
            has = {c.get("name"): c.get("value") for c in _list(row, "capabilities")
                   if isinstance(c, dict)}
            # A size can come with some of its vCPUs turned off.
            cpus = _number(has.get("vCPUsAvailable")) or _number(has.get("vCPUs"))
            out[_text(row.get("name"), 64).lower()] = (
                int(cpus), int(_number(has.get("MemoryGB")) * 1024))
        return out

    def read(self, chosen: dict[str, str], progress=None) -> dict:
        """Everything in the ``chosen`` subscriptions (``{id: name}``), or an
        error. ``progress`` is told how many kinds are read."""
        steps = ("networks", "machines", "cards", "addresses", "disks", "scale sets")
        raw: dict = dict.fromkeys(steps, ())
        warnings: list[str] = []
        if chosen:
            self._check(chosen)
            for n, kind in enumerate(steps, 1):
                if progress is not None:
                    progress(n, len(steps))
                raw[kind] = self.query(kind, chosen)
            self._check(chosen)
        machines = [machine_row(r) for r in raw["machines"]]
        disks = {r["id"]: r for r in raw["disks"]}
        for disk in (d for m in machines for d in m["disks"]):
            if disk["id"] in disks:
                disk["size"] = int(_number(disks[disk["id"]].get("size"))) or disk["size"]
                disk["sku"] = _text(disks[disk["id"]].get("sku"), 64)
        wanted: dict[str, set[str]] = {}
        subscription_in = {}
        for m in machines:
            wanted.setdefault(m["region"], set()).add(m["size"])
            subscription_in[m["region"]] = m["subscription"]
        sizes = self.sizes(wanted, subscription_in, warnings)
        for m in machines:
            m["vcpus"], m["memory_mb"] = sizes.get((m["region"], m["size"]), (0, 0))
        return {
            "networks": [network_row(r) for r in raw["networks"]],
            "machines": machines,
            "cards": {r["id"]: card_row(r) for r in raw["cards"]},
            "addresses": [a for r in raw["addresses"] if (a := address_row(r))],
            "scale_sets": len(raw["scale sets"]), "warnings": warnings,
        }

    # ── DNS ──────────────────────────────────────────────────────────

    def hurry(self, seconds: float) -> None:
        """What is asked from now on has this long."""
        self._deadline = min(self._deadline, time.monotonic() + seconds)

    def dns_zones(self, chosen: dict[str, str]) -> list[dict]:
        """Every zone in the ``chosen`` subscriptions, public and private, or
        an error. One that isn't in it is gone."""
        zones = {r["id"]: private_zone_row(r) for r in self.query("private DNS zones", chosen)}
        for row in self.query("DNS zone links", chosen):
            zone = zones.get(row["id"].partition("/virtualnetworklinks/")[0])
            network = _id(row.get("network"))
            if zone is not None and network:
                zone["links"].append({
                    "key": key_of(network), "name": network.rsplit("/", 1)[-1][:255],
                    "registration": _text(row.get("registration")).lower() == "true"})
        for zone in zones.values():
            zone["links"].sort(key=lambda link: (link["name"], link["key"]))
        for subscription in sorted(chosen):
            for row in self._list_all("public DNS zones", PUBLIC_ZONES, subscription):
                if zone := public_zone_row(row):
                    zones[zone["id"]] = zone
        # What the application may not read is left out without an error.
        self._check(chosen)
        return list(zones.values())

    def private_records(self, subscriptions) -> dict[str, list[dict]]:
        """``{zone id: record sets}`` with the addresses of all private zones."""
        out: dict[str, list[dict]] = {}
        for row in self.query("private DNS records", subscriptions):
            zone_id, record = private_record_row(row)
            out.setdefault(zone_id, []).append(record)
        return out

    def public_records(self, zone_id: str, name: str) -> list[dict]:
        return [public_record_row(r) for r in self._list_all(
            "public DNS records", PUBLIC_RECORDS, **self._place_of(zone_id, name))]

    @staticmethod
    def _place_of(zone_id: str, name: str) -> dict:
        parts = zone_id.split("/")
        return {"subscription": parts[2], "group": parts[4], "zone": name,
                "params": [("$top", str(LIVE))]}

    def live_records(self, zone_id: str, name: str, *, public: bool) -> tuple[list[dict], bool]:
        """The record sets of one zone as they are now, of every type, and
        whether there are more than :data:`LIVE`."""
        if public:
            data = self.call("public DNS records", "GET", PUBLIC_RECORDS,
                             **self._place_of(zone_id, name))
            rows, more = data.get("value"), data.get("nextLink")
        else:
            data = self.call("private DNS records", "POST", GRAPH, body={
                "query": zone_query(zone_id), "subscriptions": [zone_id.split("/")[2]],
                "options": {"resultFormat": "objectArray", "$top": LIVE}})
            rows, more = data.get("data"), data.get("$skipToken")
        if not isinstance(rows, list) or any(not isinstance(r, dict) for r in rows):
            raise not_azure()
        read = public_record_row if public else lambda r: private_record_row(r)[1]
        return [read(r) for r in rows], bool(more)
