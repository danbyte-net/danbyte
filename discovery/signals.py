"""Turning Discovery on or off re-matches the tenant.

Package matches exist only while Discovery is on for the tenant
(``vulnerabilities.matching``); flipping the integration toggle queues one
recompute when the transaction commits, so they appear or resolve at once.

Changing an application's package names queues a tenant-wide install sync
(``discovery.software``), so its installs follow without waiting for the
next read.

An address that gets a device or VM brings along the services recorded on the
address itself, and what a scan found on it.
"""
from __future__ import annotations

from django.db import transaction
from django.db.models.signals import post_init, post_save

_SNAP = "_discovery_was"


def _init(sender, instance, **kwargs):
    setattr(instance, _SNAP, instance.__dict__.get("discovery_enabled"))


def _saved(sender, instance, created, raw=False, **kwargs):
    if raw:
        return
    before = getattr(instance, _SNAP, None)
    after = instance.discovery_enabled
    setattr(instance, _SNAP, after)
    if (created and not after) or before == after:
        return
    tenant_id = instance.tenant_id

    def go():
        from vulnerabilities import jobs
        from vulnerabilities.models import VulnerabilitySettings

        if VulnerabilitySettings.objects.filter(pk=1, enabled=True).exists():
            jobs.enqueue_recompute(tenant_id)

    transaction.on_commit(go)


_PKG_SNAP = "_discovery_package_names"


def _app_init(sender, instance, **kwargs):
    setattr(instance, _PKG_SNAP, instance.__dict__.get("package_names"))


def _app_saved(sender, instance, created, raw=False, **kwargs):
    if raw:
        return
    before = getattr(instance, _PKG_SNAP, None)
    after = instance.package_names or []
    setattr(instance, _PKG_SNAP, after)
    if (before or []) == after:
        return
    from .gate import active

    if not active(instance.tenant):
        return
    from .software import enqueue_sync

    enqueue_sync(instance.tenant_id)


_HOST_FIELDS = {f"assigned_{f}{end}" for f in ("device", "interface", "vm", "vm_interface")
                for end in ("", "_id")}


def _address_saved(sender, instance, created, raw=False, update_fields=None, **kwargs):
    if raw or created or (update_fields is not None and not _HOST_FIELDS & set(update_fields)):
        return
    from api.models import Service
    from audit.context import cause

    from .accepting import restamp
    from .models import ObservedService
    from .services import host_of

    kind, host = host_of(instance)
    now = {"device": None, "virtual_machine": None, **({kind: host} if host else {})}
    # What was found is shown where the address is, before the next scan.
    ObservedService.objects.filter(ip_address_id=instance.pk).update(**now)
    if host is None:
        return
    # Services that have a device or VM stay with it.
    for svc in Service.objects.filter(ip_address_id=instance.pk, device__isnull=True,
                                      virtual_machine__isnull=True):
        setattr(svc, kind, host)
        with cause(f"Moved along with {instance.ip_address}"):
            svc.save()
        restamp(svc.tenant_id, svc)


def connect() -> None:
    from api.models import Application, IPAddress
    from integrations.models import IntegrationSettings

    post_init.connect(_init, sender=IntegrationSettings, dispatch_uid="discovery-init-int")
    post_save.connect(_saved, sender=IntegrationSettings, dispatch_uid="discovery-save-int")
    post_init.connect(_app_init, sender=Application, dispatch_uid="discovery-init-app")
    post_save.connect(_app_saved, sender=Application, dispatch_uid="discovery-save-app")
    post_save.connect(_address_saved, sender=IPAddress, dispatch_uid="discovery-save-address")
