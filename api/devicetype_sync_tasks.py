"""Push a device type's component templates at every device of that type (#103).

A type's templates drift from the devices built off them - a port added to the
model months after the fleet was created exists on the type and nowhere else.
Doing that device-by-device is the thing this replaces.

It rides the ``DeviceTypeImportRun`` machinery (kind ``component_sync``) rather
than inventing a second progress model: same queue, same polling endpoint, same
inline fallback when Redis is down.

**Permissions are re-checked per device inside the job.** The enqueue-time
check only proves the user could act on the *type*; a site-scoped grant may
cover some of its devices and not others, and the fleet can change between
enqueue and run. Devices the user may not change are skipped and counted, never
silently synced.
"""
from __future__ import annotations

import logging

from django.core.exceptions import ValidationError

from core.errors import public_error

logger = logging.getLogger(__name__)

#: A device the templates do not fit: reported by its message. Anything else
#: is logged and reported generically.
_SYNC_EXPECTED = (ValueError, ValidationError)

#: Failures recorded per run, so one broken fleet can't bloat the row.
FAILURE_CAP = 50


def devices_for_sync(device_type):
    """Every device built from this type, oldest first for a stable order."""
    from .models import Device

    return (
        Device.objects.filter(device_type=device_type)
        .select_related("device_type", "site", "tenant")
        .order_by("created_at", "id")
    )


def preview_sync(device_type, user, tenant) -> dict:
    """What a sync would do, without doing it.

    Returns totals plus a per-device list (capped) so the dialog can say
    "12 of 40 devices would change" before anything is touched.
    """
    from auth_api import rbac

    from .component_diff import diffs
    from .models import IPAddress

    devices = devices_for_sync(device_type)
    total = devices.count()
    mine = {d.pk: d for d in rbac.restrict_queryset(
        devices, user, tenant, "device", "change")}
    changing = [(d, diff) for d, diff in diffs(mine.values(), device_type) if diff]
    with_ips = _extra_with_ips(changing, IPAddress)
    rows = [{
        "id": str(d.id),
        "name": d.name,
        "add": sum(len(v["add"]) for v in diff.values()),
        "extra": sum(len(v["extra"]) for v in diff.values()),
        "interfaces_with_ips": with_ips.get(d.pk, 0),
    } for d, diff in changing[:100]]
    totals = {
        "devices": total,
        "changing": len(changing),
        "skipped": total - len(mine),
        # Deleting an interface that carries addresses drops those links, so
        # the count is shown before anyone ticks "remove extra".
        "extra_with_ips": sum(with_ips.values()),
    }
    return {"totals": totals, "devices": rows}


def _extra_with_ips(changing, IPAddress) -> dict:
    """``{device id: how many of its extra interfaces carry addresses}``."""
    extra = {(d.pk, name) for d, diff in changing
             for name in diff.get("interfaces", {}).get("extra", ())}
    out: dict = {}
    if not extra:
        return out
    ids = list({pk for pk, _ in extra})
    for i in range(0, len(ids), 1000):
        used = IPAddress.objects.filter(
            assigned_interface__device__in=ids[i:i + 1000]).order_by().values_list(
            "assigned_interface__device", "assigned_interface__name").distinct()
        for pk, name in used:
            if (pk, name) in extra:
                out[pk] = out.get(pk, 0) + 1
    return out


def run_devicetype_component_sync(run_id: str) -> None:
    """Sync every device of the run's type. Never raises - a failure lands on
    the run so the worker survives it."""
    from django.utils import timezone

    from auth_api import rbac

    from .component_diff import diffs
    from .models import DeviceType, DeviceTypeImportRun, sync_device_components

    run = DeviceTypeImportRun.objects.filter(id=run_id).first()
    if run is None:
        return
    run.status = "running"
    run.started_at = timezone.now()
    run.save(update_fields=["status", "started_at"])

    failures: list[dict] = []
    progress = {"done": 0, "total": 0, "changed": 0, "skipped": 0, "failed": 0}
    try:
        dt = DeviceType.objects.filter(
            id=(run.options or {}).get("device_type"), tenant=run.tenant
        ).first()
        if dt is None:
            run.status = "failed"
            run.error = "The device type no longer exists."
            run.finished_at = timezone.now()
            run.save()
            return
        remove_extra = bool((run.options or {}).get("remove_extra"))
        devices = list(devices_for_sync(dt))
        progress["total"] = len(devices)
        run.progress = dict(progress)
        run.save(update_fields=["progress"])

        for device, diff in diffs(devices, dt):
            try:
                # Re-checked here, not trusted from enqueue time: the grant or
                # the device's site may have changed since.
                if not rbac.can_act_on(
                    run.created_by, run.tenant, "device", "change", device
                ):
                    progress["skipped"] += 1
                    continue
                if not diff:
                    continue  # as the type has it
                result = sync_device_components(
                    device, remove_extra=remove_extra
                )
                if result.get("added") or result.get("removed"):
                    progress["changed"] += 1
            except Exception as exc:  # noqa: BLE001 - one device must not stop the fleet
                progress["failed"] += 1
                if len(failures) < FAILURE_CAP:
                    failures.append({"name": device.name, "error": public_error(
                        exc, "sync failed", expected=_SYNC_EXPECTED, log=False,
                    )})
                logger.exception("component sync failed for %s", device.name)
            finally:
                progress["done"] += 1
                if progress["done"] % 10 == 0:
                    run.progress = dict(progress)
                    run.save(update_fields=["progress"])
        run.status = "success"
    except Exception as exc:  # noqa: BLE001
        run.status = "failed"
        run.error = public_error(
            exc, "The sync failed. The details are in the server log.",
            expected=_SYNC_EXPECTED, log=False,
        )
        logger.exception("component sync run failed")
    finally:
        run.progress = dict(progress)
        run.failures = failures
        run.finished_at = timezone.now()
        run.save()


def enqueue_component_sync(device_type, *, remove_extra: bool, user) -> object:
    """Create the run and queue it. Returns the run."""
    from .devicetype_import_tasks import _enqueue
    from .models import DeviceTypeImportRun

    run = DeviceTypeImportRun.objects.create(
        tenant=device_type.tenant,
        kind="component_sync",
        source_url="",
        options={
            "device_type": str(device_type.id),
            "remove_extra": bool(remove_extra),
        },
        created_by=user,
        status="queued",
    )
    _enqueue(run_devicetype_component_sync, run, "component sync")
    return run
