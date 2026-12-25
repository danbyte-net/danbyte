"""Uploaded files, served only to someone who may see the object they hang on.

Everything under ``/media/`` used to go straight from disk: the production
nginx template aliased the folder, so a document's original filename was
enough to download it without a session, from any tenant (#227). nginx now
hands ``/media/`` to this view, which serves:

* ``branding/`` and ``device-type-images/`` to anyone - the login page needs
  the logo, and a device type's front panel is catalog art;
* ``documents/``, ``image-attachments/`` and ``floor-plans/`` only when the
  signed-in user can view the object the file belongs to, in the active
  tenant (a plan's CAD drawing files sit in ``floor-plans/cad/<plan id>/``
  and follow the plan's view permission);
* ``avatars/`` to a signed-in user who may see that person's name: people's
  pictures, under random names, shown wherever a person is named;
* ``tenant-pictures/`` to a signed-in user who may use that tenant, whichever
  one is active: the switcher shows them all;
* nothing else. Outpost releases, OUI imports and script outputs have their
  own authenticated routes.

It also fixes the other half of the same route: with DEBUG off Django never
served media at all, so behind the proxying nginx template an image
attachment or a floor-plan background simply 404ed.
"""
from __future__ import annotations

import mimetypes
import posixpath
import uuid

from django.conf import settings
from django.db.models import Q
from django.http import FileResponse, Http404
from django.utils._os import safe_join
from django.views.decorators.http import require_safe

#: Folders any visitor may read.
PUBLIC_PREFIXES = ("branding/", "device-type-images/")
#: Folders any signed-in user may read.
SIGNED_IN_PREFIXES = ("avatars/",)
#: Served inline; anything else downloads. An uploaded HTML or SVG file shown
#: inline on this origin would run script as the viewer.
INLINE_TYPES = {
    "image/png", "image/jpeg", "image/gif", "image/webp", "image/bmp", "image/avif",
}


def _clean(path: str) -> str:
    """The media-relative path, or 404 for anything that tries to leave it."""
    if not path or "\\" in path or "\x00" in path:
        raise Http404
    norm = posixpath.normpath(path).lstrip("/")
    if norm in ("", ".") or norm.startswith("..") or norm != path.lstrip("/"):
        raise Http404
    return norm


def _may_see_face(request, path: str) -> bool:
    """A picture is shown where its person is named (auth_api.people_scope)."""
    from auth_api.models import UserProfile
    from auth_api.people_scope import for_viewer

    from .views import _get_active_tenant

    people = for_viewer(request.user, _get_active_tenant(request))
    if people.everyone:
        return True
    owner = UserProfile.objects.filter(avatar=path).values_list("user_id", flat=True).first()
    return owner is not None and people.sees(owner)


def _may_use_tenant_of(request, path: str) -> bool:
    """The tenants the switcher lists (``TenantViewSet.get_queryset``)."""
    from auth_api.permissions import user_tenants
    from core.models import Tenant

    mine = Tenant.objects.all() if request.user.is_superuser else user_tenants(request.user)
    return mine.filter(picture=path).exists()


def _may_view(request, path: str) -> bool:
    """Can this user see the object that owns ``path``, in the active tenant?"""
    from audit.api import _can_view_object
    from auth_api import rbac

    from .models import Document, FloorPlan, ImageAttachment
    from .views import _get_active_tenant

    if not request.user.is_authenticated:
        return False
    if path.startswith(SIGNED_IN_PREFIXES):
        # One folder deep: avatars/<random>.webp, nothing nested.
        return path.count("/") == 1 and _may_see_face(request, path)
    if path.startswith("tenant-pictures/"):
        return _may_use_tenant_of(request, path)
    tenant = _get_active_tenant(request)
    if tenant is None:
        return False
    if path.startswith("documents/"):
        doc = Document.objects.filter(tenant=tenant, file=path).first()
        return doc is not None and _can_view_object(
            request, doc.object_type, str(doc.object_id)
        )
    if path.startswith("image-attachments/"):
        img = (
            ImageAttachment.objects.filter(tenant=tenant)
            .filter(Q(image=path) | Q(thumbnail=path))
            .select_related("content_type").first()
        )
        if img is None:
            return False
        label = f"{img.content_type.app_label}.{img.content_type.model}"
        return _can_view_object(request, label, str(img.object_id))
    if path.startswith("floor-plans/cad/"):
        # A CAD drawing's files live in floor-plans/cad/<plan id>/.
        parts = path.split("/")
        try:
            plan_id = uuid.UUID(parts[2])
        except (IndexError, ValueError):
            return False
        if len(parts) != 4:
            return False
        plans = FloorPlan.objects.filter(
            tenant=tenant, pk=plan_id, drawing__tenant=tenant
        )
        return rbac.restrict_queryset(
            plans, request.user, tenant, "floorplan", "view"
        ).exists()
    if path.startswith("floor-plans/maps/"):
        # A base map (Site map snapshot), shared by a building's levels:
        # any of them the user may view.
        plans = FloorPlan.objects.filter(
            tenant=tenant, base_map__tenant=tenant, base_map__image=path
        )
        return rbac.restrict_queryset(
            plans, request.user, tenant, "floorplan", "view"
        ).exists()
    if path.startswith("floor-plans/"):
        # A floor's own picture, or a base map that was a floor's picture
        # before maps were a layer of their own (api 0256 kept its file).
        plans = FloorPlan.objects.filter(tenant=tenant).filter(
            Q(background_image=path) | Q(base_map__tenant=tenant, base_map__image=path)
        )
        return rbac.restrict_queryset(
            plans, request.user, tenant, "floorplan", "view"
        ).exists()
    return False


@require_safe
def serve_media(request, path):
    path = _clean(path)
    public = path.startswith(PUBLIC_PREFIXES)
    # 404 rather than 403 either way: a missing file and one you may not see
    # look the same, so a name cannot be probed for.
    if not public and not _may_view(request, path):
        raise Http404
    try:
        full = safe_join(str(settings.MEDIA_ROOT), path)
        fh = open(full, "rb")  # noqa: SIM115 - FileResponse closes it
    except (OSError, ValueError) as exc:
        raise Http404 from exc
    ctype = mimetypes.guess_type(path)[0] or "application/octet-stream"
    inline = ctype in INLINE_TYPES
    resp = FileResponse(
        fh, content_type=ctype, as_attachment=not inline,
        filename=posixpath.basename(path),
    )
    resp["X-Content-Type-Options"] = "nosniff"
    resp["Content-Security-Policy"] = "sandbox; default-src 'none'"
    # A private file must not sit in a shared cache.
    resp["Cache-Control"] = "public, max-age=86400" if public else "private, max-age=3600"
    return resp
