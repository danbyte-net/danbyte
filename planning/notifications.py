"""Personal task emails - assignment, team queue, comments, @mentions.

One module owns who hears about a task event and how the mail reads, so the
viewset and journal hooks stay one-liners. Delivery is enqueued on the low RQ
queue (falling back to inline when Redis is down) and every recipient passes
an allowlist: active user, an email address on file, membership of the task's
tenant, and the matching notification preference left on (auth_api.user_prefs
``notify_task_*`` keys - each user can switch any of these off).

These are *personal* mails - one message per recipient, never a shared To:
line - distinct from the deployment-wide daily digest.
"""
from __future__ import annotations

import logging
import re

log = logging.getLogger(__name__)

#: @username - usernames may carry dots, dashes, +, @ (email-style logins).
#: The trailing strip below keeps "thanks @rene." from eating the period.
MENTION_RE = re.compile(r"@([A-Za-z0-9_.@+-]+)")


def parse_mentions(text: str, tenant, author=None):
    """The tenant's active users actually @named in ``text`` (case-insensitive,
    matched against real usernames - "@everyone" or a typo matches nobody).
    Only people ``author`` sees: a guess at a hidden name reaches nobody."""
    from django.contrib.auth import get_user_model

    names = {m.rstrip(".,:;!?").lower() for m in MENTION_RE.findall(text or "")}
    names.discard("")
    if not names:
        return []
    User = get_user_model()
    qs = User.objects.filter(is_active=True, profile__tenants=tenant)
    if author is not None:
        from auth_api.people_scope import seen_members

        qs = qs.filter(seen_members(tenant, author))
    return [u for u in qs if u.username.lower() in names]


def _eligible(user, task) -> bool:
    """The base recipient gate: active, and able to see the task's tenant.
    This is what the in-app bell uses - email adds its own conditions."""
    if not user.is_active:
        return False
    if user.is_superuser:
        return True
    profile = getattr(user, "profile", None)
    return profile is not None and profile.tenants.filter(pk=task.tenant_id).exists()


def _wants(user, task, pref_key: str) -> bool:
    """Fail-closed email gate: eligible, has an address, preference left on."""
    from auth_api import user_prefs

    if not (user.email or "").strip() or not _eligible(user, task):
        return False
    try:
        return bool(user_prefs.get(user, pref_key))
    except KeyError:
        return False


def _push_bell(users, task, *, kind, title, body="", actor=None):
    """In-app rows for the topbar bell - always on, unlike the mails."""
    from core.models import Notification

    eligible = [u for u in users if _eligible(u, task)]
    if eligible:
        Notification.push(
            eligible, kind=kind, title=title, body=body,
            url=f"/planning/{task.board_id}/tasks/{task.id}",
            tenant=task.tenant, actor=actor,
        )


def _task_context(task):
    from core.models import DeploymentSettings

    dep = DeploymentSettings.load()
    base = (dep.public_base_url or "").rstrip("/")
    url = f"{base}/planning/{task.board_id}/tasks/{task.id}" if base else ""
    return dep, url


def _send(task, users, subject: str, body_html: str, text_lines: list[str], url: str):
    """One personal mail per recipient - addresses are never shared."""
    from core import email as ek

    dep, _ = _task_context(task)
    if url:
        # Rebind, never mutate - callers reuse the same body/lines for the
        # mention mail and the comment fan-out.
        body_html = body_html + ek.email_button(url, "Open the task")
        text_lines = [*text_lines, "", url]
    html = ek.render_layout(
        subject, body_html,
        deployment_name=dep.deployment_name or "Danbyte",
        kicker="Planning", preheader=task.title,
    )
    text = "\n".join(text_lines)
    for user in users:
        ek.send_html_email(
            subject, [user.email], html_body=html, text_body=text,
            tenant=task.tenant, reader=user,
        )


def _task_facts_html(task):
    from core import email as ek

    rows = [("Board", task.board.name), ("Status", task.status.name)]
    if task.due_date:
        rows.append(("Due", task.due_date.isoformat()))
    if task.assigned_group_id:
        rows.append(("Team", task.assigned_group.name))
    return ek.kv_table(rows)


# ─── The events (run in a worker - ids in, fresh reads inside) ─────────────

def send_assigned(task_id, user_ids, actor_id):
    """You were put on a task."""
    from django.contrib.auth import get_user_model

    from core import email as ek

    from .models import Task

    task = Task.objects.filter(pk=task_id).select_related(
        "board", "status", "assigned_group", "tenant"
    ).first()
    if task is None:
        return
    User = get_user_model()
    actor = User.objects.filter(pk=actor_id).first()
    who = actor.get_username() if actor else "someone"
    added = [u for u in User.objects.filter(pk__in=user_ids) if u.pk != actor_id]
    _push_bell(
        added, task, kind="task_assigned",
        title=f"Assigned to you: {task.title}",
        body=f"{who} · {task.board.name}", actor=actor,
    )
    recipients = [u for u in added if _wants(u, task, "notify_task_assigned")]
    if not recipients:
        return
    _, url = _task_context(task)
    body = ek.paragraph(f"{who} assigned you: {task.title}") + _task_facts_html(task)
    _send(
        task, recipients, f"Assigned to you: {task.title}", body,
        [f"{who} assigned you: {task.title}",
         f"Board: {task.board.name} · Status: {task.status.name}"
         + (f" · Due {task.due_date}" if task.due_date else "")],
        url,
    )


def send_queued(task_id, group_id, actor_id):
    """A task landed in your team's queue (and nobody owns it yet)."""
    from django.contrib.auth.models import Group

    from core import email as ek

    from .models import Task

    task = Task.objects.filter(pk=task_id).select_related(
        "board", "status", "assigned_group", "tenant"
    ).first()
    group = Group.objects.filter(pk=group_id).first()
    if task is None or group is None:
        return
    already = set(task.assignees.values_list("pk", flat=True))
    members = [
        u for u in group.user_set.all()
        if u.pk != actor_id and u.pk not in already
    ]
    from django.contrib.auth import get_user_model

    actor = get_user_model().objects.filter(pk=actor_id).first()
    _push_bell(
        members, task, kind="task_queued",
        title=f"New in {group.name}: {task.title}",
        body=task.board.name, actor=actor,
    )
    recipients = [u for u in members if _wants(u, task, "notify_task_queue")]
    if not recipients:
        return
    _, url = _task_context(task)
    body = ek.paragraph(
        f"{task.title} was queued on {group.name}."
        + ("" if already else " Nobody has picked it up yet.")
    ) + _task_facts_html(task)
    _send(
        task, recipients, f"New in {group.name}: {task.title}", body,
        [f"Queued on {group.name}: {task.title}",
         f"Board: {task.board.name} · Status: {task.status.name}"],
        url,
    )


def send_commented(task_id, entry_id, actor_id, mentioned_ids):
    """A comment landed on a task you're involved in - or you were @named."""
    from django.contrib.auth import get_user_model

    from audit.models import JournalEntry
    from core import email as ek

    from .models import Task

    task = Task.objects.filter(pk=task_id).select_related(
        "board", "status", "assigned_group", "tenant"
    ).first()
    entry = JournalEntry.objects.filter(pk=entry_id).first()
    if task is None or entry is None:
        return
    User = get_user_model()
    who = entry.author_name or "someone"
    excerpt = (entry.comments or "").strip()
    if len(excerpt) > 400:
        excerpt = excerpt[:400] + "…"
    _, url = _task_context(task)

    mentioned = set(mentioned_ids or [])
    body_base = ek.paragraph(f"{who} on {task.title}:") + ek.callout(
        excerpt, "info", label="Comment"
    )
    text_base = [f"{who} commented on: {task.title}", "", excerpt]

    # @mentions get their own, stronger mail; they are then excluded from the
    # plain comment fan-out so nobody is told twice.
    actor = User.objects.filter(pk=actor_id).first()
    mention_candidates = [
        u for u in User.objects.filter(pk__in=mentioned) if u.pk != actor_id
    ]
    _push_bell(
        mention_candidates, task, kind="task_mention",
        title=f"{who} mentioned you: {task.title}",
        body=excerpt, actor=actor,
    )
    mention_users = [
        u for u in mention_candidates if _wants(u, task, "notify_task_mentions")
    ]
    if mention_users:
        _send(task, mention_users,
              f"{who} mentioned you: {task.title}", body_base, text_base, url)

    involved = set(task.assignees.values_list("pk", flat=True))
    if task.created_by_id:
        involved.add(task.created_by_id)
    involved |= set(
        JournalEntry.objects.filter(
            object_type="planning.task", object_id=str(task.pk)
        ).values_list("created_by_id", flat=True)
    )
    involved -= {None, actor_id}
    involved -= mentioned
    comment_candidates = list(User.objects.filter(pk__in=involved))
    _push_bell(
        comment_candidates, task, kind="task_comment",
        title=f"New comment on: {task.title}",
        body=f"{who}: {excerpt}", actor=actor,
    )
    comment_users = [
        u for u in comment_candidates if _wants(u, task, "notify_task_comments")
    ]
    if comment_users:
        _send(task, comment_users,
              f"New comment on: {task.title}", body_base, text_base, url)


# ─── Planned changes without a task ────────────────────────────────────────
#
# A change in a task is the task's: its people hear through the task. A change
# on its own has a responsible person, who gets the bell when given it, the
# daily mail while it is due, and one bell and mail the day it is late.

CHANGE_URL = "/planning?person=me"


def _change_eligible(user, pc) -> bool:
    """Active, works in the change's tenant, and may view the change."""
    from auth_api import rbac

    from .access import fence
    from .models import PlannedChange

    if not user.is_active:
        return False
    if not user.is_superuser:
        profile = getattr(user, "profile", None)
        if profile is None or not profile.tenants.filter(pk=pc.tenant_id).exists():
            return False
    rows = rbac.restrict_queryset(
        PlannedChange.objects.filter(pk=pc.pk), user, pc.tenant, "plannedchange", "view"
    )
    return fence(rows, user, pc.tenant).exists()


def _change_when(pc) -> str:
    return pc.planned_for.isoformat() if pc.planned_for else "no date"


def send_change_responsible(change_id, actor_id):
    """You were made responsible for a planned change."""
    from django.contrib.auth import get_user_model

    from core.models import Notification

    from .models import PlannedChange, PlannedChangeState

    pc = PlannedChange.objects.filter(pk=change_id).select_related(
        "responsible", "tenant"
    ).first()
    if pc is None or pc.state != PlannedChangeState.PLANNED or pc.responsible is None:
        return
    if pc.responsible_id == actor_id or not _change_eligible(pc.responsible, pc):
        return
    actor = get_user_model().objects.filter(pk=actor_id).first()
    Notification.push(
        [pc.responsible], kind="change_responsible",
        title=f"Planned change for you: {pc.label}",
        body=f"{actor.get_username() if actor else 'someone'} · {_change_when(pc)}",
        url=CHANGE_URL, tenant=pc.tenant, actor=actor,
    )


def send_past_rule(change_id, actor_id, rules, reason):
    """A planned change was applied past compliance rules that block: the bell
    for its task's assignees (or whoever is responsible for it) and for the
    people who keep the rules, never for who did it. A rule keeper who may not
    see the change hears of the rule only. ``rules``: ``[[id, name], ...]``."""
    from django.contrib.auth import get_user_model

    from core.models import Notification

    from .approval import holders
    from .models import PlannedChange
    from .planned_changes import resolve_target

    pc = PlannedChange.objects.filter(pk=change_id).select_related(
        "task", "tenant", "responsible").first()
    if pc is None:
        return
    User = get_user_model()
    actor = User.objects.filter(pk=actor_id).first()
    who = actor.get_username() if actor else "someone"
    mine = list(pc.task.assignees.all()) if pc.task else [pc.responsible]
    keepers = list(holders(pc.tenant, "compliancerule", "change"))
    if not keepers:
        keepers = list(User.objects.filter(is_active=True, is_superuser=True))
    # An edit's label is its fields; the bell says whose.
    obj = resolve_target(pc)
    what = str(obj) if obj is not None else pc.label
    title = f"Applied past a rule: {', '.join(name for _id, name in rules)}"
    people = {u.pk: u for u in [*mine, *keepers] if u is not None and u.pk != actor_id}
    for user in people.values():
        sees = _change_eligible(user, pc)
        if not sees and user not in keepers:
            continue
        url = f"/compliance-rules/{rules[0][0]}"
        if sees and pc.task:
            url = f"/planning/{pc.task.board_id}/tasks/{pc.task.pk}"
        Notification.push(
            [user], kind="change_past_rule", title=title,
            body=f"{who} on {what}: {reason}" if sees else f"{who}: {reason}",
            url=url, tenant=pc.tenant, actor=actor)


def tell_late_changes(today=None) -> int:
    """Open changes without a task past their date: the responsible person
    is told once (bell, and mail by the ``notify_task_due`` preference).
    Returns how many were told."""
    from django.utils import timezone

    from auth_api import user_prefs
    from core import email as ek
    from core.models import DeploymentSettings, Notification

    from .models import PlannedChange, PlannedChangeState

    today = today or timezone.localdate()
    told = 0
    dep = None
    rows = PlannedChange.objects.filter(
        state=PlannedChangeState.PLANNED, task__isnull=True,
        responsible__isnull=False, planned_for__lt=today, late_told_on__isnull=True,
    ).select_related("responsible", "tenant")
    for pc in rows:
        user = pc.responsible
        if _change_eligible(user, pc):
            title = f"Planned change is late: {pc.label}"
            Notification.push([user], kind="change_late", title=title,
                              body=f"Planned for {_change_when(pc)}",
                              url=CHANGE_URL, tenant=pc.tenant)
            if (user.email or "").strip() and user_prefs.get(user, "notify_task_due"):
                dep = dep or DeploymentSettings.load()
                base = (dep.public_base_url or "").rstrip("/")
                body = ek.paragraph(ek.escape(title)) + ek.kv_table([
                    ("Planned for", _change_when(pc)),
                    ("Changes", ek.escape(", ".join(
                        str(d.get("label") or d.get("field")) for d in pc.display or []))),
                ])
                text = [title, f"Planned for {_change_when(pc)}"]
                if base:
                    body += ek.email_button(f"{base}{CHANGE_URL}", "Open planning")
                    text += ["", f"{base}{CHANGE_URL}"]
                html = ek.render_layout(
                    title, body, deployment_name=dep.deployment_name or "Danbyte",
                    kicker="Planning", preheader=title,
                )
                ek.send_html_email(title, [user.email], html_body=html,
                                   text_body="\n".join(text), tenant=pc.tenant, reader=user)
        PlannedChange.objects.filter(pk=pc.pk).update(late_told_on=today)
        told += 1
    return told


def _my_changes(user, tenant_ids, horizon):
    """Open changes without a task this person is responsible for, due by
    ``horizon`` or late, that they may still view."""
    from .models import PlannedChange, PlannedChangeState

    qs = PlannedChange.objects.filter(
        state=PlannedChangeState.PLANNED, task__isnull=True, responsible=user,
        planned_for__isnull=False, planned_for__lte=horizon,
    ).select_related("tenant").order_by("planned_for")
    if tenant_ids is not None:
        qs = qs.filter(tenant_id__in=tenant_ids)
    return [pc for pc in qs[:50] if _change_eligible(user, pc)]


def send_due_reminders(today=None) -> int:
    """The daily personal "your work" mail - overdue, due today, due this week.

    One email per user, and only when there is something to say. "Your work"
    is the same definition the dashboard widget uses: tasks you're assigned,
    plus unclaimed tasks sitting in one of your teams' queues. Returns the
    number of emails sent (the command logs it)."""
    from datetime import timedelta

    from django.contrib.auth import get_user_model
    from django.db.models import Q
    from django.utils import timezone

    from auth_api import user_prefs
    from core import email as ek
    from core.models import DeploymentSettings

    from .models import Task

    today = today or timezone.localdate()
    horizon = today + timedelta(days=7)
    dep = DeploymentSettings.load()
    base = (dep.public_base_url or "").rstrip("/")
    User = get_user_model()
    sent = 0
    # Late deliveries, told once already (deliveries.notify.tell_late), are
    # listed here every day until they arrive.
    from deliveries.notify import late_by_user

    late_deliveries = late_by_user(today)

    for user in User.objects.filter(is_active=True).exclude(email=""):
        if not user_prefs.get(user, "notify_task_due"):
            continue
        tenant_ids = None
        if not user.is_superuser:
            profile = getattr(user, "profile", None)
            if profile is None:
                continue
            tenant_ids = list(profile.tenants.values_list("pk", flat=True))
            if not tenant_ids:
                continue
        qs = (
            Task.objects.filter(due_date__isnull=False, due_date__lte=horizon)
            .exclude(status__semantic_group__in=["completed", "cancelled"])
            .filter(
                Q(assignees=user)
                | Q(assigned_group__in=user.groups.all(), assignees__isnull=True)
            )
            .select_related("board", "status")
            .order_by("due_date")
        )
        if tenant_ids is not None:
            qs = qs.filter(tenant_id__in=tenant_ids)
        tasks = list(qs.distinct()[:50])
        late = [d for d in late_deliveries.get(user.pk, [])
                if tenant_ids is None or d.tenant_id in tenant_ids]
        changes = _my_changes(user, tenant_ids, horizon)
        if not tasks and not late and not changes:
            continue

        overdue = [t for t in tasks if t.due_date < today]
        due_today = [t for t in tasks if t.due_date == today]
        this_week = [t for t in tasks if t.due_date > today]
        counts = []
        if overdue:
            counts.append(f"{len(overdue)} overdue")
        if due_today:
            counts.append(f"{len(due_today)} due today")
        if this_week:
            counts.append(f"{len(this_week)} due this week")
        if late:
            counts.append(f"{len(late)} late " + ("delivery" if len(late) == 1
                                                   else "deliveries"))
        if changes:
            counts.append(f"{len(changes)} planned " + ("change" if len(changes) == 1
                                                        else "changes"))
        subject = "Your work: " + ", ".join(counts)

        body = ""
        if tasks:
            body += ek.stat_grid([
                (str(len(overdue)), "Overdue", "#ef4444") if overdue
                else (str(len(overdue)), "Overdue"),
                (str(len(due_today)), "Due today"),
                (str(len(this_week)), "This week"),
            ]) + ek.data_table(
                ["Task", "Board", "Due", "Status"],
                [(ek.escape(t.title), ek.escape(t.board.name), t.due_date.isoformat(),
                  ek.escape(t.status.name)) for t in tasks],
            )
            if base:
                body += ek.email_button(f"{base}/planning", "Open planning")
        if late:
            body += ek.data_table(
                ["Late delivery", "From", "To", "Due"],
                [(ek.escape(str(d)), ek.escape(d.from_name), ek.escape(d.to_name),
                  d.expected_on.isoformat()) for d in late],
            )
            if base:
                body += ek.email_button(f"{base}/deliveries", "Open deliveries")
        if changes:
            body += ek.data_table(
                ["Planned change", "Date", ""],
                [(ek.escape(pc.label), pc.planned_for.isoformat(),
                  "Late" if pc.planned_for < today else "") for pc in changes],
            )
            if base:
                body += ek.email_button(f"{base}{CHANGE_URL}", "Open planning")
        html = ek.render_layout(
            subject, body,
            deployment_name=dep.deployment_name or "Danbyte",
            kicker="Your tasks", preheader=subject,
        )
        text = "\n".join(
            [subject, ""]
            + [f"- {t.due_date} · {t.title} ({t.board.name}, {t.status.name})"
               for t in tasks]
            + [f"- {d.expected_on} · {d} late ({d.from_name} to {d.to_name})"
               for d in late]
            + [f"- {pc.planned_for} · {pc.label} (planned change)" for pc in changes]
        )
        if ek.send_html_email(subject, [user.email], html_body=html, text_body=text):
            sent += 1
    return sent


def enqueue(func, *args) -> None:
    """Run ``func`` on the low RQ queue; inline when Redis is unreachable.

    Notification delivery must never fail the write that caused it, so the
    inline fallback is also wrapped. Under the test runner everything runs
    inline - a test must never park work on the developer's live queue."""
    import sys

    if "test" in sys.argv:
        try:
            func(*args)
        except Exception:
            log.exception("task notification failed inline: %s", func.__name__)
        return
    try:
        import django_rq

        django_rq.get_queue("low").enqueue(func, *args)
    except Exception:  # noqa: BLE001 - queue down ≠ task save fails
        try:
            func(*args)
        except Exception:
            log.exception("task notification failed inline: %s", func.__name__)
