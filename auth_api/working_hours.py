"""The working hours a person states, and whether they are available now.

One source: with a contact linked to the account in the tenant, that contact's
hours are the ones shown, and what the person states is written to it. Without
one, they are on the profile. Never measured, only stated.
"""
from __future__ import annotations

from django.db import transaction
from django.utils import timezone
from drf_spectacular.types import OpenApiTypes
from drf_spectacular.utils import extend_schema
from rest_framework import serializers
from rest_framework.decorators import api_view, permission_classes
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response

from api.business_hours import ScheduleError, availability, describe, validate_schedule


def linked(tenant, user):
    from api.models import Contact

    return Contact.objects.filter(tenant=tenant, user=user).first() if tenant else None


def stated(user, contact=None) -> tuple[dict, str]:
    """``(schedule, zone)``: ``contact``'s when there is one, else the
    profile's."""
    if contact is not None:
        return contact.business_hours or {}, contact.business_hours_tz
    profile = getattr(user, "profile", None)
    return (profile.working_hours or {}, profile.working_hours_tz) if profile else ({}, "")


def shown(user, contact=None) -> dict | None:
    """``{"display", "tz", "open", "changes_at"}``, or None without hours."""
    schedule, zone = stated(user, contact)
    try:
        text = describe(schedule, zone)
    except ScheduleError:
        return None
    if not text:
        return None
    now = availability(schedule, zone, timezone.now())
    return {"display": text, "tz": zone, **(now or {"open": None, "changes_at": None})}


class WorkingHoursSerializer(serializers.Serializer):
    hours = serializers.JSONField()
    tz = serializers.CharField(allow_blank=True, max_length=63)

    def validate_hours(self, value):
        try:
            return validate_schedule(value)
        except ScheduleError as exc:
            raise serializers.ValidationError(str(exc)) from exc

    def validate_tz(self, value):
        from core.timezones import resolve_timezone

        if not value:
            return ""
        zone = resolve_timezone(value)
        if not zone:
            raise serializers.ValidationError(f"'{value}' is not a valid IANA timezone.")
        return zone

    def validate(self, attrs):
        if attrs["hours"] and not attrs["tz"]:
            raise serializers.ValidationError({"tz": "Set the time zone these hours are in."})
        return attrs


@extend_schema(methods=["GET"], summary="Your working hours", request=None,
               responses=OpenApiTypes.OBJECT, tags=["people"])
@extend_schema(methods=["PUT"], summary="State your working hours",
               request=WorkingHoursSerializer, responses=OpenApiTypes.OBJECT, tags=["people"])
@api_view(["GET", "PUT"])
@permission_classes([IsAuthenticated])
def my_working_hours(request):
    """``{hours, tz}``, in the shape a contact's ``business_hours`` has. A PUT
    also goes to the contacts linked to your account, as your name does."""
    from api.models import Contact
    from api.views import _get_active_tenant

    from .models import UserProfile

    user = request.user
    if request.method == "PUT":
        ser = WorkingHoursSerializer(data=request.data)
        ser.is_valid(raise_exception=True)
        hours, zone = ser.validated_data["hours"], ser.validated_data["tz"]
        with transaction.atomic():
            profile, _ = UserProfile.objects.get_or_create(user=user)
            profile.working_hours, profile.working_hours_tz = hours, zone
            profile.save(update_fields=["working_hours", "working_hours_tz", "updated_at"])
            user.profile = profile
            for contact in Contact.objects.filter(user=user):
                if (contact.business_hours, contact.business_hours_tz) != (hours, zone):
                    contact.business_hours, contact.business_hours_tz = hours, zone
                    contact.save(update_fields=[
                        "business_hours", "business_hours_tz", "updated_at"])
    hours, zone = stated(user, linked(_get_active_tenant(request), user))
    return Response({"hours": hours, "tz": zone})
