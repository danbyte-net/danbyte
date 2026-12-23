"""Cisco Catalyst Center (DNA Center) Intent API client. Read-only: the only
POST asks for a token.

Every request rides :mod:`core.ssrf`'s pinned, redirect-refusing session, has
a size cap and counts against one time budget. Errors are
:class:`CatalystError` with a ``code``; their text never carries a credential
or a token.

What an answer looks like differs between releases, so nothing here insists
on more than a list of objects. The newer site calls are tried first and the
older ones when a controller does not have them; the release number decides
nothing. ``patient`` clients (a background run) keep under the documented 100
calls a minute and sit out a short request limit; the others report it.
"""
from __future__ import annotations

import base64
import ipaddress
import json
import re
import time
from collections import deque
from dataclasses import asdict, dataclass, field
from urllib.parse import quote, urlsplit

import requests

from core.redaction import redact_secrets
from core.ssrf import SafeSession, SSRFError
from core.storable import loads

from .catalyst_diagnostics import CallLog

TOKEN = "/dna/system/api/v1/auth/token"
BASE = "/dna/intent/api/v1"
RELEASE = f"{BASE}/dnac-release"
DEVICES = f"{BASE}/network-device"
DEVICE_COUNT = f"{BASE}/network-device/count"
STACK = f"{BASE}/network-device/{{id}}/stack"
INTERFACES = f"{BASE}/interface"
#: Both take one device at a time; there is no bulk call.
EQUIPMENT = f"{BASE}/network-device/{{id}}/equipment"
MODULES = f"{BASE}/network-device/module"
INTERFACE_COUNT = f"{BASE}/interface/count"
#: From 2.3.7.6 on.
SITES = f"{BASE}/sites"
ASSIGNED = f"{BASE}/networkDevices/assignedToSite"
#: Up to 2.3.5; marked as going away later.
OLD_SITES = f"{BASE}/site"
OLD_MEMBERS = f"{BASE}/membership/{{id}}"

#: Rows per page: the documented maximum. The smaller size is for a
#: controller that refuses it.
PAGE_SIZE = 500
SMALL_PAGE = 100
MAX_PAGES = 4000
MAX_BYTES = 40 * 1024 * 1024
#: Seconds for one request.
REQUEST_TIMEOUT = 60
#: Below gunicorn's default 60 s worker timeout: the test runs in a request.
PASS_BUDGET = 45
#: A token is documented to last an hour.
TOKEN_SECONDS = 50 * 60
#: Documented at 100 calls a minute, each.
LIMITED = frozenset({RELEASE, SITES, ASSIGNED, OLD_SITES, OLD_MEMBERS,
                     # Not documented for these two: one call per device adds up.
                     EQUIPMENT, MODULES})
PER_MINUTE = 90
#: Without a Retry-After the window is taken to be a minute.
LIMIT_WAIT = 60
#: Waits longer than this, or this many in a row, end the run instead.
MAX_WAIT = 120
MAX_WAITS = 5

#: The call does not exist on this controller, or is not for this account.
UNREADABLE = ("forbidden", "not_found")
#: Nothing further will work: the run stops here.
FATAL = ("address", "blocked", "tls", "unreachable", "timeout", "credentials", "sign_in",
         "rate_limited", "redirect", "api_unauthorized")

_LABEL = r"[a-z0-9_](?:[a-z0-9_-]{0,61}[a-z0-9_])?"
_HOST = re.compile(rf"(?:{_LABEL}\.)*(?!\d+$){_LABEL}")


class CatalystError(RuntimeError):
    """A request to the controller failed. ``code`` names the reason."""

    def __init__(self, code: str, message: str, *, retry_after: int | None = None):
        super().__init__(message)
        self.code = code
        self.retry_after = retry_after


def normalize_address(value: str) -> str:
    """A host, an IP or a pasted https URL → ``host[:port]``.

    Raises ``ValueError`` with a message for the form."""
    text = (value or "").strip()
    if "://" not in text:
        text = f"https://{text}"
    try:
        parts = urlsplit(text)
        host, port = (parts.hostname or "").lower(), parts.port
    except ValueError:
        raise ValueError("Not a valid address.") from None
    if parts.scheme.lower() != "https":
        raise ValueError("Use an https address.")
    if "@" in parts.netloc:
        raise ValueError("Leave the username and password out of the address.")
    try:
        ip = ipaddress.ip_address(host)
        shown = f"[{ip}]" if ip.version == 6 else str(ip)
    except ValueError:
        if len(host) > 253 or not _HOST.fullmatch(host):
            raise ValueError(
                "Enter the controller's name or IP address, e.g. catalyst.example.com."
            ) from None
        shown = host
    return shown if port in (None, 443) else f"{shown}:{port}"


@dataclass
class Page:
    rows: list[dict]
    #: Where the next page starts; None when this was the last.
    next: int | None
    #: Entries that were no objects, left out of ``rows``.
    odd: int = 0


@dataclass
class Check:
    """One kind of data the connection test tried to read."""

    key: str
    label: str
    #: ``readable``, ``not_allowed``, ``not_found`` or ``failed``.
    status: str
    #: How many there are; None when unknown.
    rows: int | None = None
    detail: str = ""


@dataclass
class _Limits:
    """Calls of the last minute per path, and waits in a row."""

    calls: dict = field(default_factory=dict)
    waits: int = 0


def rows_of(payload, template: str = "") -> list:
    """The list an answer carries: under ``response``, or the answer itself."""
    if isinstance(payload, dict):
        if "response" not in payload:
            raise CatalystError("shape", "The answer has no response list.")
        payload = payload["response"]
    if payload is None or payload == "":
        return []
    if not isinstance(payload, list):
        raise CatalystError("shape", "The answer is not a list.")
    return payload


def count_of(payload) -> int | None:
    """``{"response": 12}`` and ``{"response": {"count": 12}}`` → 12."""
    value = payload.get("response") if isinstance(payload, dict) else payload
    if isinstance(value, dict):
        value = value.get("count")
    if isinstance(value, str) and value.strip().isdecimal():
        value = int(value)
    return value if isinstance(value, int) and not isinstance(value, bool) else None


def _id(row) -> str:
    return str(row.get("id") or row.get("instanceUuid") or row.get("deviceId") or "")


class CatalystClient:
    """One pass against one controller. Use as a context manager; the token
    lives only on this object."""

    def __init__(self, conn, *, budget: float = PASS_BUDGET, patient: bool = False,
                 log: CallLog | None = None):
        try:
            address = normalize_address(conn.address)
        except ValueError:
            raise CatalystError("address", "The address is not valid.") from None
        self.host = address
        self.base = f"https://{address}"
        self.patient = patient
        self.log = log or CallLog()
        self._creds = conn.credentials or {}
        self._token = ""
        self._token_until = 0.0
        self._deadline = time.monotonic() + budget
        self._limits = _Limits()
        self._page_size: dict[str, int] = {}
        self._http = SafeSession()
        self._http.verify = conn.verify_ssl

    def __enter__(self) -> CatalystClient:
        return self

    def __exit__(self, *exc) -> None:
        self.close()

    def close(self) -> None:
        self._token = ""
        self._http.close()

    @property
    def left(self) -> float:
        """Seconds left of the budget."""
        return self._deadline - time.monotonic()

    def _sleep(self, seconds: float) -> None:
        time.sleep(seconds)

    # ── transport ────────────────────────────────────────────────────

    def _clean(self, text) -> str:
        """Remote text made safe to show: no credentials, one bounded line."""
        user, password = self._creds.get("username", ""), self._creds.get("password", "")
        basic = base64.b64encode(f"{user}:{password}".encode()).decode()
        text = redact_secrets(text, self._token, password, basic)
        return " ".join(re.sub(r"<[^>]*>", " ", text).split())[:200]

    def _send(self, method: str, path: str, **kwargs) -> tuple[requests.Response, bytes]:
        timeout = CatalystError("timeout", "The controller did not answer in time.")
        if self.left <= 0:
            raise timeout
        wait = min(REQUEST_TIMEOUT, self.left)
        stop = time.monotonic() + wait
        try:
            resp = self._http.request(
                method, f"{self.base}{path}", timeout=wait, stream=True, **kwargs)
            try:
                chunks, size = [], 0
                for chunk in resp.iter_content(64 * 1024):
                    size += len(chunk)
                    if size > MAX_BYTES:
                        raise CatalystError(
                            "too_large",
                            f"The answer is larger than {MAX_BYTES // (1024 * 1024)} MB.")
                    if time.monotonic() > stop:
                        raise timeout
                    chunks.append(chunk)
            finally:
                resp.close()
        except SSRFError as exc:
            raise CatalystError("blocked", str(exc)) from None
        except requests.exceptions.SSLError:
            raise CatalystError(
                "tls", "The controller's certificate could not be verified. Danbyte must trust "
                       "the authority that signed it, and the address must be the name in it."
            ) from None
        except requests.exceptions.Timeout:
            raise timeout from None
        except requests.RequestException as exc:
            # A read that times out mid-body surfaces as a ConnectionError.
            if "timed out" in str(exc).lower():
                raise timeout from None
            raise CatalystError("unreachable", f"{self.host} could not be reached.") from None
        return resp, b"".join(chunks)

    def _logged(self, method: str, template: str, path: str, **kwargs):
        """One request, recorded in the call log."""
        began = time.monotonic()
        try:
            resp, raw = self._send(method, path, **kwargs)
        except CatalystError as exc:
            self.log.call(method, template, exc.code, time.monotonic() - began)
            raise
        self.log.call(method, template, resp.status_code, time.monotonic() - began)
        return resp, raw

    def _message(self, raw: bytes) -> str:
        """The controller's own error text, wherever it put it."""
        try:
            data = json.loads(raw)
        except ValueError:
            return ""
        found = data.get("response") if isinstance(data, dict) else None
        for part in (found, data):
            if isinstance(part, dict):
                for key in ("detail", "message", "error", "errorCode"):
                    if isinstance(part.get(key), str) and part[key].strip():
                        return self._clean(part[key])
        return ""

    @staticmethod
    def _json(resp, raw: bytes):
        kind = resp.headers.get("Content-Type", "").lower()
        if "html" in kind or raw.lstrip()[:1] == b"<":
            raise CatalystError(
                "not_json", "The address answered with a web page instead of data. Check that "
                            "it is the Catalyst Center itself.")
        try:
            return loads(raw)
        except ValueError:
            raise CatalystError(
                "not_json", "The controller's answer could not be read as data.") from None

    # ── sign-in ──────────────────────────────────────────────────────

    def login(self) -> CatalystClient:
        user, password = self._creds.get("username", ""), self._creds.get("password", "")
        basic = base64.b64encode(f"{user}:{password}".encode()).decode()
        resp, raw = self._logged("POST", TOKEN, TOKEN, headers={
            "Authorization": f"Basic {basic}", "Accept": "application/json",
            "Content-Type": "application/json"})
        status = resp.status_code
        self._redirected(resp)
        if status in (401, 403):
            raise CatalystError("credentials", "The controller refused the username or password.")
        if status == 429:
            raise self._limited(resp)
        if status not in (200, 201):
            text = self._message(raw)
            raise CatalystError(
                "sign_in", f"The sign-in answered HTTP {status}{f': {text}' if text else '.'}")
        data = self._json(resp, raw)
        token = (data.get("Token") or data.get("token")) if isinstance(data, dict) else None
        if not isinstance(token, str) or not token:
            raise CatalystError("sign_in", "The sign-in gave no token.")
        self._token = token
        self._token_until = time.monotonic() + TOKEN_SECONDS
        return self

    # ── one call ─────────────────────────────────────────────────────

    def _redirected(self, resp) -> None:
        if 300 <= resp.status_code < 400:
            raise CatalystError(
                "redirect", "The address answered with a redirect, which is not followed. Use "
                            "the address the Catalyst Center page itself ends up on.")

    @staticmethod
    def _limited(resp) -> CatalystError:
        raw = resp.headers.get("Retry-After", "").strip()
        seconds = int(raw) if re.fullmatch(r"\d{1,6}", raw) else None
        return CatalystError(
            "rate_limited", "The controller's request limit is reached. "
            + (f"Try again in {seconds} seconds." if seconds else "Try again in a minute."),
            retry_after=seconds)

    def _pace(self, template: str) -> None:
        """Stay under the documented calls per minute."""
        if template not in LIMITED or not self.patient:
            return
        calls = self._limits.calls.setdefault(template, deque())
        now = time.monotonic()
        while calls and now - calls[0] >= 60:
            calls.popleft()
        if len(calls) >= PER_MINUTE:
            self._wait(60 - (now - calls[0]))
        calls.append(time.monotonic())

    def _wait(self, seconds: float) -> None:
        seconds = max(seconds, 1)
        if seconds >= self.left:
            raise CatalystError("timeout", "The time for this run is used up.")
        self._sleep(seconds)

    def get(self, template: str, *, ext_id: str = "", params: dict | None = None):
        """The decoded answer of one call; None for an empty one."""
        path = template.replace("{id}", quote(ext_id, safe=""))
        renewed = retried = False
        while True:
            if not self._token or time.monotonic() >= self._token_until:
                self.login()
            self._pace(template)
            resp, raw = self._logged("GET", template, path, params=params or {}, headers={
                "X-Auth-Token": self._token, "Accept": "application/json",
                "Content-Type": "application/json"})
            status = resp.status_code
            self._redirected(resp)
            if status == 429:
                limit = self._limited(resp)
                self._limits.waits += 1
                wait = limit.retry_after or LIMIT_WAIT
                if (not self.patient or wait > MAX_WAIT or self._limits.waits > MAX_WAITS
                        or wait >= self.left):
                    raise limit
                self._sleep(wait)
                continue
            self._limits.waits = 0
            if status == 401 and not renewed:
                renewed, self._token = True, ""  # it ran out early, or was revoked
                continue
            if status in (502, 503, 504) and self.patient and not retried and self.left > 30:
                retried = True
                self._sleep(5)
                continue
            break
        if status in (204, 205) or (status in (200, 206) and not raw.strip()):
            return None
        if status in (200, 201, 202, 203, 206):
            data = self._json(resp, raw)
            self.log.answer(template, data)
            return data
        text = self._message(raw)
        said = f" The controller says: {text}" if text else ""
        if status == 401:
            raise CatalystError(
                "api_unauthorized", f"The sign-in worked, but this call answered 401.{said}")
        if status == 403:
            raise CatalystError("forbidden", f"The account may not read this.{said}")
        if status in (404, 405, 410, 501):
            raise CatalystError("not_found", f"The controller has no such call.{said}")
        if status == 400:
            raise CatalystError("refused", f"The controller refused the call.{said}")
        raise CatalystError(
            "server", f"The controller answered HTTP {status}.{said}")

    # ── lists ────────────────────────────────────────────────────────

    def page(self, template: str, offset: int = 1, *, total: int | None = None,
             params: dict | None = None, before: str = "") -> Page:
        """The page that starts at ``offset`` (the first record is 1).

        A page shorter than asked for ends the list only when the count agrees
        or is unknown. ``before`` is the first id of the page before: a
        controller that ignores the offset sends the same page again."""
        limit = self._page_size.get(template, PAGE_SIZE)
        try:
            got = self.get(template, params={**(params or {}), "offset": offset, "limit": limit})
        except CatalystError as exc:
            if exc.code != "refused" or limit <= SMALL_PAGE:
                raise
            limit = self._page_size[template] = SMALL_PAGE
            got = self.get(template, params={**(params or {}), "offset": offset, "limit": limit})
        sent = rows_of(got) if got is not None else []
        rows = [r for r in sent if isinstance(r, dict)]
        self.log.rows(template, len(rows), odd=len(sent) - len(rows))
        after: int | None = offset + limit
        if not sent or len(sent) > limit or offset // limit >= MAX_PAGES:
            after = None
        elif len(sent) < limit and (total is None or after > total):
            after = None
        if before and rows and _id(rows[0]) == before:
            self.log.note("paging_ignored")
            return Page([], None)
        return Page(rows, after, len(sent) - len(rows))

    def total(self, template: str) -> int | None:
        """A count, or None when the controller does not say."""
        try:
            return count_of(self.get(template))
        except CatalystError as exc:
            if exc.code in FATAL:
                raise
            return None


# ─── Connection test ─────────────────────────────────────────────────────────

_STATUS = {"forbidden": "not_allowed", "api_unauthorized": "not_allowed",
           "not_found": "not_found"}


def read_version(client: CatalystClient) -> str:
    """The controller's release, e.g. ``2.3.7.9-70301``."""
    data = client.get(RELEASE)
    found = data.get("response") if isinstance(data, dict) else None
    version = found.get("installedVersion") if isinstance(found, dict) else None
    if not isinstance(version, str) or not re.fullmatch(r"[0-9][0-9A-Za-z._-]{0,63}", version):
        raise CatalystError("shape", "The answer names no version.")
    return version


def _check_sites(client) -> tuple[int | None, str, list]:
    try:
        return None, SITES, client.page(SITES).rows
    except CatalystError as exc:
        if exc.code in FATAL or exc.code == "forbidden":
            raise
    return None, OLD_SITES, client.page(OLD_SITES).rows


def test_connection(conn) -> dict:
    """Sign in and try every kind of data the import reads.
    ``{"status", "error", "version", "checks", "log"}``."""
    checks: list[Check] = []
    found: dict = {"version": "", "sites": [], "api": SITES, "device": ""}
    error = ""

    def version(client):
        found["version"] = read_version(client)
        return None, found["version"]

    def devices(client):
        total = client.total(DEVICE_COUNT)
        rows = client.page(DEVICES).rows
        if not rows:
            return 0, "The account sees no devices."
        # Tried on a switch or router: an access point has no modules.
        found["device"] = next((_id(r) for r in rows if _id(r) and "ap" not in str(
            r.get("family") or "").casefold().split()), "")
        return total if total is not None else len(rows), ""

    def sites(client):
        _none, found["api"], found["sites"] = _check_sites(client)
        rows = len(found["sites"])
        if not rows:
            return 0, "The account sees no sites."
        return (rows if rows < PAGE_SIZE else None), ""

    def assigned(client):
        from .catalyst_fields import SiteTree, site_row

        tree = SiteTree([site_row(r) for r in found["sites"]])
        if found["api"] == SITES:
            tops = tree.tops()
            if tops:
                try:
                    client.page(ASSIGNED, params={"siteId": tops[0]})
                    return None, ""
                except CatalystError as exc:
                    if exc.code != "not_found":
                        raise
        spots = tree.buildings()
        if not spots:
            return None, "No building to try it on."
        client.get(OLD_MEMBERS, ext_id=spots[0])
        return None, ""

    def interfaces(client):
        total = client.total(INTERFACE_COUNT)
        rows = client.page(INTERFACES).rows
        return (total if total is not None else (len(rows) if len(rows) < PAGE_SIZE else None),
                "" if rows else "The account sees no interfaces.")

    def modules(client):
        if not found["device"]:
            return None, "No switch or router to try it on."
        try:
            client.get(EQUIPMENT, ext_id=found["device"])
        except CatalystError as exc:
            if exc.code != "refused":
                raise
            client.get(EQUIPMENT, ext_id=found["device"], params={"type": "PowerSupply"})
        return None, ""

    client = None
    try:
        client = CatalystClient(conn)
        with client:
            client.login()
            for key, label, read in (
                ("version", "Version", version), ("devices", "Devices", devices),
                ("sites", "Sites", sites), ("assigned", "Devices per site", assigned),
                ("interfaces", "Interfaces", interfaces), ("modules", "Modules", modules),
            ):
                try:
                    rows, detail = read(client)
                    checks.append(Check(key, label, "readable", rows, detail))
                except CatalystError as exc:
                    if exc.code in FATAL and exc.code != "api_unauthorized":
                        raise
                    checks.append(Check(key, label, _STATUS.get(exc.code, "failed"),
                                        detail=str(exc)))
    except CatalystError as exc:
        error = str(exc)
    status = {c.key: c.status for c in checks}
    if not error and status.get("devices") != "readable":
        error = next((c.detail for c in checks if c.key == "devices"), "")
    if error:
        overall = "failed"
    elif all(s == "readable" for k, s in status.items() if k != "version"):
        overall = "ok"
    else:
        overall = "partial"
    return {"status": overall, "error": error, "version": found["version"],
            "checks": [asdict(c) for c in checks],
            "log": client.log.dump() if client is not None else {}}
