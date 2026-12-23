"""Reads that ask for Danbyte with a change set in it (#582).

``X-Danbyte-View: <set>`` on a read shows the ordinary answer over live data
plus that set (:mod:`planning.looking`). Whoever may see the set may look at
it: the header gives no right, and the answer holds what this reader could see
if the set were live.

The answer says what it shows in the same header: ``<set>; now`` when the
picture is of the set as it is, ``<set>; reviewed`` when the set changed since
the picture was made and is too large to make a new one within a page, and
``live`` when this part can't be shown that way. An export or a download is
refused: a file does not say that it is not live.

A request without the header is live, always.
"""
from __future__ import annotations

import logging
import re
import uuid

from django.core.cache import cache
from django.db import DatabaseError, OperationalError, connection, transaction
from django.http import Http404, JsonResponse
from rest_framework.exceptions import APIException, PermissionDenied
from rest_framework.request import Request
from rest_framework.settings import api_settings

from core.looking import NotHere
from core.trial import KeptLocal

from .models import ChangeSetState

log = logging.getLogger(__name__)

HEADER = "HTTP_X_DANBYTE_VIEW"
ANSWER = "X-Danbyte-View"

#: About the person, the session or the machine: the same either way.
_ASIDE = re.compile(
    r"^/api/(?:me|auth|prefs|bookmarks|bookmark-folders|saved-filters|dashboards|notifications"
    r"|presence|whats-new|change-sets|background-runs|schema|docs|system|deployment|setup"
    r"|jobs|csp-report|terminal-sessions)(?:/|$)")

#: Files. A picture of what may never be must not leave as one that is.
_FILES = re.compile(
    r"/(?:export|download|report|pdf|spec-sheet)/|^/api/(?:inventory/ansible|sbom)/")

#: A set up to this size gets a new picture as part of the page that needs it.
SMALL = 100
SMALL_SECONDS = 4

LOOKING = ("You are looking at a change set. Go back to live data to make changes.")
NOT_A_FILE = ("Files are made from live data only. Show live data first, then export.")


class ViewMiddleware:
    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        return self.get_response(request)

    def process_view(self, request, view_func, view_args, view_kwargs):
        named = request.META.get(HEADER)
        if not named or not request.path.startswith("/api/") or _ASIDE.match(request.path):
            return None
        from .collecting import _ASKS
        from .collecting import HEADER as COLLECT

        if request.method not in ("GET", "HEAD") and not (
                request.method == "POST" and _ASKS.match(request.path)):
            if request.META.get(COLLECT):
                return None  # it goes into a set, as it says
            # Only looking: a save would go live from a page that is not.
            return JsonResponse({"detail": LOOKING, "code": "looking_only"}, status=409)
        if _FILES.search(request.path) or request.GET.get("format") in ("csv", "xlsx", "json"):
            return JsonResponse({"detail": NOT_A_FILE, "code": "not_live"}, status=409)
        try:
            cs, user = _named_set(request, named)
        except PermissionDenied:
            return None
        if cs is None:
            return _said(view_func(request, *view_args, **view_kwargs), "live")
        return see(cs, user, request, view_func, view_args, view_kwargs)


def _named_set(request, named):
    """``(set, user)``, asked for through its own endpoint: whoever can read
    the set there, person or token, can look at it, and nobody else."""
    from .change_set_api import ChangeSetViewSet

    # Read before anybody parses it, so the view can read it again.
    _ = request.body
    drf = Request(request, authenticators=[
        c() for c in api_settings.DEFAULT_AUTHENTICATION_CLASSES],
        parsers=[c() for c in api_settings.DEFAULT_PARSER_CLASSES])
    if not getattr(drf.user, "is_authenticated", False):
        raise PermissionDenied
    view = ChangeSetViewSet()
    view.request, view.action, view.args, view.format_kwarg = drf, "retrieve", (), None
    view.kwargs = {"pk": str(named)}
    try:
        uuid.UUID(str(named))
        view.check_permissions(drf)
        cs = view.get_object()
    except (ValueError, APIException, Http404):
        return None, drf.user
    return (cs if cs.state in ChangeSetState.live() else None), drf.user


def see(cs, user, request, view_func, args, kwargs):
    from .looking import looking

    state = picture(cs, user)
    if state is None:
        return _said(view_func(request, *args, **kwargs), "live")
    out = {}
    try:
        with looking(cs, user):
            response = view_func(request, *args, **kwargs)
            if getattr(response, "streaming", False):
                raise NotHere("A stream.")
            if hasattr(response, "render"):
                response.render()
            out["response"] = response
    except (NotHere, KeptLocal, OperationalError) as exc:
        # It writes as it reads, needs another system, or took too long.
        log.info("shown live, not with a change set: %s: %s", request.path, exc)
        return _said(view_func(request, *args, **kwargs), "live")
    response = out["response"]
    del response["ETag"]  # of a version nobody saved
    return _said(response, f"{cs.pk}; {state}")


def picture(cs, user) -> str | None:
    """How current the kept rows are: ``now``, ``reviewed``, or None without
    any. A small set that changed since gets new ones first."""
    from . import change_sets as engine

    if cs.after_revision == cs.revision:
        return "now"
    small = cs.changes().count() <= SMALL and (
        ((cs.review or {}).get("seconds") or 0) <= SMALL_SECONDS)
    failed = f"change-set-picture:{cs.pk}:{cs.revision}"
    if small and cache.get(failed) is None:
        try:
            _renew(cs, user)
            return "now"
        except (DatabaseError, NotHere, APIException, engine.TooLong):
            # Not again for each of the ten things a page asks for.
            cache.set(failed, 1, 60)
            log.info("no new picture of change set %s", cs.pk, exc_info=True)
    return "reviewed" if cs.after_revision is not None else None


def _renew(cs, user) -> None:
    """A trial for its rows alone, as whoever made the set. A page asks for ten
    things at once: one of them does it and the others wait for that."""
    from . import change_sets as engine

    with transaction.atomic(), connection.cursor() as cur:
        cur.execute("SELECT pg_advisory_xact_lock(hashtextextended(%s, 582))", [str(cs.pk)])
        cs.refresh_from_db()
        if cs.after_revision != cs.revision:
            engine.run_undone(cs.tenant, cs.created_by or user, cs, look=True,
                              seconds=2 * SMALL_SECONDS)
            cs.refresh_from_db()
            if cs.after_revision != cs.revision:
                raise NotHere("The rows were not kept.")


def _said(response, what):
    response[ANSWER] = what
    return response
