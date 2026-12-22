"""Who a change set concerns without working on it: the people at the sites it
changes, and whom its author picked (#599).

They hear that it is approved, when that time moves, when it is live and when
it is called off, once each, and find it on their calendar. They may have no
right to see change sets, or what is in this one, so all they get is its name,
the sites they know, the time and the expected impact.

* **Local people**: a grant limited to an affected site lets them change
  devices there.
* **Head office**: they may change devices everywhere.
* **Picked** by the author, who can be anybody in the tenant.

``ChangeSet.announced`` holds what they were told, so nobody hears a thing
twice.
"""
from __future__ import annotations

import logging
from dataclasses import dataclass, field

from django.contrib.auth import get_user_model
from django.db.models import Q

from auth_api import rbac, user_prefs

from .models import ChangeSet, ChangeSetState

log = logging.getLogger(__name__)

PREF = "notify_site_changes"


def where(cs) -> tuple[set, bool]:
    """``(ids of the sites it changes something at, whether it also changes
    what every site shares)``. A site it makes has nobody yet."""
    from api.models import Site

    from .approval import facts_of

    ids = {str(i) for pair in cs.changes().values_list("object_site_id", "far_site_id")
           for i in pair if i}
    facts = facts_of(cs) or {}
    ids |= set(facts.get("sites") or [])
    here = set(Site.objects.filter(tenant_id=cs.tenant_id, pk__in=ids)
               .values_list("pk", flat=True))
    return here, bool(facts.get("anywhere")) or not ids


@dataclass
class Concern:
    user: object
    #: The affected sites they look after; empty for who looks after all.
    sites: set = field(default_factory=set)
    everywhere: bool = False
    picked: bool = False


def people(cs) -> list[Concern]:
    """Everybody ``cs`` concerns, whatever they want to hear."""
    from auth_api.models import ObjectPermission
    from auth_api.object_types import grant_covers
    from auth_api.people_api import member_q

    sites, _shared = where(cs)
    at: dict = {}  # user id -> sites, None for everywhere
    groups: dict = {}
    for p in (ObjectPermission.objects.filter(enabled=True)
              .filter(Q(tenants=None) | Q(tenants=cs.tenant))
              .prefetch_related("sites", "users", "groups").distinct()):
        if "change" not in (p.actions or []) or not grant_covers(p.object_types, "device"):
            continue
        own = {s.pk for s in p.sites.all()}
        reach = own & sites if own else None
        if reach == set():
            continue
        for ids, into in ((p.users.all(), at), (p.groups.all(), groups)):
            for one in ids:
                had = into.get(one.pk, set())
                into[one.pk] = None if had is None or reach is None else had | reach
    picked = set(cs.tell_users.values_list("pk", flat=True))
    picked_groups = set(cs.tell_groups.values_list("pk", flat=True))
    out = []
    for u in (get_user_model().objects.filter(is_active=True).filter(member_q(cs.tenant))
              .filter(Q(pk__in={*at, *picked}) | Q(groups__in={*groups, *picked_groups}))
              .select_related("profile").prefetch_related("groups").distinct()):
        mine = {g.pk for g in u.groups.all()}
        reach = [at[u.pk]] if u.pk in at else []
        reach += [groups[g] for g in mine if g in groups]
        out.append(Concern(
            u, set().union(*(r for r in reach if r)), any(r is None for r in reach),
            u.pk in picked or bool(mine & picked_groups)))
    return out


def concerns(user, tenant, cs) -> bool:
    """Whether ``cs`` belongs on ``user``'s calendar."""
    if cs.tell_users.filter(pk=user.pk).exists() or cs.tell_groups.filter(
            pk__in=user.groups.values("pk")).exists():
        return True
    if not rbac.has_action(user, tenant, "device", "change"):
        return False
    scope = rbac.site_scope(user, tenant, "device", "change")
    return scope is None or bool(where(cs)[0] & set(scope))


def _wants(c: Concern, no_site: bool) -> tuple[bool, bool]:
    """``(bell, mail)``. Until somebody chooses: yes at the sites they look
    after and when they were picked. Who looks after everything would hear of
    every change, so only of those that are no one site's."""
    said = user_prefs.get(c.user, PREF)
    if said is None:
        yes = c.picked or bool(c.sites) and not c.everywhere or c.everywhere and no_site
        return yes, yes
    return said or c.picked, bool(said)


def _hearers(cs) -> list[tuple[Concern, bool]]:
    """Who is told, and whether by mail too. Whoever made the set or approved
    it is told about that already."""
    from .approval import everybody, workers_of

    # Shared by all, or a site that is new: nobody looks after it yet.
    only = not where(cs)[0]
    know = workers_of(cs) | set(cs.approvals.values_list("user_id", flat=True))
    if cs.state == ChangeSetState.MERGED and cs.merge_reason:
        # Without approval, or at another time: told to all who approve.
        know |= {u.pk for u in everybody(cs)}
    found = people(cs)
    if only and not any(c.everywhere for c in found):
        found += [Concern(u, everywhere=True) for u in get_user_model().objects.filter(
            is_active=True, is_superuser=True).exclude(pk__in=[c.user.pk for c in found])]
    out = []
    for c in found:
        if c.user.pk in know:
            continue
        bell, mail = _wants(c, only)
        if bell:
            out.append((c, mail))
    return out


# ─── What they read ──────────────────────────────────────────────────────────

def _list(names) -> str:
    return " and ".join([", ".join(names[:-1]), names[-1]] if len(names) > 1 else names)


def site_names(user, tenant, ids) -> list[str]:
    """Of these sites, those ``user`` may see, by name."""
    from api.models import Site

    return sorted(rbac.restrict_queryset(
        Site.objects.filter(tenant=tenant, pk__in=ids), user, tenant, "site", "view"
    ).values_list("name", flat=True), key=str.lower)


def planned_time(cs, user) -> str:
    """"23 Dec 2026 23:00 to 00:00", as ``user`` writes dates."""
    if cs.planned_from is None:
        return ""
    from zoneinfo import ZoneInfo

    prefs = user_prefs.datetime_prefs(user, cs.tenant)
    try:
        zone = ZoneInfo(prefs.get("timezone") or "UTC")
    except (KeyError, ValueError):
        zone = ZoneInfo("UTC")
    clock = "%-I:%M %p" if prefs.get("time_style") == "12h" else "%H:%M"
    start, end = cs.planned_from.astimezone(zone), cs.planned_to.astimezone(zone)

    def day(when):
        return user_prefs.format_day(when, prefs)

    # An evening that ends at midnight is one evening.
    long = (end - start).total_seconds() > 24 * 3600
    return (f"{day(start)} {start.strftime(clock)} to "
            f"{f'{day(end)} ' if long else ''}{end.strftime(clock)}")


def may_open(user, cs) -> bool:
    from .change_set_access import SLUG, fence

    return rbac.has_action(user, cs.tenant, SLUG, "view") and fence(
        ChangeSet.objects.filter(pk=cs.pk), user, cs.tenant).exists()


def _path(user, cs) -> str:
    """The set for who may see it, else the calendar with it opened."""
    if may_open(user, cs):
        return f"/change-sets/{cs.pk}"
    if cs.planned_from is None:
        return ""
    from api.drawing_pdf import reader_zone

    day = cs.planned_from.astimezone(reader_zone(user, cs.tenant)).date().isoformat()
    return f"/planning/calendar?month={day[:7]}&day={day}&set={cs.pk}"


_SAID = {
    "approved": ("Approved change{at}: {name}", "Approved"),
    "moved": ("New time for the change{at}: {name}", "Approved for another time"),
    "live": ("The change{at} is live: {name}", "Live"),
    "off": ("Called off, the change{at}: {name}", "Not approved any more"),
}


def message(what, name, sites, shared, time, impact) -> tuple[str, list[tuple[str, str]]]:
    """``(title, facts)`` for one reader, plain text."""
    at = f" at {_list(sites)}" if sites else " for every site" if shared else ""
    title, state = _SAID[what]
    facts = [("Change", name), ("Status", state)]
    if sites:
        facts.append(("Sites", ", ".join(sites)))
    if what != "live" and time:
        facts.append(("Was planned" if what == "off" else "Planned", time))
    if what != "off":
        facts.append(("Expected impact", impact or "Not said"))
    return title.format(at=at, name=name), facts


def render(title, facts, url, deployment_name) -> tuple[str, str]:
    """``(html, text)`` of the mail, in the style of the others."""
    from core import email as ek

    html = ek.kv_table([(k, ek.escape(v)) for k, v in facts])
    text = [title, "", *(f"{k}: {v}" for k, v in facts)]
    if url:
        html += ek.email_button(url, "Open in Danbyte")
        text += ["", url]
    html += ek.muted("You get this because you look after one of the sites, or because "
                     "somebody asked to tell you. Turn it off under Preferences.")
    return ek.render_layout(title, html, deployment_name=deployment_name, kicker="Change sets",
                            preheader=" · ".join(v for _k, v in facts[2:])), "\n".join(text)


def _tell(cs, what, hearers) -> None:
    from core import email as ek
    from core.models import DeploymentSettings, Notification

    dep = DeploymentSettings.load()
    base = (dep.public_base_url or "").rstrip("/")
    sites, shared = where(cs)
    for c, mail in hearers:
        ids = sites if c.everywhere or c.picked else c.sites
        title, facts = message(
            what, cs.name, site_names(c.user, cs.tenant, ids), shared and not sites,
            planned_time(cs, c.user), cs.impact)
        path = _path(c.user, cs)
        Notification.push([c.user], kind=f"site_change_{what}", title=title[:200],
                          body=". ".join(v for k, v in facts if k not in (
                              "Change", "Status", "Sites"))[:500],
                          url=path, tenant=cs.tenant)
        if mail and (c.user.email or "").strip():
            html, text = render(title, facts, f"{base}{path}" if base and path else "",
                                dep.deployment_name or "Danbyte")
            ek.send_html_email(title, [c.user.email], html_body=html, text_body=text,
                               tenant=cs.tenant, reader=c.user)


# ─── When (in a worker: ids in, read again inside) ───────────────────────────

def _load(set_id, state):
    return ChangeSet.objects.filter(pk=set_id, state=state).select_related("tenant").first()


def _times(cs) -> list:
    return [t.isoformat() if t else None for t in (cs.planned_from, cs.planned_to)]


def _keep(cs, **said) -> None:
    ChangeSet.objects.filter(pk=cs.pk).update(announced=said or None)


def told_approved(set_id, _actor_id=None) -> None:
    """It has every approval. Said once, and again only for another time or
    after it was called off."""
    cs = _load(set_id, ChangeSetState.APPROVED)
    if cs is None:
        return
    had, now = cs.announced or {}, _times(cs)
    fresh = not had or had.get("off")
    if not fresh and had.get("time") == now:
        return
    hearers = _hearers(cs)
    _keep(cs, time=now, people=sorted({c.user.pk for c, _m in hearers}
                                      | set([] if fresh else had.get("people", []))))
    _tell(cs, "approved" if fresh else "moved", hearers)


def told_live(set_id, _actor_id=None) -> None:
    cs = _load(set_id, ChangeSetState.MERGED)
    if cs is not None:
        _tell(cs, "live", _hearers(cs))


def told_off(set_id, _actor_id=None) -> None:
    """Whoever heard that it was approved hears that it isn't."""
    cs = ChangeSet.objects.filter(pk=set_id).select_related("tenant").first()
    if cs is None or not (cs.announced or {}).get("off"):
        return
    known = set(cs.announced.get("people", []))
    by_id = {c.user.pk: (c, m) for c, m in _hearers(cs)}
    _tell(cs, "off", [by_id[pk] for pk in known if pk in by_id])
