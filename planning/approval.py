"""Who approves a change set (#582).

A tenant's rules (:mod:`planning.approval_rules`, none by default) say how many
people must approve a set, and of which kind. It is submitted, they approve it
or send it back with a comment, and only then it merges.

* **Technical**: approving is a run of the whole set as the approver, undone.
  So they can approve only what they could change themselves, at their sites,
  by the same checks as a save and not by a second list of rules.
* **Business**: whether and when it goes live, by somebody who holds
  ``approve_business`` and sees every change in the set. They need no right to
  edit, and get none: this module writes nothing live for them.
* Nobody who added, edited or took out a change may approve, nor who started
  the set - superusers included, in either kind.
* Any change afterwards withdraws both (:func:`withdraw`), and what is merged
  must come out exactly as it was approved. Another risk or planned time
  withdraws the business approval (:func:`edited`).
* ``merge_unapproved`` gets past all of it, with a reason. That is written on
  the set and in the change log, and told to everybody who could have approved.
"""
from __future__ import annotations

import hashlib
import json
import logging
from dataclasses import dataclass, field
from datetime import timedelta

from django.core.cache import cache
from django.db import transaction
from django.db.models import F, Q
from django.utils import timezone
from rest_framework.exceptions import PermissionDenied, ValidationError

from auth_api import rbac
from core.told import RECENT, mail_state, why_no_mail

from . import activity, affected
from . import approval_rules as rules_
from .approval_rules import BUSINESS, TECHNICAL
from .change_set_access import SLUG
from .change_set_mail import (
    approved_words,
    ask_words,
    mail_for,
    merged_words,
    path_of,
    quiet_words,
    sent_back_words,
    withdrawn_words,
)
from .models import ChangeSet, ChangeSetApproval, ChangeSetEvent, ChangeSetRisk, ChangeSetState

log = logging.getLogger(__name__)

Kind = ChangeSetEvent.Kind

#: A set nothing happened to for this long: its people are told, once per
#: quiet stretch.
QUIET_DAYS = 30


#: The right each kind takes, on change sets.
VERB = {TECHNICAL: "approve", BUSINESS: "approve_business"}


def required(tenant) -> bool:
    """Whether the tenant has rules at all. Which of them apply to a set:
    :func:`standing`."""
    return bool(rules_.rules_of(tenant))


# ─── What a set needs, and what it has ───────────────────────────────────────

@dataclass
class Standing:
    """The approvals a set needs now, and those it has."""

    asks: list = field(default_factory=list)
    #: Per ask, the approvals that count for it.
    given: list = field(default_factory=list)
    #: Some rules are known to apply only once the set is reviewed.
    later: bool = False

    @property
    def met(self) -> bool:
        return not self.later and all(
            len(g) >= a.people for a, g in zip(self.asks, self.given, strict=True))

    def open(self, kind=None) -> list:
        """The asks still short of people."""
        return [a for a, g in zip(self.asks, self.given, strict=True)
                if len(g) < a.people and kind in (None, a.kind)]

    def wants(self, kind) -> bool:
        return any(a.kind == kind for a in self.asks)

    def as_json(self) -> list[dict]:
        return [a.as_json() for a in self.asks]


def facts_of(cs):
    """What the last review said the set touches, while it still holds."""
    if cs.review is None or cs.review_revision != cs.revision:
        return None
    return cs.review.get("touches")


def _members(group) -> set[int]:
    from django.contrib.auth import get_user_model

    return set(get_user_model().objects.filter(groups=group).values_list("pk", flat=True))


def standing(cs, *, rules=None, facts=None) -> Standing:
    """``rules`` and ``facts`` when the caller has them; else the tenant's
    rules now and the last review."""
    rules = rules_.rules_of(cs.tenant) if rules is None else rules
    if not rules:
        return Standing()
    found, later = rules_.asks(rules, facts_of(cs) if facts is None else facts, cs.risk)
    rows = list(cs.approvals.all())
    given = []
    for ask in found:
        of = None if ask.group is None else _members(ask.group)
        given.append([r for r in rows if r.kind == ask.kind
                      and (of is None or r.user_id in of)])
    return Standing(found, given, later)


def _settle(cs) -> bool:
    """Put ``cs`` (locked, submitted or approved) in the state its approvals
    are in. True when it became approved."""
    now = standing(cs)
    to = ChangeSetState.APPROVED if now.asks and now.met else ChangeSetState.SUBMITTED
    if cs.state == to or not now.asks:
        return False
    cs.state = to
    if to == ChangeSetState.SUBMITTED and not cs.approvals.filter(kind=TECHNICAL).exists():
        cs.approved_at = cs.approved_by = None
        cs.approved_token = ""
    cs.save(update_fields=CLEARED)
    return to == ChangeSetState.APPROVED


@transaction.atomic
def fell_short(change_set, user) -> None:
    """A merge found that the rules ask for more than the set has: what it
    touches, or who is in a group, changed since. It waits for the rest."""
    cs = ChangeSet.objects.select_for_update().get(pk=change_set.pk)
    if cs.state != ChangeSetState.APPROVED:
        return
    _settle(cs)
    if cs.state != ChangeSetState.APPROVED:
        note(cs, Kind.WITHDRAWN, None, "It needs more approvals now.")
        _tell(told_submitted, cs, user)


def rules_changed(tenant, user) -> None:
    """The rules are others now: sets under way may need more approvals than
    they have, or no more."""
    for pk in list(ChangeSet.objects.filter(
            tenant=tenant, state__in=[ChangeSetState.SUBMITTED, ChangeSetState.APPROVED]
            ).values_list("pk", flat=True)):
        with transaction.atomic():
            cs = ChangeSet.objects.select_for_update().get(pk=pk)
            was = cs.state
            if was not in (ChangeSetState.SUBMITTED, ChangeSetState.APPROVED):
                continue
            if _settle(cs):
                _now_approved(cs, user)
            elif cs.state != was:
                note(cs, Kind.WITHDRAWN, user, "The approval rules changed, and it needs "
                     "more approvals now.")
                _tell(told_submitted, cs, user)


def note(cs, kind, user=None, comment="", **data) -> ChangeSetEvent:
    return ChangeSetEvent.objects.create(
        change_set=cs, kind=kind, user=user, comment=comment, data=data,
        user_name=user.get_username() if user is not None else "")


def clear(cs) -> None:
    """Back to open, without the marks of the round that ended."""
    cs.state = ChangeSetState.OPEN
    cs.submitted_at = cs.submitted_by = None
    cs.approved_at = cs.approved_by = None
    cs.approved_token = ""
    if cs.pk:
        cs.approvals.all().delete()
    _call_off(cs)


def _call_off(cs) -> None:
    """The people at its sites heard that it is coming: not any more. The
    caller saves ``announced``."""
    if cs.announced and not cs.announced.get("off"):
        cs.announced = {**cs.announced, "off": True}
        _tell(affected.told_off, cs, None)


CLEARED = ["state", "submitted_at", "submitted_by", "approved_at", "approved_by",
           "approved_token", "announced", "updated_at"]


def withdraw(cs, user, why="") -> None:
    """Something in the set changed: what was submitted or approved is not
    what it holds now. ``cs`` is locked by the caller."""
    by = _names(cs.approvals.all())
    if by and not why:
        why = f"The set was changed after {by} approved it."
    elif not why:
        why = "The set was changed after it was submitted."
    clear(cs)
    cs.save(update_fields=CLEARED)
    note(cs, Kind.WITHDRAWN, user, why)


def _names(rows) -> str:
    names = list(dict.fromkeys(r.user_name or "somebody" for r in rows))
    return " and ".join([", ".join(names[:-1]), names[-1]] if len(names) > 1 else names)


def withdraw_business(cs, user, what) -> None:
    """Take back only the business approval, as what it decided on changed:
    ``what`` is that, in words. ``cs`` is locked, submitted or approved."""
    rows, was = cs.approvals.filter(kind=BUSINESS), cs.state
    by = _names(rows)
    if by:
        rows.delete()
        note(cs, Kind.WITHDRAWN, user, f"{what} after {by} approved it for the business.")
    _settle(cs)
    if not by and was != cs.state:
        note(cs, Kind.WITHDRAWN, user, f"{what}, and it needs more approvals now.")
        _tell(told_submitted, cs, user)
    elif standing(cs).open(BUSINESS):
        _tell(told_submitted, cs, user, BUSINESS)


#: What a business approval is about, besides the changes: another value and it
#: has to be given again. The reason and the change number are left out.
DECIDED = {"risk": "The risk was changed", "planned_from": "The planned time was changed",
           "planned_to": "The planned time was changed",
           "impact": "The expected impact was changed",
           "rollback": "The rollback plan was changed"}


@transaction.atomic
def edited(cs, user, before: dict) -> None:
    """The set's own fields were saved; ``before`` holds what they were. Whoever
    says how risky it is, or when it goes live, works on it."""
    changed = [f for f in DECIDED if f in before and before[f] != getattr(cs, f)]
    if not changed:
        return
    cs.editors.add(user)
    locked = ChangeSet.objects.select_for_update().get(pk=cs.pk)
    if locked.state not in (ChangeSetState.SUBMITTED, ChangeSetState.APPROVED):
        return
    if "risk" in changed and rules_.rank(cs.risk) < rules_.rank(before["risk"]):
        # It may ask for fewer people now, who would never have been asked.
        withdraw(locked, user, "The risk was lowered after it was submitted.")
    else:
        withdraw_business(locked, user, DECIDED[changed[0]])
        if locked.state == ChangeSetState.APPROVED:
            # Nobody has to decide on the time, and others go by it.
            _tell(affected.told_approved, locked, None)


def check_fields(cs, had: list) -> None:
    """What a business approval was asked with is not emptied under it.
    ``had``: what was already missing."""
    cs.refresh_from_db(fields=["state"])
    if cs.state in (ChangeSetState.SUBMITTED, ChangeSetState.APPROVED) and (
            standing(cs).wants(BUSINESS)):
        empty = [f for f in rules_.missing(cs) if f not in had]
        if empty:
            raise ValidationError({
                rules_.FIELDS[f][0]: "Needed for the business approval." for f in empty})


def plan_mark(cs) -> str:
    """What a business approver was shown besides the changes, hashed."""
    said = [str(getattr(cs, f) or "") for f in
            ("description", *DECIDED, "change_number", "change_url")]
    return hashlib.sha256(json.dumps(said).encode()).hexdigest()[:16]


def workers_of(cs) -> set[int]:
    """Who made the set or worked on it: none of them approves it."""
    return ({cs.created_by_id, *cs.editors.values_list("pk", flat=True),
             *cs.changes().values_list("created_by_id", flat=True)} - {None})


def _reaches(user, cs, verb, sites=None) -> bool:
    """A grant limited to sites reaches every change of the set."""
    from .access import plan_scope

    scope = plan_scope(user, cs.tenant, verb, SLUG)
    if scope is None:
        return True
    if sites is None:
        sites = set(cs.changes().values_list("object_site_id", flat=True))
    return sites <= scope


def why_not(user, tenant, cs, kind=TECHNICAL, now=None) -> str:
    """Why ``user`` may not give this set an approval of ``kind``, or "".
    Whether each change is within their rights only the run tells
    (:func:`approve`)."""
    if not rbac.has_action(user, tenant, SLUG, VERB[kind]):
        return ("You need the right to approve change sets." if kind == TECHNICAL else
                "You need the right to give the business approval on change sets.")
    if user.pk in workers_of(cs):
        return "You worked on this set, so somebody else must approve it."
    if kind == BUSINESS and not _reaches(user, cs, VERB[kind]):
        return "It changes something outside the sites you approve for."
    now = standing(cs) if now is None else now
    if not now.asks:
        return ""
    # Submitted before a rule asked for it.
    if kind == BUSINESS and now.wants(kind) and rules_.missing(cs):
        return "The people who made it have to fill in more first."
    if not now.wants(kind):
        return f"This set needs no {kind} approval."
    if cs.approvals.filter(kind=kind, user=user, token=(cs.review or {}).get("token") or ""
                           ).exists():
        return "You approved it."
    short = now.open(kind)
    if short and not any(a.group is None or user.pk in _members(a.group) for a in short):
        return f"Somebody from {' or '.join(a.group_name for a in short)} must approve it."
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
    now = standing(cs)
    if now.later:
        raise ValidationError("Review it first. The rules need to know what it changes.")
    if not now.asks:
        raise ValidationError(f"No rule asks for approval of {cs.name}. Merge it.")
    if now.wants(BUSINESS):
        empty = rules_.missing(cs)
        if empty:
            raise ValidationError({
                rules_.FIELDS[f][0]: "Needed for the business approval." for f in empty})
    cs.asked = now.as_json()
    cs.state = ChangeSetState.SUBMITTED
    cs.submitted_at, cs.submitted_by = timezone.now(), user
    cs.save(update_fields=["state", "submitted_at", "submitted_by", "asked", "updated_at"])
    note(cs, Kind.SUBMITTED, user)
    _tell(told_submitted, cs, user)
    return cs


def _waiting(change_set, revision, token):
    """The set locked, still waiting for an approval, and still what the
    approver looked at."""
    from . import change_sets as engine

    cs = _locked(change_set, [ChangeSetState.SUBMITTED, ChangeSetState.APPROVED],
                 "{name} is {state}, not waiting for approval.")
    if cs.state == ChangeSetState.APPROVED and standing(cs).met:
        raise ValidationError(f"{cs.name} is approved, not waiting for approval.")
    if cs.revision != revision:
        raise engine.NotReviewed
    if _outdated(cs, token):
        _tell(told_submitted, cs, None)
    return cs


def _outdated(cs, token) -> bool:
    """Take back the approvals of another outcome than ``token``."""
    old = cs.approvals.exclude(token=token)
    by = _names(old)
    if not by:
        return False
    old.delete()
    note(cs, Kind.WITHDRAWN, None, "Live data changed, so the set comes out differently "
         f"from what {by} approved.")
    return True


def _waits_again(cs) -> None:
    """Approvals of ``cs`` (locked) went: say who approved it last, and let it
    wait when those left are too few."""
    last = cs.approvals.filter(kind=TECHNICAL).order_by("created_at").last()
    cs.approved_at, cs.approved_by, cs.approved_token = (
        (last.created_at, last.user, last.token) if last else (None, None, ""))
    if cs.state == ChangeSetState.APPROVED and not (
            standing(cs).met and cs.approvals.exists()):
        cs.state = ChangeSetState.SUBMITTED
        _call_off(cs)
    cs.save(update_fields=CLEARED)


@transaction.atomic
def rechecked(change_set, report) -> None:
    """A review of a set under way came out differently from what was approved:
    those approvals are gone now, and not only when somebody merges it."""
    if not report["ok"]:
        return
    cs = ChangeSet.objects.select_for_update().get(pk=change_set.pk)
    if cs.state in (ChangeSetState.SUBMITTED, ChangeSetState.APPROVED) and (
            _outdated(cs, report["token"])):
        _waits_again(cs)
        _tell(told_submitted, cs, None)


@transaction.atomic
def take_back(user, change_set, why="") -> ChangeSet:
    """``user`` takes back the approval they gave. The others' stay, and the
    set waits for one again."""
    cs = _locked(change_set, [ChangeSetState.SUBMITTED, ChangeSetState.APPROVED],
                 "{name} is {state}, so an approval can't be withdrawn any more.")
    mine = cs.approvals.filter(user=user)
    if not mine.exists():
        raise ValidationError("You have not approved it.")
    mine.delete()
    _waits_again(cs)
    why = str(why or "").strip()[:2000]
    note(cs, Kind.WITHDRAWN, user, why, own=True)
    _tell(told_withdrawn, cs, user, why[:400])
    _tell(told_submitted, cs, None, None, user.pk)
    return cs


def _now_approved(cs, user) -> None:
    _tell(told_approved, cs, user)
    _tell(affected.told_approved, cs, None)


def _give(cs, user, kind, token, comment) -> ChangeSet:
    ChangeSetApproval.objects.create(
        change_set=cs, kind=kind, user=user, user_name=user.get_username(), token=token,
        comment=comment)
    note(cs, Kind.APPROVED if kind == TECHNICAL else Kind.APPROVED_BUSINESS, user, comment)
    if kind == TECHNICAL:
        cs.approved_at, cs.approved_by = timezone.now(), user
        cs.approved_token = token
        cs.save(update_fields=["approved_at", "approved_by", "approved_token", "updated_at"])
    # Should theirs be withdrawn, they are asked again at once, by mail too.
    cache.delete(_ask_key(cs, user))
    now = standing(cs)
    # Approved with nothing asking for it any more: the rules went meanwhile.
    if cs.state != ChangeSetState.APPROVED and now.met:
        cs.state = ChangeSetState.APPROVED
        cs.save(update_fields=["state", "updated_at"])
        _now_approved(cs, user)
    return cs


def approve(tenant, user, change_set, *, token, outer=None, comment="", **how) -> ChangeSet:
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
        cs = _waiting(change_set, revision, report["token"])
        # Asked again under the lock: they may have changed it since.
        blocked = why_not(user, tenant, cs)
        if blocked:
            raise PermissionDenied(blocked)
        return _give(cs, user, TECHNICAL, report["token"], str(comment or "").strip()[:2000])


@transaction.atomic
def approve_business(tenant, user, change_set, *, token, plan, comment="") -> ChangeSet:
    """The decision that it may go live, at the time it is planned for. Nothing
    is run: ``token`` is the review they were shown and ``plan`` the mark of
    its risk, time and texts (:func:`plan_mark`). The caller checked that they
    see every change."""
    from . import change_sets as engine

    blocked = why_not(user, tenant, change_set, BUSINESS)
    if blocked:
        raise PermissionDenied(blocked)
    cs = _waiting(change_set, change_set.revision, token)
    blocked = why_not(user, tenant, cs, BUSINESS)
    if blocked:
        raise PermissionDenied(blocked)
    review = cs.review or {}
    if (cs.review_revision != cs.revision or not review.get("ok") or review.get("stale")
            or review.get("token") != token or plan_mark(cs) != plan):
        raise engine.NotReviewed
    return _give(cs, user, BUSINESS, token, str(comment or "").strip()[:2000])


def may_send_back(user, cs) -> bool:
    """Whoever may give one of the two approvals, at this set's sites."""
    from .change_set_access import fence

    for kind, verb in VERB.items():
        if rbac.has_action(user, cs.tenant, SLUG, verb) and (
                fence(ChangeSet.objects.filter(pk=cs.pk), user, cs.tenant, verb).exists()
                if kind == TECHNICAL else _reaches(user, cs, verb)):
            return True
    return False


@transaction.atomic
def send_back(tenant, user, change_set, comment) -> ChangeSet:
    comment = str(comment or "").strip()
    if not comment:
        raise ValidationError({"comment": "Say what has to change."})
    if not may_send_back(user, change_set):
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


def able(tenant, kind, group=None) -> set[int]:
    """The people who can give an approval of ``kind`` in ``tenant``, by their
    grants or as a superuser; of ``group`` only."""
    from django.contrib.auth import get_user_model

    found = {u.pk for u in holders(tenant, SLUG, VERB[kind])}
    found |= set(get_user_model().objects.filter(
        is_active=True, is_superuser=True).values_list("pk", flat=True))
    return found if group is None else found & _members(group)


def approvers(cs, kind=TECHNICAL, now=None) -> list:
    """Who can give this set an approval of ``kind``, as far as the grants
    tell: they hold the right, worked on nothing in it, a grant limited to
    sites reaches every change, and where it asks for a group they are in it.
    With nobody who holds it, the superusers."""
    from django.contrib.auth import get_user_model

    now = standing(cs) if now is None else now
    worked = workers_of(cs)
    sites = set(cs.changes().values_list("object_site_id", flat=True))
    wanted = [a.group for a in now.asks if a.kind == kind]
    of = (set().union(*(_members(g) for g in wanted))
          if wanted and None not in wanted else None)

    def fits(user):
        return user.pk not in worked and (of is None or user.pk in of)

    out = [u for u in holders(cs.tenant, SLUG, VERB[kind])
           if fits(u) and _reaches(u, cs, VERB[kind], sites)]
    return out or [u for u in get_user_model().objects.filter(
        is_active=True, is_superuser=True) if fits(u)]


def short_of(cs, now, viewer) -> list[dict | None]:
    """Per ask of ``now``, why nobody is left to meet it and what ``viewer``
    can do about that (:func:`planning.approval_ways.why`), or None."""
    from .approval_ways import why

    return [why(cs.tenant, ask.kind, ask.people, ask.group, viewer, name=ask.group_name, cs=cs,
                had={r.user_id for r in given})
            for ask, given in zip(now.asks, now.given, strict=True)]


def everybody(cs) -> list:
    """Who could have approved a set: of each kind it asks for."""
    kinds = {a["kind"] for a in cs.asked or []} or {TECHNICAL}
    return list({u.pk: u for kind in kinds for u in approvers(cs, kind)}.values())


def waiting_for(user, tenant, sets) -> list:
    """Of ``sets``, those that wait for an approval ``user`` can give."""
    kinds = [k for k, verb in VERB.items() if rbac.has_action(user, tenant, SLUG, verb)]
    if not kinds:
        return []
    rules = rules_.rules_of(tenant)
    out = []
    for cs in sets.filter(state__in=[ChangeSetState.SUBMITTED, ChangeSetState.APPROVED]):
        now = standing(cs, rules=rules)
        if any(now.open(k) and not why_not(user, tenant, cs, k, now) for k in kinds):
            out.append(cs)
    return out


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
        "tenant", "created_by", "submitted_by", "approved_by", "merged_by").first()
    actor = get_user_model().objects.filter(pk=actor_id).first() if actor_id else None
    return cs, actor, actor.get_username() if actor else "Somebody"


#: Another change of a submitted set (its risk, then its time) asks the same
#: people again: the bell hears each, their mailbox once in so many seconds.
ASKED_AGAIN = 600


def _ask_key(cs, user) -> str:
    # Submitted again is another round, and asks again.
    at = int(cs.submitted_at.timestamp()) if cs.submitted_at else 0
    return f"change-set-asked:{cs.pk}:{at}:{user.pk}"


def told_submitted(set_id, actor_id, only=None, skip=None) -> None:
    """Everybody whose approval it waits for, of one kind with ``only``, but
    the person ``skip``."""
    cs, actor, who = _load(set_id, actor_id)
    if cs is None or cs.state != ChangeSetState.SUBMITTED:
        return
    now = standing(cs)
    had = {(r.kind, r.user_id) for r in cs.approvals.all()}
    seen: set = set()
    for kind in (TECHNICAL, BUSINESS):
        if only not in (None, kind) or not (now.open(kind) or not now.asks and kind == TECHNICAL):
            continue
        people = [u for u in approvers(cs, kind, now)
                  if u.pk not in seen and u.pk != skip and (kind, u.pk) not in had]
        seen |= {u.pk for u in people}
        body = (f"{who} submitted it. " if actor else "") + _size(cs)
        if kind == BUSINESS:
            risk = f"{ChangeSetRisk(cs.risk).label} risk. " if cs.risk else ""
            body = f"{who} asks whether it may go live. " * bool(actor) + risk + _size(cs)
        _send(people, cs, actor, "change_set_submitted",
              f"Waits for your approval: {cs.name}", body,
              ask_words(cs.name, who if actor else "", business=kind == BUSINESS),
              again=ASKED_AGAIN)


def told_approved(set_id, actor_id) -> None:
    cs, actor, who = _load(set_id, actor_id)
    if cs is None or cs.state != ChangeSetState.APPROVED:
        return
    who = _names(cs.approvals.all()) or who
    _send(workers(cs, cs.submitted_by_id), cs, actor, "change_set_approved",
          f"Approved: {cs.name}", f"{who} approved it. It can be merged.",
          approved_words(cs.name, who, [(r.user_name or "somebody", r.comment)
                                        for r in cs.approvals.all() if r.comment]))


def told_sent_back(set_id, actor_id, comment, submitter=None) -> None:
    cs, actor, who = _load(set_id, actor_id)
    if cs is not None:
        _send(workers(cs, submitter), cs, actor, "change_set_sent_back",
              f"Sent back: {cs.name}", f"{who}: {comment}",
              sent_back_words(cs.name, who, comment))


def told_withdrawn(set_id, actor_id, why="") -> None:
    """Whoever worked on it, and who else approved it. Those whose approval it
    waits for again are asked (:func:`told_submitted`)."""
    from django.contrib.auth import get_user_model

    cs, actor, who = _load(set_id, actor_id)
    if cs is None:
        return
    people = {u.pk: u for u in workers(cs, cs.submitted_by_id)}
    people |= {u.pk: u for u in get_user_model().objects.filter(
        is_active=True, pk__in=cs.approvals.values("user"))}
    waits = cs.state == ChangeSetState.SUBMITTED
    _send(list(people.values()), cs, actor, "change_set_withdrawn",
          f"Approval withdrawn: {cs.name}",
          f"{who} withdrew their approval" + (f": {why}" if why else ".")
          + ("" if not waits else " It waits for approval again."
             if not why or why[-1] in ".!?" else ". It waits for approval again."),
          withdrawn_words(cs.name, who, why, waits=waits))


def told_unapproved(set_id, actor_id) -> None:
    cs, actor, who = _load(set_id, actor_id)
    if cs is not None and cs.state == ChangeSetState.MERGED:
        _send(everybody(cs), cs, actor, "change_set_unapproved",
              f"Merged without approval: {cs.name}", f"{who}: {cs.merge_reason}",
              merged_words(cs.name, who, cs.merge_reason))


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
    _send(everybody(cs) if unapproved else approvers(cs), cs, actor, "change_set_past_rule",
          title, body, merged_words(cs.name, who, reason, rules=rules, unapproved=unapproved))


def told_outside(set_id, actor_id, reason) -> None:
    """It went live at another time than was approved."""
    cs, actor, who = _load(set_id, actor_id)
    if cs is not None and cs.state == ChangeSetState.MERGED:
        _send(everybody(cs), cs, actor, "change_set_outside",
              f"Merged outside the planned time: {cs.name}", f"{who}: {reason}",
              merged_words(cs.name, who, reason, outside=True))


def _size(cs) -> str:
    n = cs.changes().count()
    return f"{n} change{'s' if n != 1 else ''}."


def _send(users, cs, actor, kind, title, body, words, *, again: int = 0,
          topic: str = "", comment=None) -> None:
    """The bell for each, and a mail to whoever wants one: written for that
    person (:mod:`planning.change_set_mail`). ``again``: with a mail about the
    same thing sent less than so many seconds ago, the bell is enough; the
    thing is being asked for an approval, or ``topic``. Who was told, and how,
    goes in the activity; of a ``comment`` with that."""
    from core import email as ek
    from core.models import Notification

    users = [u for u in users if actor is None or u.pk != actor.pk]
    if not users:
        return
    Notification.push(users, kind=kind, title=title[:200], body=body[:500],
                      url=path_of(cs, words.tab), tenant=cs.tenant, actor=actor)
    got = []
    for user in users:
        no = why_no_mail(user, "notify_change_sets")
        key = f"change-set-{topic}:{cs.pk}:{user.pk}" if topic else _ask_key(cs, user)
        if not no and again and not cache.add(key, 1, again):
            no = RECENT
        if no:
            got.append((user, no))
            continue
        try:
            sent = ek.send_mail(mail_for(user, cs, words), [user.email], tenant=cs.tenant,
                                reader=user)
        except Exception:  # noqa: BLE001 - one person's mail must not stop the next one's
            log.exception("mail about change set %s failed", cs.pk)
            sent = False
        if again and not sent:
            cache.delete(key)
        got.append((user, mail_state(sent, cs.tenant)))
    activity.told_rows(cs, kind.removeprefix("change_set_"), got, comment=comment)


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
            people |= {u.pk: u for u in everybody(cs)}
            body = f"It has been waiting for approval for {QUIET_DAYS} days."
        try:
            _send(list(people.values()), cs, None, "change_set_quiet",
                  f"Still open: {cs.name}", body,
                  quiet_words(cs.name, body))
        except Exception:  # noqa: BLE001 - one bad mail must not stop the rest
            log.exception("could not remind about change set %s", cs.pk)
            continue
        ChangeSet.objects.filter(pk=cs.pk).update(reminded_at=now)
        told += 1
    return told
