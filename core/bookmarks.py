"""Per-user page bookmarks API: those of the requesting user, for the tenant
they work in. A page every tenant has is shown in all of them. One device or a
filtered list opens only in the tenant it was saved in, and its name is nobody's
business in another one."""
from __future__ import annotations

import re

from django.db import transaction
from django.db.models import Q
from rest_framework import serializers, viewsets
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response

from .models import Bookmark, BookmarkFolder

#: A page of the menu, or a tab or card of it.
_PAGE = re.compile(r"(/[a-z][a-z-]*)*/?(\?tab=[a-z-]+)?(#[\w.-]*)?")
#: Below these the address ends in the name of a thing, not of a page.
_NAMED = ("/programs/", "/dns-names/", "/macs/", "/windows-updates/")


def for_every_tenant(url: str) -> bool:
    if re.match(r"https?://", url):
        return True
    return bool(_PAGE.fullmatch(url)) and not url.startswith(_NAMED)


def _here(request):
    from api.views import _get_active_tenant

    return _get_active_tenant(request)


def _tenant_for(request, url: str):
    return None if for_every_tenant(url) else _here(request)


def _shown(request) -> Q:
    here = _here(request)
    return Q(tenant=None) | Q(tenant=here) if here is not None else Q(tenant=None)


def _folders_with(user, bookmarks) -> set:
    """The ids of the folders that hold one of ``bookmarks``, at any depth."""
    parents = dict(BookmarkFolder.objects.filter(user=user).values_list("pk", "parent_id"))
    out = set()
    for pk in bookmarks.exclude(folder=None).order_by().values_list("folder_id", flat=True):
        while pk is not None and pk not in out:
            out.add(pk)
            pk = parents.get(pk)
    return out


class BookmarkSerializer(serializers.ModelSerializer):
    folder_name = serializers.CharField(source="folder.name", read_only=True, default=None)

    class Meta:
        model = Bookmark
        fields = ["id", "label", "url", "folder", "folder_name", "weight", "created_at"]
        read_only_fields = ["id", "created_at"]

    def validate_folder(self, folder):
        if folder is not None and folder.user_id != self.context["request"].user.id:
            raise serializers.ValidationError("Folder is not yours.")
        return folder


class BookmarkFolderSerializer(serializers.ModelSerializer):
    class Meta:
        model = BookmarkFolder
        fields = ["id", "name", "parent", "weight", "created_at", "updated_at"]
        read_only_fields = ["id", "created_at", "updated_at"]

    def validate_parent(self, parent):
        if parent is not None and parent.user_id != self.context["request"].user.id:
            raise serializers.ValidationError("Parent folder is not yours.")
        if self.instance is not None and parent is not None and parent.id == self.instance.id:
            raise serializers.ValidationError("A folder cannot contain itself.")
        return parent


class BookmarkFolderViewSet(viewsets.ModelViewSet):
    serializer_class = BookmarkFolderSerializer
    permission_classes = [IsAuthenticated]

    def get_queryset(self):
        user, shown = self.request.user, _shown(self.request)
        mine = Bookmark.objects.filter(user=user)
        # One with only another tenant's pages is not shown here. An empty one is.
        elsewhere = _folders_with(user, mine.exclude(shown))
        if elsewhere:
            elsewhere -= _folders_with(user, mine.filter(shown))
        return BookmarkFolder.objects.filter(user=user).exclude(pk__in=elsewhere)

    def perform_create(self, serializer):
        serializer.save(user=self.request.user)

    @transaction.atomic
    def perform_destroy(self, folder):
        """What is in it goes too, except the pages of other tenants: nobody was
        told of those. Their folders stay, unseen here."""
        user, shown = self.request.user, _shown(self.request)
        mine = Bookmark.objects.filter(user=user)
        keep = _folders_with(user, mine.exclude(shown))
        if folder.pk not in keep:
            folder.delete()
            return
        inside, level = {folder.pk}, {folder.pk}
        while level:
            level = set(BookmarkFolder.objects.filter(
                user=user, parent__in=level).values_list("pk", flat=True)) - inside
            inside |= level
        mine.filter(shown, folder__in=inside).delete()
        BookmarkFolder.objects.filter(pk__in=inside - keep).delete()


class BookmarkViewSet(viewsets.ModelViewSet):
    serializer_class = BookmarkSerializer
    permission_classes = [IsAuthenticated]

    def get_queryset(self):
        return Bookmark.objects.filter(
            _shown(self.request), user=self.request.user).select_related("folder")

    def perform_update(self, serializer):
        url = serializer.validated_data.get("url")
        if url is None or url == serializer.instance.url:
            serializer.save()
            return
        tenant = _tenant_for(self.request, url)
        if Bookmark.objects.filter(user=self.request.user, tenant=tenant, url=url).exclude(
                pk=serializer.instance.pk).exists():
            raise serializers.ValidationError({"url": ["This page is already a favorite."]})
        serializer.save(tenant=tenant)

    def create(self, request, *args, **kwargs):
        # Idempotent on (user, tenant, url): re-bookmarking a page updates its label
        # rather than 500-ing on the unique constraint.
        ser = self.get_serializer(data=request.data)
        ser.is_valid(raise_exception=True)
        obj, created = Bookmark.objects.update_or_create(
            user=request.user,
            tenant=_tenant_for(request, ser.validated_data["url"]),
            url=ser.validated_data["url"],
            defaults={
                "label": ser.validated_data["label"],
                "folder": ser.validated_data.get("folder"),
                "weight": ser.validated_data.get("weight", 0),
            },
        )
        return Response(
            self.get_serializer(obj).data, status=201 if created else 200
        )
