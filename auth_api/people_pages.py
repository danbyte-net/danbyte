"""The page of a person (docs/features/people-pages.md).

It puts what the reader can already find in one place, so everything on it is
read through the reader's own rights: the person's name (auth_api.people_scope),
the contact linked to them, the sites, and each list the numbers lead to. What
the reader may not view at all is left out (null), never counted.

Somebody whose name the reader does not see, who does not work in the active
tenant or whose page the reader may not open is a 404, the same one as for an
id nobody has. Being no administrator is a 403 on ``access/`` only for somebody
whose page the reader may open.
"""
from __future__ import annotations

from django.contrib.auth import get_user_model
from drf_spectacular.types import OpenApiTypes
from drf_spectacular.utils import extend_schema
from rest_framework.decorators import api_view, permission_classes
from rest_framework.exceptions import NotFound, PermissionDenied
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response

from . import last_seen, rbac, working_hours
from .avatars import avatar_for
from .people_scope import for_viewer, full_name, sites_of_people

NOBODY = "There is no such person here."


def opens_pages(viewer, tenant) -> bool:
    """Whether ``viewer`` opens other people's pages in ``tenant``. Their own
    they always do."""
    from core.effective_settings import people_pages

    from .permissions import can_manage_admin

    return tenant is not None and (people_pages(tenant) or can_manage_admin(viewer, tenant))


def person_or_404(request, who: str):
    """``(tenant, person)`` for an id or an ``@username``."""
    from api.views import _get_active_tenant

    from .people_api import member_q

    tenant, viewer = _get_active_tenant(request), request.user
    if who.startswith("@"):
        found = {"username": who[1:]}
    elif who.isascii() and who.isdecimal() and len(who) < 10:
        found = {"pk": int(who)}
    else:
        raise NotFound(NOBODY)
    person = get_user_model().objects.select_related("profile").filter(**found).first()
    if person is None or tenant is None:
        raise NotFound(NOBODY)
    if person.pk != viewer.pk and not (
            opens_pages(viewer, tenant)
            and for_viewer(viewer, tenant).sees(person.pk)
            and get_user_model().objects.filter(member_q(tenant), pk=person.pk).exists()):
        raise NotFound(NOBODY)
    return tenant, person


def _contact(viewer, tenant, person):
    """The contact linked to ``person``, when ``viewer`` may view it."""
    from api.models import Contact

    return rbac.restrict_queryset(
        Contact.objects.filter(tenant=tenant, user=person), viewer, tenant, "contact", "view"
    ).first()


def _sites(viewer, tenant, person) -> dict | None:
    """Where they work: ``{"all": True}`` for the whole tenant, else the names
    of those sites the reader may view. Null when that leaves none."""
    from api.models import Site

    at = sites_of_people(tenant).get(person.pk, frozenset())
    if at is None:
        return {"all": True, "sites": []}
    seen = rbac.restrict_queryset(
        Site.objects.filter(tenant=tenant, pk__in=at), viewer, tenant, "site", "view")
    rows = [{"id": str(pk), "name": name}
            for pk, name in seen.order_by("name").values_list("pk", "name")]
    return {"all": False, "sites": rows} if rows else None


@extend_schema(
    summary="A person's page", tags=["people"], request=None, responses=OpenApiTypes.OBJECT,
    description="Who they are, how to reach them and what is open for them, as far as the "
    "caller may see each. `who` is an id or `@username`. 404 for somebody the caller may not see.")
@api_view(["GET"])
@permission_classes([IsAuthenticated])
def person_page(request, who: str):
    from planning.change_set_access import person_counts
    from planning.planned import person_counts as open_work

    from .permissions import can_manage_admin

    tenant, person = person_or_404(request, who)
    viewer = request.user
    own = person.pk == viewer.pk
    if tenant is None:
        raise NotFound(NOBODY)
    contact = _contact(viewer, tenant, person)
    # Your own hours are yours, whether or not you may read contacts.
    hours_from = working_hours.linked(tenant, person) if own else contact
    knows_email = own or rbac.has_action(viewer, tenant, "user", "view")
    seen, seen_shown = last_seen.of(person.pk)
    return Response({
        "id": person.pk,
        "username": person.get_username(),
        "display_name": full_name(person),
        "avatar": avatar_for(person),
        "is_you": own,
        "is_active": person.is_active,
        "email": person.email if knows_email else (contact.email if contact else ""),
        "contact": contact and {
            "id": str(contact.pk), "name": contact.name, "title": contact.title,
            "phone": contact.phone},
        "sites": _sites(viewer, tenant, person),
        "hours": working_hours.shown(person, hours_from) if person.is_active else None,
        "last_seen": seen if person.is_active else None,
        "last_seen_shown": seen_shown,
        "work": open_work(request, tenant, person.pk),
        "change_sets": person_counts(viewer, tenant, person.pk),
        "can_view_access": can_manage_admin(viewer, tenant),
    })


def _grants(person, tenant) -> list[dict]:
    """The rights that apply to them in ``tenant``, one row each: what they
    may do with what, where, and through which group."""
    from .object_types import registry_payload

    labels = {t["slug"]: t["label"] for t in registry_payload()}
    groups = {g.pk: g.name for g in person.groups.all()}
    out = []
    for perm in rbac.applicable_permissions(person, tenant):
        out.append({
            "id": str(perm.pk), "name": perm.name, "actions": list(perm.actions or []),
            "types": ["Everything" if t == "*" else labels.get(t, t)
                      for t in perm.object_types or []],
            "sites": sorted(s.name for s in perm.sites.all() if s.tenant_id == tenant.pk),
            "site_limited": bool(perm.sites.all()),
            "constrained": bool(perm.constraints),
            "through": sorted(groups[g.pk] for g in perm.groups.all() if g.pk in groups),
        })
    return sorted(out, key=lambda r: r["name"].lower())


@extend_schema(
    summary="A person's access", tags=["people"], request=None, responses=OpenApiTypes.OBJECT,
    description="For administrators: groups, the rights that apply in the active tenant, the "
    "names of their API tokens in it, and how they sign in.")
@api_view(["GET"])
@permission_classes([IsAuthenticated])
def person_access(request, who: str):
    from .api import access_summary
    from .models import ApiToken
    from .permissions import can_manage_admin
    from .prove import token_reads_secrets

    tenant, person = person_or_404(request, who)
    if not can_manage_admin(request.user, tenant):
        raise PermissionDenied("Only an administrator sees this.")
    profile = getattr(person, "profile", None)
    tokens = ApiToken.objects.filter(user=person, tenant=tenant, kind="user")
    return Response({
        "summary": access_summary(person, tenant),
        "is_superuser": person.is_superuser,
        "groups": [{"id": g.pk, "name": g.name} for g in person.groups.order_by("name")],
        # As on Permissions, for those who may read it.
        "grants": _grants(person, tenant) if rbac.has_action(
            request.user, tenant, "objectpermission", "view") else None,
        "tokens": [{
            "id": str(t.pk), "name": t.name, "mode": t.mode,
            "secrets_now": token_reads_secrets(t), "last_used_at": t.last_used_at,
            "expires_at": t.expires_at, "is_expired": t.is_expired,
        } for t in tokens.order_by("name")],
        "last_login": person.last_login,
        "date_joined": person.date_joined,
        "auth_source": profile.auth_source if profile else "local",
        "mfa_active": bool(profile and (
            profile.mfa_totp_confirmed or (profile.require_mfa and profile.mfa_email))),
    })
