"""Deliveries stay right when their equipment changes by hand
(docs/features/deliveries.md#changed-by-hand).

* A device or part moved off the delivery's destination (before it is sent:
  off its origin) leaves the delivery.
* One given a status that is not planned at the destination is delivered -
  the Equipment tab's Received, the device form, a planned change or a bulk
  edit all count as receiving it.
* One deleted leaves the delivery (``models.CLOSE_ITEM``).

Then the delivery settles: nothing open left closes it. The delivery's own
writes are left alone (``services.writing``).
"""
from __future__ import annotations

from django.db import transaction
from django.db.models.signals import post_save, pre_delete
from django.dispatch import receiver

from api.models import Device, InventoryItem
from audit.bulk import bulk_updated

from . import activity, services
from .models import DeliveryEvent, DeliveryItem

_FIELDS = {"site": "site_id", "status": "status_id", "device": "device_id"}


def _changed(instance) -> dict:
    """The watched fields that changed in this save, from the audit
    snapshot taken before it (``audit.signals._snapshot``)."""
    old = getattr(instance, "_audit_old", None)
    if not old:
        return {}
    out = {}
    for name, attname in _FIELDS.items():
        if name not in old or not hasattr(instance, attname):
            continue
        new = getattr(instance, attname)
        if (str(new) if new is not None else None) != old.get(name):
            out[attname] = new
    return out


@receiver(post_save, sender=Device, dispatch_uid="deliveries_device_saved")
@receiver(post_save, sender=InventoryItem, dispatch_uid="deliveries_part_saved")
def _saved(sender, instance, created, **kwargs):
    if created or services.is_writing():
        return
    changes = _changed(instance)
    if changes:
        services.reconcile(sender, {instance.pk: changes})


@receiver(bulk_updated, dispatch_uid="deliveries_bulk_updated")
def _bulk(sender, rows, updates, per_row=None, **kwargs):
    if sender not in (Device, InventoryItem) or services.is_writing():
        return
    changes = {}
    for r in rows:
        merged = {**updates, **((per_row or {}).get(r.pk) or {})}
        c = {}
        for attname in _FIELDS.values():
            for key in (attname, attname.removesuffix("_id")):
                if key in merged:
                    new = merged[key]
                    new = getattr(new, "pk", new)
                    if str(new) != str(getattr(r, attname, None)):
                        c[attname] = new
        if c:
            changes[r.pk] = c
    if changes:
        services.reconcile(sender, changes)


@receiver(pre_delete, sender=Device, dispatch_uid="deliveries_device_deleted")
@receiver(pre_delete, sender=InventoryItem, dispatch_uid="deliveries_part_deleted")
def _deleted(sender, instance, **kwargs):
    from core.tenant_delete import going

    if going():
        return  # the delivery goes with its tenant too
    field = "device" if sender is Device else "part"
    items = list(DeliveryItem.objects.filter(
        **{field: instance}, state__in=DeliveryItem.OPEN_STATES).select_related("delivery"))
    if items:
        from audit.context import current_user

        for i in items:
            activity.log(i.delivery, DeliveryEvent.Kind.REMOVED, current_user(),
                         rows=[activity.row(i, DeliveryItem.REMOVED, "Deleted.")])
        ids = [i.delivery_id for i in items]
        transaction.on_commit(lambda: services.settle_ids(ids))
