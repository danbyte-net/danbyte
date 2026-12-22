"""What happened to a delivery: written as it happens, and read back in plain
words for one reader (docs/features/deliveries.md#activity).

:func:`log` writes one :class:`~deliveries.models.DeliveryEvent` in the
transaction of what it is about. Who was told is written by
``deliveries.notify`` once the mail was tried, one row per recipient.

:func:`lines` puts them together with the journal notes. Rows are named only
where the reader may view them, as on the delivery itself, and people by
``auth_api.people_scope``. Several of one kind close together are one line.
"""
from __future__ import annotations

import re
from datetime import timedelta

from auth_api import rbac
from auth_api.people_scope import current as people_now

from . import access
from .models import Delivery, DeliveryEvent, DeliveryItem

Kind, Mail = DeliveryEvent.Kind, DeliveryEvent.Mail

#: Events of one kind by one person this close together are one line.
TOGETHER = timedelta(minutes=10)

#: What an item's state is called when somebody said so.
_OUTCOME = {DeliveryItem.DELIVERED: "received", DeliveryItem.MISSING: "missing",
            DeliveryItem.DAMAGED: "damaged", DeliveryItem.RETURNED: "returned",
            DeliveryItem.REMOVED: "taken out"}

_ABOUT = {Kind.SENT: "that it was sent", Kind.CHANGED: "the new date",
          Kind.CANCELLED: "that it was cancelled", Kind.DECLINED: "that it was declined",
          Kind.CONFIRMED: "what arrived", Kind.LATE: "that it is overdue"}

FIELDS = {"expected_on": "Expected", "carrier": "Carrier", "tracking": "Tracking",
          "note": "Message", "responsible": "Responsible"}

#: The notes Danbyte wrote in the journal itself, before there were events.
_AUTO = re.compile(r"Sent to .+\.|(Declined|Cancelled)\.( .+)?"
                   r"|Confirmed: \d+ (delivered|missing|damaged)"
                   r"(, \d+ (missing|damaged))*\.", re.S)


# ─── Writing ─────────────────────────────────────────────────────────────────

def log(delivery, kind, user=None, *, comment="", at=None, **data) -> DeliveryEvent:
    if not getattr(user, "pk", None):
        user = None
    event = DeliveryEvent(delivery=delivery, kind=kind, user=user, comment=comment, data=data,
                          user_name=user.get_username() if user is not None else "")
    if at is not None:
        event.at = at
    event.save()
    return event


def row(item, state=None, note="") -> dict:
    """One device or part in an event, by the name it has now."""
    return {"id": str(item.device_id or item.part_id or ""), "kind": item.kind,
            "name": item.name, "state": state or item.state, "note": note}


# ─── Reading ─────────────────────────────────────────────────────────────────

def _count(rows) -> str:
    """"3 devices and 1 part"."""
    bits = []
    for kind in ("device", "part"):
        n = sum(1 for r in rows if r["kind"] == kind)
        if n:
            bits.append(f"{n} {kind}{'s' if n != 1 else ''}")
    return " and ".join(bits)


def _outcomes(rows) -> str:
    """"10 devices received, 1 part damaged"."""
    return ", ".join(
        f"{_count([r for r in rows if r['state'] == s])} {word}"
        for s, word in _OUTCOME.items() if any(r["state"] == s for r in rows))


class _Reader:
    """What one reader may see of one delivery."""

    def __init__(self, request, tenant, d):
        from api.models import Device, InventoryItem, Site

        self.user, self.tenant, self.d = request.user, tenant, d
        self.people = people_now()
        events = list(d.events.select_related("user__profile", "recipient__profile")
                      .order_by("at", "pk"))
        self.events = events
        ids = {"device": set(), "part": set()}
        for e in events:
            for r in e.data.get("rows", ()):
                if r["id"]:
                    ids[r["kind"]].add(r["id"])
        self.seen = {str(pk) for pk in (
            access.visible_ids(self.user, tenant, Device, "device", ids["device"])
            | access.visible_ids(self.user, tenant, InventoryItem, "inventoryitem",
                                 ids["part"]))}
        # Who may view equipment at the site it left reads the names it had.
        self.origin = d.origin_id is not None and access.in_scope(
            self.user, tenant, "device", "view", d.origin_id)
        self.addresses = rbac.has_action(self.user, tenant, "user", "view")
        self.mailbox = d.destination_id is not None and rbac.restrict_queryset(
            Site.objects.filter(pk=d.destination_id), self.user, tenant, "site", "view").exists()

    def person(self, user, name) -> dict | None:
        if user is not None:
            return self.people.person(user, avatar=True)
        name = self.people.stored(name)
        return {"id": None, "username": name, "display_name": name} if name else None

    def rows(self, rows) -> tuple[list, int]:
        shown = [{**r, "object_id": r["id"] if r["id"] in self.seen else None,
                  "outcome": _OUTCOME.get(r["state"], "")}
                 for r in rows if self.origin or r["id"] in self.seen]
        return shown, len(rows) - len(shown)


def _together(events) -> list[list]:
    """Events in order, those that belong in one line together: everybody told
    about the same, and rows confirmed or taken out one after the other."""
    out: list[list] = []
    open_: dict = {}
    for e in events:
        key = (e.kind, e.data.get("about")) if e.kind == Kind.TOLD else (e.kind, e.user_id)
        if e.kind != Kind.TOLD:
            open_ = {k: v for k, v in open_.items() if k == key}
        group = open_.get(key)
        if (group is not None and e.kind in (Kind.TOLD, Kind.CONFIRMED, Kind.REMOVED)
                and e.at - group[-1].at <= TOGETHER):
            group.append(e)
            continue
        open_[key] = group = [e]
        out.append(group)
    return out


def _told(see, group) -> dict:
    to = []
    for e in group:
        who = None if not e.recipient_name and e.recipient_id is None else see.person(
            e.recipient, e.recipient_name)
        box = bool(e.data.get("mailbox"))
        to.append({
            "person": None if box else who,
            "name": f"The shared mailbox of {see.d.to_name}" if box
            else (who or {}).get("display_name") or "Somebody",
            "address": e.address if e.address and (see.mailbox if box else see.addresses)
            and not (who or {}).get("hidden") else "",
            "bell": e.bell, "mail": e.mail, "mail_label": e.get_mail_display() if e.mail else "",
        })
    about = _ABOUT.get(group[0].data.get("about"), "about it")
    if len(to) == 1:
        text = f"{to[0]['name']} told {about}." + (
            f" {to[0]['mail_label']}." if to[0]["mail"] else "")
        if to[0]["mail"] in (Mail.FAILED, Mail.NO_ADDRESS, Mail.TURNED_OFF, Mail.NO_SERVER) and (
                not to[0]["bell"]):
            text = f"{to[0]['name']} not told {about}. {to[0]['mail_label']}."
    else:
        n = {m: sum(1 for t in to if t["mail"] == m) for m in Mail.values}
        rest = n[Mail.NO_ADDRESS] + n[Mail.TURNED_OFF] + n[Mail.NO_SERVER]
        tried = [(n[Mail.SENT], "sent"), (n[Mail.FAILED], "failed"), (rest, "not sent")]
        bits = [f"{k} {word}" for k, word in tried if k]
        mails = ", ".join(bits)
        if bits:  # "2 emails sent, 1 not sent"
            k = next(k for k, _w in tried if k)
            mails = mails.replace(f"{k} ", f"{k} email{'s' if k != 1 else ''} ", 1)
        people = sum(1 for t in to if t["person"])
        who = f"{people} {'person' if people == 1 else 'people'}" if people else ""
        if people != len(to):
            who = " and ".join(x for x in (who, "the shared mailbox") if x)
        text = f"{who[0].upper()}{who[1:]} told {about}." + (f" {mails}." if mails else "")
    return {"text": text, "told": to,
            "failed": any(t["mail"] == Mail.FAILED for t in to)}


def _changes(see, e) -> list[dict]:
    out = []
    for c in e.data.get("changes", ()):
        old, new = c["from"], c["to"]
        if c["field"] == "responsible":
            old, new = (see.people.stored(v["name"], v["id"]) if v else "" for v in (old, new))
        out.append({"field": c["field"], "label": FIELDS[c["field"]], "from": old or "",
                    "to": new or ""})
    return out


def _line(see, group) -> dict:
    first, e = group[0], group[-1]
    raw = [r for x in group for r in x.data.get("rows", ())]
    rows, hidden = see.rows(raw)
    out = {"id": str(first.pk), "kind": e.kind, "label": e.get_kind_display(), "at": e.at,
           "by": see.person(e.user, e.user_name), "text": "", "comment": e.comment,
           "rows": rows, "hidden": hidden, "changes": [], "told": [], "failed": False,
           "due": e.data.get("due"), "note": None}
    if e.kind == Kind.TOLD:
        # Nobody presses a button to tell: it follows from the line under it.
        return {**out, **_told(see, group), "by": None}
    if e.kind in (Kind.MADE, Kind.SENT):
        route = f"from {e.data.get('from') or 'a supplier'} to {e.data.get('to')}"
        out["text"] = f"{_count(raw)} {route}" if raw else f"F{route[1:]}"
    elif e.kind == Kind.CHANGED:
        out["changes"] = _changes(see, e)
        out["text"] = "; ".join(
            f"{_count(some)} {word}" for word, some in (
                ("added", [r for r in raw if r["state"] == "added"]),
                ("taken out", [r for r in raw if r["state"] == DeliveryItem.REMOVED])) if some)
    elif e.kind in (Kind.CONFIRMED, Kind.REMOVED):
        out["text"] = _outcomes(raw)
        if len(raw) == 1 and rows:
            out["text"] = f"{rows[0]['name']} {rows[0]['outcome']}"
            out["comment"] = rows[0]["note"]
            out["rows"] = []
        after = {Delivery.DELIVERED: "The delivery is complete",
                 Delivery.PARTLY: "Partly delivered"}.get(e.data.get("state"))
        if after:
            out["text"] += f". {after}."
    elif e.kind in (Kind.DECLINED, Kind.CANCELLED):
        out["text"] = f"{_count(raw)} went back to {e.data.get('from') or 'the sender'}" \
            if raw and e.data.get("moved") else "Before it was sent" if raw else ""
    return out


def _notes(request, d, events) -> list[dict]:
    """The journal notes people wrote, without those Danbyte wrote itself
    about something that is in the list anyway."""
    from audit.api import JournalEntrySerializer
    from audit.models import JournalEntry

    people = people_now()
    times = [e.at for e in events if e.kind != Kind.TOLD]
    out = []
    for n in JournalEntry.objects.filter(
            tenant=d.tenant, object_type="deliveries.delivery", object_id=str(d.pk),
    ).select_related("created_by__profile"):
        if _AUTO.fullmatch(n.comments) and any(
                abs(n.created_at - t) < timedelta(seconds=10) for t in times):
            continue
        by = people.person(n.created_by, avatar=True) if n.created_by else None
        name = people.stored(n.author_name)
        body = JournalEntrySerializer(n, context={"request": request}).data
        out.append({
            "id": f"note-{n.pk}", "kind": "note", "label": "Note", "at": n.created_at,
            "by": by or ({"id": None, "username": name, "display_name": name} if name else None),
            "text": "", "comment": body["comments"], "rows": [], "hidden": 0, "changes": [],
            "told": [], "failed": False, "due": None,
            "note": {"id": str(n.pk), "can_edit": body["can_edit"]}})
    return out


def lines(request, tenant, d) -> list[dict]:
    """The activity of ``d``, latest first, for whoever asks. The caller
    checked that they may view the delivery."""
    see = _Reader(request, tenant, d)
    out = [_line(see, g) for g in _together(see.events)] + _notes(request, d, see.events)
    return sorted(out, key=lambda x: x["at"], reverse=True)


def last_of(deliveries) -> dict:
    """``{delivery id: {"label", "at", "by"}}``: the last thing somebody did
    to each. Being told is left out."""
    people = people_now()
    return {
        e.delivery_id: {
            "label": e.get_kind_display(), "at": e.at,
            "by": people.name(e.user) if e.user_id else people.stored(e.user_name) or None}
        for e in DeliveryEvent.objects.filter(delivery__in=deliveries)
        .exclude(kind=Kind.TOLD).select_related("user")
        .order_by("delivery_id", "-at", "-pk").distinct("delivery_id")}
