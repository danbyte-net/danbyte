"""Write one object the way its page does, from inside the server.

``POST /api/devices/`` is more than the device serializer: the viewset stamps
the ports of the type, checks the name, takes the allocation lock for a
prefix, renames ports when a stack position moves and re-checks the site scope
of what it saved. Code that writes on a person's behalf - a planned change, a
change set - calls the same viewset methods through here instead of saving the
serializer and missing all of it.

Nothing here opens its own permission path: the caller's user goes into the
request, and the viewset's own permission classes, row restrictions and scope
checks answer.
"""
from __future__ import annotations

from functools import cache

from django.http import Http404, HttpRequest, QueryDict
from rest_framework.exceptions import NotFound, ValidationError
from rest_framework.request import Request

CREATE, UPDATE, DELETE = "create", "partial_update", "destroy"

_METHOD = {CREATE: "POST", UPDATE: "PATCH", DELETE: "DELETE"}


@cache
def viewset_for(model):
    """The routed viewset that owns ``model``'s writes, or None."""
    from .editable_fields import _routed_viewsets

    for m, viewset in _routed_viewsets():
        if m is model:
            return viewset
    return None


def request_for(tenant, user, *, method="POST", data=None, outer=None, query="") -> Request:
    """A DRF request that acts as ``user`` in ``tenant``. ``outer`` is the
    request being answered, when there is one: its host is kept so absolute
    links come out right. A background job passes none."""
    http = HttpRequest()
    http.method = method
    http.path = "/api/"
    base = getattr(outer, "_request", outer)
    http.META = dict(base.META) if base is not None else {
        "SERVER_NAME": "localhost", "SERVER_PORT": "80"}
    # Not If-Match either: a version is about the live object, and this write is
    # collected, planned or merged (api.edit_version would refuse it with 412).
    for key in ("QUERY_STRING", "HTTP_AUTHORIZATION", "HTTP_X_DANBYTE_CHANGE_SET",
                "HTTP_IF_MATCH"):
        http.META.pop(key, None)
    http.GET = QueryDict(query)
    http.user = user
    # The tenant is looked up in the session, and checked there against the
    # tenants this user may use.
    http.session = {"current_tenant_id": str(tenant.pk)}
    http._dont_enforce_csrf_checks = True
    req = Request(http)
    # Both set before anything reads them: no authenticator and no parser runs.
    req._user = user
    req._auth = None
    req._data = req._full_data = data if data is not None else {}
    req._files = {}
    return req


def view_for(viewset, action, request, *, pk=None, initkwargs=None):
    """An instance of ``viewset`` ready to run ``action`` for ``request``."""
    vs = viewset(**(initkwargs or {}))
    vs.request = request
    vs.args = ()
    vs.kwargs = {} if pk is None else {vs.lookup_url_kwarg or vs.lookup_field: str(pk)}
    vs.format_kwarg = None
    vs.action = action
    vs.headers = {}
    return vs


def write(tenant, user, model, action, **kwargs):
    """Create, update or delete one object through its viewset. Returns the
    saved instance, None for a delete; see :func:`write_response`."""
    return write_response(tenant, user, model, action, **kwargs)[0]


def _briefly(ser):
    """``ser`` answering with the id alone. The id has to be there: the viewsets
    check by it that the row is still within the caller's sites."""
    if not getattr(ser, "many", False):
        ser.to_representation = lambda instance: {
            "id": str(instance.pk) if instance is not None else None}


def _found_plainly(vs, model, pk):
    """``vs.get_object`` through the page's own rows, but without what the page
    counts and joins for each: for a device that took longer than saving it."""
    whole, rows = vs.get_object, vs.get_queryset

    def only():
        return model._default_manager.filter(
            pk__in=rows().filter(pk=pk).order_by().values("pk"))

    def get_object():
        vs.get_queryset = only
        try:
            return whole()
        finally:
            vs.get_queryset = rows

    vs.get_object = get_object


def write_response(tenant, user, model, action, *, data=None, pk=None, outer=None,
                   answer=True):
    """``(instance, response data)`` of one write. Without ``answer`` the data
    is the id only: a page's answer takes longer than the write.

    Raises the viewset's own ``ValidationError``/``PermissionDenied``; an
    answer it gives as a refused response (409 "still in use") is raised as a
    ``ValidationError`` too, so a caller has one way to hear no.
    """
    viewset = viewset_for(model)
    if viewset is None or not hasattr(viewset, action):
        raise ValidationError("This object type can't be written through the API.")
    request = request_for(tenant, user, method=_METHOD[action], data=data, outer=outer)
    vs = view_for(viewset, action, request, pk=pk)
    seen = {}
    make = vs.get_serializer

    def get_serializer(*args, **kwargs):
        ser = make(*args, **kwargs)
        if "data" in kwargs:
            seen.setdefault("write", ser)
        if not answer:
            _briefly(ser)
        return ser

    vs.get_serializer = get_serializer
    if pk is not None and not answer:
        _found_plainly(vs, model, pk)
    vs.check_permissions(request)
    try:
        kwargs = {} if pk is None else dict(vs.kwargs)
        response = getattr(vs, action)(request, **kwargs)
    except (Http404, NotFound):
        raise ValidationError("The object no longer exists.") from None
    if response is not None and response.status_code >= 400:
        raise ValidationError(response.data)
    ser = seen.get("write")
    return (ser.instance if ser is not None else None,
            getattr(response, "data", None))


__all__ = ["CREATE", "DELETE", "UPDATE", "request_for", "view_for", "viewset_for", "write",
           "write_response"]
