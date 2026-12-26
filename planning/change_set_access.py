"""Who sees which change set, and which of its changes.

A change set has no site; its changes do (``object_site_id``). A grant on
change sets that is limited to sites reaches the caller's own sets and those
with a change at one of those sites. Inside a set a change is shown when the
caller may see its object, or added it; the rest are counted, not shown.
Whoever cannot see every change can neither add to the set nor put it live.
"""
from __future__ import annotations

from django.db.models import Count, Exists, OuterRef, Q
from rest_framework.exceptions import PermissionDenied

from auth_api import rbac
from auth_api.people_scope import current as people_now

from .access import plan_scope
from .models import (
    ChangeSet,
    ChangeSetApproval,
    ChangeSetEvent,
    ChangeSetState,
    PlannedChange,
    PlannedChangeKind,
)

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
    qs = change_set.changes()
    every = list(qs.select_related("created_by"))
    shown = _shown(request, tenant, qs, every, [change_set])
    return shown, len(every) - len(shown)


def _shown(request, tenant, qs, every, sets) -> list:
    """The rows of ``every``, the changes of ``sets`` that ``qs`` finds, that
    the caller may see."""
    from audit.api import scope_generic_links

    user = request.user
    if user.is_superuser:
        return every
    scope = plan_scope(user, tenant, "view", SLUG)
    merged = {cs.pk for cs in sets if cs.state == ChangeSetState.MERGED}
    made = {(pc.change_set_id, i) for pc in every for i in _made(pc)}
    live = {pc.pk for pc in every
            if pc.kind not in PlannedChangeKind.born()
            and (pc.change_set_id, str(pc.object_id)) not in made
            # What a merge deleted is judged by where it was: it is not there.
            and not (pc.kind == PlannedChangeKind.DELETE and pc.change_set_id in merged)}
    counted, rest = _numbered(qs.filter(pk__in=live))
    seen_live = set(scope_generic_links(request, rest).values_list("pk", flat=True))
    seen_live |= {pc.pk for pc in counted if _may_view_row(user, tenant, pc)}
    return [
        pc for pc in every
        if pc.created_by_id == user.pk
        or (scope is None or pc.object_site_id in scope)
        and (pc.pk in seen_live if pc.pk in live else may_view_new(user, tenant, pc))
    ]


#: A merged set that was undone since.
UNDONE = Q(state=ChangeSetState.MERGED, undone_at__isnull=False)


def listed(qs):
    """``qs`` without the undos that are done: an undo is listed while somebody
    has to do something with it, after that it is part of its set's page."""
    return qs.filter(Q(origin=None) | Q(state__in=ChangeSetState.live()))


def approved_by(asked):
    """The sets a person approved, either kind; ``asked`` is the filter by that
    person for a field name (``People.asked``)."""
    given = ChangeSetApproval.objects.filter(asked("user"), change_set=OuterRef("pk"))
    return Q(Exists(given)) | asked("approved_by")


def of_people(qs, request):
    """``?author=``, ``?approver=`` and ``?submitted_by=``: an id or ``me``."""
    params, people = request.query_params, people_now()

    def asked(param):
        return lambda field: people.asked(field, params[param], request.user)

    if params.get("author"):
        qs = qs.filter(asked("author")("created_by"))
    if params.get("submitted_by"):
        qs = qs.filter(asked("submitted_by")("submitted_by"))
    if params.get("approver"):
        qs = qs.filter(approved_by(asked("approver")))
    return qs


def person_counts(user, tenant, person_id) -> dict | None:
    """How a person's change sets went, of those ``user`` may see: per state,
    and how many were sent back or merged without approval. ``approved``: the
    sets they approved. None when ``user`` may see none at all."""
    if not rbac.has_action(user, tenant, SLUG, "view"):
        return None
    qs = listed(fence(rbac.restrict_queryset(
        ChangeSet.objects.filter(tenant=tenant), user, tenant, SLUG, "view"), user, tenant))
    events = ChangeSetEvent.objects.filter(change_set=OuterRef("pk"))
    Kind = ChangeSetEvent.Kind
    out = qs.filter(created_by=person_id).annotate(
        back=Exists(events.filter(kind=Kind.SENT_BACK)),
        without=Exists(events.filter(kind=Kind.MERGED_UNAPPROVED)),
    ).aggregate(
        **{s: Count("pk", filter=Q(state=s) & ~UNDONE) for s in ChangeSetState.values},
        undone=Count("pk", filter=UNDONE),
        sent_back=Count("pk", filter=Q(back=True)),
        unapproved=Count("pk", filter=Q(without=True)))
    out["approved_by_them"] = qs.filter(
        approved_by(lambda field: Q(**{field: person_id}))).count()
    return out


def sites_of_sets(request, tenant, sets) -> dict:
    """``{set id: the names of the sites its changes are at}``, from the
    changes the caller may see and the sites they may see."""
    from api.models import Site

    qs = PlannedChange.in_sets.filter(change_set__in=sets)
    rows = _shown(request, tenant, qs, list(qs.defer("payload", "display")), sets)
    seen = dict(rbac.restrict_queryset(
        Site.objects.filter(tenant=tenant, pk__in={
            i for pc in rows for i in (pc.object_site_id, pc.far_site_id) if i}),
        request.user, tenant, "site", "view").values_list("pk", "name"))
    out: dict = {}
    for pc in rows:
        here = out.setdefault(pc.change_set_id, set())
        here |= {seen[i] for i in (pc.object_site_id, pc.far_site_id) if i in seen}
        if pc.object_type == "api.site" and pc.object_id not in seen:
            here.add(pc.title)
    return {pk: sorted(names, key=str.lower) for pk, names in out.items()}


def marks(request, tenant, sets) -> dict:
    """``{"api.device:<id>": [{id, name, kind}]}``: the live objects that a
    change in one of ``sets`` edits or deletes, for the mark on their pages."""
    from audit.api import scope_generic_links

    user = request.user
    qs = (PlannedChange.in_sets.filter(change_set__in=sets)
          .exclude(made__has_key="kept")  # an undo leaves it as it is
          .exclude(kind__in=PlannedChangeKind.born()).select_related("change_set")
          # Not the whole set: its stored review can be large, and every change of it
          # would carry a copy.
          .only("kind", "object_type", "object_id", "object_site_id", "created_by_id",
                "made", "change_set__name"))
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


def may_view_new(user, tenant, pc) -> bool:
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
