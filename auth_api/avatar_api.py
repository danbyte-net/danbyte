"""``/api/me/avatar/``: the signed-in person's own picture and colour.

POST a multipart ``file`` to set the picture, DELETE to remove it, PATCH
``{"color": key}`` (blank = the derived default) to pick a colour. Only ever
the caller's own profile; a user administrator removes someone else's
picture through ``DELETE /api/users/<id>/avatar/``.
"""
from __future__ import annotations

from django.core.exceptions import ValidationError as DjangoValidationError
from drf_spectacular.types import OpenApiTypes
from drf_spectacular.utils import extend_schema
from rest_framework.exceptions import ValidationError
from rest_framework.parsers import FormParser, MultiPartParser
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from api.parsers import ObjectJSONParser

from . import avatars


def _own_profile(user):
    from .models import UserProfile

    profile, _ = UserProfile.objects.get_or_create(user=user)
    return profile


class MyAvatar(APIView):
    permission_classes = [IsAuthenticated]
    parser_classes = [MultiPartParser, FormParser, ObjectJSONParser]

    @extend_schema(summary="Your avatar", tags=["auth"],
                   responses={200: OpenApiTypes.OBJECT})
    def get(self, request):
        return Response(avatars.avatar_for(request.user))

    @extend_schema(summary="Upload your picture", tags=["auth"],
                   request={"multipart/form-data": OpenApiTypes.OBJECT},
                   responses={200: OpenApiTypes.OBJECT})
    def post(self, request):
        upload = request.FILES.get("file")
        if upload is None:
            raise ValidationError({"file": "Choose a picture."})
        profile = _own_profile(request.user)
        try:
            avatars.set_picture(profile, upload)
        except DjangoValidationError as exc:
            raise ValidationError({"file": exc.messages}) from exc
        request.user.profile = profile
        return Response(avatars.avatar_for(request.user))

    @extend_schema(summary="Pick your color", tags=["auth"],
                   request=OpenApiTypes.OBJECT, responses={200: OpenApiTypes.OBJECT})
    def patch(self, request):
        color = request.data.get("color", "") if isinstance(request.data, dict) else None
        if color is None:
            color = ""
        if not isinstance(color, str) or (color and color not in avatars.PALETTE):
            raise ValidationError({"color": "Not a color of the palette."})
        profile = _own_profile(request.user)
        profile.avatar_color = color
        profile.save(update_fields=["avatar_color", "updated_at"])
        request.user.profile = profile
        return Response(avatars.avatar_for(request.user))

    @extend_schema(summary="Remove your picture", tags=["auth"],
                   responses={200: OpenApiTypes.OBJECT})
    def delete(self, request):
        profile = _own_profile(request.user)
        avatars.clear_picture(profile)
        request.user.profile = profile
        return Response(avatars.avatar_for(request.user))
