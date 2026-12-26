"""Deleting a large tenant as a background run (``jobs.runs``, #623).

It is the same one transaction as :func:`core.tenant_delete.force_delete_tenant`
in a request: until it is through everything is there, and a run that fails, is
cancelled or loses its worker has deleted nothing. Meanwhile the tenant is
closed (``core.tenant_lock``); the end of the run opens it again when it is
still there.

The run belongs to no tenant, because its own goes. Who may see it:
``jobs.runs_api.visible``.
"""
from __future__ import annotations

import logging
import time
from datetime import timedelta

from django.conf import settings
from django.db import DatabaseError, connection, transaction
from django.db.models import ProtectedError

from jobs import runs
from jobs.models import BackgroundRun
from jobs.runs import Handler, Later, Stop

from . import tenant_lock
from .models import Tenant
from .tenant_delete import force_delete_tenant, rows_of

log = logging.getLogger("danbyte.tenants")

KIND = "tenant_delete"
#: More rows than this become a run. A few seconds of work.
LARGE = 10_000
#: How long the delete waits for a row somebody else is saving, and how often
#: it starts over after that.
LOCK_WAIT_MS = 30_000
TRIES = 3
#: A closed tenant without a run after this long is opened again.
LEFT_BEHIND = timedelta(minutes=5)

NOTHING = "Nothing was deleted."
BROKE = "An error stopped it. It is in the log of the worker."
GONE = "This tenant no longer exists."


def run_of(tenant) -> BackgroundRun | None:
    """The run that is deleting ``tenant``."""
    return BackgroundRun.objects.filter(
        kind=KIND, state__in=BackgroundRun.ACTIVE, params__object_id=str(tenant.pk)).first()


def start(request, tenant) -> BackgroundRun:
    """Close ``tenant`` and queue the run that deletes it. Raises
    :class:`tenant_lock.BeingDeleted`, ``QueueDown`` and ``KeyReused``."""
    total = max(rows_of(tenant), 1)
    params = {"object_id": str(tenant.pk)}
    tenant_lock.lock(tenant)
    run = None
    try:
        run = runs.create(
            request, None, kind=KIND, title=tenant.name, object_type="tenant",
            total=total, params=params)
        return run
    finally:
        # Not started, or the same call again got a run that is over by now.
        if run is None or not run.active:
            tenant_lock.unlock([tenant.pk])


def may_delete(user, tenant, token=None) -> bool:
    """What ``TenantViewSet`` asks of a request, asked again: the right to
    delete this tenant, in this tenant."""
    from auth_api.permissions import user_tenants_listed
    from auth_api.rbac import writable_tenants

    # A superuser also reaches one that was turned off.
    reached = user.is_superuser or user_tenants_listed(user).filter(pk=tenant.pk).exists()
    return reached and tenant.pk in writable_tenants(user, [tenant], "delete", token)


class TenantDeleteRun(Handler):
    kind = KIND
    unit = "object"
    batched = False
    one_transaction = True

    def acting(self, run):
        """As ``jobs.runs.acting``, which works in the run's own tenant. This
        one's is closed, and gone in the end."""
        from rest_framework.request import Request
        from rest_framework.test import APIRequestFactory

        from auth_api.models import ApiToken
        from auth_api.permissions import user_tenants_listed

        user = run.user
        if user is None or not user.is_active:
            raise Stop("The person who started this no longer has access here.")
        token = None
        if run.token_id:
            token = ApiToken.objects.filter(
                pk=run.token_id, user=user, tenant__in=user_tenants_listed(user)).first()
            # None as well once it went with the tenant it is for.
            if (token is None or token.is_expired or token.read_only
                    or token.mode != "full") and self._tenant(run) is not None:
                raise Stop("The API token that started this is no longer valid.")
        host = next((h for h in settings.ALLOWED_HOSTS
                     if h and "*" not in h and not h.startswith(".")), "localhost")
        http = APIRequestFactory().get("/", HTTP_HOST=host, secure=True)
        http.user, http.session = user, {}
        request = Request(http)
        request.user, request.auth = user, token
        return request, None

    @staticmethod
    def _tenant(run) -> Tenant | None:
        return Tenant.objects.filter(pk=run.params["object_id"]).first()

    def _check(self, run, tenant) -> None:
        from auth_api.models import ApiToken

        user, token = run.user, None
        if run.token_id:
            token = ApiToken.objects.filter(pk=run.token_id, user=user).first()
            if token is None:
                raise Stop("The API token that started this is no longer valid.")
        if user is None or not user.is_active or not may_delete(user, tenant, token):
            raise Stop("The person who started this may no longer delete this tenant.")

    def open(self, run, beat):
        tenant = self._tenant(run)
        if tenant is None:
            return
        # Its own runs end first: they hold rows of it.
        for pk in BackgroundRun.objects.filter(
                tenant=tenant, state__in=BackgroundRun.ACTIVE).values_list("pk", flat=True):
            runs.cancel(pk)
        if BackgroundRun.objects.filter(tenant=tenant, state__in=BackgroundRun.ACTIVE).exists():
            raise Later
        run.total = max(rows_of(tenant), 1)

    def whole(self, run, opened, request, tenant, beat):
        for turn in range(TRIES):
            target = self._tenant(run)
            if target is None:
                if not self._through(run):
                    raise Stop(GONE)
                break
            self._check(run, target)
            if target.deleting_at is None:
                tenant_lock.lock(target)
            try:
                self._delete(run, target, beat)
                break
            except ProtectedError as exc:
                kinds = sorted({str(o._meta.verbose_name_plural) for o in exc.protected_objects})
                raise Stop(f"Something still needs it: {', '.join(kinds[:5])}.") from None
            except DatabaseError as exc:
                # Something still wrote in it, or holds a row of it.
                if not disturbed(exc):
                    raise self._broke(run) from None
                if turn + 1 == TRIES:
                    raise Stop("Something kept saving in this tenant.") from None
                beat(0)
                time.sleep(2)
            except runs.MEANT:
                raise
            except Exception:
                raise self._broke(run) from None
        run.done, run.counts = run.total, {"deleted": run.total}

    @staticmethod
    def _delete(run, tenant, beat) -> None:
        from audit.bulk import log_bulk_delete

        with transaction.atomic():
            with connection.cursor() as cur:
                cur.execute(f"SET LOCAL lock_timeout = {int(LOCK_WAIT_MS)}")
            log_bulk_delete([tenant])
            force_delete_tenant(tenant, tell=lambda n: beat(min(n, run.total)))

    @staticmethod
    def _broke(run) -> Stop:
        """It would most likely fail there again: open the tenant and say so,
        and don't keep it closed for more tries."""
        log.exception("tenant %s not deleted", run.params["object_id"])
        return Stop(BROKE)

    @staticmethod
    def _through(run) -> bool:
        """The worker died between deleting it all and saying so."""
        from audit.models import ChangeAction, ChangeLogEntry

        return ChangeLogEntry.objects.filter(
            object_type="core.tenant", object_id=run.params["object_id"],
            action=ChangeAction.DELETE, request_id=run.request_id).exists()

    def ended(self, run):
        if run.state == run.DONE:
            return
        tenant_lock.unlock([run.params["object_id"]])
        run.done = 0  # all of it is there again
        if run.state == run.FAILED and self._tenant(run) is not None:
            run.detail = f"{run.detail} {NOTHING}"
        run.save(update_fields=["done", "detail", "updated_at"])

    def resuming(self, run):
        tenant = self._tenant(run)
        if tenant is None:
            raise Stop(GONE)
        self._check(run, tenant)
        try:
            tenant_lock.lock(tenant)
        except tenant_lock.BeingDeleted:
            raise Stop("This tenant is already being deleted.") from None

    def sweep(self):
        """Open the tenants whose run is gone without a word."""
        closed = tenant_lock.locked_ids(older_than=LEFT_BEHIND)
        if closed:
            going = set(BackgroundRun.objects.filter(
                kind=KIND, state__in=BackgroundRun.ACTIVE).values_list(
                "params__object_id", flat=True))
            tenant_lock.unlock([pk for pk in closed if str(pk) not in going])

    def notice(self, run):
        if run.state == run.FAILED:
            return f"{run.title}: not deleted", run.detail
        return f"{run.title}: deleted", f"{run.total:,} objects"


def disturbed(exc) -> bool:
    """Whether a delete failed only because something, such as a check that just
    finished, wrote in the tenant at the same time."""
    return runs.is_lock_conflict(exc) or _points_at_gone(exc)


def _points_at_gone(exc) -> bool:
    """A row that came in meanwhile points at one that was deleted."""
    cause = getattr(exc, "__cause__", None)
    return (getattr(cause, "sqlstate", None) or getattr(cause, "pgcode", None)) == "23503"


runs.register(TenantDeleteRun())
