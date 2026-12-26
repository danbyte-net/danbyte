"""ServiceNow Table API client. Read-only: the only POST asks for a token.

Every request rides :mod:`core.ssrf`'s pinned, redirect-refusing session, has
a size cap and counts against one time budget for the whole pass, so a slow or
hostile instance cannot hold a worker. Errors are :class:`ServiceNowError`
with a ``code``; their text never carries a credential, a token or the raw
answer.

ServiceNow applies ``sysparm_limit`` *before* its access rules, and
``X-Total-Count`` counts rows the account may not see. A short or empty page
therefore does not prove that rows are gone: paging advances by the requested
size, never by what came back, and :class:`TableRead` says whether a read was
complete.
"""
from __future__ import annotations

import base64
import json
import re
import time
from dataclasses import asdict, dataclass, field
from urllib.parse import urlsplit

import requests

from core.redaction import redact_secrets
from core.ssrf import SafeSession, SSRFError
from core.storable import loads

#: Rows per page. ServiceNow discourages large limits.
PAGE_SIZE = 500
MAX_PAGE_SIZE = 1000
#: No table is read past this.
MAX_SCAN_ROWS = 500_000
MAX_BYTES = 10 * 1024 * 1024
#: Seconds for one request, and for everything one client does.
REQUEST_TIMEOUT = 20
#: Below gunicorn's default 60 s worker timeout: the test runs in a request.
PASS_BUDGET = 45

_TABLE = re.compile(r"[a-z][a-z0-9_]{0,79}")
_FIELD = re.compile(r"[a-z][a-z0-9_.]{0,159}")
_SYS_ID = re.compile(r"[0-9a-f]{32}")
_LABEL = r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?"
_HOST = re.compile(rf"(?:{_LABEL}\.)+(?!\d+$){_LABEL}")

#: The tables later phases read, in the order they are tested.
INVENTORY_TABLES = (
    ("cmdb_ci_netgear", "Network gear"),
    ("cmdb_ci_server", "Servers"),
    ("cmn_location", "Locations"),
    ("cmdb_model", "Models"),
    ("core_company", "Companies"),
    ("alm_hardware", "Hardware assets"),
)
#: Where column labels, types and choices come from.
DEFINITION_TABLES = (
    ("sys_dictionary", "Column definitions"),
    ("sys_db_object", "Table definitions"),
    ("sys_glide_object", "Column types"),
    ("sys_choice", "Choice lists"),
)


class ServiceNowError(RuntimeError):
    """A ServiceNow request failed. ``code`` names the reason."""

    def __init__(self, code: str, message: str, *, retry_after: int | None = None):
        super().__init__(message)
        self.code = code
        self.retry_after = retry_after


def normalize_instance(value: str) -> str:
    """``dev123``, ``dev123.service-now.com`` or a pasted https URL → host.

    Raises ``ValueError`` with a message for the form."""
    text = (value or "").strip()
    if "://" in text:
        try:
            parts = urlsplit(text)
            port = parts.port
        except ValueError:
            raise ValueError("Not a valid address.") from None
        if parts.scheme.lower() != "https":
            raise ValueError("Use an https address.")
        if "@" in parts.netloc:
            raise ValueError("Leave the username and password out of the address.")
        if port not in (None, 443):
            raise ValueError("Leave the port out of the address.")
        text = parts.hostname or ""
    host = text.rstrip("/").lower()
    if re.fullmatch(_LABEL, host):
        host = f"{host}.service-now.com"
    if len(host) > 253 or not _HOST.fullmatch(host):
        raise ValueError("Enter the instance name or host, e.g. dev12345.service-now.com.")
    return host


def valid_table(name: str) -> bool:
    return bool(_TABLE.fullmatch(name or ""))


def cell(row: dict, name: str) -> tuple[str, str]:
    """``(value, display value)`` of one field, whichever shape it came in."""
    raw = row.get(name)
    if isinstance(raw, dict):
        value = raw.get("value")
        shown = raw.get("display_value")
    else:
        value = shown = raw
    value = "" if value is None else str(value)
    return value, value if shown is None else str(shown)


@dataclass
class Page:
    rows: list[dict]
    #: ``X-Total-Count``; None when ServiceNow did not send it.
    total: int | None


@dataclass
class TableRead:
    rows: list[dict] = field(default_factory=list)
    total: int | None = None
    #: Every row ServiceNow counted was returned. False means nothing may be
    #: concluded from a row that is not here.
    complete: bool = False


@dataclass
class TableScan:
    """What a paged read of one table amounted to."""

    total: int | None = None
    read: int = 0
    #: The read reached the end, the count never moved and every counted row
    #: came back. False means nothing may be concluded from a missing row.
    complete: bool = False

    @property
    def hidden(self) -> int:
        return max((self.total or 0) - self.read, 0)


@dataclass
class TableCheck:
    table: str
    label: str
    #: ``readable``, ``not_allowed`` or ``not_found``.
    status: str
    #: Rows ServiceNow counts; None when unknown.
    rows: int | None = None
    #: Some of the counted rows were held back from this account.
    partial: bool = False
    detail: str = ""


class ServiceNowClient:
    """One pass against one connection. Use as a context manager; the token
    lives only on this object."""

    def __init__(self, conn, *, budget: float = PASS_BUDGET):
        self.host = conn.instance
        if not _HOST.fullmatch(self.host or ""):
            raise ServiceNowError("address", "The instance address is not valid.")
        self.base = f"https://{self.host}"
        self.auth_kind = conn.auth_kind
        self._creds = conn.credentials or {}
        self._token = ""
        self._token_until = 0.0
        self._deadline = time.monotonic() + budget
        self._http = SafeSession()
        self._http.verify = conn.verify_ssl

    def __enter__(self) -> ServiceNowClient:
        return self

    def __exit__(self, *exc) -> None:
        self.close()

    def close(self) -> None:
        self._token = ""
        self._http.close()

    # ── transport ────────────────────────────────────────────────────

    def _clean(self, text) -> str:
        """Remote text made safe to show: no credentials, one bounded line."""
        user = self._creds.get("username", "")
        password = self._creds.get("password", "")
        basic = base64.b64encode(f"{user}:{password}".encode()).decode()
        text = redact_secrets(
            text, self._token, password, self._creds.get("client_secret", ""), basic
        )
        return " ".join(text.split())[:200]

    def _send(self, method: str, path: str, **kwargs) -> tuple[requests.Response, bytes]:
        left = self._deadline - time.monotonic()
        timeout = ServiceNowError("timeout", "ServiceNow did not answer in time.")
        if left <= 0:
            raise timeout
        wait = min(REQUEST_TIMEOUT, left)
        stop = time.monotonic() + wait
        try:
            resp = self._http.request(
                method, f"{self.base}{path}", timeout=wait, stream=True, **kwargs
            )
            try:
                chunks, size = [], 0
                for chunk in resp.iter_content(64 * 1024):
                    size += len(chunk)
                    if size > MAX_BYTES:
                        raise ServiceNowError(
                            "too_large",
                            f"The answer is larger than {MAX_BYTES // (1024 * 1024)} MB.",
                        )
                    if time.monotonic() > stop:
                        raise timeout
                    chunks.append(chunk)
            finally:
                resp.close()
        except SSRFError as exc:
            raise ServiceNowError("blocked", str(exc)) from None
        except requests.exceptions.SSLError:
            raise ServiceNowError(
                "tls", "The TLS certificate of the instance could not be verified."
            ) from None
        except requests.exceptions.Timeout:
            raise timeout from None
        except requests.RequestException as exc:
            # A read that times out mid-body surfaces as a ConnectionError.
            if "timed out" in str(exc).lower():
                raise timeout from None
            raise ServiceNowError(
                "unreachable", f"{self.host} could not be reached."
            ) from None
        return resp, b"".join(chunks)

    def _common_errors(self, resp) -> None:
        """Answers that mean the same for the token and the Table API."""
        status = resp.status_code
        if 300 <= status < 400:
            try:
                target = urlsplit(resp.headers.get("Location", "")).hostname or "another page"
            except ValueError:
                target = "another page"
            raise ServiceNowError(
                "redirect",
                f"ServiceNow answered with a redirect to {self._clean(target)}. Redirects are "
                "not followed. Check the address, and that the instance is awake.",
            )
        if status == 429:
            raw = resp.headers.get("Retry-After", "").strip()
            seconds = int(raw) if re.fullmatch(r"\d{1,6}", raw) else None
            hint = f"Try again in {seconds} seconds." if seconds else "Try again later."
            raise ServiceNowError(
                "rate_limited", f"ServiceNow's request limit is reached. {hint}",
                retry_after=seconds,
            )

    def _json(self, resp, raw: bytes):
        kind = resp.headers.get("Content-Type", "").lower()
        if "html" in kind or raw.lstrip()[:1] == b"<":
            raise ServiceNowError(
                "not_json",
                "ServiceNow answered with a web page instead of data. A developer instance "
                "that sleeps does this: sign in to it to wake it, then try again.",
            )
        try:
            return loads(raw)
        except ValueError:
            raise ServiceNowError(
                "not_json", "ServiceNow's answer could not be read as data."
            ) from None

    # ── sign-in ──────────────────────────────────────────────────────

    def login(self) -> ServiceNowClient:
        """Fetch a token. Basic auth has no sign-in call of its own."""
        if self.auth_kind != "oauth":
            return self
        resp, raw = self._send(
            "POST", "/oauth_token.do",
            data={
                "grant_type": "client_credentials",
                "client_id": self._creds.get("client_id", ""),
                "client_secret": self._creds.get("client_secret", ""),
            },
            headers={"Accept": "application/json"},
        )
        self._common_errors(resp)
        if resp.status_code in (400, 401, 403):
            try:
                reason = json.loads(raw).get("error", "")
            except (ValueError, AttributeError):
                reason = ""
            if reason in ("unsupported_grant_type", "unauthorized_client"):
                raise ServiceNowError(
                    "grant",
                    "ServiceNow does not allow client credentials for this client. Check the "
                    "system property and the grant type of the integration.",
                )
            raise ServiceNowError(
                "credentials", "ServiceNow refused the client ID or client secret."
            )
        data = self._json(resp, raw)
        token = data.get("access_token") if isinstance(data, dict) else None
        if resp.status_code != 200 or not isinstance(token, str) or not token:
            raise ServiceNowError(
                "sign_in", f"ServiceNow gave no access token (HTTP {resp.status_code})."
            )
        try:
            lifetime = int(data.get("expires_in") or 1800)
        except (TypeError, ValueError):
            lifetime = 1800
        self._token = token
        # Renewed a minute early, so it cannot expire under a request.
        self._token_until = time.monotonic() + max(lifetime - 60, 1)
        return self

    def _auth(self) -> dict:
        if self.auth_kind == "oauth":
            if not self._token or time.monotonic() >= self._token_until:
                self.login()
            return {"headers": {"Accept": "application/json",
                                "Authorization": f"Bearer {self._token}"}}
        return {
            "headers": {"Accept": "application/json"},
            "auth": (
                self._creds.get("username", "").encode(),
                self._creds.get("password", "").encode(),
            ),
        }

    # ── Table API ────────────────────────────────────────────────────

    def page(self, table: str, *, fields=(), query: str = "",
             limit: int = PAGE_SIZE, offset: int = 0) -> Page:
        """One page of ``table``, ordered by ``sys_id``."""
        if not valid_table(table):
            raise ValueError("Not a table name.")
        if not 1 <= limit <= MAX_PAGE_SIZE or offset < 0:
            raise ValueError("Page out of range.")
        if any(not _FIELD.fullmatch(f) for f in fields):
            raise ValueError("Not a field name.")
        params = {
            "sysparm_query": f"{query}^ORDERBYsys_id" if query else "ORDERBYsys_id",
            "sysparm_limit": str(limit),
            "sysparm_offset": str(offset),
            "sysparm_display_value": "all",
            "sysparm_exclude_reference_link": "true",
        }
        if fields:
            params["sysparm_fields"] = ",".join(fields)
        resp, raw = self._send("GET", f"/api/now/table/{table}", params=params, **self._auth())
        self._common_errors(resp)
        status = resp.status_code
        if status == 401:
            if self.auth_kind == "oauth":
                raise ServiceNowError(
                    "api_unauthorized",
                    "The sign-in worked, but the Table API answered 401. An API access policy "
                    "or a missing role on the ServiceNow user usually causes this.",
                )
            raise ServiceNowError(
                "credentials", "ServiceNow refused the username or password."
            )
        if status == 403:
            raise ServiceNowError(
                "forbidden", "The ServiceNow user may not read this table."
            )
        data = self._json(resp, raw)
        error = data.get("error") if isinstance(data, dict) else None
        message = error.get("message", "") if isinstance(error, dict) else ""
        if status == 404 and "no record" in str(message).lower():
            # Some releases answer an empty list this way.
            return Page([], self._total(resp))
        if status == 404 or (status == 400 and "invalid table" in str(message).lower()):
            raise ServiceNowError("not_found", "ServiceNow has no such table.")
        if status != 200:
            text = self._clean(message)
            raise ServiceNowError(
                "server", f"ServiceNow answered HTTP {status}{f': {text}' if text else '.'}"
            )
        rows = data.get("result") if isinstance(data, dict) else None
        if not isinstance(rows, list):
            raise ServiceNowError("not_json", "ServiceNow's answer has no result list.")
        return Page([r for r in rows if isinstance(r, dict)], self._total(resp))

    @staticmethod
    def _total(resp) -> int | None:
        raw = resp.headers.get("X-Total-Count", "").strip()
        return int(raw) if re.fullmatch(r"\d{1,12}", raw) else None

    def read_all(self, table: str, *, fields=(), query: str = "",
                 page_size: int = PAGE_SIZE, max_rows: int = 10_000) -> TableRead:
        """Every page of ``table`` up to ``max_rows`` counted rows."""
        out = TableRead()
        offset = 0
        while offset < max_rows:
            got = self.page(table, fields=fields, query=query,
                            limit=min(page_size, max_rows - offset), offset=offset)
            out.rows += got.rows
            out.total = got.total
            offset += page_size
            # Without a count, an empty page is the only end there is.
            if (offset >= got.total) if got.total is not None else not got.rows:
                break
        out.complete = out.total is not None and len(out.rows) == out.total
        return out

    def scan(self, table: str, scan: TableScan, *, fields=(), query: str = ""):
        """Every row of ``table``, a page at a time: nothing is kept, so a
        large table costs no more memory than a page. ``scan`` is filled in on
        the way and says at the end whether the read was complete."""
        offset, steady = 0, True
        while offset < MAX_SCAN_ROWS:
            got = self.page(table, fields=fields, query=query, offset=offset)
            steady = steady and (offset == 0 or got.total == scan.total)
            scan.total = got.total
            scan.read += len(got.rows)
            yield got.rows
            offset += PAGE_SIZE
            if (offset >= got.total) if got.total is not None else not got.rows:
                break
        else:
            steady = False
        # A table that counts zero rows may as well be closed to the account.
        scan.complete = steady and bool(scan.total) and scan.read == scan.total


def record_url(host: str, table: str, sys_id: str) -> str:
    """Link to a record on the connection's own host; "" for anything that is
    not a plain host, table and id."""
    if not (_HOST.fullmatch(host or "") and valid_table(table)
            and _SYS_ID.fullmatch(sys_id or "")):
        return ""
    return f"https://{host}/nav_to.do?uri={table}.do%3Fsys_id%3D{sys_id}"


def valid_sys_id(value: str) -> bool:
    return bool(_SYS_ID.fullmatch(value or ""))


# ─── Connection test ─────────────────────────────────────────────────────────

_CHECK_ROWS = 100


def check_table(client: ServiceNowClient, table: str, label: str) -> TableCheck:
    """Whether the account reads ``table``. Failures that are not about this
    table (rate limit, timeout, sleeping instance, …) propagate."""
    try:
        page = client.page(table, fields=("sys_id",), limit=_CHECK_ROWS)
    except ServiceNowError as exc:
        if exc.code in ("forbidden", "api_unauthorized"):
            return TableCheck(table, label, "not_allowed", detail=str(exc))
        if exc.code == "not_found":
            return TableCheck(table, label, "not_found", detail=str(exc))
        raise
    seen = len(page.rows)
    if page.total is None:
        # A full page without a count: more rows than this, how many is unknown.
        return TableCheck(table, label, "readable", rows=seen if seen < _CHECK_ROWS else None)
    if page.total and not seen:
        return TableCheck(
            table, label, "not_allowed", rows=0,
            detail="The table has rows, but none are visible to the ServiceNow user.",
        )
    return TableCheck(table, label, "readable", rows=page.total,
                      partial=seen < min(page.total, _CHECK_ROWS))


def test_connection(conn) -> dict:
    """Sign in and try every table. ``{"status", "error", "tables"}``."""
    tables: list[TableCheck] = []
    error = ""
    try:
        with ServiceNowClient(conn) as client:
            client.login()
            for table, label in (*INVENTORY_TABLES, *DEFINITION_TABLES):
                tables.append(check_table(client, table, label))
    except ServiceNowError as exc:
        error = str(exc)
    readable = sum(t.status == "readable" for t in tables)
    if not error and not readable:
        # The same refusal everywhere is one problem, not nine.
        details = {t.detail for t in tables}
        error = details.pop() if len(details) == 1 else "None of the tables could be read."
    if error:
        status = "failed"
    elif readable < len(tables) or any(t.partial for t in tables):
        status = "partial"
    else:
        status = "ok"
    return {"status": status, "error": error, "tables": [asdict(t) for t in tables]}


# ─── Column listing ──────────────────────────────────────────────────────────

#: Tables whose columns may be listed: CMDB classes, assets, locations,
#: companies, and custom or scoped tables. Not users or system tables.
COLUMN_TABLE_PREFIXES = ("cmdb_", "alm_", "cmn_", "core_", "u_", "x_")

_MAX_PARENTS = 12
_SAMPLE_ROWS = 20
_SAMPLES = 3
_SAMPLE_CHARS = 80
_MAX_CHOICES = 100
_SECRET_NAME = re.compile(r"passw|secret|token|credential|private_key")
#: What a definition table answers when the account may not read it.
_UNREADABLE = ("forbidden", "api_unauthorized", "not_found")


def _optional(client, table, **kwargs) -> list[dict]:
    try:
        return client.read_all(table, **kwargs).rows
    except ServiceNowError as exc:
        if exc.code in _UNREADABLE:
            return []
        raise


def table_chain(client: ServiceNowClient, table: str) -> list[str]:
    """``table`` and the tables it extends, nearest first; only ``table`` when
    the definitions are not readable."""
    chain = [table]
    rows = _optional(client, "sys_db_object", query=f"name={table}",
                     fields=("name", "super_class"), max_rows=1)
    while rows and len(chain) < _MAX_PARENTS:
        parent = cell(rows[0], "super_class")[0]
        if not _SYS_ID.fullmatch(parent):
            break
        rows = _optional(client, "sys_db_object", query=f"sys_id={parent}",
                         fields=("name", "super_class"), max_rows=1)
        name = cell(rows[0], "name")[0] if rows else ""
        if not valid_table(name) or name in chain:
            break
        chain.append(name)
    return chain


def _choices(client, chain: list[str]) -> dict[str, list[dict]]:
    """Active choices per column. The nearest table that defines any wins, as
    in ServiceNow; English labels win over other languages."""
    rows = _optional(client, "sys_choice", query=f"nameIN{','.join(chain)}^inactive=false",
                     fields=("name", "element", "value", "label", "language"), max_rows=5000)
    found: dict[str, dict[str, dict[str, str]]] = {}
    for row in sorted(rows, key=lambda r: cell(r, "language")[0] != "en"):
        table, element = cell(row, "name")[0], cell(row, "element")[0]
        if table in chain and element:
            value = cell(row, "value")[0]
            found.setdefault(element, {}).setdefault(table, {}).setdefault(
                value, cell(row, "label")[1]
            )
    return {
        element: [
            {"value": v, "label": label}
            for v, label in list(by_table[min(by_table, key=chain.index)].items())[:_MAX_CHOICES]
        ]
        for element, by_table in found.items()
    }


def _samples(rows: list[dict], name: str, kind: str) -> list[str]:
    if kind.startswith("password") or _SECRET_NAME.search(name):
        return []
    out: list[str] = []
    for row in rows:
        text = " ".join(cell(row, name)[1].split())
        if len(text) > _SAMPLE_CHARS:
            text = f"{text[:_SAMPLE_CHARS - 1]}…"
        if text and text not in out:
            out.append(text)
            if len(out) == _SAMPLES:
                break
    return out


def list_columns(client: ServiceNowClient, table: str) -> dict:
    """The columns of ``table`` with label, type, choices and sample values.

    Definitions come from ``sys_dictionary``, parents included. A column only
    seen in the sampled records has ``type`` "" - unknown."""
    chain = table_chain(client, table)
    definitions = _optional(
        client, "sys_dictionary",
        query=f"nameIN{','.join(chain)}^elementISNOTEMPTY",
        fields=("name", "element", "column_label", "internal_type", "reference"),
        max_rows=5000,
    )
    # ServiceNow ignores a condition it cannot parse, so re-check the table.
    definitions = [d for d in definitions if cell(d, "name")[0] in chain]
    try:
        sampled = client.page(table, limit=_SAMPLE_ROWS).rows
    except ServiceNowError as exc:
        if not definitions or exc.code not in _UNREADABLE:
            raise
        sampled = []

    columns: dict[str, dict] = {}
    for row in sorted(definitions, key=lambda d: chain.index(cell(d, "name")[0])):
        name = cell(row, "element")[0]
        if not name or name in columns:
            continue
        columns[name] = {
            "name": name,
            "label": cell(row, "column_label")[1] or name,
            "type": cell(row, "internal_type")[0],
            "reference": cell(row, "reference")[0],
            "table": cell(row, "name")[0],
        }
    for row in sampled:
        for name in row:
            columns.setdefault(
                name, {"name": name, "label": name, "type": "", "reference": "", "table": ""}
            )

    choices = _choices(client, chain) if definitions else {}
    for name, column in columns.items():
        column["choices"] = choices.get(name, [])
        column["samples"] = _samples(sampled, name, column["type"])
    return {
        "table": table,
        "parents": chain[1:],
        "definitions_read": bool(definitions),
        "columns": sorted(columns.values(), key=lambda c: (c["label"].lower(), c["name"])),
    }
