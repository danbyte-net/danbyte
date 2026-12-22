"""The HTTP client a script uses to read and write Danbyte data.

Standard library only (``urllib``), so a sandboxed run needs nothing
installed. Every call carries the run token, which is minted as the run-as
user with the script's scope and dies with the run - so tenant scoping,
RBAC and the audit trail are the API's, not a second implementation here.
"""
from __future__ import annotations

import json
import os
import time
import urllib.error
import urllib.parse
import urllib.request
from collections.abc import Iterator
from typing import Any

DEFAULT_TIMEOUT = 60
MAX_PAGE = 1000


class ApiError(RuntimeError):
    """A non-2xx answer. ``status`` and ``detail`` say what went wrong."""

    def __init__(self, status: int, detail: Any, url: str = ""):
        self.status = status
        self.detail = detail
        self.url = url
        super().__init__(f"HTTP {status} from {url}: {detail}")

    @property
    def version(self) -> str:
        """After a 412: the version the object is at now, to write on top of."""
        return self.detail.get("version", "") if isinstance(self.detail, dict) else ""


class Record(dict):
    """One object as the API answered it: a dict, plus the ``version`` it was
    read at. Pass that to ``update`` or ``delete`` to be refused when somebody
    changed the object since. A row of a list has none (``""``)."""

    version: str = ""

    #: The change set this write was proposed in, ``{id, name, url, detail}``, or
    #: None when it is live. A script that may only propose always gets one: its
    #: object exists only in that set until a person merges it.
    change_set: dict | None = None

    @property
    def proposed(self) -> bool:
        return self.change_set is not None


def _retry_after(headers) -> float:
    """Seconds a 429's ``Retry-After`` asks for, 1 to 30."""
    try:
        return min(max(float((headers or {}).get("Retry-After") or 1), 1.0), 30.0)
    except (TypeError, ValueError):
        return 1.0


def _endpoint(kind: str) -> str:
    """``"devices"`` and ``"device"`` both reach ``/api/devices/``."""
    kind = str(kind).strip().strip("/")
    if not kind:
        raise ValueError("Pass an object type, e.g. 'devices'.")
    return kind if kind.endswith("s") else kind + "s"


def _no_cursor(exc: ApiError) -> bool:
    """Whether a list refused ``cursor`` itself, not one of the filters."""
    if exc.status != 400 or not isinstance(exc.detail, dict):
        return False
    return "cursor" in exc.detail or exc.detail.get("unknown") == ["cursor"]


class Client:
    """Reads ``DANBYTE_URL`` and ``DANBYTE_TOKEN`` from the environment.
    Construct your own only to reach a second install."""

    def __init__(self, url: str = "", token: str = "", *, timeout: int = DEFAULT_TIMEOUT,
                 retries: int = 2):
        self.url = (url or os.environ.get("DANBYTE_URL", "")).rstrip("/")
        self.token = token or os.environ.get("DANBYTE_TOKEN", "")
        self.timeout = timeout
        self.retries = retries
        self._told: set = set()

    # ─── plumbing ───────────────────────────────────────────────────────

    def request(self, method: str, path: str, *, params: dict | None = None,
                data: Any = None, version: str = "") -> Any:
        if not self.url:
            raise ApiError(0, "No Danbyte URL - DANBYTE_URL is not set.")
        path = path if path.startswith("/") else f"/api/{path}"
        if params:
            clean = {k: v for k, v in params.items() if v is not None}
            if clean:
                path += ("&" if "?" in path else "?") + urllib.parse.urlencode(clean, doseq=True)
        body = None if data is None else json.dumps(data).encode()
        req = urllib.request.Request(self.url + path, method=method.upper(), data=body)
        req.add_header("Accept", "application/json")
        if body is not None:
            req.add_header("Content-Type", "application/json")
        if self.token:
            req.add_header("Authorization", f"Token {self.token}")

        if version:
            req.add_header("If-Match", version)

        last: Exception | None = None
        for attempt in range(self.retries + 1):
            try:
                with urllib.request.urlopen(req, timeout=self.timeout) as resp:
                    raw = resp.read()
                    if not raw:
                        return None
                    got = json.loads(raw)
                    if not isinstance(got, dict):
                        return got
                    tag = (getattr(resp, "headers", None) or {}).get("ETag")
                    into = got.get("change_set") if got.get("proposed") is True else None
                    if tag or into:
                        got = Record(got)
                        got.version = tag or ""
                        got.change_set = into
                    if into:
                        self._say_proposed(into)
                    return got
            except urllib.error.HTTPError as exc:
                raw = exc.read()
                try:
                    detail = json.loads(raw)
                except ValueError:
                    detail = raw[:500].decode(errors="replace")
                # 4xx is the caller's problem; only retry server/transport
                # errors, and a 429 (too many large pages at once, #452) after
                # the wait it names.
                if exc.code == 429 and attempt < self.retries:
                    time.sleep(_retry_after(exc.headers))
                    last = exc
                    continue
                if exc.code < 500 or attempt == self.retries:
                    raise ApiError(exc.code, detail, path) from None
                last = exc
            except urllib.error.URLError as exc:
                if attempt == self.retries:
                    raise ApiError(0, f"could not reach Danbyte: {exc.reason}", path) from None
                last = exc
            time.sleep(0.5 * (attempt + 1))
        raise ApiError(0, str(last), path)

    def _say_proposed(self, into: dict) -> None:
        """Once per change set, in the run's log: nothing of this is live."""
        if into.get("id") in self._told:
            return
        self._told.add(into.get("id"))
        print(f"{into.get('detail')} {into.get('url', '')}", flush=True)

    def _local(self, link: str) -> str:
        """A ``next`` link as a path on this install. Behind a proxy it may
        name another scheme or host than the one we were given."""
        if link.startswith(self.url):
            return link[len(self.url):]
        parts = urllib.parse.urlsplit(link)
        return parts.path + (f"?{parts.query}" if parts.query else "")

    # ─── CRUD ───────────────────────────────────────────────────────────

    def each(self, kind: str, **filters) -> Iterator[dict]:
        """Every matching object, one at a time, in order of id. Reads with a
        cursor, so rows added or deleted meanwhile never make it miss or repeat
        one that was there all along, and holds one page in memory::

            for port in db.each("interfaces", device=device["id"]):
                ...
        """
        params = {"page_size": MAX_PAGE, **filters, "cursor": ""}
        path = f"/api/{_endpoint(kind)}/"
        try:
            page = self.request("GET", path, params=params)
        except ApiError as exc:
            if not _no_cursor(exc):
                raise
            # An install before 0.22, or one of the few lists that only page.
            del params["cursor"]
            page = self.request("GET", path, params=params)
        while True:
            if isinstance(page, list):
                yield from page
                return
            yield from page.get("results") or []
            nxt = page.get("next")
            if not nxt:
                return
            # The `next` link carries the filters.
            page = self.request("GET", self._local(nxt))

    def list(self, kind: str, *, limit: int | None = None, **filters) -> list[dict]:
        """Every matching object, following pagination, in the list's own order.
        Filters are the same query parameters the UI uses:
        ``db.list("devices", site="aarhus")``. Pages are counted by number, so
        a row deleted while it reads can make it miss another; a sync that must
        have every row reads with :meth:`each`."""
        out: list[dict] = []
        # The page size is ours to name: a list without it answers a small
        # default page, and walking that would take many more requests.
        params = {**filters, "page_size": min(limit or MAX_PAGE, MAX_PAGE)}
        path = _endpoint(kind) + "/"
        while True:
            page = self.request("GET", path, params=params)
            params = None  # the `next` link carries them
            if isinstance(page, list):
                out.extend(page)
                break
            out.extend(page.get("results") or [])
            nxt = page.get("next")
            if not nxt or (limit and len(out) >= limit):
                break
            path = self._local(nxt)
        return out[:limit] if limit else out

    def get(self, kind: str, id_: str) -> dict:
        return self.request("GET", f"{_endpoint(kind)}/{id_}/")

    def create(self, kind: str, data: dict) -> dict:
        return self.request("POST", f"{_endpoint(kind)}/", data=data)

    def update(self, kind: str, id_: str, data: dict, *, version: str = "") -> dict:
        """Partial update. With the ``version`` the object was read at, an
        object changed since is left alone: :class:`ApiError` 412."""
        return self.request("PATCH", f"{_endpoint(kind)}/{id_}/", data=data, version=version)

    def delete(self, kind: str, id_: str, *, version: str = "") -> dict | None:
        """Delete, ``version`` as in :meth:`update`. None, or the
        :class:`Record` of the proposal when the script may only propose."""
        return self.request("DELETE", f"{_endpoint(kind)}/{id_}/", version=version)

    def search(self, q: str, *, kind: str = "", limit: int = 50) -> list[dict]:
        """The global search, same ranking as the palette."""
        page = self.request("GET", "search/", params={"q": q, "type": kind or None, "limit": limit})
        return (page or {}).get("results") or []


db = Client()
