"""Who may stage, change and see planned changes (docs/features/planning.md#permissions).

Staging a change needs ``add`` on planned changes and view on the object;
applying needs ``change`` on planned changes and change on the object
(:mod:`planning.planned_changes`). A task is not needed for either.

A planned change has no site of its own, so a grant on planned changes that
is limited to sites would otherwise reach every row. Here it is kept to the
changes whose object is at one of those sites: ``object_site_id``, which a
planned create takes from the object it will make. A change with no site
(a catalog entry, a planned create without one) is out of reach of a
site-limited grant.

A link between two sites (``planning.site_links``) is also a row of its far
site (``far_site_id``), so the site asked to accept it sees it. Writing it
stays with the near site; accepting is checked by ``site_links``.
"""

from __future__ import annotations

from django.db.models import Q
from rest_framework.exceptions import PermissionDenied

from auth_api import rbac


def plan_scope(user, tenant, action: str, slug: str = "plannedchange"):
    """None when the caller's ``action`` on planned changes (or change sets,
    ``slug``) reaches every site, else the site ids it is limited to."""
    if getattr(user, "is_superuser", False):
        return None
    # rbac.site_scope answers None for a type with no site path; here the
    # grant's own sites are what count.
    perms = rbac._granting_perms(user, tenant, slug, action)
    if not perms:
        return set()
    ids: set = set()
    for perm in perms:
        sites = {s.pk for s in perm.sites.all()}
        if not sites:
            return None
        ids |= sites
    return ids


def fence(qs, user, tenant, action: str = "view"):
    """``qs`` cut to the changes a site-limited grant reaches."""
    scope = plan_scope(user, tenant, action)
    if scope is None:
        return qs
    q = Q(object_site_id__in=list(scope))
    if action == "view":
        q |= Q(far_site_id__in=list(scope))
    return qs.filter(q)


def check_site(user, tenant, site_id, action: str) -> None:
    """Refuse a write on a change at ``site_id`` outside the caller's sites."""
    scope = plan_scope(user, tenant, action)
    if scope is None:
        return
    if site_id is None or site_id not in scope:
        raise PermissionDenied("You can plan changes only at your sites.")


def mine_q(user) -> Q:
    return Q(responsible=user)


def site_of_new(model, payload, request, tenant):
    """The site a planned create's object will be at, or None: the payload
    run through the object's serializer, and the site read off an unsaved
    row the way history reads it."""
    from api.editable_fields import serializer_for
    from audit.site_capture import entry_site_id

    serializer_cls = serializer_for(model)
    if serializer_cls is None:
        return None
    ser = serializer_cls(data=payload, context={"request": request})
    if not ser.is_valid():
        return None
    concrete = {f.name for f in model._meta.concrete_fields}
    data = {k: v for k, v in ser.validated_data.items() if k in concrete}
    if "tenant" in concrete:
        data["tenant"] = tenant
    try:
        return entry_site_id(model(**data))
    except Exception:  # noqa: BLE001 - best effort; None fails closed
        return None
