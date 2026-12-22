"""Why nobody can give an approval a rule asks for, and what to do about it
(#582): a group is empty, has no right to approve in this tenant, or everybody
in it worked on the set.

Groups are deployment-wide and rights are not, so a group that reads right can
be another tenant's. :func:`why` says which it is, and offers what the reader
may do themselves. The two ways out, adding people and giving the right, go
through the viewsets behind the Users and Permissions pages, with their checks.
"""
from __future__ import annotations

from django.contrib.auth import get_user_model
from django.contrib.auth.models import Group
from django.db.models import Q
from rest_framework.exceptions import ValidationError

from auth_api import rbac
from auth_api.object_types import ACCESS_TYPES, grant_covers
from auth_api.people_scope import for_viewer
from auth_api.permissions import can_manage_deployment

from . import approval
from .approval_rules import BUSINESS, TECHNICAL, group_name
from .change_set_access import SLUG

_WHAT = {TECHNICAL: "the technical approval", BUSINESS: "the business approval"}

#: How many of those who can help are named.
NAMED = 3


# ─── What a group may do here ────────────────────────────────────────────────

def grants_here(tenant, groups=None) -> dict[int, list]:
    """``{group id: its enabled grants that count in tenant}``."""
    from auth_api.models import ObjectPermission

    perms = (ObjectPermission.objects.filter(enabled=True, groups__isnull=False)
             .filter(Q(tenants=None) | Q(tenants=tenant))
             .prefetch_related("groups", "sites").distinct())
    if groups is not None:
        perms = perms.filter(groups__in=groups)
    out: dict[int, list] = {}
    for p in perms:
        for g in p.groups.all():
            out.setdefault(g.pk, []).append(p)
    return out


def _holds(grants, verb) -> bool:
    return any(verb in (p.actions or []) and grant_covers(p.object_types, SLUG) for p in grants)


def _working(grants, verb) -> list:
    """The grants with which the group does its work: ``verb`` on something
    other than accounts and groups."""
    return [p for p in grants if verb in (p.actions or [])
            and set(p.object_types or []) - set(ACCESS_TYPES)]


def proposal(tenant, kind, group) -> dict | None:
    """The grant that lets ``group`` give this approval, limited to the sites
    its own grants are limited to; None when it can't be made from here: who
    approves technically must be able to make the changes, and this group may
    change nothing."""
    grants = grants_here(tenant, [group.pk]).get(group.pk, [])
    work = _working(grants, "change" if kind == TECHNICAL else "view")
    if kind == TECHNICAL and not work:
        return None
    sites: dict = {}
    if work and all(p.sites.all() for p in work):
        sites = {s.pk: s for p in work for s in p.sites.all() if s.tenant_id == tenant.pk}
        if not sites:
            return None  # another tenant's sites: no limit here would mean everywhere
    verb = approval.VERB[kind]
    # Nobody decides on what they can't see.
    types = [SLUG] if work else ["*"]
    where = f" at {', '.join(sorted(s.name for s in sites.values()))}" if sites else ""
    says = [f"Give {_WHAT[kind]} in {tenant.name}{where}"]
    says.append("See change sets there" if work else f"See everything in {tenant.name}")
    return {
        "name": f"{group.name} - approve change sets"[:128], "object_types": types,
        "actions": ["view", verb], "site_ids": sorted(str(pk) for pk in sites), "says": says}


def made_for(group, tenant, viewer) -> str:
    """The other tenant the local IT setup made ``group`` for, by name for who
    works across tenants; "" for one of this tenant, or made by hand."""
    from auth_api.models import SiteAccessGroup

    made = SiteAccessGroup.objects.filter(group=group).select_related("tenant").first()
    if made is None or made.tenant_id == tenant.pk:
        return ""
    return made.tenant.name if can_manage_deployment(viewer) else "another tenant"


def elsewhere(group, tenant) -> list[str]:
    """The other tenants ``group`` has rights in."""
    from core.models import Tenant

    return sorted(Tenant.objects.filter(
        object_permissions__enabled=True, object_permissions__groups=group,
    ).exclude(pk=tenant.pk).distinct().values_list("name", flat=True))


# ─── Why nobody can ──────────────────────────────────────────────────────────

def why(tenant, kind, people, group_pk, viewer, *, name="", cs=None, had=()) -> dict | None:
    """What keeps this approval from being given, for ``viewer``, or None.
    For one set with ``cs``, of which ``had`` approved already."""
    left = people - len(had)
    pool = approval.able(tenant, kind, group_pk) - set(had)
    can = set(pool)
    if cs is not None:
        can -= approval.workers_of(cs)
        verb = approval.VERB[kind]
        can = {u.pk for u in get_user_model().objects.filter(pk__in=can)
               if approval._reaches(u, cs, verb)}
    if left <= 0 or len(can) >= left:
        return None
    group = Group.objects.filter(pk=group_pk).first() if group_pk is not None else None
    who = f" in {group.name if group else name}" if group_pk is not None else ""
    n = len(can)
    more = "more " if had else ""
    text = (f"Only {n} {more}{'person' if n == 1 else 'people'}{who} can give {_WHAT[kind]}, and "
            f"it asks for {left}{' more' if had else ''}." if n else
            f"Nobody{' else' if had else ''}{who} can give {_WHAT[kind]}")
    if group_pk is not None and group is None:
        return _answer(f"The group {name or 'it names'} is deleted, so nobody can give "
                       f"{_WHAT[kind]}. Pick another in the rule.", None, viewer, tenant)
    if group is None:
        if not n and cs is not None and pool:
            text += ": everybody who could worked on this set, or it is outside their sites"
        return _answer(text if n else f"{text}.", None, viewer, tenant, needs=("people",),
                       offer=False)
    grants = grants_here(tenant, [group.pk]).get(group.pk, [])
    other = made_for(group, tenant, viewer)
    if other and not grants and not n:
        # Right name, wrong tenant. Rights or people here would mix the two.
        return _answer(f"{text}: the group was made for {other} and has no rights in "
                       f"{tenant.name}. Pick a group of this tenant in the rule.",
                       None, viewer, tenant)
    empty = not get_user_model().objects.filter(groups=group, is_active=True).exists()
    lacks = not _holds(grants, approval.VERB[kind])
    reasons, needs = [], []
    if empty:
        reasons.append("nobody is in the group yet")
        needs.append("people")
    if lacks:
        needs.append("right")
        reasons.append(f"the group has no rights in {tenant.name}" if not grants else
                       "the group may not approve change sets" if kind == TECHNICAL else
                       "the group may not decide on change sets")
    if not reasons:
        needs.append("people")
        if not pool and not had:
            reasons.append(f"its members can't work in {tenant.name}")
        elif cs is not None and not n:
            reasons.append("everybody in it worked on this set" if pool <= approval.workers_of(cs)
                           else "the others worked on this set, or it is outside their sites")
    if not n:
        text += f": {' and '.join(reasons)}." if reasons else "."
    return _answer(text, group, viewer, tenant, needs=needs, kind=kind)


def _answer(text, group, viewer, tenant, *, needs=(), kind=None, offer=True) -> dict:
    """``fixes``: what this reader may do about it right there. ``ask``: who
    can, when they may not."""
    fixes, may = [], can_manage_deployment(viewer)
    if group is not None and offer and may:
        if "right" in needs and rbac.has_action(viewer, tenant, "objectpermission", "add"):
            # A group that may change nothing gets its rights first.
            fixes.append("allow" if proposal(tenant, kind, group) else "rights")
        if "people" in needs and rbac.has_action(viewer, tenant, "user", "change"):
            fixes.append("people")
    return {"text": text, "kind": str(kind) if kind else None,
            "group": {"id": group.pk, "name": group.name} if group else None,
            "fixes": fixes, "ask": "" if fixes or not needs or may else _who(viewer, tenant)}


def _who(viewer, tenant) -> str:
    """Who changes groups and rights, by the names the reader may see."""
    from auth_api.models import ObjectPermission

    held = ObjectPermission.objects.filter(
        enabled=True, tenants=None, actions__contains="change", object_types__contains="user")
    users = get_user_model().objects.filter(is_active=True).filter(
        Q(is_superuser=True) | Q(object_permissions__in=held)
        | Q(groups__object_permissions__in=held) | Q(profile__role="admin")).distinct()
    people = for_viewer(viewer, tenant)
    names = sorted(people.name(u) for u in users
                   if people.sees(u.pk) and can_manage_deployment(u))
    if not names:
        return "An administrator of the installation can change that."
    shown, rest = names[:NAMED], len(names) - NAMED
    if rest > 0:
        shown.append(f"{rest} other{'s' if rest != 1 else ''}")
    said = " or ".join([", ".join(shown[:-1]), shown[-1]] if len(shown) > 1 else shown)
    return f"{said} can change that."


def of_rule(rule, viewer) -> list[dict]:
    """What keeps ``rule`` from being met, per kind of approval."""
    out = []
    for kind in (TECHNICAL, BUSINESS):
        people = getattr(rule, kind)
        found = people and why(rule.tenant, kind, people, getattr(rule, f"{kind}_group"), viewer,
                               name=group_name(rule, kind))
        if found:
            out.append(found)
    return out


# ─── The ways out ────────────────────────────────────────────────────────────

def _page(viewset, request, action, **kwargs):
    """The viewset of a page, for this request: what it refuses is refused."""
    view = viewset()
    view.request, view.action, view.args, view.kwargs = request, action, (), kwargs
    view.format_kwarg = None
    view.check_permissions(request)
    return view


def _logged(request, tenant, action, obj, label, name, changes) -> None:
    """Accounts and grants are no audited models, so their pages log nothing
    for a single edit. Who lets whom approve is written down here."""
    from audit.context import current_request_id, current_via
    from audit.models import ChangeLogEntry

    ChangeLogEntry.objects.create(
        tenant=tenant, user=request.user, user_name=request.user.get_username(), action=action,
        object_type=obj._meta.label_lower, object_label=label, object_id=str(obj.pk),
        object_repr=name[:255], changes=changes, request_id=current_request_id(),
        via=current_via() or "system")


def allow(request, tenant, kind, group, seen: dict) -> None:
    """Let ``group`` give this approval, with the grant that was shown."""
    from audit.models import ChangeAction
    from auth_api.api import ObjectPermissionViewSet

    view = _page(ObjectPermissionViewSet, request, "create")
    if _holds(grants_here(tenant, [group.pk]).get(group.pk, []), approval.VERB[kind]):
        raise ValidationError(f"{group.name} may do that already.")
    grant = proposal(tenant, kind, group)
    if grant is None:
        raise ValidationError(f"{group.name} may change nothing in {tenant.name}. "
                              "Give it rights first.")
    if grant["says"] != seen:
        raise ValidationError("The rights of this group changed meanwhile. Look at it again.")
    grant.pop("says")
    ser = view.get_serializer(data={
        **grant, "description": "Made from an approval rule for change sets.",
        "tenant_ids": [str(tenant.pk)], "group_ids": [group.pk]})
    ser.is_valid(raise_exception=True)
    view.perform_create(ser)
    _logged(request, tenant, ChangeAction.CREATE, ser.instance, "Permission", grant["name"], {
        "actions": {"old": None, "new": grant["actions"]},
        "groups": {"old": None, "new": [group.name]}})


def candidates(request, tenant, group):
    """Who can be added to ``group``: the people of this tenant who are not in
    it. A superuser's account is a superuser's to change."""
    from auth_api.people_api import named_members

    qs = named_members(tenant, request.user).exclude(groups=group)
    if not request.user.is_superuser:
        qs = qs.exclude(is_superuser=True)
    return qs.order_by("first_name", "last_name", "username")


def add_people(request, tenant, group, ids) -> int:
    from audit.models import ChangeAction
    from auth_api.api import UserViewSet

    users = list(candidates(request, tenant, group).filter(pk__in=ids))
    if not ids or len(users) != len(set(ids)):
        raise ValidationError({"users": "Pick people of this tenant who are not in the group."})
    for u in users:
        view = _page(UserViewSet, request, "partial_update", pk=u.pk)
        obj = view.get_object()
        view._forbid_superuser_target(obj)
        before = sorted(obj.groups.values_list("name", flat=True))
        ser = view.get_serializer(obj, data={
            "group_ids": [*obj.groups.values_list("pk", flat=True), group.pk]}, partial=True)
        ser.is_valid(raise_exception=True)
        view.perform_update(ser)
        _logged(request, tenant, ChangeAction.UPDATE, obj, "User", obj.get_username(), {
            "groups": {"old": before, "new": sorted([*before, group.name])}})
    return len(users)
