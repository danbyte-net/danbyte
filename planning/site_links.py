"""Links between sites: a cable one site proposes and the other accepts
(docs/features/planning.md#links-between-sites).

A site editor writes only their own sites, so a cable whose far end is at
another site is out of their reach. Here it becomes a planned create of a
cable that waits for the far site:

* **Propose**: the caller may change every port of one end (the near end,
  at one site) and may add planned changes there. The other end is at one
  other site. Nothing is written to either end; the cable's write payload
  is stored on a :class:`~planning.models.PlannedChange` with
  ``object_site_id`` = the near site and ``far_site_id`` = the far site.
* **Accept**: re-checked in full at that moment. The accepter may change
  every port of the far end and change planned changes at the far site; the
  near end is still covered, by the accepter or by the proposer's own rights
  *now*; both ends are still at their sites, free and compatible (the
  cable's own serializer runs again). Then the cable is written.
* **Reject**: whoever may accept, with a reason. The near side withdraws
  with the ordinary cancel.

The right to an end is *change on its ports*: a port is site-bound, so a
site-limited grant reaches exactly the ports of its sites. Neither side can
write the other's end alone; the cable exists only with both consents.
"""
from __future__ import annotations

from django.db import transaction
from django.utils import timezone
from rest_framework.exceptions import PermissionDenied, ValidationError

from auth_api import rbac
from auth_api.people_scope import current as people_now
from core.json_body import text_of

from .models import PlannedChange, PlannedChangeKind, PlannedChangeState

LINK_TYPE = "api.cable"

#: What a proposal may carry: the cable's own write fields.
PAYLOAD_KEYS = (
    "a", "b", "label", "cable_type_id", "type", "status_id", "length", "length_unit",
    "color", "fiber_count", "outer_diameter_mm", "min_bend_mm",
    "description", "tag_ids", "custom_fields",
)

WAITS = "Waits for {site} to accept."


def is_link(pc) -> bool:
    return pc.far_site_id is not None


def _cable_serializer(payload, request):
    from api.serializers import CableSerializer

    return CableSerializer(data=payload, context={"request": request})


def _points(payload, request):
    """``(a, b)``: each end's ``[(kind, port)]``, validated by the cable's own
    serializer (ports exist, in the tenant, free, compatible)."""
    ser = _cable_serializer(payload, request)
    ser.is_valid(raise_exception=True)
    return ser, ser.validated_data["_a"], ser.validated_data["_b"]


def port_site_id(kind, port):
    if kind == "power_feed":
        return port.power_panel.site_id
    if kind == "circuit_termination":
        return port.site_id
    return port.device.site_id


def port_name(kind, port) -> str:
    if kind == "power_feed":
        return f"{port.power_panel.name}:{port.name}"
    if kind == "circuit_termination":
        return f"{port.circuit.cid} side {port.term_side}"
    return f"{port.device.name}:{port.name}"


def end_site(points):
    """The one site every port of an end is at, else None."""
    sites = {port_site_id(k, p) for k, p in points}
    if len(sites) != 1:
        return None
    return next(iter(sites))


def can_write_end(user, tenant, points) -> bool:
    """``user`` may change every port of the end, now."""
    if user is None or not getattr(user, "is_active", False):
        return False
    return all(
        rbac.can_act_on(user, tenant, type(p)._meta.model_name, "change", p)
        for _k, p in points
    )


def _plan_reach(user, tenant, site_id, action) -> bool:
    from . import access

    if not rbac.has_action(user, tenant, "plannedchange", action):
        return False
    scope = access.plan_scope(user, tenant, action)
    return scope is None or site_id in scope


def _member(user, tenant) -> bool:
    if user is None or not user.is_active:
        return False
    if user.is_superuser:
        return True
    profile = getattr(user, "profile", None)
    return profile is not None and profile.tenants.filter(pk=tenant.pk).exists()


def _display(a, b, payload):
    from api.models import Cable

    from .diffing import describe_create

    rows = [
        {"field": "a", "label": "A side", "from": "",
         "to": ", ".join(port_name(k, p) for k, p in a)},
        {"field": "b", "label": "B side", "from": "",
         "to": ", ".join(port_name(k, p) for k, p in b)},
    ]
    rest = {k: v for k, v in payload.items() if k not in ("a", "b")}
    return rows + describe_create(Cable, rest)


# ─── Propose ─────────────────────────────────────────────────────────────────

def _check_visible(request, tenant, payload):
    """Every port named is one the caller may view, before the cable's own
    validation says anything about it (cabled, compatible)."""
    from api.serializers import CableSerializer

    resolver = CableSerializer()
    for side in ("a", "b"):
        items = payload.get(side)
        if not isinstance(items, list):
            raise ValidationError({side: "Expected a list of ports."})
        for _kind, port in resolver._resolve(items, side):
            if not rbac.can_act_on(request.user, tenant, type(port)._meta.model_name,
                                   "view", port):
                raise ValidationError({side: "Unknown port."})


def propose(request, tenant, data) -> PlannedChange:
    """Stage a cable between two sites. ``data``: the cable's write fields
    plus ``title``, ``planned_for``, ``note``, ``responsible``, ``task``."""
    from api.models import Cable, Site

    from .diffing import strip_secrets

    user = request.user
    payload = {k: data[k] for k in PAYLOAD_KEYS if k in data}
    if not payload.get("a") or not payload.get("b"):
        raise ValidationError({"a": "Both ends need at least one port."})
    _check_visible(request, tenant, payload)
    _ser, a, b = _points(payload, request)

    sa, sb = end_site(a), end_site(b)
    if sa is None or sb is None:
        side = "a" if sa is None else "b"
        raise ValidationError({side: "All ports of one end must be at one site."})
    if sa == sb:
        raise ValidationError(
            {"b": "Both ends are at one site. A link joins two sites."}
        )
    if can_write_end(user, tenant, a):
        near, far = sa, sb
    elif can_write_end(user, tenant, b):
        near, far = sb, sa
    else:
        raise PermissionDenied("You may change neither end's ports.")
    if not _plan_reach(user, tenant, near, "add"):
        raise PermissionDenied("You can plan changes only at your sites.")
    sites = {s.pk: s for s in Site.objects.filter(pk__in=[near, far], tenant=tenant)}
    if near not in sites or far not in sites:
        raise ValidationError({"b": "Pick ports in the current tenant."})

    payload = strip_secrets(Cable, payload)
    title = text_of(data, "title") or (
        f"Link {sites[near].name} to {sites[far].name}"
    )
    with transaction.atomic():
        pc = PlannedChange.objects.create(
            tenant=tenant,
            task=data.get("task"),
            title=title[:120],
            responsible=data.get("responsible"),
            planned_for=data.get("planned_for"),
            note=(data.get("note") or "")[:255],
            kind=PlannedChangeKind.CREATE,
            object_type=LINK_TYPE,
            object_site_id=near,
            far_site_id=far,
            payload=payload,
            before={},
            display=_display(a, b, payload),
            created_by=user,
        )
    return pc


# ─── Accept / reject ─────────────────────────────────────────────────────────

def _open_link(pc):
    if not is_link(pc):
        raise ValidationError("This change is not a link between sites.")
    if pc.state != PlannedChangeState.PLANNED:
        raise ValidationError("This link is no longer open.")


def accept_problem(pc, request) -> str:
    """Why ``request.user`` can't accept ``pc`` now, or "" when they can.
    Writes nothing."""
    try:
        _check_accept(pc, request)
    except (ValidationError, PermissionDenied) as e:
        from .viewsets import _first_error

        return _first_error(e.detail)
    return ""


def _check_accept(pc, request):
    """Every check of an accept, fail closed. Returns ``(serializer, a, b)``."""
    _open_link(pc)
    user, tenant = request.user, pc.tenant
    if not _plan_reach(user, tenant, pc.far_site_id, "change"):
        raise PermissionDenied(
            "Only the other site or head office can accept this link."
        )
    ser, a, b = _points(pc.payload, request)
    sa, sb = end_site(a), end_site(b)
    if {sa, sb} != {pc.object_site_id, pc.far_site_id}:
        raise ValidationError("A port moved to another site since this was proposed.")
    near_pts, far_pts = (a, b) if sa == pc.object_site_id else (b, a)
    if not can_write_end(user, tenant, far_pts):
        raise PermissionDenied("You may not change the ports at this end.")
    if not can_write_end(user, tenant, near_pts):
        # The proposer's consent stands only while they still hold it.
        proposer = pc.created_by
        if not (
            _member(proposer, tenant)
            and can_write_end(proposer, tenant, near_pts)
            and _plan_reach(proposer, tenant, pc.object_site_id, "add")
        ):
            raise PermissionDenied(
                "The proposer may no longer change their end. Propose it again."
            )
    return ser, a, b


def accept(pc, request) -> PlannedChange:
    """Write the cable. Re-checks everything (``_check_accept``) inside the
    transaction that writes it."""
    from api.models import Cable

    from .planned_changes import _journal, _save_scoped

    with transaction.atomic():
        pc = PlannedChange.objects.select_for_update().get(pk=pc.pk)
        ser, _a, _b = _check_accept(pc, request)
        cable = _save_scoped(ser, Cable, pc.tenant)
        pc.object_id = cable.pk
        pc.created_object_id = cable.pk
        pc.state = PlannedChangeState.APPLIED
        pc.applied_at = timezone.now()
        pc.applied_by = request.user
        pc.save(update_fields=[
            "object_id", "created_object_id", "state", "applied_at",
            "applied_by", "updated_at",
        ])
        _journal(pc, request, cable, created=True)
    _tell(told_accepted, pc, request.user)
    return pc


def reject(pc, request, reason: str) -> PlannedChange:
    """Turn the link down, with a reason. Same reach as accepting."""
    reason = (reason or "").strip()
    if not reason:
        raise ValidationError({"reason": "Say why."})
    with transaction.atomic():
        pc = PlannedChange.objects.select_for_update().get(pk=pc.pk)
        _open_link(pc)
        if not _plan_reach(request.user, pc.tenant, pc.far_site_id, "change"):
            raise PermissionDenied(
                "Only the other site or head office can reject this link."
            )
        pc.state = PlannedChangeState.CANCELLED
        pc.rejected_by = request.user
        pc.reject_reason = reason[:255]
        pc.save(update_fields=["state", "rejected_by", "reject_reason", "updated_at"])
    _tell(told_rejected, pc, request.user)
    return pc


def link_info(pc, user) -> dict | None:
    """What a reader needs to act on a link: both sites, and whether they
    may accept or withdraw it."""
    if not is_link(pc):
        return None
    from api.models import Site

    names = dict(
        Site.objects.filter(pk__in=[pc.object_site_id, pc.far_site_id])
        .values_list("pk", "name")
    )
    open_ = pc.state == PlannedChangeState.PLANNED
    return {
        "near_site": {"id": str(pc.object_site_id), "name": names.get(pc.object_site_id, "")},
        "far_site": {"id": str(pc.far_site_id), "name": names.get(pc.far_site_id, "")},
        "can_accept": open_ and _plan_reach(user, pc.tenant, pc.far_site_id, "change"),
        "can_withdraw": open_ and _plan_reach(user, pc.tenant, pc.object_site_id, "change"),
        "rejected_by": people_now().username(pc.rejected_by),
        "reject_reason": pc.reject_reason,
    }


# ─── Telling ─────────────────────────────────────────────────────────────────

LINK_URL = "/planning"


def _tell(func, pc, actor):
    """After the write commits: the job reads the row fresh."""
    from .notifications import enqueue

    args = (str(pc.pk), actor.pk if actor else None)
    transaction.on_commit(lambda: enqueue(func, *args))


def _far_people(pc) -> list:
    """Who may accept: grants limited to the far site that change planned
    changes there and change ports. Head office is not paged for every
    link; it sees them on the Planned page."""
    from django.contrib.auth import get_user_model
    from django.db.models import Q

    from auth_api.models import ObjectPermission
    from auth_api.object_types import grant_covers
    from auth_api.people_api import member_q

    user_ids, group_ids = set(), set()
    perms = (ObjectPermission.objects.filter(enabled=True, sites=pc.far_site_id)
             .filter(Q(tenants=None) | Q(tenants=pc.tenant))
             .prefetch_related("users", "groups").distinct())
    for p in perms:
        if "change" in (p.actions or []) and grant_covers(p.object_types, "plannedchange"):
            user_ids |= {u.pk for u in p.users.all()}
            group_ids |= {g.pk for g in p.groups.all()}
    if not user_ids and not group_ids:
        return []
    return list(get_user_model().objects.filter(is_active=True).filter(
        Q(pk__in=user_ids) | Q(groups__in=group_ids)).filter(
        Q(is_superuser=True) | member_q(pc.tenant)).distinct().order_by("pk"))


def _load(change_id):
    return (PlannedChange.objects.filter(pk=change_id)
            .select_related("tenant", "created_by", "rejected_by").first())


def _push(users, pc, *, kind, title, body, actor):
    from core.models import Notification

    from .notifications import _change_eligible

    users = [u for u in users if (actor is None or u.pk != actor.pk)
             and _change_eligible(u, pc)]
    if users:
        Notification.push(users, kind=kind, title=title, body=body, url=LINK_URL,
                          tenant=pc.tenant, actor=actor)


def _actor(actor_id):
    from django.contrib.auth import get_user_model

    return get_user_model().objects.filter(pk=actor_id).first() if actor_id else None


def _site_name(site_id) -> str:
    from api.models import Site

    return Site.objects.filter(pk=site_id).values_list("name", flat=True).first() or ""


def told_proposed(change_id, actor_id) -> None:
    """The far site's people: a link waits for them. Fresh reads, and only
    people who may view the change are told."""
    pc = _load(change_id)
    if pc is None or not is_link(pc) or pc.state != PlannedChangeState.PLANNED:
        return
    actor = _actor(actor_id)
    _push(_far_people(pc), pc, kind="link_proposed",
          title=f"Link from {_site_name(pc.object_site_id)} waits for you",
          body=pc.label, actor=actor)


def told_accepted(change_id, actor_id) -> None:
    pc = _load(change_id)
    if pc is None or pc.state != PlannedChangeState.APPLIED or pc.created_by is None:
        return
    _push([pc.created_by], pc, kind="link_accepted",
          title=f"{_site_name(pc.far_site_id)} accepted your link",
          body=pc.label, actor=_actor(actor_id))


def told_rejected(change_id, actor_id) -> None:
    pc = _load(change_id)
    if pc is None or pc.state != PlannedChangeState.CANCELLED or pc.created_by is None:
        return
    _push([pc.created_by], pc, kind="link_rejected",
          title=f"{_site_name(pc.far_site_id)} rejected your link",
          body=f"{pc.label}: {pc.reject_reason}", actor=_actor(actor_id))
