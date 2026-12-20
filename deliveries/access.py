"""Who may do what with a delivery (docs/features/deliveries.md#permissions).

A delivery is both its sites' (``SITE_PATHS["delivery"]``), so a grant at
either site reads it. What each side may do is decided here:

* **Send, edit, cancel** - the sender side: ``delivery`` change (add, to
  start one) at the sending site, the origin, or for a supplier the
  destination.
* **Confirm, decline** - the destination: ``delivery`` change there.

Equipment is read and written through the caller's own device and inventory
item grants; the one exception is the site move of Send, Cancel and Decline,
which the delivery authorises.
"""
from __future__ import annotations

from auth_api import rbac

from .models import Delivery


def in_scope(user, tenant, slug: str, action: str, site_id) -> bool:
    """Whether ``user`` holds ``action`` on ``slug`` at ``site_id``."""
    if not rbac.has_action(user, tenant, slug, action):
        return False
    scope = rbac.site_scope(user, tenant, slug, action)
    return scope is None or site_id in scope


def may_act(user, tenant, delivery: Delivery, side: str) -> bool:
    """``side`` is ``sender`` or ``destination``: change on the delivery,
    with the grant's site reaching that side."""
    site_id = delivery.sender_site_id if side == "sender" else delivery.destination_id
    if site_id is None:
        return False
    row = rbac.restrict_queryset(
        Delivery.objects.filter(pk=delivery.pk), user, tenant, "delivery", "change")
    return row.exists() and in_scope(user, tenant, "delivery", "change", site_id)


def sites_may_send(tenant) -> bool:
    from core.models import TenantSettings

    row = TenantSettings.objects.filter(tenant=tenant).values("sites_may_send").first()
    return True if row is None else bool(row["sites_may_send"])


def visible_deliveries(user, tenant):
    return rbac.restrict_queryset(
        Delivery.objects.filter(tenant=tenant), user, tenant, "delivery", "view")


def visible_ids(user, tenant, model, slug: str, pks) -> set:
    """The ``pks`` of ``model`` the user may view."""
    pks = [p for p in pks if p]
    if not pks:
        return set()
    return set(rbac.restrict_queryset(
        model.objects.filter(pk__in=pks), user, tenant, slug, "view"
    ).values_list("pk", flat=True))
