"""Scheduled config-drift dispatch.

Danbyte never runs Ansible itself - a "scheduled drift" run starts the automation
targets marked for it (``AutomationTarget.drift_check``) for all devices of their
tenant, with the event ``drift`` and ``dry_run``, via
``integrations.dispatch.enqueue_deploy``. A target that isn't marked is never
started: its job may write configuration. The accompanying management command
(``manage.py drift_dispatch``) is fired every minute by a systemd timer; the
work here self-throttles to the interval configured in DeploymentSettings, so
the timer can stay coarse.

No request context - we iterate active tenants explicitly.
"""
from __future__ import annotations

import logging
from datetime import timedelta

from django.utils import timezone

logger = logging.getLogger("danbyte.deploy")


def drift_targets():
    """The targets a scheduled drift check starts, over all tenants."""
    from .models import AutomationTarget

    return AutomationTarget.objects.filter(
        enabled=True, drift_check=True, tenant__is_active=True
    ).select_related("tenant").order_by("tenant__name", "name")


def run_scheduled_drift_dispatch() -> dict:
    """Start every target marked for drift checks, throttled to the
    configured interval. Returns a small result dict describing what happened."""
    from api.models import Device
    from core.models import DeploymentSettings

    from .dispatch import DRIFT, enqueue_deploy

    ds = DeploymentSettings.load()
    if not ds.config_drift_enabled:
        return {"enabled": False}

    now = timezone.now()
    interval = timedelta(minutes=ds.config_drift_interval_minutes)
    if ds.config_drift_last_run and now - ds.config_drift_last_run < interval:
        return {"skipped": "throttled"}

    runs = 0
    devices: dict = {}
    for target in drift_targets():
        if target.tenant_id not in devices:
            devices[target.tenant_id] = list(
                Device.objects.filter(tenant=target.tenant).values_list("id", flat=True))
        enqueue_deploy(target, devices[target.tenant_id], event=DRIFT, dry_run=True)
        runs += 1

    ds.config_drift_last_run = now
    ds.save(update_fields=["config_drift_last_run"])

    return {"tenants": len(devices), "targets": runs, "runs": runs}
