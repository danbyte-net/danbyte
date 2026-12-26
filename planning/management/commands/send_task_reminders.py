"""Send each user their personal "your work" email.

Run daily by the scheduler (job ``task-reminders``). One mail per user with overdue / due-today / due-this-week
tasks - assigned to them, or unclaimed in one of their teams' queues - and
late deliveries and planned changes they are responsible for, and no mail at all when there is nothing to say. Deliveries
newly late are told once first (deliveries.notify.tell_late). Users opt out with the
``notify_task_due`` preference.

    manage.py send_task_reminders
"""
from __future__ import annotations

from django.core.management.base import BaseCommand

from core.scheduled_runs import record_run


class Command(BaseCommand):
    help = "Email each user their overdue and upcoming tasks (daily reminder)."

    def handle(self, *args, **opts):
        with record_run("task_reminders", "Task reminders") as run:
            from deliveries.notify import tell_late
            from planning.approval import tell_quiet
            from planning.notifications import send_due_reminders, tell_late_changes
            from planning.undo import clean_up

            # Late deliveries are told once, then listed in the daily mail.
            late = tell_late()
            if late:
                run.note(f"told about {late} late deliveries", count=late)
            # So are late planned changes without a task, to their person.
            late_changes = tell_late_changes()
            if late_changes:
                run.note(f"told about {late_changes} late planned changes",
                         count=late_changes)
            # And change sets nobody touched for a month, to their people.
            quiet = tell_quiet()
            if quiet:
                run.note(f"told about {quiet} quiet change sets", count=quiet)
            # A merge can be undone for a month; then its copy goes.
            dropped = clean_up()
            if dropped:
                run.note(f"forgot {dropped} copies of merged change sets", count=dropped)
            sent = send_due_reminders()
            if sent:
                run.note(f"sent {sent} reminder(s)", count=sent)
            else:
                run.skip("nobody has overdue or upcoming tasks")
            self.stdout.write(f"sent {sent} reminder(s)")
