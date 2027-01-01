"""What the system writes down for itself on an audited object: when a source
was last read, what came of it, a cached answer. That is no change to the
object, and there is a lot of it: a PRTG connection is read every minute.

:data:`BOOKKEEPING` names those columns for every audited model, beside
``AUDITED_MODELS`` (audit.apps); a plugin passes its own to
``register_audited_model``. They are in no diff and no copy of the object. A
save that moves nothing else writes no entry, or with **Change log detail** on
*Everything* a small one marked ``routine``.

:data:`CHANGES` names the columns that look like bookkeeping and are not: a
person's step ("approved at"), a state somebody acts on. A test makes every new
column of that kind be put in one of the two.
"""
from __future__ import annotations

import json
import re

from django.core.cache import cache
from django_redis.exceptions import ConnectionInterrupted
from redis.exceptions import RedisError

#: A column called like this needs a decision (tests_bookkeeping).
LOOKS_LIKE = re.compile(
    r"^last_|^first_seen|_at$|_last_|_seen$|summary|_log$|_cache$|_counts?$|_state$"
    r"|^diagnostics$|^progress$|^report$|^failures$|_error$|_reads$|_skipped$")

_SYNC = ("last_sync_at", "last_sync_status", "last_sync_error")
_TEST = ("last_test_at", "last_test_status", "last_test_error")

BOOKKEEPING: dict[str, frozenset[str]] = {k: frozenset(v) for k, v in {
    "api.applicationflowrequirement": ("generated_count", "gap_count", "resolved_at"),
    # Read out of the 3D model file and the pack: the file itself is logged.
    "api.device": ("model_anchors", "model_leds", "software_version_seen_at"),
    "api.devicetype": ("model_anchors", "model_leds", "image_leds", "images_generated",
                       "pack_state", "copied_at"),
    "api.moduletype": ("model_anchors", "model_leds", "pack_state", "copied_at"),
    "api.racktype": ("pack_state",),
    "api.document": ("link_checked_at", "link_status", "link_status_code"),
    "api.floorplan": ("snapshot_at", "geo_captured_at"),
    "api.floorplancablepath": ("computed_at", "stale"),
    "api.floorplandrawing": ("processed_at",),
    "api.floorplanmap": ("captured_at",),
    # A copy of what its type gave; the values themselves are logged.
    "api.floorplantray": ("type_values",),
    "api.ipaddress": ("last_seen",),
    "api.installedsoftware": ("last_seen",),
    "api.modelpack": ("progress", "report", "result"),
    "api.prefix": ("last_discovered_at",),
    "api.supportcontract": ("notified_state",),
    "api.virtualmachine": ("software_version_seen_at",),
    "backups.backup": ("steps",),
    "backups.restorerun": ("steps",),
    "backups.backupschedule": ("last_run_at", "last_backup"),
    "backups.backuptarget": ("last_error",),
    "compliance.compliancerule": ("checked_at", "checked_spec", "pack_state"),
    "compliance.tagrule": ("checked_at", "error"),
    "compliance.eolmapping": ("synced_at",),
    "compliance.eolsettings": ("last_refresh_at", "last_refresh_status", "last_refresh_error",
                               "last_refresh_via"),
    "core.deploymentsettings": ("config_drift_last_run", "version_first_seen"),
    # Who switched it is on the entry itself.
    "core.scheduledjob": ("by",),
    # Read out of the picture, which is logged.
    # Set while a run deletes it; the delete itself is logged.
    "core.tenant": ("deleting_at", "picture_ground"),
    "core.tenantsettings": ("digest_last_run", "cert_digest_last_run"),
    "discovery.inventoryprofile": ("last_run_at",),
    "discovery.inventoryrun": ("counts",),
    "integrations.automationtarget": ("old_signature_at",),
    "integrations.catalystconnection": (
        *_SYNC, *_TEST, "last_test_checks", "last_sync_skipped", "last_sync_counts",
        "last_full_at", "queued_at", "retry_at", "progress", "diagnostics", "unmatched_models"),
    "integrations.catalystlink": ("last_seen_at",),
    "integrations.dhcpreservation": ("last_seen_at",),
    "integrations.dhcpscope": ("last_seen_at",),
    "integrations.dnszone": ("last_seen_at", "record_count"),
    "integrations.netboximportrun": ("progress", "report"),
    "integrations.servicenowasset": ("last_seen_at",),
    "integrations.servicenowconnection": (
        *_SYNC, *_TEST, "last_test_tables", "last_sync_skipped", "last_sync_counts",
        "last_full_at", "synced_through", "queued_at", "retry_at", "unmatched_models"),
    "integrations.servicenowlink": ("last_seen_at",),
    "integrations.virtualizationsource": (
        *_SYNC, "last_sync_log", "last_sync_skipped", "last_sync_counts",
        "diagnostics", "unplaced"),
    "integrations.windowsserverconnection": (*_SYNC, "last_sync_skipped"),
    "monitoring.certificate": ("last_seen",),
    "monitoring.monitoringengine": ("last_seen_at", "sweep_polled_at", "sweep_requested_at",
                                    "snmp_requested_at"),
    "monitoring.monitoringgap": ("answered", "rolled", "rolled_to"),
    "monitoring.notificationchannel": (
        "status_change_last_run", "sync_error", "last_error", "last_error_at"),
    "monitoring.redfishendpoint": ("data", "reachable", "error", "polled_at"),
    "monitoring.sshhostkey": ("last_seen",),
    "monitoring.slaagreement": ("burn_state",),
    "monitoring.slareportschedule": ("report_sent_at", "last_error", "last_attempt_at",
                                     "failures"),
    "monitoring.watchedendpoint": ("last_run_at", "last_read_at", "last_status", "last_detail"),
    "oxidized.oxidizedconnection": (
        "last_checked_at", "last_error", "node_count", "node_memory_complete", "last_sync_at",
        "last_sync_attempt_at", "last_sync_summary"),
    "planning.changeset": ("reminded_at",),
    "problems.problem": ("looked_at",),
    "profiles.deviceprofileassignment": ("missing_count", "edited_count", "reconciled_at"),
    "prtg.prtgconnection": (
        "last_status_at", "last_status_summary", "last_plan_at", "last_plan_summary",
        "last_apply_at", "last_apply_summary", "last_maintenance_sync_at", "last_inventory_at",
        "last_checked_at", "last_error", "write_checked_at", "groups_cache", "groups_read_at",
        "sensor_catalog", "credential_reads", "server_utc_offset_minutes"),
    "scripting.script": ("last_run_at",),
    "vulnerabilities.productmapping": ("matched_at", "coverage"),
    "vulnerabilities.vulnerabilityexception": ("expiry_notified_at",),
    "vulnerabilities.vulnerabilitysettings": (*_SYNC, "last_sync_via"),
    "zabbix.zabbixconnection": (
        "last_sync_at", "last_sync_summary", "last_checked_at", "last_error",
        "last_maintenance_sync_at", "last_status_sync_at"),
}.items()}

#: Look like bookkeeping, and are changes.
CHANGES: dict[str, frozenset[str]] = {k: frozenset(v) for k, v in {
    "api.cable": ("fiber_count",),
    "api.cabletype": ("count", "fiber_count"),
    "api.device": ("locate_at",),
    "api.ipaddress": ("availability_reset_at", "monitoring_excluded_at"),
    "api.modelpack": ("installed_at",),
    "api.status": ("monitoring_state",),
    "backups.backup": ("finished_at", "started_at"),
    "backups.restorerun": ("finished_at", "started_at"),
    "blueprints.blueprint": ("summary",),
    "blueprints.blueprintdeployment": ("applied_at", "removed_at", "started_at", "summary"),
    "compliance.compliancerule": ("min_count",),
    "compliance.compliancetriage": ("acknowledged_at",),
    "core.deploymentsettings": ("ldap_attr_last_name", "setup_completed_at", "show_last_seen"),
    "core.sitecertificate": ("dropped_at",),
    "core.tenantsettings": ("ldap_attr_last_name", "onboarding_state"),
    "deliveries.delivery": ("closed_at", "sent_at"),
    "discovery.inventoryprofile": ("authorised_at",),
    "discovery.inventoryrun": ("finished_at", "started_at"),
    "integrations.catalystconnection": ("setup_at",),
    "integrations.netboximportrun": ("finished_at", "started_at"),
    "integrations.servicenowconnection": ("setup_at",),
    # Which servers somebody chose. What an account holds is written past it.
    "integrations.virtualizationsource": ("services",),
    "monitoring.maintenanceevent": ("ends_at", "starts_at"),
    "monitoring.monitoringgap": ("ends_at", "removed_at", "starts_at"),
    "monitoring.silence": ("ends_at", "starts_at"),
    "monitoring.slaagreement": ("objectives_in_state",),
    "monitoring.slaexclusion": ("ends_at", "starts_at"),
    "monitoring.slaincidentfollowup": ("started_at",),
    "monitoring.slamember": ("joined_at", "left_at"),
    "monitoring.slatemplate": ("objectives_in_state",),
    "monitoring.sshhostkey": ("first_seen",),
    # The endpoint presents another certificate.
    "monitoring.watchedendpoint": ("last_certificate",),
    "planning.changeset": ("approved_at", "closed_at", "merged_at", "reviewed_at",
                           "submitted_at", "undone_at"),
    "planning.plannedchange": ("applied_at",),
    "problems.problem": ("message_at", "solved_at", "taken_at"),
    "routing.eigrpinterface": ("summary_addresses",),
    "vulnerabilities.vulnerabilityexception": ("analysis_state",),
}.items()}

_NONE: frozenset[str] = frozenset()


def fields_of(label: str) -> frozenset[str]:
    return BOOKKEEPING.get(label, _NONE)


def register(label: str, fields) -> None:
    """The bookkeeping columns of a plugin's model."""
    BOOKKEEPING[label.lower()] = frozenset(fields)


def split(label: str, changes: dict) -> tuple[dict, dict]:
    """``(what changed, what the system wrote down)``."""
    own = fields_of(label)
    if not own:
        return changes, {}
    return ({k: v for k, v in changes.items() if k not in own},
            {k: v for k, v in changes.items() if k in own})


_DETAIL_KEY = "audit:changelog_detail"


def everything() -> bool:
    """Is **Change log detail** on *Everything*? Asked on every sync, so the
    answer is kept for a minute; saving the settings renews it. Every save goes
    through here, so without Redis (an install, a restart) it is read each time."""
    said = _without_redis(lambda: cache.get(_DETAIL_KEY))
    if said is None:
        from core.models import DeploymentSettings

        said = DeploymentSettings.objects.filter(pk=1).values_list(
            "changelog_detail", flat=True).first() or "changes"
        _without_redis(lambda: cache.set(_DETAIL_KEY, said, 60))
    return said == "everything"


def _without_redis(ask):
    """What the cache says, or None when it can't be reached."""
    try:
        return ask()
    except (RedisError, ConnectionInterrupted):
        return None


def forget(**_kw) -> None:
    from .cleanup import forget_count

    _without_redis(lambda: cache.delete(_DETAIL_KEY))
    # Which entries may go depends on the settings.
    _without_redis(forget_count)


# ─── What an entry may weigh ─────────────────────────────────────────────────

#: A value larger than this, serialised, is replaced by what it was: the keys
#: and size of a structure, the start and length of a text.
VALUE_LIMIT = 8 * 1024
#: One copy of the object, or the diff, weighs at most this: past it the
#: largest values are replaced too.
ENTRY_LIMIT = 64 * 1024
#: The same for a routine entry, of which there are many.
ROUTINE_VALUE_LIMIT = 512
#: Texts whose earlier versions are read back from the log (api.text_versions).
WHOLE: dict[str, frozenset[str]] = {
    "api.exporttemplate": frozenset({"template_code"}),
    "api.labeltemplate": frozenset({"template_html"}),
    "scripting.script": frozenset({"source"}),
}
_TEXT_START = 200
_KEYS_NAMED = 50


def _size(value) -> int:
    return len(json.dumps(value, separators=(",", ":"), default=str,
                          ensure_ascii=False).encode())


def _cut(value, size: int, *, start: bool):
    if isinstance(value, str):
        said = f"{len(value):,} characters"
        return f"{value[:_TEXT_START]}… ({said})" if start else said
    keys = sorted(map(str, value)) if isinstance(value, dict) else []
    more = [f"… {len(keys) - _KEYS_NAMED} more"] if len(keys) > _KEYS_NAMED else []
    return {"keys": keys[:_KEYS_NAMED] + more, "bytes": size}


def _fit(values: dict, whole, limit: int, *, start: bool) -> dict:
    """``values`` with the large ones replaced, so that together they weigh at
    most :data:`ENTRY_LIMIT` (:data:`WHOLE` texts aside)."""
    sizes = {k: _size(v) for k, v in values.items() if k not in whole}
    out, total = dict(values), sum(sizes.values())
    for keep_start in dict.fromkeys((start, False)):
        for name in sorted(sizes, key=sizes.get, reverse=True):
            if sizes[name] <= limit and total <= ENTRY_LIMIT:
                break
            if not isinstance(values[name], (str, dict, list)) or sizes[name] < 100:
                continue
            cut = _cut(values[name], _size(values[name]), start=keep_start)
            total += _size(cut) - sizes[name]
            out[name], sizes[name] = cut, _size(cut)
    return out


def fit_row(label: str, row: dict | None) -> dict | None:
    """A copy of the object as the log keeps it."""
    if row is None:
        return None
    return _fit(row, WHOLE.get(label, _NONE), VALUE_LIMIT, start=True)


def fit_changes(label: str, changes: dict, *, routine: bool = False) -> dict:
    """The diff as the log keeps it. A side that was cut is marked, so nobody
    compares it with a stored value (api.edit_version)."""
    whole = WHOLE.get(label, _NONE)
    sides = {(f, s): d[s] for f, d in changes.items() for s in ("old", "new") if s in d}
    kept = _fit(sides, {(f, s) for f in whole for s in ("old", "new")},
                ROUTINE_VALUE_LIMIT if routine else VALUE_LIMIT, start=not routine)
    out = {}
    for field, diff in changes.items():
        out[field] = {**diff, **{s: kept[field, s] for s in ("old", "new") if s in diff}}
        if any(kept[field, s] is not diff[s] for s in ("old", "new") if s in diff):
            out[field]["cut"] = True
    return out
