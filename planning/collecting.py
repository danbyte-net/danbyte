"""Collecting: a write that names a change set goes into the set, not live.

The web app sends ``X-Danbyte-Change-Set: <id>`` with every request made while
a person works in a change set. The id travels with each request instead of
living in the session: a session is shared by all tabs, and a tab that shows
live data must never write into a set, nor the other way round.

This sits in front of every view, so the promise does not depend on a page
knowing about change sets:

* a create, edit or delete of a type a set takes is run, undone and kept in
  the set (:func:`planning.change_sets.collect`), answered with 202;
* anything else that writes is **refused with 409**, never written live -
  except what is the person's own (sign out, bookmarks, notifications) and the
  POSTs that only read (a preview, an export);
* a read is live, with two additions the app asks for in forms, never on the
  pages that show live data: a list gets the set's new objects first, each
  marked ``in_change_set``, and a request that names an object which only
  exists in the set is answered with that part of the set in place.
"""
from __future__ import annotations

import re
import uuid

from django.http import JsonResponse, QueryDict
from rest_framework.exceptions import PermissionDenied, ValidationError
from rest_framework.request import Request
from rest_framework.settings import api_settings
from rest_framework.views import APIView

from .models import ChangeSet, ChangeSetState, PlannedChangeKind

HEADER = "HTTP_X_DANBYTE_CHANGE_SET"
_READS = frozenset({"GET", "HEAD", "OPTIONS"})

#: Writes that are not part of the shared data: the person's own session,
#: preferences and lists, task boards, what somebody reports as a problem and
#: the work on it, and change sets themselves.
_OWN = re.compile(
    r"^/api/(?:me|auth|working-site|presence|notifications|whats-new|prefs|bookmarks"
    r"|bookmark-folders|saved-filters|dashboards|change-sets|csp-report"
    r"|planning/(?:boards|statuses|labels|milestones|tasks|links)"
    r"|tenants/[^/]+/switch|setup/checklist/dismiss|system/upgrade-notes/ack"
    r"|monitoring/notifications|terminal-sessions"
    r"|problems/(?!rules/|settings/)[^/]+)(?:/|$)")

#: POSTs that only read: the question is too long for a URL.
_ASKS = re.compile(
    r"^/api/(?:search|topology|diagram/export/pdf|routing/topology|topology/routing|device-leds"
    r"|regions/parse-boundary|monitoring/(?:status|sla-status|snmp-drift)"
    r"|blueprints/(?:[^/]+/plan|check)|dependencies/suggest|compliance/installed|compliance-rules/try-config|tag-rules/ready-made/[^/]+"
    r"|(?:export-templates|virtual-machines)/[^/]+/render"
    r"|(?:.+/)?(?:preview|report|export|export/pdf|export/report|export/report/tables"
    r"|lint|validate|cable-schedule/pdf))/$")

_UUID = re.compile(r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}", re.I)

_PORTS = re.compile(r"port|interfaces|outlets|terminations|cables|panel")

#: Query parameters of a picker that are not a filter on the row.
_NOT_FILTERS = frozenset({
    "picker", "page", "page_size", "ordering", "search", "q", "working_site", "limit",
    "available_to", "usable_at", "fields",
})


class NotOpen(Exception):
    def __init__(self, detail):
        super().__init__(detail)
        self.detail = detail


def refused(detail, code="change_set_refused") -> JsonResponse:
    return JsonResponse({"detail": detail, "code": code}, status=409)


REFUSED = ("This can't go into a change set yet, so nothing was saved. "
           "Leave the change set to do it live.")


class CollectMiddleware:
    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        return self.get_response(request)

    def process_view(self, request, view_func, view_args, view_kwargs):
        named = request.META.get(HEADER)
        if not named or not request.path.startswith("/api/"):
            return None
        if request.method in _READS:
            return self._read(request, named, view_func, view_args, view_kwargs)
        if _OWN.match(request.path) or _ASKS.match(request.path):
            return None
        cls = getattr(view_func, "cls", None)
        action = (getattr(view_func, "actions", None) or {}).get(request.method.lower())
        return CollectView.as_view(target=cls, target_action=action)(
            request, named=named, **{k: v for k, v in view_kwargs.items() if k == "pk"})

    # ── reads ───────────────────────────────────────────────────────────────

    def _read(self, request, named, view_func, view_args, view_kwargs):
        cls = getattr(view_func, "cls", None)
        lists = (getattr(view_func, "actions", None) or {}).get("get") == "list"
        ids = {m.lower() for m in _UUID.findall(request.get_full_path())}
        if request.path.startswith("/api/change-sets/"):
            return None
        from . import change_sets as engine

        model = getattr(getattr(cls, "queryset", None), "model", None)
        if model is not None and engine.counts_ids(model) and str(
                view_kwargs.get("pk", "")).isdecimal():
            ids.add(str(engine.id_in(model, view_kwargs["pk"])))
        if not lists and not ids:
            return None
        try:
            user, tenant, cs = _named_set(request, named)
        except (NotOpen, PermissionDenied, ValidationError):
            return None  # a read: the live answer is the right one
        graph = engine.Graph(cs.changes())
        if lists:
            got = _with_new(request, cls, graph, view_func, view_args, view_kwargs)
            if got is not None:
                return got
        # Only the pages of what a set can hold: its monitoring or its notes
        # have nothing to say about an object that does not exist yet.
        if model is None or model._meta.label_lower not in engine.COLLECTABLE:
            return None
        makers = {graph.maker[i].pk: graph.maker[i] for i in ids if i in graph.maker}
        if makers:
            return _with_changes(request, user, tenant, graph, list(makers.values()),
                                 view_func, view_args, view_kwargs)
        return None


def _named_set(request, named):
    """``(user, tenant, set)`` for the id a request names. The set must be the
    active tenant's, open, and one the caller may work on."""
    from api.views import _get_active_tenant
    from auth_api import rbac

    from . import change_set_access as access

    drf = request if isinstance(request, Request) else Request(
        request, authenticators=[c() for c in api_settings.DEFAULT_AUTHENTICATION_CLASSES])
    user = drf.user
    if not getattr(user, "is_authenticated", False):
        raise PermissionDenied("Sign in first.")
    tenant = _get_active_tenant(drf)
    try:
        pk = uuid.UUID(str(named))
    except ValueError:
        raise NotOpen("The change set named with this request is not an id.") from None
    if tenant is None:
        raise PermissionDenied("No active tenant selected.")
    qs = rbac.restrict_queryset(
        ChangeSet.objects.filter(pk=pk, tenant=tenant), user, tenant, access.SLUG, "change")
    cs = access.fence(qs, user, tenant, "change").first()
    if cs is None:
        raise NotOpen("This change set doesn't exist here, or you can't work on it. "
                      "Nothing was saved.")
    if cs.state not in ChangeSetState.live():
        raise NotOpen(f"{cs.name} is {cs.get_state_display().lower()} and takes no more "
                      "changes. Nothing was saved.")
    if cs.undoes_id:
        raise NotOpen(f"{cs.name} puts back what was there and takes no other changes. "
                      "Nothing was saved.")
    access.require_all(drf, tenant, cs)
    return user, tenant, cs


def _with_changes(request, user, tenant, graph, makers, view_func, args, kwargs):
    """Answer a read about new objects: run the changes that make and edit
    them, and the cables on their ports, ask the ordinary view, undo."""
    from . import change_sets as engine

    # The cables, each with the device at its other end, only where ports are
    # asked for: a request holds the rows it makes until it is undone, and the
    # next one about the same object waits for that.
    ports = _PORTS.search(request.path) is not None
    made = {i for pc in makers for i in engine.made_ids(pc)}
    more = [c for c in graph.changes if str(c.object_id) in made
            or ports and c.object_type == "api.cable"
            and made & engine._ids_in(c.payload, set())]
    run = engine.Run(tenant, user, request)
    out = {}
    try:
        with engine._undone():
            for pc in graph.closure([*makers, *more]):
                try:
                    run.write(pc)
                except engine._REFUSED:
                    continue  # its own row on the set's page says so
            response = view_func(request, *args, **kwargs)
            if hasattr(response, "render"):
                response.render()
            out["response"] = response
    except engine.Busy:
        return None
    return out.get("response")


def _params(request) -> QueryDict:
    """The query as plain values. Reading it here must not count as the list
    having read it, or a parameter it does not know would pass unnoticed
    (core.query_params)."""
    return QueryDict(request.GET.urlencode())


def _with_new(request, cls, graph, view_func, args, kwargs):
    """A list with the set's new objects first, or None when the set has none
    to add to it."""
    model = getattr(getattr(cls, "queryset", None), "model", None)
    # A cursor read (#579) is a walk of the live rows; a new one belongs to
    # no page of it.
    asked = _params(request)
    if model is None or asked.get("page", "1") != "1" or "cursor" in asked:
        return None
    label = model._meta.label_lower
    shape = "picker" if asked.get("picker") == "1" else "row"
    new = [pc for pc in graph.changes if pc.kind == PlannedChangeKind.CREATE
           and pc.object_type == label and (pc.made or {}).get(shape)
           and _matches(pc, asked)]
    if not new:
        return None
    response = view_func(request, *args, **kwargs)
    data = getattr(response, "data", None)
    if getattr(response, "status_code", 0) != 200:
        response = _under_new(request, response, graph, view_func, args, kwargs)
        data = getattr(response, "data", None)
        if response.status_code != 200:
            return response
    rows = [{**pc.made[shape], "in_change_set": True} for pc in new]
    if isinstance(data, dict) and isinstance(data.get("results"), list):
        data["results"] = [*rows, *data["results"]]
        if isinstance(data.get("count"), int):
            data["count"] += len(rows)
    elif isinstance(data, list):
        response.data = [*rows, *data]
    return response


def _under_new(request, refused, graph, view_func, args, kwargs):
    """A list refused by the ordinary view: the empty list when that is only
    because it was asked for what is under an object the set makes, else the
    refusal itself. Told apart by asking again without that object: a parameter
    the list does not know is refused then too."""
    params = request.GET.copy()
    new = [key for key, values in _params(request).lists()
           if values and all(v.lower() in graph.maker for v in values)]
    if refused.status_code not in (400, 404) or not new:
        return refused
    for key in new:
        del params[key]
    asked, request.GET = request.GET, params
    try:
        response = view_func(request, *args, **kwargs)
    finally:
        request.GET = asked
    data = getattr(response, "data", None)
    if response.status_code != 200:
        return refused
    if isinstance(data, list):
        response.data = []
    elif isinstance(data, dict) and isinstance(data.get("results"), list):
        data.update(count=0, next=None, previous=None, results=[])
    else:
        return refused
    return response


def _matches(pc, params) -> bool:
    text = (params.get("search") or params.get("q") or "").strip().lower()
    row = pc.made["picker"]
    if text and text not in " ".join(
            [pc.title, *(str(v) for v in row.values() if isinstance(v, (str, int)))]).lower():
        return False
    for key, field in (("model", "applies_to"), ("available_to", "available_to")):
        # A custom field or status for some types only.
        if params.get(key) and params[key] not in (pc.payload.get(field) or [params[key]]):
            return False
    for key in params:
        want = params.get(key)
        if key in _NOT_FILTERS or not want or not _UUID.fullmatch(want):
            continue
        name = key.removesuffix("_id")
        mine = pc.payload.get(f"{name}_id", pc.payload.get(name))
        if str(mine or "").lower() != want.lower():
            return False
    return True


class CollectView(APIView):
    """Answers a write that names a change set. ``target`` is the viewset the
    URL belongs to and ``target_action`` what it would have done."""

    schema = None
    target = None
    target_action = None

    def _collect(self, request, named, pk=None, **_kwargs):
        from . import change_sets as engine

        try:
            user, tenant, cs = _named_set(request, named)
        except NotOpen as exc:
            return refused(exc.detail, "change_set_not_open")
        from rest_framework.response import Response

        model = getattr(getattr(self.target, "queryset", None), "model", None)
        action = {"update": "partial_update"}.get(self.target_action, self.target_action)
        bulk = getattr(self, f"_{action}", None) if action in (
            "bulk_create", "bulk_delete") else None
        from api.object_writes import viewset_for

        if model is None or viewset_for(model) is not self.target or (
                bulk is None and action not in ("create", "partial_update", "destroy")):
            return refused(REFUSED)
        problem = engine.refuse_type(model)
        if problem is not None:
            return refused(str(problem.detail["detail"]))
        if request.query_params.get("prtg", "keep") not in ("", "keep"):
            return refused("PRTG is changed at once, so that can't go into a change set. "
                           "Nothing was saved.")
        if request.FILES:
            return refused("Files can't go into a change set. Add them after the merge.")
        if request.data and not isinstance(request.data, dict):
            return refused(REFUSED)
        body = request.data.dict() if hasattr(request.data, "dict") else dict(request.data or {})

        def one(action, **kwargs):
            return engine.collect(tenant, user, cs, model, action, outer=request, **kwargs)

        def many(model, rows):
            return engine.collect_many(tenant, user, cs, model, rows, outer=request)

        try:
            if action == "bulk_delete":
                return self._bulk_delete(
                    lambda m, ids, dry: engine.collect_deletes(
                        tenant, user, cs, m, ids, dry=dry, outer=request), model, cs, body)
            if bulk is not None:
                return bulk(one, many, model, cs, body)
            got = one(action, payload=body, pk=pk)
        except engine.Busy:
            return refused("Somebody else is saving one of these objects right now. "
                           "Try again.", "busy")
        data = got.data if isinstance(got.data, dict) else {}
        return Response({**data, "change_set": stamp(cs, got.change)}, status=202)

    post = put = patch = delete = _collect

    def _bulk_create(self, one, many, model, cs, body):
        """Many cables, or devices from a name range: one change each, all or
        none, answered like the live endpoint."""
        from rest_framework.response import Response

        label = model._meta.label_lower
        if label == "api.cable":
            rows, key = body.get("cables"), "cables"
        elif label == "api.device":
            from api.name_range import expand_name_range, range_error

            name = str(body.get("name") or "").strip()
            if range_error(name):
                raise ValidationError({"name": range_error(name)})
            extra = [k for k in ("profile_ids", "application_group_ids") if body.pop(k, None)]
            if extra:
                raise ValidationError(
                    {k: "Can't go into a change set yet. Add it after the merge." for k in extra})
            rows, key = [{**body, "name": n} for n in expand_name_range(name)], "devices"
        else:
            return refused(REFUSED)
        if not isinstance(rows, list) or not rows or not all(isinstance(r, dict) for r in rows):
            raise ValidationError({key: "Send at least one."})
        got = many(model, rows)
        errors = [_detail(g) if isinstance(g, Exception) else {} for g in got]
        if any(errors):
            bad = next(e for e in errors if e)
            return Response({"detail": "Nothing was added. Fix the marked rows.",
                             **({} if key == "cables" else bad), key: errors}, status=400)
        rows = [g.data for g in got]
        return Response({"created": len(rows), "count": len(rows), "results": rows,
                         "change_set": stamp(cs, *(g.change for g in got))}, status=202)

    def _bulk_delete(self, deletes, model, cs, body):
        """The ticked rows of a list, one delete each; first only asked, as
        the dialog does before it offers the button."""
        from rest_framework.response import Response

        from . import change_sets as engine

        ids = body.get("ids")
        if set(body) - {"ids", "dry_run", "background"} or not isinstance(ids, list) or not ids:
            return refused(REFUSED)
        try:
            for pk in ids:
                engine.id_in(model, pk)
        except (ValueError, TypeError, AttributeError):
            raise ValidationError({"ids": "Not a list of ids."}) from None
        dry = body.get("dry_run") is True
        got = deletes(model, ids, dry)
        if dry:
            return Response(got["answer"])
        if not got["answer"]["deleted"]:
            raise ValidationError(got["answer"]["skipped"][0]["reason"])
        return Response({**got["answer"], "change_set": stamp(cs, *got["changes"])}, status=202)


def _detail(exc) -> dict:
    detail = exc.detail
    return detail if isinstance(detail, dict) else {"non_field_errors": detail}


def stamp(was, *changes) -> dict:
    """What a collected answer says about where the write went: the set, the
    change (none when the write took one out again), the ids that now exist
    only in the set, and whether an approval went with it. ``was`` is the set
    as it was read before the write."""
    from .change_sets import made_ids

    changes = [c for c in changes if c is not None]
    return {"id": str(was.pk), "name": was.name,
            "withdrawn": was.state if was.state != ChangeSetState.OPEN else None,
            "change": str(changes[-1].pk) if changes else None,
            "new": {i: str(c.pk) for c in changes for i in sorted(made_ids(c))}}
