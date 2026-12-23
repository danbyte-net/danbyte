"""Backup and restore notifications.

A schedule names the notification channels that hear about its runs; a
failed run of any kind also mails the deployment digest recipients. Manual
runs that succeed notify nobody - the person who clicked is watching.
"""
from __future__ import annotations

import logging
import re

from monitoring.notify import About, notify_plain

log = logging.getLogger(__name__)


def _channels(schedule):
    if schedule is None:
        return []
    return list(schedule.notify_channels.filter(enabled=True))


def digest_recipients() -> list[str]:
    from core.models import DeploymentSettings

    raw = DeploymentSettings.load().digest_recipients or ""
    return [r for r in re.split(r"[,\s]+", raw) if r]


def admin_mail(about: About):
    """The mail to the people on the deployment's digest list."""
    from auth_api.user_prefs import Clock
    from core import email as ek

    clock = Clock()
    return ek.compose(
        about.subject, about.lead,
        ek.facts([(r[0], r[1](clock) if callable(r[1]) else r[1], *r[2:]) for r in about.facts]),
        path=about.path, action=about.action, kicker=about.kicker,
        why="This address is on the installation's digest list.",
        off=ek.Off("/settings/monitoring?scope=deployment#email-digest", "Change who gets it",
                   "Settings, Monitoring, Email digest"))


def backup_about(backup) -> About:
    ok = backup.status == "success"
    what = backup.schedule.name if backup.schedule_id else backup.get_kind_display()
    return About(
        subject=f"Backup completed: {backup.filename or what}" if ok else f"Backup failed: {what}",
        lead="The backup is made and stored." if ok else
             "No backup was made. Correct what is wrong below and run it again.",
        facts=[("Backup", what), ("File", backup.filename),
               ("Contains", ", ".join(backup.components)), ("Stored at", backup.target.name),
               ("Size", f"{(backup.size or 0) / 2**20:.0f} MB" if ok else ""),
               ("Started", lambda clock: clock.at(backup.started_at or backup.created_at)),
               ("Failed at", "" if ok else _failed_step(backup.steps)),
               ("Error", "" if ok else backup.error)],
        path="/settings/backups", action="Open backups", kicker="Backups")


def restore_about(run) -> About:
    ok = run.status == "success"
    return About(
        subject=f"Restore {'completed' if ok else 'failed'}: {run.backup.filename}",
        lead="The backup is restored and Danbyte runs again." if ok else
             "The restore did not finish. Look at what is wrong below before you try again."
             + (" The state from before it is kept as a protected backup."
                if run.safety_backup_id else ""),
        facts=[("Backup", run.backup.filename), ("Restored" if ok else "To restore",
                                                 ", ".join(run.components)),
               ("Failed at", "" if ok else _failed_step(run.steps)),
               ("Error", "" if ok else run.error)],
        path="/settings/backups", action="Open backups", kicker="Backups")


def _mail_admins(about: About) -> None:
    recipients = digest_recipients()
    if not recipients:
        return
    from core import email as ek

    try:
        ek.send_mail(admin_mail(about), recipients)
    except Exception:  # noqa: BLE001 - a mail failure must not fail the run
        log.exception("backup admin mail failed")


def _failed_step(steps: list) -> str:
    for s in reversed(steps or []):
        if s.get("status") == "failed":
            return str(s.get("name") or "")
    return ""


def notify_backup(backup) -> None:
    ok = backup.status == "success"
    if ok and backup.kind == "manual":
        return
    label = backup.filename or backup.get_kind_display().lower()
    if ok:
        subject = f"Backup completed: {label}"
        size = f"{(backup.size or 0) / 2**20:.0f} MB"
        text = f"{', '.join(backup.components)} · {size} · {backup.target.name}"
    else:
        subject = f"Backup failed: {label}"
        step = _failed_step(backup.steps)
        text = f"Step {step}: {backup.error}" if step else backup.error
    payload = {
        "kind": "backup", "kicker": "Backups", "backup_id": str(backup.id), "status": backup.status,
        "components": list(backup.components), "size": backup.size, "target": backup.target.name,
        "error": backup.error, "severity": "info" if ok else "critical",
        "dedup_key": f"backup-{backup.id}",
    }
    about = backup_about(backup)
    for ch in _channels(backup.schedule):
        notify_plain(ch, subject, text, payload, about=about)
    if not ok:
        _mail_admins(about)


def notify_restore(run) -> None:
    ok = run.status == "success"
    label = run.backup.filename
    if ok:
        subject = f"Restore completed: {label}"
        text = f"{', '.join(run.components)} restored; the site is back."
    else:
        subject = f"Restore failed: {label}"
        step = _failed_step(run.steps)
        text = f"Step {step}: {run.error}" if step else run.error
        if run.safety_backup_id:
            text += " The state from before the restore is kept as a protected backup."
    payload = {
        "kind": "restore", "kicker": "Backups", "restore_id": str(run.id), "status": run.status,
        "components": list(run.components), "backup_id": str(run.backup_id), "error": run.error,
        "severity": "info" if ok else "critical", "dedup_key": f"restore-{run.id}",
    }
    about = restore_about(run)
    for ch in _channels(run.backup.schedule):
        notify_plain(ch, subject, text, payload, about=about)
    if not ok:
        _mail_admins(about)
