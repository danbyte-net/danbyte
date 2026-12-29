"""Problems over the API, under ``/api/problems/`` (docs/architecture/problems.md).

``for/`` and ``open/`` tell anybody who may view an object what they may know of
problems on it, ``reports/`` and ``mine/`` are the reporter's side. The rest is for
the people who work on problems (:mod:`problems.access`).
"""
from __future__ import annotations

import datetime as dt
from collections import defaultdict

from django.db.models import (
    Case,
    CharField,
    Count,
    Exists,
    IntegerField,
    OuterRef,
    Q,
    Subquery,
    Value,
    When,
)
from django.db.models.functions import Left
from django.utils import timezone
from drf_spectacular.types import OpenApiTypes
from drf_spectacular.utils import OpenApiParameter, extend_schema
from rest_framework import mixins, serializers, viewsets
from rest_framework.decorators import action, api_view, permission_classes
from rest_framework.exceptions import NotFound, PermissionDenied, ValidationError
from rest_framework.permissions import SAFE_METHODS, IsAuthenticated
from rest_framework.response import Response

from api.models import Contact
from api.pagination import StandardResultsSetPagination
from api.views import _get_active_tenant
from auth_api import rbac
from oncall import steps
from oncall.models import AlertDelivery, OnCallTeam

from . import about, access, before, known, parts, pick, sets, when, work
from .kinds import KINDS, as_uuid, find, live_names
from .models import AFFECTED, RANK, Problem, ProblemEvent, ProblemReport

OBJECT_PARAMS = [
    OpenApiParameter("object_type", OpenApiTypes.STR, enum=list(KINDS), required=True),
    OpenApiParameter("object_id", OpenApiTypes.UUID, required=True)]
E = ProblemEvent


def _tenant(request):
    tenant = _get_active_tenant(request)
    if tenant is None:
        raise PermissionDenied("No active tenant selected.")
    return tenant


def _object(request, tenant, data):
    """``(kind, object)`` or 404, which says nothing about why."""
    found = find(request.user, tenant, data.get("object_type"), data.get("object_id"))
    if found is None:
        raise NotFound()
    return found


def _refused(err: work.Refused) -> Response:
    return Response({"detail": str(err)},
                    status=429 if isinstance(err, work.TooMany) else 400)


def _team(problem) -> dict | None:
    if problem.team is None:
        return {"id": None, "name": problem.team_name, "color": ""} if problem.team_name else None
    return {"id": str(problem.team_id), "name": problem.team.name, "color": problem.team.color}


# ─── about one object ────────────────────────────────────────────────────────

def _known(entry, workable, asked, via=None) -> dict:
    p = entry.problem
    own = next((r for r in entry.mine if r.pk in asked), entry.mine[0] if entry.mine else None)
    return {
        "id": str(entry.id), "number": f"P-{entry.number}", "since": entry.since,
        "state": entry.state, "team_name": entry.team_name, "public_message": entry.message,
        "reports": entry.reports, "mine": bool(entry.mine), "joined": entry.joined,
        "can_open": p.pk in workable, "report_id": own and str(own.pk),
        "waiting": own is not None and own.pk in asked, **({"via": via} if via else {}),
    }


@extend_schema(summary="Report a problem on this object?", tags=["problems"],
               parameters=OBJECT_PARAMS, responses=OpenApiTypes.OBJECT)
@api_view(["GET"])
@permission_classes([IsAuthenticated])
def for_object(request):
    """Whether this user can report a problem on an object, who would get it, and
    what is known already. 404 when they may not view the object."""
    tenant = _tenant(request)
    kind, obj = _object(request, tenant, request.query_params)
    now, rule = timezone.now(), when.rule_that_answers(tenant, kind, obj)
    looked_at = None
    if rule is not None:
        zone = when.zone_of(rule.team)
        looked_at = {affected: when.said(when.looked_at(rule, rule.team, affected, now, zone), now)
                     for affected in RANK}
    entries = [(k, None) for k in known.open_problems(
        request, tenant, kind.slug, [obj.pk]).get(obj.pk, [])]
    if kind.slug == "application":
        hosts = known.of_application(request, tenant, obj.pk)
        names = live_names((slug, pk) for _k, slug, pk in hosts)
        entries += [(k, {"object_type": slug, "id": str(pk), "name": names.get((slug, pk), "")})
                    for k, slug, pk in hosts]
    workable = set(access.problems_of(request, tenant).filter(
        pk__in=[k.problem.pk for k, _via in entries]).values_list("pk", flat=True)
        ) if entries else set()
    asked = _asked([r for k, _via in entries for r in k.mine])
    return Response({
        "can_report": rule is not None,
        "rule": rule and {"text": rule.text, "team": {
            "id": str(rule.team_id), "name": rule.team.name, "color": rule.team.color}},
        "looked_at": looked_at,
        "problems": [_known(k, workable, asked, via) for k, via in entries],
        "maintenance": about.maintenance(request, tenant, kind, obj, now),
        "known_down_since": about.known_down_since(request, tenant, kind, obj),
    })


@extend_schema(summary="Objects with a reported problem", tags=["problems"],
               parameters=OBJECT_PARAMS[:1], responses=OpenApiTypes.OBJECT)
@api_view(["GET"])
@permission_classes([IsAuthenticated])
def open_objects(request):
    """For the badge in lists: the objects of a kind that this user may view and
    that have an open problem they may know of."""
    tenant, slug = _tenant(request), request.query_params.get("object_type")
    if slug not in KINDS:
        raise ValidationError({"object_type": f"One of {', '.join(KINDS)}."})
    seen = KINDS[slug].seen(request.user, tenant)
    found = known.open_problems(request, tenant, slug, seen.order_by().values("pk"))
    if slug == "application":
        hosts = known.of_applications(request, tenant)
        for pk in set(seen.filter(pk__in=list(hosts)).values_list("pk", flat=True)):
            if hosts[pk]:
                found[pk] = found.get(pk, []) + hosts[pk]
    return Response({"ids": {str(pk): {
        "state": entries[0].state, "since": entries[0].since,
        "count": sum(k.reports for k in entries)} for pk, entries in found.items()}})


@extend_schema(summary="What of problems this user may use", tags=["problems"],
               responses=OpenApiTypes.OBJECT)
@api_view(["GET"])
@permission_classes([IsAuthenticated])
def my_access(request):
    tenant, user = _tenant(request), request.user
    works = access.works(request, tenant)
    teams = access.teams_for(request, tenant).order_by("name") if works else []
    # Whoever only reports has no use for the rules, although they may read them.
    keeps = any(rbac.has_action(user, tenant, "problemrule", a) for a in ("add", "change"))
    return Response({
        "problems": works,
        "rules": (works or keeps) and rbac.has_action(user, tenant, "problemrule", "view"),
        "settings": access.sees_all(user, tenant),
        "teams": [{"id": str(t.pk), "name": t.name, "color": t.color} for t in teams]})


# ─── reporting ───────────────────────────────────────────────────────────────

class ReportSerializer(serializers.Serializer):
    object_type = serializers.CharField()
    object_id = serializers.CharField()
    text = serializers.CharField(max_length=10000)
    affected = serializers.ChoiceField(choices=AFFECTED, default="me")
    since = serializers.DateTimeField(required=False, allow_null=True, default=None)
    other = serializers.BooleanField(default=False)

    def validate_since(self, value):
        now = timezone.now()
        if value is not None and value > now + dt.timedelta(minutes=5):
            raise serializers.ValidationError("This is in the future.")
        if value is not None and value.year < 2000:
            raise serializers.ValidationError("Choose a year from 2000 on.")
        return value


class JoinSerializer(serializers.Serializer):
    text = serializers.CharField(max_length=10000, required=False, allow_blank=True, default="")
    affected = serializers.ChoiceField(choices=AFFECTED, default="me")


class TextSerializer(serializers.Serializer):
    text = serializers.CharField(max_length=10000)


class SolveSerializer(serializers.Serializer):
    text = serializers.CharField(max_length=10000, allow_blank=True, required=False, default="")

    def get_fields(self):
        # "as" can't be the name of an attribute.
        return super().get_fields() | {"as": serializers.ChoiceField(
            source="as_", choices=[Problem.SOLVED, Problem.NOT_A_PROBLEM],
            default=Problem.SOLVED), "at_fault": serializers.ListField(
                child=serializers.UUIDField(), required=False, default=list, max_length=100,
                help_text="The ids of suspected parts.")}


class PartSerializer(serializers.Serializer):
    object_type = serializers.CharField()
    object_id = serializers.UUIDField()


@extend_schema(summary="Report a problem", tags=["problems"], request=ReportSerializer,
               responses={201: OpenApiTypes.OBJECT, 429: OpenApiTypes.OBJECT})
@api_view(["POST"])
@permission_classes([IsAuthenticated])
def reports(request):
    """On an object the user may view and somebody is responsible for. With an
    open problem on it the report is added to that, unless ``other`` is set."""
    tenant = _tenant(request)
    said = ReportSerializer(data=request.data)
    said.is_valid(raise_exception=True)
    data = said.validated_data
    kind, obj = _object(request, tenant, data)
    rule = when.rule_that_answers(tenant, kind, obj)
    if rule is None:
        raise ValidationError({"detail": "Nobody is set to receive problems on this object."})
    try:
        work.check_limit(request.user)
        report, joined = work.report(
            request, tenant, kind, obj, rule, text=data["text"], affected=data["affected"],
            since=data["since"], other=data["other"])
    except work.Refused as err:
        return _refused(err)
    now = timezone.now()
    return Response({
        "id": str(report.pk), "number": report.code, "joined": joined,
        "looked_at": when.said(when.looked_at(rule, rule.team, data["affected"], now), now),
    }, status=201)


# ─── the reporter's own ──────────────────────────────────────────────────────

def _talk(rows) -> dict:
    """``{report id: its questions and answers}``, oldest first. A question to
    everybody is only for those who had reported by then, on that problem."""
    out: dict = {r.pk: [] for r in rows}
    if not rows:
        return out
    of = defaultdict(list)
    for r in rows:
        of[r.problem_id].append(r)
    for e in E.objects.filter(problem__in=of, kind__in=[E.ASKED, E.REPLIED]).filter(
            Q(report__in=out) | Q(asked_of__overlap=list(out))).order_by("created_at"):
        for r in of[e.problem_id]:
            if e.report_id == r.pk or r.pk in e.asked_of:
                out[r.pk].append(e)
    return out


def _asked(rows) -> set:
    """The reports whose reporter has a question to answer."""
    return {pk for pk, events in _talk(rows).items() if events and events[-1].kind == E.ASKED}


def _mine(request, tenant, rows) -> list[dict]:
    problems = {r.problem_id for r in rows}
    workable = set(access.problems_of(request, tenant).filter(pk__in=problems).values_list(
        "pk", flat=True))
    talk = _talk(rows)
    return [_my_row(r, r.problem_id in workable, talk[r.pk]) for r in rows]


def _my_row(r, workable: bool, events) -> dict:
    p, over = r.problem, r.works_at is not None
    team = p.team_name if workable else r.team_name

    def after(at) -> bool:
        """Only what came after their own report, or it would tell that there
        was somebody before them."""
        return at is not None and (workable or at >= r.created_at)

    status = p.status
    if over:
        status = p.SOLVED
    elif status == p.TAKEN and not after(p.taken_at):
        status = p.NEW
    said = [{
        "id": str(e.pk), "at": e.created_at, "from": "team" if e.kind == E.ASKED else "me",
        "name": team if e.kind == E.ASKED else r.reporter_name, "text": e.text,
    } for e in events]
    is_open = p.is_open and not over
    return {
        "id": str(r.pk), "number": r.code, "problem_id": str(p.pk) if workable else None,
        "object": {"object_type": r.object_type, "id": str(r.object_id), "name": r.object_name},
        "text": r.text, "affected": r.affected, "created_at": r.created_at, "status": status,
        "team_name": team,
        "public_message": p.public_message if is_open and after(p.message_at) else "",
        "solved_at": work.closed_at(r), "solved_text": "" if over else p.solved_text,
        "talk": said, "waiting": is_open and bool(said) and said[-1]["from"] == "team",
        "can": {"reply": is_open, "works": is_open, "reopen": work.can_reopen(r)},
    }


def _my_reports(request, tenant):
    return ProblemReport.objects.filter(tenant=tenant, reporter=request.user).select_related(
        "problem")


@extend_schema(summary="What this user reported", tags=["problems"], responses=OpenApiTypes.OBJECT)
@api_view(["GET"])
@permission_classes([IsAuthenticated])
def mine(request):
    tenant = _tenant(request)
    # Open first, as in the list of problems.
    rows = _my_reports(request, tenant).annotate(over=Case(
        When(problem__status__in=Problem.OPEN, works_at__isnull=True, then=Value(0)),
        default=Value(1), output_field=IntegerField())).order_by("over", "-created_at", "pk")
    pages = StandardResultsSetPagination()
    return pages.get_paginated_response(
        _mine(request, tenant, pages.paginate_queryset(rows, request)))


@extend_schema(summary="Answer, works again, or reopen", tags=["problems"], request=TextSerializer,
               responses=OpenApiTypes.OBJECT)
@api_view(["POST"])
@permission_classes([IsAuthenticated])
def mine_do(request, pk, does):
    """One's own report. ``reply/`` takes ``text``."""
    tenant = _tenant(request)
    report = _my_reports(request, tenant).filter(pk=pk).first()
    if report is None:
        raise NotFound()
    try:
        if does == "reply":
            said = TextSerializer(data=request.data)
            said.is_valid(raise_exception=True)
            work.reply(report, request.user, said.validated_data["text"])
        else:
            {"works": work.works_again, "reopen": work.reopen_report}[does](report, request.user)
    except work.Refused as err:
        return _refused(err)
    return Response(_mine(request, tenant, [_my_reports(request, tenant).get(pk=pk)])[0])


# ─── the people who work on them ─────────────────────────────────────────────

ORDERINGS = {
    "created_at": "created_at", "number": "number", "object": "object_name", "team": "team_name",
    "status": "status", "reports": "n_reports", "taken_at": "taken_at", "solved_at": "solved_at",
    "affected": "loud",
}


def is_number(raw: str) -> bool:
    """Digits that ``int`` takes: a superscript two is one to ``isdigit``."""
    return raw.isascii() and raw.isdecimal()


def _choices(raw: str, allowed, name: str) -> list[str]:
    values = [v for v in raw.split(",") if v]
    if bad := [v for v in values if v not in allowed]:
        raise ValidationError({name: f"Unknown: {', '.join(bad)}."})
    return values


class ProblemViewSet(mixins.ListModelMixin, mixins.RetrieveModelMixin, viewsets.GenericViewSet):
    """Reported problems. For the people of the team, and for others with the
    right on problems at the sites they reach."""

    queryset = Problem.objects.all()
    permission_classes = [IsAuthenticated]
    pagination_class = StandardResultsSetPagination
    rbac_action_map = {"destroy": "change"}  # there is none
    lookup_value_regex = "[0-9a-fA-F-]{36}"
    serializer_class = serializers.Serializer

    def get_queryset(self, does=None):
        if self.request is None:
            return Problem.objects.none()
        tenant = _get_active_tenant(self.request)
        if tenant is None:
            return Problem.objects.none()
        does = does or ("view" if self.request.method in SAFE_METHODS else "change")
        reports = ProblemReport.objects.filter(problem=OuterRef("pk")).order_by()
        first = ProblemReport.objects.filter(problem=OuterRef("pk")).order_by(
            "created_at", "number")
        return access.problems_of(self.request, tenant, does).annotate(
            n_reports=Subquery(reports.values("problem").annotate(n=Count("pk")).values("n")),
            first_text=Subquery(first.annotate(cut=Left("text", 200)).values("cut")[:1],
                                output_field=CharField()),
            is_mine=Exists(reports.filter(reporter=self.request.user)),
            loud=Case(*[When(affected=k, then=Value(n)) for k, n in RANK.items()],
                      default=Value(0), output_field=IntegerField()),
        ).select_related("team", "rule", "site", "taken_by__profile",
                         "taken_by_contact__user__profile", "merged_into")

    def filter_queryset(self, rows):
        if self.action != "list":
            return rows
        params, over = self.request.query_params, Case(
            When(status__in=Problem.OPEN, then=Value(0)), default=Value(1),
            output_field=IntegerField())
        statuses = {s for s, _label in Problem.STATUSES}
        if wanted := _choices(params.get("status", ""), statuses | {"open"}, "status"):
            rows = rows.filter(status__in=[
                *wanted, *(Problem.OPEN if "open" in wanted else ())])
        if wanted := _choices(params.get("object_type", ""), KINDS, "object_type"):
            rows = rows.filter(object_type__in=wanted)
        if wanted := _choices(params.get("affected", ""), RANK, "affected"):
            rows = rows.filter(affected__in=wanted)
        for name in ("team", "site", "object_id", "rule"):
            if raw := params.get(name):
                ids = [as_uuid(v) for v in raw.split(",") if v]
                if None in ids:
                    raise ValidationError({name: "Give the id."})
                rows = rows.filter(**{f"{name}__in": ids})
        if params.get("mine") in ("1", "true"):
            rows = rows.filter(is_mine=True)
        if raw := params.get("taken_by"):
            if raw != "me" and not is_number(raw):
                raise ValidationError({"taken_by": "Give the id of an account, or me."})
            rows = rows.filter(taken_by=self.request.user.pk if raw == "me" else int(raw))
        if search := params.get("search", "").strip():
            rows = rows.filter(_search(search))
        order = []
        for name in params.get("ordering", "").split(","):
            if field := ORDERINGS.get(name.lstrip("-")):
                order.append(f"-{field}" if name.startswith("-") else field)
        return rows.annotate(over=over).order_by(
            *(order or ["over"]), "-created_at", "pk")

    # ── answers ──

    def _shared(self, page) -> dict:
        """What a page of rows is read with, in the same queries for any number."""
        request, tenant = self.request, _tenant(self.request)
        teams = OnCallTeam.objects.filter(tenant=tenant, pk__in={p.team_id for p in page})
        return {
            "names": live_names((p.object_type, p.object_id) for p in page),
            "oncall": steps.outlook_problems(page, teams),
            "work": set(access.problems_of(request, tenant, "change").filter(
                pk__in=[p.pk for p in page]).values_list("pk", flat=True)) if page else set(),
        }

    def _row(self, p, shared) -> dict:
        name = shared["names"].get((p.object_type, p.object_id))
        return {
            "id": str(p.pk), "number": p.code,
            "object": {"object_type": p.object_type,
                       "id": str(p.object_id) if name is not None else None,
                       "name": name if name is not None else p.object_name,
                       "site": {"id": str(p.site_id), "name": p.site.name} if p.site else None},
            "rule": {"id": str(p.rule_id), "name": p.rule.name} if p.rule else None,
            "team": _team(p), "status": p.status, "affected": p.affected, "reports": p.n_reports,
            "text": p.first_text or "", "mine": p.is_mine, "created_at": p.created_at,
            "taken_by": about.person(p.taken_by_contact, p.taken_by, p.taken_by_name),
            "taken_at": p.taken_at, "solved_at": p.solved_at, "solved_text": p.solved_text,
            "public_message": p.public_message, "looked_at": p.looked_at,
            "oncall": shared["oncall"].get(p.pk), "can": _can(p, p.pk in shared["work"]),
        }

    @extend_schema(summary="Reported problems", tags=["problems"], responses=OpenApiTypes.OBJECT,
                   parameters=[OpenApiParameter(n, OpenApiTypes.STR) for n in (
                       "status", "team", "object_type", "object_id", "site", "affected", "rule",
                       "mine", "taken_by", "search", "ordering")])
    def list(self, request):
        page = self.paginate_queryset(self.filter_queryset(self.get_queryset()))
        shared = self._shared(page)
        return self.get_paginated_response([self._row(p, shared) for p in page])

    @extend_schema(summary="A reported problem", tags=["problems"], responses=OpenApiTypes.OBJECT)
    def retrieve(self, request, pk=None):
        return self._detail(self.get_object())

    def _detail(self, p) -> Response:
        request, tenant = self.request, _tenant(self.request)
        said = self._row(p, self._shared([p]))
        found = find(request.user, tenant, p.object_type, p.object_id)
        contacts, sight = _contacts(tenant, p), parts.sight_of(request.user, p)
        its_sets = sets.Sight(request, p)
        said |= {
            "merged_into": p.merged_into and {
                "id": str(p.merged_into_id), "number": p.merged_into.code},
            "reported": [{
                "id": str(r.pk), "number": r.code,
                "reporter": about.person(contacts.get(r.reporter_id), r.reporter,
                                         r.reporter_name),
                "mine": r.reporter_id == request.user.pk,
                "text": r.text, "affected": r.affected, "since": r.since,
                "created_at": r.created_at, "works_at": r.works_at,
                "object": {"object_type": r.object_type, "name": r.object_name},
            } for r in p.reports.select_related("reporter__profile")],
            "events": _events(p, contacts, request.user, sight, its_sets),
            "parts": sight.views(), "suspected": _suspected(sight),
            "change_sets": its_sets.view(said["can"]["note"]),
            "facts": about.facts(request, tenant, *found) if found else {},
        }
        return Response(said)

    def _done(self, problem) -> Response:
        """The problem after an action. Who handed it to another team may no
        longer be somebody who sees it."""
        tenant = _tenant(self.request)
        found = self.get_queryset("view").filter(pk=problem.pk, tenant=tenant).first()
        if found is None:
            return Response({"id": str(problem.pk), "number": problem.code, "gone": True})
        return self._detail(found)

    def _do(self, serializer, does) -> Response:
        said = serializer(data=self.request.data)
        said.is_valid(raise_exception=True)
        problem = self.get_object()
        try:
            after = does(problem, work.Actor(self.request.user), **said.validated_data)
        except work.Refused as err:
            return _refused(err)
        return self._done(after if isinstance(after, Problem) else problem)

    # ── actions ──

    @extend_schema(summary="Take a problem", tags=["problems"], request=None,
                   responses=OpenApiTypes.OBJECT)
    @action(detail=True, methods=["post"])
    def take(self, request, pk=None):
        """The people on call aren't asked any more, and the reporters hear that
        somebody works on it."""
        return self._do(serializers.Serializer, work.take)

    @extend_schema(summary="Hand a problem to another team", tags=["problems"],
                   request=OpenApiTypes.OBJECT, responses=OpenApiTypes.OBJECT)
    @action(detail=True, methods=["post"], url_path="hand-over")
    def hand_over(self, request, pk=None):
        class Said(serializers.Serializer):
            team_id = serializers.PrimaryKeyRelatedField(
                source="team", queryset=access.teams_for(request, _tenant(request)))

        return self._do(Said, work.hand_over)

    @extend_schema(summary="Ask the reporters", tags=["problems"], request=OpenApiTypes.OBJECT,
                   responses=OpenApiTypes.OBJECT)
    @action(detail=True, methods=["post"])
    def ask(self, request, pk=None):
        """All of them, or with ``report_id`` one."""
        class Said(TextSerializer):
            report_id = serializers.PrimaryKeyRelatedField(
                source="report", queryset=ProblemReport.objects.filter(problem=pk),
                required=False, allow_null=True)

        return self._do(Said, work.ask)

    @extend_schema(summary="Write a note for the team", tags=["problems"], request=TextSerializer,
                   responses=OpenApiTypes.OBJECT)
    @action(detail=True, methods=["post"])
    def note(self, request, pk=None):
        return self._do(TextSerializer, work.note)

    @extend_schema(summary="Write a message for everybody", tags=["problems"],
                   request=TextSerializer, responses=OpenApiTypes.OBJECT)
    @action(detail=True, methods=["post"])
    def message(self, request, pk=None):
        """For all who may know of the problem. Empty removes it."""
        class Said(serializers.Serializer):
            text = serializers.CharField(max_length=1000, allow_blank=True)

        return self._do(Said, work.message)

    @extend_schema(summary="Solve a problem", tags=["problems"], request=OpenApiTypes.OBJECT,
                   responses=OpenApiTypes.OBJECT)
    @action(detail=True, methods=["post"])
    def solve(self, request, pk=None):
        """``as``: solved, or not_a_problem. ``at_fault``: which of the suspected
        parts it was."""
        return self._do(SolveSerializer, self._with_fault(work.solve))

    def _with_fault(self, does):
        def did(problem, actor, at_fault, **said):
            return does(problem, actor, **said, **sets.faults(
                self.request.user, problem, at_fault))
        return did

    # ── parts and people ──

    def _worked_on(self):
        """The problem, for somebody who works on it: also to read what only
        they need."""
        found = self.get_queryset("change").filter(pk=self.kwargs["pk"]).first()
        if found is None:
            raise NotFound()
        return found

    @extend_schema(summary="Parts to name on a problem", tags=["problems"],
                   parameters=[OpenApiParameter("search", OpenApiTypes.STR)],
                   responses=OpenApiTypes.OBJECT)
    @action(detail=True, methods=["get"], url_path="parts")
    def offer_parts(self, request, pk=None):
        """The parts of its object in groups, with ``search`` the matches there and
        then elsewhere. A part with an open alert comes first, then one changed in
        the last 7 days."""
        return Response({"groups": pick.offered(
            request, self._worked_on(), request.query_params.get("search", ""))})

    @extend_schema(summary="People to name on a problem", tags=["problems"],
                   parameters=[OpenApiParameter("search", OpenApiTypes.STR)],
                   responses=OpenApiTypes.OBJECT)
    @action(detail=True, methods=["get"], url_path="people")
    def offer_people(self, request, pk=None):
        """Only who may open the problem, its team first."""
        from auth_api.avatars import avatar_for
        from auth_api.people_scope import full_name

        found = access.people_for(
            request.user, self._worked_on(), request.query_params.get("search", ""))
        return Response({"results": [{
            "id": u.pk, "username": u.get_username(), "display_name": full_name(u),
            "avatar": avatar_for(u), "team": team} for u, team in found]})

    @extend_schema(summary="Suspect a part", tags=["problems"], request=PartSerializer,
                   responses=OpenApiTypes.OBJECT)
    @action(detail=True, methods=["post"])
    def suspect(self, request, pk=None):
        """Any object :mod:`problems.parts` knows and this person may view."""
        def does(problem, actor, object_type, object_id):
            found = parts.find(request.user, problem.tenant, object_type, object_id)
            if found is None:
                raise NotFound()
            return work.suspect(problem, actor, *found)

        return self._do(PartSerializer, does)

    @extend_schema(summary="No longer suspect a part", tags=["problems"],
                   request=OpenApiTypes.OBJECT, responses=OpenApiTypes.OBJECT)
    @action(detail=True, methods=["post"], url_path="not-suspected")
    def not_suspected(self, request, pk=None):
        class Said(serializers.Serializer):
            part = serializers.UUIDField()

        def does(problem, actor, part):
            sight = parts.sight_of(request.user, problem)
            row = sight.rows.get(part)
            if row is None or not sight.sees(row):
                raise NotFound()
            return work.not_suspected(problem, actor, row)

        return self._do(Said, does)

    @extend_schema(summary="Say what was at fault", tags=["problems"],
                   request=OpenApiTypes.OBJECT, responses=OpenApiTypes.OBJECT)
    @action(detail=True, methods=["post"], url_path="at-fault")
    def at_fault(self, request, pk=None):
        """On a solved problem: all of the suspected parts that were."""
        class Said(serializers.Serializer):
            at_fault = serializers.ListField(child=serializers.UUIDField(), max_length=100)

        return self._do(Said, self._with_fault(work.at_fault))

    # ── change sets ──

    @extend_schema(summary="Make a change set for a problem", tags=["problems"], request=None,
                   responses=OpenApiTypes.OBJECT)
    @action(detail=True, methods=["post"], url_path="make-change-set")
    def make_change_set(self, request, pk=None):
        """Named after the problem and linked to it. ``made`` is the set. It needs
        the rights to add and change change sets as well."""
        made = []
        out = self._do(serializers.Serializer, lambda problem, actor: made.append(
            sets.make(request, problem, actor)))
        if made:
            out.data["made"] = {"id": str(made[0].pk), "name": made[0].name}
        return out

    @extend_schema(summary="Link a change set to a problem", tags=["problems"],
                   request=OpenApiTypes.OBJECT, responses=OpenApiTypes.OBJECT)
    @action(detail=True, methods=["post"], url_path="link-change-set")
    def link_change_set(self, request, pk=None):
        """``change_set``: the id of one this person may view."""
        return self._do(self._its_set(), work.link_set)

    @extend_schema(summary="Unlink a change set from a problem", tags=["problems"],
                   request=OpenApiTypes.OBJECT, responses=OpenApiTypes.OBJECT)
    @action(detail=True, methods=["post"], url_path="unlink-change-set")
    def unlink_change_set(self, request, pk=None):
        """The set itself stays as it is."""
        return self._do(self._its_set(), work.unlink_set)

    def _its_set(self):
        class Said(serializers.Serializer):
            change_set = serializers.PrimaryKeyRelatedField(
                queryset=sets.visible(self.request, _tenant(self.request)))

        return Said

    @extend_schema(summary="Merge into another problem", tags=["problems"],
                   request=OpenApiTypes.OBJECT, responses=OpenApiTypes.OBJECT)
    @action(detail=True, methods=["post"])
    def merge(self, request, pk=None):
        """Its reports go to ``into``. The answer is that problem."""
        class Said(serializers.Serializer):
            into = serializers.PrimaryKeyRelatedField(
                queryset=access.problems_of(request, _tenant(request), "change"))

        return self._do(Said, work.merge)

    @extend_schema(summary="Reopen a problem", tags=["problems"], request=None,
                   responses=OpenApiTypes.OBJECT)
    @action(detail=True, methods=["post"])
    def reopen(self, request, pk=None):
        return self._do(serializers.Serializer, work.reopen)


def _can(p, may: bool) -> dict:
    now, over = may and p.is_open, may and p.status in (p.SOLVED, p.NOT_A_PROBLEM)
    return {"take": now, "hand_over": now, "ask": now, "note": may, "message": now, "solve": now,
            "merge": now, "reopen": over and p.team_id is not None,
            "suspect": may and p.status in work.WITH_PARTS}


def _suspected(sight) -> dict:
    """``{"parts": [{"id", "at_fault"}], "hidden": n}``"""
    rows = [r for r in sight.rows.values() if r.suspected]
    seen = [r for r in rows if sight.sees(r)]
    return {"parts": [{"id": str(r.pk), "at_fault": r.at_fault} for r in seen],
            "hidden": len(rows) - len(seen)}


def _search(text: str) -> Q:
    """The number of the problem or of any report in it, the object, or what was
    written."""
    reports = ProblemReport.objects.filter(problem=OuterRef("pk"))
    q = Q(object_name__icontains=text) | Q(Exists(reports.filter(text__icontains=text)))
    number = text.lower().removeprefix("p-")
    if is_number(number) and len(number) < 10:
        q |= Q(number=int(number)) | Q(Exists(reports.filter(number=int(number))))
    return q


def _contacts(tenant, p) -> dict:
    """``{account id: contact}`` of everybody in the problem."""
    who = {r for r in p.reports.values_list("reporter", flat=True)}
    who |= set(p.events.values_list("actor", flat=True))
    return {c.user_id: c for c in Contact.objects.filter(
        tenant=tenant, user__in=who - {None}).select_related("user__profile")}


#: Kept with the parts in their text (problems.parts).
_WITH_PARTS = {E.NOTE, E.SUSPECTED, E.NOT_SUSPECTED, E.AT_FAULT}
_OF_SETS = {E.SET_MADE, E.SET_LINKED, E.SET_UNLINKED, E.SET_MERGED, E.SET_UNDONE}
_TEAM_ONLY = {E.HANDED_OVER, E.MERGED} | _WITH_PARTS | _OF_SETS
_SAID_AS = {E.REPLIED: "answered"}


def _said(e, sight, its_sets) -> dict:
    """The text of an event as this reader may read it, and in pieces when there
    are parts in it."""
    if e.kind in _OF_SETS:
        return its_sets.of_event(e)
    if e.kind not in _WITH_PARTS:
        return {"text": e.text}
    pieces = parts.pieces(e.text, sight)
    return {"text": parts.plain(e.text, sight), **(
        {"pieces": pieces} if any(isinstance(x, dict) for x in pieces) else {})}


def _events(p, contacts, user, sight, its_sets) -> list[dict]:
    """The timeline, with the mails to the people on call in it."""
    rows = [{
        "id": str(e.pk), "at": e.created_at, "kind": _SAID_AS.get(e.kind, e.kind),
        "person": about.person(contacts.get(e.actor_id), e.actor, e.actor_name or (
            e.report.reporter_name if e.report_id and e.kind != E.ASKED else "")),
        **_said(e, sight, its_sets), "team_only": e.kind in _TEAM_ONLY,
        "report_id": str(e.report_id) if e.report_id else None,
        "mine": e.actor_id == user.pk,
    } for e in p.events.select_related("actor__profile", "report")]
    rows += [{
        "id": str(d.pk), "at": d.sent_at, "kind": "mailed",
        "person": about.person(d.contact, None, d.contact_name), "text": "", "team_only": True,
        "report_id": None, "team": d.team.name, "mine": False,
    } for d in AlertDelivery.objects.filter(
        problem=p, step__isnull=False, status=AlertDelivery.SENT).select_related(
        "contact__user__profile", "team")]
    return sorted(rows, key=lambda r: r["at"])


@extend_schema(summary="Problems an object was named on", tags=["problems"], parameters=[
    OpenApiParameter("object_type", OpenApiTypes.STR, required=True), OBJECT_PARAMS[1],
    OpenApiParameter("version", OpenApiTypes.STR)], responses=OpenApiTypes.OBJECT)
@api_view(["GET"])
@permission_classes([IsAuthenticated])
def problems_before(request):
    """The problems this user may open that were reported on the object, or where it
    or a part of it was suspected, at fault or mentioned. The open ones first."""
    tenant, params = _tenant(request), request.query_params
    found = parts.find(request.user, tenant, params.get("object_type"), params.get("object_id"))
    if found is None:
        raise NotFound()
    return before.answer(request, tenant, *found, params.get("version", ""))


@extend_schema(summary="I have this too", tags=["problems"], request=JoinSerializer,
               responses={201: OpenApiTypes.OBJECT, 429: OpenApiTypes.OBJECT})
@api_view(["POST"])
@permission_classes([IsAuthenticated])
def join(request, pk):
    """Add oneself to a problem one knows of, on an object one may view."""
    tenant = _tenant(request)
    said = JoinSerializer(data=request.data)
    said.is_valid(raise_exception=True)
    problem = Problem.objects.filter(tenant=tenant, pk=pk).first()
    if (problem is None or not known.knows(request, tenant, problem)
            or find(request.user, tenant, problem.object_type, problem.object_id) is None):
        raise NotFound()
    try:
        work.check_limit(request.user)
        report = work.join(request.user, problem, **said.validated_data)
    except work.Refused as err:
        return _refused(err)
    # As it is after joining: more may be affected now.
    problem, now = report.problem, timezone.now()
    at = when.looked_at(problem.rule, problem.team, problem.affected, now)
    return Response({
        "id": str(report.pk), "number": report.code, "joined": True,
        "looked_at": when.said(at, now)}, status=201)
