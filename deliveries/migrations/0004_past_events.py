"""What is known of the deliveries from before the activity list.

Only what is stored: when and by whom it was sent and closed, what each row
was last confirmed as, the edits the change log has, and who got the card. Who
was mailed was never kept, so nothing is said of it; that it was overdue is
known by day only, and left out.

A delivery that has events is left alone, so a second run changes nothing.
Reverse is a no-op.
"""
from collections import defaultdict

from django.db import migrations

FIELDS = ("expected_on", "carrier", "tracking", "note", "responsible")


def forwards(apps, schema_editor):
    Delivery = apps.get_model("deliveries", "Delivery")
    Event = apps.get_model("deliveries", "DeliveryEvent")
    Entry = apps.get_model("audit", "ChangeLogEntry")
    User = apps.get_model("auth", "User")

    names = {}

    def person(pk):
        """The account's name, or "" for one that is gone."""
        if pk not in names:
            u = User.objects.filter(pk=pk).first()
            names[pk] = u and {"id": u.pk, "username": u.username, "name": (
                f"{u.first_name} {u.last_name}".strip() or u.username)}
        return names[pk]

    def row(i, state):
        return {"id": str(i.device_id or i.part_id or ""), "kind": i.kind, "name": i.name,
                "state": state, "note": i.note if state == i.state else ""}

    for d in Delivery.objects.select_related("origin", "destination").filter(
            events=None).iterator(chunk_size=200):
        out = []

        def add(kind, at, user_id=None, comment="", _d=d, _out=out, **data):
            who = person(user_id) if user_id else None
            _out.append(Event(delivery=_d, kind=kind, at=at, user_id=user_id, comment=comment,
                              user_name=who["username"] if who else "", data=data))

        items = list(d.items.all())
        route = {"from": (d.origin.name if d.origin else d.supplier or d.origin_name),
                 "to": d.destination.name if d.destination else d.destination_name}
        if d.sent_at and (d.sent_at - d.created_at).total_seconds() > 60:
            add("made", d.created_at, d.created_by_id, rows=[], **route)
        if d.sent_at:
            add("sent", d.sent_at, d.sent_by_id, rows=[row(i, "pending") for i in items], **route)
        else:
            add("made", d.created_at, d.created_by_id,
                rows=[row(i, "pending") for i in items], **route)
        confirmed = defaultdict(list)
        for i in items:
            if i.confirmed_at and i.state in ("delivered", "missing", "damaged"):
                confirmed[i.confirmed_at, i.confirmed_by_id].append(i)
        for (at, by), some in confirmed.items():
            add("confirmed", at, by, rows=[row(i, i.state) for i in some])
        if d.closed_at and (d.declined or d.state == "cancelled"):
            back = [row(i, "returned") for i in items if i.state == "returned"]
            kind = "declined" if d.declined else "cancelled" if d.closed_by_id else "closed"
            add(kind, d.closed_at, d.closed_by_id, d.reason, rows=back, moved=bool(back),
                **{"from": route["from"]})
        for e in Entry.objects.filter(object_type="deliveries.delivery", object_id=str(d.pk),
                                      action="update").order_by("timestamp"):
            changed = e.changes or {}
            if {"sent_at", "closed_at"} & set(changed):
                continue
            changes = []
            for f in FIELDS:
                if f not in changed:
                    continue
                old, new = changed[f].get("old"), changed[f].get("new")
                if f == "responsible":
                    old, new = (_who(person, v) for v in (old, new))
                changes.append({"field": f, "from": old, "to": new})
            if changes:
                add("changed", e.timestamp, e.user_id, changes=changes, rows=[])
        for n in d.notices.select_related("user"):
            out.append(Event(delivery=d, kind="told", at=n.created_at, data={"about": "sent"},
                             recipient_id=n.user_id, recipient_name=n.user.username, bell=True))
        Event.objects.bulk_create(out, batch_size=500)


def _who(person, value):
    try:
        who = person(int(value))
    except (TypeError, ValueError):
        return None
    return {"id": who["id"], "name": who["name"]} if who else None


class Migration(migrations.Migration):

    dependencies = [
        ("deliveries", "0003_delivery_events"),
        ("audit", "0015_changelog_provision_action"),
    ]

    operations = [
        migrations.RunPython(forwards, migrations.RunPython.noop),
    ]
