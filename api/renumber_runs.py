"""Renumbering a large prefix as a background run (``jobs.runs``): the same one
transaction as in a request, without a page waiting for it.

It holds the rows it moves until it is through, and that can be minutes. Whoever
saves something in the old or the new space meanwhile is told so at once
(:func:`keep_out`) instead of waiting for the lock; everything else in the
tenant can be edited as always.
"""
from __future__ import annotations

import ipaddress
import time

from django.conf import settings
from django.db import OperationalError
from django.utils import timezone
from rest_framework.exceptions import APIException
from rest_framework.response import Response

from core import batch_memo, numbers
from jobs.models import BackgroundRun
from jobs.runs import (
    BUSY_RETRIES,
    LOCK_WAIT_MS,
    STALE,
    Handler,
    KeyReused,
    QueueDown,
    Stop,
    create,
    is_lock_conflict,
    register,
)

from . import renumber as rn
from .models import IPAddress, IPRange, Prefix

KIND = "renumber"
#: More prefixes and addresses than this become a run, for a caller that takes
#: one. About three seconds of work.
LARGE = 500
#: More than this is not tried in a request: it would be cut off halfway.
MOST_IN_REQUEST = 5000


# ── starting ─────────────────────────────────────────────────────────────────


def hand_over(request, prefix, body, tenant) -> Response | None:
    """The answer of a run, or None: small enough to do at once."""
    from .io_views import KEY_REUSED, NO_QUEUE, truthy

    try:
        old, new = rn.parse_target(prefix, body.get("new_prefix"))
        keep_out(prefix.tenant_id, prefix.vrf_id, old, new)
    except rn.RenumberError:
        pass  # said by who makes the plan
    size = rn.size_of(prefix)
    wants_run = truthy(body.get("background"))
    if size <= (LARGE if wants_run else MOST_IN_REQUEST):
        return None
    # What is in the way is said now, not by the run.
    plan = rn.checked_plan(prefix, body.get("new_prefix"), request.user, tenant)
    if not wants_run:
        raise rn.RenumberError(
            f"{len(plan.changes):,} objects are too many for one request. "
            "Send background: true.", field_name="background")
    from jobs.runs_api import run_json

    try:
        run = create(
            request, tenant, kind=KIND, title=f"{plan.old} to {plan.new}",
            object_type="prefix", total=len(plan.changes),
            params={"object_id": str(prefix.pk), "old": str(plan.old), "new": str(plan.new),
                    "vrf": str(prefix.vrf_id or "")})
    except QueueDown:
        if size <= MOST_IN_REQUEST:
            return None
        return Response({"detail": NO_QUEUE}, status=503)
    except KeyReused:
        return Response({"detail": KEY_REUSED}, status=409)
    return Response({"run": run_json(run, request)}, status=202)


# ── working ──────────────────────────────────────────────────────────────────


class RenumberRun(Handler):
    kind = KIND
    unit = "object"
    batched = False
    one_transaction = True

    def found(self, request, pk) -> Prefix:
        """The prefix, asked for the way the API does: the person's rights are
        those of now."""
        from .viewsets import PrefixViewSet

        view = PrefixViewSet()
        view.request, view.action = request, "renumber"
        view.args, view.kwargs, view.format_kwarg = (), {"pk": pk}, None
        view.check_permissions(request)
        return view.get_object()

    def whole(self, run, opened, request, tenant, beat):
        from django.http import Http404

        new = run.params["new"]
        try:
            prefix = self.found(request, run.params["object_id"])
        except Http404:
            raise Stop("This prefix no longer exists, or you may no longer view it.") from None
        except APIException as exc:
            raise Stop(str(exc.detail)) from None
        if self._through(run, prefix):
            run.done, run.counts = run.total, {"renumbered": run.total}
            return
        if str(prefix.cidr) != run.params["old"] or str(prefix.vrf_id or "") != run.params["vrf"]:
            raise Stop(f"{run.params['old']} was changed after this was asked for.")
        for turn in range(BUSY_RETRIES + 1):
            try:
                plan = self._apply(run, prefix, new, request.user, tenant, beat)
                break
            except rn.RenumberError as exc:
                raise Stop(exc.message) from None
            except OperationalError as exc:
                if not is_lock_conflict(exc):
                    raise
                # Somebody is saving in there. They go first.
                beat(0)
                time.sleep(min(0.1 * (turn + 1), 2))
        else:
            raise Stop("Somebody else kept saving in this address space. Nothing was changed. "
                       "Try again.")
        run.done = run.total = len(plan.changes)
        run.counts = {"renumbered": run.total}

    @staticmethod
    def _apply(run, prefix, new, user, tenant, beat):
        # Rows without a number get one when they are saved. Taken beforehand:
        # the counter would be locked until the end, and with it every new
        # prefix and address of the tenant.
        plan = rn.checked_plan(prefix, new, user, tenant)
        run.total = len(plan.changes)
        BackgroundRun.objects.filter(pk=run.pk).update(total=run.total)
        wanted: dict[str, int] = {}
        for c in plan.changes:
            if getattr(c.obj, "numid", 0) is None:
                label = c.obj._meta.label_lower
                wanted[label] = wanted.get(label, 0) + 1
        with numbers.reserved(tenant.pk, wanted) as block:
            plan = rn.apply_plan(prefix, new, user, tenant, tick=beat, wait_ms=LOCK_WAIT_MS)
            block.saved = True
        return plan

    @staticmethod
    def _through(run, prefix) -> bool:
        """The worker died between saving it all and saying so."""
        from audit.models import ChangeLogEntry

        return str(prefix.cidr) == run.params["new"] and ChangeLogEntry.objects.filter(
            object_type="api.prefix", object_id=str(prefix.pk),
            request_id=run.request_id).exists()

    def page(self, run) -> str:
        return f"/prefixes/{run.params['object_id']}"

    def notice(self, run):
        if run.state == run.FAILED:
            return f"{run.title}: not renumbered", run.detail
        return f"{run.title}: renumbered", f"{run.total:,} objects"


register(RenumberRun())


# ── others meanwhile ─────────────────────────────────────────────────────────


class BeingRenumbered(APIException):
    status_code = 409

    def __init__(self):
        super().__init__()
        # Not which one: they may not be allowed to view it.
        self.detail = {
            "detail": "This address space is being renumbered right now. Nothing was saved. "
                      "Try again when it is done.",
            "code": "renumbering"}


def _moving(tenant_id) -> list[dict]:
    """The spaces runs are moving now. Asked in web requests only: a job can
    wait for its turn, a page can't."""
    if not settings.WSGI_SERVER or tenant_id is None:
        return []
    return batch_memo.remember(
        ("renumbering", str(tenant_id)), [BackgroundRun],
        lambda: list(BackgroundRun.objects.filter(
            tenant_id=tenant_id, kind=KIND, state=BackgroundRun.RUNNING,
            # One whose worker died holds nothing. It starts anew later.
            heartbeat_at__gt=timezone.now() - STALE,
        ).values_list("params", flat=True)))


def keep_out(tenant_id, vrf_id, *nets) -> None:
    """Refuse a write in a space that a run is moving or moving to."""
    for space in _moving(tenant_id):
        if space["vrf"] != str(vrf_id or ""):
            continue
        for side in (space["old"], space["new"]):
            busy = ipaddress.ip_network(side)
            for value in nets:
                try:
                    net = ipaddress.ip_network(str(value), strict=False)
                except ValueError:
                    continue
                # What holds the whole space is not moved.
                if net.version == busy.version and net.subnet_of(busy):
                    raise BeingRenumbered


_FIELDS = {Prefix: ("cidr",), IPAddress: ("ip_address",),
           IPRange: ("start_address", "end_address")}


def _before(sender, instance, raw=False, **kwargs):
    if raw or not _moving(instance.tenant_id):
        return
    fields = _FIELDS[sender]
    keep_out(instance.tenant_id, instance.vrf_id, *(getattr(instance, f) for f in fields))
    # One that leaves the space is held as well.
    was = sender.objects.filter(pk=instance.pk).values("vrf_id", *fields).first()
    if was is not None:
        keep_out(instance.tenant_id, was["vrf_id"], *(was[f] for f in fields))


def connect_signals() -> None:
    from django.db.models.signals import pre_delete, pre_save

    for model in (Prefix, IPAddress, IPRange):
        for signal, name in ((pre_save, "save"), (pre_delete, "delete")):
            signal.connect(_before, sender=model, weak=False,
                           dispatch_uid=f"renumber:{name}:{model._meta.label_lower}")
