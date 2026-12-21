"""The working site: which site's rows the lists show.

A FILTER, NOT SECURITY. RBAC (:mod:`auth_api.rbac`) is the only boundary.
:func:`narrow` runs on a queryset ``rbac.restrict_queryset`` has already cut
and only ever adds a ``filter()``, so it can hide a row the caller may view
and never show one they may not. Never use it instead of the RBAC
restriction, and never take its answer as a reason to allow anything.

What it does
    A person picks a site under the tenant switcher. Lists, their counts and
    facets, the dashboard, search and the pickers then show that site's rows
    plus the shared ones (no site), through the same paths site-scoped grants
    use (:mod:`auth_api.site_paths`). Types with no site path are unchanged,
    and so is the list of sites itself.

What it leaves alone
    Detail pages, writes, bulk actions and lookups by id: only reads of a
    collection are narrowed (:data:`LIST_ACTIONS`). A collection asked about
    one object (``?device=…``, ``?circuit=…``, ``?ids=…``) answers for that
    object, wherever its rows are, so a table on a detail page is never
    short. See :func:`_names_something`.

Where it comes from
    The session, like the active tenant. A session that has made no choice
    in its tenant yet starts at the profile's home site, when that site is in
    the tenant and still the caller's to view. API tokens, background jobs,
    webhooks and sockets have no say from it: a token request is narrowed
    only by an explicit ``working_site``.

The ``working_site`` query parameter
    ``<site id>``  this request only, whatever the session holds;
    ``all``        no narrowing for this request;
    ``current``    the session's site, also when the request names an object
                   (a list page that filters by plain parameters).
"""
from __future__ import annotations

import uuid

from django.db.models import Q
from rest_framework.exceptions import ValidationError

from . import rbac

SESSION_KEY = "working_site_id"
PARAM = "working_site"
ALL = "all"
CURRENT = "current"

#: Viewset actions that read a collection. A viewset with more of them names
#: those in ``working_site_actions``; every other action stays whole.
LIST_ACTIONS = frozenset({"list", "table_facets", "table_ids"})

#: Types the working site never narrows: the list of sites is how you leave.
UNNARROWED = frozenset({"site"})

#: Parameters that page, sort, search or describe rows. Any other plain
#: parameter names an object the rows are read for, and turns the session's
#: site off for the request - a new relation filter is whole until it is
#: listed here, never the other way round. ``picker`` is left out on purpose:
#: a form's option list holds values at other sites (the rack of the device
#: being edited), so the shared picker asks for ``working_site=current``.
NEUTRAL_PARAMS = frozenset({
    PARAM, "page", "page_size", "limit", "offset", "cursor", "format", "strict", "_",
    "ordering", "sort", "order", "dir", "view", "include", "fields", "fmt",
    "search", "q", "expr", "q_type", "group_by", "free", "rows",
    "status", "state", "kind", "type", "severity", "priority", "ack", "action", "via", "user",
    "enabled", "active", "acknowledged", "flapping", "maintenance", "paused", "source",
    "family", "confidence", "kev", "epss_min", "excepted", "mode", "dow", "hour",
    "object_type", "objects", "window", "sources", "days", "hours", "since", "until",
    "from", "to", "start", "end", "bucket", "tz", "period", "lane", "length",
    "strategy", "undated", "alarms", "hide_paused", "explained", "cf_facets", "unread",
})


def _raw(request, name: str) -> list[str]:
    """The values of a query parameter, without marking it as read: the
    unknown-parameter check (core.query_params) must answer exactly as it
    does without a working site."""
    return list(dict.get(_params(request), name) or [])


def _params(request):
    # A stand-in built in code, not an HTTP request, has no query to read.
    return getattr(getattr(request, "_request", request), "GET", {})


def _is_token(request) -> bool:
    return getattr(request, "auth", None) is not None


def scope(user, tenant) -> set | None:
    """The site ids the caller's view grants keep them to, over the types a
    site role manages; None when any of them is not limited to sites."""
    if getattr(user, "is_superuser", False):
        return None
    from .site_paths import site_role_types

    ids: set = set()
    for slug in site_role_types():
        got = rbac.site_scope(user, tenant, slug, "view")
        if got is None:
            return None
        ids |= got
    return ids


def choices(user, tenant):
    """The sites the caller may work in: those they may view, cut to the
    sites their grants reach when every grant is limited to sites."""
    from api.models import Site

    if tenant is None:
        return Site.objects.none()
    qs = rbac.restrict_queryset(
        Site.objects.filter(tenant=tenant), user, tenant, "site", "view"
    )
    limit = scope(user, tenant)
    return qs if limit is None else qs.filter(pk__in=limit)


def locked_site(user, tenant):
    """The only site the caller's grants reach, or None. Their lists already
    hold just that site, so it is shown and prefilled, not filtered by."""
    limit = scope(user, tenant)
    if not limit:
        return None
    sites = list(choices(user, tenant)[:2])
    return sites[0] if len(sites) == 1 else None


def pick(user, tenant, raw):
    """The site ``raw`` names among the caller's choices, or None."""
    try:
        pk = uuid.UUID(str(raw))
    except (TypeError, ValueError):
        return None
    site = choices(user, tenant).filter(pk=pk).first()
    if site is not None:
        site.tenant = tenant
    return site


def home_site_id(user):
    """The profile's home site id, or None. Read off the profile the request
    has already loaded, so it costs no query."""
    try:
        profile = user.profile
    except Exception:  # no profile: a bare account
        return None
    return getattr(profile, "home_site_id", None)


def _session_raw(request, tenant):
    """The session's choice: a site id, or None for All sites. A session
    with no choice in this tenant yet takes the home site once - written to
    the session as the site, or as All sites when there is none, it is in
    another tenant or out of reach - so later reads cost nothing."""
    session = getattr(request, "session", None)
    if session is None or tenant is None or _is_token(request):
        return None
    raw = session.get(SESSION_KEY)
    if raw is None:
        home = home_site_id(request.user)
        site = pick(request.user, tenant, home) if home is not None else None
        raw = str(site.pk) if site is not None else ALL
        session[SESSION_KEY] = raw
    return None if raw == ALL else raw


def session_site(request, tenant):
    """The site the session is working in, or None: nothing chosen, a token
    request, or a site that is gone, in another tenant or no longer the
    caller's to view. Costs nothing while nothing is chosen."""
    if tenant is None or _is_token(request):
        return None
    raw = _session_raw(request, tenant)
    if not raw:
        return None
    holder = getattr(request, "_request", request)
    key = (request.user.pk, tenant.pk, raw)
    memo = getattr(holder, "_danbyte_working_site", None)
    if memo is not None and memo[0] == key:
        return memo[1]
    site = pick(request.user, tenant, raw)
    if site is not None and scope(request.user, tenant) == {site.pk}:
        site = None  # RBAC already keeps every list to it
    holder._danbyte_working_site = (key, site)
    return site


def explicit_site(request, tenant):
    """The site ``?working_site=<id>`` names. One message whether it does not
    exist, is another tenant's or is hidden from the caller."""
    values = _raw(request, PARAM)
    site = pick(request.user, tenant, values[-1] if values else "")
    if site is None:
        raise ValidationError({PARAM: "Unknown site."})
    return site


def _names_another_site(request, site) -> bool:
    """Asking for another site by name wins over the working site."""
    wanted = {
        part.strip()
        for key in ("site", "f_site")
        for value in _raw(request, key)
        for part in str(value or "").split(",")
    }
    return bool(wanted - {str(site.pk), "none", "null", "__none__", ""})


def _names_something(request, site) -> bool:
    """The request is about more than "the list": it names an object."""
    params = _params(request)
    if _names_another_site(request, site):
        return True
    for key in list(params):
        values = [v for v in _raw(request, key) if v not in ("", None)]
        if not values or key in ("site", "f_site"):
            continue
        if key.startswith("f_") or key.startswith("cf_") or key in NEUTRAL_PARAMS:
            continue
        return True
    return False


def active_site(request, *, whole: bool | None = None):
    """The site this collection read is narrowed to, or None. ``whole``: the
    caller has already decided whether the request names what it is about
    (True) or not (False), in place of :func:`_names_something`. An explicit
    ``working_site=<id>`` holds either way."""
    from api.views import _get_active_tenant

    if request is None or not getattr(getattr(request, "user", None), "is_authenticated", False):
        return None
    values = _raw(request, PARAM)
    raw = (values[-1] if values else "").strip()
    if raw == ALL:
        return None
    if raw and raw != CURRENT:
        return explicit_site(request, _get_active_tenant(request))
    session = getattr(request, "session", None)
    if session is None or _is_token(request) or session.get(SESSION_KEY) == ALL:
        return None  # All sites: no cost
    site = session_site(request, _get_active_tenant(request))
    if site is None:
        return None
    if raw == CURRENT:
        return None if _names_another_site(request, site) else site
    named = _names_something(request, site) if whole is None else whole
    return None if named else site


def site_q(slug: str, tenant, site) -> Q | None:
    """``slug``'s rows at ``site`` or shared, None when it has no site."""
    from .site_paths import site_in_q, site_null_q, site_path_for

    if slug in UNNARROWED:
        return None
    path = site_path_for(slug, tenant)
    if path is None:
        return None
    return site_in_q(path, [site.pk]) | site_null_q(path)


def narrowed_types(tenant) -> list[str]:
    """The object types whose lists a working site cuts."""
    from .site_paths import CATALOG_SITE_PATHS, SITE_PATHS, site_path_for

    paths = {*SITE_PATHS, *(s for s in CATALOG_SITE_PATHS if site_path_for(s, tenant))}
    return sorted((paths | {"cable"}) - UNNARROWED)


def narrow(qs, request, slug: str):
    """``qs`` - already restricted by RBAC - cut to the working site."""
    return narrow_to(qs, active_site(request), slug)


def narrow_to(qs, site, slug: str):
    """:func:`narrow` for a site the view has resolved; None leaves ``qs``."""
    if site is None:
        return qs
    if slug == "cable":
        from api.cable_scope import cables_at_site

        return cables_at_site(qs, site)
    q = site_q(slug, site.tenant, site)
    return qs if q is None else qs.filter(q)


def narrow_for_view(view, qs, slug: str):
    """:func:`narrow` for a viewset, on the actions that read a collection."""
    request = getattr(view, "request", None)
    if request is None or request.method not in ("GET", "HEAD", "POST"):
        return qs
    action = getattr(view, "action", None)
    if action not in LIST_ACTIONS and action not in getattr(view, "working_site_actions", ()):
        return qs
    return narrow(qs, request, slug)


def narrow_linked(qs, request, field: str, model, slug: str):
    """Rows that hang off a sited object by ``field`` (monitoring state on an
    address, SNMP data on a device): those whose object is at the working
    site or shared, and those with no object."""
    site = active_site(request)
    if site is None:
        return qs
    q = site_q(slug, site.tenant, site)
    rows = model.objects.filter(tenant=site.tenant).filter(q)
    return qs.filter(Q(**{f"{field}__in": rows}) | Q(**{f"{field}__isnull": True}))


def choose(request, site) -> None:
    """Keep ``site`` for this session; None is All sites, kept as a choice
    so the home site does not come back until the tenant changes."""
    request.session[SESSION_KEY] = str(site.pk) if site is not None else ALL


def settle(request) -> None:
    """Without a home site a session starts at All sites: say so now, on a
    request that saves the session anyway (sign-in, tenant switch), so the
    first ordinary request doesn't have to write it. With a home site the
    first request in the tenant picks it (``_session_raw``)."""
    session = getattr(request, "session", None)
    user = getattr(request, "user", None)
    if session is None or user is None or not user.is_authenticated:
        return
    if home_site_id(user) is None:
        session[SESSION_KEY] = ALL


def on_login(sender, request, user, **kwargs) -> None:
    """``user_logged_in``: settle the new session's working site."""
    if request is not None:
        request.user = user
        settle(request)


def clear(request) -> None:
    """Forget the choice - on a tenant switch, so the next read starts at
    the home site again (or All sites)."""
    request.session.pop(SESSION_KEY, None)
    settle(request)
