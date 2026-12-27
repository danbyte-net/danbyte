"""Reviewing, approving and merging a large change set as a background run
(``jobs.runs``): the same one transaction, without a web request waiting for it.
What a set may hold has to fit, so a run gets many times what a request does."""
from __future__ import annotations

from django.db.models import F
from rest_framework.exceptions import APIException

from jobs.models import BackgroundRun
from jobs.runs import Handler, Stop, create, register

from . import approval, undo
from . import change_sets as engine
from .models import ChangeSet, ChangeSetState

#: A set this large, or one whose review took this long, is a run.
LARGE = 100
SLOW_REVIEW = 10
#: Nobody waits for a review (core.trial), and a merge takes its numbers
#: beforehand (core.numbers): only who edits the same objects has to wait for
#: it. So this is a limit for what went wrong, not for what is large.
RUN_SECONDS = 10 * 60
#: A page that asked for a run after all: how long the request tries first.
TRY_SECONDS = 20


def is_large(cs) -> bool:
    review = cs.review or {}
    if cs.changes().count() > LARGE or (review.get("seconds") or 0) > SLOW_REVIEW:
        return True
    return bool(cs.undoes_id) and undo.is_heavy(cs.undoes, LARGE * 10, SLOW_REVIEW)


def start(request, cs, token, why, solve=None):
    """``why``: the reasons given to go without approval or past a rule.
    ``solve``: the problem it solves (:func:`problems.sets.solving`)."""
    return create(
        request, cs.tenant, kind="merge", title=cs.name, object_type="changeset",
        params={"change_set": str(cs.pk), "token": token, "why": why, "solve": solve},
        total=cs.changes().count())


def start_review(request, cs, token="", comment=""):
    """Review it. With the review's ``token``, approve it. Asking twice gets
    the run that is going on."""
    going = reviewing(cs, request.user)
    if going is not None and going.params["token"] == token:
        return going
    return create(
        request, cs.tenant, kind="review", title=cs.name, object_type="changeset",
        params={"change_set": str(cs.pk), "token": token, "comment": str(comment or "")[:2000]},
        total=cs.changes().count())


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
        try:
            cs = self.found(request, "approve" if token else "review", run.params["change_set"])
            how = {"outer": request, "seconds": RUN_SECONDS, "tick": beat}
            if token:
                approval.approve(tenant, request.user, cs, token=token,
                                 comment=run.params.get("comment", ""), **how)
            else:
                engine.review(tenant, request.user, cs, **how)
                if ChangeSet.objects.filter(
                        pk=cs.pk).exclude(review_revision=F("revision")).exists():
                    raise Stop("It was changed while it was reviewed. Review it again.")
        except NOT_MERGED as exc:
            raise Stop(merge_problem(
                tenant, request.user, exc=exc, seconds=RUN_SECONDS)[0]) from None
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
        from problems.sets import solving

        from .change_set_api import NOT_MERGED, merge_problem

        pk = run.params["change_set"]
        cs = ChangeSet.objects.filter(pk=pk, tenant=tenant).first()
        if cs is not None and cs.state == ChangeSetState.MERGED and (
                cs.merged_by_id == run.user_id and cs.merged_at >= run.started_at):
            # The worker died between the merge and saying so.
            run.done = run.total
            run.counts = {"merged": run.total}
            return
        try:
            cs = self.found(request, "merge", pk)
            report = engine.merge(tenant, request.user, cs, token=run.params["token"],
                                  outer=request, seconds=RUN_SECONDS, tick=beat,
                                  then=solving(request, cs, run.params.get("solve")),
                                  **run.params["why"])
        except NOT_MERGED as exc:
            raise Stop(merge_problem(
                tenant, request.user, exc=exc, seconds=RUN_SECONDS)[0]) from None
        except APIException as exc:
            raise Stop(_said(exc)) from None
        if not report["merged"]:
            raise Stop(merge_problem(tenant, request.user, report=report)[0])
        run.done = run.total
        run.counts = {"merged": run.total}

    def notice(self, run):
        if run.state == run.FAILED:
            return f"{run.title}: not merged", run.detail
        return f"{run.title}: merged", f"{run.total:,} changes" + (
            ", and the problem is solved" if run.params.get("solve") else "")


register(MergeRun())
register(ReviewRun())
