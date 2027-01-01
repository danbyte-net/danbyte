"""On-call over the API, under ``/api/oncall/`` (docs/reference/api/on-call.md).

``teams/``, ``rotations/``, ``shifts/`` and ``absences/`` are what people plan;
``schedule/``, ``gaps/`` and ``current/`` say who is on call.

A rotation and a shift are part of their team: adding, changing or deleting one
is a change of the team, asks for that right, and stands in the team's history.
"""
from __future__ import annotations

import datetime as dt
import re
import uuid
from dataclasses import replace
from datetime import UTC

from django.db import transaction
from django.db.models import Prefetch, Q
from django.utils import timezone
from django.utils.dateparse import parse_date, parse_datetime
from drf_spectacular.types import OpenApiTypes
from drf_spectacular.utils import (
    OpenApiParameter,
    extend_schema,
    extend_schema_field,
    inline_serializer,
)
from rest_framework import permissions, serializers
from rest_framework.decorators import action, api_view, permission_classes
from rest_framework.exceptions import PermissionDenied, ValidationError
from rest_framework.response import Response

from api.bulk_delete import SafeBulkDeleteMixin
from api.business_hours import describe
from api.contact_people import picked_contact
from api.drawing_pdf import reader_zone
from api.models import Contact, Site
from api.serializers import (
    CustomFieldsSerializerMixin,
    NumIdModelSerializer,
    ObjectPermsSerializerMixin,
    TaggableSerializerMixin,
    TagSerializer,
    TenantScopedPrimaryKeyRelatedField,
)
from api.views import _get_active_tenant
from api.viewsets import (
    NATURAL_NAME,
    CatalogLocalityMixin,
    TenantScopedViewSet,
    _tag_params_filter,
)
from audit.bulk import log_field_change
from auth_api import rbac, working_site
from auth_api.people_scope import for_viewer
from core.effective_settings import effective_datetime_values
from core.models import Tag
from core.tags import TAGS
from core.timezones import resolve_timezone
from monitoring.models import HolidayCalendar

from . import feed, handover, handover_api, reach, roster, stepaway, steps, takeover, workday
from . import schedule as sc
from .models import (
    OnCallAbsence,
    OnCallMember,
    OnCallRotation,
    OnCallShift,
    OnCallTeam,
    OnCallTurn,
)

MAX_DAYS = 100
MAX_MEMBERS = 50
#: Beside each other in one team.
MAX_ROTATIONS = 10
_COLOR = re.compile(r"^#[0-9a-fA-F]{6}$")
MEMBERS = Prefetch("members", queryset=OnCallMember.objects.select_related(
    "contact__user__profile", "standby__user__profile"))


# ─── who may see and do what ─────────────────────────────────────────────────

def teams_of(request, action: str = "view"):
    """The teams of the active tenant the caller may ``action``."""
    tenant = _get_active_tenant(request)
    if tenant is None:
        return OnCallTeam.objects.none()
    return rbac.restrict_queryset(
        OnCallTeam.objects.filter(tenant=tenant), request.user, tenant, "oncallteam", action)


def contacts_seen(request):
    """The contacts the caller may name: those they may view, and those of the
    teams they may view. An id of anybody else's is not found, so it can't be
    used to read a name and a phone number."""
    tenant = _get_active_tenant(request)
    if tenant is None:
        return Contact.objects.none()
    mine = Contact.objects.filter(tenant=tenant)
    seen = rbac.restrict_queryset(mine, request.user, tenant, "contact", "view")
    if getattr(request.user, "is_superuser", False):
        return seen
    return mine.filter(Q(pk__in=seen.values("pk")) | in_teams(teams_of(request)))


def in_teams(teams, prefix: str = "") -> Q:
    """Rows whose contact is part of one of ``teams``."""
    members = OnCallMember.objects.filter(rotation__team__in=teams)
    return (Q(**{f"{prefix}pk__in": members.values("contact")})
            | Q(**{f"{prefix}pk__in": members.filter(standby__isnull=False).values("standby")})
            | Q(**{f"{prefix}pk__in": teams.values("fallback")})
            | Q(**{f"{prefix}pk__in": teams.filter(second__isnull=False).values("second")})
            | Q(**{f"{prefix}pk__in": OnCallShift.objects.filter(
                team__in=teams).values("contact")}))


class ContactField(TenantScopedPrimaryKeyRelatedField):
    default_error_messages = {
        "does_not_exist": "This contact doesn't exist, or you may not see it.",
    }

    def __init__(self, **kwargs):
        if not kwargs.get("read_only"):
            kwargs.setdefault("queryset", Contact.objects.all())
        super().__init__(**kwargs)

    def get_queryset(self):
        request = self.context.get("request") if self.context else None
        return super().get_queryset() if request is None else contacts_seen(request)


class TeamField(TenantScopedPrimaryKeyRelatedField):
    """The team of a rotation or shift: one the caller may change."""

    default_error_messages = {
        "does_not_exist": "This team doesn't exist, or you may not change it.",
    }

    def get_queryset(self):
        request = self.context.get("request") if self.context else None
        return super().get_queryset() if request is None else teams_of(request, "change")


class TeamSiteField(TenantScopedPrimaryKeyRelatedField):
    """The site of a team. Somebody whose right on teams is limited to sites
    picks one of those, also without any other right there."""

    def get_queryset(self):
        request = self.context.get("request") if self.context else None
        tenant = _get_active_tenant(request) if request is not None else None
        if tenant is not None:
            action = "add" if getattr(self.parent, "instance", None) is None else "change"
            sites = rbac.site_scope(request.user, tenant, "oncallteam", action)
            if sites is not None:
                return Site.objects.filter(tenant=tenant, pk__in=sites)
        return super().get_queryset()


@extend_schema_field(OpenApiTypes.OBJECT)
class PersonField(serializers.Field):
    def __init__(self, **kwargs):
        super().__init__(read_only=True, **kwargs)

    def to_representation(self, value):
        return roster.person(value)


# ─── teams ───────────────────────────────────────────────────────────────────

class RotationSerializer(serializers.ModelSerializer):
    team_id = TeamField(source="team", queryset=OnCallTeam.objects.all())
    handover_time = serializers.TimeField(format="%H:%M", required=False)
    members = serializers.SerializerMethodField()
    member_ids = ContactField(source="member_contacts", many=True, write_only=True)
    standby_ids = serializers.ListField(
        child=ContactField(allow_null=True), write_only=True, required=False,
        help_text="The standby of each of member_ids, in the same order; null for none. "
                  "Left out: everybody keeps the one they have.")

    class Meta:
        model = OnCallRotation
        fields = ["id", "team_id", "name", "hours", "starts_on", "handover_time", "turn_days", "members",
                  "member_ids", "standby_ids", "created_at", "updated_at"]
        read_only_fields = ["id", "created_at", "updated_at"]
        # The answer of validate() says what to do; the constraint stays.
        validators = []

    @extend_schema_field(serializers.ListField(child=serializers.DictField()))
    def get_members(self, obj):
        return [{**roster.person(m.contact), "standby": roster.person(m.standby)}
                for m in obj.members.all()]

    def validate_name(self, value):
        return value.strip()

    def validate_hours(self, value):
        return _weekly(value)

    def validate_handover_time(self, value):
        return value.replace(second=0, microsecond=0)

    def validate_starts_on(self, value):
        return _sane(value)

    def validate_member_ids(self, value):
        if not value:
            raise serializers.ValidationError("Add at least one person.")
        if len(value) > MAX_MEMBERS:
            raise serializers.ValidationError(f"At most {MAX_MEMBERS} people.")
        if len({c.pk for c in value}) != len(value):
            raise serializers.ValidationError("Each person can be in the rotation once.")
        return value

    def _check_standbys(self, attrs) -> None:
        if "standby_ids" not in attrs:
            return
        contacts = attrs.get("member_contacts") or (
            self.instance.member_contacts if self.instance else [])
        standbys = attrs["standby_ids"]
        if len(standbys) != len(contacts):
            raise serializers.ValidationError({
                "standby_ids": "Give one for each person in the rotation, or null."})
        for contact, standby in zip(contacts, standbys, strict=True):
            if contact == standby:
                raise serializers.ValidationError({
                    "standby_ids": f"{contact.name} can't be on standby in their own turn."})

    def validate(self, attrs):
        _same_team(self.instance, attrs)
        self._check_standbys(attrs)
        team = attrs.get("team") or self.instance.team
        first = attrs.get("starts_on") or self.instance.starts_on
        old = self.instance.name if self.instance else None
        others = OnCallRotation.objects.filter(team=team)
        if self.instance is not None:
            others = others.exclude(pk=self.instance.pk)
        name = attrs.get("name", old or "")
        # "night" after "Night" is the same one, not one beside it.
        known = {n.casefold(): n for n in others.values_list("name", flat=True)}
        if old is None:
            name = known.get(name.casefold(), name)
            if len({*known.values(), name}) > MAX_ROTATIONS:
                raise serializers.ValidationError({
                    "name": f"At most {MAX_ROTATIONS} rotations beside each other."})
        elif name != old and name.casefold() != old.casefold() and name.casefold() in known:
            raise serializers.ValidationError({
                "name": f"{team.name} already has a rotation {name}." if name
                else "Give this rotation a name."})
        attrs["name"] = name
        if others.filter(starts_on=first, name=old if old is not None else name).exists():
            raise serializers.ValidationError({
                "starts_on": f"{team.name} already has {_called(name)} from this day. "
                             "Change that one, or choose another day."})
        return attrs

    def _members(self, rotation, contacts, standbys):
        had = {m.contact_id: m.standby for m in rotation.members.select_related("standby")}
        if contacts is None:
            contacts = rotation.member_contacts
        if standbys is None:
            standbys = [had.get(c.pk) for c in contacts]
        rotation.members.all().delete()
        OnCallMember.objects.bulk_create([
            OnCallMember(rotation=rotation, contact=c, position=n, standby=s)
            for n, (c, s) in enumerate(zip(contacts, standbys, strict=True))])
        getattr(rotation, "_prefetched_objects_cache", {}).pop("members", None)

    def create(self, validated):
        contacts, standbys = validated.pop("member_contacts"), validated.pop("standby_ids", None)
        with transaction.atomic():
            rotation = super().create(validated)
            self._members(rotation, contacts, standbys)
        return rotation

    def update(self, instance, validated):
        contacts = validated.pop("member_contacts", None)
        standbys = validated.pop("standby_ids", None)
        old = instance.name
        with transaction.atomic():
            rotation = super().update(instance, validated)
            if rotation.name != old:
                # Its name, on what it follows and on its turns too: a new name
                # makes no new rotation.
                same = {"team": rotation.team}
                OnCallRotation.objects.filter(**same, name=old).update(name=rotation.name)
                OnCallTurn.objects.filter(**same, rotation=old, source__in=[
                    sc.ROTATION, sc.AWAY_COVER]).update(rotation=rotation.name)
            if contacts is not None or standbys is not None:
                self._members(rotation, contacts, standbys)
        return rotation


def _called(name: str) -> str:
    return f"a rotation {name}" if name else "a rotation"


def _weekly(value) -> dict:
    from api.business_hours import ScheduleError, validate_schedule

    try:
        return validate_schedule(value)
    except ScheduleError as err:
        raise serializers.ValidationError(str(err)) from err


def _same_team(instance, attrs) -> None:
    if instance is not None and "team" in attrs and attrs["team"] != instance.team:
        raise serializers.ValidationError(
            {"team_id": "The team can't be changed. Delete this one and add it to the other team."})


def _sane(value):
    """A year the calendar can count with."""
    if not 2000 <= value.year <= 2200:
        raise serializers.ValidationError("Choose a year between 2000 and 2200.")
    return value


class TeamSerializer(ObjectPermsSerializerMixin, CustomFieldsSerializerMixin,
                     TaggableSerializerMixin, NumIdModelSerializer):
    cf_model = "oncallteam"

    site = serializers.SerializerMethodField()
    site_id = TeamSiteField(
        source="owning_site", queryset=Site.objects.all(), write_only=True, required=False,
        allow_null=True)
    fallback = PersonField()
    fallback_id = ContactField(source="fallback", write_only=True, error_messages={
        "required": "Choose a fallback.", "null": "Choose a fallback."})
    second = PersonField()
    holiday_calendar = serializers.SerializerMethodField()
    holiday_calendar_id = TenantScopedPrimaryKeyRelatedField(
        source="holiday_calendar", queryset=HolidayCalendar.objects.all(), write_only=True,
        required=False, allow_null=True)
    second_id = ContactField(source="second", write_only=True, required=False, allow_null=True)
    rotations = RotationSerializer(many=True, read_only=True)
    now = serializers.SerializerMethodField()
    effective_timezone = serializers.SerializerMethodField()
    tags = TagSerializer(many=True, read_only=True)
    tag_ids = TenantScopedPrimaryKeyRelatedField(
        source="tags", queryset=Tag.objects.all(), write_only=True, required=False, many=True)

    class Meta:
        model = OnCallTeam
        fields = [
            "id", "numid", "name", "color", "description", "site", "site_id", "timezone",
            "effective_timezone",
            "fallback", "fallback_id", "hours", "outside_hours", "step_minutes", "second",
            "second_id", "skip_second", "handover_mail", "before_mail", "end_mail",
            "workday_mails", "self_away", "holiday_calendar", "holiday_calendar_id", "rotations", "now", "tags", "tag_ids",
            "custom_fields", "permissions",
            "created_at", "updated_at",
        ]
        read_only_fields = ["id", "numid", "created_at", "updated_at"]
        # validate_name() answers for the name, whatever its case.
        validators = []

    @extend_schema_field(OpenApiTypes.OBJECT)
    def get_site(self, obj):
        s = obj.owning_site
        return {"id": str(s.pk), "name": s.name} if s else None

    @extend_schema_field(OpenApiTypes.OBJECT)
    def get_holiday_calendar(self, obj):
        c = obj.holiday_calendar
        return {"id": str(c.pk), "name": c.name} if c else None

    @extend_schema_field(OpenApiTypes.OBJECT)
    def get_now(self, obj):
        """Worked out once for the whole page."""
        known = self.context.setdefault("oncall_now", {})
        if obj.pk not in known:
            page = getattr(self.parent, "instance", None)
            page = page if isinstance(page, list) and obj in page else [obj]
            request = self.context.get("request")
            known.update(roster.now_of(
                page, timezone.now(), request and takeover.viewer(request, page)))
        return known[obj.pk]

    def get_effective_timezone(self, obj) -> str:
        """The zone that counts: the team's own, else the tenant's."""
        if obj.timezone:
            return obj.timezone
        if "oncall_zone" not in self.context:
            self.context["oncall_zone"] = effective_datetime_values(obj.tenant)["timezone"]
        return self.context["oncall_zone"]

    def validate_name(self, value):
        value = value.strip()
        request = self.context.get("request")
        others = OnCallTeam.objects.filter(name__iexact=value, tenant=(
            _get_active_tenant(request) if request else getattr(self.instance, "tenant", None)))
        if self.instance is not None:
            others = others.exclude(pk=self.instance.pk)
        if others.exists():
            raise serializers.ValidationError("There is already a team with this name.")
        return value

    def validate_color(self, value):
        if value and not _COLOR.match(value):
            raise serializers.ValidationError("Enter a color such as #1f6feb.")
        return value

    def validate_timezone(self, value):
        found = resolve_timezone(value)
        if found is None:
            raise serializers.ValidationError(
                "Unknown time zone. Use a name such as Europe/Copenhagen.")
        return found

    def validate_hours(self, value):
        return _weekly(value)


class TeamPickerSerializer(NumIdModelSerializer):
    class Meta:
        model = OnCallTeam
        fields = ["id", "numid", "name", "color"]


class TakeOverSerializer(serializers.Serializer):
    contact_id = ContactField(source="contact", required=False, allow_null=True,
                              help_text="Who takes over. Left out: yourself.")
    until = serializers.DateTimeField(required=False, allow_null=True,
                                      help_text="Left out: until this turn ends.")
    note = serializers.CharField(required=False, allow_blank=True, max_length=255)
    instead_of_id = serializers.UUIDField(
        source="instead_of", required=False, allow_null=True,
        help_text="Who you take over from. Refused when somebody else is on call by now.")

    def validate_until(self, value):
        return value and _sane(value)


class TeamViewSet(CatalogLocalityMixin, SafeBulkDeleteMixin, TenantScopedViewSet):
    """On-call teams. The people in them read with name, phone and email, also
    for somebody without the right on contacts."""

    queryset = OnCallTeam.objects.select_related(
        "tenant", "fallback__user__profile", "second__user__profile",
        "holiday_calendar").order_by(
        NATURAL_NAME)
    serializer_class = TeamSerializer
    # Taking over is decided in oncall.takeover: people of the team may.
    rbac_action_map = {"bulk_delete": "delete", "test": "change", "take_over": "view",
                       "give_back": "view", "calendar_link": "view", "my_turn": "view",
                       "hand_over": "view", "step_away": "view"}

    @extend_schema(methods=["GET"], summary="Whom alerts of a team reach, and why not",
                   responses=OpenApiTypes.OBJECT)
    @extend_schema(
        methods=["POST"], summary="Send a test mail to one person of a team",
        request=inline_serializer("OnCallTest", {"contact_id": serializers.UUIDField(
            required=False, allow_null=True,
            help_text="Left out: whoever gets an alert now.")}),
        responses=OpenApiTypes.OBJECT)
    @action(detail=True, methods=["get", "post"])
    def test(self, request, pk=None):
        """Takes the right to change the team, also to look."""
        team = self.get_object()
        if request.method == "GET":
            return reach.listed(request, team)
        return reach.send_test(request, team)

    @extend_schema(summary="Take over from the person on call now", request=TakeOverSerializer,
                   responses=OpenApiTypes.OBJECT)
    @action(detail=True, methods=["post"], url_path="take-over")
    def take_over(self, request, pk=None):
        """People of the team for themselves, until the turn is over. With the
        right to change the team anybody, as long as it takes."""
        team = self.get_object()
        said = TakeOverSerializer(data=request.data, context=self.get_serializer_context())
        said.is_valid(raise_exception=True)
        takeover.take_over(request, team, shift_line, **said.validated_data)
        return self._now(request, team)

    @extend_schema(summary="Give the turn back that was taken over", request=None,
                   responses=OpenApiTypes.OBJECT)
    @action(detail=True, methods=["post"], url_path="give-back")
    def give_back(self, request, pk=None):
        team = self.get_object()
        takeover.give_back(request, team, shift_line)
        return self._now(request, team)

    @extend_schema(summary="Your own turn, and who can take it", responses=OpenApiTypes.OBJECT,
                   parameters=[OpenApiParameter(
                       "at", OpenApiTypes.DATETIME,
                       description="A moment in the turn. Left out: the one you have now."),
                       OpenApiParameter(
                       "until", OpenApiTypes.DATETIME,
                       description="Until when you would be away, for `instead`.")])
    @action(detail=True, methods=["get"], url_path="my-turn")
    def my_turn(self, request, pk=None):
        return Response(handover.my_turn(
            request, self.get_object(), _moment(request, "at"), _moment(request, "until")))

    @extend_schema(summary="Say that you can't be on call",
                   request=handover_api.StepAwaySerializer, responses=OpenApiTypes.OBJECT)
    @action(detail=True, methods=["post"], url_path="step-away")
    def step_away(self, request, pk=None):
        """In your own turn, when the team has *self_away* on. Counts at once:
        alerts go to the standby, or else to the fallback."""
        team = self.get_object()
        asked = handover_api.StepAwaySerializer(data=request.data)
        asked.is_valid(raise_exception=True)
        return Response(handover_api.said(
            stepaway.step_away(request, team, **asked.validated_data), request.user))

    @extend_schema(summary="Hand over your own turn", request=handover_api.HandOverSerializer,
                   responses=OpenApiTypes.OBJECT)
    @action(detail=True, methods=["post"], url_path="hand-over")
    def hand_over(self, request, pk=None):
        """Asks the person first. With *hand_over_unasked* on the team, or the
        right to change it, they have the turn at once."""
        team = self.get_object()
        asked = handover_api.HandOverSerializer(data=request.data)
        asked.is_valid(raise_exception=True)
        return Response(handover_api.said(
            handover.hand_over(request, team, **asked.validated_data), request.user))

    @extend_schema(methods=["GET"], responses=feed.LINK, summary="Your calendar link to a team")
    @extend_schema(methods=["POST"], request=None, responses={201: feed.NEW_LINK},
                   summary="Make a calendar link to a team")
    @extend_schema(methods=["DELETE"], responses={204: None},
                   summary="Remove your calendar link to a team")
    @action(detail=True, methods=["get", "post", "delete"], url_path="calendar-link")
    def calendar_link(self, request, pk=None):
        """Your own link: nobody else's changes. A new one ends the one before."""
        team = self.get_object()
        return feed.answer(request, team.tenant, team)

    def _now(self, request, team) -> Response:
        return Response(roster.now_of(
            [team], timezone.now(), takeover.viewer(request, [team]))[team.pk])

    def get_serializer_class(self):
        if self.action == "list" and self.request.query_params.get("picker") == "1":
            return TeamPickerSerializer
        return self.serializer_class

    def get_queryset(self):
        qs = super().get_queryset().prefetch_related(
            TAGS, Prefetch("rotations", queryset=OnCallRotation.objects.prefetch_related(MEMBERS)))
        if self.request:
            s = self.request.query_params.get("search", "").strip()
            if s:
                qs = qs.filter(Q(name__icontains=s) | Q(description__icontains=s))
            qs = _tag_params_filter(qs, self.request.query_params)
        return qs

    def perform_create(self, serializer):
        """A team of somebody limited to one site is that site's."""
        tenant = self._tenant_or_403()
        if serializer.validated_data.get("owning_site") is None:
            sites = rbac.site_scope(self.request.user, tenant, "oncallteam", "add")
            if sites is not None:
                if len(sites) != 1:
                    raise ValidationError({"site_id": "Choose one of your sites."})
                serializer.save(tenant=tenant, owning_site_id=next(iter(sites)))
                return
        super().perform_create(serializer)


def shift_line(shift) -> str:
    kind = "cover" if shift.is_cover else "shift"
    start, end = (t.astimezone(UTC) for t in (shift.start, shift.end))
    return f"{shift.contact.name}, {kind} {start:%Y-%m-%d %H:%M} to {end:%Y-%m-%d %H:%M} UTC"


# ─── rotations and shifts: parts of a team ───────────────────────────────────

class _TeamPartViewSet(TenantScopedViewSet):
    rbac_object_type = "oncallteam"
    rbac_action_map = {"create": "change", "destroy": "change"}

    def get_queryset(self):
        if self.request is None or _get_active_tenant(self.request) is None:
            return self.queryset.none()
        read = self.request.method in permissions.SAFE_METHODS
        teams = teams_of(self.request, "view" if read else "change")
        qs = self.queryset.filter(team__in=teams)
        team = _uuids(self.request.query_params, "team")
        return qs.filter(team__in=team) if team else qs

    def _assert_write_in_site_scope(self, response, action):
        """The base looks for the site on the row; here it is the team's."""
        if not teams_of(self.request, "change").filter(
                pk=(response.data or {}).get("team_id")).exists():
            raise PermissionDenied("You may not change this team.")

    #: What the team's history calls a row, and how one reads there.
    log_name = ""

    def line(self, obj) -> str:
        raise NotImplementedError

    def perform_create(self, serializer):
        obj = serializer.save(tenant=self._tenant_or_403())
        log_field_change(obj.team, self.log_name, None, self.line(obj))

    def perform_update(self, serializer):
        old = self.line(serializer.instance)
        obj = serializer.save()
        log_field_change(obj.team, self.log_name, old, self.line(obj))

    def perform_destroy(self, instance):
        team, old = instance.team, self.line(instance)
        instance.delete()
        log_field_change(team, self.log_name, old, None)


class RotationViewSet(_TeamPartViewSet):
    queryset = OnCallRotation.objects.select_related("team").prefetch_related(MEMBERS).order_by(
        "team__name", "name", "starts_on")
    serializer_class = RotationSerializer
    log_name = "rotation"

    def line(self, obj) -> str:
        days = "1 day" if obj.turn_days == 1 else f"{obj.turn_days} days"
        people = ", ".join(
            f"{m.contact.name} (standby {m.standby.name})" if m.standby else m.contact.name
            for m in obj.members.all())
        name = f"{obj.name}: from" if obj.name else "From"
        hours = f", {describe(obj.hours)}" if obj.hours else ""
        return f"{name} {obj.starts_on} {obj.handover_time:%H:%M}, turns of {days}{hours}: {people}"


class _PeriodSerializer(serializers.ModelSerializer):
    """``start`` before ``end``, as whole minutes."""

    contact = PersonField()
    contact_id = ContactField(source="contact", write_only=True, error_messages={
        "required": "Choose a person.", "null": "Choose a person."})

    def validate_start(self, value):
        return _sane(value).replace(second=0, microsecond=0)

    validate_end = validate_start

    def validate(self, attrs):
        start, end = (attrs.get(k) or getattr(self.instance, k) for k in ("start", "end"))
        if end <= start:
            raise serializers.ValidationError({"end": "The end must be after the start."})
        return attrs


class ShiftSerializer(_PeriodSerializer):
    team_id = TeamField(source="team", queryset=OnCallTeam.objects.all())

    class Meta:
        model = OnCallShift
        fields = ["id", "team_id", "contact", "contact_id", "start", "end", "is_cover", "note",
                  "created_at", "updated_at"]
        read_only_fields = ["id", "created_at", "updated_at"]

    def validate(self, attrs):
        _same_team(self.instance, attrs)
        attrs = super().validate(attrs)
        team, contact, start, end, cover = (
            attrs[k] if k in attrs else getattr(self.instance, k, None)
            for k in ("team", "contact", "start", "end", "is_cover"))
        if cover and self._changes(attrs) and self._has_it(team, contact, start, end):
            raise serializers.ValidationError(
                {"contact_id": f"{contact.name} is on call in all of this time already."})
        return attrs

    def _changes(self, attrs) -> bool:
        """Whether it is about other people or times. A new note is always fine."""
        return self.instance is None or any(
            k in attrs and attrs[k] != getattr(self.instance, k)
            for k in ("contact", "start", "end", "is_cover"))

    def _has_it(self, team, contact, start, end) -> bool:
        """Whether ``contact`` is on call all the time without this turn."""
        rules = roster.load([team], start, end).rules[team.pk]
        if self.instance is not None:
            rules = replace(rules, shifts=tuple(
                s for s in rules.shifts if s.id != self.instance.pk))
        spans = [s for s in rules.spans(start, end) if s.state != sc.OFF_HOURS]
        return bool(spans) and all(
            s.state == sc.ON and s.contact == contact.pk for s in spans)


def _in_period(qs, request):
    """``?from=`` and ``?to=``: rows that touch the days or times given."""
    params = request.query_params
    start, end = _moment(request, "from"), _moment(request, "to", last=True)
    if params.get("from"):
        qs = qs.filter(end__gt=start)
    if params.get("to"):
        qs = qs.filter(start__lt=end)
    return qs


PERIOD = [
    OpenApiParameter("from", OpenApiTypes.STR, description="A day or a time."),
    OpenApiParameter("to", OpenApiTypes.STR, description="A day (included) or a time."),
]


class ShiftViewSet(_TeamPartViewSet):
    queryset = OnCallShift.objects.select_related(
        "team", "contact__user__profile").order_by("start", "created_at")
    serializer_class = ShiftSerializer
    log_name = "shift"

    def get_queryset(self):
        qs = super().get_queryset()
        return _in_period(qs, self.request) if self.request else qs

    @extend_schema(parameters=[OpenApiParameter("team", OpenApiTypes.UUID, many=True), *PERIOD])
    def list(self, request, *args, **kwargs):
        return super().list(request, *args, **kwargs)

    def line(self, obj) -> str:
        return shift_line(obj)


# ─── time away ───────────────────────────────────────────────────────────────

class AbsenceSerializer(_PeriodSerializer, NumIdModelSerializer):
    cover = PersonField()
    cover_id = ContactField(source="cover", write_only=True, required=False, allow_null=True)
    team = serializers.SerializerMethodField(help_text="Null: away in every team.")

    class Meta:
        model = OnCallAbsence
        fields = ["id", "numid", "contact", "contact_id", "start", "end", "cover", "cover_id",
                  "team", "skip_next", "note", "created_at", "updated_at"]
        read_only_fields = ["id", "numid", "skip_next", "created_at", "updated_at"]

    @extend_schema_field(OpenApiTypes.OBJECT)
    def get_team(self, obj):
        t = obj.team
        return {"id": str(t.pk), "name": t.name, "color": t.color} if t else None

    def validate(self, attrs):
        attrs = super().validate(attrs)
        who, cover = (attrs[k] if k in attrs else getattr(self.instance, k, None)
                      for k in ("contact", "cover"))
        if cover is not None and cover == who:
            raise serializers.ValidationError(
                {"cover_id": "Choose somebody else. This person is away."})
        return attrs


class AbsenceViewSet(SafeBulkDeleteMixin, TenantScopedViewSet):
    """Who is away. People whose name the caller may not see are left out,
    unless they are in a team the caller may view."""

    queryset = OnCallAbsence.objects.select_related(
        "contact__user__profile", "cover__user__profile", "team").order_by(
        "start", "created_at")
    serializer_class = AbsenceSerializer
    rbac_action_map = {"bulk_delete": "delete"}

    def get_queryset(self):
        qs = super().get_queryset()
        if not self.request:
            return qs
        people = for_viewer(self.request.user, _get_active_tenant(self.request))
        if not people.everyone:
            qs = qs.filter(people.contacts("contact__")
                           | in_teams(teams_of(self.request), "contact__"))
        who = _uuids(self.request.query_params, "contact")
        if who:
            qs = qs.filter(contact__in=who)
        return _in_period(qs, self.request)

    @extend_schema(parameters=[OpenApiParameter("contact", OpenApiTypes.UUID, many=True), *PERIOD])
    def list(self, request, *args, **kwargs):
        return super().list(request, *args, **kwargs)


@extend_schema(
    summary="The contact of a person", tags=["oncall"], responses=OpenApiTypes.OBJECT,
    request=inline_serializer("OnCallPerson", {"user_id": serializers.IntegerField()}))
@api_view(["POST"])
@permission_classes([permissions.IsAuthenticated])
def people(request):
    """A team holds contacts. For somebody with an account and no contact yet,
    this makes the contact, as attaching a person to an object does."""
    tenant = _get_active_tenant(request)
    if tenant is None:
        raise PermissionDenied("No active tenant selected.")
    if not any(rbac.has_action(request.user, tenant, slug, action)
               for slug in ("oncallteam", "oncallabsence") for action in ("add", "change")):
        raise PermissionDenied("You may not change on-call teams.")
    uid = serializers.IntegerField(min_value=1, max_value=2**31 - 1)
    try:
        uid = uid.run_validation(request.data.get("user_id"))
    except serializers.ValidationError as err:
        raise ValidationError({"user_id": err.detail}) from None
    with transaction.atomic():
        contact = picked_contact(request.user, tenant, uid)
    # Not the phone number: that takes the right on contacts, or being in a team.
    return Response({"id": str(contact.pk), "name": contact.name})


# ─── who is on call ──────────────────────────────────────────────────────────

def _uuids(params, name: str) -> list:
    try:
        return [uuid.UUID(v) for v in params.getlist(name) if v]
    except ValueError:
        raise ValidationError({name: "Not a valid id."}) from None


def _moment(request, name: str, *, last: bool = False) -> dt.datetime | None:
    """A query parameter as a moment. A day is a day in the caller's time zone;
    as the ``last`` one it is included."""
    raw = request.query_params.get(name)
    if not raw:
        return None
    try:
        day = parse_date(raw)
        when = None if day else parse_datetime(raw)
    except ValueError:
        day = when = None
    if day is None and when is None:
        raise ValidationError({name: "Give a day as YYYY-MM-DD."})
    if not 2000 <= (day or when).year <= 2200:
        raise ValidationError({name: "Choose a year between 2000 and 2200."})
    zone = reader_zone(request.user, _get_active_tenant(request))
    if day is not None:
        return sc.instant(day, 1440 if last else 0, zone)
    return when if when.tzinfo else when.replace(tzinfo=zone)


def _teams(request) -> list:
    """The teams the list shows this caller, or the 403 it gives."""
    tenant = _get_active_tenant(request)
    if tenant is None:
        raise PermissionDenied("No active tenant selected.")
    if not rbac.has_action(request.user, tenant, "oncallteam", "view"):
        raise PermissionDenied("You may not see on-call teams.")
    return list(working_site.narrow(teams_of(request), request, "oncallteam")
                .select_related("tenant", "fallback__user__profile", "holiday_calendar").order_by(NATURAL_NAME))


def _alerts_to(found, team, span, now) -> list[dict]:
    """Who gets the alerts of a gap, as *On call now* says it (#659)."""
    rules = found.rules[team.pk]
    return [{
        **row, "contact": found.person(row["contact"]),
        "problem": rules.unreachable.get(row["contact"]) or "",
    } for row in steps.who_gets(team, rules, span, now)]


@extend_schema(
    summary="Who is on call, day by day", tags=["oncall"], responses=OpenApiTypes.OBJECT,
    parameters=[
        OpenApiParameter("from", OpenApiTypes.DATE, required=True),
        OpenApiParameter("to", OpenApiTypes.DATE, required=True,
                         description=f"Included. At most {MAX_DAYS} days."),
        OpenApiParameter("team", OpenApiTypes.UUID, many=True)])
@api_view(["GET"])
@permission_classes([permissions.IsAuthenticated])
def schedule(request):
    """What happened until now, and what the rules say from now on. The spans of
    a team follow each other without holes. ``alerts_to`` of a gap that isn't over
    is who gets the alerts: the standby, or else the fallback."""
    teams = _teams(request)
    start, end = _moment(request, "from"), _moment(request, "to", last=True)
    missing = {n: "Give a day as YYYY-MM-DD." for n, v in (("from", start), ("to", end)) if not v}
    if missing:
        raise ValidationError(missing)
    if end <= start:
        raise ValidationError({"to": "The last day must not be before the first."})
    # An hour more: the clocks may change in between.
    if end - start > dt.timedelta(days=MAX_DAYS, hours=1):
        raise ValidationError({"to": f"At most {MAX_DAYS} days at a time."})
    wanted = set(_uuids(request.query_params, "team"))
    if wanted:
        teams = [t for t in teams if t.pk in wanted]
    now = timezone.now()
    found, spans = roster.spans(teams, start, end, now)
    return Response({
        "teams": [{"id": str(t.pk), "name": t.name, "color": t.color,
                   "timezone": found.zones[t.pk], "self_away": t.self_away,
                   "fallback": roster.named(found, t.fallback_id)} for t in teams],
        "spans": [{
            "team_id": str(t.pk), "state": s.state, "contact": roster.named(found, s.contact),
            "start": s.start, "end": s.end, "source": s.source, "reason": s.reason,
            "shift_id": s.shift and str(s.shift),
            "instead_of": roster.named(found, s.instead_of), "rotation": s.rotation,
            "alerts_to": _alerts_to(found, t, s, now),
        } for t in teams for s in spans[t.pk]],
        "holidays": workday.holidays_of(teams, start, end, found.zones),
    })


@extend_schema(
    summary="When nobody can be reached", tags=["oncall"], responses=OpenApiTypes.OBJECT,
    parameters=[OpenApiParameter("days", OpenApiTypes.INT,
                                 description=f"How far to look, 1 to {MAX_DAYS}. Default 30.")])
@api_view(["GET"])
@permission_classes([permissions.IsAuthenticated])
def gaps(request):
    raw = request.query_params.get("days") or "30"
    if not raw.isascii() or not raw.isdecimal() or not 1 <= int(raw[:6]) <= MAX_DAYS:
        raise ValidationError({"days": f"A number from 1 to {MAX_DAYS}."})
    teams = _teams(request)
    now = timezone.now().replace(second=0, microsecond=0)
    end = now + dt.timedelta(days=int(raw))
    found = roster.load(teams, now, end)
    rows = [(t, s) for t in teams for s in found.rules[t.pk].spans(now, end) if s.state == sc.GAP]
    rows.sort(key=lambda r: r[1].start)

    def last(team, span):
        return found.contacts[found.rules[team.pk].last_resort(team.fallback_id, span.start)]

    return Response([{
        "team": {"id": str(t.pk), "name": t.name, "color": t.color},
        "start": s.start, "end": s.end, "reason": s.reason,
        "contact": found.person(s.contact), "fallback": roster.person(last(t, s)),
        "fallback_reason": roster.unreachable(last(t, s)),
        "alerts_to": _alerts_to(found, t, s, now),
    } for t, s in rows])


_ORDER = {sc.GAP: 0, sc.ON: 1, sc.OFF_HOURS: 2}


@extend_schema(summary="Who is on call now", tags=["oncall"], responses=OpenApiTypes.OBJECT)
@api_view(["GET"])
@permission_classes([permissions.IsAuthenticated])
def current(request):
    """Asked by every open page once a minute: the same few queries for any
    number of teams."""
    from core.effective_settings import oncall_badge

    from . import open_work
    from .alerts_api import mail_problems

    teams, moment = _teams(request), timezone.now()
    problems = mail_problems(teams, moment)
    tenant = _get_active_tenant(request)
    show, hide_empty = oncall_badge(tenant)
    now = roster.now_of(teams, moment, takeover.viewer(request, teams))
    teams.sort(key=lambda t: _ORDER[now[t.pk]["state"]])  # by name within a state
    return Response({
        "enabled": show and bool(teams),
        "hide_when_empty": hide_empty,
        "mail_ready": bool(teams) and not problems,
        "mail_problem": problems[0]["code"] if problems else "",
        "mail_problems": problems,
        "active": any(n["state"] == sc.ON for n in now.values()),
        "open_work": open_work.mine(request, tenant),
        "teams": [{
            "id": str(t.pk), "name": t.name, "color": t.color, **now[t.pk],
            "uses_fallback": roster.uses_fallback(t, now[t.pk]["state"]),
        } for t in teams],
    })
