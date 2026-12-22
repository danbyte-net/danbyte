"""Merging a large change set as a background run (``jobs.runs``): the same
one transaction, without a web request waiting for it."""
from __future__ import annotations

from rest_framework.exceptions import APIException

from jobs.runs import Handler, Stop, create, register

from . import change_sets as engine
from .models import ChangeSet, ChangeSetState

#: A set this large, or one whose review took this long, merges as a run.
LARGE = 100
SLOW_REVIEW = 10
#: A merge does what the review did and then some, so a set whose review just
#: fitted gets twice the review's time. Not more: the numbers it hands out
#: stay locked until it is through, and nobody can create those types.
MERGE_SECONDS = 2 * engine.RUN_SECONDS


def is_large(cs) -> bool:
    review = cs.review or {}
    return cs.changes().count() > LARGE or (review.get("seconds") or 0) > SLOW_REVIEW


def start(request, cs, token, why):
    """``why``: the reasons given to go without approval or past a rule."""
    return create(
        request, cs.tenant, kind="merge", title=cs.name, object_type="changeset",
        params={"change_set": str(cs.pk), "token": token, "why": why},
        total=cs.changes().count())


class MergeRun(Handler):
    kind = "merge"
    unit = "change"
    batched = False
    one_transaction = True

    def whole(self, run, opened, request, tenant, beat):
        from .change_set_api import NOT_MERGED, ChangeSetViewSet, merge_problem

        pk = run.params["change_set"]
        cs = ChangeSet.objects.filter(pk=pk, tenant=tenant).first()
        if cs is not None and cs.state == ChangeSetState.MERGED and (
                cs.merged_by_id == run.user_id and cs.merged_at >= run.started_at):
            # The worker died between the merge and saying so.
            run.done = run.total
            run.counts = {"merged": run.total}
            return
        try:
            view = ChangeSetViewSet()
            view.request, view.action = request, "merge"
            view.args, view.kwargs, view.format_kwarg = (), {"pk": pk}, None
            view.check_permissions(request)
            cs = view._whole(request)
            report = engine.merge(tenant, request.user, cs, token=run.params["token"],
                                  outer=request, seconds=MERGE_SECONDS, tick=beat,
                                  **run.params["why"])
        except NOT_MERGED as exc:
            raise Stop(merge_problem(
                tenant, request.user, exc=exc, seconds=MERGE_SECONDS)[0]) from None
        except APIException as exc:
            from api.io import _flat

            raise Stop(" ".join(_flat(exc.detail))) from None
        if not report["merged"]:
            raise Stop(merge_problem(tenant, request.user, report=report)[0])
        run.done = run.total
        run.counts = {"merged": run.total}

    def cause(self, run) -> str:
        return ""

    def notice(self, run):
        if run.state == run.FAILED:
            return f"{run.title}: not merged", run.detail
        return f"{run.title}: merged", f"{run.total:,} changes"

    def page(self, run) -> str:
        return f"/change-sets/{run.params['change_set']}"


register(MergeRun())
