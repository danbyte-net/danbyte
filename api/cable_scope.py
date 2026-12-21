"""RBAC scoping for cables, whose locality is derived from both endpoints."""

from __future__ import annotations

from django.core.exceptions import FieldError
from django.db.models import Exists, OuterRef, Q

from auth_api import rbac

from .models import Cable, CableTermination


_DEVICE_POINTS = (
    "interface",
    "front_port",
    "rear_port",
    "console_port",
    "console_server_port",
    "power_port",
    "power_outlet",
    "aux_port",
)


def _constraint_q(value) -> Q:
    if not value:
        return Q()
    if isinstance(value, dict):
        return Q(**value)
    if isinstance(value, list):
        out = Q(pk__in=[])
        for item in value:
            if isinstance(item, dict):
                out |= Q(**item)
        return out
    return Q(pk__in=[])


def _allowed_termination_q(site_ids: set, *, include_shared: bool) -> Q:
    out = Q(pk__in=[])
    for field in _DEVICE_POINTS:
        site_q = Q(**{f"{field}__device__site_id__in": site_ids})
        if include_shared:
            site_q |= Q(**{f"{field}__device__site_id__isnull": True})
        out |= Q(**{f"{field}__isnull": False}) & site_q

    feed_site_q = Q(power_feed__power_panel__site_id__in=site_ids)
    if include_shared:
        feed_site_q |= Q(power_feed__power_panel__site_id__isnull=True)
    out |= Q(power_feed__isnull=False) & feed_site_q

    # A circuit end carries its own site (or none, when it lands on a provider
    # network) - that site is the locality of this end, same as a device's.
    circuit_site_q = Q(circuit_termination__site_id__in=site_ids)
    if include_shared:
        circuit_site_q |= Q(circuit_termination__site_id__isnull=True)
    return out | (Q(circuit_termination__isnull=False) & circuit_site_q)


def _cable_fits(q) -> bool:
    try:
        Cable.objects.filter(q)
        return True
    except FieldError:
        return False


def cable_row_q(user, tenant, action: str):
    """Per-row access for ``(cable, action)``: ``None`` (not granted),
    ``True`` (every cable) or a ``Q`` for one row - each grant's
    constraints AND, for a grant limited to sites, every end inside its
    sites (shared ends count for *view* only). OR'd across grants. The
    cable twin of ``rbac.row_filter``, which hands cables here."""
    if getattr(user, "is_superuser", False):
        return True
    perms = rbac._granting_perms(user, tenant, "cable", action)
    if not perms:
        return None
    out = Q(pk__in=[])
    matched = False
    for perm in perms:
        constraint = _constraint_q(perm.constraints)
        if not _cable_fits(constraint):
            continue
        site_ids = {site.pk for site in perm.sites.all()}
        if not constraint and not site_ids:
            return True
        clause = constraint
        if site_ids:
            ends = CableTermination.objects.filter(cable_id=OuterRef("pk"))
            allowed = _allowed_termination_q(site_ids, include_shared=action == "view")
            clause &= Q(~Exists(ends.exclude(allowed))) & Q(Exists(ends))
        out |= clause
        matched = True
    return out if matched else None


def restrict_cables(qs, user, tenant, action: str):
    """``qs`` cut to the cables ``user`` may ``action``: each grant's
    constraints with every end inside its sites (:func:`cable_row_q`)."""
    q = cable_row_q(user, tenant, action)
    if q is True:
        return qs
    if q is None:
        return qs.none()
    try:
        return qs.filter(q)
    except FieldError:
        return qs.none()


def can_act_on_cable(user, tenant, action: str, cable) -> bool:
    if cable is None:
        return False
    if getattr(user, "is_superuser", False):
        return True
    return restrict_cables(
        Cable.objects.filter(pk=cable.pk, tenant=tenant), user, tenant, action
    ).exists()


def cable_site_scope(user, tenant, action: str):
    """The sites a cable grant of ``action`` is limited to, as
    ``rbac.site_scope`` answers: ``None`` = any site, ``set()`` = not
    granted, else the union of the grants' sites."""
    return rbac.granted_site_ids(user, tenant, "cable", action)


def may_cable_between(user, tenant, action: str, site_ids) -> bool:
    """Whether one grant of ``(cable, action)`` reaches every site in
    ``site_ids``: the ends of cables not made yet (a stack's auto-connect).
    ``None`` in ``site_ids`` is an end at no site, which a grant limited to
    sites never writes. Constraints are not read: there is no row yet."""
    if getattr(user, "is_superuser", False):
        return True
    wanted = set(site_ids)
    for perm in rbac._granting_perms(user, tenant, "cable", action):
        sites = {site.pk for site in perm.sites.all()}
        if not sites or (None not in wanted and wanted <= sites):
            return True
    return False


def auto_cable_end_sites(vc) -> set:
    """The sites of every device end of ``vc``'s auto cables."""
    fields = [f"{field}__device__site_id" for field in _DEVICE_POINTS]
    out = set()
    for row in CableTermination.objects.filter(cable__auto_chassis=vc).values_list(*fields):
        out.update(site for site in row if site is not None)
    return out


def viewable_cable_ids(user, tenant, pks) -> set:
    """Of ``pks``, the cables ``user`` may view in ``tenant``: the rows
    ``/api/cables/`` lists. A superuser sees every one without a query.
    Floor plans, trays and cable routes name only these."""
    pks = {pk for pk in pks if pk is not None}
    if not pks:
        return set()
    if getattr(user, "is_superuser", False):
        return pks
    if tenant is None:
        return set()
    qs = Cable.objects.filter(pk__in=pks, tenant=tenant)
    return set(restrict_cables(qs, user, tenant, "view").values_list("pk", flat=True))


def cables_at_site(qs, site):
    """``qs`` cut to the cables with an end at ``site``, and those with no
    end at any site. A display filter (``auth_api.working_site``), not RBAC:
    one end is enough here, where a site-limited grant wants every end."""
    ends = CableTermination.objects.filter(cable_id=OuterRef("pk"))
    anywhere = Q(circuit_termination__site_id__isnull=False)
    anywhere |= Q(power_feed__power_panel__site_id__isnull=False)
    for field in _DEVICE_POINTS:
        anywhere |= Q(**{f"{field}__device__site_id__isnull": False})
    return qs.filter(
        Exists(ends.filter(_allowed_termination_q({site.pk}, include_shared=False)))
        | ~Exists(ends.filter(anywhere))
    )
