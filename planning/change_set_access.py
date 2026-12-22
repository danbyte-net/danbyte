"""Who sees which change set, and which of its changes.

A change set has no site; its changes do (``object_site_id``). A grant on
change sets that is limited to sites reaches the caller's own sets and those
with a change at one of those sites. Inside a set a change is shown when the
caller may see its object, or added it; the rest are counted, not shown.
Whoever cannot see every change can neither add to the set nor put it live.
"""
from __future__ import annotations

from django.db.models import Exists, OuterRef, Q
from rest_framework.exceptions import PermissionDenied

from auth_api import rbac

from .access import plan_scope
from .models import ChangeSetState, PlannedChange, PlannedChangeKind

SLUG = "changeset"


def fence(qs, user, tenant, action: str = "view"):
    """``qs`` of change sets cut to those a site-limited grant reaches."""
    scope = plan_scope(user, tenant, action, SLUG)
    if scope is None:
        return qs
    here = PlannedChange.in_sets.filter(
        change_set=OuterRef("pk"), object_site_id__in=list(scope))
    return qs.filter(Q(created_by=user) | Exists(here))


def visible_changes(request, tenant, change_set):
    """``(changes, hidden)``: what the caller may see of a set, in order, and
    how many more it holds."""
    from audit.api import scope_generic_links

    user = request.user
    qs = change_set.changes()
    every = list(qs.select_related("created_by"))
    if user.is_superuser:
        return every, 0
    scope = plan_scope(user, tenant, "view", SLUG)
    made = {i for pc in every for i in _made(pc)}
    live = [pc.pk for pc in every
            if pc.kind not in PlannedChangeKind.born() and str(pc.object_id) not in made
            # What a merge deleted is judged by where it was: it is not there.
            and not (pc.kind == PlannedChangeKind.DELETE
                     and change_set.state == ChangeSetState.MERGED)]
    counted, rest = _numbered(qs.filter(pk__in=live))
    seen_live = set(scope_generic_links(request, rest).values_list("pk", flat=True))
    seen_live |= {pc.pk for pc in counted if _may_view_row(user, tenant, pc)}
    shown = [
        pc for pc in every
        if pc.created_by_id == user.pk
        or (scope is None or pc.object_site_id in scope)
        and (pc.pk in seen_live if pc.pk in set(live) else _may_view_new(user, tenant, pc))
    ]
    return shown, len(every) - len(shown)


def marks(request, tenant, sets) -> dict:
    """``{"api.device:<id>": [{id, name, kind}]}``: the live objects that a
    change in one of ``sets`` edits or deletes, for the mark on their pages."""
    from audit.api import scope_generic_links

    user = request.user
    qs = (PlannedChange.in_sets.filter(change_set__in=sets)
          .exclude(made__has_key="kept")  # an undo leaves it as it is
          .exclude(kind__in=PlannedChangeKind.born()).select_related("change_set"))
    scope = plan_scope(user, tenant, "view", SLUG)
    if scope is not None:
        qs = qs.filter(Q(object_site_id__in=list(scope)) | Q(created_by=user))
    out: dict[str, list] = {}
    counted, rest = _numbered(qs)
    for pc in [*scope_generic_links(request, rest),
               *(pc for pc in counted if _may_view_row(user, tenant, pc))]:
        out.setdefault(f"{pc.object_type}:{_pk(pc)}", []).append({
            "id": str(pc.change_set_id), "name": pc.change_set.name, "kind": pc.kind})
    return out


def _numbered(qs):
    """``(changes, the rest)``: those on types with numbers for ids, which the
    generic object check cannot join on."""
    from .change_sets import COLLECTABLE, counts_ids
    from .planned_changes import model_for_label

    labels = [label for label in COLLECTABLE if counts_ids(model_for_label(label))]
    return list(qs.filter(object_type__in=labels)), qs.exclude(object_type__in=labels)


def _pk(pc):
    from .change_sets import pk_in
    from .planned_changes import model_for_label

    return pk_in(model_for_label(pc.object_type), pc.object_id)


def _may_view_row(user, tenant, pc) -> bool:
    from .planned_changes import model_for_label

    model = model_for_label(pc.object_type)
    rows = model._default_manager.filter(Q(tenant=tenant) | Q(tenant=None), pk=_pk(pc))
    return rbac.restrict_queryset(
        rows, user, tenant, model._meta.model_name, "view").exists()


def _made(pc):
    from .change_sets import made_ids

    return made_ids(pc)


def _may_view_new(user, tenant, pc) -> bool:
    slug = pc.object_type.split(".")[-1]
    if not rbac.has_action(user, tenant, slug, "view"):
        return False
    sites = rbac.site_scope(user, tenant, slug, "view")
    return sites is None or pc.object_site_id in sites


def require_all(request, tenant, change_set) -> None:
    """Refuse work on a set that holds changes the caller can't see: what it
    answers would tell them."""
    _shown, hidden = visible_changes(request, tenant, change_set)
    if hidden:
        raise PermissionDenied(
            f"{change_set.name} holds {hidden} change{'s' if hidden != 1 else ''} "
            "you can't see, so you can't work on it.")
