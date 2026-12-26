"""The services a program answers on.

``InstalledSoftware.services`` holds them all. The older ``service`` column goes
with it, as the first of them: scripts and imports still use it, and so does a
worker of the version before while an upgrade runs. The two never disagree for
long:

* setting ``service`` on an install and saving it sets exactly that one, and
  clearing it clears them all (``InstalledSoftware.save``);
* changing ``services`` moves ``service`` when it is no longer one of them
  (:func:`_changed`), and so does deleting a service;
* :func:`repair` corrects what an older worker wrote to the column alone. A
  column that is not among the services can only come from there.
"""
from __future__ import annotations

from django.db.models import Exists, OuterRef, Q


def follow(install_ids, *, without=None) -> None:
    """``service`` is one of ``services``, or empty when there is none."""
    from .models import InstalledSoftware

    through = InstalledSoftware.services.through.objects
    if without is not None:
        through = through.exclude(service_id=without)
    first: dict = {}
    for install, service in through.filter(installedsoftware_id__in=list(install_ids)).order_by(
            "service__name", "service_id").values_list("installedsoftware_id", "service_id"):
        first.setdefault(install, []).append(service)
    for pk, now in InstalledSoftware.objects.filter(pk__in=list(install_ids)).values_list(
            "pk", "service_id"):
        there = first.get(pk, [])
        if now not in there and (now is not None or there):
            InstalledSoftware.objects.filter(pk=pk).update(service=there[0] if there else None)


def _changed(sender, instance, action, reverse, pk_set, **kwargs):
    if action == "pre_clear" and reverse:
        instance._software_was = list(instance.software.values_list("pk", flat=True))
    if action not in ("post_add", "post_remove", "post_clear"):
        return
    if not reverse:
        follow([instance.pk])
        instance.refresh_from_db(fields=["service"])
        return
    follow(pk_set or instance.__dict__.pop("_software_was", ()))


def _service_going(sender, instance, **kwargs):
    instance._software_was = list(instance.software.values_list("pk", flat=True))


def _service_gone(sender, instance, **kwargs):
    was = instance.__dict__.pop("_software_was", ())
    if was:
        follow(was, without=instance.pk)


def connect_signals() -> None:
    from django.db.models.signals import m2m_changed, post_delete, pre_delete

    from .models import InstalledSoftware, Service

    m2m_changed.connect(_changed, sender=InstalledSoftware.services.through,
                        dispatch_uid="software_services_changed")
    pre_delete.connect(_service_going, sender=Service, dispatch_uid="software_service_going")
    post_delete.connect(_service_gone, sender=Service, dispatch_uid="software_service_gone")


def repair() -> int:
    """Take the column over where it is not among the services. Answers how
    many installs that were."""
    from .models import InstalledSoftware

    through = InstalledSoftware.services.through
    mine = through.objects.filter(installedsoftware_id=OuterRef("pk"))
    wrong = dict(InstalledSoftware.objects.filter(
        Q(service__isnull=False) & ~Exists(mine.filter(service_id=OuterRef("service_id")))
        | Q(service__isnull=True) & Exists(mine)).values_list("pk", "service_id"))
    ids = list(wrong)
    for i in range(0, len(ids), 1000):
        chunk = ids[i:i + 1000]
        through.objects.filter(installedsoftware_id__in=chunk).delete()
        through.objects.bulk_create(
            [through(installedsoftware_id=pk, service_id=wrong[pk]) for pk in chunk
             if wrong[pk] is not None], ignore_conflicts=True)
    return len(ids)
