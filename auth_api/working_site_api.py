"""``/api/working-site/``: read and choose the site the lists show
(:mod:`auth_api.working_site` - a display filter, never a permission)."""
from __future__ import annotations

from drf_spectacular.types import OpenApiTypes
from drf_spectacular.utils import OpenApiParameter, extend_schema
from rest_framework.decorators import api_view, permission_classes
from rest_framework.exceptions import PermissionDenied, ValidationError
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response

from api.views import _get_active_tenant

from . import rbac, working_site
from .object_types import is_registered, model_for

#: Sites one answer names; a tenant with more is searched with ``?q=``.
MAX_SITES = 200


def _ref(site):
    return None if site is None else {"id": str(site.pk), "name": site.name}


def _state(request, tenant, q: str = "") -> dict:
    sites = working_site.choices(request.user, tenant)
    count = sites.count()
    locked = working_site.locked_site(request.user, tenant) if count == 1 else None
    site = locked or working_site.session_site(request, tenant)
    if site is None and request.session.get(working_site.SESSION_KEY) not in (
            None, working_site.ALL):
        working_site.clear(request)  # gone, or no longer the caller's to view
    home = None
    if locked is None and working_site.home_site_id(request.user) is not None:
        home = working_site.pick(request.user, tenant, working_site.home_site_id(request.user))
    if q:
        sites = sites.filter(name__icontains=q)
    return {
        "site": _ref(site),
        "home": _ref(home),
        "locked": locked is not None,
        "count": count,
        "types": working_site.narrowed_types(tenant),
        "sites": [_ref(s) for s in sites.order_by("name", "pk")[:MAX_SITES]],
    }


@extend_schema(
    methods=["GET"], summary="The working site and the sites to pick from",
    tags=["sites"], responses=OpenApiTypes.OBJECT,
    parameters=[OpenApiParameter("q", str, description="Only sites whose name contains this.")],
)
@extend_schema(
    methods=["PUT"], summary="Choose the working site or the home site", tags=["sites"],
    request=OpenApiTypes.OBJECT, responses=OpenApiTypes.OBJECT,
)
@api_view(["GET", "PUT"])
@permission_classes([IsAuthenticated])
def working_site_view(request):
    """``{site, home, locked, count, sites, types}``; ``types`` are the object
    types whose lists it narrows. ``PUT {"site": "<id>"|null}`` chooses it
    for this session; null is all sites. ``PUT {"home": "<id>"|null}`` sets
    the profile's home site, where a new session starts. Session only: an
    API token narrows one request with ``?working_site=<id>`` instead."""
    if request.auth is not None:
        raise PermissionDenied("The working site belongs to a session.")
    tenant = _get_active_tenant(request)
    if request.method == "PUT":
        data = request.data if isinstance(request.data, dict) else {}
        if "site" not in data and "home" not in data:
            raise ValidationError({"site": "This field is required."})
        if "home" in data:
            _set_home(request, tenant, data["home"])
        if "site" in data:
            site = None
            if data["site"] not in (None, ""):
                site = working_site.pick(request.user, tenant, data["site"])
                if site is None:
                    raise ValidationError({"site": "Unknown site."})
            working_site.choose(request, site)
    return Response(_state(request, tenant, (request.query_params.get("q") or "").strip()))


def _set_home(request, tenant, raw) -> None:
    """The home site: one of the caller's choices in this tenant, or none."""
    from .models import UserProfile

    site = None
    if raw not in (None, ""):
        site = working_site.pick(request.user, tenant, raw)
        if site is None:
            raise ValidationError({"home": "Unknown site."})
    # Settle this session's choice first: a new home site is where the next
    # session starts, not a switch of this one.
    working_site._session_raw(request, tenant)
    profile, _ = UserProfile.objects.get_or_create(user=request.user)
    profile.home_site = site
    profile.save(update_fields=["home_site", "updated_at"])
    request.user.profile = profile


@extend_schema(
    summary="The site an object belongs to", tags=["sites"], responses=OpenApiTypes.OBJECT,
    parameters=[OpenApiParameter("type", str, description="app.model, e.g. api.device"),
                OpenApiParameter("id", str)],
)
@api_view(["GET"])
@permission_classes([IsAuthenticated])
def object_site_view(request):
    """``{"site": {id, name} | null}`` for the note on a detail page. Null for
    an object with no site, and just the same for one - or a site - the
    caller may not view."""
    tenant = _get_active_tenant(request)
    slug = (request.query_params.get("type") or "").rsplit(".", 1)[-1]
    return Response({"site": _ref(_object_site(request.user, tenant, slug,
                                               request.query_params.get("id")))})


def _object_site(user, tenant, slug: str, pk):
    from django.core.exceptions import ValidationError as BadId

    from api.models import Site

    from .site_paths import alternatives, site_path_for

    if tenant is None or slug in working_site.UNNARROWED or not is_registered(slug):
        return None
    path = site_path_for(slug, tenant)
    model = model_for(slug)
    if path is None or model is None:
        return None
    paths = alternatives(path)
    try:
        row = rbac.restrict_queryset(
            model.objects.filter(pk=pk), user, tenant, slug, "view"
        ).values_list(*paths).first()
    except (BadId, ValueError):
        return None
    site_id = next((v for v in row or () if v is not None), None)
    if site_id is None:
        return None
    return rbac.restrict_queryset(
        Site.objects.filter(tenant=tenant, pk=site_id), user, tenant, "site", "view"
    ).first()
