"""Stations and I/O systems follow their controller (#570).

Both store the controller's site (``models.AtControllersSite``). A
controller that moves takes it along by whichever path: a save (the device
form, a rack move, an import) or a bulk write that reports through
``audit.bulk.bulk_updated`` (a delivery). One that is deleted leaves it."""
from __future__ import annotations

from django.db.models.signals import post_delete, post_save, pre_delete

from audit.bulk import bulk_updated, log_bulk_update


def _models():
    from .models import IoSystem, Station

    return Station, IoSystem


def follow(sites: dict) -> None:
    """``{controller id: its new site id}``: move what they control along,
    each in its change log and in the search index."""
    from .search_index import reindex_rows

    for model in _models():
        by_site: dict = {}
        for row in model.objects.filter(controller_id__in=list(sites)):
            if row.site_id != sites[row.controller_id]:
                by_site.setdefault(sites[row.controller_id], []).append(row)
        for site_id, rows in by_site.items():
            log_bulk_update(rows, {"site_id": site_id})
            pks = [r.pk for r in rows]
            model.objects.filter(pk__in=pks).update(site_id=site_id)
            reindex_rows(model, pks)


def _saved(sender, instance, created, **kwargs):
    # The audit snapshot from before the save (audit.signals._snapshot).
    old = getattr(instance, "_audit_old", None)
    if created or not old or "site" not in old:
        return
    if old["site"] != (str(instance.site_id) if instance.site_id else None):
        follow({instance.pk: instance.site_id})


def _bulk(sender, rows=(), updates=None, per_row=None, **kwargs):
    from .models import Device

    if sender is not Device:
        return
    sites = {}
    for r in rows:
        merged = {**(updates or {}), **((per_row or {}).get(r.pk) or {})}
        for key in ("site_id", "site"):
            if key in merged:
                new = getattr(merged[key], "pk", merged[key])
                if str(new) != str(r.site_id):
                    sites[r.pk] = Device._meta.get_field("site").to_python(new)
    if sites:
        follow(sites)


def _going(sender, instance, **kwargs):
    from core.tenant_delete import going

    if going():
        return
    instance._controls = [
        (model, list(model.objects.filter(controller=instance).values_list("pk", flat=True)))
        for model in _models()
    ]


def _gone(sender, instance, **kwargs):
    from .search_index import reindex_rows

    for model, pks in getattr(instance, "_controls", ()):
        reindex_rows(model, pks)


def connect_signals() -> None:
    from .models import Device

    post_save.connect(_saved, sender=Device, dispatch_uid="controller_site.saved")
    bulk_updated.connect(_bulk, dispatch_uid="controller_site.bulk")
    pre_delete.connect(_going, sender=Device, dispatch_uid="controller_site.going")
    post_delete.connect(_gone, sender=Device, dispatch_uid="controller_site.gone")
