"""What happened to a change set and what people said about it, in one list
for one reader (docs/features/change-sets.md#activity).

The steps are :class:`~planning.models.ChangeSetEvent`, written with what they
are about; who was told is one row per recipient, written once the mail was
tried. Comments are :class:`~planning.models.ChangeSetComment`. Anybody who may
see the set may comment, in every state. A comment changes nothing about the
set: not its revision, not its approvals, not who worked on it.

A comment about one change is read by, and told to, those who may view that
change. People are named by ``auth_api.people_scope``.
"""
from __future__ import annotations

from datetime import timedelta

from django.db.models.functions import Lower
from django.utils import timezone
from rest_framework.exceptions import NotFound, PermissionDenied, ValidationError

from auth_api import rbac, user_prefs
from auth_api.people_scope import current as people_now
from core import told

from . import change_set_access as access
from .access import plan_scope
from .change_set_mail import Asking, can_open
from .models import ChangeSetComment, ChangeSetEvent, ChangeSetRisk

Kind = ChangeSetEvent.Kind

#: Beside the steps a set takes to go live.
BESIDE = (Kind.UNDONE, Kind.REVIEWED, Kind.CHANGED, Kind.TOLD)

#: Events of one kind this close together are one line.
TOGETHER = timedelta(minutes=10)

#: A comment is its writer's to edit or delete for this long.
EDITABLE = timedelta(hours=1)

LONGEST = 4000

#: What people were told, by the kind of message.
_ABOUT = {
    "submitted": "that it waits for their approval", "approved": "that it is approved",
    "sent_back": "that it was sent back", "withdrawn": "that an approval was withdrawn",
    "unapproved": "that it was merged without approval",
    "past_rule": "that it was merged past a rule",
    "outside": "that it was merged outside the planned time",
    "quiet": "that nothing happens to it", "site_approved": "that it is coming",
    "site_moved": "the new time", "site_live": "that it is live",
    "site_off": "that it was called off",
}

#: The fields whose edit is a line, with whether their values are short enough
#: to say.
_FIELDS = {"name": ("Name", True), "description": ("Reason", False), "risk": ("Risk", True),
           "impact": ("Expected impact", False), "rollback": ("Rollback plan", False),
           "change_number": ("Change number", True), "change_url": ("Link", False)}
_TIME = ("planned_from", "planned_to")

KEPT = (*_FIELDS, *_TIME)


# ─── Writing ─────────────────────────────────────────────────────────────────

def before(cs) -> dict:
    """The fields of ``cs`` as they are, to tell an edit by."""
    return {f: getattr(cs, f) for f in KEPT}


def changed(cs, user, was: dict) -> None:
    """The set's own fields were saved: one event with those that differ."""
    from .approval import note

    out = []
    for name, (_label, short) in _FIELDS.items():
        now = getattr(cs, name)
        if now != was[name]:
            out.append({"field": name, "from": was[name] if short else "",
                        "to": now if short else ""})
    if any(getattr(cs, f) != was[f] for f in _TIME):
        def iso(values):
            return [v.isoformat() if v else None for v in values]

        out.append({"field": "planned", "from": iso(was[f] for f in _TIME),
                    "to": iso(getattr(cs, f) for f in _TIME)})
    if out:
        note(cs, Kind.CHANGED, user, changes=out)


def told_rows(cs, about: str, sent: list, comment=None) -> None:
    """``sent``: ``[(user, what became of the mail)]``, each of whom heard the
    bell."""
    data = {"about": about, **({"comment": str(comment)} if comment else {})}
    ChangeSetEvent.objects.bulk_create([ChangeSetEvent(
        change_set=cs, kind=Kind.TOLD, data=data, recipient=u, recipient_name=u.get_username(),
        address=(u.email or "")[:254], bell=True, mail=mail) for u, mail in sent])


# ─── Comments ────────────────────────────────────────────────────────────────

def _sees(user, tenant, comment, shown: set) -> bool:
    """Whether ``user``, who may see the set, may read ``comment``. ``shown``:
    the changes of the set they may view."""
    if not comment.object_type or comment.user_id == user.pk or user.is_superuser:
        return True
    if comment.change_id is not None:
        return comment.change_id in shown
    # Taken out since: by where and what it was.
    scope = plan_scope(user, tenant, "view", access.SLUG)
    return (scope is None or comment.object_site_id in scope) and access.may_view_new(
        user, tenant, comment)


def _shown(request, cs) -> set:
    return {pc.pk for pc in access.visible_changes(request, cs.tenant, cs)[0]}


def _text(raw) -> str:
    text = str(raw or "").strip()
    if not text:
        raise ValidationError({"text": "Write something."})
    if len(text) > LONGEST:
        raise ValidationError({"text": f"At most {LONGEST:,} characters."})
    return text


def mentionable(user, cs):
    """Whom ``user`` may name on ``cs``: people of the tenant they see. Whether
    those may see the set is asked one by one (:func:`may_be_told`)."""
    from auth_api.people_api import named_members

    return named_members(cs.tenant, user).exclude(pk=user.pk)


def mentioned_in(text: str, cs, author) -> list:
    """The people @named in ``text`` who can see ``cs``."""
    from .notifications import MENTION_RE

    names = {m.rstrip(".,:;!?").lower() for m in MENTION_RE.findall(text)} - {""}
    if not names:
        return []
    return [u for u in mentionable(author, cs).annotate(low=Lower("username"))
            .filter(low__in=names)[:50] if can_open(u, cs)]


def add_comment(request, cs, raw, change=None) -> ChangeSetComment:
    text, about = _text(raw), {}
    if change:
        rows, _hidden = access.visible_changes(request, cs.tenant, cs)
        pc = next((pc for pc in rows if str(pc.pk) == str(change)), None)
        if pc is None:
            raise ValidationError({"change": "That change is not in this set."})
        about = {"change": pc, "change_name": pc.title[:255], "object_type": pc.object_type,
                 "object_site_id": pc.object_site_id}
    comment = ChangeSetComment.objects.create(
        change_set=cs, user=request.user, user_name=request.user.get_username(), text=text,
        **about)
    comment.mentioned.set(mentioned_in(text, cs, request.user))
    _tell(cs, request.user, comment)
    return comment


def _own(request, cs, pk) -> ChangeSetComment:
    comment = cs.comments.select_for_update().filter(pk=pk).first()
    if comment is None or not _sees(request.user, cs.tenant, comment, _shown(request, cs)):
        raise NotFound("That comment is gone.")
    if comment.user_id != request.user.pk:
        raise PermissionDenied("Only who wrote a comment changes it.")
    if not may_edit(comment, request.user):
        raise ValidationError("A comment can be changed for an hour.")
    return comment


def may_edit(comment, user) -> bool:
    return comment.user_id == user.pk and timezone.now() - comment.created_at < EDITABLE


def edit_comment(request, cs, pk, raw) -> None:
    """Whoever is named only now is told; nobody else hears it again."""
    comment, text = _own(request, cs, pk), _text(raw)
    if text == comment.text:
        return
    comment.text, comment.edited_at = text, timezone.now()
    comment.save(update_fields=["text", "edited_at"])
    had = set(comment.mentioned.values_list("pk", flat=True))
    named = mentioned_in(text, cs, request.user)
    comment.mentioned.set(named)
    new = [u.pk for u in named if u.pk not in had]
    if new:
        _tell(cs, request.user, comment, new)


def delete_comment(request, cs, pk) -> None:
    _own(request, cs, pk).delete()


def _tell(cs, user, comment, only=None) -> None:
    from .approval import _tell as on_commit

    on_commit(told_comment, cs, user, str(comment.pk), only)


def concerned(cs) -> list:
    """Who takes part: whoever wrote or was named in a comment, worked on the
    set or decided on it, and while it waits, whose approval it waits for."""
    from django.contrib.auth import get_user_model

    from . import approval
    from .models import ChangeSetState

    ids = approval.workers_of(cs) | {cs.submitted_by_id}
    ids |= set(cs.comments.values_list("user_id", flat=True))
    ids |= set(cs.comments.values_list("mentioned", flat=True))
    ids |= set(cs.events.filter(kind__in=[
        Kind.APPROVED, Kind.APPROVED_BUSINESS, Kind.SENT_BACK]).values_list("user_id", flat=True))
    out = {u.pk: u for u in get_user_model().objects.filter(
        pk__in=ids - {None}, is_active=True)}
    if cs.state == ChangeSetState.SUBMITTED:
        now = approval.standing(cs)
        for kind in {a.kind for a in now.open()}:
            out |= {u.pk: u for u in approval.approvers(cs, kind, now)}
    return list(out.values())


def may_be_told(user, cs, comment) -> bool:
    return can_open(user, cs) and (not comment.object_type or _sees(
        user, cs.tenant, comment, _shown(Asking(user, cs.tenant), cs)))


def told_comment(set_id, actor_id, comment_id, only=None) -> None:
    """In a worker. ``only``: the people an edit named."""
    from . import approval
    from .change_set_mail import comment_words

    cs, actor, who = approval._load(set_id, actor_id)
    comment = cs and cs.comments.filter(pk=comment_id).first()
    if comment is None or actor is None:
        return
    named = set(comment.mentioned.values_list("pk", flat=True))
    people = [u for u in concerned(cs) if (only is None or u.pk in only)
              and u.pk != actor.pk and may_be_told(u, cs, comment)]
    for to, mention in (([u for u in people if u.pk in named], True),
                        ([u for u in people if u.pk not in named], False)):
        approval._send(
            to, cs, actor, "change_set_mention" if mention else "change_set_comment",
            f"You were mentioned on {cs.name}" if mention else f"Comment on {cs.name}",
            f"{who}: {comment.text}",
            comment_words(cs.name, who, comment.text, about=comment.change_name,
                          mention=mention),
            again=approval.ASKED_AGAIN, topic="comment", comment=comment.pk)


# ─── Reading ─────────────────────────────────────────────────────────────────

class _Reader:
    def __init__(self, request, cs):
        self.user, self.cs = request.user, cs
        self.people = people_now()
        self.clock = user_prefs.Clock(self.user, cs.tenant)
        self.addresses = rbac.has_action(self.user, cs.tenant, "user", "view")

    def person(self, user, name="") -> dict | None:
        if user is not None:
            return self.people.person(user, avatar=True)
        name = self.people.stored(name)
        return {"id": None, "username": name, "display_name": name} if name else None

    def told(self, group) -> dict:
        to = []
        for e in group:
            who = self.person(e.recipient, e.recipient_name)
            to.append(told.recipient(who, (who or {}).get("display_name") or "Somebody",
                                     e.address if self.addresses else "", e.bell, e.mail))
        return told.in_words(to, _ABOUT.get(group[0].data.get("about"), "about it"))

    def changes(self, rows) -> list[dict]:
        def said(field, value):
            if field == "planned":
                a, b = (timezone.datetime.fromisoformat(v) if v else None for v in value)
                return self.clock.span(a, b) if a or b else ""
            return ChangeSetRisk(value).label if field == "risk" and value else value or ""

        return [{"field": c["field"],
                 "label": "Planned time" if c["field"] == "planned" else _FIELDS[c["field"]][0],
                 "short": c["field"] == "planned" or _FIELDS[c["field"]][1],
                 "from": said(c["field"], c["from"]), "to": said(c["field"], c["to"])}
                for c in rows]


def _line(kind, label, at, by, key, **kw) -> dict:
    return {"id": key, "kind": kind, "label": label, "at": at, "by": by, "text": "",
            "comment": "", "changes": [], "told": [], "failed": False, "round": None,
            "about": None, "note": None, **kw}


def _made(see) -> dict:
    from . import change_sets as engine

    cs = see.cs
    through = (f"Through {engine.PROPOSED_THROUGH.get(cs.proposer_kind, '')}{cs.proposer_name}"
               if cs.proposer_kind else "")
    return _line("made", "Made", cs.created_at, see.person(cs.created_by), "made", text=through)


def _together(events) -> list[list]:
    """In order, with everybody told about the same in one line, and one
    person's reviews one after the other: the last counts."""
    out: list[list] = []
    open_: dict = {}
    last = None
    for e in events:
        key = e.data.get("about") if e.kind == Kind.TOLD else None
        group = open_.get(key) if key else (
            last if last and e.kind == Kind.REVIEWED == last[-1].kind
            and e.user_id == last[-1].user_id else None)
        if group is not None and e.created_at - group[-1].created_at <= TOGETHER:
            group.append(e)
            continue
        group = [e]
        out.append(group)
        if key:
            open_[key] = group
        else:
            open_, last = {}, group
    return out


def _event(see, group) -> dict:
    e = group[-1]
    if e.kind == Kind.TOLD:
        return _line("told", "Told", group[0].created_at, None, str(group[0].pk),
                     **see.told(group))
    kw = {"comment": e.comment}
    label = e.get_kind_display()
    if e.kind == Kind.WITHDRAWN and not e.data.get("own"):
        kw["comment"] = see.people.scrub(e.comment)  # Danbyte's words, with names in them
    elif e.kind == Kind.REVIEWED:
        n = e.data.get("problems", 0)
        kw["text"] = f"{n} problem{'s' if n != 1 else ''}" if n else "It can go live"
    elif e.kind == Kind.CHANGED:
        kw["changes"] = see.changes(e.data.get("changes", []))
        if [c["field"] for c in kw["changes"]] == ["planned"] and kw["changes"][0]["from"]:
            label = "Moved"
    return _line(e.kind, label, e.created_at, see.person(e.user, e.user_name), str(e.pk), **kw)


def lines(request, cs) -> list[dict]:
    """The activity of ``cs``, latest first. The caller checked that the
    reader may see the set."""
    from .change_set_api import rounds

    see = _Reader(request, cs)
    comments = list(cs.comments.select_related("user__profile"))
    shown = _shown(request, cs) if any(c.object_type for c in comments) else set()
    comments = [c for c in comments if _sees(see.user, cs.tenant, c, shown)]
    events = list(cs.events.exclude(kind=Kind.UNDONE)
                  .select_related("user__profile", "recipient__profile")
                  .order_by("created_at", "kind", "recipient_name"))
    heard: dict = {}
    for e in events:
        if e.data.get("comment"):
            heard.setdefault(e.data["comment"], []).append(e)
    out = [_made(see), *(_event(see, g) for g in _together(
        [e for e in events if not e.data.get("comment")]))]
    for c in comments:
        mine = c.user_id == see.user.pk
        got = heard.get(str(c.pk))
        by_told = see.told(got) if got else {}
        out.append(_line(
            "comment", "Comment", c.created_at, see.person(c.user, c.user_name), str(c.pk),
            # Your own stays as you typed it, so an edit saves it whole.
            comment=c.text if mine else see.people.mentions(c.text),
            about={"id": c.change_id and str(c.change_id), "name": c.change_name}
            if c.object_type else None,
            told=by_told.get("told", []), failed=by_told.get("failed", False),
            note={"id": str(c.pk), "can_edit": may_edit(c, see.user),
                  "edited_at": c.edited_at}))
    for r in rounds(cs):
        out.append(_line(
            r["kind"], r["label"], r["at"], see.person(r["user"]), r["id"],
            comment=r["comment"], round=r["round"]))
    return sorted(out, key=lambda x: x["at"], reverse=True)


def in_a_line(line: dict) -> str:
    """What a line says, as text, for the report."""
    said = [line["round"]["name"] if line["round"] else "",
            f"About {line['about']['name']}" if line["about"] else "", line["text"],
            *(f"{c['label']}: {c['from'] or 'empty'} to {c['to'] or 'empty'}" if c["short"]
              else c["label"] for c in line["changes"]), line["comment"]]
    out = ". ".join(x.strip().rstrip(".") if i < len(said) - 1 else x.strip()
                    for i, x in enumerate(said) if x)
    return out + (" (edited)" if (line["note"] or {}).get("edited_at") else "")


def people_to_name(user, cs, search: str) -> list[dict]:
    """Those ``user`` may @mention, for the box: the first few that match."""
    from django.db.models import Q

    qs = mentionable(user, cs).select_related("profile").order_by("username")
    search = (search or "").strip()
    if search:
        qs = qs.filter(Q(username__icontains=search) | Q(first_name__icontains=search)
                       | Q(last_name__icontains=search))
    people, out = people_now(), []
    for u in qs[:200]:
        if can_open(u, cs):
            out.append(people.person(u, avatar=True))
            if len(out) == 8:
                break
    return out


