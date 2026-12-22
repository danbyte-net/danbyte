"""Who is told about a delivery, and how (docs/features/deliveries.md#who-is-told).

* **The site's people**: whoever may change devices at the site through a
  grant limited to that site (its local IT), plus the people and groups the
  site names under *Tell about deliveries*. Not everybody who may change
  devices everywhere, or head office mails itself.
* **The sender**: who sent it and who is responsible for it.
* **The shared mailbox** of the site: facts that are safe outside only - no
  serials, no addresses, no link that works without signing in.

The bell always hears; email follows each person's ``notify_deliveries``
preference. Nobody is told about a delivery they may not view. Mail runs on
the low queue (``planning.notifications.enqueue``) and is escaped.
"""
from __future__ import annotations

import logging

from django.contrib.auth import get_user_model
from django.db.models import Q

from . import activity
from .models import Delivery, DeliveryEvent, DeliveryItem, DeliveryNotice

log = logging.getLogger(__name__)

PREF = "notify_deliveries"

Kind, Mail = DeliveryEvent.Kind, DeliveryEvent.Mail


def enqueue(func, *args) -> None:
    from planning.notifications import enqueue as run

    run(func, *args)


# ─── Who ─────────────────────────────────────────────────────────────────────

def site_people(tenant, site) -> list:
    """The site's people: local IT by grant, plus the site's own list.
    Active members of the tenant only."""
    from auth_api.models import ObjectPermission
    from auth_api.object_types import grant_covers
    from auth_api.people_api import member_q
    from core.models import SiteSettings

    if site is None:
        return []
    user_ids, group_ids = set(), set()
    perms = (ObjectPermission.objects.filter(enabled=True, sites=site)
             .filter(Q(tenants=None) | Q(tenants=tenant))
             .prefetch_related("users", "groups").distinct())
    for p in perms:
        if "change" in (p.actions or []) and grant_covers(p.object_types, "device"):
            user_ids |= {u.pk for u in p.users.all()}
            group_ids |= {g.pk for g in p.groups.all()}
    extra = SiteSettings.objects.filter(site=site).first()
    if extra is not None:
        user_ids |= set(extra.delivery_users.values_list("pk", flat=True))
        group_ids |= set(extra.delivery_groups.values_list("pk", flat=True))
    if not user_ids and not group_ids:
        return []
    User = get_user_model()
    return list(User.objects.filter(is_active=True).filter(
        Q(pk__in=user_ids) | Q(groups__in=group_ids)).filter(
        Q(is_superuser=True) | member_q(tenant)).distinct().order_by("pk"))


def candidates(tenant, site) -> tuple[list, list]:
    """``(people, groups)`` that may view deliveries at ``site`` through a
    grant of this tenant: who the sender may pick to tell. Active members
    of the tenant only; superusers through no grant are left out."""
    from django.contrib.auth.models import Group

    from auth_api.models import ObjectPermission
    from auth_api.object_types import grant_covers
    from auth_api.people_api import member_q

    user_ids, group_ids = set(), set()
    perms = (ObjectPermission.objects.filter(enabled=True)
             .filter(Q(tenants=None) | Q(tenants=tenant))
             .filter(Q(sites=None) | Q(sites=site))
             .prefetch_related("users", "groups").distinct())
    for p in perms:
        if "view" in (p.actions or []) and grant_covers(p.object_types, "delivery"):
            user_ids |= {u.pk for u in p.users.all()}
            group_ids |= {g.pk for g in p.groups.all()}
    # People through a grant of their own or through one of those groups.
    people = list(get_user_model().objects.filter(is_active=True)
                  .select_related("profile")
                  .filter(Q(pk__in=user_ids) | Q(groups__in=group_ids))
                  .filter(Q(is_superuser=True) | member_q(tenant))
                  .distinct().order_by("first_name", "last_name", "username"))
    groups = list(Group.objects.filter(pk__in=group_ids).order_by("name"))
    return people, groups


def told_people(d: Delivery) -> list:
    """The destination's people and those the sender picked (each group's
    active members of the tenant)."""
    from auth_api.people_api import member_q

    picked_groups = list(d.tell_groups.values_list("pk", flat=True))
    picked = set(d.tell_users.values_list("pk", flat=True))
    out = {u.pk: u for u in site_people(d.tenant, d.destination)}
    if picked or picked_groups:
        User = get_user_model()
        for u in User.objects.filter(is_active=True).filter(
                Q(pk__in=picked) | Q(groups__in=picked_groups)).filter(
                Q(is_superuser=True) | member_q(d.tenant)).distinct():
            out.setdefault(u.pk, u)
    return [out[k] for k in sorted(out)]


def _name(user) -> str:
    return (user.get_full_name() or user.get_username()) if user else ""


def site_mailbox(site) -> str:
    from core.models import SiteSettings

    if site is None:
        return ""
    row = SiteSettings.objects.filter(site=site).values("delivery_mailbox").first()
    return (row or {}).get("delivery_mailbox") or ""


def sender_people(d: Delivery) -> list:
    ids = {d.sent_by_id, d.responsible_id, d.created_by_id} - {None}
    return list(get_user_model().objects.filter(pk__in=ids, is_active=True))


def _may_view(users, d: Delivery) -> list:
    """Only people who may view the delivery are told."""
    from auth_api import rbac

    out = []
    for u in users:
        if rbac.restrict_queryset(Delivery.objects.filter(pk=d.pk), u, d.tenant,
                                  "delivery", "view").exists():
            out.append(u)
    return out


def _no_mail(user) -> str:
    """Why this person gets no mail, as the activity list says it; "" when
    they do."""
    from auth_api import user_prefs

    if not (user.email or "").strip():
        return Mail.NO_ADDRESS
    try:
        return "" if user_prefs.get(user, PREF) else Mail.TURNED_OFF
    except KeyError:
        return Mail.TURNED_OFF


def _mail_state(d: Delivery, ok: bool) -> str:
    """What became of a mail that was tried. Without a mail server Danbyte
    only prints it, which is not sending."""
    from django.conf import settings

    from core.effective_settings import effective_email

    if ok and not effective_email(d.tenant, d.destination).smtp_host and (
            settings.EMAIL_BACKEND.endswith((".console.EmailBackend", ".dummy.EmailBackend"))):
        return Mail.NO_SERVER
    return Mail.SENT if ok else Mail.FAILED


# ─── How ─────────────────────────────────────────────────────────────────────

def _load(delivery_id):
    return (Delivery.objects.filter(pk=delivery_id)
            .select_related("tenant", "origin", "destination", "sent_by").first())


def _counts(d: Delivery) -> tuple[int, int]:
    states = list(d.items.values_list("kind", flat=True))
    return states.count("device"), states.count("part")


def _what(d: Delivery) -> str:
    devices, parts = _counts(d)
    bits = []
    if devices:
        bits.append(f"{devices} device" + ("s" if devices != 1 else ""))
    if parts:
        bits.append(f"{parts} part" + ("s" if parts != 1 else ""))
    return " and ".join(bits) or "Nothing"


def _due(d: Delivery) -> str:
    return d.expected_on.strftime("%-d %b") if d.expected_on else ""


def _url(d: Delivery) -> str:
    return f"/deliveries/{d.pk}"


def _base_url() -> str:
    from core.models import DeploymentSettings

    return (DeploymentSettings.load().public_base_url or "").rstrip("/")


def _facts(d: Delivery, *, outside=False) -> list[tuple[str, str]]:
    """Label and plain-text value rows. ``outside``: for the shared mailbox,
    with nothing that only people signed in should read."""
    rows = [("From", d.from_name), ("To", d.to_name), ("Contents", _what(d))]
    if d.expected_on:
        rows.append(("Expected", d.expected_on.isoformat()))
    if d.carrier:
        rows.append(("Carrier", d.carrier))
    if d.tracking and not outside:
        rows.append(("Tracking", d.tracking))
    return rows


def _mail(d: Delivery, users, subject: str, lead: str, *, extra_rows=()) -> dict:
    """One personal mail per person - addresses are never shared. ``{user id:
    what became of it}``."""
    from core import email as ek
    from core.models import DeploymentSettings

    out = {u.pk: _no_mail(u) for u in users}
    users = [u for u in users if not out[u.pk]]
    if not users:
        return out
    dep = DeploymentSettings.load()
    rows = [*_facts(d), *extra_rows]
    body = ek.paragraph(lead) + ek.kv_table([(k, ek.escape(v)) for k, v in rows])
    base = _base_url()
    text = [lead, ""] + [f"{k}: {v}" for k, v in rows]
    if base:
        body += ek.email_button(f"{base}{_url(d)}", "Open the delivery")
        text += ["", f"{base}{_url(d)}"]
    html = ek.render_layout(subject, body, deployment_name=dep.deployment_name or "Danbyte",
                            kicker="Deliveries", preheader=lead)
    for u in users:
        ok = ek.send_html_email(subject, [u.email], html_body=html, text_body="\n".join(text),
                                tenant=d.tenant, site=d.destination, reader=u)
        out[u.pk] = _mail_state(d, ok)
    return out


def _mailbox(d: Delivery, about: str, subject: str, lead: str) -> None:
    """The site's shared mailbox: plain facts, no serials, no addresses, no
    link."""
    from core import email as ek
    from core.models import DeploymentSettings

    to = site_mailbox(d.destination)
    if not to:
        return
    dep = DeploymentSettings.load()
    rows = _facts(d, outside=True)
    body = ek.paragraph(lead) + ek.kv_table([(k, ek.escape(v)) for k, v in rows])
    html = ek.render_layout(subject, body, deployment_name=dep.deployment_name or "Danbyte",
                            kicker="Deliveries", preheader=lead)
    text = "\n".join([lead, ""] + [f"{k}: {v}" for k, v in rows])
    ok = ek.send_html_email(subject, [to], html_body=html, text_body=text, tenant=d.tenant,
                            site=d.destination)
    DeliveryEvent.objects.create(
        delivery=d, kind=DeliveryEvent.Kind.TOLD, data={"about": about, "mailbox": True},
        address=to, mail=_mail_state(d, ok))


def _bell(users, d: Delivery, *, kind: str, title: str, body: str, actor=None) -> None:
    from core.models import Notification

    if users:
        Notification.push(users, kind=kind, title=title, body=body, url=_url(d),
                          tenant=d.tenant, actor=actor)


def _actor(actor_id):
    if actor_id is None:
        return None
    return get_user_model().objects.filter(pk=actor_id).first()


def _tell(d, users, *, about, kind, title, body, actor=None, lead=None, extra_rows=()):
    users = _may_view([u for u in users if actor is None or u.pk != actor.pk], d)
    _bell(users, d, kind=kind, title=title, body=body, actor=actor)
    mails = _mail(d, users, title, lead or title, extra_rows=extra_rows)
    DeliveryEvent.objects.bulk_create([DeliveryEvent(
        delivery=d, kind=DeliveryEvent.Kind.TOLD, data={"about": about}, recipient=u,
        recipient_name=u.get_username(), address=(u.email or "")[:254], bell=True,
        mail=mails[u.pk]) for u in users])
    return users


# ─── The events (run in a worker - ids in, fresh reads inside) ───────────────

def sent(delivery_id, actor_id) -> None:
    """On its way: the destination's people, the card, the mailbox."""
    d = _load(delivery_id)
    if d is None or d.state not in Delivery.UNDER_WAY:
        return
    actor = _actor(actor_id)
    due = f", due {_due(d)}" if d.expected_on else ""
    title = f"{_what(d)} on the way to {d.to_name}"
    who = f"{_name(actor)} sent" if actor else "On the way:"
    told = _tell(d, told_people(d), about=Kind.SENT, kind="delivery_sent", title=title,
                 body=f"From {d.from_name}{due}", actor=actor,
                 lead=f"{who} {_what(d).lower() if actor else _what(d)} your way, "
                      f"from {d.from_name} to {d.to_name}{due}.")
    DeliveryNotice.objects.bulk_create(
        [DeliveryNotice(delivery=d, user=u) for u in told], ignore_conflicts=True)
    _mailbox(d, Kind.SENT, title, f"{_what(d)} on the way from {d.from_name} to {d.to_name}{due}.")


def changed(delivery_id, actor_id) -> None:
    """A new date."""
    d = _load(delivery_id)
    if d is None or d.state not in Delivery.UNDER_WAY:
        return
    due = _due(d) or "no date"
    title = f"Delivery {d.numid} to {d.to_name}: now due {due}"
    _tell(d, told_people(d), about=Kind.CHANGED, kind="delivery_changed", title=title,
          body=f"From {d.from_name}", actor=_actor(actor_id))
    _mailbox(d, Kind.CHANGED, title, f"The delivery from {d.from_name} is now due {due}.")


def cancelled(delivery_id, actor_id) -> None:
    d = _load(delivery_id)
    if d is None:
        return
    title = f"Delivery {d.numid} to {d.to_name} cancelled"
    _tell(d, told_people(d), about=Kind.CANCELLED, kind="delivery_cancelled", title=title,
          body=d.reason or f"From {d.from_name}", actor=_actor(actor_id))
    _mailbox(d, Kind.CANCELLED, title, f"The delivery from {d.from_name} is cancelled.")


def declined(delivery_id, actor_id) -> None:
    """The sender hears the destination sent it back."""
    d = _load(delivery_id)
    if d is None:
        return
    title = f"Delivery {d.numid} declined by {d.to_name}"
    _tell(d, sender_people(d), about=Kind.DECLINED, kind="delivery_declined", title=title,
          body=d.reason or "Sent back", actor=_actor(actor_id),
          extra_rows=[("Reason", d.reason)] if d.reason else ())


def result(delivery_id, actor_id) -> None:
    """The sender hears what arrived: delivered, or what is missing or
    damaged."""
    d = _load(delivery_id)
    if d is None:
        return
    states = list(d.items.values_list("state", flat=True))
    missing = states.count(DeliveryItem.MISSING)
    damaged = states.count(DeliveryItem.DAMAGED)
    if d.state == Delivery.DELIVERED and not (missing or damaged):
        title = f"Delivery {d.numid} delivered at {d.to_name}"
        body = _what(d)
    else:
        bits = [f"{states.count(DeliveryItem.DELIVERED)} delivered"]
        if missing:
            bits.append(f"{missing} missing")
        if damaged:
            bits.append(f"{damaged} damaged")
        title = f"Delivery {d.numid} at {d.to_name}: " + ", ".join(bits)
        body = "Partly delivered"
    _tell(d, sender_people(d), about=Kind.CONFIRMED, kind="delivery_result", title=title, body=body,
          actor=_actor(actor_id))


def tell_late(today=None) -> int:
    """Deliveries past their date are told once, to both sides; then the
    daily mail lists them. Returns how many were told."""
    from django.utils import timezone

    today = today or timezone.localdate()
    told = 0
    for d in (Delivery.objects.filter(state__in=Delivery.UNDER_WAY, expected_on__lt=today,
                                      late_told_on__isnull=True)
              .select_related("tenant", "origin", "destination")):
        title = f"Delivery {d.numid} to {d.to_name} is late"
        body = f"From {d.from_name}, due {_due(d)}"
        people = {u.pk: u for u in [*told_people(d), *sender_people(d)]}
        activity.log(d, Kind.LATE, due=d.expected_on.isoformat())
        _tell(d, list(people.values()), about=Kind.LATE, kind="delivery_late", title=title, body=body)
        Delivery.objects.filter(pk=d.pk).update(late_told_on=today)
        told += 1
    return told


def late_by_user(today=None) -> dict[int, list[Delivery]]:
    """Late deliveries the daily mail lists, per person: to a site they are
    told about, or sent by them, and only those they may view."""
    from django.utils import timezone

    today = today or timezone.localdate()
    out: dict[int, list[Delivery]] = {}
    for d in (Delivery.objects.filter(state__in=Delivery.UNDER_WAY, expected_on__lt=today,
                                      late_told_on__isnull=False)
              .select_related("tenant", "origin", "destination").order_by("expected_on")[:200]):
        people = {u.pk: u for u in [*told_people(d), *sender_people(d)]}
        for u in _may_view(list(people.values()), d):
            out.setdefault(u.pk, []).append(d)
    return out
