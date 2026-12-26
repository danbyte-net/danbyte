"""Port-utilization alerts - warn when a device's port fill crosses a rule.

Evaluated by the scheduler's utilization job, the same sweep as prefix utilization,
and fired the same way: ``notify_event`` to the tenant's channels with cache
hysteresis, so a rule doesn't re-page every tick. A device re-arms when its
condition stops holding (or the rule/device disappears - the cache flag
self-expires).

Conditions: used% at-or-above / at-or-below a threshold, or "no ports at
all". Scope per rule: a specific device, a device type, and/or a role
(AND of whatever is set; nothing set = every device in the tenant).

The counts are the device card's (``api.port_utilization``): physical
interfaces and front ports, virtual interfaces only when the deployment
counts them. A device with no counted port has no fill level, so the
threshold conditions skip it; "no ports" still means no port of any kind.
"""
from __future__ import annotations

import logging

from django.core.cache import cache

from core.tenant_lock import leave_out

from .notify import About, notify_event

log = logging.getLogger("monitoring.port_utilization")

_TTL = 7 * 24 * 3600


def _key(rule_id, device_id) -> str:
    return f"monitoring:portutil_alerted:{rule_id}:{device_id}"


def _matches(rule, row: dict | None) -> tuple[bool, int | None]:
    """Does the rule fire for this device's counts? Returns (fired, pct)."""
    from api.port_utilization import used_pct

    if rule.condition == "no_ports":
        return row is None, None
    pct = used_pct(row) if row is not None else None
    if pct is None:
        return False, None  # nothing counted - no fill level to judge
    if rule.condition == "above":
        return pct >= rule.threshold_pct, pct
    return pct <= rule.threshold_pct, pct


def _describe(
    rule, device, pct: int | None, row: dict | None, count_virtual: bool
) -> tuple[str, str]:
    if rule.condition == "no_ports":
        subject = f"[Danbyte] {device.name} has no ports"
        body = (
            f"Device {device.name} has no interfaces, front ports or rear "
            f"ports (rule: {rule.name}).\n"
        )
    else:
        word = "reached" if rule.condition == "above" else "dropped to"
        subject = f"[Danbyte] {device.name} port utilization {word} {pct}%"
        used = row["connected"] + row["reserved"]
        body = (
            f"Device {device.name} uses {used} of {row['total']} ports "
            f"({pct}%), {rule.get_condition_display().lower()} "
            f"{rule.threshold_pct}% (rule: {rule.name}).\n"
        )
        # The basis, where it changes the number: a switch with SVIs would
        # read differently with them counted.
        if not count_virtual and row.get("virtual"):
            body += "Virtual interfaces not counted.\n"
    return subject, body


def _about(rule, device, pct, row, count_virtual) -> About:
    """What a mail says: the ports as facts."""
    site = f", {device.site.name}" if device.site_id else ""
    facts = [("Device", device.name), ("Site", device.site.name if device.site_id else "")]
    if rule.condition == "no_ports":
        subject, lead = f"No ports: {device.name}{site}", "This device has no ports in Danbyte."
    else:
        head = "Ports filling up" if rule.condition == "above" else "Ports freed up"
        subject = f"{head}: {device.name}, {pct}% used{site}"
        lead = f"{device.name} uses {row['connected'] + row['reserved']} of {row['total']} ports."
        facts += [("Connected", row["connected"]), ("Reserved", row["reserved"]),
                  ("Ports", str(row["total"]) + (
                      ", virtual ones not counted" if not count_virtual and row.get("virtual")
                      else ""))]
    return About(subject=subject, lead=lead,
                 facts=[*facts, ("Rule", f"{rule.name}: {rule.get_condition_display().lower()}"
                                 + ("" if rule.condition == "no_ports"
                                    else f" {rule.threshold_pct}%"))],
                 path=f"/devices/{device.pk}", action="Open the device")


def _evaluate_rule(rule, count_virtual: bool) -> tuple[int, int]:
    """Fire and re-arm one rule's devices. Returns (fired, rearmed)."""
    from api.models import Device
    from api.port_utilization import device_port_counts

    devices = Device.objects.filter(tenant_id=rule.tenant_id)
    if rule.device_id:
        devices = devices.filter(pk=rule.device_id)
    if rule.device_type_id:
        devices = devices.filter(device_type_id=rule.device_type_id)
    if rule.role_id:
        devices = devices.filter(role_id=rule.role_id)

    fired = 0
    rearmed = 0
    counts = device_port_counts(devices, count_virtual=count_virtual)
    for device in devices.select_related("site").only("id", "name", "site__name"):
        row = counts.get(device.id)
        hit, pct = _matches(rule, row)
        key = _key(rule.id, device.id)
        # The flag stores the pct, and 0 is a real one ("no ports", an
        # empty panel under a "below" rule): presence is what counts.
        already = cache.get(key) is not None
        if hit and not already:
            cache.set(key, pct if pct is not None else 0, _TTL)
            fired += 1
            subject, body = _describe(rule, device, pct, row, count_virtual)
            notify_event(
                rule.tenant_id,
                subject,
                body,
                {
                    "type": "port_utilization",
                    "rule_id": str(rule.id),
                    "rule_name": rule.name,
                    "condition": rule.condition,
                    "threshold_pct": rule.threshold_pct,
                    "device_id": str(device.id),
                    "device_name": device.name,
                    "used_pct": pct,
                    **(row or {}),
                    "count_virtual": count_virtual,
                },
                site_id=device.site_id, target=device,
                about=_about(rule, device, pct, row, count_virtual),
            )
        elif not hit and already:
            cache.delete(key)  # re-arm for the next crossing
            rearmed += 1
    return fired, rearmed


def evaluate_port_rules(tenant=None) -> dict:
    """Evaluate every enabled rule (one tenant's, given ``tenant``).

    Each rule runs on its own: one that can't be evaluated (bad data, a
    query error) is logged and counted in ``skipped``, and every other rule,
    of every tenant, still runs (#555).
    """
    from django.db import transaction

    from core.effective_settings import port_count_virtual

    from .models import PortUtilizationRule

    rules = leave_out(PortUtilizationRule.objects.filter(enabled=True)).select_related(
        "tenant"
    )
    if tenant is not None:
        rules = rules.filter(tenant=tenant)

    fired = 0
    rearmed = 0
    skipped = 0
    total = 0
    count_virtual_by_tenant: dict = {}
    for rule in rules:
        total += 1
        try:
            # A savepoint, so a database error in one rule leaves the
            # connection usable for the next.
            with transaction.atomic():
                if rule.tenant_id not in count_virtual_by_tenant:
                    count_virtual_by_tenant[rule.tenant_id] = port_count_virtual(rule.tenant)
                f, r = _evaluate_rule(rule, count_virtual_by_tenant[rule.tenant_id])
        except Exception:  # noqa: BLE001 - one rule must not stop the others
            log.exception("port utilization rule %s (tenant %s) failed; skipped",
                          rule.pk, rule.tenant_id)
            skipped += 1
            continue
        fired += f
        rearmed += r

    return {"fired": fired, "rearmed": rearmed, "rules": total, "skipped": skipped}
