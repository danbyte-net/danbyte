"""Bulk edits and deletes as background runs (``jobs.runs``).

``background: true`` on any ``bulk-update/`` or ``bulk-delete/`` hands a long
list of ids to a run. The run calls the very same endpoint, as the person who
asked, a part of the ids at a time - so what it may touch, what it refuses and
what it logs are the endpoint's own and are never written twice.
"""
from __future__ import annotations

import csv
import io
import json
import time

from django.urls import resolve
from rest_framework.exceptions import APIException, ValidationError

from core import batch_memo
from jobs import run_files
from jobs.models import RunIssue
from jobs.runs import Handler, KeyReused, QueueDown, Stop, create, register

from . import search_index
from .bulk_delete import bulk_ids, int_bulk_ids, plural_label
from .io import _flat
from .io_views import KEY_REUSED, NO_QUEUE, truthy

#: A shorter list is answered directly, asked for in the background or not.
DIRECT_IDS = 200
MAX_IDS = 100_000
#: Ids of the first call. Each is one transaction, so the next ones grow or
#: shrink towards BATCH_SECONDS: an address goes in a blink, a chassis with
#: its ports does not.
IDS_PER_BATCH = 50
BATCH_SECONDS = 1.0
_LEAST, _MOST = 5, 500

_KINDS = {"bulk_update": "edit", "bulk_delete": "delete"}


class HandedOver(APIException):
    """Not an error: the way out of a view whose work a run has taken over."""

    status_code = 202

    def __init__(self, run):
        from jobs.runs_api import run_json

        super().__init__()
        self.detail = {"run": run_json(run)}


class _NoQueue(APIException):
    status_code = 503
    default_detail = NO_QUEUE


class _KeyReused(APIException):
    status_code = 409
    default_detail = KEY_REUSED


def hand_over(view, request) -> None:
    """Called once a request has passed the view's own checks: raise
    :class:`HandedOver` when it is a long bulk call that may run by itself."""
    kind = _KINDS.get(getattr(view, "action", None))
    if kind is None or not isinstance(request.data, dict):
        return
    data = request.data
    if not truthy(data.get("background")) or data.get("dry_run"):
        return
    if not getattr(view, "background_bulk", True):
        raise ValidationError({"background": "Not available for this type."})
    from .views import _get_active_tenant

    model = view.queryset.model
    read = bulk_ids if model._meta.pk.get_internal_type() == "UUIDField" else int_bulk_ids
    ids = list(dict.fromkeys(read(request, MAX_IDS)))
    tenant = _get_active_tenant(request)
    if len(ids) <= DIRECT_IDS or tenant is None:
        return
    label = plural_label(model)
    try:
        run = create(
            request, tenant, kind=kind, title=label[0].upper() + label[1:],
            object_type=model._meta.model_name, total=len(ids),
            params={"path": request.path,
                    "body": {k: v for k, v in data.items() if k not in ("ids", "background")}},
            chunks=[json.dumps(ids).encode()],
        )
    except QueueDown:
        raise _NoQueue from None
    except KeyReused:
        raise _KeyReused from None
    raise HandedOver(run)


def _call(request, path, body):
    """The endpoint's answer to ``body``, asked as the person of ``request``."""
    from rest_framework.test import APIRequestFactory, force_authenticate

    http = APIRequestFactory().post(
        path, body, format="json", HTTP_HOST=request.get_host(), secure=request.is_secure())
    http.session = request._request.session
    http.user = request.user
    force_authenticate(http, user=request.user, token=request.auth)
    match = resolve(path)
    return match.func(http, *match.args, **match.kwargs)


class _Ids:
    """The ids of a run, and how many to take at a time."""

    def __init__(self, ids):
        self.ids = ids
        self.size = IDS_PER_BATCH

    def took(self, n: int, seconds: float) -> None:
        if n >= self.size or seconds > BATCH_SECONDS:
            fits = int(n * BATCH_SECONDS / max(seconds, 0.01))
            self.size = max(_LEAST, min(_MOST, fits, 4 * self.size))


class BulkRun(Handler):
    unit = "object"

    def __init__(self, kind, done_as):
        self.kind = kind
        #: What the endpoint calls its count: ``updated`` or ``deleted``.
        self.done_as = done_as

    def open(self, run, beat):
        try:
            return _Ids(json.loads(run_files.input_path(run).read_bytes()))
        except FileNotFoundError:
            raise Stop("The list of selected objects is no longer there.") from None

    def step(self, run, opened, request, tenant, limit):
        ids = opened.ids[run.done:run.done + (limit or opened.size)]
        began = time.monotonic()
        # What every object would ask for on its own - a device takes all its
        # ports along - is asked once: the search index, the port counts.
        with batch_memo.batch_memo(), search_index.deferred():
            answer = _call(request, run.params["path"], {**run.params["body"], "ids": ids})
        data = answer.data if isinstance(answer.data, dict) else {"detail": answer.data}
        if answer.status_code >= 400:
            raise Stop(" ".join(_flat(data)) or "The server refused this.")
        opened.took(len(ids), time.monotonic() - began)
        kept = data.get("skipped") or []
        for name, n in ((self.done_as, data.get(self.done_as, 0)), ("skipped", len(kept))):
            run.counts[name] = run.counts.get(name, 0) + n
        place = {str(i): n for n, i in enumerate(ids, start=run.done + 1)}
        RunIssue.objects.bulk_create(
            RunIssue(run=run, number=place[str(k["id"])], message=k["reason"],
                     data={"id": str(k["id"]), "name": k["name"]})
            for k in kept if str(k["id"]) in place)
        run.done += len(ids)
        return run.done >= len(opened.ids)

    def notice(self, run):
        n, kept = run.counts.get(self.done_as, 0), run.counts.get("skipped", 0)
        said = f"{n:,} {self.done_as}" + (f", {kept:,} kept" if kept else "")
        if run.state == run.FAILED:
            return f"{run.title}: {self.kind} stopped after {run.done:,}", f"{said}. {run.detail}"
        return f"{run.title}: {said}", ""

    def issues_file(self, run):
        """The objects that were left alone, and why."""
        from .spreadsheet import csv_cell

        text = io.StringIO()
        out = csv.writer(text)
        out.writerow(["id", "name", "reason"])
        for i in run.issues.order_by("number").iterator(chunk_size=500):
            out.writerow([i.data["id"], csv_cell(i.data["name"]), csv_cell(i.message)])
        return io.BytesIO(text.getvalue().encode()), "csv"


register(BulkRun("edit", "updated"))
register(BulkRun("delete", "deleted"))
