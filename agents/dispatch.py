"""Calling Danbyte's own API on the assistant's behalf.

Every tool goes through the type's registered DRF viewset with the token's
user and tenant, via ``APIRequestFactory`` + ``force_authenticate``. So
filters, serializers, RBAC, site scoping, audit and journal behave exactly
as they do for the same person in the browser - there is no second
implementation of any of it here, and nothing to drift.

On top of that this module adds three things the API does not need but an
assistant does: a row cap with an honest ``truncated`` flag, the tenant's
``allowed_types`` narrowing, and a secret-field blocklist as defence in
depth behind the serializers' own ``write_only``.
"""
from __future__ import annotations

import json
import logging
from functools import lru_cache
from typing import Any, NamedTuple

from rest_framework.permissions import SAFE_METHODS
from rest_framework.test import APIRequestFactory, force_authenticate

from auth_api import rbac
from auth_api.object_types import model_for
from core.public_url import own_host
from core.secret_fields import is_secret_field

from . import write_types

logger = logging.getLogger(__name__)


class _Factory(APIRequestFactory):
    """Requests under a host of this installation. A list with a next page puts
    the host in a link, and Django refuses the test client's made-up one."""

    def _base_environ(self, **request):
        return super()._base_environ(**{"HTTP_HOST": own_host(), **request})


_factory = _Factory()

# Keys never returned, whatever a serializer says. Credentials are already
# write-only in the serializers; this is the belt to those braces, and it
# also drops shapes an assistant has no use for.
_ALWAYS_STRIP = {
    "permissions", "password", "secret", "secrets", "token", "api_key",
    "private_key", "secret_params", "psk", "ppk", "key_hash",
}
_DROP_SUFFIXES = ("_thumbnail",)


class ToolError(Exception):
    """A refusal the assistant should read and act on."""


class MissingTags(ToolError):
    """A write names tags that aren't there."""

    def __init__(self, names: list[str]):
        self.names = names
        super().__init__(
            f"Nothing was saved. There is no tag called {', '.join(map(repr, names))}. "
            "Make it with `create(type=\"tag\", payload={\"name\": ...})`, then do this again.")


# ─── routing ────────────────────────────────────────────────────────────────

# Every DRF router in the tree, with the path it is mounted under. The main
# API router is not the only one: monitoring owns alerts, checks and SNMP,
# and "which hosts are down" is the whole point of asking an assistant.
_ROUTER_MODULES = (
    ("", "api.api_urls"),
    ("monitoring/", "monitoring.api_urls"),
    ("planning/", "planning.api_urls"),
    ("backups/", "backups.api_urls"),
    ("scripts/", "scripting.api_urls"),
    ("", "blueprints.api_urls"),
    ("oncall/", "oncall.urls"),
    ("problems/", "problems.urls"),
)


@lru_cache(maxsize=1)
def _routes() -> dict[str, tuple[str, Any]]:
    """``slug -> (url path, viewset)`` for every routed type.

    Composed from the routers and the object-type registry, the two sources
    ``api/editable_fields.py`` already uses; no single helper maps a slug to
    its endpoint.
    """
    from importlib import import_module

    out: dict[str, tuple[str, Any]] = {}
    aliases: dict[str, tuple[str, Any]] = {}
    for mount, module_path in _ROUTER_MODULES:
        try:
            router = import_module(module_path).router
        except Exception:  # noqa: BLE001 - an app without a router is fine
            logger.warning("no router in %s", module_path)
            continue
        for prefix, viewset, _basename in router.registry:
            qs = getattr(viewset, "queryset", None)
            if qs is None:
                continue
            # A router registered at "" (scripts) makes mount+prefix end in
            # a slash; every caller appends one, so trim it here.
            entry = (f"{mount}{prefix}".rstrip("/"), viewset)
            # The model's own name is authoritative. `rbac_object_type` is a
            # permission label, not an identity: script runs carry "script"
            # so they share the script's permission, and letting that win
            # pointed the slug at a read-only run list.
            out.setdefault(qs.model._meta.model_name, entry)
            label = getattr(viewset, "rbac_object_type", None)
            if label:
                aliases.setdefault(label, entry)
    for slug, entry in aliases.items():
        out.setdefault(slug, entry)
    return out


def known_types() -> list[str]:
    return sorted(_routes())


def _normalise(slug: str) -> str:
    """An assistant will reach for "devices" or "Device" first; accept both."""
    raw = (slug or "").strip().lower().replace(" ", "").replace("-", "").replace("_", "")
    routes = _routes()
    for candidate in (raw, raw.rstrip("s"), raw + "s"):
        if candidate in routes:
            return candidate
    return raw


def resolve(slug: str, settings_row=None) -> tuple[str, str, Any]:
    """``(slug, prefix, viewset)``, honouring the tenant's allowed types."""
    resolved = _normalise(slug)
    entry = _routes().get(resolved)
    if entry is None:
        raise ToolError(
            f"Unknown object type '{slug}'. Call `types` to see what this token can read."
        )
    allowed = [_normalise(t) for t in (getattr(settings_row, "allowed_types", None) or [])]
    if allowed and resolved not in allowed:
        raise ToolError(f"Agent access here is limited to: {', '.join(sorted(allowed))}.")
    return resolved, entry[0], entry[1]


def resolve_for_write(slug: str, settings_row, payload=None) -> tuple[str, str, Any]:
    """:func:`resolve`, for a type a tool may write. Live or into a change set
    makes no difference (:mod:`agents.write_types`)."""
    resolved, prefix, viewset = resolve(slug, settings_row)
    reason = write_types.why_not(resolved, payload)
    if reason:
        raise ToolError(reason)
    return resolved, prefix, viewset


# ─── result cleaning ────────────────────────────────────────────────────────

@lru_cache(maxsize=256)
def secret_field_names(model) -> frozenset[str]:
    """The fields the secret classifier flags on ``model``; none for None.
    The call log masks by these names as well as by what a key looks like."""
    if model is None:
        return frozenset()
    names: set[str] = set()
    for field in model._meta.concrete_fields:
        try:
            secret = is_secret_field(model, field)
        except Exception:  # noqa: BLE001 - a classifier hiccup must fail closed
            secret = True
        if secret:
            names.add(field.name)
            names.add(field.attname)
    return frozenset(names)


def clean(value: Any, model=None) -> Any:
    """Drop secret and noisy keys from a serialized payload, recursively."""
    return _clean(value, secret_field_names(model))


def _clean(value: Any, secret_names: frozenset[str]) -> Any:
    if isinstance(value, list):
        return [_clean(v, secret_names) for v in value]
    if not isinstance(value, dict):
        return value
    out: dict[str, Any] = {}
    for key, val in value.items():
        if key in _ALWAYS_STRIP or key in secret_names:
            continue
        if any(key.endswith(sfx) for sfx in _DROP_SUFFIXES):
            continue
        out[key] = _clean(val, frozenset())
    return out


def rows_of(payload) -> list:
    if isinstance(payload, list):
        return payload
    if isinstance(payload, dict):
        return payload.get("results") or []
    return []


def count_of(payload, rows: list) -> int:
    if isinstance(payload, dict) and isinstance(payload.get("count"), int):
        return payload["count"]
    return len(rows)


# ─── the calls ──────────────────────────────────────────────────────────────

class Principal(NamedTuple):
    """Who a tool acts as, and what it may write. Every field is asked for, so
    a caller that leaves the mode out does not run."""

    user: Any
    token: Any
    tenant: Any
    #: ``read``, ``propose`` or ``full`` (auth_api.write_modes).
    mode: str
    #: Who proposes, and the set a person chose for it (planning.proposing).
    proposer: Any = None
    into: str | None = None


def _dispatch(principal, viewset, actions: dict, request, **kwargs):
    from django.core.exceptions import ValidationError
    from django.db.utils import DataError

    force_authenticate(request, user=principal.user, token=principal.token)
    if principal.token is None:
        # No session came with the request: the tenant the person is in, not
        # their home one.
        request.session = {"current_tenant_id": str(principal.tenant.pk)}
    try:
        response = _answer(principal, viewset, actions, request, kwargs)
        if hasattr(response, "render") and not getattr(response, "is_rendered", True):
            response.render()
    except (ValidationError, DataError, ValueError) as exc:
        # A bad value reaching the ORM: report it, never a traceback - nor the
        # database's own text, which names tables and column types.
        from core.errors import public_error

        detail = getattr(exc, "messages", None) or [public_error(
            exc, "A value does not fit the field it is meant for.", expected=ValueError,
        )]
        raise ToolError("; ".join(str(m) for m in detail)[:300]) from exc
    return response.status_code, getattr(response, "data", None)


def _answer(principal, viewset, actions, request, kwargs):
    """The view's answer, or that of the change set the write goes into. These
    calls go straight to the view, so what the middleware does for a request
    is done here."""
    from auth_api.write_modes import FULL, PROPOSE
    from planning.proposing import decide, only_asks, with_its_set

    view = viewset.as_view(actions)
    if principal.mode == PROPOSE and request.method in SAFE_METHODS:
        # What it proposed a moment ago can be found again, marked in_change_set.
        got = with_its_set(request, principal.proposer, view, kwargs, into=principal.into)
        if got is not None:
            return got
    if request.method not in SAFE_METHODS and principal.mode != FULL:
        if only_asks(viewset, actions[request.method.lower()]):
            return view(request, **kwargs)
        if principal.mode != PROPOSE or principal.proposer is None:
            raise ToolError("Nothing may be written from here.")
        got = decide(request, principal.proposer, viewset, actions[request.method.lower()],
                     kwargs, into=principal.into)
        if got is not None:
            if not hasattr(got, "data"):
                got.data = json.loads(got.content)
            return got
    return view(request, **kwargs)


def _refuse(status: int, payload, *, slug: str, what: str) -> None:
    """Turn an API refusal into something an assistant can act on.

    A row it may not see reads as "not found", never "forbidden", so the
    endpoint never confirms that an object exists.
    """
    if status < 400:
        return
    detail = ""
    if isinstance(payload, dict):
        detail = str(payload.get("detail") or "")
        if not detail:
            detail = "; ".join(f"{k}: {v}" for k, v in list(payload.items())[:6])
    elif payload:
        detail = str(payload)[:300]
    if status in (403, 404):
        raise ToolError(detail or f"No {slug} matching {what}, or not visible to this token.")
    raise ToolError(detail or f"The request failed ({status}).")


# Filters an assistant reaches for by name, and the type each names. The API
# wants an id, so a name is looked up first - otherwise every question about
# "devices at Aalborg" costs a round trip to find a UUID, and often fails.
_NAME_FILTERS = {
    "site": "site", "location": "location", "rack": "rack", "role": "devicerole",
    "device_role": "devicerole", "tenant": "tenant", "manufacturer": "manufacturer",
    "platform": "platform", "cluster": "cluster", "device": "device",
    "device_type": "devicetype", "vrf": "vrf", "provider": "provider",
    "region": "region", "type": None,  # `type` is the object type, never a filter
}


def _resolve_names(principal, filters: dict, settings_row) -> dict:
    """Turn ``{"site": "Aalborg"}`` into ``{"site_id": "<uuid>"}``."""
    out: dict = {}
    for key, value in (filters or {}).items():
        target = _NAME_FILTERS.get(key)
        if not target or not isinstance(value, str) or _looks_like_id(value):
            out[key] = value
            continue
        try:
            _slug, prefix, viewset = resolve(target, settings_row)
            status, payload = _list_rows(principal, viewset, prefix, {"name": value}, SCAN_PAGE)
        except Exception:  # noqa: BLE001 - fall back to passing it through
            out[key] = value
            continue
        rows = [r for r in rows_of(payload)
                if str(r.get("name", "")).lower() == value.lower()] if status < 400 else []
        if len(rows) == 1:
            out[f"{key}_id"] = str(rows[0]["id"])
        else:
            out[key] = value
    return out


# The rows a filter, a grouping or a by-name lookup reads. Many list endpoints
# do not filter server-side, and one that is quietly ignored would hand the
# model the whole table, so these match in Python over the rows they read. The
# rows come in pages of at most the API's cap (#452), so a lower cap never
# shortens a scan.
SCAN_PAGE = 10000


def _list_rows(principal, viewset, prefix: str, params: dict, want: int):
    """``(status, payload)`` for the first ``want`` rows of a list, read page
    by page, at most ``API_MAX_PAGE_SIZE`` rows a page (#452). ``payload`` is
    the first page with every row read in ``results``; an error, or a
    response that does not page, comes back as it was answered."""
    from django.conf import settings

    size = max(1, min(want, settings.API_MAX_PAGE_SIZE))
    head = None
    rows: list = []
    page = 1
    while True:
        request = _factory.get(f"/api/{prefix}/", {**params, "page_size": size, "page": page})
        status, payload = _dispatch(principal, viewset, {"get": "list"}, request)
        if status >= 400 or not isinstance(payload, dict) or "results" not in payload:
            if head is None:
                return status, payload
            break
        head = head or payload
        rows += payload.get("results") or []
        if not payload.get("next") or len(rows) >= want:
            break
        page += 1
    return 200, {**head, "results": rows[:want]}


def _probes(key: str) -> tuple[str, ...]:
    """The names a row may carry ``key`` under."""
    return key, f"{key}_name", f"{key}_id", key.removesuffix("_id")


def _bound(row: dict, key: str) -> tuple[str, bool] | None:
    """``(field, is_least)`` for a key such as ``utilisation_pct_min``."""
    for end, least in (("_min", True), ("__gte", True), ("_max", False), ("__lte", False)):
        if key.endswith(end) and key not in row and key.removesuffix(end) in row:
            return key.removesuffix(end), least
    return None


def _check_filters(rows: list, wanted: dict) -> None:
    """Refuse a filter on what no row carries: left out, every row would read
    as a match."""
    if not rows:
        return
    unknown = [k for k in wanted
               if not any(_bound(r, k) or any(p in r for p in _probes(k)) for r in rows)]
    if unknown:
        raise ToolError(
            f"There is no {', '.join(unknown)} to filter on. "
            f"There is: {', '.join(sorted(rows[0]))}. "
            "For a number, add _min or _max to the name.")


def _matches(row: dict, key: str, wanted) -> bool:
    """Does this row satisfy ``key == wanted``, by id or by name? Or reach
    a ``_min`` and stay under a ``_max``.

    A row where the field exists but is empty does *not* match: asking for
    devices at Aalborg must not return the ones with no site at all.
    """
    bound = _bound(row, key)
    if bound:
        field, least = bound
        try:
            value, limit = float(row[field]), float(wanted)
        except (TypeError, ValueError):
            return False
        return value >= limit if least else value <= limit
    text = str(wanted).strip().lower()
    candidates: list = []
    for probe in _probes(key):
        if probe not in row:
            continue
        value = row[probe]
        if isinstance(value, dict):
            candidates += [value.get(k) for k in ("id", "name", "display", "address", "slug")]
        elif isinstance(value, list):
            for item in value:
                candidates += (
                    [item.get(k) for k in ("id", "name", "slug")]
                    if isinstance(item, dict) else [item]
                )
        elif value is not None:
            candidates.append(value)
    return any(str(c).strip().lower() == text for c in candidates if c is not None)


def list_objects(principal, slug: str, filters: dict, *, limit: int, cursor: int = 0,
                 settings_row=None) -> dict:
    resolved, prefix, viewset = resolve(slug, settings_row)
    wanted = {k: v for k, v in
              _resolve_names(principal, filters or {}, settings_row).items()
              if v is not None}
    # Filters are matched here, not passed on. Most list endpoints ignore an
    # unknown parameter, and the ones that do read it raise on a value that
    # is not a UUID - so a filter by name used to surface as a crash.
    # Every row counts then: one past the rows read would be missing unnoticed.
    want = SCAN_PAGE if wanted else min(cursor + limit + 1, SCAN_PAGE)
    # The list endpoints page by number, so ask for the rows up to the cursor
    # plus this batch and skip to the cursor here (#447), in pages the API's
    # cap allows (#452).
    status, payload = _list_rows(principal, viewset, prefix, {}, want)
    _refuse(status, payload, slug=resolved, what="those filters")
    rows = rows_of(payload)
    every = count_of(payload, rows)
    note = ""
    if wanted:
        before = rows
        _check_filters(rows, wanted)
        rows = [r for r in rows if all(_matches(r, k, v) for k, v in wanted.items())]
        if not rows and before:
            note = _emptied_by(before, filters or {}, wanted)
        if every > want:
            note = " ".join(filter(None, [note, (
                f"Only {want} of {every} rows were read, so there can be more.")]))
    matched = len(rows)
    rows = rows[cursor:]
    truncated = len(rows) > limit
    rows = rows[:limit]
    model = viewset.queryset.model
    out = {
        "type": resolved,
        "rows": [_with_url(clean(r, model), resolved) for r in rows],
        "returned": len(rows),
        "total": matched if wanted else every,
        "truncated": truncated,
        "next_cursor": (cursor + limit) if truncated else None,
    }
    if note:
        out["note"] = note
    return out


def _emptied_by(rows: list, asked: dict, wanted: dict) -> str:
    """Which filter left no rows, applied one at a time in the order given.
    A typo'd name otherwise reads as "there are none"."""
    left = rows
    for key, value in wanted.items():
        narrowed = [r for r in left if _matches(r, key, value)]
        if not narrowed:
            name = key.removesuffix("_id") if key.endswith("_id") and key not in asked else key
            shown = asked.get(name, value)
            return (f"No row matched {name}={shown!r} ({len(left)} rows matched before "
                    "it). Check the spelling, or search for the value - zero rows is "
                    "not proof none exists.")
        left = narrowed
    return ""


# Where an object lives in the web app, so an answer can link to it. Only
# the types with a detail page; anything else simply gets no link.
_ROUTES_UI = {
    "device": "devices", "virtualmachine": "virtual-machines", "site": "sites",
    "location": "locations", "rack": "racks", "prefix": "prefixes",
    "ipaddress": "ips", "iprange": "ip-ranges", "vlan": "vlans", "vrf": "vrfs",
    "circuit": "circuits", "provider": "providers", "cluster": "clusters",
    "devicetype": "device-types", "manufacturer": "manufacturers",
    "tenant": "tenants", "interface": "interfaces", "cable": "cables",
    "tunnel": "tunnels", "aggregate": "aggregates", "region": "regions",
    "contact": "contacts", "platform": "platforms", "script": "scripts",
    "blueprint": "blueprints", "blueprintdeployment": "blueprint-deployments",
}


def _with_url(row: dict, slug: str) -> dict:
    route = _ROUTES_UI.get(slug)
    if route and isinstance(row, dict) and row.get("id"):
        row = {**row, "url": f"/{route}/{row['id']}"}
    return row


def get_object(principal, slug: str, ident: str, *, settings_row=None) -> dict:
    resolved, prefix, viewset = resolve(slug, settings_row)
    model = viewset.queryset.model
    pk = _identify(principal, resolved, prefix, viewset, ident, settings_row)
    request = _factory.get(f"/api/{prefix}/{pk}/")
    status, payload = _dispatch(principal, viewset, {"get": "retrieve"}, request, pk=pk)
    _refuse(status, payload, slug=resolved, what=ident)
    return {"type": resolved, "object": _with_url(clean(payload, model), resolved)}


def id_of(principal, slug: str, ident: str, settings_row=None) -> str:
    """The id of an object named by name or id - what a payload needs when
    the assistant only has what a person would say."""
    resolved, prefix, viewset = resolve(slug, settings_row)
    return _identify(principal, resolved, prefix, viewset, ident, settings_row)


def _identify(principal, slug: str, prefix: str, viewset, ident: str, settings_row) -> str:
    """Accept a UUID, a numeric id, or an exact name - an assistant that just
    read a name should not have to look up the id first."""
    text = str(ident or "").strip()
    if not text:
        raise ToolError("Pass an id or a name.")
    if _looks_like_id(text):
        return text
    # `cid` is a circuit's identity the way `name` is a device's.
    for field in ("name", "numid", "cid", "address", "prefix", "slug"):
        try:
            status, payload = _list_rows(principal, viewset, prefix, {field: text}, SCAN_PAGE)
        except Exception:  # noqa: BLE001 - the type may not filter on that field
            continue
        if status >= 400:
            continue
        rows = rows_of(payload)
        exact = [r for r in rows if str(r.get(field, "")).lower() == text.lower()]
        if len(exact) == 1:
            return str(exact[0]["id"])
        if len(exact) > 1:
            raise ToolError(f"More than one {slug} is called {text!r}; pass its id.")
    near = _did_you_mean(principal, slug, prefix, viewset, text, settings_row)
    if near:
        raise ToolError(
            f"There is no {slug} called {text!r}. Did you mean {near}? "
            f"Use the exact name or the id."
        )
    raise ToolError(
        f"No {slug} called {text!r}. Check the spelling, or call "
        f"`list(type=\"{slug}\")` to see what exists."
    )


def _did_you_mean(principal, slug, prefix, viewset, text, settings_row) -> str:
    """The closest names this caller can actually see.

    A typo used to come back as "not visible to this token", which reads as
    a permissions problem and sends the reader off to find an admin.
    """
    import difflib

    try:
        request = _factory.get(f"/api/{prefix}/", {"page_size": 500})
        status, payload = _dispatch(principal, viewset, {"get": "list"}, request)
        if status >= 400:
            return ""
        names = [
            str(r.get("name") or r.get("address") or r.get("prefix") or "")
            for r in rows_of(payload)
        ]
    except Exception:  # noqa: BLE001 - a suggestion is a nicety
        return ""
    names = [n for n in names if n]
    close = difflib.get_close_matches(text, names, n=3, cutoff=0.6)
    if not close:
        lowered = text.lower()
        close = [n for n in names if lowered in n.lower()][:3]
    return ", ".join(f"{n!r}" for n in close)


def _looks_like_id(text: str) -> bool:
    import uuid

    if text.isdecimal():
        return True
    try:
        uuid.UUID(text)
    except ValueError:
        return False
    return True


def _refuse_masked(payload, slug: str) -> None:
    """"•••" is how Danbyte shows a secret it hides, never one to store."""
    from .redact import hidden_values

    names = hidden_values(payload, slug)
    if names:
        raise ToolError(
            f"{', '.join(names)}: ••• stands for a hidden value and can't be saved. Leave "
            "the field out to keep what is stored, or ask the person for the real value."
        )


def _proposal(body, what: str = "") -> dict | None:
    """What a tool answers for a write that went into a change set. It never
    says created, updated or deleted, so a model can't take it for done."""
    cs = body.get("change_set") if isinstance(body, dict) else None
    if not cs:
        return None
    return {
        "proposed": what, "saved": False,
        "change_set": {"id": cs["id"], "name": cs["name"], "url": f"/change-sets/{cs['id']}"},
        "tell_the_person": (
            f"I've put this in change set [{cs['name']}](/change-sets/{cs['id']}) for review. "
            "Nothing is live until it is merged."),
    }


def _done(body, viewset, slug: str, what: str) -> dict:
    model = viewset.queryset.model
    proposal = _proposal(body, what.removesuffix("d"))
    if proposal is None:
        return {"type": slug, "object": _with_url(clean(body, model), slug), what: True}
    # No link to the object: a new one has no page before the merge.
    shown = {k: v for k, v in body.items() if k not in ("change_set", "proposed")}
    new = what == "created"
    return {"type": slug,
            "object": clean(shown, model) if new else _with_url(clean(shown, model), slug),
            **proposal}


# Types whose endpoint reads more from a write than its serializer names.
_READS_MORE = frozenset({
    "applicationflowrequirement", "certificate"})


def _refuse_unsaved(principal, viewset, slug: str, action: str, payload) -> None:
    """The API leaves out a field it does not take and answers with success,
    and an assistant then says it was done. So it is told before the write."""
    from rest_framework.request import Request

    if not isinstance(payload, dict) or not payload:
        return
    view = viewset()
    view.action, view.kwargs, view.format_kwarg = action, {}, None
    view.request = Request(_factory.get("/"))
    view.request.user, view.request.auth = principal.user, principal.token
    try:
        fields = view.get_serializer_class()().fields
    except Exception:  # noqa: BLE001 - the write itself still checks the values
        logger.warning("the fields of %s could not be read", slug, exc_info=True)
        return
    takes = {name for name, f in fields.items() if not f.read_only}
    # A list the serializer reads from what was sent, though the field is for reading.
    # And a slug is made from the name: sending one says nothing else.
    takes |= {"rules", "redistributions", "slug"} & set(fields)
    wrong = [k for k in payload if k not in takes
             and (k in fields or slug not in _READS_MORE)]
    if not wrong:
        return
    said = []
    for key in wrong:
        by_id = next((n for n in (f"{key}_id", f"{key}_ids", f"{key.removesuffix('s')}_ids")
                      if n in takes), None)
        said.append(f"{key} (use {by_id}, with the id)" if by_id else key)
    raise ToolError(f"Nothing was saved. {slug} does not take: {', '.join(said)}. "
                    "Call `explain` for the fields it takes.")


def _tag_ids(principal, names, settings_row) -> list[str]:
    """The ids of tags given by name or id."""
    names = [names] if isinstance(names, str) else list(names or [])
    names = [str(n.get("name") or n.get("id") or "") if isinstance(n, dict) else str(n)
             for n in names]
    if not names:
        return []
    _slug, prefix, viewset = resolve("tag", settings_row)
    status, payload = _list_rows(principal, viewset, prefix, {}, SCAN_PAGE)
    _refuse(status, payload, slug="tag", what="those names")
    known: dict[str, str] = {}
    for row in rows_of(payload):
        for key in (row.get("slug"), row.get("name"), row.get("id")):
            known[str(key).strip().lower()] = str(row["id"])
    missing = [n for n in names if n.strip().lower() not in known]
    if missing:
        raise MissingTags(missing)
    return list(dict.fromkeys(known[n.strip().lower()] for n in names))


def create_object(principal, slug: str, payload: dict, *, settings_row=None) -> dict:
    resolved, prefix, viewset = resolve_for_write(slug, settings_row, payload)
    _refuse_masked(payload, resolved)
    if isinstance(payload, dict) and payload.get("tags") and "tag_ids" not in payload:
        payload = {**payload, "tag_ids": _tag_ids(principal, payload["tags"], settings_row)}
        del payload["tags"]
    _refuse_unsaved(principal, viewset, resolved, "create", payload)
    request = _factory.post(f"/api/{prefix}/", payload or {}, format="json")
    status, body = _dispatch(principal, viewset, {"post": "create"}, request)
    _refuse(status, body, slug=resolved, what="that payload")
    return _done(body, viewset, resolved, "created")


def post_action(principal, slug: str, action: str, payload: dict, *,
                settings_row=None) -> dict:
    """A list-level POST action of a type's viewset (``check`` on
    blueprints), as the caller: the action's own RBAC and validation."""
    resolved, prefix, viewset = resolve(slug, settings_row)
    url_path = getattr(getattr(viewset, action, None), "url_path", None)
    if not url_path:
        raise ToolError(f"{resolved} has no {action} action.")
    request = _factory.post(f"/api/{prefix}/{url_path}/", payload or {}, format="json")
    status, body = _dispatch(principal, viewset, {"post": action}, request)
    _refuse(status, body, slug=resolved, what="that request")
    return body


def update_object(principal, slug: str, ident: str, payload: dict, *, settings_row=None,
                  add_tags=None, remove_tags=None) -> dict:
    """``add_tags`` and ``remove_tags`` are names; the other tags stay."""
    resolved, prefix, viewset = resolve_for_write(slug, settings_row, payload)
    _refuse_masked(payload, resolved)
    if isinstance(payload, dict):
        payload = dict(payload)
        add_tags = payload.pop("add_tags", None) or add_tags
        remove_tags = payload.pop("remove_tags", None) or remove_tags
        if "tags" in payload:
            raise ToolError("Nothing was saved. Tags are changed with `add_tags` and "
                            "`remove_tags`, which take names and leave the other tags.")
    pk = _identify(principal, resolved, prefix, viewset, ident, settings_row)
    if add_tags or remove_tags:
        try:
            remove = _tag_ids(principal, remove_tags, settings_row)
        except MissingTags as exc:
            raise ToolError("Nothing was saved. There is no tag called "
                            f"{', '.join(map(repr, exc.names))} to remove.") from None
        add = _tag_ids(principal, add_tags, settings_row)
        now = get_object(principal, resolved, pk, settings_row=settings_row)["object"]
        has = [str(t["id"]) for t in now.get("tags") or [] if isinstance(t, dict)]
        payload = {**(payload or {}), "tag_ids": [
            i for i in dict.fromkeys([*has, *add]) if i not in remove]}
    _refuse_unsaved(principal, viewset, resolved, "partial_update", payload)
    request = _factory.patch(f"/api/{prefix}/{pk}/", payload or {}, format="json")
    status, body = _dispatch(
        principal, viewset, {"patch": "partial_update"}, request, pk=pk
    )
    _refuse(status, body, slug=resolved, what=ident)
    return _done(body, viewset, resolved, "updated")


def label_of(row: dict) -> str:
    """What a person calls an object: a delete has to repeat it."""
    return str(row.get("name") or row.get("address") or row.get("prefix") or "")


def delete_object(principal, slug: str, ident: str, confirm: str, *, settings_row=None,
                  sure: bool = False) -> dict:
    """``sure``: a person pressed Delete under the object's name, which may be
    empty for a cable (``assistant.asking``)."""
    resolved, prefix, viewset = resolve_for_write(slug, settings_row)
    pk = _identify(principal, resolved, prefix, viewset, ident, settings_row)
    current = get_object(principal, resolved, pk, settings_row=settings_row)["object"]
    label = label_of(current)
    if (confirm or "").strip() != label.strip() or not (confirm or sure):
        raise ToolError(
            f"To delete this {resolved}, pass confirm={label!r} - the object's own name."
        )
    request = _factory.delete(f"/api/{prefix}/{pk}/")
    status, body = _dispatch(principal, viewset, {"delete": "destroy"}, request, pk=pk)
    _refuse(status, body, slug=resolved, what=ident)
    if _proposal(body):
        return {"type": resolved, "id": pk, "was": label, **_proposal(body, "delete")}
    return {"type": resolved, "id": pk, "deleted": True, "was": label}


# ─── helpers the tools share ────────────────────────────────────────────────

def can(user, tenant, slug: str, action: str) -> bool:
    return rbac.has_action(user, tenant, slug, action)


def model_of(slug: str):
    return model_for(_normalise(slug))


def visible_count(user, tenant, slug: str) -> int | None:
    """How many rows of ``slug`` this token can see, or None when the type
    has no tenant field to scope by."""
    model = model_of(slug)
    if model is None:
        return None
    qs = model._default_manager.all()
    if any(f.name == "tenant" for f in model._meta.concrete_fields) and tenant is not None:
        qs = qs.filter(tenant=tenant)
    try:
        return rbac.restrict_queryset(qs, user, tenant, _normalise(slug), "view").count()
    except Exception:  # noqa: BLE001 - a count is a nicety, never worth a 500
        return None
