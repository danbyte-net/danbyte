"""What a mail about a change set says: the facts somebody needs to decide, or
to know what is coming, as one reader may see them.

Every mail is made for one person. What the set does is worded from the
changes they may view, sites are those they may view, times are in their
timezone and format. Whoever can't open the set gets what happened and no
facts, and no button to a page that would refuse them.

:func:`mail_for` is the mail; :func:`set_facts`, :func:`headline` and
:func:`site_mail` are the pieces for mails to people who only have to know,
such as those at a site a change is planned for.
"""
from __future__ import annotations

from dataclasses import dataclass, field

from auth_api import rbac
from auth_api.people_scope import for_viewer
from auth_api.user_prefs import Clock
from core import email as ek

from . import change_set_access as access
from .models import ChangeSet, ChangeSetRisk

#: The longest a text somebody wrote gets in a mail; the page has the rest.
LONG = 400


@dataclass
class Words:
    """What one mail says besides the facts."""

    subject: str
    lead: str
    why: str
    action: str = "Open the change set"
    #: ``[(label, text)]`` somebody wrote: a comment, a reason.
    quotes: list = field(default_factory=list)
    #: The facts are for a decision: what is not filled in is said.
    decide: bool = False
    #: The tab the button opens, when not the first.
    tab: str = ""


_APPROVES = "You can approve change sets here."
_WORKED = "You worked on this change set."


def ask_words(name: str, who: str, *, business: bool = False) -> Words:
    """``who`` is "" when nobody in particular asks."""
    lead = {
        (False, True): f"{who} asks you to approve this.",
        (False, False): "This waits for your approval.",
        (True, True): f"{who} asks whether this may go live.",
        (True, False): "Somebody has to decide whether this may go live.",
    }[business, bool(who)]
    return Words(f"Approve: {name}", f"{lead} Nothing changes until it is approved and merged.",
                 _APPROVES, action="Review the change", decide=True)


def approved_words(name: str, who: str, comments: list) -> Words:
    """``comments``: ``[(by, text)]``."""
    return Words(f"Approved: {name}", f"{who} approved it. It is not live yet: merge it when its "
                 "time comes.", _WORKED, quotes=[(f"Comment from {by}", t) for by, t in comments])


def sent_back_words(name: str, who: str, comment: str) -> Words:
    return Words(f"Sent back: {name}", f"{who} did not approve it. Change what they ask for, and "
                 "submit it again.", _WORKED, quotes=[(f"Comment from {who}", comment)])


def merged_words(name: str, who: str, reason: str, *, rules=(), unapproved: str = "",
                 outside: bool = False) -> Words:
    """It went live without the approval it needed (``unapproved``, or with no
    ``rules`` and not ``outside``), past ``rules`` or at another time."""
    quotes = [("Their reason", reason)]
    if outside:
        title = f"Merged outside the planned time: {name}"
        lead = f"{who} put this live at another time than was approved."
    elif rules:
        title = f"Merged past a rule: {name}"
        lead = f"{who} put this live although a compliance rule blocks it: {', '.join(rules)}."
        if unapproved:
            title = f"Merged without approval and past a rule: {name}"
            lead += " It did not have the approval it needed either."
            if unapproved != reason:
                quotes.append(("Their reason to go without approval", unapproved))
    else:
        title = f"Merged without approval: {name}"
        lead = f"{who} put this live without the approval it needed."
    return Words(title, lead, _APPROVES, action="See what changed", quotes=quotes)


def withdrawn_words(name: str, who: str, why: str, *, waits: bool = True) -> Words:
    return Words(f"Approval withdrawn: {name}", f"{who} withdrew their approval." + (
        " It can't be merged until somebody approves it again." if waits else ""),
        "You worked on this change set or approved it.", quotes=[("Their reason", why)])


def comment_words(name: str, who: str, text: str, *, about: str = "",
                  mention: bool = False) -> Words:
    """``about``: the change in the set it is about."""
    on = f" about {about}" if about else ""
    return Words(
        f"{'You were mentioned' if mention else 'Comment'}: {name}",
        f"{who} mentioned you{on}." if mention else f"{who} wrote a comment{on}.",
        "You were mentioned on this change set." if mention else
        "You worked on this change set, approve it or wrote on it.",
        action="See the comment", quotes=[(who, text)], tab="activity")


def quiet_words(name: str, lead: str) -> Words:
    return Words(f"Still open: {name}", lead, "You worked on it or can approve it.")


class Asking:
    """The request the access checks take, for a mail written in a worker."""

    auth = None

    def __init__(self, user, tenant):
        self.user = user
        self.session = {"current_tenant_id": str(tenant.pk)}


def can_open(user, cs) -> bool:
    return rbac.has_action(user, cs.tenant, access.SLUG, "view") and access.fence(
        ChangeSet.objects.filter(pk=cs.pk), user, cs.tenant).exists()


def _short(text: str) -> str:
    text = (text or "").strip()
    return text if len(text) <= LONG else text[:LONG].rstrip() + "…"


def does(user, cs) -> tuple[str, dict]:
    """What the set does in plain words, and the sites, of the changes
    ``user`` may view: ``("Adds 1 site and 2 devices (Access) at Utrecht.",
    {"names": […], "shared": False})``."""
    from . import undo
    from .approval_api import plainly, sites_of

    asking = Asking(user, cs.tenant)
    rows, hidden = access.visible_changes(asking, cs.tenant, cs)
    where = sites_of(asking, cs, rows)
    said = undo.in_words(cs, rows) if cs.undoes_id else plainly(cs, rows, where)
    if hidden:
        said = [*said, f"{hidden} {'more ' if said else ''}change{'s' if hidden != 1 else ''} "
                       "you can't see."]
    return " ".join(said) or "No changes.", where


def set_facts(user, cs, *, decide: bool = False) -> list[tuple]:
    """The rows of the facts table. ``decide``: say what nobody filled in."""
    said, where = does(user, cs)
    clock = Clock(user, cs.tenant)
    sites = [*where["names"], *(["Shared data"] if where["shared"] else [])]
    by = cs.submitted_by or cs.created_by
    return [
        ("What it does", said),
        ("Reason", _short(cs.description)),
        ("Sites", ", ".join(sites)),
        ("Risk", ChangeSetRisk(cs.risk).label if cs.risk else "Not chosen" if decide else ""),
        ("Planned", clock.span(cs.planned_from, cs.planned_to) if cs.planned_from
         else "No time chosen" if decide else ""),
        ("Expected impact", _short(cs.impact)),
        ("Rollback", _short(cs.rollback)),
        ("Change number", cs.change_number),
        ("Asked by", for_viewer(user, cs.tenant).username(by) if by else ""),
    ]


def path_of(cs, tab: str = "") -> str:
    return f"/change-sets/{cs.pk}" + (f"?tab={tab}" if tab else "")


def mail_for(user, cs, words: Words) -> ek.Composed:
    """One person's mail about ``cs``."""
    opens = can_open(user, cs)
    return written(words, set_facts(user, cs, decide=words.decide) if opens else [],
                   path_of(cs, words.tab) if opens else "")


def written(words: Words, facts: list, path: str) -> ek.Composed:
    return ek.compose(
        words.subject, words.lead,
        *(ek.quoted(_short(text), label) for label, text in words.quotes if text),
        ek.facts(facts), path=path, action=words.action, why=words.why, off=ek.OWN_MAILS,
        kicker="Change sets")


def headline(user, cs, place: str = "") -> str:
    """"New core switches, planned 2026-12-23 23:00 to 00:00, no interruption
    expected": the set in one line, in ``user``'s timezone. The impact is what
    the people who made it wrote, when that is a few words."""
    return headline_of(cs.name, Clock(user, cs.tenant).span(cs.planned_from, cs.planned_to)
                       if cs.planned_from else "", cs.impact, place)


def headline_of(name: str, planned: str, impact: str, place: str = "") -> str:
    said = [name]
    if planned:
        said.append(f"planned {planned}")
    impact = " ".join((impact or "").split()).rstrip(".")
    if impact and len(impact) <= 60 and ". " not in impact:
        # "No interruption", but not "VPN down".
        said.append(impact if impact[1:2].isupper() else impact[0].lower() + impact[1:])
    line = ", ".join(said)
    return f"Approved change at {place}: {line}" if place else line


#: What the people at a site hear of a set, and what is asked of them.
_AT_SITE = {
    "approved": ("Approved change{at}", "A change{at} was approved. You don't have to do "
                                        "anything."),
    "moved": ("New time for the change{at}", "The change{at} gets another time. You don't have "
                                             "to do anything."),
    "live": ("The change{at} is live", "A change{at} is live now. You don't have to do anything."),
    "off": ("Called off, the change{at}", "The change{at} is not approved any more. You hear "
                                          "of it when it is again."),
}


def site_title(what: str, name: str, place: str) -> str:
    """"Approved change at South: Office". ``place``: "South", "every site",
    or "" for a site the reader doesn't know."""
    return f"{_AT_SITE[what][0].format(at=_at(place))}: {name}"


def _at(place: str) -> str:
    return "" if not place else " for every site" if place == EVERY else f" at {place}"


EVERY = "every site"


def site_mail(user, cs, site_name: str, *, why: str, off: ek.Off | None = None,
              what: str = "approved", elsewhere: str = "") -> ek.Composed:
    """The mail to somebody at a site an approved set changes something at.
    They need do nothing; the caller picks who and checks that they may know
    of the site. ``what``: a key of ``_AT_SITE``. ``elsewhere``: the page for
    who can't open the set."""
    opens = can_open(user, cs)
    planned = Clock(user, cs.tenant).span(cs.planned_from, cs.planned_to) if (
        cs.planned_from) else ""
    rows = set_facts(user, cs) if opens else [
        ("Planned", planned), ("Expected impact", _short(cs.impact))]
    subject = (headline(user, cs, site_name) if what == "approved" and site_name
               and site_name != EVERY else
               f"{site_title(what, cs.name, site_name)}"
               + (f", planned {planned}" if planned and what in ("approved", "moved") else ""))
    return site_written(subject, site_name, cs.name, rows, path_of(cs) if opens else elsewhere,
                        why, off, what=what, action="Open the change set" if opens
                        else "See it on the calendar")


def site_written(subject: str, site_name: str, name: str, facts: list, path: str, why: str,
                 off: ek.Off | None = None, *, what: str = "approved",
                 action: str = "Open the change set") -> ek.Composed:
    return ek.compose(
        subject, _AT_SITE[what][1].format(at=_at(site_name)), ek.facts(facts), path=path,
        action=action, why=why, off=off or ek.OWN_MAILS, kicker="Change sets",
        title=site_title(what, name, site_name))
