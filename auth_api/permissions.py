"""Permission registry + helpers.

Permissions are plain string slugs grouped by area: ``prefixes.view``,
``ips.edit``, ``catalog.edit``, etc. ``ROLE_PRESETS`` maps each named role
to the perms it implicitly gets; custom-role users fall back to the explicit
list stored on their UserProfile.

Use :func:`user_has_perm` everywhere; never inspect ``user.profile.role``
directly, since superusers and (later) impersonation should also pass.
"""
from __future__ import annotations

from functools import wraps

from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied
from django.shortcuts import render

# (slug, friendly label, area) - `area` groups them on the edit form.
PERMISSIONS: list[tuple[str, str, str]] = [
    ("prefixes.view",   "View prefixes",                                  "IPAM"),
    ("prefixes.edit",   "Create / edit prefixes",                         "IPAM"),
    ("prefixes.delete", "Delete prefixes",                                "IPAM"),
    ("ips.view",        "View IP addresses",                              "IPAM"),
    ("ips.edit",        "Create / edit IPs",                              "IPAM"),
    ("ips.delete",      "Delete IPs",                                     "IPAM"),
    ("vrf.view",        "View VRFs + route targets",                      "IPAM"),
    ("vrf.edit",        "Edit VRFs + route targets",                      "IPAM"),
    ("devices.view",    "View devices",                                   "Devices"),
    ("devices.edit",    "Create / edit devices + types + manufacturers",  "Devices"),
    ("devices.delete",  "Delete devices",                                 "Devices"),
    ("catalog.edit",    "Edit catalogs (tags, IP roles + statuses, VLANs, sites)", "Governance"),
    ("import.run",      "Run import / export",                            "Governance"),
    ("tenants.switch",  "Switch active tenant",                           "Tenants"),
    ("tenants.edit",    "Create / edit tenants",                          "Tenants"),
    ("users.manage",    "Manage users + assign permissions",              "Admin"),
    ("jobs.manage",     "View + manage background jobs (queues, workers)", "Admin"),
    ("scripts.publish", "Publish a script to everyone in the tenant",     "Admin"),
]
PERM_SLUGS = [p[0] for p in PERMISSIONS]


ROLE_PRESETS: dict[str, list[str]] = {
    "reader": [s for s, *_ in PERMISSIONS if s.endswith(".view") or s == "tenants.switch"],
    "admin": list(PERM_SLUGS),
    # "custom" reads from UserProfile.permissions.
}


def user_perms(user) -> list[str]:
    """All permission slugs effectively granted to ``user``."""
    if not getattr(user, "is_authenticated", False):
        return []
    if user.is_superuser:
        return list(PERM_SLUGS)
    profile = getattr(user, "profile", None)
    if profile is None:
        return []
    if profile.role == "admin":
        return list(ROLE_PRESETS["admin"])
    if profile.role == "reader":
        return list(ROLE_PRESETS["reader"])
    return list(profile.permissions or [])


def user_has_perm(user, perm: str) -> bool:
    return perm in user_perms(user)


def can_manage_admin(user, tenant=None) -> bool:
    """May ``user`` reach the deployment-admin surfaces (Email, LDAP, Monitoring
    settings, Users/Groups/Permissions)?

    Mirrors ``can_manage_users`` in ``me_json``: superusers and the legacy
    ``users.manage`` slug pass, **and** so does anyone with RBAC ``change`` on
    the ``user`` object type - so an Administrator provisioned purely through an
    RBAC group (no legacy ``role``) isn't wrongly blocked. Pass the active
    ``tenant`` when you have one; ``None`` still honours tenant-unscoped grants
    (the built-in Administrator permission is unscoped).

    The ``"*"`` wildcard does not reach ``user`` (see
    ``object_types.ACCESS_TYPES``): the grant has to name it, which the
    built-in Administrator grant does and Operator / Read-only do not.
    """
    if not getattr(user, "is_authenticated", False):
        return False
    if user.is_superuser or "users.manage" in user_perms(user):
        return True
    from .rbac import effective_actions

    return "change" in effective_actions(user, tenant).get("user", set())


def can_manage_deployment(user) -> bool:
    """May ``user`` edit **deployment-wide** settings (global email/LDAP
    defaults, updates, device-field defaults)?

    Stricter than :func:`can_manage_admin`: a tenant-narrowed admin grant does
    NOT pass. Passes for superusers, the legacy ``users.manage`` slug (legacy
    slugs are inherently global), or an RBAC ``change``-on-``user`` grant whose
    ObjectPermission has NO tenant narrowing - ``effective_actions(user, None)``
    skips every tenant-scoped grant (see rbac.applicable_permissions), so it is
    exactly the unscoped grant set. As in :func:`can_manage_admin`, only a
    grant that names ``user`` counts; ``"*"`` alone does not.
    """
    if not getattr(user, "is_authenticated", False):
        return False
    if user.is_superuser or "users.manage" in user_perms(user):
        return True
    from .rbac import effective_actions

    return "change" in effective_actions(user, None).get("user", set())


def can_grant_superuser(user) -> bool:
    """May this user set or clear ``is_superuser`` on accounts?

    Superusers, plus holders of the ``grant_superuser`` capability verb on the
    ``user`` type via a tenant-UNSCOPED grant. Superuser is a global power, so
    the check runs with ``tenant=None`` - applicable_permissions skips every
    tenant-scoped grant there, mirroring can_manage_deployment's rationale.
    """
    if not getattr(user, "is_authenticated", False):
        return False
    if user.is_superuser:
        return True
    from .rbac import has_action

    return has_action(user, None, "user", "grant_superuser")


def chosen_tenant(user, session=None):
    """The tenant a signed-in user is working in: the session's choice if still
    allowed, else the profile's home tenant, else the first allowed one. It may
    be one that is being deleted (``deleting_at``): nobody is moved to another
    tenant without a word, they are told (``core.tenant_lock``)."""
    if user is None or not getattr(user, "is_authenticated", False):
        return None
    from core.tenant_lock import WORKED_IN

    allowed = _tenants_of(user, WORKED_IN)
    tid = session.get("current_tenant_id") if session else None
    if tid:
        t = allowed.filter(pk=tid).first()
        if t is not None:
            return t
    home_id = getattr(getattr(user, "profile", None), "current_tenant_id", None)
    if home_id:
        t = allowed.filter(pk=home_id).first()
        if t is not None:
            return t
    return allowed.first()


def active_tenant(user, session=None):
    """:func:`chosen_tenant`, or None while that one is being deleted. Sockets
    go through here, every HTTP view through ``api.views._get_active_tenant``,
    so a fresh login with no tenant switch yet is not turned away."""
    tenant = chosen_tenant(user, session)
    return tenant if tenant is None or tenant.deleting_at is None else None


def user_tenants(user):
    """QuerySet of Tenants this user is allowed to operate within.

    Admins and superusers always see every active tenant in the org. Everyone
    else gets the union of two sources:

    * the tenants explicitly granted on their UserProfile, and
    * tenants **named on an enabled RBAC grant** that reaches them - directly
      or via a group. A grant scoped to tenant X *is* an authorisation for X;
      requiring a second, manual membership step made group-held grants dead
      weight until an admin also edited every member's profile (the permission
      gate in rbac.applicable_permissions resolved the group fine - it was
      this activation gate that dropped it).

    Tenant-UNSCOPED grants (empty tenants set) deliberately do not widen this:
    their documented meaning is "every tenant the user can access", so letting
    them grant access would turn every unscoped grant into all-tenant access.
    """
    from django.db.models import Q

    return _tenants_of(user, Q(is_active=True))


def user_tenants_listed(user):
    """:func:`user_tenants` and those of them that are being deleted: to look
    at, never to work in."""
    from core.tenant_lock import WORKED_IN

    return _tenants_of(user, WORKED_IN)


def _tenants_of(user, which):
    """The tenants that ``user`` reaches, of those the filter ``which`` allows."""
    from django.db.models import Q

    from core.models import Tenant

    from .models import UserProfile

    if not getattr(user, "is_authenticated", False):
        return Tenant.objects.none()
    if user.is_superuser:
        return Tenant.objects.filter(which)
    profile = getattr(user, "profile", None)
    if profile is None:
        return Tenant.objects.none()
    if profile.role == "admin":
        return Tenant.objects.filter(which)
    # Subqueries, not joins: this runs on every request, and a tenant's members
    # and grants would multiply each other (#613).
    own = UserProfile.tenants.through.objects.filter(userprofile_id=profile.pk)
    return Tenant.objects.filter(which).filter(
        Q(pk__in=own.values("tenant_id")) | Q(pk__in=_granted_tenants(user)))


def _granted_tenants(user):
    """The ids of the tenants named on an enabled grant that reaches ``user``."""
    from .models import ObjectPermission
    from .rbac import held_by

    return ObjectPermission.tenants.through.objects.filter(
        objectpermission_id__in=held_by(user).values("pk")).values("tenant_id")


def adopt_granted_tenants(user) -> None:
    """Materialise the tenants a user reaches through grants (directly or via
    a group) onto the profile: add them to ``profile.tenants`` and pick the
    first as the home tenant when none is set.

    Directory and SSO logins hand out groups, and a group's tenant-scoped
    grant already *is* tenant access (see :func:`user_tenants`). But the
    profile is what the user list, the tenant's member views and the "home
    tenant" read - left empty, an LDAP user appeared to belong nowhere until
    an admin edited the record by hand. Grant-only: nothing is removed.
    """
    from core.models import Tenant

    from .models import UserProfile

    profile, _ = UserProfile.objects.get_or_create(user=user)
    granted = list(Tenant.objects.filter(is_active=True, pk__in=_granted_tenants(user)))
    if granted:
        profile.tenants.add(*granted)
    if profile.current_tenant_id is None:
        home = profile.tenants.filter(is_active=True).first()
        if home is not None:
            profile.current_tenant = home
            profile.save(update_fields=["current_tenant"])


def user_can_access_tenant(user, tenant) -> bool:
    if tenant is None:
        return False
    return user_tenants(user).filter(pk=tenant.pk).exists()


def require_perm(perm: str):
    """View decorator. 403s unauthenticated / under-permissioned users."""
    def deco(view_func):
        @wraps(view_func)
        @login_required
        def wrapper(request, *args, **kwargs):
            if not user_has_perm(request.user, perm):
                return render(request, "api/no_perm.html", {
                    "needed_perm": perm,
                }, status=403)
            return view_func(request, *args, **kwargs)
        return wrapper
    return deco
