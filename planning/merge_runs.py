"""Merging a large change set as a background run (``jobs.runs``): the same
one transaction, without a web request waiting for it. The undo of one is
reviewed and approved that way too."""
from __future__ import annotations

from rest_framework.exceptions import APIException

from jobs.models import BackgroundRun
from jobs.runs import Handler, Stop, create, register

from . import approval, undo
from . import change_sets as engine
from .models import ChangeSet, ChangeSetState

#: A set this large, or one whose review took this long, merges as a run.
LARGE = 100
SLOW_REVIEW = 10
#: A merge does what the review did and then some, so a set whose review just
#: fitted gets twice the review's time. Not more: the numbers it hands out
#: stay locked until it is through, and nobody can create those types.
MERGE_SECONDS = 2 * engine.RUN_SECONDS
#: What fitted a merge must fit its undo, or a person is left with a set that
#: can't be undone. An undo is not the same work (one deleted site may bring
#: back thousands of rows), so it gets many times a merge's time instead of a
#: promise that it is as fast. It hands out no numbers, so nobody waits to
#: create something meanwhile; only the rows it touches are locked.
UNDO_SECONDS = 10 * 60


def seconds_for(cs) -> int:
    return UNDO_SECONDS if cs.undoes_id else MERGE_SECONDS


def is_large(cs) -> bool:
    review = cs.review or {}
    if cs.changes().count() > LARGE or (review.get("seconds") or 0) > SLOW_REVIEW:
        return True
    return bool(cs.undoes_id) and undo.is_heavy(cs.undoes, LARGE * 10, SLOW_REVIEW)


def start(request, cs, token, why):
    """``why``: the reasons given to go without approval or past a rule."""
    return create(
        request, cs.tenant, kind="merge", title=cs.name, object_type="changeset",
        params={"change_set": str(cs.pk), "token": token, "why": why},
        total=cs.changes().count())


def start_review(request, cs, token=""):
    """Review an undo. With the review's ``token``, approve it. Asking twice
    gets the run that is going on."""
    going = reviewing(cs, request.user)
    if going is not None and going.params["token"] == token:
        return going
    return create(
        request, cs.tenant, kind="review", title=cs.name, object_type="changeset",
        params={"change_set": str(cs.pk), "token": token}, total=cs.changes().count())


def reviewing(cs, user):
    """The review or approval of ``cs`` that ``user`` started and that is
    still going on."""
    return BackgroundRun.objects.filter(
        tenant_id=cs.tenant_id, user=user, kind="review", state__in=BackgroundRun.ACTIVE,
        params__change_set=str(cs.pk)).order_by("-created_at").first()


class _SetRun(Handler):
    unit = "change"
    batched = False
    one_transaction = True

    def found(self, request, action, pk):
        """The change set, asked for the way the API does: the person's rights
        are those of now."""
        from .change_set_api import ChangeSetViewSet

        view = ChangeSetViewSet()
        view.request, view.action = request, action
        view.args, view.kwargs, view.format_kwarg = (), {"pk": pk}, None
        view.check_permissions(request)
        return view._whole(request)

    def cause(self, run) -> str:
        return ""

    def page(self, run) -> str:
        return f"/change-sets/{run.params['change_set']}"


class ReviewRun(_SetRun):
    kind = "review"

    def whole(self, run, opened, request, tenant, beat):
        from .change_set_api import NOT_MERGED, merge_problem

        token = run.params["token"]
        seconds = UNDO_SECONDS
        try:
            cs = self.found(request, "approve" if token else "review", run.params["change_set"])
            seconds = seconds_for(cs)
            how = {"outer": request, "seconds": seconds, "tick": beat}
            if token:
                approval.approve(tenant, request.user, cs, token=token, **how)
            else:
                engine.review(tenant, request.user, cs, **how)
        except NOT_MERGED as exc:
            raise Stop(merge_problem(tenant, request.user, exc=exc, seconds=seconds)[0]) from None
        except APIException as exc:
            raise Stop(_said(exc)) from None
        run.done = run.total

    def notice(self, run):
        did = "approved" if run.params["token"] else "reviewed"
        if run.state == run.FAILED:
            return f"{run.title}: not {did}", run.detail
        return f"{run.title}: {did}", f"{run.total:,} changes"


def _said(exc) -> str:
    from api.io import _flat

    return " ".join(_flat(exc.detail))


class MergeRun(_SetRun):
    kind = "merge"

    def whole(self, run, opened, request, tenant, beat):
        from .change_set_api import NOT_MERGED, merge_problem

        pk = run.params["change_set"]
        cs = ChangeSet.objects.filter(pk=pk, tenant=tenant).first()
        if cs is not None and cs.state == ChangeSetState.MERGED and (
                cs.merged_by_id == run.user_id and cs.merged_at >= run.started_at):
            # The worker died between the merge and saying so.
            run.done = run.total
            run.counts = {"merged": run.total}
            return
        seconds = MERGE_SECONDS
        try:
            cs = self.found(request, "merge", pk)
            seconds = seconds_for(cs)
            report = engine.merge(tenant, request.user, cs, token=run.params["token"],
                                  outer=request, seconds=seconds, tick=beat,
                                  **run.params["why"])
        except NOT_MERGED as exc:
            raise Stop(merge_problem(
                tenant, request.user, exc=exc, seconds=seconds)[0]) from None
        except APIException as exc:
            raise Stop(_said(exc)) from None
        if not report["merged"]:
            raise Stop(merge_problem(tenant, request.user, report=report)[0])
        run.done = run.total
        run.counts = {"merged": run.total}

    def notice(self, run):
        if run.state == run.FAILED:
            return f"{run.title}: not merged", run.detail
        return f"{run.title}: merged", f"{run.total:,} changes"


register(MergeRun())
register(ReviewRun())
