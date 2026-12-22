"""The second person on a change set (#582).

A tenant can ask for one (``TenantSettings.change_sets_need_approval``, off by
default). Then a set is submitted, somebody who changed nothing in it approves
it or sends it back with a comment, and only an approved set merges.

* Nobody who added, edited or took out a change may approve, nor who started
  the set - superusers included.
* Approving is a run of the whole set as the approver, undone. So they can
  approve only what they could change themselves, at their sites, by the same
  checks as a save and not by a second list of rules.
* Any change afterwards withdraws the approval (:func:`withdraw`), and what is
  merged must come out exactly as it was approved.
* ``merge_unapproved`` gets past all of it, with a reason. That is written on
  the set and in the change log, and told to everybody who could have approved.
"""
from __future__ import annotations

import logging
from datetime import timedelta

from django.db import transaction
from django.db.models import F, Q
from django.utils import timezone
from rest_framework.exceptions import PermissionDenied, ValidationError

from auth_api import rbac

from .change_set_access import SLUG
from .models import ChangeSet, ChangeSetEvent, ChangeSetState

log = logging.getLogger(__name__)

Kind = ChangeSetEvent.Kind

#: A set nothing happened to for this long: its people are told, once per
#: quiet stretch.
QUIET_DAYS = 30


def required(tenant) -> bool:
    from core.models import TenantSettings

    return bool(TenantSettings.objects.filter(tenant=tenant)
                .values_list("change_sets_need_approval", flat=True).first())


def note(cs, kind, user=None, comment="") -> ChangeSetEvent:
    return ChangeSetEvent.objects.create(
        change_set=cs, kind=kind, user=user, comment=comment,
        user_name=user.get_username() if user is not None else "")


def clear(cs) -> None:
    """Back to open, without the marks of the round that ended."""
    cs.state = ChangeSetState.OPEN
    cs.submitted_at = cs.submitted_by = None
    cs.approved_at = cs.approved_by = None
    cs.approved_token = ""


CLEARED = ["state", "submitted_at", "submitted_by", "approved_at", "approved_by",
           "approved_token", "updated_at"]


def withdraw(cs, user, why="") -> None:
    """Something in the set changed: what was submitted or approved is not
    what it holds now. ``cs`` is locked by the caller."""
    if cs.state == ChangeSetState.APPROVED and not why:
        by = cs.approved_by.get_username() if cs.approved_by_id else "somebody"
        why = f"The set was changed after {by} approved it."
    elif not why:
        why = "The set was changed after it was submitted."
    clear(cs)
    cs.save(update_fields=CLEARED)
    note(cs, Kind.WITHDRAWN, user, why)


def why_not(user, tenant, cs) -> str:
    """Why ``user`` may not be this set's second person, or "". Whether each
    change is within their rights only the run tells (:func:`approve`)."""
    if not rbac.has_action(user, tenant, SLUG, "approve"):
        return "You need the right to approve change sets."
    if (cs.created_by_id == user.pk or cs.editors.filter(pk=user.pk).exists()
            or cs.changes().filter(created_by=user).exists()):
        return "You worked on this set, so somebody else must approve it."
    return ""


# ─── The steps ───────────────────────────────────────────────────────────────

def _locked(change_set, states, wrong):
    cs = ChangeSet.objects.select_for_update().get(pk=change_set.pk)
    if cs.state not in states:
        raise ValidationError(wrong.format(name=cs.name, state=cs.get_state_display().lower()))
    return cs


@transaction.atomic
def submit(tenant, user, change_set) -> ChangeSet:
    if not required(tenant):
        raise ValidationError("Change sets are merged without approval here.")
    cs = _locked(change_set, [ChangeSetState.OPEN], "{name} is {state}.")
    if not cs.review or cs.review_revision != cs.revision or not cs.review.get("ok"):
        raise ValidationError("Review it first. Only a set that can be merged is submitted.")
    cs.state = ChangeSetState.SUBMITTED
    cs.submitted_at, cs.submitted_by = timezone.now(), user
    cs.save(update_fields=["state", "submitted_at", "submitted_by", "updated_at"])
    note(cs, Kind.SUBMITTED, user)
    _tell(told_submitted, cs, user)
    return cs


def approve(tenant, user, change_set, *, token, outer=None, **how) -> ChangeSet:
    """Run the set as the approver, and approve it when it comes out as the
    review they looked at."""
    from . import change_sets as engine

    blocked = why_not(user, tenant, change_set)
    if blocked:
        raise PermissionDenied(blocked)
    report, revision = engine.run_undone(tenant, user, change_set, outer=outer, **how)
    if not report["ok"]:
        bad = next((r for r in report["rows"] if r["errors"] or r["conflicts"]), None)
        said = " ".join(report["errors"])
        if bad is not None:
            said = f"{bad['name']}: " + (" ".join(bad["errors"])
                                         or "its live value changed meanwhile.")
        raise ValidationError(f"You can't approve this. {said}")
    if report["token"] != token:
        raise engine.NotReviewed
    with transaction.atomic():
        cs = _locked(change_set, [ChangeSetState.SUBMITTED],
                     "{name} is {state}, not waiting for approval.")
        # Asked again under the lock: they may have changed it since.
        blocked = why_not(user, tenant, cs)
        if blocked:
            raise PermissionDenied(blocked)
        if cs.revision != revision:
            raise engine.NotReviewed
        cs.state = ChangeSetState.APPROVED
        cs.approved_at, cs.approved_by = timezone.now(), user
        cs.approved_token = report["token"]
        cs.save(update_fields=["state", "approved_at", "approved_by", "approved_token",
                               "updated_at"])
        note(cs, Kind.APPROVED, user)
        _tell(told_approved, cs, user)
    return cs


@transaction.atomic
def send_back(tenant, user, change_set, comment) -> ChangeSet:
    comment = str(comment or "").strip()
    if not comment:
        raise ValidationError({"comment": "Say what has to change."})
    if not rbac.has_action(user, tenant, SLUG, "approve"):
        raise PermissionDenied("You need the right to approve change sets.")
    cs = _locked(change_set, [ChangeSetState.SUBMITTED, ChangeSetState.APPROVED],
                 "{name} is {state}, not waiting for approval.")
    # Read before they are cleared: whoever submitted it hears of it.
    submitter = cs.submitted_by_id
    clear(cs)
    cs.save(update_fields=CLEARED)
    note(cs, Kind.SENT_BACK, user, comment[:2000])
    _tell(told_sent_back, cs, user, comment[:400], submitter)
    return cs


# ─── Who hears of it ─────────────────────────────────────────────────────────

def holders(tenant, slug: str, action: str):
    """The active people of ``tenant`` a grant gives ``action`` on ``slug``.
    Superusers hold everything and are not looked up here."""
    from django.contrib.auth import get_user_model

    from auth_api.models import ObjectPermission
    from auth_api.object_types import grant_covers
    from auth_api.people_api import member_q

    users, groups = set(), set()
    perms = (ObjectPermission.objects.filter(enabled=True)
             .filter(Q(tenants=None) | Q(tenants=tenant))
             .prefetch_related("users", "groups").distinct())
    for p in perms:
        if action in (p.actions or []) and grant_covers(p.object_types, slug):
            users |= {u.pk for u in p.users.all()}
            groups |= {g.pk for g in p.groups.all()}
    return get_user_model().objects.filter(is_active=True).filter(
        Q(pk__in=users) | Q(groups__in=groups)).filter(member_q(tenant)).distinct()


def approvers(cs) -> list:
    """Who can be this set's second person, as far as the grants tell: they
    hold ``approve``, worked on nothing in it, and a grant limited to sites
    reaches every change. With no such grant anywhere, the superusers."""
    from django.contrib.auth import get_user_model

    from .access import plan_scope

    people = get_user_model().objects.filter(is_active=True)
    found = holders(cs.tenant, SLUG, "approve")
    sites = set(cs.changes().values_list("object_site_id", flat=True))

    def reaches(user):
        scope = plan_scope(user, cs.tenant, "approve", SLUG)
        return scope is None or sites <= scope

    out = [u for u in found if not why_not(u, cs.tenant, cs) and reaches(u)]
    return out or [u for u in people.filter(is_superuser=True) if not why_not(u, cs.tenant, cs)]


def workers(cs, *more) -> list:
    """Who worked on the set and still may see it."""
    from django.contrib.auth import get_user_model

    ids = {cs.created_by_id, *more, *cs.editors.values_list("pk", flat=True)} - {None}
    return [u for u in get_user_model().objects.filter(pk__in=ids, is_active=True)
            if rbac.has_action(u, cs.tenant, SLUG, "view")]


def _tell(func, cs, user, *args) -> None:
    from .notifications import enqueue

    ids = (str(cs.pk), user.pk if user is not None else None, *args)
    transaction.on_commit(lambda: enqueue(func, *ids))


def _load(set_id, actor_id):
    from django.contrib.auth import get_user_model

    cs = ChangeSet.objects.filter(pk=set_id).select_related(
        "tenant", "created_by", "approved_by", "merged_by").first()
    actor = get_user_model().objects.filter(pk=actor_id).first() if actor_id else None
    return cs, actor, actor.get_username() if actor else "Somebody"


def told_submitted(set_id, actor_id) -> None:
    cs, actor, who = _load(set_id, actor_id)
    if cs is None or cs.state != ChangeSetState.SUBMITTED:
        return
    _send(approvers(cs), cs, actor, "change_set_submitted",
          f"Waits for your approval: {cs.name}", f"{who} submitted it. {_size(cs)}")


def told_approved(set_id, actor_id) -> None:
    cs, actor, who = _load(set_id, actor_id)
    if cs is None or cs.state != ChangeSetState.APPROVED:
        return
    _send(workers(cs, cs.submitted_by_id), cs, actor, "change_set_approved",
          f"Approved: {cs.name}", f"{who} approved it. It can be merged.")


def told_sent_back(set_id, actor_id, comment, submitter=None) -> None:
    cs, actor, who = _load(set_id, actor_id)
    if cs is not None:
        _send(workers(cs, submitter), cs, actor, "change_set_sent_back",
              f"Sent back: {cs.name}", f"{who}: {comment}")


def told_unapproved(set_id, actor_id) -> None:
    cs, actor, who = _load(set_id, actor_id)
    if cs is not None and cs.state == ChangeSetState.MERGED:
        _send(approvers(cs), cs, actor, "change_set_unapproved",
              f"Merged without approval: {cs.name}", f"{who}: {cs.merge_reason}")


def told_past_rule(set_id, actor_id, rules, reason, unapproved="") -> None:
    """It went live past ``rules`` that block, and perhaps without approval
    too: one message for both."""
    cs, actor, who = _load(set_id, actor_id)
    if cs is None or cs.state != ChangeSetState.MERGED:
        return
    title, body = f"Merged past a rule: {cs.name}", f"{who}, past {', '.join(rules)}: {reason}"
    if unapproved:
        title = f"Merged without approval and past a rule: {cs.name}"
        if unapproved != reason:
            body += f"\nWithout approval: {unapproved}"
    _send(approvers(cs), cs, actor, "change_set_past_rule", title, body)


def _size(cs) -> str:
    n = cs.changes().count()
    return f"{n} change{'s' if n != 1 else ''}."


def _send(users, cs, actor, kind, title, body) -> None:
    """The bell for each, and a mail to whoever wants one."""
    from auth_api import user_prefs
    from core import email as ek
    from core.models import DeploymentSettings, Notification

    users = [u for u in users if actor is None or u.pk != actor.pk]
    if not users:
        return
    path = f"/change-sets/{cs.pk}"
    Notification.push(users, kind=kind, title=title[:200], body=body[:500], url=path,
                      tenant=cs.tenant, actor=actor)
    dep = DeploymentSettings.load()
    base = (dep.public_base_url or "").rstrip("/")
    html = ek.paragraph(ek.escape(body))
    text = [title, "", body]
    if base:
        html += ek.email_button(f"{base}{path}", "Open the change set")
        text += ["", f"{base}{path}"]
    page = ek.render_layout(title, html, deployment_name=dep.deployment_name or "Danbyte",
                            kicker="Change sets", preheader=body[:120])
    for user in users:
        if (user.email or "").strip() and user_prefs.get(user, "notify_change_sets"):
            ek.send_html_email(title, [user.email], html_body=page,
                               text_body="\n".join(text), tenant=cs.tenant, reader=user)


def tell_quiet(now=None) -> int:
    """Sets nothing happened to for QUIET_DAYS: whoever worked on them is told
    once, and again only after something happened. One waiting for approval is
    told to the approvers too. Returns how many sets."""
    now = now or timezone.now()
    before = now - timedelta(days=QUIET_DAYS)
    told = 0
    for cs in (ChangeSet.objects.filter(state__in=ChangeSetState.live(), updated_at__lt=before)
               .filter(Q(reminded_at=None) | Q(reminded_at__lt=F("updated_at")))
               .select_related("tenant")):
        people = {u.pk: u for u in workers(cs)}
        body = f"Nothing happened to it for {QUIET_DAYS} days. Merge it, or close it."
        if cs.state == ChangeSetState.SUBMITTED:
            people |= {u.pk: u for u in approvers(cs)}
            body = f"It has been waiting for approval for {QUIET_DAYS} days."
        try:
            _send(list(people.values()), cs, None, "change_set_quiet",
                  f"Still open: {cs.name}", body)
        except Exception:  # noqa: BLE001 - one bad mail must not stop the rest
            log.exception("could not remind about change set %s", cs.pk)
            continue
        ChangeSet.objects.filter(pk=cs.pk).update(reminded_at=now)
        told += 1
    return told
