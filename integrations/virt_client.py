"""Hypervisor API clients for virtualization sync.

Two hypervisors behind the same
:class:`~integrations.models.VirtualizationSource` model:

* **Proxmox VE** - plain REST with an API token
  (``Authorization: PVEAPIToken=<token_id>=<secret>``): revocable, no ticket
  dance, works against any node in the cluster.
* **VMware vCenter** - the vSphere Automation REST API (``/api/``): a session
  is created once with username/password (``POST /api/session``) and reused via
  the ``vmware-api-session-id`` header for the rest of the pass.

Outbound targets obey the deployment SSRF allowlist, same as the WinRM client,
and every request rides :mod:`core.ssrf`'s pinned, redirect-refusing transport:
an appliance that answers with a redirect cannot bounce Danbyte to an internal
address, and a DNS flip between the check and the connect changes nothing
(#321).
"""
from __future__ import annotations

import requests

from core.ssrf import SafeSession, SSRFError, assert_public_host, safe_get
from core.storable import storable


class VirtAPIError(RuntimeError):
    """Transport failure or non-2xx from the hypervisor API."""


def refuse_redirect(r, product: str) -> None:
    """A hypervisor API never redirects a correct base URL. Following one would
    hand the request to whatever address the appliance names, so a 3xx is an
    error that tells the operator where to point the source instead (#321)."""
    if 300 <= r.status_code < 400:
        raise VirtAPIError(
            f"{product} answered with a redirect ({r.status_code} to "
            f"{r.headers.get('Location', '?')}). Danbyte does not follow redirects; "
            "point the source at that address."
        )


def not_from(product: str) -> VirtAPIError:
    """JSON, but not this API's: a wrong address, or a proxy or gateway
    answering in the hypervisor's place (#584)."""
    return VirtAPIError(
        f"The server's answer isn't from a {product} API. Check the address."
    )


#: Fields the sync reads as text. A hypervisor may send a name that is all
#: digits as a number.
_TEXT = frozenset((
    "name", "node", "iface", "type", "status", "pool", "bridge_ports", "ovs_ports",
    "vm", "host", "cluster", "folder", "datacenter", "network", "power_state",
    "connection_state", "href", "container", "containerName", "vdcName", "orgName",
    "guestOs",
))


_NUMBERS = frozenset(("maxcpu", "maxmem", "maxdisk", "cpu_count", "memory_size_MiB"))


def _number(value):
    """``value`` when it is a number, else 0: a size nobody stated."""
    return value if isinstance(value, int | float) else 0


def _plain(key: str, value):
    if key in _NUMBERS:
        return _number(value)
    if key in _TEXT and value is not None:
        return str(value)
    return value


def flat_rows(value, product: str) -> list[dict]:
    """The objects of a list answer, their fields plain values.

    A stray entry that is no object is left out (#232). An answer that is no
    list is an error, never an empty list: "no guests" would mark every guest
    as gone."""
    if not isinstance(value, list):
        raise not_from(product)
    rows = [
        {k: _plain(k, v) for k, v in row.items() if not isinstance(v, dict | list)}
        for row in value if isinstance(row, dict)
    ]
    if value and not rows:
        raise not_from(product)
    return rows


#: Proxmox paths that answer with a list, by their last part.
_PROXMOX_LISTS = ("nodes", "status", "resources", "network", "zones", "vnets")


def _proxmox_data(path: str, data):
    """``data`` in the shape ``path`` is documented to have."""
    name = path.partition("?")[0].strip("/").rsplit("/", 1)[-1]
    if name in _PROXMOX_LISTS:
        return flat_rows(data, "Proxmox")
    if name == "network-get-interfaces":
        return data  # the guest agent's own shapes: virt_sync._agent_interfaces
    if data is not None and not isinstance(data, dict):
        raise not_from("Proxmox")
    if name == "version" and not isinstance((data or {}).get("version"), str):
        raise not_from("Proxmox")
    return data


def proxmox_get(source, path: str):
    """GET ``/api2/json/<path>`` on a Proxmox source and return ``data``."""
    try:
        assert_public_host(source.host, source.port)
    except SSRFError as exc:
        raise VirtAPIError(str(exc)) from exc
    creds = source.credentials or {}
    token_id = creds.get("token_id", "")
    secret = creds.get("secret", "")
    url = f"https://{source.host}:{source.port}/api2/json/{path.lstrip('/')}"
    try:
        r = safe_get(
            url,
            headers={"Authorization": f"PVEAPIToken={token_id}={secret}"},
            verify=source.verify_ssl,
            timeout=15,
        )
    except SSRFError as exc:
        raise VirtAPIError(str(exc)) from exc
    except requests.RequestException as exc:
        raise VirtAPIError(f"Proxmox API at {source.host}:{source.port} unreachable: {exc}") from exc
    refuse_redirect(r, "Proxmox")
    if r.status_code == 401:
        raise VirtAPIError("Proxmox rejected the API token (401).")
    if not r.ok:
        raise VirtAPIError(f"Proxmox API returned {r.status_code} for {path}.")
    try:
        payload = storable(r.json())
    except ValueError as exc:
        raise not_from("Proxmox") from exc
    if not isinstance(payload, dict) or "data" not in payload:
        raise not_from("Proxmox")
    return _proxmox_data(path, payload["data"])


# ─── VMware vCenter (vSphere Automation REST) ────────────────────────────────


#: vCenter paths that answer with a list of plain objects, by their last part.
_VCENTER_LISTS = ("vm", "host", "cluster", "datacenter", "folder", "network")


def _objects(value) -> dict:
    """A keyed map of objects (NICs, disks), without entries that are none."""
    if not isinstance(value, dict):
        return {}
    return {k: v for k, v in value.items() if isinstance(v, dict)}


def _device(raw: dict) -> dict:
    """One NIC or disk: text labels, a number for the size, its backing."""
    backing = raw.get("backing")
    return {
        **raw,
        **{k: str(raw[k]) for k in ("label", "type", "mac_address") if raw.get(k) is not None},
        "capacity": _number(raw.get("capacity")),
        "backing": {
            k: v for k, v in (backing if isinstance(backing, dict) else {}).items()
            if not isinstance(v, dict | list)
        },
    }


def _part(data: dict, part: str, key: str):
    found = data.get(part)
    return _number(found.get(key)) if isinstance(found, dict) else 0


def _vcenter_data(path: str, data):
    """``data`` in the shape ``path`` is documented to have."""
    name = path.partition("?")[0].strip("/").rsplit("/", 1)[-1]
    if name in _VCENTER_LISTS:
        return flat_rows(data, "vCenter")
    if name == "interfaces":
        if not isinstance(data, list):
            raise not_from("vCenter")
        out = []
        for row in data:
            if not isinstance(row, dict):
                continue
            ip = row.get("ip")
            found = ip.get("ip_addresses") if isinstance(ip, dict) else None
            out.append({
                "mac_address": str(row.get("mac_address") or ""),
                "ip": {"ip_addresses": [
                    a for a in (found if isinstance(found, list) else [])
                    if isinstance(a, dict) and isinstance(a.get("ip_address"), str)
                ]},
            })
        return out
    if data is None:
        return None
    if not isinstance(data, dict):
        raise not_from("vCenter")
    if name == "identity":
        return data
    return {
        **data,
        "cpu": {"count": _part(data, "cpu", "count")},
        "memory": {"size_MiB": _part(data, "memory", "size_MiB")},
        "nics": {k: _device(v) for k, v in _objects(data.get("nics")).items()},
        "disks": {k: _device(v) for k, v in _objects(data.get("disks")).items()},
    }


class VCenterClient:
    """A short-lived vCenter REST session, reused across one sync pass.

    Login is one ``POST /api/session`` with the source's username/password; the
    returned session id authenticates every subsequent GET. The session is torn
    down again in :meth:`close` so we never leave login tokens lingering on the
    appliance.
    """

    def __init__(self, source):
        self.source = source
        self.base = f"https://{source.host}:{source.port}/api"
        self._session_id: str | None = None
        # Pinned + redirect-refusing on every call; carries verify across the pass.
        self._http = SafeSession()
        self._http.verify = source.verify_ssl

    def _guard(self) -> None:
        try:
            assert_public_host(self.source.host, self.source.port)
        except SSRFError as exc:
            raise VirtAPIError(str(exc)) from exc

    def _unreachable(self, exc) -> VirtAPIError:
        return VirtAPIError(
            f"vCenter API at {self.source.host}:{self.source.port} unreachable: {exc}"
        )

    def login(self) -> VCenterClient:
        self._guard()
        creds = self.source.credentials or {}
        username = creds.get("username", "")
        password = creds.get("password", "")
        try:
            r = self._http.post(
                f"{self.base}/session", auth=(username, password), timeout=15
            )
        except SSRFError as exc:
            raise VirtAPIError(str(exc)) from exc
        except requests.RequestException as exc:
            raise self._unreachable(exc) from exc
        refuse_redirect(r, "vCenter")
        if r.status_code in (401, 403):
            raise VirtAPIError("vCenter rejected the credentials (401/403).")
        if not r.ok:
            raise VirtAPIError(f"vCenter login returned {r.status_code}.")
        try:
            session = r.json()
        except ValueError as exc:
            raise not_from("vCenter") from exc
        if not isinstance(session, str) or not session:
            raise not_from("vCenter")
        self._session_id = session
        return self

    def get(self, path: str):
        """GET ``/api/<path>`` and return the decoded JSON body."""
        if self._session_id is None:
            self.login()
        self._guard()
        url = f"{self.base}/{path.lstrip('/')}"
        try:
            r = self._http.get(
                url,
                headers={"vmware-api-session-id": self._session_id},
                timeout=30,
            )
        except SSRFError as exc:
            raise VirtAPIError(str(exc)) from exc
        except requests.RequestException as exc:
            raise self._unreachable(exc) from exc
        refuse_redirect(r, "vCenter")
        if r.status_code in (401, 403):
            raise VirtAPIError("vCenter session expired or unauthorized (401/403).")
        if not r.ok:
            raise VirtAPIError(f"vCenter API returned {r.status_code} for {path}.")
        try:
            return _vcenter_data(path, storable(r.json()))
        except ValueError as exc:
            raise not_from("vCenter") from exc

    def close(self) -> None:
        if self._session_id is None:
            return
        try:
            self._http.delete(
                f"{self.base}/session",
                headers={"vmware-api-session-id": self._session_id},
                timeout=10,
            )
        except (requests.RequestException, SSRFError):
            pass  # best-effort logout; the session expires on its own regardless
        finally:
            self._session_id = None
            self._http.close()
