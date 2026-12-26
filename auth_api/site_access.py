"""Local IT per site: one group a site, and optionally a Head office group.

The question "Who manages your sites?" in first-time setup, **Set up local IT**
on the Sites page and **Create a local IT group** on the Add site form all post
here (docs/access/local-it.md). ``preview`` answers with what would happen.

* A site's group gets the site editor role (:func:`auth_api.api.assemble_site_role`),
  with ``see: "own"`` as its strict variant. Nothing else writes those grants.
* Head office is an ordinary group with the built-in Read-only grant, limited
  to this tenant, that starts on the built-in Sites dashboard.
* A group made here is found by its :class:`SiteAccessGroup` row, never by its
  name; it is then left exactly as it is.
* Site separation is not touched: the grants' own site limit is what keeps a
  group to its site.
* Nobody is added to a group. A directory or SSO group may be mapped to each
  group in the same request (``auth_api.site_access_directory``); sign-in then
  fills it.
"""
from __future__ import annotations

import uuid
from dataclasses import dataclass

from django.contrib.auth.models import Group
from django.db import IntegrityError, transaction
from drf_spectacular.types import OpenApiTypes
from drf_spectacular.utils import OpenApiResponse, extend_schema
from rest_framework.decorators import api_view, permission_classes
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response

from .models import GroupProfile, GroupStartDashboard, SiteAccessGroup

HEAD_OFFICE = "Head office"
SEE = ("all", "own")
#: The key of the tenant's choice in ``TenantSettings.onboarding_state``.
CHOICE = "site_access"
FIELDS = ("mode", "sites", "see", "head_office", "remember", "new_site", "preview",
          "directory")
MAX_NAME = Group._meta.get_field("name").max_length


def may_set_up(user, tenant) -> bool:
    """Who may make these groups: whoever may make one by hand. Groups are
    deployment-wide, so a tenant's own administrator may not."""
    from . import rbac
    from .permissions import can_manage_deployment

    return (tenant is not None and can_manage_deployment(user)
            and rbac.has_action(user, tenant, "group", "add"))


def choice_of(state) -> str | None:
    """What local IT may see (``SEE``) in a tenant that chose local IT, from
    its ``onboarding_state``; None when it did not."""
    raw = state.get(CHOICE) if isinstance(state, dict) else None
    return raw if raw in SEE else None


def memberless(tenant) -> bool:
    """Whether a group made here for ``tenant`` still has nobody in it."""
    return SiteAccessGroup.objects.filter(tenant=tenant, group__user__isnull=True).exists()


def _viewable_sites(user, tenant):
    from api.models import Site

    from .rbac import restrict_queryset

    return restrict_queryset(
        Site.objects.filter(tenant=tenant), user, tenant, "site", "view"
    ).order_by("name")


# ─── The plan ────────────────────────────────────────────────────────────────

@dataclass
class _Row:
    site: object | None  # None: Head office
    name: str
    group: Group | None  # None: to be created
    sees: str
    edits: bool
    notes: list[str]

    def payload(self) -> dict:
        return {
            "kind": "site" if self.site else "head_office",
            "site": {"id": str(self.site.pk), "name": self.site.name} if self.site else None,
            "group_id": self.group.pk if self.group else None,
            "name": self.name,
            "sees": self.sees,
            "edits": self.edits,
            "notes": self.notes,
        }


def _reach(group, tenant, site) -> tuple[str, bool]:
    """What an existing group's grants do today: whether it sees every site
    and whether it edits ``site``."""
    from .object_types import grant_covers

    sees, edits = "own", False
    for p in group.object_permissions.all():
        tenants = {t.pk for t in p.tenants.all()}
        if not p.enabled or p.constraints or (tenants and tenant.pk not in tenants):
            continue
        sites = {s.pk for s in p.sites.all()}
        if not sites and "view" in p.actions and grant_covers(p.object_types, "site"):
            sees = "all"
        if site is not None and (not sites or site.pk in sites) and "change" in p.actions \
                and grant_covers(p.object_types, "device"):
            edits = True
    return sees, edits


def _free_name(base: str, tenant, taken: set[str]) -> str:
    """``base`` while no group has it, else with the tenant's name, else with
    a number. ``taken`` holds lowercase names and gains the one returned."""
    def fit(suffix):
        return base[: MAX_NAME - len(suffix)].rstrip() + suffix

    tail = f" ({tenant.name})"[:MAX_NAME // 2]
    names = [base[:MAX_NAME], fit(tail)]
    n = 2
    while names[0].lower() in taken:
        names.pop(0)
        if not names:
            names.append(fit(f"{tail} {n}"))
            n += 1
    taken.add(names[0].lower())
    return names[0]


def _plan(tenant, sites, see, head_office) -> list[_Row]:
    """The group of each site, then Head office: found or to be created."""
    made = {
        row.site_id: row.group
        for row in SiteAccessGroup.objects.filter(tenant=tenant).select_related("group")
        .prefetch_related("group__object_permissions__tenants",
                          "group__object_permissions__sites")
    }
    taken = {n.lower() for n in Group.objects.values_list("name", flat=True)}
    rows = []
    for site in [*sites, *([None] if head_office else [])]:
        want = see if site else "all"
        group = made.get(site.pk if site else None)
        notes = []
        if group is not None:
            name = group.name
            sees, edits = _reach(group, tenant, site)
        else:
            base = f"{site.name} IT" if site else HEAD_OFFICE
            name = _free_name(base, tenant, taken)
            sees, edits = want, site is not None
            if name != base[:MAX_NAME]:
                notes.append(f"“{base}” is taken.")
        rows.append(_Row(site, name, group, sees, edits, notes))
    return rows


def _choice_change(old: str | None, new: str | None) -> list[str]:
    """What changes for sites added later, in words."""
    if old == new:
        return []
    if new is None:
        return ["New sites get no group by default."]
    if old is None:
        return ["New sites get a group by default."]
    return ["Groups of new sites see all sites." if new == "all"
            else "Groups of new sites see only their own site."]


def _create(tenant, row: _Row) -> None:
    from .api import assemble_site_role
    row.group = Group.objects.create(name=row.name)
    if row.site is None:
        description = "Head office: edits every site."
    elif row.sees == "all":
        description = "Local IT: edits its own site, views all sites."
    else:
        description = "Local IT: edits and views its own site."
    GroupProfile.objects.create(group=row.group, description=description)
    SiteAccessGroup.objects.create(group=row.group, tenant=tenant, site=row.site)
    if row.site is not None:
        assemble_site_role(tenant, "editor", [row.site], group_ids=[row.group.pk],
                           silo=row.sees == "own", name=row.name)
        return
    # The site editor role without a site limit: every site, also the ones
    # added later. Users, groups, permissions and the sites themselves stay
    # with administrators.
    assemble_site_role(tenant, "editor", [], group_ids=[row.group.pk], name=row.name)
    GroupStartDashboard.objects.create(group=row.group, tenant=tenant, built_in="sites")


# ─── The endpoint ────────────────────────────────────────────────────────────

def _clean(data, user, tenant) -> tuple[dict, dict]:
    """The request's values, or its field errors."""
    from api.models import Site

    errors = {k: ["Unknown field."] for k in data if k not in FIELDS}
    mode, see = data.get("mode", "local"), data.get("see", "all")
    if mode not in ("one", "local"):
        errors["mode"] = ["one or local."]
    if see not in SEE:
        errors["see"] = ["all or own."]
    flags = {}
    for key, default in (("head_office", False), ("remember", True), ("preview", False)):
        flags[key] = data.get(key, default)
        if not isinstance(flags[key], bool):
            errors[key] = ["true or false."]

    raw, sites = data.get("sites", []), []
    if raw == "all":
        sites = list(_viewable_sites(user, tenant))
    elif not isinstance(raw, list):
        errors["sites"] = ["A list of site ids, or all."]
    else:
        try:
            ids = {uuid.UUID(str(v)) for v in raw}
        except ValueError:
            ids = None
        if ids:
            sites = list(_viewable_sites(user, tenant).filter(pk__in=ids))
        if ids is None or len(sites) != len(ids):
            errors["sites"] = ["Not a site in this tenant."]

    # The Add site form asks before its site exists.
    new_site = data.get("new_site", "")
    if not isinstance(new_site, str) or (new_site and flags["preview"] is not True):
        errors["new_site"] = ["A name, with preview only."]
    elif new_site.strip():
        sites.append(Site(tenant=tenant, name=new_site.strip()[:255]))

    from .site_access_directory import HEAD_OFFICE, clean_setup

    keys = {str(s.pk) for s in sites} | ({HEAD_OFFICE} if flags["head_office"] else set())
    directory, problems = clean_setup(data.get("directory"), user, tenant, keys)
    if problems:
        errors["directory"] = problems
    return {"mode": mode, "see": see, "sites": sites, "directory": directory, **flags}, errors


def _run(tenant, want: dict) -> dict:
    from core.models import TenantSettings

    from . import site_access_directory as directory

    local = want["mode"] == "local"
    new = want["see"] if local else None
    if want["preview"]:
        state = TenantSettings.objects.filter(tenant=tenant).values_list(
            "onboarding_state", flat=True).first()
    else:
        # The lock makes a second run wait, then find the first one's groups.
        TenantSettings.objects.get_or_create(tenant=tenant)
        settings = TenantSettings.objects.select_for_update().get(tenant=tenant)
        state = settings.onboarding_state
    changes = _choice_change(choice_of(state), new) if want["remember"] else []
    rows = _plan(tenant, want["sites"], want["see"], want["head_office"]) if local else []
    out = [{"action": "reuse" if r.group else "create", **r.payload()} for r in rows]
    mapped = directory.plan_setup(want["directory"], rows)
    if want["directory"]:
        for shown, d in zip(out, mapped, strict=True):
            shown["directory"] = d
    if not want["preview"]:
        for row, shown in zip(rows, out, strict=True):
            if row.group is None:
                _create(tenant, row)
                shown["group_id"] = row.group.pk
        directory.apply_setup(want["directory"], rows, mapped)
        if changes:
            state = dict(state) if isinstance(state, dict) else {}
            state[CHOICE] = new
            settings.onboarding_state = state
            settings.save()  # not update(): the change log records it
    return {"preview": want["preview"], "groups": out, "changes": changes}


def _state(user, tenant) -> dict:
    from core.models import TenantSettings

    made = {r.site_id: {"id": r.group_id, "name": r.group.name}
            for r in SiteAccessGroup.objects.filter(tenant=tenant).select_related("group")}
    return {
        "see": choice_of(TenantSettings.objects.filter(tenant=tenant).values_list(
            "onboarding_state", flat=True).first()),
        "head_office": made.get(None),
        "sites": [{"id": str(pk), "name": name, "group": made.get(pk)}
                  for pk, name in _viewable_sites(user, tenant).values_list("pk", "name")],
    }


@extend_schema(
    methods=["GET"],
    summary="Local IT: the tenant's choice and the group of each site",
    tags=["rbac"],
    request=None,
    responses=OpenApiResponse(
        response=OpenApiTypes.OBJECT,
        description="`{see, head_office, sites: [{id, name, group}]}`. `see`: `all` or "
        "`own` in a tenant that chose local IT, else null. A group is `{id, name}` or null. "
        "Deployment administrators who may add groups only.",
    ),
)
@extend_schema(
    methods=["POST"],
    summary="Local IT: make a group for each site, or preview it",
    tags=["rbac"],
    request=OpenApiTypes.OBJECT,
    responses=OpenApiResponse(
        response=OpenApiTypes.OBJECT,
        description="`{preview, groups: [{action, kind, site, group_id, name, sees, edits, "
        "notes, directory}], changes}`. `action`: `create` or `reuse`. `directory` (when "
        "the request has one): `{value, action, taken_by}`, action `create`, `reuse` or "
        "`taken`. 400 with field errors; 409 when another group took a name meanwhile - "
        "nothing is saved then.",
    ),
)
@api_view(["GET", "POST"])
@permission_classes([IsAuthenticated])
def site_access(request):
    """``{mode: "local", sites: [ids] | "all", see: "all" | "own", head_office,
    remember, preview, directory: {source, groups: {site id | "head_office":
    value}}}``. ``mode: "one"`` makes nothing and forgets the choice;
    ``remember: false`` leaves the choice alone."""
    from api.views import _get_active_tenant

    tenant = _get_active_tenant(request)
    if tenant is None:
        return Response({"detail": "No active tenant."}, status=400)
    if not may_set_up(request.user, tenant):
        return Response({"detail": "Making groups takes deployment admin rights."}, status=403)
    if request.method == "GET":
        return Response(_state(request.user, tenant))
    if not isinstance(request.data, dict):
        return Response({"detail": "Send a JSON object."}, status=400)
    want, errors = _clean(request.data, request.user, tenant)
    if errors:
        return Response(errors, status=400)
    from .site_access_directory import Refused

    try:
        with transaction.atomic():
            return Response(_run(tenant, want))
    except Refused as e:
        return Response(e.errors, status=400)
    except IntegrityError:
        return Response({"detail": "The groups changed meanwhile. Try again."}, status=409)
