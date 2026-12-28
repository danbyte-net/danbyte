"""Scheduling glue for the external syncs (Windows DHCP/DNS, virtualization,
ServiceNow).

The beat (``manage.py external_sync``, driven by the scheduler's ``external-sync`` job)
selects due, enabled connections whose tenant is active and has the matching
toggle on, and enqueues one RQ job each on the ``low`` queue. Jobs re-check
enablement and the tenant at run time - a toggle flipped or a tenant
deactivated between enqueue and execution wins.
"""
from __future__ import annotations

import logging

import django_rq
from django.utils import timezone

from core import sync_lanes

from .toggles import integration_enabled

logger = logging.getLogger("danbyte.external_sync")


def run_windows_sync(conn_id: str) -> dict:
    """RQ job: full sync of one Windows connection (DHCP now, DNS when on)."""
    from .dhcp_sync import record_sync_failure, sync_dhcp
    from .models import WindowsServerConnection

    conn = WindowsServerConnection.objects.filter(id=conn_id).select_related("tenant").first()
    if conn is None or not conn.enabled:
        return {"skipped": "gone-or-disabled"}
    if not conn.tenant.is_active:
        return {"skipped": "tenant-inactive"}
    result: dict = {}
    try:
        if conn.dhcp_enabled and integration_enabled(conn.tenant, "dhcp"):
            result["dhcp"] = sync_dhcp(conn)
        if conn.dns_enabled and integration_enabled(conn.tenant, "dns"):
            from .dns_sync import sync_dns

            result["dns"] = sync_dns(conn)
    except Exception as exc:  # noqa: BLE001 - the row carries the error
        record_sync_failure(conn, exc)
        logger.warning("windows sync %s failed: %s", conn.name, exc)
        return {"error": str(exc)}
    return result


def _due(row, now) -> bool:
    if row.last_sync_at is None:
        return True
    interval = max(int(row.poll_interval_minutes or 5), 1)
    return (now - row.last_sync_at).total_seconds() >= interval * 60


def enqueue_due_syncs() -> dict:
    """Called by the beat: enqueue every due connection. Returns counts."""
    from .models import WindowsServerConnection

    now = timezone.now()
    queued = 0
    q = django_rq.get_queue("low")
    for conn in WindowsServerConnection.objects.filter(
        enabled=True, tenant__is_active=True
    ).select_related("tenant"):
        wants = (
            (conn.dhcp_enabled and integration_enabled(conn.tenant, "dhcp"))
            or (conn.dns_enabled and integration_enabled(conn.tenant, "dns"))
        )
        key = windows_lane(conn.id)
        if wants and _due(conn, now) and not sync_lanes.resting(key, now=now):
            queued += sync_lanes.submit(
                key, run_windows_sync, str(conn.id), timeout=600, queue=q) == sync_lanes.QUEUED
    from . import catalyst_sync
    from .servicenow_sync import enqueue_due

    return {
        "windows_queued": queued,
        "virt_queued": enqueue_due_virt_syncs(),
        "servicenow_queued": enqueue_due(now, q),
        "catalyst_queued": catalyst_sync.enqueue_due(now, q),
    }


def run_virt_sync(source_id: str) -> dict:
    """RQ job: sync one virtualization source (Proxmox or vCenter)."""
    from .azure_sync import sync_azure
    from .datalix_sync import sync_datalix
    from .models import VirtualizationSource
    from .virt_sync import (
        record_virt_failure,
        sync_proxmox,
        sync_vcenter,
        sync_vcloud,
    )

    source = VirtualizationSource.objects.filter(id=source_id).select_related("tenant").first()
    if source is None or not source.enabled:
        return {"skipped": "gone-or-disabled"}
    if not source.tenant.is_active:
        return {"skipped": "tenant-inactive"}
    # Each hypervisor has its own switch, so turning one off leaves the
    # other's schedule alone.
    if not integration_enabled(source.tenant, f"virt_{source.kind}"):
        return {"skipped": "toggle-off"}
    # A table, not a chain of ternaries: a fourth hypervisor is a row.
    engine = {
        "vcenter": sync_vcenter,
        "vcloud": sync_vcloud,
        "datalix": sync_datalix,
        "azure": sync_azure,
    }.get(source.kind, sync_proxmox)
    from . import sync_changes
    from .synclog import capture_sync_log, text_of
    from .virt_client import VirtAPIError

    # Everything this run logs is also stored on the source row, so a user can
    # copy it off the source page instead of needing shell/container access.
    with capture_sync_log() as log:
        try:
            with sync_changes.listening() as heard:
                result = engine(source)
        except Exception as exc:  # noqa: BLE001 - the row carries the error
            record_virt_failure(source, exc)
            logger.warning("virt sync %s failed: %s", source.name, exc)
            result = {"error": str(exc)}
            if not isinstance(exc, VirtAPIError):
                # Not the hypervisor refusing us - a fault in Danbyte. Keep
                # where it happened in the copyable sync log: a bare
                # "'str' object has no attribute 'get'" is not a bug report
                # anyone can act on (#232).
                import traceback

                where = "".join(traceback.format_exception(exc, limit=-4)).rstrip()
                logger.warning("virt sync %s traceback:\n%s", source.name, where)
                result["internal"] = True
        else:
            if "skipped" not in result and (n := sync_changes.tell(heard)) is not None:
                result = {**result, "changes": n}
    # Rolling history, not just the last run: keep the newest ~100 lines so
    # the page still shows what led up to a failure several runs back.
    fresh = text_of(log)
    combined = f"{source.last_sync_log}\n{fresh}".strip() if fresh else source.last_sync_log
    source.last_sync_log = "\n".join(combined.split("\n")[-100:])
    source.last_sync_counts = {} if "error" in result else result
    source.save(update_fields=["last_sync_log", "last_sync_counts"])
    return result


#: Datalix and Azure are read at the pace of a request limit, which can take
#: minutes: never inside a web request.
BACKGROUND_TIMEOUT = 60 * 60


def virt_lane(source_id) -> str:
    return f"virt-{source_id}"


def windows_lane(conn_id) -> str:
    return f"windows-{conn_id}"


def ask_for_virt_sync(source_id) -> str:
    """A person wants a sync now, and does not wait for it: ahead of all
    scheduled work, and once more after one that is already running."""
    return sync_lanes.submit(virt_lane(source_id), run_virt_sync, str(source_id),
                             timeout=BACKGROUND_TIMEOUT, asked=True, again=True)


def enqueue_due_virt_syncs() -> int:
    from .models import VirtualizationSource
    from .virt_sync import PROVIDERS

    now = timezone.now()
    queued = 0
    q = django_rq.get_queue("low")
    for source in VirtualizationSource.objects.filter(
        enabled=True, tenant__is_active=True
    ).select_related("tenant"):
        # manual sources only sync on demand - the beat leaves them alone.
        if source.sync_mode == "manual":
            continue
        key = virt_lane(source.id)
        if integration_enabled(source.tenant, f"virt_{source.kind}") and _due(
            source, now
        ) and not sync_lanes.resting(key, now=now):
            queued += sync_lanes.submit(
                key, run_virt_sync, str(source.id), queue=q,
                timeout=BACKGROUND_TIMEOUT if source.kind in PROVIDERS else 600,
            ) == sync_lanes.QUEUED
    return queued
