"""A grant whose last site or tenant is deleted goes with it.

An ObjectPermission with no sites covers every site, and one with no tenants
every tenant. Deleting a site or tenant takes its row out of those lists, so a
grant limited to it alone would silently become tenant- or deployment-wide.
"""
from __future__ import annotations

import logging

log = logging.getLogger(__name__)


def _release(relation: str, instance) -> None:
    from .models import ObjectPermission

    # Locked: two deletes at once must not each see the other's site still
    # there. Runs inside the delete's own transaction.
    grants = list(
        ObjectPermission.objects.select_for_update(of=("self",))
        .filter(**{relation: instance}).order_by("pk")
    )
    for grant in grants:
        # Removed now rather than with the cascade: a bulk delete announces
        # every row before it deletes any.
        getattr(grant, relation).remove(instance)
        if not getattr(grant, relation).exists():
            log.warning("Deleting permission %s (%s): the last of its %s is being deleted",
                        grant.pk, grant.name, relation)
            grant.delete()


def on_site_delete(sender, instance, **kwargs):
    _release("sites", instance)


def on_tenant_delete(sender, instance, **kwargs):
    _release("tenants", instance)
