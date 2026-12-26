"""Local copies of global device and module types: the API (api.type_copies).

On ``/api/device-types/<id>/`` and ``/api/module-types/<id>/``:

* ``GET copy-sites/`` - the sites the caller may copy this type into.
* ``POST copy/ {site_id, name?}`` - a local copy at that site. Reading the
  type is enough; the caller needs add on the type at that site.
* ``GET copies/`` - this type's local copies the caller can see.
* ``GET copy-diff/`` - a copy against its origin (api.type_copies.diff).
* ``POST merge/ {choices, dry_run, move, delete_copy}`` - head office applies
  a copy's changes to its origin; optionally moves the copy's devices (or
  modules) there and deletes the copy.
* ``POST move-devices/`` (device types), ``POST move-modules/`` (module
  types) ``{to, ids}`` - between a type and its copy, keeping components.

Every path scopes to the active tenant and the caller's grants on the
server; the type queryset already narrows what the caller may read.
"""
from __future__ import annotations

from django.core.exceptions import ValidationError as DjangoValidationError
from django.db import transaction
from rest_framework import status as drf_status
from rest_framework.decorators import action
from rest_framework.exceptions import NotFound, PermissionDenied, ValidationError
from rest_framework.response import Response

from . import type_copies as tc
from .models import Device, Module, Site

#: The most devices or modules one move takes.
MAX_MOVE = 5000


def copy_sites(user, tenant, slug: str):
    """The sites ``user`` may add ``slug`` rows at: None = every site of the
    tenant, else a set of ids. A site limit counts here whether or not site
    separation is on: a copy always belongs to one site."""
    from auth_api import rbac

    if user.is_superuser:
        return None
    if not rbac.has_action(user, tenant, slug, "add"):
        return set()
    ids: set = set()
    for perm in rbac._granting_perms(user, tenant, slug, "add"):
        sids = {s.pk for s in perm.sites.all()}
        if not sids:
            return None
        ids |= sids
    return ids


class TypeCopyMixin:
    """For DeviceTypeViewSet and ModuleTypeViewSet."""

    #: "device" for device types, "module" for module types.
    copy_member_slug = "device"

    def get_queryset(self):
        from django.db.models import F

        # The origin's name for ``copied_from``, without loading the origin.
        return super().get_queryset().annotate(copied_from_name=F("copied_from__name"))

    def _slug(self) -> str:
        return self.queryset.model._meta.model_name

    def _user_tenant(self):
        tenant = self._tenant_or_403()
        return self.request.user, tenant

    # ── copy ────────────────────────────────────────────────────────────

    def _allowed_sites(self, tenant):
        allowed = copy_sites(self.request.user, tenant, self._slug())
        qs = Site.objects.filter(tenant=tenant).order_by("name")
        if allowed is None:
            return qs
        return qs.filter(pk__in=allowed)

    @action(detail=True, methods=["get"], url_path="copy-sites")
    def copy_sites(self, request, pk=None):
        obj = self.get_object()
        _user, tenant = self._user_tenant()
        if obj.owning_site_id is not None or obj.copied_from_id is not None:
            return Response({"results": []})
        sites = self._allowed_sites(tenant)
        return Response({"results": [{"id": str(s.pk), "name": s.name,
                                      "name_suggestion": tc.default_name(obj, s)}
                                     for s in sites[:500]]})

    @action(detail=True, methods=["post"], url_path="copy")
    def copy(self, request, pk=None):
        from auth_api import rbac

        origin = self.get_object()
        user, tenant = self._user_tenant()
        if origin.tenant_id != tenant.pk:
            raise NotFound("Not found.")
        if origin.copied_from_id is not None:
            raise ValidationError({"detail": "This type is a copy itself. Copy its origin."})
        if origin.owning_site_id is not None:
            raise ValidationError({"detail": "Only a global type can be copied to a site."})
        site_id = (request.data or {}).get("site_id")
        try:
            site = self._allowed_sites(tenant).filter(pk=site_id).first() if site_id else None
        except (ValueError, DjangoValidationError):
            site = None
        if site is None:
            if site_id and Site.objects.filter(tenant=tenant, pk=site_id).exists():
                raise PermissionDenied("You may not add types at that site.")
            raise ValidationError({"site_id": "Choose a site."})
        name = str((request.data or {}).get("name") or "").strip()
        if name:
            problem = tc.name_problem(type(origin), tenant, name)
            if problem:
                raise ValidationError({"name": problem})
        with transaction.atomic():
            copy = tc.make_copy(origin, site, name=name or None)
            # The grant's own conditions, as every create meets them.
            fresh = type(copy).objects.filter(pk=copy.pk)
            if not user.is_superuser and not rbac.restrict_queryset(
                    fresh, user, tenant, self._slug(), "add").exists():
                raise PermissionDenied("You may not add this type at that site.")
        out = self.get_serializer(self.get_queryset().get(pk=copy.pk)).data
        return Response(out, status=drf_status.HTTP_201_CREATED)

    @action(detail=True, methods=["get"], url_path="copies")
    def copies(self, request, pk=None):
        obj = self.get_object()
        rows = (self.get_queryset().filter(copied_from=obj)
                .select_related("owning_site").order_by("name"))
        return Response({"results": [
            {"id": str(c.pk), "name": c.name,
             "owning_site": ({"id": str(c.owning_site.pk), "name": c.owning_site.name}
                             if c.owning_site else None)}
            for c in rows[:500]]})

    # ── diff and merge ──────────────────────────────────────────────────

    def _copy_or_400(self):
        obj = self.get_object()
        if obj.copied_from_id is None:
            raise ValidationError({"detail": "This type is not a local copy."})
        return obj

    @action(detail=True, methods=["get"], url_path="copy-diff")
    def copy_diff(self, request, pk=None):
        copy = self._copy_or_400()
        return Response(tc.diff(copy))

    def _require_head_office(self, request):
        """Merging changes a global type: a change grant without a site
        limit, as promote asks."""
        self._require_unscoped_change(request)

    @action(detail=True, methods=["post"], url_path="merge")
    def merge(self, request, pk=None):
        from auth_api import rbac

        self._require_head_office(request)
        copy = self._copy_or_400()
        self._guard_locality_change(copy)
        user, tenant = self._user_tenant()
        data = request.data or {}
        choices = data.get("choices") or {}
        if not isinstance(choices, dict):
            raise ValidationError({"choices": "A mapping of key to local or origin."})
        dry_run = bool(data.get("dry_run"))
        move = bool(data.get("move"))
        delete_copy = bool(data.get("delete_copy"))
        plan = tc.merge_plan(copy, choices)
        if dry_run:
            return Response({"apply": plan["apply"], "missing": plan["missing"],
                             "conflicts": plan["diff"]["conflicts"]})
        if plan["missing"]:
            raise ValidationError({"choices": "Choose a side for every conflict.",
                                   "missing": plan["missing"]})
        members = self._members(copy)
        if delete_copy and not move and members.exists():
            raise ValidationError({"delete_copy": "Move its "
                                   f"{self.copy_member_slug}s first."})
        if delete_copy and not user.is_superuser and not rbac.can_act_on(
                user, tenant, self._slug(), "delete", copy):
            raise PermissionDenied("You may not delete this copy.")
        with transaction.atomic():
            result = tc.merge(copy, choices)
            origin = result["origin"]
            moved = 0
            if move:
                moved = self._move(members, copy, origin, user, tenant)
            if delete_copy:
                from audit.context import cause

                with cause(f"Merged into {origin.name}"[:255]):
                    copy.delete()
        return Response({"applied": result["applied"], "moved": moved,
                         "deleted": delete_copy, "origin": str(origin.pk)})

    # ── moving devices or modules ───────────────────────────────────────

    def _members(self, obj):
        if self.copy_member_slug == "module":
            return Module.objects.filter(module_type=obj)
        return Device.objects.filter(device_type=obj)

    def _move(self, rows, source, target, user, tenant) -> int:
        """Move ``rows`` (of ``source``) to ``target`` after every check."""
        from auth_api import rbac

        rows = list(rows.select_related(*(("device",) if self.copy_member_slug == "module"
                                          else ())))
        if len(rows) > MAX_MOVE:
            raise ValidationError({"ids": f"At most {MAX_MOVE} at a time."})
        problems = tc.shape_problems(source, target)
        if problems:
            raise ValidationError({"detail": f"{target.name} is no longer the same "
                                   "shape as " + source.name + ".", "problems": problems})
        slug = self.copy_member_slug
        for r in rows:
            device = r.device if slug == "module" else r
            if not rbac.can_act_on(user, tenant, slug, "change", r):
                raise PermissionDenied(f"You may not change {device.name or 'this device'}.")
            if target.owning_site_id is not None and device.site_id != target.owning_site_id:
                raise ValidationError({"detail": f"{device.name or 'A device'} is not at "
                                       f"{target.owning_site.name}, where {target.name} "
                                       "is used."})
        reason = f"Moved from {source.name} to {target.name}"
        if slug == "module":
            return tc.move_modules(rows, target, reason=reason)
        return tc.move_devices(rows, target, reason=reason)

    @action(detail=True, methods=["get"], url_path="members")
    def members(self, request, pk=None):
        """The devices (or modules) of this type the caller can see, for the
        move dialog: ``{id, name, site}``, the ones they may change marked."""
        from auth_api import rbac

        obj = self.get_object()
        user, tenant = self._user_tenant()
        slug = self.copy_member_slug
        module = slug == "module"
        rows = self._members(obj).filter(
            **({"device__tenant": tenant} if module else {"tenant": tenant}))
        rows = rbac.restrict_queryset(rows, user, tenant, slug, "view")
        changeable = set(rbac.restrict_queryset(rows, user, tenant, slug, "change")
                         .values_list("pk", flat=True)[:MAX_MOVE])
        if module:
            rows = rows.select_related("device", "device__site", "module_bay").order_by(
                "device__name", "module_bay__name")
        else:
            rows = rows.select_related("site").order_by("name")
        out = []
        for r in rows[:MAX_MOVE]:
            device = r.device if module else r
            name = f"{device.name} · {r.module_bay.name}" if module else (r.name or "")
            out.append({"id": str(r.pk), "name": name,
                        "site": ({"id": str(device.site_id), "name": device.site.name}
                                 if device.site_id else None),
                        "can_change": r.pk in changeable})
        return Response({"results": out})

    def _move_action(self, request):
        source = self.get_object()
        user, tenant = self._user_tenant()
        data = request.data or {}
        to = data.get("to")
        try:
            target = self.get_queryset().filter(pk=to).first() if to else None
        except (ValueError, DjangoValidationError):
            target = None
        if target is None:
            raise ValidationError({"to": "Choose a type you can see."})
        if not tc.related(source, target):
            raise ValidationError({"to": "Only between a type and its local copy."})
        ids = data.get("ids")
        rows = self._members(source)
        if ids != "all":
            if not isinstance(ids, list) or not ids:
                raise ValidationError({"ids": "Choose what to move."})
            if len(ids) > MAX_MOVE:
                raise ValidationError({"ids": f"At most {MAX_MOVE} at a time."})
            try:
                rows = rows.filter(pk__in=[str(i) for i in ids])
                found = rows.count()
            except (ValueError, DjangoValidationError) as exc:
                raise ValidationError({"ids": "Not valid ids."}) from exc
            if found != len(set(map(str, ids))):
                raise ValidationError({"ids": f"Not all are of {source.name}."})
        rows = rows.filter(**({"device__tenant": tenant} if self.copy_member_slug == "module"
                              else {"tenant": tenant}))
        with transaction.atomic():
            moved = self._move(rows, source, target, user, tenant)
        return Response({"moved": moved, "to": str(target.pk)})


#: The type viewsets' rbac_action_map entries for these actions: reading the
#: type is enough to reach them, each checks what it does itself.
COPY_RBAC_ACTIONS = {
    "copy_sites": "view", "copy": "view", "copies": "view", "copy_diff": "view",
    "members": "view",
    "merge": "change", "move_devices": "view", "move_modules": "view",
}


class DeviceTypeCopyMixin(TypeCopyMixin):
    copy_member_slug = "device"

    @action(detail=True, methods=["post"], url_path="move-devices")
    def move_devices(self, request, pk=None):
        return self._move_action(request)


class ModuleTypeCopyMixin(TypeCopyMixin):
    copy_member_slug = "module"

    @action(detail=True, methods=["post"], url_path="move-modules")
    def move_modules(self, request, pk=None):
        return self._move_action(request)
