"""A tenant that is being deleted, closed to everyone (#623).

Deleting a large one takes minutes, in a background run
(``core.tenant_delete_run``). From the moment somebody asks for it until it is
gone, or free again because the run failed or was cancelled, ``deleting_at`` is
set and ``is_active`` is off. That closes it for all that already leaves out an
inactive tenant: the switcher, API tokens, Outposts, the syncs, reports. The
rest is here:

* whoever is working in it gets :class:`BeingDeleted` from
  ``api.views._get_active_tenant``, the one place every request asks for its
  tenant. They are not moved to another tenant without a word: what they were
  typing would be saved there.
* a queued job for it is not run (``jobs.gate``).
* the periodic jobs that go over all tenants leave it out
  (:func:`leave_out`). They would wait for the rows the run holds, and every
  other tenant's checks with them.

What still slips in is harmless: it is deleted with the rest, or PostgreSQL
refuses it because what it points at is gone.
"""
from __future__ import annotations

from datetime import timedelta

from django.db.models import Case, F, Q, When
from django.utils import timezone
from rest_framework.exceptions import APIException

#: The tenants people work in, also while they are being deleted.
WORKED_IN = Q(is_active=True) | Q(deleting_at__isnull=False, deleting_was_active=True)

CODE = "tenant_deleting"

#: What answers without a tenant, so that whoever is in this one can see what
#: is going on and choose another. Everything else under ``/api/`` is refused.
_OPEN = ("/api/tenants/", "/api/background-runs/", "/api/notifications/", "/api/auth/")
_OPEN_EXACT = ("/api/me/", "/api/me/prefs/", "/api/me/avatar/")


class BeingDeleted(APIException):
    status_code = 409

    def __init__(self, tenant):
        super().__init__()
        self.detail = {"detail": f"{tenant.name} is being deleted. Nothing was saved.",
                       "code": CODE}


def nothing_in(tenant, request) -> None:
    """The active tenant of ``request``, whose tenant is being deleted: None
    for what works without one, and for what is no API request (a job, a
    socket), which then has nowhere to work. :class:`BeingDeleted` otherwise."""
    path = getattr(request, "path", "") or ""
    if path.startswith("/api/") and path not in _OPEN_EXACT and not path.startswith(_OPEN):
        raise BeingDeleted(tenant)


def lock(tenant) -> None:
    """Close ``tenant``. :class:`BeingDeleted` when it is closed already."""
    if not _rows().filter(pk=tenant.pk, deleting_at__isnull=True).update(
            deleting_at=timezone.now(), deleting_was_active=F("is_active"), is_active=False):
        raise BeingDeleted(tenant)


def unlock(ids) -> int:
    """Open these again, as they were."""
    return _rows().filter(pk__in=ids, deleting_at__isnull=False).update(
        is_active=Case(When(deleting_was_active=False, then=False), default=True),
        deleting_at=None, deleting_was_active=None)


def locked_ids(older_than: timedelta | None = None) -> list:
    """The tenants being deleted now. One small query: there are few tenants."""
    rows = _rows().filter(deleting_at__isnull=False)
    if older_than is not None:
        rows = rows.filter(deleting_at__lt=timezone.now() - older_than)
    return list(rows.values_list("pk", flat=True))


def leave_out(rows, field: str = "tenant"):
    """``rows`` without those of a tenant that is being deleted. The query is
    the same as ever when there is none."""
    ids = locked_ids()
    return rows.exclude(**{f"{field}__in": ids}) if ids else rows


def _rows():
    from .models import Tenant

    return Tenant.objects.order_by()


class TenantLockMiddleware:
    """:class:`BeingDeleted` from a plain Django view, answered as the REST
    framework answers it."""

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        return self.get_response(request)

    def process_exception(self, request, exception):
        from django.http import JsonResponse

        if isinstance(exception, BeingDeleted):
            return JsonResponse(exception.detail, status=exception.status_code)
        return None
