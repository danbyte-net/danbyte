"""Accept a long list of findings as a background run (``jobs.runs``).

The run accepts as the user who asked, a few at a time and with their rights
as they are then; what is refused is listed on the run with its reason.
"""
from __future__ import annotations

import json
import time

from rest_framework.response import Response

from jobs import run_files
from jobs.models import RunIssue
from jobs.runs import Handler, KeyReused, QueueDown, Stop, create, register

from . import accepting

#: A shorter list is answered directly.
DIRECT_IDS = 200
MAX_IDS = 50_000
BATCH = 50
BATCH_SECONDS = 1.0


def hand_over(request, tenant, ids) -> Response:
    from api.io_views import KEY_REUSED, NO_QUEUE
    from jobs.runs_api import run_json

    # The whole list in the order the kinds need each other, not each batch.
    ids = sorted(dict.fromkeys(ids),
                 key=lambda i: accepting.ORDER.get(i.partition(":")[0], 9))
    try:
        run = create(request, tenant, kind="findings", title="Discovery findings",
                     total=len(ids), chunks=[json.dumps(ids).encode()])
    except QueueDown:
        return Response({"detail": NO_QUEUE}, status=503)
    except KeyReused:
        return Response({"detail": KEY_REUSED}, status=409)
    return Response({"run": run_json(run)}, status=202)


class FindingsRun(Handler):
    kind = "findings"
    unit = "finding"

    def open(self, run, beat):
        try:
            return json.loads(run_files.input_path(run).read_bytes())
        except FileNotFoundError:
            raise Stop("The list of selected findings is no longer there.") from None

    def step(self, run, opened, request, tenant, limit):
        from .findings_api import accept_now
        from .gate import active

        if not active(tenant):
            raise Stop("Discovery is off.")
        end = time.monotonic() + BATCH_SECONDS
        most, first = limit or BATCH, run.done
        while run.done < len(opened) and run.done - first < most and (
                run.done == first or time.monotonic() < end):
            ids = opened[run.done:run.done + min(most, 10)]
            out = accept_now(request, tenant, ids)
            for name, n in (("accepted", len(out["created"]) + len(out["already"])),
                            ("failed", len(out["refused"]))):
                run.counts[name] = run.counts.get(name, 0) + n
            place = {i: n for n, i in enumerate(ids, start=run.done + 1)}
            RunIssue.objects.bulk_create(
                RunIssue(run=run, number=place[r["id"]], message=r["reason"],
                         data={"id": r["id"], "name": r["title"]}) for r in out["refused"])
            run.done += len(ids)
        return run.done >= len(opened)

    def page(self, run):
        return "/discovery/findings"

    def notice(self, run):
        said, kept = f"{run.counts.get('accepted', 0):,} accepted", run.counts.get("failed", 0)
        if kept:
            said += f", {kept:,} not accepted"
        if run.state == run.FAILED:
            return f"{run.title}: accepting stopped after {run.done:,}", f"{said}. {run.detail}"
        return f"{run.title}: {said}", ""

    def issues_file(self, run):
        from api.bulk_runs import BulkRun

        return BulkRun.issues_file(self, run)


register(FindingsRun())
