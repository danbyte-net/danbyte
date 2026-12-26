"""The periodic jobs (``core.schedule``) for the Jobs page: what each does, how it
went, when it runs next, and a switch.

Who may open the Jobs page sees the jobs. They work for the whole installation,
so what a run wrote about its work, which can name another tenant's things, is
for its administrators only. Only a superuser switches a job or starts one.
"""
from __future__ import annotations

from datetime import UTC, datetime, timedelta

from django.utils import timezone
from drf_spectacular.types import OpenApiTypes
from drf_spectacular.utils import extend_schema, inline_serializer
from rest_framework import serializers
from rest_framework.exceptions import APIException, NotFound, PermissionDenied, ValidationError
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from auth_api.permissions import can_manage_deployment, user_has_perm
from core import job_switch, scheduler_watch
from core.beat import LOCK_KEY, REQUESTS_KEY, local_now
from core.models import ScheduledJob, ScheduledRun
from core.schedule import SCHEDULE, ScheduledTask, find
from core.version import deployment_method

#: Runs one job's page lists.
RECENT = 20
#: Commands of one job that ran within this time of each other are one run.
ONE_ROUND = timedelta(hours=1)
#: A run with a timer of its own that says it is running for longer has died.
LONGEST = timedelta(hours=6)
#: The worst first: how a run of several commands went.
_WORST = (ScheduledRun.FAILED, ScheduledRun.RUNNING, ScheduledRun.OK, ScheduledRun.SKIPPED)


class CannotRun(APIException):
    status_code = 409


def sees_words(user) -> bool:
    """Whether ``user`` reads what a run said about its work."""
    return can_manage_deployment(user)


def tasks_here(said: dict | None) -> tuple[ScheduledTask, ...]:
    """The jobs this kind of installation has."""
    return tuple(t for t in SCHEDULE if t.in_container or _bare_metal(said))


def _bare_metal(said) -> bool:
    return said["bare_metal"] if said else deployment_method() != "docker"


class Page:
    """What is the same for all rows of one answer."""

    def __init__(self, request):
        self.user = request.user
        self.words = sees_words(request.user)
        self.scheduler = scheduler_watch.state()
        self.said = self.scheduler.said
        self.unknown = self.scheduler.state == scheduler_watch.UNKNOWN
        self.states = job_switch.job_states(self.said)
        self.now = local_now()
        self._turned_on: dict | None = None

    @property
    def running(self) -> bool | None:
        """Whether the scheduler runs; None when Redis can't be asked."""
        return None if self.unknown else self.said is not None

    def own_timer(self, task) -> bool:
        return task.own_timer and _bare_metal(self.said)

    def is_late(self, task, runs: dict) -> bool:
        """Whether a job that is on missed its turns (ScheduledTask.is_late). Not
        one that still runs, or whose turn has not come since the scheduler
        started or the job was switched on. Without Redis nobody can tell."""
        if self.unknown or not (self.states[task.name].on or self.own_timer(task)):
            return False
        starts = [runs[n].started_at for n in task.run_names if n in runs]
        began = [max(starts)] if starts else []
        if self.said and self.said.get("since"):
            began.append(datetime.fromtimestamp(self.said["since"], UTC))
        if not began:
            return False
        if not task.is_late(self.now, max(began)):
            return False
        turned = self.turned_on.get(task.name)
        if turned and not task.is_late(self.now, turned):
            return False
        return not self._runs_now(task, runs)

    @property
    def turned_on(self) -> dict:
        if self._turned_on is None:
            self._turned_on = dict(
                ScheduledJob.objects.filter(on=True).values_list("name", "updated_at"))
        return self._turned_on

    def _runs_now(self, task, runs) -> bool:
        if self.own_timer(task):
            # Nothing holds a lock for it. A run that died stays "running".
            return any(runs[n].status == ScheduledRun.RUNNING
                       and self.now - runs[n].started_at < LONGEST for n in task.run_names
                       if n in runs)
        try:
            with job_switch.redis_now() as redis:
                return bool(redis.exists(LOCK_KEY.format(name=task.name)))
        except job_switch.Unreachable:
            return True

    def row(self, task, runs) -> dict:
        state, timer = self.states[task.name], self.own_timer(task)
        # A timer of its own does not read DANBYTE_SCHEDULER_OFF.
        on = state.on or timer
        why_not = self.why_not_by_hand(task, on, state)
        return {
            "name": task.name, "title": task.title, "does": task.does, "stops": task.stops,
            "every_seconds": task.every, "at": sorted(task.at), "cadence": task.cadence,
            "on": on, "off_by": "" if on else state.off_by,
            "off_by_user": state.by if self.words and not on else "",
            "off_at": None if on else state.at,
            "fixed": task.fixed, "may_switch": self.user.is_superuser and not task.fixed
            and state.off_by != "server",
            "may_run": self.user.is_superuser and why_not is None, "why_not_run": why_not,
            "next_run": task.next_at(self.now) if on and (timer or self.running) else None,
            "last_run": _together(task, runs, self.words),
            "late": self.is_late(task, runs),
        }

    def other(self, run) -> dict:
        """What logs its runs and is not in the schedule: a plugin's job, or a
        command run by hand."""
        why = "Not started by the scheduler."
        return {
            "name": run.name, "title": run.label, "does": "", "stops": "", "every_seconds": None,
            "at": [], "cadence": "", "on": True, "off_by": "", "off_by_user": "", "off_at": None,
            "fixed": why, "may_switch": False, "may_run": False, "why_not_run": why,
            "next_run": None, "last_run": run_dict(run, self.words), "late": False}

    def why_not_by_hand(self, task, on, state) -> str | None:
        if self.own_timer(task):
            return "It has a timer of its own."
        if not task.by_hand:
            return "It sends email, so it only runs at its time."
        if not on and state.off_by == "server":
            return "It is off on the server."
        if self.running is None:
            return "Redis does not answer."
        return None if self.running else "The scheduler is not running."


def run_dict(run, words: bool) -> dict:
    out = {"id": str(run.id), "status": run.status, "summary": run.summary, "detail": run.detail,
           "started_at": run.started_at, "finished_at": run.finished_at,
           "duration_seconds": run.duration_seconds}
    return out if words else {**out, "summary": "", "detail": {}}


def _together(task, runs: dict, words: bool) -> dict | None:
    """The last run of a job, which may be several commands: how it went at its
    worst, from the first start to the last end."""
    last = [runs[n] for n in task.run_names if n in runs]
    if not last:
        return None
    newest = max(r.started_at for r in last)
    last = [r for r in last if r.started_at >= newest - ONE_ROUND]
    worst = min(last, key=lambda r: _WORST.index(r.status))
    start, ends = min(r.started_at for r in last), [r.finished_at for r in last]
    end = max(ends) if all(ends) else None
    return {**run_dict(worst, words), "started_at": start, "finished_at": end,
            "duration_seconds": (end - start).total_seconds() if end else None}


def latest_runs() -> dict[str, ScheduledRun]:
    return {r.name: r for r in
            ScheduledRun.objects.order_by("name", "-started_at").distinct("name")}


def _may_look(request) -> None:
    if not user_has_perm(request.user, "jobs.manage"):
        raise PermissionDenied("You don't have permission to manage jobs.")


def _superuser(request) -> None:
    if not request.user.is_superuser or getattr(request.auth, "tenant_id", None):
        raise PermissionDenied("Only a superuser can do this.")


def _task(name: str) -> ScheduledTask:
    task = find(name)
    if task is None:
        raise NotFound("No such job.")
    return task


def _one(request, name) -> dict:
    task = find(name)
    recent = list(ScheduledRun.objects.filter(name__in=task.run_names if task else [name])
                  .order_by("-started_at")[:RECENT])
    if task is None and not recent:
        raise NotFound("No such job.")
    page = Page(request)
    return {**(page.row(task, latest_runs()) if task else page.other(recent[0])),
            "runs": [{**run_dict(r, page.words), "label": r.label} for r in recent]}


class PeriodicJobs(APIView):
    permission_classes = [IsAuthenticated]

    @extend_schema(tags=["jobs"], request=None, responses=OpenApiTypes.OBJECT,
                   summary="The periodic jobs, how each went and when it runs next")
    def get(self, request):
        _may_look(request)
        page, latest = Page(request), latest_runs()
        ours = {n for t in SCHEDULE for n in t.run_names}
        return Response({
            "scheduler_running": page.running, "scheduler_last_run": page.scheduler.last,
            "bare_metal": _bare_metal(page.said),
            "jobs": [page.row(t, latest) for t in tasks_here(page.said)]
            + [page.other(r) for n, r in latest.items() if n not in ours]})


class PeriodicJob(APIView):
    permission_classes = [IsAuthenticated]

    @extend_schema(tags=["jobs"], request=None, responses=OpenApiTypes.OBJECT,
                   summary="One periodic job and its last runs")
    def get(self, request, name):
        _may_look(request)
        return Response(_one(request, name))

    @extend_schema(tags=["jobs"], responses=OpenApiTypes.OBJECT,
                   request=inline_serializer("PeriodicJobSwitch",
                                             {"on": serializers.BooleanField()}),
                   summary="Switch a periodic job on or off (superusers)")
    def patch(self, request, name):
        _superuser(request)
        task = _task(name)
        given = request.data.get("on") if isinstance(request.data, dict) else None
        if not isinstance(given, bool):
            raise ValidationError({"on": ["Must be true or false."]})
        if task.fixed:
            raise ValidationError({"on": [task.fixed]})
        if task.name in job_switch.off_on_server():
            raise ValidationError({"on": ["This job is off on the server, in "
                                          "DANBYTE_SCHEDULER_OFF. Remove it there first."]})
        job_switch.switch(task, given, request.user)
        return Response(_one(request, task.name))


class RunPeriodicJob(APIView):
    permission_classes = [IsAuthenticated]

    @extend_schema(tags=["jobs"], request=None, responses=OpenApiTypes.OBJECT,
                   summary="Ask the scheduler to run a periodic job now (superusers)")
    def post(self, request, name):
        import django_rq

        _superuser(request)
        task, page = _task(name), Page(request)
        if task not in tasks_here(page.said):
            raise NotFound("No such job.")
        why = page.row(task, {})["why_not_run"]
        if why:
            raise CannotRun(why)
        redis = django_rq.get_connection()
        if redis.exists(LOCK_KEY.format(name=task.name)):
            raise CannotRun("It is running now.")
        redis.sadd(REQUESTS_KEY, task.name)
        return Response({"asked": True, "at": timezone.now()}, status=202)


class JobsThatAreOff(APIView):
    """For the pages that miss a job which is off: every signed-in user."""

    permission_classes = [IsAuthenticated]

    @extend_schema(tags=["jobs"], request=None, responses=OpenApiTypes.OBJECT,
                   summary="The periodic jobs that are off, and what stops without them")
    def get(self, request):
        bare = _bare_metal(None)
        return Response({"jobs": [
            {"name": s.name, "title": s.title, "stops": s.stops, "off_by": s.off_by}
            for s in job_switch.job_states().values()
            if not s.on and not (find(s.name).own_timer and bare)]})
