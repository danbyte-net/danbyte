"""Who a switched-off grant concerns after the fix of who reaches a tenant (#613).

Until 0.22.0-dev4 a grant that was switched off went on opening its tenant while
any other enabled grant named that tenant too, and a sign-in through a directory or
an identity provider then wrote the tenant on the person's profile. For *After an
upgrade*: who may have lost a tenant with the fix, and whose profile has one that
only a switched-off grant of theirs names. That one may just as well have been put
there by hand, so somebody has to look.
"""
from __future__ import annotations

#: The most people one card names.
SHOWN = 20


def _links():
    """``({(user, tenant)} by a grant that is off, … by one that is on)``."""
    from django.contrib.auth import get_user_model

    from .models import ObjectPermission

    off, on = set(), set()
    grants = list(ObjectPermission.objects.filter(
        enabled=False, tenants__is_active=True).distinct().values_list("pk", flat=True))
    if not grants:
        return off, on
    tenants = set(ObjectPermission.tenants.through.objects.filter(
        objectpermission__in=grants).values_list("tenant_id", flat=True))
    member = {}
    for user, group in get_user_model().groups.through.objects.values_list("user_id", "group_id"):
        member.setdefault(group, set()).add(user)
    for grant in ObjectPermission.objects.filter(
            tenants__in=tenants).distinct().prefetch_related("tenants", "users", "groups"):
        people = {u.pk for u in grant.users.all()}
        for g in grant.groups.all():
            people |= member.get(g.pk, set())
        (on if grant.enabled else off).update(
            (u, t.pk) for t in grant.tenants.all() if t.is_active for u in people)
    return off, on


def concerned() -> tuple[list, list]:
    """``(lost, kept)``: ``[(user, tenant)]`` each, by name."""
    from django.contrib.auth import get_user_model

    from core.models import Tenant

    from .models import ObjectPermission, UserProfile

    off, on = _links()
    pairs = off - on
    if not pairs:
        return [], []
    # Administrators reach every tenant, whatever is on their profile.
    people = {u.pk: u for u in get_user_model().objects.filter(
        pk__in={u for u, _t in pairs}, is_active=True, is_superuser=False,
        profile__isnull=False).exclude(profile__role="admin")}
    tenants = Tenant.objects.in_bulk({t for _u, t in pairs})
    has = set(UserProfile.tenants.through.objects.filter(
        userprofile__user__in=people).values_list("userprofile__user_id", "tenant_id"))
    # It opened only beside a grant of anybody's that was on.
    opened = set(ObjectPermission.tenants.through.objects.filter(
        objectpermission__enabled=True).values_list("tenant_id", flat=True))
    lost, kept = [], []
    for user, tenant in pairs:
        if user in people and tenant in tenants:
            if (user, tenant) in has:
                kept.append((people[user], tenants[tenant]))
            elif tenant in opened:
                lost.append((people[user], tenants[tenant]))

    def by_name(pair):
        return pair[0].get_username().lower(), pair[1].name.lower()

    return sorted(lost, key=by_name), sorted(kept, key=by_name)


def links(pairs) -> list[dict]:
    """The people of ``pairs``, each with the page they are on."""
    from .people_scope import full_name

    return [{"page": f"/people/{u.pk}?tab=access", "label": f"{full_name(u)}: {t.name}"}
            for u, t in pairs]
