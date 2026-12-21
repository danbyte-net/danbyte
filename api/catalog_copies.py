"""Local copies of global catalog entries: device roles, platforms, device
profiles and label templates (docs/access/site-separation.md#local-copies-of-catalog-entries).

A site editor can't change a global entry. "Make a local copy" gives their
site its own entry to change instead:

* ``GET <id>/copy-sites/`` - the sites the caller may copy this entry into,
  each with the suggested name. Empty for an entry that is already local.
* ``POST <id>/copy/ {site_id, name?}`` - a copy local to that site: its
  fields, tags and custom fields. A reference the site can't use (another
  site's local manufacturer, tag, …) is left empty on the copy.

Reading the entry is enough to copy it; the caller needs ``add`` on the type
at that site, and the copy must pass the same row check every create does.
Device and module types have their own, richer copies (``api.type_copies``).
"""
from __future__ import annotations

import uuid

from django.core.exceptions import ValidationError as DjangoValidationError
from django.db import transaction
from django.utils.text import slugify
from rest_framework import status as drf_status
from rest_framework.decorators import action
from rest_framework.exceptions import NotFound, PermissionDenied, ValidationError
from rest_framework.response import Response

from .models import Site


def usable_at(obj, site_pk) -> bool:
    """Whether ``obj`` may be referenced from ``site_pk``: it has no
    locality, is global, or is that site's own."""
    owner = getattr(obj, "owning_site_id", None)
    return owner is None or owner == site_pk


def default_name(origin, site, max_length: int) -> str:
    """``<origin> (<site>)``, numbered while the tenant already has the name."""
    model = type(origin)
    base = f"{origin.name} ({site.name})"[:max_length]
    name, n = base, 2
    while model.objects.filter(tenant_id=origin.tenant_id, name__iexact=name).exists():
        suffix = f" {n}"
        name = base[: max_length - len(suffix)] + suffix
        n += 1
    return name


def _free_slug(model, tenant_id, name: str, max_length: int) -> str:
    base = (slugify(name) or "copy")[:max_length]
    slug, n = base, 2
    while model.objects.filter(tenant_id=tenant_id, slug=slug).exists():
        suffix = f"-{n}"
        slug = base[: max_length - len(suffix)] + suffix
        n += 1
    return slug


#: Merge into the viewset's ``rbac_action_map``: copying reads the origin.
COPY_ACTIONS = {"copy_sites": "view", "copy": "view"}


class LocalCopyMixin:
    """``copy-sites`` and ``copy`` for a catalog viewset with
    :class:`~api.viewsets.CatalogLocalityMixin`.

    ``copy_fields`` names the concrete fields a copy takes; a foreign key
    among them is kept only when its row is usable at the copy's site.
    :meth:`copy_related` copies what is not a column (sections, targets)."""

    copy_fields: tuple[str, ...] = ()

    def _copy_slug(self) -> str:
        return self.queryset.model._meta.model_name

    def _copy_allowed_sites(self, tenant):
        from .type_copy_views import copy_sites

        allowed = copy_sites(self.request.user, tenant, self._copy_slug())
        qs = Site.objects.filter(tenant=tenant).order_by("name")
        return qs if allowed is None else qs.filter(pk__in=allowed)

    def _name_max(self) -> int:
        return self.queryset.model._meta.get_field("name").max_length

    @action(detail=True, methods=["get"], url_path="copy-sites")
    def copy_sites(self, request, pk=None):
        obj = self.get_object()
        tenant = self._tenant_or_403()
        if obj.owning_site_id is not None or obj.tenant_id != tenant.pk:
            return Response({"results": []})
        sites = self._copy_allowed_sites(tenant)[:500]
        return Response({"results": [
            {"id": str(s.pk), "name": s.name,
             "name_suggestion": default_name(obj, s, self._name_max())}
            for s in sites
        ]})

    @action(detail=True, methods=["post"], url_path="copy")
    def copy(self, request, pk=None):
        from auth_api import rbac

        origin = self.get_object()
        tenant = self._tenant_or_403()
        user = request.user
        if origin.tenant_id != tenant.pk:
            raise NotFound("Not found.")
        if origin.owning_site_id is not None:
            raise ValidationError({"detail": "Only a global entry can be copied to a site."})
        site_id = (request.data or {}).get("site_id")
        try:
            site = (self._copy_allowed_sites(tenant).filter(pk=site_id).first()
                    if site_id else None)
        except (ValueError, DjangoValidationError):
            site = None
        if site is None:
            if site_id and Site.objects.filter(tenant=tenant, pk=site_id).exists():
                raise PermissionDenied("You may not add entries at that site.")
            raise ValidationError({"site_id": "Choose a site."})
        model = type(origin)
        max_len = self._name_max()
        name = str((request.data or {}).get("name") or "").strip()
        if name:
            if len(name) > max_len:
                raise ValidationError({"name": f"At most {max_len} characters."})
            if model.objects.filter(tenant=tenant, name__iexact=name).exists():
                raise ValidationError({"name": "Name already in use."})
        else:
            name = default_name(origin, site, max_len)
        from audit.context import cause

        with transaction.atomic(), cause(f"Copy of {origin.name}"[:255]):
            copy = self.make_local_copy(origin, site, name)
            fresh = model.objects.filter(pk=copy.pk)
            if not user.is_superuser and not rbac.restrict_queryset(
                    fresh, user, tenant, self._copy_slug(), "add").exists():
                raise PermissionDenied("You may not add this entry at that site.")
        out = self.get_serializer(self.get_queryset().get(pk=copy.pk)).data
        return Response(out, status=drf_status.HTTP_201_CREATED)

    def make_local_copy(self, origin, site, name: str):
        model = type(origin)
        copy = model(id=uuid.uuid4(), tenant_id=origin.tenant_id, name=name,
                     owning_site=site)
        if any(f.name == "slug" for f in model._meta.concrete_fields):
            copy.slug = _free_slug(model, origin.tenant_id, name,
                                   model._meta.get_field("slug").max_length)
        for fname in self.copy_fields:
            field = model._meta.get_field(fname)
            if field.is_relation:
                target = getattr(origin, fname)
                setattr(copy, field.attname,
                        target.pk if target is not None and usable_at(target, site.pk)
                        else None)
            else:
                setattr(copy, field.attname, getattr(origin, field.attname))
        if any(f.name == "custom_fields" for f in model._meta.concrete_fields):
            copy.custom_fields = dict(origin.custom_fields or {})
        copy.save()
        if hasattr(copy, "tags"):
            copy.tags.set([t for t in origin.tags.all() if usable_at(t, site.pk)])
        self.copy_related(origin, copy, site)
        return copy

    def copy_related(self, origin, copy, site) -> None:
        """Hook: copy what is not a column. Default: nothing."""
